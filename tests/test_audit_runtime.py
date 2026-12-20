from dataclasses import replace
import json

import duckdb
import openpyxl
import pytest

from witnessgraph.compiler.burr import BurrCompiler, direct_mapping, normalize, class_map
from witnessgraph.compiler.ob import OBCompiler
from witnessgraph.compiler.ob_checks import _aliases, _from, _check_requires, check_documents
from witnessgraph.compiler.ob import DATATYPES
from witnessgraph.compiler.readback import prepare,roundtrip
from witnessgraph.evidence.ddl import parse_ddl
from witnessgraph.evidence.scopes import validate_slot
from witnessgraph.ir import (Atom,Backbone,DecisionSlot,EvidenceState as E,ExposurePolicy as X,
                             Expr,FieldRef,ParamPolicy,make)
from witnessgraph.recovery import recover
from witnessgraph.registry import SourceRegistry
from witnessgraph.runtime.catalog import WitnessGraphLayer
from witnessgraph.runtime.gates import NativeGraph,Gates
from witnessgraph.runtime.typecheck import family
from wg_experiments.controls.e0 import _ob,_burr,compile_control,E0_UNRECOVERABLE
from wg_experiments.validation.burr_reader import burr_reader
from wg_experiments.validation.official import OfficialOB


def test_dataclass_immutable_args_and_ambiguous_slot():
    args=["s"]
    x=make(Expr,op="SCAN",args=args,dtype="REL",slots=[],unit=None)
    args.append("new")
    assert x.args==("s",) and x.slots==()
    slot=make(DecisionSlot,kind="view_active",domain=["ON","OFF"],selected="ON",backbone=Backbone.UNDERDETERMINED,
              state=E.DECLARED,param=ParamPolicy.FIXED,exposure=X.CONDITIONAL,evidence=[],proof="p")
    with pytest.raises(ValueError,match="ambiguous"):
        validate_slot(slot)


def test_relational_boundary_and_dimensionless_parameter(tmp_path):
    (tmp_path/"x.csv").write_text("kg\n1\n")
    r=SourceRegistry(tmp_path).scan()
    src=r.sources["x.csv"]
    f=make(FieldRef,owner=src.id,ordinal=0,raw="kg",name="kg",dtype="FLOAT32",unit="kg",nullable=False,lineage=[])
    objects=[src,f]
    def add(op,args,dtype,unit=None):
        x=make(Expr,op=op,args=[a.id for a in args],dtype=dtype,unit=unit,slots=[])
        objects.append(x)
        return x
    scan=add("SCAN",[src],"REL")
    for i in range(12):
        atom=make(Atom,kind="PARAM",dtype="float8",value_json=str(i),anchors=[])
        objects.append(atom)
        value=add("PARAM",[atom],"float8")
        col=add("COL",[scan,f],"FLOAT32","kg")
        pred=add("GT",[col,value],"BOOL")
        add("CASE",[pred,col,value],"FLOAT32","kg")
        scan=add("FILTER",[scan,pred],"REL")
    Gates(NativeGraph(tuple(objects),(scan.id,)),r).native()
    assert family(replace(f,dtype="date32[day]"))=="DATE"
    assert family(replace(f,dtype="BPCHAR"))=="STRING"


def test_catalog_renames_only_internal_nodes_and_preserves_literals():
    key="n"*280
    nodes=[dict(id="s",op="SCAN",args=["src"]),dict(id=key,op="COL",args=["s","a"])]
    for j in range(38):
        prev=nodes[-1]["id"]
        nodes.append(dict(id=key+str(j),op="ROUND",args=[prev,"HALF_EVEN"]))
    nodes.extend([dict(id="a",op="CAST",args=[nodes[-1]["id"],"DOUBLE"]),
                  dict(id="b",op="PERIOD_OF",args=["month","a","UTC"]),
                  dict(id="c",op="DATE_PART",args=["year","b","UTC"]),
                  dict(id="d",op="JOIN",args=["LEFT","s","s","c"],params=["required"],
                       checks=["check"],assumptions=["policy"],unresolved=["denom"])])
    doc=dict(nodes=nodes,sources=[dict(id="src",fields=["a"])],params=[dict(id="required",policy="REQUIRED")],
             checks=[dict(id="check",status="UNRECOGNIZED")],assumptions=[dict(id="policy")],
             unresolved=[dict(id="denom")],catalog=[dict(id="d",kind="mapping",name="dailyAmount",description="weekly")])
    layer=WitnessGraphLayer(doc)
    p=layer.resolve(["d"],{"params":None})
    assert p["complete"] and not p["executable"] and p["missing"]==[]
    for section in ("params","sources","checks","assumptions","unresolved"):
        assert p[section]==doc[section]
    assert p["nodes"][-1]["args"][0]=="LEFT" and p["nodes"][-1]["id"]=="d"
    assert layer._index["amount"]["d"]>layer._index["weekly"]["d"]>0


def test_ob_allowlist_and_tsv_binding_immutable(tmp_path):
    (tmp_path/"x.tsv").write_text("id\tname\n1\tA\n")
    (tmp_path/"outside.csv").write_text("ignored")
    reg=SourceRegistry(tmp_path,["x.tsv"]).scan()
    rs=recover(reg)
    compiler=OBCompiler(OfficialOB(reg),rs)
    doc=compiler.project(None).documents
    compiler.bind_existing(doc)
    assert not rs["x.tsv"].tables[0].tags
    doc["mapping"]["concept_mappings"][0]["concept"]="other"
    with pytest.raises(ValueError,match="concept"):
        check_documents(doc,DATATYPES)


def test_workbook_rebind_sheet_before_skip(tmp_path):
    book=openpyxl.Workbook()
    for s in [book.active,book.create_sheet("more")]:
        s.append(["head","title"])
        s.append([1,2])
    book.save(tmp_path/"v.xlsx")
    registry=SourceRegistry(tmp_path).scan()
    rs=recover(registry)
    c=OBCompiler(OfficialOB(registry),rs)
    d=c.project(None).documents
    for ds in d["semantic_model"]["datasets"]:
        ext=ds["custom_extensions"][0]
        meta=json.loads(ext["data"])
        meta["parse"].pop("skiprows")
        ext["data"]=json.dumps(meta)
    c.bind_existing(d)
    assert len(c.bindings)==2 and all("bounded" not in t.tags for t in rs["v.xlsx"].tables)


def test_ob_qualified_predicates_and_multihop():
    r={"from":"org","to":"org","from_columns":["parent"],"to_columns":["id"]}
    assert _aliases("org.parent=org.id AND 'org.id'=otherorg.id",r)=="""l."parent"=r."id" AND 'org.id'=otherorg.id"""
    rel=lambda a,b:{"from":a,"to":b,"from_columns":["id"],"to_columns":["id"]}
    assert _from({"a","c"},{"relationships":[rel("a","b"),rel("c","b")]}).count("JOIN")==2


def test_requires_no_fixtures_still_verifies_data():
    with duckdb.connect() as db:
        db.execute("CREATE SCHEMA core; CREATE TABLE core.t(v INT); INSERT INTO core.t VALUES (1)")
        on={"ontology":[{"concept":"A","requires":["value>0"]}]}
        mp={"concept_mappings":[{"concept":"A","object_mappings":[{"expression":"t.v"}]}]}
        assert _check_requires(db,on,mp,None)==1
        assert _check_requires(db,on,mp,{"A":("2","0")})==1
        db.execute("INSERT INTO core.t VALUES(0)")
        with pytest.raises(ValueError,match="violated"):
            _check_requires(db,on,mp,{})


def test_unsupported_table_and_guarded_constant(tmp_path):
    s=parse_ddl('CREATE TABLE "Upper"(id INT PRIMARY KEY); CREATE TABLE "bad-table"(v INT);')
    s.bind({"upper":["ID"],"bad-table":["v"]})
    doc,coverage,_=direct_mapping(s)
    assert doc["classes"][0]["class"]=="Upper" and coverage["bad-table.v"]=="UNSUPPORTED"
    obj=dict(mapping_id="r",property="state",belongsToClassMap="owner",constantValue="Active",condition=["x.enabled = 1"])
    d=normalize(dict(classes=[class_map("owner","Owner",["x.id"])],object_properties=[obj]))
    c=BurrCompiler(burr_reader,model=d)
    plan=prepare(c,None,tmp_path)
    roundtrip(c,plan,tmp_path,"hash")
    del obj["condition"]
    with pytest.raises(ValueError,match="guarded"):
        normalize(dict(classes=d["classes"],object_properties=[obj]))


def test_control_datatypes_and_malformed_lists(tmp_path):
    types=["decimal(9,2)","varchar(32)","xsd:time","xsd:dateTime","xsd:double","bigint","smallint","bool","real"]
    m=dict(classes=[class_map("table","Row",["t.id"])],data_properties=[
        dict(property="p"+str(i),belongsToClassMap="table",column="t.f"+str(i),datatype=t) for i,t in enumerate(types)])
    data=_burr(m)
    assert [v["datatype"].split("#")[1][:-1] for v in data["data_properties"]]==[
        "decimal","string","time","dateTime","double","integer","integer","boolean","double"]
    c=BurrCompiler(burr_reader,model=m)
    assert compile_control({"classes":[None]},c,tmp_path).status==E0_UNRECOVERABLE
