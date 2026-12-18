"""Dev lakes. Only the lake root and the prediction-side public harness are used."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from witnessgraph.build import build_pair, compile_ob
from witnessgraph.registry import SourceRegistry
from wg_experiments.controls.e0 import compile_control, E0_UNRECOVERABLE
from wg_experiments.validation.official import LAKES, OfficialOB
from .common import OUT, isolate, manifest, release, require, save


def run(item,path):
    registry = SourceRegistry(LAKES/item["suite"]/item["lake"]).scan()
    dm,full = build_pair(registry)
    official = OfficialOB(registry)
    record = dict(item)
    for result in (dm,full):
        compiler = compile_ob(result,official)
        report = release(result,compiler,path/result.mode)
        check = report["validation"]
        require(check["passed"] and check["ossie"]==3 and check["eob_errors"]==0
                and check["wg_duckdb_validation"]=="PASSED" and check["rows"],"target verification")
        record[result.mode] = report
        if result is dm:
            start = perf_counter()
            control = compile_ob(dm,official)
            outcome = compile_control(compiler.last_readback,control,path/"control")
            require(outcome.status=="COMPILED",outcome.reasons)
            require(outcome.report.readback_hash==report["readback_hash"],"control added semantics")
            invalid = [compile_control(bad,control,path/"corrupt") for bad in (
                {},{"ontology":[]},{"semantic_model":{"datasets":[None]},"ontology":{},"mapping":{}})]
            require(all(x.status==E0_UNRECOVERABLE and x.reasons for x in invalid),"unreported corruption")
            record["e0"] = dict(status=outcome.status,readback_hash=outcome.report.readback_hash,
                changed=outcome.report.changed,omitted=outcome.report.omitted,seconds=perf_counter()-start,
                corrupt=[dict(status=x.status,reasons=x.reasons) for x in invalid])
    return record


def main():
    isolate(__spec__.name)
    requested = set(sys.argv[1:])
    items = manifest("ob_dev18")
    if not requested:
        with subprocess.Popen([sys.executable,"-B","-m",__spec__.name,"--worker","biomedical"]) as bio:
            _run(items,{x["lake"] for x in items if x["lake"]!="biomedical"})
            require(bio.wait()==0,"isolated biomedical run")
    else:
        _run(items,requested)


def _run(items,requested):
    for item in items:
        lake = item["lake"]
        if requested and lake not in requested:
            continue
        if lake in ("biomedical","astronomy","108449512") and "--worker" not in requested:
            subprocess.run([sys.executable,"-B","-m",__spec__.name,"--worker",lake],check=True)
            continue
        start = perf_counter()
        print(lake,"start",flush=True)
        with TemporaryDirectory(dir=OUT) as path:
            record = run(item,Path(path))
        save(OUT/"ob"/(lake+".json"),record)
        print(lake,"PASS",round(perf_counter()-start,2),flush=True)


if __name__=="__main__":
    main()
