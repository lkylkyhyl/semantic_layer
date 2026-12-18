"""Full OntologyBench T1 (and T2) runner for the 3 unified Qwen3.8-27B baselines.

Baselines (all routed strictly to free 4-port Qwen3.8-27B LB http://127.0.0.1:18188):
1. `coding_agent_27b`: Official `eob_t1` `claude` method using Landlock-sandboxed `claude-qwen27b`.
2. `ogda_27b`: Official `eob_t1` `ogda` method (`ogda-ossie-adapted` + all 5 OB patches).
3. `evo_coldstart_27b`: Official cold-start synthetic-workload `EvoOntology-Builder` (`limit=12`)
   compiled deterministically via `evo_to_eob_ossie` and validated by official Ossie + `check_eob.py`.

Zero modifications to `OntologyBench/` source files. Each baseline writes to an isolated output dir
with official `summary.csv` so official `score_t1.py` and `score_report_11metrics.py` score all 3
identically with zero cache cross-contamination.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import yaml

from .common import (
    DEFAULT_LB_BASE_URL, DEFAULT_MODEL, assert_clean_builder_workspace, atomic_json,
    child_env, fresh_attempt, project_output, read_records, require_lb, sha256_tree,
)
from .converters import evo_to_eob_ossie
from .evo_coldstart_builder import build_evo_unit
from .nothink_proxy import NoThinkProxy, require_model_route

OB_FOLLOWUP_ROOT = Path(os.environ.get("EOB_FOLLOWUP_ROOT", "/data/workspace/yanmy/ontologybench_followup"))
OB_HARNESS = OB_FOLLOWUP_ROOT / "OntologyBench" / "harness"
OB_LAKE_DIR = Path(os.environ.get("EOB_LAKE_DIR", str(OB_FOLLOWUP_ROOT / "eob-lake")))
OB_GOLD_DIR = Path(os.environ.get("EOB_GOLD_DIR", str(OB_FOLLOWUP_ROOT / "OntologyBench-Data" / "gold-ontology")))
OB_META_DIR = Path(os.environ.get("EOB_EVAL_META_DIR", str(OB_FOLLOWUP_ROOT / "OntologyBench-Data" / "evaluation")))
OB_T1_HOME = Path(os.environ.get("EOB_T1_HOME", str(OB_FOLLOWUP_ROOT / ".home")))
AGENT_PY = OB_T1_HOME / "envs" / "agent" / "bin" / "python"
CLAUDE_QWEN27B_BIN = OB_FOLLOWUP_ROOT / "bin" / "claude-qwen27b"
EVO_REPO_DEFAULT = Path(os.environ.get("WG_EVO_REPO", "/data/workspace/yanmy/decision_eval_20261208/external/EvoOntology"))

_SUMMARY_LOCK = threading.Lock()
# Keep audit_failed distinct from invalid. The official main view can award
# credit for invalid bundles. A rejected attempt must stay at zero on resume.
_ZERO_SCORE_STATUSES = frozenset({"timeout", "format_error", "no_output", "audit_failed"})
_TERMINAL_FAILURES = _ZERO_SCORE_STATUSES | {"invalid"}


def discover_ob_units(lake_dir: Path = OB_LAKE_DIR, datasets: list[str] | None = None) -> list[tuple[str, str]]:
    """Return sorted list of `(dataset, unit)` pairs present in the materialized masked lake."""
    allowed = set(datasets) if datasets else None
    units: list[tuple[str, str]] = []
    for ds_dir in sorted(p for p in lake_dir.iterdir() if p.is_dir()):
        ds = ds_dir.name
        if allowed and ds not in allowed:
            continue
        for u_dir in sorted(p for p in ds_dir.iterdir() if p.is_dir()):
            units.append((ds, u_dir.name))
    return units


def write_isolated_models_yaml(path: Path, lb_base_url: str = DEFAULT_LB_BASE_URL, model: str = DEFAULT_MODEL) -> Path:
    """Create isolated EOB models.yaml mapping family `deepseek` to free local 4-port Qwen3.8-27B LB."""
    require_model_route(lb_base_url, model)
    cfg = {
        "families": {
            "deepseek": {
                "base_url": lb_base_url.rstrip("/"),
                "api_key_env": "WG_LOCAL_27B_KEY",
                "model": model,
                "ogda_model": model,
                "ogda_max_output_tokens": 0,
                "no_stop": False,
            },
        }
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    return path


def complete_bundle(eob_dir: Path, unit: str) -> bool:
    files = [eob_dir / f"{unit}.{k}.yaml" for k in ("semantic_model", "mapping", "ontology")]
    return not eob_dir.is_symlink() and all(not p.is_symlink() and p.is_file() and p.stat().st_size for p in files)


def _agent_diagnostics(info: dict[str, Any]) -> dict[str, Any]:
    """Separate CLI termination from official bundle validity and launcher exit."""
    if info.get("cli") != "claude" or info.get("model_id") != DEFAULT_MODEL:
        return {}
    # The local API also returns HTTP 500 for deterministic context overflows.
    # Require the actual budget arithmetic before treating one as terminal.
    limit = re.match(
        r"API Error: \d{3}\b.*?maximum context length is (\d+) tokens.*?"
        r"requested (\d+) output tokens.*?contains at least (\d+) input tokens",
        str(info.get("result", "")), re.I | re.S,
    )
    exceeded = False
    if limit and info.get("exit") == 1 and info.get("timed_out") is False:
        ceiling, output, prompt = map(int, limit.groups())
        exceeded = 0 < ceiling < prompt + output
    return {"agent_exit": info.get("exit"), "context_limit_exceeded": exceeded}


def _restore_agent_outcome(rec: dict[str, Any], unit_dir: Path) -> dict[str, Any]:
    """Reconcile legacy rows with their own official run, leaving the JSONL intact."""
    if (rec.get("baseline") != "coding_agent_27b" or rec.get("returncode") != 0
            or rec.get("out_dir") != str(unit_dir) or "agent_exit" in rec):
        return rec
    try:
        saved = json.loads(project_output(unit_dir / "run.json").read_bytes())
        spec, result = saved["spec"], saved["result"]
        info = result["convert"]
        if (spec["method"] != "claude" or spec["out"] != str(unit_dir)
                or any(spec[k] != rec[k] for k in ("dataset", "unit"))
                or any(result[k] != rec[k] for k in ("seconds", "usage"))
                or not isinstance(info, dict) or info["audit"]["clean"] != rec["audit_clean"]):
            return rec
    except (KeyError, TypeError, ValueError, OSError):
        return rec
    diagnostics = _agent_diagnostics(info)
    if (rec["status"] == "failed" and result.get("status") == "no_output"
            and rec["audit_clean"] is True and diagnostics.get("context_limit_exceeded")
            and not complete_bundle(unit_dir / "eob", rec["unit"])):
        # Older queues marked every nonzero no-output exit as a worker fault.
        # Keep this official zero instead of granting a second generation.
        return {**rec, **diagnostics, "status": "no_output"}
    return {**rec, **diagnostics}


def _validate_eob_bundle(eob_dir: Path, unit: str) -> tuple[str, dict[str, Any], bool]:
    if not complete_bundle(eob_dir, unit):
        return "Missing bundle", {}, False
    guide_dir = OB_HARNESS / "guide"
    ossie_dir = guide_dir / "ossie"
    py = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    chk = subprocess.run([py, str(guide_dir / "check_eob.py"), str(eob_dir), unit],
                         env=child_env(), capture_output=True, text=True, timeout=120)
    check_line = (chk.stdout.strip().splitlines() or [chk.stderr.strip() or "check_eob error"])[-1]
    ossie_res: dict[str, Any] = {}
    for kind, schema in (
        ("semantic_model", None),
        ("ontology", "ontology/ontology.json"),
        ("mapping", "ontology/mapping.json"),
    ):
        argv = [py, str(ossie_dir / "validation" / "validate.py")]
        if schema:
            argv += ["--schema", str(ossie_dir / schema)]
        argv.append(str(eob_dir / f"{unit}.{kind}.yaml"))
        done = subprocess.run(argv, env=child_env(), capture_output=True, text=True, timeout=120)
        if done.returncode == 0 and "Validation PASSED" in done.stdout:
            ossie_res[kind] = "PASSED"
        else:
            ossie_res[kind] = [ln for ln in (done.stdout + "\n" + done.stderr).splitlines() if ln.strip()][:5]
    is_valid = chk.returncode == 0 and all(v == "PASSED" for v in ossie_res.values()) and check_line.endswith(" 0 errors")
    return check_line, ossie_res, is_valid


def _run_eob_t1_official(
    *,
    method_flag: str,
    baseline_label: str,
    dataset: str,
    unit: str,
    lake_dir: Path,
    out_unit_dir: Path,
    models_yaml: Path,
    timeout_sec: int,
    budget_tokens: int | None = None,
    extra_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Invoke official `python -m eob_t1 run` without modifying OntologyBench source files."""
    t0 = time.time()
    assert_clean_builder_workspace(lake_dir / dataset / unit)
    if method_flag not in {"claude", "ogda"}:
        raise ValueError("Unknown builder")
    family = yaml.safe_load(models_yaml.read_text())["families"]["deepseek"]
    require_model_route(family["base_url"], family["model"])
    if family.get("ogda_model") != DEFAULT_MODEL or family.get("base_url_env"):
        raise ValueError("Invalid model config")
    fresh_attempt(out_unit_dir)
    env = child_env()
    env.update(
        {
            "EOB_T1_HOME": str(OB_T1_HOME),
            "EOB_MODELS_CONFIG": str(models_yaml),
            "WG_LOCAL_27B_KEY": "free-local-27b",
            "EOB_PYTHON_BIN": str(AGENT_PY),
            "EOB_CLAUDE_BIN": str(CLAUDE_QWEN27B_BIN),
            "EOB_CLI_MODEL_CLAUDE_DEEPSEEK": DEFAULT_MODEL,
            "LITELLM_LOCAL_MODEL_COST_MAP": "True",
            "PYTHONPATH": str(OB_HARNESS),
            "NO_PROXY": "127.0.0.1,localhost,::1",
            "no_proxy": "127.0.0.1,localhost,::1",
        }
    )
    opts = dict(extra_options or {})
    opts["timeout"] = timeout_sec
    if method_flag == "ogda":
        opts.setdefault("timeout_seconds", 480)
    if method_flag == "claude":
        opts["effort"] = "low"
        opts["model_id"] = DEFAULT_MODEL

    py = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    cmd = [
        py,
        "-m",
        "eob_t1",
        "run",
        "--method",
        method_flag,
        "--model",
        "deepseek",
        "--dataset",
        dataset,
        "--unit",
        unit,
        "--lake",
        str(lake_dir),
        "--out",
        str(out_unit_dir),
        "--options",
        json.dumps(opts),
    ]
    if budget_tokens is not None:
        cmd += ["--budget", str(budget_tokens)]

    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout_sec + 180, check=False)
    elapsed = round(time.time() - t0, 2)
    # Authoritative status comes from official `eob_t1` `run.json` (proc.returncode can be 0 even on timeout!)
    parsed: dict[str, Any] = {}
    run_json_path = out_unit_dir / "run.json"
    if run_json_path.is_file():
        try:
            rj = json.loads(run_json_path.read_text(encoding="utf-8"))
            if isinstance(rj.get("result"), dict):
                parsed = rj["result"]
        except Exception:
            parsed = {}
    status = str(parsed.get("status") or "failed")
    conversion = parsed.get("convert") or {}
    diagnostics = _agent_diagnostics(conversion) if method_flag == "claude" else {}
    audit_clean = (conversion.get("audit") or {}).get("clean")
    if audit_clean is False:
        status = "audit_failed"
    elif conversion.get("exit") and not conversion.get("timed_out") and status == "no_output":
        if not (proc.returncode == 0 and audit_clean is True and diagnostics.get("context_limit_exceeded")):
            status = "failed"
    eob_dir = out_unit_dir / "eob"
    has_eob = complete_bundle(eob_dir, unit)
    if status == "ok" and not has_eob:
        status = "no_output"
    return {
        "baseline": baseline_label,
        "dataset": dataset,
        "unit": unit,
        "status": status,
        "audit_clean": audit_clean,
        "returncode": proc.returncode,
        **diagnostics,
        "seconds": parsed.get("seconds", elapsed),
        "usage": parsed.get("usage", {}),
        "detail": (parsed.get("detail") or proc.stderr[-500:] or "")[:500],
        "out_dir": str(out_unit_dir),
    }


def _run_evo_coldstart_ob_unit(
    *,
    dataset: str,
    unit: str,
    lake_dir: Path,
    out_unit_dir: Path,
    evo_repo_root: Path,
    lb_base_url: str,
    explore_turns: int,
    commit_turns: int,
    timeout_sec: int = 1800,
) -> dict[str, Any]:
    """Run EvoOntology cold-start builder on one masked OB lake unit and compile to Ossie+EOB."""
    t0 = time.time()
    fresh_attempt(out_unit_dir)
    unit_lake = lake_dir / dataset / unit
    assert_clean_builder_workspace(unit_lake)

    # Copy unit lake into isolated read-only work dir so builder never touches original lake
    work_lake = out_unit_dir / "work_lake"
    if work_lake.exists():
        shutil.rmtree(work_lake)
    shutil.copytree(unit_lake, work_lake)
    for p in work_lake.rglob("*"):
        if p.is_file():
            p.chmod(0o444)

    evo_store = out_unit_dir / "evo_store"
    build_meta = build_evo_unit(
        work_lake,
        evo_store,
        unit_name=f"{dataset}/{unit}",
        evo_repo_root=evo_repo_root,
        base_url=lb_base_url,
        model=DEFAULT_MODEL,
        python_bin=str(AGENT_PY if AGENT_PY.exists() else sys.executable),
        explore_turns=explore_turns,
        commit_turns=commit_turns,
        workload_limit=12,
        wall_timeout=timeout_sec,
    )

    if not build_meta.get("validated_final"):
        shutil.rmtree(work_lake, ignore_errors=True)
        return {"baseline": "evo_coldstart_27b", "dataset": dataset, "unit": unit,
                "status": build_meta.get("status", "invalid"),
                "detail": build_meta.get("detail", "Cold-start protocol or store validation failed"),
                "seconds": round(time.time()-t0, 2), "usage": build_meta["usage"]}
    eob_dir = out_unit_dir / "eob"
    conv_stats = evo_to_eob_ossie(
        evo_store / "versions" / "ontology_v0",
        work_lake,
        dataset=dataset,
        unit=unit,
        out_dir=eob_dir,
        model_label=f"evo_coldstart:{DEFAULT_MODEL}",
    )
    check_line, ossie_res, is_valid = _validate_eob_bundle(eob_dir, unit)
    status = "ok" if is_valid and conv_stats["concept_mappings"] else "format_error"
    run_info = {
        "baseline": "evo_coldstart_27b",
        "dataset": dataset,
        "unit": unit,
        "status": status,
        "seconds": round(time.time() - t0, 2),
        "usage": build_meta.get("usage", {}),
        "convert": {"stats": conv_stats, "check_eob": check_line, "ossie": ossie_res},
        "detail": check_line,
        "out_dir": str(out_unit_dir),
    }
    (out_unit_dir / "result.json").write_text(json.dumps(run_info, indent=2, ensure_ascii=False), encoding="utf-8")
    shutil.rmtree(work_lake, ignore_errors=True)
    return run_info


def _write_ob_summary_csv(baseline_root: Path, method_tag: str, model_tag: str, records: list[dict[str, Any]]) -> Path:
    """Write official `summary.csv` matching OntologyBench `score_t1.py` schema exactly."""
    summary_path = baseline_root / "summary.csv"
    fields = ["method", "model", "dataset", "unit", "status", "audit_clean", "eob_dir", "check_eob"]
    with open(summary_path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in sorted(records, key=lambda x: (x["dataset"], x["unit"])):
            w.writerow(
                {
                    "method": method_tag,
                    "model": model_tag,
                    "dataset": r["dataset"],
                    "unit": r["unit"],
                    "status": r["status"],
                    "audit_clean": "" if r.get("audit_clean") is None else str(r["audit_clean"]),
                    "eob_dir": "eob",
                    "check_eob": str(r.get("detail", "")).replace("\n", " ")[:240],
                }
            )
    return summary_path


def _prediction_yaml_error(path: Path, error: str) -> bool:
    """Match the official parser's diagnostic against the submitted semantic model."""
    if not error.startswith(("ScannerError:", "ParserError:", "ComposerError:", "ConstructorError:")):
        return False
    try:
        yaml.safe_load(project_output(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        return error == f"{type(exc).__name__}: {exc}"[:300]
    except (OSError, UnicodeError, RecursionError):
        return False
    return False


def run_ob_suite(
    *,
    baselines: list[str],
    out_root: Path,
    lake_dir: Path = OB_LAKE_DIR,
    datasets: list[str] | None = None,
    units_filter: list[str] | None = None,
    workers: int = 4,
    timeout_sec: int = 1800,
    ogda_max_passes: int = 12,
    ogda_budget: int = 1_500_000,
    evo_explore_turns: int = 8,
    evo_commit_turns: int = 10,
    lb_base_url: str = DEFAULT_LB_BASE_URL,
    evo_repo_root: Path = EVO_REPO_DEFAULT,
    score_after: bool = True,
) -> dict[str, Any]:
    """Run selected baselines on OntologyBench T1 (resumable, isolated per baseline) and score with official score_t1.py."""
    require_lb(lb_base_url)
    if not baselines or not set(baselines) <= {"coding_agent_27b", "ogda_27b", "evo_coldstart_27b"}:
        raise ValueError("Unknown or empty OB baseline list")
    out_root = project_output(out_root)
    all_units = discover_ob_units(lake_dir, datasets=datasets)
    if units_filter:
        uf = set(units_filter)
        all_units = [(ds, u) for ds, u in all_units if u in uf or f"{ds}/{u}" in uf]
    if not all_units:
        raise ValueError("No OB units selected")
    if not datasets and not units_filter and lake_dir == OB_LAKE_DIR:
        if Counter(ds for ds, _ in all_units) != {"bi-bench": 83, "fdabench": 10, "kramabench": 6}:
            raise ValueError("Incomplete OB materialization")
    for ds, u in all_units:
        assert_clean_builder_workspace(lake_dir/ds/u)
    out_root.mkdir(parents=True, exist_ok=True)
    models_yaml = write_isolated_models_yaml(out_root / "models_qwen27b.yaml", lb_base_url=lb_base_url)

    ogda_proxy: NoThinkProxy | None = None
    ogda_models_yaml = models_yaml
    if "ogda_27b" in baselines:
        ogda_proxy = NoThinkProxy(lb_base_url)
        ogda_proxy_url = ogda_proxy.start()
        ogda_models_yaml = write_isolated_models_yaml(out_root / "models_ogda_nothink_qwen27b.yaml", lb_base_url=ogda_proxy_url)

    # Map each baseline to official `eob_t1` directory layout: <baseline_root>/runs/<method_tag>-<model_tag>/<dataset>-<unit>
    method_meta = {
        "coding_agent_27b": ("claude", "qwen27b"),
        "ogda_27b": ("ogda", "qwen27b"),
        "evo_coldstart_27b": ("evo", "qwen27b"),
    }

    overall: dict[str, Any] = {}
    try:
      for bl in baselines:
        mtag, modtag = method_meta[bl]
        bl_root = out_root / bl
        bl_root.mkdir(parents=True, exist_ok=True)
        run_log = bl_root / "records.jsonl"

        existing: dict[tuple[str, str], dict[str, Any]] = {}
        latest = {(r["dataset"], r["unit"]): r for r in read_records(run_log)}
        for ds, u in all_units:
            rec = latest.get((ds, u), {})
            unit_eob = bl_root / "runs" / f"{mtag}-{modtag}" / f"{ds}-{u}" / "eob"
            if bl == "coding_agent_27b" and rec:
                rec = _restore_agent_outcome(rec, unit_eob.parent)
            if (rec.get("status") == "ok" and complete_bundle(unit_eob, u)
                    and rec.get("artifact_sha256") == sha256_tree(unit_eob)):
                existing[(ds, u)] = rec
            elif rec.get("status") in _TERMINAL_FAILURES:
                existing[(ds, u)] = rec

        todo = [(ds, u) for ds, u in all_units if (ds, u) not in existing]
        print(f"[OB][{bl}] total={len(all_units)} retained={len(existing)} todo={len(todo)}", flush=True)

        def _exec_one(pair: tuple[str, str]) -> dict[str, Any]:
            ds, u = pair
            unit_out = bl_root / "runs" / f"{mtag}-{modtag}" / f"{ds}-{u}"
            if bl == "coding_agent_27b":
                return _run_eob_t1_official(
                    method_flag="claude",
                    baseline_label=bl,
                    dataset=ds,
                    unit=u,
                    lake_dir=lake_dir,
                    out_unit_dir=unit_out,
                    models_yaml=models_yaml,
                    timeout_sec=timeout_sec,
                )
            if bl == "ogda_27b":
                return _run_eob_t1_official(
                    method_flag="ogda",
                    baseline_label=bl,
                    dataset=ds,
                    unit=u,
                    lake_dir=lake_dir,
                    out_unit_dir=unit_out,
                    models_yaml=ogda_models_yaml,
                    timeout_sec=timeout_sec,
                    budget_tokens=ogda_budget,
                    extra_options={"max_passes": ogda_max_passes, "max_steps": 20},
                )
            if bl == "evo_coldstart_27b":
                return _run_evo_coldstart_ob_unit(
                    dataset=ds,
                    unit=u,
                    lake_dir=lake_dir,
                    out_unit_dir=unit_out,
                    evo_repo_root=evo_repo_root,
                    lb_base_url=lb_base_url,
                    explore_turns=evo_explore_turns,
                    commit_turns=evo_commit_turns,
                    timeout_sec=timeout_sec,
                )
            raise ValueError(f"Unknown baseline: {bl}")

        results_map = dict(existing)
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(_exec_one, pair): pair for pair in todo}
            for fut in as_completed(futs):
                pair = futs[fut]
                try:
                    rec = fut.result()
                except Exception as exc:  # noqa: BLE001
                    rec = {
                        "baseline": bl,
                        "dataset": pair[0],
                        "unit": pair[1],
                        "status": "failed",
                        "seconds": 0.0,
                        "detail": f"{type(exc).__name__}: {exc}",
                    }
                if rec["status"] == "ok":
                    rec["artifact_sha256"] = sha256_tree(Path(rec["out_dir"])/"eob")
                results_map[pair] = rec
                with _SUMMARY_LOCK:
                    with open(run_log, "a", encoding="utf-8") as fh:
                        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                print(
                    f"[OB][{bl}] {pair[0]}/{pair[1]} -> {rec['status']} ({rec.get('seconds')}s)",
                    flush=True,
                )

        all_recs = list(results_map.values())
        _write_ob_summary_csv(bl_root, mtag, modtag, all_recs)

        score_info: dict[str, Any] = {}
        if score_after:
            score_out = bl_root / "scores-11metrics"
            py = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
            env = child_env()
            env["PYTHONPATH"] = str(OB_HARNESS)
            score_out.mkdir(parents=True, exist_ok=True)
            # The official scorer otherwise reuses even missing predictions after a retry.
            old_scores = score_out / "runs.jsonl"
            if old_scores.exists():
                old_scores.replace(score_out / "runs.previous.jsonl")
            s_proc = subprocess.run(
                [
                    py,
                    str(Path(__file__).resolve().parents[1] / "bin" / "score_ob.py"),
                    "--t1-dir",
                    str(bl_root),
                    "--out-dir",
                    str(score_out),
                    "--gold-dir",
                    str(OB_GOLD_DIR),
                    "--lake-dir",
                    str(lake_dir),
                    "--meta-dir",
                    str(OB_META_DIR),
                    "--jobs",
                    str(min(workers * 2, 8)),
                    "--rescore", "--fresh-parse",
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
                timeout=14400,
            )
            r_proc = subprocess.run(
                [py, str(OB_HARNESS / "scripts" / "score_report_11metrics.py"), "--in-dir", str(score_out)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
                timeout=600,
            )
            (bl_root / "score_t1.log").write_text(s_proc.stdout + "\n" + s_proc.stderr, encoding="utf-8")
            scored = {(r["dataset"], r["unit"]): r for r in read_records(old_scores)}
            missing = [p for p, rec in results_map.items()
                       if p not in scored or (rec["status"] == "ok" and scored[p].get("score") is None)]
            parse_errors = {}
            prediction_parse_errors = {}
            for key, result in scored.items():
                error = ((result.get("score") or {}).get("parse") or {}).get("error")
                if not error or str(error).startswith(("built ontology not loadable:", "parse check timeout")):
                    continue
                # The collector keeps partial files even after a timeout. Only attribute
                # a failure to a zero-scoring prediction if its own YAML reproduces it.
                ds, u = key
                status = results_map.get(key, {}).get("status")
                submitted = bl_root / "runs" / f"{mtag}-{modtag}" / f"{ds}-{u}" / "eob" / f"{u}.semantic_model.yaml"
                if (status in _ZERO_SCORE_STATUSES and result.get("status") == status
                        and _prediction_yaml_error(submitted, str(error))):
                    prediction_parse_errors["/".join(key)] = str(error)[:300]
                else:
                    parse_errors["/".join(key)] = str(error)[:300]
            (bl_root / "score_report.txt").write_text(r_proc.stdout + "\n" + r_proc.stderr, encoding="utf-8")
            score_info = {
                "score_t1_rc": s_proc.returncode,
                "report_rc": r_proc.returncode,
                "score_dir": str(score_out),
                "records": len(scored),
                "missing": missing,
                "parse_errors": parse_errors,
                "prediction_parse_errors": prediction_parse_errors,
            }

        statuses = Counter(r["status"] for r in all_recs)
        errors = sum(n for status, n in statuses.items() if status != "ok" and status not in _TERMINAL_FAILURES)
        overall[bl] = {
            "total": len(all_recs), "ok": statuses["ok"], "errors": errors,
            "statuses": dict(sorted(statuses.items())), "score": score_info,
        }
        if bl == "coding_agent_27b":
            overall[bl]["nonzero_agent_exits"] = [
                {k: r.get(k) for k in ("dataset", "unit", "status", "agent_exit", "context_limit_exceeded")}
                for _, r in sorted(results_map.items()) if r.get("agent_exit")
            ]
        atomic_json(out_root / "ob_suite_summary.json", overall)
    finally:
        if ogda_proxy is not None:
            ogda_proxy.stop()

    return overall


def main() -> int:
    ap = argparse.ArgumentParser(description="Run unified 3-baseline OntologyBench T1 suite on Qwen3.8-27B")
    ap.add_argument("--baselines", nargs="+", default=["coding_agent_27b", "ogda_27b", "evo_coldstart_27b"])
    ap.add_argument("--out-root", required=True)
    ap.add_argument("--lake-dir", default=str(OB_LAKE_DIR))
    ap.add_argument("--datasets", nargs="*", default=None)
    ap.add_argument("--units", nargs="*", default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--ogda-max-passes", type=int, default=12)
    ap.add_argument("--ogda-budget", type=int, default=1_500_000)
    ap.add_argument("--evo-explore-turns", type=int, default=8)
    ap.add_argument("--evo-commit-turns", type=int, default=10)
    ap.add_argument("--no-score", action="store_true")
    args = ap.parse_args()
    summary = run_ob_suite(
        baselines=args.baselines,
        out_root=Path(args.out_root),
        lake_dir=Path(args.lake_dir),
        datasets=args.datasets,
        units_filter=args.units,
        workers=args.workers,
        timeout_sec=args.timeout,
        ogda_max_passes=args.ogda_max_passes,
        ogda_budget=args.ogda_budget,
        evo_explore_turns=args.evo_explore_turns,
        evo_commit_turns=args.evo_commit_turns,
        score_after=not args.no_score,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    for row in summary.values():
        score = row["score"]
        if row["errors"] or not row["ok"] or (score and (score["score_t1_rc"] or score["report_rc"] or score["missing"] or score["parse_errors"])):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
