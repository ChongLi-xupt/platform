"""Regional model and evaluator translated from the upstream implementation."""
from dataclasses import dataclass, asdict
import numpy as np

@dataclass
class Region:
    region_id: int
    compute_ghz: float
    cache_mb: float
    devices: int
    bandwidth_mbps: float
    latency_ms: float
    risk: float

@dataclass
class Tasks:
    data_mb: np.ndarray
    cycles: np.ndarray
    deadline_s: np.ndarray
    security: np.ndarray
    priority: np.ndarray
    access_frequency: np.ndarray

    def __len__(self): return len(self.data_mb)

@dataclass
class Solution:
    offload: np.ndarray
    cache: np.ndarray
    resource: np.ndarray
    security: np.ndarray
    source: int
    objectives: np.ndarray = None
    violations: np.ndarray = None
    cv: float = float('inf')

    def copy(self):
        return Solution(self.offload.copy(), self.cache.copy(), self.resource.copy(), self.security.copy(), self.source,
                        None if self.objectives is None else self.objectives.copy(),
                        None if self.violations is None else self.violations.copy(), self.cv)

    def decisions(self):
        return dict(x_offload=self.offload.tolist(), y_cache=self.cache.tolist(),
                    f_resource=self.resource.tolist(), z_security=self.security.tolist())

def generate_scenario(count, kind, seed):
    ranges = {
        'homogeneous': [(2,2.5),(50,80),(40,50),(80,100),(15,25),(.2,.4)],
        'moderate': [(1.5,3),(40,100),(30,60),(50,120),(10,40),(.1,.6)],
        'heterogeneous': [(1,4),(20,150),(20,100),(20,150),(10,100),(.1,.9)]}
    if kind not in ranges or not 2 <= count <= 30: raise ValueError('Invalid Edge-FML scenario')
    rng = np.random.default_rng(seed)
    regions, tasks = [], []
    # Generate regions first, as in SimulationDataGenerator.m. RNG streams differ.
    for i in range(count):
        r=ranges[kind]
        regions.append(Region(i+1,float(rng.uniform(*r[0])),float(rng.uniform(*r[1])),int(rng.integers(r[2][0],r[2][1]+1)),
                              float(rng.uniform(*r[3])),float(rng.uniform(*r[4])),float(rng.uniform(*r[5]))))
    for _ in regions:
        tasks.append(Tasks(rng.uniform(1,20,20),rng.uniform(.5e9,5e9,20),rng.uniform(1.5,9,20),
                           rng.integers(1,5,20),rng.integers(1,6,20),rng.uniform(1,100,20)))
    return regions,tasks

def snapshot(regions, tasks):
    return [dict(region=asdict(r), tasks={k:v.tolist() for k,v in asdict(t).items()}) for r,t in zip(regions,tasks)]

def dissimilarity(a,b):
    x=np.array([a.compute_ghz,a.cache_mb,a.devices,a.bandwidth_mbps])
    y=np.array([b.compute_ghz,b.cache_mb,b.devices,b.bandwidth_mbps])
    return float(np.mean(np.abs(x-y)/(x+y)))

class Evaluator:
    costs=np.array([.05,.12,.25,.45])

    def __init__(self,region,tasks):
        self.region,self.tasks=region,tasks
        self.types=np.arange(region.devices)%len(tasks)

    def evaluate(self,s):
        r,t,i=self.region,self.tasks,self.types
        if s.offload.shape!=(r.devices,) or s.security.shape!=(r.devices,) or s.cache.shape!=(len(t),) or s.resource.shape!=(len(t),):
            raise ValueError('Solution dimensions do not match region')
        if (not np.all(np.isin(s.offload,[0,1])) or not np.all(np.isin(s.cache,[0,1])) or
            not np.all(np.isin(s.security,[1,2,3,4])) or not np.isfinite(s.resource).all() or
            np.any(s.resource < .1) or np.any(s.resource > 1)):
            raise ValueError('Solution outside variable domain')
        off=s.offload.astype(bool)
        cpu=s.resource[i]*r.compute_ghz*1e9
        tx=t.data_mb[i]*8/r.bandwidth_mbps
        edge=t.cycles[i]/cpu
        overhead=1+self.costs[s.security.astype(int)-1]
        remote=tx+edge*overhead
        local_cpu=.2*r.compute_ghz*1e9
        local=t.cycles[i]/local_cpu
        delay=np.where(off,remote,local)
        energy=np.where(off,.5*tx+1e-28*cpu**2*t.cycles[i]*overhead,1e-28*local_cpu**2*t.cycles[i])
        risk=np.where(off,t.data_mb[i]*(5-s.security)/4,0)
        # Preserve upstream: resource capacity is T (not 1), local deadlines are not checked,
        # cache and propagation latency do not change objective values.
        violations=np.array([max(0,float(s.resource.sum()-len(t))),max(0,float(np.dot(s.cache,t.data_mb)-r.cache_mb)),
                             max(0,float(np.max((remote-t.deadline_s[i])[off],initial=0))),
                             max(0,float(np.max((t.security[i]-s.security)[off],initial=0)))])
        s.objectives=np.array([delay.sum(),energy.sum(),risk.sum()])
        s.violations=violations
        s.cv=float(violations.sum())
        s.source=r.region_id
        return s

    def repair(self,s,deadline=False):
        s=s.copy()
        s.resource=np.clip(s.resource,.1,1)
        i=self.types
        off=s.offload.astype(bool)
        s.security=np.clip(np.maximum(s.security,np.where(off,self.tasks.security[i],1)),1,4).astype(int)
        # Upstream offspring repair drops largest cache entries first.
        used=float(np.dot(s.cache,self.tasks.data_mb))
        for j in np.argsort(-self.tasks.data_mb):
            if used<=self.region.cache_mb: break
            if s.cache[j]: s.cache[j]=0;used-=self.tasks.data_mb[j]
        if deadline:
            for _ in range(20):
                self.evaluate(s)
                if s.violations[2]<=1e-8:break
                s.resource[np.unique(i[off])]=np.minimum(1,s.resource[np.unique(i[off])]*1.1)
        return self.evaluate(s)

    def reference_point(self):
        r,t,i=self.region,self.tasks,self.types
        tx=t.data_mb[i]*8/r.bandwidth_mbps
        max_delay=np.maximum(tx+t.cycles[i]/(.1*r.compute_ghz*1e9)*1.45,t.cycles[i]/(.2*r.compute_ghz*1e9))
        max_energy=.5*tx+1e-28*(r.compute_ghz*1e9)**2*t.cycles[i]*1.45
        return np.array([max_delay.sum(),max_energy.sum(),t.data_mb[i].sum()])*1.1+1e-12
