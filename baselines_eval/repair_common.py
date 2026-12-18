"""Versioned provenance, orthogonal diagnostics, and atomic staged scoring for Coding Agent repair runs.

Strictly additive: never modifies OntologyBench, Burr, WitnessGraph, or archived full_runs/.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

from .common import (
    DEFAULT_LB_BASE_URL,
    DEFAULT_MODEL,
    PROJECT,
    atomic_json,
    child_env,
    project_output,
    read_records,
    sha256_file,
    sha256_tree,
)
from .ob_harness import (
    AGENT_PY,
    OB_GOLD_DIR,
    OB_HARNESS,
    OB_META_DIR,
    _ZERO_SCORE_STATUSES,
    _prediction_yaml_error,
    complete_bundle,
)

OVERFLOW_RE = re.compile(
    r"API Error:\s*(\d{3})\b.*?maximum context length is (\d+) tokens.*?"
    r"requested (\d+) output tokens.*?contains at least (\d+) input tokens",
    re.I | re.S,
)


def sha256_json(obj: Any) -> str:
    payload = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def file_digests(paths: list[Path]) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in sorted({Path(x).resolve() for x in paths}):
        if p.is_file():
            out[str(p)] = sha256_file(p)
        elif p.is_dir():
            out[str(p)] = sha256_tree(p)
    return out


def env_fingerprint() -> dict[str, Any]:
    from importlib.metadata import PackageNotFoundError, version

    deps: dict[str, str | None] = {
        "python": platform.python_version(),
        "platform": f"{platform.system()}-{platform.machine()}",
    }
    for pkg in ("duckdb", "pyarrow", "pandas", "openpyxl", "PyYAML", "jsonschema", "rdflib", "sqlglot"):
        try:
            deps[pkg] = version(pkg)
        except PackageNotFoundError:
            deps[pkg] = None
    return deps


def compute_run_provenance(
    *,
    suite: str,
    arm: str,
    inputs_digest: str,
    model: str,
    prompt_text: str,
    helper_digests: dict[str, str],
    budget_cfg: dict[str, Any],
    code_files: list[Path],
    validator_files: list[Path],
    extra_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build deterministic content-addressed run signature per plan.md Section 4.1 & 4.2."""
    code_hashes = file_digests(code_files)
    val_hashes = file_digests(validator_files)
    env_info = env_fingerprint()
    prompt_hash = hashlib.sha256(prompt_text.encode("utf-8")).hexdigest()
    material = {
        "suite": suite,
        "arm": arm,
        "inputs_digest": inputs_digest,
        "model": model,
        "lb_base_url": DEFAULT_LB_BASE_URL,
        "prompt_sha256": prompt_hash,
        "helper_digests": helper_digests,
        "budget": budget_cfg,
        "code_digests": code_hashes,
        "validator_digests": val_hashes,
        "env": env_info,
        "extra": extra_config or {},
    }
    sig = sha256_json(material)
    return {
        "run_signature": sig,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        **material,
    }


def detect_context_overflow(text: str) -> dict[str, Any]:
    """Parse arithmetic-verified context-length overflow evidence from API error text."""
    m = OVERFLOW_RE.search(text or "")
    if not m:
        return {"detected": False, "http_status": None, "ceiling": 0, "requested_output": 0, "input_lower_bound": 0}
    status_code, ceiling, req_out, inp_lb = map(int, m.groups())
    arithmetic_ok = 0 < ceiling < inp_lb + req_out
    return {
        "detected": arithmetic_ok,
        "http_status": status_code,
        "ceiling": ceiling,
        "requested_output": req_out,
        "input_lower_bound": inp_lb,
    }


def parse_transcript_diagnostics(transcript_path: Path, stderr_path: Path | None = None) -> dict[str, Any]:
    """Extract orthogonal execution diagnostics from Claude Code stream-json transcript + stderr."""
    num_turns: int | None = None
    actual_usage: dict[str, Any] | None = None
    model_usage: dict[str, Any] = {}
    models_used: list[str] = []
    duration_ms: int | None = None
    result_text = ""
    tool_calls = 0
    tool_errors = 0
    denied_tools = 0
    input_peak_reported = 0
    overflow_events = 0
    overflow_lb = 0
    api_retries = 0
    assistant_msgs = 0

    if transcript_path.is_file():
        for raw_line in transcript_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not raw_line.strip():
                continue
            try:
                ev = json.loads(raw_line)
            except json.JSONDecodeError:
                continue
            if not isinstance(ev, dict):
                continue
            etype = ev.get("type")
            if etype == "assistant":
                assistant_msgs += 1
                msg = ev.get("message") or {}
                if isinstance(msg, dict):
                    u = msg.get("usage")
                    if isinstance(u, dict):
                        itok = int(u.get("input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0) + int(
                            u.get("cache_creation_input_tokens") or 0
                        )
                        if itok > input_peak_reported:
                            input_peak_reported = itok
                    for blk in msg.get("content") or []:
                        if isinstance(blk, dict) and blk.get("type") == "tool_use":
                            tool_calls += 1
            elif etype == "user":
                msg = ev.get("message") or {}
                if isinstance(msg, dict):
                    for blk in msg.get("content") or []:
                        if isinstance(blk, dict) and blk.get("type") == "tool_result":
                            if blk.get("is_error"):
                                tool_errors += 1
                                ctxt = str(blk.get("content") or "")
                                if "permission" in ctxt.lower() or "denied" in ctxt.lower() or "not allowed" in ctxt.lower():
                                    denied_tools += 1
            elif etype == "result":
                if isinstance(ev.get("usage"), dict) and ev["usage"]:
                    actual_usage = ev["usage"]
                if isinstance(ev.get("modelUsage"), dict):
                    model_usage = ev["modelUsage"]
                    models_used = sorted(model_usage.keys())
                if ev.get("num_turns") is not None:
                    num_turns = int(ev["num_turns"])
                if ev.get("duration_ms") is not None:
                    duration_ms = int(ev["duration_ms"])
                result_text = str(ev.get("result") or "")
                ov = detect_context_overflow(result_text)
                if ov["detected"]:
                    overflow_events += 1
                    overflow_lb = max(overflow_lb, ov["input_lower_bound"])
            elif etype == "system":
                txt = json.dumps(ev, ensure_ascii=False)
                if "retry" in txt.lower():
                    api_retries += 1
                ov = detect_context_overflow(txt)
                if ov["detected"]:
                    overflow_events += 1
                    overflow_lb = max(overflow_lb, ov["input_lower_bound"])

    if stderr_path and stderr_path.is_file():
        stxt = stderr_path.read_text(encoding="utf-8", errors="replace")
        for m in OVERFLOW_RE.finditer(stxt):
            _, ceiling, req_out, inp_lb = map(int, m.groups())
            if 0 < ceiling < inp_lb + req_out:
                overflow_events += 1
                overflow_lb = max(overflow_lb, inp_lb)
        retry_hits = len(re.findall(r"\bretry(?:ing)?\b", stxt, re.I))
        api_retries = max(api_retries, retry_hits)

    # Estimate input peak from transcript size only if API usage missing; keep separate from reported usage.
    transcript_bytes = transcript_path.stat().st_size if transcript_path.is_file() else 0
    return {
        "models_used": models_used,
        "usage": actual_usage,  # None if missing; never fabricate zero
        "model_usage": model_usage,
        "input_peak_reported": input_peak_reported if input_peak_reported else None,
        "transcript_bytes": transcript_bytes,
        "transcript_tokens_est": round(transcript_bytes / 4) if transcript_bytes else None,
        "num_turns": num_turns if num_turns is not None else assistant_msgs,
        "duration_ms": duration_ms,
        "tool_calls": tool_calls,
        "tool_errors": tool_errors,
        "denied_tools": denied_tools,
        "api_retries": api_retries,
        "context_limit_exceeded": overflow_events > 0,
        "overflow_events": overflow_events,
        "overflow_input_lower_bound": overflow_lb,
        "result_snippet": result_text[:300],
    }


def parse_helper_telemetry(telemetry_path: Path) -> dict[str, Any]:
    """Extract first_complete_sec, first_valid_sec, validation_rounds, and commit_count from helper telemetry."""
    first_complete_sec: float | None = None
    first_valid_sec: float | None = None
    validation_rounds = 0
    commits = 0
    if telemetry_path.is_file():
        for line in telemetry_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = ev.get("event")
            elapsed = ev.get("elapsed_sec")
            if kind in ("validate", "publish", "commit"):
                validation_rounds += 1
            if kind in ("publish", "commit"):
                commits += 1
            if ev.get("complete") and first_complete_sec is None and elapsed is not None:
                first_complete_sec = round(float(elapsed), 2)
            if ev.get("valid") and first_valid_sec is None and elapsed is not None:
                first_valid_sec = round(float(elapsed), 2)
    return {
        "first_complete_sec": first_complete_sec,
        "first_valid_sec": first_valid_sec,
        "validation_rounds": validation_rounds,
        "commits": commits,
    }


def score_ob_atomically(
    *,
    arm_root: Path,
    lake_dir: Path,
    mtag: str,
    modtag: str,
    results_map: dict[tuple[str, str], dict[str, Any]],
    jobs: int = 8,
    score_script: Path | None = None,
) -> dict[str, Any]:
    """Score OB arm in an isolated staging dir and atomically publish only when 100% verified (plan.md Section 4.3)."""
    arm_root = project_output(arm_root)
    py = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    env = child_env()
    env["PYTHONPATH"] = str(OB_HARNESS)

    tag = f"{os.getpid()}_{time.time_ns()}"
    staging = arm_root / f"scores-11metrics.staging.{tag}"
    staging.mkdir(parents=True, exist_ok=True)
    score_py = score_script or (PROJECT / "bin" / "score_ob.py")

    try:
        s_proc = subprocess.run(
            [
                py,
                str(score_py),
                "--t1-dir",
                str(arm_root),
                "--out-dir",
                str(staging),
                "--gold-dir",
                str(OB_GOLD_DIR),
                "--lake-dir",
                str(lake_dir),
                "--meta-dir",
                str(OB_META_DIR),
                "--jobs",
                str(max(1, min(int(jobs), 8))),
                "--rescore",
                "--fresh-parse",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=14400,
        )
        r_proc = subprocess.run(
            [py, str(OB_HARNESS / "scripts" / "score_report_11metrics.py"), "--in-dir", str(staging)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=600,
        )
        (staging / "score_t1.log").write_text(s_proc.stdout + "\n" + s_proc.stderr, encoding="utf-8")
        report_text = r_proc.stdout + "\n" + r_proc.stderr
        (staging / "score_report.txt").write_text(report_text, encoding="utf-8")

        runs_jsonl = staging / "runs.jsonl"
        scores_csv = staging / "scores_11metrics.csv"
        by_cfg_csv = staging / "by_config_11metrics.csv"

        raw_rows = read_records(runs_jsonl)
        scored_keys = [(r["dataset"], r["unit"]) for r in raw_rows]
        duplicate_keys = [k for k, c in Counter(scored_keys).items() if c > 1]
        scored = {(r["dataset"], r["unit"]): r for r in raw_rows}
        expected_keys = set(results_map.keys())
        missing = sorted("/".join(p) for p in expected_keys if p not in scored)
        unexpected = sorted("/".join(p) for p in scored if p not in expected_keys)
        ok_unscored = sorted(
            "/".join(p) for p, rec in results_map.items()
            if rec.get("status") == "ok" and (p not in scored or scored[p].get("score") is None)
        )
        status_mismatches = sorted(
            f"{p[0]}/{p[1]}: csv={rec.get('status')} runs={scored[p].get('status')}"
            for p, rec in results_map.items()
            if p in scored and scored[p].get("status") != rec.get("status")
        )

        parse_errors: dict[str, str] = {}
        prediction_parse_errors: dict[str, str] = {}
        for key, result in scored.items():
            error = ((result.get("score") or {}).get("parse") or {}).get("error")
            if not error or str(error).startswith(("built ontology not loadable:", "parse check timeout")):
                continue
            ds, u = key
            status = results_map.get(key, {}).get("status")
            submitted = arm_root / "runs" / f"{mtag}-{modtag}" / f"{ds}-{u}" / "eob" / f"{u}.semantic_model.yaml"
            if (
                status in _ZERO_SCORE_STATUSES
                and result.get("status") == status
                and _prediction_yaml_error(submitted, str(error))
            ):
                prediction_parse_errors["/".join(key)] = str(error)[:300]
            else:
                parse_errors["/".join(key)] = str(error)[:300]

        complete = (
            s_proc.returncode == 0
            and r_proc.returncode == 0
            and scores_csv.is_file()
            and by_cfg_csv.is_file()
            and not duplicate_keys
            and not missing
            and not unexpected
            and not ok_unscored
            and not status_mismatches
            and not parse_errors
        )

        objective_row: dict[str, Any] = {}
        if by_cfg_csv.is_file():
            with by_cfg_csv.open(encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
                if len(rows) == 1:
                    objective_row = rows[0]

        score_info = {
            "published": complete,
            "experiment_complete": complete,
            "score_t1_rc": s_proc.returncode,
            "report_rc": r_proc.returncode,
            "records": len(scored),
            "expected": len(expected_keys),
            "duplicates": ["/".join(k) for k in duplicate_keys],
            "missing": missing,
            "unexpected": unexpected,
            "ok_unscored": ok_unscored,
            "status_mismatches": status_mismatches,
            "parse_errors": parse_errors,
            "prediction_parse_errors": prediction_parse_errors,
            "metrics": objective_row,
        }

        if not complete:
            # Preserve any previously published valid scores; leave staging for inspection.
            atomic_json(staging / "staging_verification.json", score_info)
            score_info["staging_dir"] = str(staging)
            return score_info

        # Atomic publish swap: backup prior published dir, move staging in, then remove backup.
        final_dir = arm_root / "scores-11metrics"
        backup_dir = arm_root / f"scores-11metrics.prev.{tag}"
        if final_dir.exists():
            final_dir.rename(backup_dir)
        try:
            staging.rename(final_dir)
            tmp_rep = arm_root / f"score_report.txt.tmp.{tag}"
            tmp_rep.write_text(report_text, encoding="utf-8")
            tmp_rep.replace(arm_root / "score_report.txt")
            tmp_log = arm_root / f"score_t1.log.tmp.{tag}"
            tmp_log.write_text((final_dir / "score_t1.log").read_text(encoding="utf-8"), encoding="utf-8")
            tmp_log.replace(arm_root / "score_t1.log")
            score_info["score_dir"] = str(final_dir)
            score_info["score_tree_sha256"] = sha256_tree(final_dir)
            atomic_json(final_dir / "verified.json", score_info)
        except Exception:
            if not final_dir.exists() and backup_dir.exists():
                backup_dir.rename(final_dir)
            raise
        finally:
            if backup_dir.exists():
                shutil.rmtree(backup_dir, ignore_errors=True)
        return score_info
    except Exception:
        # Never corrupt an existing published score_dir on unexpected crash.
        raise
