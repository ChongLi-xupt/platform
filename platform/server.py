"""Local-only experiment API, persistent job records and subprocess isolation."""
import csv
import io
import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
import research_api
from common import ROOT, SCENARIOS, EDGE_BENCHMARKS, BASELINES, comparison_key, dump, read, recommend, validate_config, validate_result

DATA = Path(os.environ.get('EDGE_DATA_DIR', str(ROOT / 'runs'))).resolve()
LOCK = threading.RLock()
ACTIVE = {}

def now(): return datetime.now(timezone.utc).isoformat()

def job_dir(jid):
    if len(jid) != 32 or any(c not in '0123456789abcdef' for c in jid):
        raise ValueError('无效实验编号')
    d = DATA / jid
    if not d.is_dir(): raise FileNotFoundError('实验不存在')
    return d

def jobs():
    return sorted([read(p) for p in DATA.glob('*/job.json')], key=lambda j: j['created'], reverse=True)

def execute(jid):
    d = job_dir(jid)
    with LOCK:
        j = read(d / 'job.json')
        if j['status'] != 'queued':
            return
        j.update(status='running', started=now())
        dump(d / 'job.json', j)
        log = (d / 'run.log').open('w', encoding='utf-8')
        try:
            proc = subprocess.Popen([sys.executable, '-u', str(ROOT / 'worker.py'), str(d)], cwd=ROOT,
                                    stdout=log, stderr=subprocess.STDOUT, start_new_session=os.name != 'nt',
                                    env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        except OSError as error:
            log.close()
            j.update(status='failed', finished=now(), error=str(error))
            dump(d / 'job.json', j)
            return
        ACTIVE[jid] = proc
    begin = time.perf_counter()
    try:
        code = proc.wait(timeout=7200)
        with LOCK:
            j = read(d / 'job.json')
            if j['status'] != 'cancelled':
                j.update(status='succeeded' if code == 0 and (d / 'result.json').exists() else 'failed', exit_code=code)
    except subprocess.TimeoutExpired:
        stop_process(proc)
        j = read(d / 'job.json')
        j.update(status='failed', error='运行超过两小时，已终止')
    finally:
        log.close()
        with LOCK:
            ACTIVE.pop(jid, None)
            # Keep user cancellation authoritative even if completion raced it.
            current = read(d / 'job.json')
            if current['status'] == 'cancelled': j = current
            j.update(finished=now(), wall_seconds=time.perf_counter()-begin)
            dump(d / 'job.json', j)

def stop_process(proc):
    if os.name == 'nt':
        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True)
    else:
        try: os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError: pass
    proc.wait(timeout=15)

def run_jobs(ids):
    for jid in ids:
        execute(jid)


def enqueue(configs, batch_id=None):
    with LOCK:
        if any(j['status'] in ('queued', 'running') for j in jobs()):
            raise ValueError('已有实验正在运行，请完成或取消后再启动')
        records = []
        for c in configs:
            jid = uuid.uuid4().hex
            d = DATA / jid
            dump(d / 'config.json', c)
            record = dict(id=jid, created=now(), status='queued', config=c, origin='live')
            if batch_id:
                record['batch_id'] = batch_id
            dump(d / 'job.json', record)
            records.append(record)
        threading.Thread(target=run_jobs, args=([record['id'] for record in records],), daemon=True).start()
    return records


def create_comparison(body):
    if not isinstance(body, dict) or set(body) != {'config', 'baselines'}:
        raise ValueError('请提供实验配置和对比算法')
    config = validate_config(body['config'])
    model = config['algorithm']
    baselines = body['baselines']
    if (model not in BASELINES or not isinstance(baselines, list) or not baselines
            or any(method not in BASELINES[model] for method in baselines)
            or len(set(baselines)) != len(baselines)):
        raise ValueError('请为当前模型选择至少一个不同的基线')
    batch_id = uuid.uuid4().hex
    records = enqueue([config, *(validate_config(dict(config, algorithm=name, model=model))
                                 for name in baselines)], batch_id)
    return dict(id=batch_id, jobs=records)


def cancel_jobs(records):
    for record in records:
        record.update(status='cancelled', finished=now())
        dump(DATA / record['id'] / 'job.json', record)
    for record in records:
        if record['id'] in ACTIVE:
            stop_process(ACTIVE[record['id']])


class Handler(BaseHTTPRequestHandler):
    def send(self, value, status=200, mime='application/json; charset=utf-8', filename=None):
        body = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if filename: self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self): self.dispatch('GET')
    def do_POST(self): self.dispatch('POST')

    def dispatch(self, method):
        try:
            # Bind to loopback, reject cross-origin writes and DNS rebinding hosts.
            host = self.headers.get('Host', '')
            allowed = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
            allowed.update(v.strip() for v in os.environ.get('EDGE_ALLOWED_HOSTS', '').split(',') if v.strip())
            if host not in allowed:
                return self.send({'error': '仅支持本机访问'}, 403)
            if method == 'POST' and self.headers.get('Origin') not in (None, f'http://{host}'):
                return self.send({'error': '拒绝跨来源请求'}, 403)
            path = urlparse(self.path).path
            if path == '/health' and method == 'GET':
                return self.send({'status': 'ok'})
            if method == 'GET' and (path == '/original' or path.startswith('/original/')):
                archive = ROOT / 'web' / 'original'
                relative = path.removeprefix('/original').lstrip('/') or 'index.html'
                asset = (archive / relative).resolve()
                if not asset.is_relative_to(archive) or not asset.is_file():
                    return self.send({'error': '原始实验文件不存在'}, 404)
                types = {'.html': 'text/html', '.json': 'application/json', '.txt': 'text/plain',
                         '.png': 'image/png', '.pdf': 'application/pdf', '.csv': 'text/csv'}
                mime = types.get(asset.suffix.lower(), 'application/octet-stream')
                return self.send(asset.read_bytes(), mime=mime)
            body = None
            if method == 'POST':
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 20_000_000: raise ValueError('请求为空或超过20MB')
                body = json.loads(self.rfile.read(length))
            if path == '/api/research/comparison':
                if method == 'GET':
                    return self.send(research_api.batches(DATA.parent))
                if method == 'POST':
                    if body != {}:
                        raise ValueError('原实验配置已固定')
                    return self.send(research_api.start(DATA.parent), 202)
            if method == 'GET' and path.startswith('/api/research/comparison/'):
                parts = path.split('/')
                if len(parts) == 6 and parts[5] in research_api.SCENARIOS:
                    batch = research_api.status(DATA.parent, parts[4])
                    if parts[5] not in {row['scenario'] for row in batch['scenarios']}:
                        raise FileNotFoundError('场景结果尚未生成')
                    name = parts[5] + '_results.json'
                    return self.send((DATA.parent / batch['id'] / 'results' / 'comparison' / name).read_bytes(),
                                     mime='application/json', filename=name)
            if method == 'GET' and path in ('/', '/app.js', '/pareto-plot.js', '/style.css', '/comparison.html', '/comparison.js'):
                name = 'index.html' if path == '/' else path[1:]
                mime = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css'}[Path(name).suffix]
                return self.send((ROOT / 'web' / name).read_bytes(), mime=mime+'; charset=utf-8')
            if path == '/api/environment' and method == 'GET':
                return self.send(dict(scenarios=SCENARIOS, edge_benchmarks=EDGE_BENCHMARKS, comparison_baselines=BASELINES,
                                      python_implementations=['PFDM-CMOEA', 'Edge-FML'], python=sys.version.split()[0]))
            if path == '/api/comparison' and method == 'POST':
                return self.send(create_comparison(body), 202)
            if path == '/api/comparison/cancel' and method == 'POST':
                batch_id = body.get('id') if isinstance(body, dict) else None
                if not isinstance(batch_id, str) or not batch_id:
                    raise ValueError('缺少对比批次编号')
                with LOCK:
                    records = [j for j in jobs() if j.get('batch_id') == batch_id
                               and j['status'] in ('queued', 'running')]
                    cancel_jobs(records)
                return self.send({'cancelled': len(records)})
            if path == '/api/jobs':
                return self.send(jobs() if method == 'GET' else enqueue([validate_config(body)])[0])
            if path == '/api/import' and method == 'POST':
                if not isinstance(body, dict) or not isinstance(body.get('source'), str) or not body['source'].strip():
                    raise ValueError('必须填写历史结果来源')
                r = validate_result(body.get('result'))
                r['provenance'] = dict(kind='historical_import', source=body['source'], imported_at=now(),
                                       original_provenance=r.get('provenance'))
                jid = uuid.uuid4().hex
                dump(DATA / jid / 'result.json', r)
                j = dict(id=jid, status='succeeded', origin='historical_import', created=now(), config=r.get('config', {}), source=body['source'])
                dump(DATA / jid / 'job.json', j)
                return self.send(j)
            if path == '/api/compare' and method == 'POST':
                ids = body.get('ids', [])
                if not isinstance(ids, list) or not 2 <= len(ids) <= 10: raise ValueError('请选择2至10次实验')
                results = [validate_result(read(job_dir(i) / 'result.json')) for i in ids]
                if len({comparison_key(r) for r in results}) != 1:
                    raise ValueError('模型、场景、目标单位或HV评价口径不同，禁止直接比较')
                return self.send(dict(ids=ids, regions=[r['regions'] for r in results]))
            parts = path.strip('/').split('/')
            if len(parts) >= 3 and parts[:2] == ['api', 'jobs']:
                d = job_dir(parts[2])
                action = parts[3] if len(parts) == 4 else ''
                if method == 'GET':
                    if not action: return self.send(read(d / 'job.json'))
                    if action in ('result', 'export'):
                        return self.send(read(d / 'result.json'), filename='experiment.json' if action == 'export' else None)
                    if action == 'log': return self.send({'text': (d / 'run.log').read_text(encoding='utf-8', errors='replace')[-30000:] if (d / 'run.log').exists() else ''})
                    if action == 'csv':
                        r = read(d / 'result.json')
                        out = io.StringIO(newline='')
                        w = csv.writer(out)
                        w.writerow(['algorithm', 'model', 'region', 'solution', 'f1', 'f2', 'f3', 'feasible', 'decisions_json'])
                        for region in r['regions']:
                            for s in region['solutions']:
                                w.writerow([r['algorithm'], r['metadata']['model_id'], region['region_id'], s['id'], *s['objectives'], s['feasible'], json.dumps(s['decisions'])])
                        return self.send(out.getvalue().encode('utf-8-sig'), mime='text/csv; charset=utf-8', filename='solutions.csv')
                if method == 'POST' and action == 'cancel':
                    with LOCK:
                        j = read(d / 'job.json')
                        if j['status'] not in ('queued', 'running'): raise ValueError('该实验已结束')
                        cancel_jobs([j])
                    return self.send(j)
                if method == 'POST' and action == 'recommend':
                    r = read(d / 'result.json')
                    region = next((v for v in r['regions'] if str(v['region_id']) == str(body.get('region_id'))), None)
                    if region is None: raise ValueError('区域不存在')
                    return self.send(recommend(region['solutions'], body.get('weights', [])))
            self.send({'error': '接口不存在'}, 404)
        except FileNotFoundError:
            self.send({'error': '实验或结果尚不存在'}, 404)
        except (ValueError, TypeError, KeyError, StopIteration) as e:
            self.send({'error': str(e)}, 400)
        except Exception as e:
            self.send({'error': str(e)}, 500)

def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('--port', type=int, default=8765)
    p.add_argument('--host', default='127.0.0.1')
    a = p.parse_args()
    DATA.mkdir(exist_ok=True)
    for j in jobs():
        if j['status'] in ('queued', 'running'):
            j.update(status='interrupted', error='上次服务中断，请重新运行', finished=now())
            dump(DATA / j['id'] / 'job.json', j)
    server = ThreadingHTTPServer((a.host, a.port), Handler)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    print(f'Local: http://127.0.0.1:{a.port}', flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        for proc in list(ACTIVE.values()): stop_process(proc)
        server.server_close()

if __name__ == '__main__': main()
