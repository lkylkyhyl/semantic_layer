"""Independent exhaustive differential oracles adapted from the frozen small-instance protocol."""
from itertools import product
from random import Random
from fractions import Fraction
import pytest

from witnessgraph.ir import Backbone
from witnessgraph.solver.cegis import Status, WitnessCEGIS, witness_cegis
from witnessgraph.solver.factors import (ZERO, Factor, cardinality_utilities, cardinality_factor,
    coding_gain, coverage_loss, dependency, joint_mdl, mdl_gain, score, structure_bits)
from witnessgraph.verify.conflicts import counterexample, minimize_support, Violations
from witnessgraph.verify.dispatch import Verification


def instance(seed):
    rng=Random(seed)
    domains=[range(3)]+[range(2)]*5
    ds=dict(enumerate(domains))
    def clause():
        return tuple((i,rng.choice(ds[i])) for i in sorted(rng.sample(range(6),rng.randrange(1,4))))
    def holds(a,c):
        return all(a[i]==v for i,v in c)
    static, latent = [clause() for _ in range(2)], [clause() for _ in range(7)]
    evidence=[[clause() for _ in range(3)] for _ in range(3)]
    def u(a):
        return tuple(sum(holds(a,c) for c in family) for family in evidence)+(0,a[0],-sum(a))
    valid=[a for a in product(*domains) if not any(holds(a,c) for c in static+latent)]
    def table(c,index=None):
        ks=tuple(i for i,v in c)
        rows={}
        for vs in product(*(ds[i] for i in ks)):
            yes=holds(dict(zip(ks,vs)),c)
            if index is None and yes:
                continue
            v=list(ZERO)
            if index is not None:
                v[index]=int(yes)
            rows[vs]=tuple(v)
        return Factor(ks,rows)
    fs=[table(f) for f in static]
    fs.extend(table(f,j) for j,items in enumerate(evidence) for f in items)
    fs.extend(Factor((i,),{(v,):score(utility=v if i==0 else 0,mdl=-v) for v in ds[i]}) for i in ds)
    def separate(a):
        return next((f for f in latent if holds(a,f)),None)
    scopes=[tuple(i for i,_ in f) for f in latent]
    solver = WitnessCEGIS(ds,fs,separate,scopes,limit=3)
    return ds, solver, u, valid


@pytest.mark.parametrize("seed",range(128))
def test_solver_all_assignments(seed):
    ds,solver,u,valid = instance(seed)
    res=solver.solve()
    if not valid:
        assert res.status == Status.INFEASIBLE_PROVED
        return
    h = max(valid,key=u)
    assert res.status == Status.OPTIMAL_VERIFIED
    assert res.score == u(h) and tuple(res.assignment.values()) == h
    assert res.calls == 1+len(ds)+res.rejected
    for cut in res.cuts:
        assert not any(all(a[i]==v for i,v in cut) for a in valid)
    for i in ds:
        alt = [a for a in valid if a[i]!=h[i] and u(a)[:4] == u(h)[:4]]
        if alt:
            assert res.backbone[i] == Backbone.UNDERDETERMINED
            assert tuple(res.alternatives[i].values()) == max(alt,key=u)
        else:
            assert res.backbone[i] == Backbone.DETERMINED


def test_reverse_cuts():
    count=0
    for seed in range(128):
        ds,s,u,valid=instance(seed)
        if not valid:
            continue
        s.verified()
        n=len(s.cuts)
        s.solve()
        count+=len(s.cuts)>n
    assert count==29


def test_hub_conditioned():
    ds={"hub":range(3)}|{f"leaf{i}":range(2) for i in range(25)}
    fs=[Factor(("hub",i),{(a,b):score(s=int(a==2 and b==1))
             for a in range(3) for b in range(2)}) for i in ds if i!="hub"]
    result=witness_cegis(ds,fs,limit=24)
    assert result.score[2]==25 and result.assignment["hub"]==2
    assert all(v==Backbone.DETERMINED for v in result.backbone.values())
    assert result.components[0]["hubs"] and result.components[0]["splits"] and result.components[0]["memo_hits"]
    assert witness_cegis(ds,fs,nodes=0).status==Status.UNKNOWN_BUDGET


def test_singleton_interface():
    ds = {"hub":[1]} | {f"x{i}":range(2) for i in range(10)}
    links = [("hub",k) for k in ds if k!="hub"]
    r = witness_cegis(ds,scopes=links)
    assert r.components[0]["splits"] > 0 and r.components[0]["hubs"]==0


def test_timeout_never_unsat():
    ds = {"x":[0,1]}
    assert witness_cegis(ds,seconds=0).status == Status.UNKNOWN_BUDGET
    r = witness_cegis(ds,separate=lambda h: Verification("UNKNOWN","") if h["x"] else None)
    assert r.backbone["x"] == Backbone.UNKNOWN and not r.cuts
    def unknown(h):
        raise TimeoutError
    assert witness_cegis(ds,separate=unknown).status == Status.UNKNOWN_VERIFIER


def test_tier_two_is_not_identification():
    r = witness_cegis({"x":[0,1]},[Factor(("x",),{(0,):ZERO,(1,):score(utility=100)})])
    assert r.assignment=={"x":1} and r.alternatives["x"] == {"x":0}


def test_exact_fraction_precision():
    ds = {"a":[0,1]}
    f = Factor(("a",),{(v,):score(loss=Fraction(10**25-v,10**25)) for v in ds["a"]})
    r = witness_cegis(ds,[f])
    assert r.assignment["a"] == 1 and r.backbone["a"] == Backbone.DETERMINED


def test_multiple_separators_and_unit_propagation():
    def oracle(h):
        return Violations((((0,0),),((1,0),))) if not any(h.values()) else None
    r = witness_cegis({0:[0,1],1:[0,1]},separate=oracle)
    assert r.rejected==1 and len(r.cuts)==2 and r.assignment=={0:1,1:1}
    assert sum(c["propagated"] for c in r.components) >= 2


def test_nonseparating_cut_fails_loudly():
    with pytest.raises(ValueError):
        witness_cegis({"x":[0,1]},separate=lambda h:(("x",1),))


def test_global_minimize_branch_condition():
    ds = {i:(0,1) for i in range(4)}
    h = dict.fromkeys(ds,1)
    violation = lambda x: x[0] and x[2]
    w=counterexample("unique","s",("a","b"),"1","2","plan",[(2,1),(3,1)],certified=True,
                     replay=violation,condition=((0,1),))
    cut=minimize_support(w,h,ds)
    assert cut.minimal and cut.forbidden==((0,1),(2,1))
    legal=[a for a in product(*ds.values()) if not violation(a)]
    assert not any(all(a[i]==v for i,v in cut.forbidden) for a in legal)
    for lit in cut.forbidden:
        assert any(all(a[i]==v for i,v in cut.forbidden if (i,v)!=lit) for a in legal)
    incomplete=minimize_support(w,h,ds,completions=0)
    assert not incomplete.minimal and len(incomplete.forbidden)==3


def test_unknown_dependency_uses_full_assignment():
    d = {"x":[0,1],"y":[0,1]}
    w = counterexample("check","s",("x",),"pass","fail","p",(("x",0),))
    r = witness_cegis(d,separate=lambda h:w if h=={"x":0,"y":0} else None)
    assert r.cuts==((("x",0),("y",0)),)
    assert r.assignment == {"x":0,"y":1} and all(v==Backbone.UNDERDETERMINED for v in r.backbone.values())


def test_conditional_owner():
    ds={"parent":("OFF","ON"),"z":("OFF","a")}
    s = WitnessCEGIS(ds,[dependency(ds,"z","parent",owned=True)])
    r = s.solve()
    assert r.backbone["z"] == Backbone.UNDERDETERMINED
    proof=s.conditional("z",(("parent","ON"),))
    assert proof.state==Backbone.DETERMINED and proof.condition


def test_centered_cardinality():
    assert cardinality_utilities()["NN"] == 0
    assert cardinality_utilities(["UU"]) == dict(UU=0, UN=Fraction(-1,4), NU=Fraction(-1,4),NN=Fraction(-1,4))
    assert cardinality_utilities(["UN","NU"])["UU"]==Fraction(-3,4)
    assert cardinality_factor("c",active="r").rows["OFF","OFF"]==ZERO
    with pytest.raises(ValueError):
        cardinality_utilities([])


def test_mdl_and_coverage():
    assert coverage_loss(8,5,10,Fraction(1,10))==Fraction(1,5)
    assert coverage_loss(3,0,0) is None
    assert coding_gain(10,2,[(3,1)]) == 20-4-4-2-3
    assert coding_gain(0,0,[(0,0)])==0
    added = [{"id":"x","op":"SCAN","source":0}]
    assert mdl_gain(0,0,[],added) == -8*len('[{"op":"SCAN","source":0}]')
    assert joint_mdl([({"a":1},{"x":added[0]}),({"b":2},{"x":added[0]})]) == 3-structure_bits(added)
    with pytest.raises(ValueError):
        joint_mdl([({"a":1},{}),({"a":1},{})])


def test_independent_components_keep_separate_reverse_budgets():
    ds = {str(i):(0,1) for i in range(100)}
    result = witness_cegis(ds,nodes=3)
    assert result.status==Status.OPTIMAL_VERIFIED
    assert all(v == Backbone.UNDERDETERMINED for v in result.backbone.values())
    assert all(log["nodes"]==3 for log in result.components)


def test_dynamic_component_merge_replaces_cached_solution():
    engine = WitnessCEGIS({i:(0,1) for i in range(4)})
    assert engine.verified()[1] == dict.fromkeys(range(4),0)
    engine.search.learn(((0,0),(2,0)))
    assert len(engine.search.parts) == 3 and engine.verified()[1] == {0:0,1:0,2:1,3:0}


def test_condition_is_kept_on_certified_slice_without_global_replay():
    vs = {"h":(0,1),"x":(0,1)}
    w = counterexample("u","rev",("a",),"1","2","p",(("x",0),),certified=True)
    engine = WitnessCEGIS(vs,separate=lambda h:w if h=={"h":1,"x":0} else None)
    engine.solve(pins=(("h",1),))
    assert engine.cuts == [(("h",1),("x",0))]
    assert engine.witnesses[0].support == engine.cuts[0]
    assert engine.solve().assignment == {"h":0,"x":0}


def test_cardinality_feasible_set_from_evidence():
    from witnessgraph.solver.factors import cardinality_states
    assert cardinality_states(declared=("U",None)) == ("UU","UN")
    assert cardinality_states(duplicates=(True,False)) == ("NU","NN")
    assert cardinality_states(snapshot="UU") == ("UU",)
    with pytest.raises(ValueError,match="contradiction"):
        cardinality_states(declared=(None,"U"),duplicates=(False,True))


def test_deduplicated_evidence_has_one_reward():
    from witnessgraph.evidence.scopes import observation
    from witnessgraph.ir import Completeness as C, ObservationScope as S, EvidenceState as E
    from witnessgraph.solver.factors import evidence_factors
    ds = {"a":("ON","OFF")}
    item = observation(claim="fact",root="source",anchors=["x"],test="UCC",scope=S.LOGICAL,
                       completeness=C.COMPLETE,scope_hash="rev",state=E.VERIFIED_INSTANCE)
    factors = evidence_factors(ds,[(item,"I",("a",),lambda a:a=="ON")]*10)
    result = witness_cegis(ds,factors)
    assert result.score == score(i=1) and len(result.evidence)==1


def test_minimizer_cannot_promote_timeout():
    def replay(h):
        raise TimeoutError
    w = counterexample("u","rev",("a",),"1","2","p",(("x",1),),certified=True,replay=replay)
    c = minimize_support(w,{"x":1},{"x":(0,1)})
    assert not c.minimal and c.forbidden == (("x",1),)


def test_static_theory_proves_literal_redundant():
    d = {"x":(0,1),"y":(0,1)}
    equality = Factor(("x","y"),{(0,0):ZERO,(1,1):ZERO})
    w = counterexample("u","rev",("a",),"1","2","p",(("x",1),("y",1)),certified=True,
                       replay=lambda a: a["x"]==a["y"]==1)
    c = minimize_support(w,{"x":1,"y":1},d,[equality])
    assert c.minimal and c.forbidden == (("y",1),)
