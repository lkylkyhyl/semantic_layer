"""Independent small-data references. No floating comparisons or set-only approximations."""
from collections import Counter, defaultdict
import json
from fractions import Fraction
from itertools import product

import numpy as np
import pyarrow as pa

from witnessgraph.compiler.dab import DABCompiler
from witnessgraph.ir import Backbone, Expr, FieldRef
from witnessgraph.solver.cegis import WitnessCEGIS
from witnessgraph.solver.factors import tabulate, score
from witnessgraph.verify.dispatch import verify_predicates
from witnessgraph.verify.masks import MaskIndex
from witnessgraph.verify.signatures import SignatureSpec
from witnessgraph.verify.structural import equality_join
from .helpers import ix, pair, model


def pli(_):
    columns = dict(a=[None,1,1,2,2,None,2],b=["x","x","x","x",None,"x",None])
    expected = defaultdict(list)
    for pos,values in enumerate(zip(*columns.values())):
        expected[values].append(pos)
    with ix(**columns) as index:
        actual = index.pli(["a","b"]).groups.to_pylist()
        assert {(g["k0"],g["k1"]):sorted(g["positions"]) for g in actual}==expected


def frequency(_):
    a,b = dict(k=[1,1,2,3,None],t=[2,2,2,3,1]),dict(k=[1,1,2,2,None],t=[2,2,4,4,1])
    with pair(a,b) as (left,right):
        stats = equality_join(left,right,tuple(a),tuple(b))
        db = left.con
        counts = db.execute(f"""SELECT count(r.{right.pos}) FROM {left.table} l LEFT JOIN {right.table} r
                           ON l.k=r.k AND l.t=r.t GROUP BY l.{left.pos}""").fetchall()
        assert stats.histogram==Counter(n for n, in counts)
        assert stats.pairs==db.execute(f"SELECT count(*) FROM {left.table} JOIN {right.table} USING(k,t)").fetchall()[0][0]


def tuple_ind(_):
    x = [(1,2),(1,2),(2,1),(2,2),(9,None)]
    y = [(1,2),(2,2),(1,1)]
    domain = [t for t in x if None not in t]
    with pair(dict(zip("ab",zip(*x))),dict(zip("pq",zip(*y)))) as (left,right):
        stats = equality_join(left,right,"ab","pq")
        assert stats.ind_key==Fraction(len(set(domain)&set(y)),len(set(domain)))
        assert stats.ind_row==Fraction(sum(row in y for row in domain),len(domain))


def signatures(_):
    facts = [2,2,4,1,2,None]
    slots = [[1,2],[],None,[2,4]]
    with ix(k=facts) as src:
        target = pa.table({"s":slots})
        spec = SignatureSpec(("k",))
        hit = verify_predicates(src,target,spec,["y.s IS NULL OR list_contains(y.s,x.k)"],[1]).result[1]
        assert hit.groups.count<len(facts)
        assert hit.occurrence_counts().tolist()==[sum(s is None or x in s for s in slots) for x in facts]


def sparse(_):
    truth = [(True,None,True),(True,False,True),(False,True,True),(True,True,None)]
    ids = [2,0,2,0]
    masks = [sum((v is not True)<<i for i,v in enumerate(row)) for row in truth]
    index = MaskIndex(3,3,ids,masks)
    for subset in range(8):
        expected = [sum(g==j and all(v is True for i,v in enumerate(row) if subset&(1<<i))
                        for g,row in zip(ids,truth)) for j in range(3)]
        assert index.counts(subset,"P5").tolist()==expected


def zeta(_):
    ids = np.arange(257)%7
    masks = (np.arange(257)**2+13)%64
    index = MaskIndex(9,6,ids,masks)
    for subset in range(64):
        assert np.array_equal(index.counts(subset,"P6"),index.counts(subset,"P5"))


def target_multiset(_):
    facts = [(3,"dup"),(3,"dup"),(5,None),(8,"a")]
    rules = [(0,3,"k"),(3,7,"k"),(3,7,None)]
    with ix(k=[v for v,_ in facts],src=[i for _,i in facts]) as index:
        targets = pa.table(dict(zip(("lo","hi","id"),zip(*rules))))
        hit = verify_predicates(index,targets,SignatureSpec(("k",),business_id="src"),
                                ["x.k>=y.lo","x.k<=y.hi"],[3],target_id="id",force="P7").result[3]
        bag = Counter((i,j,a,b) for i,(v,a) in enumerate(facts) for j,(lo,hi,b) in enumerate(rules) if lo<=v<=hi)
        restored = hit.restore()
        assert Counter(zip(*(restored[k].to_pylist() for k in
                             ("__rid","__tid","__source_id","__target_id"))))==bag


def _problem():
    ds = dict(a=range(3),b=range(2),c=range(3),d=range(2))
    fs = [tabulate(ds,("a","b"),lambda a,b:score(i=int(a>b))),
          tabulate(ds,("b","c"),lambda b,c:None if b==c else score(s=int(c+b==2))),
          tabulate(ds,("d",),lambda d:score(utility=d))]
    def separate(h):
        return (("a",2),("c",2),("d",1)) if h["a"]==h["c"]==2 and h["d"]==1 else None
    all_scores = {}
    for a,b,c,d in product(*ds.values()):
        if b!=c and not (a==c==2 and d==1):
            all_scores[a,b,c,d] = (0,int(a>b),int(c+b==2),0,d,0)
    return all_scores,WitnessCEGIS(ds,fs,separate).solve()


def exhaustive(_):
    oracle,answer = _problem()
    best = max(oracle,key=oracle.get)
    assert tuple(answer.assignment.values())==best and answer.score==oracle[best]
    for cut in answer.cuts:
        assert not any(all(row["abcd".index(k)]==v for k,v in cut) for row in oracle)


def backbone(_):
    scores,answer = _problem()
    optimum = max(scores.values())[:4]
    winners = [x for x,v in scores.items() if v[:4]==optimum]
    for i,k in enumerate("abcd"):
        intersection = {x[i] for x in winners}
        assert answer.backbone[k]==(Backbone.DETERMINED if len(intersection)==1 else Backbone.UNDERDETERMINED)
        if len(intersection)>1:
            assert tuple(answer.alternatives[k].values()) in winners


def projection(root):
    r = model(root/"files",person="id,name\n1,one\n2,two",event="person_id,id\n1,3\n1,4\n2,5")
    compiler = DABCompiler()
    snapshot = r.release(root/"run",compiler)
    readback = compiler.readback(root/"run"/"snapshots"/snapshot.id/"dab")
    graph = {o.id:o for o in r.graph.objects}
    native = Counter((graph[f.owner].path,f.name,f.dtype) for f in graph.values() if isinstance(f,FieldRef))
    src = {s["id"]:s["name"] for s in readback["sources"]}
    scan = {q["id"]:src[q["args"][0]] for q in readback["nodes"] if q["op"]=="SCAN"}
    projected = Counter((scan[q["args"][0]],q["args"][1],q["dtype"])
                        for q in readback["nodes"] if q["op"]=="COL")
    assert native==projected
    nodes = {x["id"]:x for x in readback["nodes"]}
    def original(k):
        expr = graph[k]
        if expr.op=="SCAN":
            return ("SCAN",graph[expr.args[0]].path)
        if expr.op=="COL":
            return ("COL",original(expr.args[0]),graph[expr.args[1]].name)
        if expr.op=="JOIN":
            return ("JOIN",json.loads(graph[expr.args[0]].value_json),*map(original,expr.args[1:]))
        return (expr.op,*map(original,expr.args))
    def decoded(k):
        op,args = nodes[k]["op"],nodes[k]["args"]
        if op=="SCAN":
            return (op,src[args[0]])
        if op=="COL":
            return (op,decoded(args[0]),args[1])
        if op=="JOIN":
            return (op,args[0],*map(decoded,args[1:]))
        return (op,*map(decoded,args))
    joins = Counter(original(k) for k,x in graph.items() if isinstance(x,Expr) and x.op=="JOIN")
    assert joins and joins==Counter(decoded(k) for k,x in nodes.items() if x["op"]=="JOIN")
    assert Counter(o.op for o in graph.values() if isinstance(o,Expr) and o.op in ("JOIN","EQ","FILTER"))==Counter(
        o["op"] for o in readback["nodes"] if o["op"] in ("JOIN","EQ","FILTER"))
