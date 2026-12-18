"""Executable small-instance specification. Factors return lex scores or forbid an assignment.
Locally tabulated factors only. Global hard checks stay in the separation oracle.
"""
from dataclasses import dataclass
from time import monotonic
import networkx as nx

ZERO=(0,0,0,0,0,0)

@dataclass(frozen=True)
class Factor:
    keys: tuple
    rows: dict  # local assignment tuple -> (D,I,S,-C,U,DL), absent -> forbidden

def plus(a,b):
    return tuple(x+y for x,y in zip(a,b,strict=True))

def maximize(domains, factors, cuts, tick, limit=32, scopes=()):
    # A scope connects all variables read by a lazy check, without tabulating it.
    order=tuple(sorted(domains))
    def better(old,new):
        if new is None: return old
        if old is None: return new
        if old[0]!=new[0]:
            return max(old,new,key=lambda pair:pair[0])
        return min(old,new,key=lambda pair:tuple(pair[1][i] for i in sorted(pair[1])))
    def rec(variables,fs,ng,links,pinned,floor=None):
        tick()
        # Remove forbidden combinations contradicted by pinned values.
        ng=[c for c in ng if all(i not in pinned or pinned[i]==a for i,a in c)]
        if any(all(i in pinned for i,a in c) for c in ng):
            return None
        bound=ZERO
        for f in fs:
            b=max((v for key,v in f.rows.items() if all(
                i not in pinned or pinned[i]==a for i,a in zip(f.keys,key,strict=True))),default=None)
            if b is None: return None
            bound=plus(bound,b)
        if floor is not None and bound<floor: return None
        if not variables:
            return bound,{}
        g=nx.Graph()
        g.add_nodes_from(variables)
        def touch(t):
            return sorted(variables.intersection(t))
        for scope in [f.keys for f in fs]+[tuple(i for i,_ in c) for c in ng]+links:
            active=touch(scope)
            if active:
                g.add_edges_from((active[0],j) for j in active[1:])
        parts=list(nx.connected_components(g))
        if len(parts)>1:
            total=ZERO
            for f in fs:
                if not touch(f.keys):
                    total=plus(total,f.rows[tuple(pinned[i] for i in f.keys)])
            ans={}
            for part in sorted(parts,key=min):
                child=rec(part,[f for f in fs if part.intersection(f.keys)],
                          [c for c in ng if any(i in part for i,_ in c)],
                          [t for t in links if part.intersection(t)],pinned)
                if child is None: return None
                total=plus(total,child[0])
                ans.update(child[1])
            return total,ans
        def bits(d):
            return 0 if len(d)==1 else 1 if len(d)==2 else len(d)
        over=sum(bits(domains[i]) for i in variables)>limit
        i=min(variables,key=lambda j:(-g.degree[j],len(domains[j]),j) if over
              else (len(domains[j]),-g.degree[j],j))
        best=None
        for a in sorted(domains[i]):
            sub=rec(variables-{i},fs,ng,links,pinned|{i:a},
                    best[0] if best is not None else floor)
            if sub is not None:
                best=better(best,(sub[0],sub[1]|{i:a}))
                if i==min(variables) and best[0]==bound:
                    break
        return best
    if any(not domains[k] for k in order): return None
    fixed={k:next(iter(domains[k])) for k in order if len(domains[k])==1}
    result=rec(set(order)-set(fixed),list(factors),list(cuts),list(scopes),fixed)
    return None if result is None else (result[0],fixed|result[1])

def witness_cegis(domains,factors,separate,scopes=(),limit=32,nodes=200000,seconds=30):
    """separate(h) -> None on PASS, or a sound cut of (slot,value) pairs.
    Raise TimeoutError for inconclusive checks. No partial certificate is returned.
    """
    cuts=[]
    deadline=monotonic()+seconds
    def tick():
        nonlocal nodes
        if nodes<=0 or monotonic()>=deadline: raise TimeoutError
        nodes-=1
    def checked(ds,star=None):
        while True:
            ans=maximize(ds,factors,cuts,tick,limit,scopes)
            if monotonic()>=deadline: raise TimeoutError
            if ans is None or (star is not None and ans[0][:4]<star):
                return None
            cut=separate(ans[1])
            if monotonic()>=deadline: raise TimeoutError
            if cut is None: return ans
            cut=tuple(sorted(cut))
            if not all(ans[1][i]==a for i,a in cut) or cut in cuts:
                raise ValueError("non-separating cut")
            cuts.append(cut)
    main=checked(domains)
    if main is None: return None
    score,h=main
    alts={}
    for i in sorted(domains):
        ds=domains|{i:tuple(a for a in domains[i] if a!=h[i])}
        probe=checked(ds,score[:4])
        alts[i]=None if probe is None else probe[1]
    return score,h,alts,cuts
