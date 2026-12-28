"""Conditional membership, unary facts and source-filtered references on synthetic rows."""
from dataclasses import replace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from witnessgraph.build import build, compile_burr, compile_ob
from witnessgraph.compiler.base import Loss
from witnessgraph.compiler.ob import DATATYPES, extension
from witnessgraph.compiler.ob_checks import _eob, check_documents
from witnessgraph.compiler.semantic import ProgramIndex
from witnessgraph.induction.tasks import structural
from witnessgraph.ir import SourceBindingKind as Binding
from witnessgraph.registry import SourceRegistry
from witnessgraph.runtime.gates import Gates
from witnessgraph.v16_flags import enabled
from wg_experiments.runners.eval_27b_ob_t2 import _ontology_preview
from wg_experiments.validation.burr_reader import burr_reader
from wg_experiments.validation.cases.helpers import files, model, views
from wg_experiments.validation.official import O, OfficialOB


def release(result,path):
    ob = compile_ob(result,OfficialOB(result.registry))
    burr = compile_burr(result,burr_reader)
    snapshot = result.release(path/"store",ob,burr)
    assert [name for name,_ in snapshot.gates]==[f"G{i}" for i in range(10)]
    assert ob.validation["ossie"]==3 and ob.validation["eob_errors"]==0
    assert ob.validation["wg_duckdb_validation"]=="PASSED"
    assert burr.validation["passed"] and burr.validation["rdf_triples"]
    return ob,burr


def conditions(ob):
    return _eob(ob.last_readback["mapping"]).get("conditional_mappings",[])


def test_subtypes_inherit_subject_and_only_their_populated_payloads(tmp_path):
    r = model(tmp_path/"lake",sql="CREATE TABLE items(id INT PRIMARY KEY,kind TEXT,a TEXT,b TEXT,c TEXT);",
              items="id,kind,a,b,c\n1,Initial,x,y,\n2,Initial,z,w,\n3,O'Brien,,,u\n4,O'Brien,,,v\n5,?,,,")
    index = ProgramIndex(r.graph)
    parent, = views(r,"entity")
    subtypes = views(r,"GUARDED_SUBTYPE")
    assert len(subtypes)==2
    payloads = {"Initial":{"a","b"},"O'Brien":{"c"}}
    for v in subtypes:
        col,value = index.guard(v)
        assert col.name=="kind" and index.supported_guard(v)
        assert v.binding==Binding.GUARDED_SUBTYPE and dict(v.roles)["src"]==parent.id
        assert v.k==parent.k and [index.column(k).name for k in v.k]==["id"]
        assert "dst" not in dict(v.roles)
        assert {index.column(k).name for role,k in v.roles if role.startswith("payload")}==payloads[value]
        assert index.fact(v,"BRANCH_PRESENCE") and index.selected(v,"guard")==v.kind
    task, = (t for t in structural(r.pool,r.solver,index.objects) if t.registry.task=="ConditionalRoleJudgment")
    assert {s[3] for s in task.registry.request()["symbols"][1:]}=={"id","kind","a","b","c"}
    ob,burr = release(r,tmp_path)
    doc = ob.last_readback
    concepts = {c["concept"]:c for c in doc["ontology"]["ontology"]}
    mappings = {m["concept"]:m for m in doc["mapping"]["concept_mappings"]}
    assert ob.validation["conditional_rows"]==[2,2]
    children = {c["class"]:c for c in burr.last_readback["classes"] if c.get("subClassOf")}
    assert len(children)==2
    for cm in conditions(ob):
        name = cm["target"]
        value = "Initial" if "Initial" in cm["when"] else "O'Brien"
        literal = "'"+value.replace("'","''")+"'"
        assert cm["when"]=='"items"."kind" = '+literal and cm["roles"]=={name:"items.id"}
        assert concepts[name]["extends"]==["items"] and concepts[name]["identify_by"]==["by_id"]
        if enabled("mc"):
            assert name not in mappings
            branch = _eob(doc["mapping"])["guarded_populations"][name]
            assert branch["parent"]=="items" and branch["rows"]==2
            props = branch["payload"]
        else:
            assert mappings[name]["object_mappings"]==mappings["items"]["object_mappings"]
            link, = mappings[name]["link_mappings"]
            props = link["children"]
        assert {c["object_mapping"]["expression"] for c in props}=={"items."+c for c in payloads[value]}
        assert children[name]["condition"]==["items.kind = "+literal]
        assert children[name]["id"]=="/@@items.id@@" and children[name]["subClassOf"]==["items"]
        assert {p["column"] for p in burr.last_readback["data_properties"]
                if p["belongsToClassMap"]==children[name]["name"]}=={"items."+c for c in payloads[value]}
    bad = conditions(ob)
    bad[0]["roles"][bad[0]["target"]] = "items.kind"
    doc["mapping"]["custom_extensions"] = extension(conditional_mappings=bad)
    with pytest.raises(ValueError,match="conditional subject"):
        check_documents(doc,DATATYPES)


def test_declared_role_keeps_every_component_of_the_ordered_key(tmp_path):
    r = model(tmp_path/"lake",sql="CREATE TABLE badges(zone TEXT, seq INT, role ENUM('red','blue'),"
              "PRIMARY KEY(zone,seq));",badges="zone,seq,role\na,1,red\na,2,blue\nb,1,blue\nb,2,red")
    assert all(ProgramIndex(r.graph).fact(v,"ROLE_DOMAIN") for v in views(r,"GUARDED_SUBTYPE"))
    ob,burr = release(r,tmp_path)
    assert ob.validation["conditional_rows"]==[2,2]
    assert all(cm["roles"]=={"by_zone":"badges.zone","by_seq":"badges.seq"} for cm in conditions(ob))
    assert len(burr.last_readback["classes"])==3
    assert all(c["id"]=="/@@badges.zone@@/@@badges.seq@@" for c in burr.last_readback["classes"])


def test_shared_payload_stays_on_parent_with_no_single_branch_filter(tmp_path):
    r = model(tmp_path/"lake",sql="CREATE TABLE items(id INT PRIMARY KEY,kind TEXT,note TEXT);",
              items="id,kind,note\n1,a,u\n2,a,v\n3,b,w\n4,b,x\n5,c,\n6,c,")
    ob,burr = release(r,tmp_path)
    assert len(conditions(ob))==3 and not views(r,"relationship")
    note, = burr.last_readback["data_properties"]
    assert note["column"]=="items.note" and note["belongsToClassMap"]=="items_map"


@pytest.mark.parametrize("rows,count",[
    ("x,p,u\ny,p,\nx,q,v\ny,q,",2),   # only the first partition explains the payload
    ("x,p,u\ny,q,\nx,q,\ny,p,v",2),   # only the second partition does
    ("x,p,u\ny,q,\nx,p,v\ny,q,",0),   # two indistinguishable explanations
    ("x,p,u\ny,p,v\nx,p,\ny,p,",0),   # equal group sizes alone are insufficient
])
def test_unnamed_discriminator_requires_an_unambiguous_exact_partition(tmp_path,rows,count):
    data = "id,axis,segment,detail\n"+"\n".join(f"{i},{row}" for i,row in enumerate(rows.splitlines()))
    r = model(tmp_path,entries=data)
    assert len(views(r,"GUARDED_SUBTYPE"))==count
    assert not views(r,"relationship")


def test_predicate_asserts_a_constant_on_the_same_subject(tmp_path):
    r = model(tmp_path/"lake",sql="CREATE TABLE badges(id INT PRIMARY KEY,has_seal BOOLEAN,detail TEXT);",
              badges="id,has_seal,detail\n1,true,one\n2,false,\n3,true,two\n4,false,")
    v, = views(r,"GUARDED_CONSTANT")
    index = ProgramIndex(r.graph)
    assert v.binding==Binding.GUARDED_CONSTANT and index.fact(v,"PREDICATE_ROLE")
    assert index.objects[dict(v.roles)["src"]].k==v.k
    assert index.objects[dict(v.roles)["dst"]].value_json=='"true"'
    assert not views(r,"GUARDED_SUBTYPE")
    ob,burr = release(r,tmp_path)
    cm, = conditions(ob)
    prop, = burr.last_readback["object_properties"]
    assert cm["target"]=="badges."+prop["constantValue"] and cm["roles"]=={"badges":"badges.id"}
    assert cm["when"]=='"badges"."has_seal" = \'true\'' and ob.validation["conditional_rows"]==[2]
    assert prop["belongsToClassMap"]=="badges_map" and prop["condition"]==["badges.has_seal = 'true'"]
    assert [c["id"] for c in burr.last_readback["classes"]]==["/@@badges.id@@"]
    assert [c["concept"] for c in ob.last_readback["ontology"]["ontology"] if c["type"]=="EntityType"]==["badges"]


def test_role_choice_keeps_distinct_literals_despite_label_collision(tmp_path):
    registry = files(tmp_path/"lake",{
        "schema.sql":"CREATE TABLE Entries(ID INT PRIMARY KEY,Role TEXT);",
        "Entries.csv":"ID,Role\n1,Alpha\n2,alpha\n3,Alpha\n4,alpha\n"})
    def choose(req):
        if req["task"]=="ConditionalRoleJudgment":
            opts = {o[1]:o[0] for o in req["options"]}
            assert "SUBTYPE" not in opts
            return dict(pick=opts["GUARD"],cite=["e0"],alt=[])
        return dict(abstain="NO_ANCHOR")
    r = build(registry,mode="wg_27b_auto",llm_client=choose)
    assert len(views(r,"GUARDED_CONSTANT"))==2
    ob,burr = release(r,tmp_path)
    roles = burr.last_readback["object_properties"]
    assert {r["condition"][0] for r in roles}=={"entries.role = 'Alpha'","entries.role = 'alpha'"}
    labels = {r["constantValue"] for r in roles}
    assert len(labels)==2 and {m["target"] for m in conditions(ob)}=={"entries."+x for x in labels}
    assert all(m["roles"]=={"entries":"entries.id"} for m in conditions(ob))


@pytest.mark.parametrize("declared",[True,False])
def test_guarded_reference_scopes_join_and_has_no_unconditional_copy(tmp_path,declared):
    fk = " REFERENCES nodes(id)" if declared else ""
    r = model(tmp_path/"lake",sql="CREATE TABLE nodes(id INT PRIMARY KEY);"
              f"CREATE TABLE facts(id INT PRIMARY KEY,kind TEXT,node_id INT{fk});",
              facts="id,kind,node_id\n1,Local,\n2,Local,\n3,Remote,7\n4,Remote,8\n5,Local,",nodes="id\n7\n8")
    index = ProgramIndex(r.graph)
    v, = views(r,"relationship")
    assert index.guard(v)[1]=="Remote" and index.supported_guard(v)
    left = index.objects[index.objects[v.q].args[1]]
    assert left.op=="FILTER" and left.args[1]==v.guard and index.match_count(v)==2
    assert index.inclusion(v)["non_null_rows"]==2
    ob,burr = release(r,tmp_path)
    doc = ob.last_readback
    edge, = doc["semantic_model"]["relationships"]
    assert _eob(edge)["join_type"]=="non_equi"
    assert ob.validation["matches"]=={edge["name"]:2}
    cm, = (m for m in conditions(ob) if m["target"]=="facts."+edge["name"])
    assert cm["roles"]=={"facts":"facts.id","related":"facts.node_id"}
    assert cm["when"]=='"facts"."kind" = \'Remote\'' and cm["when"] in _eob(edge)["condition"]
    assert not any(child["relationship"]==edge["name"] for mapping in doc["mapping"]["concept_mappings"]
                   for link in mapping.get("link_mappings",()) for child in link["children"])
    prop, = burr.last_readback["object_properties"]
    assert prop["join"]==["facts.node_id = nodes.id"] and prop["condition"]==["facts.kind = 'Remote'"]
    assert prop["mapping_id"].startswith("fk_")==declared
    bad = replace(v,guard=None)
    graph = replace(r.graph,objects=tuple(bad if o is v else o for o in r.graph.objects))
    with pytest.raises(ValueError,match="missing join guard"):
        Gates(graph,r.registry).native()
    unsupported = replace(v,evidence=tuple(k for k in v.evidence if index.objects[k].test!="BRANCH_PRESENCE"))
    graph = replace(r.graph,objects=tuple(unsupported if o is v else o for o in r.graph.objects))
    a,b = ob.project(graph),burr.project(graph)
    assert a.coverage[v.id]==b.coverage[v.id]==Loss.STRUCTURAL_LOSS
    assert not a.documents["semantic_model"].get("relationships") and not b.documents["object_properties"]


def test_unrepresentable_guard_withdraws_even_the_direct_bridge(tmp_path):
    r = model(tmp_path/"lake",sql='CREATE TABLE nodes(id INT PRIMARY KEY);'
              'CREATE TABLE facts(id INT PRIMARY KEY,"entry kind" TEXT,node_id INT REFERENCES nodes(id));',
              facts="id,entry kind,node_id\n1,local,\n2,local,\n3,remote,7\n4,remote,8",nodes="id\n7\n8")
    v, = views(r,"relationship")
    assert v.guard
    ob,burr = release(r,tmp_path)
    assert list(ob.validation["matches"].values())==[2]
    assert not burr.last_readback["object_properties"]
    plan = burr.project(r.graph)
    assert plan.coverage[v.id]==plan.coverage["fk_facts_0"]==Loss.STRUCTURAL_LOSS
    assert plan.reasons[v.id]=="UNSUPPORTED_JOIN_GUARD"


def test_off_guarded_fk_cannot_reappear_via_direct_mapping(tmp_path):
    r = model(tmp_path/"lake",sql="CREATE TABLE nodes(id INT PRIMARY KEY);"
              "CREATE TABLE facts(id INT PRIMARY KEY,kind TEXT,node_id INT REFERENCES nodes(id));",
              facts="id,kind,node_id\n1,a,\n2,a,\n3,b,7\n4,b,8",nodes="id\n7")
    assert not views(r,"relationship") and [r.solver.assignment[k] for k in r.pool.links]==["OFF"]
    ob,burr = release(r,tmp_path)
    assert not ob.validation["matches"] and not burr.last_readback["object_properties"]
    assert burr.project(r.graph).coverage["fk_facts_0"]==Loss.STRUCTURAL_LOSS


def test_real_foreign_key_literal_is_not_an_absent_payload(tmp_path):
    r = model(tmp_path/"lake",sql="CREATE TABLE nodes(id TEXT PRIMARY KEY);"
              "CREATE TABLE facts(id INT PRIMARY KEY,kind TEXT,node_id TEXT REFERENCES nodes(id));",
              facts="id,kind,node_id\n1,a,NA\n2,a,NA\n3,b,x\n4,b,y",nodes="id\nNA\nx\ny")
    v, = views(r,"relationship")
    assert not v.guard and not views(r,"GUARDED_SUBTYPE")
    ob,burr = release(r,tmp_path)
    assert not conditions(ob) and list(ob.validation["matches"].values())==[4]
    prop, = burr.last_readback["object_properties"]
    assert "condition" not in prop


def test_composite_guarded_join_cannot_truncate_a_target_key(tmp_path):
    r = model(tmp_path/"lake",sql="CREATE TABLE nodes(zone TEXT,id INT,PRIMARY KEY(zone,id));"
              "CREATE TABLE facts(id INT PRIMARY KEY,kind TEXT,zone TEXT,node_id INT,"
              "FOREIGN KEY(zone,node_id) REFERENCES nodes(zone,id));",
              facts="id,kind,zone,node_id\n1,a,x,\n2,a,y,\n3,b,x,7\n4,b,y,8",nodes="zone,id\nx,7\ny,8")
    v, = views(r,"relationship")
    ob,burr = release(r,tmp_path)
    edge, = ob.last_readback["semantic_model"]["relationships"]
    assert '"facts"."kind" = \'b\'' in _eob(edge)["condition"] and ob.validation["matches"]=={edge["name"]:2}
    assert all(m["target"]!="facts."+edge["name"] for m in conditions(ob))
    assert ob.project(r.graph).coverage[v.id]==Loss.STRUCTURAL_LOSS
    prop, = burr.last_readback["object_properties"]
    assert prop["condition"]==["facts.kind = 'b'"] and prop["join"]==["facts.zone = nodes.zone","facts.node_id = nodes.id"]


def test_nullable_composite_counts_only_rows_in_the_guard(tmp_path):
    lake = tmp_path/"lake"
    lake.mkdir()
    pq.write_table(pa.table(dict(id=range(1,6),kind=["a","a","b","b","b"],
                                  zone=["x","y","x","y",None],node_id=[None,None,7,8,7])),lake/"facts.parquet")
    pq.write_table(pa.table(dict(zone=["x","y","x","y"],node_id=[7,8,8,7])),lake/"nodes.parquet")
    r = build(SourceRegistry(lake).scan())
    v, = views(r,"relationship")
    index = ProgramIndex(r.graph)
    assert index.supported_guard(v) and index.inclusion(v)["scope"]=="non_null"
    ob = compile_ob(r,OfficialOB(r.registry))
    r.release(tmp_path/"store",ob)
    edge, = ob.last_readback["semantic_model"]["relationships"]
    info = _eob(edge)
    assert info["source_filter"]=='"facts"."kind" = \'b\'' and info["source_nulls"]==1
    assert info["scope"]=="non_null" and ob.validation["matches"]=={edge["name"]:2}
    # Using all three incomplete tuples would silently change the denominator.
    projection = ob.project(r.graph)
    edge, = projection.documents["semantic_model"]["relationships"]
    edge["custom_extensions"] = extension(**(info | {"source_nulls":3}))
    folder = tmp_path/"altered"
    folder.mkdir()
    ob.serialize(projection,folder)
    with pytest.raises(ValueError,match="nullable source scope changed"):
        ob.validate(folder)
    edge["custom_extensions"] = extension(**(info | {"source_filter":'"facts"."kind" = \'a\''}))
    with pytest.raises(ValueError,match="invalid join source filter"):
        check_documents(projection.documents,DATATYPES)


def test_guard_subject_and_payload_survive_sentinel_grounding_and_preview(tmp_path,monkeypatch):
    r = build(files(tmp_path/"lake",{
        "schema.sql":"CREATE TABLE nodes(id INT PRIMARY KEY); CREATE TABLE facts(id INT PRIMARY KEY,"
                     "kind TEXT,node_id INT REFERENCES nodes(id),amount_usd INT);",
        "facts.csv":"id,kind,node_id,amount_usd\n1,Local,,10\n2,Local,,-999\n3,Remote,7,5\n4,Remote,8,8\n5,Local,,2\n",
        "nodes.csv":"id\n7\n8\n","guide.md":"amount_usd: -999 means missing.\n"}))
    index = ProgramIndex(r.graph)
    remote, = (v for v in views(r,"GUARDED_SUBTYPE") if index.guard(v)[1]=="Remote")
    assert [f.name for f in index.guard_payload(remote,index.guard(remote))]==["node_id"]
    ob,burr = release(r,tmp_path)
    sm = ob.last_readback["semantic_model"]
    edge, = sm["relationships"]
    metric, = sm["metrics"]
    assert _eob(metric)==dict(inferred=True,input_dataset="facts",input_grain=["id"])
    assert ob.validation["metrics"]=={metric["name"]:25}
    cm, = (m for m in conditions(ob) if m["target"]=="facts."+edge["name"])
    assert cm["roles"]=={"facts":"facts.id","related":"facts.node_id"}
    prop, = burr.last_readback["object_properties"]
    assert prop["condition"]==["facts.kind = 'Remote'"] and prop["join"]==["facts.node_id = nodes.id"]
    monkeypatch.syspath_prepend(str(O))
    from eob_t2.agent_view import export_agent_view
    source, = (tmp_path/"store"/"snapshots").glob("*/ob")
    folder = tmp_path/"ontology"
    preview = _ontology_preview(folder,export_agent_view(source,folder,"sample"))
    assert "unit=fixed=usd" in preview and "na_values=-999" in preview and "SUM(NULLIF(" in preview
    assert "conditional on "+_eob(edge)["condition"] in preview
    assert cm["when"] in preview and "facts=facts.id, related=facts.node_id" in preview


def test_branch_witness_never_resurrects_filtered_role_conflicts(tmp_path):
    r = model(tmp_path,sql="CREATE TABLE nodes(id TEXT PRIMARY KEY);"
              "CREATE TABLE facts(id INT PRIMARY KEY,kind TEXT,rank TEXT);",
              facts="id,kind,rank\n1,a,\n2,a,\n"+"\n".join(f"{n+3},b,R{n%6}" for n in range(24)),
              nodes="id\n"+"\n".join(f"R{n}" for n in range(30)))
    rel = next(t for t in r.pool.relations if "rank" in t.fields)
    assert "rank" in rel.guards["kind"].exclusive
    assert ("role_conflict",) in rel.diagnostics["filtered_roles"][("rank",)].values()
    assert not views(r,"relationship")


def test_unkeyed_subject_is_not_replaced_by_its_discriminator(tmp_path):
    r = model(tmp_path/"lake",sql="CREATE TABLE records(kind TEXT,detail TEXT);",
              records="kind,detail\na,x\na,x\nb,\nb,")
    subtypes = views(r,"GUARDED_SUBTYPE")
    assert len(subtypes)==2 and not any(v.k for v in subtypes)
    ob,burr = release(r,tmp_path)
    assert not conditions(ob) and len(burr.last_readback["classes"])==1
    for compiler in (ob,burr):
        plan = compiler.project(r.graph)
        assert all(plan.coverage[v.id]==Loss.STRUCTURAL_LOSS for v in subtypes)


def test_plain_domains_and_an_unqualified_boolean_cannot_create_roles(tmp_path):
    registry = files(tmp_path/"lake",{
        "schema.sql":"CREATE TABLE items(id INT PRIMARY KEY,category ENUM('a','b'),flag BOOLEAN,note TEXT);",
        "items.csv":"id,category,flag,note\n1,a,true,r\n2,b,false,s\n3,b,true,t\n4,a,false,u\n"})
    def choose(req):
        assert req["task"]!="ConditionalRoleJudgment"
        return dict(abstain="NO_ANCHOR")
    r = build(registry,mode="wg_27b_auto",llm_client=choose)
    assert all(r.pool.domains[k]==("TRUE",) for k,c in r.pool.choices.items() if c.kind=="guard")
    ob,burr = release(r,tmp_path)
    assert not conditions(ob) and not ob.last_readback["semantic_model"].get("relationships")
    assert len(burr.last_readback["classes"])==1 and not burr.last_readback["object_properties"]
    assert {p["column"] for p in burr.last_readback["data_properties"]}=={"items.category","items.flag","items.note"}


def test_predicate_evidence_cannot_be_reused_as_subtype_evidence(tmp_path):
    r = model(tmp_path,sql="CREATE TABLE rows(id INT PRIMARY KEY,has_note BOOLEAN,note TEXT);",
              rows="id,has_note,note\n1,true,x\n2,true,y\n3,false,\n4,false,")
    index = ProgramIndex(r.graph)
    v, = views(r,"GUARDED_CONSTANT")
    bad = replace(v,kind="GUARDED_SUBTYPE",binding=Binding.GUARDED_SUBTYPE)
    assert not index.supported_guard(bad)
    graph = replace(r.graph,objects=tuple(bad if o is v else o for o in r.graph.objects))
    with pytest.raises(ValueError,match="guarded subject"):
        Gates(graph,r.registry).native()
    slot = dict(v.slots)["guard"]
    index.objects[slot] = replace(index.objects[slot],selected=bad.kind)
    predicate = tuple(k for k in v.evidence if index.objects[k].test=="PREDICATE_ROLE")
    assert predicate and not index.supported_guard(replace(bad,evidence=predicate))
