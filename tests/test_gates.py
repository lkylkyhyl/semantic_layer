from dataclasses import replace
import json

import pytest

from witnessgraph.canonical import semantic_id
from witnessgraph.compiler.base import Loss, Projection, TargetCompiler
from witnessgraph.compiler.readback import prepare
from witnessgraph.evidence.scopes import observation
from witnessgraph.ir import (Atom, Backbone, Completeness as C, ConflictClause, ConflictWitness,
                             DecisionSlot, EvidenceState as E, ExposurePolicy as Exposure, Expr,
                             FieldRef, ObservationScope as S, ParamPolicy, SourceBindingKind as Binding,
                             View, make)
from witnessgraph.registry import SourceRegistry
from witnessgraph.runtime.gates import Gates, NativeGraph
from witnessgraph.runtime.snapshot import SnapshotStore


class Echo(TargetCompiler):
    target = "dab"

    def capabilities(self):
        return {"SCAN"}

    def project(self, graph):
        return Projection({"root": graph.roots[0]}, {graph.roots[0]: Loss.EXACT}, graph.roots)

    def serialize(self, plan, path):
        (path / "m.json").write_text(json.dumps(plan.documents))

    def validate(self, path):
        return {"passed": True}

    def readback(self, path):
        return json.loads((path / "m.json").read_text())


def expr(op, *args, dtype="REL", unit=None, slots=()):
    return make(Expr, op=op, args=tuple(x.id for x in args), dtype=dtype, unit=unit, slots=slots)


def slot(**kwargs):
    data = dict(kind="view_active", domain=("ON", "OFF"), selected="ON", proof="verified",
                state=E.SUPPORTED, backbone=Backbone.DETERMINED, param=ParamPolicy.FIXED,
                evidence=(), exposure=Exposure.CONDITIONAL)
    return make(DecisionSlot, **(data | kwargs))


@pytest.fixture
def native(tmp_path):
    (tmp_path/"a.csv").write_text("x,y\n1,2\n")
    reg = SourceRegistry(tmp_path).scan()
    a = reg.sources["a.csv"]
    q = expr("SCAN", a)
    fields = [make(FieldRef, owner=a.id, ordinal=i, raw=n, name=n, dtype="INT", unit=u,
                   lineage=(a.id,), nullable=False) for i,(n,u) in enumerate(zip("xy", ("kg","lb")))]
    x, y = [expr("COL", q, f, dtype=f.dtype, unit=f.unit) for f in fields]
    return reg, NativeGraph((a,q,*fields,x,y), (q.id,), scopes=("revision-1",))


def add(g, *objects, **kw):
    return replace(g, objects=g.objects+objects, **kw)


def view(q, a, **kw):
    data = dict(kind="relationship", q=q.id, k=(), g=(), namespace=None, binding=None,
                sources=(a.id,), slots=(), roles=(("src",a.id),("dst",a.id)), guard=None, evidence=())
    return make(View, **(data | kw))


def test_explicit_and_implicit_defaults_share_address():
    item = slot()
    assert item == slot(assumption_tag=None)
    assert item.id == semantic_id("DecisionSlot", item)


def test_invalid_enum_at_boundary(native):
    reg, g = native
    with pytest.raises(ValueError, match="policy"):
        Gates(add(g, replace(slot(), param="SILENT")), reg).native()


def test_no_truncated_ast(native):
    reg, g = native
    x = g.objects[-1]
    for _ in range(31):
        x = expr("MIN", x, dtype=x.dtype, unit=x.unit)
        g = add(g, x)
    with pytest.raises(ValueError, match="AST limit"):
        Gates(g, reg).native()


def test_duplicate_physical_field(native):
    reg, g = native
    with pytest.raises(ValueError, match="duplicate physical"):
        Gates(add(g, replace(g.objects[2],id="other")), reg).native()


def test_unit_incompatibility(native):
    reg, g = native
    with pytest.raises(ValueError, match="unit"):
        Gates(add(g, expr("ADD", *g.objects[-2:], dtype="INT", unit="kg")), reg).native()


def test_type_mismatch_inside_predicate(native):
    reg, g = native
    literal = make(Atom, kind="LIT", dtype="STRING", anchors=(g.objects[0].id,), value_json='"x"')
    value = expr("LIT", literal, dtype="STRING")
    with pytest.raises(ValueError, match="types"):
        Gates(add(g,literal,value,expr("GT", g.objects[-2], value, dtype="BOOL")), reg).native()


def test_denominator_single_source_of_truth(native):
    reg, g = native
    x, y = g.objects[-2:]
    s = slot(kind="ratio_denominator", domain=(x.id, y.id), selected=x.id)
    node = expr("RATIO", x,y,dtype="DECIMAL", slots=(("ratio_denominator",s.id),))
    with pytest.raises(ValueError, match="denominator"):
        Gates(add(g,s,node),reg).native()


def test_policy_finite_domain(native):
    reg, g = native
    with pytest.raises(ValueError, match="policy domain"):
        Gates(add(g,slot(kind="null_policy",domain=("ON",))),reg).native()


def test_composite_key_needs_namespace(native):
    reg, g = native
    a, q = g.objects[:2]
    v = view(q, a, k=tuple(x.id for x in g.objects[-2:]))
    with pytest.raises(ValueError, match="namespace"):
        Gates(add(g,v), reg).native()
    Gates(add(g,replace(v,namespace="legal")), reg).native()


def test_same_row_requires_one_occurrence(native):
    reg, g = native
    a, q = g.objects[:2]
    v = view(q, a, binding=Binding.SAME_ROW)
    Gates(add(g,v), reg).native()
    with pytest.raises(ValueError, match="one bound occurrence"):
        Gates(add(g, replace(v,sources=(a.id,a.id))), reg).native()


def test_self_reference_requires_real_columns(native):
    reg, g = native
    a, q = g.objects[:2]
    mode = make(Atom,kind="PLAN",dtype="MODE",anchors=(a.id,),value_json='"INNER"')
    x = g.objects[-2]
    pred = expr("EQ",x,x,dtype="BOOL")
    join = expr("JOIN",mode,q,q,pred)
    with pytest.raises(ValueError,match="column pair"):
        Gates(add(g,mode,pred,join,view(join,a,binding=Binding.SELF_REFERENCE)),reg).native()
    field = replace(g.objects[3],id="parent",ordinal=2,unit="kg")
    y = expr("COL",q,field,dtype="INT",unit="kg")
    pred = expr("EQ",y,x,dtype="BOOL")
    join = expr("JOIN",mode,q,q,pred)
    Gates(add(g,field,y,mode,pred,join,view(join,a,binding=Binding.SELF_REFERENCE)),reg).native()


def test_via_association_requires_both_paths(native):
    reg, g = native
    a,q = g.objects[:2]
    roles = (("a",a.id),("b",a.id),("via",a.id))
    with pytest.raises(ValueError,match="association"):
        Gates(add(g,view(q,a,binding=Binding.VIA_ASSOCIATION,roles=roles)),reg).native()


def test_guarded_constant_requires_anchor_and_guard(native):
    reg,g = native
    a,q = g.objects[:2]
    atom = make(Atom,kind="LIT",dtype="STRING",anchors=(a.id,),value_json='"retail"')
    v = view(q,a,binding=Binding.GUARDED_CONSTANT,roles=(("src",a.id),("dst",atom.id)))
    with pytest.raises(ValueError,match="guarded constant"):
        Gates(add(g,atom,v),reg).native()
    cond = expr("IS_NULL",g.objects[-1],dtype="BOOL")
    Gates(add(g,atom,cond,replace(v,guard=cond.id)),reg).native()


def test_sample_cannot_be_promoted_by_derived_locator(native):
    reg, g = native
    a = reg.register("a.csv",completeness=C.SAMPLE)
    with pytest.raises(ValueError,match="upgrade"):
        reg.locate(a,{"sheet":1},C.COMPLETE)


def test_false_completeness_in_claim(native):
    reg,_ = native
    a = reg.register("a.csv",completeness=C.SAMPLE)
    e = observation(claim="x",root=a.id,anchors=(a.id,),test="unique",scope=S.PHYSICAL,
                    completeness=C.COMPLETE,scope_hash="s",state=E.VERIFIED_INSTANCE)
    with pytest.raises(ValueError,match="incomplete observation"):
        Gates(NativeGraph((a,e),(a.id,),scopes=("s",)),reg).native()
    local = replace(e,completeness=C.SAMPLE,state=E.CONTRADICTED)
    Gates(NativeGraph((a,local),(a.id,),scopes=("s",)),reg).native()


def test_unobservable_must_be_explained(native):
    reg,g = native
    g = replace(g,checks=(("fk","UNOBSERVABLE",g.scopes[0]),))
    with pytest.raises(ValueError,match="reason"):
        Gates(g,reg).native()
    Gates(replace(g,explanations=(("fk","no non-null tuples"),)),reg).native()


def clauses(g):
    a,q = g.objects[:2]
    s = slot()
    w = make(ConflictWitness,check="count",scope_hash=g.scopes[0],anchors=(a.id,),expected="1",
             observed="0",replay=q.id,support=((s.id,"OFF"),))
    c = make(ConflictClause,scope_hash=w.scope_hash,witness=w.id,forbidden=w.support,minimal=True)
    return add(g,s,w,c)


def test_nogood_scope_and_witness_support(native):
    reg,g = native
    g = clauses(g)
    with pytest.raises(ValueError,match="scope"):
        Gates(replace(g,scopes=("revision-2",)),reg).native()
    c = g.objects[-1]
    with pytest.raises(ValueError,match="outside witness"):
        Gates(replace(g,objects=g.objects[:-1]+(replace(c,forbidden=((c.forbidden[0][0],"ON"),)),)),reg).native()


def test_invalidation_requires_clause_replay(native,tmp_path):
    reg,g = native
    g = clauses(g)
    store = SnapshotStore(tmp_path/"run")
    old = store.commit(g,reg,[Echo()])
    dirty = [g.objects[1].id]
    with pytest.raises(ValueError,match="replay"):
        store.commit(g,reg,[Echo()],delta=dirty)
    assert store.load()["snapshot"]["id"] == old.id
    checked = replace(g,checks=((g.objects[-1].id,"PASS",g.scopes[0]),))
    assert store.commit(checked,reg,[Echo()],delta=dirty).parent == old.id


def test_conflicting_declarations(native):
    reg,g = native
    with pytest.raises(ValueError,match="definitions"):
        Gates(replace(g,declarations=(("scope","A"),("scope","B"))),reg).native()


def test_critical_loss_is_never_silent(tmp_path):
    compiler = Echo()
    compiler.project = lambda _: Projection({"x":1},{"x":Loss.EXACT,"y":Loss.SEMANTIC_LOSS},("x","y"),("y",))
    with pytest.raises(ValueError,match="critical"):
        prepare(compiler,None,tmp_path)


def test_readback_mismatch_preserves_current(native,tmp_path):
    reg,g = native
    store = SnapshotStore(tmp_path/"run")
    old = store.commit(g,reg,[Echo()])
    broken = Echo()
    broken.readback = lambda _: {"root":"changed"}
    with pytest.raises(ValueError,match="readback"):
        store.commit(g,reg,[broken])
    assert store.load()["snapshot"]["id"] == old.id
    failure, = (store.root/"rejected").glob("*/failure.json")
    assert json.loads(failure.read_text())["gate"] == "G8"


def test_corrupted_artifact_detected_on_load(native,tmp_path):
    reg,g = native
    store = SnapshotStore(tmp_path/"run")
    snap = store.commit(g,reg,[Echo()])
    path = store.root/"snapshots"/snap.id/"dab/m.json"
    path.write_text("{}")
    with pytest.raises(ValueError,match="corruption"):
        store.load()
