"""One isolated process per experiment; preserves upstream RNG and source code."""
import argparse
import dataclasses
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from common import ROOT, METHOD_MODELS, digest, dump, read, validate_config, validate_result
from evaluation import FRONT_POLICY, HV_POLICY, evaluate_region

def version(repo):
    if (repo / '.git').exists():
        return subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    return read(ROOT / 'versions.json')['PFDM-CMOEA']

def run_pfdm(c):
    import numpy as np
    repo = ROOT.parent
    sys.path.insert(0, str(repo / 'core'))
    import my_pfdm_cmoea3 as native
    def plain(x):
        if isinstance(x, np.ndarray): return x.tolist()
        if isinstance(x, np.generic): return x.item()
        if isinstance(x, dict): return {str(k): plain(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)): return [plain(v) for v in x]
        return x
    configs = getattr(native.ScenarioFactory, c['scenario'])(seed=c['scenario_seed'])
    scenario = plain([dataclasses.asdict(cfg) for cfg in configs])
    native.set_seed(c['seed'])
    primary = c['algorithm'] == 'PFDM-CMOEA'
    if primary:
        algo = native.PFDM_CMOEA_PlusPlus(configs, pop_size=c['population'], max_generations=c['generations'],
                                        total_membrane_capacity=c['population'], verbose=True, print_interval=1)
        source = repo / 'core/my_pfdm_cmoea3.py'
    else:
        from comparison_algorithms import create_algorithm
        algo = create_algorithm(c['algorithm'], configs, c['population'], c['generations'], verbose=True)
        source = repo / 'core/comparison_algorithms.py'
    start = time.perf_counter()
    algo.run()
    elapsed = time.perf_counter() - start
    refs = native.build_prior_reference_points(configs)
    regions = []
    populations = algo.populations if primary else algo.results
    for rid, pop in populations.items():
        feasible = [s for s in pop if s.is_feasible and s.objectives is not None and native.finite_array(s.objectives)]
        front = native.fast_nondominated_filter(feasible)
        solutions = []
        for i, s in enumerate(front):
            solutions.append(dict(id=f'{rid}-{i}', objectives=plain(s.objectives), feasible=bool(s.is_feasible),
                violation=float(s.constraint_violation), critical_security_violation=float(s.critical_sec_violation),
                decisions=plain(dict(offload_decisions=s.offload_decisions, cpu_allocation=s.cpu_allocation,
                                     bandwidth_allocation=s.bandwidth_allocation))))
        regions.append(dict(region_id=rid, solutions=solutions,
            metrics=evaluate_region(len(pop), sum(s.is_feasible for s in pop),
                                    [s.objectives for s in front], refs[rid]),
            history=plain(algo.history[rid]) if primary else {}))
    return dict(schema_version=1, algorithm=c['algorithm'], config=c, algorithm_seconds=elapsed, scenario=scenario,
        metadata=dict(algorithm_version=version(repo), source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            model_id='pfdm-native-resource-proxy-v1', scenario_hash=digest(scenario),
            objectives=[dict(name='加权总时延', unit='原生模型时间单位'), dict(name='资源消耗代理', unit='未物理标定'),
                        dict(name='加权安全失配', unit='无量纲')], reference_points=plain(refs),
            normalization_bounds={str(rid): [[0, 0, 0], ref.tolist()] for rid, ref in refs.items()},
            hv_policy=HV_POLICY, front_policy=FRONT_POLICY,
            history_hv_policy='upstream PFDM search-time metric',
            feasibility='C1唯一指派+C2 CPU+C3带宽+C4截止期; sum violation <=1e-8; security is soft',
            runtime=dict(python=sys.version, numpy=np.__version__)), regions=regions)

def main():
    p = argparse.ArgumentParser()
    p.add_argument('directory', type=Path)
    a = p.parse_args()
    c = validate_config(read(a.directory / 'config.json'))
    start = time.perf_counter()
    if c.get('model', METHOD_MODELS[c['algorithm']]) == 'PFDM-CMOEA':
        r = run_pfdm(c)
    else:  # Edge-FML，始终使用 Python 实现
        from edge_fml.runner import run
        r = run(c)
    r['worker_seconds'] = time.perf_counter() - start
    r['provenance'] = {'kind': 'live', 'config_sha256': digest(c)}
    validate_result(r)
    dump(a.directory / 'result.json', r)

if __name__ == '__main__': main()
