"""Finite reasoning, explicit abstention, release integrity and fault injection."""
from dataclasses import replace
from itertools import product
import json

import pytest

from witnessgraph.build import build
from witnessgraph.compiler.base import Loss, Projection
from witnessgraph.compiler.dab import DABCompiler, native_contract
from witnessgraph.compiler.readback import prepare
from witnessgraph.ir import Backbone as B, Stage
from witnessgraph.runtime.catalog import WitnessGraphLayer
from witnessgraph.runtime.snapshot import SnapshotStore
from witnessgraph.solver.cegis import WitnessCEGIS, Status
from witnessgraph.solver.factors import ZERO, Factor, score, tabulate, dependency
from witnessgraph.verify.conflicts import counterexample
from witnessgraph.verify.dispatch import Verification
from ..behavior import family
from .helpers import model, files

reasoning = family("nogood_backbone")
compilation = family("compile_snapshot")
_BITS = ("0","1")


@reasoning
def bad_pair_leaves_both_marginals_feasible(_):
    ds = dict(a=_BITS,b=_BITS)
    fs = [tabulate(ds,[k],lambda x:score(i=int(x))) for k in ds]
    def bad(h):
        if h["a"]==h["b"]=="1":
            return counterexample("pair","s",("r",),0,1,"replay",h.items(),certified=True,
                                  replay=lambda t:t["a"]==t["b"]=="1")
    result = WitnessCEGIS(ds,fs,bad).solve()
    assert result.cuts==((("a","1"),("b","1")),)
    assert set(result.backbone.values())=={B.UNDERDETERMINED}


@reasoning
def reverse_query_learns_latent_cut(_):
    def oracle(h):
        if h["x"]=="1":
            return (("x","1"),)
    solver = WitnessCEGIS(dict(x=_BITS),separate=oracle)
    solver.verified()
    assert not solver.cuts
    answer = solver.solve()
    assert answer.cuts and answer.backbone["x"]==B.DETERMINED


@reasoning
def conditional_binding_determined_only_when_active(_):
    ds = {"root":("OFF","ON"),"child":("OFF","USE")}
    solver = WitnessCEGIS(ds,[dependency(ds,"child","root",owned=True)])
    assert solver.solve().backbone["child"]==B.UNDERDETERMINED
    proof = solver.conditional("child",(("root","ON"),))
    assert proof.state==B.DETERMINED and proof.condition==(("root","ON"),)


@reasoning
def impossible_interface_returns_no_proof(_):
    s = WitnessCEGIS(dict(x=_BITS,y=_BITS),[Factor(("x","y"),{("0","1"):ZERO})])
    assert s.conditional("y",(("x","1"),)) is None


@reasoning
def incomplete_verifier_never_becomes_proof(_):
    s = WitnessCEGIS(dict(v=_BITS),separate=lambda h:Verification("UNKNOWN","P8"))
    assert s.solve().status==Status.UNKNOWN_VERIFIER


@reasoning
def infeasible_static_domain_never_calls_verifier(_):
    s = WitnessCEGIS(dict(v=_BITS),[Factor(("v",),{})],lambda h:pytest.fail("no feasible input"))
    assert s.solve().status==Status.INFEASIBLE_PROVED


@reasoning
def local_utility_cannot_defeat_evidence(_):
    f = Factor(("x",),{("0",):score(d=1,mdl=-10**12),("1",):score(i=10**9,utility=10**15)})
    r = WitnessCEGIS(dict(x=_BITS),[f]).solve()
    assert r.assignment["x"]=="0" and r.backbone["x"]==B.DETERMINED


@reasoning
def mdl_breaks_tie_without_identification(_):
    f = Factor(("x",),{("0",):score(mdl=-3),("1",):score(mdl=-1)})
    r = WitnessCEGIS(dict(x=_BITS),[f]).solve()
    assert r.assignment["x"]=="1" and r.alternatives["x"]["x"]=="0"


@reasoning
def certified_cut_cannot_eliminate_unrelated_true_solutions(_):
    keys = tuple("abcd")
    ds = dict.fromkeys(keys,_BITS)
    def separate(h):
        if h["a"]==h["b"]==h["c"]:
            return counterexample("uniform","s",("x",),False,True,"q",h.items(),certified=True,
                                  replay=lambda x:x["a"]==x["b"]==x["c"])
    r = WitnessCEGIS(ds,separate=separate).solve()
    feasible = [dict(zip(keys,x)) for x in product(_BITS,repeat=4) if len(set(x[:3]))>1]
    assert r.cuts and all(len(cut)==3 and not any(all(row[k]==v for k,v in cut) for row in feasible)
                          for cut in r.cuts)


@reasoning
def hub_25_equals_unsplit_reference(_):
    ds = {"z":("0","1","2"),**{f"p{i}":_BITS for i in range(25)}}
    def reward(i,z,p):
        # Every leaf accepts two hub values, but only one hub value is supported by all 25.
        return score(i=int(int(p)==int(i in (3,7,18)) and (z=="1" or int(z)==2*(i%2))),
                     utility=int(p))
    factors = [tabulate(ds,("z",f"p{i}"),lambda z,p,i=i:reward(i,z,p)) for i in range(25)]
    # Lexical first variable is a leaf in the unsplit search. Both solvers get identical factors.
    fast = WitnessCEGIS(ds,factors,limit=8).solve()
    reference = WitnessCEGIS(ds,factors,limit=1000).solve()
    assert fast.status==reference.status==Status.OPTIMAL_VERIFIED
    assert (fast.score,fast.assignment,fast.backbone)==(reference.score,reference.assignment,reference.backbone)
    assert sum(b["hubs"] for b in fast.components)>0 and not sum(b["hubs"] for b in reference.components)


def _released(p):
    r = model(p/"files",t="id,amount\n1,10\n2,11")
    folder = p/"store"
    snap = r.release(folder,DABCompiler())
    return r,SnapshotStore(folder),snap


@compilation
def prior_release_survives_pointer_fault(p):
    r,store,first = _released(p)
    def interrupt(stage):
        if stage=="after_current":
            raise OSError("injected")
    with pytest.raises(OSError,match="injected"):
        r.release(store.root,DABCompiler(),fault=interrupt)
    assert store.load()["snapshot"]["id"]==first.id


@compilation
def interrupted_first_commit_has_no_current(p):
    r = model(p/"files",t="id\n1\n2")
    def fault(stage):
        if stage==Stage.NATIVE:
            raise TimeoutError("candidate timeout")
    with pytest.raises(TimeoutError):
        r.release(p/"store",DABCompiler(),fault=fault)
    assert SnapshotStore(p/"store").load() is None


@compilation
def retry_after_immutable_move(p):
    r,store,first = _released(p)
    def fault(stage):
        if stage=="before_current":
            raise OSError("crash")
    with pytest.raises(OSError,match="crash"):
        r.release(store.root,DABCompiler(),fault=fault)
    second = r.release(store.root,DABCompiler())
    assert second.parent==first.id and store.load()["snapshot"]["id"]==second.id
    assert len(list((store.root/"snapshots").iterdir()))==2


@compilation
def readback_mutation_detected_after_serialization(p):
    r,store,first = _released(p)
    class DroppedCatalog(DABCompiler):
        def serialize(self,plan,path):
            super().serialize(plan,path)
            file = path/"contract.json"
            payload = json.loads(file.read_text())
            payload["catalog"].pop()
            file.write_text(json.dumps(payload))
    with pytest.raises(ValueError,match="readback mismatch"):
        r.release(store.root,DroppedCatalog())
    assert store.load()["snapshot"]["id"]==first.id


@compilation
def loss_of_required_critical_projection(p):
    class Lossy(DABCompiler):
        def project(self,_):
            return Projection({"data":1},{"a":Loss.EXACT,"k":Loss.STRUCTURAL_LOSS},("a","k"),("k",))
    with pytest.raises(ValueError,match="critical projection"):
        prepare(Lossy(),None,p/"staging")


@compilation
def damaged_manifest_rejected(p):
    _,store,snap = _released(p)
    manifest = store.root/"snapshots"/snap.id/"manifest.json"
    manifest.write_bytes(manifest.read_bytes()+b" ")
    with pytest.raises(ValueError,match="bad manifest"):
        store.load()


@compilation
def orphan_graph_root_cannot_be_released(p):
    r,store,snap = _released(p)
    graph = replace(r.graph,roots=(*r.graph.roots,"absent"))
    with pytest.raises(ValueError,match="missing root"):
        store.commit(graph,r.registry,[DABCompiler()])
    assert store.load()["snapshot"]["id"]==snap.id


@compilation
def range_parameters_complete_before_executable(p):
    doc = native_contract(model(p,t="id,amount\n1,1.1\n2,1.2").graph)
    layer = WitnessGraphLayer(doc)
    root, = [n["id"] for n in doc["nodes"] if n["op"]=="FILTER"]
    payload = layer.resolve([root])
    assert payload["complete"] and not payload["executable"] and len(payload["params"])==2
    values = {x["id"]:i for i,x in enumerate(payload["params"])}
    assert layer.resolve([root],{"params":values})["executable"]


@compilation
def text_resource_is_anchored_to_content(p):
    r = build(files(p,{"intro.md":"# Units\nAll identifiers are strings.\n"}))
    doc = native_contract(r.graph)
    text, = doc["sources"]
    assert text["kind"]=="TEXT_RESOURCE" and text["sha256"]==r.registry.sources["intro.md"].sha256
    assert WitnessGraphLayer(doc).resolve([text["id"]])["complete"]


@compilation
def two_independent_synthetic_releases(p):
    results = []
    for name in ("a","b"):
        r = model(p/name/"files",t="item_id,type\n1,a\n2,b\n3,b")
        snap = r.release(p/name/"store",DABCompiler())
        results.append((snap.native_hash,snap.id))
    assert results[0]==results[1]
