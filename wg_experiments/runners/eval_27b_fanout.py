"""Full-split task-blind WitnessGraph v1.4 evaluation across 3 SQL Grain & Enterprise Warehousing Benchmarks:
  1. `graintraps` (59/59 tasks across 3 trap DBs `bookings`, `shop`, `supply`; Mahran 2026, arXiv:2611.29009)
  2. `bird_fanout` (102/102 official reviewed dev tasks `bird-fanout-20251106` across 11 BIRD DBs; arXiv:2611.29009)
  3. `beaver_dw_real` (92/92 verified real-world MIT Enterprise Data Warehouse tasks across 97-table `dw.sqlite`; Chen et al. 2024)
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

MISQAL_SRC = Path("/data/workspace/yanmy/datasets/misqal_bird_fanout/src")
GRAINTRAPS_ROOT = Path("/data/workspace/yanmy/datasets/graintraps_dbs")
BIRD_UNMASKED_ROOT = Path("/data/workspace/yanmy/datasets/bird_dev_unmasked")
BEAVER_SQLITE_DIR = Path("/data/workspace/yanmy/datasets/beaver_sqlite")

PACKAGED_ROOT = Path("/tmp/yanmy_wg_datasets/fanout_packaged")
BUILDS_ROOT = ROOT / ".tmp" / "fanout_builds"
SAMPLE_CAP = 1_000_000
_WRITE_LOCK = Lock()

_ID_SUFFIXES = ("id", "_key", "_code", "_no", "_num", "uuid", "guid", "_ref", "_fk", "_pk", "code", "key")
_MEASURE_WORDS = {
    "amount", "amt", "price", "cost", "total", "sum", "count", "cnt", "num", "qty", "quantity",
    "score", "points", "pts", "runs", "fee", "shipping_fee", "unit_price", "target", "revenue",
    "profit", "salary", "balance", "budget", "spent", "consumption", "rate", "ratio", "pct",
    "percent", "tax", "discount", "value", "volume", "stock", "on_hand", "reorder", "units", "weight", "height", "duration",
    "age", "usd",
}
_GENERIC_TOKS = {
    "id", "key", "code", "no", "num", "tbl", "table", "dim", "fact", "data", "df", "dataset",
    "txn", "transaction", "transactions", "map", "info", "details", "list",
}


def _toks(name: str) -> set[str]:
    parts = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower()
    return {t for t in re.split(r"[^a-z0-9]+", parts) if t}


def _load_bench_tasks(bench: str, smoke: bool = False) -> list[dict]:
    if str(MISQAL_SRC) not in sys.path:
        sys.path.insert(0, str(MISQAL_SRC))
    from misqal.harness.bench import Task, load_bird_fanout_1106, load_traps

    out: list[dict] = []
    if bench == "graintraps":
        GRAINTRAPS_ROOT.mkdir(parents=True, exist_ok=True)
        for t in load_traps(GRAINTRAPS_ROOT):
            out.append({"id": t.id, "db_id": t.db_id, "db_path": t.db_path, "question": t.question, "evidence": t.evidence, "task_obj": t})
    elif bench == "bird_fanout":
        from misqal.harness.bench import FANOUT_SUBSET_1106, load_bird
        bird_map = {t.id: t for t in load_bird(BIRD_UNMASKED_ROOT)}
        rev_file = FANOUT_SUBSET_1106.parent / "gold_review.jsonl"
        reviews = {d["task_id"]: d for d in map(json.loads, rev_file.read_text(encoding="utf-8").splitlines())} if rev_file.is_file() else {}
        for r in map(json.loads, FANOUT_SUBSET_1106.read_text(encoding="utf-8").splitlines()):
            if r["category"] not in ("intended", "inflated", "fixed_in_release") or not r.get("resolvable", True) or r["id"] not in bird_map:
                continue
            d = reviews.get(r["id"], {})
            status = d.get("status", "")
            if status in ("flawed", "disputed", "check"):
                continue
            t_old = bird_map[r["id"]]
            gold = r["corrected_sql"] if r["category"] == "inflated" else r["gold_sql"]
            orig = r.get("naive_sql") or t_old.gold_sql
            former = ()
            if status == "fixed":
                former = (gold, orig)
                gold = d["fixed_sql"]
                orig = d.get("trap_sql") or (None if orig != gold else d["fixed_sql"])
            tobj = Task(
                id=str(r["id"]),
                bench="bird-fanout-20251106",
                db_id=r["db_id"],
                db_path=t_old.db_path,
                question=r["question"],
                evidence=r.get("evidence", ""),
                gold_sql=gold,
                original_gold_sql=orig,
                category=r["category"],
                former_sqls=former,
                gold_status=status,
            )
            out.append({"id": tobj.id, "db_id": tobj.db_id, "db_path": tobj.db_path, "question": tobj.question, "evidence": tobj.evidence, "task_obj": tobj})
    elif bench == "beaver_dw_real":
        jpath = BEAVER_SQLITE_DIR / "beaver_dw_real_sqlite.jsonl"
        dbp = BEAVER_SQLITE_DIR / "dw.sqlite"
        for line in jpath.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            tobj = Task(
                id=str(r["id"]),
                bench="beaver_dw_real",
                db_id="dw",
                db_path=dbp,
                question=r["question"],
                evidence=r.get("evidence") or "",
                gold_sql=r["gold_sql"],
            )
            out.append({"id": tobj.id, "db_id": "dw", "db_path": dbp, "question": tobj.question, "evidence": tobj.evidence, "task_obj": tobj})
    else:
        raise ValueError(f"Unknown bench: {bench}")
    if smoke:
        out = out[:4]
    return out


def _package_sqlite_db(bench: str, db_name: str, sqlite_path: Path) -> tuple[Path, dict[str, bool], dict[str, str]]:
    pkg = PACKAGED_ROOT / bench / db_name
    marker = pkg / "_packaged.json"
    if marker.is_file():
        meta = json.loads(marker.read_text(encoding="utf-8"))
        if meta.get("ddl_ver") == 1 and meta.get("db_size") == sqlite_path.stat().st_size:
            return pkg, meta["sampled"], meta["safe_to_orig"]

    pkg.mkdir(parents=True, exist_ok=True)
    for old in pkg.iterdir():
        if old.is_file():
            old.unlink()

    con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    try:
        rows = con.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        tables = [r[0] for r in rows]
        ddls = [r[1].strip().rstrip(";") + ";" for r in rows if r[1]]
        (pkg / "schema.sql").write_text("\n\n".join(ddls) + "\n", encoding="utf-8")

        safe_map: dict[str, str] = {}
        safe_to_orig: dict[str, str] = {}
        used_lower: set[str] = set()
        for tname in tables:
            base = re.sub(r"[^A-Za-z0-9_.-]+", "_", tname).strip("_") or "tbl"
            cand = base
            idx = 2
            while cand.lower() in used_lower:
                cand = f"{base}_{idx}"
                idx += 1
            used_lower.add(cand.lower())
            safe_map[tname] = cand
            safe_to_orig[cand] = tname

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

        desc_dir = sqlite_path.parent / "database_description"
        docs = []
        if desc_dir.is_dir():
            for csv_f in sorted(desc_dir.glob("*.csv")):
                dst_name = f"desc_{csv_f.name}"
                copyfile(csv_f, pkg / dst_name)
                docs.append(dst_name)

        meta = dict(
            ddl_ver=1,
            bench=bench,
            db_name=db_name,
            db_size=sqlite_path.stat().st_size,
            docs=docs,
            sampled=sampled,
            safe_to_orig=safe_to_orig,
        )
        marker.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    finally:
        con.close()
    return pkg, sampled, safe_to_orig


def _build_worker(bench: str, db_name: str, pkg_dir: Path, sampled_json: str, build_dir: Path, base_url: str) -> None:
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

    m2_tag = tuple(sorted((k, v) for k, v in os.environ.items() if k.startswith("WG_M2"))) if os.environ.get("WG_M2") == "1" else ()
    neural_tag = (
        os.environ.get("WG_NEURAL", "0"),
        os.environ.get("WG_EMBED_MODEL", ""),
        os.environ.get("WG_RERANK_MODEL", ""),
        *(("d2",) if decision_on else ()),
        *m2_tag,
    )
    sig = fingerprint(f"fanout_v14_{bench}", db_name, "wg_27b_auto", registry.manifest_hash, neural_tag)
    marker = build_dir / "build.json"
    if marker.is_file():
        info = json.loads(marker.read_bytes())
        if info.get("signature") == sig and not info.get("degraded"):
            _verify(build_dir, info)
            print("wg_27b_auto", bench, db_name, "resume", info["snapshot_id"], flush=True)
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
        unit=f"{bench}/{db_name}",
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
    print("wg_27b_auto", bench, db_name, snap.stage, round(info["seconds"], 2), "s", usage["calls"], "calls", flush=True)


def _is_spurious_measure_join(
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
    dst_toks = _toks(dst_tbl) | _toks(dc)
    if (sc_toks & _MEASURE_WORDS) or sc in _MEASURE_WORDS:
        return True
    has_id_cue = sc.endswith(_ID_SUFFIXES) or ("id" in sc_toks) or bool((sc_toks - _GENERIC_TOKS) & (dst_toks - _GENERIC_TOKS))
    if dc in ("id", f"{dst_tbl.lower()}id", f"{dst_tbl.lower()}_id") and not has_id_cue:
        return True
    return False


def _extract_grain_fanout_card(contract_path: Path, sqlite_path: Path, safe_to_orig: dict[str, str]) -> dict:
    """Task-blind extraction of verified table grains, embedded intra-table measure/hierarchy FDs, FK joins, and fan-out traps."""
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

    con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    declared_pks: dict[str, list[str]] = {}
    declared_fks: set[tuple[str, tuple[str, ...], str, tuple[str, ...]]] = set()
    table_rows: dict[str, int] = {}
    table_cols: dict[str, list[str]] = {}
    col_types: dict[tuple[str, str], str] = {}
    try:
        tbls = [
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
        ]
        for t in tbls:
            qt = '"' + t.replace('"', '""') + '"'
            table_rows[t] = con.execute(f"SELECT COUNT(*) FROM {qt}").fetchone()[0]
            tinfo = con.execute(f"PRAGMA table_info({qt})").fetchall()
            table_cols[t] = [r[1] for r in tinfo]
            for r in tinfo:
                col_types[(t, r[1])] = (r[2] or "").upper()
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
                if _is_spurious_measure_join(ltbl, lcols, rtbl, rcols, declared_fks):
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

    by_target: dict[tuple[str, tuple[str, ...]], list[tuple[str, list[str]]]] = defaultdict(list)
    for j in joins:
        if j["cardinality"] in ("N:1", "M:N"):
            by_target[(j["to_table"], tuple(j["to_cols"]))].append((j["from_table"], j["from_cols"]))

    chasm_warnings: list[tuple[set[str], str]] = []
    for (ptbl, pcols), children in sorted(by_target.items()):
        distinct_children = sorted({c[0] for c in children if c[0] != ptbl})
        if len(distinct_children) >= 2:
            pcol_str = ", ".join(pcols)
            ch_str = ", ".join(f"`{c}`" for c in distinct_children[:6])
            tset = {ptbl, *distinct_children[:6]}
            chasm_warnings.append(
                (
                    tset,
                    f"CHASM / FAN-OUT RISK on `{ptbl}({pcol_str})`: Tables {ch_str} are all `N:1` detail tables of `{ptbl}`. "
                    f"Unless External Knowledge explicitly specifies a direct join formula, pre-aggregate each detail table to `{pcol_str}` grain (or use `COUNT(DISTINCT ...)`) so sums/counts do not multiply.",
                )
            )

    con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    denorm_measure_warnings: list[tuple[set[str], str]] = []
    intra_fd_notes: list[tuple[set[str], str]] = []
    non_unique_warnings: list[tuple[set[str], str]] = []
    alt_single_uks: dict[str, list[str]] = defaultdict(list)
    quasi_single_uks: dict[str, list[tuple[str, int, int]]] = defaultdict(list)
    val_sketches: dict[tuple[str, str], tuple[int, set]] = {}
    try:
        col_owners: dict[str, list[str]] = defaultdict(list)
        for t, cs in table_cols.items():
            for c in cs:
                cl = c.lower()
                if cl.endswith(_ID_SUFFIXES) or cl in ("country", "code", "year", "region", "product", "product_name"):
                    col_owners[cl].append(t)

        for t in sorted(table_cols):
            n_rows = table_rows.get(t, 0)
            if n_rows < 4:
                continue
            qt = '"' + t.replace('"', '""') + '"'
            known_single_uks = {uk[0].lower() for uk in wg_keys.get(t, []) if len(uk) == 1}
            if len(declared_pks.get(t, [])) == 1:
                known_single_uks.add(declared_pks[t][0].lower())

            cols = table_cols[t]
            if n_rows <= 250_000 and len(cols) <= 45:
                cstats: dict[str, tuple[int, int]] = {}
                for c in cols:
                    qc = '"' + c.replace('"', '""') + '"'
                    nn, nd = con.execute(f"SELECT COUNT({qc}), COUNT(DISTINCT {qc}) FROM {qt}").fetchone()
                    cstats[c] = (nn, nd)
                    cl = c.lower()
                    ctype = col_types.get((t, c), "")
                    is_float = any(x in ctype for x in ("REAL", "FLOA", "DOUB", "DEC"))
                    has_mword = bool((_toks(cl) & _MEASURE_WORDS) or cl in _MEASURE_WORDS)
                    if nd == n_rows and nn == n_rows and not is_float and not has_mword:
                        known_single_uks.add(cl)
                        if [c] not in wg_keys.get(t, []) and declared_pks.get(t) != [c]:
                            alt_single_uks[t].append(c)
                    elif (
                        nn >= 50
                        and nd >= 45
                        and (nd / max(nn, 1)) >= 0.96
                        and not is_float
                        and not has_mword
                        and (cl.endswith(_ID_SUFFIXES) or "room" in cl or "name" in cl)
                    ):
                        quasi_single_uks[t].append((c, nn, nd))

                cand_measures: list[str] = []
                cand_keys: list[str] = []
                for c in cols:
                    cl = c.lower()
                    nn, nd = cstats[c]
                    ctype = col_types.get((t, c), "")
                    is_float = any(x in ctype for x in ("REAL", "FLOA", "DOUB", "DEC"))
                    has_mword = bool((_toks(cl) & _MEASURE_WORDS) or cl in _MEASURE_WORDS)
                    if cl in known_single_uks:
                        continue
                    if (is_float or has_mword) and not cl.endswith(("id", "_id", "_key", "_code", "_date", "_week", "quarter")):
                        if nd >= 2 and nn >= 4:
                            cand_measures.append(c)
                    elif not is_float and 2 <= nd <= min(int(n_rows * 0.85), 25000) and nn >= int(n_rows * 0.5):
                        cand_keys.append(c)

                for mcol in cand_measures[:8]:
                    qm = '"' + mcol.replace('"', '""') + '"'
                    mnn, mnd = cstats[mcol]
                    best_k = None
                    for kcol in sorted(cand_keys, key=lambda x: (cstats[x][1], 0 if x.lower().endswith(_ID_SUFFIXES) else 1)):
                        kn, kd = cstats[kcol]
                        if kd < 3 or kd > int(mnn * 0.8) or kd < mnd:
                            continue
                        qk = '"' + kcol.replace('"', '""') + '"'
                        viol = con.execute(
                            f"SELECT 1 FROM {qt} WHERE {qk} IS NOT NULL AND {qm} IS NOT NULL GROUP BY {qk} HAVING COUNT(DISTINCT {qm}) > 1 LIMIT 1"
                        ).fetchone()
                        if viol is None:
                            best_k = kcol
                            break
                    if best_k is not None:
                        _, kd = cstats[best_k]
                        rep = round(n_rows / max(kd, 1), 2)
                        denorm_measure_warnings.append(
                            (
                                {t},
                                f"WITHIN-TABLE FAN TRAP in `{t}`: Measure `{t}.{mcol}` is stored once per `{best_k}` (`{best_k} -> {mcol}` holds 100%, "
                                f"{kd} distinct `{best_k}` across {n_rows} rows = {rep}x avg repetition)! `{mcol}` is a `{best_k}`-level measure, NOT a row-level measure — "
                                f"deduplicate `{mcol}` per `{best_k}` (e.g. `SELECT {best_k}, MAX({mcol}) ... GROUP BY {best_k}`) before `SUM`/`AVG`!",
                            )
                        )

                if len(cand_keys) >= 2 and len(cols) <= 18:
                    dim_cols = [
                        c for c in cand_keys
                        if cstats[c][1] <= 2000
                        and not (
                            "INT" in col_types.get((t, c), "")
                            and not c.lower().endswith(_ID_SUFFIXES)
                            and c.lower() not in ("year", "quarter", "month", "grade", "tier", "level", "rank", "status", "type", "category")
                        )
                    ][:10]
                    for idx1 in range(len(dim_cols)):
                        k1 = dim_cols[idx1]
                        _, d1 = cstats[k1]
                        qk1 = '"' + k1.replace('"', '""') + '"'
                        for idx2 in range(idx1 + 1, len(dim_cols)):
                            k2 = dim_cols[idx2]
                            _, d2 = cstats[k2]
                            qk2 = '"' + k2.replace('"', '""') + '"'
                            m12 = con.execute(
                                f"SELECT COUNT(*) FROM (SELECT {qk1} FROM {qt} WHERE {qk1} IS NOT NULL AND {qk2} IS NOT NULL GROUP BY {qk1} HAVING COUNT(DISTINCT {qk2}) > 1)"
                            ).fetchone()[0]
                            m21 = con.execute(
                                f"SELECT COUNT(*) FROM (SELECT {qk2} FROM {qt} WHERE {qk1} IS NOT NULL AND {qk2} IS NOT NULL GROUP BY {qk2} HAVING COUNT(DISTINCT {qk1}) > 1)"
                            ).fetchone()[0]
                            if m12 == 0 and m21 > 0:
                                intra_fd_notes.append(({t}, f"`{t}.{k1} -> {k2}` (exact N:1 hierarchy: each `{k1}` belongs to 1 `{k2}`)."))
                            elif m21 == 0 and m12 > 0:
                                intra_fd_notes.append(({t}, f"`{t}.{k2} -> {k1}` (exact N:1 hierarchy: each `{k2}` belongs to 1 `{k1}`)."))
                            elif m12 > 0 and m21 > 0 and max(d1, d2) >= 8 and not ("date" in k1.lower() or "date" in k2.lower() or "week" in k1.lower() or "week" in k2.lower()):
                                finer, df, mf, coarser, dc = (k1, d1, m12, k2, d2) if d1 >= d2 else (k2, d2, m21, k1, d1)
                                intra_fd_notes.append(
                                    (
                                        {t},
                                        f"M:N DIMENSION SPLIT in `{t}`: `{finer}` <-> `{coarser}` is MANY-TO-MANY ({mf} of {df} `{finer}` values appear under multiple `{coarser}` values)! "
                                        f"Attaching `{coarser}` to a `{finer}`-level query or grouping by `({coarser}, {finer})` repeats multi-`{coarser}` `{finer}` entities!",
                                    )
                                )
                        if d1 >= 5:
                            for acol in cols:
                                if acol == k1:
                                    continue
                                ann, andist = cstats[acol]
                                if 0 < ann < n_rows and andist <= d1:
                                    qa = '"' + acol.replace('"', '""') + '"'
                                    nsplit = con.execute(
                                        f"SELECT COUNT(*) FROM (SELECT {qk1} FROM {qt} WHERE {qk1} IS NOT NULL GROUP BY {qk1} HAVING SUM({qa} IS NULL) > 0 AND SUM({qa} IS NOT NULL) > 0)"
                                    ).fetchone()[0]
                                    if nsplit > 0:
                                        intra_fd_notes.append(
                                            (
                                                {t},
                                                f"NULL-SPLIT TRAP in `{t}`: {nsplit} `{k1}` entities have BOTH non-NULL and NULL `{acol}` across their rows! "
                                                f"`GROUP BY {k1}, {acol}` splits a single `{k1}` entity into two rows — resolve `{acol}` at `{k1}` grain (`MAX({acol})` per `{k1}`) first!",
                                            )
                                        )

            for c in cols:
                cl = c.lower()
                if cl in known_single_uks:
                    continue
                if len(col_owners.get(cl, ())) >= 2 or "unique" in cl:
                    qc = '"' + c.replace('"', '""') + '"'
                    nn, ndist = con.execute(f"SELECT COUNT({qc}), COUNT(DISTINCT {qc}) FROM {qt} WHERE {qc} IS NOT NULL").fetchone()
                    if 0 < ndist < nn and nn >= 10 and (nn / max(ndist, 1)) >= 1.15:
                        ratio = round(nn / ndist, 2)
                        non_unique_warnings.append(
                            (
                                {t},
                                f"`{t}.{c}` is NOT unique ({nn} non-null rows across {ndist} distinct values, {ratio}x avg repeats/value) — check duplicates before joining on `{c}`.",
                            )
                        )

    finally:
        con.close()
    return pkg, sampled, safe_to_orig


def _build_worker(bench: str, db_name: str, pkg_dir: Path, sampled_json: str, build_dir: Path, base_url: str) -> None:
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

    m2_tag = tuple(sorted((k, v) for k, v in os.environ.items() if k.startswith("WG_M2"))) if os.environ.get("WG_M2") == "1" else ()
    neural_tag = (
        os.environ.get("WG_NEURAL", "0"),
        os.environ.get("WG_EMBED_MODEL", ""),
        os.environ.get("WG_RERANK_MODEL", ""),
        *(("d2",) if decision_on else ()),
        *m2_tag,
    )
    sig = fingerprint(f"fanout_v14_{bench}", db_name, "wg_27b_auto", registry.manifest_hash, neural_tag)
    marker = build_dir / "build.json"
    if marker.is_file():
        info = json.loads(marker.read_bytes())
        if info.get("signature") == sig and not info.get("degraded"):
            _verify(build_dir, info)
            print("wg_27b_auto", bench, db_name, "resume", info["snapshot_id"], flush=True)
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
        unit=f"{bench}/{db_name}",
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
    print("wg_27b_auto", bench, db_name, snap.stage, round(info["seconds"], 2), "s", usage["calls"], "calls", flush=True)


def _is_spurious_measure_join(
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
    dst_toks = _toks(dst_tbl) | _toks(dc)
    if (sc_toks & _MEASURE_WORDS) or sc in _MEASURE_WORDS:
        return True
    has_id_cue = sc.endswith(_ID_SUFFIXES) or ("id" in sc_toks) or bool((sc_toks - _GENERIC_TOKS) & (dst_toks - _GENERIC_TOKS))
    if dc in ("id", f"{dst_tbl.lower()}id", f"{dst_tbl.lower()}_id") and not has_id_cue:
        return True
    return False


def _extract_grain_fanout_card(contract_path: Path, sqlite_path: Path, safe_to_orig: dict[str, str]) -> dict:
    """Task-blind extraction of verified table grains, embedded intra-table measure/hierarchy FDs, FK joins, and fan-out traps."""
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

    con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    declared_pks: dict[str, list[str]] = {}
    declared_fks: set[tuple[str, tuple[str, ...], str, tuple[str, ...]]] = set()
    table_rows: dict[str, int] = {}
    table_cols: dict[str, list[str]] = {}
    col_types: dict[tuple[str, str], str] = {}
    try:
        tbls = [
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
        ]
        for t in tbls:
            qt = '"' + t.replace('"', '""') + '"'
            table_rows[t] = con.execute(f"SELECT COUNT(*) FROM {qt}").fetchone()[0]
            tinfo = con.execute(f"PRAGMA table_info({qt})").fetchall()
            table_cols[t] = [r[1] for r in tinfo]
            for r in tinfo:
                col_types[(t, r[1])] = (r[2] or "").upper()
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
                if _is_spurious_measure_join(ltbl, lcols, rtbl, rcols, declared_fks):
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

    by_target: dict[tuple[str, tuple[str, ...]], list[tuple[str, list[str]]]] = defaultdict(list)
    for j in joins:
        if j["cardinality"] in ("N:1", "M:N"):
            by_target[(j["to_table"], tuple(j["to_cols"]))].append((j["from_table"], j["from_cols"]))

    chasm_warnings: list[tuple[set[str], str]] = []
    for (ptbl, pcols), children in sorted(by_target.items()):
        distinct_children = sorted({c[0] for c in children if c[0] != ptbl})
        if len(distinct_children) >= 2:
            pcol_str = ", ".join(pcols)
            ch_str = ", ".join(f"`{c}`" for c in distinct_children[:6])
            tset = {ptbl, *distinct_children[:6]}
            chasm_warnings.append(
                (
                    tset,
                    f"CHASM / FAN-OUT RISK on `{ptbl}({pcol_str})`: Tables {ch_str} are all `N:1` detail tables of `{ptbl}`. "
                    f"Unless External Knowledge explicitly specifies a direct join formula, pre-aggregate each detail table to `{pcol_str}` grain (or use `COUNT(DISTINCT ...)`) so sums/counts do not multiply.",
                )
            )

    con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    denorm_measure_warnings: list[tuple[set[str], str]] = []
    intra_fd_notes: list[tuple[set[str], str]] = []
    non_unique_warnings: list[tuple[set[str], str]] = []
    alt_single_uks: dict[str, list[str]] = defaultdict(list)
    quasi_single_uks: dict[str, list[tuple[str, int, int]]] = defaultdict(list)
    val_sketches: dict[tuple[str, str], tuple[int, set]] = {}
    try:
        col_owners: dict[str, list[str]] = defaultdict(list)
        for t, cs in table_cols.items():
            for c in cs:
                cl = c.lower()
                if cl.endswith(_ID_SUFFIXES) or cl in ("country", "code", "year", "region", "product", "product_name"):
                    col_owners[cl].append(t)

        for t in sorted(table_cols):
            n_rows = table_rows.get(t, 0)
            if n_rows < 4:
                continue
            qt = '"' + t.replace('"', '""') + '"'
            known_single_uks = {uk[0].lower() for uk in wg_keys.get(t, []) if len(uk) == 1}
            if len(declared_pks.get(t, [])) == 1:
                known_single_uks.add(declared_pks[t][0].lower())

            cols = table_cols[t]
            if n_rows <= 250_000 and len(cols) <= 45:
                cstats: dict[str, tuple[int, int]] = {}
                for c in cols:
                    qc = '"' + c.replace('"', '""') + '"'
                    nn, nd = con.execute(f"SELECT COUNT({qc}), COUNT(DISTINCT {qc}) FROM {qt}").fetchone()
                    cstats[c] = (nn, nd)
                    cl = c.lower()
                    ctype = col_types.get((t, c), "")
                    is_float = any(x in ctype for x in ("REAL", "FLOA", "DOUB", "DEC"))
                    has_mword = bool((_toks(cl) & _MEASURE_WORDS) or cl in _MEASURE_WORDS)
                    if nd == n_rows and nn == n_rows and not is_float and not has_mword:
                        known_single_uks.add(cl)
                        if [c] not in wg_keys.get(t, []) and declared_pks.get(t) != [c]:
                            alt_single_uks[t].append(c)
                    elif (
                        nn >= 50
                        and nd >= 45
                        and (nd / max(nn, 1)) >= 0.96
                        and not is_float
                        and not has_mword
                        and (cl.endswith(_ID_SUFFIXES) or "room" in cl or "name" in cl)
                    ):
                        quasi_single_uks[t].append((c, nn, nd))

                cand_measures: list[str] = []
                cand_keys: list[str] = []
                for c in cols:
                    cl = c.lower()
                    nn, nd = cstats[c]
                    ctype = col_types.get((t, c), "")
                    is_float = any(x in ctype for x in ("REAL", "FLOA", "DOUB", "DEC"))
                    has_mword = bool((_toks(cl) & _MEASURE_WORDS) or cl in _MEASURE_WORDS)
                    if cl in known_single_uks:
                        continue
                    if (is_float or has_mword) and not cl.endswith(("id", "_id", "_key", "_code", "_date", "_week", "quarter")):
                        if nd >= 2 and nn >= 4:
                            cand_measures.append(c)
                    elif not is_float and 2 <= nd <= min(int(n_rows * 0.85), 25000) and nn >= int(n_rows * 0.5):
                        cand_keys.append(c)

                for mcol in cand_measures[:8]:
                    qm = '"' + mcol.replace('"', '""') + '"'
                    mnn, mnd = cstats[mcol]
                    best_k = None
                    for kcol in sorted(cand_keys, key=lambda x: (cstats[x][1], 0 if x.lower().endswith(_ID_SUFFIXES) else 1)):
                        kn, kd = cstats[kcol]
                        if kd < 3 or kd > int(mnn * 0.8) or kd < mnd:
                            continue
                        qk = '"' + kcol.replace('"', '""') + '"'
                        viol = con.execute(
                            f"SELECT 1 FROM {qt} WHERE {qk} IS NOT NULL AND {qm} IS NOT NULL GROUP BY {qk} HAVING COUNT(DISTINCT {qm}) > 1 LIMIT 1"
                        ).fetchone()
                        if viol is None:
                            best_k = kcol
                            break
                    if best_k is not None:
                        _, kd = cstats[best_k]
                        rep = round(n_rows / max(kd, 1), 2)
                        denorm_measure_warnings.append(
                            (
                                {t},
                                f"WITHIN-TABLE FAN TRAP in `{t}`: Measure `{t}.{mcol}` is stored once per `{best_k}` (`{best_k} -> {mcol}` holds 100%, "
                                f"{kd} distinct `{best_k}` across {n_rows} rows = {rep}x avg repetition)! `{mcol}` is a `{best_k}`-level measure, NOT a row-level measure — "
                                f"deduplicate `{mcol}` per `{best_k}` (e.g. `SELECT {best_k}, MAX({mcol}) ... GROUP BY {best_k}`) before `SUM`/`AVG`!",
                            )
                        )

                if len(cand_keys) >= 2 and len(cols) <= 18:
                    dim_cols = [
                        c for c in cand_keys
                        if cstats[c][1] <= 2000
                        and not (
                            "INT" in col_types.get((t, c), "")
                            and not c.lower().endswith(_ID_SUFFIXES)
                            and c.lower() not in ("year", "quarter", "month", "grade", "tier", "level", "rank", "status", "type", "category")
                        )
                    ][:10]
                    for idx1 in range(len(dim_cols)):
                        k1 = dim_cols[idx1]
                        _, d1 = cstats[k1]
                        qk1 = '"' + k1.replace('"', '""') + '"'
                        for idx2 in range(idx1 + 1, len(dim_cols)):
                            k2 = dim_cols[idx2]
                            _, d2 = cstats[k2]
                            qk2 = '"' + k2.replace('"', '""') + '"'
                            m12 = con.execute(
                                f"SELECT COUNT(*) FROM (SELECT {qk1} FROM {qt} WHERE {qk1} IS NOT NULL AND {qk2} IS NOT NULL GROUP BY {qk1} HAVING COUNT(DISTINCT {qk2}) > 1)"
                            ).fetchone()[0]
                            m21 = con.execute(
                                f"SELECT COUNT(*) FROM (SELECT {qk2} FROM {qt} WHERE {qk1} IS NOT NULL AND {qk2} IS NOT NULL GROUP BY {qk2} HAVING COUNT(DISTINCT {qk1}) > 1)"
                            ).fetchone()[0]
                            if m12 == 0 and m21 > 0:
                                intra_fd_notes.append(({t}, f"`{t}.{k1} -> {k2}` (exact N:1 hierarchy: each `{k1}` belongs to 1 `{k2}`)."))
                            elif m21 == 0 and m12 > 0:
                                intra_fd_notes.append(({t}, f"`{t}.{k2} -> {k1}` (exact N:1 hierarchy: each `{k2}` belongs to 1 `{k1}`)."))
                            elif m12 > 0 and m21 > 0 and max(d1, d2) >= 8 and not ("date" in k1.lower() or "date" in k2.lower() or "week" in k1.lower() or "week" in k2.lower()):
                                finer, df, mf, coarser, dc = (k1, d1, m12, k2, d2) if d1 >= d2 else (k2, d2, m21, k1, d1)
                                intra_fd_notes.append(
                                    (
                                        {t},
                                        f"M:N DIMENSION SPLIT in `{t}`: `{finer}` <-> `{coarser}` is MANY-TO-MANY ({mf} of {df} `{finer}` values appear under multiple `{coarser}` values)! "
                                        f"Attaching `{coarser}` to a `{finer}`-level query or grouping by `({coarser}, {finer})` repeats multi-`{coarser}` `{finer}` entities!",
                                    )
                                )
                        if d1 >= 5:
                            for acol in cols:
                                if acol == k1:
                                    continue
                                ann, andist = cstats[acol]
                                if 0 < ann < n_rows and andist <= d1:
                                    qa = '"' + acol.replace('"', '""') + '"'
                                    nsplit = con.execute(
                                        f"SELECT COUNT(*) FROM (SELECT {qk1} FROM {qt} WHERE {qk1} IS NOT NULL GROUP BY {qk1} HAVING SUM({qa} IS NULL) > 0 AND SUM({qa} IS NOT NULL) > 0)"
                                    ).fetchone()[0]
                                    if nsplit > 0:
                                        intra_fd_notes.append(
                                            (
                                                {t},
                                                f"NULL-SPLIT TRAP in `{t}`: {nsplit} `{k1}` entities have BOTH non-NULL and NULL `{acol}` across their rows! "
                                                f"`GROUP BY {k1}, {acol}` splits a single `{k1}` entity into two rows — resolve `{acol}` at `{k1}` grain (`MAX({acol})` per `{k1}`) first!",
                                            )
                                        )

            for c in cols:
                cl = c.lower()
                if cl in known_single_uks:
                    continue
                if len(col_owners.get(cl, ())) >= 2 or "unique" in cl:
                    qc = '"' + c.replace('"', '""') + '"'
                    nn, ndist = con.execute(f"SELECT COUNT({qc}), COUNT(DISTINCT {qc}) FROM {qt} WHERE {qc} IS NOT NULL").fetchone()
                    if 0 < ndist < nn and nn >= 10 and (nn / max(ndist, 1)) >= 1.15:
                        ratio = round(nn / ndist, 2)
                        non_unique_warnings.append(
                            (
                                {t},
                                f"`{t}.{c}` is NOT unique ({nn} non-null rows across {ndist} distinct values, {ratio}x avg repeats/value) — check duplicates before joining on `{c}`.",
                            )
                        )

        if len(table_cols) >= 15 and len(declared_fks) == 0 and val_sketches:
            target_uk_cols: list[tuple[str, str, bool]] = []
            for t in sorted(table_cols):
                t_uks = set()
                for k in declared_pks.get(t, []):
                    if len(declared_pks[t]) == 1:
                        t_uks.add(k)
                for uk in wg_keys.get(t, []):
                    if len(uk) == 1:
                        t_uks.add(uk[0])
                for c in alt_single_uks.get(t, []):
                    t_uks.add(c)
                for c in sorted(t_uks):
                    if (t, c) in val_sketches and val_sketches[(t, c)][0] >= 15:
                        target_uk_cols.append((t, c, True))
                for c, nn_q, nd_q in quasi_single_uks.get(t, []):
                    if (t, c) in val_sketches and nd_q >= 45:
                        target_uk_cols.append((t, c, False))

            for (ft, fc), (f_nd, f_vals) in sorted(val_sketches.items()):
                sample_v = next(iter(f_vals))
                is_str_val = isinstance(sample_v, str) and not sample_v.isdigit()
                for tt, tc, is_exact_uk in target_uk_cols:
                    if ft == tt or (ft, (fc,), tt, (tc,)) in seen_joins or (tt, (tc,), ft, (fc,)) in seen_joins:
                        continue
                    t_nd, t_vals = val_sketches[(tt, tc)]
                    tsamp = next(iter(t_vals))
                    if isinstance(sample_v, (int, float)) != isinstance(tsamp, (int, float)):
                        continue
                    inter = len(f_vals & t_vals)
                    if inter == 0:
                        continue
                    cov = inter / max(len(f_vals), 1)
                    same_name = fc.lower() == tc.lower() or (
                        (_toks(fc.lower()) - _GENERIC_TOKS) and (_toks(fc.lower()) - _GENERIC_TOKS) == (_toks(tc.lower()) - _GENERIC_TOKS)
                    )
                    accept = False
                    if same_name and cov >= 0.75 and (inter >= 1 or f_nd <= 5):
                        accept = True
                    elif is_str_val and inter >= 25 and cov >= 0.15:
                        accept = True
                    elif cov >= 0.90 and inter >= 15 and (_toks(fc.lower()) & (_toks(tt.lower()) | _toks(tc.lower()))):
                        accept = True
                    if accept:
                        seen_joins.add((ft, (fc,), tt, (tc,)))
                        card_lbl = "N:1" if is_exact_uk else "N:1 (quasi-UK)"
                        if cov < 0.98:
                            card_lbl += f", partial cov={cov:.2f}"
                        joins.append(
                            {
                                "from_table": ft,
                                "from_cols": [fc],
                                "to_table": tt,
                                "to_cols": [tc],
                                "cardinality": card_lbl,
                                "declared": False,
                            }
                        )
    finally:
        con.close()

    tables_summary = {}
    for t in sorted(table_cols):
        uks = []
        if t in declared_pks:
            uks.append(declared_pks[t])
        for k in wg_keys.get(t, []):
            if k not in uks:
                uks.append(k)
        for c in alt_single_uks.get(t, [])[:2]:
            if [c] not in uks:
                uks.append([c])
        tables_summary[t] = {
            "rows": table_rows.get(t, 0),
            "unique_keys": uks,
            "quasi_uks": [f"{c} ({nd}/{nn} distinct)" for c, nn, nd in quasi_single_uks.get(t, [])[:2]],
            "cols": table_cols[t],
            "entity_label": wg_labels.get(t, ""),
        }

    uk_col_set: dict[str, set[str]] = {
        t: {k[0].lower() for k in info["unique_keys"] if len(k) == 1}
        | {q.split(" ")[0].lower() for q in info.get("quasi_uks", [])}
        for t, info in tables_summary.items()
    }
    is_large_dw = len(tables_summary) > 15
    by_pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for j in joins:
        pkey = tuple(sorted((j["from_table"], j["to_table"]))) if is_large_dw else (j["from_table"], j["to_table"])
        by_pair[pkey].append(j)
    dedup_joins: list[dict] = []
    keep_cap = 1 if is_large_dw else 2
    for pair_key, jlist in by_pair.items():
        jlist.sort(
            key=lambda j: (
                0 if j["declared"] else 1,
                0 if ("N:1" in j["cardinality"]) else 1,
                0 if (len(j["to_cols"]) == 1 and j["to_cols"][0].lower() in uk_col_set.get(j["to_table"], set())) else 1,
                0 if j["from_cols"] == j["to_cols"] else 1,
                len(j["from_cols"]),
            )
        )
        dedup_joins.extend(jlist[:keep_cap])

    return {
        "tables": tables_summary,
        "joins": dedup_joins,
        "bridges": bridges,
        "denorm_measure_warnings": denorm_measure_warnings,
        "intra_fd_notes": intra_fd_notes,
        "chasm_warnings": chasm_warnings,
        "non_unique_warnings": non_unique_warnings,
    }


def _format_semantic_card(card: dict, question: str, evidence: str) -> str:
    q_text = (question + " " + evidence[:2500]).lower()
    q_toks = _toks(q_text) - {"table", "list", "show", "find", "what", "which", "many", "each", "total", "number", "name", "names", "from", "with"}
    wants_hist = any(w in q_text for w in ("hist", "historical", "snapshot", "load_date", "fiscal_period"))

    def _tbl_relevance(t: str) -> int:
        info = card["tables"][t]
        if info["rows"] == 0 and len(card["tables"]) > 15:
            return -50
        tl = t.lower()
        sc = 8 if tl in q_text else 0
        sc += 2 * len((_toks(tl) - _GENERIC_TOKS) & q_toks)
        cols = info.get("cols") or []
        col_hits = 0
        for c in cols:
            cl = c.lower()
            if len(cl) >= 4 and cl in q_text:
                col_hits += 3
            elif (_toks(cl) - _GENERIC_TOKS) & q_toks:
                col_hits += 1
        sc += min(col_hits, 10)
        if ("_hist" in tl or tl.endswith("hist")) and not wants_hist and tl not in q_text:
            sc -= 5
        return sc

    rel_scores = {t: _tbl_relevance(t) for t in card["tables"]}
    ranked_tbls = sorted(card["tables"], key=lambda t: (-rel_scores[t], t))
    seed_tbls = {t for t in ranked_tbls[:10] if rel_scores[t] > 0} or set(ranked_tbls[:10])

    adj: dict[str, set[str]] = defaultdict(set)
    for j in card["joins"]:
        if card["tables"].get(j["from_table"], {}).get("rows", 1) > 0 and card["tables"].get(j["to_table"], {}).get("rows", 1) > 0:
            adj[j["from_table"]].add(j["to_table"])
            adj[j["to_table"]].add(j["from_table"])
    bridge_keep: set[str] = set()
    for mid, nbrs in adj.items():
        if len(nbrs & seed_tbls) >= 2:
            bridge_keep.add(mid)
    focus_tbls = seed_tbls | bridge_keep

    lines = ["## WitnessGraph Data-Witnessed Grain, Join & Fan-Out Contract"]

    shown_tbls = sorted(
        [t for t in card["tables"] if card["tables"][t]["rows"] > 0 or len(card["tables"]) <= 15],
        key=lambda t: (0 if t in focus_tbls else 1, -rel_scores[t], t),
    )[:22]
    t_lines = []
    for t in shown_tbls:
        info = card["tables"][t]
        uks = info["unique_keys"]
        quks = info.get("quasi_uks") or []
        if uks:
            uk_str = "; ".join("(" + ", ".join(k) + ")" for k in uks[:3])
            gtype = "Composite Grain" if len(uks[0]) > 1 else "Unique Key"
            t_lines.append(f"- `{t}` ({info['rows']} rows): {gtype} = `{uk_str}`")
        elif quks:
            t_lines.append(f"- `{t}` ({info['rows']} rows): Quasi-Unique Key = `{', '.join(quks)}` (check occasional duplicate rows)")
        else:
            t_lines.append(f"- `{t}` ({info['rows']} rows): NO single/composite unique key verified (rows may repeat entities)")
    if t_lines:
        lines.append("### 1. Verified Table Grains & Unique Keys\n" + "\n".join(t_lines))

    def _join_score(j: dict) -> tuple[int, int, int, str, str]:
        ft, tt = j["from_table"], j["to_table"]
        if len(card["tables"]) > 15 and (card["tables"].get(ft, {}).get("rows", 1) == 0 or card["tables"].get(tt, {}).get("rows", 1) == 0):
            return (2, 0, 0, ft, tt)
        both_focus = 1 if (ft in focus_tbls and tt in focus_tbls) else 0
        any_focus = 1 if (ft in focus_tbls or tt in focus_tbls) else 0
        non_hom = 1 if j["from_cols"] != j["to_cols"] else 0
        return (-both_focus, -(rel_scores.get(ft, 0) + rel_scores.get(tt, 0) + 3 * non_hom), -any_focus, ft, tt)

    j_lines = []
    for j in sorted(card["joins"], key=_join_score)[:26]:
        ft, tt = j["from_table"], j["to_table"]
        if len(card["tables"]) > 15 and (card["tables"].get(ft, {}).get("rows", 1) == 0 or card["tables"].get(tt, {}).get("rows", 1) == 0):
            continue
        fc = ", ".join(j["from_cols"])
        tc = ", ".join(j["to_cols"])
        j_lines.append(f"- `{ft}({fc})` -> `{tt}({tc})` [{j['cardinality']}]")
    for b in card["bridges"]:
        if b["connects"][0] != b["connects"][1] and (len(card["tables"]) <= 15 or ({b["bridge_table"], *b["connects"]} & focus_tbls)):
            j_lines.append(f"- Bridge Table `{b['bridge_table']}` connects `{b['connects'][0]}` <-> `{b['connects'][1]}` [M:N]")
    if j_lines:
        lines.append("### 2. Verified Cross-Table Join Paths\n" + "\n".join(j_lines[:28]))

    def _warn_key(item: tuple[set[str], str]) -> tuple[int, int]:
        tset, _ = item
        hit_focus = len(tset & focus_tbls)
        max_rel = max((rel_scores.get(t, 0) for t in tset), default=0)
        return (-hit_focus, -max_rel)

    per_tbl_cnt: dict[str, int] = defaultdict(int)
    intra_picked: list[str] = []
    cap_per_tbl = 2 if len(card["tables"]) > 15 else 12
    for tset, w in sorted(card["denorm_measure_warnings"], key=_warn_key) + sorted(card["intra_fd_notes"], key=_warn_key):
        if len(card["tables"]) > 15 and not ((tset & focus_tbls) or max((rel_scores.get(t, 0) for t in tset), default=0) > 0):
            continue
        t0 = next(iter(tset)) if tset else ""
        if per_tbl_cnt[t0] >= cap_per_tbl:
            continue
        per_tbl_cnt[t0] += 1
        intra_picked.append(w)
        if len(intra_picked) >= (8 if len(card["tables"]) > 15 else 14):
            break
    if intra_picked:
        lines.append("### 3. Within-Table Measure Grain, Hierarchy FDs & M:N / NULL-Split Traps\n" + "\n".join(f"- {w}" for w in intra_picked))

    chasm_sorted = sorted(card["chasm_warnings"], key=_warn_key)
    non_uk_sorted = sorted(card["non_unique_warnings"], key=_warn_key)
    if len(card["tables"]) > 15:
        chasm_sorted = [x for x in chasm_sorted if x[0] & focus_tbls]
        non_uk_sorted = [x for x in non_uk_sorted if x[0] & focus_tbls]
    warns = [w for _, w in chasm_sorted[:5]] + [w for _, w in non_uk_sorted[:5]]
    if warns:
        lines.append("### 4. Multi-Table Chasm & Duplicate-Key Fan-Out Warnings\n" + "\n".join(f"- {w}" for w in warns))

    return "\n\n".join(lines)[:6200]


def _schema_briefing(sqlite_path: Path, question: str = "", evidence: str = "") -> str:
    q_text = (question + " " + evidence).lower()
    q_toks = _toks(q_text) - {"table", "list", "show", "find", "what", "which", "many", "each", "total", "number", "name", "names", "from", "with"}
    wants_hist = any(w in q_text for w in ("hist", "historical", "snapshot", "load_date", "fiscal_period"))
    con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    table_blocks = []
    try:
        rows = con.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        n_tbls = len(rows)
        for tname, ddl in rows:
            q_name = '"' + tname.replace('"', '""') + '"'
            cnt = con.execute(f"SELECT COUNT(*) FROM {q_name}").fetchone()[0]
            cur = con.execute(f"SELECT * FROM {q_name} LIMIT 2")
            cols = [d[0] for d in (cur.description or ())]
            samp = cur.fetchall()
            samp_txt = "; ".join(
                ", ".join(f"{c}={repr(v)[:48]}" for c, v in zip(cols[:12], r[:12])) for r in samp
            )
            tl = tname.lower()
            if cnt == 0 and n_tbls > 24:
                hit = -50
            else:
                hit = 8 if tl in q_text else 0
                hit += 2 * len((_toks(tl) - _GENERIC_TOKS) & q_toks)
                for c in cols[:30]:
                    cl = c.lower()
                    if len(cl) >= 4 and cl in q_text:
                        hit += 3
                    elif (_toks(cl) - _GENERIC_TOKS) & q_toks:
                        hit += 1
                if ("_hist" in tl or tl.endswith("hist")) and not wants_hist and tl not in q_text:
                    hit -= 5
            blk = f"-- Table `{tname}` (rows={cnt})\n{(ddl or '').strip()};\n-- Sample: {samp_txt}"
            col_preview = ", ".join(cols[:16]) + (f", ... (+{len(cols)-16} cols)" if len(cols) > 16 else "")
            compact = f"- `{tname}` (rows={cnt}): {col_preview}"
            table_blocks.append((-hit, tname, blk, compact))
    finally:
        con.close()
    if len(table_blocks) <= 24:
        text = "\n\n".join(b[2] for b in table_blocks)
        return text[:26000]
    table_blocks.sort(key=lambda x: (x[0], x[1]))
    top_list = []
    used_chars = 0
    for item in table_blocks:
        if len(top_list) < 20 and (used_chars + len(item[2]) <= 18000 or not top_list):
            top_list.append(item)
            used_chars += len(item[2]) + 2
    top_names = {x[1] for x in top_list}
    top_ddl = "\n\n".join(b[2] for b in top_list)
    rest_blocks = [b for b in table_blocks if b[1] not in top_names]
    rest_dir = "\n".join(b[3] for b in sorted(rest_blocks, key=lambda x: x[1]))
    return f"{top_ddl}\n\n### Compact Directory of All Remaining {len(rest_blocks)} Tables (inspect full DDL via `PRAGMA table_info(...)` in `run_sql` if needed)\n{rest_dir}"


_TOOL_RUN_SQL = {
    "type": "function",
    "function": {
        "name": "run_sql",
        "description": "Execute a read-only SQLite query (`SELECT`, `WITH`, `PRAGMA`) on the database to inspect rows, distinct keys, join fan-out, and intermediate results.",
        "parameters": {
            "type": "object",
            "properties": {"sql": {"type": "string", "description": "Read-only SQLite statement"}},
            "required": ["sql"],
        },
    },
}

_TOOL_SUBMIT_SQL = {
    "type": "function",
    "function": {
        "name": "submit_sql",
        "description": "Submit the final verified standalone SQLite SELECT query that answers the user's question.",
        "parameters": {
            "type": "object",
            "properties": {"sql": {"type": "string", "description": "Final standalone SQLite query"}},
            "required": ["sql"],
        },
    },
}


def _exec_readonly_sql(sqlite_path: Path, sql: str) -> tuple[bool, str]:
    con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True, timeout=20.0)
    try:
        cur = con.cursor()
        cur.execute(sql)
        cols = [d[0] for d in (cur.description or ())]
        rows = cur.fetchmany(25)
        payload = {"ok": True, "columns": cols, "rows_preview": [list(r) for r in rows], "n_preview": len(rows)}
        return True, json.dumps(payload, ensure_ascii=False, default=str)[:3800]
    except Exception as exc:
        return False, json.dumps({"ok": False, "error": str(exc)[:600]}, ensure_ascii=False)
    finally:
        con.close()


def _clean_sql_text(s: str) -> str:
    s = s.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:sql|sqlite)?\s*", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\s*```$", "", s)
    return s.strip()


def _is_plausible_select_sql(s: str) -> bool:
    s = _clean_sql_text(s)
    if not s:
        return False
    u = re.sub(r"^(?:--[^\n]*\n|\s+)+", "", s).upper()
    return u.startswith(("SELECT", "WITH", "PRAGMA"))


def _extract_last_sql(text: str, fallback_sql: str = "") -> str:
    blocks = re.findall(r"```(?:sql|sqlite)?\s*(.*?)```", text or "", flags=re.DOTALL | re.IGNORECASE)
    for blk in reversed(blocks):
        cand = _clean_sql_text(blk)
        if _is_plausible_select_sql(cand) and not cand.upper().startswith("PRAGMA"):
            return cand
    if _is_plausible_select_sql(text) and not _clean_sql_text(text).upper().startswith("PRAGMA"):
        return _clean_sql_text(text)
    if _is_plausible_select_sql(fallback_sql):
        return _clean_sql_text(fallback_sql)
    return "SELECT 1;"


def _solve_one_task(
    task: dict,
    arm: str,
    endpoint_url: str,
    wg_card: dict | None,
    max_turns: int = 8,
) -> dict:
    from dabstep_eval.llm import ChatClient

    sqlite_path: Path = task["db_path"]
    evidence = str(task.get("evidence") or "").strip()
    schema_txt = _schema_briefing(sqlite_path, task["question"], evidence)
    ev_block = f"\n\n## External Knowledge / Evidence\n{evidence}" if evidence else ""
    wg_txt = ""
    if arm == "wg_27b_auto" and wg_card is not None:
        wg_txt = "\n\n" + _format_semantic_card(wg_card, task["question"], evidence)

    tools = [_TOOL_RUN_SQL, _TOOL_SUBMIT_SQL]
    sys_prompt = (
        "You are an expert SQLite data analyst.\n"
        "Rules:\n"
        "1. Always test and verify your SQL using `run_sql` on the actual SQLite database before calling `submit_sql`.\n"
        "2. When External Knowledge / Evidence provides an explicit formula, filter, or denominator, follow that exact formula faithfully. "
        "Otherwise, check entity grain and join fan-out carefully: deduplicate coarser-grain header measures before SUM/AVG, "
        "pre-aggregate 1:N detail tables to the shared key (or use `COUNT(DISTINCT key)`) so joins do not inflate sums/counts.\n"
        "3. Return ONLY the exact column(s) requested by the question (never append extra unrequested count/score/sort columns to SELECT), "
        "and check NULL handling and floating-point division (`* 1.0`).\n"
        "4. Submit your final standalone SQLite query (`SELECT ...` or `WITH ... SELECT ...`) via `submit_sql`."
    )
    user_prompt = (
        f"Database: `{task['db_id']}` (SQLite)\n"
        f"Task ID: `{task['id']}`\n\n"
        f"## Question\n{task['question']}"
        f"{ev_block}"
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
            cand = _extract_last_sql(msg.get("content") or "", fallback_sql="")
            if cand != "SELECT 1;":
                ok_flag, _ = _exec_readonly_sql(sqlite_path, cand)
                if ok_flag:
                    final_sql = cand
                    break
            if turn < max_turns - 1:
                messages.append(
                    {"role": "user", "content": "Please test your query with `run_sql` or submit the final verified SQLite query via `submit_sql`."}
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
        "id": task["id"],
        "db_id": task["db_id"],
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


def _score_arm(bench: str, tasks: list[dict], sql_by_id: dict[str, str]) -> dict:
    if str(MISQAL_SRC) not in sys.path:
        sys.path.insert(0, str(MISQAL_SRC))
    try:
        import sqlglot  # noqa: F401
    except ImportError:
        _sg_sp = "/data/workspace/yanmy/SchemaRecovery-section16-20261026/.venv-rosetta-20261102/lib/python3.12/site-packages"
        if _sg_sp not in sys.path:
            sys.path.append(_sg_sp)
    from misqal.harness.bench import score_bird, score_traps

    per_task = {}
    multiset_ok = 0
    set_ok = 0
    trapped_cnt = 0
    trap_eligible = 0
    by_cat: dict[str, list[int]] = defaultdict(list)

    for t in tasks:
        tid = t["id"]
        tobj = t["task_obj"]
        psql = sql_by_id.get(tid, "SELECT 1;")
        if bench == "graintraps":
            sc = score_traps(tobj, psql)
            m_ok = int(bool(sc.get("multiset_ex")))
            s_ok = int(bool(sc.get("set_ex")))
            is_ctrl = tobj.category == "control"
            if not is_ctrl:
                trap_eligible += 1
                if sc.get("outcome") == "trapped":
                    trapped_cnt += 1
            sub_group = "vague" if tid.endswith("-v") else "explicit"
            by_cat[sub_group].append(m_ok)
            by_cat[f"cat:{tobj.category}"].append(m_ok)
        else:
            sc = score_bird(tobj, psql)
            m_ok = int(bool(sc.get("multiset_ex")))
            s_ok = int(bool(sc.get("set_ex")))
            if tobj.category in ("inflated", "fixed_in_release"):
                trap_eligible += 1
                if sc.get("original_set_ex") and not s_ok:
                    trapped_cnt += 1
            if tobj.category:
                by_cat[tobj.category].append(m_ok)
        multiset_ok += m_ok
        set_ok += s_ok
        per_task[tid] = {"multiset_ex": m_ok, "set_ex": s_ok, "raw": sc}

    n = len(tasks)
    return {
        "n": n,
        "multiset_correct": multiset_ok,
        "multiset_acc_pct": round(100.0 * multiset_ok / max(n, 1), 2),
        "set_correct": set_ok,
        "set_acc_pct": round(100.0 * set_ok / max(n, 1), 2),
        "trap_eligible": trap_eligible,
        "trapped_count": trapped_cnt,
        "trapped_rate_pct": round(100.0 * trapped_cnt / max(trap_eligible, 1), 2) if trap_eligible else 0.0,
        "by_subgroup_multiset_pct": {
            k: f"{sum(vs)}/{len(vs)} ({100.0*sum(vs)/len(vs):.1f}%)" for k, vs in sorted(by_cat.items())
        },
        "per_task": per_task,
    }


def main() -> None:
    if sys.prefix != str(BASE / ".venv") and PYTHON.is_file():
        os.execv(PYTHON, [str(PYTHON), "-B", "-m", "wg_experiments.runners.eval_27b_fanout", *sys.argv[1:]])
    if str(BASE) not in sys.path:
        sys.path.insert(0, str(BASE))
    dab_root = Path("/data/workspace/yanmy/decision_eval_20261208")
    if str(dab_root) not in sys.path:
        sys.path.insert(0, str(dab_root))

    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", choices=("graintraps", "bird_fanout", "beaver_dw_real"), required=True)
    ap.add_argument("--worker-db", help="Internal single-DB offline builder")
    ap.add_argument("--worker-pkg", type=Path)
    ap.add_argument("--worker-sampled")
    ap.add_argument("--worker-build-dir", type=Path)
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--arms", nargs="+", choices=("no_graph", "wg_27b_auto"), default=["no_graph", "wg_27b_auto"])
    ap.add_argument("--base-url", default="auto")
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--max-turns", type=int, default=8)
    ap.add_argument("--out-dir", type=Path, default=None)
    args = ap.parse_args()

    if args.worker_db:
        _build_worker(args.bench, args.worker_db, args.worker_pkg, args.worker_sampled, args.worker_build_dir, args.base_url)
        return
    if args.out_dir is None:
        ap.error("--out-dir is required unless --worker-db is set")

    from witnessgraph.induction.client import endpoints
    route = endpoints(args.base_url)
    endpoint_url = route[0].rstrip("/") + "/chat/completions"

    tasks = _load_bench_tasks(args.bench, smoke=args.smoke)
    dbs = sorted({(t["db_id"], t["db_path"]) for t in tasks}, key=lambda x: x[0])
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (BUILDS_ROOT / args.bench).mkdir(parents=True, exist_ok=True)

    print(f"[{args.bench}] Full tasks: {len(tasks)} across {len(dbs)} DBs | arms={args.arms}", flush=True)

    build_infos = []
    wg_cards: dict[str, dict] = {}
    if "wg_27b_auto" in args.arms:
        for db_id, db_path in dbs:
            pkg_dir, sampled, safe_to_orig = _package_sqlite_db(args.bench, db_id, db_path)
            bdir = BUILDS_ROOT / args.bench / db_id
            cmd = [
                str(PYTHON),
                "-B",
                "-m",
                "wg_experiments.runners.eval_27b_fanout",
                "--bench",
                args.bench,
                "--worker-db",
                db_id,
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
            binfo = json.loads((bdir / "build.json").read_bytes())
            snap_out = _verify(bdir, binfo)
            build_infos.append(binfo)
            wg_cards[db_id] = _extract_grain_fanout_card(snap_out / "contract.json", db_path, safe_to_orig)

    rec_file = args.out_dir / "records.jsonl"
    existing = records(rec_file) if rec_file.is_file() else []
    done_map: dict[tuple[str, str], dict] = {(r["arm"], r["id"]): r for r in existing}

    summary: dict = {"bench": args.bench, "n_tasks": len(tasks), "n_dbs": len(dbs)}
    if build_infos:
        summary["wg_build_stats"] = build_stats(build_infos)

    arm_scores: dict[str, dict] = {}
    for arm in args.arms:
        pending = [t for t in tasks if (arm, t["id"]) not in done_map]
        print(f"[{args.bench}:{arm}] {len(tasks)-len(pending)} cached, {len(pending)} pending", flush=True)
        solved_cnt = len(tasks) - len(pending)
        if pending:
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                futs = {
                    pool.submit(_solve_one_task, t, arm, endpoint_url, wg_cards.get(t["db_id"]), args.max_turns): t["id"]
                    for t in pending
                }
                for fut in as_completed(futs):
                    rec = fut.result()
                    with _WRITE_LOCK:
                        append(rec_file, rec)
                        done_map[(arm, rec["id"])] = rec
                        solved_cnt += 1
                        if solved_cnt % 10 == 0 or solved_cnt == len(tasks):
                            print(f"[{args.bench}:{arm}] solved {solved_cnt}/{len(tasks)}", flush=True)

        arm_recs = [done_map[(arm, t["id"])] for t in tasks]
        sql_by_id = {r["id"]: r["sql"] for r in arm_recs}
        sc = _score_arm(args.bench, tasks, sql_by_id)
        sc["total_calls"] = sum(r["usage"]["calls"] for r in arm_recs)
        sc["total_prompt_tokens"] = sum(r["usage"]["prompt_tokens"] for r in arm_recs)
        sc["total_completion_tokens"] = sum(r["usage"]["completion_tokens"] for r in arm_recs)
        sc["mean_elapsed_s"] = round(sum(r["elapsed_s"] for r in arm_recs) / max(len(arm_recs), 1), 2)
        arm_scores[arm] = sc
        summary[arm] = {k: v for k, v in sc.items() if k != "per_task"}
        print(
            f"[{args.bench}:{arm}] OFFICIAL MULTISET-EX: {sc['multiset_correct']}/{sc['n']} = {sc['multiset_acc_pct']}% | "
            f"SET-EX: {sc['set_correct']}/{sc['n']} = {sc['set_acc_pct']}% | TRAPPED: {sc['trapped_count']}/{sc['trap_eligible']} ({sc['trapped_rate_pct']}%)",
            flush=True,
        )

    if "no_graph" in arm_scores and "wg_27b_auto" in arm_scores:
        no_pt = arm_scores["no_graph"]["per_task"]
        wg_pt = arm_scores["wg_27b_auto"]["per_task"]
        for metric_key, label in [("multiset_ex", "multiset"), ("set_ex", "set")]:
            xs = [float(wg_pt[t["id"]][metric_key]) for t in tasks]
            ys = [float(no_pt[t["id"]][metric_key]) for t in tasks]
            p_val = _paired_perm_p(xs, ys)
            wins = [t["id"] for t in tasks if wg_pt[t["id"]][metric_key] > no_pt[t["id"]][metric_key]]
            losses = [t["id"] for t in tasks if wg_pt[t["id"]][metric_key] < no_pt[t["id"]][metric_key]]
            summary[f"paired_{label}"] = {
                "delta_correct": int(sum(xs) - sum(ys)),
                "delta_pct": round(100.0 * (sum(xs) - sum(ys)) / max(len(tasks), 1), 2),
                "p_value_2sided_perm10k": round(p_val, 6),
                "wg_wins": wins,
                "wg_losses": losses,
            }
        print(f"[{args.bench}] PAIRED MULTISET:", json.dumps(summary["paired_multiset"]), flush=True)
        print(f"[{args.bench}] PAIRED SET:", json.dumps(summary["paired_set"]), flush=True)

    save(args.out_dir / "summary.json", summary)


if __name__ == "__main__":
    main()
