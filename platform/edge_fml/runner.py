"""Four-stage Edge-FML Python coordinator and platform adapter."""
import hashlib
import json
import random
import sys
import time
from pathlib import Path
import numpy as np
from . import __version__
from .model import generate_scenario, snapshot
from .evolution import LocalOptimizer, adapt, diverse, nondominated
from .baselines import BASELINE_OPTIMIZERS
from .federation import aggregate_summaries, clusters_for

def fingerprint():
    h=hashlib.sha256()
    for p in sorted(Path(__file__).parent.glob('*.py')):h.update(p.name.encode());h.update(p.read_bytes())
    return h.hexdigest()

def payload_bytes(solutions):
    return len(json.dumps([dict(source=s.source,decisions=s.decisions(),objectives=s.objectives.tolist()) for s in solutions],
                          separators=(',',':')).encode())

def round_robin(pools,limit):
    """Never interpret objective values of different regions as one Pareto front."""
    output=[]
    for i in range(max(map(len,pools),default=0)):
        for pool in pools:
            if i<len(pool):output.append(pool[i].copy())
            if len(output)>=limit:return output
    return output

def run(config):
    from common import EDGE_BENCHMARKS, ROOT, digest, read
    from evaluation import FRONT_POLICY, HV_POLICY, evaluate_region
    from .model import Region, Tasks

    begin=time.perf_counter()
    dataset = None
    elite_limit = 10
    if config['scenario'] in EDGE_BENCHMARKS:
        directory = ROOT / 'web' / 'original' / 'edge-benchmarks'
        name = config['scenario']
        dataset = read(directory / 'manifest.json')[name]
        payload = (directory / (name + '.json')).read_bytes()
        if hashlib.sha256(payload).hexdigest() != dataset['json_sha256']:
            raise ValueError('基准数据校验失败')
        entries = json.loads(payload)
        regions, tasks = [], []
        for entry in entries:
            region = entry['region']
            regions.append(Region(**{**region, 'region_id': int(region['region_id']),
                                     'devices': int(region['devices'])}))
            tasks.append(Tasks(**{key: np.asarray(values, dtype=int if key in ('security', 'priority') else float)
                                  for key, values in entry['tasks'].items()}))
        elite_limit = 5
    else:
        regions,tasks=generate_scenario(config['regions'],config['scenario'],config['scenario_seed'])
    scenario=snapshot(regions,tasks)
    streams=np.random.SeedSequence(config['seed']).spawn(len(regions)+1)
    method = config['algorithm']
    independent = method != 'Edge-FML'
    groups = ([[i] for i in range(len(regions))] if independent
              else clusters_for(regions, np.random.default_rng(streams[0]))[0])
    optimizer_class = BASELINE_OPTIMIZERS.get(method, LocalOptimizer)
    optimizers = [optimizer_class(r, t, config['population'], np.random.default_rng(streams[i+1]))
                  for i, (r, t) in enumerate(zip(regions,tasks))]
    share_rng=random.Random(config['seed'] ^ 0x5EED1234)
    lookup={r.region_id:i for i,r in enumerate(regions)}
    trace=[];communication=0
    history=[dict(feasible_ratio=[],front_size=[],hv=[],threshold=[]) for _ in regions]
    for round_index in range(config['rounds']):
        print(f'Round {round_index+1}/{config["rounds"]}: local evolution',flush=True)
        for optimizer in optimizers:optimizer.evolve(config['generations'])
        if independent:
            for i, optimizer in enumerate(optimizers):
                front = nondominated(optimizer.population)
                metrics = evaluate_region(len(optimizer.population),
                                          sum(s.cv <= 1e-8 for s in optimizer.population),
                                          [s.objectives for s in front], optimizer.evaluator.reference_point())
                history[i]['feasible_ratio'].append(metrics['feasible_ratio'])
                history[i]['hv'].append(metrics['hv'])
                history[i]['front_size'].append(len(front))
                history[i]['threshold'].append(optimizer.theta)
            continue
        print('  cluster exchange and summary aggregation',flush=True)
        region_pools=[diverse(o.archive,elite_limit) for o in optimizers]
        cluster_pools=[];summaries=[]
        intra_bytes=0
        for group in groups:
            pool=round_robin([region_pools[i] for i in group],elite_limit)
            cluster_pools.append(pool)
            intra_bytes+=payload_bytes(pool)*max(len(group)-1,0)
            rows=[np.mean([s.violations for s in optimizers[i].population],axis=0) for i in group]
            v=np.mean(rows,axis=0);v[np.abs(v)<=.05*.99**round_index]=0
            summaries.append(v.tolist())
        risks=[float(np.mean([regions[i].risk for i in group])) for group in groups]
        aggregate,sharing=aggregate_summaries(summaries,risks,share_rng)
        global_elites=round_robin(cluster_pools,elite_limit)
        inter_bytes=payload_bytes(global_elites)*len(groups)+sharing['share_payload_bytes']
        print('  source-aware local integration',flush=True)
        accepted=attempted=0
        for target_index,optimizer in enumerate(optimizers):
            group=next(g for g in groups if target_index in g)
            # Local cluster pool + global pool, snapshots avoid order-dependent exchange.
            incoming=round_robin([region_pools[i] for i in group if i!=target_index],elite_limit)+global_elites
            candidates=[]
            for s in incoming:
                if s.source==regions[target_index].region_id:continue
                attempted+=1
                converted=adapt(s,regions[lookup[s.source]],regions[target_index],tasks[target_index])
                if converted is not None:candidates.append(converted);accepted+=1
            optimizer.select(optimizer.population+candidates,0.)
            front=nondominated(optimizer.population)
            ref=optimizer.evaluator.reference_point()
            metrics = evaluate_region(len(optimizer.population),
                                      sum(s.cv <= 1e-8 for s in optimizer.population),
                                      [s.objectives for s in front], ref)
            history[target_index]['feasible_ratio'].append(metrics['feasible_ratio'])
            history[target_index]['front_size'].append(len(front));history[target_index]['hv'].append(metrics['hv'])
            history[target_index]['threshold'].append(optimizer.theta)
        communication+=intra_bytes+inter_bytes
        trace.append(dict(round=round_index+1,adaptation_attempts=attempted,adaptation_accepted=accepted,
                          aggregate_violations=aggregate.tolist(),sharing=sharing,
                          intra_payload_bytes=intra_bytes,inter_payload_bytes=inter_bytes,
                          exchanged_sources=sorted({s.source for s in global_elites})))
        print(f'  adapted {accepted}/{attempted}; modeled payload={communication} bytes',flush=True)
    output=[];refs={}
    for i,optimizer in enumerate(optimizers):
        rid=regions[i].region_id;ref=optimizer.evaluator.reference_point();refs[str(rid)]=ref.tolist()
        front=nondominated(optimizer.population)
        output.append(dict(region_id=rid,metrics=dict(population_size=len(optimizer.population),
            feasible_ratio=history[i]['feasible_ratio'][-1],hv=history[i]['hv'][-1]),history=history[i],
            solutions=[dict(id=f'{rid}-{j}',objectives=s.objectives.tolist(),feasible=s.cv<=1e-8,
                            violation=s.cv,decisions=s.decisions()) for j,s in enumerate(front)]))
    return dict(schema_version=1,algorithm=config['algorithm'],config=config,scenario=scenario,
        algorithm_seconds=time.perf_counter()-begin,regions=output,
        communication_bytes=communication,round_trace=trace,clusters=[[regions[i].region_id for i in g] for g in groups],
        metadata=dict(algorithm_version='edge-fml-python-'+__version__,source_sha256=fingerprint(),
            implementation='python-numpy',
            algorithm_variant=('Edge-FML model-specific Python baseline' if method in BASELINE_OPTIMIZERS
                               else method),
            model_id='edge-fml-python-native-objectives-v1',scenario_hash=digest(scenario),
            benchmark_source=dataset, elite_limit=elite_limit,
            objectives=[dict(name='累计设备时延',unit='s，仿真'),dict(name='能量模型值',unit='J，仿真非实测'),
                        dict(name='数据量加权安全风险',unit='模型风险量')],reference_points=refs,
            normalization_bounds={rid:[list(np.zeros(3)),ref] for rid,ref in refs.items()},
            hv_policy=HV_POLICY, front_policy=FRONT_POLICY,
            feasibility='upstream g1=sum(f)-T; g2=cache-capacity; g3=offloaded deadlines only; g4=offloaded security; CV<=1e-8',
            privacy=('independent regional search; no exchange' if independent else
                     'integer Shamir constraint-summary simulation only; elites visible; seeded RNG; not production cryptography'),
            known_model_limits=['cache does not change objectives','resource bound is T, not shared unit capacity',
                                'propagation latency unused','local execution deadline not constrained'],
            runtime=dict(python=sys.version,numpy=np.__version__)))
