"""Seven public files only. The held-out task interface is never needed here."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from witnessgraph.build import build_pair, compile_dab
from witnessgraph.registry import SourceRegistry
from witnessgraph.verify.indexes import ColumnarIndex
from witnessgraph.verify.signatures import SignatureSpec
from wg_experiments.controls.verify_direct import verify_direct
from wg_experiments.validation.official import CONTEXT, PUBLIC, catalog
from wg_experiments.validation.physical_checks import _ATOMS, _CONTEXT_SQL
from .common import OUT, isolate, manifest, release, require, save

DIGEST = "a5f11f0efcce84ec725db87bae99c7740b596ea60802eea480fb140b6420c9ab"


def dev_digest():
    frozen = manifest("dab_dev80")
    ids = frozen["ids"]
    require(len(set(ids))==len(ids)==80 and ids==sorted(ids,key=int),"dev ID order")
    value = sha256(("\n".join(ids)+"\n").encode()).hexdigest()
    require(value==DIGEST==frozen["sha256"],"public dev digest")
    return value


def workload(recovered):
    with duckdb.connect(config={"threads":8}) as db:
        for name,file in (("payments","payments.csv"),("merchants","merchant_data.json")):
            db.register(name,recovered[file].tables[0].scan())
        targets = recovered["fees.json"].tables[0].scan()
        facts = db.sql(_CONTEXT_SQL).to_arrow_table()
        spec = SignatureSpec(("card_scheme","account_type","merchant_category_code","capture_delay",
                              "is_credit","aci","domestic"),context=("volume","risk"),measures=("euros",),
                             business_id="psp_reference",scope="annual-input/natural-month/empty-wildcard")
        all_atoms = (1<<len(_ATOMS))-1
        programs = [all_atoms,*(all_atoms^(1<<i) for i in range(1,len(_ATOMS)))]
        with ColumnarIndex(facts,con=db) as index:
            return verify_direct(index,targets,spec,_ATOMS,programs,target_id="ID")


def run(path,*,paired):
    results = build_pair(SourceRegistry(CONTEXT,PUBLIC).scan())
    record = {}
    if paired:
        record["pair"] = workload(results[0].recovered)
    for result in results:
        compiler = compile_dab(result,catalog)
        data = release(result,compiler,path/result.mode)
        report = data["validation"]
        require(report["passed"] and report["complete"]==report["roots"] and report["sources"]==7
                and report["p50"]<=8000 and report["p95"]<=16000 and report["truncation"]==0,"catalog gate")
        require({s["name"] for s in compiler.last_readback["sources"]}==set(PUBLIC),"public inventory")
        if result.mode=="l0_full":
            require(0<report["executable"]<report["complete"],"incomplete execution separation")
        record[result.mode] = data
    return record


def main():
    isolate(__spec__.name)
    with TemporaryDirectory(dir=OUT) as path:
        record = run(Path(path)/"first",paired=True)
        repeat = run(Path(path)/"second",paired=False)
    record["repeat"] = {m:{k:item[k] for k in ("native_hash","snapshot_id")} for m,item in repeat.items()}
    require(all(record[m][k]==value for m,row in record["repeat"].items() for k,value in row.items()),
            "different digest under same inputs")
    record["digest"] = dev_digest()
    save(OUT/"dab.json",record)
    print("public contract PASS",record["pair"],flush=True)


if __name__=="__main__":
    main()
