"""Core acceptance controls on invented, source-only inventories."""
from dataclasses import replace
from itertools import product
import json
from types import SimpleNamespace

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from witnessgraph import config
from witnessgraph.build import build, compile_burr, compile_ob
from witnessgraph.candidates import joins
from witnessgraph.candidates.keys import Context, Relation
from witnessgraph.compiler import ob_checks
from witnessgraph.compiler.base import Loss
from witnessgraph.compiler.burr import normalize, static_iri_probe
from witnessgraph.compiler.ob_checks import _eob
from witnessgraph.ir import Backbone, Completeness as C, View
from witnessgraph.recovery import recover
from witnessgraph.recovery.delimited import certified_eof_prefix
from witnessgraph.recovery.layouts import transpose_candidate
from witnessgraph.registry import SourceRegistry
from witnessgraph.runtime.gates import Gates
from witnessgraph.solver.cegis import WitnessCEGIS
from witnessgraph.verify.indexes import ColumnarIndex
from wg_experiments.validation.cases.helpers import files, model, views
from wg_experiments.validation.official import OfficialOB


def csv(header,rows):
    return header+"\n"+"\n".join(",".join(map(str,row)) for row in rows)


def selected(result):
    return [choice for k in result.pool.links if (choice:=result.pool.choices[k].values[result.solver.assignment[k]])]


def publish(result,path):
    ob = compile_ob(result,OfficialOB(result.registry))
    result.release(path,ob)
    assert ob.validation["passed"]
    ids = {v.id for v in result.graph.objects if isinstance(v,View)}
    assert ids==ob.validation["expected_views"].keys()
    assert all(x["terminal"] in set(Loss) for x in ob.ledger.values())
    return ob


def test_frozen_limits():
    assert config.JOIN_CANDIDATES==8 and config.MAX_UCC_WIDTH==config.MAX_JOIN_WIDTH==3
    assert config.MEMBER_PAIR_LIMIT==256 and config.COUNT_LIMIT==2
    assert "1.3" in config.REVISION


@pytest.mark.parametrize("gap",["",",\n","\n"])
def test_verified_eof_replays_lexical_bag_and_blank_positions(tmp_path,gap):
    result = model(tmp_path/"lake",events='ref_id,notes\n1,a\n'+gap+'1,a\n2,"b\nbb"\n3,\n4,"bad',
                   refs="ref_id,title\n1,a\n2,b\n3,c")
    r = result.recovered["events.csv"]
    assert certified_eof_prefix(r) and r.tables[0].tags["bounded"] and r.completeness==C.PARTIAL
    ob = publish(result,tmp_path/"release")
    assert ob.validation["eof_equivalent"]=={"events":4}
    ds = next(d for d in ob.last_readback["semantic_model"]["datasets"] if d["name"]=="events")
    meta = _eob(ds)
    assert meta["completeness"]=="PARTIAL_EOF" and meta["rejected_rows"]==1
    assert meta["accepted_rows"]==4 and meta["parse"]["nrows"]==4+int(gap==",\n")
    assert meta["reader_spec_hash"] and meta["first_rejected_position"]>meta["last_accepted_position"]
    assert not meta["parse"].get("ignore_errors") and not meta["parse"]["header"]
    assert sum(ob.validation["matches"].values())==4
    assert r.tables[0].data is None


@pytest.mark.parametrize("body",["1,x\nbad\n2,y\n3,z","1,x\n2,y\n3,z\nbad\nworse",
                                 "1,x\n2,y\n3,z\nbad\n\n"])
def test_eof_rejects_middle_multiple_or_nonterminal(tmp_path,body):
    r = recover(files(tmp_path,{"items.csv":"id,name\n"+body}))["items.csv"]
    assert not certified_eof_prefix(r)


def test_arrow_position_padding_and_conservation(tmp_path):
    from witnessgraph.recovery.delimited import _read_arrow
    from witnessgraph.recovery.detect import probe
    reg = files(tmp_path,{"sample.csv":"id,name,tag\n1,a,x\n2,b,y\n3,c\n4,d,z\nbad"})
    name = "sample.csv"
    r = _read_arrow(probe(reg.root/name),reg.sources[name],reg.csv_stats[name])
    assert r.counts.accepted==4 and r.counts.rejected==1 and certified_eof_prefix(r)
    assert r.tables[0].scan().column(2)[2].as_py()==""
    r.counts.conversion_errors = 1
    assert not certified_eof_prefix(r)
    r.counts.conversion_errors = 0
    r.metadata["eof"]["first_rejected_position"] = None
    assert not certified_eof_prefix(r)


@pytest.mark.parametrize("rows,expected",[
    ("('b',NULL),('a',''),('a','')",True),
    ("('a',''),('b',NULL),('b',NULL)",False),
    ("('a',NULL),('a',''),('b','')",False),
    ("('a',''),('a',''),('b','')",False)])
def test_sql_bidirectional_bag(rows,expected):
    with duckdb.connect() as db:
        db.execute("CREATE TABLE original AS SELECT * FROM (VALUES ('a',''),('a',''),('b',NULL))")
        db.execute("CREATE TABLE observed AS SELECT * FROM (VALUES "+rows+")")
        assert ob_checks.check_multiset(db,"original","observed")==expected
        assert ob_checks.check_multiset(db,"observed","original")==expected


def test_failed_eof_proof_withdraws_dependent_relationship(tmp_path,monkeypatch):
    b = model(tmp_path/"input",logs="tag_id,name\n1,u\n2,v\n2,w\nbad",tags="tag_id,value\n1,A\n2,B")
    monkeypatch.setattr(ob_checks,"check_multiset",lambda *a:False)
    ob = publish(b,tmp_path/"out")
    assert "logs" not in ob.validation["rows"] and not ob.validation["matches"]
    lost = [row for row in ob.ledger.values() if row["kind"]=="relationship"]
    assert lost and all(row["terminal"]=="UNSUPPORTED" and "MISSING" in row["reason"] for row in lost)


@pytest.mark.parametrize("word,stem",[
    ("categories","category"),("CategoriesID","categoryid"),("countries","country"),
    ("statuses","status"),("boxes","box"),("dishes","dish"),("addresses","address"),
    ("campuses","campus"),("uses","use"),("houses","house"),("series","series"),
    ("species","species"),("business","business"),("analysis","analysis"),("status","status")])
def test_role_morphology(word,stem):
    assert joins._words(word)==stem
    assert joins._match("categories","categories","list",False)>joins._match("category","categories","list",False)


def test_temporal_and_natural_qualifiers_and_grain(tmp_path):
    b = model(tmp_path,years="Year\n2019\n2020\n2021",states="States\nup\ndown\nwait",
              events="reported_year,year_month,initial_state,current_state,yearling\n2019,2019,up,up,2019\n"
                     "2020,2020,down,wait,2020\n2021,2021,up,down,2021\n2019,2019,up,wait,2019")
    x = {j.pairs for j in selected(b)}
    assert {(("reported_year","Year"),),(("initial_state","States"),),(("current_state","States"),)}<=x
    assert not any(j.source_cols in (("year_month",),("yearling",)) for j in selected(b))
    for j in selected(b):
        ind, = [e for e in j.evidence if e.test=="IND"]
        assert json.loads(ind.claim)["alignment"]==j.alignment>0


def test_compound_role_and_qualified_identifier_suffix(tmp_path):
    assert joins._match("goods_owner_id","goodsowner_id","goodsowner",False)==8
    assert joins._match("goods_owner_id","goodsowner_id","roster",False)==5
    assert joins._match("creaderid","readerid","reader",False)==5
    assert not joins._match("creaderid","readerid","reader",True)
    assert not joins._match("year_creaderid","readerid","reader",False)
    b = model(tmp_path,goodsowner="goodsowner_id,title\n1,a\n2,b\n3,c",
              reader="readerid,label\n4,x\n5,y\n6,z",
              events="goods_owner_id,creaderid\n1,4\n2,5\n3,6\n1,6")
    assert {j.pairs for j in selected(b)}=={(("goods_owner_id","goodsowner_id"),),(("creaderid","readerid"),)}
    rel = {r.name:r for r in b.pool.relations}
    assert not joins._conflict(rel["events"],"goods_owner_id",rel["goodsowner"],"goodsowner_id")


@pytest.mark.parametrize("field,unique,ok",[("name",False,True),("name",True,False),
                                           ("number",False,False),("value",False,False)])
def test_unqualified_name_requires_many_to_one(tmp_path,field,unique,ok):
    keys = [f"item{i}" for i in range(12)]
    b = model(tmp_path,events=csv(field+",batch",((v,"z") for v in keys*(1 if unique else 2))),
              catalog=csv(field+",type",((v,"a") for v in keys)))
    assert any(j.pairs==((field,field),) for j in selected(b))==ok


@pytest.mark.parametrize("name",["column_003","column012","COLUMN_111","column__0001"])
def test_synthetic_columns_are_not_semantic_roles(tmp_path,name):
    assert not joins._match(name,name,"items",False)
    b = model(tmp_path,items=csv(name+",label",((i,"c"+str(i)) for i in range(12))),
              records=csv(name+",n",((i%12,i*4) for i in range(36))))
    assert not any(name in a for j in b.pool.joins for pair in j.pairs for a in pair)
    rel = b.pool.relations[0]
    h = rel.members[0].headers[0]._replace(raw="",path=(" ",),name="real")
    assert "real" in replace(rel,members=(replace(rel.members[0],headers=(h,)),)).synthetic


def test_short_numbered_headers_retain_roles(tmp_path):
    header = "Column1,Column2,Column3"
    rows = [(f"k{i}",f"v{i}",f"w{i}") for i in range(6)]
    b = model(tmp_path,events=csv(header+",batch",((*r,"x") for r in rows*2)),items=csv(header,rows))
    assert all(not r.synthetic for r in b.pool.relations)
    assert {j.pairs for j in selected(b)}=={((c,c),) for c in header.split(",")}


def test_dense_collision_uses_full_histogram_and_lexical_safety():
    with ColumnarIndex({"x":list(map(str,range(1000))),"padded":[f"{i:04}" for i in range(1000)]}) as idx:
        r = Relation("r","r",Context("a",C.COMPLETE,"s"),None,(),{},idx)
        r.profiles = {k:dict(integer=True,ndv=1) for k in ("x","padded")}
        assert joins._integer_domain(r,"x")== (1000,1000,True)
        assert joins._integer_domain(r,"padded") is None
        freq = idx.frequencies(("x",))
        assert joins._integer_domain(r,"x")[1]==freq.ndv
        assert idx.frequencies(("x",)) is freq


def test_conflict_alias_and_multi_reason_single_measure(tmp_path,monkeypatch):
    calls = []
    original = joins.measure
    def count(l,r,pairs,**kw):
        calls.append((l.id,r.id,tuple(sorted(pairs))))
        return original(l,r,pairs,**kw)
    monkeypatch.setattr(joins,"measure",count)
    b = model(tmp_path,members=csv("PeID,label",((i*31,"z"+str(i)) for i in range(20))),
              stores=csv("StoreSK,label",((i*31,"v"+str(i)) for i in range(20))),
              events=csv("People ID,colour_id,weekday_number,StoreSK",
                        ((i%20*31, i%20*31,i%7*31,i%20*31) for i in range(60))))
    assert len(calls)==len(set(calls))
    picked = {(j.pairs[0],j.reasons) for j in selected(b) if len(j.pairs)==1}
    assert (("People ID","PeID"),("VALUE",)) in picked
    assert (("StoreSK","StoreSK"),("IDENTIFIER","VALUE")) in picked
    assert not any(pair[0]=="weekday_number" or pair==("colour_id","StoreSK") for pair,_ in picked)


@pytest.mark.parametrize("col,dense,expected",[
    ("batch",True,{"range_collision"}),("rank",False,{"role_conflict"}),
    ("rank",True,{"range_collision","role_conflict"})])
def test_entity_namespace_cannot_override_weak_risks(tmp_path,col,dense,expected):
    keys = [str(i) if dense else f"R{i}" for i in range(30)]
    b = model(tmp_path,widgets=csv(col+",payload",((v,"x") for v in keys[:6]*3)),
              old_widgets=csv("id,kind",((v,"y") for v in keys)))
    rel = {r.name:r for r in b.pool.relations}
    left,right = rel["widgets"],rel["old_widgets"]
    assert joins._namespace(left,col,right,"id")=="ENTITY_NAMESPACE"
    assert not any(j.pairs==((col,"id"),) for j in b.pool.joins)
    assert set(left.diagnostics["filtered_roles"][(col,)][right.id,"id"])==expected
    assert all(left.pruned[risk]==1 for risk in expected)


@pytest.mark.parametrize("dense,agree,ok",[(False,True,True),(True,True,False),(False,False,False)])
def test_generic_id_namespace(tmp_path,dense,agree,ok):
    keys = [str(i) if dense else f"K{i}" for i in range(12)]
    left = csv("id,label,n",((v,f"L{i%12}",i) for i,v in enumerate(keys*2)))
    right = csv("id,label",((v,f"L{i}" if agree else f"x{i}") for i,v in enumerate(keys)))
    b = model(tmp_path,events=left,items=right)
    assert any(j.pairs==(("id","id"),) for j in selected(b))==ok


@pytest.mark.parametrize("field,step,unique,ok",[
    ("id",13,False,True),("id",13,True,False),("Index",1,False,False),("Index",13,False,False)])
def test_generic_lookup_requires_nonlocal_source(tmp_path,field,step,unique,ok):
    keys = [i*step for i in range(12)]
    b = model(tmp_path,events=csv(field+",payload",((v,"x") for v in keys*(1 if unique else 2))),
              items=csv(field+",category",((v,"y") for v in keys)))
    found = [j for j in selected(b) if j.pairs==((field,field),)]
    assert bool(found)==ok
    if ok:
        j, = found
        assert j.kind=="STRICT_FK" and j.matched_distinct==12 and "VALUE" in j.reasons


def test_descriptor_contradiction_overrides_shared_noun(tmp_path):
    b = model(tmp_path,entries=csv("id,title,batch",((f"K{i}",f"T{i}","x") for i in list(range(10))*2)),
              old_entries=csv("id,title",((f"K{i}",f"T{i}" if i<3 else f"V{i}") for i in range(10))))
    assert not any(j.pairs==(("id","id"),) for j in b.pool.joins)
    assert next(r for r in b.pool.relations if r.name=="entries").pruned["local_namespace"]==1


@pytest.mark.parametrize("last,contradicts",[("c",True),(" ",False),(None,False),("a",False)])
def test_descriptor_uses_distinct_populated_matches(last,contradicts):
    def encoded(values):
        return pa.array(values).dictionary_encode()
    with ColumnarIndex({"id":encoded("abcd"),"label":encoded(["a","b",last,"d"])}) as src, \
            ColumnarIndex({"id":encoded("abce"),"label":encoded("xyzw")}) as dst:
        left = Relation("r","r",Context("a",C.COMPLETE,"s"),None,(),{"id":None,"label":None},src)
        right = replace(left,id="s",index=dst)
        assert joins._descriptor_contradiction(left,"id",right,"id")==contradicts


def test_member_matrix_preserves_matching_rectangles_and_multiplicities(tmp_path):
    b = model(tmp_path/"in",a1="item_id,value\n1,x\n1,y\n2,z",a2="item_id,value\n3,v\n4,w\n4,u",
              b1="item_id,label\n1,a\n2,b",b2="item_id,label\n3,c\n4,d")
    ob = publish(b,tmp_path/"out")
    record, = [r for r in ob.ledger.values() if "matrix" in r]
    assert sorted(r["pairs"] for r in record["matrix"])==[0,0,3,3]
    assert sorted(record["readback"].values())==[3,3]
    assert record["native_matches"]==6 and len(record["targets"])==2


def matrix(rows=2,cols=6):
    return csv("MakerID,"+",".join(map(str,range(1,cols))),
               ([f"attribute{i}",*(f"tag{k}" for k in range(1,cols))] for i in range(1,rows)))


@pytest.mark.parametrize("rows",[2,3,16])
def test_anchored_transpose_executes_with_header(tmp_path,rows):
    b = model(tmp_path/"in",dictionary=matrix(rows),items=csv("MakerID,n",((k%5+1,k) for k in range(12))))
    j, = [j for j in selected(b) if j.right_layout]
    assert j.matched_distinct==5 and j.kind=="STRICT_FK"
    v, = views(b,"TRANSPOSE_TABLE")
    assert next(x for x in b.graph.objects if x.id==v.q).op=="TRANSPOSE"
    ob = publish(b,tmp_path/"out")
    entry, = ob.validation["layouts"].values()
    assert entry==dict(rows=5,cells=5*rows,raw_rows=rows)
    assert "UNION ALL" in json.dumps(ob.last_readback)
    assert 12 in ob.validation["matches"].values()


@pytest.mark.parametrize("rows,cols,ok",[(2,3,False),(2,4,True),(2,512,True),(2,513,False),(17,10,False)])
def test_bounded_geometry(tmp_path,rows,cols,ok):
    t = recover(files(tmp_path,{"m.csv":matrix(rows,cols)+"\n"}))["m.csv"].tables[0]
    assert bool(transpose_candidate(t))==ok


@pytest.mark.parametrize("body,role",[
    (matrix(),"OwnerID"),(matrix(),"ForeignMakerID"),(matrix(),"id"),(matrix(2,5),"MakerID"),
    ("MakerID,2020,2021,2022,2023,2024\nname,A,B,C,D,E","MakerID"),
    ("MakerID,1,1,3,4,5\nname,A,B,C,D,E","MakerID"),
    ("MakerID,1,2,3,4,5\namount,1,2,3,4,5","MakerID"),
    ("MakerID,1,2,3,4,5\nname,A,B,3,D,E","MakerID"),
    ("MakerID,1,2,3,4,5\nname,A,B,C,D,E\nname,A,B,C,D,E","MakerID"),
    ("area,part_a,part_b,part_c,part_d,part_e\nNorth,1,2,3,4,5\nWest,5,4,3,2,1","area")])
def test_transpose_requires_role_not_just_shape(tmp_path,body,role):
    vals = range(2020,2025) if "2020" in body else range(1,6)
    b = model(tmp_path,inventory=body,records=csv(role+",n",((k,k) for k in vals)))
    assert not views(b,"TRANSPOSE_TABLE") and not any(j.right_layout for j in selected(b))


def test_period_weighted_endpoint_preserves_empty_cells(tmp_path):
    b = model(tmp_path/"input",history="group,2018,2019,2020,2021\na,1,2,,4\nb,,6,7,8\nc,9,10,11,12",
              years="Year\n2018\n2019\n2020\n2021")
    j, = [j for j in selected(b) if j.left_layout]
    assert j.matched_distinct==4 and j.stats.pairs==j.stats.left_rows==12
    assert len(views(b,"UNPIVOT_PERIOD_GROUP"))==1
    ob = publish(b,tmp_path/"out")
    layout, = ob.validation["layouts"].values()
    assert layout==dict(rows=12,periods=4,blanks=2,raw_rows=3)
    assert 12 in ob.validation["matches"].values()


def test_period_no_partial_or_cross_grain(tmp_path):
    b = model(tmp_path,history="group,2018,2019,2020,2021\na,1,2,,4\nb,,6,7,8",
              series="month\n2018\n2019\n2020\n2021",years="Year\n2018\n2019\n2020")
    assert not any(j.left_layout for j in b.pool.joins)


def test_period_numbering_is_materialized_once_and_collision_safe(monkeypatch):
    original = ob_checks.check_multiset
    def check(con,native,target):
        assert native.count("row_number() OVER ()")==1
        assert "AS MATERIALIZED" in native
        return original(con,native,target)
    monkeypatch.setattr(ob_checks,"check_multiset",check)
    headers = [SimpleNamespace(safe=c) for c in ("__WG_RN","__wg_rn_","a","b")]
    binding = SimpleNamespace(members=[SimpleNamespace(headers=headers,rows=2)])
    ext = dict(physical_dataset="wide",raw=dict(table="source"),
               logical_layout=dict(kind="PERIOD",groups=[[2],[3]],label_text=["A","B"]))
    with duckdb.connect(config={"threads":4}) as db:
        db.execute("CREATE SCHEMA raw; CREATE SCHEMA core")
        db.execute("CREATE TABLE core.wide AS SELECT * FROM (VALUES (91,81,'x','y'),(92,82,'z','')) "
                   "AS w(__WG_RN,__wg_rn_,a,b)")
        db.execute("CREATE VIEW raw.source AS SELECT * FROM core.wide")
        db.execute("CREATE TABLE core.cells AS SELECT * FROM (VALUES ('A',2,'x',1::BIGINT,91,81),"
                   "('A',2,'z',2,92,82),('B',3,'y',1,91,81),('B',3,'',2,92,82))")
        assert ob_checks._check_layout(db,"cells",ext,binding,4)["blanks"]==1
        db.execute("UPDATE core.cells SET col3=1 WHERE col2=''")
        with pytest.raises(ValueError,match="period cells changed"):
            ob_checks._check_layout(db,"cells",ext,binding,4)


@pytest.mark.parametrize("tail,ok",[(None,True),(1,False)])
def test_nullable_nonnull_key_and_orphan_accounting(tmp_path,tail,ok):
    lake = tmp_path/"lake"
    lake.mkdir()
    pq.write_table(pa.table({"zone_id":[*range(10),None,tail],"type":["geo"]*12}),lake/"areas.parquet")
    pq.write_table(pa.table({"zone_id":[*range(10)]*2+[None,24],"payload":["data"]*22}),lake/"events.parquet")
    b = build(SourceRegistry(lake).scan())
    target = next(r for r in b.pool.relations if r.name=="areas")
    assert bool([k for k in target.keys if k.nullable])==ok
    assert all(k is None or not k.nullable for k in b.pool.choices[target.id+":identity"].values.values())
    assert not any(j.kind=="STRICT_FK" for j in selected(b))
    if ok:
        j, = selected(b)
        assert j.kind=="NULLABLE_LOOKUP" and j.stats.pairs==20 and j.stats.nulls==1
        ob = publish(b,tmp_path/"out")
        ref, = ob.last_readback["semantic_model"]["relationships"]
        info = _eob(ref)
        assert info["reference_kind"]=="NULLABLE_LOOKUP"
        assert [info[k] for k in ("target_nulls","source_nulls","orphans")]==[2,1,1]
    else:
        assert not selected(b)


def test_shadow_counterexamples_never_enter_reference_slots(tmp_path):
    combinations = list(product(range(2),repeat=4))
    b = model(tmp_path,observations=csv("part_id,a,b,c,event",((*v,i) for i,v in enumerate(combinations*2))),
              grid=csv("part_id,a,b,c",combinations))
    notes = b.shadow_telemetry
    assert {p["kind"] for p in notes}=={"WIDTH_4","DOMAIN_ASSOCIATION"}
    note, = [p for p in notes if p["kind"]=="WIDTH_4"]
    assert note["minimal"] and note["pairs"]==32 and note["witnesses"]>0
    assert all(len(k.columns)<=3 for r in b.pool.relations for k in r.keys)
    assert not any(len(j.pairs)>3 or j.kind=="DOMAIN_ASSOCIATION" for j in b.pool.joins)


@pytest.mark.parametrize("replica",["single","identical","divergent"])
def test_hub_member_scope_no_satellite_clique(tmp_path,replica):
    table = csv("WidgetID,caption",((i,f"item_{i}") for i in range(8)))
    copies = {} if replica=="single" else {"widget (2)":table if replica=="identical" else table.replace("item_4","other")}
    b = model(tmp_path,widget=table,**copies,
              stock=csv("WidgetID,inventory",((i,i%3) for i in range(8))),
              pricing=csv("WidgetID,price",((i,i%4) for i in range(8))))
    stars = [j for j in selected(b) if any(e.test=="HUB_SATELLITE" for e in j.evidence)]
    hub = next(r.id for r in b.pool.relations if r.name.startswith("widget"))
    satellites = {r.id for r in b.pool.relations if r.id!=hub}
    assert not any(j.left in satellites and j.right in satellites for j in b.pool.joins)
    if replica=="divergent":
        assert not stars
        return
    expected = {(s,hub) if replica=="single" else (hub,s) for s in satellites}
    assert len(stars)==2 and {(j.left,j.right) for j in stars}==expected
    assert all(j.kind=="STRICT_FK" and j.target_unique for j in stars)
    assert all(j.states==(("NU",) if replica=="identical" else ("UU",)) for j in stars)
    assert {(j.left,j.right) for j in b.pool.joins if j.source_cols==("WidgetID",)}==expected
    assert not views(b,"association")


@pytest.mark.parametrize("redundant",[True,False])
def test_independent_dimension_payloads(tmp_path,redundant):
    keys = [f"K{i}" for i in range(8)]
    b = model(tmp_path,events=csv("item_code,city_label,sector_title",
                       ((x,"c"+x,"s"+x) for x in keys*2)),
              cities=csv("id,city_label",((x,"c"+x) for x in keys)),
              sectors=csv("id,sector_title"+(",city_label" if redundant else ""),
                          ((x,"s"+x,*(("c"+x,) if redundant else ())) for x in keys)))
    proven = [j for j in selected(b) if any(e.test=="INDEPENDENT_LOOKUP" for e in j.evidence)]
    assert len(proven)==(0 if redundant else 2)


def trace_of(b,path,column):
    return next(t for t in b.pool.traces.values() if t.signature[0][0][0]==path and
                t.signature[1]==(column,) and t.signature[2]=="join_key")


@pytest.mark.parametrize("n,missing,mode,passed",[
    (4,0,"normal",False),(5,0,"normal",True),(19,1,"normal",False),(20,2,"normal",True),
    (20,3,"normal",False),(10,0,"conflicting",False),(10,0,"tie",False),(10,0,"unavailable",False)])
def test_graded_description_requires_rival_counterexample(tmp_path,n,missing,mode,passed):
    b = model(tmp_path/"in",
              events=csv("region_id,label",((i%n,"" if i%n<missing else
                           "wrong" if mode=="conflicting" and i==n else f"A{i%n}") for i in range(n*2))),
              north=csv("region_id,title",((i,f"A{i}") for i in range(n))),
              south=csv("region_id,"+("note" if mode=="unavailable" else "caption"),
                        ((i,("A" if mode=="tie" else "B")+str(i)) for i in range(n))))
    t = trace_of(b,"events.csv","region_id")
    assert ("T1" in t.passed)==passed
    assert ("T1" in t.attempted)==(n>=5)
    assert t.old_assignment=="OFF"
    if not passed:
        assert t.new_assignment=="OFF"
        return
    assert t.new_backbone==Backbone.DETERMINED and len(t.new_evidence)==1
    ev, = t.new_evidence
    assert sum(f.evidence==ev for f in b.pool.factors)==1
    removed = WitnessCEGIS(b.pool.domains,[f for f in b.pool.factors if f.evidence!=ev],b.pool.verifier()).solve()
    assert removed.assignment[t.original_slot]=="OFF"
    assert removed.backbone[t.original_slot]==Backbone.UNDERDETERMINED
    publish(b,tmp_path/"out")
    assert t.stages==["Scanned","Eligible","Tested","Discriminated","Changed","Published"]


@pytest.mark.parametrize("mismatch",[True,False])
def test_independent_context_only_removes_redundant_candidate(tmp_path,mismatch):
    n = 10
    b = model(tmp_path,events=csv("region_id,zone_id",((i%n,100+i%n) for i in range(2*n))),
              roster=csv("region_id,zone_id,kind",(((i+int(mismatch))%n,100+i,"z") for i in range(n))),
              alternatives=csv("region_id,feature",((i,"r"+str(i)) for i in range(n))))
    t = trace_of(b,"events.csv","region_id")
    assert ("T2" in t.passed)==(not mismatch)
    assert t.old_assignment==t.new_assignment=="OFF"
    if not mismatch:
        assert any(entry.get("rows")==20 for entry in t.excluded.values())


def test_redundant_third_rival_is_removed_before_attribute_comparison(tmp_path):
    b = model(tmp_path,events=csv("region_id,zone_id,label",((i,100+i,f"A{i}") for i in list(range(10))*2)),
              roster=csv("region_id,zone_id,kind",((i,100+i,"z") for i in range(10))),
              north=csv("region_id,title",((i,f"A{i}") for i in range(10))),
              south=csv("region_id,caption",((i,f"B{i}") for i in range(10))))
    t = trace_of(b,"events.csv","region_id")
    assert len(t.original_rivals)==3 and t.passed==["T2","T1"] and len(t.excluded)==1
    assert {c["rival"] for c in t.comparisons}==set(t.original_rivals)-t.excluded.keys()
    assert t.old_assignment=="OFF" and t.new_backbone==Backbone.DETERMINED
    choice = b.pool.choices[t.original_slot]
    assert choice.values[t.new_assignment].right==next(r.id for r in b.pool.relations if r.name=="north")
    assert set(t.new_evidence)<={e.id for e in choice.evidence}
    without_t1 = [f for f in b.pool.factors if f.evidence!=t.new_evidence[-1]]
    assert WitnessCEGIS(b.pool.domains,without_t1,b.pool.verifier()).solve().assignment[t.original_slot]=="OFF"


def test_discarded_enrichment_cannot_mutate_base_review(tmp_path,monkeypatch):
    from witnessgraph.induction import review
    from witnessgraph.induction.enrichment import Enrichment
    from witnessgraph.induction.tasks import Patch, Task

    deterministic = review.deterministic_review
    monkeypatch.setattr(review,"deterministic_review",review._scan)
    b = model(tmp_path,events=csv("region_id,label",((i,f"A{i}") for i in list(range(10))*2)),
              north=csv("region_id,title",((i,f"A{i}") for i in range(10))),
              south=csv("region_id,caption",((i,f"B{i}") for i in range(10))))
    base = b.pool
    t = trace_of(b,"events.csv","region_id")
    key = t.original_slot
    def epoch():
        return Enrichment(base,SimpleNamespace(plans=(),findings=()),{},{},{},{})
    layer = epoch()
    before = layer.pool.choices[key]
    assert deterministic(layer.pool,b.solver)
    after = layer.pool.choices[key]
    assert before==base.choices[key] and before is not after
    winner, = [v for v in before.values if before.values[v]!=after.values[v]]
    witness = after.evidence[-1]
    other = epoch()
    other.propose(Task(key,None,distinction=(winner,witness)),Patch(key,winner),(witness,))
    other.pool.traces[key].excluded["rival"] = {}
    assert other.pool.choices[key]==after and key in base.contested
    assert not t.excluded and not t.comparisons and not t.attempted and not t.passed and not t.new_evidence
    assert t.stages==["Scanned","Eligible"] and witness not in base.choices[key].evidence


@pytest.mark.parametrize("corrupt",[True,False])
def test_calendar_needs_two_full_functions(tmp_path,corrupt):
    dates = [f"2020-{i:02d}-{i:02d}" for i in range(1,11)]
    b = model(tmp_path,events=csv("date,code",((v,"z") for v in dates*2)),
              timeline=csv("date,month,quarter",((v,i+1,i//3+1+int(corrupt and i==7)) for i,v in enumerate(dates))),
              alternative=csv("date,day",((v,i+1) for i,v in enumerate(dates))))
    t = trace_of(b,"events.csv","date")
    assert ("T3a" in t.passed)==(not corrupt)
    assert (t.new_assignment=="OFF")==corrupt


@pytest.mark.parametrize("corrupt",[True,False])
def test_qualifier_requires_derivation(tmp_path,corrupt):
    b = model(tmp_path,alpha=csv("index_id,n",((i%10,0) for i in range(20))),
              alpha_category=csv("index_id,group_key,group_name",((i,("wrong" if corrupt and not i else "alpha")+f"term{i}",f"term{i}") for i in range(10))),
              beta_category=csv("index_id,group_title",((i,f"other{i}") for i in range(10))))
    t = trace_of(b,"alpha.csv","index_id")
    assert ("T3b" in t.passed)==(not corrupt)


@pytest.mark.parametrize("n,other,reuse,ok",[(3,True,True,True),(2,True,True,False),
                                          (4,False,True,False),(4,True,False,False)])
def test_partition_derivation_needs_independence_and_collision(tmp_path,n,other,reuse,ok):
    keys = [f"S{i}" for i in range(n)]
    def make(header):
        rows = [(v,i if reuse else i+j*10) for j,v in enumerate(keys) for i in range(3)]
        return csv("scope,"+header+",ref",((v,k,f"{v}-{k}") for v,k in rows))
    b = model(tmp_path,entries=make("entry_id"),entities=csv("scope,name",((v,"Org"+v) for v in keys)),
              aggregates=csv("scope,amount",((v,1) for v in keys)),**({"assets":make("asset_id")} if other else {}))
    t = trace_of(b,"entries.csv","scope")
    assert ("T3c" in t.passed)==ok
    assert (t.new_assignment!="OFF")==ok


def test_all_review_signatures_before_cutoff_and_synthetic_filter(tmp_path):
    from witnessgraph.induction.review import reviews
    b = model(tmp_path,north="region_id,label\n1,A\n2,B\n3,C",south="region_id,caption\n1,A\n2,B\n3,C",
              **{f"batch{i}":f"region_id,item{i},column_001\n1,1,a\n2,1,b\n3,1,c\n1,1,d" for i in range(8)})
    list(reviews(b.pool,b.solver,{o.id:o for o in b.graph.objects}))
    assert set(b.pool.choices)<=b.pool.traces.keys()
    for i in range(8):
        assert trace_of(b,f"batch{i}.csv","region_id").stages[0]=="Scanned"
        assert trace_of(b,f"batch{i}.csv","column_001").first_failed_gate=="SYNTHETIC"


def project_burr(b):
    Gates(b.graph,b.registry).native()
    return compile_burr(b,None).project(b.graph)


@pytest.mark.parametrize("target,compatible",[("v,u",True),("u,v",False)])
def test_inheritance_checks_pk_positions_independently_of_fk_order(tmp_path,monkeypatch,target,compatible):
    from witnessgraph.candidates.topology import _inheritance_candidates
    from witnessgraph.compiler.burr import direct_mapping
    from witnessgraph.compiler.semantic import ProgramIndex, burr_views
    sql = f"""CREATE TABLE parent (u INT, v INT, PRIMARY KEY(u,v));
    CREATE TABLE child (x INT, y INT, note TEXT, PRIMARY KEY(x,y),
        FOREIGN KEY(y,x) REFERENCES parent({target}));"""
    b = model(tmp_path,sql=sql,parent="u,v\n1,2\n2,1\n3,4",child="x,y,note\n1,2,a\n2,1,b")
    j, = [j for j in selected(b) if j.declared]
    layout, = [k for k in b.pool.topology if k.endswith(":layout")]
    assert ("PK_INHERITANCE" in b.pool.domains[layout])==compatible
    rels = {r.id:r for r in b.pool.relations}
    for rid in (j.left,j.right):
        assert not _inheritance_candidates({**rels,rid:replace(rels[rid],ddl=None)},[j])
    if not compatible:
        return
    # Exercise the permitted Auto selection without calling a model.
    original = ProgramIndex.selected
    monkeypatch.setattr(ProgramIndex,"selected",lambda self,v,role:
                        "PK_INHERITANCE" if role=="entity_layout" else original(self,v,role))
    classes = project_burr(b).documents["classes"]
    assert next(c for c in classes if c["name"]=="child_map")["subClassOf"]==["parent"]
    doc,coverage,reasons = direct_mapping(b.schema)
    next(c for c in doc["classes"] if c["name"]=="parent_map")["id"]="/@@parent.u@@"
    with pytest.raises(ValueError,match="incompatible inherited URI"):
        burr_views(b.graph,doc,coverage,reasons)


@pytest.mark.parametrize("siblings,full",[(1,False),(2,False),(2,True)])
def test_inheritance_subset_siblings_and_dual_participant(tmp_path,siblings,full):
    sql = """CREATE TABLE party (id INTEGER PRIMARY KEY, name TEXT);
    CREATE TABLE employee (id INTEGER PRIMARY KEY, grade TEXT, FOREIGN KEY(id) REFERENCES party(id));
    CREATE TABLE partnership (id INTEGER PRIMARY KEY, peer INTEGER, note TEXT,
        FOREIGN KEY(id) REFERENCES party(id),FOREIGN KEY(peer) REFERENCES party(id));"""
    extra = {}
    if siblings==2:
        sql += "CREATE TABLE author (id INTEGER PRIMARY KEY, alias TEXT, FOREIGN KEY(id) REFERENCES party(id));"
        extra["author"] = "id,alias\n2,A\n3,B"
    b = model(tmp_path,sql=sql,party="id,name\n1,A\n2,B\n3,C\n4,D",
              employee="id,grade\n1,X\n2,Y"+("\n3,Z\n4,W" if full else ""),
              partnership="id,peer,note\n1,2,A\n2,4,B",**extra)
    doc = project_burr(b).documents
    subs = {c["name"] for c in doc["classes"] if c.get("subClassOf")}
    assert subs==({"employee_map","author_map"} if siblings==2 and not full else set())
    assert not any(p["belongsToClassMap"] in subs for p in doc["object_properties"])
    assert not any(p["belongsToClassMap"] in subs and p["column"].endswith(".id") for p in doc["data_properties"])
    assert sum(p["belongsToClassMap"]=="partnership_map" for p in doc["object_properties"])==2


@pytest.mark.parametrize("suffix,ok",[("0",True),("2",False),("1",False)])
def test_boolean_family_and_safe_fallback(tmp_path,suffix,ok):
    b = model(tmp_path,sql="CREATE TABLE profile (id INT PRIMARY KEY, has_a INT, has_b INT, has_c INT);",
              profile="id,has_a,has_b,has_c\n1,1,0,1\n2,0,1,"+suffix+"\n3,1,0,1")
    assert bool(b.pool.boolean_families)==ok
    p = project_burr(b)
    assert any(isinstance(r,dict) and r.get("reason")=="STATIC_IRI_UNVERIFIED" for r in p.reasons.values())==ok
    if ok:
        assert set(x["column"] for x in p.documents["data_properties"])>={"profile.has_"+k for k in "abc"}
        assert all(c["id"]=="/@@profile.id@@" for c in p.documents["classes"])


@pytest.mark.parametrize("failed",[None,"rdf","conditions","d2rq","equal","matches"])
def test_static_iri_capability_gate(failed):
    def roundtrip(model,samples):
        iris = tuple(c["id"] for c in model["classes"][1:])
        d = dict(json=iris,d2rq=iris,rdf=iris,conditions=("s.a = 1","s.b = 1"),targets=("a","b"),
                 matches=tuple((n,v) for n,a,b in samples for flag,v in zip((a,b),iris) if flag),equal=False)
        if failed:
            d[failed] = True if failed=="equal" else ()
        return d
    result = static_iri_probe(roundtrip)
    assert len(result["checks"])==5 and result["passed"]==(failed is None)


def test_bound_counts_do_not_displace_numeric_measures(tmp_path):
    b = model(tmp_path/"in",customers=csv("customer_id,label",((i,"C"+str(i)) for i in range(6))),
              sales=csv("order_date,customer_id,amount,quantity,cost,price",
                  ((f"2021-01-{i%9+1:02d}",i%6,i+10,i+1,i+3,i+5) for i in range(24))))
    ob = publish(b,tmp_path/"out")
    metrics = ob.validation["metrics"]
    assert metrics["row_count_sales"]==24 and metrics["distinct_sales_customer_id"]==6
    assert len(metrics)==6
    assert "COUNT(*)" not in json.dumps(ob.last_readback["semantic_model"]["metrics"])


def test_member_budget_allows_256_not_257(tmp_path):
    b = model(tmp_path,**{f"x{i}":f"region_id,count\n{i},a\n{i},b" for i in range(16)},
              **{f"y{i}":f"region_id,name\n{i},b" for i in range(16)})
    j, = [j for j in selected(b) if j.source_cols==("region_id",)]
    ev, = [e for e in j.evidence if e.test=="MEMBER_SUPPORT"]
    matrix = json.loads(ev.claim)["matrix"]
    assert len(matrix)==256 and sum(r["supported"] for r in matrix)==16
    a,b = b.pool.relations
    assert joins._member_support(replace(a,members=a.members[:1]*257),replace(b,members=b.members[:1]),j,{}) is None


def test_nullable_measure_counts_only_present_cells(tmp_path):
    lake = tmp_path/"lake"
    lake.mkdir()
    events = pa.table(dict(order_date=[f"2021-01-{i%9+1:02d}" for i in range(24)],
                           customer_id=[i%6 for i in range(24)],amount=[None if i%4==0 else i for i in range(24)]))
    pq.write_table(events,lake/"sales.parquet")
    pq.write_table(pa.table(dict(customer_id=list(range(6)),label=list("abcdef"))),lake/"customers.parquet")
    b = build(SourceRegistry(lake).scan())
    metrics = publish(b,tmp_path/"out").validation["metrics"]
    assert metrics["row_count_sales"]==24 and metrics["non_null_sales_amount"]==18
    assert not any(k.startswith("distinct_sales_") for k in metrics)


def test_burr_rejects_cyclic_inheritance():
    with pytest.raises(ValueError):
        normalize(dict(classes=[{"name":v,"class":v,"id":"/@@p.id@@","subClassOf":[p]}
                                for v,p in (("A","B"),("B","A"))]))
