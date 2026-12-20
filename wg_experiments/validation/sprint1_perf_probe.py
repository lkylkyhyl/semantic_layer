"""Run with the supplied interpreter and -m wg_experiments.validation.sprint1_perf_probe.

One fresh process per lake. Time starts before registry and ends after verification and
snapshot readback. Peak RSS includes a simultaneous isolated mapping-parser child.
"""
import argparse
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
K = ("astronomy","wildfire","biomedical","environment","legal","archeology")
B = {"npd":"unit_002", "rba":"unit_003", "library":"unit_045", "scenario_e/paper":"unit_028"}
F = ("superstore","genes")
BI = ("108449512","302735597","101248502")
LAKES = (*K,*BI,*F,"context",*B)
TARGETS = {"astronomy":20.0,"108449512":10.0,"context":3.0}


def _rss(pid):
    try:
        with open(f"/proc/{pid}/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") // 1024
    except (FileNotFoundError,ProcessLookupError):
        return 0


def _sample(done, peak):
    pid = os.getpid()
    children = Path(f"/proc/{pid}/task/{pid}/children")
    while not done.wait(.01):
        try:
            active = children.read_text().split()
        except FileNotFoundError:
            return
        if active:
            peak[0] = max(peak[0],_rss(pid)+sum(_rss(c) for c in active))


def probe(name, *, differential=False):
    import duckdb
    from witnessgraph.compiler.burr import BurrCompiler
    from witnessgraph.compiler.dab import DABCompiler, physical_contract
    from witnessgraph.compiler.ob import OBCompiler
    from witnessgraph.ir import Completeness, Stage
    from witnessgraph.recovery import recover
    from witnessgraph.recovery.folding import LogicalSourceView, canonical_events, fold_families
    from witnessgraph.registry import SourceRegistry
    from witnessgraph.runtime.snapshot import SnapshotStore
    from wg_experiments.controls.l0_dm import build_direct, packaged_schema
    from wg_experiments.validation.burr_reader import burr_reader
    from wg_experiments.validation.official import CONTEXT, LAKES, PACKAGED, PUBLIC, OfficialOB, catalog
    from wg_experiments.validation.physical_checks import ensure, packaged, signature_probe, structural

    if name in K:
        path = LAKES/"kramabench"/name
    elif name in B:
        path = PACKAGED/B[name]
    elif name=="context":
        path = CONTEXT
    else:
        path = LAKES/("fdabench" if name in F else "bi-bench")/name
    phases = {}
    peak,done = [0],Event()
    monitor = None
    if name in B:
        monitor = Thread(target=_sample,args=(done,peak),daemon=True)
        monitor.start()
    start = mark = perf_counter()

    def tick(label):
        nonlocal mark
        now = perf_counter()
        phases[label] = round(now-mark,6)
        mark = now

    con = duckdb.connect(config={"threads":8})
    reg = SourceRegistry(path,PUBLIC if name=="context" else None)
    reg.scan(completeness=Completeness.SAMPLE if name in B else Completeness.COMPLETE)
    if name in B:
        reg.register("schema.sql",completeness=Completeness.SCHEMA_ONLY)
    tick("registry")
    data = recover(reg,con)
    ensure(data.keys()==reg.sources.keys(),"incomplete source coverage")
    tables = [t for r in data.values() for t in r.tables]
    counts = [r.counts.check() for r in data.values()]
    report = dict(name=name,files=len(data),bytes=sum(reg.sizes.values()),tables=len(tables),
                  registered_resources=sum(not v.tables for v in data.values()),
                  rows=sum(c.accepted for c in counts),rejected=sum(c.rejected for c in counts),
                  fields=sum(len(t.headers) for t in tables))
    ensure(report["rejected"] == 0, f"unexpected rejected records in {name}")
    tick("recovery")
    if name in F or name in BI:
        report["structural"] = structural(name,data,con)
        tick("P1_P2")
    else:
        schema = None
        if name in K:
            if name=="astronomy":
                ensure(len(data)==1538 and len(tables)==1438, "physical inventory mismatch")
                folded = []
                for family in fold_families(tables):
                    logical = LogicalSourceView(family)
                    key = ("Timestamp",) if "Timestamp" in family.members[0].names else ()
                    event = canonical_events(logical,key,con=con)
                    folded.append(dict(members=len(family.members),rows=logical.rows,kind=event.kind.value,
                                       candidate_overlap=event.overlap,canonicalized=event.data is not None))
                report["families"] = folded
                ensure(sum(x["members"]==715 for x in folded)==2,"unexpected shard count")
                tick("fold")
            compiler = OBCompiler(OfficialOB(reg),data)
        elif name=="context":
            ensure(len(data)==7,"public allowlist")
            report["signatures"] = signature_probe(data,con,differential=differential)
            tick("P3_and_matching")
            compiler = DABCompiler(physical_contract(data),catalog)
        else:
            schema = packaged_schema(reg,data)
            info = dict(tables=len(schema.tables),columns=sum(len(t.columns) for t in schema.tables.values()),
                        foreign_keys=sum(len(t.foreign_keys) for t in schema.tables.values()),
                        bindable=sum(len(t.bindable_columns) for t in schema.tables.values()),
                        unsupported=schema.unsupported)
            ensure(not info["unsupported"], "unsupported DDL")
            if name=="npd":
                ensure((info["tables"],info["columns"])==(70,974),"incomplete DDL")
            if name=="rba":
                ensure(schema.resolve("scm").unavailable_columns==("unnamed:_32",) and not report["rows"],
                       "RBA export/DDL mismatch")
            info.update(packaged(name,data,con))
            report["ddl"] = info
            compiler = BurrCompiler(burr_reader,schema=schema)
            tick("DDL_diagnostics")
        direct = build_direct(reg,data,schema=schema,con=con)
        con.close()
        direct.discard_data()
        tick("L0_DM")
        with TemporaryDirectory(dir=ROOT/".tmp") as tmp:
            released = direct.release(tmp,compiler)
            manifest = SnapshotStore(tmp).load()
            ensure(manifest["snapshot"]["id"]==released.id and released.stage==Stage.RELEASED,"failed release")
            ensure(len(released.gates)==10,"missing gate")
            loss, = released.losses
            report.update(snapshot=released.id,native_hash=released.native_hash,stage=str(released.stage),
                          emitted=len(loss.emitted),omitted=len(loss.omitted),changed=len(loss.changed),
                          verification=compiler.validation)
            if name in K:
                ensure(sum(compiler.validation["rows"].values())==report["rows"],"projected rows changed")
        tick("gates_release_readback")
    if name in F or name in BI:
        con.close()
    stop = perf_counter()
    done.set()
    if monitor:
        monitor.join()
    report.update(phases=phases,seconds=round(stop-start,6),peak_rss_kib=max(peak[0],resource.getrusage(0).ru_maxrss))
    if name in TARGETS:
        report.update(target=TARGETS[name],under_target=(stop-start)<TARGETS[name])
    return report


def main():
    if not os.environ.get("WG_LANDLOCK"):
        os.execv(sys.executable,[sys.executable,"-B",str(ROOT/"wg_experiments/validation/isolated.py"),
                                 str(Path(__file__).resolve()),*sys.argv[1:]])
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker",choices=LAKES)
    parser.add_argument("--lakes",nargs="+",choices=LAKES,default=LAKES)
    parser.add_argument("--differential",action="store_true")
    parser.add_argument("--audit",action="store_true",help="audit under strace without a timing threshold")
    parser.add_argument("--out",default="SPRINT1_PERF.json")
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(probe(args.worker,differential=args.differential),ensure_ascii=False))
        return
    out = (ROOT/args.out).resolve()
    if ROOT not in out.parents:
        raise PermissionError("report must be project-local")
    rows = []
    for lake in args.lakes:
        cmd = [sys.executable,"-B",str(Path(__file__).resolve()),"--worker",lake]
        if args.differential:
            cmd.append("--differential")
        child = subprocess.run(cmd,cwd=ROOT,text=True,stdout=subprocess.PIPE,check=True)
        row = json.loads(child.stdout)
        rows.append(row)
        print(f"{lake:20} {row['seconds']:10.6f} s  {row['peak_rss_kib']/1024:9.2f} MiB  "
              f"{row['files']:4} sources  {row['rows']:9} rows  {row['rejected']} rejected",flush=True)
        tmp = out.with_suffix(".part")
        tmp.write_text(json.dumps(rows,sort_keys=True,indent=2,ensure_ascii=False)+"\n")
        os.replace(tmp,out)
    if not args.audit and any(not r.get("under_target",True) for r in rows):
        raise SystemExit("runtime target missed")


if __name__ == "__main__":
    main()
