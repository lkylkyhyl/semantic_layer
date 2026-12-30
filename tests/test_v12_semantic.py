"""Prediction-side hierarchy and aggregation invariants on invented tables."""
from graphlib import TopologicalSorter

import pytest

from witnessgraph.build import build, compile_ob
from witnessgraph.candidates.hierarchy import extend
from witnessgraph.candidates.measures import aggregate
from witnessgraph.compiler.ob_checks import _ansi
from wg_experiments.validation.cases.helpers import files
from wg_experiments.validation.official import OfficialOB


def release(path, tables, client=None):
    registry = files(path/"lake",{name+".csv":text+"\n" for name,text in tables.items()})
    result = build(registry,mode="wg_27b_auto" if client else "l0_full",llm_client=client)
    compiler = compile_ob(result,OfficialOB(registry))
    result.release(path/"run",compiler)
    assert compiler.validation["passed"] and compiler.validation["wg_duckdb_validation"]=="PASSED"
    return compiler.last_readback,compiler.validation


def test_abstract_parent_is_grounded_after_selection_and_has_no_physical_mapping(tmp_path):
    tables = {
        "visits":"visit_id,person_id,visit_date,duration_ms\n1,23,2021-01-01,120\n2,23,2021-02-02,130\n3,24,2021-03-03,110",
        "payments":"pay_id,person_id,timestamp,amount\n11,23,2021-01-01,9\n12,24,2021-02-02,24\n13,24,2021-03-03,15",
        "people":"person_id,name,birth_date,total\n23,A,1980-01-01,6\n24,B,1990-03-05,8",
        "regions":"region_id,title,created_at,score\n301,N,1980-01-01,8\n302,S,1990-03-05,9"}
    doc,val = release(tmp_path,tables)
    entities = {c["concept"]:c for c in doc["ontology"]["ontology"] if c["type"]=="EntityType"}
    tuple(TopologicalSorter({name:c.get("extends",[]) for name,c in entities.items()}).static_order())
    parent, = [c for c in entities.values() if "relationships" not in c]
    assert "identify_by" not in parent and parent["concept"] not in {
        m["concept"] for m in doc["mapping"]["concept_mappings"]}
    assert {n for n,c in entities.items() if parent["concept"] in c.get("extends",())}=={"visits","payments"}
    assert val["metrics"]["sum_payments_amount"]==48 and val["metrics"]["avg_visits_duration_ms"]==120


@pytest.mark.parametrize("attrs,values",[
    ("name,email","A,a@org\n2,B,b@org"),
    ("name,latitude,longitude","A,12,14\n2,B,15,16"),
    ("name,manufacturer","A,K\n2,B,L"),
    ("title,published_date,author","A,1999-01-01,S\n2,B,1999-02-01,T")
])
def test_role_signatures_generalize_beyond_temporal_measures(tmp_path,attrs,values):
    fields = {n:f"{n}_id,{attrs}\n1,{values}" for n in ("lefts","rights")}
    doc,_ = release(tmp_path,fields)
    children = [c for c in doc["ontology"]["ontology"] if c.get("extends")]
    assert len(children)==2 and children[0]["extends"]==children[1]["extends"]


def test_single_weak_role_does_not_create_abstract_ancestor(tmp_path):
    doc,val = release(tmp_path,{"tags":"id,name,phone,year\n1,X,221,1990\n2,Y,255,1991"})
    assert not any("extends" in c for c in doc["ontology"]["ontology"])
    assert not val["metrics"] and not doc["semantic_model"].get("metrics")


def test_inheritance_checks_the_complete_ancestor_chain():
    concepts = {k:dict(concept=k) for k in ("a","b","c")}
    assert extend(concepts["a"],"b",concepts)
    assert extend(concepts["b"],"c",concepts)
    assert not extend(concepts["c"],"a",concepts)
    assert not extend(concepts["c"],"c",concepts)
    assert not extend(concepts["c"],"absent",concepts)
    assert "extends" not in concepts["c"]


@pytest.mark.parametrize("field",["area_code","country_id","period_year","zip","latitude","longitude",
                                  "rank","is_paid","fee_flag","serial_number","id_price","version","inventory",
                                  "fiscal_year","phone","free_text","order_number"])
def test_unsafe_measure_semantics(field):
    assert aggregate(field) is None


def test_metrics_one_operation_per_verified_measure_across_entire_domain(tmp_path):
    text = ("row_id,order_code,postal_code,rank,year,has_price,latitude,amount,price,rate,quantity,score\n"
            "1,453,045,1,2018,1,45,12,9,0.5,4,2\n2,212,035,2,2019,0,60,22,6,0.7,5,8\n"
            "3,312,059,3,2020,0,60,29,3,0.3,6,8")
    doc,val = release(tmp_path,{"lines":text,"extra":"id,cost,code\n1,10,9\n2,abc,8\n3,17,7"})
    assert val["metrics"]=={"sum_lines_amount":63,"avg_lines_price":6,"avg_lines_rate":0.5,
                             "sum_lines_quantity":15}
    assert all("TRY_CAST" in _ansi(m) for m in doc["semantic_model"]["metrics"])


def test_formatted_metrics_parse_only_uniform_units_and_no_currency_mixing(tmp_path):
    data = 'line_id,revenue,discount,amount,currency,units\n1,"$1,125",20%,22,GBP,"1,400"\n2,$5,10%,11,EUR,17'
    doc,verified = release(tmp_path,{"orders":data})
    assert verified["metrics"]=={"sum_orders_revenue":1130,"avg_orders_discount":15,"sum_orders_units":1417}
    assert not any("amount" in _ansi(m) for m in doc["semantic_model"]["metrics"])


def test_a_date_header_with_non_dates_and_static_priced_dimensions_do_not_define_occurrences(tmp_path):
    doc,_ = release(tmp_path,{
        "orders":"order_id,client_id,order_date,amount\n1,22,unused,6\n2,22,unused,8\n3,23,unused,10",
        "visits":"visit_id,client_id,start,score\n41,22,a,5\n42,23,b,7\n43,22,c,9",
        "inventory":"id,name,region_id,owner_id,release_date,price\n101,A,91,11,2018-01-02,10\n"
                    "102,B,91,12,2020-03-01,4\n103,C,92,11,2022-04-05,7",
        "catalog":"ref,title,group_id,owner_id,available_date,price\n51,D,41,16,2012-01-02,12\n"
                  "52,E,41,15,2021-01-01,34\n53,F,42,15,2019-06-02,42"})
    assert not any(c.get("extends") for c in doc["ontology"]["ontology"])


def test_associations_group_only_by_same_participants_and_occurrences_keep_meaningful_count(tmp_path):
    data = {"people":"id,label\n11,a\n12,b\n13,c","clubs":"id,label\n23,x\n24,y\n25,z",
            "projects":"id,label\n81,p\n82,q\n83,r",
            "memberships":"person_id,club_id\n11,23\n11,24\n12,24\n12,23",
            "invitations":"person_id,club_id\n12,24\n12,25\n13,25\n13,24",
            "assignments":"person_id,project_id\n11,81\n11,82\n12,81\n12,82",
            "meetings":"meeting_id,person_id,club_id,start_date\n1,11,23,2023-01-01\n"
                       "2,11,24,2023-01-03\n3,12,23,2023-01-04"}
    links = []
    for table,src in data.items():
        parts = []
        for c in src.splitlines()[0].split(","):
            dest = {"person_id":"people","club_id":"clubs","project_id":"projects"}.get(c)
            parts.append(c+" text"+(f" references {dest}(id)" if dest else " primary key" if c in
                                   ("id","meeting_id") else ""))
        links.append(f"create table {table}("+",".join(parts)+");")
    reg = files(tmp_path/"input",{"schema.sql":"".join(links),**{n+".csv":v+"\n" for n,v in data.items()}})
    r = build(reg)
    compiler = compile_ob(r,OfficialOB(reg))
    r.release(tmp_path/"run",compiler)
    assert compiler.validation["passed"]
    concepts = {c["concept"]:c for c in compiler.last_readback["ontology"]["ontology"] if c["type"]=="EntityType"}
    children = {n for n,c in concepts.items() if c.get("extends")}
    assert children=={"memberships","invitations"}
    assert concepts["memberships"]["extends"]==concepts["invitations"]["extends"]
    assert compiler.validation["metrics"]=={"row_count_meetings":3}


def test_boolean_declaration_and_date_dimension_are_never_added_as_money(tmp_path):
    reg = files(tmp_path/"input",{"schema.sql":"CREATE TABLE totals(id int primary key,sales_date int,cost boolean,"
                                  "elapsed_seconds int);",
        "totals.csv":"id,sales_date,cost,elapsed_seconds\n1,20230512,1,22\n2,20230513,0,14\n"})
    result = build(reg)
    compiler = compile_ob(result,OfficialOB(reg))
    result.release(tmp_path/"run",compiler)
    assert compiler.validation["metrics"]=={"avg_totals_elapsed_seconds":18}


def test_ordinal_band_codes_do_not_publish_average(tmp_path):
    rows = "id,score_band,cost_class,grade,grade_label\n" + "\n".join(
        f"{i},{i%3},{i%4},{i%2},{'Upper' if i%2 else 'Lower'}" for i in range(30))
    doc,val = release(tmp_path,{"records":rows})
    assert not val["metrics"] and "metrics" not in doc["semantic_model"]
    assert aggregate("score_band")=="AVG" and aggregate("cost_class")=="SUM"


def test_numeric_text_codes_require_measurement_evidence(tmp_path):
    rows = "id,score,weight,amount\n" + "\n".join(
        f"{i},{i%3:02d},{i%4}.00,{i%3:02d}" for i in range(40))
    _,val = release(tmp_path,{"observations":rows})
    assert not val["metrics"]


def test_average_of_preaggregates_requires_weight_semantics(tmp_path):
    _,val = release(tmp_path,{"intervals":"id,avg_speed,mean_mass_kg,median_cost\n1,12.3,2.1,101\n2,45.1,5.5,99"})
    assert not val["metrics"]


def test_low_cardinality_real_quantity_remains_valid(tmp_path):
    rows = "row_id,quantity,mass_kg,score\n" + "\n".join(
        f"{i},{i%2+1},{i%3+1},{i%3}" for i in range(30))
    _,val = release(tmp_path,{"events":rows})
    assert val["metrics"]=={"sum_events_quantity":45,"avg_events_mass_kg":2}


def test_supported_rating_average_retains_input_grain(tmp_path):
    from witnessgraph.compiler.ob_checks import _eob
    doc,val = release(tmp_path,{"observations":"entry_id,rating_pct\n1,10\n2,20\n3,10\n4,20"})
    metric, = doc["semantic_model"]["metrics"]
    assert val["metrics"]=={"avg_observations_rating_pct":15}
    assert _eob(metric)==dict(inferred=True,input_dataset="observations",input_grain=["entry_id"])


def test_measure_filter_does_not_change_join_candidate_discovery(tmp_path):
    from witnessgraph.candidates import measures
    reg = files(tmp_path/"lake",{"meters.csv":"meter_id,name\n1,A\n2,B\n",
        "checks.csv":"id,meter_id,score\n1,1,2\n2,2,3\n3,1,2\n4,2,3\n"})
    result = build(reg)
    candidates = [(j.id,j.pairs,j.kind) for j in result.pool.joins]
    assert any(pairs == (("meter_id","meter_id"),) for _,pairs,_ in candidates)
    rel = next(r for r in result.pool.relations if r.name=="checks")
    measure = rel.members[0].tags["numeric_measures"]["score"]
    assert aggregate("score")=="AVG" and measures.publication_aggregate("score",measure,{}) is None
    assert not compile_ob(result,OfficialOB(reg)).project(result.graph).documents["semantic_model"].get("metrics")
    assert [(j.id,j.pairs,j.kind) for j in result.pool.joins] == candidates


def test_missing_cells_do_not_turn_distinct_observations_into_repeated_codes(tmp_path):
    _,val = release(tmp_path,{"readings":"id,weight\n1,10\n2,20\n3,NA\n4,30"})
    assert val["metrics"] == {"avg_readings_weight":20}


def test_documented_measurement_and_numeric_dictionary_have_different_scales(tmp_path):
    reg = files(tmp_path/"lake",{"items.csv":"entry_id,weight,amount\n1,1,5\n2,2,10\n3,1,5\n4,2,10\n",
        "readme.md":"weight: measured in kg.\n\namount: 5 = Basic, 10 = Premium.\n"})
    result = build(reg)
    compiler = compile_ob(result,OfficialOB(reg))
    result.release(tmp_path/"run",compiler)
    assert compiler.validation["metrics"] == {"avg_items_weight":1.5}
