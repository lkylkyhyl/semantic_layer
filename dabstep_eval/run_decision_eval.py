"""Unified concurrent evaluator for the 3-Process Decision Model Study (`search`, `prune`, `construct`).

Hardened against Codex R1 & R2 P0/P1/P2 findings (2026-12-07 r3):
- Full immutable `run_manifest.json` fingerprint verification on resume (locks code_sha256,
  concurrency, endpoints, deadline_s, vision_cache_sha256, bench_manifest_sha256, doc_id_aliases,
  budgets, thresholds, controlled_prefix_sha256, and per-arm unit IDs) + exclusive `.run.lock`.
- Bench manifest preflight SHA verification (`cases.jsonl`, `golds.jsonl`, `doc_jobs.jsonl` must
  match `manifest.json` when present) + LF-only (`b"\\n"`) JSONL recovery preserving `U+2028`/`U+2029`.
- Stage 3A/3B recomputes & verifies `_compute_cards_sha256(cards) == artifact_sha256` on freeze &
  resume, resolves `doc_id_aliases`, and maintains fixed-denominator end-to-end Stage 3B metrics
  so failed builds NEVER disappear from the downstream denominator.
- Pre-locked arm intersection for A/B/C capability attribution (missing configured arms are
  explicitly counted as `missing_arm_coverage`, never promoting later arms to B2).
- Recomputes `dm_usage.json` from append-only `dm_usage_events.jsonl` on summary/report generation
  so late provider settlements are always captured.
- Retries transient `llm_error` / `hit_turn_limit_llm_error` / `worker_error` / `score_error`;
  fails loudly on missing gold labels or 100%-failed arms.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import statistics
import sys
import tempfile
import threading
import time
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dabstep_eval.benchmark_io import (
    Case,
    DABSTEP_APPROVED_CONTEXT_FILES,
    DABSTEP_B2_APPROVED_TASK_IDS,
    DABSTEP_OFFICIAL_CONTEXT_SHA256,
    DocJob,
    GoldRecord,
    assert_not_frozen_heldout,
    grade_case,
    is_dabstep_benchmark,
    load_dabstep_batch2_direct,
    sha256_file,
    sha256_text,
)
from dabstep_eval.decision_hooks import run_construct_doc_job, run_qa_case_with_hooks
from dabstep_eval.gemini_decision import (
    GeminiDecisionClient,
    redact_url,
    summarize_persistent_usage_log,
)
from dabstep_eval.llm import ChatClient, SSHTunnel

SUITE_VERSION = "decision_3proc_v3_20261207"

PHASE_DEFAULT_ARMS: dict[str, list[str]] = {
    "search": ["R0", "R1", "R2", "R3", "R4"],
    "prune": ["C0", "C1", "C2", "C3", "C4", "C5"],
    "construct": ["G0", "G1", "G2", "G3", "G4"],
}

PHASE_CORE_3_ARMS: dict[str, list[str]] = {
    "search": ["R0", "R2", "R4"],
    "prune": ["C0", "C1", "C5"],
    "construct": ["G0", "G2", "G4"],
}

PHASE_BASELINE_ARM: dict[str, str] = {
    "search": "R0",
    "prune": "C0",
    "construct": "G0",
    "downstream_qa": "G0",
}


def _canonical_baseline_arm(phase: str, arms: list[str]) -> str:
    """Return the fixed canonical baseline arm for `phase` (NEVER drifts or aliases a treatment arm when omitted)."""
    canon = PHASE_BASELINE_ARM.get(phase, "")
    if canon:
        return canon
    for cand in ("R0", "C0", "G0"):
        if cand in arms:
            return cand
    return arms[0] if arms else ""


def _event_dm_ok(ev: dict[str, Any]) -> bool:
    if "dm_ok" in ev:
        return bool(ev["dm_ok"])
    return bool(ev.get("chosen")) and ev.get("reject_reason") in ("", "stale_version", "noop_continue", "no_eligible_blocks")


def _record_dm_all_failed(rec: dict[str, Any] | None, arm: str) -> bool:
    """Return True if a DM treatment arm issued DM calls for this unit and 0 succeeded."""
    if not isinstance(rec, dict) or arm in _NON_DM_ARMS:
        return False
    if rec.get("dm_all_failed") is True:
        return True
    dm_calls = int(rec.get("dm_calls_used", 0) or 0)
    if dm_calls <= 0:
        return False
    events = rec.get("decision_events") or []
    return sum(1 for ev in events if isinstance(ev, dict) and _event_dm_ok(ev)) == 0


def _summarize_late_speculative_log(
    log_path: Path,
    *,
    active_unit_execs_by_arm: dict[str, dict[str, str]] | None = None,
) -> dict[str, dict[str, int]]:
    """Idempotently merge `late_speculative_usage.jsonl` by `spec_id`, scoped strictly to active `(arm, unit_id, execution_id)`."""
    by_spec: dict[str, dict[str, Any]] = {}
    if log_path.is_file():
        for raw_line in log_path.read_bytes().split(b"\n"):
            if not raw_line.strip():
                continue
            try:
                ev = json.loads(raw_line.rstrip(b"\r").decode("utf-8", errors="replace"))
            except Exception:
                continue
            if not isinstance(ev, dict):
                continue
            sid = str(ev.get("spec_id") or "")
            if not sid:
                continue
            prev = by_spec.get(sid)
            if prev is None:
                by_spec[sid] = dict(ev)
            else:
                merged = dict(prev)
                if ev.get("status") == "late_settled" or prev.get("status") != "late_settled":
                    merged.update({k: v for k, v in ev.items() if v is not None})
                merged["prompt_tokens"] = max(int(prev.get("prompt_tokens", 0) or 0), int(ev.get("prompt_tokens", 0) or 0))
                merged["completion_tokens"] = max(int(prev.get("completion_tokens", 0) or 0), int(ev.get("completion_tokens", 0) or 0))
                by_spec[sid] = merged

    by_arm: dict[str, dict[str, int]] = defaultdict(
        lambda: {
            "resolved_count": 0,
            "resolved_prompt_tokens": 0,
            "resolved_completion_tokens": 0,
            "unresolved_count": 0,
            "historical_discarded_tokens": 0,
        }
    )
    for ev in by_spec.values():
        arm = str(ev.get("arm") or "")
        uid = str(ev.get("unit_id") or "")
        ev_eid = str(ev.get("execution_id") or "")
        if not arm:
            continue
        is_active = True
        if active_unit_execs_by_arm is not None:
            arm_map = active_unit_execs_by_arm.get(arm)
            if arm_map is None or uid not in arm_map:
                is_active = False
            else:
                active_eid = str(arm_map.get(uid) or "")
                # Strict execution_id matching: empty active_eid NEVER absorbs a non-empty prior execution's late tokens!
                if active_eid or ev_eid:
                    is_active = bool(active_eid) and (ev_eid == active_eid)
        if ev.get("status") == "late_settled":
            pt = int(ev.get("prompt_tokens", 0) or 0)
            ct = int(ev.get("completion_tokens", 0) or 0)
            if is_active:
                by_arm[arm]["resolved_count"] += 1
                by_arm[arm]["resolved_prompt_tokens"] += pt
                by_arm[arm]["resolved_completion_tokens"] += ct
            else:
                by_arm[arm]["historical_discarded_tokens"] += pt + ct
        elif is_active:
            by_arm[arm]["unresolved_count"] += 1
    return dict(by_arm)

_RETRYABLE_QA_STATUSES = frozenset({
    "worker_error",
    "score_error",
    "llm_error",
    "hit_turn_limit_llm_error",
})
_INFRA_FAIL_STATUSES = frozenset({
    "worker_error",
    "score_error",
    "llm_error",
    "hit_turn_limit_llm_error",
    "hit_turn_limit_invalid",
    "upstream_build_failed",
})


def _compute_cards_sha256(cards: list[dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(cards, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


_NON_DM_ARMS = frozenset({"R0", "R2", "C0", "C1", "C3", "G0", "G2"})
_IN_PROCESS_DIR_LOCKS_GUARD = threading.Lock()
_IN_PROCESS_DIR_LOCKS: set[str] = set()


@contextmanager
def _acquire_dir_lock(target_dir: Path) -> Iterator[None]:
    """OS-level advisory lock (auto-released by kernel on crash/kill) + in-process exclusivity."""
    target_dir.mkdir(parents=True, exist_ok=True)
    lock_path = target_dir / ".run.lock"
    canon = str(lock_path.resolve())
    with _IN_PROCESS_DIR_LOCKS_GUARD:
        if canon in _IN_PROCESS_DIR_LOCKS:
            raise RuntimeError(
                f"Run directory `{target_dir}` is already locked by another active worker in this process."
            )
        _IN_PROCESS_DIR_LOCKS.add(canon)

    fd = -1
    locked_os = False
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR)
        if os.name == "nt":
            import msvcrt  # type: ignore[import-not-found]
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                locked_os = True
            except OSError as exc:
                raise RuntimeError(
                    f"Run directory `{target_dir}` is already locked by another active process ({lock_path})."
                ) from exc
        else:
            import fcntl  # type: ignore[import-not-found]
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked_os = True
            except OSError as exc:
                raise RuntimeError(
                    f"Run directory `{target_dir}` is already locked by another active process ({lock_path})."
                ) from exc
        try:
            meta_bytes = (json.dumps({"pid": os.getpid(), "ts": time.time()}) + "\n").encode("utf-8")
            os.lseek(fd, 1, os.SEEK_SET)
            os.write(fd, meta_bytes)
            os.ftruncate(fd, 1 + len(meta_bytes))
        except OSError:
            pass
        yield
    finally:
        if locked_os and fd >= 0:
            try:
                if os.name == "nt":
                    import msvcrt  # type: ignore[import-not-found]
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl  # type: ignore[import-not-found]
                    fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        with _IN_PROCESS_DIR_LOCKS_GUARD:
            _IN_PROCESS_DIR_LOCKS.discard(canon)


def _percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    k = (len(s) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(s[int(k)], 3)
    return round(s[f] * (c - k) + s[c] * (k - f), 3)


def _code_fingerprint() -> str:
    h = hashlib.sha256()
    eval_dir = ROOT / "dabstep_eval"
    for p in sorted(eval_dir.glob("*.py")):
        h.update(p.name.encode("utf-8"))
        h.update(sha256_file(p).encode("utf-8"))
    return h.hexdigest()[:16]


def _parse_cases_bytes(raw_bytes: bytes, *, source_label: str, limit: int | None = None) -> list[Case]:
    out: list[Case] = []
    seen: set[str] = set()
    for raw_line in raw_bytes.split(b"\n"):
        if not raw_line.strip():
            continue
        case = Case.from_dict(json.loads(raw_line.rstrip(b"\r").decode("utf-8")))
        if case.case_id in seen:
            raise ValueError(f"Duplicate case_id {case.case_id!r} in {source_label}")
        seen.add(case.case_id)
        out.append(case)
        if limit is not None and len(out) >= limit:
            break
    return out


def _parse_golds_bytes(raw_bytes: bytes, *, source_label: str) -> dict[str, GoldRecord]:
    out: dict[str, GoldRecord] = {}
    for raw_line in raw_bytes.split(b"\n"):
        if not raw_line.strip():
            continue
        rec = GoldRecord.from_dict(json.loads(raw_line.rstrip(b"\r").decode("utf-8")))
        if rec.case_id in out:
            raise ValueError(f"Duplicate case_id {rec.case_id!r} in {source_label}")
        out[rec.case_id] = rec
    return out


def _parse_doc_jobs_bytes(raw_bytes: bytes, *, source_label: str, limit: int | None = None) -> list[DocJob]:
    out: list[DocJob] = []
    seen: set[str] = set()
    for raw_line in raw_bytes.split(b"\n"):
        if not raw_line.strip():
            continue
        job = DocJob.from_dict(json.loads(raw_line.rstrip(b"\r").decode("utf-8")))
        if job.doc_id in seen:
            raise ValueError(f"Duplicate doc_id {job.doc_id!r} in {source_label}")
        seen.add(job.doc_id)
        out.append(job)
        if limit is not None and len(out) >= limit:
            break
    return out


def _verify_dabstep_official_bundle(
    cases: list[Case],
    golds: dict[str, GoldRecord],
    *,
    bench_name: str,
    allow_synthetic_dabstep: bool = False,
) -> None:
    """Enforce official DABstep Batch 2 task IDs, benchmarks, exact question/guidelines/gold, and full source set."""
    if allow_synthetic_dabstep:
        return
    is_dabstep = (
        is_dabstep_benchmark(bench_name)
        or any(is_dabstep_benchmark(c.benchmark) for c in cases)
        or any(is_dabstep_benchmark(g.benchmark) for g in golds.values())
    )
    if not is_dabstep:
        return

    off_cases, off_golds = load_dabstep_batch2_direct(require_approved_b2=True)
    off_case_map = {c.case_id: c for c in off_cases}

    for c in cases:
        if c.benchmark != "dabstep_b2":
            raise PermissionError(
                f"DABstep official Batch 2 guard blocked unexpected case.benchmark={c.benchmark!r} for task_id={c.case_id!r}."
            )
        if c.case_id not in DABSTEP_B2_APPROVED_TASK_IDS or c.case_id not in off_case_map:
            raise PermissionError(
                f"DABstep official Batch 2 guard blocked unapproved task_id={c.case_id!r} in `{bench_name}`."
            )
        oc = off_case_map[c.case_id]
        if c.question != oc.question or c.guidelines != oc.guidelines:
            raise PermissionError(
                f"DABstep official Batch 2 content mismatch for task_id={c.case_id!r} (question or guidelines modified)."
            )
        expected_sources_sig = sorted((s.source_id, s.kind, s.sha256) for s in oc.allowed_sources)
        actual_sources_sig = sorted((s.source_id, s.kind, s.sha256) for s in c.allowed_sources)
        if actual_sources_sig != expected_sources_sig:
            raise PermissionError(
                f"DABstep official source set/kind/SHA mismatch in task_id={c.case_id!r}."
            )
        g = golds.get(c.case_id)
        og = off_golds.get(c.case_id)
        if g is None or og is None:
            raise PermissionError(f"DABstep official Batch 2 gold missing for task_id={c.case_id!r}.")
        if g.benchmark != "dabstep_b2":
            raise PermissionError(
                f"DABstep official Batch 2 guard blocked mismatched gold.benchmark={g.benchmark!r} for task_id={c.case_id!r}."
            )
        if g.gold != og.gold or g.guidelines != og.guidelines:
            raise PermissionError(
                f"DABstep official Batch 2 gold mismatch for task_id={c.case_id!r}."
            )


def _load_verified_benchmark_snapshot(
    bench_dir: Path,
    *,
    require_doc_jobs: bool = False,
    require_bench_manifest: bool = True,
) -> dict[str, Any]:
    """Single-read SHA-verified loader enforcing non-empty manifest, required digests, exact line counts, and 1:1 IDs."""
    mp = assert_not_frozen_heldout(bench_dir / "manifest.json")
    manifest: dict[str, Any] | None = None
    bench_manifest_sha = ""
    if mp.is_file():
        m_bytes = mp.read_bytes()
        bench_manifest_sha = hashlib.sha256(m_bytes).hexdigest()
        parsed_m = json.loads(m_bytes.decode("utf-8"))
        if not isinstance(parsed_m, dict) or not parsed_m:
            raise ValueError(f"Prepared benchmark manifest is empty or not a JSON object: {mp}")
        manifest = parsed_m
    elif require_bench_manifest:
        raise FileNotFoundError(
            f"Prepared benchmark manifest missing at `{mp}`. Run prepare cleanly before evaluating."
        )

    def _read_checked(fname: str, sha_key: str, expected_lines: int | None = None) -> tuple[bytes, str]:
        fp = assert_not_frozen_heldout(bench_dir / fname)
        if not fp.is_file():
            raise FileNotFoundError(f"Prepared file missing in {bench_dir}: {fname}")
        raw = fp.read_bytes()
        actual = hashlib.sha256(raw).hexdigest()
        if manifest is not None or require_bench_manifest:
            assert manifest is not None
            declared = str(manifest.get(sha_key) or "").strip()
            if not declared:
                raise ValueError(
                    f"Prepared benchmark manifest `{mp}` missing required digest `{sha_key}`."
                )
            if actual != declared:
                raise ValueError(
                    f"Prepared benchmark integrity error in `{bench_dir}`: `{fname}` SHA mismatch "
                    f"(manifest={declared}, disk={actual}). Re-run prepare cleanly."
                )
            if expected_lines is not None:
                real_lines = sum(1 for ln in raw.split(b"\n") if ln.strip())
                if real_lines <= 0 or real_lines != expected_lines:
                    raise ValueError(
                        f"Prepared benchmark line-count mismatch in `{bench_dir}` for `{fname}`: "
                        f"actual={real_lines} != manifest={expected_lines}."
                    )
        return raw, actual

    exp_cases: int | None = None
    exp_jobs: int | None = None
    if manifest is not None:
        exp_cases = int(manifest.get("num_cases", 0) or 0)
        if exp_cases <= 0:
            raise ValueError(f"Prepared benchmark manifest `{mp}` declares invalid num_cases={exp_cases}.")
        if require_doc_jobs:
            exp_jobs = int(manifest.get("num_doc_jobs", 0) or 0)
            if exp_jobs <= 0:
                raise ValueError(f"Prepared benchmark manifest `{mp}` declares invalid num_doc_jobs={exp_jobs}.")

    cases_bytes, cases_sha = _read_checked("cases.jsonl", "cases_sha256", expected_lines=exp_cases)
    golds_bytes, golds_sha = _read_checked("golds.jsonl", "golds_sha256", expected_lines=exp_cases)
    doc_jobs_bytes = b""
    doc_jobs_sha = ""
    if require_doc_jobs:
        doc_jobs_bytes, doc_jobs_sha = _read_checked("doc_jobs.jsonl", "doc_jobs_sha256", expected_lines=exp_jobs)

    vision_cache: dict[str, dict[str, Any]] = {}
    vision_cache_sha = ""
    vp = assert_not_frozen_heldout(bench_dir / "vision_cache.json")
    if vp.is_file():
        vc_bytes = vp.read_bytes()
        vision_cache_sha = hashlib.sha256(vc_bytes).hexdigest()
        raw_vc = json.loads(vc_bytes.decode("utf-8"))
        if isinstance(raw_vc, dict):
            vision_cache = {k: v for k, v in raw_vc.items() if isinstance(v, dict) and v.get("ok", True)}

    aliases = {str(k): str(v) for k, v in (manifest.get("doc_id_aliases") or {}).items()} if manifest else {}
    aliases_sha = sha256_text(json.dumps(aliases, sort_keys=True, ensure_ascii=False)) if aliases else ""

    return {
        "bench_manifest_sha": bench_manifest_sha,
        "cases_bytes": cases_bytes,
        "cases_sha": cases_sha,
        "golds_bytes": golds_bytes,
        "golds_sha": golds_sha,
        "doc_jobs_bytes": doc_jobs_bytes,
        "doc_jobs_sha": doc_jobs_sha,
        "vision_cache": vision_cache,
        "vision_cache_sha": vision_cache_sha,
        "doc_aliases": aliases,
        "aliases_sha": aliases_sha,
    }


def _recover_and_load_jsonl(path: Path, key_field: str) -> dict[str, dict[str, Any]]:
    """Load JSONL splitting strictly on LF (`b'\\n'`) bytes so Unicode U+2028/U+2029 never break records."""
    done: dict[str, dict[str, Any]] = {}
    if not path.is_file():
        return done

    raw_bytes = path.read_bytes()
    if not raw_bytes:
        return done

    needs_repair = not raw_bytes.endswith(b"\n")
    corrupt_lines: list[str] = []

    for raw_line in raw_bytes.split(b"\n"):
        if not raw_line.strip():
            continue
        line = raw_line.rstrip(b"\r").decode("utf-8", errors="replace")
        try:
            rec = json.loads(line)
            if not isinstance(rec, dict):
                needs_repair = True
                corrupt_lines.append(line)
                continue
            k = str(rec.get(key_field, ""))
            if not k:
                needs_repair = True
                corrupt_lines.append(line)
                continue
            done[k] = rec
        except Exception:
            needs_repair = True
            corrupt_lines.append(line)

    if needs_repair:
        if corrupt_lines:
            bak = path.with_name(f"{path.name}.corrupt.bak")
            with open(bak, "a", encoding="utf-8") as fh:
                for cl in corrupt_lines:
                    fh.write(cl + "\n")
        clean_payload = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in done.values())
        _write_text_atomic(path, clean_payload)
    return done


def _append_jsonl_locked(path: Path, rec: dict[str, Any], lock: threading.Lock) -> None:
    line = json.dumps(rec, ensure_ascii=False) + "\n"
    with lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())


def _check_or_write_run_manifest(
    manifest_path: Path,
    run_meta: dict[str, Any],
    *,
    extra_output_dirs: tuple[Path, ...] = (),
) -> dict[str, Any]:
    """Verify FULL immutable run fingerprint on resume; refuse unfingerprinted legacy outputs or ANY config drift."""
    immutable_keys = (
        "suite_version",
        "benchmark",
        "phase",
        "arms",
        "baseline_arm",
        "code_sha256",
        "bench_manifest_sha256",
        "cases_sha256",
        "golds_sha256",
        "doc_jobs_sha256",
        "vision_cache_sha256",
        "doc_id_aliases_sha256",
        "main_model",
        "main_endpoint_redacted",
        "main_route_fingerprint",
        "enable_thinking",
        "dm_model",
        "dm_api_mode",
        "dm_base_url_redacted",
        "dm_deadline_s",
        "dm_thinking_level",
        "dm_thinking_budget",
        "dm_effective_config",
        "concurrency",
        "max_turns",
        "max_dm_calls",
        "prune_token_threshold",
        "prune_block_threshold",
        "prune_target_tokens",
        "controlled_prefix_sha256",
        "arm_unit_ids",
    )
    if manifest_path.is_file():
        prev = json.loads(manifest_path.read_text(encoding="utf-8"))
        mismatches: list[str] = []
        for k in immutable_keys:
            if k in run_meta or k in prev:
                if prev.get(k) != run_meta.get(k):
                    mismatches.append(f"{k}: existing={prev.get(k)!r} != requested={run_meta.get(k)!r}")
        if mismatches:
            raise ValueError(
                f"Run manifest fingerprint mismatch on resume at `{manifest_path}`:\n  - "
                + "\n  - ".join(mismatches[:8])
                + "\nUse a fresh `--run-dir` instead of mixing incompatible configurations or subsets."
            )
        return prev

    # Refuse to silently reuse unfingerprinted results if run_manifest.json is missing!
    stray_files: list[str] = []
    for d in (manifest_path.parent, *extra_output_dirs):
        if d.is_dir():
            for child in sorted(d.iterdir()):
                if child.name.endswith(".jsonl") or child.name in ("summary.json", "frozen_artifacts_manifest.json"):
                    stray_files.append(str(child))
    if stray_files:
        raise ValueError(
            f"Refusing to resume without `{manifest_path}` because unfingerprinted outputs already exist: "
            f"{stray_files[:5]}. Use a fresh `--run-dir`."
        )

    _write_text_atomic(manifest_path, json.dumps(run_meta, ensure_ascii=False, indent=2))
    return run_meta


def _select_stratified_ids(
    items: list[Any],
    *,
    limit: int,
    key_fn,
    bucket_fn,
    seed: int = 20261207,
) -> list[str]:
    """Deterministic stratified subset selection (shuffles bucket tie-breaks so unique-ID docs never take prefix)."""
    if limit >= len(items):
        return [str(key_fn(x)) for x in items]
    rng = random.Random(seed)
    by_bucket: dict[str, list[Any]] = defaultdict(list)
    for x in items:
        by_bucket[str(bucket_fn(x))].append(x)
    bucket_keys = sorted(by_bucket.keys())
    for bk in bucket_keys:
        rng.shuffle(by_bucket[bk])

    # Shuffle tie-break order across buckets so unique-bucket items (e.g. doc_id) sample randomly, not by alphabetical prefix!
    tie_order = list(bucket_keys)
    rng.shuffle(tie_order)
    tie_rank = {bk: i for i, bk in enumerate(tie_order)}

    total = len(items)
    selected: list[str] = []
    remainders: list[tuple[float, int, list[Any]]] = []
    for bk in bucket_keys:
        pool = by_bucket[bk]
        exact = (len(pool) / total) * limit
        take_n = min(len(pool), int(math.floor(exact)))
        for x in pool[:take_n]:
            selected.append(str(key_fn(x)))
        remainders.append((exact - take_n, tie_rank[bk], pool[take_n:]))

    remainders.sort(key=lambda t: (-t[0], t[1]))
    for _, _, leftover in remainders:
        if len(selected) >= limit:
            break
        if leftover:
            selected.append(str(key_fn(leftover.pop(0))))

    if len(selected) < limit:
        flat_rest = [str(key_fn(x)) for _, _, lo in remainders for x in lo]
        rng.shuffle(flat_rest)
        selected.extend(flat_rest[: limit - len(selected)])

    sel_set = set(selected[:limit])
    return [str(key_fn(x)) for x in items if str(key_fn(x)) in sel_set]


def _load_vision_cache(bench_dir: Path) -> tuple[dict[str, dict[str, Any]], str]:
    vp = bench_dir / "vision_cache.json"
    if vp.is_file():
        raw = json.loads(vp.read_text(encoding="utf-8"))
        clean = {k: v for k, v in raw.items() if isinstance(v, dict) and v.get("ok", True)}
        return clean, sha256_file(vp)
    return {}, ""


def _load_doc_id_aliases(bench_dir: Path) -> tuple[dict[str, str], str]:
    mp = bench_dir / "manifest.json"
    if mp.is_file():
        m = json.loads(mp.read_text(encoding="utf-8"))
        aliases = {str(k): str(v) for k, v in (m.get("doc_id_aliases") or {}).items()}
        return aliases, sha256_text(json.dumps(aliases, sort_keys=True, ensure_ascii=False))
    return {}, ""


def _safe_score(
    case_id: str,
    raw_answer: str,
    grec: GoldRecord | None,
    *,
    run_status: str,
    case_question: str = "",
    case_guidelines: str = "",
) -> dict[str, Any]:
    if grec is None:
        raise KeyError(f"Missing isolated GoldRecord for case_id={case_id!r} — refusing to score silently as wrong.")
    eval_grec = grec
    need_q = bool(case_question and not str((grec.extra or {}).get("question", "")).strip())
    need_g = bool(case_guidelines and not str(grec.guidelines or "").strip())
    if need_q or need_g:
        new_extra = dict(grec.extra or {})
        if need_q:
            new_extra["question"] = case_question
        eval_grec = GoldRecord(
            case_id=grec.case_id,
            benchmark=grec.benchmark,
            gold=grec.gold,
            guidelines=case_guidelines if need_g else grec.guidelines,
            answer_type=grec.answer_type,
            unanswerable=grec.unanswerable,
            evidence_pages=list(grec.evidence_pages),
            reference_program=grec.reference_program,
            modality_bucket=grec.modality_bucket,
            cluster_id=grec.cluster_id,
            extra=new_extra,
        )
    try:
        scored = grade_case(raw_answer, eval_grec, run_status=run_status)
        return {
            "correct": bool(scored["correct"]),
            "strict_exact": bool(scored["strict_exact"]),
            "extracted_answer": scored["extracted_answer"],
            "status_guard_triggered": bool(scored["status_guard_triggered"]),
            "needs_blind_audit": bool(scored["needs_blind_audit"]),
            "cluster_id": grec.cluster_id,
        }
    except Exception as exc:
        return {
            "status": "score_error",
            "correct": False,
            "strict_exact": False,
            "extracted_answer": "",
            "status_guard_triggered": True,
            "needs_blind_audit": True,
            "score_error": f"{type(exc).__name__}: {exc}",
            "cluster_id": grec.cluster_id,
        }


def _run_connectivity_check(
    *,
    ssh_host: str,
    local_port: int,
    remote_port: int,
    endpoint_url: str | None,
    main_model: str,
    check_27b: bool = True,
    check_gemini: bool = True,
) -> int:
    ok_all = True
    if check_27b:
        print(f"[CHECK] Testing main model `{main_model}` endpoint=`{redact_url(endpoint_url or '')}`...")
        try:
            if endpoint_url:
                client = ChatClient(endpoint_url=endpoint_url, model=main_model, enable_thinking=False, timeout=30.0, max_retries=1)
                r = client.complete([{"role": "user", "content": "Reply ONLY: OK"}], max_tokens=16)
            else:
                with SSHTunnel(ssh_host=ssh_host, local_port=local_port, remote_port=remote_port) as ep:
                    client = ChatClient(endpoint_url=ep, model=main_model, enable_thinking=False, timeout=30.0, max_retries=1)
                    r = client.complete([{"role": "user", "content": "Reply ONLY: OK"}], max_tokens=16)
            print(f"  -> 27B ok={r['ok']} latency={r['seconds']}s content={r['content']!r} err={r.get('error')}")
            ok_all = ok_all and bool(r["ok"])
        except Exception as exc:
            print(f"  -> 27B FAILED: {type(exc).__name__}: {exc}")
            ok_all = False

    if check_gemini:
        dm = GeminiDecisionClient.from_env(deadline_s=5.0)
        vis_backend = (os.environ.get("VISION_BACKEND") or "main_llm").strip().lower()
        eff_vis_model = main_model if vis_backend == "main_llm" else dm.vision_model
        print(
            f"[CHECK] Testing Gemini DM model=`{dm.model}` mode=`{dm.api_mode}` "
            f"offline_vision=`{vis_backend}:{eff_vis_model}` base_url=`{redact_url(dm.base_url)}`..."
        )
        if not dm.api_key:
            print(f"  -> GEMINI FAILED: {dm._key_error or 'missing_api_key'}! Set GEMINI_API_KEY (or OPENAI_RELAY_API_KEY for relays) in .env.")
            ok_all = False
        else:
            snap = {
                "sid": "smoke/check/search/1",
                "phase": "search",
                "task": "Smoke connectivity check",
                "budget": {"turns_left": 5},
                "trace": [{"op": "read_file", "ref": "manual.md:1-10", "result": "ok"}],
                "state": {"open": [], "checked": ["smoke"], "complete": True},
                "actions": [
                    {"id": "a0", "op": "CONTINUE", "ref": "", "cost": 0},
                    {"id": "a1", "op": "STOP_SEARCH", "ref": "", "cost": 0},
                ],
            }
            res = dm.decide_sync(snap, deadline_s=5.0, meta={"phase": "smoke_check", "arm": "check", "unit_id": "smoke"})
            print(
                f"  -> Gemini ok={res.ok} choice={res.choice!r} reason={res.reason!r} conf={res.confidence} "
                f"latency={res.latency_s}s tok={res.prompt_tokens}/{res.output_tokens}(think={res.thinking_tokens}) err={res.error!r}"
            )
            print(f"  -> Usage ledger: {json.dumps(dm.control_usage_summary(), ensure_ascii=False)}")
            ok_all = ok_all and bool(res.ok)
        dm.close()

    return 0 if ok_all else 2


# ---------------------------------------------------------------------------
# Interleaved Concurrent Execution Engine
# ---------------------------------------------------------------------------


def run_qa_matrix(
    *,
    bench_dir: Path,
    phase: str,  # "search" | "prune"
    arms: list[str],
    run_dir: Path,
    main_client: ChatClient,
    dm_client: GeminiDecisionClient | None,
    concurrency: int = 6,
    max_turns: int = 10,
    max_dm_calls: int = 2,
    limit: int | None = None,
    arm_limits: dict[str, int] | None = None,
    prune_token_threshold: int = 12000,
    prune_block_threshold: int = 4,
    prune_target_tokens: int = 8000,
    controlled_prefix_map: dict[str, list[dict[str, Any]]] | None = None,
    controlled_prefix_sha256: str = "",
    main_route_fingerprint: dict[str, Any] | None = None,
    require_bench_manifest: bool = True,
    allow_synthetic_dabstep: bool = False,
) -> dict[str, Any]:
    snap = _load_verified_benchmark_snapshot(
        bench_dir,
        require_doc_jobs=False,
        require_bench_manifest=require_bench_manifest,
    )
    all_cases = _parse_cases_bytes(snap["cases_bytes"], source_label=str(bench_dir / "cases.jsonl"))
    golds = _parse_golds_bytes(snap["golds_bytes"], source_label=str(bench_dir / "golds.jsonl"))
    all_case_ids = {c.case_id for c in all_cases}
    if all_case_ids != set(golds.keys()):
        missing_g = sorted(all_case_ids - set(golds.keys()))
        orphan_g = sorted(set(golds.keys()) - all_case_ids)
        raise KeyError(
            f"Case/Gold ID mismatch in `{bench_dir}`: missing_golds={missing_g[:5]}, orphan_golds={orphan_g[:5]}"
        )
    cases = all_cases[:limit] if limit is not None else all_cases
    _verify_dabstep_official_bundle(
        cases,
        golds,
        bench_name=bench_dir.name,
        allow_synthetic_dabstep=allow_synthetic_dabstep,
    )
    vision_cache = snap["vision_cache"]

    phase_dir = run_dir / f"{bench_dir.name}_{phase}"
    with _acquire_dir_lock(phase_dir):
        usage_log_path = phase_dir / "dm_usage_events.jsonl"
        late_spec_log_path = phase_dir / "late_speculative_usage.jsonl"
        if dm_client is not None and hasattr(dm_client, "set_usage_log_path"):
            try:
                dm_client.set_usage_log_path(usage_log_path, confine_root=phase_dir)
            except TypeError:
                dm_client.set_usage_log_path(usage_log_path)

        arm_unit_ids: dict[str, list[str]] = {}
        for a in arms:
            a_lim = (arm_limits or {}).get(a)
            if a_lim is not None and a_lim < len(cases):
                arm_unit_ids[a] = _select_stratified_ids(
                    cases,
                    limit=int(a_lim),
                    key_fn=lambda c: c.case_id,
                    bucket_fn=lambda c: c.modality_bucket,
                    seed=20261207,
                )
            else:
                arm_unit_ids[a] = [c.case_id for c in cases]

        dm_eff_cfg = (
            dm_client.effective_config_summary()
            if (dm_client is not None and hasattr(dm_client, "effective_config_summary"))
            else None
        )
        baseline_arm = _canonical_baseline_arm(phase, arms)
        run_meta = {
            "suite_version": SUITE_VERSION,
            "benchmark": bench_dir.name,
            "phase": phase,
            "arms": list(arms),
            "baseline_arm": baseline_arm,
            "num_cases": len(cases),
            "arm_limits": dict(arm_limits or {}),
            "arm_unit_ids": arm_unit_ids,
            "bench_manifest_sha256": snap["bench_manifest_sha"],
            "cases_sha256": snap["cases_sha"],
            "golds_sha256": snap["golds_sha"],
            "vision_cache_sha256": snap["vision_cache_sha"],
            "doc_id_aliases_sha256": snap["aliases_sha"],
            "code_sha256": _code_fingerprint(),
            "main_model": main_client.model,
            "main_endpoint_redacted": redact_url(getattr(main_client, "endpoint_url", "") or ""),
            "main_route_fingerprint": main_route_fingerprint or {
                "mode": "direct",
                "endpoint_redacted": redact_url(getattr(main_client, "endpoint_url", "") or ""),
                "endpoint_sha256": sha256_text(getattr(main_client, "endpoint_url", "") or "") if getattr(main_client, "endpoint_url", "") else "",
            },
            "enable_thinking": main_client.enable_thinking,
            "dm_model": dm_client.model if dm_client else None,
            "dm_api_mode": dm_client.api_mode if dm_client else None,
            "dm_base_url_redacted": redact_url(dm_client.base_url) if dm_client else None,
            "dm_deadline_s": getattr(dm_client, "deadline_s", None) if dm_client else None,
            "dm_thinking_level": getattr(dm_client, "thinking_level", None) if dm_client else None,
            "dm_thinking_budget": getattr(dm_client, "thinking_budget", None) if dm_client else None,
            "dm_effective_config": dm_eff_cfg,
            "concurrency": concurrency,
            "max_turns": max_turns,
            "max_dm_calls": max_dm_calls,
            "prune_token_threshold": prune_token_threshold,
            "prune_block_threshold": prune_block_threshold,
            "prune_target_tokens": prune_target_tokens,
            "controlled_prefix_sha256": controlled_prefix_sha256,
        }
        _check_or_write_run_manifest(phase_dir / "run_manifest.json", run_meta)

        arm_files: dict[str, Path] = {a: phase_dir / f"{a}.jsonl" for a in arms}
        arm_locks: dict[str, threading.Lock] = {a: threading.Lock() for a in arms}
        arm_done: dict[str, dict[str, dict[str, Any]]] = {a: _recover_and_load_jsonl(arm_files[a], "case_id") for a in arms}

        arm_allowed_sets = {a: set(arm_unit_ids[a]) for a in arms}
        work: list[tuple[Case, str]] = []
        for c in cases:
            for a in arms:
                if c.case_id not in arm_allowed_sets[a]:
                    continue
                prev = arm_done[a].get(c.case_id)
                if (
                    prev is not None
                    and str(prev.get("status", "ok")) not in _RETRYABLE_QA_STATUSES
                    and not _record_dm_all_failed(prev, a)
                ):
                    continue
                work.append((c, a))

        print(f"[{bench_dir.name}:{phase}] arms={arms} total_cases={len(cases)} pending_units={len(work)} concurrency={concurrency}")

        def _worker(item: tuple[Case, str]) -> tuple[str, dict[str, Any]]:
            c, a = item
            exec_id = uuid.uuid4().hex[:12]
            try:
                res = run_qa_case_with_hooks(
                    c,
                    phase=phase,
                    arm=a,
                    main_client=main_client,
                    dm_client=dm_client if a not in _NON_DM_ARMS else None,
                    max_turns=max_turns,
                    max_dm_calls=max_dm_calls,
                    prune_token_threshold=prune_token_threshold,
                    prune_block_threshold=prune_block_threshold,
                    prune_target_tokens=prune_target_tokens,
                    vision_cache=vision_cache,
                    controlled_prefix_blocks=(controlled_prefix_map or {}).get(c.case_id),
                    allow_synthetic_dabstep=allow_synthetic_dabstep,
                    late_spec_log_path=late_spec_log_path,
                    execution_id=exec_id,
                )
            except Exception as exc:
                res = {
                    "execution_id": exec_id,
                    "case_id": c.case_id,
                    "doc_id": c.doc_id,
                    "benchmark": c.benchmark,
                    "modality_bucket": c.modality_bucket,
                    "family": c.family,
                    "phase": phase,
                    "arm": a,
                    "status": "worker_error",
                    "raw_answer": "",
                    "final_error": f"{type(exc).__name__}: {exc}",
                    "turns": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "discarded_prompt_tokens": 0,
                    "discarded_completion_tokens": 0,
                    "dm_calls_used": 0,
                    "dm_block_s": 0.0,
                    "spec_discard_wait_s": 0.0,
                    "spec_discard_unknown_usage_count": 0,
                    "prune_triggered": False,
                    "protocol_errors": 0,
                    "decision_events": [],
                    "elapsed_s": 0.0,
                }

            res["dm_all_failed"] = _record_dm_all_failed(res, a)
            score_upd = _safe_score(
                c.case_id,
                res.get("raw_answer", ""),
                golds.get(c.case_id),
                run_status=str(res.get("status", "ok")),
                case_question=c.question,
                case_guidelines=c.guidelines,
            )
            res.update(score_upd)
            _append_jsonl_locked(arm_files[a], res, arm_locks[a])
            return a, res

        done_count = 0
        if work:
            with ThreadPoolExecutor(max_workers=max(1, concurrency), thread_name_prefix="eval_worker") as pool:
                futs = [pool.submit(_worker, item) for item in work]
                for fut in as_completed(futs):
                    a, r = fut.result()
                    arm_done[a][r["case_id"]] = r
                    done_count += 1
                    if done_count % 20 == 0 or done_count == len(work):
                        print(f"  progress {done_count}/{len(work)} | last={a}:{r['case_id']} ok={r.get('correct')} {r.get('elapsed_s')}s")

        if usage_log_path.is_file() or dm_client is not None:
            usage_summary = summarize_persistent_usage_log(usage_log_path, kind="control")
            if usage_summary["requests_total"] == 0 and dm_client is not None:
                usage_summary["model"] = dm_client.model
            _write_text_atomic(phase_dir / "dm_usage.json", json.dumps(usage_summary, ensure_ascii=False, indent=2))

        summary = summarize_qa_phase(phase_dir, arms=arms, baseline_arm=baseline_arm, arm_expected_ids=arm_unit_ids)
        _write_text_atomic(phase_dir / "summary.json", json.dumps(summary, ensure_ascii=False, indent=2))
        return summary


def _artifact_integrity_ok(
    art: dict[str, Any] | None,
    *,
    expected_arm: str | None = None,
    expected_source_shas: dict[str, str] | None = None,
    expected_frozen_sha: str | None = None,
) -> bool:
    """Verify build artifact is `ok`, bound to expected arm & source SHAs, and matches cards/frozen digests."""
    if not isinstance(art, dict):
        return False
    if art.get("build_status") != "ok":
        return False
    if expected_arm is not None and art.get("arm") != expected_arm:
        return False
    if expected_source_shas is not None:
        if art.get("source_doc_shas") != expected_source_shas:
            return False
    declared = str(art.get("artifact_sha256") or "")
    cards = art.get("cards")
    if not declared or not isinstance(cards, list):
        return False
    if expected_source_shas:
        allowed_shas = set(expected_source_shas.values())
        for c in cards:
            if not isinstance(c, dict):
                return False
            c_sha = str(c.get("source_sha256") or "")
            if c_sha and c_sha not in allowed_shas:
                return False
    recomputed = _compute_cards_sha256(cards)
    if recomputed != declared:
        return False
    if expected_frozen_sha is not None and recomputed != expected_frozen_sha:
        return False
    return True


def run_construct_and_downstream(
    *,
    bench_dir: Path,
    arms: list[str],
    run_dir: Path,
    main_client: ChatClient,
    dm_client: GeminiDecisionClient | None,
    concurrency: int = 6,
    max_dm_calls: int = 3,
    max_qa_turns: int = 10,
    doc_limit: int | None = None,
    arm_doc_limits: dict[str, int] | None = None,
    main_route_fingerprint: dict[str, Any] | None = None,
    require_bench_manifest: bool = True,
    allow_synthetic_dabstep: bool = False,
) -> dict[str, Any]:
    """Two-stage strict isolation: locks single-read verified inputs before Stage 3A, freezes verified artifacts, then runs Stage 3B."""
    snap = _load_verified_benchmark_snapshot(
        bench_dir,
        require_doc_jobs=True,
        require_bench_manifest=require_bench_manifest,
    )
    # Parse ONLY doc_jobs before Stage 3A; keep verified cases_bytes & golds_bytes opaque until Stage 3B!
    doc_jobs = _parse_doc_jobs_bytes(snap["doc_jobs_bytes"], source_label=str(bench_dir / "doc_jobs.jsonl"), limit=doc_limit)
    job_source_shas: dict[str, dict[str, str]] = {
        j.doc_id: {s.source_id: s.sha256 for s in j.sources} for j in doc_jobs
    }
    vision_cache = snap["vision_cache"]
    doc_aliases = snap["doc_aliases"]

    build_dir = run_dir / f"{bench_dir.name}_construct"
    qa_dir = run_dir / f"{bench_dir.name}_downstream_qa"
    with _acquire_dir_lock(build_dir):
        usage_log_path = build_dir / "dm_usage_events.jsonl"
        late_spec_log_path = build_dir / "late_speculative_usage.jsonl"
        if dm_client is not None and hasattr(dm_client, "set_usage_log_path"):
            try:
                dm_client.set_usage_log_path(usage_log_path, confine_root=build_dir)
            except TypeError:
                dm_client.set_usage_log_path(usage_log_path)

        arm_doc_ids: dict[str, list[str]] = {}
        for a in arms:
            a_lim = (arm_doc_limits or {}).get(a)
            if a_lim is not None and a_lim < len(doc_jobs):
                arm_doc_ids[a] = _select_stratified_ids(
                    doc_jobs,
                    limit=int(a_lim),
                    key_fn=lambda j: j.doc_id,
                    bucket_fn=lambda j: j.cluster_id or j.benchmark,
                    seed=20261207,
                )
            else:
                arm_doc_ids[a] = [j.doc_id for j in doc_jobs]

        dm_eff_cfg = (
            dm_client.effective_config_summary()
            if (dm_client is not None and hasattr(dm_client, "effective_config_summary"))
            else None
        )
        baseline_arm = _canonical_baseline_arm("construct", arms)
        job_content_shas: dict[str, set[str]] = {
            j.doc_id: {
                str(s.meta.get("content_sha256") or "")
                for s in j.sources
                if isinstance(s.meta, dict) and s.meta.get("content_sha256")
            }
            for j in doc_jobs
        }
        build_meta = {
            "suite_version": SUITE_VERSION,
            "benchmark": bench_dir.name,
            "phase": "construct",
            "arms": list(arms),
            "baseline_arm": baseline_arm,
            "num_doc_jobs": len(doc_jobs),
            "arm_unit_ids": arm_doc_ids,
            "bench_manifest_sha256": snap["bench_manifest_sha"],
            "doc_jobs_sha256": snap["doc_jobs_sha"],
            "cases_sha256": snap["cases_sha"],
            "golds_sha256": snap["golds_sha"],
            "vision_cache_sha256": snap["vision_cache_sha"],
            "doc_id_aliases_sha256": snap["aliases_sha"],
            "code_sha256": _code_fingerprint(),
            "main_model": main_client.model,
            "main_endpoint_redacted": redact_url(getattr(main_client, "endpoint_url", "") or ""),
            "main_route_fingerprint": main_route_fingerprint or {
                "mode": "direct",
                "endpoint_redacted": redact_url(getattr(main_client, "endpoint_url", "") or ""),
                "endpoint_sha256": sha256_text(getattr(main_client, "endpoint_url", "") or "") if getattr(main_client, "endpoint_url", "") else "",
            },
            "enable_thinking": main_client.enable_thinking,
            "dm_model": dm_client.model if dm_client else None,
            "dm_api_mode": dm_client.api_mode if dm_client else None,
            "dm_base_url_redacted": redact_url(dm_client.base_url) if dm_client else None,
            "dm_deadline_s": getattr(dm_client, "deadline_s", None) if dm_client else None,
            "dm_thinking_level": getattr(dm_client, "thinking_level", None) if dm_client else None,
            "dm_thinking_budget": getattr(dm_client, "thinking_budget", None) if dm_client else None,
            "dm_effective_config": dm_eff_cfg,
            "concurrency": concurrency,
            "max_turns": max_qa_turns,
            "max_dm_calls": max_dm_calls,
        }
        _check_or_write_run_manifest(build_dir / "run_manifest.json", build_meta, extra_output_dirs=(qa_dir,))

        # Refuse missing/corrupted/incomplete frozen_artifacts_manifest.json (NEVER fall back to self-certification!)
        has_frozen_manifest = False
        prior_frozen_shas: dict[str, dict[str, str]] = {}
        prior_file_shas: dict[str, str] = {}
        frozen_manifest_path = build_dir / "frozen_artifacts_manifest.json"
        has_existing_qa = qa_dir.is_dir() and any(qa_dir.glob("*.jsonl"))
        has_existing_artifacts = any((build_dir / f"{a}_artifacts.jsonl").is_file() for a in arms)
        if not frozen_manifest_path.is_file() and has_existing_qa:
            raise ValueError(
                f"Missing frozen_artifacts_manifest.json at `{frozen_manifest_path}` while Stage 3B downstream QA "
                f"results already exist in `{qa_dir}`; refusing self-certified artifact reuse."
            )
        if frozen_manifest_path.is_file():
            try:
                fm_prev = json.loads(frozen_manifest_path.read_text(encoding="utf-8"))
            except Exception as exc:
                raise ValueError(
                    f"Corrupted frozen_artifacts_manifest.json at `{frozen_manifest_path}` ({type(exc).__name__}); "
                    "refusing unverified artifact reuse."
                ) from exc
            if (
                not isinstance(fm_prev, dict)
                or not isinstance(fm_prev.get("verified_doc_artifact_sha256"), dict)
                or not isinstance(fm_prev.get("artifact_files_sha256"), dict)
                or not str(fm_prev.get("doc_jobs_sha256") or "").strip()
            ):
                raise ValueError(
                    f"Invalid frozen_artifacts_manifest.json schema at `{frozen_manifest_path}`; "
                    "refusing unverified artifact reuse."
                )
            if str(fm_prev.get("doc_jobs_sha256")) != snap["doc_jobs_sha"]:
                raise ValueError(
                    f"frozen_artifacts_manifest.json doc_jobs_sha256 mismatch at `{frozen_manifest_path}`: "
                    f"frozen={fm_prev.get('doc_jobs_sha256')} != current={snap['doc_jobs_sha']}."
                )
            has_frozen_manifest = True
            prior_frozen_shas = fm_prev["verified_doc_artifact_sha256"]
            prior_file_shas = {str(k): str(v) for k, v in fm_prev["artifact_files_sha256"].items()}

        # --- Stage 3A: Offline Construction (ZERO questions, ZERO golds parsed yet!) ---
        arm_build_files = {a: build_dir / f"{a}_artifacts.jsonl" for a in arms}
        arm_locks = {a: threading.Lock() for a in arms}
        arm_file_digest_ok: dict[str, bool] = {}
        for a in arms:
            if not has_frozen_manifest:
                # Without a frozen manifest, stray pre-existing artifact files are NEVER self-certified!
                arm_file_digest_ok[a] = not has_existing_artifacts
            else:
                exp_fsha = prior_file_shas.get(a, "")
                if not exp_fsha or not arm_build_files[a].is_file():
                    arm_file_digest_ok[a] = False
                else:
                    arm_file_digest_ok[a] = sha256_file(arm_build_files[a]) == exp_fsha
        arm_artifacts: dict[str, dict[str, dict[str, Any]]] = {
            a: _recover_and_load_jsonl(arm_build_files[a], "doc_id") for a in arms
        }

        arm_doc_sets = {a: set(arm_doc_ids[a]) for a in arms}
        build_work: list[tuple[DocJob, str]] = []
        for job in doc_jobs:
            for a in arms:
                if job.doc_id not in arm_doc_sets[a]:
                    continue
                prev = arm_artifacts[a].get(job.doc_id)
                frozen_sha = (prior_frozen_shas.get(a) or {}).get(job.doc_id)
                # Require valid frozen manifest & matching file digest to reuse ANY pre-existing artifact (zero self-cert)!
                if (not has_frozen_manifest) or (not frozen_sha) or (not arm_file_digest_ok.get(a, False)):
                    build_work.append((job, a))
                    continue
                # Recompute & verify cards SHA-256, arm ownership, source_doc_shas, frozen digest, AND DM health!
                if _artifact_integrity_ok(
                    prev,
                    expected_arm=a,
                    expected_source_shas=job_source_shas[job.doc_id],
                    expected_frozen_sha=frozen_sha,
                ) and not _record_dm_all_failed(prev, a):
                    continue
                build_work.append((job, a))

        print(f"[{bench_dir.name}:construct] arms={arms} docs={len(doc_jobs)} pending_builds={len(build_work)}")

        def _build_worker(item: tuple[DocJob, str]) -> tuple[str, dict[str, Any]]:
            job, a = item
            exec_id = uuid.uuid4().hex[:12]
            try:
                art = run_construct_doc_job(
                    job,
                    arm=a,
                    main_client=main_client,
                    dm_client=dm_client if a not in ("G0", "G2") else None,
                    max_dm_calls=max_dm_calls,
                    vision_cache=vision_cache,
                    late_spec_log_path=late_spec_log_path,
                    execution_id=exec_id,
                )
            except Exception as exc:
                art = {
                    "execution_id": exec_id,
                    "doc_id": job.doc_id,
                    "benchmark": job.benchmark,
                    "cluster_id": job.cluster_id,
                    "phase": "construct",
                    "arm": a,
                    "build_status": "build_error",
                    "build_error": f"{type(exc).__name__}: {exc}",
                    "source_doc_shas": dict(job_source_shas.get(job.doc_id, {})),
                    "cards": [],
                    "artifact_sha256": "",
                    "num_cards": 0,
                    "num_verified": 0,
                    "num_conflicts_preserved": 0,
                    "num_missing_or_deferred": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "discarded_prompt_tokens": 0,
                    "discarded_completion_tokens": 0,
                    "dm_calls_used": 0,
                    "dm_block_s": 0.0,
                    "spec_discard_wait_s": 0.0,
                    "spec_discard_unknown_usage_count": 0,
                    "decision_events": [],
                    "elapsed_s": 0.0,
                }
            art["dm_all_failed"] = _record_dm_all_failed(art, a)
            _append_jsonl_locked(arm_build_files[a], art, arm_locks[a])
            return a, art

        if build_work:
            done = 0
            with ThreadPoolExecutor(max_workers=max(1, concurrency), thread_name_prefix="build_worker") as pool:
                futs = [pool.submit(_build_worker, item) for item in build_work]
                for fut in as_completed(futs):
                    a, art = fut.result()
                    arm_artifacts[a][art["doc_id"]] = art
                    done += 1
                    if done % 20 == 0 or done == len(build_work):
                        print(
                            f"  build progress {done}/{len(build_work)} | {a}:{art['doc_id']} "
                            f"status={art.get('build_status')} cards={art.get('num_cards')} verified={art.get('num_verified')}"
                        )

        # Freeze verified per-doc card digests BEFORE parsing any QA cases!
        verified_art_shas: dict[str, dict[str, str]] = {}
        for a in arms:
            verified_art_shas[a] = {}
            for did, art in arm_artifacts[a].items():
                if did in arm_doc_sets[a] and _artifact_integrity_ok(
                    art,
                    expected_arm=a,
                    expected_source_shas=job_source_shas.get(did),
                ):
                    verified_art_shas[a][did] = _compute_cards_sha256(art["cards"])

        frozen_hashes = {a: sha256_file(arm_build_files[a]) if arm_build_files[a].is_file() else "" for a in arms}
        _write_text_atomic(
            frozen_manifest_path,
            json.dumps(
                {
                    "suite_version": SUITE_VERSION,
                    "doc_jobs_sha256": snap["doc_jobs_sha"],
                    "artifact_files_sha256": frozen_hashes,
                    "verified_doc_artifact_sha256": verified_art_shas,
                },
                indent=2,
            ),
        )

        # --- Stage 3B: Fixed-Denominator Downstream QA parsed strictly from pre-locked verified bytes! ---
        cases = _parse_cases_bytes(snap["cases_bytes"], source_label=str(bench_dir / "cases.jsonl"))
        golds = _parse_golds_bytes(snap["golds_bytes"], source_label=str(bench_dir / "golds.jsonl"))
        case_id_set = {c.case_id for c in cases}
        if case_id_set != set(golds.keys()):
            missing_g = sorted(case_id_set - set(golds.keys()))
            orphan_g = sorted(set(golds.keys()) - case_id_set)
            raise KeyError(
                f"Case/Gold ID mismatch in `{bench_dir}`: missing_golds={missing_g[:5]}, orphan_golds={orphan_g[:5]}"
            )
        _verify_dabstep_official_bundle(
            cases,
            golds,
            bench_name=bench_dir.name,
            allow_synthetic_dabstep=allow_synthetic_dabstep,
        )

        qa_dir.mkdir(parents=True, exist_ok=True)
        qa_files = {a: qa_dir / f"{a}.jsonl" for a in arms}
        qa_locks = {a: threading.Lock() for a in arms}
        qa_done = {a: _recover_and_load_jsonl(qa_files[a], "case_id") for a in arms}

        # Fixed denominator: EVERY case belonging to a pre-locked `arm_doc_ids[a]` counts in the denominator!
        qa_expected_ids: dict[str, list[str]] = {a: [] for a in arms}
        qa_expected_art_sha: dict[str, dict[str, str]] = {a: {} for a in arms}
        qa_expected_src_shas: dict[str, dict[str, dict[str, str]]] = {a: {} for a in arms}
        qa_upstream_failed: dict[str, set[str]] = {a: set() for a in arms}
        qa_work: list[tuple[Case, str, dict[str, Any], dict[str, str], dict[str, str]]] = []
        # Disk-verified content hash cache (NEVER trusts self-reported SourceRef.meta["content_sha256"]!)
        verified_pages_sha_cache: dict[tuple[str, str], str] = {}

        def _verified_doc_pages_sha(src_path: str, expected_sha: str) -> str:
            sp = assert_not_frozen_heldout(Path(src_path))
            ck = (str(sp.resolve()), expected_sha)
            if ck in verified_pages_sha_cache:
                return verified_pages_sha_cache[ck]
            raw = sp.read_bytes()
            actual = hashlib.sha256(raw).hexdigest()
            if not expected_sha or actual != expected_sha:
                raise PermissionError(
                    f"Stage 3B source SHA-256 mismatch on `{sp}`: expected={expected_sha}, actual={actual}"
                )
            pages_h = actual
            if sp.suffix.lower() == ".json":
                obj = json.loads(raw.decode("utf-8"))
                if isinstance(obj, dict) and isinstance(obj.get("pages"), list):
                    pages_h = hashlib.sha256(
                        json.dumps(obj["pages"], sort_keys=True, ensure_ascii=False).encode("utf-8")
                    ).hexdigest()
            verified_pages_sha_cache[ck] = pages_h
            return pages_h

        for c in cases:
            canonical_did = doc_aliases.get(c.doc_id, c.doc_id)
            case_in_any_arm = any(canonical_did in arm_doc_sets[a] for a in arms)
            # ALWAYS disk-verify EVERY case-side source file BEFORE checking resume reuse or launching QA!
            case_src_pages_h: dict[int, str] = {}
            if case_in_any_arm or canonical_did in job_source_shas:
                for cs_idx, cs in enumerate(c.allowed_sources):
                    case_src_pages_h[cs_idx] = _verified_doc_pages_sha(cs.path, cs.sha256)

            verified_aliases_for_case: dict[str, str] = {}
            if canonical_did in job_source_shas:
                # Bound per-source verification: EVERY DocJob source must match ONE case source in BOTH source_id AND disk-verified digest!
                job_obj = next((j for j in doc_jobs if j.doc_id == canonical_did), None)
                unauthorized_job_sources: list[str] = []
                if job_obj is not None:
                    for js in job_obj.sources:
                        matched_cs: Any = None
                        js_pages_h = _verified_doc_pages_sha(js.path, js.sha256)
                        # Prefer exact source_id match first, then verified doc_id_aliases match
                        ordered_cs = sorted(
                            enumerate(c.allowed_sources),
                            key=lambda pair: (0 if pair[1].source_id == js.source_id else 1, pair[0]),
                        )
                        for cs_idx, cs in ordered_cs:
                            sid_bound = (cs.source_id == js.source_id) or (doc_aliases.get(cs.source_id) == js.source_id)
                            if not sid_bound:
                                continue
                            cs_pages_h = case_src_pages_h.get(cs_idx) or _verified_doc_pages_sha(cs.path, cs.sha256)
                            if cs.sha256 == js.sha256 or cs_pages_h == js_pages_h:
                                matched_cs = cs
                                break
                        if matched_cs is None:
                            unauthorized_job_sources.append(js.source_id)
                        elif matched_cs.source_id != js.source_id:
                            verified_aliases_for_case[js.source_id] = matched_cs.source_id
                if unauthorized_job_sources:
                    raise ValueError(
                        f"Stage 3B source identity mismatch: case {c.case_id!r} (doc_id={c.doc_id!r} -> {canonical_did!r}) "
                        f"does not authorize DocJob source(s) {unauthorized_job_sources}."
                    )
            for a in arms:
                if canonical_did not in arm_doc_sets[a]:
                    continue
                qa_expected_ids[a].append(c.case_id)
                recomputed_sha = verified_art_shas[a].get(canonical_did)
                if recomputed_sha is None:
                    # Failed/tampered upstream build does NOT vanish from denominator!
                    qa_upstream_failed[a].add(c.case_id)
                    continue
                art = arm_artifacts[a][canonical_did]
                exp_doc_shas = job_source_shas.get(canonical_did, {})
                qa_expected_art_sha[a][c.case_id] = recomputed_sha
                qa_expected_src_shas[a][c.case_id] = exp_doc_shas
                prev = qa_done[a].get(c.case_id)
                if (
                    prev is not None
                    and str(prev.get("status", "ok")) not in _RETRYABLE_QA_STATUSES
                    and str(prev.get("arm", "")) == a
                    and str(prev.get("artifact_sha256", "")) == recomputed_sha
                    and prev.get("source_doc_shas") == exp_doc_shas
                    and not bool(prev.get("upstream_dm_all_failed", False))
                    and not _record_dm_all_failed(art, a)
                ):
                    continue
                qa_work.append((c, a, art, exp_doc_shas, dict(verified_aliases_for_case)))

        print(f"[{bench_dir.name}:downstream_qa] arms={arms} pending_qa={len(qa_work)} (0 Gemini control calls)")

        def _qa_worker(item: tuple[Case, str, dict[str, Any], dict[str, str], dict[str, str]]) -> tuple[str, dict[str, Any]]:
            c, a, art, exp_doc_shas, case_aliases = item
            exec_id = uuid.uuid4().hex[:12]
            cards = list(art.get("cards") or [])
            recomputed_sha = _compute_cards_sha256(cards)
            try:
                res = run_qa_case_with_hooks(
                    c,
                    phase="downstream_qa",
                    arm=a,
                    main_client=main_client,
                    dm_client=None,
                    max_turns=max_qa_turns,
                    max_dm_calls=0,
                    vision_cache=vision_cache,
                    rule_cards=cards,
                    allow_synthetic_dabstep=allow_synthetic_dabstep,
                    execution_id=exec_id,
                    verified_source_aliases=case_aliases or None,
                )
                res["artifact_sha256"] = recomputed_sha
                res["source_doc_shas"] = dict(exp_doc_shas)
                res["upstream_dm_all_failed"] = _record_dm_all_failed(art, a)
            except Exception as exc:
                res = {
                    "execution_id": exec_id,
                    "case_id": c.case_id, "doc_id": c.doc_id, "benchmark": c.benchmark,
                    "modality_bucket": c.modality_bucket, "phase": "downstream_qa", "arm": a,
                    "status": "worker_error", "raw_answer": "", "final_error": f"{type(exc).__name__}: {exc}",
                    "artifact_sha256": recomputed_sha,
                    "source_doc_shas": dict(exp_doc_shas),
                    "upstream_dm_all_failed": _record_dm_all_failed(art, a),
                    "turns": 0, "prompt_tokens": 0, "completion_tokens": 0, "elapsed_s": 0.0,
                }
            score_upd = _safe_score(
                c.case_id,
                res.get("raw_answer", ""),
                golds.get(c.case_id),
                run_status=str(res.get("status", "ok")),
                case_question=c.question,
                case_guidelines=c.guidelines,
            )
            res.update(score_upd)
            _append_jsonl_locked(qa_files[a], res, qa_locks[a])
            return a, res

        if qa_work:
            done = 0
            with ThreadPoolExecutor(max_workers=max(1, concurrency), thread_name_prefix="dqa_worker") as pool:
                futs = [pool.submit(_qa_worker, item) for item in qa_work]
                for fut in as_completed(futs):
                    a, r = fut.result()
                    qa_done[a][r["case_id"]] = r
                    done += 1
                    if done % 20 == 0 or done == len(qa_work):
                        print(f"  downstream QA progress {done}/{len(qa_work)} | {a}:{r['case_id']} ok={r.get('correct')}")

        if usage_log_path.is_file() or dm_client is not None:
            usage_summary = summarize_persistent_usage_log(usage_log_path, kind="control")
            if usage_summary["requests_total"] == 0 and dm_client is not None:
                usage_summary["model"] = dm_client.model
            _write_text_atomic(build_dir / "dm_usage.json", json.dumps(usage_summary, ensure_ascii=False, indent=2))

        qa_summary = summarize_qa_phase(
            qa_dir,
            arms=arms,
            baseline_arm=baseline_arm,
            arm_expected_ids=qa_expected_ids,
            arm_expected_artifact_sha=qa_expected_art_sha,
            arm_expected_source_shas=qa_expected_src_shas,
            arm_upstream_failed_ids=qa_upstream_failed,
        )
        active_build_execs: dict[str, dict[str, str]] = {
            a: {did: str(arm_artifacts[a][did].get("execution_id") or "") for did in arm_doc_ids[a] if did in arm_artifacts[a]}
            for a in arms
        }
        late_build_map = _summarize_late_speculative_log(late_spec_log_path, active_unit_execs_by_arm=active_build_execs)
        build_summary: dict[str, Any] = {}
        for a in arms:
            scoped = [arm_artifacts[a][did] for did in arm_doc_ids[a] if did in arm_artifacts[a]]
            ok_n = sum(
                1 for x in scoped
                if _artifact_integrity_ok(
                    x,
                    expected_arm=a,
                    expected_source_shas=job_source_shas.get(str(x.get("doc_id", ""))),
                )
            )
            err_n = len(arm_doc_ids[a]) - ok_n
            b_events = [ev for x in scoped for ev in (x.get("decision_events") or [])]
            b_dm_calls = sum(int(x.get("dm_calls_used", 0)) for x in scoped)
            b_dm_ok = sum(1 for ev in b_events if isinstance(ev, dict) and _event_dm_ok(ev))
            b_dm_failed_docs = sum(1 for x in scoped if _record_dm_all_failed(x, a))
            base_prompt = sum(int(x.get("prompt_tokens", 0)) for x in scoped)
            base_disc = sum(int(x.get("discarded_prompt_tokens", 0)) + int(x.get("discarded_completion_tokens", 0)) for x in scoped)
            base_unk = sum(int(x.get("spec_discard_unknown_usage_count", 0)) for x in scoped)
            late_a = late_build_map.get(a, {"resolved_count": 0, "resolved_prompt_tokens": 0, "resolved_completion_tokens": 0, "historical_discarded_tokens": 0})
            eff_prompt = base_prompt + late_a["resolved_prompt_tokens"]
            eff_disc = base_disc + late_a["resolved_prompt_tokens"] + late_a["resolved_completion_tokens"]
            eff_unk = max(0, base_unk - late_a["resolved_count"])
            build_summary[a] = {
                "docs_expected": len(arm_doc_ids[a]),
                "docs_total": len(scoped),
                "docs_ok": ok_n,
                "docs_failed_or_partial": err_n,
                "docs_dm_all_failed": b_dm_failed_docs,
                "avg_cards": round(sum(int(x.get("num_cards", 0)) for x in scoped) / max(1, len(scoped)), 2),
                "avg_verified": round(sum(int(x.get("num_verified", 0)) for x in scoped) / max(1, len(scoped)), 2),
                "avg_conflicts_preserved": round(sum(int(x.get("num_conflicts_preserved", 0)) for x in scoped) / max(1, len(scoped)), 2),
                "avg_elapsed_s": round(sum(float(x.get("elapsed_s", 0.0)) for x in scoped) / max(1, len(scoped)), 2),
                "avg_dm_block_s": round(sum(float(x.get("dm_block_s", 0.0)) for x in scoped) / max(1, len(scoped)), 3),
                "avg_spec_discard_wait_s": round(sum(float(x.get("spec_discard_wait_s", 0.0)) for x in scoped) / max(1, len(scoped)), 3),
                "base_prompt_tokens": base_prompt,
                "avg_prompt_tokens": round(eff_prompt / len(scoped), 1) if scoped else 0.0,
                "base_discarded_tokens": base_disc,
                "base_spec_discard_unknown_usage_count": base_unk,
                "late_spec_resolved_count": late_a["resolved_count"],
                "historical_discarded_tokens": late_a.get("historical_discarded_tokens", 0),
                "active_unit_execution_ids": active_build_execs[a],
                "spec_discard_unknown_usage_count": eff_unk,
                "total_dm_calls": b_dm_calls,
                "dm_events_ok": b_dm_ok,
                "dm_all_failed": bool((a not in _NON_DM_ARMS) and b_dm_calls > 0 and b_dm_ok == 0),
                "total_discarded_tokens": eff_disc,
            }
        combined = {
            "build": build_summary,
            "downstream_qa": qa_summary,
            "dm_all_failed_arms": sorted({a for a, st in build_summary.items() if st.get("dm_all_failed")} | set(qa_summary.get("dm_all_failed_arms") or [])),
        }
        _write_text_atomic(build_dir / "summary.json", json.dumps(combined, ensure_ascii=False, indent=2))
        return combined


# ---------------------------------------------------------------------------
# Fixed-Denominator Matched Paired Summary & Advisor Capability Map Generator
# ---------------------------------------------------------------------------


def summarize_qa_phase(
    phase_dir: Path,
    *,
    arms: list[str],
    baseline_arm: str,
    arm_expected_ids: dict[str, list[str]] | None = None,
    arm_expected_artifact_sha: dict[str, dict[str, str]] | None = None,
    arm_expected_source_shas: dict[str, dict[str, dict[str, str]]] | None = None,
    arm_upstream_failed_ids: dict[str, set[str]] | None = None,
) -> dict[str, Any]:
    by_arm: dict[str, dict[str, dict[str, Any]]] = {}
    for a in arms:
        loaded = _recover_and_load_jsonl(phase_dir / f"{a}.jsonl", "case_id")
        loaded = {k: v for k, v in loaded.items() if str(v.get("arm", a)) == a}
        if arm_expected_ids is not None and a in arm_expected_ids:
            allowed = set(arm_expected_ids[a])
            loaded = {k: v for k, v in loaded.items() if k in allowed}
        if arm_expected_artifact_sha is not None and a in arm_expected_artifact_sha:
            exp_shas = arm_expected_artifact_sha[a]
            loaded = {
                k: v for k, v in loaded.items()
                if k in exp_shas and str(v.get("artifact_sha256", "")) == str(exp_shas[k])
            }
        if arm_expected_source_shas is not None and a in arm_expected_source_shas:
            exp_src_map = arm_expected_source_shas[a]
            loaded = {
                k: v for k, v in loaded.items()
                if k in exp_src_map and v.get("source_doc_shas") == exp_src_map[k]
            }
        by_arm[a] = loaded

    active_qa_execs: dict[str, dict[str, str]] = {
        a: {cid: str(rec.get("execution_id") or "") for cid, rec in by_arm[a].items()}
        for a in arms
    }
    late_qa_map = _summarize_late_speculative_log(
        phase_dir / "late_speculative_usage.jsonl",
        active_unit_execs_by_arm=active_qa_execs,
    )
    baseline_present = baseline_arm in by_arm
    base_map = by_arm.get(baseline_arm, {}) if baseline_present else {}
    arm_stats: dict[str, Any] = {}
    for a in arms:
        recs = list(by_arm[a].values())
        n = len(recs)
        expected_n = len(arm_expected_ids[a]) if (arm_expected_ids is not None and a in arm_expected_ids) else n
        upstream_fail_n = len(arm_upstream_failed_ids.get(a, set())) if arm_upstream_failed_ids else 0
        infra_fail_n = sum(1 for r in recs if str(r.get("status", "ok")) in _INFRA_FAIL_STATUSES)
        dm_failed_units_n = sum(1 for r in recs if _record_dm_all_failed(r, a) or bool(r.get("upstream_dm_all_failed", False)))
        missing_n = max(0, expected_n - n - upstream_fail_n)
        correct = sum(1 for r in recs if r.get("correct"))
        strict = sum(1 for r in recs if r.get("strict_exact"))
        blind_audit_n = sum(1 for r in recs if bool(r.get("needs_blind_audit")))
        auto_recs = [r for r in recs if not bool(r.get("needs_blind_audit"))]
        auto_scored_n = len(auto_recs)
        auto_scored_correct = sum(1 for r in auto_recs if r.get("correct"))
        elapsed = [float(r.get("elapsed_s", 0.0)) for r in recs]
        dm_blocks = [float(r.get("dm_block_s", 0.0)) for r in recs]
        spec_waits = [float(r.get("spec_discard_wait_s", 0.0)) for r in recs]
        base_prompt_toks = sum(int(r.get("prompt_tokens", 0)) for r in recs)
        base_discarded_toks = sum(int(r.get("discarded_prompt_tokens", 0)) + int(r.get("discarded_completion_tokens", 0)) for r in recs)
        proto_errs = sum(int(r.get("protocol_errors", 0)) for r in recs)
        triggered = sum(1 for r in recs if r.get("prune_triggered") or int(r.get("dm_calls_used", 0)) > 0)

        events = [ev for r in recs for ev in (r.get("decision_events") or [])]
        applied = sum(1 for ev in events if ev.get("applied"))
        stale = sum(1 for ev in events if ev.get("reject_reason") == "stale_version")
        timeouts = sum(1 for ev in events if "timeout" in str(ev.get("reject_reason", "")) or "deadline" in str(ev.get("reject_reason", "")))
        dm_calls_total = sum(int(r.get("dm_calls_used", 0)) for r in recs)
        dm_events_ok = sum(1 for ev in events if isinstance(ev, dict) and _event_dm_ok(ev))
        dm_all_failed = bool((a not in _NON_DM_ARMS) and dm_calls_total > 0 and dm_events_ok == 0)
        base_spec_unknown_cnt = sum(int(r.get("spec_discard_unknown_usage_count", 0)) for r in recs)
        late_a = late_qa_map.get(a, {"resolved_count": 0, "resolved_prompt_tokens": 0, "resolved_completion_tokens": 0, "historical_discarded_tokens": 0})
        eff_prompt_toks = base_prompt_toks + late_a["resolved_prompt_tokens"]
        discarded_toks = base_discarded_toks + late_a["resolved_prompt_tokens"] + late_a["resolved_completion_tokens"]
        spec_unknown_cnt = max(0, base_spec_unknown_cnt - late_a["resolved_count"])

        # Matched paired comparison on pre-locked shared denominator (including upstream build fails as wrong!)
        if arm_expected_ids is not None and a in arm_expected_ids and baseline_arm in arm_expected_ids:
            shared_expected = sorted(set(arm_expected_ids[a]) & set(arm_expected_ids[baseline_arm]))
        else:
            shared_expected = sorted(set(by_arm[a].keys()) & set(base_map.keys()))
        # Shared ids where both arms have an observed result (or upstream_build_failed)
        a_up_fail = (arm_upstream_failed_ids or {}).get(a, set())
        b_up_fail = (arm_upstream_failed_ids or {}).get(baseline_arm, set())
        shared_ids = [
            cid for cid in shared_expected
            if (cid in by_arm[a] or cid in a_up_fail) and (cid in base_map or cid in b_up_fail)
        ]
        shared_n = len(shared_ids)
        paired_base_ok = sum(1 for cid in shared_ids if cid in base_map and base_map[cid].get("correct"))
        paired_arm_ok = sum(1 for cid in shared_ids if cid in by_arm[a] and by_arm[a][cid].get("correct"))
        fixed = sum(1 for cid in shared_ids if (not (cid in base_map and base_map[cid].get("correct"))) and (cid in by_arm[a] and by_arm[a][cid].get("correct")))
        broken = sum(1 for cid in shared_ids if (cid in base_map and base_map[cid].get("correct")) and (not (cid in by_arm[a] and by_arm[a][cid].get("correct"))))

        # Separately present deterministically auto-scored paired stats excluding unresolved blind-audit prose samples
        auto_shared_ids = [
            cid for cid in shared_ids
            if not (cid in by_arm[a] and bool(by_arm[a][cid].get("needs_blind_audit")))
            and not (cid in base_map and bool(base_map[cid].get("needs_blind_audit")))
        ]
        auto_shared_n = len(auto_shared_ids)
        paired_auto_base_ok = sum(1 for cid in auto_shared_ids if cid in base_map and base_map[cid].get("correct"))
        paired_auto_arm_ok = sum(1 for cid in auto_shared_ids if cid in by_arm[a] and by_arm[a][cid].get("correct"))
        auto_fixed = sum(1 for cid in auto_shared_ids if (not (cid in base_map and base_map[cid].get("correct"))) and (cid in by_arm[a] and by_arm[a][cid].get("correct")))
        auto_broken = sum(1 for cid in auto_shared_ids if (cid in base_map and base_map[cid].get("correct")) and (not (cid in by_arm[a] and by_arm[a][cid].get("correct"))))

        by_bucket: dict[str, dict[str, int]] = defaultdict(lambda: {"n": 0, "correct": 0})
        for r in recs:
            bk = str(r.get("modality_bucket", "unknown"))
            by_bucket[bk]["n"] += 1
            if r.get("correct"):
                by_bucket[bk]["correct"] += 1

        arm_stats[a] = {
            "expected_n": expected_n,
            "n": n,
            "upstream_build_failed_n": upstream_fail_n,
            "infra_failed_n": infra_fail_n,
            "unrun_missing_n": missing_n,
            "triggered_n": triggered,
            "correct": correct,
            "acc": round(correct / n, 4) if n else 0.0,
            "end_to_end_acc": round(correct / expected_n, 4) if expected_n else 0.0,
            "strict_exact": strict,
            "blind_audit_n": blind_audit_n,
            "auto_scored_n": auto_scored_n,
            "auto_scored_correct": auto_scored_correct,
            "auto_scored_acc": round(auto_scored_correct / auto_scored_n, 4) if auto_scored_n else 0.0,
            "paired_shared_n": shared_n,
            "paired_base_correct": paired_base_ok,
            "paired_base_acc": round(paired_base_ok / shared_n, 4) if shared_n else 0.0,
            "paired_arm_correct": paired_arm_ok,
            "paired_arm_acc": round(paired_arm_ok / shared_n, 4) if shared_n else 0.0,
            "fixed_vs_base": fixed,
            "broken_vs_base": broken,
            "paired_blind_audit_excluded_n": shared_n - auto_shared_n,
            "paired_auto_shared_n": auto_shared_n,
            "paired_auto_base_correct": paired_auto_base_ok,
            "paired_auto_base_acc": round(paired_auto_base_ok / auto_shared_n, 4) if auto_shared_n else 0.0,
            "paired_auto_arm_correct": paired_auto_arm_ok,
            "paired_auto_arm_acc": round(paired_auto_arm_ok / auto_shared_n, 4) if auto_shared_n else 0.0,
            "paired_auto_fixed_vs_base": auto_fixed,
            "paired_auto_broken_vs_base": auto_broken,
            "net_delta_vs_base": fixed - broken,
            "avg_elapsed_s": round(statistics.mean(elapsed), 3) if elapsed else 0.0,
            "p50_elapsed_s": _percentile(elapsed, 50),
            "p90_elapsed_s": _percentile(elapsed, 90),
            "avg_dm_block_s": round(statistics.mean(dm_blocks), 3) if dm_blocks else 0.0,
            "avg_spec_discard_wait_s": round(statistics.mean(spec_waits), 3) if spec_waits else 0.0,
            "base_prompt_tokens": base_prompt_toks,
            "base_discarded_tokens": base_discarded_toks,
            "base_spec_discard_unknown_usage_count": base_spec_unknown_cnt,
            "late_spec_resolved_count": late_a["resolved_count"],
            "historical_discarded_tokens": late_a.get("historical_discarded_tokens", 0),
            "active_unit_execution_ids": active_qa_execs[a],
            "spec_discard_unknown_usage_count": spec_unknown_cnt,
            "avg_prompt_tokens": round(eff_prompt_toks / n, 1) if n else 0.0,
            "total_discarded_tokens": discarded_toks,
            "protocol_errors": proto_errs,
            "dm_calls_total": dm_calls_total,
            "dm_events_ok": dm_events_ok,
            "dm_failed_units_n": dm_failed_units_n,
            "dm_all_failed": dm_all_failed,
            "decision_events_total": len(events),
            "decision_applied": applied,
            "decision_stale_rejected": stale,
            "decision_timeouts": timeouts,
            "by_bucket": {k: {**v, "acc": round(v["correct"] / v["n"], 4) if v["n"] else 0.0} for k, v in sorted(by_bucket.items())},
        }

    # Pre-locked A / B / C failure taxonomy:
    # - Requires the canonical baseline arm AND ALL 3 comparison roles (trace_arm, det_arm, struct_dm_arm) to be present!
    # - Excludes cases where ANY participating arm had an infrastructure/upstream error (never miscredits R1 llm_error as B2!).
    trace_arm = next((a for a in arms if a in ("R1", "C2", "G1")), None)
    det_arm = next((a for a in arms if a in ("R2", "C3", "G2")), None)
    struct_dm_arm = next((a for a in arms if a in ("R4", "C5", "G4")), None)
    configured_comp_arms = [a for a in (trace_arm, det_arm, struct_dm_arm) if a is not None]
    missing_required_roles: list[str] = []
    if not baseline_present or baseline_arm not in ("R0", "C0", "G0"):
        missing_required_roles.append(f"baseline_arm({baseline_arm or 'missing'})")
    if trace_arm is None:
        missing_required_roles.append("trace_arm")
    if det_arm is None:
        missing_required_roles.append("det_arm")
    if struct_dm_arm is None:
        missing_required_roles.append("struct_dm_arm")
    attribution_complete = len(missing_required_roles) == 0

    if arm_expected_ids is not None and baseline_arm in arm_expected_ids:
        common_expected = set(arm_expected_ids[baseline_arm])
        for ca in configured_comp_arms:
            if ca in arm_expected_ids:
                common_expected &= set(arm_expected_ids[ca])
    else:
        common_expected = set(base_map.keys())

    # Require ALL configured comparison arms to have valid (non-infra-error, non-DM-all-failed, non-blind-audit) records!
    valid_common: list[str] = []
    missing_arm_coverage = 0
    excluded_infra_error_in_common = 0
    excluded_dm_failure_in_common = 0
    excluded_blind_audit_in_common = 0
    for cid in sorted(common_expected):
        has_base = cid in base_map
        has_all_comp = all(cid in by_arm.get(ca, {}) for ca in configured_comp_arms)
        if not (has_base and has_all_comp):
            missing_arm_coverage += 1
            continue
        all_valid_status = (
            str(base_map[cid].get("status", "ok")) not in _INFRA_FAIL_STATUSES
            and all(str(by_arm[ca][cid].get("status", "ok")) not in _INFRA_FAIL_STATUSES for ca in configured_comp_arms)
        )
        if not all_valid_status:
            excluded_infra_error_in_common += 1
            continue
        any_dm_failed = any(
            _record_dm_all_failed(by_arm[ca][cid], ca) or bool(by_arm[ca][cid].get("upstream_dm_all_failed", False))
            for ca in configured_comp_arms
        )
        if any_dm_failed:
            excluded_dm_failure_in_common += 1
            excluded_infra_error_in_common += 1
            continue
        any_blind_audit = bool(base_map[cid].get("needs_blind_audit")) or any(
            bool(by_arm[ca][cid].get("needs_blind_audit")) for ca in configured_comp_arms
        )
        if any_blind_audit:
            excluded_blind_audit_in_common += 1
            continue
        valid_common.append(cid)

    all_base_fail_ids = [cid for cid, r in base_map.items() if not r.get("correct")]
    covered_base_fail_ids = [cid for cid in valid_common if not base_map[cid].get("correct")]
    excluded_uncovered = len(all_base_fail_ids) - len(covered_base_fail_ids)

    n_a_trace = 0
    n_b_det = 0
    n_b_dm_extra = 0
    n_still_failed = 0
    if attribution_complete:
        for cid in covered_base_fail_ids:
            t_ok = bool(by_arm[trace_arm][cid].get("correct"))  # type: ignore[index]
            d_ok = bool(by_arm[det_arm][cid].get("correct"))  # type: ignore[index]
            s_ok = bool(by_arm[struct_dm_arm][cid].get("correct"))  # type: ignore[index]
            if t_ok:
                n_a_trace += 1
            elif d_ok:
                n_b_det += 1
            elif s_ok:
                n_b_dm_extra += 1
            else:
                n_still_failed += 1

    dm_all_failed_arms = [a for a in arms if arm_stats[a].get("dm_all_failed")]
    return {
        "phase_dir": str(phase_dir),
        "baseline_arm": baseline_arm,
        "arms": arm_stats,
        "dm_all_failed_arms": dm_all_failed_arms,
        "failure_solvability_breakdown": {
            "attribution_complete": attribution_complete,
            "missing_required_roles": missing_required_roles,
            "configured_compared_arms": configured_comp_arms,
            "expected_common_n": len(common_expected),
            "evaluated_common_n": len(valid_common),
            "missing_arm_coverage_in_common": missing_arm_coverage,
            "excluded_infra_error_in_common": excluded_infra_error_in_common,
            "excluded_dm_failure_in_common": excluded_dm_failure_in_common,
            "excluded_blind_audit_in_common": excluded_blind_audit_in_common,
            "baseline_failures_total": len(all_base_fail_ids),
            "baseline_failures_in_common": len(covered_base_fail_ids),
            "excluded_uncovered_baseline_failures": excluded_uncovered,
            "n_A_trace_dm_rescued": n_a_trace,
            "n_B_struct_det_rescued": n_b_det,
            "n_B_struct_gemini_extra_rescued": n_b_dm_extra,
            "n_C_or_unknown_still_failed": n_still_failed,
            "note": (
                "Computed strictly over valid (non-infra-error, deterministically auto-scored) cases observed across ALL 3 required comparison roles "
                "(trace_arm, det_arm, struct_dm_arm). Blind-audit cases are excluded from deterministic rescue attribution; infra/upstream failures remain in fixed-denominator end_to_end_acc."
            ),
        },
    }


def generate_capability_map_markdown(run_dir: Path) -> Path:
    """Recompute fresh persistent DM ledgers and render a plain-Chinese Advisor Capability Map."""
    lines = [
        "# Decision Model 三过程大样本能力地图（自动生成汇总）",
        "",
        f"> 运行目录：`{run_dir}`  ",
        f"> 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "## 一、各过程核心指标对比表（含固定分母端到端 & 自动判分同样本配对准确率）",
        "",
        "| 基准 × 过程 | 评测臂 | 完成/预期 N (触发/待盲审) | 端到端准确率 | 自动判分配对准确率 (臂 vs 基线, N) | 自动判分 vs 基线 (+救/-偏) | 均值 / P90 耗时 | DM 阻塞 / 抢跑弃等 | 均 Prompt Tok | 过期 / 协议错 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    solv_rows: list[str] = []
    usage_rows: list[str] = []

    for sub in sorted(p for p in run_dir.iterdir() if p.is_dir()):
        if not ((sub / "dm_usage_events.jsonl").is_file() or (sub / "summary.json").is_file() or (sub / "dm_usage.json").is_file()):
            continue
        # Acquire the EXACT same phase directory lock before reading/rewriting dm_usage.json or summary.json!
        with _acquire_dir_lock(sub):
            ev_log = sub / "dm_usage_events.jsonl"
            up = sub / "dm_usage.json"
            if ev_log.is_file():
                fresh_u = summarize_persistent_usage_log(ev_log, kind="control")
                _write_text_atomic(up, json.dumps(fresh_u, ensure_ascii=False, indent=2))

            sp = sub / "summary.json"
            if sp.is_file():
                data = json.loads(sp.read_text(encoding="utf-8"))
                # Idempotently merge late_speculative_usage.jsonl scoped strictly to active unit execution_ids!
                late_log = sub / "late_speculative_usage.jsonl"
                if late_log.is_file():
                    target_sections: list[dict[str, Any]] = []
                    if isinstance(data.get("build"), dict):
                        target_sections.append(data["build"])
                    if isinstance(data.get("arms"), dict):
                        target_sections.append(data["arms"])
                    changed_late = False
                    for sec in target_sections:
                        sec_execs: dict[str, dict[str, str]] = {}
                        has_any_execs = False
                        for arm_k, st in sec.items():
                            if isinstance(st, dict) and isinstance(st.get("active_unit_execution_ids"), dict):
                                sec_execs[arm_k] = {str(k): str(v) for k, v in st["active_unit_execution_ids"].items()}
                                has_any_execs = True
                        late_map = _summarize_late_speculative_log(
                            late_log,
                            active_unit_execs_by_arm=(sec_execs if has_any_execs else None),
                        )
                        for arm_k, st in sec.items():
                            if not isinstance(st, dict) or arm_k not in late_map:
                                continue
                            la = late_map[arm_k]
                            base_disc = int(st.get("base_discarded_tokens", st.get("total_discarded_tokens", 0)) or 0)
                            base_unk = int(st.get("base_spec_discard_unknown_usage_count", st.get("spec_discard_unknown_usage_count", 0)) or 0)
                            st["base_discarded_tokens"] = base_disc
                            st["base_spec_discard_unknown_usage_count"] = base_unk
                            st["late_spec_resolved_count"] = la["resolved_count"]
                            st["historical_discarded_tokens"] = la.get("historical_discarded_tokens", 0)
                            st["total_discarded_tokens"] = base_disc + la["resolved_prompt_tokens"] + la["resolved_completion_tokens"]
                            st["spec_discard_unknown_usage_count"] = max(0, base_unk - la["resolved_count"])
                            # Keep avg_prompt_tokens synchronized with settled late prompt tokens!
                            denom_n = int(st.get("n", st.get("docs_total", 0)) or 0)
                            if "base_prompt_tokens" in st and denom_n > 0:
                                base_pt = int(st.get("base_prompt_tokens", 0) or 0)
                                st["avg_prompt_tokens"] = round((base_pt + la["resolved_prompt_tokens"]) / denom_n, 1)
                            changed_late = True
                    if changed_late:
                        _write_text_atomic(sp, json.dumps(data, ensure_ascii=False, indent=2))
                qa_data = data.get("downstream_qa", data) if "downstream_qa" in data else data
                arms_dict = qa_data.get("arms") or {}
                for arm_name, st in arms_dict.items():
                    has_auto_paired = "paired_auto_shared_n" in st
                    p_n = st.get("paired_auto_shared_n", st.get("paired_shared_n", 0))
                    p_arm = st.get("paired_auto_arm_acc", st.get("paired_arm_acc", st["acc"])) * 100
                    p_base = st.get("paired_auto_base_acc", st.get("paired_base_acc", 0.0)) * 100
                    p_fixed = st.get("paired_auto_fixed_vs_base", st["fixed_vs_base"]) if has_auto_paired else st["fixed_vs_base"]
                    p_broken = st.get("paired_auto_broken_vs_base", st["broken_vs_base"]) if has_auto_paired else st["broken_vs_base"]
                    p_delta = int(p_fixed) - int(p_broken)
                    blind_n = int(st.get("blind_audit_n", 0))
                    exp_n = st.get("expected_n", st["n"])
                    e2e_acc = st.get("end_to_end_acc", st["acc"]) * 100
                    lines.append(
                        f"| `{sub.name}` | `{arm_name}` | {st['n']}/{exp_n} ({st['triggered_n']}/{blind_n}) | "
                        f"**{e2e_acc:.1f}%** ({st['correct']}/{exp_n}) | "
                        f"{p_arm:.1f}% vs {p_base:.1f}% (n={p_n}) | "
                        f"+{p_fixed} / -{p_broken} ({p_delta:+d}) | "
                        f"{st['avg_elapsed_s']:.1f}s / {st['p90_elapsed_s']:.1f}s | "
                        f"{st['avg_dm_block_s']:.2f}s / {st.get('avg_spec_discard_wait_s', 0.0):.2f}s | "
                        f"{st['avg_prompt_tokens']:.0f} | {st['decision_stale_rejected']} / {st['protocol_errors']} |"
                    )
                fb = qa_data.get("failure_solvability_breakdown") or {}
                if fb:
                    has_blind_excl = "excluded_blind_audit_in_common" in fb
                    tag_parts: list[str] = []
                    if not fb.get("attribution_complete", True):
                        tag_parts.append("缺必需对照臂")
                    if not has_blind_excl:
                        tag_parts.append("旧口径未剔除盲审")
                    tag = f" [{' / '.join(tag_parts)}]" if tag_parts else ""
                    blind_excl_txt = str(fb["excluded_blind_audit_in_common"]) if has_blind_excl else "N/A(旧口径)"
                    solv_rows.append(
                        f"| `{sub.name}`{tag} | {fb.get('evaluated_common_n', 0)}/{fb.get('expected_common_n', 0)} "
                        f"(缺臂 {fb.get('missing_arm_coverage_in_common', 0)}, 故障剔除 {fb.get('excluded_infra_error_in_common', 0)}, 盲审剔除 {blind_excl_txt}) | "
                        f"{fb.get('baseline_failures_in_common', 0)} | "
                        f"{fb.get('n_A_trace_dm_rescued', 0)} | {fb.get('n_B_struct_det_rescued', 0)} | "
                        f"{fb.get('n_B_struct_gemini_extra_rescued', 0)} | {fb.get('n_C_or_unknown_still_failed', 0)} |"
                    )
            if up.is_file():
                u = json.loads(up.read_text(encoding="utf-8"))
                if u.get("rate_known") and u.get("estimated_usd") is not None:
                    cost_str = f"\\${u['estimated_usd']:.4f} / ¥{u['estimated_rmb']:.2f}"
                else:
                    cost_str = "未知单价 (rate_known=false)"
                usage_rows.append(
                    f"| `{sub.name}` | `{u.get('model')}` | {u.get('calls')} (ok {u.get('ok_calls')}, to {u.get('timeouts')}, 未知账 {u.get('provider_usage_unknown_count', 0)}) | "
                    f"{u.get('prompt_tokens')} / {u.get('billed_output_tokens')} (think {u.get('thinking_tokens')}, cache {u.get('cached_tokens', 0)}) | "
                    f"{cost_str} | `{u.get('pricing_version', 'unknown')}` |"
                )

    lines.extend([
        "",
        "## 二、Decision Model 可解 vs 不可解能力地图（按预锁定全臂共同覆盖样本统计）",
        "",
        "| 基准 × 过程 | 共同覆盖样本 N | 共同基线失败数 | A: 纯日志 DM 救活 | B1: 结构状态+规则救活 | B2: 结构状态+Gemini 额外救活 | C / unknown 仍未解 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
        *solv_rows,
        "",
        "## 三、Gemini API 估算费用与持久调用账单（实时从 `dm_usage_events.jsonl` 重算）",
        "",
        "| 运行项 | Gemini 模型 | 发送次数 | 输入 / 计费输出 Token | 估算费用 (USD / RMB) | 费率版本 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
        *usage_rows,
    ])
    out_md = run_dir / "capability_map.md"
    _write_text_atomic(out_md, "\n".join(lines) + "\n")
    return out_md


def _has_catastrophic_arm_failure(summary: dict[str, Any]) -> bool:
    if summary.get("dm_all_failed_arms"):
        return True
    for bst in (summary.get("build") or {}).values():
        if int(bst.get("docs_expected", 0) or 0) > 0 and int(bst.get("docs_ok", 0) or 0) == 0:
            return True
        if bst.get("dm_all_failed"):
            return True
    qa = summary.get("downstream_qa", summary) if "downstream_qa" in summary else summary
    if qa.get("dm_all_failed_arms"):
        return True
    for st in (qa.get("arms") or {}).values():
        if st.get("dm_all_failed"):
            return True
        exp_n = int(st.get("expected_n", 0) or 0)
        if exp_n == 0:
            continue
        failed_total = int(st.get("infra_failed_n", 0) or 0) + int(st.get("upstream_build_failed_n", 0) or 0) + int(st.get("unrun_missing_n", 0) or 0)
        if failed_total >= exp_n:
            return True
    return False


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 3-process Decision Model evaluation suite")
    parser.add_argument("--check", action="store_true", help="Run fast connectivity smoke check for 27B + Gemini API")
    parser.add_argument("--check-gemini-only", action="store_true")
    parser.add_argument("--summarize-only", default=None, help="Regenerate capability_map.md & dm_usage.json for an existing run dir")
    parser.add_argument("--bench-dir", default=None, help="Prepared benchmark dir containing cases.jsonl/golds.jsonl/doc_jobs.jsonl")
    parser.add_argument("--phase", choices=["search", "prune", "construct"], default="search")
    parser.add_argument("--arms", default=None, help="Comma-separated arms, e.g. R0,R1,R2,R3,R4")
    parser.add_argument("--tier2-subset-mode", action="store_true", help="Run core 3 arms on full set, extra arms on stratified subset")
    parser.add_argument("--extra-arm-limit", type=int, default=120, help="Case/doc cap for extra arms when --tier2-subset-mode is enabled")
    parser.add_argument("--run-dir", default=str(ROOT / "runs" / SUITE_VERSION))
    parser.add_argument("--concurrency", type=int, default=6)
    parser.add_argument("--max-turns", type=int, default=10)
    parser.add_argument("--max-dm-calls", type=int, default=None, help="DM call cap (default: 2 for search/prune, 3 for construct)")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--controlled-prefix-file", default=None, help="Optional JSON file mapping case_id -> pre-filled context blocks")
    parser.add_argument("--ssh-host", default="aizoo@10.102.37.115")
    parser.add_argument("--local-port", type=int, default=18180)
    parser.add_argument("--remote-port", type=int, default=18080)
    parser.add_argument("--endpoint-url", default=os.environ.get("MAIN_LLM_ENDPOINT_URL") or None)
    parser.add_argument("--main-model", default=os.environ.get("MAIN_LLM_MODEL") or "qwen3.8-27b-fp8")
    parser.add_argument("--prune-token-threshold", type=int, default=12000)
    parser.add_argument("--prune-block-threshold", type=int, default=4)
    parser.add_argument("--prune-target-tokens", type=int, default=8000)

    args = parser.parse_args()

    if args.summarize_only:
        out_md = generate_capability_map_markdown(Path(args.summarize_only))
        print(f"CAPABILITY_MAP_WRITTEN: {out_md}")
        return 0

    if args.check or args.check_gemini_only:
        return _run_connectivity_check(
            ssh_host=args.ssh_host,
            local_port=args.local_port,
            remote_port=args.remote_port,
            endpoint_url=args.endpoint_url,
            main_model=args.main_model,
            check_27b=not args.check_gemini_only,
            check_gemini=True,
        )

    if not args.bench_dir:
        parser.error("--bench-dir is required unless --check or --summarize-only is specified")

    bench_dir = assert_not_frozen_heldout(Path(args.bench_dir))
    run_dir = Path(args.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    arms = [a.strip() for a in args.arms.split(",") if a.strip()] if args.arms else PHASE_DEFAULT_ARMS[args.phase]
    eff_max_dm_calls = int(args.max_dm_calls) if args.max_dm_calls is not None else (3 if args.phase == "construct" else 2)

    controlled_prefix_map: dict[str, list[dict[str, Any]]] | None = None
    controlled_prefix_sha = ""
    if args.controlled_prefix_file:
        cp_path = assert_not_frozen_heldout(Path(args.controlled_prefix_file))
        cp_bytes = cp_path.read_bytes()
        controlled_prefix_sha = hashlib.sha256(cp_bytes).hexdigest()
        controlled_prefix_map = json.loads(cp_bytes.decode("utf-8"))

    arm_limits: dict[str, int] = {}
    if args.tier2_subset_mode:
        core = set(PHASE_CORE_3_ARMS[args.phase])
        for a in arms:
            if a not in core:
                arm_limits[a] = int(args.extra_arm_limit)

    needs_dm = any(a not in ("R0", "R2", "C0", "C1", "C3", "G0", "G2") for a in arms)
    dm_client = GeminiDecisionClient.from_env() if needs_dm else None
    if needs_dm and (dm_client is None or not dm_client.api_key):
        print(f"ERROR: {dm_client._key_error if dm_client else 'missing_api_key'} — set GEMINI_API_KEY (or OPENAI_RELAY_API_KEY for relays)!", file=sys.stderr)
        return 2

    exit_code = 0

    def _run_with_client(main_client: ChatClient, route_fp: dict[str, Any]) -> None:
        nonlocal exit_code
        if args.phase in ("search", "prune"):
            summary = run_qa_matrix(
                bench_dir=bench_dir,
                phase=args.phase,
                arms=arms,
                run_dir=run_dir,
                main_client=main_client,
                dm_client=dm_client,
                concurrency=args.concurrency,
                max_turns=args.max_turns,
                max_dm_calls=eff_max_dm_calls,
                limit=args.limit,
                arm_limits=arm_limits,
                prune_token_threshold=args.prune_token_threshold,
                prune_block_threshold=args.prune_block_threshold,
                prune_target_tokens=args.prune_target_tokens,
                controlled_prefix_map=controlled_prefix_map,
                controlled_prefix_sha256=controlled_prefix_sha,
                main_route_fingerprint=route_fp,
                require_bench_manifest=True,
                allow_synthetic_dabstep=False,
            )
        else:
            summary = run_construct_and_downstream(
                bench_dir=bench_dir,
                arms=arms,
                run_dir=run_dir,
                main_client=main_client,
                dm_client=dm_client,
                concurrency=args.concurrency,
                max_dm_calls=eff_max_dm_calls,
                max_qa_turns=args.max_turns,
                doc_limit=args.limit,
                arm_doc_limits=arm_limits,
                main_route_fingerprint=route_fp,
                require_bench_manifest=True,
                allow_synthetic_dabstep=False,
            )
        out_md = generate_capability_map_markdown(run_dir)
        print(f"UPDATED CAPABILITY MAP: {out_md}")
        if _has_catastrophic_arm_failure(summary):
            print("ERROR: One or more arms suffered 100% infrastructure/upstream or DM failures.", file=sys.stderr)
            exit_code = 2

    try:
        if args.endpoint_url:
            route_fp = {
                "mode": "direct",
                "endpoint_redacted": redact_url(args.endpoint_url),
                "endpoint_sha256": sha256_text(args.endpoint_url),
            }
            client = ChatClient(endpoint_url=args.endpoint_url, model=args.main_model, enable_thinking=False)
            _run_with_client(client, route_fp)
        else:
            route_fp = {
                "mode": "ssh_tunnel",
                "ssh_host": args.ssh_host,
                "remote_port": int(args.remote_port),
                "local_port": int(args.local_port),
            }
            with SSHTunnel(ssh_host=args.ssh_host, local_port=args.local_port, remote_port=args.remote_port) as ep:
                client = ChatClient(endpoint_url=ep, model=args.main_model, enable_thinking=False)
                _run_with_client(client, route_fp)
    finally:
        if dm_client is not None:
            dm_client.close()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
