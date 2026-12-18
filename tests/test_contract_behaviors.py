"""Boundary behaviors for typed signatures, interval plans and scopes of reduction."""
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo

import duckdb
import numpy as np
import pyarrow as pa
import pytest

from witnessgraph.verify.dispatch import (AdaptiveWitnessVerify, Check, Verification,
                                          adaptive_witness_verify, verify_predicates)
from witnessgraph.verify.indexes import ColumnarIndex
from witnessgraph.verify.replay import Obligation, Replay, evaluate
from witnessgraph.verify.signatures import SignatureSpec, group_facts


@pytest.fixture(scope="module")
def con():
    db = duckdb.connect(config={"threads": 4})
    yield db
    db.close()


def run(con, sql):
    return adaptive_witness_verify("REPLAY",con,sql).result.to_pylist()


def compare_range(x,y,atoms,subsets):
    spec = SignatureSpec(("v",))
    fast = verify_predicates(x,y,spec,atoms,subsets,force="P7",target_id="key")
    oracle = verify_predicates(x,y,spec,atoms,subsets,force="P8",target_id="key")
    for subset in subsets:
        a,b = fast.result[subset], oracle.result[subset]
        assert a.histogram==b.histogram
        assert np.array_equal(a.occurrence_counts(),b.occurrence_counts())
        assert Counter(tuple(r.values()) for r in a.restore().to_pylist()) == Counter(
            tuple(r.values()) for r in b.restore().to_pylist())
    return fast


def test_range_closure_left_right_and_duplicate_targets(con):
    with ColumnarIndex(dict(v=[1,1,2,3,4,None]),con=con) as x:
        y = pa.table(dict(key=["a","a","b","c","d"],lo=[1,1,2,5,None],hi=[3,3,2,0,8]))
        for lo,hi,count in [(">=","<=",9),(">=","<",6),(">","<=",4),(">","<",2)]:
            v = compare_range(x,y,[f"x.v {lo} y.lo",f"x.v {hi} y.hi"],[3])
            assert v.result[3].total==count


def test_interval_postfilter_and_shared_subsets(con):
    with ColumnarIndex(dict(v=[1,1,2,2,3],category=["x","y","y","z",None]),con=con) as x:
        y = pa.table(dict(key=[1,2],lo=[1,2],hi=[3,4],category=["x","z"]))
        result = compare_range(x,y,["x.v>=y.lo","x.v<y.hi","x.category=y.category"],[3,7])
        assert result.result[3].total==7 and result.result[7].total==2


def test_interval_empty_target(con):
    with ColumnarIndex(dict(v=[0,1,2]),con=con) as x:
        y = pa.table({"key":[],"lo":pa.array([],type=pa.int64()),"hi":pa.array([],type=pa.int64())})
        assert compare_range(x,y,["x.v>=y.lo","x.v<y.hi"],[3]).result[3].histogram=={0:3}


def test_interval_empty_source(con):
    with ColumnarIndex({"v":pa.array([],type=pa.int64())},con=con) as x:
        y = pa.table(dict(key=[1],lo=[1],hi=[90]))
        assert compare_range(x,y,["x.v>=y.lo","x.v<y.hi"],[3]).result[3].histogram=={}


def test_sparse_ordered_domains_prefer_p7(con):
    y = pa.table({"key":np.arange(100),"lo":np.arange(100)*100,"hi":np.arange(100)*100+1})
    with ColumnarIndex({"v":np.arange(10000)},con=con) as x:
        r = verify_predicates(x,y,SignatureSpec(("v",)),["x.v>=y.lo","x.v<y.hi"],[3])
        assert r.plan=="P3+P7" and r.result[3].total==100


def test_month_end_half_open_range(con):
    with ColumnarIndex(dict(v=[date(2024,2,29),date(2024,3,1)]),con=con) as x:
        y=pa.table(dict(key=[1],lo=[date(2024,2,1)],hi=[date(2024,3,1)]))
        assert compare_range(x,y,["x.v>=y.lo","x.v<y.hi"],[3]).result[3].occurrence_counts().tolist()==[1,0]


def test_absolute_time_during_dst_repeat(con):
    zone = ZoneInfo("America/New_York")
    a = datetime(2024,11,3,1,15,tzinfo=zone,fold=0)
    b = a.replace(fold=1)
    with ColumnarIndex(dict(v=[a,b]),con=con) as x:
        y = pa.table(dict(key=[1],lo=[a],hi=[b]))
        # Arrow retains absolute instants, including the two occurrences of local 01:15.
        r = compare_range(x,y,["x.v>=y.lo","x.v<y.hi"],[3])
        assert r.result[3].occurrence_counts().tolist()==[1,0]


def test_non_common_interval_must_not_block(con):
    y = pa.table(dict(key=[1],lo=[1],hi=[3]))
    with ColumnarIndex(dict(v=[0,1,4]),con=con) as x:
        r = verify_predicates(x,y,SignatureSpec(("v",)),["x.v>=y.lo","x.v<y.hi"],[1,2])
        assert "P7" not in r.plan and r.result[1].total==r.result[2].total==2


def test_dependency_closure_includes_quoted_fact_column(con):
    with ColumnarIndex({"k":[0,0],"net EUR":[1,2]},con=con) as x:
        y = pa.table({"fee":[1]})
        out = verify_predicates(x,y,SignatureSpec(("k",)),['x."net EUR"=y.fee'],[1])
        assert out.result[1].groups.count==2 and out.result[1].total==1


def test_presence_is_a_separate_predicate(con):
    absent = {"a":pa.array([True,False,False,False])}
    with ColumnarIndex(dict(a=[None,None,[],[1]]),missing=absent,con=con) as x:
        atoms = ("x.__missing_a","x.a IS NULL AND NOT x.__missing_a","len(x.a)=0")
        out = verify_predicates(x,pa.table({"k":[1]}),SignatureSpec(("a",)),atoms,[1,2,4])
        assert [out.result[k].occurrence_counts().tolist() for k in (1,2,4)] == [
            [1,0,0,0],[0,1,0,0],[0,0,1,0]]


def test_batch_shares_check_work_but_respects_prerequisites():
    log=[]
    def batch(pending,h):
        log.append(tuple(p.id for p in pending))
        return {p.id:Verification("PASS","P3+P4") for p in pending}
    checks=[Check("x",("x",),("lake",),None),Check("y",("y",),("lake",),None),
            Check("xy",(),("lake",),None,dependencies=("x","y"))]
    engine = AdaptiveWitnessVerify(checks,batches={("lake",):batch})
    assert engine({"x":1,"y":1}) is None
    assert engine({"x":1,"y":2}) is None
    assert log == [("x","y"),("xy",),("y",),("xy",)]


def test_unavailable_prerequisite_stops_dependent(con):
    calls=[]
    check = Check("check",("x",),("scope",),lambda h:Verification("UNKNOWN","P8"))
    later = Check("late",(),("scope",),lambda h:calls.append(h),dependencies=("check",))
    engine = AdaptiveWitnessVerify([check,later])
    assert engine({"x":0}).status=="UNKNOWN" and not calls and not engine.cache


def test_full_period_and_output_filter_are_different(con):
    source = "FROM (VALUES (1,10),(2,15),(3,30)) t(day,amount)"
    full = run(con, f"SELECT * FROM (SELECT day,sum(amount) OVER () total {source}) WHERE day=1")
    row = run(con, f"SELECT day,sum(amount) OVER () total {source} WHERE day=1")
    assert full==[dict(day=1,total=55)] and row==[dict(day=1,total=10)]


def test_timestamp_year_is_part_of_month_key(con):
    result=run(con,"""SELECT date_trunc('month',ts) AS m, sum(v) AS n FROM
        (VALUES (DATE '2023-01-31',1),(DATE '2024-01-01',2)) f(ts,v) GROUP BY m ORDER BY m""")
    assert [r["n"] for r in result]==[1,2]


def test_native_clock_changes_month_membership(con):
    data=run(con,"""SELECT month(timezone('Asia/Shanghai',ts)) local_month, month(timezone('UTC',ts)) utc_month
              FROM (SELECT TIMESTAMPTZ '2024-01-31 20:00+00' ts)""")
    assert data==[dict(local_month=2,utc_month=1)]


def test_ratio_of_sums_not_mean_of_ratios(con):
    vals=run(con,"SELECT sum(n) n,sum(d) d FROM (VALUES (2,2),(2,8)) t(n,d)")[0]
    observed=Fraction(vals["n"])/Fraction(vals["d"])
    assert observed==Fraction(2,5) and observed!=(Fraction(2,2)+Fraction(2,8))/2


def test_explicit_zero_denominator_policies(con):
    result=run(con,"""SELECT n/nullif(d,0) AS missing, CASE WHEN d=0 THEN 0 ELSE n/d END AS bounded
                      FROM (VALUES (5,0)) t(n,d)""")
    assert result==[dict(missing=None,bounded=0)]


def test_strict_zero_denominator_is_an_error(con):
    with pytest.raises(duckdb.InvalidInputException,match="undefined ratio"):
        run(con,"SELECT CASE WHEN d=0 THEN error('undefined ratio') ELSE n/d END FROM (VALUES (5,0)) t(n,d)")


def test_count_rows_and_count_nonnull_are_separate(con):
    assert run(con,"SELECT count(*) n,count(v) nv FROM (VALUES (1),(NULL),(1)) t(v)") == [{"n":3,"nv":2}]


def test_per_occurrence_cap_cannot_use_signature_sum(con):
    spec = SignatureSpec(("k",),measures=("a",),reductions=("CAP",))
    with ColumnarIndex(dict(k=[1,1],a=[1,19]),con=con) as idx:
        groups = group_facts(idx,spec)
        assert groups.count==1 and "__sum_a" not in groups.table.column_names
        assert run(con,f"SELECT sum(least(a,10)) v FROM {idx.table}")==[{"v":11}]


def test_overlapping_distinct_reducer_restores_ids(con):
    with ColumnarIndex(dict(k=[1,2],id=["s","s"]),con=con) as idx:
        spec = SignatureSpec(("k",),business_id="id",reductions=("COUNT_DISTINCT",))
        groups = group_facts(idx,spec)
        with Replay(con,groups,pa.table(dict(t=[1,2]))) as replay:
            restored = replay.match("x.k=y.t").restore()
        assert not spec.linear and restored.num_rows==2 and len(set(restored["__source_id"].to_pylist()))==1


def test_tied_argmax_requires_explicit_tie_policy(con):
    tied=run(con,"""SELECT list(k ORDER BY k) winners FROM
          (SELECT k,score FROM (VALUES ('b',2),('a',2),('c',1)) t(k,score)
           QUALIFY score=max(score) OVER ())""")
    assert tied==[dict(winners=["a","b"])]


def test_required_lower_bound_does_not_follow_from_left_output(con):
    row=run(con,"""SELECT count(*) preserved,count(r.k) matched
              FROM (VALUES (1),(2)) l(k) LEFT JOIN (VALUES (2)) r(k) USING(k)""")[0]
    assert row==dict(preserved=2,matched=1)
    assert evaluate(Obligation("E"),[0,1]).status=="OBSERVED"
    assert evaluate(Obligation("B",upper=1),[0,1]).status=="PASS"


def test_all_matches_multiply_before_aggregation(con):
    with ColumnarIndex(dict(k=[1,1],amt=[Decimal("2.01"),Decimal("3.34")]),con=con) as x:
        targets = pa.table(dict(k=[1,1],factor=[2,3],offset=[1,1]))
        g = group_facts(x,SignatureSpec(("k",),measures=("amt",)))
        with Replay(con,g,targets) as replay:
            m = replay.match("x.k=y.k")
            assert g.linear_sum(con,m,targets,"amt","factor","offset")==Decimal("30.75")
