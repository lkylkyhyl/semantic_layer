"""SQL TRUE semantics, ordered postings, and exact reducer and scope behavior."""
from datetime import date
from decimal import Decimal as D

import duckdb
import pyarrow as pa
import pytest

from witnessgraph.ir import Expr, DecisionSlot, ExposurePolicy
from witnessgraph.verify.dispatch import adaptive_witness_verify, verify_predicates
from witnessgraph.verify.indexes import ColumnarIndex
from witnessgraph.verify.signatures import SignatureSpec, group_facts
from ..behavior import family
from .helpers import ix, model

sets = family("sets_intervals")
reducer = family("monthly_ratio_reducer")


def _match(values,targets,*atoms,force=None,missing=None):
    with ColumnarIndex(pa.table({"v":values}),missing=missing) as index:
        mask = (1<<len(atoms))-1
        result = verify_predicates(index,pa.table(targets),SignatureSpec(("v",)),atoms,[mask],force=force)
        assert result.status=="PASS"
        return result.result[mask].occurrence_counts().tolist()


@sets
def null_set_is_unknown(_):
    data = pa.array([None,[1]],type=pa.list_(pa.int64()))
    assert _match([1,2,None],dict(s=data),"list_contains(y.s,x.v)")==[1,0,0]


@sets
def empty_list_has_no_members(_):
    assert _match([1,None],dict(s=[[],[2]]),"list_contains(y.s,x.v)")==[0,0]


@sets
def empty_wildcard_is_explicit(_):
    assert _match([1,2,None],dict(s=[[],[2]]),"len(y.s)=0 OR list_contains(y.s,x.v)")==[1,2,1]


@sets
def duplicate_elements_do_not_duplicate_targets(_):
    assert _match([2,3],dict(s=[[2,2,2],[2,4]]),"list_contains(y.s,x.v)")==[2,0]


@sets
def typed_null_is_distinct_from_absent(_):
    missing = {"v":pa.array([True,False,False])}
    assert _match([None,None,1],dict(flag=[True]),"x.v IS NULL AND NOT x.__missing_v",
                  missing=missing)==[0,1,0]


@sets
def all_required_elements_must_be_present(_):
    assert _match([[1],[1,2],[1,2,3]],dict(required=[[1,2],[3]]),
                  "list_has_all(x.v,y.required)")==[0,1,2]


@sets
def string_membership_is_not_substring(_):
    assert _match(["a","aa","A"],dict(s=[["aa"]]),"list_contains(y.s,x.v)")==[0,1,0]


@sets
def touching_half_open_intervals(_):
    assert _match([1,2,3],dict(lo=[1,2],hi=[2,3]),"x.v>=y.lo","x.v<y.hi",force="P7")==[1,1,0]


@sets
def closed_singleton_has_one_member(_):
    assert _match([4,5,6],dict(lo=[5],hi=[5]),"x.v>=y.lo","y.hi>=x.v",force="P7")==[0,1,0]


@sets
def reversed_and_empty_ranges_match_nothing(_):
    assert _match([0,1,2],dict(lo=[2,1],hi=[0,1]),"y.lo<x.v","x.v<y.hi",force="P7")==[0,0,0]


@sets
def overlapping_ranges_retain_multiplicity(_):
    assert _match([3,3,1,9],dict(lo=[0,2],hi=[4,9]),"x.v>y.lo","y.hi>=x.v",force="P7")==[2,2,1,1]


@sets
def null_endpoints_are_not_infinity(_):
    assert _match([1,None],dict(lo=[None,0],hi=[2,None]),"x.v>=y.lo","x.v<=y.hi",force="P7")==[0,0]


@sets
def explicit_open_ended_policy(_):
    assert _match([1,8,None],dict(lo=[0],hi=pa.array([None],type=pa.int64())),
                  "x.v>=y.lo","y.hi IS NULL OR x.v<y.hi")==[1,1,0]


@sets
def calendar_leap_boundary(_):
    leap = date(2024,2,29)
    assert _match([leap,date(2024,3,1)],dict(lo=[leap],hi=[date(2024,3,1)]),
                  "y.lo<=x.v","x.v<y.hi",force="P7")==[1,0]


@sets
def residual_conjunction_scoped_to_subset(_):
    with ix(v=[1,2,3],flag=[False,True,False]) as src:
        results = verify_predicates(src,pa.table(dict(lo=[1],hi=[3])),SignatureSpec(("v",)),
                                   ["x.v>=y.lo","x.v<=y.hi","x.flag"],[3,7],force="P7").result
        assert (results[3].total,results[7].total)==(3,1)


def _replay(sql):
    with duckdb.connect(config={"threads":2}) as db:
        result = adaptive_witness_verify("REPLAY",db,sql)
        assert result.status=="PASS" and result.plan=="P8"
        return result.result.to_pylist()


@reducer
def same_month_number_different_years(_):
    rows = _replay("""SELECT sum(v) s FROM (VALUES (DATE '2023-02-01',1),(DATE '2024-02-01',3)) t(d,v)
                    GROUP BY date_trunc('month',d) ORDER BY 1""")
    assert rows==[{"s":1},{"s":3}]


@reducer
def filter_after_window_preserves_month_input(_):
    rows = _replay("""WITH f AS (SELECT *,sum(v) OVER(PARTITION BY m) s
                    FROM (VALUES (1,2),(1,3),(2,4)) t(m,v))
                    SELECT s FROM f WHERE v=3""")
    assert rows==[{"s":5}]


@reducer
def bounded_input_before_window(_):
    rows = _replay("""SELECT sum(v) OVER(PARTITION BY m) s FROM (VALUES (1,2),(1,3),(2,4)) t(m,v)
                    WHERE v=3""")
    assert rows==[{"s":3}]


@reducer
def merchant_partition_prevents_pooling(_):
    rows = _replay("""SELECT sum(v) OVER(PARTITION BY a,m) s
                    FROM (VALUES (1,2,20),(2,2,7),(1,2,30)) t(a,m,v) ORDER BY v""")
    assert rows==[{"s":7},{"s":50},{"s":50}]


@reducer
def zero_denominator_not_executable_without_policy(p):
    r = model(p,t="id,amount\n1,0\n2,0")
    policies = [o for o in r.graph.objects if isinstance(o,DecisionSlot) and o.kind=="zero_denominator_policy"]
    ratio, = [o for o in r.graph.objects if isinstance(o,Expr) and o.op=="RATIO"]
    assert policies[0].selected=="UNRESOLVED" and policies[0].exposure==ExposurePolicy.CANDIDATE
    assert policies[0].id in dict(ratio.slots).values()


@reducer
def explicit_null_on_zero_preserves_undefined(_):
    assert _replay("SELECT 1/NULLIF(sum(x),0) r FROM (VALUES (-1),(1)) t(x)")==[{"r":None}]


@reducer
def exact_threshold_uses_cross_products(_):
    rows = _replay("""SELECT n*1000>=d*73 crossed FROM (VALUES
                    (72,1000),(73,1000),(74,1000)) t(n,d) ORDER BY n""")
    assert rows==[{"crossed":False},{"crossed":True},{"crossed":True}]


@reducer
def ratio_of_sums_not_mean_of_ratios(_):
    rows = _replay("""SELECT sum(n)*4=sum(d) pooled,sum(n*12//d)=count(*)*3 unweighted
                    FROM (VALUES (1,2),(1,6)) t(n,d)""")
    assert rows==[{"pooled":True,"unweighted":False}]


@reducer
def round_per_occurrence_before_sum(_):
    rows = _replay("""SELECT sum(round(v,2)) individual,round(sum(v),2) pooled
                     FROM (VALUES (0.005),(0.005)) t(v)""")
    assert rows==[{"individual":D("0.02"),"pooled":D("0.01")}]


@reducer
def cap_is_not_distributive(_):
    rows = _replay("SELECT sum(least(v,10)) s,least(sum(v),10) t FROM (VALUES(15),(5)) m(v)")
    assert rows==[{"s":15,"t":10}]


@reducer
def linear_measure_retains_target_multiplicity(_):
    with ix(k=[1,1,2],v=[2,3,7]) as src:
        targets = pa.table(dict(k=[1,1,2],a=[2,3,1],b=[1,0,-1]))
        spec = SignatureSpec(("k",),measures=("v",))
        hit = verify_predicates(src,targets,spec,["x.k=y.k"],[1]).result[1]
        assert hit.groups.linear_sum(src.con,hit,targets,"v","a","b")==33


@reducer
def nonlinear_reducer_demands_occurrences(_):
    with ix(k=[1,1],v=[1,2]) as src:
        s = group_facts(src,SignatureSpec(("k",),measures=("v",),reductions=("ROUND",)))
        with pytest.raises(ValueError,match="restore occurrences"):
            s.linear_sum(src.con,None,None,"v","a","b")


@reducer
def nonexact_money_cannot_be_added_silently(_):
    with ix(k=[1,1],v=[0.1,0.2]) as src,pytest.raises(TypeError,match="exact"):
        group_facts(src,SignatureSpec(("k",),measures=("v",)))


@reducer
def prior_row_state_disables_grouping(_):
    with ix(k=[1,1,1]) as src:
        s = group_facts(src,SignatureSpec(("k",),row_state=True))
        assert not s.compressed and s.count==3


@reducer
def computed_month_context_is_a_dependency(_):
    with ix(k=[1,1,1],month=[12,1,1]) as src:
        s = group_facts(src,SignatureSpec(("k",),context=("month",)))
        assert s.position_to_group.tolist()==[0,1,1] and s.weights.tolist()==[1,2]
