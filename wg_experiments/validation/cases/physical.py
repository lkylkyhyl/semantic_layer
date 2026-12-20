"""Non-vacuous FD support, repeated layouts, and version-aware occurrence identity."""
from fractions import Fraction as F

import pytest

from witnessgraph.recovery import recover
from witnessgraph.recovery.folding import (LogicalSourceView, PhysicalFileFamily, FamilyType as K,
                                           fold_families, canonical_events)
from witnessgraph.recovery.layouts import unpivot_group
from witnessgraph.solver.factors import joint_mdl
from witnessgraph.verify.structural import fd, STRICT_NULL, NON_NULL_SUPPORT
from ..behavior import family
from .helpers import files, ix, model, views

wide = family("approx_fd_wide")
versions = family("partition_version")


@wide
def unique_determinant_is_vacuous(_):
    with ix(k=range(10),y=[1,2]*5) as src:
        s = fd(src,["k"],"y")[STRICT_NULL]
        assert s.epsilon==0 and s.repeat_support==0 and not s.weak_candidate


@wide
def one_large_cluster_is_insufficient(_):
    with ix(k=[1]*10+[2],y=[5]*10+[6]) as src:
        s = fd(src,["k"],"y")[NON_NULL_SUPPORT]
        assert s.repeated_groups==1 and s.repeat_support==F(10,11) and not s.weak_candidate


@wide
def exact_error_boundary_is_inclusive(_):
    with ix(k=[1]*10+[2]*10,y=["x"]*9+["z"]+["y"]*10) as src:
        s = fd(src,["k"],"y")[STRICT_NULL]
        assert s.epsilon==F(1,20) and s.weak_candidate


@wide
def tied_modes_charge_all_minority_rows(_):
    with ix(k=[1]*4+[2]*4,y=list("xyxyabcc")) as src:
        s = fd(src,["k"],"y")[NON_NULL_SUPPORT]
        assert s.errors==4 and not s.weak_candidate


@wide
def null_as_value_changes_fd_policy(_):
    with ix(k=[1]*5+[2]*5,y=[1,1,None,1,None,2,2,2,2,2]) as src:
        s = fd(src,["k"],"y")
        assert s[STRICT_NULL].errors==2 and s[NON_NULL_SUPPORT].weak_candidate


@wide
def repeated_groups_below_support_threshold(_):
    keys = [1,1,2,2,*range(3,40)]
    with ix(k=keys,y=[k%2 for k in keys]) as src:
        s = fd(src,["k"],"y")[STRICT_NULL]
        assert s.repeat_support==F(4,41) and s.repeated_groups==2 and not s.weak_candidate


@wide
def flat_object_resists_spurious_split(p):
    result = model(p,users="id,label,score\n"+"\n".join(f"{i},person{i},{i%3}" for i in range(24)))
    assert not result.pool.relations[0].bundles


@wide
def repeated_dimension_earns_description_saving(p):
    text = "event_id,site_id,site_name,amount\n"+"\n".join(
        f"{i},{i%10},building{i%10},{i%7}" for i in range(600))
    result = model(p,events=text)
    bundles = result.pool.relations[0].bundles
    assert any(b.key==("site_id",) and b.attributes==("site_name",) and b.gain>0 for b in bundles)
    assert views(result,"ENTITY_PROJECTION")


@wide
def two_adjacent_role_templates(p):
    r = model(p,row="start_id,start_label,end_id,end_label\n1,x,2,y\n2,y,3,z\n1,x,3,z")
    v, = views(r,"SAME_ROW_RELATION")
    assert len(v.roles)==2 and len(set(k for _,k in v.roles))==2


@wide
def period_reshape_suppresses_identity_and_joins(p):
    r = model(p,annual="city,2018,2019,2020,2021\na,1,2,3,4\nb,5,6,7,8")
    rel, = r.pool.relations
    assert len(rel.suppressed)==4 and all(rel.suppressed.isdisjoint(k.columns) for k in rel.keys)
    v, = views(r,"UNPIVOT_PERIOD_GROUP")
    assert len(v.g)==len(rel.view.g)+1
    long = unpivot_group(rel.members[0],rel.layouts[0])
    assert long.num_rows==8
    assert long["period"].to_pylist()==[2018,2018,2019,2019,2020,2020,2021,2021]


@wide
def no_double_credit_for_shared_attribute(_):
    with pytest.raises(ValueError,match="double-counted"):
        joint_mdl([({"a":100},{}),({"a":200},{})])


def _logical(root,a,b,names=("log_1.csv","log_2.csv")):
    items = {k:"id,value\n"+v+"\n" for k,v in zip(names,(a,b))}
    tables = tuple(r.tables[0] for r in recover(files(root,items)).values())
    return LogicalSourceView(PhysicalFileFamily(tables,"log_*"))


@versions
def same_basename_different_parent(p):
    source = _logical(p,"1,a","2,b",("one/log.csv","two/log.csv"))
    ids = source.scan()["__wg_file_id"].to_pylist()
    assert len(set(ids))==2 and len(fold_families(source.family.members))==2


@versions
def replicated_bytes_preserve_bag(p):
    source = _logical(p,"1,a\n2,b","1,a\n2,b")
    out = canonical_events(source)
    assert out.kind==K.REPLICATES and out.data is None and source.rows==4


@versions
def observed_disjoint_is_not_certified(p):
    source = _logical(p,"1,a\n2,b","3,c\n4,d")
    out = canonical_events(source,["id"])
    assert out.overlap==0 and out.kind==K.UNRESOLVED and out.data is None


@versions
def certified_disjoint_events_retain_lineage(p):
    source = _logical(p,"1,a\n2,b","3,c\n4,d")
    out = canonical_events(source,["id"],certified=True)
    assert out.kind==K.DISJOINT_PARTITIONS
    assert [len(row) for row in out.data["__wg_lineage"].to_pylist()]==[1]*4


@versions
def identical_overlap_keeps_both_origins(p):
    source = _logical(p,"1,a\n2,b","2,b\n3,c")
    out = canonical_events(source,["id"],certified=True)
    assert out.kind==K.OVERLAPPING_WINDOWS and out.overlap==1
    assert [len(row) for row in out.data["__wg_lineage"].to_pylist()]==[1,2,1]


@versions
def competing_payloads_block_deduplication(p):
    source = _logical(p,"1,a\n2,b","2,z\n3,c")
    out = canonical_events(source,["id"],certified=True)
    assert out.conflicts==1 and out.data is None


@versions
def priority_not_lexical_filename_decides(p):
    source = _logical(p,"1,new\n2,v","1,old\n3,x")
    out = canonical_events(source,["id"],certified=True,priority=dict(zip(source.family.manifest,[9,1])))
    assert out.kind==K.SNAPSHOT_VERSIONS and out.data["value"][0].as_py()=="new"


@versions
def latest_snapshot_tied_internally(p):
    source = _logical(p,"1,a","1,b\n1,c")
    out = canonical_events(source,["id"],certified=True,priority=dict(zip(source.family.manifest,[1,2])))
    assert out.conflicts==1 and out.data is None


@versions
def incomplete_version_order_rejected(p):
    source = _logical(p,"1,a","1,b")
    with pytest.raises(ValueError,match="version order"):
        canonical_events(source,["id"],certified=True,priority={"log_1.csv":1})


@versions
def overlap_forbids_partition_choice(p):
    r = model(p,log_1="date,amount\n2024-01-01,1\n2024-01-02,3",
              log_2="date,amount\n2024-01-02,3\n2024-01-03,5")
    key, = [k for k,v in r.pool.choices.items() if v.kind=="family"]
    h = dict(r.solver.assignment)
    h[key] = "DISJOINT_PARTITIONS"
    failure = r.pool.verifier()(h)
    assert failure.items[0].certified_slice and failure.items[0].witness.support==((key,h[key]),)
