from collections import Counter, defaultdict
from fractions import Fraction
from random import Random

import duckdb
import numpy as np
import pyarrow as pa
import pytest

from witnessgraph.verify.indexes import ColumnarIndex, IndexCache, IndexKey
from witnessgraph.verify.structural import (NON_NULL_SUPPORT, STRICT_NULL, difference_sets,
    equality_join, fd, minimal_ucc, minimal_uccs, ucc)


@pytest.fixture(scope="module")
def con():
    db = duckdb.connect(config={"threads":4})
    yield db
    db.close()


@pytest.mark.parametrize("seed",range(32))
def test_random_pli_tuple_join_sql(seed,con):
    rng=Random(seed)
    def sample(n):
        return {"a":pa.array([rng.choice([None,1,2,3]) for _ in range(n)],type=pa.int32()),
                "b":pa.array([rng.choice([None,"","0","001","1","2:3"]) for _ in range(n)],type=pa.string())}
    with ColumnarIndex(sample(seed*3),con=con) as left,ColumnarIndex(sample(63-seed),con=con) as right:
        ref = defaultdict(set)
        for row in con.execute(f'SELECT a,b,{left.pos} FROM {left.table}').fetchall():
            ref[row[:2]].add(row[2])
        groups = left.pli(["a","b"]).groups.to_pylist()
        assert {(r["k0"],r["k1"]):set(r["positions"]) for r in groups} == ref
        j = equality_join(left,right,("a","b"),("a","b"))
        sql = f"""SELECT x.{left.pos},count(y.{right.pos}) FROM {left.table} x
            LEFT JOIN {right.table} y ON x.a=y.a AND x.b=y.b GROUP BY 1"""
        hist = Counter(k for _,k in con.execute(sql).fetchall())
        assert hist == j.histogram
        assert j.pairs == con.execute(f"SELECT count(*) FROM {left.table} JOIN {right.table} USING(a,b)").fetchall()[0][0]
        assert j.left_join == sum(max(1,k)*v for k,v in hist.items())
        assert j.multi == sum(v for k,v in hist.items() if k>1)
        assert j.zero == hist[0] and j.max_fanout == max(hist,default=0)
        sql = f"""WITH eligible AS (SELECT a,b FROM {left.table} WHERE a IS NOT NULL AND b IS NOT NULL)
            SELECT count(distinct (a,b)),count(*),
                   count(distinct (a,b)) FILTER (WHERE EXISTS(SELECT * FROM {right.table} r WHERE r.a=e.a AND r.b=e.b)),
                   count(*) FILTER (WHERE EXISTS(SELECT * FROM {right.table} r WHERE r.a=e.a AND r.b=e.b))
            FROM eligible e"""
        d,n,k,r = con.execute(sql).fetchall()[0]
        assert j.ind_key == (Fraction(k,d) if d else None) and j.ind_row == (Fraction(r,n) if n else None)


def test_pk_and_unique_null_distinct(con):
    with ColumnarIndex({"k":[1,None,None]},con=con) as idx:
        assert not ucc(idx,["k"]) and ucc(idx,["k"],primary=False)
        assert idx.frequencies(["k"]).nulls==2


def test_empty_export_is_unobservable(con):
    with ColumnarIndex({"k":pa.array([],type=pa.int32())},con=con) as idx:
        assert not ucc(idx,["k"])
        j=equality_join(idx,idx,["k"],["k"])
        assert j.ind_key is None and j.ind_row is None and j.max_fanout == 0
        assert fd(idx,["k"],"k")[STRICT_NULL].epsilon is None


def test_all_null_key(con):
    with ColumnarIndex({"k":[None,None]},con=con) as idx:
        j=equality_join(idx,idx,["k"],["k"])
        assert j.zero==2 and j.ind_key is None and j.ind_row is None


def test_naive_single_ind_is_misleading(con):
    with ColumnarIndex(dict(a=[1,2],b=[2,1]),con=con) as l,ColumnarIndex(dict(x=[1,2],y=[1,2]),con=con) as r:
        assert equality_join(l,r,["a"],["x"]).ind_key==1
        assert equality_join(l,r,["b"],["y"]).ind_key==1
        assert equality_join(l,r,["a","b"],["x","y"]).ind_key==0


def test_weighted_ind_excludes_nulls(con):
    with ColumnarIndex(dict(x=[1,1,2,None]),con=con) as l, ColumnarIndex(dict(x=[1]),con=con) as r:
        j=equality_join(l,r,["x"],["x"])
        assert j.ind_key==Fraction(1,2) and j.ind_row==Fraction(2,3) and j.zero==2


def test_typed_composite_collision(con):
    t=ColumnarIndex({"a":["a|b","a"],"b":["c","b|c"]},con=con)
    assert ucc(t,["a","b"]) and equality_join(t,t,["a","b"],["a","b"]).pairs==2
    t.close()


def test_minimality_including_last_component(con):
    with ColumnarIndex({"a":[1,1,2,2],"b":[1,2,1,2],"c":[0,0,0,0]},con=con) as idx:
        assert not minimal_ucc(idx,("a","b","c"))
        assert list(minimal_uccs(idx))==[("a","b")]
        assert minimal_ucc(idx,["a","b"])


def test_minimal_width_four_declared(con):
    with ColumnarIndex({str(j):[(i>>j)&1 for i in range(16)] for j in range(4)},con=con) as idx:
        assert minimal_ucc(idx,["0","1","2","3"])
        assert not list(minimal_uccs(idx))


def test_dictionary_not_cross_source(con):
    with ColumnarIndex({"x":["007","7",""]},con=con) as a,ColumnarIndex({"x":["7","007",None]},con=con) as b:
        assert a.column("x").codes.to_pylist()==[0,1,2] and b.column("x").codes.to_pylist()==[0,1,None]
        assert equality_join(a,b,["x"],["x"]).histogram=={0:1,1:2}
        with ColumnarIndex({"x":[7]},con=con) as c:
            with pytest.raises(TypeError):
                equality_join(a,c,["x"],["x"])


def test_nan_list_null_missing(con):
    missing=pa.array([False,False,False,True])
    with ColumnarIndex(dict(n=[1.,np.nan,None,np.nan],v=[[],None,[1],None]),missing={"v":missing},con=con) as idx:
        assert idx.column("n").null_bitmap.to_pylist()==[False,False,True,False]
        assert idx.column("v").null_bitmap.to_pylist()==[False,True,False,False]
        assert idx.pli(["n"]).groups.num_rows==3 and idx.pli(["v"]).groups.num_rows==4
        assert equality_join(idx,idx,["v"],["v"]).pairs==2


def test_large_fanout_no_pair_materialization(con):
    with ColumnarIndex({"k":np.zeros(120000,dtype=np.int32)},con=con) as t:
        result = equality_join(t,t,("k",),("k",))
        assert result.pairs==14_400_000_000 and result.histogram=={120000:120000}
        assert t.frequencies(["k"]) is t.frequencies(["k"])


def test_fd_deletion_not_pair_fraction(con):
    with ColumnarIndex(dict(x=[1,1,1,2,2,3],a=["a","b","a","b","c","d"]),con=con) as idx:
        f=fd(idx,["x"],"a")[STRICT_NULL]
        assert f.errors==2 and f.epsilon==Fraction(2,6)
        assert f.repeat_support==Fraction(5,6) and f.repeated_groups==2
        assert difference_sets(idx,["x"],dependent="a")==[{"a"},{"a"}]


def test_fd_nonnull_support(con):
    with ColumnarIndex(dict(x=[None,None,2,2,3],a=[1,2,None,9,7]),con=con) as idx:
        strict,observed=fd(idx,["x"],"a").values()
        assert strict.epsilon==Fraction(2,5) and observed.epsilon==0
        assert observed.nonnull_support==Fraction(2,5) and observed.repeated_groups==0


def test_fd_near_unique_no_support(con):
    with ColumnarIndex(dict(x=list(range(100)),a=[0]*100),con=con) as idx:
        observed=fd(idx,["x"],"a")[NON_NULL_SUPPORT]
        assert observed.epsilon==0 and not observed.weak_candidate


def test_approx_fd_threshold_weak_only(con):
    with ColumnarIndex(dict(x=[0]*10+[1]*10,a=[0]*9+[1]*11),con=con) as idx:
        observed=fd(idx,["x"],"a")[NON_NULL_SUPPORT]
        assert observed.epsilon==Fraction(1,20) and observed.weak_candidate


def test_index_revision_cache(con):
    key=IndexKey("a","b","c","v","e")
    cache=IndexCache(con)
    first=cache.get(key,lambda:pa.table({"x":[1]}))
    assert cache.get(key,lambda:pytest.fail("rescan")) is first
    cache.invalidate({"v"})
    assert cache.get(key,lambda:pa.table({"x":[2]})) is not first


def test_missing_dependent_is_not_null_in_fd(con):
    missing = {"a":pa.array([False,True,False])}
    with ColumnarIndex(dict(k=[1,1,2],a=[None,None,"x"]),missing=missing,con=con) as idx:
        assert fd(idx,["k"],"a")[STRICT_NULL].errors == 1
        assert fd(idx,["k"],"a")[NON_NULL_SUPPORT].nonnull_rows == 1
        assert difference_sets(idx,["k"],dependent="a") == [{"a"}]


def test_missing_key_and_explicit_null_are_independent(con):
    missing = {"k":pa.array([True,False,False])}
    with ColumnarIndex(dict(k=[None,None,1],a=["a","b","c"]),missing=missing,con=con) as idx:
        assert fd(idx,["k"],"a")[STRICT_NULL].groups == 3
        assert not difference_sets(idx,["k"])
        assert idx.frequencies(["k"]).nulls == 2


def test_dictionary_domain_lookup_uses_local_codes(con):
    col = pa.array(["zz","a","zz"]).dictionary_encode()
    with ColumnarIndex({"v":col},con=con) as idx:
        domain = idx.value_domain("v")
        assert domain.lookup(pa.array(["a","zz","no"])).to_pylist()==[1,0,None]
        assert domain is idx.value_domain("v")
