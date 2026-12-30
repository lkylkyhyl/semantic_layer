"""Physical roles, occurrence identity, conditional guards and relation projection."""
import json

import duckdb
import pyarrow as pa
import pytest

from witnessgraph.compiler.base import Loss
from witnessgraph.compiler.burr import (BurrCompiler, XSD, bridge, class_map, direct_mapping,
                                        normalize)
from witnessgraph.compiler.ob import OBCompiler, relationship
from witnessgraph.compiler.readback import prepare, roundtrip
from witnessgraph.evidence.ddl import parse_ddl
from witnessgraph.ir import SourceBindingKind as Binding
from witnessgraph.registry import SourceRegistry
from witnessgraph.verify.dispatch import adaptive_witness_verify
from witnessgraph.verify.indexes import ColumnarIndex
from witnessgraph.verify.replay import Obligation, evaluate
from witnessgraph.verify.structural import equality_join, minimal_ucc
from wg_experiments.controls.l0_dm import build_direct
from wg_experiments.validation.burr_reader import burr_reader
from wg_experiments.validation.official import OfficialOB


def model(*classes, bridges=(), attrs=()):
    return dict(classes=list(classes),object_properties=list(bridges),data_properties=list(attrs),
                translation_tables=[])


def test_composite_object_id_is_one_ordered_string():
    c=class_map("Person","Person",["p.region","p.id"])
    assert c["id"]=="/@@p.region@@/@@p.id@@"
    with pytest.raises(ValueError,match="composite id"):
        normalize(model(dict(c,id=["p.region","p.id"])))


def test_guarded_roles_share_occurrence_without_key_equality(tmp_path):
    a=class_map("Contact","Contact",["p.id"])
    b=class_map("Billing","Billing",["p.id"],conditions="p.kind='billing'")
    role=bridge("hasBilling","billing","Contact","Billing",binding=Binding.SAME_ROW)
    c = BurrCompiler(burr_reader,model=model(a,b,bridges=[role]))
    plan=prepare(c,None,tmp_path)
    observed=roundtrip(c,plan,tmp_path,"h")
    assert not observed.omitted and "join" not in role


def test_subclass_preserves_parent_and_uri(tmp_path):
    a=class_map("Child","Child",["p.id"],parents=["Parent"])
    c=BurrCompiler(burr_reader,model=model(a))
    plan=prepare(c,None,tmp_path)
    roundtrip(c,plan,tmp_path,"h")
    ttl=(tmp_path/"projection.ttl").read_text()
    assert "Parent" in ttl and "/@@p.id@@" in ttl


def test_unkeyed_class_has_explicit_loss_and_no_business_id(tmp_path):
    schema=parse_ddl("CREATE TABLE t(a int,b text);").bind({"t":["a","b"]})
    c=BurrCompiler(burr_reader,schema=schema)
    plan=prepare(c,None,tmp_path)
    report=roundtrip(c,plan,tmp_path,"h")
    assert plan.documents["classes"][0]["id"]==""
    assert plan.documents["classes"][0]["bNodeIdColumns"]==["t.a","t.b"]
    assert ("t",Loss.STRUCTURAL_LOSS) in report.changed
    assert ("attr_t__a:object.datatype",Loss.STRUCTURAL_LOSS) in report.changed


def test_association_path_uses_intermediate_foreign_keys():
    a,b=class_map("A","A",["a.id"]),class_map("B","B",["b.id"])
    edge=bridge("rel","linked","A","B",[("link.b","b.id"),("a.id","link.a")],binding=Binding.VIA_ASSOCIATION)
    normalized = normalize(model(a,b,bridges=[edge]))
    assert normalized["object_properties"][0]["join"]==["link.b = b.id","a.id = link.a"]


def test_composite_self_reference_requires_actual_role():
    rel=bridge("boss","boss","E","E",[("e.manager","e.id"),("e.org","e.org")],binding=Binding.SELF_REFERENCE)
    assert rel["join"] == ["e.manager = e.id","e.org = e.org"]
    with pytest.raises(ValueError,match="SELF_REFERENCE"):
        bridge("boss","boss","E","E",[("e.manager","other.id")],binding=Binding.SELF_REFERENCE)


def test_same_row_cannot_carry_fake_join():
    with pytest.raises(ValueError,match="does not join"):
        bridge("same","role","A","B",[("t.id","t.id")],binding=Binding.SAME_ROW)


def test_missing_compound_endpoint_omits_whole_relation():
    schema = parse_ddl("""CREATE TABLE t (id int, region text, primary key(id,region));
           CREATE TABLE f(id int primary key, k int, region text,
                          foreign key(k,region) references t(id,region));""")
    schema.bind({"t":["id","region"],"f":["id","k"]})
    doc,coverage,_ = direct_mapping(schema)
    assert not doc["object_properties"] and coverage["fk_f_0"]==Loss.UNSUPPORTED


def test_duplicate_role_occurrences_are_not_a_pair_key():
    with ColumnarIndex(dict(a=[1,1,2],b=[2,2,3],ts=[8,9,9])) as x:
        assert not minimal_ucc(x,["a","b"]) and minimal_ucc(x,["a","ts"])


def test_role_attribute_is_kept_on_its_occurrence():
    schema = parse_ddl("""CREATE TABLE p (id int primary key);
        CREATE TABLE association (id int primary key, actor int references p(id),
        reviewer int references p(id), weight decimal(9,3));""").bind(
        {"p":["id"],"association":["id","actor","reviewer","weight"]})
    m,_,_ = direct_mapping(schema)
    attr = next(o for o in m["data_properties"] if o["property"]=="weight")
    assert attr["belongsToClassMap"]=="association_map" and attr["datatype"]==f"<{XSD}decimal>"
    assert {tuple(o["join"]) for o in m["object_properties"]}=={
        ("association.actor = p.id",),("association.reviewer = p.id",)}


def test_role_condition_needs_reachable_table():
    with pytest.raises(ValueError,match="condition column"):
        normalize(model(class_map("Email","Email",["person.id"],conditions="company.flag=1")))


def test_model_column_is_bound_to_the_actual_graph(tmp_path):
    (tmp_path/"person.csv").write_text("id,role\n1,editor\n")
    dm=build_direct(SourceRegistry(tmp_path).scan())
    bad=class_map("Person","Person",["person.id"],conditions="person.status='x'")
    with pytest.raises(ValueError,match="absent from native graph"):
        BurrCompiler(burr_reader,model=model(bad)).project(dm.graph)


def test_wrong_role_guard_causes_conditional_miss():
    with ColumnarIndex(dict(owner=[10,20,30])) as source,ColumnarIndex(dict(id=[10,20])) as dest:
        result=equality_join(source,dest,["owner"],["id"])
        assert result.zero==1 and result.multi==0
    finding=evaluate(Obligation("B",lower=1,upper=1),[1,1,0],applies=[True,False,True])
    assert finding.position==2 and finding.status=="VIOLATION"


def test_guards_can_overlap_without_exclusive_premise():
    with duckdb.connect() as con:
        out=adaptive_witness_verify("REPLAY",con,"""SELECT count(*) FILTER (WHERE writer AND editor) overlap_n,
            count(*) FILTER (WHERE NOT writer AND NOT editor) gap
            FROM (VALUES (true,false),(true,true),(false,false)) t(writer,editor)""")
        assert out.result.to_pylist()==[dict(overlap_n=1,gap=1)]


def test_unsupported_guard_never_becomes_unconditional():
    item=class_map("A","A",["a.id"])
    item["condition"]=["a.role IN ('x','y')"]
    with pytest.raises(ValueError,match="unsupported"):
        normalize(model(item))


def test_equal_counts_different_role_targets_are_not_equivalent():
    left=pa.table({"__rid":[0,1],"__tid":[1,2],"__target_id":["A","B"]})
    right=left.set_column(2,"__target_id",pa.array(["B","A"]))
    assert evaluate(Obligation("D"),[1,1],reference=left,actual=right).status=="VIOLATION"


def test_non_equi_join_must_retain_all_equality_pairs(tmp_path):
    (tmp_path/"a.csv").write_text("i,j,t\n1,2,3\n")
    (tmp_path/"b.csv").write_text("i,j,t\n1,2,6\n")
    dm=build_direct(SourceRegistry(tmp_path).scan())
    rel=relationship("r","a","b",[("i","i"),("j","j")],"NN",predicate="a.t<b.t")
    e=rel["custom_extensions"][0]
    e["data"]=json.dumps(dict(json.loads(e["data"]),condition="a.i=b.i AND a.t<b.t"))
    with pytest.raises(ValueError,match="incomplete non-equi"):
        OBCompiler(OfficialOB(dm.registry),dm.recovered,relations=[rel]).project(dm.graph)


@pytest.mark.parametrize("first,second",[("winner","loser"),("payer","payee"),("origin","destination")])
def test_distinct_roles_to_same_target_survive(tmp_path,first,second):
    from wg_experiments.validation.cases.helpers import model as build_tables
    rows = [f"P{i%12},"+("unknown" if i==35 else f"name{i%12}") for i in range(36)]
    target = "id,party_name\n"+"\n".join(f"P{i},name{i}" for i in range(12))
    result = build_tables(tmp_path,parties=target,events=f"{first}_id,{second}_name\n"+"\n".join(rows))
    chosen = [j for k in result.pool.links if (j:=result.pool.choices[k].values[result.solver.assignment[k]])]
    assert {j.source_cols for j in chosen} == {(first+"_id",),(second+"_name",)}
