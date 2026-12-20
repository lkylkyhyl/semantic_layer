"""Full Spider 2.0-Lite (SQLite 135 tasks across 30 enterprise DBs) task-blind WitnessGraph v1.4 evaluation.

Guarantees:
1. Task-blind offline graph construction: packages each SQLite DB (`*.parquet` + `schema.sql` + DB-level `.md` docs,
   with ZERO task questions and ZERO gold SQL) and runs Landlock-isolated WitnessGraph v1.4 (`wg_27b_auto`).
2. Controlled paired downstream evaluation: runs `no_graph` vs `wg_27b_auto` on the identical `Qwen3.8-27B-FP8`
   endpoint (`temperature=0`, `enable_thinking=False`, max 8 turns, isolated read-only SQLite `run_sql` tool).
3. Unmodified official scoring: invokes `Spider2_official/spider2-lite/evaluation_suite/evaluate.py --mode sql`
   and reports exact execution accuracy + two-sided 10,000-permutation paired p-value.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import random
import re
from shutil import copyfile
import sqlite3
import subprocess
import sys
from threading import Lock, local
from time import perf_counter

import pyarrow as pa
import pyarrow.parquet as pq

from ..validation.isolated import ROOT, sandbox
from ..validation.official import BASE, catalog
from .phase3 import (
    DECISION_PORTS,
    NEURAL_PORTS,
    PORTS,
    PYTHON,
    _environment,
    _verify,
    append,
    build_stats,
    fingerprint,
    records,
    save,
)

SPIDER2_ROOT = Path("/data/workspace/yanmy/datasets/Spider2_official/spider2-lite")
SQLITE_DIR = SPIDER2_ROOT / "resource/databases/spider2-localdb"
DOCS_DIR = SPIDER2_ROOT / "resource/documents"
EVAL_SUITE = SPIDER2_ROOT / "evaluation_suite"
PACKAGED_DIR = Path("/tmp/yanmy_wg_datasets/spider2_packaged")
SCRATCH_EVAL = Path("/tmp/yanmy_wg_datasets/spider2_eval_tmp")
BUILDS_ROOT = ROOT / ".tmp" / "spider2_builds"
SAMPLE_CAP = 50000
_WRITE_LOCK = Lock()


def _load_local_tasks(smoke: bool = False) -> tuple[list[dict], dict[str, set[str]]]:
    tasks_path = SPIDER2_ROOT / "spider2-lite.jsonl"
    rows = [json.loads(line) for line in tasks_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    local_tasks = [r for r in rows if str(r.get("instance_id", "")).startswith("local")]
    local_tasks.sort(key=lambda r: r["instance_id"])
    db_docs: dict[str, set[str]] = defaultdict(set)
    for r in local_tasks:
        ext = r.get("external_knowledge")
        if isinstance(ext, str) and ext.strip() and (DOCS_DIR / ext.strip()).is_file():
            db_docs[r["db"]].add(ext.strip())
    if smoke:
        # Pick 2 tasks on a compact DB (e.g. BowlingLeague or chinook or E_commerce with RFM.md)
        with_doc = [t for t in local_tasks if t.get("external_knowledge")][:1]
        fast = [t for t in local_tasks if (SQLITE_DIR / f"{t['db']}.sqlite").stat().st_size < 5_000_000][:1]
        chosen = {t["instance_id"]: t for t in (fast + with_doc)}
        local_tasks = list(chosen.values())
    return local_tasks, db_docs


def _package_sqlite_db(db_name: str, doc_names: set[str]) -> tuple[Path, dict[str, bool]]:
    """Export SQLite tables to Parquet + schema.sql + domain docs without exposing any task text."""
    pkg = PACKAGED_DIR / db_name
    marker = pkg / "_packaged.json"
    sqlite_path = SQLITE_DIR / f"{db_name}.sqlite"
    if not sqlite_path.is_file():
        raise FileNotFoundError(sqlite_path)
    if marker.is_file():
        meta = json.loads(marker.read_text())
        if meta.get("ddl_ver") == 2 and meta.get("db_size") == sqlite_path.stat().st_size and set(meta.get("docs", ())) == doc_names:
            return pkg, meta["sampled"]

    pkg.mkdir(parents=True, exist_ok=True)
    for old in pkg.iterdir():
        if old.is_file():
            old.unlink()

    con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    sampled: dict[str, bool] = {}
    try:
        tables = [
            row[0]
            for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        safe_map = {}
        for tname in tables:
            safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", tname).strip("_") or "table"
            if safe.casefold() in ("mappings", "mapping"):
                safe = f"tbl_{safe}"
            safe_map[tname] = safe

        ddls = []
        for tname in tables:
            q_name = '"' + tname.replace('"', '""') + '"'
            tinfo = con.execute(f"PRAGMA table_info({q_name})").fetchall()
            if not tinfo:
                continue
            col_lines = []
            pk_cols = [r[1] for r in sorted((r for r in tinfo if r[5] > 0), key=lambda x: x[5])]
            for cid, cname, ctype, notnull, dflt, pk in tinfo:
                qc = '"' + str(cname).replace('"', '""') + '"'
                ct = re.sub(r"[^A-Za-z0-9_(), ]+", "", str(ctype or "TEXT")).strip() or "TEXT"
                nn = " NOT NULL" if notnull else ""
                col_lines.append(f"  {qc} {ct}{nn}")
            if pk_cols:
                qpk = ", ".join('"' + str(c).replace('"', '""') + '"' for c in pk_cols)
                col_lines.append(f"  PRIMARY KEY ({qpk})")
            fk_rows = con.execute(f"PRAGMA foreign_key_list({q_name})").fetchall()
            by_fk: dict[int, list] = {}
            for r in fk_rows:
                by_fk.setdefault(r[0], []).append(r)
            for fid, fitems in sorted(by_fk.items()):
                fitems.sort(key=lambda x: x[1])
                ref_tbl = safe_map.get(fitems[0][2], fitems[0][2])
                qref = '"' + str(ref_tbl).replace('"', '""') + '"'
                fcols = ", ".join('"' + str(x[3]).replace('"', '""') + '"' for x in fitems if x[3])
                tcols = ", ".join('"' + str(x[4]).replace('"', '""') + '"' for x in fitems if x[4])
                if fcols and tcols:
                    col_lines.append(f"  FOREIGN KEY ({fcols}) REFERENCES {qref} ({tcols})")
            q_safe = '"' + safe_map[tname].replace('"', '""') + '"'
            ddls.append(f"CREATE TABLE {q_safe} (\n" + ",\n".join(col_lines) + "\n);")
        (pkg / "schema.sql").write_text("\n\n".join(ddls) + "\n", encoding="utf-8")
        for tname in tables:
            safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", tname).strip("_") or "table"
            if safe.casefold() in ("mappings", "mapping"):
                safe = f"tbl_{safe}"
            q_name = '"' + tname.replace('"', '""') + '"'
            total = con.execute(f"SELECT COUNT(*) FROM {q_name}").fetchone()[0]
            cur = con.execute(f"SELECT * FROM {q_name} LIMIT {SAMPLE_CAP}")
            cols = [d[0] for d in (cur.description or ())]
            if not cols:
                continue
            fetched = cur.fetchall()
            sampled[f"{safe}.parquet"] = total > SAMPLE_CAP
            col_arrays = []
            for j in range(len(cols)):
                vals = [r[j] for r in fetched]
                # Decode bytes cleanly if BLOB column appears
                if any(isinstance(v, (bytes, bytearray, memoryview)) for v in vals):
                    vals = [
                        (bytes(v).hex()[:64] if isinstance(v, (bytes, bytearray, memoryview)) else (str(v) if v is not None else None))
                        for v in vals
                    ]
                else:
                    # Normalize mixed int/str/float SQLite dynamic typing safely
                    non_null_types = {type(v) for v in vals if v is not None}
                    if len(non_null_types) > 1 and str in non_null_types:
                        vals = [str(v) if v is not None else None for v in vals]
                try:
                    arr = pa.array(vals)
                except Exception:
                    arr = pa.array([str(v) if v is not None else None for v in vals])
                col_arrays.append(arr)
            tbl = pa.Table.from_arrays(col_arrays, names=cols)
            pq.write_table(tbl, pkg / f"{safe}.parquet")

        for doc in sorted(doc_names):
            copyfile(DOCS_DIR / doc, pkg / doc)

        meta = dict(ddl_ver=2, db_name=db_name, db_size=sqlite_path.stat().st_size, docs=sorted(doc_names), sampled=sampled)
        marker.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    finally:
        con.close()
    return pkg, sampled


def _build_worker(db_name: str, pkg_dir: Path, sampled_json: str, build_dir: Path, base_url: str) -> None:
    neural_on = os.environ.get("WG_NEURAL") == "1"
    decision_on = os.environ.get("WG_DECISION") == "1"
    sandbox(
        ports=(
            *PORTS,
            *(NEURAL_PORTS if neural_on else ()),
            *(DECISION_PORTS if decision_on else ()),
        )
    )
    _environment()
    from witnessgraph.build import build, compile_dab
    from witnessgraph.induction.client import COUNTERS, QwenClient, endpoints, get_neural_stats, reset_neural_stats
    from witnessgraph.ir import Completeness
    from witnessgraph.registry import SourceRegistry

    sampled = json.loads(sampled_json)
    allowed = [p.name for p in sorted(pkg_dir.iterdir()) if p.is_file() and p.name != "_packaged.json"]
    registry = SourceRegistry(pkg_dir, allowed=allowed)
    for fname in allowed:
        if fname == "schema.sql":
            registry.register(fname, completeness=Completeness.SCHEMA_ONLY)
        elif fname.endswith(".parquet"):
            comp = Completeness.SAMPLE if sampled.get(fname) else Completeness.COMPLETE
            registry.register(fname, completeness=comp)
        else:
            registry.register(fname, completeness=Completeness.COMPLETE)

    neural_tag = (
        os.environ.get("WG_NEURAL", "0"),
        os.environ.get("WG_EMBED_MODEL", ""),
        os.environ.get("WG_RERANK_MODEL", ""),
        *(("d2",) if decision_on else ()),
    )
    sig = fingerprint("spider2_v14", db_name, "wg_27b_auto", registry.manifest_hash, neural_tag)
    marker = build_dir / "build.json"
    if marker.is_file():
        info = json.loads(marker.read_bytes())
        if info.get("signature") == sig and not info.get("degraded"):
            _verify(build_dir, info)
            print("wg_27b_auto", db_name, "resume", info["snapshot_id"], flush=True)
            return

    reset_neural_stats()
    endpoints(base_url)
    client = QwenClient(base_url, workers=4)
    start = perf_counter()
    build_dir.mkdir(parents=True, exist_ok=True)
    res = build(registry, mode="wg_27b_auto", llm_client=client, workers=4)
    compiler = compile_dab(res, catalog)
    snap = res.release(build_dir, compiler)
    usage = res.llm_usage or dict.fromkeys(COUNTERS, 0) | dict(endpoint_used=None)
    epochs = list(res.epoch_telemetry) or [dict(epoch=0, llm_usage=usage)]
    info = dict(
        signature=sig,
        arm="wg_27b_auto",
        unit=db_name,
        target="dab",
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
    print("wg_27b_auto", db_name, snap.stage, round(info["seconds"], 2), "s", usage["calls"], "calls", flush=True)


def _schema_briefing(sqlite_path: Path) -> str:
    con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    parts = []
    try:
        rows = con.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        for tname, ddl in rows:
            q_name = '"' + tname.replace('"', '""') + '"'
            cnt = con.execute(f"SELECT COUNT(*) FROM {q_name}").fetchone()[0]
            cur = con.execute(f"SELECT * FROM {q_name} LIMIT 2")
            cols = [d[0] for d in (cur.description or ())]
            samp = cur.fetchall()
            samp_txt = "; ".join(
                ", ".join(f"{c}={repr(v)[:48]}" for c, v in zip(cols[:12], r[:12])) for r in samp
            )
            parts.append(f"-- Table `{tname}` (rows={cnt})\n{(ddl or '').strip()};\n-- Sample: {samp_txt}")
    finally:
        con.close()
    text = "\n\n".join(parts)
    return text[:24000] + ("\n-- [schema truncated; inspect remaining tables via run_sql]" if len(text) > 24000 else "")


def _contract_digest(contract_path: Path) -> tuple[object, str]:
    from witnessgraph.runtime.catalog import WitnessGraphLayer

    doc = json.loads(contract_path.read_text(encoding="utf-8"))
    native = WitnessGraphLayer(doc, view="readable_indexed")
    layer = catalog(native)
    lines = ["## WitnessGraph Verified Semantic Contract (Task-Blind Offline Build)"]
    # Surface top mappings (grains/PKs), relations (verified joins & cardinalities), and constraints/formulas
    for kind, cap in (("relation", 12), ("constraint", 12), ("mapping", 10)):
        b = layer.execute("browse_semantics", {"query": "", "kind": kind, "limit": cap})
        items = b.get("items") or []
        if not items:
            continue
        ids = [it["id"] for it in items[:6]]
        res = layer.execute("resolve_semantics", {"mentions": ids, "context": ""})
        rendered = res.get("readable") or json.dumps(res, ensure_ascii=False)[:2200]
        lines.append(f"### Verified {kind}s ({len(items)} indexed; use `browse_semantics`/`resolve_semantics` for more)\n{rendered[:2600]}")
    return layer, "\n\n".join(lines)[:9000]


_TOOL_RUN_SQL = {
    "type": "function",
    "function": {
        "name": "run_sql",
        "description": "Execute a read-only SQLite query (SELECT / WITH / PRAGMA) on the database to inspect values, date formats, join fan-out, and verify your candidate SQL before submitting.",
        "parameters": {
            "type": "object",
            "properties": {"sql": {"type": "string", "description": "SQLite query to run"}},
            "required": ["sql"],
        },
    },
}

_TOOL_SUBMIT_SQL = {
    "type": "function",
    "function": {
        "name": "submit_sql",
        "description": "Submit the final standalone SQLite SELECT/WITH query that answers the user's question.",
        "parameters": {
            "type": "object",
            "properties": {"sql": {"type": "string", "description": "Final executable SQLite query"}},
            "required": ["sql"],
        },
    },
}

_TOOL_BROWSE = {
    "type": "function",
    "function": {
        "name": "browse_semantics",
        "description": "Search the WitnessGraph semantic catalog for verified table grains, cross-table join keys, domain constraints, or formula definitions.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "kind": {"type": "string", "enum": ["all", "mapping", "relation", "constraint", "term"]},
            },
            "required": ["query"],
        },
    },
}

_TOOL_RESOLVE = {
    "type": "function",
    "function": {
        "name": "resolve_semantics",
        "description": "Resolve full details (join keys, cardinality/fan-out, null guards, compiled formulas) for catalog IDs.",
        "parameters": {
            "type": "object",
            "properties": {
                "mentions": {"type": "array", "items": {"type": "string"}},
                "context": {"type": "string"},
            },
            "required": ["mentions"],
        },
    },
}


def _exec_readonly_sql(sqlite_path: Path, sql: str) -> str:
    con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True, timeout=30.0)
    t0 = perf_counter()
    try:
        def _progress():
            if perf_counter() - t0 > 25.0:
                return 1
            return 0
        con.set_progress_handler(_progress, 50000)
        cur = con.execute(sql)
        cols = [d[0] for d in (cur.description or ())]
        rows = cur.fetchmany(26)
        more = len(rows) > 25
        rows = rows[:25]
        out = {"ok": True, "columns": cols, "preview_rows": [list(r) for r in rows], "has_more_than_25_rows": more}
        return json.dumps(out, ensure_ascii=False, default=str)[:5000]
    except Exception as exc:
        return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:600]}, ensure_ascii=False)
    finally:
        con.close()


def _extract_last_sql(text: str) -> str:
    blocks = re.findall(r"```sql\s*(.*?)```", text, flags=re.S | re.I)
    if blocks:
        return blocks[-1].strip()
    m = re.search(r"((?:WITH|SELECT)\b.*)", text, flags=re.S | re.I)
    return m.group(1).strip() if m else "SELECT 1"


def _solve_one_task(
    task: dict,
    arm: str,
    endpoint_url: str,
    schema_txt: str,
    wg_bundle: tuple[object, str] | None,
    max_turns: int = 8,
) -> dict:
    from dabstep_eval.llm import ChatClient

    sqlite_path = SQLITE_DIR / f"{task['db']}.sqlite"
    ext_doc = ""
    if task.get("external_knowledge") and (DOCS_DIR / task["external_knowledge"]).is_file():
        ext_doc = (
            f"\n\n## External Domain Knowledge (`{task['external_knowledge']}`)\n"
            + (DOCS_DIR / task["external_knowledge"]).read_text(encoding="utf-8", errors="replace")[:12000]
        )

    wg_txt = ""
    tools = [_TOOL_RUN_SQL, _TOOL_SUBMIT_SQL]
    layer = None
    if arm == "wg_27b_auto" and wg_bundle is not None:
        layer, digest_txt = wg_bundle
        wg_txt = "\n\n" + digest_txt
        tools = [_TOOL_BROWSE, _TOOL_RESOLVE, _TOOL_RUN_SQL, _TOOL_SUBMIT_SQL]

    sys_prompt = (
        "You are an expert SQLite data analyst solving an enterprise Spider 2.0-Lite benchmark task.\n"
        "Rules:\n"
        "1. Always test and verify your SQL using `run_sql` on the actual SQLite database before calling `submit_sql`.\n"
        "2. Check join grain / fan-out (avoid duplicate row multiplication on 1:N or M:N joins; aggregate at the right grain first), "
        "check NULL/sentinel handling, date string formats, integer vs float division (`* 1.0`), and exact requested output columns/rounding.\n"
        "3. Your final submitted SQL MUST be a single standalone executable SQLite query (`SELECT ...` or `WITH ... SELECT ...`) "
        "submitted via `submit_sql`."
    )
    user_prompt = (
        f"Database: `{task['db']}` (SQLite)\n"
        f"Task ID: `{task['instance_id']}`\n\n"
        f"## Question\n{task['question']}\n"
        f"{ext_doc}"
        f"{wg_txt}\n\n"
        f"## Physical SQLite Schema & Sample Rows\n{schema_txt}"
    )

    client = ChatClient(endpoint_url=endpoint_url, enable_thinking=False, timeout=180.0)
    messages: list[dict] = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": user_prompt},
    ]
    submitted_sql = ""
    last_good_sql = ""
    t0 = perf_counter()

    for turn in range(max_turns):
        resp = client.complete(messages, tools=tools, max_tokens=2048, temperature=0.0)
        if not resp["ok"]:
            break
        messages.append(resp["message"])
        tcalls = resp["tool_calls"]
        if not tcalls:
            cand = _extract_last_sql(resp["content"])
            if cand and cand != "SELECT 1":
                submitted_sql = cand
                break
            messages.append({"role": "user", "content": "Call `run_sql` to test your query and then call `submit_sql` with the final SQLite query."})
            continue

        done_now = False
        for tc in tcalls:
            fn = (tc.get("function") or {}).get("name", "")
            raw_args = (tc.get("function") or {}).get("arguments") or "{}"
            try:
                fargs = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except Exception:
                fargs = {}
            if fn == "run_sql":
                q = str(fargs.get("sql") or "").strip()
                obs = _exec_readonly_sql(sqlite_path, q)
                if '"ok": true' in obs.lower() and q.upper().startswith(("SELECT", "WITH")):
                    last_good_sql = q
            elif fn == "submit_sql":
                q = str(fargs.get("sql") or "").strip()
                check = _exec_readonly_sql(sqlite_path, q)
                if '"ok": true' in check.lower() or turn == max_turns - 1:
                    submitted_sql = q
                    obs = check
                    done_now = True
                else:
                    obs = f"SQL error on submit_sql — fix and re-submit: {check}"
            elif fn in ("browse_semantics", "resolve_semantics") and layer is not None:
                if fn == "browse_semantics" and not fargs.get("kind"):
                    fargs = dict(fargs, kind="all")
                obs = json.dumps(layer.execute(fn, fargs), ensure_ascii=False, default=str)[:5000]
            else:
                obs = json.dumps({"error": f"Unknown tool {fn}"})
            messages.append({"role": "tool", "tool_call_id": tc.get("id", f"tc_{turn}"), "content": obs})
        if done_now:
            break

    if not submitted_sql:
        # Force final SQL extraction
        messages.append({"role": "user", "content": "Output ONLY the final executable SQLite query inside ```sql ... ``` now."})
        resp = client.complete(messages, tools=None, max_tokens=1536, temperature=0.0)
        cand = _extract_last_sql(resp.get("content") or "")
        submitted_sql = cand if cand != "SELECT 1" else (last_good_sql or "SELECT 1")

    u = client.usage.to_dict()
    return dict(
        instance_id=task["instance_id"],
        db=task["db"],
        arm=arm,
        sql=submitted_sql,
        turns=turn + 1,
        elapsed_s=round(perf_counter() - t0, 2),
        usage=u,
    )


def _paired_perm_p(xs: list[float], ys: list[float], n_perm: int = 10000, seed: int = 0) -> float:
    rng = random.Random(seed)
    diffs = [x - y for x, y in zip(xs, ys)]
    obs = abs(sum(diffs))
    if obs == 0:
        return 1.0
    ge = 0
    for _ in range(n_perm):
        s = sum(d if rng.random() < 0.5 else -d for d in diffs)
        if abs(s) >= obs - 1e-12:
            ge += 1
    return (ge + 1) / (n_perm + 1)


def _run_official_spider2_eval(sql_dir: Path, expected_ids: list[str]) -> dict[str, int]:
    SCRATCH_EVAL.mkdir(parents=True, exist_ok=True)
    tmp_eval = SCRATCH_EVAL / f"eval_{sql_dir.parent.name}_{sql_dir.name}"
    cmd = [
        str(PYTHON),
        "evaluate.py",
        "--mode",
        "sql",
        "--result_dir",
        str(sql_dir.resolve()),
        "--gold_dir",
        "gold",
        "--max_workers",
        "8",
        "--temp_dir",
        str(tmp_eval),
    ]
    env = os.environ.copy()
    stub_dir = "/tmp/yanmy_wg_datasets/spider2_py_stubs"
    env["PYTHONPATH"] = stub_dir + (":" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    proc = subprocess.run(cmd, cwd=str(EVAL_SUITE), env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Spider2 evaluate.py failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout[-1500:]}\nSTDERR:\n{proc.stderr[-1500:]}")
    # evaluate.py prints `{instance_id: score, ...}` dict line and writes `correct_ids.csv` or similar
    scores: dict[str, int] = {}
    for line in proc.stdout.splitlines():
        line_s = line.strip()
        if line_s.startswith("{") and line_s.endswith("}") and "'local" in line_s:
            import ast as _ast
            parsed = _ast.literal_eval(line_s)
            if isinstance(parsed, dict):
                scores = {str(k): int(v) for k, v in parsed.items()}
    if len(scores) != len(expected_ids):
        raise RuntimeError(f"Expected {len(expected_ids)} scored Spider2 tasks, got {len(scores)}. Output:\n{proc.stdout[-2000:]}")
    return scores


def main() -> None:
    if sys.prefix != str(BASE / ".venv") and PYTHON.is_file():
        os.execv(PYTHON, [str(PYTHON), "-B", "-m", "wg_experiments.runners.eval_27b_spider2", *sys.argv[1:]])
    if str(BASE) not in sys.path:
        sys.path.insert(0, str(BASE))
    dab_root = Path("/data/workspace/yanmy/decision_eval_20261208")
    if str(dab_root) not in sys.path:
        sys.path.insert(0, str(dab_root))

    ap = argparse.ArgumentParser()
    ap.add_argument("--worker-db", help="Internal single-DB offline builder mode")
    ap.add_argument("--worker-pkg", type=Path)
    ap.add_argument("--worker-sampled")
    ap.add_argument("--worker-build-dir", type=Path)
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--arms", nargs="+", choices=("no_graph", "wg_27b_auto"), default=["no_graph", "wg_27b_auto"])
    ap.add_argument("--base-url", default="auto")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-turns", type=int, default=8)
    ap.add_argument("--out-dir", type=Path, default=ROOT / "wg_experiments/results/v14_full_spider2_lite135")
    args = ap.parse_args()

    if args.worker_db:
        _build_worker(args.worker_db, args.worker_pkg, args.worker_sampled, args.worker_build_dir, args.base_url)
        return

    from witnessgraph.induction.client import endpoints
    route = endpoints(args.base_url)
    endpoint_url = route[0].rstrip("/") + "/chat/completions"

    tasks, db_docs = _load_local_tasks(smoke=args.smoke)
    dbs = sorted({t["db"] for t in tasks})
    args.out_dir.mkdir(parents=True, exist_ok=True)
    BUILDS_ROOT.mkdir(parents=True, exist_ok=True)

    print(f"Spider2-Lite local SQLite tasks: {len(tasks)} across {len(dbs)} DBs | arms={args.arms}", flush=True)

    # 1. Task-blind packaging & offline WitnessGraph v1.4 builds per DB
    wg_bundles: dict[str, tuple[object, str]] = {}
    build_infos: list[dict] = []
    if "wg_27b_auto" in args.arms:
        for db in dbs:
            pkg_dir, sampled = _package_sqlite_db(db, db_docs.get(db, set()))
            bdir = BUILDS_ROOT / db
            cmd = [
                str(PYTHON),
                "-B",
                "-m",
                "wg_experiments.runners.eval_27b_spider2",
                "--worker-db",
                db,
                "--worker-pkg",
                str(pkg_dir),
                "--worker-sampled",
                json.dumps(sampled),
                "--worker-build-dir",
                str(bdir),
                "--base-url",
                args.base_url,
            ]
            subprocess.run(cmd, env=os.environ.copy(), check=True)
            info = json.loads((bdir / "build.json").read_bytes())
            snap_dir = _verify(bdir, info)
            build_infos.append(info)
            wg_bundles[db] = _contract_digest(snap_dir / "contract.json")

    schema_cache = {db: _schema_briefing(SQLITE_DIR / f"{db}.sqlite") for db in dbs}
    rec_log = args.out_dir / "records.jsonl"
    existing = {(r["arm"], r["instance_id"]): r for r in records(rec_log) if r.get("sql")}

    summary: dict[str, dict] = {}
    arm_scores: dict[str, dict[str, int]] = {}

    for arm in args.arms:
        sql_dir = args.out_dir / arm / "sql"
        sql_dir.mkdir(parents=True, exist_ok=True)
        todo = [t for t in tasks if (arm, t["instance_id"]) not in existing]
        print(f"[{arm}] {len(tasks) - len(todo)} cached, {len(todo)} pending", flush=True)

        if todo:
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                futs = {
                    pool.submit(
                        _solve_one_task,
                        t,
                        arm,
                        endpoint_url,
                        schema_cache[t["db"]],
                        wg_bundles.get(t["db"]),
                        args.max_turns,
                    ): t
                    for t in todo
                }
                done_cnt = len(tasks) - len(todo)
                for fut in as_completed(futs):
                    row = fut.result()
                    with _WRITE_LOCK:
                        append(rec_log, row)
                        existing[(arm, row["instance_id"])] = row
                        done_cnt += 1
                        if done_cnt % 10 == 0 or done_cnt == len(tasks):
                            print(f"[{arm}] solved {done_cnt}/{len(tasks)}", flush=True)

        for t in tasks:
            row = existing[(arm, t["instance_id"])]
            (sql_dir / f"{t['instance_id']}.sql").write_text(re.sub(r"</parameter>.*", "", row["sql"], flags=re.S).strip() + "\n", encoding="utf-8")

        scores = _run_official_spider2_eval(sql_dir, [t["instance_id"] for t in tasks])
        arm_scores[arm] = scores
        n_ok = sum(scores.values())
        rows_arm = [existing[(arm, t["instance_id"])] for t in tasks]
        summary[arm] = dict(
            n=len(tasks),
            correct=n_ok,
            accuracy=round(n_ok / len(tasks), 4),
            accuracy_pct=round(n_ok / len(tasks) * 100.0, 2),
            total_prompt_tokens=sum((r.get("usage") or {}).get("prompt_tokens", 0) for r in rows_arm),
            total_completion_tokens=sum((r.get("usage") or {}).get("completion_tokens", 0) for r in rows_arm),
            total_calls=sum((r.get("usage") or {}).get("calls", 0) for r in rows_arm),
            mean_elapsed_s=round(sum(r.get("elapsed_s", 0.0) for r in rows_arm) / len(rows_arm), 2),
            per_instance=scores,
            **(build_stats(build_infos) if arm == "wg_27b_auto" and build_infos else {}),
        )
        print(f"[{arm}] OFFICIAL SPIDER2-LITE SCORE: {n_ok}/{len(tasks)} = {n_ok/len(tasks)*100:.2f}%", flush=True)

    if "no_graph" in arm_scores and "wg_27b_auto" in arm_scores:
        ids = [t["instance_id"] for t in tasks]
        xs = [float(arm_scores["wg_27b_auto"][i]) for i in ids]
        ys = [float(arm_scores["no_graph"][i]) for i in ids]
        wins = [i for i in ids if arm_scores["wg_27b_auto"][i] > arm_scores["no_graph"][i]]
        losses = [i for i in ids if arm_scores["wg_27b_auto"][i] < arm_scores["no_graph"][i]]
        summary["paired_comparison"] = dict(
            delta_correct=len(wins) - len(losses),
            delta_pct=round((sum(xs) - sum(ys)) / len(ids) * 100.0, 2),
            p_value_2sided_perm10k=round(_paired_perm_p(xs, ys), 6),
            wg_wins=wins,
            wg_losses=losses,
        )
    save(args.out_dir / "summary.json", summary)
    print("DONE Spider2-Lite:", json.dumps({k: v.get("accuracy_pct", v) for k, v in summary.items() if k != "paired_comparison" or True}, indent=2))


if __name__ == "__main__":
    main()
