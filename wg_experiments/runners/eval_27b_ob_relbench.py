"""Task-blind OntologyBench RelBench T1 build + unmodified official 11-metric evaluation."""
from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
from time import perf_counter

from ..validation.isolated import ROOT, sandbox
from ..validation.official import BASE, FOLLOWUP, O, OfficialOB
from .phase3 import (
    ARMS,
    DECISION_PORTS,
    NEURAL_PORTS,
    PORTS,
    PYTHON,
    _environment,
    _verify,
    build_stats,
    fingerprint,
    save,
)

DEFAULT_RELBENCH_LAKE = Path("/tmp/yanmy_wg_datasets/eob-lake")
DEFAULT_SCRATCH_BUILDS = ROOT / ".tmp" / "ob_relbench_builds"


def _build_one_worker(lake_root: Path, unit: str, arm: str, build_dir: Path, base_url: str) -> dict:
    neural_on = os.environ.get("WG_NEURAL") == "1"
    decision_on = os.environ.get("WG_DECISION") == "1"
    sandbox(
        ports=(
            *(() if arm == "wg_l0_full" else PORTS),
            *(NEURAL_PORTS if neural_on else ()),
            *(DECISION_PORTS if decision_on else ()),
        )
    )
    _environment()
    from witnessgraph.build import build, compile_ob
    from witnessgraph.induction.client import COUNTERS, endpoints, get_neural_stats, reset_neural_stats
    from witnessgraph.registry import SourceRegistry

    reset_neural_stats()
    client = None
    if arm != "wg_l0_full":
        from witnessgraph.induction.client import QwenClient
        endpoints(base_url)
        client = QwenClient(base_url, workers=4)
    start = perf_counter()
    registry = SourceRegistry(lake_root / unit).scan()
    m2_tag = tuple(sorted((k, v) for k, v in os.environ.items() if k.startswith("WG_M2"))) if os.environ.get("WG_M2") == "1" else ()
    neural_tag = (
        os.environ.get("WG_NEURAL", "0"),
        os.environ.get("WG_EMBED_MODEL", ""),
        os.environ.get("WG_RERANK_MODEL", ""),
        *(("d2",) if decision_on else ()),
        *m2_tag,
    )
    from .revisions import versions
    build_rev = versions("ob").get("build_revision", "legacy")
    sig = fingerprint("ob_relbench_v14", build_rev, unit, arm, registry.manifest_hash, neural_tag)
    marker = build_dir / "build.json"
    if marker.is_file():
        info = json.loads(marker.read_bytes())
        if info.get("signature") == sig and not info.get("degraded"):
            _verify(build_dir, info)
            print(arm, unit, "resume", info["snapshot_id"], flush=True)
            return info

    build_dir.mkdir(parents=True, exist_ok=True)
    mode = "l0_full" if arm=="wg_l0_full" else arm
    res = build(registry,mode=mode,llm_client=client,workers=4)
    official = OfficialOB(registry)
    compiler = compile_ob(res, official)
    snap = res.release(build_dir, compiler)
    usage = res.llm_usage or dict.fromkeys(COUNTERS, 0) | dict(endpoint_used=None)
    epochs = list(res.epoch_telemetry) or [dict(epoch=0, llm_usage=usage)]
    info = dict(
        signature=sig,
        arm=arm,
        unit=unit,
        target="ob",
        manifest=registry.manifest_hash,
        snapshot_id=snap.id,
        native_hash=snap.native_hash,
        snapshots=[s.id for s in res.snapshots],
        validation=compiler.validation,
        epochs=epochs,
        llm_usage=usage,
        neural_usage=get_neural_stats(),
        seconds=perf_counter() - start,
        degraded=any("fallback" in e for e in epochs),
    )
    _verify(build_dir, info)
    save(marker, info)
    print(arm, unit, snap.stage, round(info["seconds"], 2), "s", usage["calls"], "calls", flush=True)
    return info


def _export(root: Path, arm: str, builds: list[tuple[dict, Path]]) -> None:
    tag = "qwen27b" if arm != "wg_l0_full" else "local"
    entries = []
    for info, path in builds:
        ds, unit = info["unit"].split("/")
        out = root / "runs" / f"{arm}-{tag}" / f"{ds}-{unit}" / "eob"
        out.mkdir(parents=True, exist_ok=True)
        for part in ("semantic_model", "ontology", "mapping"):
            src, dest = path / f"model.{part}.yaml", out / f"{unit}.{part}.yaml"
            if not dest.is_file() or src.read_bytes() != dest.read_bytes():
                tmp = dest.with_suffix(".part")
                copyfile(src, tmp)
                tmp.replace(dest)
        entries.append([arm, tag, ds, unit, "ok", "", "eob", "validated"])
    with (root / "summary.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow("method model dataset unit status audit_clean eob_dir check_eob".split())
        writer.writerows(entries)


def _score(root: Path, lake_root: Path, workers: int, builds: list[tuple[dict, Path]]) -> tuple[dict, dict]:
    if str(BASE) not in sys.path:
        sys.path.insert(0, str(BASE))
    from baselines_eval.ob_harness import AGENT_PY

    scores = root / "scores-11metrics"
    scores.mkdir(exist_ok=True)
    py = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    env = {
        k: os.environ[k]
        for k in ("PATH", "HOME", "XDG_CACHE_HOME", "TMPDIR", "TEMP", "TMP", "LD_LIBRARY_PATH", "LANG")
        if k in os.environ
    }
    scratch_tmp = Path("/tmp/yanmy_wg_datasets/eob_score_tmp")
    scratch_tmp.mkdir(parents=True, exist_ok=True)
    env.update(
        PYTHONPATH=str(O),
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONNOUSERSITE="1",
        TMPDIR=str(scratch_tmp),
        TEMP=str(scratch_tmp),
        TMP=str(scratch_tmp),
        EOB_CACHE=str(scratch_tmp / "eob-cache"),
        EOB_T1_DIR=str(root),
    )
    scorer = [
        py,
        "-B",
        str(BASE / "bin/score_ob.py"),
        "--t1-dir",
        str(root),
        "--out-dir",
        str(scores),
        "--gold-dir",
        str(FOLLOWUP / "OntologyBench-Data/gold-ontology"),
        "--lake-dir",
        str(lake_root),
        "--meta-dir",
        str(FOLLOWUP / "OntologyBench-Data/evaluation"),
        "--jobs",
        str(workers),
        "--rescore",
        "--fresh-parse",
    ]
    report = [py, "-B", str(O / "scripts/score_report_11metrics.py"), "--in-dir", str(scores)]
    for cmd, log, timeout in ((scorer, "score_t1.log", 7200), (report, "score_report.txt", 600)):
        with (root / log).open("w") as f:
            subprocess.run(cmd, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=timeout, check=True)
    with (scores / "scores_11metrics.csv").open() as f:
        rows = {(r["dataset"], r["unit"]): r for r in csv.DictReader(f)}
    with (scores / "by_config_11metrics.csv").open() as f:
        agg = list(csv.DictReader(f))[0]
    if len(rows) != len(builds):
        raise ValueError(f"Expected {len(builds)} scored units, got {len(rows)}")
    return rows, agg


def main() -> None:
    if sys.prefix != str(BASE / ".venv") and PYTHON.is_file():
        os.execv(PYTHON, [str(PYTHON), "-B", "-m", "wg_experiments.runners.eval_27b_ob_relbench", *sys.argv[1:]])
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker-unit", help="Internal single-unit worker mode")
    ap.add_argument("--worker-arm")
    ap.add_argument("--worker-build-dir", type=Path)
    ap.add_argument("--lake-root", type=Path, default=DEFAULT_RELBENCH_LAKE)
    ap.add_argument("--builds-root", type=Path, default=DEFAULT_SCRATCH_BUILDS)
    ap.add_argument("--arms", nargs="+", choices=ARMS, default=["wg_l0_full", "wg_27b_auto"])
    ap.add_argument("--units", nargs="*", help="Optional subset of relbench unit names (e.g. rel-f1)")
    ap.add_argument("--base-url", default="auto")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out-dir", type=Path, default=ROOT / "wg_experiments/results/v14_full_ob_relbench8")
    args = ap.parse_args()

    if args.worker_unit:
        _build_one_worker(args.lake_root, args.worker_unit, args.worker_arm, args.worker_build_dir, args.base_url)
        return

    rel_dir = args.lake_root / "relbench"
    avail = sorted(d.name for d in rel_dir.iterdir() if d.is_dir() and any(d.glob("*.parquet")))
    if args.units:
        avail = [u for u in avail if u in set(args.units)]
    if not avail:
        raise SystemExit(f"No materialized relbench units found under {rel_dir}")
    units = [f"relbench/{u}" for u in avail]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.builds_root.mkdir(parents=True, exist_ok=True)

    summary = {}
    for arm in args.arms:
        builds = []
        for unit in units:
            bdir = args.builds_root / arm / unit.replace("/", "__")
            cmd = [
                str(PYTHON),
                "-B",
                "-m",
                "wg_experiments.runners.eval_27b_ob_relbench",
                "--worker-unit",
                unit,
                "--worker-arm",
                arm,
                "--worker-build-dir",
                str(bdir),
                "--lake-root",
                str(args.lake_root),
                "--base-url",
                args.base_url,
            ]
            subprocess.run(cmd, env=os.environ.copy(), check=True)
            info = json.loads((bdir / "build.json").read_bytes())
            snap_out = _verify(bdir, info)
            builds.append((info, snap_out))
        root = args.out_dir / arm
        _export(root, arm, builds)
        rows, metrics = _score(root, args.lake_root, args.workers, builds)
        summary[arm] = dict(
            total=len(builds),
            valid=len(rows),
            errors=len(builds) - len(rows),
            units=units,
            metrics=metrics,
            per_unit={f"{ds}/{u}": r for (ds, u), r in rows.items()},
            **build_stats([i for i, _ in builds]),
        )
    save(args.out_dir / "summary.json", summary)
    print("DONE RelBench T1:", json.dumps({k: v["metrics"]["objective"] for k, v in summary.items()}))


if __name__ == "__main__":
    main()
