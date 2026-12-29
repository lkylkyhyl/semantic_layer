"""Synthetic, target-local checks for atomic incidence projection."""
from dataclasses import replace
import json

import pytest

from witnessgraph.build import compile_burr, compile_ob
from witnessgraph.canonical import digest
from witnessgraph.compiler.base import Loss
from witnessgraph.compiler.burr import bridge, class_map, direct_mapping, normalize
from witnessgraph.compiler.publication import Detail, Publication
from witnessgraph.compiler.semantic import ProgramIndex, _binary_roles, _observed_pair, burr_views
from witnessgraph.ir import Backbone, Completeness as C, EvidenceState, FieldRef
from wg_experiments.validation.burr_reader import burr_reader
from wg_experiments.validation.cases.helpers import model, views
from wg_experiments.validation.official import OfficialOB


ROWS = "11,21\n12,22\n11,22\n13,23"


@pytest.fixture(autouse=True)
def default_modules(monkeypatch):
    monkeypatch.delenv("WG_V16_MODULES",raising=False)


def sample(root,*,declared=True,columns=("dock_id","route_id"),rows=ROWS,
           extra="",ddl="",level=C.SAMPLE,**others):
    key = " primary key" if declared else ""
    left,right = (" references docks(id)"," references routes(id)") if declared else ("","")
    sql = (f"CREATE TABLE docks(id int{key}); CREATE TABLE routes(id int{key}); "
           f"CREATE TABLE stops({columns[0]} int{left},{columns[1]} int{right}{extra});"+ddl)
    return model(root,sql=sql,level=level,docks="id\n11\n12\n13",routes="id\n21\n22\n23",
                 stops=",".join(columns)+"\n"+rows,**others)


def association(result,mode="REIFY"):
    v, = views(result,"association")
    index = ProgramIndex(result.graph)
    assert index.selected(v,"association")==mode
    return index,v


def assert_reified(result,*,edges=2):
    _,v = association(result)
    compiler = compile_burr(result,None)
    plan = compiler.project(result.graph)
    doc = plan.documents
    assert "stops_map" in {c["name"] for c in doc["classes"]}
    assert sum(e["belongsToClassMap"]=="stops_map" for e in doc["object_properties"])==edges
    assert plan.coverage[v.id]==Loss.STRUCTURAL_LOSS
    assert "participant_paths" not in compiler.ledger[v.id]
    assert Detail.MISSING_PARTICIPANT_PATH in compiler.ledger[v.id]["details"]
    assert all(e["belongsToClassMap"]=="stops_map" or e["refersToClassMap"]=="stops_map"
               for e in doc["object_properties"])
    return doc


@pytest.mark.parametrize("declared,baseline",[
    (True,"a36320cbf1d9d6c735810fecc1db724b10c6ec63c5fd1775bf3f0e47693a49a1"),
    (False,"855043f8dba3ad4cfb966211df9f9447db5ad811c962224727b8fb825d745ef3"),
])
def test_sample_folds_only_in_projection(tmp_path,declared,baseline):
    result = sample(tmp_path/"lake",declared=declared)
    index,v = association(result)
    assert not v.evidence and len(v.sources)==3
    assert index.objects[index.objects[v.q].args[1]].op=="JOIN"
    entity, = (e for e in views(result,"entity") if e.sources==v.sources[:1])
    identity = index.objects[dict(entity.slots)["identity"]]
    ucc, = (index.objects[k] for k in identity.evidence if index.objects[k].test=="UCC")
    assert ucc.state==EvidenceState.SUPPORTED and ucc.support==(4,4)
    assert set(json.loads(ucc.claim))=={"dock_id","route_id"}
    for link in views(result,"relationship"):
        slot = index.objects[dict(link.slots)["join_key"]]
        assert slot.backbone==Backbone.DETERMINED
        assert bool(index.fact(link,"DDL_FK"))==declared
    native = digest(result.graph)
    burr = compile_burr(result,burr_reader)
    ob = compile_ob(result,OfficialOB(result.registry))
    before = ob.project(result.graph)
    folder = tmp_path/"before"
    folder.mkdir()
    ob.serialize(before,folder)
    files = {p.name:p.read_bytes() for p in folder.glob("*.yaml")}
    assert len(files)==3 and digest(files)==baseline  # Serialized by a6d266f.
    snap = result.release(tmp_path/"out",burr,ob)
    assert burr.validation["passed"] and ob.validation["passed"]
    assert digest(result.graph)==native
    assert {d["name"] for d in ob.last_readback["semantic_model"]["datasets"]}=={"stops","docks","routes"}
    assert "participant_paths" not in ob.ledger[v.id]
    assert ob.ledger[v.id]["publication"]==Publication.UNRESOLVED
    after = tmp_path/"out"/"snapshots"/snap.id/"ob"
    assert {p.name:p.read_bytes() for p in after.glob("*.yaml")}==files
    doc = burr.last_readback
    assert {c["name"] for c in doc["classes"]}=={"docks_map","routes_map"}
    edge, = doc["object_properties"]
    assert edge["property"]=="via_stops"
    assert (edge["belongsToClassMap"],edge["refersToClassMap"])==("docks_map","routes_map")
    assert edge["join"]==["docks.id = stops.dock_id","stops.route_id = routes.id"]
    assert all(p["belongsToClassMap"]!="stops_map" for p in doc["data_properties"])
    row = burr.ledger[v.id]
    assert row["participant_paths"]==[edge["mapping_id"]]
    assert row["terminal"]==Loss.RENAMED and row["reason"] is None and not row["details"]
    assert row["scope"]==[C.SAMPLE]*3 and row["publication"]==Publication.SNAPSHOT_OBSERVED


def test_pair_can_be_observed_without_a_selected_identity(tmp_path,monkeypatch):
    monkeypatch.setenv("WG_V16_MODULES","ma")
    r = sample(tmp_path,columns=("a","b"))
    _,v = association(r)
    entity, = (e for e in views(r,"entity") if e.sources==v.sources[:1])
    assert not entity.k
    doc = compile_burr(r,None).project(r.graph).documents
    assert len(doc["classes"])==2 and len(doc["object_properties"])==1


def test_directed_path_replaces_both_links_once_in_its_original_direction(tmp_path):
    r = sample(tmp_path,columns=("to_id","from_id"))
    index,v = association(r)
    assert len(list(index.participant_paths(v)))==1
    compiler = compile_burr(r,None)
    doc = compiler.project(r.graph).documents
    edge, = doc["object_properties"]
    assert len(doc["classes"])==2
    assert edge["join"]==["routes.id = stops.from_id","stops.to_id = docks.id"]
    assert compiler.ledger[v.id]["participant_paths"]==[edge["mapping_id"]]


@pytest.mark.parametrize("blocker",["duplicate","incoming"])
def test_directed_reify_path_survives_rejected_override(tmp_path,monkeypatch,blocker):
    if blocker=="duplicate":
        r = sample(tmp_path,columns=("to_id","from_id"),rows=ROWS+"\n11,21")
    else:
        r = sample(tmp_path,columns=("to_id","from_id"),ddl="""
            CREATE TABLE tickets(seq int primary key,x int,y int,
                foreign key(x,y) references stops(to_id,from_id));""",
            tickets="seq,x,y\n31,11,21\n32,12,22")
    index,v = association(r)
    source = v.sources[0]
    fields = {f.id for f in r.graph.objects if isinstance(f,FieldRef) and f.owner==source}
    pair = _binary_roles(index,v,{source:fields})
    entity, = (e for e in views(r,"entity") if e.sources[0]==source)
    links = [e for e in views(r,"relationship") if e.sources[0]==source]
    assert pair and len(list(index.participant_paths(v)))==1
    assert bool(_observed_pair(index,v,pair,entity,links))==(blocker=="incoming")

    compiler = compile_burr(r,None)
    plan = compiler.project(r.graph)
    tag = "wg_"+v.id[-14:]+"_0"
    path = bridge(tag,"via_stops","routes_map","docks_map",
                  [("routes.id","stops.from_id"),("stops.to_id","docks.id")])
    # With ma disabled only the physical mappings remain. RC1 adds this one directed path.
    monkeypatch.setenv("WG_V16_MODULES","none")
    physical = compile_burr(r,None).project(r.graph).documents
    assert any(e["refersToClassMap"]=="stops_map" for e in physical["object_properties"])==(blocker=="incoming")
    assert plan.documents==(physical | {"object_properties":[*physical["object_properties"],path]})
    row = compiler.ledger[v.id]
    assert plan.coverage[v.id]==row["terminal"]==Loss.RENAMED
    assert v.id not in plan.reasons and row["reason"] is None
    assert row["participant_paths"]==[tag] and not row["details"]
    assert row["publication"]==Publication.SNAPSHOT_OBSERVED


def test_deferred_reify_fallback_precedes_later_immediate_path(tmp_path):
    r = sample(tmp_path,columns=("to_id","from_id"),ddl="""
        CREATE TABLE tickets(seq int primary key,x int,y int,
            foreign key(x,y) references stops(to_id,from_id));
        CREATE TABLE trips(to_id int references docks(id),from_id int references routes(id));""",
        tickets="seq,x,y\n31,11,21\n32,12,22",trips="to_id,from_id\n"+ROWS+"\n11,21")
    doc = compile_burr(r,None).project(r.graph).documents
    assert [e["property"] for e in doc["object_properties"] if e["property"].startswith("via_")]==[
        "via_stops","via_trips"]


def test_declared_collapse_keeps_native_path_when_extra_link_blocks_retirement(tmp_path,monkeypatch):
    r = model(tmp_path,level=C.SAMPLE,sql="""
        CREATE TABLE country(id int primary key);
        CREATE TABLE docks(country_id int,code int,primary key(country_id,code));
        CREATE TABLE routes(id int primary key);
        CREATE TABLE stops(country_id int,dock int,route_id int references routes(id),
            foreign key(country_id,dock) references docks(country_id,code),
            primary key(country_id,dock,route_id));""",
        country="id\n1\n2",docks="country_id,code\n1,11\n1,12\n2,11",routes="id\n21\n22",
        stops="country_id,dock,route_id\n1,11,21\n1,12,21\n1,11,22\n2,11,21")
    index,v = association(r,"COLLAPSE")
    assert len(list(index.participant_paths(v)))==1
    compiler = compile_burr(r,None)
    plan = compiler.project(r.graph)
    rels = plan.documents["object_properties"]
    # The inferred country link keeps the physical subject and both declared FKs.
    assert {e["refersToClassMap"] for e in rels if e["belongsToClassMap"]=="stops_map"}=={
        "country_map","routes_map","docks_map"}
    tag = "wg_"+v.id[-14:]
    assert rels[-1]["mapping_id"]==tag and compiler.ledger[v.id]["participant_paths"]==[tag]
    assert plan.coverage[v.id]==Loss.RENAMED and v.id not in plan.reasons
    monkeypatch.setenv("WG_V16_MODULES","none")
    assert plan==compile_burr(r,None).project(r.graph)


def test_composite_endpoint_keeps_every_equation(tmp_path):
    r = model(tmp_path,level=C.SAMPLE,sql="""
        CREATE TABLE docks(area int, code int, primary key(area,code));
        CREATE TABLE routes(id int primary key);
        CREATE TABLE stops(area int, code int, route_id int,
          foreign key(area,code) references docks(area,code),
          foreign key(route_id) references routes(id));""",
        docks="area,code\n1,11\n1,12\n2,11",routes="id\n21\n22",
        stops="area,code,route_id\n1,11,21\n1,12,21\n1,11,22\n2,11,21")
    association(r)
    doc = compile_burr(r,None).project(r.graph).documents
    edge, = doc["object_properties"]
    assert len(doc["classes"])==2
    assert edge["join"]==["docks.area = stops.area","docks.code = stops.code","stops.route_id = routes.id"]


def test_shared_component_is_not_two_independent_roles(tmp_path):
    r = model(tmp_path,level=C.SAMPLE,sql="""
        CREATE TABLE docks(area int, code int, primary key(area,code));
        CREATE TABLE routes(area int, id int, primary key(area,id));
        CREATE TABLE stops(area int, code int, route_id int,
          foreign key(area,code) references docks(area,code),
          foreign key(area,route_id) references routes(area,id));""",
        docks="area,code\n1,11\n1,12\n2,11",routes="area,id\n1,21\n1,22\n2,21",
        stops="area,code,route_id\n1,11,21\n1,12,21\n1,11,22\n2,11,21")
    assert_reified(r)


def test_inferred_roles_with_published_business_literals_keep_their_subject(tmp_path):
    r = model(tmp_path,level=C.SAMPLE,sql="""
        CREATE TABLE docks(code text); CREATE TABLE routes(code text);
        CREATE TABLE stops(dock_code text,route_code text);""",
        docks="code\na\nb\nc",routes="code\nx\ny\nz",
        stops="dock_code,route_code\na,x\nb,y\na,y\nc,z")
    doc = assert_reified(r)
    assert {p["column"] for p in doc["data_properties"] if p["belongsToClassMap"]=="stops_map"}=={
        "stops.dock_code","stops.route_code"}


@pytest.mark.parametrize("last",["11,21","13,99","13,"])
def test_duplicate_or_incomplete_incidence_keeps_both_roles(tmp_path,last):
    r = sample(tmp_path,rows=ROWS+"\n"+last)
    doc = assert_reified(r)
    assert len(doc["object_properties"])==2


@pytest.mark.parametrize("name,kind,values",[
    ("cost","int",("7","9","5","3")),("active","boolean",("true","false","true","true"))])
def test_payload_including_boolean_keeps_subject(tmp_path,name,kind,values):
    rows = "\n".join(f"{r},{v}" for r,v in zip(ROWS.splitlines(),values,strict=True))
    r = sample(tmp_path,columns=("dock_id","route_id",name),extra=f",{name} {kind}",rows=rows)
    doc = assert_reified(r)
    assert any(p["column"]=="stops."+name for p in doc["data_properties"])


def test_incoming_reference_keeps_hub_without_a_leftover_path(tmp_path):
    r = sample(tmp_path,ddl="""CREATE TABLE tickets(seq int primary key,x int,y int,
                    foreign key(x,y) references stops(dock_id,route_id));""",
               tickets="seq,x,y\n31,11,21\n32,12,22")
    doc = assert_reified(r)
    assert len(doc["object_properties"])==3
    assert any(e["refersToClassMap"]=="stops_map" for e in doc["object_properties"])


def test_third_endpoint_is_not_a_binary_path(tmp_path):
    r = sample(tmp_path,columns=("dock_id","route_id","fleet_id"),extra=",fleet_id int references fleets(id)",
               ddl="CREATE TABLE fleets(id int primary key);",fleets="id\n31\n32",
               rows="11,21,31\n12,22,32\n11,22,31\n13,23,32")
    assert len(assert_reified(r,edges=3)["classes"])==4


def test_repeated_endpoint_cannot_be_aliased(tmp_path):
    r = model(tmp_path,level=C.SAMPLE,sql="""CREATE TABLE docks(id int primary key);
              CREATE TABLE stops(a_id int references docks(id),b_id int references docks(id));""",
              docks="id\n11\n12\n13",stops="a_id,b_id\n11,12\n12,13\n11,13")
    assert len(assert_reified(r)["classes"])==2


def test_self_reference_to_the_association_is_not_a_participant(tmp_path):
    r = model(tmp_path,level=C.SAMPLE,sql="""CREATE TABLE routes(id int primary key);
              CREATE TABLE stops(dock_id int references stops(route_id),route_id int references routes(id));""",
              routes="id\n21\n22\n23",stops="dock_id,route_id\n22,21\n21,22\n22,23")
    assert len(assert_reified(r)["classes"])==2


@pytest.mark.parametrize("level,mode",[(C.SAMPLE,"REIFY"),(C.COMPLETE,"COLLAPSE")])
@pytest.mark.parametrize("blocker",["incoming","outgoing","subclass","condition"])
def test_retirement_checks_final_mapping_before_publishing(tmp_path,level,mode,blocker):
    r = sample(tmp_path,level=level)
    _,v = association(r,mode)
    doc,coverage,reasons = direct_mapping(r.schema)
    rels = doc["object_properties"]
    if blocker=="incoming":
        rels.append(bridge("reverse","back","routes_map","stops_map",[("routes.id","stops.route_id")]))
    elif blocker=="outgoing":
        rels.append(bridge("other","extra","stops_map","docks_map",[("stops.route_id","docks.id")]))
    elif blocker=="subclass":
        doc["classes"].append(class_map("child","Child",["stops.dock_id","stops.route_id"],parents=["stops"]))
    else:
        rels[0]["condition"] = ["stops.dock_id = 11"]
    original = [e["mapping_id"] for e in rels]
    ledger = {}
    burr_views(r.graph,doc,coverage,reasons,ledger=ledger)
    assert "stops_map" in {c["name"] for c in normalize(doc)["classes"]}
    assert [e["mapping_id"] for e in rels]==original
    assert ledger[v.id]["terminal"]==Loss.STRUCTURAL_LOSS
    assert "participant_paths" not in ledger[v.id]


@pytest.mark.parametrize("bad",["ambiguous","off","fanout","target_null","multi","non_unique","wrong_ucc",
                                "partial_ucc","invalid_ucc","wrong_root","wrong_columns","unobserved"])
def test_reject_unproven_or_mismatched_evidence(tmp_path,bad):
    r = sample(tmp_path,declared=False)
    index,v = association(r)
    link = views(r,"relationship")[0]
    if bad in ("ambiguous","off"):
        slot = index.objects[dict(link.slots)["join_key"]]
        changed = replace(slot,backbone=Backbone.UNDERDETERMINED) if bad=="ambiguous" else replace(slot,selected="OFF")
    elif bad.endswith("ucc") or bad=="wrong_root":
        entity, = (e for e in views(r,"entity") if e.sources==v.sources[:1])
        slot = index.objects[dict(entity.slots)["identity"]]
        ev, = (index.objects[k] for k in slot.evidence if index.objects[k].test=="UCC")
        patch = {"partial_ucc":dict(support=(3,4)),"wrong_ucc":dict(claim='["unrelated"]'),
                 "invalid_ucc":dict(state=EvidenceState.CONTRADICTED),"wrong_root":dict(root=v.sources[1])}
        changed = replace(ev,**patch[bad])
    else:
        test = "KEY_FREQ" if bad in ("multi","wrong_columns") else "IND"
        ev, = (index.objects[k] for k in link.evidence if index.objects[k].test==test)
        patch = {"fanout":dict(max_fanout=2),"target_null":dict(target_nulls=1),"multi":dict(multi=1),
                 "wrong_columns":dict(columns=[["other","id"]]),"non_unique":dict(target_unique=False)}
        changed = (replace(ev,state=EvidenceState.UNOBSERVABLE) if bad=="unobserved"
                   else replace(ev,claim=json.dumps(json.loads(ev.claim)|patch[bad])))
    graph = replace(r.graph,objects=tuple(changed if o.id==changed.id else o for o in r.graph.objects))
    assert_reified(replace(r,graph=graph))


@pytest.mark.parametrize("modules",["none","mb,mc,me"])
def test_projection_switch_leaves_same_reified_graph_alone(tmp_path,monkeypatch,modules):
    r = sample(tmp_path)
    association(r)
    monkeypatch.setenv("WG_V16_MODULES",modules)
    compiler = compile_burr(r,None)
    doc = compiler.project(r.graph).documents
    assert len(doc["classes"])==3 and len(doc["object_properties"])==2
    assert all(e["belongsToClassMap"]=="stops_map" for e in doc["object_properties"])


def test_none_exact_baseline_054ab8f(tmp_path,monkeypatch):
    monkeypatch.setenv("WG_V16_MODULES","none")
    r = model(tmp_path,sql="CREATE TABLE tokens(note text, qty int);",tokens="note,qty\na,1\na,1")
    ob = compile_ob(r,OfficialOB(r.registry))
    burr = compile_burr(r,burr_reader)
    assert digest(r.graph)=="b34b7db056946071f6b00f8a96400ed022a9d5f730c4f445d91bab0e61bec80f"
    assert digest(ob.project(r.graph))=="914058c23f7b26e8ad461713e48f745f1b421cecda7b3f96fa1baf11392ebcf7"
    assert digest(ob.ledger)=="4f4bc80ccd71c7a5a17e89c0742c56437363843cd3ee80c719b114c87cfe24e1"
    assert digest(burr.project(r.graph))=="c04664d1e2364f4191b7509485dba253deca398c55eb629be7d47b232bbc5ca4"
