"""Dynamic-threshold DE, nondominated selection and heterogeneity adaptation."""
import numpy as np
from .model import Solution, Evaluator, dissimilarity

def fronts(pop):
    if not pop:return []
    values=np.array([s.objectives for s in pop])
    dominates=np.all(values[:,None,:]<=values[None,:,:],axis=2)&np.any(values[:,None,:]<values[None,:,:],axis=2)
    count=dominates.sum(axis=0)
    remaining=np.ones(len(pop),dtype=bool)
    out=[]
    while remaining.any():
        idx=np.flatnonzero(remaining&(count==0))
        if not len(idx):raise RuntimeError('Invalid dominance graph')
        out.append(idx.tolist());remaining[idx]=False;count-=dominates[idx].sum(axis=0)
    return out

def crowding(pop,idx):
    scores=np.zeros(len(idx))
    if len(idx)<=2:return np.full(len(idx),np.inf)
    values=np.array([pop[i].objectives for i in idx])
    for j in range(3):
        order=np.argsort(values[:,j],kind='stable');span=np.ptp(values[:,j])
        if span<=1e-15:continue
        scores[order[[0,-1]]]=np.inf
        scores[order[1:-1]]+=(values[order[2:],j]-values[order[:-2],j])/span
    return scores

def diverse(pop,n):
    out=[]
    for idx in fronts(pop):
        order=np.argsort(-crowding(pop,idx),kind='stable')
        out.extend(pop[idx[j]] for j in order[:max(0,n-len(out))])
        if len(out)>=n:break
    return out

def nondominated(pop):
    valid=[s for s in pop if s.cv<=1e-8]
    if not valid:return []
    selected=[valid[i] for i in fronts(valid)[0]]
    unique={}
    for s in selected:
        key=(s.offload.tobytes(),s.cache.tobytes(),s.resource.tobytes(),s.security.tobytes())
        unique.setdefault(key,s)
    return list(unique.values())

class LocalOptimizer:
    def __init__(self,region,tasks,population,rng):
        self.evaluator=Evaluator(region,tasks);self.rng=rng;self.size=population
        self.population=[];self.archive=[];self.theta=2.
        for _ in range(population):
            s=Solution((rng.random(region.devices)>.7).astype(int),(rng.random(len(tasks))>.9).astype(int),
                       rng.uniform(.1,.5,len(tasks)),rng.integers(2,5,region.devices),region.region_id)
            self.population.append(self.evaluator.evaluate(s))
        # One deterministic domain-valid anchor. Under the preserved upstream
        # model local tasks have no deadline constraint, so this is feasible.
        # Explicit port change: avoids an empty startup front in tiny-budget demos.
        anchor=Solution(np.zeros(region.devices,dtype=int),np.zeros(len(tasks),dtype=int),
                        np.full(len(tasks),.1),np.ones(region.devices,dtype=int),region.region_id)
        self.population[0]=self.evaluator.evaluate(anchor)
        self.update_archive()

    def select(self,pop,theta):
        feasible=[s for s in pop if s.cv<=theta+1e-12]
        chosen=diverse(feasible,self.size)
        if len(chosen)<self.size:
            chosen+=sorted((s for s in pop if s.cv>theta+1e-12),key=lambda s:s.cv)[:self.size-len(chosen)]
        self.population=[s.copy() for s in chosen]
        self.update_archive()

    def update_archive(self):
        self.archive=[s.copy() for s in diverse(nondominated(self.archive+self.population),self.size)]

    def evolve(self,generations):
        ev,rng=self.evaluator,self.rng
        for gen in range(1,generations+1):
            load=np.mean([np.sum(ev.tasks.cycles[ev.types]*s.offload) for s in self.population])/(ev.region.compute_ghz*1e9)
            self.theta=max(0,2*(1-np.log(gen+1)/np.log(generations+1))*np.exp(-.8*load))
            offspring=[]
            for target in self.population:
                a,b,c=[self.population[int(j)] for j in rng.choice(len(self.population),3,replace=False)]
                resource=np.where(rng.random(len(target.resource))<.35,a.resource+.5*(b.resource-c.resource),target.resource)
                child=Solution(np.where(rng.random(len(target.offload))<.35,a.offload,target.offload),
                               np.where(rng.random(len(target.cache))<.35,c.cache,target.cache),np.clip(resource,.1,1),
                               np.where(rng.random(len(target.security))<.35,b.security,target.security),ev.region.region_id)
                offspring.append(ev.repair(child))
            self.select(self.population+offspring,self.theta)

def adapt(external,source,target,tasks):
    ev=Evaluator(target,tasks)
    k=np.arange(target.devices)%len(external.offload)
    t=np.arange(len(tasks))%len(external.resource)
    ratio=np.clip(target.compute_ghz/source.compute_ghz,.8,1.4)
    resource=np.clip(external.resource[t]*ratio,.1,1)
    util=min(1,float(tasks.data_mb.sum()/target.cache_mb));margin=.85+.1*(1-util)
    cache=external.cache[t]*(tasks.data_mb<=target.cache_mb*margin)
    security=external.security[k].copy()
    required=tasks.security[ev.types]
    extra=((required>=3)|(dissimilarity(source,target)>.5)).astype(int)
    security=np.where(external.offload[k],np.maximum(security,required+extra),1)
    s=Solution(external.offload[k].copy(),cache.astype(int),resource,np.clip(security,1,4).astype(int),target.region_id)
    repaired=ev.repair(s,deadline=True)
    return repaired if repaired.cv<=1e-8 else None

def hypervolume(points,reference):
    """Exact union of 3D minimization boxes; no sampling or front-size guard."""
    p=np.asarray(points,dtype=float).reshape(-1,3);ref=np.asarray(reference,dtype=float)
    if not np.isfinite(p).all() or not np.isfinite(ref).all():raise ValueError('Non-finite HV input')
    p=p[np.all(p<ref,axis=1)]
    if not len(p):return 0.
    total=0.
    xs=np.unique(np.r_[p[:,0],ref[0]])
    for left,right in zip(xs[:-1],xs[1:]):
        active=p[p[:,0]<=left][:,1:]
        ys=np.unique(np.r_[active[:,0],ref[1]])
        area=0.
        for bottom,top in zip(ys[:-1],ys[1:]):
            z=active[active[:,0]<=bottom,1]
            if len(z):area+=(top-bottom)*(ref[2]-z.min())
        total+=(right-left)*area
    return float(total)
