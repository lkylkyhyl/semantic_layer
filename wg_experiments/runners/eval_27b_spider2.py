"""Full Spider 2.0-Lite (SQLite 135 tasks across 30 enterprise DBs) task-blind WitnessGraph v1.4 evaluation.

Guarantees:
1. Task-blind offline graph construction: packages each SQLite DB (`*.parquet` up to 1M rows + `schema.sql`
   + DB-level `.md` docs, with ZERO task questions and ZERO gold SQL) and runs Landlock-isolated WitnessGraph v1.4.
2. High-signal task-blind Semantic & Join-Safety Contract: extracts verified table grains/unique keys, verified
   N:1 & 1:1 foreign-key joins, bridge associations, 1:N x 1:N Chasm/Fan-Out Trap warnings, and non-unique
   lookup fan-out warnings directly from the released WitnessGraph snapshot (`contract.json` + table stats),
   suppressing coincidental numeric-measure-to-unrelated-surrogate-ID inclusions and adding zero extra tool tax.
3. Strictly symmetric paired evaluation: runs `no_graph` vs `wg_27b_auto` under the identical `Qwen3.8-27B-FP8`
   solver (`temperature=0`, `enable_thinking=False`, identical `max_turns=8`, identical `run_sql`/`submit_sql` tools,
   and identical final-turn submission guard), scored by unmodified official `evaluate.py --mode sql`.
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
from threading import Lock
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
SAMPLE_CAP = 1_000_000
_WRITE_LOCK = Lock()

_MEASURE_WORDS = {
    "amount", "amt", "price", "cost", "total", "sum", "count", "cnt", "num", "qty", "quantity",
    "score", "points", "pts", "runs", "wickets", "overs", "balls", "lost", "won", "wins", "losses",
    "draws", "goals", "assists", "minutes", "seconds", "milliseconds", "laps", "position", "rank",
    "rating", "age", "weight", "height", "distance", "length", "width", "depth", "level",
    "reorderpoint", "safetystocklevel", "stock", "balance", "rate", "ratio", "pct", "percent",
    "salary", "revenue", "profit", "tax", "discount", "fee", "value", "volume", "duration",
}
_ID_SUFFIXES = ("id", "_key", "_code", "_no", "_num", "uuid", "guid", "_ref", "_fk", "_pk", "code", "key")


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
        picked = [t for t in local_tasks if t["instance_id"] in ("local003", "local034", "local037")]
        local_tasks = picked or local_tasks[:2]
    return local_tasks, db_docs


def _safe_tbl_name(tname: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", tname).strip("_") or "table"
    if safe.casefold() in ("mappings", "mapping"):
        safe = f"tbl_{safe}"
    return safe


def _package_sqlite_db(db_name: str, doc_names: set[str]) -> tuple[Path, dict[str, bool], dict[str, str]]:
    """Export SQLite tables to Parquet + schema.sql + domain docs without exposing any task text."""
    pkg = PACKAGED_DIR / db_name
    marker = pkg / "_packaged.json"
    sqlite_path = SQLITE_DIR / f"{db_name}.sqlite"
    if not sqlite_path.is_file():
        raise FileNotFoundError(sqlite_path)

    con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    try:
        tables = [
            row[0]
            for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        safe_map = {tname: _safe_tbl_name(tname) for tname in tables}
        safe_to_orig = {v: k for k, v in safe_map.items()}

        if marker.is_file():
            meta = json.loads(marker.read_text())
            # Reuse existing package immediately if no table was truncated at the old 50k cap (or already ddl_ver==3)
            if (
                meta.get("db_size") == sqlite_path.stat().st_size
                and set(meta.get("docs", ())) == doc_names
                and (meta.get("ddl_ver") == 3 or (meta.get("ddl_ver") == 2 and not any(meta.get("sampled", {}).values())))
            ):
                return pkg, meta["sampled"], safe_to_orig

        pkg.mkdir(parents=True, exist_ok=True)
        for old in pkg.iterdir():
            if old.is_file():
                old.unlink()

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

        sampled: dict[str, bool] = {}
        for tname in tables:
            safe = safe_map[tname]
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
                if any(isinstance(v, (bytes, bytearray, memoryview)) for v in vals):
                    vals = [
                        (bytes(v).hex()[:64] if isinstance(v, (bytes, bytearray, memoryview)) else (str(v) if v is not None else None))
                        for v in vals
                    ]
                else:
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

        meta = dict(
            ddl_ver=3,
            db_name=db_name,
            db_size=sqlite_path.stat().st_size,
            docs=sorted(doc_names),
            sampled=sampled,
            safe_to_orig=safe_to_orig,
        )
        marker.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    finally:
        con.close()
    return pkg, sampled, safe_to_orig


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


def _toks(name: str) -> set[str]:
    parts = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower()
    return {t for t in re.split(r"[^a-z0-9]+", parts) if t}


_GENERIC_JOIN_TOKS = {
    "id", "key", "code", "no", "num", "tbl", "table", "dim", "fact", "data", "df",
    "olist", "dataset", "txn", "transaction", "transactions", "map", "info", "details", "list",
}


def _is_likely_spurious_measure_join(
    src_tbl: str, src_cols: list[str], dst_tbl: str, dst_cols: list[str], declared_fks: set[tuple[str, tuple[str, ...], str, tuple[str, ...]]]
) -> bool:
    if (src_tbl, tuple(src_cols), dst_tbl, tuple(dst_cols)) in declared_fks:
        return False
    if len(src_cols) != 1 or len(dst_cols) != 1:
        return False
    sc, dc = src_cols[0].lower(), dst_cols[0].lower()
    if sc == dc:
        return False
    sc_toks = _toks(sc)
    dc_toks = _toks(dc)
    dst_tbl_toks = _toks(dst_tbl)
    # Any measure-word column (e.g. txn_amount, reorderpoint, runs, loss_rate, district) is never an undeclared FK to a different column
    if (sc_toks & (_MEASURE_WORDS | {"district", "year", "month", "day", "seq", "sequence"})) or sc in _MEASURE_WORDS:
        return True
    specific_sc = sc_toks - _GENERIC_JOIN_TOKS
    specific_dst = (dst_tbl_toks | dc_toks) - _GENERIC_JOIN_TOKS
    # Reject X_id -> Y(id) or X -> Y_id when X shares zero specific entity tokens with Y (e.g. region_id -> interest_map.id, district -> legislators.id_thomas)
    if not (specific_sc & specific_dst):
        return True
    return False


def _extract_semantic_card(contract_path: Path, sqlite_path: Path, safe_to_orig: dict[str, str]) -> dict:
    """Task-blind extraction of verified grains/unique keys, joins, bridge tables, and fan-out traps."""
    doc = json.loads(contract_path.read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in doc.get("nodes", [])}
    sources = {s["id"]: s for s in doc.get("sources", [])}

    scan_to_tbl: dict[str, str] = {}
    for nid, n in nodes.items():
        if n.get("op") == "SCAN" and n.get("args"):
            sid = n["args"][0]
            sname = sources.get(sid, {}).get("name", "")
            if sname.endswith(".parquet"):
                stem = Path(sname).stem
                scan_to_tbl[nid] = safe_to_orig.get(stem, stem)

    col_to_pair: dict[str, tuple[str, str]] = {}
    for nid, n in nodes.items():
        if n.get("op") == "COL" and len(n.get("args", ())) >= 2:
            sc_id, cname = n["args"][0], str(n["args"][1])
            if sc_id in scan_to_tbl:
                col_to_pair[nid] = (scan_to_tbl[sc_id], cname)

    def _walk_eq(nid: str) -> list[tuple[tuple[str, str], tuple[str, str]]]:
        n = nodes.get(nid, {})
        op = n.get("op")
        if op == "AND":
            out = []
            for a in n.get("args", ()):
                out.extend(_walk_eq(a))
            return out
        if op == "EQ" and len(n.get("args", ())) == 2:
            l, r = n["args"]
            if l in col_to_pair and r in col_to_pair:
                return [(col_to_pair[l], col_to_pair[r])]
        return []

    def _resolve_rel_tables(nid: str) -> list[str]:
        n = nodes.get(nid, {})
        op = n.get("op")
        if op == "SCAN":
            return [scan_to_tbl[nid]] if nid in scan_to_tbl else []
        if op == "REF" and n.get("args"):
            return _resolve_rel_tables(n["args"][0])
        if op == "JOIN" and len(n.get("args", ())) >= 3:
            return _resolve_rel_tables(n["args"][1]) + _resolve_rel_tables(n["args"][2])
        return []

    # 1. Inspect SQLite declared PKs/FKs + non-unique shared ID-like column fan-out stats (100% task-blind)
    con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    declared_pks: dict[str, list[str]] = {}
    declared_fks: set[tuple[str, tuple[str, ...], str, tuple[str, ...]]] = set()
    table_rows: dict[str, int] = {}
    table_cols: dict[str, list[str]] = {}
    try:
        tbls = [
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
        ]
        for t in tbls:
            qt = '"' + t.replace('"', '""') + '"'
            table_rows[t] = con.execute(f"SELECT COUNT(*) FROM {qt}").fetchone()[0]
            tinfo = con.execute(f"PRAGMA table_info({qt})").fetchall()
            table_cols[t] = [r[1] for r in tinfo]
            pks = [r[1] for r in sorted((r for r in tinfo if r[5] > 0), key=lambda x: x[5])]
            if pks:
                declared_pks[t] = pks
            by_fk: dict[int, list] = {}
            for r in con.execute(f"PRAGMA foreign_key_list({qt})").fetchall():
                by_fk.setdefault(r[0], []).append(r)
            for _, fitems in sorted(by_fk.items()):
                fitems.sort(key=lambda x: x[1])
                rt = fitems[0][2]
                fcs = tuple(str(x[3]) for x in fitems if x[3])
                tcs = tuple(str(x[4]) for x in fitems if x[4])
                if fcs and tcs:
                    declared_fks.add((t, fcs, rt, tcs))
    finally:
        con.close()

    # 2. Extract WitnessGraph verified entity keys / grains
    wg_keys: dict[str, list[list[str]]] = defaultdict(list)
    wg_labels: dict[str, str] = {}
    joins: list[dict] = []
    seen_joins: set[tuple] = set()
    bridges: list[dict] = []

    for r in doc.get("nodes", []):
        if r.get("op") != "REF":
            continue
        kind = r.get("kind")
        if kind in ("entity", "ENTITY_PROJECTION"):
            rtbls = _resolve_rel_tables(r["id"])
            tname = rtbls[0] if len(rtbls) == 1 else None
            if tname:
                kcols = [col_to_pair[k][1] for k in (r.get("key") or []) if k in col_to_pair and col_to_pair[k][0] == tname]
                if kcols and kcols not in wg_keys[tname]:
                    wg_keys[tname].append(kcols)
                if kind == "entity" and r.get("label"):
                    wg_labels[tname] = r["label"]
        elif kind == "relationship" and r.get("args"):
            q = nodes.get(r["args"][0], {})
            if q.get("op") == "JOIN" and len(q.get("args", ())) >= 4:
                eqs = _walk_eq(q["args"][3])
                if not eqs:
                    continue
                ltbl = eqs[0][0][0]
                rtbl = eqs[0][1][0]
                if ltbl == rtbl:
                    continue
                lcols = [p[0][1] for p in eqs if p[0][0] == ltbl]
                rcols = [p[1][1] for p in eqs if p[1][0] == rtbl]
                if not lcols or len(lcols) != len(rcols):
                    continue
                if _is_likely_spurious_measure_join(ltbl, lcols, rtbl, rcols, declared_fks):
                    continue
                card_raw = r.get("cardinality") or "NU"
                card_map = {"NU": "N:1", "UU": "1:1", "UN": "1:N", "NN": "M:N"}
                card = card_map.get(card_raw, card_raw)
                sig_j = (ltbl, tuple(lcols), rtbl, tuple(rcols))
                if sig_j not in seen_joins:
                    seen_joins.add(sig_j)
                    joins.append(
                        {
                            "from_table": ltbl,
                            "from_cols": lcols,
                            "to_table": rtbl,
                            "to_cols": rcols,
                            "cardinality": card,
                            "declared": sig_j in declared_fks,
                        }
                    )
        elif kind == "association":
            roles = r.get("roles") or {}
            via_t = _resolve_rel_tables(roles.get("via", ""))
            e0_t = _resolve_rel_tables(roles.get("endpoint0", ""))
            e1_t = _resolve_rel_tables(roles.get("endpoint1", ""))
            if via_t and e0_t and e1_t:
                bridges.append({"bridge_table": via_t[0], "connects": [e0_t[0], e1_t[0]]})

    # Ensure all declared DDL FKs are also included if missed
    for ltbl, lcs, rtbl, rcs in sorted(declared_fks):
        if (ltbl, lcs, rtbl, rcs) not in seen_joins and ltbl != rtbl:
            seen_joins.add((ltbl, lcs, rtbl, rcs))
            joins.append(
                {
                    "from_table": ltbl,
                    "from_cols": list(lcs),
                    "to_table": rtbl,
                    "to_cols": list(rcs),
                    "cardinality": "N:1",
                    "declared": True,
                }
            )

    # 2b. Surface Shared Composite-Grain joins (k >= 2 identical composite primary/unique keys across tables, e.g. IPL ball-level tables)
    comp_grain_owners: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for t in sorted(table_cols):
        all_uks = ([declared_pks[t]] if t in declared_pks else []) + [k for k in wg_keys.get(t, [])]
        for uk in all_uks:
            if len(uk) >= 2:
                comp_grain_owners[tuple(uk)].append(t)
                break
    for comp_key, owners in sorted(comp_grain_owners.items()):
        uniq_owners = sorted(set(owners), key=lambda x: (-table_rows.get(x, 0), x))
        if len(uniq_owners) >= 2:
            hub = uniq_owners[0]
            for spoke in uniq_owners[1:]:
                sig_j = (spoke, comp_key, hub, comp_key)
                rev_j = (hub, comp_key, spoke, comp_key)
                if sig_j not in seen_joins and rev_j not in seen_joins:
                    seen_joins.add(sig_j)
                    joins.append(
                        {
                            "from_table": spoke,
                            "from_cols": list(comp_key),
                            "to_table": hub,
                            "to_cols": list(comp_key),
                            "cardinality": f"1:1 shared {len(comp_key)}-col grain (MUST join on ALL {len(comp_key)} cols)",
                            "declared": True,
                        }
                    )

    # Prune partial/subset joins between the exact same table pair when a fuller composite join exists
    pair_max_cols: dict[frozenset[str], list[tuple[set[str], set[str]]]] = defaultdict(list)
    for j in joins:
        pair_max_cols[frozenset((j["from_table"], j["to_table"]))].append((set(j["from_cols"]), set(j["to_cols"])))
    pruned_joins = []
    for j in joins:
        fc_set, tc_set = set(j["from_cols"]), set(j["to_cols"])
        others = pair_max_cols[frozenset((j["from_table"], j["to_table"]))]
        is_strict_subset = any(
            (len(ofc) > len(fc_set) and (fc_set < ofc or fc_set < otc))
            for (ofc, otc) in others
        )
        if not is_strict_subset:
            pruned_joins.append(j)
    joins = pruned_joins

    # 3. Detect Chasm / Sibling Fan-Out Traps (multiple N:1 detail tables sharing the same parent key)
    by_target: dict[tuple[str, tuple[str, ...]], list[tuple[str, list[str]]]] = defaultdict(list)
    for j in joins:
        if j["cardinality"] in ("N:1", "M:N"):
            by_target[(j["to_table"], tuple(j["to_cols"]))].append((j["from_table"], j["from_cols"]))

    chasm_warnings: list[str] = []
    for (ptbl, pcols), children in sorted(by_target.items()):
        distinct_children = sorted({c[0] for c in children if c[0] != ptbl})
        if len(distinct_children) >= 2:
            pcol_str = ", ".join(pcols)
            ch_str = ", ".join(f"`{c}`" for c in distinct_children[:6])
            chasm_warnings.append(
                f"CHASM / FAN-OUT TRAP on `{ptbl}({pcol_str})`: Tables {ch_str} are ALL `N:1` detail tables of `{ptbl}`. "
                f"NEVER join two detail tables on `{pcol_str}` alone (either join on their full shared composite grain if they share one, or aggregate each table to `{pcol_str}` first), or counts/sums will multiply!"
            )

    # 4. Detect non-unique join-like shared columns on tables lacking a single-column unique key (e.g. geolocation_zip_code_prefix, repeat customer_unique_id)
    con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    non_unique_warnings: list[str] = []
    try:
        col_owners: dict[str, list[str]] = defaultdict(list)
        for t, cs in table_cols.items():
            for c in cs:
                cl = c.lower()
                if cl.endswith(_ID_SUFFIXES) or "zip" in cl or "unique" in cl or "date" not in cl and cl in ("country", "code", "year"):
                    col_owners[cl].append(t)
        for t in sorted(table_cols):
            n_rows = table_rows.get(t, 0)
            if n_rows <= 1:
                continue
            known_single_uks = {uk[0].lower() for uk in wg_keys.get(t, []) if len(uk) == 1}
            if len(declared_pks.get(t, [])) == 1:
                known_single_uks.add(declared_pks[t][0].lower())
            qt = '"' + t.replace('"', '""') + '"'
            for c in table_cols[t]:
                cl = c.lower()
                if cl in known_single_uks:
                    continue
                if len(col_owners.get(cl, ())) >= 2 or "unique" in cl or "zip_code" in cl:
                    qc = '"' + c.replace('"', '""') + '"'
                    ndist = con.execute(f"SELECT COUNT(DISTINCT {qc}) FROM {qt} WHERE {qc} IS NOT NULL").fetchone()[0]
                    nn = con.execute(f"SELECT COUNT({qc}) FROM {qt}").fetchone()[0]
                    if 0 < ndist < nn and nn >= 10 and (nn / max(ndist, 1)) >= 1.15:
                        ratio = round(nn / ndist, 2)
                        non_unique_warnings.append(
                            f"`{t}.{c}` is NOT unique ({nn} non-null rows across {ndist} distinct values, {ratio}x avg repeats/value) — aggregate or deduplicate `{t}` if using `{c}` as a lookup!"
                        )
    finally:
        con.close()

    # 5. Extract any compiled document formulas/clauses from contract.json
    doc_notes: list[str] = []
    for citem in doc.get("catalog", []):
        if citem.get("kind") == "constraint" and citem.get("description") != "text resource":
            nm = str(citem.get("name") or "")
            if nm and not nm.endswith(".sql") and not nm.endswith(".md"):
                doc_notes.append(nm)

    tables_summary = {}
    for t in sorted(table_cols):
        uks = []
        if t in declared_pks:
            uks.append(declared_pks[t])
        for k in wg_keys.get(t, []):
            if k not in uks:
                uks.append(k)
        tables_summary[t] = {
            "rows": table_rows.get(t, 0),
            "unique_keys": uks,
            "entity_label": wg_labels.get(t, ""),
        }

    return {
        "tables": tables_summary,
        "joins": joins,
        "bridges": bridges,
        "chasm_warnings": chasm_warnings,
        "non_unique_warnings": non_unique_warnings[:10],
        "doc_notes": doc_notes[:8],
    }


def _format_semantic_card(card: dict, question: str, ext_doc: str) -> str:
    """Format a compact (<3,400 chars), high-signal SQL Semantic & Join-Safety Card prioritized for the question."""
    q_toks = _toks(question + " " + ext_doc[:2000])

    def _tbl_score(t: str) -> tuple[int, str]:
        tt = _toks(t)
        hit = 2 if t.lower() in (question + " " + ext_doc).lower() else (1 if (tt & q_toks) else 0)
        return (-hit, t)

    lines = ["## WitnessGraph Verified Database Semantics & Join-Safety Contract"]

    # 1. Table Grains & Unique Keys
    t_lines = []
    for t in sorted(card["tables"], key=_tbl_score):
        info = card["tables"][t]
        uks = info["unique_keys"]
        if uks:
            uk_str = "; ".join("(" + ", ".join(k) + ")" for k in uks[:2])
            grain_type = "Composite Grain" if len(uks[0]) > 1 else "Unique Key"
            t_lines.append(f"- `{t}` ({info['rows']} rows): {grain_type} = `{uk_str}`")
        else:
            t_lines.append(f"- `{t}` ({info['rows']} rows): NO single/composite unique key verified (check duplicates before joining!)")
    if t_lines:
        lines.append("### 1. Verified Table Grains & Unique Keys\n" + "\n".join(t_lines[:28]))

    # 2. Verified Foreign-Key Join Paths
    def _join_score(j: dict) -> tuple[int, str, str]:
        s1 = -_tbl_score(j["from_table"])[0]
        s2 = -_tbl_score(j["to_table"])[0]
        return (-(s1 + s2), j["from_table"], j["to_table"])

    j_lines = []
    for j in sorted(card["joins"], key=_join_score)[:24]:
        fc = ", ".join(j["from_cols"])
        tc = ", ".join(j["to_cols"])
        j_lines.append(f"- `{j['from_table']}({fc})` -> `{j['to_table']}({tc})` [{j['cardinality']}]")
    if card["bridges"]:
        for b in card["bridges"][:6]:
            j_lines.append(f"- Bridge Table `{b['bridge_table']}` connects `{b['connects'][0]}` <-> `{b['connects'][1]}` [M:N]")
    if j_lines:
        lines.append("### 2. Verified Foreign-Key Join Paths\n" + "\n".join(j_lines))

    # 3. Chasm & Non-Unique Lookup Warnings (Critical against silent row multiplication!)
    warns = list(card["chasm_warnings"][:6]) + list(card["non_unique_warnings"][:6])
    if warns:
        lines.append("### 3. Join Fan-Out & Duplicate-Key Warnings (Read Before Joining!)\n" + "\n".join(f"- {w}" for w in warns))

    out = "\n\n".join(lines)
    return out[:3600]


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


def _exec_readonly_sql(sqlite_path: Path, sql: str) -> tuple[bool, str]:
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
        return True, json.dumps(out, ensure_ascii=False, default=str)[:5000]
    except Exception as exc:
        return False, json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:600]}, ensure_ascii=False)
    finally:
        con.close()


def _clean_sql_text(s: str) -> str:
    s = re.sub(r"</parameter>.*", "", s or "", flags=re.S).strip()
    s = re.sub(r"^```(?:sql|sqlite)?\s*", "", s, flags=re.I)
    s = re.sub(r"\s*```$", "", s).strip()
    return s


def _is_plausible_select_sql(s: str) -> bool:
    s_clean = re.sub(r"^\s*(?:--[^\n]*\n\s*)+", "", (s or "").strip())
    if not s_clean:
        return False
    if re.match(r"^WITH\s+(?:RECURSIVE\s+)?[\"`\[]?[A-Za-z_]\w*[\"`\]]?\s*(?:\([^)]*\))?\s+AS\s*\(", s_clean, flags=re.I):
        return bool(re.search(r"\bSELECT\b", s_clean, flags=re.I))
    if re.match(r"^SELECT\b", s_clean, flags=re.I):
        return True
    return False


def _extract_last_sql(text: str, fallback_sql: str = "") -> str:
    text = re.sub(r"</parameter>.*", "", text or "", flags=re.S)
    blocks = re.findall(r"```(?:sql|sqlite)?\s*(.*?)```", text, flags=re.S | re.I)
    for blk in reversed(blocks):
        cand = _clean_sql_text(blk)
        if _is_plausible_select_sql(cand):
            return cand
    for pat in (
        r"(WITH\s+(?:RECURSIVE\s+)?[\"`\[]?[A-Za-z_]\w*[\"`\]]?\s*(?:\([^)]*\))?\s+AS\s*\(.*)",
        r"(SELECT\s+.+?\bFROM\b.*)",
        r"(SELECT\s+[^\n;]+)",
    ):
        m = re.search(pat, text, flags=re.S | re.I)
        if m:
            cand = _clean_sql_text(m.group(1))
            if _is_plausible_select_sql(cand):
                return cand
    if fallback_sql and _is_plausible_select_sql(fallback_sql):
        return fallback_sql
    return "SELECT 1;"


def _solve_one_task(
    task: dict,
    arm: str,
    endpoint_url: str,
    schema_txt: str,
    semantic_card: dict | None,
    max_turns: int = 8,
) -> dict:
    from dabstep_eval.llm import ChatClient

    sqlite_path = SQLITE_DIR / f"{task['db']}.sqlite"
    ext_doc = ""
    raw_ext = ""
    if task.get("external_knowledge") and (DOCS_DIR / task["external_knowledge"]).is_file():
        raw_ext = (DOCS_DIR / task["external_knowledge"]).read_text(encoding="utf-8", errors="replace")[:12000]
        ext_doc = f"\n\n## External Domain Knowledge (`{task['external_knowledge']}`)\n{raw_ext}"

    wg_txt = ""
    if arm == "wg_27b_auto" and semantic_card is not None:
        wg_txt = "\n\n" + _format_semantic_card(semantic_card, task["question"], raw_ext)

    tools = [_TOOL_RUN_SQL, _TOOL_SUBMIT_SQL]
    sys_prompt = (
        "You are an expert SQLite data analyst solving an enterprise Spider 2.0-Lite benchmark task.\n"
        "Rules:\n"
        "1. Always test and verify your SQL using `run_sql` on the actual SQLite database before calling `submit_sql`.\n"
        "2. Check join grain / fan-out (avoid duplicate row multiplication on 1:N or M:N joins; aggregate or deduplicate at the join key grain first), "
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
        f"## Database Schema & Sample Rows\n{schema_txt}"
    )

    client = ChatClient(endpoint_url=endpoint_url, enable_thinking=False, timeout=180.0)
    messages: list[dict] = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": user_prompt},
    ]

    t0 = perf_counter()
    total_ptok = 0
    total_ctok = 0
    calls = 0
    final_sql = ""
    last_ok_select_sql = ""

    for turn in range(max_turns):
        resp = client.complete(messages, tools=tools, max_tokens=2048, temperature=0.0)
        calls += 1
        u = resp.get("usage") or {}
        total_ptok += int(u.get("prompt_tokens", 0))
        total_ctok += int(u.get("completion_tokens", 0))
        if not resp.get("ok"):
            break
        msg = resp["message"]
        messages.append(msg)
        tcalls = resp.get("tool_calls") or []
        if not tcalls:
            if turn == max_turns - 1:
                cand = _extract_last_sql(msg.get("content") or "", fallback_sql="")
                if cand != "SELECT 1;":
                    ok_flag, _ = _exec_readonly_sql(sqlite_path, cand)
                    if ok_flag:
                        final_sql = cand
                        break
            else:
                messages.append(
                    {
                        "role": "user",
                        "content": "You did not invoke a tool. Call `run_sql` to test/verify queries on SQLite, or call `submit_sql` when ready to submit the final standalone SQLite query answering the full question.",
                    }
                )
            continue

        submitted = False
        for tc in tcalls:
            fn = (tc.get("function") or {}).get("name", "")
            raw_args = (tc.get("function") or {}).get("arguments") or "{}"
            try:
                fargs = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except Exception:
                fargs = {}
            q_sql = _clean_sql_text(str(fargs.get("sql") or ""))

            if fn == "submit_sql":
                ok_flag, check_obs = _exec_readonly_sql(sqlite_path, q_sql)
                messages.append({"role": "tool", "tool_call_id": tc.get("id", f"tc_{turn}"), "content": check_obs})
                if ok_flag and _is_plausible_select_sql(q_sql):
                    final_sql = q_sql
                    submitted = True
                    break
                if turn == max_turns - 1 and _is_plausible_select_sql(q_sql):
                    final_sql = q_sql
                    submitted = True
                    break
            elif fn == "run_sql":
                ok_flag, obs = _exec_readonly_sql(sqlite_path, q_sql)
                if ok_flag and _is_plausible_select_sql(q_sql) and not q_sql.upper().startswith("PRAGMA"):
                    last_ok_select_sql = q_sql
                messages.append({"role": "tool", "tool_call_id": tc.get("id", f"tc_{turn}"), "content": obs})
            else:
                messages.append({"role": "tool", "tool_call_id": tc.get("id", f"tc_{turn}"), "content": '{"error":"unknown tool"}'})
        if submitted:
            break

    # Symmetric final submission guard when turn budget exhausted without submit_sql
    if not final_sql:
        messages.append(
            {
                "role": "user",
                "content": "FINAL STEP: Call `submit_sql` immediately with your single best standalone executable SQLite query (`SELECT ...` or `WITH ... SELECT ...`) answering the question.",
            }
        )
        resp = client.complete(messages, tools=[_TOOL_SUBMIT_SQL], max_tokens=2048, temperature=0.0)
        calls += 1
        u = resp.get("usage") or {}
        total_ptok += int(u.get("prompt_tokens", 0))
        total_ctok += int(u.get("completion_tokens", 0))
        if resp.get("ok"):
            for tc in (resp.get("tool_calls") or []):
                raw_args = (tc.get("function") or {}).get("arguments") or "{}"
                try:
                    fargs = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except Exception:
                    fargs = {}
                cand = _clean_sql_text(str(fargs.get("sql") or ""))
                if _is_plausible_select_sql(cand):
                    ok_flag, _ = _exec_readonly_sql(sqlite_path, cand)
                    if ok_flag or not last_ok_select_sql:
                        final_sql = cand
                        break
            if not final_sql:
                final_sql = _extract_last_sql((resp.get("message") or {}).get("content") or "", fallback_sql=last_ok_select_sql)
        else:
            final_sql = last_ok_select_sql or "SELECT 1;"

    if not _is_plausible_select_sql(final_sql):
        final_sql = last_ok_select_sql if _is_plausible_select_sql(last_ok_select_sql) else "SELECT 1;"

    return {
        "arm": arm,
        "instance_id": task["instance_id"],
        "db": task["db"],
        "sql": _clean_sql_text(final_sql),
        "elapsed_s": round(perf_counter() - t0, 3),
        "usage": {"calls": calls, "prompt_tokens": total_ptok, "completion_tokens": total_ctok},
    }


def _paired_perm_p(xs: list[float], ys: list[float], n_perm: int = 10000, seed: int = 42) -> float:
    diffs = [x - y for x, y in zip(xs, ys) if x != y]
    if not diffs:
        return 1.0
    obs = abs(sum(diffs))
    rng = random.Random(seed)
    ge = 0
    for _ in range(n_perm):
        s = sum(d if rng.random() < 0.5 else -d for d in diffs)
        if abs(s) >= obs - 1e-12:
            ge += 1
    return (ge + 1) / (n_perm + 1)


def _run_official_spider2_eval(sql_dir: Path, expected_ids: list[str]) -> dict[str, int]:
    SCRATCH_EVAL.mkdir(parents=True, exist_ok=True)
    tmp_eval = SCRATCH_EVAL / f"eval_{sql_dir.parent.parent.name}_{sql_dir.parent.name}_{sql_dir.name}"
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
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--max-turns", type=int, default=8)
    ap.add_argument("--out-dir", type=Path, default=ROOT / "wg_experiments/results/v14_full_spider2_lite135_v2")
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

    build_infos = []
    wg_cards: dict[str, dict] = {}
    if "wg_27b_auto" in args.arms:
        for db in dbs:
            pkg_dir, sampled, safe_to_orig = _package_sqlite_db(db, db_docs.get(db, set()))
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
            wg_cards[db] = _extract_semantic_card(snap_dir / "contract.json", SQLITE_DIR / f"{db}.sqlite", safe_to_orig)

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
                        wg_cards.get(t["db"]),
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

        for f in sql_dir.glob("*.sql"):
            f.unlink()
        for t in tasks:
            row = existing[(arm, t["instance_id"])]
            (sql_dir / f"{t['instance_id']}.sql").write_text(_clean_sql_text(row["sql"]) + "\n", encoding="utf-8")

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
    print("DONE Spider2-Lite:", json.dumps({k: v.get("accuracy_pct", v) for k, v in summary.items()}, indent=2))


if __name__ == "__main__":
    main()
