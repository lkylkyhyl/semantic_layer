"""Tiny exhaustive references, no production solver or physical data."""
from itertools import product
from random import Random
from collections import Counter
if __package__:
    from .reference import Factor, ZERO, witness_cegis
else:
    from reference import Factor, ZERO, witness_cegis

def compare_search(seed):
    rng=Random(seed)
    domains=[range(3)]+[range(2)]*5
    H=list(product(*domains))
    def factor():
        indices=sorted(rng.sample(range(6),rng.randrange(1,4)))
        return tuple((i,rng.choice(domains[i])) for i in indices)
    def holds(a,f):
        return all(a[i]==v for i,v in f)
    static, latent = [factor() for _ in range(2)], [factor() for _ in range(7)]
    evidence=[[factor() for _ in range(3)] for _ in range(3)]
    def u(a):
        return tuple(sum(holds(a,f) for f in family) for family in evidence)
    def rank(a):
        return u(a)+(a[0],-sum(a),tuple(-i for i in a))
    legal=[a for a in H if not any(holds(a,f) for f in static)]
    valid=[a for a in legal if not any(holds(a,f) for f in latent)]
    cuts=[]
    def verified(condition):
        while True:
            space=(a for a in legal if condition(a) and not any(holds(a,f) for f in cuts))
            h=max(space,key=rank,default=None)
            if h is None or h in valid:
                return h
            f=next(f for f in latent if holds(h,f))
            core=list(enumerate(h))
            for lit in tuple(core):
                rest=[l for l in core if l!=lit]
                if all(holds(a,f) for a in legal if holds(a,rest)):
                    core=rest
            assert holds(h,core) and all(not holds(a,core) for a in valid)
            for lit in core:
                assert any(not holds(a,f) for a in legal if holds(a,[l for l in core if l!=lit]))
            cuts.append(core)
    h=verified(lambda a:True)
    assert h==max(valid,key=rank,default=None)
    ds=dict(enumerate(domains))
    def table(f,index=None):
        ks=tuple(i for i,v in f)
        rows={}
        for vs in product(*(ds[i] for i in ks)):
            yes=holds(dict(zip(ks,vs)),f)
            if index is None and yes: continue
            v=list(ZERO)
            if index is not None:
                v[index]=int(yes)
            rows[vs]=tuple(v)
        return Factor(ks,rows)
    fs=[table(f) for f in static]
    fs.extend(table(f,j) for j,items in enumerate(evidence) for f in items)
    fs.extend(Factor((i,),{(v,):(0,0,0,0,v if i==0 else 0,-v) for v in ds[i]}) for i in ds)
    sep=lambda a: next((f for f in latent if holds(a,f)),None)
    scopes=[tuple(i for i,_ in f) for f in latent]
    res=witness_cegis(ds,fs,sep,scopes,limit=3)
    if h is None:
        assert res is None
        return 0
    assert tuple(res[1][i] for i in ds)==h
    base=len(cuts)
    for i in range(len(h)):
        alt=verified(lambda a: a[i]!=h[i] and u(a)==u(h))
        forced=all(a[i]==h[i] for a in valid if u(a)==u(h))
        assert forced==(alt is None)==(res[2][i] is None)
    return len(cuts)-base

def compare_masks(seed):
    rng=Random(seed)
    d=1+seed%8
    size=1<<d
    # Repeated fact signatures, non-unique business IDs, SQL UNKNOWN.
    facts=[rng.randrange(6) for _ in range(20)]
    targets=[(i%4,i) for i in range(15)]
    truth={g:[[rng.choice((True,False,None)) for _ in range(d)] for y in targets] for g in set(facts)}
    for g,weight in Counter(facts).items():
        hist=Counter()
        ids={}
        for y,row in zip(targets,truth[g]):
            m=sum(1<<i for i,b in enumerate(row) if b is not True)
            hist[m]+=1
            ids.setdefault(m,[]).append(y)
        z=[hist[i] for i in range(size)]
        for j in range(d):
            for i in range(size):
                if i>>j&1:
                    z[i]+=z[i^(1<<j)]
        for s in range(size):
            ref=[y for y,row in zip(targets,truth[g]) if all(row[i] is True for i in range(d) if s>>i&1)]
            sparse=[y for m,ys in ids.items() if m&s==0 for y in ys]
            assert Counter(ref)==Counter(sparse)
            assert z[(size-1)^s]*weight==sum(len(ref) for x in facts if x==g)

if __name__=="__main__":
    n=128
    secondary=[compare_search(i) for i in range(n)]
    for i in range(n):
        compare_masks(i)
    ds={"hub":range(3)}|{f"leaf{i}":range(2) for i in range(25)}
    fs=[Factor(("hub",i),{(a,b):(0,0,int(a==2 and b==1),0,0,0)
             for a in range(3) for b in range(2)}) for i in ds if i!="hub"]
    score,h,alts,cuts=witness_cegis(ds,fs,lambda a:None,limit=24)
    assert score[2]==25 and h["hub"]==2 and all(v is None for v in alts.values())
    try:
        witness_cegis(ds,fs,lambda a:None,nodes=0)
    except TimeoutError:
        pass
    else:
        raise AssertionError("budget")
    print(n,"finite-domain cases,",sum(bool(x) for x in secondary),"with cuts on probes,",n,"mask cases")
