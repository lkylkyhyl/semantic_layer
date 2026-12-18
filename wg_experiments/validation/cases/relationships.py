"""Competing topologies, role bindings and integrity under dirty observations."""
import pytest

from witnessgraph.compiler.burr import normalize, class_map, bridge
from witnessgraph.compiler.semantic import ProgramIndex
from witnessgraph.ir import (Backbone, Completeness as C, Evidence, EvidenceState as E, SourceBindingKind as B)
from witnessgraph.runtime.gates import Gates
from wg_experiments.controls.e1_local import compare
from ..behavior import family
from .helpers import model, views

structure = family("bridge_shared_identity")
role = family("discriminator_role")

_BASE = "CREATE TABLE a(id INT PRIMARY KEY); CREATE TABLE b(id INT PRIMARY KEY);"
_FKS = "a_id INT REFERENCES a(id), b_id INT REFERENCES b(id)"


def _edge(p,extra="",columns="",data=("","",""),key="a_id,b_id",**kw):
    sql = _BASE+f"CREATE TABLE edge({_FKS}{extra}, PRIMARY KEY({key}));"+kw.pop("sql","")
    rows = [x+y for x,y in zip(("1,3","1,4","2,4"),data,strict=True)]
    return model(p,sql=sql,a="id\n1\n2",b="id\n3\n4",edge="a_id,b_id"+columns+"\n"+"\n".join(rows),**kw)


def _domain(result,kind):
    return [set(result.pool.domains[k]) for k,c in result.pool.choices.items() if c.kind==kind]


@structure
def pure_binary_is_collapsible(p):
    r = _edge(p)
    assert _domain(r,"association")==[{"COLLAPSE","REIFY","UNRESOLVED"}]
    v, = views(r,"association")
    assert v.binding==B.VIA_ASSOCIATION and len(v.roles)==3
    Gates(r.graph,r.registry).native()


@structure
def payload_forces_reification(p):
    r = _edge(p,",weight INT",",weight",(",5",",1",",3"))
    assert _domain(r,"association")==[{"REIFY","UNRESOLVED"}]


@structure
def ternary_retains_every_role(p):
    r = _edge(p,",c_id INT REFERENCES c(id)",",c_id",(",8",",9",",8"),"a_id,b_id,c_id",
              sql="CREATE TABLE c(id INT PRIMARY KEY);",c="id\n8\n9")
    v, = views(r,"association")
    assert len(v.roles)==len(v.sources)==4 and "COLLAPSE" not in _domain(r,"association")[0]


@structure
def externally_referenced_bridge_has_own_identity(p):
    r = _edge(p,sql="CREATE TABLE note(x INT,y INT,FOREIGN KEY (x,y) REFERENCES edge(a_id,b_id));",
              note="x,y\n1,3\n1,4")
    assert "COLLAPSE" not in _domain(r,"association")[0]
    assert any(j.declared and len(j.pairs)==2 for j in r.pool.joins)


@structure
def two_distinct_roles_to_one_parent(p):
    r = model(p,sql="CREATE TABLE node(id int primary key); CREATE TABLE arc("
              "lhs int REFERENCES node(id),rhs int REFERENCES node(id),PRIMARY KEY(lhs,rhs));",
              node="id\n1\n2\n3",arc="lhs,rhs\n1,2\n2,3\n1,3")
    v, = views(r,"association")
    assert dict(v.roles)["endpoint0"]==dict(v.roles)["endpoint1"] and len(views(r,"relationship"))==2


@structure
def shared_pk_is_not_proof_of_inheritance(p):
    r = model(p,sql="CREATE TABLE a(id int primary key);"
              "CREATE TABLE detail(id int primary key REFERENCES a(id), label text);",
              a="id\n1\n2",detail="id,label\n1,x\n2,y")
    assert _domain(r,"entity_layout")==[{"LOCAL","SAME_CONCEPT","PK_INHERITANCE"}]
    label, = [k for k in r.solver.backbone if k.endswith(":layout")]
    assert r.solver.backbone[label]==Backbone.UNDERDETERMINED


@structure
def partial_key_identifies_weak_entity_only_with_owner(p):
    r = model(p,sql="CREATE TABLE a(id int primary key);"
              "CREATE TABLE part(a_id int REFERENCES a(id),seq int,PRIMARY KEY(a_id,seq));",
              a="id\n1\n2",part="a_id,seq\n1,1\n1,2\n2,1")
    assert sorted(len(v.k) for v in views(r,"entity"))==[1,2] and not _domain(r,"entity_layout")


@structure
def missing_declaration_infers_reference(p):
    r = model(p,person="id,label\n1,a\n2,b",visit="person_id,seq\n1,3\n2,4\n1,5")
    j, = [j for j in r.pool.joins if j.pairs==(("person_id","id"),)]
    assert not j.declared and j.states==("NU",) and j.stats.pairs==3


@structure
def composite_defeats_shortcut_fanout(p):
    r = model(p,detail="item_id,region,amt\n1,a,5\n1,b,6\n2,a,7\n2,b,8",
              source="item_id,region,line\n1,a,p\n1,b,q\n1,a,r")
    assert any(j.fanout for j in r.pool.joins)
    index = ProgramIndex(r.graph)
    assert any(len(index.pairs(v))==2 for v in views(r,"relationship"))
    assert r.solver.cuts and all(len(c)==1 for c in r.solver.cuts)


@structure
def sample_orphan_is_not_a_negative_proof(p):
    r = model(p,level=C.SAMPLE,sql="CREATE TABLE a(id int primary key);"
              "CREATE TABLE c(a_id int REFERENCES a(id));",a="id\n1\n2",c="a_id\n2\n3")
    j, = [j for j in r.pool.joins if j.declared]
    assert j.evidence[-1].state==E.UNOBSERVABLE and not r.solver.cuts


@structure
def complete_orphan_breaks_candidate_not_declaration(p):
    r = model(p,sql="CREATE TABLE a(id int primary key); CREATE TABLE c(parent int REFERENCES a(id));",
              a="id\n1\n2",c="parent\n1\n3")
    assert any(isinstance(o,Evidence) and o.state==E.CONTRADICTED for o in r.graph.objects)
    assert not views(r,"relationship") and len(r.graph.declarations)==2
    assert compare(r)["local_conflicts"]>0


@structure
def no_key_keeps_occurrence_grain(p):
    r = model(p,items="code,value\n1,a\n1,a\n1,a")
    entity, = views(r,"entity")
    assert not entity.k and entity.g and entity.namespace is None


@structure
def alternate_namespaces_same_physical_row(_):
    a,b = class_map("a","Actor",["t.actor"]),class_map("b","Role",["t.role"])
    rel = bridge("owns","has_role","a","b",binding=B.SAME_ROW)
    doc = normalize(dict(classes=[a,b],object_properties=[rel]))
    assert "join" not in doc["object_properties"][0] and a["id"]!=b["id"]


@structure
def cross_table_same_row_requires_path(_):
    a,b = class_map("a","Actor",["t.id"]),class_map("b","Role",["r.id"])
    rel = bridge("owns","has_role","a","b",binding=B.SAME_ROW)
    with pytest.raises(ValueError,match="unbound target"):
        normalize(dict(classes=[a,b],object_properties=[rel]))


@structure
def disconnected_intermediate_edge_rejected(_):
    a,b = class_map("a","Actor",["t.id"]),class_map("b","Role",["r.id"])
    rel = bridge("link","has","a","b",[("t.id","r.id"),("u.id","z.id")])
    with pytest.raises(ValueError,match="disconnected"):
        normalize(dict(classes=[a,b],object_properties=[rel]))


@role
def repeated_domain_yields_explicit_subtype_guards(p):
    r = model(p,sql="CREATE TABLE people(id INT PRIMARY KEY, role ENUM('user','admin'));",
              people="id,role\n1,user\n2,admin\n3,user")
    index = ProgramIndex(r.graph)
    assert {index.guard(v)[1] for v in views(r,"GUARDED_SUBTYPE")}=={"user","admin"}


@role
def absent_constant_never_invented(p):
    r = model(p,items="id,role\n1,a\n2,a\n3,a")
    assert not _domain(r,"guard")


@role
def null_guard_is_not_a_string_literal(p):
    r = model(p,items="id,kind,details\n1,a,x\n2,b,\n3,,\n4,a,y\n5,b,")
    index = ProgramIndex(r.graph)
    assert {index.guard(v)[1] for v in views(r,"GUARDED_SUBTYPE")}=={"a","b"}


@role
def overlapping_boolean_roles_are_independent(p):
    r = model(p,t="id,is_owner,is_admin,owner_scope,admin_scope\n1,1,1,x,y\n2,1,0,x,\n3,0,1,,y\n4,0,0,,")
    assert _domain(r,"guard")==[{"TRUE","GUARDED_CONSTANT","GUARDED_SUBTYPE"}]*2
    assert not views(r,"GUARDED_CONSTANT") and not views(r,"GUARDED_SUBTYPE")
    for mode in ("GUARDED_CONSTANT","GUARDED_SUBTYPE"):
        assert {c.values[mode] for c in r.pool.choices.values() if c.kind=="guard"}=={
            ("is_owner",("1",)),("is_admin",("1",))}


@role
def unique_type_code_not_a_discriminator(p):
    r = model(p,t="id,type\n1,a\n2,b\n3,c")
    assert not _domain(r,"guard")


@role
def high_cardinality_blocks_role_enumeration(p):
    r = model(p,t="id,role\n"+"\n".join(f"{i},r{i%33}" for i in range(66)))
    assert not _domain(r,"guard")


@role
def self_join_respects_parent_role(p):
    r = model(p,tree="id,parent_id\n1,1\n2,1\n3,2")
    v, = views(r,"relationship")
    assert v.binding==B.SELF_REFERENCE and r.pool.joins[0].pairs==(("parent_id","id"),)


@role
def reflexive_identity_is_not_a_reference(p):
    r = model(p,sql="CREATE TABLE n(id INT PRIMARY KEY REFERENCES n(id));",n="id\n1\n2")
    assert not r.pool.joins and r.pool.relations[0].pruned["IDENTITY_FK"]==1


@role
def constant_requires_condition(_):
    cls = class_map("m","Type",["t.id"])
    rel = dict(mapping_id="k",property="role",belongsToClassMap="m",constantValue="public")
    with pytest.raises(ValueError,match="guarded constant"):
        normalize(dict(classes=[cls],object_properties=[rel]))


@role
def guard_must_bind_its_occurrence(_):
    cls = class_map("m","Type",["t.id"])
    rel = dict(mapping_id="k",property="role",belongsToClassMap="m",constantValue="public",
               condition=["elsewhere.flag = 1"])
    with pytest.raises(ValueError,match="unbound condition"):
        normalize(dict(classes=[cls],object_properties=[rel]))
