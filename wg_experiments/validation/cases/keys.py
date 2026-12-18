"""P1/P2 and support-sensitive participation. All expectations are exact."""
from fractions import Fraction as F
from itertools import product
import pyarrow as pa
import pytest

from witnessgraph.candidates.keys import discover_keys, Context
from witnessgraph.ir import Completeness as C, EvidenceState as E
from witnessgraph.verify.replay import Obligation, evaluate, fk_domain
from witnessgraph.verify.structural import (difference_sets, equality_join, minimal_ucc, minimal_uccs, ucc)
from ..behavior import family
from .helpers import ix, pair

key = family("ucc_composite_ind")
participation = family("participation_left_join")


@key
def true_triple_needs_every_axis(_):
    a,b,c = zip(*product([1,2],repeat=3))
    with ix(a=a,b=b,c=c) as src:
        assert [set(k.columns) for k in discover_keys(src)]==[{"a","b","c"}]


@key
def two_incomparable_minimal_keys(_):
    with ix(a=[1,1,2,2],b=[1,2,1,2],c=[4,3,2,1]) as src:
        assert set(minimal_uccs(src))=={("a","b"),("c",)}


@key
def unique_superset_is_redundant(_):
    with ix(a=[1,2],b=[7,7]) as src:
        assert ucc(src,("a","b")) and not minimal_ucc(src,("a","b"))


@key
def primary_rejects_single_null(_):
    with ix(a=[1,None]) as src:
        assert not ucc(src,("a",)) and ucc(src,("a",),primary=False)


@key
def alternate_nulls_not_distinct(_):
    with ix(a=[None,None,1],b=[0,0,0]) as src:
        assert ucc(src,("a","b"),primary=False)
        assert not ucc(src,("a","b"),primary=False,nulls_distinct=False)


@key
def empty_is_never_observed_unique(_):
    with ix(id=pa.array([],type=pa.int64())) as src:
        k, = discover_keys(src,context=Context("f",C.SCHEMA_ONLY,"physical","schema"),
                           declared=[("PK",("id",),False)])
        assert k.valid is None and [e.state for e in k.evidence]==[E.DECLARED,E.UNOBSERVABLE]


@key
def foreign_tuple_not_marginal_membership(_):
    with pair(dict(a=[1,2],b=[2,1]),dict(a=[1,2],b=[1,2])) as (l,r):
        assert all(equality_join(l,r,[x],[x]).ind_row==1 for x in ("a","b"))
        assert equality_join(l,r,["a","b"],["a","b"]).ind_key==0


@key
def rare_orphan_key_is_not_rare_row(_):
    with pair(dict(k=[8,8,8,1]),dict(k=[1])) as (l,r):
        s = equality_join(l,r,["k"],["k"])
        assert (s.ind_row,s.ind_key)==(F(1,4),F(1,2))


@key
def full_partial_null_vs_all_null(_):
    a = pa.table(dict(k=[None,None,1],p=[None,1,2]))
    d,bad = fk_domain(a,("k","p"),"FULL")
    assert d.tolist()==[False,False,True] and bad.tolist()==[False,True,False]
    assert not fk_domain(a,("k","p"))[1].any()


@key
def mixed_typed_keys_need_normalization(_):
    with pair(dict(k=["01","1"]),dict(n=[1])) as (l,r), pytest.raises(TypeError):
        equality_join(l,r,["k"],["n"])


@key
def four_column_declaration_bypasses_inference_cap(_):
    a,b,c,d = zip(*product([1,2],repeat=4))
    with ix(a=a,b=b,c=c,d=d) as src:
        k, = discover_keys(src,declared=[("PK",tuple("abcd"),True)])
        assert k.valid and k.columns==tuple("abcd") and k.declared


@key
def identical_duplicate_occurrences_have_empty_difference(_):
    with ix(a=[1,1],b=["s","s"]) as src:
        assert difference_sets(src,["a"])==[frozenset()] and not discover_keys(src)


@key
def collision_witness_localizes_separator(_):
    with ix(a=[1,1,1],b=["s","s","t"],c=[2,3,2]) as src:
        assert difference_sets(src,["a"],dependent="b")==[{"b"}]


@key
def technical_position_not_business_key(_):
    with ix(__wg_row_id=[1,2,3],state=["open","open","closed"]) as src:
        assert not discover_keys(src)


@key
def sample_key_is_only_supported(_):
    with ix(k=[1,2,3]) as src:
        k, = discover_keys(src,context=Context("src",C.SAMPLE,"s"))
        assert k.evidence[0].state==E.SUPPORTED and not k.declared


@participation
def null_side_still_emits_one_left_row(_):
    with pair(dict(k=[1,2,None]),dict(k=[1,1,None])) as (l,r):
        s = equality_join(l,r,["k"],["k"])
        assert (s.left_join,s.pairs,s.nulls,s.zero,s.multi)==(4,2,1,2,1)


@participation
def empty_target_is_not_empty_domain(_):
    with pair(dict(k=[1,1,3]),dict(k=pa.array([],type=pa.int64()))) as (l,r):
        s = equality_join(l,r,["k"],["k"])
        assert s.histogram=={0:3} and s.ind_row==0 and s.left_join==3


@participation
def no_eligible_rows_is_unobservable(_):
    assert evaluate(Obligation("A"),[1,2],applies=[False,False]).status=="UNOBSERVABLE"


@participation
def total_participation_first_gap(_):
    fail = evaluate(Obligation("A"),[1,0,3,0])
    assert (fail.status,fail.position,fail.observed)==("VIOLATION",1,0)


@participation
def optional_target_is_functional(_):
    bound = Obligation("B",upper=1)
    assert evaluate(bound,[0,1]).status=="PASS" and evaluate(bound,[1,0,2]).position==2


@participation
def conditional_participation_uses_global_positions(_):
    fail = evaluate(Obligation("A",upper=1),[0,1,3],applies=[False,True,True])
    assert fail.position==2 and fail.observed==3


@participation
def open_target_cannot_disprove_lower_bound(_):
    assert evaluate(Obligation("A",target=C.SAMPLE),[0]).status=="UNOBSERVABLE"


@participation
def sample_fanout_still_refutes_upper_bound(_):
    fail = evaluate(Obligation("B",target=C.SAMPLE,upper=1),[0,2])
    assert fail.position==1 and fail.status=="VIOLATION"


@participation
def coverage_loss_discount_exact(_):
    loss = evaluate(Obligation("C",epsilon=F(1,12)),[1,0,0,1],reference=[1,1,1,1])
    assert loss.loss==F(5,12)


@participation
def identity_changes_despite_equal_counts(_):
    before = pa.table(dict(__rid=[0,1],__tid=[1,2],__target_id=["p","q"]))
    after = before.set_column(2,"__target_id",pa.array(["q","p"]))
    assert evaluate(Obligation("D"),[1,1],actual=after,reference=before).status=="VIOLATION"
