"""Wave 1A controls. Every source is invented and all builds use deterministic L0."""
from copy import deepcopy
from itertools import product

import duckdb
import pytest

from witnessgraph import config
from witnessgraph.build import compile_burr, compile_ob
from witnessgraph.candidates.bundles import Bundle
from witnessgraph.candidates.identity import participant_paths, wide_keys
from witnessgraph.candidates.keys import Context, discover_keys
from witnessgraph.canonical import digest
from witnessgraph.compiler.identities import translate
from witnessgraph.compiler.ob import DATATYPES, extension, field
from witnessgraph.compiler.ob_checks import _eob, check_documents, check_execution, check_multiset
from witnessgraph.compiler.publication import Detail, Publication, publication_level
from witnessgraph.compiler.semantic import ProgramIndex
from witnessgraph.ir import Backbone, Completeness as C
from witnessgraph.runtime.catalog import WitnessGraphLayer
from witnessgraph.solver.backbone import proposition_backbone
from witnessgraph.solver.cegis import WitnessCEGIS
from witnessgraph.solver.factors import score, tabulate
from witnessgraph.v16_flags import enabled
from witnessgraph.verify.decomposition import lossless_projection
from witnessgraph.verify.structural import NON_NULL_SUPPORT, fd
from wg_experiments.validation.burr_reader import burr_reader
from wg_experiments.validation.cases.helpers import ix, model, views
from wg_experiments.validation.official import OfficialOB


@pytest.fixture(autouse=True)
def default_modules(monkeypatch):
    # The mechanism tests explicitly exercise the shipping default even in
    # a process running a different paired ablation.
    monkeypatch.delenv("WG_V16_MODULES",raising=False)


def release(result, path, *, burr=False):
    ob = compile_ob(result,OfficialOB(result.registry))
    compilers = [ob]
    if burr:
        compilers.append(compile_burr(result,burr_reader))
    snap = result.release(path/"run",*compilers)
    assert all(c.validation["passed"] for c in compilers)
    assert ob.validation["wg_duckdb_validation"]=="PASSED" and ob.validation["eob_errors"]==0
    assert len(snap.gates)==10
    return tuple(compilers) if burr else ob


def entities(doc):
    return {c["concept"]:c for c in doc["ontology"]["ontology"] if c["type"]=="EntityType"}


def mapping(doc, name):
    result, = (m for m in doc["mapping"]["concept_mappings"] if m["concept"]==name)
    return result


def dataset(doc, name):
    return next(d for d in doc["semantic_model"]["datasets"] if d["name"]==name)


@pytest.mark.parametrize("raw,expected",[(None,"ab"),("none",""),("ma","a"),("mb","b"),
                                         ("all","ab"),("ma,mb","ab"),(" mb, ma ","ab")])
def test_ablation(monkeypatch,raw,expected):
    before = digest(config.EXECUTOR_CONFIG)
    monkeypatch.setenv("WG_V16_MODULES","none")
    assert not enabled("p0")
    if raw is None:
        monkeypatch.delenv("WG_V16_MODULES")
    else:
        monkeypatch.setenv("WG_V16_MODULES",raw)
    assert enabled("p0")==bool(expected)
    assert enabled("ma")==("a" in expected) and enabled("mb")==("b" in expected)
    assert digest(config.EXECUTOR_CONFIG)==before


def test_exact_baseline_054ab8f(tmp_path,monkeypatch):
    # Digests recorded from the clean checkout, before introducing the flag.
    monkeypatch.setenv("WG_V16_MODULES","none")
    result = model(tmp_path,sql="CREATE TABLE tokens(note text, qty int);",tokens="note,qty\na,1\na,1")
    ob = compile_ob(result,OfficialOB(result.registry))
    burr = compile_burr(result,burr_reader)
    assert digest(result.graph)=="b34b7db056946071f6b00f8a96400ed022a9d5f730c4f445d91bab0e61bec80f"
    assert digest(ob.project(result.graph))=="914058c23f7b26e8ad461713e48f745f1b421cecda7b3f96fa1baf11392ebcf7"
    assert digest(ob.ledger)=="4f4bc80ccd71c7a5a17e89c0742c56437363843cd3ee80c719b114c87cfe24e1"
    assert digest(burr.project(result.graph))=="c04664d1e2364f4191b7509485dba253deca398c55eb629be7d47b232bbc5ca4"


def test_legacy_surface_preserves_alias_resolution_and_ranking():
    original = dict(nodes=[dict(id="r",op="LIT",args=[7])],
                    catalog=[dict(id="a",root="r",name="Sales",kind="metric",aliases=["net"]),
                             dict(id="b",root="r",name="Weekly sales",kind="metric")])
    larger = deepcopy(original)
    larger["catalog"].insert(0,dict(id="c",name="Net sales",aliases=["net"],kind="metric",
                                    introduced_in="v1.6"))
    larger["nodes"].insert(0,dict(id="c",op="LIT",args=[8],introduced_in="v1.6"))
    old,legacy = WitnessGraphLayer(original),WitnessGraphLayer(larger,legacy=True)
    assert legacy.resolve("net")==old.resolve("net")
    assert legacy.browse("sales")==old.browse("sales")
    assert WitnessGraphLayer(larger).browse("sales")!=old.browse("sales")


def test_proposition_ignores_utility_and_mdl_but_obeys_evidence_and_budget():
    domains = {"x":("a","b"),"y":("a","b")}
    factors = [tabulate(domains,("x","y"),lambda x,y:score(i=int(x==y),utility=int(x=="a"),mdl=-2))]
    solver = WitnessCEGIS(domains,factors)
    best = solver.solve()
    assert set(best.backbone.values())=={Backbone.UNDERDETERMINED}
    args = solver.verified,best.assignment,best.score
    assert proposition_backbone(*args,lambda h:h["x"]==h["y"]).state==Backbone.DETERMINED
    proof = proposition_backbone(*args,lambda h:h["x"]=="a",scope=("x",))
    assert proof.state==Backbone.UNDERDETERMINED and proof.alternative=={"x":"b","y":"b"}
    assert proposition_backbone(*args,lambda h:True,limit=1).state==Backbone.UNKNOWN
    assert proposition_backbone(*args,lambda h:True,seconds=0).state==Backbone.UNKNOWN
    assert solver.solve().assignment==best.assignment and not solver.cuts


def test_proposition_replays_cegis_instead_of_trusting_static_alternatives():
    def separate(h):
        if h["x"]=="c":
            return (("x","c"),)
    solver = WitnessCEGIS({"x":("a","b","c")},separate=separate)
    best = solver.solve()
    proof = proposition_backbone(solver.verified,best.assignment,best.score,lambda h:h["x"]!="c")
    assert proof.state==Backbone.DETERMINED and solver.rejected==1


def test_no_unobservable_certification():
    ctx = Context("a",C.COMPLETE,"scope")
    good = ctx.evidence("IND","claim")
    unknown = ctx.evidence("KEY_FREQ","claim",valid=None)
    args = dict(grounded=True,invariant=True,represented=True)
    assert publication_level([good],**args)==Publication.CERTIFIED
    assert publication_level([good,unknown],**args)==Publication.UNRESOLVED
    sample = Context("a",C.SAMPLE,"scope").evidence("IND","claim")
    assert publication_level([sample],**args)==Publication.SNAPSHOT_OBSERVED
    for missing in args:
        assert publication_level([good],**(args|{missing:False}))!=Publication.CERTIFIED


def test_minimal_hitting_set_above_width_three_and_abstention(monkeypatch):
    names = ("post_id","group_id","item_id","unit_id")
    rows = list(product((0,1),repeat=4))
    def discover(rows,cols,level=C.COMPLETE):
        with ix(**dict(zip(cols,zip(*rows)))) as index:
            profiles = {}
            found = discover_keys(index,profiles=profiles,context=Context("t",level,"s"))
            assert not list(wide_keys(index,cols,profiles,[],probes=0))
            return [set(k.columns) for k in found]
    assert discover(rows,names)==[set(names)]
    assert not discover(rows+rows[:1],names)
    assert not discover(rows,names,C.SAMPLE)
    assert not discover(rows,("post_id","cost","note","size"))
    assert not discover(rows+[(None,2,2,2)],names)
    monkeypatch.setenv("WG_V16_MODULES","none")
    assert not discover(rows,names)


def test_occurrences_keep_duplicate_rows_but_never_become_business_keys(tmp_path):
    r = model(tmp_path/"in",sql="CREATE TABLE packets(note text,qty int,wg_occurrence int);",
              packets="note,qty,wg_occurrence\nNA,-1,1\nNA,-1,1\na,3,1")
    base, = views(r,"entity")
    assert not base.k and base.g and not r.pool.relations[0].keys
    ob,burr = release(r,tmp_path,burr=True)
    doc = ob.last_readback
    ds = dataset(doc,"packets")
    ext = _eob(ds)
    col = ext["occurrence_key"]
    assert col!="wg_occurrence" and ext["identity_kind"]=="occurrence"
    assert not ds.keys() & {"unique_keys","primary_key"} and "grain" not in ext
    assert ProgramIndex(r.graph).physical_grain(base,ob.bindings["packets"]) is None
    assert entities(doc)["packets"]["identify_by"]==["by_"+col]
    assert mapping(doc,"packets")["object_mappings"][0]["referent_mappings"][0]["expression"]=="packets."+col
    assert Detail.OCCURRENCE_MAPPED in ob.ledger[base.id]["details"]
    assert not doc["semantic_model"].get("relationships") and not burr.last_readback["object_properties"]
    assert "duplicate" in burr.project(r.graph).reasons["packets"]
    assert ob.validation["rows"]=={"packets":3}
    db = ob.official.database(next((tmp_path/"run"/"snapshots").glob("*/ob")))
    try:
        db.load()
        assert db.con.execute(f'SELECT count(*),count(distinct "{col}") FROM core.packets WHERE qty=\'-1\'').fetchall()==[(2,2)]
    finally:
        db.con.close()
    bad = deepcopy(doc)
    dataset(bad,"packets")["primary_key"] = [col]
    with pytest.raises(ValueError,match="business grain"):
        check_documents(bad,DATATYPES)


@pytest.mark.parametrize("header,row,wide",[
    ("area,North,,South,\nregion,qty,tax,qty,tax","a,1,2,3,4",True),
    ("region,"+",".join(f"2025-{m:02d}-01" for m in range(1,7)),"a,1,2,3,4,5,6",True),
    ("region,2025-01-01,2025-02-01T00:00:00,note","a,1,2,x",True),
    ("region,2025-01-01,qty,note","a,1,2,x",False),
])
def test_keyless_matrix_and_scalar_occurrence_bindings(tmp_path,header,row,wide):
    r = model(tmp_path/"in",observations=f"{header}\n{row}\n{row}")
    base, = views(r,"entity")
    assert not base.k
    ob = release(r,tmp_path)
    doc = ob.last_readback
    ext = _eob(dataset(doc,"observations"))
    entry = ob.ledger[base.id]
    if wide:
        assert "occurrence_key" not in ext
        assert entry["reason"]==Detail.MISSING_BUSINESS_IDENTITY
        assert Detail.OCCURRENCE_MAPPED not in entry["details"]
        assert not any(m["concept"]=="observations" for m in doc["mapping"]["concept_mappings"])
    else:
        assert ext["identity_kind"]=="occurrence" and Detail.OCCURRENCE_MAPPED in entry["details"]
        assert mapping(doc,"observations")["link_mappings"]
        assert ob.validation["rows"]["observations"]==2


def test_projection_witness_checks_occurrence_map_and_nulls():
    with ix(k=[1,1,2],v=["x","x","y"],bad=["x","z","y"],missing=[None,"x","y"]) as index:
        assert lossless_projection(index,("k",),("v",))
        assert not lossless_projection(index,("k",),("bad",))
        assert not lossless_projection(index,("k",),("missing",))


def test_invariant_owner_in_competing_decompositions(tmp_path,monkeypatch):
    def bundles(rel):
        if rel.name!="events":
            return ()
        answer = []
        for k,a in [("site_id","site_title"),("user_id","label"),("team_id","label")]:
            stat = fd(rel.index,(k,),a)[NON_NULL_SUPPORT]
            assert stat.errors==0
            ev = rel.context.evidence("APPROX_FD",(k,a,stat.policy,0),support=(stat.rows,stat.rows))
            answer.append(Bundle("ENTITY_PROJECTION",(k,),(a,),10,("IDENTIFIER_STRUCTURE",),evidence=(ev,)))
        return tuple(answer)
    monkeypatch.setattr("witnessgraph.build.discover_bundles",bundles)
    text = "id,site_id,site_title,user_id,team_id,label\n"+"\n".join(
        f"{i},{i%3},s{i%3},{i%4},{i%6},v{i%2}" for i in range(60))
    r = model(tmp_path/"lake",sql="CREATE TABLE events(id int primary key,site_id int,site_title text,"
              "user_id int,team_id int,label text);",events=text)
    index = ProgramIndex(r.graph)
    projections = views(r,"ENTITY_PROJECTION")
    assert len(projections)==2
    for v in projections:
        assert index.objects[dict(v.slots)["entity_bundle"]].backbone==Backbone.UNDERDETERMINED
        key = index.column(v.k[0]).name
        attr = "site_title" if key=="site_id" else "label"
        assert index.exact_projection(v,(key,),{attr})==(key=="site_id")
    ob,burr = release(r,tmp_path,burr=True)
    roles = {item["name"] for item in entities(ob.last_readback)["events"]["relationships"]}
    assert "label" in roles and "site_title" not in roles
    assert sum(e.get("exact_projection",False) for e in ob.ledger.values())==1
    assert len(burr.last_readback["classes"])==2
    props = {p["column"]:p["belongsToClassMap"] for p in burr.last_readback["data_properties"]}
    assert props["events.site_title"]!="events_map" and props["events.label"]=="events_map"


def test_split_local_subjects_retain_namespaces_and_outbound_roles(tmp_path):
    r = model(tmp_path/"in",**{
        "zone1/stock":"item_id,label,section_id\n1,first,9\n2,second,8",
        "zone2/stock":"item_id,label,section_id\n1,other,9\n2,another,9",
        "sections":"section_id,location\n8,X\n9,Y"})
    ob = release(r,tmp_path)
    doc = ob.last_readback
    entity, = (c for c in entities(doc).values() if len(c.get("identify_by",()))==2)
    cm = mapping(doc,entity["concept"])
    assert len(cm["object_mappings"])==2
    edge, = [r["name"] for r in entity["relationships"] if r["roles"][0]["concept"]=="sections"]
    members = set()
    for obj in cm["object_mappings"]:
        namespace,key = obj["referent_mappings"]
        name,col = namespace["expression"].split(".")
        members.add(name)
        assert key["expression"]==name+".item_id"
        assert _eob(dataset(doc,name))["member_namespaces"]=={name:col}
        links = [l for l in cm["link_mappings"] if l["object_mapping"]==obj]
        child, = [c for l in links for c in l["children"] if c["object_mapping"]["concept"]=="sections"]
        assert child["relationship"]==edge
        assert child["object_mapping"]["referent_mappings"][0]["expression"]==name+".section_id"
        assert {c["relationship"]:c["object_mapping"]["expression"] for l in links for c in l["children"]
                if "expression" in c["object_mapping"]}=={"label":name+".label","section_id":name+".section_id"}
    assert len(members)==2 and sum(ob.validation["matches"].values())==4
    bad = deepcopy(doc)
    m = mapping(bad,entity["concept"])
    m["object_mappings"][1] = m["object_mappings"][0]
    with pytest.raises(ValueError,match="duplicate member"):
        check_documents(bad,DATATYPES)
    bad = deepcopy(doc)
    ds = dataset(bad,min(members))
    ext = _eob(ds)
    ext["member_namespaces"] = {max(members):"wg_member"}
    ds["custom_extensions"] = extension(**ext)
    with pytest.raises(ValueError):
        check_documents(bad,DATATYPES)


@pytest.mark.parametrize("right",["1,3\n2,4","1,b\n1,d"])
def test_local_collision_or_incompatible_payload_does_not_merge(tmp_path,right):
    r = model(tmp_path/"in",**{"zone1/items":"item_id,label\n1,a\n2,c",
                             "zone2/items":"item_id,label\n"+right})
    doc = release(r,tmp_path).last_readback
    assert all(len(m["object_mappings"])==1 for m in doc["mapping"]["concept_mappings"])


@pytest.mark.parametrize("computed,sql",[
    ("ref",'NULLIF("ref", 0)'), ("code",'CAST("code" AS TEXT)'),
    ("second",'"t"."second"'), ("second","(SELECT 1)"),
])
def test_translate_abstains_before_mutating_for_computed_fields(computed,sql):
    def column(name):
        return field(name,name,sql=sql if name==computed else None)
    original = dict(source="raw.events",fields=[column("ref")])
    target = dict(source="raw.lookup",fields=[column(k) for k in ("code","first","second")])
    ds = deepcopy(original)
    assert translate(ds,original,target,[("ref","code")],["first","second"],"link") is None
    assert ds==original


def test_translated_lookup_replays_occurrence_bag_and_rejects_wrong_identity(tmp_path):
    r = model(tmp_path/"in",sql="CREATE TABLE products(id int primary key, code text unique);"
              "CREATE TABLE purchases(seq int primary key,ref text references products(code));",
              products="id,code\n1,A\n2,B",purchases="seq,ref\n1,B\n2,A\n3,A")
    ob,burr = release(r,tmp_path,burr=True)
    doc = ob.last_readback
    lookup, = _eob(dataset(doc,"purchases"))["key_translations"]
    column, = lookup["columns"]
    cm = mapping(doc,"purchases")
    target, = (c["object_mapping"] for l in cm["link_mappings"] for c in l["children"]
               if c["object_mapping"]["concept"]=="products")
    assert target["referent_mappings"]==[dict(relationship="by_id",expression="purchases."+column)]
    assert ob.validation["matches"]=={lookup["relationship"]:3}
    assert burr.last_readback["object_properties"][0]["join"]==["purchases.ref = products.code"]
    edge, = views(r,"relationship")
    assert ob.ledger[edge.id]["publication"]==Publication.CERTIFIED
    db = ob.official.database(next((tmp_path/"run"/"snapshots").glob("*/ob")))
    try:
        db.load()
        assert db.con.execute(f'SELECT "{column}" FROM core.purchases ORDER BY seq').fetchall()==[("2",),("1",),("1",)]
        db.con.execute(f"""UPDATE core.purchases SET "{column}"=CASE WHEN seq='1' THEN '1'
                       WHEN seq='2' THEN '2' ELSE "{column}" END""")
        with pytest.raises(ValueError,match="match bag"):
            check_execution(db.con,doc,ob.bindings,ob.official,None)
    finally:
        db.con.close()


@pytest.mark.parametrize("duplicate,level",[(True,C.COMPLETE),(False,C.SAMPLE)])
def test_ambiguous_or_incomplete_alternate_key_never_translates(tmp_path,duplicate,level,monkeypatch):
    from witnessgraph.candidates.joins import measure
    def joins(relations):
        tables = {t.name:t for t in relations}
        return [measure(tables["orders"],tables["parts"],(("part_code","code"),),reference=False)]
    monkeypatch.setattr("witnessgraph.build.discover_joins",joins)
    r = model(tmp_path/"in",sql="CREATE TABLE parts(id int primary key,code text);"
              "CREATE TABLE orders(id int primary key,part_code text);",level=level,
              parts="id,code\n1,X\n2,"+("X" if duplicate else "Y"),orders="id,part_code\n1,X\n2,X")
    ob = release(r,tmp_path)
    doc = ob.last_readback
    assert not _eob(dataset(doc,"orders")).get("key_translations")
    edge, = views(r,"relationship")
    assert Detail.TARGET_KEY_MISMATCH in ob.ledger[edge.id]["details"]
    assert ob.ledger[edge.id]["publication"]!=Publication.CERTIFIED
    assert not any("referent_mappings" in child["object_mapping"] for link in
                   mapping(doc,"orders")["link_mappings"] for child in link["children"])


def test_bag_equivalence_rejects_equal_set_and_count_with_different_fanout():
    with duckdb.connect() as con:
        assert not check_multiset(con,"(VALUES (1),(1),(2))","(VALUES (1),(2),(2))")


@pytest.mark.parametrize("fk,modules,expect",[(True,"none",True),(True,"ma",False),
                                              (False,"ma",True),(True,"mb",True)])
def test_sample_integer_inclusion_on_mixed_schema(tmp_path,monkeypatch,fk,modules,expect):
    monkeypatch.setenv("WG_V16_MODULES",modules)
    ddl = " references bins(id)" if fk else ""
    r = model(tmp_path/"in",sql="CREATE TABLE bins(id int primary key); CREATE TABLE samples(code int,tag int);"
              f"CREATE TABLE declared(num int{ddl});",level=C.SAMPLE,
              bins="id\n"+"\n".join(str(i*13) for i in range(1,21)),
              samples="code,tag\n"+"\n".join(f"{(i%15+1)*13},1" for i in range(40)),declared="num\n13\n26")
    selected = [j for k in r.pool.links if (j:=r.pool.choices[k].values[r.solver.assignment[k]])]
    assert any(j.source_cols==("code",) and j.stats.ind_row==1 for j in selected)==expect
    assert any(j.declared for j in selected)==fk
    ob,burr = release(r,tmp_path,burr=True)
    assert len(burr.last_readback["object_properties"])==int(fk)+int(expect)
    if modules!="none" and expect:
        assert any(Detail.SAMPLE_ONLY_SUGGESTION in e["details"] for e in ob.ledger.values())


@pytest.mark.parametrize("level,ddl,fk,expect",[
    (C.SAMPLE,True,True,False), (C.SAMPLE,True,False,True),
    (C.COMPLETE,True,True,True), (C.COMPLETE,False,False,True),
])
def test_alternate_name_join_depends_on_schema_and_scope(tmp_path,level,ddl,fk,expect):
    parent = " references bins(id)" if fk else ""
    sql = ("CREATE TABLE companies(id int primary key,company_name text unique);"
           "CREATE TABLE orders(company_name text,qty int);"
           f"CREATE TABLE bins(id int primary key,parent int{parent});"
           "CREATE TABLE scans(bin_id int,reading int);") if ddl else ""
    r = model(tmp_path/"in",level=level,sql=sql,
              companies="id,company_name\n11,Alpha\n12,Beta\n13,Gamma",
              orders="company_name,qty\nAlpha,3\nBeta,2\nBeta,1\nGamma,1",
              bins="id,parent\n1,1\n2,1\n3,2",scans="bin_id,reading\n1,4\n2,5\n2,6")
    inferred = {j.pairs for j in r.pool.joins if not j.declared}
    assert ((("company_name","company_name"),) in inferred)==expect
    assert (("bin_id","id"),) in inferred


@pytest.mark.parametrize("connected",[False,True])
def test_sample_descriptor_guard_without_target_primary_key(tmp_path,connected):
    ref = " references companies(id)" if connected else ""
    r = model(tmp_path/"in",level=C.SAMPLE,sql="CREATE TABLE companies(id int unique,company_name text unique);"
              f"CREATE TABLE orders(company_id int{ref},company_name text);"
              "CREATE TABLE bins(id int primary key,parent int references bins(id));",
              companies="id,company_name\n11,Alpha\n12,Beta\n13,Gamma",
              orders="company_id,company_name\n11,Alpha\n12,Beta\n12,Beta\n13,Gamma",
              bins="id,parent\n1,1\n2,1\n3,2")
    assert any(j.pairs==(("company_id","id"),) and j.declared==connected for j in r.pool.joins)
    assert any(j.pairs==(("company_name","company_name"),) for j in r.pool.joins)==(not connected)


def test_named_sample_reference_survives_alongside_declared_self_reference(tmp_path):
    r = model(tmp_path/"in",sql="CREATE TABLE bins(id int primary key,parent int references bins(id));"
              "CREATE TABLE scans(bin_id int,reading int);",level=C.SAMPLE,
              bins="id,parent\n1,1\n2,1\n3,2",scans="bin_id,reading\n1,4\n2,5\n2,6")
    _,burr = release(r,tmp_path,burr=True)
    assert {tuple(e["join"]) for e in burr.last_readback["object_properties"]}=={
        ("bins.parent = bins.id",),("scans.bin_id = bins.id",)}


@pytest.mark.parametrize("level",[C.COMPLETE,C.SAMPLE])
@pytest.mark.parametrize("directed",[False,True])
def test_ternary_requires_independent_role_evidence_and_keeps_context(tmp_path,directed,level):
    a,b = ("from_port_id","to_port_id") if directed else ("depot_id","stop_id")
    r = model(tmp_path/"in",sql="CREATE TABLE depot(id int primary key); CREATE TABLE stop(id int primary key);"
        "CREATE TABLE boats(id int primary key); CREATE TABLE trips(id int primary key,"
        f"{a} int references depot(id),{b} int references stop(id),boat_id int references boats(id),qty int);",
        level=level,depot="id\n1\n2",stop="id\n5\n6",boats="id\n7\n8",
        trips=f"id,{a},{b},boat_id,qty\n1,1,5,7,4\n2,1,5,8,3")
    association, = views(r,"association")
    assert ProgramIndex(r.graph).selected(association,"association")=="REIFY"
    ob,burr = release(r,tmp_path,burr=True)
    doc = burr.last_readback
    assert len(doc["object_properties"])==3+int(directed)
    assert sum(e["belongsToClassMap"]=="trips_map" for e in doc["object_properties"])==3
    assert any(p["column"]=="trips.qty" and p["belongsToClassMap"]=="trips_map" for p in doc["data_properties"])
    assert sorted(ob.validation["matches"].values())==[2,2,2]
    paths = _eob(dataset(ob.last_readback,"trips")).get("participant_paths",[])
    assert bool(paths)==directed
    if directed:
        assert paths[0]["semantics"]=="EXISTS" and paths[0]["subject"]=="depot" and paths[0]["target"]=="stop"
    else:
        assert Detail.MISSING_PARTICIPANT_PATH in ob.ledger[association.id]["details"]


@pytest.mark.parametrize("level",[C.COMPLETE,C.SAMPLE])
def test_declared_pair_key_with_payload_projects_and_retains_hub(tmp_path,level):
    r = model(tmp_path/"in",sql="CREATE TABLE writers(id int primary key); CREATE TABLE books(id int primary key);"
              "CREATE TABLE credits(author int references writers(id),book int references books(id),fee int,"
              "primary key(author,book));",writers="id\n1\n2",books="id\n5\n6",
              level=level,credits="author,book,fee\n1,5,3\n2,5,4\n1,6,1")
    association, = views(r,"association")
    index = ProgramIndex(r.graph)
    assert len(list(index.participant_paths(association)))==1
    assert index.fact(association,"PARTICIPANT_PATHS")[0]["basis"]=="DECLARED_PAIR_KEY"
    ob,burr = release(r,tmp_path,burr=True)
    if level==C.SAMPLE:
        for compiler in (ob,burr):
            assert compiler.ledger[association.id]["publication"]==Publication.SNAPSHOT_OBSERVED
    assert len(burr.last_readback["object_properties"])==3
    assert "credits" in entities(ob.last_readback)
    assert any(p["column"]=="credits.fee" for p in burr.last_readback["data_properties"])
    assert len(_eob(dataset(ob.last_readback,"credits"))["participant_paths"])==1


@pytest.mark.parametrize("declared,last,expected",[(True,"6",True),(False,"6",False),(True,"7",False)])
def test_sample_pair_requires_two_observed_declared_references(tmp_path,declared,last,expected):
    ref = " references books(id)" if declared else ""
    r = model(tmp_path/"in",level=C.SAMPLE,
              sql="CREATE TABLE writers(id int primary key); CREATE TABLE books(id int primary key);"
              f"CREATE TABLE credits(writer_id int references writers(id),book_id int{ref},fee int,"
              "unique(writer_id,book_id));",writers="id\n1\n2",books="id\n5\n6",
              credits=f"writer_id,book_id,fee\n1,5,3\n2,5,4\n1,{last},1")
    hub, = [rel for rel in r.pool.relations if rel.name=="credits"]
    edges = [j for j in r.pool.joins if j.left==hub.id]
    assert len(edges)==2 and sum(j.declared for j in edges)==1+int(declared)
    assert bool(list(participant_paths(hub,edges)))==expected


def test_contact_and_location_on_fact_and_one_to_one_are_not_subtypes(tmp_path):
    r = model(tmp_path/"in",sql="CREATE TABLE docs(id int primary key); CREATE TABLE entries("
              "id int primary key references docs(id),email text,city text,amount int);",
              docs="id\n1\n2",entries="id,email,city,amount\n1,a@b,U,-1\n2,c@d,V,2")
    ob = release(r,tmp_path)
    assert not any(c.get("extends") for c in entities(ob.last_readback).values())
    assert len(ob.validation["matches"])==1


def test_co_located_directed_roles_keep_payload_and_repeated_pairs(tmp_path):
    r = model(tmp_path/"in",sql="CREATE TABLE trips(from_node_id int,to_node_id int,weight int);",
              trips="from_node_id,to_node_id,weight\n1,2,3\n1,2,4\n1,2,4\n2,3,5")
    ob,burr = release(r,tmp_path,burr=True)
    v, = views(r,"SAME_ROW_RELATION")
    assert ob.ledger[v.id]["participant_paths"]==[["from_node_id","to_node_id"]]
    assert ob.validation["rows"]=={"trips":4} and not ob.validation["matches"]
    doc = burr.last_readback
    assert any(p["column"]=="trips.weight" and p["belongsToClassMap"]=="trips_map"
               for p in doc["data_properties"])
    assert len(doc["classes"])==3 and len(doc["object_properties"])==3
    assert all("join" not in e for e in doc["object_properties"])


def test_composite_local_keys_preserve_native_grain_and_partitions(tmp_path):
    text = "dept_id,part_id,note\n1,1,a\n1,2,b\n2,1,c\n2,2,d"
    result = model(tmp_path/"in",**{"site1/inventory":text,"site2/inventory":text})
    ob = release(result,tmp_path)
    doc = ob.last_readback
    subject, = entities(doc).values()
    assert subject["identify_by"]==["by_wg_member","by_dept_id","by_part_id"]
    assert len(mapping(doc,subject["concept"])["object_mappings"])==2
    assert sum(ob.validation["rows"].values())==8
    assert all(not _eob(d).get("grain") for d in doc["semantic_model"]["datasets"])


def test_self_reference_with_alternate_key_keeps_direct_physical_fk(tmp_path):
    r = model(tmp_path/"in",sql="CREATE TABLE hierarchy(id int primary key, external_code text unique,"
              " parent_code text references hierarchy(external_code));",
              hierarchy="id,external_code,parent_code\n1,A,A\n2,B,A\n3,C,B")
    ob,burr = release(r,tmp_path,burr=True)
    doc = ob.last_readback
    lookup, = _eob(dataset(doc,"hierarchy"))["key_translations"]
    assert ob.validation["matches"]=={lookup["relationship"]:3}
    assert any(p["join"]==["hierarchy.parent_code = hierarchy.external_code"]
               for p in burr.last_readback["object_properties"])


def test_unobserved_declared_fk_is_not_a_certified_link(tmp_path):
    r = model(tmp_path/"in",sql="CREATE TABLE books(id int primary key);"
              "CREATE TABLE pages(id int primary key, book_id int references books(id));",
              books="id",pages="id,book_id",level=C.SAMPLE)
    edge, = views(r,"relationship")
    for c in (compile_ob(r,OfficialOB(r.registry)),compile_burr(r,burr_reader)):
        c.project(r.graph)
        assert c.ledger[edge.id]["publication"]==Publication.UNRESOLVED


def test_equal_evidence_base_identity_can_reserve_a_dependent(tmp_path,monkeypatch):
    def bundles(rel):
        stat = fd(rel.index,("item_id",),"alias")[NON_NULL_SUPPORT]
        ev = rel.context.evidence("APPROX_FD",("item_id","alias",stat.policy,stat.errors),
                                  support=(stat.rows,stat.rows))
        return (Bundle("ENTITY_PROJECTION",("item_id",),("alias",),10,("IDENTIFIER_STRUCTURE",),
                       evidence=(ev,)),)
    monkeypatch.setattr("witnessgraph.build.discover_bundles",bundles)
    rows = "item_id,slot_id,alias\n"+"\n".join(f"{i},{j},a{i}" for i,j in product(range(5),range(8)))
    result = model(tmp_path/"lake",events=rows)
    index = ProgramIndex(result.graph)
    v, = views(result,"ENTITY_PROJECTION")
    base, = views(result,"entity")
    assert index.objects[dict(base.slots)["identity"]].backbone==Backbone.UNDERDETERMINED
    assert index.objects[dict(v.slots)["entity_bundle"]].backbone==Backbone.DETERMINED
    assert not index.exact_projection(v,("item_id",),{"alias"})
    assert "alias" in {r["name"] for r in entities(release(result,tmp_path).last_readback)["events"]["relationships"]}


def test_incoming_member_reference_uses_target_namespace(tmp_path):
    result = model(tmp_path/"in",a1="item_id,value\n1,x\n1,y\n2,z",a2="item_id,value\n3,v\n4,w\n4,u",
                   b1="item_id,label\n1,a\n2,b",b2="item_id,label\n3,c\n4,d")
    ob = release(result,tmp_path)
    doc = ob.last_readback
    targets = set()
    for name,target in (("a1","b1"),("a2","b2")):
        member = _eob(dataset(doc,name))["member_namespaces"][target]
        reference, = [child["object_mapping"] for link in mapping(doc,name)["link_mappings"]
                      for child in link["children"] if "referent_mappings" in child["object_mapping"]]
        targets.add(reference["concept"])
        assert [r["expression"] for r in reference["referent_mappings"]]==[name+"."+member,name+".item_id"]
    assert len(targets)==1
    bad = deepcopy(doc)
    ds = dataset(bad,"a2")
    ext = _eob(ds)
    ext["member_namespaces"] = {"b1":member}
    ds["custom_extensions"] = extension(**ext)
    with pytest.raises(ValueError,match="member reference"):
        check_documents(bad,DATATYPES)
