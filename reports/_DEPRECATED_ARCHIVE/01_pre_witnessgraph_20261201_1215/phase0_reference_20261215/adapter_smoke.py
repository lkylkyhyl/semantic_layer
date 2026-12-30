"""Synthetic smoke tests. Run as a separate process with python -B phase0/adapter_smoke.py."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import ModuleType
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
W=ROOT.parent
B=W/"witnessgraph_baselines_20261213"
O=W/"ontologybench_followup/OntologyBench/harness"
U=W/"ontologybench_followup/benchmarks_inspect/Burr"
M=U/"evaluator/mapping_parser"
if __name__=="__main__":
    assert ROOT==Path("/data/workspace/yanmy/witnessgraph_design_review_20261215")
    tmp=ROOT/".tmp"
    tmp.mkdir(exist_ok=True)
    assert not tmp.is_symlink()
    os.environ.update(HOME=str(tmp),TMPDIR=str(tmp),TEMP=str(tmp),TMP=str(tmp),
                      XDG_CACHE_HOME=str(tmp/"cache"),EOB_CACHE=str(tmp/"eob-cache"),
                      PYTHONDONTWRITEBYTECODE="1",WANDB_MODE="disabled")
    sys.path[:0]=[str(B),str(U),str(O/"eob_t1/score"),str(O.parent/"gold_tools/verify")]
    import yaml
    from baselines_eval.dabstep_harness import CatalogLayer
    from eobverify import UnitDB
    from core import LakeIndex,build_model
    stub=ModuleType("wandb")
    stub.save=lambda *a,**kw: None
    sys.modules["wandb"]=stub
    from evaluator.mapping_parser.mapping import JsonMapping
    from rdflib import URIRef
    with TemporaryDirectory(dir=tmp) as run:
        os.chdir(run)
        lake=Path("lake").resolve()
        lake.mkdir()
        for i in [0,1]:
            (lake/f"t{i}.csv").write_text("x,y\n"+str(i)+",abc\n")
        p=Path("sets/ds/toy")
        p.mkdir(parents=True)
        e=dict(source_kind="csv",raw=dict(table="t",path="t*.csv"),parse=dict(header=True,delimiter=","))
        ds=dict(name="obs",source="raw.t",fields=[dict(name="x",datatype="Integer",expression=dict(
            dialects=[dict(dialect="ANSI_SQL",expression='"x"')]))],
            custom_extensions=[dict(vendor_name="EOB",data=json.dumps(e))])
        models={"semantic_model":dict(name="sm",datasets=[ds]),
                "ontology":dict(name="on",ontology=[{"concept":"X","type":"ValueType","requires":["value >= 0"]}]),
                "mapping":dict(name="mp",ontology_ref={"name":"on"},semantic_model_ref={"name":"sm"},
                               concept_mappings=[dict(concept="X",object_mappings=[{"expression":"obs.x"}])])}
        py=W/"ontologybench_followup/.home/envs/agent/bin/python"
        v=O/"guide/ossie"
        for name,d in models.items():
            file=p/f"toy.{name}.yaml"
            file.write_text(yaml.safe_dump(dict(d,version="0.2.0.dev0")))
            schema=[] if name=="semantic_model" else ["--schema",v/f"ontology/{name}.json"]
            result=subprocess.run([py,"-B",v/"validation/validate.py",*schema,file],check=True,capture_output=True,text=True)
            assert "Validation PASSED" in result.stdout
            print(result.stdout.strip())
        result=subprocess.run([py,"-B",O/"guide/check_eob.py",p,"toy"],check=True,capture_output=True,text=True)
        assert result.stdout.strip().endswith(" 0 errors")
        assert build_model(p,"toy",LakeIndex(lake)).tables["obs"]=={"t0.csv","t1.csv"}
        db=UnitDB("sets","ds","toy",str(lake))
        status=db.load()
        assert status=={"obs":"ok"} and not db.field_err
        assert db.con.execute("select x from core.obs order by x").fetchall()==[(0,),(1,)]
        db.con.close()
        print("OB OK")
        templates=Path("evaluator/mapping_parser/d2rq_mapping/templates")
        templates.mkdir(parents=True)
        for f in (M/"d2rq_mapping/templates").glob("*.j2"):
            shutil.copyfile(f,templates/f.name)
        meta=json.loads((M/"d2rq_mapping/base_meta.json").read_text())
        obj={"classes":[{"name":"Alpha","class":"A","id":"/@@a.id@@/@@a.reg@@","condition":["a.kind = 'a'","a.k = 1"]},
                        {"name":"Beta","class":"B","id":"/@@b.id@@/@@b.reg@@"}],
             "object_properties":[{"mapping_id":"Ref","property":"linked","belongsToClassMap":"Alpha",
                                   "refersToClassMap":"Beta","join":["a.bid = b.id","a.reg = b.reg"]}],
             "data_properties":[{"mapping_id":"Label","property":"label","belongsToClassMap":"Alpha",
                                 "column":"a.label","datatype":"<http://www.w3.org/2001/XMLSchema#string>"}],
             "translation_tables":[]}
        d=JsonMapping(obj,"sample",meta).to_D2RQ_Mapping()
        rel={r.mapping_id:r for r in d.relations}
        cls={c.mapping_id:c for c in d.classes}
        assert {str(x) for x in cls["Alpha"].sql_condition}==set(obj["classes"][0]["condition"])
        assert {str(x) for x in rel["Ref"].sql_join}==set(obj["object_properties"][0]["join"])
        assert rel["Ref"].refersToClassMap.mapping_id=="Beta"
        assert (URIRef("http://mapping/Label"),URIRef("http://www.wiwiss.fu-berlin.de/suhl/bizer/D2RQ/0.1#datatype"),
                URIRef("http://www.w3.org/2001/XMLSchema#string")) in d.graph
        print("Burr RDF OK, Relation.datatype =",rel["Label"].datatype)
        class Stub:
            def execute(self,name,p):
                if name=="browse_semantics":
                    return {"items":[dict(id=str(i),name="A",kind="term",detail="hidden") for i in range(10)]}
                if p["context"]:
                    return {"text":"字"*(int(p["context"])-len(json.dumps({"text":""})))}
                return dict(schema="wg-contract-1",roots=p["mentions"])
        c=CatalogLayer(Stub())
        b=c.execute("browse_semantics",{"limit":12})
        assert len(b["items"])==6 and "detail" not in b["items"][0]
        m=[str(i) for i in range(8)]
        assert len(c.execute("resolve_semantics",{"mentions":m})["roots"])==5
        for n in (16000,26000,26001):
            r=c.execute("resolve_semantics",{"mentions":m,"context":str(n)})
            assert r.get("truncated",False)==(n>26000)
        print("CatalogLayer OK")
        os.chdir(ROOT)
