"""Source-bound domain recovery on invented complete and incomplete inventories."""
from copy import deepcopy
from dataclasses import replace
import json

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from witnessgraph.build import build, compile_ob
from witnessgraph.candidates.attributes import FieldFacts
from witnessgraph.candidates.domains import Predicate as P, boolean_encoding, codebook_law, quantity
from witnessgraph.canonical import canonical_json, digest
from witnessgraph.compiler.semantic import ProgramIndex
from witnessgraph.ir import Completeness as C, EvidenceState
from witnessgraph.registry import SourceRegistry
from witnessgraph.runtime.gates import Gates
from witnessgraph.v16_flags import enabled
from witnessgraph.verify.domains import lower, member_support, proposals, separates, validated_rules
from witnessgraph.verify.indexes import ColumnarIndex
from wg_experiments.validation.cases.helpers import files
from wg_experiments.validation.official import OfficialOB


@pytest.fixture(autouse=True)
def domain_mode(monkeypatch):
    # Exercise the full combination in an all run and MB alone in a none
    # run. The compatibility tests explicitly select their own ablations.
    if not enabled("mb"):
        monkeypatch.setenv("WG_V16_MODULES","mb")


def confirm(req):
    if req["task"]=="DocClauseToAST":
        return {"abstain":"UNSUPPORTED"}
    return {"pick":"o0","cite":["e0"],"alt":[]}


def inventory(tmp_path,items,*,sample=()):
    root = tmp_path/"source"
    for name,data in items.items():
        path = root/name
        path.parent.mkdir(exist_ok=True,parents=True)
        if isinstance(data,pa.Table):
            pq.write_table(data,path,row_group_size=7)
        else:
            path.write_text(data)
    reg = SourceRegistry(root,items).scan()
    if "schema.sql" in items:
        reg.register("schema.sql",completeness=C.SCHEMA_ONLY)
    for name in sample:
        reg.register(name,completeness=C.SAMPLE)
    return reg


def release(tmp_path,items,*,sample=(),induce=False):
    reg = inventory(tmp_path,items,sample=sample)
    r = build(reg,mode="wg_27b_auto",llm_client=confirm) if induce else build(reg)
    ob = compile_ob(r,OfficialOB(reg))
    r.release(tmp_path/"run",ob)
    assert ob.validation["passed"] and ob.validation["wg_duckdb_validation"]=="PASSED"
    assert not any("fallback" in e for e in r.epoch_telemetry)
    return r,ob


def domains(result):
    index = ProgramIndex(result.graph,recovered=result.recovered)
    return {index.objects[k].name:rules for k,(rules,_) in index.domains.items()}


def batch(start):
    return "seq,order_date,order_month,is_open,qty,phase,phase_label,category\n"+"".join(
        f"{i},2024-0{i%2+1}-15,{i%2+1},{i%2},{i%4+2},{i%2+3},{('Warm','Cold')[i%2]},{('Low','Medium','0')[i%3]}\n"
        for i in range(start,start+24))


def test_none_exact_folded_graph_and_projection(tmp_path,monkeypatch):
    # Recorded from 7922ba8 before the recovery changes.
    monkeypatch.setenv("WG_V16_MODULES","none")
    reg = files(tmp_path,{"chunk1.csv":batch(0),"chunk2.csv":batch(24)})
    r = build(reg)
    c = compile_ob(r,OfficialOB(reg))
    assert digest(r.graph)=="bed9a52d7c5396c631fe68766371c739a732881b68c6fa1e8add759b4e5c7460"
    assert digest(c.project(r.graph))=="7f9032e1cdf755bacdadbb1b78a866905d71319a099a9e7f2dd77167c7e917ec"
    assert digest(c.ledger)=="e182ee972c950e840be359b59103e22ebce1a1050ab10210b67405ee125b2786"
    assert not domains(r)


@pytest.mark.parametrize("mode",["none","ma","mc,me","mb","all"])
def test_switch_isolates_recovered_contracts(tmp_path,monkeypatch,mode):
    monkeypatch.setenv("WG_V16_MODULES",mode)
    r,c = release(tmp_path,{"chunk1.csv":batch(0),"chunk2.csv":batch(24)})
    assert c.validation["requires"]==(4 if mode in ("mb","all") else 0)
    assert bool(domains(r))==(mode in ("mb","all"))


def test_folded_laws_and_enum_bind_every_physical_member(tmp_path):
    r,c = release(tmp_path,{"chunk1.csv":batch(0),"chunk2.csv":batch(24)})
    rel, = r.pool.relations
    assert len(rel.members)==2
    assert set(domains(r))=={"qty","order_month","phase"}
    assert rel.attributes["is_open"].items["enum"]==["0","1"]
    assert c.validation["requires"]==4
    owner = rel.fields["qty"].owner
    assert len(ProgramIndex(r.graph).files[owner])==2
    replays = [o for o in r.graph.objects if getattr(o,"test",None)=="DOMAIN_REPLAY"]
    assert len(replays)==3
    for ev in replays:
        assert ev.root==rel.context.root==owner and ev.support==(48,48)
        assert ev.state==EvidenceState.VERIFIED_INSTANCE and ev.completeness==C.COMPLETE
    for col in domains(r):
        assert rel.attributes[col].contract["members"]==[[m.source.id,24] for m in rel.members]
    with duckdb.connect() as con:
        assert separates(con,lower(domains(r)["qty"]),"0.125",["-1"])
        assert separates(con,lower(domains(r)["order_month"]),"12",["0","13","1.5"])


def test_folded_parquet_covers_separate_readers_and_nullable_support(tmp_path):
    def part(n):
        return pa.table({"seq":[3*n+i for i in range(3)],"can_read":[n,None,n],
                         "distance_km":[3,None,8],"event_date":[f"2025-0{n+1}-14"]*3,
                         "event_month":[n+1]*3,
                         "empty_flag":pa.array([0,1,0] if n else [None]*3,type=pa.int64())})
    r,c = release(tmp_path,{"chunk1.parquet":part(0),"chunk2.parquet":part(1)})
    rel, = r.pool.relations
    assert len(rel.members)==2
    assert set(domains(r))=={"distance_km","can_read","event_month"}
    assert domains(r)["can_read"]==(P("in","0,1"),)
    assert rel.attributes["can_read"].contract["support"]==4
    assert len(c.validation["rows"])==2 and c.validation["requires"]==6


def test_one_incomplete_member_blocks_the_entire_fold(tmp_path):
    r,c = release(tmp_path,{"chunk1.csv":batch(0),"chunk2.csv":batch(24)},
                  sample=("chunk2.csv",),induce=True)
    rel, = r.pool.relations
    assert len(rel.members)==2 and rel.context.completeness==C.SAMPLE
    assert "enum" not in rel.attributes["is_open"].items
    assert not domains(r) and not c.validation["requires"]


def test_last_member_can_refute_a_law_or_calendar_match(tmp_path):
    header = "seq,qty,created_at,month,was_seen\n"
    r,c = release(tmp_path,{
        "chunk1.csv":header+"1,4,2023-02-12,2,0\n2,5,2024-03-14,3,1\n",
        "chunk2.csv":header+"3,8,2024-05-25,5,0\n4,-1,2024-06-24,7,2\n"})
    rel, = r.pool.relations
    assert len(rel.members)==2
    assert rel.diagnostics["domain_conflicts"]["qty"]==dict(support=4,violations=1)
    assert "enum" not in rel.attributes["was_seen"].items
    assert not domains(r) and not c.validation["requires"]


def test_member_document_span_is_not_a_family_declaration(tmp_path):
    raw = "seq,reading,class_code\n1,7,1\n2,8,2\n"
    r,c = release(tmp_path,{"chunk1.csv":raw,"chunk2.csv":raw,
                            "guide.md":"# Chunk1\n\nreading: nonnegative.\n\nclass_code: 1 = Soft, 2 = Hard.\n"})
    rel, = r.pool.relations
    assert len(rel.members)==2
    assert all(not f.definitions and not f.contract for f in rel.attributes.values())
    assert not c.validation["requires"]


@pytest.mark.parametrize("change",["type","unit","header"])
def test_recheck_member_metadata_before_certification(tmp_path,change):
    r = build(files(tmp_path,{"chunk1.csv":batch(0),"chunk2.csv":batch(24)}))
    rel, = r.pool.relations
    field = rel.fields["qty"]
    t = rel.members[1]
    with ColumnarIndex(pa.concat_tables([m.scan() for m in rel.members])) as index:
        def support():
            return member_support(rel,field,rel.attributes["qty"],index)
        assert support()
        if change=="header":
            cols = list(t.headers)
            cols[field.ordinal] = cols[field.ordinal]._replace(raw="net_qty")
            t.headers = tuple(cols)
        else:
            values = list(t.types) if change=="type" else [None]*len(t.headers)
            values[field.ordinal] = "date" if change=="type" else "km"
            setattr(t,change+"s",tuple(values))
        assert support() is None


def test_folded_units_and_missing_encodings_cannot_conflict(tmp_path):
    header = "seq,duration,duration_unit,has_reply\n"
    def chunk(start,unit,marker):
        return header+"".join(f"{i},{i+3},{unit},{('0','1',marker)[i%3]}\n" for i in range(start,start+24))
    r,c = release(tmp_path,{"chunk1.csv":chunk(0,"ms","?"),"chunk2.csv":chunk(24,"km","N/A")})
    rel, = r.pool.relations
    assert len(rel.members)==2 and isinstance(rel.attributes["duration"].items["unit"],dict)
    assert "enum" not in rel.attributes["has_reply"].items
    assert not domains(r) and not c.validation["requires"]


def test_folded_contract_rejects_changed_members_and_stale_atom(tmp_path):
    r = build(files(tmp_path,{"chunk1.csv":batch(0),"chunk2.csv":batch(24)}))
    rel, = r.pool.relations
    field = rel.fields["qty"]
    index = ProgramIndex(r.graph).objects
    plan = rel.attributes["qty"].contract
    for key,value in (("members",plan["members"][::-1]),("members",plan["members"][:1]),
                      ("support",24),("positive","999"),("field",rel.fields["seq"].id)):
        with pytest.raises(ValueError):
            validated_rules(plan|{key:value},field,index,r.recovered)
    atom, = (o for o in index.values() if getattr(o,"kind",None)=="DOMAIN" and o.anchors==(field.id,))
    broken = replace(atom,value_json=canonical_json(plan|{"positive":"100"}))
    graph = replace(r.graph,objects=tuple(broken if o==atom else o for o in r.graph.objects))
    with pytest.raises(ValueError,match="unbound domain predicate"):
        ProgramIndex(graph)
    with pytest.raises(ValueError,match="unbound domain predicate"):
        Gates(graph,r.registry).native()


def text_columns(columns,rows=45):
    return "seq,"+",".join(columns)+"\n"+"".join(
        f"{i},"+",".join(str(v[i%len(v)]) for v in columns.values())+"\n" for i in range(rows))


_BOOLEAN_NAMES = ("is_valid","has_contact","was_present","were_sent","can_edit","did_arrive",
                  "does_fit","supports_export","contains_data","allows_access","requires_review",
                  "open_flag","recent_indicator","route_marker","available_bool","opt_in_boolean")


def test_predicate_headers_keep_lexical_boolean_states_and_missing_tokens(tmp_path):
    columns = {name:("0","1","?") if i%2 else ("0","1") for i,name in enumerate(_BOOLEAN_NAMES)}
    r,c = release(tmp_path,{"rows.csv":text_columns(columns)},induce=True)
    rel, = r.pool.relations
    assert c.validation["requires"]==len(columns)
    for name,values in columns.items():
        assert rel.attributes[name].items["enum"]==sorted(values)
    with duckdb.connect() as con:
        for (_,sql),(good,bad) in c.domains.items():
            assert "2" in bad
            assert separates(con,sql,good,["-1","2","0.5","01","text"])


def test_integer_boolean_contracts_and_native_arrow_boolean(tmp_path):
    columns = {name:pa.array([0,1,None,1],type=t) for name,t in zip(
        ("is_valid","has_contact","can_edit","open_flag"),(pa.int8(),pa.uint16(),pa.int32(),pa.int64()))}
    data = pa.table(columns|{"seq":range(4),"was_seen":[True,False,None,False],
                             "other":[0,1,0,1],"is_optional":[0.,1.,0.,1.],
                             "is_unknown":[1,1,None,1],"cost_flag":[0,1,0,1]})
    r,c = release(tmp_path,{"rows.parquet":data})
    rel, = r.pool.relations
    assert set(domains(r))==set(columns)|{"was_seen"}
    assert c.validation["requires"]==5
    with duckdb.connect() as con:
        for name in columns:
            plan = rel.attributes[name].contract
            assert plan["support"]==3 and plan["predicates"]==[("in","0,1")]
            assert plan["origins"][0]["kind"]=="boolean"
            assert separates(con,lower(domains(r)[name]),"1",["-1","0.5","2"])
        assert separates(con,lower(domains(r)["was_seen"]),"true",["0","1","2","maybe"])
    plan = deepcopy(rel.attributes["is_valid"].contract)
    plan["origins"][0]["states"] = ["1"]
    with pytest.raises(ValueError,match="unbound domain predicate"):
        validated_rules(plan,rel.fields["is_valid"],ProgramIndex(r.graph).objects)


@pytest.mark.parametrize("word",[
    "id","identifier","key","size","weight","amount","format","count","counts","total",
    "score","volume","payload","quantity","rate","ratio","pct","percent","percentage",
    "avg","average","mean","sum","number","num","level","net","change","delta","signed",
])
def test_boolean_role_never_overrides_a_measure_or_signed_heading(word):
    for name in (f"is_{word}",f"has_{word}",f"{word}_flag"):
        assert not boolean_encoding(name,("0","1"),())


@pytest.mark.parametrize("typed",[False,True])
def test_unlabelled_bits_units_and_extra_codes_abstain(tmp_path,typed):
    names = ["is_count","has_score","has_total","is_id","signed_flag","has_mass_kg",
             "net_flag","feature","signal_level","binary_payload","is_quantity"]
    columns = {name:[0,1]*15 for name in names}
    columns.update(is_ready=[0,1,2]*10,can_drive=[0,1,-1]*10,was_sent=[1]*30)
    if typed:
        items = {"rows.parquet":pa.table(dict(seq=range(30),**columns))}
    else:
        columns.update(has_key=["0","1","?"],is_live=["0","1","unexpected"],good_flag=["0","01"])
        items = {"rows.csv":text_columns(columns)}
    r,c = release(tmp_path,items,induce=True)
    rel, = r.pool.relations
    assert all("enum" not in rel.attributes[name].items for name in columns)
    assert not domains(r) and not c.validation["requires"]


def test_sibling_units_and_document_can_veto_boolean(tmp_path):
    data = text_columns({"is_ready":[0,1],"is_ready_unit":["kg"],"can_move":[0,1],
                         "is_valid":[0,1],"is_valid_unit":["sec","ms"]})
    r,c = release(tmp_path,{"rows.csv":data,"guide.md":"can_move: signed change from previous reading.\n"})
    rel, = r.pool.relations
    assert rel.attributes["is_ready"].items=={"unit":"kg"}
    assert "enum" not in rel.attributes["can_move"].items
    assert not c.validation["requires"]


def test_ddl_types_and_column_specific_checks_take_priority(tmp_path):
    columns = {"has_access":[0,1],"has_choice":[0,1],"can_vote":[0,1],"has_privilege":[0,1],
               "status":["Low","Medium","0"],"class":["Light","Dark"]}
    sql = ("CREATE TABLE rows(seq INTEGER PRIMARY KEY,has_access INTEGER,has_choice INT "
           "CHECK(has_choice IN (0,1,2)),can_vote INT CHECK(can_vote=0 OR can_vote=1),"
           "has_privilege TEXT,status TEXT,class TEXT CHECK(class IN ('Light','Dark','Neutral')));")
    r,c = release(tmp_path,{"rows.csv":text_columns(columns),"schema.sql":sql},induce=True)
    rel, = r.pool.relations
    assert domains(r)=={"has_access":(P("in","0,1"),),"has_choice":(P("in","0,1,2"),)}
    assert rel.attributes["has_choice"].contract["origins"][0]["kind"]=="ddl"
    assert "enum" not in rel.attributes["can_vote"].items
    assert rel.attributes["has_privilege"].items["enum"]==["0","1"]
    assert rel.attributes["class"].items["enum"]==["Light","Dark","Neutral"]
    assert rel.attributes["status"].items["enum"]==["0","Low","Medium"]
    learned = [e for e in r.graph.objects if getattr(e,"test",None)=="COLUMN_ITEMS"
               and rel.fields["status"].id in e.anchors]
    assert learned and all(e.state==EvidenceState.VERIFIED_INSTANCE for e in learned)
    assert c.validation["requires"]==5


def test_calendar_qualifiers_bind_only_their_own_reference(tmp_path):
    raw = ("order_date,ship_date,order_year,order_month,order_quarter,order_day,order_weekday,"
           "order_week_of_year,ship_month_number,month\n"
           "2023-05-08,2023-06-01,2023,5,2,8,1,19,6,5\n"
           "2024-08-25,2024-09-01,2024,8,3,25,7,34,9,8\n"
           "2024-09-04,2024-10-01,2024,9,3,4,3,36,10,9\n")
    r,c = release(tmp_path,{"rows.csv":raw})
    rel, = r.pool.relations
    assert c.validation["requires"]==7
    assert set(domains(r))=={"order_year","order_month","order_quarter","order_day",
                             "order_weekday","order_week_of_year","ship_month_number"}
    for name in domains(r):
        source = name.split("_")[0]+"_date"
        assert rel.attributes[name].contract["origins"][0]["reference"]==rel.fields[source].id
    assert domains(r)["order_year"]==(P("step","1"),)
    with duckdb.connect() as con:
        assert separates(con,lower(domains(r)["order_month"]),"12",["0","1.5","13"])


@pytest.mark.parametrize("name",["full_date","event_datetime","created_at","order_timestamp","as_of_date",
                                 "transaction_datestamp","receivedDateTime"])
def test_one_qualified_reference_can_ground_bare_ordinals(tmp_path,name):
    r = build(files(tmp_path,{"rows.csv":f"{name},month,day_of_month,year\n"
                               "2023-02-18,2,18,2023\n2024-10-09,10,9,2024\n"}))
    assert set(domains(r))=={"month","day_of_month","year"}


@pytest.mark.parametrize("headings",[
    "order_date,ship_date,month","date,created_at,month","order_date,order_timestamp,order_month",
    "order_date,ship_month","date,order_month","age_date,age_month","fiscal_date,fiscal_month",
    "change_date,change_month","delta_date,delta_month","id_date,id_month","index_date,index_month",
    "duration_at,month","day_count_date,month","score_date,score_month","at,month",
])
def test_competing_or_unrelated_qualified_dates_abstain(tmp_path,headings):
    def pair(date,n):
        return (date+",")*headings.count(",")+str(n)+"\n"
    r = build(files(tmp_path,{"rows.csv":headings+"\n"+pair("2024-02-28",2)+pair("2024-03-31",3)}))
    assert not domains(r)


@pytest.mark.parametrize("rows",[
    "03/04/2024,4\n04/05/2024,5\n",
    "2024-03-12,3\n2024-04-22,5\n",
    "2024-04-12,4\n2024-04-22,4\n",
    "2024-03-12,3\n2024-04-22,4.0000000000001\n",
    "2024-03-12,3\n2024-04-22T00:00:00Z,4\n",
])
def test_qualified_date_order_variety_and_precision_are_independent(tmp_path,rows):
    r = build(files(tmp_path,{"rows.csv":"ship_date,ship_month\n"+rows}))
    assert not domains(r)


def test_qualified_calendar_tampering_including_plausible_alternatives(tmp_path):
    data = ("order_date,ship_date,order_weekday\n2023-05-08,2023-05-08,1\n"
            "2024-08-25,2024-08-25,7\n2024-09-04,2024-09-04,3\n")
    r = build(files(tmp_path,{"rows.csv":data}))
    rel, = r.pool.relations
    obj = ProgramIndex(r.graph).objects
    field = rel.fields["order_weekday"]
    original = rel.attributes[field.name].contract
    assert validated_rules(original,field,obj)==domains(r)[field.name]
    changes = dict(reference=rel.fields["ship_date"].id,support=2,part="day",convention="sun_one",
                   order="mdy",variety=2,root=rel.fields["ship_date"].id)
    for key,value in changes.items():
        plan = deepcopy(original)
        for origin in plan["origins"]:
            assert original["origins"][0][key]!=value
            origin[key] = value
        with pytest.raises(ValueError,match="unbound domain predicate"):
            validated_rules(plan,field,obj)


@pytest.mark.parametrize("fmt",["csv","large_string","dictionary"])
def test_genuine_mixed_categories_survive_physical_readback(tmp_path,fmt):
    columns = {"band":["-","1","2","3","4 or 5"],"priority":["Low","Medium","High","0"]}
    if fmt=="csv":
        items = {"rows.csv":text_columns(columns)}
    else:
        def encoded(values):
            arr = pa.array([values[i%len(values)] for i in range(45)],type=pa.large_string())
            return arr.dictionary_encode() if fmt=="dictionary" else arr
        items = {"rows.parquet":pa.table(dict(seq=range(45),**{k:encoded(v) for k,v in columns.items()}))}
    r,c = release(tmp_path,items,induce=True)
    rel, = r.pool.relations
    assert c.validation["requires"]==2
    for name,values in columns.items():
        assert rel.attributes[name].items["enum"]==sorted(values)
    with duckdb.connect() as con:
        for (_,sql),(positive,negative) in c.domains.items():
            assert separates(con,sql,positive,(*negative,"not in this vocabulary"))


def test_temporal_numeric_unit_and_placeholder_samples_are_not_categories(tmp_path):
    columns = {"amount":["10","20","?"],"value":["1","2","-"],"weight":["3 kg","4 kg"],
               "reading":["1","2","pending"],"batch":["0","1","X"],"mass_kg":["1","Low","High"],
               "ratio":["1","-","unknown"],"rank":["-","1","2","N/A"],"token":["1","2","3 kg"],
               "kind":["2025-03-01","1","Mixed"],"tag":["17:20:31","2","Somewhere"],
               "stage":["2025-03-02 10:17:23","Open","Closed"]}
    r,c = release(tmp_path,{"rows.csv":text_columns(columns)},induce=True)
    assert all("enum" not in f.items for f in r.pool.relations[0].attributes.values())
    assert not c.validation["requires"]


def test_sibling_codebook_requires_exact_non_missing_coverage(tmp_path):
    r,c = release(tmp_path,{"rows.csv":"seq,state_code,state_label\n1,8,Green\n2,2,Amber\n3,8,Green\n4,?,\n"})
    rel, = r.pool.relations
    assert domains(r)=={"state_code":(P("in","2,8"),)}
    origin, = rel.attributes["state_code"].contract["origins"]
    assert origin["kind"]=="codebook" and origin["sources"]==[rel.fields["state_label"].id]
    assert origin["missing"]==["?"]
    ((_,sql),(positive,negatives)), = c.domains.items()
    with duckdb.connect() as con:
        for value in (positive,"?","2","8"):
            assert separates(con,sql,value,(*negatives,"3","-1","0.5","unknown"))


def test_document_codebook_rechecks_span_and_omits_unused_entries(tmp_path):
    doc = "grade_code: 8 = Blue, 2 = Red, 7 = Yellow.\n"
    r,c = release(tmp_path,{"rows.csv":"seq,grade_code\n1,8\n2,2\n3,2\n","guide.md":doc})
    rel, = r.pool.relations
    field = rel.fields["grade_code"]
    plan = rel.attributes[field.name].contract
    assert plan["predicates"]==[("in","2,8")]
    assert plan["origins"][0]["sources"]==[r.recovered["guide.md"].source.id]
    assert c.validation["requires"]==1
    obj = ProgramIndex(r.graph).objects
    assert validated_rules(plan,field,obj,r.recovered)==(P("in","2,8"),)
    r.recovered["guide.md"].metadata["decoded"] = doc.replace("Red","Tan")
    with pytest.raises(ValueError,match="span"):
        validated_rules(plan,field,obj,r.recovered)


def test_grounded_numeric_missing_code_does_not_widen_the_book(tmp_path):
    r,c = release(tmp_path,{"rows.csv":"seq,scale\n1,1\n2,2\n3,0\n",
                            "guide.md":"scale: 0 = missing, 1 = Small, 2 = Large.\n"})
    plan = r.pool.relations[0].attributes["scale"].contract
    assert plan["predicates"]==[("in","1,2")] and plan["origins"][0]["missing"]==["0"]
    ((_,sql),(good,bad)), = c.domains.items()
    with duckdb.connect() as con:
        assert separates(con,sql,good,(*bad,"-1","3","00"))
        assert separates(con,sql,"0",bad)


def lookup_items(book="3,Warm\n4,Cold\n5,Neutral\n"):
    return {"shows.csv":"seq,phase_code\n1,3\n2,4\n3,3\n",
            "states.csv":"code,label\n"+book,
            "schema.sql":"CREATE TABLE states(code INTEGER PRIMARY KEY,label TEXT);"
                         "CREATE TABLE shows(seq INTEGER PRIMARY KEY,phase_code INT REFERENCES states(code));"}


def test_selected_fk_domain_uses_only_referenced_codes(tmp_path):
    r,c = release(tmp_path,lookup_items(),induce=True)
    assert domains(r)=={"phase_code":(P("in","3,4"),),"code":(P("in","3,4,5"),)}
    assert c.validation["requires"]==2
    left = next(rel for rel in r.pool.relations if rel.name=="shows")
    field = left.fields["phase_code"]
    index = ProgramIndex(r.graph)
    plan, = (json.loads(o.value_json) for o in r.graph.objects
             if getattr(o,"kind",None)=="DOMAIN" and o.anchors==(field.id,))
    link = plan["origins"][0]["lookup"]
    assert index.objects[link["inclusion"]].test=="IND"
    assert index.objects[link["field"]].name=="code"
    link["field"] = left.fields["seq"].id
    with pytest.raises(ValueError,match="unbound domain predicate"):
        validated_rules(plan,field,index.objects)


@pytest.mark.parametrize("case",["missing_label","incomplete_lookup","incomplete_source","orphan"])
def test_partial_or_unverified_lookup_cannot_certify_referencing_codes(tmp_path,case):
    items = lookup_items("3,Warm\n4,\n5,Neutral\n" if case=="missing_label" else "3,Warm\n4,Cold\n5,Neutral\n")
    sample = {"incomplete_lookup":("states.csv",),"incomplete_source":("shows.csv",)}.get(case,())
    if case=="orphan":
        items["shows.csv"] += "4,9\n"
    r = build(inventory(tmp_path,items,sample=sample))
    assert "phase_code" not in domains(r)
    Gates(r.graph,r.registry).native()


@pytest.mark.parametrize("data,doc",[
    ("1,Warm\n2,Cold\n3,\n",""),
    ("1,Warm\n2,Cold\n1,Hot\n",""),
    ("1,Warm\n2,Cold\n","phase_code: 1 = Hot, 2 = Cold.\n"),
    ("1,Warm\n2,Cold\n","phase_code: 1 means missing.\n"),
    ("1,Unknown\n2,Other\n",""),
    ("1,Code 1\n2,Code 2\n",""),
])
def test_unresolved_placeholder_or_conflicting_decoders_abstain(tmp_path,data,doc):
    items = {"rows.csv":"phase_code,phase_label\n"+data}
    if doc:
        items["guide.md"] = doc
    r = build(files(tmp_path,items))
    assert "phase_code" not in domains(r)


def test_decoder_and_observed_codes_alone_cannot_invent_a_proof(tmp_path):
    r = build(files(tmp_path,{"rows.csv":"seq,stage_code\n1,4\n2,7\n"}))
    rel, = r.pool.relations
    field = rel.fields["stage_code"]
    facts = FieldFacts(numeric=True,domain=("4","7"))
    facts.add("value_labels",{"4":"Bright","7":"Dark"},rel.fields["seq"].id)
    assert not list(proposals(rel,field,facts))
    assert not domains(r)


def test_codebook_origin_rejects_extra_codes_anchors_and_forged_labels(tmp_path):
    r = build(files(tmp_path,{"rows.csv":"seq,zone_code,zone_label\n1,8,West\n2,3,East\n3,3,East\n"}))
    rel, = r.pool.relations
    field = rel.fields["zone_code"]
    plan = rel.attributes[field.name].contract
    obj = ProgramIndex(r.graph).objects
    assert validated_rules(plan,field,obj)==(P("in","3,8"),)
    for key,value in dict(root=rel.fields["seq"].id,codes=["3","8","9"],sources=[rel.fields["seq"].id],
                          missing=["7"],kind="quantity").items():
        tampered = deepcopy(plan)
        tampered["origins"][0][key] = value
        if key=="codes":
            tampered["predicates"] = [("in","3,8,9")]
        with pytest.raises(ValueError,match="unbound domain predicate"):
            validated_rules(tampered,field,obj)
    decoder, = (ev for ev in obj.values() if getattr(ev,"test",None)=="FIELD_DECODER")
    tampered = replace(decoder,claim=decoder.claim.replace("West","South"))
    with pytest.raises(ValueError,match="unbound domain predicate"):
        validated_rules(plan,field,obj|{decoder.id:tampered})


def test_numeric_codebook_has_a_bounded_exact_grammar(tmp_path):
    for keys in (["1"],["1","01"],["1","1.0"],["1","nan"],["1","2 OR TRUE"],list(map(str,range(33)))):
        assert codebook_law(keys) is None
    assert codebook_law(["2.5","-1","0"])==P("in","-1,0,2.5")
    for n in (32,33):
        data = "kind_code,kind_label\n"+"".join(f"{i},State {i}\n" for i in range(n))
        r = build(files(tmp_path/str(n),{"rows.csv":data}))
        assert ("kind_code" in domains(r))==(n==32)


@pytest.mark.parametrize("name,unit",[
    ("file_size_B","b"),("size_kb","kb"),("storage_size_mb","mb"),("archive_size_GB","gb"),
    ("size_tb","tb"),("payload_size_bytes","bytes"),("motor_power_W","w"),("power_kw","kw"),
    ("power_mw","mw"),("energy_j","j"),("energy_kj","kj"),("energy_kwh","kwh"),
    ("speed (m/s)","m/s"),("travel_speed_km/h","km/h"),("speed_mph","mph"),
    ("capacity",None),("total_capacity_gb","gb"),("available_quantity",None),("qty",None),
])
def test_absolute_quantities_impose_no_observed_bound_or_integrality(name,unit):
    assert quantity(name,unit)==(P(">=","0"),)


@pytest.mark.parametrize("name,unit",[
    ("size",None),("size_km","km"),("size_mb","gb"),("power",None),("power_kg","kg"),
    ("net_power_kw","kw"),("mean_power_w","w"),("reactive_power_kw","kw"),("power_delta_w","w"),
    ("energy",None),("energy_mph","mph"),("energy_change_kj","kj"),("potential_energy_j","j"),
    ("free_energy_j","j"),
    ("speed",None),("speed_ms","ms"),("relative_speed_mph","mph"),("velocity","m/s"),
    ("remaining_capacity",None),("overdue_qty",None),("diff_qty",None),("signed_quantity",None),
    ("change_quantity",None),("delta_qty",None),("average_qty",None),("ratio_quantity",None),
    ("total_net_quantity",None),("estimated_capacity",None),("is_quantity",None),("binary_quantity",None),
    ("quantity_id",None),("class_capacity",None),("cost_qty",None),("capacity_pct","%"),
])
def test_quantity_dimension_and_signed_or_ambiguous_roles_abstain(name,unit):
    assert not quantity(name,unit)


def test_physical_units_end_to_end_replay_and_document_veto(tmp_path):
    data = ("seq,file_size_B,power_kw,energy_kwh,speed (m/s),capacity,qty,quantity\n"
            "1,2000,3,8.2,17.3,8,5,1\n2,3000,8,4.6,12.2,6,3,-1\n")
    r,c = release(tmp_path,{"rows.csv":data,"guide.md":"capacity: net change in remaining stock.\n"})
    assert set(domains(r))=={"file_size_B","power_kw","energy_kwh","speed (m/s)","qty"}
    assert c.validation["requires"]==5
    with duckdb.connect() as con:
        for (_,sql),(positive,negative) in c.domains.items():
            for probe in (positive,"0","0.125","1000000"):
                assert separates(con,sql,probe,(*negative,"-0.1"))


def test_sqlite_packaged_integer_without_conflicting_checks(tmp_path):
    import sqlite3
    with sqlite3.connect(":memory:") as db:
        schema = ("CREATE TABLE rows(seq INTEGER PRIMARY KEY,is_ready INTEGER,has_option INTEGER "
                  "CHECK(has_option IN (0,1,2)),can_edit INTEGER CHECK(can_edit=0 OR can_edit=1));")
        db.execute(schema)
        db.executemany("INSERT INTO rows VALUES (?,?,?,?)",[(1,1,1,0),(2,0,0,1),(3,1,0,0)])
        cursor = db.execute("SELECT * FROM rows ORDER BY seq")
        data = pa.table(dict(zip((d[0] for d in cursor.description),map(list,zip(*cursor.fetchall())))))
    r,c = release(tmp_path,{"rows.parquet":data,"schema.sql":schema})
    assert domains(r)=={"is_ready":(P("in","0,1"),)}
    assert c.validation["requires"]==1


@pytest.mark.parametrize("second",["unknown","unrecognised"])
def test_ambiguous_member_unit_is_not_unitless(tmp_path,second):
    header = "seq,duration,duration_unit\n"
    r = build(files(tmp_path,{"chunk1.csv":header+"1,2,ms\n2,3,ms\n",
                               "chunk2.csv":header+f"3,1,{second}\n4,2,{second}\n"}))
    rel, = r.pool.relations
    assert len(rel.members)==2 and "duration" not in domains(r)


def test_separate_document_spans_can_complete_or_contradict_a_book(tmp_path):
    data = "seq,tier\n1,1\n2,2\n"
    document = "tier: 1 = Warm.\n\ntier: 2 = Cold.\n"
    r,c = release(tmp_path/"complete",{"rows.csv":data,"guide.md":document})
    assert domains(r)=={"tier":(P("in","1,2"),)} and c.validation["requires"]==1
    r,c = release(tmp_path/"conflict",{"rows.csv":"seq,tier,tier_label\n1,1,Warm\n2,2,Cold\n",
                                      "guide.md":"tier: 1 = Hot.\n"})
    assert "value_labels" in r.pool.relations[0].attributes["tier"].conflict
    assert not domains(r) and not c.validation["requires"]
    r,c = release(tmp_path/"incomplete",{"rows.csv":data,"guide.md":document},sample=("guide.md",))
    assert not domains(r) and not c.validation["requires"]


def test_separation_failure_blocks_native_domains_and_text_candidates(tmp_path,monkeypatch):
    from witnessgraph.verify import domains as verifier
    monkeypatch.setattr(verifier,"separates",lambda *args:False)
    r = build(files(tmp_path,{"chunk1.csv":batch(0),"chunk2.csv":batch(24)}))
    rel, = r.pool.relations
    assert not domains(r)
    assert all("enum" not in facts.items for facts in rel.attributes.values())
    assert set(rel.diagnostics["domain_conflicts"])=={
        "qty","phase","order_month","is_open","phase_label","category"}


def test_selected_lookup_must_itself_have_an_uncontested_decoder(tmp_path):
    items = lookup_items("3,Warm\n4,Cold\n")
    items["lookup.csv"] = "code,label\n3,Hot\n4,Chilly\n"
    items["schema.sql"] = ("CREATE TABLE lookup(code INTEGER PRIMARY KEY,label TEXT);"
                           "CREATE TABLE states(code INTEGER PRIMARY KEY REFERENCES lookup(code),label TEXT);"
                           "CREATE TABLE shows(seq INTEGER PRIMARY KEY,phase_code INT REFERENCES states(code));")
    r,c = release(tmp_path,items)
    index = ProgramIndex(r.graph)
    lookup = next(rel for rel in r.pool.relations if rel.name=="lookup")
    assert set(index.domains)=={lookup.fields["code"].id} and c.validation["requires"]==1


def test_nonfunctional_description_cannot_be_ignored_for_a_second_sibling(tmp_path):
    data = "seq,zone_code,zone_label,zone_description\n1,3,Warm,Hot\n2,4,Cold,Cold\n3,3,Warm,Medium\n"
    r = build(files(tmp_path,{"rows.csv":data}))
    assert "value_labels" in r.pool.relations[0].attributes["zone_code"].conflict
    assert not domains(r)


def test_folded_full_scan_checks_the_last_batch_and_last_row(tmp_path):
    names = [f"segment_{i}_count" for i in range(36)]
    data = text_columns({n:[1,2,3] for n in names},rows=24)
    bad = data.rstrip().rsplit(",",1)[0]+",-1\n"
    r = build(files(tmp_path,{"first.csv":data,"last.csv":bad}))
    rel, = r.pool.relations
    assert len(rel.members)==2
    assert set(domains(r))==set(names[:-1])
    assert rel.diagnostics["domain_conflicts"][names[-1]]==dict(support=48,violations=1)
    Gates(r.graph,r.registry).native()
