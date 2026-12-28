"""Synthetic domain separation, grounding and replay tests."""
import json

import duckdb
import pyarrow as pa
import pytest

from witnessgraph.build import build, compile_ob
from witnessgraph.candidates.attributes import FieldFacts, _book
from witnessgraph.candidates.domains import Predicate as P, declared, documented, intersect, quantity
from witnessgraph.candidates.measures import numeric_value
from witnessgraph.compiler.ob import DATATYPES
from witnessgraph.compiler.ob_checks import _check_requires, _eob, check_documents
from witnessgraph.compiler.semantic import ProgramIndex
from witnessgraph.induction.attributes import ColumnItems, accepted
from witnessgraph.ir import Completeness
from witnessgraph.verify.domains import counterexample, lower, separates
from wg_experiments.validation.cases.helpers import files
from wg_experiments.validation.official import OfficialOB


@pytest.fixture(autouse=True)
def domain_mode(monkeypatch):
    monkeypatch.setenv("WG_V16_MODULES","mb")


def release(tmp_path, data, *, sql="", doc="", level=Completeness.COMPLETE):
    inputs = {"samples.csv":data}
    if sql:
        inputs["schema.sql"] = sql
    if doc:
        inputs["guide.md"] = doc
    reg = files(tmp_path/"source",inputs,level)
    result = build(reg)
    compiler = compile_ob(result,OfficialOB(reg))
    result.release(tmp_path/"run",compiler)
    assert compiler.validation["passed"]
    return result,compiler


def emitted(compiler):
    return {c["concept"]:c["requires"] for c in compiler.last_readback["ontology"]["ontology"] if c.get("requires")}


@pytest.mark.parametrize("name",[
    "net_count","profit","trade_balance","price_delta","annual_change","temperature",
    "temperature_age","latitude","longitude","signed_distance","credit_balance","city_index",
    "raw_score","risk_score_pct","coordinate_length","rating","sales_growth_pct","identifier",
    "weighted_count","mean_count","net_return","change_duration","age_group","category_code",
])
def test_positive_sample_does_not_authorize_nonnegative_rule(name):
    assert not quantity(name,None)


@pytest.mark.parametrize("name,unit",[
    ("visit_count",None),("number_of_tasks",None),("duration_ms","ms"),("age_years","years"),
    ("frequency_hz","hz"),("diameter_cm","cm"),("market_share_pct","%"),
])
def test_physical_laws_are_not_empirical_ranges(name,unit):
    assert P(">=","0") in quantity(name,unit)


def test_conjunction_and_implication_pruning():
    rules = intersect([P(">=","0"),P(">","0"),P(">=","-3"),P("<=","100"),P("<","101"),P("<>","-1")])
    assert set(rules)=={P(">","0"),P("<=","100")}
    with duckdb.connect() as db:
        assert separates(db,lower(rules),"100",["0","100.000001","-0.01","NaN"])
        assert not separates(db,lower(rules),"100",["5"])
        assert not separates(db,lower(rules),"0",["-1"])
        assert not separates(db,lower(rules),"1",[])
        assert not separates(db,lower(rules),"1",[None])


@pytest.mark.parametrize("rules",[
    [P(">","2"),P("<=","2")],[P(">=","7"),P("<=","6")],
    [P("=","1"),P("=","2")],[P("in","-1,4"),P(">","4")],
    [P("digits","5"),P("date")],[P("iso_date"),P(">=","1")],
])
def test_empty_intersection_is_a_conflict(rules):
    with pytest.raises(ValueError):
        intersect(rules)


@pytest.mark.parametrize("op,arg",[
    (">=","0 OR TRUE"),("OR","0"),("digits","0"),("step","0"),("step","-1"),
    ("<>","NaN"),("in","1,2) OR TRUE"),("date","now"),(">","1; DROP TABLE t"),
])
def test_domain_language_has_no_free_sql(op,arg):
    with pytest.raises(ValueError):
        P(op,arg)


@pytest.mark.parametrize("p,good",[
    (P("step","0.25"),"3.50"),(P("in","-1,3,8"),"-1"),(P("digits","4"),"0021"),
    (P("iso_date"),"2024-02-29"),(P("=","17"),"17"),(P("<>","-2"),"0"),
])
def test_typed_fixture(p,good):
    with duckdb.connect() as db:
        assert separates(db,lower([p]),good,[counterexample(p)])


def test_no_observed_bounds_and_complete_replay(tmp_path):
    raw = "entry_id,net_profit,item_count,age,other\n1,3,9,30,20\n2,4,12,41,90\n3,9,-1,33,61\n"
    result,c = release(tmp_path,raw)
    assert set(emitted(c))=={"samples__age"}
    sql, = emitted(c)["samples__age"]
    assert ">= 0" in sql and "30" not in sql and "41" not in sql
    assert result.pool.relations[0].diagnostics["domain_conflicts"]["item_count"]["violations"]==1
    assert c.validation["requires"]==1


def test_incomplete_sources_cannot_certify_domain(tmp_path):
    _,c = release(tmp_path,"id,item_count\n1,7\n2,12\n",level=Completeness.SAMPLE)
    assert not emitted(c)


def test_ddl_intersection_full_replay_and_closed_grammar(tmp_path):
    data = "id,net_profit,code,qty\n1,-1,6,1\n2,2,8,5\n"
    sql = ("CREATE TABLE samples(id integer primary key, net_profit decimal(7,2) CHECK (net_profit >= -3) "
           "CHECK(net_profit > -2) CHECK(net_profit <= 90), code int CHECK(code IN (6,8,9)), "
           "qty int CHECK(qty > 3 OR qty = 1));")
    _,c = release(tmp_path,data,sql=sql)
    assert set(emitted(c))=={"samples__net_profit","samples__code"}
    pred, = emitted(c)["samples__net_profit"]
    assert "> -2" in pred and "<= 90" in pred and "-3" not in pred
    assert " IN (6,8,9)" in emitted(c)["samples__code"][0]
    assert not list(declared("qty",["qty > 3 AND qty < 5 OR qty = 1"],"int"))


def test_quoted_column_name_and_negative_bound():
    assert list(declared('a"b',['"a""b" >= - 2.25'],'numeric'))==[(P(">=","-2.25"),'"a""b" >= - 2.25')]


def test_exact_document_span_and_negative_examples(tmp_path):
    raw = "id,ratio,bin_code,day,net\n1,0.5,1234,2024-02-29,1\n2,0.75,5678,2025-03-01,3\n"
    doc = ("ratio: [0, 1).\n\nbin_code: exactly 4 digits.\n\nday: YYYY-MM-DD.\n"
           "\n# Examples\n\nnet: nonnegative.\n")
    result,c = release(tmp_path,raw,doc=doc)
    assert set(emitted(c))=={"samples__ratio","samples__bin_code","samples__day"}
    assert len(c.domains)==3
    for f in result.pool.relations[0].attributes.values():
        for o in (f.contract or {}).get("origins",()):
            assert o["kind"]=="document" and doc[o["start"]:o["end"]]==o["text"]
    assert not documented("qty: >= 0 except on returns.")
    assert not documented("qty: observed range 1 to 5.")


def test_inconsistent_documented_range_is_not_partially_exported(tmp_path):
    result,c=release(tmp_path,"id,age\n1,19\n2,40\n",doc="age: [20, 60].\n")
    assert not emitted(c) and "age" in result.pool.relations[0].diagnostics["domain_conflicts"]


def test_reader_rechecks_every_registered_fixture_and_row(tmp_path):
    _,c=release(tmp_path,"id,visit_count\n1,1\n2,3\n")
    doc = c.last_readback
    key, = c.domains
    name,sql = key
    with duckdb.connect() as db:
        db.execute("CREATE SCHEMA core; CREATE TABLE core.samples(visit_count INTEGER); INSERT INTO core.samples VALUES (1),(2)")
        def check(domains):
            return _check_requires(db,doc["ontology"],doc["mapping"],{},domains)
        assert check(c.domains)==1
        for broken in (("2",("3",)),("-1",("-1",)),("2",())):
            with pytest.raises(ValueError,match="fixture"):
                check({key:broken})
        with pytest.raises(ValueError,match="missing domain"):
            check({(name,sql+" AND TRUE"):c.domains[key]})
        db.execute("INSERT INTO core.samples VALUES (-1)")
        with pytest.raises(ValueError,match="violated"):
            check(c.domains)
    concept = next(c for c in doc["ontology"]["ontology"] if c["concept"]==name)
    for trivial in ("value IS NOT NULL",'NOT ("value" IS NULL)',"value NOTNULL","value IS DISTINCT FROM NULL"):
        concept["requires"]=[trivial]
        with pytest.raises(ValueError,match="trivial"):
            check_documents(doc,DATATYPES)


def test_partial_decoder_marks_unresolved_and_keeps_literal(tmp_path):
    raw = "id,state_code,state_label\n1,A,Alpha\n2,B,Beta\n3,C,\n4,-999,Reversal\n"
    result,c=release(tmp_path,raw)
    entries = [json.loads(e.claim) for e in result.graph.objects if getattr(e,"test",None)=="FIELD_DECODER"]
    entry, = [x for x in entries if x["decoded"]]
    assert entry["unresolved"]==["C"] and not entry["missing"]
    assert entry["decoded"]=={"A":"Alpha","B":"Beta","-999":"Reversal"}
    field = c.last_readback["semantic_model"]["datasets"][0]["fields"][1]
    assert _eob(field)=={"value_labels":entry["decoded"]}


def test_conflicting_routes_and_unverified_labels_abstain():
    facts = FieldFacts(domain=("A","B","C"))
    facts.add("value_labels",{"A":"Alpha","B":"Beta"},"first")
    facts.add("value_labels",{"B":"Beta","C":"Cyan"},"second")
    assert not facts.unresolved()
    facts.add("value_labels",{"A":"Amber","C":"Cyan"},"third")
    assert "value_labels" in facts.conflict and not facts.items and not facts.anchors
    assert _book(pa.array(["A","B","A","C"]),pa.array(["Alpha","Beta","Amber","Cyan"]),facts.domain) is None
    item = ColumnItems(None,{},("A","I"),None,"e0",{})
    assert accepted(item,"value_labels",[["A","Active"],["I","Inactive"]]) is None


def test_grounded_missing_lexemes_are_shared_by_metrics(tmp_path):
    raw="id,amount,net_profit\n1,-1,-1\n2,3,5\n3,5,7\n"
    _,c=release(tmp_path,raw,doc="amount: -1 denotes missing.\n\nnet_profit: -1 means Reversal.\n")
    fields = c.last_readback["semantic_model"]["datasets"][0]["fields"]
    assert _eob(fields[1])["na_values"]==["-1"] and "na_values" not in _eob(fields[2])
    assert c.validation["metrics"]["sum_samples_amount"]==8
    with duckdb.connect() as db:
        sql = numeric_value("v",confirmed_missing=["-1"])
        assert db.execute(f"SELECT {sql} FROM (VALUES ('-1'),('-01'),('-1.00'),('7')) t(v)").fetchall()==[
            (None,),(-1.0,),(None,),(7.0,)]


@pytest.mark.parametrize("mode",["none","ma","mb","ma,mb"])
def test_domain_switch_preserves_legacy_without_new_metadata(tmp_path,monkeypatch,mode):
    monkeypatch.setenv("WG_V16_MODULES",mode)
    r,c = release(tmp_path,"id,visit_count\n1,8\n2,9\n")
    assert bool(ProgramIndex(r.graph).domains)==bool(emitted(c))==("mb" in mode)


@pytest.mark.parametrize("last,expected",[("4",1),("0",0)])
def test_row_contract_never_becomes_a_unary_requirement(tmp_path,last,expected):
    sql = 'CREATE TABLE samples(id int PRIMARY KEY, "start value" int, finish int, CHECK ("start value" <= finish));'
    r,c=release(tmp_path,f"id,start value,finish\n1,2,4\n2,1,{last}\n",sql=sql)
    rows = [e for e in r.graph.objects if getattr(e,"test",None)=="ROW_DOMAIN"]
    assert len(rows)==expected and not emitted(c)


def test_lexical_code_is_not_an_implicit_null(tmp_path):
    _,c=release(tmp_path,"id,region_code\n1,NA\n2,AU\n3,NA\n")
    field = c.last_readback["semantic_model"]["datasets"][0]["fields"][1]
    assert "na_values" not in _eob(field)


def test_partial_document_decoder_is_span_grounded(tmp_path):
    def confirm(req):
        if req["task"]=="DocClauseToAST":
            return {"abstain":"UNSUPPORTED"}
        return {"pick":"o0","cite":["e0"],"alt":[]}
    doc = "tier: S = Silver, G = Gold.\n"
    reg = files(tmp_path/"inputs",{"samples.csv":"id,tier\n1,S\n2,G\n3,Z\n","guide.md":doc})
    r = build(reg,mode="wg_27b_auto",llm_client=confirm)
    field = r.pool.relations[0].fields["tier"]
    attrs = ProgramIndex(r.graph).properties[field.id]
    assert attrs["value_labels"]=={"S":"Silver","G":"Gold"} and attrs["unresolved_codes"]==["Z"]
    assert any(getattr(e,"test",None)=="DOCUMENT_CLAUSE" and json.loads(e.claim)["text"] in doc
               for e in r.graph.objects)


@pytest.mark.parametrize("rules",[
    [P("step","1"),P("in","0.1,0.4")],
    [P("step","0.25"),P(">","1"),P("<","1.25")],
    [P("step","2"),P(">=","-3"),P("<","0"),P("<>","-2")],
    [P("step","0.2"),P("step","0.3"),P(">","0"),P("<","0.6")],
])
def test_step_conflicts_do_not_rely_on_instance_emptiness(rules):
    with pytest.raises(ValueError,match="empty"):
        intersect(rules)


def test_finite_domain_implies_other_terms():
    exact = P("in","0,2")
    assert intersect([P(">=","0"),P("<","5"),P("step","2"),exact])==(exact,)
    assert intersect([P("step","0.25"),P(">","-1.0"),P("<","-0.5")])


@pytest.mark.parametrize("name,unit",[
    ("creditChangeCount",None),("IndexCount",None),("probability_delta_pct","%"),
    ("ExpectedCount",None),("age_km","km"),("duration_cm","cm"),
    ("distance_seconds","sec"),("discount_share_pct","%"),("net_income_share_pct","%"),
])
def test_incompatible_dimensions_or_signed_semantics_abstain(name,unit):
    assert not quantity(name,unit)


def test_lexical_marker_before_numeric_cleanup():
    with duckdb.connect() as con:
        sql = numeric_value("x",formatted=True,confirmed_missing=["-1"])
        assert con.execute(f"SELECT {sql} FROM (VALUES ('-1'),('-1 kg'),('-01'),('-1.00000000000000001')) t(x)").fetchall()==[
            (None,),(-1.0,),(-1.0,),(-1.0,)]


def test_explicit_marker_on_large_domain_preserves_valid_negative(tmp_path):
    raw = "id,amount\n1,-7\n2,-8\n"+"".join(f"{n+2},{n}\n" for n in range(1,180))
    result,c = release(tmp_path,raw,doc="amount: -7 means missing.\n")
    facts = result.pool.relations[0].attributes["amount"]
    assert not facts.domain and facts.confirmed_items()["na_values"]==["-7"]
    assert c.validation["metrics"]["sum_samples_amount"]==sum(range(1,180))-8


def test_partial_lookup_respects_scope_and_carries_gaps(tmp_path):
    reg = files(tmp_path/"inputs",{
        "schema.sql":"CREATE TABLE palette(code text primary key, label text);"
                     " CREATE TABLE objects(id int primary key, shade_code text references palette(code));",
        "palette.csv":"code,label\nA,Apricot\nB,Blue\nC,\n",
        "objects.csv":"id,shade_code\n1,A\n2,C\n3,B\n4,C\n",
    })
    result = build(reg)
    rel = next(r for r in result.pool.relations if r.name=="objects")
    f = rel.fields["shade_code"]
    rows = [json.loads(e.claim) for e in result.graph.objects
            if getattr(e,"test",None)=="FIELD_DECODER" and f.id in e.anchors]
    row, = [x for x in rows if x["field"]==f.id]
    assert row["decoded"]=={"A":"Apricot","B":"Blue"} and row["unresolved"]==["C"]
    assert "value_labels" not in rel.attributes["shade_code"].items


def test_accidental_dependency_is_not_a_semantic_route(tmp_path):
    r,_ = release(tmp_path,"id,status_code,name\n1,A,Amy\n2,B,Bob\n3,C,Cara\n")
    assert not any(getattr(e,"test",None)=="FIELD_DECODER" for e in r.graph.objects)


def test_unregistered_or_unbound_predicates_fail_closed(tmp_path):
    from copy import deepcopy
    from witnessgraph.verify.domains import validated_rules
    result,c = release(tmp_path,"id,offset\n1,5\n2,6\n",doc="offset: [1, 8].\n")
    field = result.pool.relations[0].fields["offset"]
    plan = deepcopy(result.pool.relations[0].attributes["offset"].contract)
    origin = plan["origins"][0]
    origin["start"]+=1
    origin["end"]+=1
    with pytest.raises(ValueError,match="span"):
        validated_rules(plan,field,ProgramIndex(result.graph).objects,result.recovered)
    with duckdb.connect() as con:
        con.execute('CREATE SCHEMA core; CREATE TABLE core.samples("offset" INTEGER); INSERT INTO core.samples VALUES (5),(6)')
        with pytest.raises(ValueError,match="missing domain fixtures"):
            _check_requires(con,c.last_readback["ontology"],c.last_readback["mapping"],{},{})


def test_ddl_origin_cannot_invent_a_weaker_check(tmp_path):
    from copy import deepcopy
    from witnessgraph.verify.domains import validated_rules
    result,_ = release(tmp_path,"id,net\n1,5\n2,6\n",sql="create table samples(id int, net int check (net > 2));")
    rel = result.pool.relations[0]
    plan = deepcopy(rel.attributes["net"].contract)
    plan["origins"][0]["text"]="net > 0"
    plan["predicates"]=[(">","0")]
    with pytest.raises(ValueError,match="unbound"):
        validated_rules(plan,rel.fields["net"],ProgramIndex(result.graph).objects)


def test_neither_textual_extrema_nor_null_support_certifies_numbers(tmp_path):
    data = "id,profit,order_count\n"+"".join(f"{n},{n%2},\n" for n in range(48))
    _,c = release(tmp_path,data)
    assert not emitted(c)


def test_numeric_sentinel_with_distinct_routes_preserves_meaning(tmp_path):
    data = "id,kind_code,kind_label\n1,0,Paid\n2,1,Deferred\n3,0,Paid\n"
    r,c = release(tmp_path,data,doc="kind_code: 0 means missing.\n")
    facts = r.pool.relations[0].attributes["kind_code"]
    assert facts.marker_meanings["0"]=={False,True}
    assert "na_values" not in facts.confirmed_items()
    assert _eob(c.last_readback["semantic_model"]["datasets"][0]["fields"][1])["value_labels"]["0"]=="Paid"


def test_plausible_model_expansion_without_a_dictionary_is_rejected(tmp_path):
    def guess(req):
        if req["task"]!="AttrSemanticsExtraction":
            return {"pick":"o0","cite":["e0"],"alt":[]}
        e,_,text = req["evidence"][1]
        symbol,_ = json.loads(text)
        return {"items":[[symbol,"value_labels",e,[["A","Active"],["I","Inactive"]]]]}
    r = build(files(tmp_path,{"events.csv":"id,status\n1,A\n2,I\n3,I\n"}),mode="wg_27b_auto",llm_client=guess)
    f = r.pool.relations[0].fields["status"]
    assert r.epoch_telemetry[1]["attribute_items"]["rejected"]==1
    assert "value_labels" not in ProgramIndex(r.graph).properties.get(f.id,{})


def test_physical_classification_keeps_unknown_raw_tokens(tmp_path):
    r,_ = release(tmp_path,"id,amount\n1,-1\n2,-2\n3,-999\n4,3\n",
                  doc="amount: -1 means missing, -2 means not applicable.\n")
    facts = r.pool.relations[0].attributes["amount"]
    assert facts.classifications()=={"-1":"missing","-2":"not_applicable","-999":"unknown"}
    assert facts.confirmed_items()["na_values"]==["-1","-2"]


def test_ambiguous_documentary_field_cannot_certify_both_sources(tmp_path):
    r = build(files(tmp_path,{
        "first.csv":"id,profit\n1,3\n2,4\n","second.csv":"no,profit\n2,4\n3,9\n",
        "readme.md":"profit: nonnegative.\n"
    }))
    assert not ProgramIndex(r.graph).domains


def test_date_declaration_separates_invalid_calendar_date(tmp_path):
    _,c = release(tmp_path,"id,as_of\n1,2024-02-29\n2,2025-02-28\n",
                  sql="CREATE TABLE samples(id INT PRIMARY KEY, as_of DATE);")
    assert set(emitted(c))=={"samples__as_of"}
    (_,sql),(good,bad) = next(iter(c.domains.items()))
    with duckdb.connect() as db:
        assert separates(db,sql,good,(*bad,"2024-13-01"))


def test_inconsistent_cross_field_dimensions_do_not_create_a_row_assertion(tmp_path):
    r,_ = release(tmp_path,"id,distance_km,duration_ms\n1,3,100\n2,4,90\n",
        sql="CREATE TABLE samples(id int,distance_km int,duration_ms int,CHECK(distance_km < duration_ms));")
    assert not any(getattr(e,"test",None)=="ROW_DOMAIN" for e in r.graph.objects)


def test_no_implicit_format_restriction_or_rounded_violation(tmp_path):
    _,c = release(tmp_path,"id,age,visit_count\n1,9,-0.00000000000001\n2,17,2\n")
    assert set(emitted(c))=={"samples__age"}
    sql, = emitted(c)["samples__age"]
    assert "regexp" not in sql.lower()
    with duckdb.connect() as db:
        assert separates(db,sql,"1e2",["-5"])


def test_signed_documentation_vetoes_header_only_law(tmp_path):
    _,c = release(tmp_path,"id,distance\n1,12\n2,18\n",doc="distance: signed displacement from origin.\n")
    assert not emitted(c)
