"""Integration acceptance against a running local service. Writes actual evidence."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from common import ROOT, dump, read

BASE='http://127.0.0.1:8765'
report={'checks': [], 'limitations': ['当前无浏览器自动化预览工具，未进行截图或视觉验收']}
def api(path, body=None):
    req=Request(BASE+path, data=None if body is None else json.dumps(body).encode(),
                headers={} if body is None else {'Content-Type':'application/json'})
    with urlopen(req, timeout=20) as r:return json.loads(r.read())
def ok(name):report['checks'].append({'name':name,'passed':True})
def expect_error(path,body,code):
    try:api(path,body)
    except HTTPError as e:
        assert e.code==code,(path,e.code,e.read());return
    raise AssertionError('Expected error '+path)
def wait(j):
    end=time.monotonic()+120
    while time.monotonic()<end:
        r=api('/api/jobs/'+j['id'])
        if r['status'] not in ['queued','running']:return r
        time.sleep(.2)
    raise TimeoutError(j)
def stable(r):
    return [{k:v for k,v in region.items() if k!='history'} for region in r['regions']]
def main():
    start=time.perf_counter()
    for path in ['/','/style.css','/app.js']:
        with urlopen(BASE+path) as r:assert r.status==200
    ok('HTML、CSS、JS资源可访问')
    environment=api('/api/environment');report['environment']=environment
    assert set(environment['python_implementations']) == {'Edge-FML', 'PFDM-CMOEA'}
    assert 'matlab' not in environment
    expect_error('/api/jobs', {'algorithm': 'Edge-FML', 'implementation': 'matlab'}, 400)
    with urlopen(BASE+'/app.js') as response:
        assert b'matlab' not in response.read().lower()
    ok('界面和任务接口仅提供 Python 运行')
    expect_error('/api/jobs',{'population':1},400);ok('非法配置被拒绝')
    config=dict(algorithm='PFDM-CMOEA',scenario='small_low',seed=42,scenario_seed=123,population=10,generations=2)
    first=wait(api('/api/jobs',config));assert first['status']=='succeeded',first
    r1=api('/api/jobs/'+first['id']+'/result');assert len(r1['regions'])==3
    second=wait(api('/api/jobs',config));assert second['status']=='succeeded'
    r2=api('/api/jobs/'+second['id']+'/result')
    assert stable(r1)==stable(r2);ok('两次同种子真实调用结果、解变量及原生HV一致')
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);dump(d/'config.json',config)
        t=time.perf_counter()
        completed=subprocess.run([sys.executable,str(ROOT/'worker.py'),str(d)],cwd=ROOT,capture_output=True,text=True,encoding='utf-8',timeout=120)
        assert completed.returncode==0,completed.stderr
        direct=read(d/'result.json')
        assert stable(direct)==stable(r1)
        report['direct_process_seconds']=time.perf_counter()-t
    ok('服务结果与独立直接调用一致')
    choice=api('/api/jobs/'+first['id']+'/recommend',{'region_id':0,'weights':[1,1,1]})
    assert choice and choice['solution']['feasible'];ok('可行解偏好选择并保留决策变量')
    for ext in ['export','csv','log']:
        with urlopen(BASE+'/api/jobs/'+first['id']+'/'+ext) as f:assert len(f.read())>0
    ok('JSON、CSV、日志导出')
    imported=api('/api/import',{'source':'verify_system：真实运行结果回导测试','result':r1})
    imp=api('/api/jobs/'+imported['id']+'/result');assert imp['provenance']['kind']=='historical_import'
    ok('历史来源标记保留')
    expect_error('/api/import',{'source':'bad','result':{'HV':.9}},400)
    api('/api/compare',{'ids':[first['id'],second['id']]});ok('相同评价口径比较')
    changed=json.loads(json.dumps(r1));changed['metadata']['model_id']='different'
    other=api('/api/import',{'source':'异模型拦截测试','result':changed})
    expect_error('/api/compare',{'ids':[first['id'],other['id']]},400);ok('跨模型比较被拒绝')
    empty=json.loads(json.dumps(r1));empty['regions'][0]['solutions']=[]
    ej=api('/api/import',{'source':'空解集接口测试，不属于算法实验','result':empty})
    assert api('/api/jobs/'+ej['id']+'/recommend',{'region_id':0,'weights':[1,1,1]}) is None
    ok('空解集返回无推荐而非异常')
    expect_error('/api/jobs/'+first['id']+'/recommend',{'region_id':0,'weights':[0,0,0]},400)
    ok('全零偏好被拒绝')
    cancellation=api('/api/jobs',{**config,'generations':100})
    expect_error('/api/jobs',config,400)
    api('/api/jobs/'+cancellation['id']+'/cancel',{})
    assert wait(cancellation)['status']=='cancelled'
    ok('单任务互斥与运行取消')
    edge_config=dict(algorithm='Edge-FML',implementation='python',scenario='moderate',seed=42,scenario_seed=123,
                     population=10,generations=2,rounds=2,regions=3)
    edge_first=wait(api('/api/jobs',edge_config));assert edge_first['status']=='succeeded',edge_first
    er1=api('/api/jobs/'+edge_first['id']+'/result')
    edge_second=wait(api('/api/jobs',edge_config));assert edge_second['status']=='succeeded',edge_second
    er2=api('/api/jobs/'+edge_second['id']+'/result')
    assert stable(er1)==stable(er2) and er1['round_trace']==er2['round_trace']
    assert all(len(region['solutions']) for region in er1['regions'])
    ok('Edge-FML Python真实调用、可行解输出及重复性')
    pick=api('/api/jobs/'+edge_first['id']+'/recommend',{'region_id':1,'weights':[1,1,1]})
    assert pick and pick['solution']['feasible']
    ok('Edge-FML Python偏好方案与决策变量')
    expect_error('/api/compare',{'ids':[first['id'],edge_first['id']]},400)
    api('/api/compare',{'ids':[edge_first['id'],edge_second['id']]})
    ok('两个Python方法共同接入，跨模型拦截及Edge同模型比较')
    report['edge_python_job_ids']=[edge_first['id'],edge_second['id']]
    report['edge_python_round_trace']=er1['round_trace']
    report['live_job_ids']=[first['id'],second['id']]
    report['algorithm_seconds']=r1['algorithm_seconds']
    report['worker_seconds']=r1['worker_seconds']
    report['service_wall_seconds']=first['wall_seconds']
    report['estimated_service_overhead_seconds']=max(0,first['wall_seconds']-r1['worker_seconds'])
    report['timing_note']='少量小预算运行，wall包含解释器启动和文件IO，不用于算法性能结论'
    report['total_verification_seconds']=time.perf_counter()-start
    dump(Path(os.environ.get('EDGE_REPORT_PATH', str(ROOT/'verification_report.json'))),report)
    print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
