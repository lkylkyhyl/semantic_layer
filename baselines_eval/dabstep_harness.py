"""Full Open DABstep (200 dev tasks) offline 3-baseline builder + lock-free r4 evaluator.

Strict Red-Line & Fairness Guarantees:
1. NEVER reads or mounts `heldout_195_frozen.jsonl` (enforced via `assert_not_frozen_task_path`).
2. All 3 baselines build completely task-blind (ZERO DABstep questions, ZERO `dev_noans.jsonl`!)
   over the exact same 7 DABstep context files.
3. Downstream evaluation runs all 3 built artifacts (plus `direct_py` reference) across ALL 200
   open DABstep tasks (`stratified_100.jsonl` + `stratified_100_batch2_diverse.jsonl`) under the
   exact same `Qwen3.8-27B` solver (`dabstep_eval.agents.run_react_task`, `max_turns=10`,
   `enable_thinking=False`, symmetric `catalog_only` 2-step `browse_semantics`/`resolve_semantics`,
   and per-worker read-only DuckDB copies -> 0 lock conflicts).
4. Zero modifications to legacy `dabstep_eval/` or `external/` files.
"""

from __future__ import annotations

import argparse
import urllib.request
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from .common import (
    DEFAULT_LB_BASE_URL,
    DEFAULT_MODEL,
    assert_clean_builder_workspace,
    assert_not_frozen_task_path,
    sha256_tree, sha256_file, require_lb, local_tmp, project_output, atomic_json,
    read_records, NoRedirect, OPEN_NAMES, reject_links,
)
from .evo_coldstart_builder import build_evo_coldstart
from .nothink_proxy import NoThinkProxy
from .ob_harness import AGENT_PY, _validate_eob_bundle, _run_eob_t1_official, write_isolated_models_yaml
from .ossie_layer import OssieSemanticLayer

_WRITE_LOCK = threading.Lock()


DATA_DIR = Path("/data/workspace/yanmy/decision_eval_20261208/data/dabstep")
CONTEXT_NAMES = {"acquirer_countries.csv", "fees.json", "manual.md", "merchant_category_codes.csv",
                 "merchant_data.json", "payments-readme.md", "payments.csv"}
ERROR_STATES = {"worker_error", "llm_error", "hit_turn_limit_llm_error"}
ARMS = {"coding_agent_27b", "ogda_27b", "evo_coldstart_27b", "direct_py"}


def _check_context(path: Path) -> None:
    if path.absolute() != DATA_DIR/"context":
        raise PermissionError("Only the seven public DABstep context files may be used")
    assert_clean_builder_workspace(path)
    if {p.name for p in path.iterdir()} != CONTEXT_NAMES or not all((path/n).is_file() for n in CONTEXT_NAMES):
        raise PermissionError("Unexpected DABstep context inventory")


def _check_tasks(paths: list[Path], full: bool) -> None:
    for p in paths:
        assert_not_frozen_task_path(p)
        if p.absolute().parent != DATA_DIR/"tasks" or p.stat().st_nlink != 1:
            raise PermissionError("Only original Open-200 task files may be read")
    if full and sorted(p.name for p in paths) != sorted(OPEN_NAMES):
        raise ValueError("Full evaluation requires exactly the two Open-200 inputs")


def _load_open_dabstep_tasks(task_files: list[Path], limit: int | None = None) -> list[dict[str, Any]]:
    _check_tasks(task_files, full=limit is None)
    tasks = []
    seen = set()
    for tf in task_files:
        batch = [json.loads(ln) for ln in tf.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if len(batch) != 100:
            raise ValueError("Expected exactly 100 tasks per open split")
        for obj in batch:
            tid = str(obj["task_id"])
            if tid in seen:
                raise ValueError(f"Duplicate open task id {tid}")
            seen.add(tid)
            tasks.append(obj)
    return tasks[:limit]


def _artifact_digest(info: dict[str, Any]) -> str | None:
    if info["artifact_type"] == "none":
        return None
    path = Path(info["artifact_dir"])
    if info["artifact_type"] == "evo_store":
        path = path / "versions" / "ontology_v0"
    return sha256_tree(path)


def _cached_build(bl: str, root: Path, signature: dict, evo_repo: Path) -> dict | None:
    marker = root/"verified_build.json"
    if not marker.is_file():
        return None
    try:
        rec = json.loads(marker.read_text())
        if rec["signature"] != signature or rec["status"] != "ok":
            return None
        if bl == "evo_coldstart_27b":
            from .evo_coldstart_builder import PARTS, _import_evo_validate
            meta = json.loads((root/"build_meta.json").read_text())
            qs = json.loads((root/"synthetic_workload.json").read_text())
            if not (meta["validated_final"] and set(meta["saved_kinds"]) == set(PARTS)
                    and 1 <= len(qs) == meta["synthetic_questions"] <= 12
                    and _import_evo_validate(evo_repo)(root, version="ontology_v0")["passed"]):
                return None
            rec["artifact_dir"] = str(root)
        else:
            if not _validate_eob_bundle(root/"eob", "payments_lake")[2]:
                return None
            rec["artifact_dir"] = str(root/"eob")
        if rec["digest"] != _artifact_digest(rec):
            return None
        return dict(rec, reused=True)
    except (OSError, ValueError, TypeError, KeyError):
        return None


class CatalogLayer:
    """Common instructions, item caps and response limit over the two native runtimes."""
    def __init__(self, layer):
        self.layer = layer

    def manifest(self):
        return ("Use browse_semantics(query, kind, limit) with a specific query to find up to six catalog IDs. "
                "Use kind=all to include terms, mappings, relations and constraints. "
                "Use resolve_semantics(mentions, context) for the grounded details of up to five items.")

    def _parent_term(self, mention):
        store = getattr(self.layer, "store", None)
        if not store:
            return mention
        obj = store.get(str(mention))
        parent = getattr(obj, "term_id", None) or getattr(obj, "source", None) or getattr(obj, "target", None)
        if parent in store.mappings:
            parent = store.mappings[parent].term_id
        return parent if parent in store.terms else mention

    def execute(self, name, args):
        if name == "browse_semantics":
            clean = {"query": str(args.get("query") or ""), "kind": str(args.get("kind") or "term"),
                     "limit": max(1, min(int(args.get("limit") or 6), 6))}
            result = self.layer.execute(name, clean)
            items = [{"id": r["id"], "name": r.get("name"), "kind": r.get("kind", r.get("type"))}
                     for r in result["items"][:clean["limit"]]]
            return {"items": items, "status": result.get("status", "ok")}
        mentions = args.get("mentions") or []
        if isinstance(mentions, str):
            mentions = [mentions]
        result = self.layer.execute(name, {"mentions": [self._parent_term(m) for m in mentions[:5]],
                                           "context": str(args.get("context") or "")})
        encoded = json.dumps(result, ensure_ascii=False, default=str)
        if len(encoded) > 26000:
            return {"truncated": True, "preview": encoded[:25500], "note": "Resolve fewer items at once."}
        return result


def build_dabstep_baselines(
    *,
    baselines: list[str],
    context_dir: Path,
    out_root: Path,
    evo_repo_root: Path,
    lb_base_url: str = DEFAULT_LB_BASE_URL,
    timeout_sec: int = 2700,
    cache_only: bool = False,
    ogda_max_passes: int = 12,
    ogda_budget: int = 1_500_000,
    evo_explore_turns: int = 10,
    evo_commit_turns: int = 10,
) -> dict[str, dict[str, Any]]:
    """Build all 3 task-blind semantic layers over the 7 DABstep context files."""
    require_lb(lb_base_url)
    _check_context(context_dir)
    if not baselines or len(set(baselines)) != len(baselines) or not set(baselines) <= ARMS:
        raise ValueError("Unknown DABstep arm")
    out_root = project_output(out_root)
    context_hash = sha256_tree(context_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    # Create masked OB-style lake layout `<lake_root>/dabstep/payments_lake/` containing ONLY the 7 context files
    lake_root = out_root / "_dabstep_lake"
    unit_lake = lake_root / "dabstep" / "payments_lake"
    if unit_lake.exists():
        shutil.rmtree(unit_lake)
    shutil.copytree(context_dir, unit_lake)
    assert_clean_builder_workspace(unit_lake)
    if sha256_tree(unit_lake) != context_hash:
        raise RuntimeError("DABstep lake snapshot changed")
    for path in unit_lake.iterdir():
        path.chmod(0o444)

    models_yaml = write_isolated_models_yaml(out_root / "models_qwen27b.yaml", lb_base_url=lb_base_url)
    ogda_proxy: NoThinkProxy | None = None
    ogda_models_yaml = models_yaml
    if "ogda_27b" in baselines:
        ogda_proxy = NoThinkProxy(lb_base_url)
        ogda_proxy_url = ogda_proxy.start()
        ogda_models_yaml = write_isolated_models_yaml(out_root / "models_ogda_nothink_qwen27b.yaml", lb_base_url=ogda_proxy_url)

    build_results: dict[str, dict[str, Any]] = {}

    def _build_one(bl: str) -> tuple[str, dict[str, Any]]:
        bl_build_dir = out_root / "builds" / bl
        signature = dict(bl=bl, context=context_hash, model=DEFAULT_MODEL, protocol=2, timeout=timeout_sec,
                         ogda_passes=ogda_max_passes, ogda_budget=ogda_budget,
                         explore=evo_explore_turns, commit=evo_commit_turns)
        if bl != "direct_py":
            cached = _cached_build(bl, bl_build_dir, signature, evo_repo_root)
            if cached:
                return bl, cached
            if cache_only:
                raise RuntimeError("No matching verified build")

        def verified(rec):
            if rec["status"] == "ok":
                rec.update(signature=signature, digest=_artifact_digest(rec))
                atomic_json(bl_build_dir/"verified_build.json", rec)
            return bl, rec

        if bl in ("coding_agent_27b", "ogda_27b"):
            eob_dir = bl_build_dir / "eob"
            if bl == "coding_agent_27b":
                rec = _run_eob_t1_official(
                    method_flag="claude",
                    baseline_label=bl,
                    dataset="dabstep",
                    unit="payments_lake",
                    lake_dir=lake_root,
                    out_unit_dir=bl_build_dir,
                    models_yaml=models_yaml,
                    timeout_sec=timeout_sec,
                )
            else:
                rec = _run_eob_t1_official(
                    method_flag="ogda",
                    baseline_label=bl,
                    dataset="dabstep",
                    unit="payments_lake",
                    lake_dir=lake_root,
                    out_unit_dir=bl_build_dir,
                    models_yaml=ogda_models_yaml,
                    timeout_sec=timeout_sec,
                    budget_tokens=ogda_budget,
                    extra_options={"max_passes": ogda_max_passes, "max_steps": 20},
                )
            rec["artifact_dir"] = str(eob_dir)
            rec["artifact_type"] = "ossie_eob"
            if rec["status"] == "ok" and not _validate_eob_bundle(eob_dir, "payments_lake")[2]:
                rec["status"] = "format_error"
            return verified(rec)
        if bl == "evo_coldstart_27b":
            meta = build_evo_coldstart(
                unit_lake,
                bl_build_dir,
                unit_name="dabstep/payments_lake",
                evo_repo_root=evo_repo_root,
                base_url=lb_base_url,
                model=DEFAULT_MODEL,
                python_bin=str(AGENT_PY if AGENT_PY.exists() else sys.executable),
                explore_turns=evo_explore_turns,
                commit_turns=evo_commit_turns,
                workload_limit=12, wall_timeout=timeout_sec,
            )
            meta["status"] = "ok" if meta.get("validated_final") else "invalid"
            meta["artifact_dir"] = str(bl_build_dir)
            meta["artifact_type"] = "evo_store"
            return verified(meta)
        if bl == "direct_py":
            return bl, {"status": "ok", "artifact_type": "none", "artifact_dir": ""}
        raise ValueError(f"Unknown DABstep baseline: {bl}")

    try:
        with ThreadPoolExecutor(max_workers=min(3, max(1, len(baselines)))) as ex:
            futs = {ex.submit(_build_one, bl): bl for bl in baselines}
            for fut in as_completed(futs):
                bl = futs[fut]
                try:
                    bl, res = fut.result()
                except Exception as exc:
                    res = {"status": "build_error", "detail": f"{type(exc).__name__}: {exc}"[:500]}
                build_results[bl] = res
                atomic_json(out_root/"dabstep_build_summary.json", build_results)
                duration = res.get("seconds", res.get("elapsed_seconds", 0))
                print(f"[DABstep][build][{bl}] -> {res.get('status')} ({duration}s)", flush=True)
    finally:
        if ogda_proxy is not None:
            ogda_proxy.stop()

    return build_results


def _make_layer(
    baseline: str,
    build_info: dict[str, Any],
    evo_repo_root: Path,
) -> Any | None:
    atype = build_info.get("artifact_type")
    adir = Path(build_info.get("artifact_dir") or "")
    if atype == "none":
        return None
    if atype == "ossie_eob":
        return OssieSemanticLayer(adir, prefix="payments_lake", catalog_only=True)
    if atype == "evo_store":
        if str(evo_repo_root) not in sys.path:
            sys.path.insert(0, str(evo_repo_root))
        from evoontology.runtime.runtime import SemanticLayer  # type: ignore[import-not-found]

        return SemanticLayer.load(str(adir))
    raise ValueError(f"Unsupported artifact_type: {atype}")


def eval_dabstep_open200(
    *,
    baselines: list[str],
    build_results: dict[str, dict[str, Any]],
    task_files: list[Path],
    context_dir: Path,
    duckdb_path: Path,
    dabstep_eval_root: Path,
    evo_repo_root: Path,
    out_root: Path,
    lb_base_url: str = DEFAULT_LB_BASE_URL,
    max_turns: int = 10,
    workers: int = 4,
    limit: int | None = None,
) -> dict[str, Any]:
    """Evaluate built semantic layers across all open DABstep tasks under lock-free r4 protocol."""
    require_lb(lb_base_url)
    if not baselines or not set(baselines) <= ARMS:
        raise ValueError("Unexpected DABstep arms")
    _check_context(context_dir)
    reject_links(duckdb_path)
    if duckdb_path.absolute() != DATA_DIR/"dabstep.duckdb":
        raise PermissionError("Unexpected DuckDB path")
    out_root = project_output(out_root)
    if str(dabstep_eval_root) not in sys.path:
        sys.path.insert(0, str(dabstep_eval_root))
    if str(evo_repo_root) not in sys.path:
        sys.path.insert(0, str(evo_repo_root))

    from dabstep_eval.agents import run_react_task  # type: ignore[import-not-found]
    from dabstep_eval.llm import ChatClient  # type: ignore[import-not-found]
    from dabstep_eval.sandbox import DABstepWorkspace  # type: ignore[import-not-found]
    from dabstep_eval.scorer import grade_prediction  # type: ignore[import-not-found]

    tasks = _load_open_dabstep_tasks(task_files, limit=limit)
    urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect()))
    config = (DEFAULT_MODEL, max_turns, sha256_tree(context_dir), sha256_file(duckdb_path), [sha256_file(p) for p in task_files])
    endpoint = lb_base_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = f"{endpoint}/chat/completions"

    eval_dir = out_root / "eval_open200"
    eval_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {}

    for bl in baselines:
        binfo = build_results[bl]
        if bl != "direct_py" and binfo.get("status") != "ok":
            print(f"[DABstep][{bl}] SKIPPING eval because build status={binfo.get('status')}", flush=True)
            summary[bl] = {"baseline": bl, "status": f"build_{binfo.get('status')}", "total": len(tasks), "evaluated": 0}
            continue
        layer = _make_layer(bl, binfo, evo_repo_root)
        if layer is not None:
            layer = CatalogLayer(layer)
        artifact_hash = _artifact_digest(binfo)
        revision = hashlib.sha256(json.dumps([2, bl, config, artifact_hash]).encode()).hexdigest()
        arm_flag = "direct_py" if bl == "direct_py" else ("evo_py" if bl == "evo_coldstart_27b" else "rigor_py")
        out_jsonl = eval_dir / f"dabstep_{bl}.jsonl"

        expected = {str(t["task_id"]) for t in tasks}
        latest = {str(r["task_id"]): r for r in read_records(out_jsonl)}
        done_ids = {tid: rec for tid, rec in latest.items()
                    if tid in expected and rec.get("status") in {"ok", "hit_turn_limit"}
                    and rec.get("revision") == revision and rec.get("baseline") == bl}

        todo = [t for t in tasks if str(t["task_id"]) not in done_ids]
        print(f"[DABstep][{bl}] total={len(tasks)} done={len(done_ids)} todo={len(todo)}", flush=True)

        # Lock-free r4: each worker thread gets its own private read-only copy of dabstep.duckdb!
        tmp_base = local_tmp()
        tmp_base.mkdir(parents=True, exist_ok=True)
        thread_local = threading.local()
        worker_dirs: list[Path] = []
        wd_lock = threading.Lock()

        def _get_worker_ws() -> DABstepWorkspace:
            ws = getattr(thread_local, "ws", None)
            if ws is None:
                wdir = Path(tempfile.mkdtemp(prefix=f"dab_r4_{bl}_", dir=str(tmp_base)))
                with wd_lock:
                    worker_dirs.append(wdir)
                db_copy = wdir / "dabstep.duckdb"
                shutil.copy2(duckdb_path, db_copy)
                ws = DABstepWorkspace(context_dir=context_dir, duckdb_path=db_copy)
                thread_local.ws = ws
            return ws

        # Ensure legacy ChatClient (urllib.request.urlopen) never routes loopback 127.0.0.1 through HTTP_PROXY
        for pk in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            os.environ.pop(pk, None)
        os.environ["NO_PROXY"] = "127.0.0.1,localhost,::1"
        os.environ["no_proxy"] = "127.0.0.1,localhost,::1"

        client = ChatClient(endpoint_url=endpoint, model=DEFAULT_MODEL, enable_thinking=False, timeout=360.0)

        def _run_one(task: dict[str, Any]) -> dict[str, Any]:
            ws = _get_worker_ws()
            t0 = time.time()
            public_task = {k: task[k] for k in ("task_id", "question", "guidelines")}
            res = run_react_task(public_task, arm=arm_flag, client=client, ws=ws, layer=layer, max_turns=max_turns)
            pred = res.get("raw_answer", "")
            status = res.get("status", "ok")
            gold_val = str(task["gold"]) if "gold" in task and task["gold"] is not None else str(task.get("answer") or "")
            # State guard (matches 12/04 protocol: error status cannot score on empty gold like tid=2521)
            if status in ERROR_STATES:
                grade = {"official_correct": False, "audited_extracted_correct": False, "guarded_error": True}
            else:
                grade = grade_prediction(pred, gold_val, task.get("guidelines", ""))
            rec = {
                "task_id": task["task_id"],
                "level": task.get("level"),
                "baseline": bl,
                "status": status,
                "prediction": pred,
                "gold": gold_val,
                "official_correct": bool(grade.get("official_correct", False)),
                "audited_ext_correct": bool(grade.get("audited_extracted_correct", False)),
                "turns": res.get("turns"),
                "tool_counts": res.get("tool_counts"),
                "tool_error_counts": res.get("tool_error_counts"),
                "truncated_call_count": res.get("truncated_call_count"),
                "prompt_tokens": res.get("prompt_tokens"),
                "completion_tokens": res.get("completion_tokens"),
                "seconds": round(time.time() - t0, 2),
                "grade": grade,
            }
            return rec

        try:
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futs = {ex.submit(_run_one, t): t for t in todo}
                for fut in as_completed(futs):
                    t = futs[fut]
                    try:
                        rec = fut.result()
                    except Exception as exc:  # noqa: BLE001
                        rec = {
                            "task_id": t["task_id"],
                            "level": t.get("level"),
                            "baseline": bl,
                            "status": "worker_error",
                            "prediction": "",
                            "gold": t.get("answer", ""),
                            "official_correct": False,
                            "audited_ext_correct": False,
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                    rec["revision"] = revision
                    done_ids[str(t["task_id"])] = rec
                    with _WRITE_LOCK:
                        with open(out_jsonl, "a", encoding="utf-8") as fh:
                            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    if len(done_ids) % 20 == 0 or len(done_ids) == len(tasks):
                        aud_ok = sum(1 for r in done_ids.values() if r.get("audited_ext_correct"))
                        print(f"[DABstep][{bl}] progress {len(done_ids)}/{len(tasks)} audited_ok={aud_ok}", flush=True)
        finally:
            for wd in worker_dirs:
                shutil.rmtree(wd, ignore_errors=True)

        recs = list(done_ids.values())
        n = len(recs)
        off_ok = sum(1 for r in recs if r.get("official_correct"))
        aud_ok = sum(1 for r in recs if r.get("audited_ext_correct"))
        summary[bl] = {
            "n": n,
            "official_correct": off_ok,
            "official_acc": round(off_ok / n, 4) if n else 0.0,
            "audited_ext_correct": aud_ok,
            "audited_ext_acc": round(aud_ok / n, 4) if n else 0.0,
            "artifact_sha256": artifact_hash,
            "expected": len(tasks),
            "errors": sum(r["status"] not in {"ok", "hit_turn_limit"} for r in recs),
        }

        atomic_json(eval_dir / "dabstep_eval_summary.json", summary)

    atomic_json(eval_dir / "dabstep_eval_summary.json", summary)
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="Run unified 3-baseline DABstep open-200 suite on Qwen3.8-27B")
    ap.add_argument("--baselines", nargs="+", default=["coding_agent_27b", "ogda_27b", "evo_coldstart_27b", "direct_py"])
    ap.add_argument("--context-dir", required=True)
    ap.add_argument("--duckdb-path", required=True)
    ap.add_argument("--task-files", nargs="+", required=True)
    ap.add_argument("--dabstep-eval-root", required=True)
    ap.add_argument("--evo-repo-root", required=True)
    ap.add_argument("--out-root", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-turns", type=int, default=10)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--build-only", action="store_true")
    args = ap.parse_args()

    _check_tasks([Path(p) for p in args.task_files], full=args.limit is None)
    out_root = project_output(Path(args.out_root))
    if args.skip_build and not (out_root/"dabstep_build_summary.json").is_file():
        ap.error("Missing prior build summary")
    build_res = build_dabstep_baselines(
        baselines=args.baselines,
        context_dir=Path(args.context_dir),
        out_root=out_root,
        evo_repo_root=Path(args.evo_repo_root),
        cache_only=args.skip_build,
    )
    if args.build_only:
        print(json.dumps(build_res, indent=2, ensure_ascii=False))
        return int(any(r.get("status") != "ok" for r in build_res.values()))
    eval_res = eval_dabstep_open200(
        baselines=args.baselines,
        build_results=build_res,
        task_files=[Path(p) for p in args.task_files],
        context_dir=Path(args.context_dir),
        duckdb_path=Path(args.duckdb_path),
        dabstep_eval_root=Path(args.dabstep_eval_root),
        evo_repo_root=Path(args.evo_repo_root),
        out_root=out_root,
        max_turns=args.max_turns,
        workers=args.workers,
        limit=args.limit,
    )
    print(json.dumps(eval_res, indent=2, ensure_ascii=False))
    return int(any(not r.get("n") or r.get("errors") or r["n"] != r["expected"] for r in eval_res.values()))


if __name__ == "__main__":
    raise SystemExit(main())
