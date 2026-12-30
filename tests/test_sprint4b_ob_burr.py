"""Sprint 4B. Synthetic physical inputs and prediction-side public readers only."""
from fractions import Fraction
import json

import duckdb
import openpyxl
import pyarrow as pa
import pyarrow.parquet as parquet
import pytest

from witnessgraph.build import build, compile_burr, compile_ob
from witnessgraph.candidates.bundles import Bundle
from witnessgraph.candidates.joins import _match
from witnessgraph.compiler.burr import direct_mapping
from witnessgraph.compiler.ob_checks import _ansi, _eob, _quoted_metric, _references, metric_ref
from witnessgraph.compiler.semantic import ProgramIndex, _enum_clause
from witnessgraph.induction.tasks import _properties
from witnessgraph.ir import Completeness, EvidenceState, FieldRef
from witnessgraph.registry import SourceRegistry
from wg_experiments.runners.phase3 import save
from wg_experiments.runners.revisions import versions
from wg_experiments.validation.burr_reader import burr_reader
from wg_experiments.validation.cases.helpers import files, model, views
from wg_experiments.validation.official import O, OfficialOB


def _pick(req):
    return {"pick":"o0","cite":["e0"],"alt":[]}


def _ob(result,path):
    compiler = compile_ob(result,OfficialOB(result.registry))
    snap = result.release(path,compiler)
    assert compiler.validation["passed"] and compiler.validation["wg_duckdb_validation"]=="PASSED"
    return compiler,path/"snapshots"/snap.id/"ob"


def _layers(monkeypatch,folder,lake):
    monkeypatch.syspath_prepend(str(O))
    from eob_t1.score import core, layers
    prediction = core.build_model(folder,"model",core.LakeIndex(lake))
    return layers,prediction,layers.build_layers(folder,prediction)


def _chosen(r):
    return [j for key in r.pool.links if (j:=r.pool.choices[key].values[r.solver.assignment[key]])]


def _attrs(doc):
    return {item["column"] for item in doc["data_properties"]}


def test_summary_can_be_the_first_artifact_in_arm(tmp_path):
    path = tmp_path/"run"/"arm"/"summary.json"
    save(path,{"passes":1})
    save(path,{"passes":2})
    assert json.loads(path.read_text())=={"passes":2}
    assert not path.with_suffix(".part").exists()


def test_burr_revision_inventory_includes_the_public_mapping_parser():
    sources = versions("burr")["code"]["scorer"]
    assert any(path.endswith(("/mapping_parser/mapping/__init__.py","/mapping_parser/mapping.py"))
               for path in sources)


def test_safe_metrics_execute_and_public_reader_binds_columns(tmp_path,monkeypatch):
    lake = tmp_path/"lake"
    lake.mkdir()
    rows = pa.table({"item_id":[1,2,3],"turnover":[10.5,None,4.5],"units":[1,2,3],
                     "from":[1.5,2.5,3.5],"volume":[2,4,5]})
    parquet.write_table(rows,lake/"ledger.parquet")
    compiler,folder = _ob(build(SourceRegistry(lake).scan()),tmp_path/"release")
    sql = {m["name"]:_ansi(m) for m in compiler.last_readback["semantic_model"]["metrics"]}
    assert set(sql)=={"sum_ledger_turnover","sum_ledger_units","sum_ledger_volume"}
    assert sql["sum_ledger_turnover"]=="SUM(TRY_CAST(ledger.turnover AS DOUBLE))"
    assert sql["sum_ledger_units"]=="SUM(TRY_CAST(ledger.units AS DOUBLE))"
    assert sql["sum_ledger_volume"]=="SUM(TRY_CAST(ledger.volume AS DOUBLE))"
    assert not any("item_id" in expr or '"from"' in expr for expr in sql.values())
    assert compiler.validation["metrics"]["sum_ledger_turnover"]==15
    assert compiler.validation["metrics"]["sum_ledger_volume"]==11
    with duckdb.connect() as con:
        con.register("ledger",rows)
        for name,expr in sql.items():
            old = con.execute(f"SELECT {_quoted_metric(expr)} FROM ledger").fetchone()[0]
            assert old==compiler.validation["metrics"][name]
    _,_,parsed = _layers(monkeypatch,folder,lake)
    assert len(parsed.metrics)==len(sql)


@pytest.mark.parametrize("table,col,expected",[
    ("_t02","c_7","_t02.c_7"),("Table","amt",'"Table".amt'),("entries","order",'entries."order"'),
    ("left","right",'"left"."right"'),("map","amount","map.amount"),
    ("order book",'q"ty','"order book"."q""ty"'),("42","line-item",'"42"."line-item"')])
def test_metric_identifiers_quoted_only_where_needed(table,col,expected):
    ref = metric_ref(table,col)
    assert ref==expected
    assert _references(f"COUNT({ref}) + length('some.text')")=={table+"."+col}


def test_constraint_replay_on_typed_workbook_and_individually_inferred_csvs(tmp_path,monkeypatch):
    """The same column can be text in core, DOUBLE or BOOLEAN at the file anchor."""
    lake = tmp_path/"lake"
    lake.mkdir()
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["seq","binary_marker"])
    for i in range(40):
        sheet.append([i,"NA" if i%9==0 else i%2])
    book.save(lake/"observations.xlsx")
    for part,values in enumerate((["YES","NO","Yes","No"],["yes","no","n/a"])):
        (lake/f"survey_{part}.csv").write_text("seq,response\n"+"".join(
            f"{part*40+i},{values[i%len(values)]}\n" for i in range(40)))
    result = build(SourceRegistry(lake).scan(),mode="wg_27b_auto",llm_client=_pick)
    compiler,folder = _ob(result,tmp_path/"release")
    assert compiler.validation["requires"]>=2
    layers,prediction,parsed = _layers(monkeypatch,folder,lake)
    checked = layers.validate_model_constraints(prediction,parsed,lake,None)
    assert checked["invalid_syntax"]==checked["violated"]==0
    assert {("observations.xlsx","binary_marker"),("survey_0.csv","response"),
            ("survey_1.csv","response")}<=checked["valid"]
    # Replay the old spelling against the exact same physical anchors.
    for (path,col),concepts in parsed.vt.items():
        if col not in ("response","binary_marker"):
            continue
        for concept in concepts:
            entry = parsed.concepts[concept]
            if entry["requires"]:
                entry["requires_clauses"] = ["value IN ('0','1','NA')" if col=="binary_marker"
                    else "value IN ('NO','No','YES','Yes','n/a','no','yes')"]
    prior = layers.validate_model_constraints(prediction,parsed,lake,None)
    assert prior["violated"]==2


@pytest.mark.parametrize("domain,good,bad,unobserved_text",[
    (["0","1","NA"],"1.0::DOUBLE","2.0::DOUBLE","1.0"),
    (["YES","No","n/a"],"true","'maybe'","true")])
def test_typed_equivalents_never_relax_the_physical_text_domain(domain,good,bad,unobserved_text):
    pred = _enum_clause(domain)
    with duckdb.connect() as con:
        def passes(value):
            return con.execute(f"SELECT ({pred}) FROM (SELECT {value} AS value)").fetchone()[0]
        assert passes(good) is True and passes(bad) is False
        assert passes("'"+unobserved_text+"'") is False
        assert all(passes("'"+v+"'") is True for v in domain)


def test_observed_sample_is_not_a_closed_enum(tmp_path):
    r = model(tmp_path,level=Completeness.SAMPLE,items="status,seq\n"+"\n".join(
        f"{i%2},{i}" for i in range(30)))
    rel, = r.pool.relations
    assert all("enum" not in p for p in _properties(rel,rel.fields.values(),{}).values())


@pytest.mark.parametrize("col",["class","type","kind","role","status","category","subtype"])
def test_plain_enum_has_no_subtype_option_even_with_a_model(tmp_path,col):
    raw = f"uid,{col},description\n"+"".join(
        f"{n},{v},row{n}\n" for n,v in enumerate(["x","y","?","NA","Unknown","None"]*5))
    reg = files(tmp_path,{"entries.csv":raw})
    requests = []
    def choose(req):
        requests.append(req)
        return _pick(req)
    r = build(reg,mode="wg_27b_auto",llm_client=choose)
    key = f"r0:guard:{col}"
    assert r.solver.assignment[key]=="TRUE" and "GUARDED_SUBTYPE" not in r.pool.domains[key]
    assert not views(r,"GUARDED_SUBTYPE") and not views(r,"GUARDED_CONSTANT")
    assert not any(opt[1]=="SUBTYPE" for req in requests for opt in req["options"])


@pytest.mark.parametrize("reverse,expected",[(False,{"x","y"}),(True,set())])
def test_branch_separation_must_repeat_in_each_shard(tmp_path,reverse,expected):
    inputs = {}
    for shard in range(2):
        rows = ["uid,kind,detail"]
        for n in range(20):
            active = (n<10) != (reverse and shard==1)
            rows.append(f"{shard*100+n},{'x' if n<10 else 'y'},{'filled' if active else '?'}")
        rows += [f"{shard*100+n},{v}," for n,v in enumerate(("NA"," None ","UNKNOWN","?"),20)]
        inputs[f"batch_{shard}.csv"] = "\n".join(rows)+"\n"
    r = build(files(tmp_path,inputs))
    rel, = r.pool.relations
    assert len(rel.members)==2
    index = ProgramIndex(r.graph)
    assert {index.guard(v)[1] for v in views(r,"GUARDED_SUBTYPE")}==expected
    guard = r.pool.choices["r0:guard:kind"]
    assert any(e.test=="BRANCH_PRESENCE" for e in guard.evidence)==bool(expected)
    assert ("GUARDED_SUBTYPE" in guard.values)==bool(expected)


def test_declared_discriminator_with_no_instances_filters_sentinels(tmp_path):
    r = model(tmp_path,sql="CREATE TABLE records (id int primary key, role ENUM('a','b','?','Unknown'));",
              records="id,role")
    index = ProgramIndex(r.graph)
    assert {index.guard(v)[1] for v in views(r,"GUARDED_SUBTYPE")}=={"a","b"}


def test_shard_membership_alone_is_not_subtype_evidence(tmp_path):
    r = model(tmp_path,batch_1="uid,kind,detail\n1,a,Y\n2,a,Y",batch_2="uid,kind,detail\n3,b,\n4,b,")
    assert not views(r,"GUARDED_SUBTYPE")


def test_rare_pure_status_groups_do_not_explain_a_mixed_majority(tmp_path):
    rows = ["status,detail","x,yes","x,yes","y,","y,"]+["z,yes","z,"]*30
    r = model(tmp_path,record="\n".join(rows))
    assert r.pool.domains["r0:guard:status"]==("TRUE",)


@pytest.mark.parametrize("src,dst,table",[
    ("team_1","team_id","team"),("team_batting","team_id","team"),
    ("home_team_id","id","teams"),("awayTeamId","team_id","teams"),
    ("geneid1","geneid","genes"),("user_26","id","users")])
def test_role_stems(src,dst,table):
    assert _match(src,dst,table,False)>0


def test_more_than_eight_roles_and_differently_named_references(tmp_path):
    cols = [f"agent_{i}" for i in range(12)]+["home_agent_id","agent_backup","sponsor","delegate"]
    ids = [100+17*i for i in range(20)]
    r = model(tmp_path,agents="agent_id,title\n"+"\n".join(f"{v},tag{i}" for i,v in enumerate(ids)),
              events=",".join(cols)+"\n"+"\n".join(
                  ",".join(str(ids[(i+j)%20]) for j in range(len(cols))) for i in range(60)))
    selected = _chosen(r)
    assert {j.source_cols[0] for j in selected if j.pairs[0][1]=="agent_id"}==set(cols)
    assert all(j.kind=="STRICT_FK" and j.target_unique and not j.fanout for j in selected)


def test_different_code_names_bind_by_verified_domain_not_by_substring(tmp_path):
    keys = [f"X-{n:03}" for n in range(23)]
    r = model(tmp_path,catalog="SeriesCode,title\n"+"\n".join(f"{k},v{i}" for i,k in enumerate(keys)),
              facts="IndicatorCode,quantity\n"+"\n".join(f"{k},{i+1}" for i,k in enumerate(keys*3)))
    j, = [j for j in _chosen(r) if j.source_cols==("IndicatorCode",)]
    assert not j.alignment and j.pairs==(("IndicatorCode","SeriesCode"),)
    assert j.matched_distinct==23 and j.stats.ind_row==j.stats.ind_key==1


def test_value_channel_allows_a_distinct_role_for_every_row(tmp_path):
    r = model(tmp_path,devices="device_id,caption\n"+"\n".join(f"{n},d{n}" for n in range(15)),
              events="sponsor,title\n"+"\n".join(f"{n},s{n}" for n in range(15)))
    j, = [j for j in _chosen(r) if j.source_cols==("sponsor",)]
    assert j.pairs==(("sponsor","device_id"),) and j.stats.ind_row==1


def test_value_channel_allows_high_row_inclusion_with_one_rare_distinct_orphan(tmp_path):
    keys = [f"item-{n*7}" for n in range(12)]
    r = model(tmp_path,devices="device_id\n"+"\n".join(keys),
              events="sponsor\n"+"\n".join(keys[:5]*60+["other"]))
    j, = [j for j in _chosen(r) if j.source_cols==("sponsor",)]
    assert j.kind=="PARTIAL_REF" and j.matched_distinct==5 and j.stats.ind_key==Fraction(5,6)


def test_multiple_perfect_ordinal_supersets_do_not_break_a_tie_by_size(tmp_path):
    r = model(tmp_path,alpha="alpha_id\n"+"\n".join(map(str,range(12))),
              beta="beta_id\n"+"\n".join(map(str,range(13))),
              events="position\n"+"\n".join(map(str,list(range(11))*5)))
    assert not any(j.source_cols==("position",) for j in _chosen(r))


@pytest.mark.parametrize("n",[2,3,4,5])
def test_small_numeric_flags_do_not_create_value_only_joins(tmp_path,n):
    r = model(tmp_path,values="flag_id,label\n"+"\n".join(f"{i},v{i}" for i in range(n)),
              readings="batch,level\n"+"\n".join(f"{i},{i%n}" for i in range(60)))
    assert not r.pool.joins


def test_compact_ordinal_ranges_are_not_foreign_keys_to_unrelated_sequences(tmp_path):
    r = model(tmp_path,archive="event_id,title\n"+"\n".join(
        f"{i},tag{i}" for i in [*range(1,501),100000]),
        readings="position,amount\n"+"\n".join(f"{i%21+1},{i%11+40}" for i in range(90)))
    assert not _chosen(r)


def test_dirty_join_has_exact_evidence_and_is_published_to_ob(tmp_path):
    lake = tmp_path/"lake"
    lake.mkdir()
    parquet.write_table(pa.table({"owner_id":range(1,11),"label":list("abcdefghij")}),lake/"owners.parquet")
    parquet.write_table(pa.table({"owner_id":[1+i%10 for i in range(999)]+[999,None,None],
                                  "amount":range(1002)}),lake/"payments.parquet")
    r = build(SourceRegistry(lake).scan())
    j, = [j for j in _chosen(r) if j.source_cols==("owner_id",)]
    assert j.kind=="PARTIAL_REF" and not j.fanout
    assert j.stats.ind_row==Fraction(999,1000) and j.stats.ind_key==Fraction(10,11)
    assert j.stats.zero==3 and j.stats.nulls==2
    ix = ProgramIndex(r.graph)
    v, = [v for v in views(r,"relationship") if ix.pairs(v)[0][0].name=="owner_id"]
    e, = [ix.objects[k] for k in v.evidence if ix.objects[k].test=="IND"]
    assert e.state==EvidenceState.VERIFIED_INSTANCE and e.support==(999,1000)
    claim = json.loads(e.claim)
    assert claim["kind"]=="PARTIAL_REF" and claim["orphans"]==1 and claim["coverage"]==.999
    assert (claim["matched_rows"],claim["non_null_rows"],claim["ind_row"])==(999,1000,.999)
    assert claim["matched_distinct"]==10 and claim["source_distinct"]==11
    c,_ = _ob(r,tmp_path/"store")
    edge, = [s for s in c.last_readback["semantic_model"]["relationships"] if s["from"]=="payments"]
    assert edge["to"]=="owners" and edge["from_columns"]==edge["to_columns"]==["owner_id"]
    assert _eob(edge)["reference_kind"]=="PARTIAL_REF" and _eob(edge)["orphans"]==1
    assert _eob(edge)["source_nulls"]==2 and _eob(edge)["scope"]=="non_null"
    assert c.validation["matches"][edge["name"]]==999


def test_split_partial_reference_keeps_its_family_scope(tmp_path):
    lake = tmp_path/"lake"
    lake.mkdir()
    parquet.write_table(pa.table({"owner_id":range(10),"label":list("abcdefghij")}),lake/"owners.parquet")
    for n in range(2):
        refs = list(range(10))*5
        if n:
            refs[-1] = 999
        parquet.write_table(pa.table({"owner_id":refs,"amount":range(50)}),lake/f"payments_{n}.parquet")
    result = build(SourceRegistry(lake).scan())
    compiler,_ = _ob(result,tmp_path/"store")
    edges = [r for r in compiler.last_readback["semantic_model"]["relationships"] if r["to"]=="owners"]
    assert len(edges)==2
    assert sum(compiler.validation["matches"][r["name"]] for r in edges)==99
    for edge in edges:
        ext = _eob(edge)
        assert ext["reference_kind"]=="PARTIAL_REF" and ext["family_coverage"]==.99
        assert ext["family_orphans"]==1 and "orphans" not in ext


@pytest.mark.parametrize("good,missing,accepted",[
    (list(range(8))*2+[1,2],[90,91],True),     # row = .90, distinct = .80
    (list(range(10)),[90,90],False),            # too many orphan occurrences
    (list(range(8))*30,[90,91,92],False),      # too many distinct orphan keys
    (list(range(4))*60,[90],False),            # too few distinct matched keys
    (list(range(5))*40,[90],True)])
def test_partial_reference_thresholds_are_conjunctive(tmp_path,good,missing,accepted):
    r = model(tmp_path,regions="region_id,caption\n"+"\n".join(f"{i},n{i}" for i in range(12)),
              events="region_id,tag\n"+"\n".join(f"{v},e{n}" for n,v in enumerate(good+missing)))
    proposed, = [j for j in r.pool.joins if j.pairs==(("region_id","region_id"),)]
    assert (proposed in _chosen(r))==accepted
    assert (proposed.kind=="PARTIAL_REF")==accepted
    if not accepted:
        assert proposed.evidence[-1].state==EvidenceState.CONTRADICTED


def test_nonunique_target_even_outside_matched_slice_cannot_certify_reference(tmp_path):
    r = model(tmp_path,directory="owner_id,zone\n"+"\n".join(
        [*(f"{k},x" for k in range(10)),"11,y","11,z"]),
        logs="owner_id,message\n"+"\n".join(f"{k%10},a" for k in range(100)))
    assert not any(j.pairs==(("owner_id","owner_id"),) for j in _chosen(r))


def test_short_link_is_refined_even_after_global_key_budget_is_spent(tmp_path):
    # Each unrelated column is unique, exhausting the ordinary UCC budget.
    extra = [f"a{i:02}_id" for i in range(25)]
    target = [",".join(["part_id","zone",*extra])]
    for n in range(12):
        target.append(",".join([str(n//2),"ab"[n%2],*(f"v{i}-{n}" for i in range(25))]))
    r = model(tmp_path,parts="\n".join(target),
              tasks="part_id,zone,seq\n"+"\n".join(f"{n//2%6},{'ab'[n%2]},{n}" for n in range(48)))
    join, = [j for j in _chosen(r) if j.source_cols==("part_id","zone")]
    assert join.stats.pairs==48 and not join.fanout
    assert any(j.source_cols==("part_id",) and j.fanout for j in r.pool.joins)
    assert not any(j.fanout for j in _chosen(r))


def test_competition_prefers_a_distinct_aligned_key_over_a_tiny_match(tmp_path):
    r = model(tmp_path,agents="agent_id,caption\n"+"\n".join(f"{i},t{i}" for i in range(20)),
              codes="agent_id,note\n"+"\n".join(f"{i},q{i}" for i in range(6)),
              events="agent_id,payload\n"+"\n".join(f"{n%6},y" for n in range(40)))
    by_id = {rel.id:rel.name for rel in r.pool.relations}
    source = next(k for k,v in by_id.items() if v=="events")
    groups = [r.pool.choices[key] for key in r.pool.links if r.pool.choices[key].owner==source]
    assert len(groups)==1 and "OFF" in groups[0].values
    assert {by_id[j.right] for j in groups[0].values.values() if j}=={"agents","codes"}
    assert [by_id[j.right] for j in _chosen(r) if j.left==source]==["agents"]


def test_unrelated_tiny_collisions_prefer_off(tmp_path):
    r = model(tmp_path,a="position,note\n1,a\n2,b\n3,c",b="position,description\n1,d\n2,e\n3,f",
              data="position,record\n1,x\n2,y\n3,z\n1,w")
    src = next(rel for rel in r.pool.relations if rel.name=="data")
    assert any(j.left==src.id for j in r.pool.joins)
    assert not any(j.left==src.id for j in _chosen(r))


def test_same_source_declared_targets_and_independent_roles_are_preserved(tmp_path):
    sql = """CREATE TABLE a(id INT PRIMARY KEY);
             CREATE TABLE b(id INT PRIMARY KEY);
             CREATE TABLE c(c_id INT PRIMARY KEY);
             CREATE TABLE refs(c_id INT, backup INT REFERENCES a(id),
                 FOREIGN KEY(c_id) REFERENCES a(id), FOREIGN KEY(c_id) REFERENCES b(id));"""
    r = model(tmp_path,sql=sql,a="id\n1\n2",b="id\n1\n2",c="c_id\n1\n2",
              refs="c_id,backup\n1,2\n1,1\n2,1")
    chosen = _chosen(r)
    assert len(chosen)==3 and all(j.declared for j in chosen)
    props = compile_burr(r,None).project(r.graph).documents["object_properties"]
    assert len(props)==3 and all(o["mapping_id"].startswith("fk_") for o in props)
    assert {eq for o in props for eq in o["join"]}=={
        "refs.c_id = a.id","refs.c_id = b.id","refs.backup = a.id"}


def test_unaccompanied_attribute_cannot_be_a_standalone_entity():
    bare = Bundle("ENTITY_PROJECTION",("title",),(),1,())
    assert not bare.supported(set())
    assert bare.supported({frozenset(("title",))})
    assert Bundle("ENTITY_PROJECTION",("site_id",),("title",),1,()).supported(set())


def test_almost_unique_label_with_conflicting_dependents_is_not_an_entity(tmp_path):
    # A global FD error rate below 5% conceals conflicts among the repeated
    # names. Both the mail and the subtype change on six duplicate names.
    rows = ["pid,name,mail,area,type"]
    for i in range(200):
        n = i%180
        branch = (n%2==0) != (180<=i<186)
        rows.append(f"{i},label{n},mail{n if branch else ''},{'' if branch else 'topic'},"
                    f"{'creator' if branch else 'reviewer'}")
    sql = "CREATE TABLE person(pid INT PRIMARY KEY,name TEXT,mail TEXT,area TEXT,type TEXT);"
    reg = files(tmp_path/"lake",{"person.csv":"\n".join(rows)+"\n","schema.sql":sql},Completeness.SAMPLE)
    def promote(req):
        # Prefer any proposed standalone name bundle, including negative-MDL options.
        for option in req["options"]:
            if (option[1]=="BUNDLE" and "'name'," in option[3]) or option[1]=="SUBTYPE":
                return dict(_pick(req),pick=option[0])
        return _pick(req)
    r = build(reg,mode="wg_27b_auto",llm_client=promote)
    rel, = r.pool.relations
    assert not any(b.key==("name",) for b in rel.bundles)
    assert not views(r,"ENTITY_PROJECTION") and len(views(r,"GUARDED_SUBTYPE"))==2
    c = compile_burr(r,burr_reader)
    r.release(tmp_path/"store",c)
    doc = c.last_readback
    assert c.validation["passed"] and len(doc["classes"])==3 and not doc["object_properties"]
    assert all(c["id"]=="/@@person.pid@@" for c in doc["classes"])
    assert _attrs(doc)=={"person.name","person.mail","person.area"}


@pytest.mark.parametrize("declaration",[
    "id INTEGER PRIMARY KEY","entry_id BIGINT PRIMARY KEY","record SERIAL PRIMARY KEY",
    "record BIGSERIAL PRIMARY KEY","record INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY",
    "record INT AUTO_INCREMENT PRIMARY KEY","record INTEGER PRIMARY KEY AUTOINCREMENT"])
def test_generated_and_technical_primary_keys_stay_in_uris(tmp_path,declaration):
    col = declaration.split()[0]
    r = model(tmp_path,sql=f"CREATE TABLE entries({declaration},title text);",
              entries=f"{col},title\n1,a\n2,b")
    projection = compile_burr(r,None).project(r.graph)
    assert _attrs(projection.documents)=={"entries.title"}
    assert projection.documents["classes"][0]["id"]==f"/@@entries.{col}@@"
    assert "primary key" in projection.reasons[f"entries.{col}"]
    assert {f.raw for f in r.graph.objects if isinstance(f,FieldRef)}=={col,"title"}
    assert _attrs(direct_mapping(r.schema)[0])=={f"entries.{col}","entries.title"}


@pytest.mark.parametrize("explicit",[True,False])
def test_pure_fk_and_surrogate_are_structural_in_burr(tmp_path,explicit):
    sql = ("CREATE TABLE creator(id integer PRIMARY KEY);"
           "CREATE TABLE work(id int PRIMARY KEY,creator int"+(" REFERENCES creator(id)" if explicit else "")+");")
    r = model(tmp_path/"lake",sql=sql,creator="id\n1\n2",work="id,creator\n5,1\n6,2\n7,1")
    c = compile_burr(r,burr_reader)
    r.release(tmp_path/"release",c)
    assert c.validation["passed"] and not c.last_readback["data_properties"]
    rel, = c.last_readback["object_properties"]
    assert rel["join"]==["work.creator = creator.id"]
    assert len([f for f in r.graph.objects if isinstance(f,FieldRef)])==3


def test_natural_key_literals_survive_composite_join_and_technical_fk_does_not(tmp_path):
    sql = """CREATE TABLE places(country TEXT,city TEXT,PRIMARY KEY(country,city));
             CREATE TABLE sources(id INT PRIMARY KEY);
             CREATE TABLE observations(country TEXT,city TEXT,season INT,source_fk INT REFERENCES sources(id),
               score INT,PRIMARY KEY(country,city,season),
               FOREIGN KEY(country,city) REFERENCES places(country,city));"""
    r = model(tmp_path,sql=sql,places="country,city\nu,a\nv,b",sources="id\n1\n2",
              observations="country,city,season,source_fk,score\nu,a,1,1,25\nv,b,2,2,27")
    doc = compile_burr(r,None).project(r.graph).documents
    assert _attrs(doc)=={"places.country","places.city","observations.country","observations.city",
                         "observations.season","observations.score"}
    assert len(doc["object_properties"])==2


def test_reversed_association_path_does_not_consume_endpoint_literals(tmp_path):
    sql = """CREATE TABLE notes(code TEXT PRIMARY KEY);
             CREATE TABLE tags(label TEXT PRIMARY KEY);
             CREATE TABLE marked(code TEXT REFERENCES notes(code),label TEXT REFERENCES tags(label),
                                 PRIMARY KEY(code,label));"""
    r = model(tmp_path,sql=sql,notes="code\nx\ny",tags="label\na\nb",marked="code,label\nx,a\ny,b\nx,b")
    doc = compile_burr(r,None).project(r.graph).documents
    assert _attrs(doc)=={"notes.code","tags.label"}
    assert len(doc["object_properties"])==1 and len(doc["object_properties"][0]["join"])==2


def _bridge_registry(root,evidence):
    payload = evidence=="payload"
    schema = ("CREATE TABLE notes(code TEXT PRIMARY KEY); CREATE TABLE tags(label TEXT PRIMARY KEY);"
              "CREATE TABLE marked(code TEXT REFERENCES notes(code),label TEXT REFERENCES tags(label),"
              + ("cost INT," if payload else "") + "PRIMARY KEY(code,label));")
    inputs = {"notes.csv":"code\nx\ny\n","tags.csv":"label\na\nb\n",
              "marked.csv":"code,label,cost\nx,a,1\ny,b,2\nx,b,3\n" if payload else "code,label\nx,a\ny,b\nx,b\n"}
    if evidence=="incoming":
        schema += ("CREATE TABLE entries(seq INT PRIMARY KEY,code TEXT,label TEXT,"
                   "FOREIGN KEY(code,label) REFERENCES marked(code,label));")
        inputs["entries.csv"] = "seq,code,label\n1,x,a\n2,y,b\n3,x,b\n"
    return files(root,inputs | {"schema.sql":schema})


@pytest.mark.parametrize("evidence",["endpoints","payload","incoming"])
def test_bridge_vote_requires_evidence_of_a_separate_occurrence(tmp_path,evidence):
    registry = _bridge_registry(tmp_path/"lake",evidence)
    payload = evidence=="payload"
    offered = []
    def reify(req):
        options = {row[1]:row[0] for row in req["options"]}
        if "REIFY" in options:
            offered.append(set(options))
            return dict(pick=options["REIFY"],cite=["e0"],alt=[])
        return dict(abstain="NO_ANCHOR")
    result = build(registry,mode="wg_27b_auto",llm_client=reify)
    collapse = evidence=="endpoints"
    choices, = offered
    assert ("COLLAPSE" in choices)==collapse
    for epoch in result.epochs:
        index = ProgramIndex(epoch.graph)
        association, = [v for v in index.views if v.kind=="association"]
        assert index.selected(association,"association")==("COLLAPSE" if collapse else "REIFY")
        assert "fallback" not in epoch.telemetry
    burr = compile_burr(result,burr_reader)
    result.release(tmp_path/"out",burr)
    assert burr.validation["passed"]
    doc = burr.last_readback
    assert ("marked_map" in {c["name"] for c in doc["classes"]})==(not collapse)
    if collapse:
        path, = doc["object_properties"]
        assert len(path["join"])==2
    elif payload:
        assert "marked.cost" in _attrs(doc)
    else:
        assert any(p["refersToClassMap"]=="marked_map" for p in doc["object_properties"])


def test_bridge_review_requires_a_new_cited_distinguishing_witness(tmp_path):
    from dataclasses import replace
    from witnessgraph.induction.documents import Documents
    from witnessgraph.induction.enrichment import Enrichment
    from witnessgraph.induction.tasks import structural

    r = build(_bridge_registry(tmp_path,"endpoints"))
    objects = ProgramIndex(r.graph).objects
    docs = Documents(r,objects)
    task, = (t for t in structural(r.pool,r.solver,objects) if t.target.endswith(":association"))
    patch, = (option.patch for option in task.registry.options.values() if option.patch.value=="REIFY")
    choice = r.pool.choices[task.target]
    rel = next(t for t in r.pool.relations if t.id==choice.owner)
    # Simulate the review planner returning a separate declaration about the bridge itself.
    witness = rel.context.evidence("ASSOCIATION_IDENTITY",rel.name,declared=True)
    existing = choice.evidence[0]
    for finding,cited,expected in [(None,witness,"COLLAPSE"),(existing,existing,"COLLAPSE"),
                                   (witness,existing,"COLLAPSE"),(witness,witness,"REIFY")]:
        layer = Enrichment(r.pool,docs,{},{},{},{})
        review = replace(task,distinction=("REIFY",finding)) if finding else task
        layer.propose(review,patch,(cited,))
        assert layer.solve("strict").assignment[task.target]==expected


@pytest.mark.parametrize("key",["code","email","isbn","name"])
def test_natural_singleton_identity_remains_a_literal(tmp_path,key):
    r = model(tmp_path,sql=f"CREATE TABLE entries({key} text PRIMARY KEY,amount int);",
              entries=f"{key},amount\nx,4\ny,3")
    assert _attrs(compile_burr(r,None).project(r.graph).documents)=={"entries."+key,"entries.amount"}


def test_boolean_fields_are_attributes_by_default(tmp_path):
    sql = "CREATE TABLE items(id INT PRIMARY KEY,title TEXT,has_tag BOOLEAN,flag BOOLEAN);"
    r = model(tmp_path,sql=sql,items="id,title,has_tag,flag\n1,a,true,true\n2,b,false,true\n3,c,true,false")
    doc = compile_burr(r,None).project(r.graph).documents
    assert len(doc["classes"])==1 and not doc["object_properties"]
    assert _attrs(doc)=={"items.title","items.has_tag","items.flag"}
    assert all("GUARDED_SUBTYPE" not in c.values for c in r.pool.choices.values() if c.kind=="guard")


def test_only_conflicting_alternate_key_publication_needs_arbitration(tmp_path):
    sql = """CREATE TABLE codes(symbol TEXT PRIMARY KEY);
             CREATE TABLE events(id INT PRIMARY KEY,alias TEXT UNIQUE REFERENCES codes(symbol),
                                 original_fk TEXT REFERENCES codes(symbol),note TEXT);"""
    reg = files(tmp_path,{"schema.sql":sql,"codes.csv":"symbol\na\nb\n",
                          "events.csv":"id,alias,original_fk,note\n1,a,a,one\n2,b,a,two\n"})
    base = build(reg)
    assert _attrs(compile_burr(base,None).project(base.graph).documents)=={
        "codes.symbol","events.alias","events.note"}
    asked = []
    def reference(req):
        if req["task"]=="ConditionalRoleJudgment":
            asked.append([x[3] for x in req["symbols"][1:]])
            return dict(_pick(req),pick="o1")
        return _pick(req)
    induced = build(reg,mode="wg_27b_auto",llm_client=reference)
    assert asked==[["alias"]]
    assert _attrs(compile_burr(induced,None).project(induced.graph).documents)=={"codes.symbol","events.note"}


def test_compact_ordinal_range_collisions_stay_rejected_under_auto_induction(tmp_path):
    reg = files(tmp_path,{"archive.csv":"event_id,title\n"+"\n".join(f"{i},tag{i}" for i in [*range(1,501),100000])+"\n",
                          "readings.csv":"position,amount\n"+"\n".join(f"{i%21+1},{i%11+40}" for i in range(90))+"\n"})
    induced = build(reg,mode="wg_27b_auto",llm_client=_pick)
    assert not views(induced,"relationship")


def test_xlsx_blank_cells_in_numeric_join_column_load_as_null(tmp_path):
    lake = tmp_path/"lake"
    lake.mkdir()
    wb1 = openpyxl.Workbook()
    ws1 = wb1.active
    ws1.append(["proj_code","label"])
    for i in range(1,21):
        ws1.append([i,f"p{i}"])
    wb1.save(lake/"projects.xlsx")
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.append(["row_id","proj_code","score"])
    for i in range(1,41):
        ws2.append([i,None if i%5==0 else (i%20)+1,i*1.5])
    wb2.save(lake/"measurements.xlsx")
    result = build(SourceRegistry(lake).scan())
    compiler,_ = _ob(result,tmp_path/"store")
    assert compiler.validation["matches"]
    assert all(v==32 for v in compiler.validation["matches"].values())


def test_xlsx_mixed_boolean_and_string_enum_passes_unitdb_requires(tmp_path,monkeypatch):
    lake = tmp_path/"lake"
    lake.mkdir()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["drug_id","interaction"])
    for i in range(1,25):
        ws.append([i,False if i%3==0 else ("agonist" if i%2 else "inhibitor")])
    wb.save(lake/"drugs.xlsx")
    result = build(SourceRegistry(lake).scan(),mode="wg_27b_auto",llm_client=_pick)
    compiler,folder = _ob(result,tmp_path/"store")
    assert compiler.validation["requires"]>=1
    layers,prediction,parsed = _layers(monkeypatch,folder,lake)
    checked = layers.validate_model_constraints(prediction,parsed,lake,None)
    assert checked["invalid_syntax"]==checked["violated"]==0


def _label_paths(root, *, include_code=True, disagree=False, role="account", level=Completeness.COMPLETE):
    people = "account_id,display_name\n"+"\n".join(f"K{i},person{i}" for i in range(12))
    header = ("account_id," if include_code else "") + role + "_name,event_id"
    rows = []
    for i in range(48):
        ident = i%12
        name = "unknown" if i==47 else "person"+str((ident+int(disagree and i==35))%12)
        rows.append((f"K{ident}," if include_code else "")+f"{name},E{i}")
    return model(root,accounts=people,events=header+"\n"+"\n".join(rows),level=level)


def test_complete_reference_dominates_equivalent_partial_label_path(tmp_path):
    result = _label_paths(tmp_path/"src")
    raw = [j for j in result.pool.joins if j.source_cols==("account_name",)]
    assert len(raw)==1 and raw[0].kind=="PARTIAL_REF" and raw[0].stats.pairs==47
    assert [j.source_cols for j in _chosen(result)]==[("account_id",)]
    proof, = [e for e in result.graph.objects if getattr(e,"test",None)=="EQUIVALENT_LABEL_PATH"]
    assert proof.support==(47,47)
    compiler,_ = _ob(result,tmp_path/"out")
    edge, = compiler.last_readback["semantic_model"]["relationships"]
    assert edge["from_columns"]==["account_id"] and compiler.validation["matches"][edge["name"]]==48


def test_partial_only_reference_is_preserved(tmp_path):
    result = _label_paths(tmp_path,include_code=False)
    edge, = _chosen(result)
    assert edge.kind=="PARTIAL_REF" and edge.source_cols==("account_name",)


def test_guarded_id_cannot_dominate_a_whole_table_label_path(tmp_path):
    people = "account_id,display_name\n"+"\n".join(f"K{i},person{i}" for i in range(12))
    events = "account_id,account_name,event_id,kind\n"+"\n".join(
        f"K{i%12},person{i%12},E{i},linked" if i<46 else f",unmatched,E{i},local" for i in range(48))
    result = model(tmp_path/"lake",accounts=people,events=events)
    assert not any(getattr(e,"test",None)=="EQUIVALENT_LABEL_PATH" for e in result.graph.objects)
    compiler,_ = _ob(result,tmp_path/"out")
    edges = {r["from_columns"][0]:_eob(r) for r in compiler.last_readback["semantic_model"]["relationships"]}
    assert '"events"."kind" = \'linked\'' in edges["account_id"]["condition"]
    assert edges["account_name"]["reference_kind"]=="PARTIAL_REF"
    assert edges["account_name"]["orphans"]==2 and "condition" not in edges["account_name"]
    assert list(compiler.validation["matches"].values())==[46,46]


@pytest.mark.parametrize("role,disagree",[("account",True),("alternate",False),("alternate",True)])
def test_distinct_roles_or_one_different_target_survive(tmp_path,role,disagree):
    result = _label_paths(tmp_path,role=role,disagree=disagree)
    assert {j.source_cols for j in _chosen(result)}=={("account_id",),(role+"_name",)}


def test_measure_overlap_with_dense_surrogate_is_insufficient(tmp_path):
    records = "record_id,observed\n"+"\n".join(f"R{i},{i%31}" for i in range(160))
    targets = "id,caption\n"+"\n".join(f"{i},entry{i}" for i in range(1,31))
    result = model(tmp_path,recordings=records,devices=targets)
    assert not any(j.source_cols==("observed",) for j in result.pool.joins)
    assert any(r.pruned.get("dense_surrogate_overlap") for r in result.pool.relations)


def test_unaligned_but_grounded_identifier_domain_still_binds(tmp_path):
    data = "contract_ref,entry_id\n"+"\n".join(f"{i%24},K{i}" for i in range(72))
    targets = "id,caption\n"+"\n".join(f"{i},entry{i}" for i in range(24))
    result = model(tmp_path,activity=data,agreements=targets)
    j, = [j for j in _chosen(result) if j.source_cols==("contract_ref",)]
    assert j.kind=="STRICT_FK" and not j.alignment


def test_partition_member_description_does_not_leak_first_member_name(tmp_path):
    lake = tmp_path/"lake"
    lake.mkdir()
    for n in range(2):
        parquet.write_table(pa.table({"entry_id":[n*2,n*2+1],"amount":[4,5]}),lake/f"slice_{n}.parquet")
    result = build(SourceRegistry(lake).scan(),mode="wg_27b_auto",llm_client=_pick)
    assert len(result.pool.relations)==1
    compiler,_ = _ob(result,tmp_path/"out")
    ds = compiler.last_readback["semantic_model"]["datasets"]
    assert len(ds)==2
    for d in ds:
        assert d["description"]==d["name"].replace("_"," ")


def test_partial_sample_cannot_prove_equivalence_of_paths(tmp_path):
    result = _label_paths(tmp_path,level=Completeness.SAMPLE)
    assert not any(getattr(e,"test",None)=="EQUIVALENT_LABEL_PATH" for e in result.graph.objects)
    assert {j.source_cols for j in _chosen(result)} == {("account_id",),("account_name",)}


def test_repeated_integer_lookups_with_verified_descriptors_survive(tmp_path):
    data = "sponsor,entry_id,caption\n"+"\n".join(f"{i%24},K{i},unit-{i%24}" for i in range(72))
    targets = "id,caption\n"+"\n".join(f"{i},unit-{i}" for i in range(24))
    result = model(tmp_path,activity=data,agreements=targets)
    j, = [j for j in _chosen(result) if j.source_cols==("sponsor",)]
    assert j.kind=="STRICT_FK" and not j.alignment


def test_declared_reference_is_not_removed_by_dense_overlap(tmp_path):
    data = "foreign_value,entry_id\n"+"\n".join(f"{i%24},K{i}" for i in range(72))
    targets = "id,caption\n"+"\n".join(f"{i},unit-{i}" for i in range(24))
    sql = ("CREATE TABLE agreements(id INTEGER PRIMARY KEY,caption TEXT);"
           "CREATE TABLE activity(foreign_value INTEGER REFERENCES agreements(id),entry_id TEXT PRIMARY KEY);")
    result = model(tmp_path,activity=data,agreements=targets,sql=sql)
    j, = [j for j in _chosen(result) if j.source_cols==("foreign_value",)]
    assert j.declared and j.kind=="STRICT_FK"
