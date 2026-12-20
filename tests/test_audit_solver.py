"""Audit Gate 1 regressions for the search and shared verification paths."""
from dataclasses import dataclass

import numpy as np
import pyarrow as pa
import pytest

from witnessgraph.ir import Backbone
from witnessgraph.solver.cegis import WitnessCEGIS, Status
from witnessgraph.solver.factors import ZERO, Factor, score, coding_gain, structure_bits
from witnessgraph.solver.search import Search
from witnessgraph.verify import dispatch
from witnessgraph.verify.conflicts import counterexample, minimize_support
from witnessgraph.verify.dispatch import AdaptiveWitnessVerify, Check, Verification, verify_predicates
from witnessgraph.verify.indexes import ColumnarIndex
from witnessgraph.verify.replay import Replay, Obligation, evaluate
from witnessgraph.verify.signatures import SignatureSpec, group_facts, MatchResult


def test_verified_assignment_survives_slow_verifier(monkeypatch):
    clock = iter([0,5])
    monkeypatch.setattr("witnessgraph.solver.cegis.monotonic",lambda:next(clock))
    solver = WitnessCEGIS({"a":[1]},separate=lambda _:None,seconds=1)
    assert solver.solve().status == Status.OPTIMAL_VERIFIED


def test_reverse_charges_only_active_components(monkeypatch):
    times = iter([0,0,1,3,4,4])
    monkeypatch.setattr("witnessgraph.solver.cegis.monotonic",lambda:next(times))
    solver = WitnessCEGIS({"a":(0,1),"b":(0,1)},separate=lambda _:None,seconds=1)
    result = solver.solve()
    assert result.backbone == dict.fromkeys(("a","b"),Backbone.UNDERDETERMINED)
    a,b = solver.search.budgets.values()
    assert a.elapsed > 1 > b.elapsed


def test_reverse_floor_subtracts_unconditioned_tier_one():
    f = Factor(("a",),{(0,):score(s=1),(1,):score(utility=99)})
    g = Factor(("z",),{(0,):score(d=8)})
    search = Search({"a":(0,1),"z":(0,)},[f,g])
    best = search.maximize()
    used = search.budgets[1].nodes
    assert search.maximize(exclude=("a",0),lower=best[0][:4]) is None
    assert search.budgets[1].nodes == used+1
    assert search.maximize(exclude=("a",0),lower=(8,0,0,0))[1]["a"]==1


def test_conditional_timeout_and_stale_cache():
    solver = WitnessCEGIS({"a":(1,2)},nodes=0)
    assert solver.conditional("a",()).state == Backbone.UNKNOWN
    search = Search({"a":(0,1),"b":(0,1)},[])
    search.maximize()
    search.learn((("a",0),))
    assert search.memo and all(k[0]==2 for k in search.memo)


def test_minimize_excludes_soft_factors_and_preserves_trial():
    domains = {"a":(0,1),"b":tuple(range(1000))}
    scores = Factor(("a","b"),{(a,b):ZERO for a in domains["a"] for b in domains["b"]})
    saved = []
    def replay(h):
        saved.append(h)
        return True
    v = counterexample("check","scope",("x",),0,1,"p",[("a",1)],replay=replay,certified=True)
    out = minimize_support(v,dict(a=1,b=17),domains,[scores],completions=1)
    assert not out.forbidden and saved == [dict(a=0,b=17)]


def test_mdl_powers_and_ignored_fields():
    @dataclass
    class Node:
        id: str
        op: str
    assert coding_gain(8,2,[(4,0)])==11
    assert structure_bits(Node("n","SCAN"))==structure_bits({"op":"SCAN"})
    with pytest.raises(ValueError):
        coding_gain(2,1,[(2,3)])


def test_failure_chain_does_not_evaluate_successors():
    bad = Verification("VIOLATION","P2","a")
    check = lambda _:pytest.fail("evaluated a dependent of a failed obligation")
    engine = AdaptiveWitnessVerify([Check("x",(),(),lambda _:bad),Check("y",(),(),check,("x",)),
                                    Check("z",(),(),check,("y",))])
    for _ in range(2):
        assert engine({}).items==("a",)


def test_cached_pairs_and_counts_only(monkeypatch):
    original = dispatch._mask_data
    calls = []
    def scan(*args):
        calls.append(1)
        return original(*args)
    monkeypatch.setattr(dispatch,"_mask_data",scan)
    with ColumnarIndex({"v":[1,2,2]}) as idx:
        result = verify_predicates(idx,pa.table({"k":[1,2]}),SignatureSpec(()),["x.v=y.k"],[0,1],
                                   force="P5",restore=False)
        assert len(calls)==1 and result.result[1].pairs is None
        assert result.result[1].histogram=={1:3}
        with pytest.raises(ValueError,match="counts-only"):
            result.result[1].restore()


def test_bitmap_flat_and_nested_bindings():
    with ColumnarIndex({"v":range(65)}) as idx:
        g = group_facts(idx,SignatureSpec(("v",)))
        y = pa.table({"v":[1]})
        with Replay(idx.con,g,y) as a:
            with Replay(idx.con,g,y) as b:
                assert a.x!=b.x and a.blocking_stats("TRUE")== (65,2)
            assert a.blocking_stats("x.v=y.v")== (1,1)


def test_reversed_interval_escaped_columns_with_equality():
    atoms = ('y."b""1" <= x."v""x"','y.hi > x."v""x"','x.k = y.k','x."v""x">1')
    y = pa.table({'b"1':[1,1],"hi":[4,2],"k":[1,2]})
    with ColumnarIndex({'v"x':[1,2,3],"k":[1,1,2]}) as idx:
        args = idx,y,SignatureSpec(()),atoms,[7,15]
        a = verify_predicates(*args,force="P7").result
        b = verify_predicates(*args,force="P8",shared=False).result
        for subset in a:
            np.testing.assert_array_equal(a[subset].occurrence_counts(),b[subset].occurrence_counts())


def test_tier_d_promotes_integer_width_and_exact_weights():
    a = pa.table({"__rid":pa.array([0],type=pa.int32()),"__tid":[1]})
    b = pa.table({"__rid":[0],"__tid":[1]})
    assert evaluate(Obligation("D"),[1],actual=a,reference=b).status=="PASS"
    with ColumnarIndex({"v":[1,2]}) as idx:
        g = group_facts(idx,SignatureSpec(("v",)))
        g.weights = np.array([2**53,1])
        result = MatchResult.build(g,None,"P5",np.array([0,0]))
        assert result.histogram=={0:2**53+1}
