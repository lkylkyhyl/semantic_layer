from copy import deepcopy
import json

import pytest

from witnessgraph.compiler.burr import XSD, BurrCompiler, atoms, bridge, class_map, normalize
from witnessgraph.compiler.dab import DABCompiler
from witnessgraph.compiler.ob import OBCompiler, DATATYPES, CARDINALITY, field, relationship
from witnessgraph.compiler.ob_checks import check_documents
from witnessgraph.compiler.readback import prepare, roundtrip
from witnessgraph.ir import SourceBindingKind as Binding
from witnessgraph.registry import SourceRegistry
from witnessgraph.recovery import recover
from witnessgraph.runtime.catalog import size, WitnessGraphLayer
from wg_experiments.validation.official import OfficialOB, catalog
from wg_experiments.validation.burr_reader import burr_reader
from wg_experiments.controls.e0 import E0_UNRECOVERABLE, compile_control


@pytest.fixture
def ob(tmp_path):
    lake = tmp_path / "lake"
    lake.mkdir()
    for i in [0,1]:
        (lake/f"event_{i}.csv").write_text(f"Owner,Region,Value\n{i},US,0.5\n")
    (lake/"person.csv").write_text("id,Region\n0,US\n1,US\n")
    r = SourceRegistry(lake).scan()
    return OfficialOB(r), recover(r)


def test_ob_roundtrip(ob, tmp_path):
    rel = relationship("owner", "event", "person", [("owner","id"),("region","region")], "NU")
    c = OBCompiler(*ob, keys={"person":{"primary_key":("id","region"),"grain":["id"],"grain_unique":True}},
                   relations=[rel])
    d = tmp_path/"output"
    p = prepare(c,None,d)
    loss = roundtrip(c,p,d,"abc")
    assert c.validation["official_sql_validation"] == "SKIPPED"
    assert c.validation["wg_duckdb_validation"] == "PASSED" and c.validation["matches"] == {"owner":2}
    assert len(loss.emitted) == 9 and not loss.omitted
    ds = p.documents["semantic_model"]["datasets"][0]
    ext, = ds["custom_extensions"]
    assert json.loads(ext["data"])["raw"]["path"] == "event_*.csv"


def test_ob_requires_with_inheritance(ob,tmp_path):
    concepts = [{"concept":"Bounded","type":"ValueType","requires":["CAST(value AS DECIMAL) BETWEEN 0 AND 1"]},
                {"concept":"Amount","type":"ValueType","extends":["Bounded"]}]
    mappings = [{"concept":"Amount","object_mappings":[{"expression":"event.value"}]}]
    c = OBCompiler(*ob,concepts=concepts,mappings=mappings,samples={"Bounded":(1,2)})
    d = tmp_path/"o"
    p = prepare(c,None,d)
    roundtrip(c,p,d,"h")
    assert c.validation["requires"] == 1
    c.samples["Bounded"] = (0,1)
    with pytest.raises(ValueError,match="fixture mismatch"):
        c.validate(d)


@pytest.mark.parametrize("requires",["TRUE","1=1","value IS NOT NULL","value <> ''","length(value) > 0"])
def test_ob_trivial_requires(ob,requires):
    c = OBCompiler(*ob,concepts=[{"concept":"C","type":"ValueType","requires":[requires]}])
    with pytest.raises(ValueError,match="requires"):
        c.project(None)


def test_conditional_roles_and_duplicate_extensions(ob):
    owner = {"concept":"Owner","type":"EntityType","relationships":[{"name":"owns","roles":[{"name":"owned","concept":"Item"}]}]}
    cond = dict(target="Owner.owns",when="event.value IS NOT NULL",roles={"Owner":"event.owner","owned":"event.region"})
    c = OBCompiler(*ob, concepts=[owner,{"concept":"Item","type":"EntityType"}], conditional=[cond])
    doc = c.project(None).documents
    ds = doc["semantic_model"]["datasets"][0]
    ds["custom_extensions"] *= 2
    with pytest.raises(ValueError,match="merged"):
        check_documents(doc,DATATYPES)
    del cond["roles"]["owned"]
    with pytest.raises(ValueError,match="roles"):
        c.project(None)


def test_ob_non_equi_and_types():
    assert len(DATATYPES) == 10 and set(CARDINALITY) == {"UU","UN","NU","NN"}
    rel = relationship("r","a","b",[("id","id")],"NN",predicate="a.y < b.y")
    ext = json.loads(rel["custom_extensions"][0]["data"])
    assert ext["condition"] == "a.id = b.id AND (a.y < b.y)"
    with pytest.raises(ValueError):
        field("x","a","int")
    with pytest.raises(ValueError):
        relationship("r","a","a",[("x","x")],"UU")


def model():
    return {"classes":[class_map("A","Alpha",["a.id","a.reg"],conditions="a.kind = 'x' AND a.k = 1"),
                       class_map("B","Beta",["b.id","b.reg"])],
            "object_properties":[bridge("AB","link","A","B",[("a.bid","b.id"),("a.reg","b.reg")])],
            "data_properties":[dict(mapping_id="Label", property="label", belongsToClassMap="A",
                                    column="a.label",datatype=f"<{XSD}string>")],"translation_tables":[]}


def test_burr_triple_readback_and_e0(tmp_path):
    m = model()
    c = BurrCompiler(burr_reader, model=m)
    d = tmp_path/"a"
    p = prepare(c,None,d)
    roundtrip(c,p,d,"h")
    assert c.validation["datatype_iris"] == 1 and c.validation["datatype_missing_in_object"] == 1
    assert (d/"projection.ttl").is_file()
    assert not (d/"output.ttl").exists()
    m["classes"][0]["condition"] = "a.kind = 'x' AND a.k = 1"
    m["data_properties"][0]["datatype"] = "xsd:string"
    before = deepcopy(m)
    e = compile_control(m,c,tmp_path/"e")
    assert e.status == "COMPILED" and m == before
    assert c.readback(tmp_path/"e") == model()
    assert compile_control({},c,d).status == E0_UNRECOVERABLE


def test_burr_case_sensitive_literal(tmp_path):
    m = model()
    m["classes"][0]["condition"] = ["a.kind = 'X'"]
    c = BurrCompiler(burr_reader,model=m)
    p = prepare(c,None,tmp_path)
    with pytest.raises(ValueError,match="condition"):
        roundtrip(c,p,tmp_path,"h")


def test_zero_join_and_self_reference(tmp_path):
    m = model()
    m["classes"].append(class_map("Role","Partner",["a.id","a.reg"]))
    m["object_properties"].append(bridge("RoleRef","role","A","Role",binding=Binding.SAME_ROW))
    m["object_properties"].append(bridge("Boss","boss","A","A",[("a.boss","a.id")],binding=Binding.SELF_REFERENCE))
    c = BurrCompiler(burr_reader,model=m)
    p = prepare(c,None,tmp_path)
    roundtrip(c,p,tmp_path,"h")
    assert "join" not in m["object_properties"][1]
    assert m["object_properties"][2]["join"] == ["a.boss = a.id"]
    with pytest.raises(ValueError):
        bridge("Boss","boss","A","A",[("a.id","a.id")],binding=Binding.SELF_REFERENCE)


def test_translation_table(tmp_path):
    m = model()
    m["translation_tables"] = [dict(name="Labels",translations=[dict(databaseValue="x",targetValue="label")])]
    m["data_properties"][0]["translateWith"] = "Labels"
    c = BurrCompiler(burr_reader,model=m)
    p = prepare(c,None,tmp_path)
    roundtrip(c,p,tmp_path,"h")


def test_unsupported_conditions_and_duplicate_ids():
    for expr in ("x", "a.x IS NULL", "a.x=1 OR a.x=2", "a.x BETWEEN 1 AND 2", "a.x IN (1,2)"):
        with pytest.raises(ValueError):
            atoms(expr)
    assert atoms("t.x='foo AND bar' AND t.ok=1") == ["t.x = 'foo AND bar'","t.ok = 1"]
    m = model()
    m["data_properties"][0]["mapping_id"] = "A"
    with pytest.raises(ValueError):
        normalize(m)


def contract():
    return dict(sources=[dict(id="src",name="events",fields=["amount"])],
                nodes=[dict(id="r",op="SCAN",args=["src"],dtype="REL"),
                       dict(id="x",op="COL",args=["r","amount"],dtype="DECIMAL"),
                       dict(id="m",op="SUM",args=["x"],dtype="DECIMAL",deps=["p","check"])],
                catalog=[dict(id="m",kind="term",name="Total",aliases=["cost"]),dict(id="x",kind="term",name="Amount")],
                params=[dict(id="p",policy="REQUIRED")],checks=[dict(id="check",status="PASS")])


def test_catalog_wrapped_roundtrip(tmp_path):
    c = DABCompiler(contract(),catalog)
    p = prepare(c,None,tmp_path)
    roundtrip(c,p,tmp_path,"h")
    layer = WitnessGraphLayer(contract())
    assert not hasattr(layer,"store")
    wrapped = catalog(layer)
    assert wrapped.execute("browse_semantics",{"query":"cost"})["items"][0]["id"] == "m"
    result = wrapped.execute("resolve_semantics",{"mentions":["m"]})
    assert result["complete"] and not result["executable"] and size(result) <= 8000
    assert layer.resolve(["m"],{"params":{"p":1}})["executable"]
    assert {n["id"] for n in result["nodes"]} == {"x","m","r"} and result["checks"]
    assert result["sources"][0]["fields"] == ["amount"]


def test_budget_whole_root_degradation():
    data = contract()
    data["nodes"][0]["description"] = "字"*50000
    p = WitnessGraphLayer(data).resolve(["m"])
    assert p["complete"] and size(p) < 8000
    data["nodes"][0]["literal"] = "字"*50000
    p = WitnessGraphLayer(data).resolve(["m"])
    assert not p["complete"] and not p["executable"] and "x" in p["missing"]
    assert not p["nodes"] and size(p) <= 16000


def test_missing_nodes_and_cycles():
    source = contract()
    source["nodes"][1]["args"][0] = "absent"
    assert WitnessGraphLayer(source).resolve(["m"])["missing"] == ["absent"]
    source["nodes"][1]["args"][0] = "m"
    with pytest.raises(ValueError):
        WitnessGraphLayer(source)


def test_derived_metric_and_cross_source_condition(ob, tmp_path):
    from witnessgraph.compiler.ob import expression
    relationship_ = relationship("owner", "event", "person", [("owner","id")], "NU")
    owner = {"concept":"Owner","type":"EntityType","relationships":[
        {"name":"has","verbalizes":["Owner has Item"],"roles":[{"name":"owned","concept":"Item"}]}]}
    cm = dict(target="Owner.has", when="person.id = '1'", roles={"Owner":"person.id","owned":"event.owner"})
    metric = {"name":"amount", "expression":expression("SUM(CAST(event.value AS DECIMAL(10,2)))")}
    c = OBCompiler(*ob,concepts=[owner,{"concept":"Item","type":"EntityType"}],
                   conditional=[cm],metrics=[metric],relations=[relationship_])
    d = tmp_path/"out"
    p = prepare(c,None,d)
    roundtrip(c,p,d,"h")
    assert c.validation["metrics"]["amount"] == 1 and c.validation["conditional_rows"] == [1]


def test_constant_aggregate_is_not_bound_measure(ob):
    from witnessgraph.compiler.ob import expression
    with pytest.raises(ValueError,match="bound dataset fields"):
        OBCompiler(*ob,metrics=[dict(name="v",expression=expression("SUM(1)"))]).project(None)


def test_non_equi_real_execution(ob,tmp_path):
    rel = relationship("filter", "event", "person", [("region","region")], "NN",predicate="event.owner > person.id")
    c = OBCompiler(*ob,relations=[rel])
    p = prepare(c,None,tmp_path)
    roundtrip(c,p,tmp_path,"h")
    assert c.validation["matches"] == {"filter":1}


def test_ambiguous_raw_files_rejected_before_reader(ob):
    c = OBCompiler(*ob)
    doc = c.project(None).documents
    item = doc["semantic_model"]["datasets"][0]["custom_extensions"][0]
    data = json.loads(item["data"])
    data["raw"]["files"] = ["event_0.csv","event_1.csv"]
    item["data"] = json.dumps(data)
    with pytest.raises(ValueError,match="raw.path"):
        check_documents(doc,DATATYPES)


def test_ob_e0_roundtrip_fresh_compiler(ob,tmp_path):
    raw = OBCompiler(*ob).project(None).documents
    raw["semantic_model"]["datasets"][0]["fields"][0]["datatype"] = "varchar"
    raw["mapping"]["concept_mappings"][0]["object_mappings"][0]["expression"] = "owner"
    c = OBCompiler(*ob)
    result = compile_control(raw,c,tmp_path)
    assert result.status == "COMPILED"
    assert c.validation["rows"] == {"event":2,"person":2}
    assert c.readback(tmp_path)["mapping"]["concept_mappings"][0]["object_mappings"][0]["expression"] == "event.owner"


def test_e0_retains_ambiguous_field_as_failure(ob,tmp_path):
    doc = OBCompiler(*ob).project(None).documents
    doc["mapping"]["concept_mappings"][0]["object_mappings"][0]["expression"] = "region"
    assert compile_control(doc,OBCompiler(*ob),tmp_path).status == E0_UNRECOVERABLE


def test_e0_no_unregistered_glob(ob,tmp_path):
    doc = OBCompiler(*ob).project(None).documents
    item = doc["semantic_model"]["datasets"][0]["custom_extensions"][0]
    ext = json.loads(item["data"])
    ext["raw"]["path"] = "../*.csv"
    item["data"] = json.dumps(ext)
    assert compile_control(doc,OBCompiler(*ob),tmp_path).status == E0_UNRECOVERABLE


def test_dab_e0_preserves_required_parameter(tmp_path):
    doc = contract()
    c = DABCompiler(doc,catalog)
    assert compile_control(doc,c,tmp_path).status == "COMPILED"
    assert c.readback(tmp_path) == doc and not WitnessGraphLayer(doc).resolve(["m"])["executable"]


def test_ob_project_is_bound_to_native_source(ob):
    from wg_experiments.controls.l0_dm import build_direct
    from dataclasses import replace
    r = SourceRegistry(ob[0].root).scan()
    direct = build_direct(r,ob[1])
    c = OBCompiler(*ob)
    c.project(direct.graph)
    foreign = replace(direct.graph, objects=direct.graph.objects[1:])
    with pytest.raises(ValueError,match="unbound physical"):
        c.project(foreign)
    ob[1]["person.csv"].tables[0].rows += 1
    with pytest.raises(ValueError,match="reader differs"):
        c.project(direct.graph)


def test_dab_source_must_match_native_fields(ob):
    from wg_experiments.controls.l0_dm import build_direct
    graph = build_direct(SourceRegistry(ob[0].root).scan(),ob[1]).graph
    with pytest.raises(ValueError,match="contract source"):
        DABCompiler(contract(),catalog).project(graph)


def test_burr_schema_must_match_declarations(tmp_path):
    from wg_experiments.controls.l0_dm import build_direct
    (tmp_path/"schema.sql").write_text("CREATE TABLE t (id int primary key, x text);")
    (tmp_path/"t.csv").write_text("id,x\n1,ok\n")
    d = build_direct(SourceRegistry(tmp_path).scan())
    compiler = BurrCompiler(burr_reader,schema=d.schema)
    compiler.project(d.graph)
    d.schema.tables["t"].primary_key = ("x",)
    with pytest.raises(ValueError,match="declarations"):
        compiler.project(d.graph)


def test_cross_table_without_join_rejected():
    m = model()
    del m["object_properties"][0]["join"]
    with pytest.raises(ValueError,match="unbound target"):
        normalize(m)


def test_data_property_owner_rejected():
    m = model()
    m["data_properties"][0]["column"] = "b.label"
    with pytest.raises(ValueError,match="unbound data"):
        normalize(m)


def test_disconnected_join_rejected():
    m = model()
    m["object_properties"][0]["join"].append("outside.id = other.id")
    with pytest.raises(ValueError,match="disconnected"):
        normalize(m)


def test_ternary_reification_and_attribute_roundtrip(tmp_path):
    m = model()
    m["classes"] += [class_map("C","Gamma",["c.id"]),class_map("Fact","Fact",["f.event_id"])]
    for cls in "ABC":
        name = cls.lower()
        m["object_properties"].append(bridge("plays_"+cls,"plays_"+cls,"Fact",cls,[(f"f.{name}_id",name+".id")]))
    m["data_properties"].append(dict(mapping_id="Weight",property="weight",belongsToClassMap="Fact",
                                     column="f.weight",datatype=f"<{XSD}decimal>"))
    c = BurrCompiler(burr_reader,model=m)
    p = prepare(c,None,tmp_path)
    roundtrip(c,p,tmp_path,"h")
    assert c.validation["classes"] == 4 and c.validation["properties"] == 6


def test_invalid_physical_field_blocks_contract():
    doc = contract()
    doc["nodes"][1]["args"][1] = "missing"
    result = WitnessGraphLayer(doc).resolve(["m"])
    assert result["missing"] == ["src.missing"] and not result["complete"]


def test_missing_check_not_treated_as_policy_literal():
    doc = contract()
    doc["nodes"][2]["checks"] = ["missing_id"]
    result = WitnessGraphLayer(doc).resolve(["m"],{"params":{"p":1}})
    assert not result["complete"] and result["missing"] == ["missing_id"]


def test_unsafe_condition_does_not_execute(ob):
    owner = {"concept":"Owner","type":"EntityType"}
    cm = dict(target="Owner",when="event.value IS NULL; SELECT 1",roles={"Owner":"event.owner"})
    with pytest.raises(ValueError,match="SQL expression"):
        OBCompiler(*ob,concepts=[owner],conditional=[cm]).project(None)


def test_ob_grain_is_checked_independently_of_identity(ob,tmp_path):
    compiler = OBCompiler(*ob,keys={"person":{"unique_keys":[["id"]],"grain":["region"],"grain_unique":True}})
    target = tmp_path/"projection"
    projection = prepare(compiler,None,target)
    with pytest.raises(ValueError,match="key not unique"):
        roundtrip(compiler,projection,target,"test")


def test_ob_grain_uniqueness_is_a_boolean(ob):
    with pytest.raises(ValueError,match="boolean"):
        OBCompiler(*ob,keys={"person":{"grain":["id"],"grain_unique":"false"}}).project(None)
