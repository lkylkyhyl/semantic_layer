"""CLI runner for DABstep multi-arm evaluation with full content-addressed resume guards and 3-tier audit summaries."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dabstep_eval.agents import (
    HARNESS_VERSION,
    build_ds_star_analytics,
    ds_star_analytics_cache_ready,
    run_ds_star_task,
    run_react_task,
)
from dabstep_eval.llm import ChatClient, SSHTunnel
from dabstep_eval.sandbox import CONTEXT_DIR, DUCKDB_PATH, DABstepWorkspace
from dabstep_eval.scorer import SCORER_VERSION, grade_prediction


def _sha256_file_stream(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _canonical_manifest(paths: list[tuple[str, Path]]) -> tuple[list[dict[str, Any]], str]:
    """Build deterministic content manifest `(entries, manifest_sha256)` over files/directories."""
    entries: list[dict[str, Any]] = []
    for label, p in sorted(paths, key=lambda x: x[0]):
        if p.is_file():
            entries.append({"path": label, "size": p.stat().st_size, "sha256": _sha256_file_stream(p)})
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and "__pycache__" not in child.parts:
                    rel = f"{label}/{child.relative_to(p).as_posix()}"
                    entries.append({"path": rel, "size": child.stat().st_size, "sha256": _sha256_file_stream(child)})
        else:
            entries.append({"path": label, "size": -1, "sha256": "MISSING"})
    digest = hashlib.sha256(json.dumps(entries, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return entries, digest


def _upstream_git_status() -> dict[str, dict[str, Any]]:
    """Record HEAD commit AND exact content hash of any tracked diffs or non-pycache untracked files.

    Uses NUL-delimited `git -c core.quotepath=false ls-files -z` so Unicode/quoted/special
    filenames are never mangled, and raises RuntimeError on any non-zero git exit code.
    """
    out: dict[str, dict[str, Any]] = {}
    ext_root = ROOT / "external"
    if not ext_root.is_dir():
        return out
    for repo in sorted(p for p in ext_root.iterdir() if p.is_dir()):
        if not (repo / ".git").exists():
            _, dir_sha = _canonical_manifest([(repo.name, repo)])
            out[repo.name] = {"git": False, "content_sha256": dir_sha}
            continue
        head_proc = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(repo), capture_output=True, text=True, timeout=10, check=False
        )
        if head_proc.returncode != 0:
            raise RuntimeError(f"git rev-parse HEAD failed in {repo}: {head_proc.stderr.strip()}")
        diff_proc = subprocess.run(
            ["git", "diff", "HEAD"], cwd=str(repo), capture_output=True, timeout=15, check=False
        )
        if diff_proc.returncode != 0:
            raise RuntimeError(f"git diff HEAD failed in {repo}: {diff_proc.stderr.decode('utf-8', 'replace').strip()}")
        ls_proc = subprocess.run(
            ["git", "-c", "core.quotepath=false", "ls-files", "-z", "--others", "--exclude-standard"],
            cwd=str(repo),
            capture_output=True,
            timeout=10,
            check=False,
        )
        if ls_proc.returncode != 0:
            raise RuntimeError(f"git ls-files failed in {repo}: {ls_proc.stderr.decode('utf-8', 'replace').strip()}")

        untracked_raw = [b.decode("utf-8", errors="surrogateescape") for b in ls_proc.stdout.split(b"\x00") if b]
        untracked = sorted(u for u in untracked_raw if "__pycache__" not in Path(u).parts)
        h = hashlib.sha256()
        h.update(diff_proc.stdout)
        for rel in untracked:
            fp = repo / rel
            if not fp.is_file():
                raise RuntimeError(f"Untracked path reported by git not readable as file: {fp}")
            h.update(rel.encode("utf-8", errors="surrogateescape"))
            h.update(b"\x00")
            h.update(_sha256_file_stream(fp).encode("utf-8"))
        dirty = bool(diff_proc.stdout) or bool(untracked)
        out[repo.name] = {
            "head": head_proc.stdout.strip(),
            "dirty": dirty,
            "dirty_content_sha256": h.hexdigest() if dirty else None,
        }
    return out


def _compute_config_meta(
    args: argparse.Namespace,
    tasks_path: Path,
    layer_artifact_path: Path | None,
    *,
    context_dir: Path = CONTEXT_DIR,
    duckdb_path: Path = DUCKDB_PATH,
    code_dir: Path | None = None,
    ds_analytics_dir: Path | None = None,
) -> tuple[dict[str, Any], str]:
    """Compute a complete content-addressed run fingerprint covering data, code, artifacts, and caches."""
    eval_code_dir = code_dir or (ROOT / "dabstep_eval")
    code_files = [(f"code/{p.name}", p) for p in sorted(eval_code_dir.glob("*.py"))]
    _, code_sha = _canonical_manifest(code_files)

    data_inputs: list[tuple[str, Path]] = [("context", context_dir), ("dabstep.duckdb", duckdb_path)]
    data_entries, data_sha = _canonical_manifest(data_inputs)

    layer_sha = None
    if layer_artifact_path is not None:
        _, layer_sha = _canonical_manifest([("layer", layer_artifact_path)])

    ds_cache_sha = None
    if ds_analytics_dir is not None and ds_analytics_dir.exists():
        _, ds_cache_sha = _canonical_manifest([("ds_star_analytics", ds_analytics_dir)])

    _, tasks_sha = _canonical_manifest([("tasks", tasks_path)])
    upstream_git = _upstream_git_status()
    model_rev = getattr(args, "model_revision", None) or "unverified_remote_endpoint"

    meta: dict[str, Any] = {
        "arm": args.arm,
        "model": args.model,
        "model_revision": model_rev,
        "enable_thinking": False,
        "max_turns": int(args.max_turns),
        "harness_version": HARNESS_VERSION,
        "scorer_version": SCORER_VERSION,
        "adapter_mode": getattr(args, "adapter_mode", "catalog_only"),
        "tasks_file": str(tasks_path.resolve()),
        "tasks_sha256": tasks_sha,
        "data_manifest_sha256": data_sha,
        "data_manifest_files": len(data_entries),
        "local_code_sha256": code_sha,
        "upstream_git": upstream_git,
        "layer_artifact": str(layer_artifact_path.resolve()) if layer_artifact_path else None,
        "layer_artifact_sha256": layer_sha,
        "ds_analytics_sha256": ds_cache_sha,
    }
    fp = hashlib.sha256(json.dumps(meta, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    meta["config_fingerprint"] = fp
    return meta, fp


def _load_tasks(path: Path, limit: int | None) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh if line.strip()]
    for r in rows:
        if "gold" not in r and "answer" in r:
            r["gold"] = r["answer"]
        if "family" not in r:
            r["family"] = f"{r.get('level', 'unk')}::unknown"
    return rows[:limit] if limit else rows


def _summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    by_level: dict[str, Counter] = defaultdict(Counter)
    by_family: dict[str, Counter] = defaultdict(Counter)
    for r in records:
        lvl = str(r.get("level", "unknown"))
        fam = str(r.get("family", "unknown"))
        for bucket in (by_level["all"], by_level[lvl], by_family[fam]):
            bucket["total"] += 1
            if r.get("official_correct"):
                bucket["official_correct"] += 1
            if r.get("extracted_vendored_correct"):
                bucket["extracted_vendored_correct"] += 1
            if r.get("legacy_union_v1_correct", r.get("extracted_correct")):
                bucket["legacy_union_v1_correct"] += 1
            if r.get("audited_raw_correct"):
                bucket["audited_raw_correct"] += 1
            if r.get("audited_extracted_correct"):
                bucket["audited_extracted_correct"] += 1
            if r.get("status") != "ok":
                bucket["non_ok"] += 1
            if r.get("status") == "worker_error":
                bucket["worker_errors"] += 1
            if r.get("final_truncation_detected", r.get("truncation_detected")):
                bucket["final_truncated"] += 1
            if r.get("any_call_truncated"):
                bucket["any_call_truncated"] += 1

    def _fmt(c: Counter) -> dict[str, Any]:
        n = c["total"]
        return {
            "n": n,
            "official": c["official_correct"],
            "official_acc": round(c["official_correct"] / n, 4) if n else 0.0,
            "extracted_vendored": c["extracted_vendored_correct"],
            "extracted_vendored_acc": round(c["extracted_vendored_correct"] / n, 4) if n else 0.0,
            "audited_raw": c["audited_raw_correct"],
            "audited_raw_acc": round(c["audited_raw_correct"] / n, 4) if n else 0.0,
            "audited_extracted": c["audited_extracted_correct"],
            "audited_extracted_acc": round(c["audited_extracted_correct"] / n, 4) if n else 0.0,
            "legacy_union_v1": c["legacy_union_v1_correct"],
            "legacy_union_v1_acc": round(c["legacy_union_v1_correct"] / n, 4) if n else 0.0,
            "non_ok": c["non_ok"],
            "worker_errors": c["worker_errors"],
            "final_truncated": c["final_truncated"],
            "any_call_truncated": c["any_call_truncated"],
        }

    return {
        "by_level": {k: _fmt(v) for k, v in sorted(by_level.items())},
        "by_family": {k: _fmt(v) for k, v in sorted(by_family.items())},
        "total_prompt_tokens": sum(int(r.get("prompt_tokens", 0)) for r in records),
        "total_completion_tokens": sum(int(r.get("completion_tokens", 0)) for r in records),
        "avg_turns": round(sum(float(r.get("turns", 0)) for r in records) / max(1, len(records)), 2),
        "avg_elapsed_s": round(sum(float(r.get("elapsed_s", 0.0)) for r in records) / max(1, len(records)), 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run DABstep evaluation arm")
    parser.add_argument(
        "--arm",
        required=True,
        choices=["direct_py", "ds_star", "evo_sql", "evo_py", "rigor_py", "autoschemakg_py"],
    )
    parser.add_argument("--tasks", default=str(ROOT / "data" / "dabstep" / "tasks" / "stratified_100.jsonl"))
    parser.add_argument("--context-dir", default=str(CONTEXT_DIR))
    parser.add_argument("--duckdb-path", default=str(DUCKDB_PATH))
    parser.add_argument("--out", default=None)
    parser.add_argument("--run-dir", default=str(ROOT / "runs" / HARNESS_VERSION))
    parser.add_argument("--evo-root", default=str(ROOT / "runs" / "dabstep_evo_store"))
    parser.add_argument("--rigor-owl", default=str(ROOT / "runs" / "dabstep_rigor_store" / "dabstep_rigor.owl"))
    parser.add_argument(
        "--autoschemakg-graphml",
        default=str(ROOT / "runs" / "dabstep_autoschemakg_store" / "kg_graphml" / "dabstep_docs_graph.graphml"),
    )
    parser.add_argument("--ds-analytics-dir", default=str(ROOT / "runs" / "ds_star_analytics"))
    parser.add_argument(
        "--adapter-mode",
        default="catalog_only",
        choices=["catalog_only", "inline_detail"],
        help="Browse response mode for RIGOR/AutoSchemaKG adapters (catalog_only matches EvoOntology 2-step flow).",
    )
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--max-turns", type=int, default=10)
    parser.add_argument("--model", default="qwen3.8-27b-fp8")
    parser.add_argument("--model-revision", default=None, help="Optional pinned model weights revision/digest.")
    parser.add_argument("--local-port", type=int, default=18180)
    parser.add_argument(
        "--allow-legacy-resume",
        action="store_true",
        help="Explicitly allow resuming an existing file whose config_fingerprint differs or is missing (marks run as mixed).",
    )
    args = parser.parse_args()

    tasks_path = Path(args.tasks)
    context_dir = Path(args.context_dir)
    duckdb_path = Path(args.duckdb_path)
    tasks = _load_tasks(tasks_path, args.limit)
    ws = DABstepWorkspace(context_dir=context_dir, duckdb_path=duckdb_path)

    layer_artifact_path: Path | None = None
    if args.arm in ("evo_sql", "evo_py"):
        layer_artifact_path = Path(args.evo_root)
    elif args.arm == "rigor_py":
        layer_artifact_path = Path(args.rigor_owl)
    elif args.arm == "autoschemakg_py":
        layer_artifact_path = Path(args.autoschemakg_graphml)

    # CRITICAL P0 ORDERING: for `ds_star`, finalize provenance-bound analytics cache BEFORE
    # computing final `cfg_fp`, choosing `out_path`, or validating existing resume records!
    ds_dir: Path | None = Path(args.ds_analytics_dir) if args.arm == "ds_star" else None
    analytics: dict[str, str] | None = None
    if args.arm == "ds_star":
        assert ds_dir is not None
        analytics = ds_star_analytics_cache_ready(ds_dir, ws, args.model)
        if analytics is None:
            print("[ds_star] Analytics cache missing or stale; building provenance-bound profiles BEFORE fingerprint...")
            with SSHTunnel(local_port=args.local_port) as endpoint_url:
                pre_client = ChatClient(endpoint_url, model=args.model, enable_thinking=False, timeout=240.0, max_retries=2)
                analytics = build_ds_star_analytics(pre_client, ws, ds_dir, strict=True)
            print(f"[ds_star] Analytics finalized for {len(analytics)} files.")
        else:
            print(f"[ds_star] Verified complete provenance-bound analytics cache ({len(analytics)} files).")

    # Compute FINAL immutable config_fingerprint AFTER all pre-run caches are frozen
    config_meta, cfg_fp = _compute_config_meta(
        args,
        tasks_path,
        layer_artifact_path,
        context_dir=context_dir,
        duckdb_path=duckdb_path,
        ds_analytics_dir=ds_dir,
    )

    out_path = (
        Path(args.out)
        if args.out
        else Path(args.run_dir) / f"dabstep_{args.arm}_{tasks_path.stem}_{cfg_fp}.jsonl"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path = out_path.with_suffix(".meta.json")

    existing: dict[str, dict[str, Any]] = {}
    mixed_legacy_resume = False
    if out_path.is_file() and out_path.stat().st_size > 0:
        prev_fp = None
        if meta_path.is_file():
            try:
                prev_fp = json.loads(meta_path.read_text(encoding="utf-8")).get("config_fingerprint")
            except Exception:
                prev_fp = None
        if prev_fp != cfg_fp:
            if not args.allow_legacy_resume:
                raise SystemExit(
                    f"REFUSING TO RESUME {out_path}: config_fingerprint mismatch "
                    f"(existing={prev_fp!r}, current={cfg_fp!r}). "
                    "Specify a new --out path (or pass --allow-legacy-resume explicitly)."
                )
            mixed_legacy_resume = True
        with open(out_path, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    rec = json.loads(line)
                    tid = str(rec["task_id"])
                    if tid in existing:
                        raise SystemExit(f"REFUSING TO RESUME {out_path}: duplicate task_id={tid} detected.")
                    rec_fp = rec.get("config_fingerprint")
                    if rec_fp != cfg_fp:
                        if not args.allow_legacy_resume:
                            raise SystemExit(
                                f"REFUSING TO RESUME {out_path}: record task_id={tid} has "
                                f"config_fingerprint={rec_fp!r} != current {cfg_fp!r}."
                            )
                        mixed_legacy_resume = True
                    existing[tid] = rec

    config_meta["mixed_legacy_resume"] = mixed_legacy_resume
    meta_path.write_text(json.dumps(config_meta, ensure_ascii=False, indent=2), encoding="utf-8")

    pending = [t for t in tasks if str(t["task_id"]) not in existing]
    print(
        f"[{args.arm}] fp={cfg_fp} tasks={len(tasks)}, already_done={len(existing)}, "
        f"pending={len(pending)}, workers={args.workers}",
        flush=True,
    )

    layer = None
    catalog_only = args.adapter_mode == "catalog_only"
    if args.arm in ("evo_sql", "evo_py"):
        sys.path.insert(0, str(ROOT / "external" / "EvoOntology"))
        from evoontology.runtime.runtime import SemanticLayer

        layer = SemanticLayer.load(args.evo_root)
        print(f"[{args.arm}] Loaded EvoOntology version={layer.version}, counts={layer.store.counts()}")
    elif args.arm == "rigor_py":
        from dabstep_eval.baseline_layers import RIGOROntologyLayer

        layer = RIGOROntologyLayer.load(args.rigor_owl, catalog_only=catalog_only)
        print(f"[{args.arm}] Loaded RIGOR OWL (mode={args.adapter_mode}) counts={layer.counts()}")
    elif args.arm == "autoschemakg_py":
        from dabstep_eval.baseline_layers import AutoSchemaKGLayer

        layer = AutoSchemaKGLayer.load(args.autoschemakg_graphml, catalog_only=catalog_only)
        print(f"[{args.arm}] Loaded AutoSchemaKG GraphML (mode={args.adapter_mode}) counts={layer.counts()}")

    write_lock = threading.Lock()
    t0 = time.time()

    if pending:
        with SSHTunnel(local_port=args.local_port) as endpoint_url:
            client = ChatClient(endpoint_url, model=args.model, enable_thinking=False, timeout=240.0, max_retries=2)

            def _worker(task: dict[str, Any]) -> dict[str, Any]:
                if args.arm == "ds_star":
                    assert analytics is not None
                    res = run_ds_star_task(task, client, ws, analytics)
                else:
                    res = run_react_task(task, args.arm, client, ws, layer=layer, max_turns=args.max_turns)
                gold = str(task["gold"])
                graded = grade_prediction(res["raw_answer"], gold, guidelines=str(task.get("guidelines", "")))
                res.update(graded)
                res["gold"] = gold
                res["question"] = task["question"]
                res["config_fingerprint"] = cfg_fp
                return res

            done_cnt = 0
            with open(out_path, "a", encoding="utf-8") as out_fh:
                with ThreadPoolExecutor(max_workers=args.workers) as pool:
                    futs = {pool.submit(_worker, t): t for t in pending}
                    for fut in as_completed(futs):
                        t_meta = futs[fut]
                        try:
                            rec = fut.result()
                        except Exception as exc:
                            gold = str(t_meta["gold"])
                            rec = {
                                "task_id": str(t_meta["task_id"]),
                                "level": t_meta.get("level"),
                                "family": t_meta.get("family"),
                                "arm": args.arm,
                                "harness_version": HARNESS_VERSION,
                                "scorer_version": SCORER_VERSION,
                                "status": "worker_error",
                                "final_error": f"{type(exc).__name__}: {exc}",
                                "raw_answer": "",
                                "extracted_answer": "",
                                "official_correct": False,
                                "extracted_vendored_correct": False,
                                "legacy_union_v1_correct": False,
                                "audited_raw_correct": False,
                                "audited_extracted_correct": False,
                                "audit_flags": ["worker_exception"],
                                "turns": 0,
                                "prompt_tokens": 0,
                                "completion_tokens": 0,
                                "elapsed_s": 0.0,
                                "gold": gold,
                                "question": t_meta.get("question", ""),
                                "config_fingerprint": cfg_fp,
                            }
                        existing[str(rec["task_id"])] = rec
                        done_cnt += 1
                        with write_lock:
                            out_fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                            out_fh.flush()
                        if done_cnt % 10 == 0 or done_cnt == len(pending):
                            cur_records = [existing[str(t["task_id"])] for t in tasks if str(t["task_id"]) in existing]
                            off = sum(1 for r in cur_records if r.get("official_correct"))
                            aud = sum(1 for r in cur_records if r.get("audited_extracted_correct"))
                            print(
                                f"[{args.arm}] {done_cnt}/{len(pending)} done ({time.time()-t0:.1f}s) | "
                                f"official={off}/{len(cur_records)} ({off/len(cur_records):.1%}) | "
                                f"audited_ext={aud}/{len(cur_records)} ({aud/len(cur_records):.1%})",
                                flush=True,
                            )

    final_records = [existing[str(t["task_id"])] for t in tasks if str(t["task_id"]) in existing]
    summary = _summarize(final_records)
    summary["arm"] = args.arm
    summary["config_fingerprint"] = cfg_fp
    summary["mixed_legacy_resume"] = mixed_legacy_resume
    summary["config_meta"] = config_meta
    summary["tasks_file"] = str(tasks_path)
    summary_path = out_path.with_suffix(".summary.json")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n=== SUMMARY ({args.arm}) -> {summary_path} ===")
    print(json.dumps(summary["by_level"], indent=2))
    print("By family:")
    for fam, vals in summary["by_family"].items():
        print(
            f"  {fam:28s}: official={vals['official']:2d}/{vals['n']:2d} ({vals['official_acc']:.1%}) | "
            f"audited_ext={vals['audited_extracted']:2d}/{vals['n']:2d} ({vals['audited_extracted_acc']:.1%})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
