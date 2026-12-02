"""Spectral clusters and exact-integer Shamir summary aggregation simulation."""
import random
import numpy as np
from .model import dissimilarity

PRIME=2**61-1
SCALE=1_000_000

def split_secret(values,participants,threshold,rng):
    if not 1<=threshold<=participants:raise ValueError('Invalid threshold')
    if any(type(v) is not int or not 0<=v<PRIME for v in values):raise ValueError('Secret outside field')
    coefficients=[[v]+[rng.randrange(PRIME) for _ in range(threshold-1)] for v in values]
    shares=[]
    for x in range(1,participants+1):
        row=[]
        for coeff in coefficients:
            y=0
            for a in reversed(coeff):y=(y*x+a)%PRIME
            row.append(y)
        shares.append((x,row))
    return shares

def recover_secret(shares,threshold):
    if len(shares)<threshold or threshold<1:raise ValueError('Insufficient shares')
    selected=shares[:threshold];xs=[x for x,_ in selected]
    if len(set(xs))!=len(xs) or any(not 1<=x<PRIME for x in xs):raise ValueError('Invalid share identifiers')
    dimension=len(selected[0][1]);out=[0]*dimension
    for i,(x,values) in enumerate(selected):
        if len(values)!=dimension:raise ValueError('Share dimension mismatch')
        numerator=denominator=1
        for j,(other,_) in enumerate(selected):
            if i!=j:numerator=numerator*(-other)%PRIME;denominator=denominator*(x-other)%PRIME
        factor=numerator*pow(denominator,-1,PRIME)%PRIME
        for k,y in enumerate(values):out[k]=(out[k]+y*factor)%PRIME
    return out

def aggregate_summaries(summaries,risk,rng):
    n=len(summaries)
    if not n:return np.zeros(4),dict(threshold=0,participants=0,share_payload_bytes=0)
    low,high=min(risk),max(risk)
    normalized=(np.mean(risk)-low)/(high-low) if high>low else 0.
    threshold=max(1,min(n,int(np.ceil((.5+.4*normalized)*n))))
    encoded=[[int(round(float(v)*SCALE)) for v in row] for row in summaries]
    if any(sum(row[k] for row in encoded)>=PRIME for k in range(4)):
        raise ValueError('Summary sum exceeds field; cannot decode safely')
    packets=[split_secret(row,n,threshold,rng) for row in encoded]
    combined=[(x+1,[sum(sender[x][1][k] for sender in packets)%PRIME for k in range(4)]) for x in range(n)]
    recovered=recover_secret(combined,threshold)
    mean=np.array(recovered,dtype=float)/SCALE/n
    # Field elements encoded as uint64, identifiers as uint32: modeled payload only.
    return mean,dict(threshold=threshold,participants=n,share_payload_bytes=n*n*(4+4*8),
                     recovered_mean=mean.tolist(),quantization_scale=SCALE,
                     mode='deterministic single-process protocol simulation; summaries only; not production cryptography')

def clusters_for(regions,rng):
    n=len(regions)
    d=np.array([[dissimilarity(a,b) for b in regions] for a in regions])
    if n<=2:return [[i] for i in range(n)],d
    positive=d[d>1e-14]
    if not len(positive):return [list(range(n))],d
    sigma=float(np.median(positive))
    a=np.exp(-d*d/(2*sigma*sigma));degree=a.sum(axis=1)
    lap=np.eye(n)-a/np.sqrt(degree[:,None]*degree[None,:])
    eigen,vectors=np.linalg.eigh(lap)
    maximum=min(n,min(10,max(2,n//5)))
    k=max(2,min(maximum,int(np.argmax(np.diff(eigen[:maximum+1])))+1))
    features=vectors[:,:k]
    for j in range(k):
        if features[np.argmax(np.abs(features[:,j])),j]<0:features[:,j]*=-1
    features/=np.maximum(np.linalg.norm(features,axis=1,keepdims=True),1e-12)
    best=None
    for _ in range(5):
        centers=features[rng.choice(n,k,replace=False)].copy()
        old=None
        for _ in range(100):
            distances=((features[:,None,:]-centers[None,:,:])**2).sum(axis=2)
            labels=distances.argmin(axis=1)
            if old is not None and np.array_equal(labels,old):break
            old=labels.copy()
            for j in range(k):
                members=features[labels==j]
                centers[j]=members.mean(axis=0) if len(members) else features[np.argmax(distances.min(axis=1))]
        error=float(((features-centers[labels])**2).sum())
        if best is None or error<best[0]:best=error,labels.copy()
    groups=[np.flatnonzero(best[1]==j).tolist() for j in range(k) if np.any(best[1]==j)]
    while len(groups)>2:
        options=[(float(d[np.ix_(g,h)].mean()),i,j) for i,g in enumerate(groups) for j,h in enumerate(groups) if i<j]
        distance,i,j=min(options)
        small=next((i for i,g in enumerate(groups) if len(g)<3),None)
        if small is not None:
            i=small;j=min((j for j in range(len(groups)) if j!=i),key=lambda j:d[np.ix_(groups[i],groups[j])].mean())
        elif distance>=.25:break
        groups[i].extend(groups[j]);groups.pop(j)
    return groups,d
