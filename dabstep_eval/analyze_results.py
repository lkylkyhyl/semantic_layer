"""Generate complete stratified comparison tables and runtime/cost breakdown across DABstep arms.

Hardening guarantees (2026-12-02 r3):
- Computes live typed audited verdicts via `dabstep_eval.scorer.grade_prediction`.
- Detects duplicate `task_id` rows (raises ValueError instead of silently overwriting).
- Strict default compatibility enforcement (unless `--allow-mixed` is passed):
  * Requires `.meta.json` sidecar with all mandatory metadata fields (`model`, `model_revision`,
    `harness_version`, `scorer_version`, `max_turns`, `tasks_sha256`, `data_manifest_sha256`,
    `local_code_sha256`, `config_fingerprint`) and `mixed_legacy_resume == False`.
  * Verifies current `--tasks` manifest SHA-256 matches `meta["tasks_sha256"]`.
  * Verifies EVERY JSONL record's `config_fingerprint` matches `meta["config_fingerprint"]`.
  * Verifies all compared arms share identical comparability dimensions.
- Preserves empty arm JSONL files explicitly (shows `missing=N/N` instead of dropping the arm).
- Explicitly tracks `missing` tasks per arm (never silently grading missing tasks as wrong).
- Computes Easy/Hard/All counts dynamically from `--tasks`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dabstep_eval.run_eval import _canonical_manifest
from dabstep_eval.scorer import SCORER_VERSION, grade_prediction

TASKS_FILE = ROOT / "data" / "dabstep" / "tasks" / "stratified_100.jsonl"
DEFAULT_RUNS_DIR = ROOT / "runs"
ADC_RESULTS_DIR = ROOT / "external" / "agentic-data-contracts" / "experiments" / "dabstep-contract-eval" / "results"
LOCAL_ARMS = ("direct_py", "ds_star", "rigor_py", "autoschemakg_py", "evo_sql", "evo_py")

REQUIRED_META_KEYS = (
    "model",
    "model_revision",
    "harness_version",
    "scorer_version",
    "max_turns",
    "tasks_sha256",
    "data_manifest_sha256",
    "local_code_sha256",
    "config_fingerprint",
)
SHARED_COMPARABILITY_KEYS = (
    "model",
    "model_revision",
    "harness_version",
    "scorer_version",
    "max_turns",
    "tasks_sha256",
    "data_manifest_sha256",
    "local_code_sha256",
)


def load_arm_jsonl_unique(path: Path) -> dict[str, dict[str, Any]]:
    """Load JSONL keyed by `task_id`, raising ValueError on duplicate task IDs."""
    out: dict[str, dict[str, Any]] = {}
    if not path.is_file():
        return out
    with open(path, encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            if not line.strip():
                continue
            rec = json.loads(line)
            tid = str(rec["task_id"])
            if tid in out:
                raise ValueError(f"Duplicate task_id={tid} in {path} at line {lineno}")
            out[tid] = rec
    return out


def _resolve_arm_file(runs_dir: Path, arm: str, stem: str) -> Path | None:
    fingerprinted = sorted(
        runs_dir.glob(f"dabstep_{arm}_{stem}_*.jsonl"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if fingerprinted:
        return fingerprinted[0]
    exact = runs_dir / f"dabstep_{arm}_{stem}.jsonl"
    return exact if exact.is_file() else None


def _load_sidecar_meta(jsonl_path: Path) -> dict[str, Any] | None:
    meta_path = jsonl_path.with_suffix(".meta.json")
    if not meta_path.is_file():
        return None
    try:
        obj = json.loads(meta_path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def validate_arm_compatibility(
    arm_files: dict[str, Path],
    arm_rows: dict[str, dict[str, dict[str, Any]]],
    tasks_path: Path,
    *,
    allow_mixed: bool = False,
) -> list[str]:
    """Strictly verify sidecar metadata, tasks SHA, per-record fingerprints, and cross-arm alignment."""
    warnings: list[str] = []
    _, current_tasks_sha = _canonical_manifest([("tasks", tasks_path)])
    shared_dims: dict[str, dict[str, Any]] = {}

    def _fail_or_warn(msg: str) -> None:
        if not allow_mixed:
            raise SystemExit(f"REFUSING MIXED COMPARISON: {msg}. Pass --allow-mixed to override.")
        warnings.append(msg)

    for arm, fp in arm_files.items():
        meta = _load_sidecar_meta(fp)
        if meta is None:
            _fail_or_warn(f"{arm}: missing or invalid .meta.json sidecar ({fp.name})")
            continue
        missing_keys = [k for k in REQUIRED_META_KEYS if meta.get(k) is None]
        if missing_keys:
            _fail_or_warn(f"{arm}: .meta.json missing required fields {missing_keys} ({fp.name})")
        if meta.get("mixed_legacy_resume"):
            _fail_or_warn(f"{arm}: marked mixed_legacy_resume=True ({fp.name})")
        if meta.get("tasks_sha256") is not None and meta.get("tasks_sha256") != current_tasks_sha:
            _fail_or_warn(
                f"{arm}: tasks_sha256 mismatch (meta={str(meta.get('tasks_sha256'))[:12]} "
                f"!= current {current_tasks_sha[:12]})"
            )
        expected_fp = meta.get("config_fingerprint")
        rows = arm_rows.get(arm, {})
        for tid, rec in rows.items():
            if expected_fp is not None and rec.get("config_fingerprint") != expected_fp:
                _fail_or_warn(
                    f"{arm}: record task_id={tid} config_fingerprint={rec.get('config_fingerprint')!r} "
                    f"!= sidecar {expected_fp!r}"
                )
                break
        for dim in SHARED_COMPARABILITY_KEYS:
            shared_dims.setdefault(dim, {})[arm] = meta.get(dim)

    for dim, per_arm in shared_dims.items():
        if len(set(per_arm.values())) > 1:
            _fail_or_warn(f"Incompatible `{dim}` across arms: {per_arm}")

    return warnings


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze DABstep stratified results (Audited-Extracted & Official)")
    parser.add_argument("--runs-dir", default=str(DEFAULT_RUNS_DIR))
    parser.add_argument("--manifest", default=None, help="Explicit JSON mapping {arm_name: jsonl_path}.")
    parser.add_argument("--tasks", default=str(TASKS_FILE))
    parser.add_argument(
        "--allow-mixed",
        action="store_true",
        help="Explicitly allow inspecting legacy runs without .meta.json or arms with mismatched metadata.",
    )
    parser.add_argument("--include-adc", action="store_true", help="Also include external ADC reference runs.")
    args = parser.parse_args()

    runs_dir = Path(args.runs_dir)
    tasks_path = Path(args.tasks)
    sample_by_id = load_arm_jsonl_unique(tasks_path)
    sample_ids = set(sample_by_id.keys())
    fam_by_id = {tid: t["family"] for tid, t in sample_by_id.items()}
    lvl_by_id = {tid: t["level"] for tid, t in sample_by_id.items()}

    arm_files: dict[str, Path] = {}
    if args.manifest:
        manifest_obj = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        for arm_name, fp_str in manifest_obj.items():
            fp = Path(fp_str)
            if not fp.is_file():
                raise FileNotFoundError(f"Manifest path for {arm_name} not found: {fp}")
            arm_files[arm_name] = fp
    else:
        for name in LOCAL_ARMS:
            fp = _resolve_arm_file(runs_dir, name, tasks_path.stem)
            if fp is not None:
                arm_files[name] = fp

    raw_arms: dict[str, dict[str, dict[str, Any]]] = {
        name: load_arm_jsonl_unique(fp) for name, fp in arm_files.items()
    }

    compat_warnings = validate_arm_compatibility(arm_files, raw_arms, tasks_path, allow_mixed=args.allow_mixed)
    for w in compat_warnings:
        print(f"[WARN] {w}", file=sys.stderr)

    # arm -> {tid: (official_ok, audited_ext_ok, audited_raw_ok)} ONLY for present tasks
    # Empty JSONL files are explicitly preserved with missing = len(sample_ids)
    arms: dict[str, dict[str, tuple[bool, bool, bool]]] = {}
    missing_counts: dict[str, int] = {}

    for name, rows in raw_arms.items():
        graded_map: dict[str, tuple[bool, bool, bool]] = {}
        for tid in sample_ids:
            if tid not in rows:
                continue
            r = rows[tid]
            t = sample_by_id[tid]
            g = grade_prediction(r.get("raw_answer", ""), str(t["gold"]), guidelines=str(t.get("guidelines", "")))
            graded_map[tid] = (
                bool(g["official_correct"]),
                bool(g["audited_extracted_correct"]),
                bool(g["audited_raw_correct"]),
            )
        arms[name] = graded_map
        missing_counts[name] = len(sample_ids) - len(graded_map)

    if args.include_adc:
        for fn, wanted in [
            ("qwen38-panel-r1.jsonl", ["schema_only", "manual_prompt"]),
            ("exp5-qwen-r1.jsonl", ["manual_resolved", "manual_summed", "contract"]),
        ]:
            fpath = ADC_RESULTS_DIR / fn
            if not fpath.is_file():
                continue
            latest: dict[tuple[str, str], dict[str, Any]] = {}
            with open(fpath, encoding="utf-8") as fh:
                for l in fh:
                    if not l.strip():
                        continue
                    r = json.loads(l)
                    tid = str(r["task_id"])
                    if tid in sample_ids and r["arm"] in wanted:
                        latest[(r["arm"], tid)] = r
            for arm_name in wanted:
                k = f"adc::{arm_name}"
                arms[k] = {
                    tid: (r["verdict"] == "correct", r["verdict"] == "correct", r["verdict"] == "correct")
                    for (a, tid), r in latest.items()
                    if a == arm_name
                }
                missing_counts[k] = len(sample_ids) - len(arms[k])

    fams = sorted(set(fam_by_id.values()))
    print(f"=== {tasks_path.stem.upper()} COMPARISON (Audited-Ext / Official) [scorer={SCORER_VERSION}] ===")
    header = f"{'Stratum (N)':28s} | " + " | ".join(f"{k:18s}" for k in arms)
    print(header)
    print("-" * len(header))

    def _fmt_cell(d: dict[str, tuple[bool, bool, bool]], tids: list[str]) -> str:
        present = [tid for tid in tids if tid in d]
        miss = len(tids) - len(present)
        aud = sum(1 for tid in present if d[tid][1])
        off = sum(1 for tid in present if d[tid][0])
        if miss > 0:
            return f"{aud:2d}/{len(present):2d} ({off:2d}) m={miss:<2d} "
        return f"{aud:2d}/{len(tids):2d} ({off:2d})      "

    for fam in fams:
        tids = [tid for tid in sample_ids if fam_by_id[tid] == fam]
        cells = [_fmt_cell(d, tids) for d in arms.values()]
        print(f"{fam + f' ({len(tids)})':28s} | " + " | ".join(cells))

    print("-" * len(header))
    easy_tids = [tid for tid in sample_ids if lvl_by_id[tid] == "easy"]
    hard_tids = [tid for tid in sample_ids if lvl_by_id[tid] == "hard"]
    all_tids = list(sample_ids)
    for label, tids in [
        (f"EASY ({len(easy_tids)})", easy_tids),
        (f"HARD ({len(hard_tids)})", hard_tids),
        (f"ALL ({len(all_tids)})", all_tids),
    ]:
        if not tids:
            continue
        cells = [_fmt_cell(d, tids) for d in arms.values()]
        print(f"{label:28s} | " + " | ".join(cells))

    if any(m > 0 for m in missing_counts.values()):
        print("\n=== MISSING TASK COUNTS (NOT counted as wrong) ===")
        for k, m in missing_counts.items():
            if m > 0:
                print(f"  {k:18s}: missing={m}/{len(sample_ids)}")

    print("\n=== RUNTIME & COST STATS ===")
    for name, rows in raw_arms.items():
        vals = [rows[tid] for tid in sample_ids if tid in rows]
        n = len(vals)
        miss = missing_counts.get(name, 0)
        if not n:
            print(f"  {name:16s} (n=  0, miss={miss}): EMPTY RESULT FILE")
            continue
        statuses = Counter(r["status"] for r in vals)
        avg_turns = sum(r["turns"] for r in vals) / n
        avg_ptok = sum(r["prompt_tokens"] for r in vals) / n
        avg_ctok = sum(r["completion_tokens"] for r in vals) / n
        avg_s = sum(r["elapsed_s"] for r in vals) / n
        has_trunc = any(("final_truncation_detected" in r or "truncation_detected" in r) for r in vals)
        trunc_str = (
            str(sum(1 for r in vals if r.get("final_truncation_detected", r.get("truncation_detected"))))
            if has_trunc
            else "n/a(v1)"
        )
        print(
            f"  {name:16s} (n={n:3d}, miss={miss}): avg_turns={avg_turns:.2f}, avg_ptok={avg_ptok:,.0f}, "
            f"avg_ctok={avg_ctok:,.0f}, avg_elapsed={avg_s:.1f}s, final_trunc={trunc_str}, statuses={dict(statuses)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
