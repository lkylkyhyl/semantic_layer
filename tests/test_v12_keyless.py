"""A repeated subject is not a physical key or a joinable target."""
import json

import pytest

from witnessgraph.build import build,compile_burr,compile_ob
from witnessgraph.compiler.semantic import ProgramIndex
from witnessgraph.compiler.ob_checks import _eob
from witnessgraph.ir import Completeness, EvidenceState, SourceBindingKind
from wg_experiments.validation.burr_reader import burr_reader
from wg_experiments.validation.cases.helpers import files,views
from wg_experiments.validation.official import OfficialOB


def select(req):
    return {"pick":"o0","cite":["e0"],"alt":[]}


def release(path,ddl,csv,client=None,level=Completeness.COMPLETE):
    reg = files(path/"source",{"schema.sql":ddl,**{name+".csv":text for name,text in csv.items()}},level)
    r = build(reg,mode="wg_27b_auto" if client else "l0_full",llm_client=client)
    ob,burr = compile_ob(r,OfficialOB(reg)),compile_burr(r,burr_reader)
    r.release(path/"run",ob,burr)
    assert ob.validation["passed"] and burr.validation["passed"]
    return r,ob.last_readback,burr.last_readback


@pytest.mark.parametrize("column,decl,values",[
    ("id","integer","10\n20\n10\n20"),("catalog_code","text","K9\nK7\nK7\nK9"),
    ("code","text","A\nB\nB\nC"),("serial","text UNIQUE","M1\nM2\nM3"),("id","integer","10\n11\n12")])
@pytest.mark.parametrize("client",[None,select])
def test_uri_for_unambiguous_business_identifiers_even_without_ddl_primary(tmp_path,column,decl,values,client):
    r,ob,doc = release(tmp_path,f"CREATE TABLE objects({column} {decl});",
                       {"objects":column+"\n"+values+"\n"},client,Completeness.SAMPLE)
    cls, = doc["classes"]
    assert cls["id"]==f"/@@objects.{column}@@" and "bNodeIdColumns" not in cls
    ds, = ob["semantic_model"]["datasets"]
    assert "primary_key" not in ds
    if len(set(values.splitlines()))<len(values.splitlines()):
        assert "unique_keys" not in ds and not r.pool.relations[0].keys
        entity, = views(r,"entity")
        assert ProgramIndex(r.graph).fact(entity,"LOGICAL_ID")["column"]==column
        assert entity.g!=entity.k


def test_repeated_determinant_without_claiming_ucc_or_multiplying_occurrences(tmp_path):
    r,ob,doc = release(tmp_path,"CREATE TABLE catalog(item_id text,item_name text,quantity int);",
        {"catalog":"item_id,item_name,quantity\nX,Paper,3\nY,Tape,3\nX,Paper,8\nY,Tape,8\nX,Paper,3\n"})
    assert doc["classes"][0]["id"]=="/@@catalog.item_id@@"
    assert not doc["object_properties"]
    assert not r.pool.relations[0].keys
    ds, = ob["semantic_model"]["datasets"]
    assert "unique_keys" not in ds
    assert any(c.get("identify_by")==["by_item_id"] for c in ob["ontology"]["ontology"])


@pytest.mark.parametrize("rows",[
    "01,Paper\n02,Tape\n01,Other\n02,Tape","01,Paper\n,Tape\n01,Paper\n,Tape",
    "01,Paper\nNA,Tape\n01,Paper\nNA,Tape","01,Paper\n01,Paper\n01,Paper"
])
def test_conflicting_missing_or_constant_identifiers_remain_occurrences(tmp_path,rows):
    r,_,doc = release(tmp_path,"CREATE TABLE things(item_id text,item_name text);",
                      {"things":"item_id,item_name\n"+rows+"\n"})
    assert not r.pool.relations[0].logical
    cls, = doc["classes"]
    assert cls["bNodeIdColumns"]==["things.item_id","things.item_name"] and not cls["id"]


@pytest.mark.parametrize("names",[("parent_id","child_id"),("node_id_parent","node_id_child"),
                                  ("student_id","course_id")])
def test_bridge_endpoints_bind_two_subjects_on_the_same_occurrence(tmp_path,names):
    a,b = names
    r,ob,doc = release(tmp_path,f"CREATE TABLE associations({a} int,{b} int);",
         {"associations":f"{a},{b}\n1,2\n1,3\n2,3\n2,4\n1,3\n"})
    assert not views(r,"relationship") and not ob["semantic_model"].get("relationships")
    v, = views(r,"SAME_ROW_RELATION")
    assert v.binding==SourceBindingKind.SAME_ROW and len(v.roles)==2
    assert {c["id"] for c in doc["classes"]}=={f"/@@associations.{c}@@" for c in names}
    edge, = doc["object_properties"]
    assert "join" not in edge and edge["belongsToClassMap"]!=edge["refersToClassMap"]
    assert any(m.get("link_mappings") for m in ob["mapping"]["concept_mappings"])


@pytest.mark.parametrize("rows",["1,2\n2,1\n1,2","1,1\n2,3\n2,3","1,2\n2,3\n3,1\n1,2"])
def test_parent_child_cycles_and_self_loops_do_not_publish(tmp_path,rows):
    r,_,doc = release(tmp_path,"CREATE TABLE nesting(parent_id int,child_id int);",
                      {"nesting":"parent_id,child_id\n"+rows+"\n"})
    assert not views(r,"SAME_ROW_RELATION") and not doc["object_properties"]


def test_schema_only_suffix_roles_keep_unobserved_support_and_no_fake_join(tmp_path):
    reg = files(tmp_path,{"schema.sql":"CREATE TABLE links(object_id_task int,master_id_group int);"
                 " CREATE TABLE tasks(object_id_task int,task_name text);"
                 " CREATE TABLE groups(master_id_group int,group_name text);",
                 "links.csv":"object_id_task,master_id_group\n","tasks.csv":"object_id_task,task_name\n",
                 "groups.csv":"master_id_group,group_name\n"},Completeness.SAMPLE)
    r = build(reg)
    c = compile_burr(r,burr_reader)
    r.release(tmp_path/"run",c)
    assert c.validation["passed"]
    facts = [e for e in r.graph.objects if getattr(e,"test",None) in
             ("LOGICAL_ENDPOINTS","LOGICAL_ID","SHARED_ID_DOMAIN")]
    assert {e.test for e in facts}=={"LOGICAL_ENDPOINTS","LOGICAL_ID","SHARED_ID_DOMAIN"}
    assert all(e.state==EvidenceState.UNOBSERVABLE for e in facts)
    assert all(json.loads(e.claim).get("overlap") is None for e in facts)
    assert not views(r,"relationship")
    assert all("join" not in e for e in c.last_readback["object_properties"])


@pytest.mark.parametrize("agree",[False,True])
def test_repeated_cross_table_namespace_uses_descriptions_not_an_exploding_join(tmp_path,agree):
    people = "user_id,user_name\nU1,Alex\nU2,Lee\nU1,Alex\nU2,Lee\n"
    elsewhere = people if agree else people.replace("Alex","Kai")
    ddl = "CREATE TABLE authors(user_id text,user_name text); CREATE TABLE guests(user_id text,user_name text);"
    r,_,doc = release(tmp_path,ddl,{"authors":people,"guests":elsewhere})
    shared = [e for e in r.graph.objects if getattr(e,"test",None)=="SHARED_ID_DOMAIN"]
    assert bool(shared)==agree and not views(r,"relationship")
    assert all(json.loads(e.claim)["overlap"]==2 for e in shared)
    assert not doc["object_properties"]


def test_declared_fk_paths_do_not_gain_a_second_same_row_link(tmp_path):
    r,_,doc = release(tmp_path,"CREATE TABLE x(id integer primary key); CREATE TABLE y(id integer primary key);"
        " CREATE TABLE xy(x_id integer references x(id), y_id integer references y(id));",
        {"x":"id\n1\n2\n","y":"id\n5\n6\n","xy":"x_id,y_id\n1,6\n1,5\n2,6\n1,5\n"})
    assert len(views(r,"relationship"))==2 and not views(r,"SAME_ROW_RELATION")
    assert len(doc["object_properties"])==2 and all(e.get("join") for e in doc["object_properties"])


@pytest.mark.parametrize("client",[None,select])
def test_repeated_described_subject_beats_unique_measure_extension(tmp_path,client):
    r,ob,doc = release(tmp_path,"CREATE TABLE lines(item_id text,item_name text,quantity int);",
         {"lines":"item_id,item_name,quantity\nX,x,2\nY,y,2\nX,x,3\nY,y,3\n"},client)
    rel, = r.pool.relations
    assert any(set(k.columns)=={"item_id","quantity"} for k in rel.keys)
    assert doc["classes"][0]["id"]=="/@@lines.item_id@@"
    ds, = ob["semantic_model"]["datasets"]
    assert "unique_keys" not in ds and "primary_key" not in ds
    assert r.solver.assignment[rel.id+":identity"]==rel.logical.id
    assert "grain" not in _eob(ds)


@pytest.mark.parametrize("client",[None,select])
def test_stable_endpoint_descriptions_follow_their_own_subjects(tmp_path,client):
    r,_,doc = release(tmp_path,"CREATE TABLE memberships(person_id text,person_name text,team_id text,team_name text);",
        {"memberships":"person_id,person_name,team_id,team_name\nA,a,X,x\nB,b,Y,y\nA,a,Y,y\nB,b,X,x\n"},client)
    assert len(doc["classes"])==2 and len(doc["object_properties"])==1
    subjects = {c["name"]:c["id"] for c in doc["classes"]}
    props = {p["column"]:subjects[p["belongsToClassMap"]] for p in doc["data_properties"]}
    assert props=={"memberships.person_name":"/@@memberships.person_id@@",
                   "memberships.team_name":"/@@memberships.team_id@@"}
    assert not views(r,"relationship")


@pytest.mark.parametrize("rows",[
    "1,a,2,b\n1,a,3,c\n2,b,1,a\n2,b,3,c",
    "1,a,2,b\n1,x,3,c\n2,b,4,d\n2,x,3,a"])
def test_weaker_role_template_cannot_reinstate_cycles_or_conflicts(tmp_path,rows):
    ddl = "CREATE TABLE path(parent_id int,parent_name text,child_id int,child_name text);"
    r,_,doc = release(tmp_path,ddl,{"path":"parent_id,parent_name,child_id,child_name\n"+rows+"\n"},select)
    assert not views(r,"SAME_ROW_RELATION") and not doc["object_properties"]


def test_ordinary_paired_categorical_codes_are_not_association_endpoints(tmp_path):
    r,_,doc = release(tmp_path,"CREATE TABLE valueset(type_code text,status_code text);",
        {"valueset":"type_code,status_code\na,on\nb,off\nb,on\na,on\n"})
    assert not views(r,"SAME_ROW_RELATION") and not doc["object_properties"]
    assert {p["column"] for p in doc["data_properties"]}=={"valueset.type_code","valueset.status_code"}


def test_schema_only_role_review_names_peers_and_preserves_absence(tmp_path):
    reg = files(tmp_path,{"schema.sql":"CREATE TABLE assignments(item_id int,group_id int);"
                 " CREATE TABLE items(item_id int,item_name text);"
                 " CREATE TABLE groups(group_id int,group_name text);",
                 "assignments.csv":"item_id,group_id\n","items.csv":"item_id,item_name\n",
                 "groups.csv":"group_id,group_name\n"},Completeness.SAMPLE)
    seen = []
    def choose(req):
        if req["options"] and req["options"][0][1]=="BUNDLE":
            seen.append(req)
        return select(req)
    r = build(reg,mode="wg_27b_auto",llm_client=choose)
    request, = seen
    _,kind,excerpt = request["evidence"][1]
    detail = json.loads(excerpt)
    assert kind=="HEADER" and detail["rows"] is None
    assert detail["roles_descriptions_peers"]==[["item_id",[],["items"]],["group_id",[],["groups"]]]
    v, = views(r,"SAME_ROW_RELATION")
    assert ProgramIndex(r.graph).fact(v,"LOGICAL_ENDPOINTS")["rows"] is None
    assert not views(r,"relationship")


@pytest.mark.parametrize("client",[None,select])
def test_logical_subject_and_physical_fact_grain_coexist(tmp_path,client):
    r,ob,doc = release(tmp_path,"CREATE TABLE logs(item_id text,item_name text,year int,quantity int);",
        {"logs":"item_id,item_name,year,quantity\nX,x,2020,3\nY,y,2020,3\nX,x,2021,5\nY,y,2021,5\n"},client)
    ds, = ob["semantic_model"]["datasets"]
    assert doc["classes"][0]["id"]=="/@@logs.item_id@@"
    assert _eob(ds)["grain_unique"] and set(_eob(ds)["grain"])=={"item_id","year"}
    assert "primary_key" not in ds and "unique_keys" not in ds
    assert any(c.get("identify_by")==["by_item_id"] for c in ob["ontology"]["ontology"])
    rel, = r.pool.relations
    assert r.solver.assignment[rel.id+":identity"] == rel.logical.id


def test_verified_target_composite_survives_logical_identity(tmp_path):
    r,ob,doc = release(tmp_path,
        "CREATE TABLE people(person_id text,person_name text,zone text,district text);"
        "CREATE TABLE entries(entry_id int primary key,person_id text,zone text,"
        "FOREIGN KEY(person_id,zone) REFERENCES people(person_id,zone));",
        {"people":"person_id,person_name,zone,district\nA,Al,N,d1\nA,Al,S,d2\nB,Bo,N,d1\nB,Bo,S,d2\n",
         "entries":"entry_id,person_id,zone\n1,A,N\n2,B,N\n3,A,S\n4,B,S\n5,A,N\n"})
    ds = next(d for d in ob["semantic_model"]["datasets"] if d["name"]=="people")
    assert _eob(ds)["grain_unique"] and set(_eob(ds)["grain"])=={"person_id","zone"}
    assert any(c.get("identify_by")==["by_person_id"] for c in ob["ontology"]["ontology"])
    assert any(c["id"]=="/@@people.person_id@@" for c in doc["classes"])


@pytest.mark.parametrize("level,years",[(Completeness.SAMPLE,[2020,2020,2021,2021]),
                                         (Completeness.COMPLETE,[None,2020,2021,2021])])
def test_nullable_or_partial_ucc_is_not_promoted(tmp_path,level,years):
    import pyarrow as pa
    import pyarrow.parquet as pq
    from witnessgraph.registry import SourceRegistry
    data = pa.table(dict(item_id=["X","Y","X","Y"],item_name=["x","y","x","y"],year=years))
    pq.write_table(data,tmp_path/"logs.parquet")
    reg = SourceRegistry(tmp_path).scan(completeness=level)
    result = build(reg)
    assert result.pool.relations[0].logical
    ds, = compile_ob(result,OfficialOB(reg)).project(result.graph).documents["semantic_model"]["datasets"]
    assert not _eob(ds).get("grain_unique") and "unique_keys" not in ds


def test_ambiguous_calendar_extensions_are_not_selected_by_order(tmp_path):
    _,ob,_ = release(tmp_path,"CREATE TABLE rows(item_id text,item_name text,start_year int,end_year int);",
        {"rows":"item_id,item_name,start_year,end_year\nA,Al,2010,2020\nB,Bo,2010,2020\n"
                "A,Al,2011,2021\nB,Bo,2011,2021\n"})
    ds, = ob["semantic_model"]["datasets"]
    assert not _eob(ds).get("grain_unique")


@pytest.mark.parametrize("second,allowed", [("district",True), ("quantity",False)])
def test_incoming_key_can_be_independent_of_logical_subject_but_not_a_measure(tmp_path,second,allowed):
    ddl = (f"CREATE TABLE assignments(person_id text,person_name text,zone text,{second} int);"
           f"CREATE TABLE entries(entry_id int primary key,zone text,{second} int,"
           f"FOREIGN KEY(zone,{second}) REFERENCES assignments(zone,{second}));")
    data = {"assignments":f"person_id,person_name,zone,{second}\nA,Al,N,1\nA,Al,N,2\nB,Bo,S,1\nB,Bo,S,2\n",
            "entries":f"entry_id,zone,{second}\n1,N,1\n2,N,2\n3,S,1\n4,S,2\n5,N,1\n"}
    r,ob,_ = release(tmp_path,ddl,data)
    rel = next(t for t in r.pool.relations if t.name=="assignments")
    assert r.solver.assignment[rel.id+":identity"] == rel.logical.id
    ds = next(d for d in ob["semantic_model"]["datasets"] if d["name"]=="assignments")
    assert any(c.get("identify_by")==["by_person_id"] for c in ob["ontology"]["ontology"])
    if allowed:
        assert _eob(ds)["grain_unique"] and set(_eob(ds)["grain"])=={"zone",second}
    else:
        assert "grain" not in _eob(ds)


def test_semantic_missing_value_cannot_complete_a_physical_grain(tmp_path):
    _,ob,_ = release(tmp_path,
        "CREATE TABLE assignments(person_id text,person_name text,zone text);"
        "CREATE TABLE entries(entry_id int primary key,person_id text,zone text,"
        "FOREIGN KEY(person_id,zone) REFERENCES assignments(person_id,zone));",
        {"assignments":"person_id,person_name,zone\nA,Al,N\nA,Al,S\nB,Bo,N\nB,Bo,?\n",
         "entries":"entry_id,person_id,zone\n1,A,N\n2,B,N\n3,A,S\n4,A,N\n"})
    ds = next(d for d in ob["semantic_model"]["datasets"] if d["name"]=="assignments")
    assert "grain" not in _eob(ds)
