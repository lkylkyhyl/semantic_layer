from collections import Counter
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

import duckdb
import numpy as np
import pyarrow as pa
import pytest

from witnessgraph.ir import Backbone, Completeness
from witnessgraph.solver.cegis import Status, witness_cegis
from witnessgraph.solver.factors import Factor, score, ZERO
from witnessgraph.verify import dispatch
from witnessgraph.verify.conflicts import counterexample
from witnessgraph.verify.dispatch import (AdaptiveWitnessVerify, Check, Costs, Verification,
                                          adaptive_witness_verify, choose_plan, verify_predicates)
from witnessgraph.verify.indexes import ColumnarIndex
from witnessgraph.verify.replay import Obligation, Replay, evaluate, fk_domain
from witnessgraph.verify.signatures import SignatureSpec, group_facts


@pytest.fixture(scope="module")
def con():
    db = duckdb.connect(config={"threads":4})
    yield db
    db.close()


def bag(result):
    return Counter(zip(*(result.restore()[key].to_pylist() for key in ("__rid","__tid","__target_id"))))


def test_p3_all_plans_restore_full_occurrence_bag(con):
    facts = pa.table(dict(business=["a","a","b","b","b"],v=[1,1,None,2,2],year=[1,1,2,2,2]))
    targets = pa.table(dict(id=[1,1,2,3],v=[1,1,2,None],y=[1,1,2,2]))
    spec = SignatureSpec(("v",),blocking=("year",),business_id="business")
    with ColumnarIndex(facts,con=con) as x:
        atoms=("x.v=y.v", "x.year=y.y", "x.v IS NULL OR x.v>0")
        truth = lambda a,b: (a["v"] is not None and a["v"]==b["v"], a["year"]==b["y"],
                              a["v"] is None or a["v"]>0)
        reference = {s:Counter((i,j,b["id"]) for i,a in enumerate(facts.to_pylist())
                               for j,b in enumerate(targets.to_pylist())
                               if all(p for k,p in enumerate(truth(a,b)) if s>>k & 1)) for s in range(8)}
        for plan in ("P4","P5","P6","P8"):
            check = verify_predicates(x,targets,spec,atoms,range(8),target_id="id",force=plan)
            for s, result in check.result.items():
                assert result.groups.count==3 and bag(result)==reference[s]
                assert result.total==sum(reference[s].values())
                assert len(result.occurrence_counts())==5


def test_unsafe_order_state_falls_back_to_occurrences(con):
    with ColumnarIndex(dict(a=[1,1]),con=con) as x:
        spec=SignatureSpec(("a",),row_state=True)
        g=group_facts(x,spec)
        assert not g.compressed and g.count==2
        check=verify_predicates(x,pa.table({"a":[1]}),spec,["x.a=y.a"],[1])
        assert not check.plan.startswith("P3") and check.result[1].total==2


def test_context_changes_the_signature(con):
    with ColumnarIndex(dict(a=[1,1,1],zone=[1,2,1]),con=con) as x:
        spec=SignatureSpec(("a",),context=("zone",))
        groups=group_facts(x,spec)
        assert groups.position_to_group.tolist()==[0,1,0] and groups.weights.tolist()==[2,1]


def test_signature_stats_and_exact_linear_restore(con):
    facts=dict(k=[1,1,2],amt=[Decimal("1.10"),Decimal("3.20"),Decimal("4.00")])
    targets=pa.table(dict(k=[1,1,2],a=[2,3,4],b=[1,0,1]))
    with ColumnarIndex(facts,con=con) as x:
        spec=SignatureSpec(("k",),measures=("amt",))
        g=group_facts(x,spec)
        with Replay(con,g,targets) as replay:
            m=replay.match("x.k=y.k")
            value=g.linear_sum(con,m,targets,"amt","a","b")
            assert value==Decimal("40.50") and g.table["__count_amt"].to_pylist()==[2,1]


def test_null_nonnull_measure_statistics(con):
    with ColumnarIndex(dict(k=[1,1,2],qty=[None,2,None]),con=con) as x:
        g=group_facts(x,SignatureSpec(("k",),measures=("qty",)))
        assert g.table["__count_qty"].to_pylist()==[1,0] and g.table["__sum_qty"].to_pylist()==[2,None]


def test_per_row_round_not_folded(con):
    with ColumnarIndex(dict(k=[1,1],amt=[Decimal("0.005")]*2),con=con) as x:
        g=group_facts(x,SignatureSpec(("k",),measures=("amt",),reductions=("ROUND",)))
        assert g.compressed and "__sum_amt" not in g.table.column_names
        assert con.execute(f"SELECT sum(round(amt,2)),round(sum(amt),2) FROM {x.table}").fetchall()==[(Decimal(".02"),Decimal(".01"))]
        with pytest.raises(ValueError,match="nonlinear"):
            g.linear_sum(con,None,None,None,None,None)


def test_float_aggregation_needs_explicit_rule(con):
    with ColumnarIndex(dict(k=[1,1],v=[.1,.2]),con=con) as x:
        with pytest.raises(TypeError):
            group_facts(x,SignatureSpec(("k",),measures=("v",)))


def test_safe_wildcard_blocking(con):
    with ColumnarIndex(dict(k=[1,1,2]),con=con) as x:
        atoms=("x.k=y.k","y.k IS NULL OR x.k=y.k")
        v=verify_predicates(x,pa.table({"k":[1,None]}),SignatureSpec(("k",)),atoms,[1,2])
        assert v.result[1].histogram=={0:1,1:2}
        assert v.result[2].histogram=={1:1,2:2}


def test_semantics_of_empty_and_null_collections(con):
    targets=pa.table({"items":[[],None,[2],[1,2]]})
    with ColumnarIndex(dict(x=[1,2]),con=con) as x:
        atoms=("list_contains(y.items,x.x)", "len(y.items)=0 OR list_contains(y.items,x.x)",
               "y.items IS NULL OR list_contains(y.items,x.x)")
        v=verify_predicates(x,targets,SignatureSpec(("x",)),atoms,[1,2,4])
        assert [v.result[i].total for i in (1,2,4)]==[3,5,5]
        assert set(v.result[2].pairs["__tid"].to_pylist())!=set(v.result[4].pairs["__tid"].to_pylist())


def test_interval_boundaries(con):
    targets=pa.table(dict(lo=[1],hi=[3]))
    with ColumnarIndex(dict(x=[1,2,3,None]),con=con) as x:
        atoms=("x.x>=y.lo","x.x>y.lo","x.x<=y.hi","x.x<y.hi")
        v=verify_predicates(x,targets,SignatureSpec(("x",)),atoms,[5,9,6,10])
        assert [v.result[k].occurrence_counts().tolist() for k in (5,9,6,10)]==[
            [1,1,1,0],[1,1,0,0],[0,1,1,0],[0,1,0,0]]


def test_empty_target_domain(con):
    with ColumnarIndex(dict(x=[1,1]),con=con) as x:
        y=pa.table({"x":pa.array([],type=pa.int64())})
        for plan in ("P4","P5","P6","P8"):
            v=verify_predicates(x,y,SignatureSpec(("x",)),["x.x=y.x"],[1],force=plan)
            assert v.result[1].histogram=={0:2}


def test_scope_a_required_only_non_null():
    data=pa.table({"a":[1,1,None,None],"b":[2,None,None,2]})
    applies,partial=fk_domain(data,("a","b"))
    assert not partial.any() and applies.tolist()==[True,False,False,False]
    assert evaluate(Obligation("A",upper=1),[1,0,0,0],applies=applies).status=="PASS"
    _,partial=fk_domain(data,("a","b"),match="FULL")
    assert partial.tolist()==[False,True,False,True]


def test_scope_a_incomplete_target():
    o=Obligation("A",target=Completeness.SAMPLE)
    assert evaluate(o,[0]).status=="UNOBSERVABLE"
    assert evaluate(replace(o,closed_world=True),[0]).status=="VIOLATION"


def test_scope_a_wrong_cardinality():
    o=Obligation("A",upper=1)
    assert evaluate(o,[1,2,3]).position==1
    assert evaluate(o,[]).status=="UNOBSERVABLE"


def test_scope_b_partial_local_refutation():
    o=Obligation("B",upper=1,target=Completeness.SAMPLE)
    assert evaluate(o,[2]).status=="VIOLATION"
    assert evaluate(replace(o,reliable=False),[2]).status=="UNOBSERVABLE"


def test_optional_vs_required():
    assert evaluate(Obligation("B",upper=1),[0,1]).status=="PASS"
    assert evaluate(Obligation("A"),[0,1]).status=="VIOLATION"


def test_conditional_participation():
    o=Obligation("B",lower=1,upper=2)
    assert evaluate(o,[0,2,5],applies=[False,True,False]).status=="PASS"
    assert evaluate(o,[0,3,0],applies=[False,True,False]).observed==3


def test_left_preservation_not_participation():
    matches=np.array([0,2,0])
    assert evaluate(Obligation("B",lower=1),np.maximum(1,matches)).status=="PASS"
    assert evaluate(Obligation("A"),matches).status=="VIOLATION"


def test_independent_coverage_obligation():
    o=Obligation("C",epsilon=Fraction(1,4))
    assert evaluate(o,[0,0,0,1],reference=[1,1,0,1]).loss==Fraction(1,4)
    assert evaluate(o,[0,0,0,1]).loss is None
    assert evaluate(o,[0],applies=[False],reference=[1]).loss is None


def test_same_count_different_occurrence():
    a=pa.table({"__rid":[1,1],"__tid":[2,3],"__target_id":["a","a"]})
    b=a.set_column(1,"__tid",pa.array([2,4]))
    o=Obligation("D")
    assert evaluate(o,[0,2],actual=a,reference=a).status=="PASS"
    assert evaluate(o,[0,2],actual=b,reference=a).status=="VIOLATION"


def test_business_identity_mismatch():
    a=pa.table({"__rid":[0,0],"__tid":[2,3],"__target_id":["a","b"]})
    b=a.set_column(2,"__target_id",pa.array(["a","a"]))
    assert evaluate(Obligation("D"),[2],actual=b,reference=a).position==0


def test_duplicate_target_occurrence_not_distinct():
    a=pa.table({"__rid":[0,0],"__tid":[2,2]})
    assert evaluate(Obligation("D"),[1],actual=a.slice(0,1),reference=a).status=="VIOLATION"


def test_no_free_coverage_incentive():
    assert evaluate(Obligation("E"),[0,0,8]).status=="OBSERVED"
    assert evaluate(Obligation("E"),[0,0,8]).loss is None


def test_cost_and_tie_break():
    assert choose_plan("UCC")=="P1" and choose_plan("EQUALITY")=="P2"
    costs=Costs(10000,1,8,256,157,tuple(range(256)),10000,restore=False)
    assert choose_plan("PREDICATE",costs)=="P6"
    assert choose_plan("PREDICATE",replace(costs,H=1))=="P5"
    assert choose_plan("PREDICATE",replace(costs,shared=False))=="P8"
    assert choose_plan("PREDICATE",replace(costs,interval_pairs=1,targets=10,shared=False))=="P7"
    assert choose_plan("PREDICATE",Costs(0,0,2,0,0,(0,),0))=="P4"


def test_oom_fallback_and_unknown(monkeypatch,con):
    original=dispatch._execute
    def fail_fast(plan,*args):
        if plan!="P8":
            raise MemoryError()
        return original(plan,*args)
    with ColumnarIndex(dict(x=list(range(9))),con=con) as x:
        y=pa.table(dict(x=list(range(9))))
        args=x,y,SignatureSpec(("x",)),["x.x>=y.x"],[1]
        monkeypatch.setattr(dispatch,"_execute",fail_fast)
        checked=verify_predicates(*args)
        assert checked.plan.endswith("P8") and checked.attempts[0]=="P4"
        monkeypatch.setattr(dispatch,"_execute",lambda *args:(_ for _ in ()).throw(TimeoutError()))
        assert verify_predicates(*args).status=="UNKNOWN"


def test_logic_errors_propagate(con):
    with pytest.raises(duckdb.BinderException):
        adaptive_witness_verify("REPLAY",con,"SELECT nonexistent")


def test_dependency_checks_and_lazy_cache():
    log=[]
    def run(h):
        log.append(h["a"])
        return Verification("PASS","P8")
    checks = [Check("source",("a",),("s",),run,active=lambda h:False),
              Check("use",("b",),("s",),run,dependencies=("source",))]
    engine = AdaptiveWitnessVerify(checks)
    assert engine.scopes==[("a",),("a","b")]
    for b in (1,2,2):
        assert engine(dict(a=1,b=b)) is None
    assert log==[1,1,1]


def test_verified_solve_integrates_actual_fanout(con):
    ds=dict(join=("pair","single"),active=("OFF","ON"))
    fs=[Factor(("active",),{("ON",):score(d=1),("OFF",):ZERO}),
        Factor(("join",),{("single",):score(s=1),("pair",):ZERO})]
    with ColumnarIndex({"x":[1],"region":[2]},con=con) as l,ColumnarIndex(
        {"x":[1,1],"region":[1,2]},con=con
    ) as r:
        def fails(h):
            keys=["x"] if h["join"]=="single" else ["x","region"]
            return h["active"]=="ON" and adaptive_witness_verify("IND",l,r,keys,keys).result.multi>0
        def check(h):
            if not fails(h):
                return Verification("PASS","P2")
            return Verification("VIOLATION","P2",counterexample(
                "AT_MOST_ONE","v1",("left:0","right:0","right:1"),1,2,"replay",h.items(),replay=fails))
        engine=AdaptiveWitnessVerify([Check("join",tuple(ds),("scope",),check)])
        result=witness_cegis(ds,fs,engine)
        assert result.status==Status.OPTIMAL_VERIFIED and result.assignment==dict(active="ON",join="pair")
        assert result.clauses[0].minimal and result.backbone["join"]==Backbone.DETERMINED
