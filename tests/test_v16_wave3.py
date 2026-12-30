"""Independent occurrence, identifier and aggregate counterexamples for M-E."""
import pytest

from witnessgraph.build import compile_ob
from witnessgraph.compiler.ob_checks import _ansi, _eob
from witnessgraph.ir import Completeness
from wg_experiments.validation.cases.helpers import model
from wg_experiments.validation.official import OfficialOB


@pytest.fixture(autouse=True)
def experiment(monkeypatch):
    monkeypatch.setenv("WG_V16_MODULES","ma,mb,mc,me")


def release(path,**tables):
    result = model(path/"lake",**tables)
    compiler = compile_ob(result,OfficialOB(result.registry))
    result.release(path/"store",compiler)
    metrics = compiler.last_readback["semantic_model"].get("metrics",())
    return {m["name"]:m for m in metrics if _eob(m).get("analytical_contract")},compiler.validation["metrics"]


LINES = """row_id,order_id,account_id,posted_date,quantity,amount
1,001,A,2022-04-01,2,22
2,001,B,2022-04-01,3,25
3,1,B,2022-04-02,1,27
4,7,B,2022-04-02,2,22"""


def test_local_identifier_cardinality_is_not_a_row_count(tmp_path):
    metrics,values = release(tmp_path,lines=LINES)
    assert values["distinct_lines_order_id"]==3
    assert values["distinct_lines_account_id"]==2
    assert values["sum_lines_quantity"]==8
    for m in metrics.values():
        assert "COUNT(DISTINCT " in _ansi(m)
        spec = _eob(m)["analytical_contract"]
        assert spec["rows"]==4 and spec["joins"]==[] and spec["empty"]==0


@pytest.mark.parametrize("bad",["","  "])
def test_blank_identifier_abstains_without_dropping_rows(tmp_path,bad):
    metrics,values = release(tmp_path,lines=LINES.replace("3,1,",f"3,{bad},"))
    assert "distinct_lines_order_id" not in metrics and values["sum_lines_amount"]==96


def test_cross_join_fanout_cannot_change_cardinality_or_sum(tmp_path):
    dimension = "account_id,name\nA,K\nA,L\nB,Z"
    metrics,values = release(tmp_path,lines=LINES,accounts=dimension)
    assert values["sum_lines_quantity"]==8 and values["distinct_lines_order_id"]==3
    assert all("accounts." not in _ansi(m) for m in metrics.values())


def test_mutated_expression_cannot_survive_quoting_check(tmp_path):
    r = model(tmp_path/"lake",lines=LINES)
    compiler = compile_ob(r,OfficialOB(r.registry))
    plan = compiler.project(r.graph)
    m = next(m for m in plan.documents["semantic_model"]["metrics"] if _eob(m).get("analytical_contract"))
    m["expression"]["dialects"][0]["expression"] = _ansi(m).replace("DISTINCT ","")
    folder = tmp_path/"changed"
    folder.mkdir()
    compiler.serialize(plan,folder)
    with pytest.raises(ValueError,match="metric contract"):
        compiler.validate(folder)


def test_guarded_role_counts_exclude_null_and_empty_complement(tmp_path):
    m,v = release(tmp_path,sql="CREATE TABLE records(id INT PRIMARY KEY,role ENUM('a','b'));",
                  records="id,role\n1,a\n2,a\n3,a\n4,b\n5,b\n6,")
    conditional = [name for name,x in m.items() if "CASE WHEN" in _ansi(x)]
    assert sorted(v[k] for k in conditional)==[2,3]


def test_no_identifier_inference_on_sample(tmp_path):
    metrics,_ = release(tmp_path,level=Completeness.SAMPLE,lines=LINES)
    assert not metrics


def test_additive_cardinality_excludes_rates_and_averages(tmp_path):
    data = "row_id,order_id,event_date,amount,quantity,cost,revenue,click_count,avg_price,conversion_rate\n"
    rows = [f"{i},{i//2},2023-01-0{i},1,2,3,4,{i},6,0.25" for i in range(1,5)]
    metrics,values = release(tmp_path,events=data+"\n".join(rows))
    assert "sum_events_click_count" in metrics and values["sum_events_click_count"]==10
    assert not any("rate" in k or "price" in k for k in metrics)


@pytest.mark.parametrize("clause,accepted",[
    ("Orders = COUNT(DISTINCT records.order_id).",True),
    ("Orders = COUNT(records.order_id).",False),
    ("Orders = COUNT(DISTINCT elsewhere.order_id).",False),
    ("Orders = COUNT(DISTINCT records.order_id) where id > 1.",False),
    ("Orders = COUNT(DISTINCT records.order_id) / 2.",False),
    ("Orders = COUNT(DISTINCT records.id).",False),
])
def test_docprogram_requires_the_complete_qualified_formula(tmp_path,clause,accepted):
    from witnessgraph.build import build
    from witnessgraph.registry import SourceRegistry

    def propose(request):
        if request["task"]!="DocClauseToAST":
            return dict(pick="o0",cite=["e0"],alt=[])
        symbols = request["symbols"]
        src, = (x[0] for x in symbols if x[1]=="SRC")
        col, = (x[0] for x in symbols if x[1]=="FIELD" and x[3].endswith(".order_id"))
        ops = [["SCAN",src],["COL","n0",col],["COUNT_DISTINCT","n1"]]
        return dict(nodes=[[n,["e0"]] for n in ops],root="n2",key=[],grain=[],guard=None,policies=[])

    lake = tmp_path/"lake"
    lake.mkdir()
    (lake/"records.csv").write_text("id,order_id\n1,11\n2,11\n3,22\n4,33\n")
    (lake/"schema.sql").write_text("CREATE TABLE records(id INT PRIMARY KEY, order_id INT);")
    (lake/"guide.md").write_text("# Instructions\n\n"+clause+"\n")
    registry = SourceRegistry(lake).scan()
    result = build(registry,mode="wg_27b_auto",llm_client=propose)
    compiler = compile_ob(result,OfficialOB(registry))
    result.release(tmp_path/"out",compiler)
    assert bool(compiler.validation["metrics"])==accepted
    if accepted:
        assert compiler.validation["metrics"]=={"distinct_records_order_id":3}
        metric, = compiler.last_readback["semantic_model"]["metrics"]
        view, = (o for o in result.graph.objects if getattr(o,"kind",None)=="document_contract")
        assert view.evidence==(_eob(metric)["analytical_contract"]["basis"],)
        assert compiler.ledger[view.id]["metric"]==metric["name"]


def test_ratio_of_totals_is_not_the_mean_of_two_ratios(tmp_path):
    data = "event_id,event_date,wins,attempts,average_rate\n1,2021-01-01,1,1,1\n2,2021-01-02,1,9,0.111111"
    assert (1+1/9)/2 != (1+1)/(1+9)
    plans,values = release(tmp_path,events=data)
    assert not plans and values=={"row_count_events":2}


@pytest.mark.parametrize("rows",[
    [],[None,None],["2","2","7",None],["1","001","01",None],["0",None,"0"],
    ["100000000000000001","100000000000000002"],
])
def test_reduction_agrees_including_nulls_duplicate_rows_and_empty_bags(rows):
    import duckdb
    import pyarrow as pa
    from witnessgraph.verify.metrics import cardinality_sum,distinct
    a = pa.array(rows,type=pa.string())
    with duckdb.connect(config={"threads":1}) as db:
        db.register("samples",pa.table({"v":a}))
        n,d,s = db.execute("SELECT count(*),count(distinct v),sum(cast(v as bigint)) FROM samples").fetchone()
    if not any(x is not None for x in rows):
        assert d==0 and s is None and distinct(a) is None and cardinality_sum(a) is None
        return
    present = sum(x is not None for x in rows)
    distinct(a).verify(n,present,d)
    proof = cardinality_sum(a)
    if "001" in rows:
        assert not proof and d==3
    else:
        proof.verify(n,present,s)
        with pytest.raises(ValueError,match="physical occurrences"):
            proof.verify(n+1,present,s)
        with pytest.raises(ValueError,match="physical occurrences"):
            proof.verify(n,present,s+1)
        with pytest.raises(ValueError,match="physical occurrences"):
            proof.verify(n,present+1,s)


def test_mixed_currency_cannot_supply_additive_activity_evidence(tmp_path):
    data = "entry_id,event_date,account_id,amount,currency,quantity\n"
    rows = [f"{i},2021-01-0{i},a{i%2},12,{'USD' if i%2 else 'EUR'},3" for i in range(1,6)]
    plans,_ = release(tmp_path,entries=data+"\n".join(rows))
    assert not plans


def test_count_multiple_strict_references_once(tmp_path):
    sql = """CREATE TABLE assets(asset_id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE deliveries(id INTEGER PRIMARY KEY, asset_id INTEGER REFERENCES assets(asset_id));
        CREATE TABLE repairs(id INTEGER PRIMARY KEY, asset_id INTEGER REFERENCES assets(asset_id));"""
    data = "id,asset_id\n1,11\n2,11\n3,12\n4,12"
    plans,values = release(tmp_path,sql=sql,assets="asset_id,name\n11,A\n12,B\n13,C",
                           deliveries=data,repairs=data.replace("4,12","4,11"))
    assert values["distinct_assets_asset_id"]==3
    assert _eob(plans["distinct_assets_asset_id"])["analytical_contract"]["basis"]=="shared dimension"


def test_off_switch_keeps_existing_analytics_unchanged(tmp_path,monkeypatch):
    monkeypatch.setenv("WG_V16_MODULES","ma,mb,mc")
    plans,values = release(tmp_path,lines=LINES)
    assert not plans and "distinct_lines_order_id" not in values and values["sum_lines_amount"]==96


@pytest.mark.parametrize("name",["rolling_click_count","distinct_order_count","snapshot_user_count",
                                  "cumulative_event_count","average_visit_count","active_user_rate"])
def test_non_additive_counts_do_not_support_new_sums(tmp_path,name):
    header = f"id,event_date,amount,revenue,cost,quantity,{name}\n"
    data = "\n".join(f"{i},2021-02-01,15,9,2,3,{i}" for i in range(1,6))
    plans,values = release(tmp_path,events=header+data)
    assert not plans and "sum_events_"+name not in values


def test_reserved_table_and_cardinality_across_local_bags(tmp_path):
    plans,values = release(tmp_path,**{"order":LINES,"select":LINES.replace("3,1,","3,7,").replace("row_id","record_id")})
    assert values["distinct_order_order_id"]==3
    assert values["distinct_select_order_id"]==2
    assert all('"' in _ansi(m) for m in plans.values())


def test_disappearing_or_repeated_contract_is_rejected(tmp_path):
    from witnessgraph.compiler.ob_checks import check_metrics
    r = model(tmp_path/"lake",lines=LINES)
    c = compile_ob(r,OfficialOB(r.registry))
    plan = c.project(r.graph)
    metrics = plan.documents["semantic_model"]["metrics"]
    m = next(x for x in metrics if _eob(x).get("analytical_contract"))
    for case in ([x for x in metrics if x is not m],[*metrics,m]):
        with pytest.raises(ValueError,match="metric contract"):
            check_metrics({"metrics":case},c.metric_checks)


def test_multiple_groups_preserve_multiplicity_and_null_semantics():
    import duckdb
    import pyarrow as pa
    from witnessgraph.verify.metrics import cardinality_sum,distinct
    groups = [["1","1","2"],[None,"8","8"],["9","3","9","2"]]
    table = pa.table({"g":[i for i,x in enumerate(groups) for _ in x],"v":sum(groups,[])})
    with duckdb.connect(config={"threads":1}) as db:
        db.register("samples",table)
        results = db.execute("SELECT g,count(*),count(v),count(distinct v),sum(cast(v as bigint)) "
                             "FROM samples GROUP BY g ORDER BY g").fetchall()
    assert len(results)==3
    for i,n,present,d,total in results:
        a = pa.array(groups[i])
        distinct(a).verify(n,present,d)
        cardinality_sum(a).verify(n,present,total)


def test_reused_identifier_in_unioned_members_does_not_imply_a_global_count(tmp_path):
    plans,values = release(tmp_path,part_a=LINES,part_b=LINES.replace("3,1,","3,7,"))
    assert not plans
    assert 8 in [v for k,v in values.items() if k.startswith("row_count_")]
