"""Evaluation-side isolation and evidence collected from released, validated artifacts."""
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
from resource import getrusage, RUSAGE_SELF
import sys
from time import perf_counter

from witnessgraph.canonical import canonical_json
from witnessgraph.compiler.base import native_tables, Loss
from witnessgraph.ir import Completeness, View
from witnessgraph.runtime.snapshot import SnapshotStore

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/".tmp"/"phase1"
if run_id := os.environ.get("WG_PHASE1_RUN"):
    if not run_id.isalnum():
        raise ValueError("invalid run ID")
    OUT = OUT/run_id
FIELDS = ("requested_sources","registered_sources","parsed_sources","unverified_sources",
          "requested_fields","emitted_fields","omitted_fields","accepted_views","unsupported_views",
          "projection_losses","verified_components","timed_out_components")


def isolate(module):
    if os.environ.get("WG_LANDLOCK")!="1":
        script = ROOT/"wg_experiments"/"validation"/"isolated.py"
        os.execv(sys.executable,[sys.executable,"-B",str(script),"-m",module,*sys.argv[1:]])
    OUT.mkdir(parents=True,exist_ok=True)


# The context runner verifies the ordered ID digest separately, after both builds.
_SLICE_HASH = {
    "ob_dev18":"6efa80e6fac522ace219e9b2e34b1f8350047c8f71788c52c6e891ef36fc63fa",
    "burr_dev20":"a7636a57d2dea5f86469c03e75cca6885d1fecf212e6cdd96f82b4bc4687af29",
}


def manifest(name):
    raw = (ROOT/"wg_experiments"/"manifests"/(name+".json")).read_bytes()
    if name in _SLICE_HASH:
        require(sha256(raw).hexdigest()==_SLICE_HASH[name],"changed frozen slice "+name)
    return json.loads(raw)


def save(path,obj):
    path.parent.mkdir(exist_ok=True,parents=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(obj,indent=2,ensure_ascii=False)+"\n")
    tmp.replace(path)


def require(test,reason):
    if not test:
        raise AssertionError(reason)


def _inventory(build,compiler,loss):
    graph,schema = build.graph,build.schema
    sources,native = native_tables(graph)
    tables = {t.locator:t for r in build.recovered.values() for t in r.tables}
    require(set(build.registry.sources)==sources.keys()==build.recovered.keys(),"source registration")
    require(native=={k:(tuple((h.raw,h.name) for h in t.headers),t.rows) for k,t in tables.items()},
            "folded blocks do not exactly cover physical inventory")
    declarations = {k:canonical_json(t.declaration()) for k,t in schema.tables.items()} if schema else {}
    require(dict(graph.declarations)==declarations,"incomplete declaration")
    composite = 0
    if schema:
        for t in schema.tables.values():
            composite += sum(len(keys)>1 for keys in (t.primary_key,*t.unique))
            for fk in t.foreign_keys:
                require(tuple(zip(fk.columns,fk.referenced,strict=True))==tuple(fk.pairs),"FK order")
                composite += len(fk.columns)>1
    emitted = dict(loss.emitted)
    physical = sum(len(t.headers) for t in tables.values())
    if compiler.target=="ob":
        bound = {t.locator for b in compiler.bindings.values() for t in b.members}
        fields = sum(len(tables[k].headers) for k in bound)
    elif compiler.target=="burr":
        fields = sum(f"{name.rsplit('.',1)[-1]}.{c}" in emitted for name,t in schema.tables.items()
                     for c in t.bindable_columns)
    else:
        fields = sum(len(s["fields"])*len(s.get("members",[s["name"]])) for s in compiler.last_readback["sources"])
    require(fields<=physical,"physical field coverage")
    omitted = dict(loss.omitted)
    views = [o for o in graph.objects if isinstance(o,View)]
    semantic = {o.id for o in views if o.kind!="physical"}
    if compiler.target!="dab":
        require(semantic<=emitted.keys()|omitted.keys(),"unreported semantic view")
    unsupported = len(semantic & omitted.keys())
    if compiler.target=="ob":
        by_id = {o.id:p for p,o in sources.items()}
        unsupported += sum(v.kind=="physical" and not any(by_id[x] in emitted for x in v.sources)
                           for v in views)
    levels = Counter(r.completeness.value for r in build.recovered.values())
    incomplete = len(sources)-levels[Completeness.COMPLETE.value]
    failed = levels[Completeness.ABSENT.value]
    unavailable = Counter(r.status for r in build.recovered.values() if r.completeness==Completeness.ABSENT)
    solver = build.solver
    reasons = Counter(x for _,x in (*loss.changed,*loss.omitted) if x!=Loss.RENAMED)
    timed = sum(c["timed_out"] for c in solver.components)
    telemetry = dict(zip(FIELDS,(len(build.registry.sources),len(sources),len(sources)-failed,incomplete,
        physical,fields,physical-fields,len(views)-unsupported,unsupported,sum(reasons.values()),
        len(solver.components)-timed,timed),strict=True))
    return dict(telemetry=telemetry,completeness=levels,absent=unavailable,losses=reasons,renamed=sum(x==Loss.RENAMED for _,x in loss.changed),
                declarations=len(declarations),composite_declarations=composite,
                ddl_unsupported=len(schema.unsupported) if schema else 0,
                blocks=len(native),fold_members=sum(len(f.members) for f in build.families),
                solver_status=solver.status,cuts=len(solver.cuts),slots=len(solver.assignment),
                backbone=Counter(solver.backbone.values()))


def release(build,compiler,directory):
    start = perf_counter()
    snap = build.release(directory,compiler)
    record = SnapshotStore(directory).load()["snapshot"]
    require(record["id"]==snap.id and record["stage"]=="RELEASED","snapshot integrity")
    require([k for k,_ in snap.gates]==[f"G{i}" for i in range(10)],"incomplete commit")
    loss, = snap.losses
    path = directory/"snapshots"/snap.id/compiler.target
    projection = json.loads((path/"projection.json").read_text())
    require(all(k in projection["reasons"] for k,x in (*loss.changed,*loss.omitted) if x!=Loss.RENAMED),
            "unexplained loss")
    info = _inventory(build,compiler,loss)
    # Persist individual reason codes independently of the disposable target staging tree.
    changes = {k:[status,projection["reasons"].get(k)] for k,status in (*loss.changed,*loss.omitted)}
    save(OUT/"losses"/(snap.id+".json"),changes)
    info.update(gates=[k for k,_ in snap.gates],loss_log="losses/"+snap.id+".json",
                source_manifest=build.registry.manifest_hash)
    info.update(native_hash=snap.native_hash,snapshot_id=snap.id,readback_hash=loss.readback_hash,
                validation=compiler.validation,seconds={**build.timings,"release":perf_counter()-start},
                peak_process_kib=getrusage(RUSAGE_SELF).ru_maxrss)
    return info
