"""One task-blind subprocess per (arm, CSV). No scoring imports or reference paths."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter
import traceback
from uuid import uuid4

from .common import ARMS, CSV, OUT, ROOT, build_revision, configure, digest, parser, save, units, verify

PORTS = (18188, 18166, 18080, 8001, 8002, 8003)


def options(arm, base_url):
    auto = arm == ARMS[1]
    flags = {k: os.environ.get(k, "1") if auto else "0" for k in ("WG_NEURAL", "WG_DECISION")}
    if set(flags.values()) - {"0", "1"}:
        raise ValueError("invalid WG switches")
    for key in ("WG_EMBED_MODEL", "WG_RERANK_MODEL", "WG_DECISION_MODEL"):
        if auto and key in os.environ:
            flags[key] = os.environ[key]
    return dict(mode=arm if auto else "l0_full", workers=1,
                base_url=base_url if auto else None, env=flags)


def registry_for(folder, unit):
    from witnessgraph.ir import Completeness
    from witnessgraph.registry import SourceRegistry
    return SourceRegistry(folder, allowed=[unit + ".csv"]).scan(completeness=Completeness.SAMPLE)


def produce(registry, info, run, client):
    from witnessgraph.build import build
    from witnessgraph.compiler.dab import DABCompiler
    from witnessgraph.induction.client import COUNTERS, get_neural_stats
    result = build(registry, mode=info["options"]["mode"], llm_client=client, workers=1)
    usage = result.llm_usage or dict.fromkeys(COUNTERS, 0) | {"endpoint_used": None}
    epochs = list(result.epoch_telemetry) or [dict(epoch=0, llm_usage=usage)]
    info.update(llm_usage=usage, neural_usage=get_neural_stats(), epochs=epochs, timings=result.timings,
                degraded=bool(any("fallback" in e for e in epochs) or usage["transport_errors"]
                              or get_neural_stats()["errors"]))
    # Use the built-in contract compiler for release gates. Score the native patch.
    compiler = DABCompiler()
    snap = result.release(run, compiler)
    info.update(snapshot_id=snap.id, native_hash=snap.native_hash, target=compiler.target,
                snapshots=[s.id for s in result.snapshots], validation=compiler.validation)


def worker(job):
    arm, unit, base_url = job
    if arm not in ARMS or unit not in units(CSV):
        raise ValueError("invalid job")
    configure(PORTS if arm == ARMS[1] else ())
    from witnessgraph.induction.client import QwenClient, get_neural_stats, reset_neural_stats
    from witnessgraph.registry import file_hash
    base = OUT / arm / unit
    start = perf_counter()
    opts = options(arm, base_url)
    os.environ.update(opts["env"])
    reset_neural_stats()
    info = dict(arm=arm, unit=unit, options=opts, attempt=uuid4().hex,
                started=datetime.now(timezone.utc).isoformat())
    client = None
    try:
        registry = registry_for(CSV, unit)
        sha = registry.sources[unit + ".csv"].sha256
        rev = build_revision()
        info.update(sha256=sha, revision=rev, manifest=registry.manifest_hash, completeness="SAMPLE")
        marker = base / "build.json"
        if marker.exists():
            try:
                old = json.loads(marker.read_bytes())
                if old["options"] == opts and old["manifest"] == info["manifest"]:
                    verify(base, old, arm, unit, sha, rev)
                    save(base / "status.json", dict(status="resumed", attempt=old["attempt"]))
                    return
            except (KeyError, ValueError, OSError, TypeError, IndexError) as exc:
                info["resume_rejected"] = str(exc)
        if arm == ARMS[1]:
            client = QwenClient(base_url, workers=1)
        produce(registry, info, base / "runs" / info["attempt"], client)
        if file_hash(CSV / (unit + ".csv")) != sha:
            raise ValueError("CSV changed during build")
        verify(base, info, arm, unit, sha, rev)
        info.update(seconds=perf_counter() - start, status="ok")
        save(marker, info)
        save(base / "status.json", dict(status="ok", attempt=info["attempt"]))
    except Exception:
        info.update(status="failed", seconds=perf_counter() - start, error=traceback.format_exc(),
                    neural_usage=get_neural_stats())
        if client:
            info.setdefault("llm_usage", client.usage)
            info["client_errors"] = client.errors
        save(base / "failures" / (info["attempt"] + ".json"), info)
        save(base / "status.json", info)
        raise


def launch(job):
    arm, unit, _ = job
    base = OUT / arm / unit
    base.mkdir(parents=True, exist_ok=True)
    start = perf_counter()
    with (base / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        save(base / "status.json", {"status": "running"})
        with (base / "worker.log").open("a") as log:
            proc = subprocess.run([sys.executable, "-B", "-m", "wg_experiments.vc_eval.build", "--worker"],
                                  input=json.dumps(job), text=True, stdout=log, stderr=log, cwd=ROOT)
        status = json.loads((base / "status.json").read_bytes())
        if proc.returncode or status["status"] not in ("ok", "resumed"):
            if status["status"] != "failed":
                status = dict(status="failed", returncode=proc.returncode, error="see worker.log")
                save(base / "status.json", status)
            info = status
        else:
            info = json.loads((base / "build.json").read_bytes())
        row = {k: info[k] for k in ("attempt", "snapshot_id", "seconds", "llm_usage", "neural_usage",
                                   "degraded", "error") if k in info}
        row.update(arm=arm, unit=unit, status=status["status"], wall_s=perf_counter() - start,
                   finished=datetime.now(timezone.utc).isoformat())
        with (base / "attempts.jsonl").open("a") as log:
            print(json.dumps(row, ensure_ascii=False), file=log)
        print(arm, unit, row["status"], round(row["wall_s"], 2), "s", flush=True)
        return row


def main():
    p = parser()
    p.add_argument("--jobs", type=int, choices=range(1, 5), default=4)
    p.add_argument("--base-url", default="auto")
    args = p.parse_args()
    if len(set(args.arms)) != len(args.arms):
        p.error("duplicate arms")
    names = units(CSV, args.units)
    configure(PORTS if ARMS[1] in args.arms else ())
    from witnessgraph.induction.client import endpoints
    endpoints(args.base_url)
    jobs = [(arm, k, args.base_url) for arm in args.arms for k in names]
    start = perf_counter()
    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(launch, jobs))
    failures = [r for r in rows if r["status"] == "failed"]
    save(OUT / "last_build.json", dict(wall_s=perf_counter() - start, jobs=args.jobs,
                                       failed=len(failures), records=rows))
    print(len(rows), "jobs,", len(failures), "failed", flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        worker(json.load(sys.stdin))
    else:
        sys.exit(main())
