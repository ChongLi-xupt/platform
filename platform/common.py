"""Shared, versioned platform contract. No algorithm imports in the web process."""
import hashlib
import json
import math
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
_IO_LOCK = threading.RLock()
EDGE_BENCHMARKS = {
    'benchmark_small': 5, 'benchmark_medium': 10,
    'benchmark_large': 20, 'benchmark_heterogeneous': 10,
}
SCENARIOS = {
    'PFDM-CMOEA': ['small_low', 'medium', 'high_heterogeneity', 'deadline_tight', 'security_sensitive'],
    'Edge-FML': [*EDGE_BENCHMARKS, 'homogeneous', 'moderate', 'heterogeneous'],
}

PAPER_BASELINES = ['MOPSO-CD', 'DRLOS-EMCMO', 'IMTCMO', 'IMTCMO-BS', 'MTDMS']
BASELINES = {model: PAPER_BASELINES for model in SCENARIOS}
METHOD_MODELS = {**dict.fromkeys(PAPER_BASELINES, 'PFDM-CMOEA'), 'PFDM-CMOEA': 'PFDM-CMOEA',
                 'Edge-FML': 'Edge-FML', 'Edge-FML-Independent': 'Edge-FML'}

def dump(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    with _IO_LOCK:
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
        tmp.replace(path)

def read(path):
    with _IO_LOCK:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()

def validate_config(c):
    if not isinstance(c, dict):
        raise ValueError('配置必须是对象')
    allowed = {'algorithm', 'model', 'scenario', 'seed', 'scenario_seed', 'population', 'generations', 'rounds', 'regions', 'implementation'}
    if set(c) - allowed:
        raise ValueError('存在未知配置字段')
    a = c.get('algorithm', 'PFDM-CMOEA')
    if not isinstance(a, str) or a not in METHOD_MODELS:
        raise ValueError('未知算法')
    model = c.get('model', METHOD_MODELS[a])
    if not isinstance(model, str) or model not in SCENARIOS or (
            a not in PAPER_BASELINES and model != METHOD_MODELS[a]):
        raise ValueError('算法与模型不匹配')
    defaults = dict(algorithm=a, implementation='python', scenario='medium' if model == 'PFDM-CMOEA' else 'moderate', seed=42,
                    scenario_seed=123, population=20, generations=5, rounds=2, regions=6)
    defaults.update(c)
    if defaults['implementation'] != 'python':
        raise ValueError('当前系统仅支持 Python 实现')
    if defaults['scenario'] not in SCENARIOS[model]:
        raise ValueError('算法与场景不匹配')
    if defaults['scenario'] in EDGE_BENCHMARKS:
        defaults.update(regions=EDGE_BENCHMARKS[defaults['scenario']], population=50,
                        generations=20, rounds=5, scenario_seed=0)
    for key, lo, hi in [('seed', 0, 2147483647), ('scenario_seed', 0, 2147483647),
                         ('population', 10, 200), ('generations', 1, 500), ('rounds', 1, 100), ('regions', 2, 30)]:
        v = defaults[key]
        if type(v) is not int or not lo <= v <= hi:
            raise ValueError(f'{key} 必须是 {lo} 至 {hi} 的整数')
    return defaults

def validate_result(r):
    if not isinstance(r, dict) or r.get('schema_version') != 1:
        raise ValueError('仅支持 schema_version=1 的平台结果，请先使用适配器转换历史文件')
    if r.get('algorithm') not in METHOD_MODELS:
        raise ValueError('未知结果算法')
    m = r.get('metadata', {})
    for k in ['algorithm_version', 'model_id', 'scenario_hash', 'objectives', 'reference_points', 'hv_policy']:
        if k not in m:
            raise ValueError(f'缺少结果元数据 {k}')
    if len(m['objectives']) != 3 or any(not isinstance(o, dict) or not o.get('name') or not o.get('unit') for o in m['objectives']):
        raise ValueError('必须提供三个目标及其单位口径')
    if not isinstance(r.get('regions'), list):
        raise ValueError('regions 必须为数组')
    for region in r['regions']:
        if 'region_id' not in region or not isinstance(region.get('solutions'), list):
            raise ValueError('区域缺少编号或解集')
        for s in region['solutions']:
            if len(s.get('objectives', [])) != 3 or any(type(v) not in (int, float) or not math.isfinite(v) for v in s['objectives']):
                raise ValueError('目标值必须为三个有限数值')
            if type(s.get('feasible')) is not bool or not isinstance(s.get('decisions'), dict) or not s.get('id'):
                raise ValueError('解缺少可行性、编号或决策变量')
    # Also reject NaN/Infinity anywhere in provenance or decisions.
    json.dumps(r, allow_nan=False)
    return r

def recommend(solutions, weights):
    if len(weights) != 3 or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in weights) or sum(weights) <= 0:
        raise ValueError('三个偏好权重必须非负且总和大于零')
    feasible = [s for s in solutions if s['feasible']]
    if not feasible:
        return None
    lo = [min(s['objectives'][i] for s in feasible) for i in range(3)]
    hi = [max(s['objectives'][i] for s in feasible) for i in range(3)]
    def score(s):
        return sum(weights[i] / sum(weights) * (s['objectives'][i] - lo[i]) / (hi[i] - lo[i] or 1) for i in range(3))
    best = min(feasible, key=score)
    return dict(solution=best, score=score(best), weights=weights, normalization={'min': lo, 'max': hi},
                policy='当前区域可行解集 min-max 归一化后的加权和最小值；仅作偏好辅助选择')

def comparison_key(r):
    m = r['metadata']
    return digest({k: m.get(k) for k in ['model_id', 'scenario_hash', 'objectives', 'reference_points', 'normalization_bounds', 'hv_policy', 'front_policy', 'feasibility']})
