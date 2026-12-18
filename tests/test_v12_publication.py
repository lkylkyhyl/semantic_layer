"""Adversarial publication and evidence tests with synthetic data only."""
import pytest

from witnessgraph.build import build, compile_burr
from witnessgraph.compiler.burr import normalize, publication_role, reference_columns
from witnessgraph.ir import Backbone, Completeness, DecisionSlot, EvidenceState
from wg_experiments.validation.cases.helpers import files, model, views


def pick(req):
    opts = req["options"]
    opt = next((x for x in opts if x[1] in ("BIND","GUARD","SUBTYPE")),opts[0])
    stats = [x[0] for x in req["evidence"] if x[1]=="STAT"]
    return {"pick":opt[0],"cite":stats[:1] or ["e0"],"alt":[]}


def published(r):
    return compile_burr(r,None).project(r.graph).documents


def test_weak_sampled_business_literal_is_independent_of_join(tmp_path):
    values = [f"T{k*13}" for k in range(18)]
    reg = files(tmp_path,{"schema.sql":"CREATE TABLE labels(code text primary key);"
                         "CREATE TABLE records(id integer primary key, tag text);",
                         "labels.csv":"code\n"+"\n".join(values),
                         "records.csv":"id,tag\n"+"\n".join(f"{i},{v}" for i,v in enumerate(values*4))},
                Completeness.SAMPLE)
    for mode in ("l0_full","wg_27b_auto"):
        r = build(reg,mode=mode,llm_client=pick)
        doc = published(r)
        assert any(o.get("join")==["records.tag = labels.code"] for o in doc["object_properties"])
        assert "records.tag" in {f["column"] for f in doc["data_properties"]}


def test_partial_and_weak_edges_cannot_consume_declared_roles():
    bridges = [dict(mapping_id=str(i),belongsToClassMap="t_map",refersToClassMap="a_map",
                    join=[f"t.{c} = a.id"]) for i,c in enumerate(("creator","amount","editor_id","code"))]
    claims = {str(i):dict(kind="STRICT_FK",target_unique=True) for i in range(1,4)}
    claims["3"]["kind"] = "PARTIAL_REF"
    roles = reference_columns(bridges,{"0"},claims)
    ddl = {"columns":dict.fromkeys(("creator","amount","editor_id","code"),"INT")}
    assert [publication_role(ddl,"t",c,roles.get("t."+c)) for c in ddl["columns"]]==[
        "REFERENCE","ATTRIBUTE","REFERENCE","ATTRIBUTE"]


@pytest.mark.parametrize("col",["kind","type","status","category"])
@pytest.mark.parametrize("declaration",["text","enum('standard','premium')"])
def test_ordinary_categorical_attribute_survives_even_an_aggressive_vote(tmp_path,col,declaration):
    source = files(tmp_path,{"schema.sql":f"CREATE TABLE items(id INT PRIMARY KEY,{col} {declaration});",
                            "items.csv":f"id,{col}\n1,standard\n2,premium\n3,standard\n4,premium\n"})
    r = build(source,mode="wg_27b_auto",llm_client=pick)
    assert not views(r,"GUARDED_CONSTANT") and not views(r,"GUARDED_SUBTYPE")
    doc = published(r)
    assert not doc["object_properties"] and len(doc["classes"])==1
    assert {p["column"] for p in doc["data_properties"]}=={"items."+col}


def test_boolean_and_explicit_role_change_can_still_publish(tmp_path):
    source = files(tmp_path,{"schema.sql":"CREATE TABLE users(id INT PRIMARY KEY,has_permit BOOLEAN,"
                            " role enum('visitor','member'),status text);",
                            "users.csv":"id,has_permit,role,status\n1,true,visitor,a\n2,false,member,b\n"
                                        "3,true,member,b\n4,false,visitor,a\n"})
    r = build(source,mode="wg_27b_auto",llm_client=pick)
    doc = published(r)
    assert len(doc["classes"])==3
    assert len(doc["object_properties"])==1
    assert doc["object_properties"][0]["condition"]==["users.has_permit = 'true'"]
    assert {p["column"] for p in doc["data_properties"]}=={"users.status"}
    assert normalize(doc)==doc


def adversarial_tie(path, *, partial=False, role="delegate", name="actors"):
    values = [f"X{k*17}" for k in range(12)]
    keys = values*4 + (["orphan"] if partial else [])
    return files(path,{"schema.sql":f"CREATE TABLE {name}(id text primary key);"
                       "CREATE TABLE agents(id text primary key);"
                       f"CREATE TABLE books(number int primary key,{role} text);",
                       f"{name}.csv":"id\n"+"\n".join(values),
                       "agents.csv":"id\n"+"\n".join(values+["extra"]),
                       "books.csv":f"number,{role}\n"+"\n".join(f"{i},{v}" for i,v in enumerate(keys))},
                 Completeness.SAMPLE)


@pytest.mark.parametrize("partial",[True,False])
def test_reciting_equal_statistics_cannot_open_or_promote_a_tied_edge(tmp_path,partial):
    r = build(adversarial_tie(tmp_path,partial=partial),mode="wg_27b_auto",llm_client=pick)
    key, = r.pool.contested
    assert len(r.pool.contested[key])==2
    assert r.solver.assignment[key]=="OFF" and r.solver.backbone[key]==Backbone.UNDERDETERMINED
    for epoch in r.epochs:
        slot, = [o for o in epoch.graph.objects if isinstance(o,DecisionSlot) and o.kind=="join_key"]
        assert slot.selected=="OFF" and slot.state==EvidenceState.UNDERDETERMINED
    assert not published(r)["object_properties"]
    assert r.epoch_telemetry[2]["llm_usage"]["calls"]==0


def test_unambiguous_table_role_beats_the_otherwise_equal_candidate(tmp_path):
    r = build(adversarial_tie(tmp_path,role="actor_id"),mode="wg_27b_auto",llm_client=pick)
    joins = [edge.get("join") for edge in published(r)["object_properties"]]
    assert joins==[["books.actor_id = actors.id"]]


def test_declarations_never_compete_with_one_another(tmp_path):
    r = model(tmp_path,sql="CREATE TABLE a(id int primary key);CREATE TABLE b(id int primary key);"
              "CREATE TABLE refs(owner int references a(id), foreign key(owner) references b(id));",
              a="id\n1\n2",b="id\n1\n2",refs="owner\n1\n2\n1")
    assert not r.pool.contested and len(published(r)["object_properties"])==2
    assert not any(p["column"]=="refs.owner" for p in published(r)["data_properties"])


def review_inputs(path, distinguish=True):
    codes = [f"X-{i:03}" for i in range(12)]
    labels = [f"label{i}" for i in range(12)]
    def table(keys,names):
        return "id,label\n"+"\n".join(f"{k},{v}" for k,v in zip(keys,names))
    alternative = list(reversed(labels)) if distinguish else labels
    return files(path,{"schema.sql":"CREATE TABLE first_list(id text primary key,label text);"
                       "CREATE TABLE second_list(id text primary key,label text);"
                       "CREATE TABLE logs(item_code text,label text);",
                       "first_list.csv":table(codes,labels),"second_list.csv":table(codes,alternative),
                       "logs.csv":table(codes*3,labels*3).replace("id,label","item_code,label")},
                 Completeness.SAMPLE)


@pytest.mark.parametrize("distinct,cite,expected",[(True,True,1),(True,False,0),(False,True,0)])
def test_targeted_second_epoch_requires_new_cited_discrimination(tmp_path,distinct,cite,expected):
    calls = []
    def choose(req):
        if req["task"]=="L2ConflictArbitration":
            calls.append(req)
            return dict(pick="o0",cite=["e0" if cite else "e1"],alt=[])
        return pick(req)
    result = build(review_inputs(tmp_path,distinct),mode="wg_27b_auto",llm_client=choose)
    last = result.epoch_telemetry[2]
    assert last["structural_reviews"]==len(calls)==int(distinct)
    assert last["llm_usage"]["calls"]==int(distinct)
    assert last["review_changes"]==expected
    if distinct:
        assert calls[0]["evidence"][0][1]=="WITNESS"
        assert "comparisons" in calls[0]["evidence"][0][2]
    joins = [eq for r in published(result)["object_properties"] for eq in r.get("join",())]
    assert ("logs.item_code = first_list.id" in joins)==bool(expected)
    assert not any(s=="logs.item_code = second_list.id" for s in joins)
    assert not any("fallback" in e for e in result.epoch_telemetry)


@pytest.mark.parametrize("degree,statement,review",[
    (3,"the business identifier for this record",1),
    (2,"the business identifier for this record",0),
    (3,"not a business identifier",0),
    (3,"an alternative internal designation",0)])
def test_document_identity_review_needs_impact_and_a_positive_claim(tmp_path,degree,statement,review):
    refs = ",".join(f"p{i} int REFERENCES groups(id)" for i in range(degree))
    data = ["account_id,badge_key,"+",".join("p"+str(i) for i in range(degree))]
    for k in range(20):
        data.append(f"A-{k},B{k},"+",".join(str((i+k)%10+1) for i in range(degree)))
    reg = files(tmp_path,{"schema.sql":"CREATE TABLE groups(id int primary key);"
                    f"CREATE TABLE owners(account_id text NOT NULL UNIQUE,badge_key text NOT NULL UNIQUE,{refs});",
                   "groups.csv":"id\n"+"\n".join(str(i+1) for i in range(10)),
                   "owners.csv":"\n".join(data),"readme.md":f"# Owners\n\nbadge_key: {statement}.\n"},
                Completeness.SAMPLE)
    r = build(reg,mode="wg_27b_auto",llm_client=pick)
    assert r.epoch_telemetry[2]["structural_reviews"]==review
    slot = next(rel.id+":identity" for rel in r.pool.relations if rel.name=="owners")
    if review:
        assert r.solver.backbone[slot]==Backbone.DETERMINED
        assert r.pool.choices[slot].values[r.solver.assignment[slot]].columns==("badge_key",)
    else:
        assert r.solver.backbone[slot]==Backbone.UNDERDETERMINED


@pytest.mark.parametrize("agree",[True,False])
def test_subset_description_adds_independent_inheritance_evidence(tmp_path,agree):
    data = {"schema.sql":"CREATE TABLE staff(id text primary key,label text);"
             "CREATE TABLE managers(id text primary key references staff(id),label text,floor int);",
            "staff.csv":"id,label\nA,Alpha\nB,Beta\nC,Gamma\nD,Delta\nE,Other\n",
            "managers.csv":"id,label,floor\nA,Alpha,1\nB,Beta,3\nC,"+("Gamma" if agree else "wrong")+",4\n"}
    r = build(files(tmp_path,data,Completeness.SAMPLE),mode="wg_27b_auto",llm_client=pick)
    assert r.epoch_telemetry[2]["structural_reviews"]==int(agree)
    slot, = [k for k in r.pool.domains if k.endswith(":layout")]
    assert r.solver.assignment[slot]==("PK_INHERITANCE" if agree else "LOCAL")
    assert any(e.test=="SUBSET_DESCRIPTION" for e in r.pool.choices[slot].evidence)==agree


@pytest.mark.parametrize("doc,expected",[
    ("references first_list",True),("never references first_list",False),
    ("references first_list or second_list",False)])
def test_target_document_must_single_out_one_candidate(tmp_path,doc,expected):
    reg = review_inputs(tmp_path,False)
    (reg.root/"readme.md").write_text(f"# Logs\n\nitem_code: {doc}.\n")
    from witnessgraph.registry import SourceRegistry
    reg = SourceRegistry(reg.root).scan()
    r = build(reg,mode="wg_27b_auto",llm_client=pick)
    assert r.epoch_telemetry[2]["structural_reviews"]==int(expected)
    pairs = [eq for edge in published(r)["object_properties"] for eq in edge.get("join",())]
    assert ("logs.item_code = first_list.id" in pairs)==expected
    assert "logs.item_code = second_list.id" not in pairs


def test_pruned_competitor_cannot_be_mistaken_for_a_losing_target(tmp_path):
    from witnessgraph.config import JOIN_CANDIDATES
    inputs = {"logs.csv":"delegate\n"+"\n".join(f"X-{i}" for i in range(12))+"\nX-1\nX-2"}
    sql = ["CREATE TABLE logs(delegate text);"]
    for i in range(JOIN_CANDIDATES+1):
        sql.append(f"CREATE TABLE list_{i}(id text primary key);")
        inputs[f"list_{i}.csv"]="id\n"+"\n".join(f"X-{k}" for k in range(12))
    inputs["schema.sql"]="".join(sql)
    r = build(files(tmp_path,inputs,Completeness.SAMPLE),mode="wg_27b_auto",llm_client=pick)
    k, = r.pool.contested
    assert len(r.pool.contested[k])==JOIN_CANDIDATES+1
    assert len(r.pool.domains[k])==JOIN_CANDIDATES+1  # bounded choices plus OFF
    assert r.solver.assignment[k]=="OFF" and r.epoch_telemetry[2]["structural_reviews"]==0
