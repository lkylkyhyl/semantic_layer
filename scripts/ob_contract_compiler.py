#!/usr/bin/env python3
"""Zero-Leakage Dual-Axis Executable Contract Compiler v3 for OntologyBench.

Fixes all Codex Step-1 adversarial review P0/P1 findings:
  1. Strict root confinement (reject symlinks/paths escaping pinned lake_root & t1_root) +
     DuckDB `SET enable_external_access = false` before evaluating field expressions, grains, joins, and metrics.
  2. Sound typed verification on the ACTUAL declared logical relation:
     - Safe SQL replay (stripping quoted strings/identifiers before safety regex so `"OrderDate - Copy"` works;
       TEMP TABLE materialization so `WITH ... PIVOT (...)` works; 2-pass topological dataset dependency replay).
     - Logical field expression projection (`strptime`, `CAST`, etc.) into logical view `log_{idx}`.
     - NEVER refute a derived SQL/reshaped relation using its raw un-transformed file fallback (marks `unknown`).
     - Typed DuckDB join equality (`INT == DOUBLE`, `DATE == midnight TIMESTAMP`), string ID preservation (`'001' != '1'`),
       BOTH-side cardinality checks (`U` checked on left for 1:M/1:1 and right for M:1/1:1), and
       separation of sparse coverage (`0 < match_rate < 0.10` -> `unknown`) from validity (`zero_match` / `fanout` -> `refuted`).
  3. Complete semantic closure on `hard`, `dual`, and `rand`:
     - Prunes dangling `unique_keys`, `primary_key`, `EOB.grain`, `relationships`, `metrics` (by qualified field refs),
       `concept_mappings`, nested `referent_mappings`, `conditional_mappings`, and `annotations`.
     - Explicit in-compiler `_check_semantic_closure(sm)` assertion.
  4. Constraint-matched dependency-closed `rand` control:
     - Multi-draw feasible subset selection matching per-unit `(datasets, fields, grains, joins, metrics)` quotas,
       protecting sampled metric dependencies BEFORE field pruning, and logging exact `rand_match_delta`.
  5. Deterministic verification cap (`max_datasets_verify=120`, no wall-clock jitter) + faithful upstream `audit_clean` provenance.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import copy
import csv
import fnmatch
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import warnings
from collections import defaultdict
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import yaml

warnings.filterwarnings("ignore")

_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_YAML_DUMPER = getattr(yaml, "CSafeDumper", yaml.SafeDumper)


def fast_yaml_load(text: str) -> dict:
    return yaml.load(text, Loader=_YAML_LOADER) or {}


def fast_yaml_dump(doc: dict) -> str:
    return yaml.dump(doc, Dumper=_YAML_DUMPER, sort_keys=False, allow_unicode=True, width=120)


CARD_MAP = {
    "many_to_one": ("N", "U"),
    "one_to_many": ("U", "N"),
    "one_to_one": ("U", "U"),
    "many_to_many": ("N", "N"),
}
WHERE_RE = re.compile(r"\bWHERE\b", re.I)
IDENT_RE = re.compile(
    r'^(?:(?:"[^"]+"|`[^`]+`|[A-Za-z_]\w*)\.)?(?:"([^"]+)"|`([^`]+)`|\[([^\]]+)\]|([A-Za-z_][\w #/%-]*))$'
)
# Checked ONLY AFTER stripping single-quoted literals & double-quoted identifiers (so "OrderDate - Copy" is allowed!)
UNSAFE_SQL_KEYWORDS_RE = re.compile(
    r"(;|--|\b(?:ATTACH|DETACH|COPY|INSTALL|LOAD|PRAGMA|SET|CREATE|DROP|ALTER|INSERT|UPDATE|DELETE|EXPORT|IMPORT|CALL)\b)",
    re.I,
)
UNSAFE_SQL_URI_RE = re.compile(r"(?:https?://|s3://|gs://|file://|\.\.)", re.I)
SQL_ALIAS_RE = re.compile(r'\bAS\s+(?:"([^"]+)"|`([^`]+)`|([A-Za-z_]\w*))', re.I)
BUILTIN_ONTOLOGY_TYPES = {"String", "Integer", "Decimal", "Float", "Boolean", "Date", "DateTime", "Any"}
STRIP_EOB_KEYS = {
    "provenance", "human_review", "llm_confidence", "confidence",
    "note", "notes", "evidence", "origin", "gt_id", "gt_relationship_id",
    "pbi_relationship_id", "annotations",
}
STRUCTURAL_TRANSFORM_OPS = {"unpivot", "pivot", "melt", "transpose", "split", "explode", "aggregate", "group_by", "filter", "deduplicate"}


def norm_ident(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _strip_sql_quoted(sql: str) -> str:
    """Replace single-quoted strings and double-quoted identifiers with placeholders before keyword safety check."""
    out = re.sub(r"'(?:''|[^'])*'", "''", sql)
    out = re.sub(r'"(?:""|[^"])*"', '""', out)
    return out


def _is_safe_sql_expr(sql: str) -> bool:
    if UNSAFE_SQL_URI_RE.search(sql):
        return False
    stripped = _strip_sql_quoted(sql)
    if UNSAFE_SQL_KEYWORDS_RE.search(stripped):
        return False
    return True


def _clean_eob(d: Any) -> Any:
    if isinstance(d, dict):
        return {k: _clean_eob(v) for k, v in d.items() if k not in STRIP_EOB_KEYS}
    if isinstance(d, list):
        return [_clean_eob(x) for x in d]
    return d


def sanitize_doc(node: Any) -> Any:
    """Apply identical sanitization as official eob_t2.agent_view BEFORE verification & compilation."""
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k == "custom_extensions" and isinstance(v, list):
                new_ces = []
                for ce in v:
                    if isinstance(ce, dict) and ce.get("vendor_name") == "EOB":
                        raw = ce.get("data")
                        try:
                            parsed = raw if isinstance(raw, dict) else json.loads(raw or "{}")
                        except Exception:
                            parsed = {}
                        cleaned = _clean_eob(parsed)
                        if cleaned:
                            ce_copy = dict(ce)
                            ce_copy["data"] = json.dumps(cleaned, ensure_ascii=False)
                            new_ces.append(ce_copy)
                    else:
                        new_ces.append(ce)
                if new_ces:
                    out[k] = new_ces
            else:
                out[k] = sanitize_doc(v)
        return out
    if isinstance(node, list):
        return [sanitize_doc(x) for x in node]
    return node


def parse_eob(obj: Any) -> dict:
    if not isinstance(obj, dict):
        return {}
    for ce in obj.get("custom_extensions") or []:
        if isinstance(ce, dict) and ce.get("vendor_name") == "EOB":
            d = ce.get("data")
            if isinstance(d, dict):
                return dict(d)
            try:
                return json.loads(d or "{}")
            except Exception:
                return {}
    return {}


def set_eob(obj: dict, data: dict) -> None:
    ces = list(obj.get("custom_extensions") or [])
    new_ces = [ce for ce in ces if not (isinstance(ce, dict) and ce.get("vendor_name") == "EOB")]
    if data:
        new_ces.append({"vendor_name": "EOB", "data": json.dumps(data, ensure_ascii=False)})
    if new_ces:
        obj["custom_extensions"] = new_ces
    else:
        obj.pop("custom_extensions", None)


def append_ai_instruction(obj: dict, text: str) -> None:
    ac = obj.get("ai_context")
    if isinstance(ac, str):
        ac = {"instructions": ac}
    elif not isinstance(ac, dict):
        ac = {}
    prev = str(ac.get("instructions") or "").strip()
    if text not in prev:
        ac["instructions"] = f"{prev} {text}".strip() if prev else text
    obj["ai_context"] = ac


def norm_card(v: Any) -> tuple[str, str] | None:
    if not isinstance(v, str):
        return None
    s = v.lower().replace("-", "_").replace(" ", "_")
    for k, val in CARD_MAP.items():
        if k in s or k.replace("_", "") in s.replace("_", ""):
            return val
    return None


def get_field_expr_str(field: dict) -> str:
    expr = field.get("expression")
    if isinstance(expr, dict):
        ds = expr.get("dialects") or []
        if ds:
            return str(ds[0].get("expression", "")).strip()
    elif isinstance(expr, str):
        return expr.strip()
    return ""


def extract_source_col(field: dict) -> tuple[str, bool]:
    expr_str = get_field_expr_str(field)
    if not expr_str:
        return str(field.get("name", "")), False
    m = IDENT_RE.match(expr_str)
    if m:
        col = next(g for g in m.groups() if g is not None)
        return col, False
    m2 = re.search(r'"([^"]+)"', expr_str)
    if m2:
        return m2.group(1), True
    return str(field.get("name", "")), True


def _expand_braces(pattern: str) -> list[str]:
    m = re.search(r"\{(\d+)\.\.(\d+)\}", pattern)
    if not m:
        return [pattern]
    a, b = int(m.group(1)), int(m.group(2))
    if abs(b - a) > 200:
        return [pattern]
    step = 1 if b >= a else -1
    return [pattern[:m.start()] + str(v) + pattern[m.end():] for v in range(a, b + step, step)]


def build_lake_index(unit_lake: Path) -> tuple[dict[str, Path], dict[str, list[Path]]]:
    """Index files strictly confined inside unit_lake.resolve() (rejects escaping symlinks)."""
    lake_root = unit_lake.resolve()
    rel_map: dict[str, Path] = {}
    base_map: dict[str, list[Path]] = defaultdict(list)
    for p in sorted(unit_lake.rglob("*")):
        if not p.is_file():
            continue
        try:
            rp = p.resolve()
            if not rp.is_relative_to(lake_root):
                continue
        except Exception:
            continue
        rel = str(p.relative_to(unit_lake)).replace("\\", "/")
        rel_map[rel] = rp
        base_map[p.name].append(rp)
        base_map[p.stem].append(rp)
    return rel_map, base_map


def resolve_lake_files(unit_lake: Path, ds: dict, lake_idx: tuple[dict[str, Path], dict[str, list[Path]]] | None = None) -> list[Path]:
    lake_root = unit_lake.resolve()
    e = parse_eob(ds)
    raw = e.get("raw") or {}
    if isinstance(raw, str):
        raw = {"path": raw}
    elif isinstance(raw, list):
        raw = {"paths": [x.get("path") if isinstance(x, dict) else str(x) for x in raw]}
    if not isinstance(raw, dict):
        raw = {}
    rel_map, base_map = lake_idx if lake_idx is not None else build_lake_index(unit_lake)

    candidates: list[str] = []
    for k in ("path", "file", "paths", "files", "glob"):
        v = raw.get(k)
        if isinstance(v, str):
            candidates.extend(_expand_braces(v))
        elif isinstance(v, list):
            for x in v:
                if isinstance(x, str):
                    candidates.extend(_expand_braces(x))
                elif isinstance(x, dict) and isinstance(x.get("path"), str):
                    candidates.extend(_expand_braces(x["path"]))

    found: list[Path] = []
    for c in candidates:
        c_norm = c.replace("\\", "/").lstrip("./")
        parts = c_norm.split("/")
        matched = False
        for i in range(len(parts)):
            sub = "/".join(parts[i:])
            if any(ch in sub for ch in "*?["):
                hits = [p for rel, p in rel_map.items() if fnmatch.fnmatch(rel, sub)]
            else:
                hits = [rel_map[sub]] if sub in rel_map else []
            if hits:
                found.extend(hits)
                matched = True
                break
        if not matched:
            bn = Path(c_norm).name
            if bn in base_map and len(base_map[bn]) == 1:
                found.extend(base_map[bn])

    if not found:
        src = str(ds.get("source") or "").strip()
        if src and not re.match(r"^(?:SELECT|WITH)\b", src, re.I):
            tok = src.split(".")[-1].strip('"`[] ')
            if tok in base_map and len(base_map[tok]) == 1:
                found.extend(base_map[tok])

    # Final root-confinement guarantee
    safe_found = []
    for p in dict.fromkeys(found):
        try:
            if p.resolve().is_relative_to(lake_root):
                safe_found.append(p.resolve())
        except Exception:
            continue
    return safe_found


def qcol(c: str) -> str:
    return '"' + str(c).replace('"', '""') + '"'


def _extract_metric_refs(expr_s: str, ds_names: list[str]) -> list[tuple[str, str]]:
    if not ds_names or not expr_s:
        return []
    ordered = sorted(ds_names, key=len, reverse=True)
    alt = "|".join(re.escape(n) for n in ordered)
    ref_re = re.compile(
        r'(?:"(?P<dq>' + alt + r')"|(?P<bare>' + alt + r'))\.(?:"(?P<cq>[^"]+)"|`(?P<cb>[^`]+)`|(?P<cc>[A-Za-z_]\w*))'
    )
    return [(m.group("dq") or m.group("bare"), m.group("cq") or m.group("cb") or m.group("cc")) for m in ref_re.finditer(expr_s)]


def _get_metric_expr_str(met: dict) -> str:
    expr = met.get("expression")
    if isinstance(expr, dict):
        dl = expr.get("dialects") or []
        if dl:
            return str(dl[0].get("expression", ""))
    elif isinstance(expr, str):
        return expr
    return ""


def _try_execute_source_sql(
    con: duckdb.DuckDBPyConnection,
    tbl_name: str,
    src_sql: str,
    unit_lake: Path,
    lake_idx: tuple[dict[str, Path], dict[str, list[Path]]],
    allow_dataset_refs: bool = False,
    max_materialize_rows: int = 500000,
) -> tuple[bool, list[str], int, str]:
    """Safely execute SELECT/WITH dataset SQL in DuckDB with strict root confinement."""
    s = src_sql.strip()
    if not s or not re.match(r"^(?:SELECT|WITH)\b", s, re.I):
        return False, [], 0, "not_select"
    if not _is_safe_sql_expr(s):
        return False, [], 0, "unsafe_sql"

    has_reader = bool(re.search(r"\bread_(?:csv|csv_auto|parquet|json|json_auto)\s*\(", s, re.I))
    if not has_reader and not allow_dataset_refs:
        return False, [], 0, "no_reader_fn"

    # Reject any absolute path or parent-traversal literal anywhere in SQL
    for lit_m in re.finditer(r"'([^']*)'", s):
        val = lit_m.group(1)
        if val.startswith("/") or (len(val) > 1 and val[1] == ":") or ".." in val:
            return False, [], 0, "unsafe_path_literal"

    lake_root = unit_lake.resolve()
    rel_map, base_map = lake_idx
    path_ok = True
    n_rewritten = 0

    def _rewrite_literal(m: re.Match) -> str:
        nonlocal path_ok, n_rewritten
        raw_lit = m.group(1)
        norm = raw_lit.replace("\\", "/").lstrip("./")
        sub = norm[5:] if norm.startswith("lake/") else norm
        if any(ch in sub for ch in "*?["):
            cand = lake_root / sub
            try:
                cand.parent.resolve().relative_to(lake_root)
            except Exception:
                path_ok = False
                return m.group(0)
            n_rewritten += 1
            return "'" + str(cand).replace("'", "''") + "'"
        hit: Path | None = None
        parts = sub.split("/")
        for i in range(len(parts)):
            tail = "/".join(parts[i:])
            if tail in rel_map:
                hit = rel_map[tail]
                break
        if hit is None:
            bn = Path(sub).name
            if bn in base_map and len(base_map[bn]) == 1:
                hit = base_map[bn][0]
        if hit is None:
            path_ok = False
            return m.group(0)
        try:
            hit.resolve().relative_to(lake_root)
        except Exception:
            path_ok = False
            return m.group(0)
        n_rewritten += 1
        return "'" + str(hit.resolve()).replace("'", "''") + "'"

    rewritten = re.sub(
        r"'((?:\./)?lake/[^']+|[^']+\.(?:csv|tsv|txt|parquet|json|jsonl|xlsx))'",
        _rewrite_literal,
        s,
        flags=re.I,
    )
    if has_reader and (not path_ok or n_rewritten == 0):
        return False, [], 0, "path_not_resolved"

    try:
        # Materialize TEMP TABLE (supports PIVOT/UNPIVOT inside CTEs + enables enable_external_access=false later!)
        con.execute(f'CREATE OR REPLACE TEMP TABLE "{tbl_name}" AS SELECT * FROM ({rewritten}) AS __q LIMIT {max_materialize_rows + 1}')
        cols = [r[0] for r in con.execute(f'DESCRIBE "{tbl_name}"').fetchall()]
        nrows = int(con.execute(f'SELECT count(*) FROM "{tbl_name}"').fetchone()[0])
        if nrows > max_materialize_rows:
            # Too large to materialize in RAM; drop temp table and mark truncated/large
            con.execute(f'DROP TABLE IF EXISTS "{tbl_name}"')
            return False, cols, nrows, "source_sql_too_large"
        if not cols or nrows == 0:
            return False, cols, nrows, "empty_source_sql"
        return True, cols, nrows, "source_sql_duckdb"
    except Exception as ex:
        return False, [], 0, f"source_sql_err:{type(ex).__name__}:{str(ex)[:70]}"


def _count_declared_col_hits(cols: list[str], ds: dict) -> int:
    col_set = set(cols)
    col_ci = {c.lower() for c in cols}
    hits = 0
    for f in ds.get("fields") or []:
        fname = str(f.get("name") or "")
        rc, _ = extract_source_col(f)
        if rc in col_set or fname in col_set or rc.lower() in col_ci or fname.lower() in col_ci:
            hits += 1
    return hits


def _string_col_dtypes(ds: dict) -> dict[str, Any]:
    """Preserve declared String columns as str in pandas so '001' and '1' are NEVER merged into integer 1."""
    dtypes: dict[str, Any] = {}
    for f in ds.get("fields") or []:
        if str(f.get("datatype") or "").lower() == "string":
            fname = str(f.get("name") or "")
            rc, is_c = extract_source_col(f)
            if fname:
                dtypes[fname] = str
            if rc and not is_c:
                dtypes[rc] = str
    return dtypes


def load_raw_files_duckdb(
    con: duckdb.DuckDBPyConnection,
    tbl_name: str,
    files: list[Path],
    ds: dict,
    max_rows: int = 500000,
) -> tuple[str, list[str], int, str]:
    """Load raw lake files into DuckDB TEMP TABLE (up to max_rows) so downstream checks run with external access disabled."""
    if not files:
        return "refuted", [], 0, "no_matching_lake_file"
    e = parse_eob(ds)
    parse = e.get("parse") if isinstance(e.get("parse"), dict) else {}
    transforms = e.get("transforms") if isinstance(e.get("transforms"), list) else []
    has_reshape = any(
        isinstance(t, dict) and str(t.get("op") or "").lower() in STRUCTURAL_TRANSFORM_OPS
        for t in transforms
    )
    exts = {p.suffix.lower() for p in files}
    str_dtypes = _string_col_dtypes(ds)

    try:
        if exts == {".parquet"}:
            plist = "[" + ", ".join("'" + str(p).replace("'", "''") + "'" for p in files) + "]"
            n_est = int(con.execute(f"SELECT count(*) FROM (SELECT 1 FROM read_parquet({plist}, union_by_name=true) LIMIT {max_rows + 1})").fetchone()[0])
            if n_est > max_rows:
                cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet({plist}, union_by_name=true) LIMIT 1").fetchall()]
                return "unknown", cols, n_est, "table_too_large"
            con.execute(f'CREATE OR REPLACE TEMP TABLE "{tbl_name}" AS SELECT * FROM read_parquet({plist}, union_by_name=true)')
            cols = [r[0] for r in con.execute(f'DESCRIBE "{tbl_name}"').fetchall()]
            nrows = int(con.execute(f'SELECT count(*) FROM "{tbl_name}"').fetchone()[0])
            return "verified", cols, nrows, "parquet"

        if exts <= {".csv", ".tsv", ".txt"}:
            data_ranges = parse.get("data_row_ranges")
            has_raw_stage = "raw_stage" in parse
            if (has_raw_stage or data_ranges) and has_reshape:
                return "unknown", [], 0, "unverified_reshaped_raw_stage"

            has_explicit_skip = "skiprows" in parse and parse.get("skiprows") is not None
            header_flag = parse.get("header", True)
            header_row = parse.get("header_row")
            row_index_base = parse.get("row_index_base")

            skip_candidates: list[Any] = []
            if has_explicit_skip:
                sr = parse.get("skiprows")
                skip_candidates.append(sr if isinstance(sr, (int, list)) else 0)
            elif isinstance(header_row, int) and header_row > 0:
                if row_index_base == 0:
                    skip_candidates = [header_row]
                elif header_row == 1:
                    skip_candidates = [0, 1]
                else:
                    skip_candidates = [header_row, header_row - 1]
            else:
                skip_candidates = [0]

            nrows_arg = parse.get("nrows")
            if not nrows_arg and isinstance(data_ranges, list) and len(data_ranges) == 1 and isinstance(data_ranges[0], dict):
                dr = data_ranges[0]
                if isinstance(dr.get("start"), int) and isinstance(dr.get("end"), int) and dr["end"] >= dr["start"]:
                    nrows_arg = dr["end"] - dr["start"] + (1 if dr.get("inclusive", True) else 0)

            sep = parse.get("delimiter") or parse.get("sep") or ("\t" if exts == {".tsv"} else ",")
            explicit_enc = parse.get("encoding")
            enc_candidates = [explicit_enc] if explicit_enc else ["utf-8", "utf-8-sig", "cp1252", "latin-1"]
            na_vals = parse.get("na_values")
            if isinstance(na_vals, str):
                na_vals = [na_vals]

            def _try_load_csv(skip_val: Any) -> tuple[str, list[str], int, str]:
                # Fast path: single clean CSV via DuckDB (only when no String columns risk integer coercion, or force all_varchar if needed)
                if (
                    len(files) == 1
                    and skip_val == 0
                    and not nrows_arg
                    and sep in (",", "\t", ";", "|")
                    and not explicit_enc
                    and not data_ranges
                ):
                    p_esc = str(files[0]).replace("'", "''")
                    hdr_sql = "false" if header_flag is False else "true"
                    try:
                        # First sniff column names with all_varchar=true so String IDs like '001' vs '1' are protected!
                        raw_desc = con.execute(
                            f"DESCRIBE SELECT * FROM read_csv('{p_esc}', auto_detect=true, header={hdr_sql}, delim='{sep}', all_varchar=true, sample_size=2000) LIMIT 1"
                        ).fetchall()
                        raw_col_names = [r[0] for r in raw_desc]
                        type_overrides = {c: "VARCHAR" for c in raw_col_names if c in str_dtypes}
                        types_clause = ""
                        if type_overrides:
                            kv = ", ".join(f"'{c.replace(chr(39), chr(39)*2)}': 'VARCHAR'" for c in type_overrides)
                            types_clause = f", types={{{kv}}}"
                        n_est = int(
                            con.execute(
                                f"SELECT count(*) FROM (SELECT 1 FROM read_csv('{p_esc}', auto_detect=true, header={hdr_sql}, delim='{sep}'{types_clause}, ignore_errors=false, sample_size=20000) LIMIT {max_rows + 1})"
                            ).fetchone()[0]
                        )
                        if n_est > max_rows:
                            return "unknown", raw_col_names, n_est, "table_too_large"
                        con.execute(
                            f"""CREATE OR REPLACE TEMP TABLE "{tbl_name}" AS
                            SELECT * FROM read_csv('{p_esc}', auto_detect=true, header={hdr_sql}, delim='{sep}'{types_clause}, ignore_errors=false, sample_size=20000)"""
                        )
                        cols = [r[0] for r in con.execute(f'DESCRIBE "{tbl_name}"').fetchall()]
                        nrows = int(con.execute(f'SELECT count(*) FROM "{tbl_name}"').fetchone()[0])
                        if nrows > 0 and cols:
                            return "verified", cols, nrows, "csv_duckdb"
                        return "refuted", cols, nrows, "empty_csv"
                    except Exception:
                        pass

                # Pandas path (preserving declared String dtypes so '001' != '1')
                use_py_engine = isinstance(sep, str) and len(sep) > 1
                last_err: Exception | None = None
                for enc in enc_candidates:
                    try:
                        dfs = []
                        total_r = 0
                        for p in files[:20]:
                            kw: dict[str, Any] = {
                                "sep": sep,
                                "encoding": enc,
                                "skiprows": skip_val if isinstance(skip_val, (int, list)) else 0,
                                "nrows": min(int(nrows_arg), max_rows + 1) if nrows_arg else (max_rows + 1),
                                "na_values": na_vals,
                                "keep_default_na": parse.get("keep_default_na", True),
                                "dtype": str_dtypes if str_dtypes else None,
                            }
                            if header_flag is False:
                                kw["header"] = None
                            if use_py_engine:
                                kw["engine"] = "python"
                            else:
                                kw["low_memory"] = False
                            df = pd.read_csv(p, **kw)
                            dfs.append(df)
                            total_r += len(df)
                            if total_r > max_rows:
                                break
                        full_df = pd.concat(dfs, ignore_index=True) if len(dfs) > 1 else dfs[0]
                        if len(full_df) > max_rows:
                            return "unknown", [str(c) for c in full_df.columns], len(full_df), "table_too_large"
                        if len(full_df) == 0 or len(full_df.columns) == 0:
                            return "refuted", [str(c) for c in full_df.columns], 0, "empty_csv_pd"
                        # Normalize column names to str
                        full_df.columns = [str(c) for c in full_df.columns]
                        con.register(f"__pd_{tbl_name}", full_df)
                        con.execute(f'CREATE OR REPLACE TEMP TABLE "{tbl_name}" AS SELECT * FROM "__pd_{tbl_name}"')
                        con.unregister(f"__pd_{tbl_name}")
                        return "verified", list(full_df.columns), len(full_df), "csv_pandas"
                    except UnicodeDecodeError as ude:
                        last_err = ude
                        if explicit_enc:
                            return "refuted", [], 0, f"encoding_err:{explicit_enc}:{str(ude)[:60]}"
                        continue
                    except Exception as ex:
                        last_err = ex
                        break
                if has_raw_stage or data_ranges:
                    return "unknown", [], 0, f"unverified_raw_stage:{type(last_err).__name__ if last_err else 'err'}"
                return "refuted", [], 0, f"load_err:{type(last_err).__name__ if last_err else 'err'}:{str(last_err)[:80]}"

            best: tuple[str, list[str], int, str] | None = None
            best_hits = -1
            for sv in skip_candidates:
                res = _try_load_csv(sv)
                if res[0] == "verified":
                    hits = _count_declared_col_hits(res[1], ds)
                    if hits > best_hits:
                        best = res
                        best_hits = hits
                    if hits > 0:
                        break
                elif best is None:
                    best = res
            assert best is not None
            return best

        if exts <= {".xlsx", ".xls"}:
            sheet = parse.get("sheet_name") if parse.get("sheet_name") is not None else parse.get("sheet", 0)
            skiprows = parse.get("skiprows", 0)
            usecols = parse.get("usecols")
            xkw: dict[str, Any] = {
                "sheet_name": sheet,
                "skiprows": skiprows if isinstance(skiprows, (int, list)) else 0,
                "nrows": max_rows + 1,
            }
            if usecols:
                xkw["usecols"] = usecols
            df = pd.read_excel(files[0], **xkw)
            if isinstance(df, dict):
                df = next(iter(df.values()))
            if len(df) > max_rows:
                return "unknown", [str(c) for c in df.columns], len(df), "table_too_large"
            if len(df) == 0:
                return "refuted", [], 0, "empty_xlsx"
            df.columns = [str(c) for c in df.columns]
            con.register(f"__pd_{tbl_name}", df)
            con.execute(f'CREATE OR REPLACE TEMP TABLE "{tbl_name}" AS SELECT * FROM "__pd_{tbl_name}"')
            con.unregister(f"__pd_{tbl_name}")
            return "verified", list(df.columns), len(df), "xlsx"

        return "unknown", [], 0, f"unsupported_ext:{sorted(exts)}"
    except Exception as ex:
        return "refuted", [], 0, f"load_err:{type(ex).__name__}:{str(ex)[:80]}"


def _type_family(duckdb_type: str) -> str:
    t = duckdb_type.upper()
    if any(k in t for k in ("INT", "DECIMAL", "NUMERIC", "DOUBLE", "FLOAT", "REAL", "HUGEINT")):
        return "NUM"
    if any(k in t for k in ("DATE", "TIME")):
        return "DT"
    if "BOOL" in t:
        return "BOOL"
    return "STR"


def _stage_raw_relation(
    con: duckdb.DuckDBPyConnection, ds: dict, files: list[Path], raw_t: str, max_rows: int = 500000
) -> tuple[bool, list[str]]:
    """Stage raw file into raw_t (supporting parse.raw_stage positional c0..cN + __row_index as well as CSV/XLSX/Parquet)."""
    if not files:
        return False, []
    e = parse_eob(ds)
    parse = e.get("parse") if isinstance(e.get("parse"), dict) else {}
    raw_stage = parse.get("raw_stage")
    exts = {p.suffix.lower() for p in files}

    if isinstance(raw_stage, dict) and exts <= {".csv", ".tsv", ".txt"}:
        sep = parse.get("delimiter") or parse.get("sep") or ("\t" if exts == {".tsv"} else ",")
        explicit_enc = parse.get("encoding")
        enc_cands = [explicit_enc] if explicit_enc else ["utf-8-sig", "utf-8", "cp1252", "latin-1"]
        for enc in enc_cands:
            try:
                rows_raw: list[list[str]] = []
                with files[0].open("r", encoding=enc, newline="") as fh:
                    reader = csv.reader(fh, delimiter=sep if isinstance(sep, str) and len(sep) == 1 else ",")
                    for i, row in enumerate(reader):
                        if i >= max_rows:
                            break
                        rows_raw.append(row)
                if not rows_raw:
                    return False, []
                ncols = max(len(r) for r in rows_raw)
                decl_cols = raw_stage.get("columns") if isinstance(raw_stage.get("columns"), list) else []
                col_names = [str(decl_cols[i]) if i < len(decl_cols) else f"c{i}" for i in range(ncols)]
                padded = [r + [None] * (ncols - len(r)) for r in rows_raw]
                df = pd.DataFrame(padded, columns=col_names)
                if raw_stage.get("include_row_index"):
                    rcol = str(raw_stage.get("row_index_column") or "__row_index")
                    df[rcol] = range(len(df))
                con.register(f"__pd_{raw_t}", df)
                con.execute(f'CREATE OR REPLACE TEMP TABLE "{raw_t}" AS SELECT * FROM "__pd_{raw_t}"')
                con.unregister(f"__pd_{raw_t}")
                return True, list(df.columns)
            except Exception:
                continue
        return False, []

    rst, rcols, _rnrows, _rnote = load_raw_files_duckdb(con, raw_t, files, ds, max_rows=max_rows)
    return (rst == "verified"), rcols


def _extract_raw_schema_targets(ds: dict, src_sql: str) -> list[tuple[str, str]]:
    """Extract declared raw.<table_name> targets from EOB.raw.{table,relation} and FROM raw.<name>."""
    targets: list[tuple[str, str]] = []
    e = parse_eob(ds)
    raw = e.get("raw") if isinstance(e.get("raw"), dict) else {}
    for k in ("table", "relation"):
        v = raw.get(k)
        if isinstance(v, str) and "." in v:
            sch, tbl = v.split(".", 1)
            if re.match(r"^[A-Za-z_]\w*$", sch) and re.match(r"^[A-Za-z_]\w*$", tbl):
                targets.append((sch, tbl))
    for m in re.finditer(r'\b(?:FROM|JOIN)\s+raw\.([A-Za-z_]\w*)', src_sql, re.I):
        targets.append(("raw", m.group(1)))
    return list(dict.fromkeys(targets))


def verify_ontology(sm: dict, on: dict, mp: dict, unit_lake: Path, max_datasets_verify: int = 120) -> dict:
    """Execute deterministic zero-leakage physical proof obligations on sanitized (sm, on, mp) against unit_lake."""
    con = duckdb.connect(":memory:")
    con.execute("SET threads=1")
    lake_idx = build_lake_index(unit_lake)

    dsets = sm.get("datasets") or []
    ds_verdict: dict[str, dict] = {}
    field_verdict: dict[tuple[str, str], dict] = {}
    grain_verdict: dict[str, dict] = {}
    join_verdict: dict[str, dict] = {}
    metric_verdict: dict[str, dict] = {}

    base_cols: dict[str, list[str]] = {}
    base_nrows: dict[str, int] = {}
    ds_to_base: dict[str, str] = {}
    ds_to_log: dict[str, str] = {}
    log_col_types: dict[str, dict[str, str]] = {}
    pending_dep_sql: list[tuple[int, dict, str, str, list[Path]]] = []

    # ------------------------------------------------------------------
    # PHASE A: Materialize approved lake datasets into TEMP TABLEs (Pass 1 + Pass 2 for inter-dataset SQL)
    # ------------------------------------------------------------------
    loaded_dnames: set[str] = set()
    for idx, ds in enumerate(dsets):
        dname = str(ds.get("name") or f"ds_{idx}")
        tname = f"t_{idx}"
        ds_to_base[dname] = tname
        src_sql = str(ds.get("source") or "").strip()
        has_where = bool(WHERE_RE.search(src_sql))
        e_ds = parse_eob(ds)
        transforms = e_ds.get("transforms") if isinstance(e_ds.get("transforms"), list) else []
        has_struct_transform = any(
            isinstance(t, dict) and str(t.get("op") or "").lower() in STRUCTURAL_TRANSFORM_OPS
            for t in transforms
        )
        is_select_sql = bool(re.match(r"^(?:SELECT|WITH)\b", src_sql, re.I))

        if idx >= max_datasets_verify:
            base_cols[dname], base_nrows[dname] = [], 0
            ds_verdict[dname] = {"status": "unknown", "note": "dataset_cap", "nrows": 0, "has_where": has_where, "n_files": 0, "replayed": False}
            continue

        files = resolve_lake_files(unit_lake, ds, lake_idx)
        if is_select_sql:
            ok_sql, cols, nrows, note = _try_execute_source_sql(con, tname, src_sql, unit_lake, lake_idx, allow_dataset_refs=False)
            if ok_sql:
                base_cols[dname], base_nrows[dname] = cols, nrows
                ds_verdict[dname] = {"status": "verified", "note": note, "nrows": nrows, "has_where": has_where, "n_files": len(files), "replayed": True}
                loaded_dnames.add(dname)
                # Also alias by logical dataset name for inter-dataset SQL dependencies
                if dname != tname and re.match(r"^[A-Za-z_][\w-]*$", dname):
                    try:
                        con.execute(f'CREATE OR REPLACE TEMP VIEW {qcol(dname)} AS SELECT * FROM "{tname}"')
                    except Exception:
                        pass
                continue
            elif note == "no_reader_fn":
                # Likely references another declared dataset (e.g. environment county lookup) -> defer to Pass 2!
                pending_dep_sql.append((idx, ds, dname, tname, files))
                continue
            elif note == "source_sql_too_large":
                base_cols[dname], base_nrows[dname] = cols, nrows
                ds_verdict[dname] = {"status": "unknown", "note": "table_too_large", "nrows": nrows, "has_where": has_where, "n_files": len(files), "replayed": False}
                continue
            else:
                # Derived SQL failed replay: NEVER use raw file to refute a derived relation!
                # Only refute if raw file itself does not exist at all and has no reader match.
                if not files and note == "path_not_resolved":
                    base_cols[dname], base_nrows[dname] = [], 0
                    ds_verdict[dname] = {"status": "refuted", "note": "no_matching_lake_file", "nrows": 0, "has_where": has_where, "n_files": 0, "replayed": False}
                else:
                    base_cols[dname], base_nrows[dname] = [], 0
                    ds_verdict[dname] = {"status": "unknown", "note": f"unreplayed_sql:{note}", "nrows": 0, "has_where": has_where, "n_files": len(files), "replayed": False}
                continue

        # Non-SELECT raw file dataset
        st, cols, nrows, note = load_raw_files_duckdb(con, tname, files, ds)
        if st == "verified" and has_struct_transform:
            # Raw file loaded, but dataset declares structural reshape (pivot/unpivot/filter/aggregate) not replayed!
            # Check if declared columns already match; if not, mark unknown instead of refuting raw file!
            hits = _count_declared_col_hits(cols, ds)
            if hits == 0 and len(ds.get("fields") or []) >= 2:
                st = "unknown"
                note = "unreplayed_structural_transform"
                cols = []
                nrows = 0
        base_cols[dname], base_nrows[dname] = cols, nrows
        ds_verdict[dname] = {"status": st, "note": note, "nrows": nrows, "has_where": has_where, "n_files": len(files), "replayed": (st == "verified" and not has_struct_transform)}
        if st == "verified":
            loaded_dnames.add(dname)
            if dname != tname and re.match(r"^[A-Za-z_][\w-]*$", dname):
                try:
                    con.execute(f'CREATE OR REPLACE TEMP VIEW {qcol(dname)} AS SELECT * FROM "{tname}"')
                except Exception:
                    pass

    # Pass 2: Replay inter-dataset SQL dependencies (e.g. dataset B querying dataset A, OR dataset querying raw.<tbl> / its own raw table!)
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    for _pass in range(3):
        still_pending = []
        for idx, ds, dname, tname, files in pending_dep_sql:
            src_sql = str(ds.get("source") or "").strip()
            has_where = bool(WHERE_RE.search(src_sql))
            staged_aliases: list[str] = []
            if files and dname not in loaded_dnames:
                raw_t = f"__raw_{idx}"
                ok_raw, _rcols = _stage_raw_relation(con, ds, files, raw_t)
                if ok_raw:
                    # Register any declared raw.<table_name> targets in DuckDB schema
                    for sch, tbl in _extract_raw_schema_targets(ds, src_sql):
                        try:
                            con.execute(f'CREATE SCHEMA IF NOT EXISTS {qcol(sch)}')
                            con.execute(f'CREATE OR REPLACE VIEW {qcol(sch)}.{qcol(tbl)} AS SELECT * FROM "{raw_t}"')
                        except Exception:
                            pass
                    cand_aliases = {dname}
                    if len(files) == 1:
                        cand_aliases.add(files[0].stem)
                    for al in cand_aliases:
                        if al not in loaded_dnames and re.match(r"^[A-Za-z_][\w-]*$", al):
                            try:
                                con.execute(f'CREATE OR REPLACE TEMP VIEW {qcol(al)} AS SELECT * FROM "{raw_t}"')
                                staged_aliases.append(al)
                            except Exception:
                                pass
            ok_sql, cols, nrows, note = _try_execute_source_sql(con, tname, src_sql, unit_lake, lake_idx, allow_dataset_refs=True)
            if ok_sql:
                base_cols[dname], base_nrows[dname] = cols, nrows
                ds_verdict[dname] = {"status": "verified", "note": "source_sql_dep_duckdb", "nrows": nrows, "has_where": has_where, "n_files": len(files), "replayed": True}
                loaded_dnames.add(dname)
                if dname != tname and re.match(r"^[A-Za-z_][\w-]*$", dname):
                    try:
                        con.execute(f'CREATE OR REPLACE TEMP VIEW {qcol(dname)} AS SELECT * FROM "{tname}"')
                    except Exception:
                        pass
            else:
                for al in staged_aliases:
                    try:
                        con.execute(f'DROP VIEW IF EXISTS {qcol(al)}')
                    except Exception:
                        pass
                still_pending.append((idx, ds, dname, tname, files))
        pending_dep_sql = still_pending
        if not pending_dep_sql:
            break

    for idx, ds, dname, tname, files in pending_dep_sql:
        src_sql = str(ds.get("source") or "").strip()
        has_where = bool(WHERE_RE.search(src_sql))
        # Could not replay SQL over other datasets; try raw file ONLY if no WHERE/GROUP/JOIN transform, else mark unknown!
        is_simple_select_star = bool(re.match(r"^SELECT\s+\*\s+FROM\s+\S+\s*$", src_sql, re.I))
        if is_simple_select_star and files:
            st, cols, nrows, note = load_raw_files_duckdb(con, tname, files, ds)
            base_cols[dname], base_nrows[dname] = cols, nrows
            ds_verdict[dname] = {"status": st, "note": note, "nrows": nrows, "has_where": has_where, "n_files": len(files), "replayed": (st == "verified")}
        else:
            base_cols[dname], base_nrows[dname] = [], 0
            ds_verdict[dname] = {"status": "unknown", "note": "unreplayed_dep_sql", "nrows": 0, "has_where": has_where, "n_files": len(files), "replayed": False}

    # ------------------------------------------------------------------
    # LOCK DOWN DUCKDB FILESYSTEM ACCESS BEFORE ANY FIELD/GRAIN/JOIN/METRIC EVALUATION!
    # ------------------------------------------------------------------
    con.execute("SET enable_external_access = false")

    # ------------------------------------------------------------------
    # PHASE B: Field Verification + Logical Projection Views (`log_{idx}`) + Grain Verification
    # ------------------------------------------------------------------
    unique_single_keys: dict[str, list[tuple[str, set]]] = defaultdict(list)

    for idx, ds in enumerate(dsets):
        dname = str(ds.get("name") or f"ds_{idx}")
        tname = ds_to_base[dname]
        lname = f"log_{idx}"
        dv = ds_verdict[dname]
        st = dv["status"]
        cols = base_cols.get(dname, [])
        col_ci = {c.lower(): c for c in cols}
        nrows = base_nrows.get(dname, 0)
        e_ds = parse_eob(ds)
        transforms = e_ds.get("transforms") if isinstance(e_ds.get("transforms"), list) else []
        has_transforms = bool(transforms)
        src_sql = str(ds.get("source") or "")
        sql_aliases = {
            (m.group(1) or m.group(2) or m.group(3)).lower()
            for m in SQL_ALIAS_RE.finditer(src_sql)
        } if src_sql else set()

        proj_exprs: list[str] = []
        proj_names: set[str] = set()
        f_ok, f_ref, f_unk = 0, 0, 0

        for f in ds.get("fields") or []:
            fname = str(f.get("name") or "")
            raw_col, is_complex = extract_source_col(f)
            expr_str = get_field_expr_str(f)

            if st != "verified":
                fst = "refuted" if st == "refuted" else "unknown"
                field_verdict[(dname, fname)] = {"status": fst, "raw_col": raw_col, "renamed": False}
                if fst == "refuted":
                    f_ref += 1
                else:
                    f_unk += 1
                continue

            # 1. If field has a complex logical SQL expression (e.g. strptime / CAST / CASE), evaluate it directly in locked DuckDB!
            if is_complex and expr_str and _is_safe_sql_expr(expr_str):
                try:
                    con.execute(f'SELECT ({expr_str}) AS __v FROM "{tname}" LIMIT 5').fetchall()
                    field_verdict[(dname, fname)] = {"status": "verified", "raw_col": fname, "renamed": False, "derived_expr": True}
                    if fname not in proj_names:
                        proj_exprs.append(f'({expr_str}) AS {qcol(fname)}')
                        proj_names.add(fname)
                    f_ok += 1
                    continue
                except Exception:
                    # Non-DuckDB dialect expression (e.g., Spark/BigQuery) -> unknown, not falsely refuted
                    field_verdict[(dname, fname)] = {"status": "unknown", "raw_col": raw_col, "renamed": False}
                    f_unk += 1
                    continue

            # 2. Bare column lookup against materialized relation
            if raw_col in cols:
                field_verdict[(dname, fname)] = {"status": "verified", "raw_col": raw_col, "renamed": (fname != raw_col and not is_complex)}
                if fname not in proj_names:
                    proj_exprs.append(f'{qcol(raw_col)} AS {qcol(fname)}')
                    proj_names.add(fname)
                f_ok += 1
            elif fname in cols:
                field_verdict[(dname, fname)] = {"status": "verified", "raw_col": fname, "renamed": False}
                if fname not in proj_names:
                    proj_exprs.append(f'{qcol(fname)} AS {qcol(fname)}')
                    proj_names.add(fname)
                f_ok += 1
            elif raw_col.lower() in col_ci:
                actual = col_ci[raw_col.lower()]
                field_verdict[(dname, fname)] = {"status": "verified", "raw_col": actual, "renamed": (fname != actual)}
                if fname not in proj_names:
                    proj_exprs.append(f'{qcol(actual)} AS {qcol(fname)}')
                    proj_names.add(fname)
                f_ok += 1
            elif fname.lower() in col_ci:
                actual = col_ci[fname.lower()]
                field_verdict[(dname, fname)] = {"status": "verified", "raw_col": actual, "renamed": (fname != actual)}
                if fname not in proj_names:
                    proj_exprs.append(f'{qcol(actual)} AS {qcol(fname)}')
                    proj_names.add(fname)
                f_ok += 1
            elif (fname.lower() in sql_aliases) or (raw_col.lower() in sql_aliases) or (has_transforms and fname.startswith("_derived")):
                field_verdict[(dname, fname)] = {"status": "unknown", "raw_col": raw_col, "renamed": False, "derived_alias": True}
                f_unk += 1
            else:
                field_verdict[(dname, fname)] = {"status": "refuted", "raw_col": raw_col, "renamed": False}
                f_ref += 1

        # Header mismatch check ONLY on un-transformed raw CSV loads where 0 fields matched and >=2 bare fields missing
        if st == "verified" and f_ok == 0 and f_ref >= 2:
            if has_transforms or dv.get("note", "").startswith("source_sql"):
                st = "unknown"
                dv["status"] = "unknown"
                dv["note"] = f"unreplayed_schema_mismatch(0/{f_ref})"
                for f in ds.get("fields") or []:
                    field_verdict[(dname, str(f.get("name") or ""))]["status"] = "unknown"
            else:
                st = "refuted"
                dv["status"] = "refuted"
                dv["note"] = f"header_column_mismatch(0/{f_ref})"
                for f in ds.get("fields") or []:
                    field_verdict[(dname, str(f.get("name") or ""))]["status"] = "refuted"

        # Create logical projection view `log_{idx}` applying all verified logical field expressions!
        if st == "verified" and proj_exprs:
            try:
                con.execute(f'CREATE OR REPLACE TEMP VIEW "{lname}" AS SELECT {", ".join(proj_exprs)} FROM "{tname}"')
                ds_to_log[dname] = lname
                log_col_types[dname] = {r[0]: str(r[1]) for r in con.execute(f'DESCRIBE "{lname}"').fetchall()}
            except Exception:
                # Fallback to base table if a combined projection hits a runtime cast error on a later row
                ds_to_log[dname] = tname
                log_col_types[dname] = {r[0]: str(r[1]) for r in con.execute(f'DESCRIBE "{tname}"').fetchall()}
        elif st == "verified":
            ds_to_log[dname] = tname
            log_col_types[dname] = {r[0]: str(r[1]) for r in con.execute(f'DESCRIBE "{tname}"').fetchall()}

        # Grain / PK check on LOGICAL relation (only refute if relation was cleanly verified & replayed!)
        grain = e_ds.get("grain") or ds.get("primary_key")
        if isinstance(grain, str):
            grain = [grain]
        if isinstance(grain, list) and grain:
            if st != "verified" or nrows == 0 or not dv.get("replayed", False):
                grain_verdict[dname] = {"status": "refuted" if st == "refuted" else "unknown", "grain": grain, "reason": "table_unverified_or_unreplayed"}
            else:
                lv = ds_to_log[dname]
                lv_cols = set(log_col_types.get(dname, {}).keys())
                g_names = [str(g) for g in grain]
                g_fsts = [field_verdict.get((dname, g), {}).get("status", "refuted") for g in g_names]
                if any(g not in lv_cols for g in g_names):
                    if any(s == "unknown" for s in g_fsts) and not any(s == "refuted" for s in g_fsts):
                        grain_verdict[dname] = {"status": "unknown", "grain": grain, "reason": f"derived_grain_col:{g_names}"}
                    else:
                        grain_verdict[dname] = {"status": "refuted", "grain": grain, "reason": f"missing_col:{g_names}"}
                else:
                    try:
                        null_cond = " OR ".join(f"{qcol(c)} IS NULL" for c in g_names)
                        g_expr = ", ".join(qcol(c) for c in g_names)
                        n_null = int(con.execute(f'SELECT count(*) FROM "{lv}" WHERE {null_cond}').fetchone()[0])
                        n_dist = int(con.execute(f'SELECT count(*) FROM (SELECT DISTINCT {g_expr} FROM "{lv}")').fetchone()[0])
                        if n_null > 0 or n_dist < nrows:
                            grain_verdict[dname] = {"status": "refuted", "grain": grain, "reason": f"not_unique(rows={nrows},dist={n_dist},null={n_null})"}
                        else:
                            is_min = True
                            if len(g_names) > 1:
                                for drop_i in range(len(g_names)):
                                    sub = [c for j, c in enumerate(g_names) if j != drop_i]
                                    sub_expr = ", ".join(qcol(c) for c in sub)
                                    sub_d = int(con.execute(f'SELECT count(*) FROM (SELECT DISTINCT {sub_expr} FROM "{lv}")').fetchone()[0])
                                    if sub_d == nrows:
                                        is_min = False
                                        break
                            if is_min:
                                grain_verdict[dname] = {"status": "verified", "grain": grain, "reason": "minimal_unique"}
                                if len(g_names) == 1 and nrows <= 50000:
                                    vals = {
                                        r[0]
                                        for r in con.execute(
                                            f'SELECT DISTINCT CAST({qcol(g_names[0])} AS VARCHAR) FROM "{lv}" WHERE {qcol(g_names[0])} IS NOT NULL'
                                        ).fetchall()
                                    }
                                    if len(vals) >= 3:
                                        unique_single_keys[dname].append((g_names[0], vals))
                            else:
                                grain_verdict[dname] = {"status": "refuted", "grain": grain, "reason": "non_minimal"}
                    except Exception as ex:
                        grain_verdict[dname] = {"status": "unknown", "grain": grain, "reason": f"exec_err:{str(ex)[:60]}"}

    # Pre-scan declared 1:1 relationships between dimension tables
    one_to_one_pairs: set[frozenset[str]] = set()
    for rel in sm.get("relationships") or []:
        c = norm_card(parse_eob(rel).get("cardinality"))
        if c == ("U", "U"):
            one_to_one_pairs.add(frozenset([str(rel.get("from") or ""), str(rel.get("to") or "")]))

    # ------------------------------------------------------------------
    # PHASE C: Typed Join Verification on Logical Relations (Both-Side Cardinality + Sparse Separation)
    # ------------------------------------------------------------------
    for r_idx, rel in enumerate(sm.get("relationships") or []):
        rname = str(rel.get("name") or f"rel_{r_idx}")
        f_ds = str(rel.get("from") or "")
        t_ds = str(rel.get("to") or "")
        f_cols = [str(c) for c in (rel.get("from_columns") or [])]
        t_cols = [str(c) for c in (rel.get("to_columns") or [])]
        re_eob = parse_eob(rel)
        jtype = str(re_eob.get("join_type") or "equi").lower()
        card = norm_card(re_eob.get("cardinality")) or ("N", "U")

        if not f_cols or not t_cols or len(f_cols) != len(t_cols):
            join_verdict[rname] = {"status": "refuted", "reason": "malformed_cols"}
            continue
        st_f = ds_verdict.get(f_ds, {}).get("status", "refuted")
        st_t = ds_verdict.get(t_ds, {}).get("status", "refuted")
        if jtype != "equi":
            join_verdict[rname] = {
                "status": "refuted" if ("refuted" in (st_f, st_t)) else "unknown",
                "reason": f"nonequi_{jtype}",
                "modality": "overridable_or_unverified",
            }
            continue
        if st_f != "verified" or st_t != "verified":
            join_verdict[rname] = {"status": "refuted" if ("refuted" in (st_f, st_t)) else "unknown", "reason": f"table_status({st_f},{st_t})"}
            continue
        if not ds_verdict[f_ds].get("replayed", False) or not ds_verdict[t_ds].get("replayed", False):
            join_verdict[rname] = {"status": "unknown", "reason": "unreplayed_endpoint"}
            continue

        fv, tv = ds_to_log[f_ds], ds_to_log[t_ds]
        ftypes = log_col_types.get(f_ds, {})
        ttypes = log_col_types.get(t_ds, {})
        f_fsts = [field_verdict.get((f_ds, c), {}).get("status", "refuted") for c in f_cols]
        t_fsts = [field_verdict.get((t_ds, c), {}).get("status", "refuted") for c in t_cols]

        if any(c not in ftypes for c in f_cols) or any(c not in ttypes for c in t_cols):
            if any(s == "unknown" for s in f_fsts + t_fsts) and not any(s == "refuted" for s in f_fsts + t_fsts):
                join_verdict[rname] = {"status": "unknown", "reason": f"derived_join_col({f_cols}->{t_cols})"}
            else:
                join_verdict[rname] = {"status": "refuted", "reason": f"missing_join_col({f_cols}->{t_cols})"}
            continue

        try:
            # Build typed comparison expressions for each key pair!
            l_sels, r_sels = [], []
            mixed_pairs = []
            for i, (fc, tc) in enumerate(zip(f_cols, t_cols)):
                lf = _type_family(ftypes[fc])
                rf = _type_family(ttypes[tc])
                if lf == rf:
                    if lf == "DT":
                        l_sels.append(f"CAST({qcol(fc)} AS TIMESTAMP) AS k{i}")
                        r_sels.append(f"CAST({qcol(tc)} AS TIMESTAMP) AS k{i}")
                    else:
                        # Direct typed equality: INT == DOUBLE works; VARCHAR preserves '001' != '1'
                        l_sels.append(f"{qcol(fc)} AS k{i}")
                        r_sels.append(f"{qcol(tc)} AS k{i}")
                else:
                    # Mixed type families (e.g., DATE vs VARCHAR or INT vs VARCHAR)
                    mixed_pairs.append((i, fc, tc, lf, rf))
                    l_sels.append(f"CAST({qcol(fc)} AS VARCHAR) AS k{i}")
                    r_sels.append(f"CAST({qcol(tc)} AS VARCHAR) AS k{i}")

            f_nonnull = " AND ".join(f"{qcol(c)} IS NOT NULL" for c in f_cols)
            t_nonnull = " AND ".join(f"{qcol(c)} IS NOT NULL" for c in t_cols)
            join_on = " AND ".join(f"l.k{i} = r.k{i}" for i in range(len(f_cols)))
            grp_k = ", ".join(f"k{i}" for i in range(len(f_cols)))

            # Check BOTH right-side multiplicity (for M:1 / 1:1) AND left-side multiplicity (for 1:M / 1:1)!
            q_right = f"""
            WITH l AS (SELECT {", ".join(l_sels)} FROM "{fv}" WHERE {f_nonnull}),
                 r AS (SELECT {", ".join(r_sels)}, count(*) AS m FROM "{tv}" WHERE {t_nonnull} GROUP BY {grp_k})
            SELECT count(*), count(*) FILTER (WHERE r.m IS NULL),
                   count(*) FILTER (WHERE r.m > 1), coalesce(max(r.m), 0)
            FROM l LEFT JOIN r ON {join_on}
            """
            total_nn, unmatched, fanout_r, max_m_r = con.execute(q_right).fetchone()
            matched = total_nn - unmatched
            match_rate = (matched / total_nn) if total_nn > 0 else 0.0

            # If mixed types gave 0 match via VARCHAR, check if justified TRY_CAST to common type yields matches -> ambiguous `unknown`!
            if matched == 0 and mixed_pairs and total_nn > 0:
                tl_sels, tr_sels = [], []
                for i, (fc, tc) in enumerate(zip(f_cols, t_cols)):
                    lf, rf = _type_family(ftypes[fc]), _type_family(ttypes[tc])
                    if {lf, rf} == {"DT", "STR"}:
                        tl_sels.append(f"TRY_CAST({qcol(fc)} AS TIMESTAMP) AS k{i}")
                        tr_sels.append(f"TRY_CAST({qcol(tc)} AS TIMESTAMP) AS k{i}")
                    elif {lf, rf} == {"NUM", "STR"}:
                        tl_sels.append(f"TRY_CAST({qcol(fc)} AS DOUBLE) AS k{i}")
                        tr_sels.append(f"TRY_CAST({qcol(tc)} AS DOUBLE) AS k{i}")
                    else:
                        tl_sels.append(f"CAST({qcol(fc)} AS VARCHAR) AS k{i}")
                        tr_sels.append(f"CAST({qcol(tc)} AS VARCHAR) AS k{i}")
                q_try = f"""
                WITH l AS (SELECT {", ".join(tl_sels)} FROM "{fv}" WHERE {f_nonnull}),
                     r AS (SELECT {", ".join(tr_sels)}, count(*) AS m FROM "{tv}" WHERE {t_nonnull} GROUP BY {grp_k})
                SELECT count(*) FILTER (WHERE r.m IS NOT NULL) FROM l LEFT JOIN r ON {join_on}
                """
                try_matched = int(con.execute(q_try).fetchone()[0] or 0)
                if try_matched > 0:
                    join_verdict[rname] = {
                        "status": "unknown",
                        "reason": f"ambiguous_type_conversion(try_matched={try_matched}/{total_nn})",
                    }
                    continue

            if total_nn == 0 or matched == 0:
                join_verdict[rname] = {"status": "refuted", "reason": "zero_match"}
                continue

            # Right-side uniqueness violation (when card[1] == 'U': M:1 or 1:1)
            if card[1] == "U" and max_m_r > 1:
                join_verdict[rname] = {
                    "status": "refuted",
                    "reason": f"fanout_violation_right(fanout={fanout_r}/{total_nn},max_m={max_m_r})",
                    "fanout_rows": fanout_r, "max_m": max_m_r,
                }
                continue

            # Left-side uniqueness violation (when card[0] == 'U': 1:M or 1:1)
            max_m_l = 1
            if card[0] == "U":
                q_left = f"""
                WITH l AS (SELECT {", ".join(l_sels)}, count(*) AS m FROM "{fv}" WHERE {f_nonnull} GROUP BY {grp_k}),
                     r AS (SELECT {", ".join(r_sels)} FROM "{tv}" WHERE {t_nonnull})
                SELECT count(*), count(*) FILTER (WHERE l.m > 1), coalesce(max(l.m), 0)
                FROM r LEFT JOIN l ON {join_on}
                """
                tot_r, fanout_l, max_m_l = con.execute(q_left).fetchone()
                if max_m_l > 1:
                    join_verdict[rname] = {
                        "status": "refuted",
                        "reason": f"fanout_violation_left(fanout={fanout_l}/{tot_r},max_m={max_m_l})",
                        "fanout_rows": fanout_l, "max_m": max_m_l,
                    }
                    continue

            # Separate sparse coverage from invalidity: 0 < match_rate < 0.10 with NO fanout violation -> `unknown` (NOT refuted!)
            if match_rate < 0.10:
                join_verdict[rname] = {
                    "status": "unknown",
                    "reason": f"sparse_coverage({match_rate:.2%},matched={matched}/{total_nn})",
                    "match_rate": round(match_rate, 4), "max_m": max(max_m_r, max_m_l),
                }
                continue

            if card == ("N", "N"):
                join_verdict[rname] = {
                    "status": "verified", "reason": "valid_m2m", "is_m2m": True,
                    "match_rate": round(match_rate, 4), "max_m": max_m_r,
                }
                continue

            # Sharpened competing target check
            competing = []
            if len(f_cols) == 1 and total_nn <= 50000:
                l_vals = {
                    r[0]
                    for r in con.execute(
                        f'SELECT DISTINCT CAST({qcol(f_cols[0])} AS VARCHAR) FROM "{fv}" WHERE {qcol(f_cols[0])} IS NOT NULL LIMIT 5000'
                    ).fetchall()
                }
                if len(l_vals) >= 3:
                    nf = norm_ident(f_cols[0])
                    nt = norm_ident(t_cols[0])
                    all_num = all(re.match(r"^-?\d+(?:\.\d+)?$", str(v).strip()) for v in list(l_vals)[:50])
                    for other_ds, key_list in unique_single_keys.items():
                        if other_ds in (f_ds, t_ds) or frozenset([other_ds, t_ds]) in one_to_one_pairs:
                            continue
                        for ok_col, o_vals in key_list:
                            ov = len(l_vals & o_vals) / len(l_vals)
                            if ov < 0.95 or ov < match_rate - 0.02:
                                continue
                            nok = norm_ident(ok_col)
                            same_key_name = (nok == nt) or (nok == nf)
                            if nf == nt:
                                if same_key_name:
                                    competing.append(f"{other_ds}.{ok_col}")
                                    break
                            else:
                                if same_key_name or (not all_num and len(o_vals) <= 3 * len(l_vals)):
                                    competing.append(f"{other_ds}.{ok_col}")
                                    break
            if competing:
                join_verdict[rname] = {
                    "status": "unknown", "reason": f"competing_target:{competing[:3]}",
                    "competing": competing[:3], "match_rate": round(match_rate, 4),
                }
                continue

            join_verdict[rname] = {
                "status": "verified", "reason": "verified_equi",
                "match_rate": round(match_rate, 4), "max_m": max(max_m_r, max_m_l),
                "loss_rate": round(1.0 - match_rate, 4),
            }
        except Exception as ex:
            join_verdict[rname] = {"status": "unknown", "reason": f"exec_err:{str(ex)[:60]}"}

    # ------------------------------------------------------------------
    # PHASE D: Metrics Dependency Closure
    # ------------------------------------------------------------------
    ds_names = list(ds_to_base.keys())
    for m_idx, met in enumerate(sm.get("metrics") or []):
        mname = str(met.get("name") or f"met_{m_idx}")
        expr_s = _get_metric_expr_str(met)
        refs = _extract_metric_refs(expr_s, ds_names)
        if not refs:
            metric_verdict[mname] = {"status": "refuted", "reason": "no_anchored_refs", "refs": []}
            continue
        ref_sts = []
        for dn, cn in refs:
            dst = ds_verdict.get(dn, {}).get("status", "refuted")
            fst = field_verdict.get((dn, cn), {}).get("status")
            if fst is None and dst == "verified":
                fst = "verified" if cn in log_col_types.get(dn, {}) else "refuted"
            ref_sts.append(fst or dst)
        if all(s == "verified" for s in ref_sts):
            metric_verdict[mname] = {"status": "verified", "refs": refs}
        elif any(s == "refuted" for s in ref_sts):
            metric_verdict[mname] = {"status": "refuted", "refs": refs}
        else:
            metric_verdict[mname] = {"status": "unknown", "refs": refs}

    con.close()
    return {
        "datasets": ds_verdict,
        "fields": {f"{k[0]}.{k[1]}": v for k, v in field_verdict.items()},
        "grains": grain_verdict,
        "joins": join_verdict,
        "metrics": metric_verdict,
    }


def _prune_eob_conditional_and_annotations(
    node: Any, kept_cols: set[str], concepts: dict[str, dict], rels: dict[str, list[str]]
) -> None:
    if isinstance(node, dict):
        if isinstance(node.get("custom_extensions"), list):
            new_ces = []
            for ce in node["custom_extensions"]:
                if isinstance(ce, dict) and ce.get("vendor_name") == "EOB":
                    raw = ce.get("data")
                    try:
                        parsed = dict(raw) if isinstance(raw, dict) else json.loads(raw or "{}")
                    except Exception:
                        parsed = {}
                    modified = False
                    if isinstance(parsed.get("conditional_mappings"), list):
                        kept_cms = []
                        for cm in parsed["conditional_mappings"]:
                            if not isinstance(cm, dict):
                                continue
                            t = cm.get("target")
                            roles = cm.get("roles") if isinstance(cm.get("roles"), dict) else {}
                            target_ok = (t in rels and set(roles.keys()) == set(rels[t])) or (t in concepts)
                            cols_ok = all(isinstance(v, str) and v in kept_cols for v in roles.values())
                            if target_ok and cols_ok:
                                kept_cms.append(cm)
                        if len(kept_cms) != len(parsed["conditional_mappings"]):
                            modified = True
                        if kept_cms:
                            parsed["conditional_mappings"] = kept_cms
                        else:
                            parsed.pop("conditional_mappings", None)
                            modified = True
                    if isinstance(parsed.get("annotations"), list):
                        kept_anns = [
                            a for a in parsed["annotations"]
                            if isinstance(a, dict) and (a.get("target") in concepts or a.get("target") in rels)
                        ]
                        if len(kept_anns) != len(parsed["annotations"]):
                            modified = True
                        if kept_anns:
                            parsed["annotations"] = kept_anns
                        else:
                            parsed.pop("annotations", None)
                            modified = True
                    if parsed:
                        if modified:
                            ce = dict(ce)
                            ce["data"] = json.dumps(parsed, ensure_ascii=False)
                        new_ces.append(ce)
                else:
                    new_ces.append(ce)
            if new_ces:
                node["custom_extensions"] = new_ces
            else:
                node.pop("custom_extensions", None)
        for k, v in node.items():
            if k != "custom_extensions":
                _prune_eob_conditional_and_annotations(v, kept_cols, concepts, rels)
    elif isinstance(node, list):
        for x in node:
            _prune_eob_conditional_and_annotations(x, kept_cols, concepts, rels)


def _prune_mapping_and_ontology(
    sm_doc: dict, on_doc: dict, mp_doc: dict, kept_datasets: set[str], kept_fields: set[tuple[str, str]]
) -> tuple[dict, dict]:
    """Dependency-closure cleanup on mapping.yaml, ontology.yaml, and EOB blocks keeping Ossie & check_eob 100% valid."""
    mp = copy.deepcopy(mp_doc)
    on = copy.deepcopy(on_doc)
    kept_cols = {f"{d}.{f}" for d, f in kept_fields}

    orig_concepts = {
        str(c["concept"]): c
        for c in (on.get("ontology") or [])
        if isinstance(c, dict) and c.get("concept")
    }

    def _rel_player(concepts_map: dict[str, dict], concept: str | None, rel_name: str) -> str | None:
        if not concept or concept not in concepts_map:
            return None
        for r in concepts_map[concept].get("relationships") or []:
            if r.get("name") == rel_name:
                roles = r.get("roles") or []
                if roles and isinstance(roles[-1], dict):
                    return roles[-1].get("concept")
        return None

    def clean_rm_expr(rm: Any) -> dict | None:
        if not isinstance(rm, dict):
            return None
        rm2 = copy.deepcopy(rm)
        has_own_expr = isinstance(rm2.get("expression"), str)
        if has_own_expr and rm2["expression"] not in kept_cols:
            return None
        if isinstance(rm2.get("referent_mappings"), list):
            subs = [x for x in (clean_rm_expr(sub) for sub in rm2["referent_mappings"]) if x is not None]
            if subs:
                rm2["referent_mappings"] = subs
            else:
                rm2.pop("referent_mappings", None)
                if not has_own_expr:
                    return None
        return rm2

    def clean_om_expr(om: Any) -> dict | None:
        if not isinstance(om, dict):
            return None
        om2 = copy.deepcopy(om)
        has_own_expr = isinstance(om2.get("expression"), str)
        if has_own_expr and om2["expression"] not in kept_cols:
            return None
        if isinstance(om2.get("referent_mappings"), list):
            rms = [x for x in (clean_rm_expr(rm) for rm in om2["referent_mappings"]) if x is not None]
            if rms:
                om2["referent_mappings"] = rms
            else:
                om2.pop("referent_mappings", None)
                if not has_own_expr:
                    return None
        return om2

    map_key = "concept_mappings" if "concept_mappings" in mp else "mappings"
    pass1_mappings = []
    grounded_concepts: set[str] = set()

    def _collect_concepts_rm(rm: dict, parent_c: str | None) -> None:
        rname = rm.get("relationship")
        player = _rel_player(orig_concepts, parent_c, rname) if rname else None
        if player and player in orig_concepts:
            grounded_concepts.add(player)
        for sub in rm.get("referent_mappings") or []:
            if isinstance(sub, dict):
                _collect_concepts_rm(sub, player)

    def _collect_concepts_om(om: dict, default_c: str | None) -> None:
        c = str(om.get("concept") or default_c or "")
        if c and c in orig_concepts:
            grounded_concepts.add(c)
        for rm in om.get("referent_mappings") or []:
            if isinstance(rm, dict):
                _collect_concepts_rm(rm, c)

    for m_item in mp.get(map_key) or []:
        if not isinstance(m_item, dict):
            continue
        item2 = copy.deepcopy(m_item)
        parent_c = str(item2.get("concept") or "")
        if isinstance(item2.get("object_mappings"), list):
            item2["object_mappings"] = [x for x in (clean_om_expr(om) for om in item2["object_mappings"]) if x is not None]
        if isinstance(item2.get("link_mappings"), list):
            lms = []
            for lm in item2["link_mappings"]:
                if not isinstance(lm, dict):
                    continue
                lm2 = copy.deepcopy(lm)
                if "object_mapping" in lm2:
                    com = clean_om_expr(lm2["object_mapping"])
                    if com is None:
                        continue
                    lm2["object_mapping"] = com
                if isinstance(lm2.get("children"), list):
                    ch2 = []
                    for ch in lm2["children"]:
                        if not isinstance(ch, dict):
                            continue
                        if "object_mapping" in ch:
                            ccom = clean_om_expr(ch["object_mapping"])
                            if ccom is None:
                                continue
                            ch_c = copy.deepcopy(ch)
                            ch_c["object_mapping"] = ccom
                            ch2.append(ch_c)
                        else:
                            ch2.append(ch)
                    if ch2:
                        lm2["children"] = ch2
                    else:
                        continue
                lms.append(lm2)
            item2["link_mappings"] = lms

        if item2.get("object_mappings") or item2.get("link_mappings"):
            if not item2.get("object_mappings"):
                item2.pop("object_mappings", None)
            if not item2.get("link_mappings"):
                item2.pop("link_mappings", None)
            pass1_mappings.append(item2)
            if parent_c in orig_concepts:
                grounded_concepts.add(parent_c)
            for om in item2.get("object_mappings") or []:
                _collect_concepts_om(om, parent_c)
            for lm in item2.get("link_mappings") or []:
                if isinstance(lm.get("object_mapping"), dict):
                    _collect_concepts_om(lm["object_mapping"], parent_c)
                for ch in lm.get("children") or []:
                    ch_rel = ch.get("relationship")
                    ch_player = _rel_player(orig_concepts, parent_c, ch_rel) if ch_rel else None
                    if ch_player and ch_player in orig_concepts:
                        grounded_concepts.add(ch_player)
                    if isinstance(ch.get("object_mapping"), dict):
                        _collect_concepts_om(ch["object_mapping"], ch_player)

    def _collect_cond_concepts(node: Any) -> None:
        if isinstance(node, dict):
            for ce in node.get("custom_extensions") or []:
                if isinstance(ce, dict) and ce.get("vendor_name") == "EOB":
                    raw = ce.get("data")
                    try:
                        parsed = raw if isinstance(raw, dict) else json.loads(raw or "{}")
                    except Exception:
                        parsed = {}
                    for cm in parsed.get("conditional_mappings") or []:
                        if not isinstance(cm, dict):
                            continue
                        roles = cm.get("roles") if isinstance(cm.get("roles"), dict) else {}
                        if roles and all(isinstance(v, str) and v in kept_cols for v in roles.values()):
                            t = str(cm.get("target") or "")
                            if t in orig_concepts:
                                grounded_concepts.add(t)
                            elif "." in t:
                                c0, r0 = t.split(".", 1)
                                if c0 in orig_concepts:
                                    grounded_concepts.add(c0)
                                    for r in orig_concepts[c0].get("relationships") or []:
                                        if r.get("name") == r0:
                                            for rl in r.get("roles") or []:
                                                rc = rl.get("concept") if isinstance(rl, dict) else None
                                                if rc in orig_concepts:
                                                    grounded_concepts.add(rc)
            for k, v in node.items():
                if k != "custom_extensions":
                    _collect_cond_concepts(v)
        elif isinstance(node, list):
            for x in node:
                _collect_cond_concepts(x)

    _collect_cond_concepts(sm_doc)
    _collect_cond_concepts(mp)

    keep_c: set[str] = set(grounded_concepts)
    changed = True
    while changed:
        changed = False
        for cname in list(keep_c):
            c = orig_concepts.get(cname)
            if not c:
                continue
            for par in c.get("extends") or []:
                if par in orig_concepts and par not in keep_c:
                    keep_c.add(par)
                    changed = True
            for rel in c.get("relationships") or []:
                for role in rel.get("roles") or []:
                    rc = role.get("concept") if isinstance(role, dict) else None
                    if rc in orig_concepts and orig_concepts[rc].get("type") == "ValueType" and rc not in keep_c:
                        keep_c.add(rc)
                        changed = True

    if not keep_c and kept_datasets:
        for c in on.get("ontology") or []:
            if isinstance(c, dict) and c.get("concept") and c.get("type") == "ValueType":
                keep_c.add(str(c["concept"]))
        for c in on.get("ontology") or []:
            if isinstance(c, dict) and c.get("concept") and c.get("type") != "ValueType":
                keep_c.add(str(c["concept"]))
                break
        if not keep_c and orig_concepts:
            keep_c.add(next(iter(orig_concepts)))

    new_onto_list = []
    for c in on.get("ontology") or []:
        if not isinstance(c, dict) or str(c.get("concept")) not in keep_c:
            continue
        c2 = copy.deepcopy(c)
        if isinstance(c2.get("relationships"), list):
            kept_rels = []
            kept_rel_names = set()
            for r in c2["relationships"]:
                roles = r.get("roles") or []
                if all(
                    (not isinstance(rl, dict))
                    or (rl.get("concept") in keep_c)
                    or (rl.get("concept") in BUILTIN_ONTOLOGY_TYPES)
                    or (rl.get("concept") not in orig_concepts)
                    for rl in roles
                ):
                    kept_rels.append(r)
                    if r.get("name"):
                        kept_rel_names.add(r["name"])
            if kept_rels:
                c2["relationships"] = kept_rels
            else:
                c2.pop("relationships", None)
            if isinstance(c2.get("identify_by"), list):
                ib = [x for x in c2["identify_by"] if x in kept_rel_names]
                if ib:
                    c2["identify_by"] = ib
                else:
                    c2.pop("identify_by", None)
        new_onto_list.append(c2)
    on["ontology"] = new_onto_list

    final_concepts = {str(c["concept"]): c for c in on["ontology"] if isinstance(c, dict) and c.get("concept")}
    final_rels = {
        f"{c['concept']}.{r['name']}": [c["concept"]] + [x.get("name", x["concept"]) for x in r.get("roles", [])]
        for c in on["ontology"]
        for r in c.get("relationships", [])
    }

    def check_prune_rm(rm: dict, concept: str | None) -> dict | None:
        rname = rm.get("relationship")
        key = f"{concept}.{rname}"
        if not concept or key not in final_rels:
            return None
        player = _rel_player(final_concepts, concept, rname) or final_rels[key][-1]
        rm2 = copy.deepcopy(rm)
        if isinstance(rm2.get("referent_mappings"), list):
            subs = [x for x in (check_prune_rm(sub, player) for sub in rm2["referent_mappings"]) if x is not None]
            if subs:
                rm2["referent_mappings"] = subs
            else:
                rm2.pop("referent_mappings", None)
                if not isinstance(rm2.get("expression"), str):
                    return None
        return rm2

    def check_prune_om(om: dict, concept: str | None) -> dict | None:
        c = om.get("concept", concept)
        if c not in final_concepts and c not in BUILTIN_ONTOLOGY_TYPES:
            return None
        om2 = copy.deepcopy(om)
        if isinstance(om2.get("referent_mappings"), list):
            rms = [x for x in (check_prune_rm(rm, c) for rm in om2["referent_mappings"]) if x is not None]
            if rms:
                om2["referent_mappings"] = rms
            else:
                om2.pop("referent_mappings", None)
                if not isinstance(om2.get("expression"), str):
                    return None
        return om2

    final_mappings = []
    for cm in pass1_mappings:
        c = cm.get("concept")
        if c not in final_concepts:
            continue
        cm2 = copy.deepcopy(cm)
        if isinstance(cm2.get("object_mappings"), list):
            oms = [x for x in (check_prune_om(om, c) for om in cm2["object_mappings"]) if x is not None]
            if oms:
                cm2["object_mappings"] = oms
            else:
                cm2.pop("object_mappings", None)
        if isinstance(cm2.get("link_mappings"), list):
            lms = []
            for lm in cm2["link_mappings"]:
                om0 = check_prune_om(lm.get("object_mapping") or {}, c)
                if om0 is None:
                    continue
                lm2 = copy.deepcopy(lm)
                lm2["object_mapping"] = om0
                if isinstance(lm2.get("children"), list):
                    ch_kept = []
                    for ch in lm2["children"]:
                        if f"{c}.{ch.get('relationship')}" not in final_rels:
                            continue
                        om_ch = check_prune_om(ch.get("object_mapping") or {}, None)
                        if om_ch is None:
                            continue
                        ch2 = copy.deepcopy(ch)
                        ch2["object_mapping"] = om_ch
                        ch_kept.append(ch2)
                    if not ch_kept:
                        continue
                    lm2["children"] = ch_kept
                lms.append(lm2)
            if lms:
                cm2["link_mappings"] = lms
            else:
                cm2.pop("link_mappings", None)
        if cm2.get("object_mappings") or cm2.get("link_mappings"):
            final_mappings.append(cm2)

    mp[map_key] = final_mappings
    _prune_eob_conditional_and_annotations(sm_doc, kept_cols, final_concepts, final_rels)
    _prune_eob_conditional_and_annotations(mp, kept_cols, final_concepts, final_rels)
    return on, mp


def check_semantic_closure(sm: dict) -> list[str]:
    """Verify zero dangling primary_key, unique_keys, EOB.grain, relationship columns, or metric qualified refs."""
    errs: list[str] = []
    ds_fields = {
        str(ds.get("name") or ""): {str(f.get("name") or "") for f in (ds.get("fields") or [])}
        for ds in (sm.get("datasets") or [])
    }
    for ds in sm.get("datasets") or []:
        dn = str(ds.get("name") or "")
        fset = ds_fields[dn]
        pk = ds.get("primary_key")
        if isinstance(pk, str):
            pk = [pk]
        if isinstance(pk, list):
            for c in pk:
                if str(c) not in fset:
                    errs.append(f"dangling_primary_key:{dn}.{c}")
        for uk in ds.get("unique_keys") or []:
            uk_l = [uk] if isinstance(uk, str) else (uk if isinstance(uk, list) else [])
            for c in uk_l:
                if str(c) not in fset:
                    errs.append(f"dangling_unique_key:{dn}.{c}")
        gr = parse_eob(ds).get("grain")
        if isinstance(gr, str):
            gr = [gr]
        if isinstance(gr, list):
            for c in gr:
                if str(c) not in fset:
                    errs.append(f"dangling_eob_grain:{dn}.{c}")
    for rel in sm.get("relationships") or []:
        rn = str(rel.get("name") or "")
        fd, td = str(rel.get("from") or ""), str(rel.get("to") or "")
        if fd not in ds_fields or td not in ds_fields:
            errs.append(f"dangling_rel_ds:{rn}")
            continue
        for c in rel.get("from_columns") or []:
            if str(c) not in ds_fields[fd]:
                errs.append(f"dangling_rel_from:{rn}:{fd}.{c}")
        for c in rel.get("to_columns") or []:
            if str(c) not in ds_fields[td]:
                errs.append(f"dangling_rel_to:{rn}:{td}.{c}")
    ds_names = list(ds_fields.keys())
    for met in sm.get("metrics") or []:
        mn = str(met.get("name") or "")
        refs = _extract_metric_refs(_get_metric_expr_str(met), ds_names)
        for dn, cn in refs:
            if dn not in ds_fields or cn not in ds_fields[dn]:
                errs.append(f"dangling_metric_ref:{mn}:{dn}.{cn}")
    return errs


def _prune_dataset_keys(ds2: dict, dname: str, kept_fields: set[tuple[str, str]], keep_grain: bool) -> None:
    """Prune primary_key, EOB.grain, and unique_keys against surviving kept_fields (fixes P0 dangling unique_keys)."""
    if not keep_grain:
        ds2.pop("primary_key", None)
        e_ds = parse_eob(ds2)
        if "grain" in e_ds:
            e_ds.pop("grain", None)
            set_eob(ds2, e_ds)
    else:
        pk = ds2.get("primary_key")
        if isinstance(pk, str):
            pk = [pk]
        if isinstance(pk, list) and not all((dname, str(c)) in kept_fields for c in pk):
            ds2.pop("primary_key", None)
        e_ds = parse_eob(ds2)
        gr = e_ds.get("grain")
        if isinstance(gr, str):
            gr = [gr]
        if isinstance(gr, list) and not all((dname, str(c)) in kept_fields for c in gr):
            e_ds.pop("grain", None)
            set_eob(ds2, e_ds)

    # Always prune unique_keys against kept_fields (and drop if dataset's own primary grain was refuted in hard/dual)
    if isinstance(ds2.get("unique_keys"), list):
        kept_uks = []
        for uk in ds2["unique_keys"]:
            uk_l = [uk] if isinstance(uk, str) else (uk if isinstance(uk, list) else [])
            if uk_l and all((dname, str(c)) in kept_fields for c in uk_l):
                kept_uks.append(uk)
        if kept_uks:
            ds2["unique_keys"] = kept_uks
        else:
            ds2.pop("unique_keys", None)


def compile_variants(
    sm_raw: dict, on_raw: dict, mp_raw: dict, verdicts: dict, seed: int = 42
) -> dict[str, tuple[dict, dict, dict, dict]]:
    """Compile (`hard`, `dual`, `rand`) from sanitized docs + verdicts."""
    sm0 = sanitize_doc(sm_raw)
    on0 = sanitize_doc(on_raw)
    mp0 = sanitize_doc(mp_raw)

    def build_contract(mode: str) -> tuple[dict, dict, dict, dict]:
        sm = copy.deepcopy(sm0)
        kept_datasets: set[str] = set()
        kept_fields: set[tuple[str, str]] = set()
        stats = {
            "datasets_kept": 0, "fields_kept": 0,
            "grains_kept": 0, "joins_kept": 0, "metrics_kept": 0, "caveats_added": 0,
        }

        new_ds = []
        for idx, ds in enumerate(sm.get("datasets") or []):
            dname = str(ds.get("name") or f"ds_{idx}")
            dv = verdicts["datasets"].get(dname, {"status": "unknown"})
            if dv["status"] == "refuted":
                continue
            if mode == "hard" and dv["status"] != "verified":
                continue
            ds2 = copy.deepcopy(ds)
            kept_datasets.add(dname)
            stats["datasets_kept"] += 1

            new_flds = []
            renamed_notes = []
            for f in ds2.get("fields") or []:
                fname = str(f.get("name") or "")
                fv = verdicts["fields"].get(f"{dname}.{fname}", {"status": "unknown"})
                if fv["status"] == "refuted":
                    continue
                if mode == "hard" and fv["status"] != "verified":
                    continue
                f2 = copy.deepcopy(f)
                if fv.get("renamed") and fv.get("raw_col"):
                    raw_c = fv["raw_col"]
                    f2["expression"] = {"dialects": [{"dialect": "ANSI_SQL", "expression": qcol(raw_c)}]}
                    renamed_notes.append(f"{fname}->{raw_c}")
                new_flds.append(f2)
                kept_fields.add((dname, fname))
                stats["fields_kept"] += 1
            ds2["fields"] = new_flds

            gv = verdicts["grains"].get(dname)
            grain_cols = gv.get("grain") if isinstance(gv, dict) else None
            grain_ok = bool(gv and gv["status"] == "verified" and grain_cols and all((dname, str(g)) in kept_fields for g in grain_cols))
            _prune_dataset_keys(ds2, dname, kept_fields, keep_grain=grain_ok)
            if grain_ok:
                stats["grains_kept"] += 1

            if mode == "dual":
                if renamed_notes:
                    append_ai_instruction(
                        ds2,
                        f"[Raw-Spelling Guard] Logical field aliases map to exact source columns ({', '.join(renamed_notes[:6])}); preserve raw spellings when matching source values.",
                    )
                    stats["caveats_added"] += 1
                if dv.get("has_where"):
                    append_ai_instruction(
                        ds2,
                        "[Overridable Scope] Dataset SQL includes a default WHERE filter; treat it as overridable and check the current query's exact scope against ./lake/.",
                    )
                    stats["caveats_added"] += 1
                if dv["status"] == "unknown":
                    append_ai_instruction(
                        ds2,
                        "[Unverified Format] Raw file format or derived SQL transform was not mechanically verified; inspect raw file directly in ./lake/ before trusting schema/parse assumptions.",
                    )
                    stats["caveats_added"] += 1
            new_ds.append(ds2)
        sm["datasets"] = new_ds

        new_rels = []
        unknown_join_notes = []
        m2m_join_notes = []
        for r_idx, rel in enumerate(sm.get("relationships") or []):
            rname = str(rel.get("name") or f"rel_{r_idx}")
            f_ds, t_ds = str(rel.get("from") or ""), str(rel.get("to") or "")
            f_cols = rel.get("from_columns") or []
            t_cols = rel.get("to_columns") or []
            jv = verdicts["joins"].get(rname, {"status": "unknown"})
            if f_ds not in kept_datasets or t_ds not in kept_datasets:
                continue
            cols_present = (
                len(f_cols) == len(t_cols)
                and len(f_cols) > 0
                and all((f_ds, str(c)) in kept_fields for c in f_cols)
                and all((t_ds, str(c)) in kept_fields for c in t_cols)
            )
            if jv["status"] == "verified" and cols_present:
                rel2 = copy.deepcopy(rel)
                if mode == "dual" and jv.get("is_m2m"):
                    m2m_join_notes.append(f"{rname} ({f_ds}->{t_ds}, max_mult={jv.get('max_m')})")
                new_rels.append(rel2)
                stats["joins_kept"] += 1
            elif mode == "dual" and jv["status"] == "unknown":
                unknown_join_notes.append(f"{rname} ({f_ds}->{t_ds}: {jv.get('reason')})")
        if new_rels:
            sm["relationships"] = new_rels
        else:
            sm.pop("relationships", None)

        if mode == "dual" and m2m_join_notes:
            append_ai_instruction(
                sm,
                f"[M:N Aggregation Guard] Verified many-to-many joins (deduplicate or pre-aggregate before summing): {'; '.join(m2m_join_notes[:8])}.",
            )
            stats["caveats_added"] += 1
        if mode == "dual" and unknown_join_notes:
            append_ai_instruction(
                sm,
                f"[Unverified/Ambiguous Joins Withheld] Verify directly on ./lake/ before joining: {'; '.join(unknown_join_notes[:8])}.",
            )
            stats["caveats_added"] += 1

        # Metrics: enforce BOTH dataset AND field dependency closure!
        new_mets = []
        for m_idx, met in enumerate(sm.get("metrics") or []):
            mname = str(met.get("name") or f"met_{m_idx}")
            mv = verdicts["metrics"].get(mname, {"status": "unknown"})
            if mv["status"] == "verified":
                refs = mv.get("refs") or []
                if refs and all((dn, cn) in kept_fields for dn, cn in refs):
                    new_mets.append(copy.deepcopy(met))
                    stats["metrics_kept"] += 1
        if new_mets:
            sm["metrics"] = new_mets
        else:
            sm.pop("metrics", None)

        on, mp = _prune_mapping_and_ontology(sm, on0, mp0, kept_datasets, kept_fields)
        closure_errs = check_semantic_closure(sm)
        assert not closure_errs, f"{mode} semantic closure failed: {closure_errs[:5]}"
        return sm, on, mp, stats

    hard_res = build_contract("hard")
    dual_res = build_contract("dual")

    # ------------------------------------------------------------------
    # Constraint-Matched, Dependency-Closed Random Pruning Control (`rand`)
    # ------------------------------------------------------------------
    def build_rand(target_stats: dict) -> tuple[dict, dict, dict, dict]:
        rng = random.Random(seed)
        sm = copy.deepcopy(sm0)
        dsets = sm.get("datasets") or []
        all_ds_names = [str(ds.get("name") or f"ds_{i}") for i, ds in enumerate(dsets)]
        all_ds_fsets = {
            all_ds_names[i]: {str(f.get("name") or "") for f in (ds.get("fields") or [])}
            for i, ds in enumerate(dsets)
        }
        ds_has_grain = {
            all_ds_names[i]: bool(ds.get("primary_key") or parse_eob(ds).get("grain"))
            for i, ds in enumerate(dsets)
        }

        # Precompute valid candidate joins and metrics with their exact (ds, field) dependencies
        all_rels = []
        for r in sm.get("relationships") or []:
            fd, td = str(r.get("from") or ""), str(r.get("to") or "")
            fc, tc = r.get("from_columns") or [], r.get("to_columns") or []
            if fd in all_ds_fsets and td in all_ds_fsets and len(fc) == len(tc) > 0:
                if all(str(c) in all_ds_fsets[fd] for c in fc) and all(str(c) in all_ds_fsets[td] for c in tc):
                    all_rels.append(r)

        all_mets: list[tuple[dict, list[tuple[str, str]]]] = []
        for m in sm.get("metrics") or []:
            refs = _extract_metric_refs(_get_metric_expr_str(m), all_ds_names)
            if refs and all(dn in all_ds_fsets and cn in all_ds_fsets[dn] for dn, cn in refs):
                all_mets.append((m, refs))

        k_ds = min(len(dsets), max(1, target_stats["datasets_kept"])) if dsets else 0
        tgt_f = target_stats["fields_kept"]
        tgt_g = target_stats["grains_kept"]
        tgt_j = target_stats["joins_kept"]
        tgt_m = target_stats["metrics_kept"]

        # Multi-draw feasible subset selection (300 seeded draws) so we don't accidentally drop big fact tables
        # and silently starve field/grain/join/metric quotas!
        best_idx_set: set[int] = set()
        best_score: tuple[int, int, int] | None = None
        n_draws = 1 if (k_ds == 0 or k_ds == len(dsets)) else 300
        for _ in range(n_draws):
            cand_idx = set(range(len(dsets))) if k_ds == len(dsets) else (set(rng.sample(range(len(dsets)), k_ds)) if k_ds > 0 else set())
            cand_names = {all_ds_names[i] for i in cand_idx}
            av_f = sum(len(all_ds_fsets[n]) for n in cand_names)
            av_g = sum(1 for n in cand_names if ds_has_grain[n])
            av_j = sum(1 for r in all_rels if str(r["from"]) in cand_names and str(r["to"]) in cand_names)
            av_m = sum(1 for _m, refs in all_mets if all(dn in cand_names for dn, _cn in refs))
            # Penalty for failing any quota (0 means 100% feasible!)
            shortfall = (
                max(0, tgt_f - av_f) * 2
                + max(0, tgt_g - av_g) * 50
                + max(0, tgt_j - av_j) * 50
                + max(0, tgt_m - av_m) * 50
            )
            score = (shortfall, abs(av_f - tgt_f), abs(av_j - tgt_j))
            if best_score is None or score < best_score:
                best_score = score
                best_idx_set = cand_idx
            if shortfall == 0 and av_f >= tgt_f:
                # Found a completely feasible random subset!
                break

        kept_datasets = {all_ds_names[i] for i in best_idx_set}
        new_ds = [copy.deepcopy(dsets[i]) for i in range(len(dsets)) if i in best_idx_set]
        protected_fields: set[tuple[str, str]] = set()

        # 1. Sample grains randomly to match tgt_g
        grain_candidates = [ds2 for ds2 in new_ds if ds2.get("primary_key") or parse_eob(ds2).get("grain")]
        k_gr = min(len(grain_candidates), tgt_g)
        keep_gr_ids = set(rng.sample(range(len(grain_candidates)), k_gr)) if k_gr > 0 else set()
        kept_grain_ds: set[str] = set()
        for gi, ds2 in enumerate(grain_candidates):
            dn = str(ds2.get("name") or "")
            if gi in keep_gr_ids:
                kept_grain_ds.add(dn)
                g = parse_eob(ds2).get("grain") or ds2.get("primary_key") or []
                if isinstance(g, str):
                    g = [g]
                for c in g:
                    protected_fields.add((dn, str(c)))

        # 2. Sample joins randomly to match tgt_j & protect join columns
        avail_rels = [r for r in all_rels if str(r["from"]) in kept_datasets and str(r["to"]) in kept_datasets]
        k_rel = min(len(avail_rels), tgt_j)
        kept_rels = [copy.deepcopy(r) for r in (rng.sample(avail_rels, k_rel) if k_rel > 0 else [])]
        for r in kept_rels:
            for c in r.get("from_columns") or []:
                protected_fields.add((str(r["from"]), str(c)))
            for c in r.get("to_columns") or []:
                protected_fields.add((str(r["to"]), str(c)))
        if kept_rels:
            sm["relationships"] = kept_rels
        else:
            sm.pop("relationships", None)

        # 3. Sample metrics ONLY from dependency-satisfied metrics & protect metric columns BEFORE field pruning!
        avail_mets = [(m, refs) for m, refs in all_mets if all(dn in kept_datasets for dn, _cn in refs)]
        k_met = min(len(avail_mets), tgt_m)
        chosen_mets = rng.sample(avail_mets, k_met) if k_met > 0 else []
        kept_mets = []
        for m, refs in chosen_mets:
            kept_mets.append(copy.deepcopy(m))
            for dn, cn in refs:
                protected_fields.add((dn, cn))
        if kept_mets:
            sm["metrics"] = kept_mets
        else:
            sm.pop("metrics", None)

        # 4. Prune fields randomly to match tgt_f while protecting grain, join, metric, and >=1 field/dataset
        all_field_slots: list[tuple[str, str]] = []
        for ds2 in new_ds:
            dn = str(ds2.get("name") or "")
            flds = ds2.get("fields") or []
            if flds and not any((dn, str(f.get("name") or "")) in protected_fields for f in flds):
                protected_fields.add((dn, str(flds[0].get("name") or "")))
            for f in flds:
                all_field_slots.append((dn, str(f.get("name") or "")))

        if len(all_field_slots) > tgt_f:
            droppable = [slot for slot in all_field_slots if slot not in protected_fields]
            need_drop = min(len(droppable), len(all_field_slots) - tgt_f)
            to_drop = set(rng.sample(droppable, need_drop)) if need_drop > 0 else set()
        else:
            to_drop = set()

        kept_fields: set[tuple[str, str]] = set()
        for ds2 in new_ds:
            dn = str(ds2.get("name") or "")
            ds2["fields"] = [f for f in (ds2.get("fields") or []) if (dn, str(f.get("name") or "")) not in to_drop]
            for f in ds2["fields"]:
                kept_fields.add((dn, str(f.get("name") or "")))
            _prune_dataset_keys(ds2, dn, kept_fields, keep_grain=(dn in kept_grain_ds))
        sm["datasets"] = new_ds

        on, mp = _prune_mapping_and_ontology(sm, on0, mp0, kept_datasets, kept_fields)
        closure_errs = check_semantic_closure(sm)
        assert not closure_errs, f"rand semantic closure failed: {closure_errs[:5]}"
        r_stats = {
            "datasets_kept": len(new_ds), "fields_kept": len(kept_fields),
            "grains_kept": k_gr, "joins_kept": len(kept_rels), "metrics_kept": len(kept_mets),
            "match_delta_vs_hard": {
                "datasets": len(new_ds) - target_stats["datasets_kept"],
                "fields": len(kept_fields) - target_stats["fields_kept"],
                "grains": k_gr - target_stats["grains_kept"],
                "joins": len(kept_rels) - target_stats["joins_kept"],
                "metrics": len(kept_mets) - target_stats["metrics_kept"],
            },
        }
        return sm, on, mp, r_stats

    rand_res = build_rand(hard_res[3])
    return {"hard": hard_res, "dual": dual_res, "rand": rand_res}


def validate_ossie_eob(out_dir: Path, unit: str, harness_dir: Path, py_exe: str) -> tuple[bool, dict]:
    ossie_dir = harness_dir / "guide" / "ossie"
    check_eob = harness_dir / "guide" / "check_eob.py"
    res = {}
    ok = True
    for kind, schema in (("semantic_model", None), ("ontology", "ontology/ontology.json"), ("mapping", "ontology/mapping.json")):
        p = out_dir / f"{unit}.{kind}.yaml"
        if not p.exists():
            res[kind] = "MISSING"
            ok = False
            continue
        cmd = [py_exe, str(ossie_dir / "validation" / "validate.py")]
        if schema:
            cmd += ["--schema", str(ossie_dir / schema)]
        cmd.append(str(p))
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            passed = "Validation PASSED" in r.stdout
            res[kind] = "PASSED" if passed else (r.stdout + r.stderr)[-220:]
        except subprocess.TimeoutExpired:
            passed = False
            res[kind] = "TIMEOUT_60S"
        ok = ok and passed
    try:
        r_ck = subprocess.run([py_exe, str(check_eob), str(out_dir), unit], capture_output=True, text=True, timeout=60)
        last_line = (r_ck.stdout.strip().splitlines() or [""])[-1]
    except subprocess.TimeoutExpired:
        last_line = "TIMEOUT_60S"
    res["check_eob"] = last_line
    ok = ok and last_line.endswith(" 0 errors")
    return ok, res


def write_eob_bundle(dst: Path, unit: str, sm: dict, on: dict, mp: dict) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for suf, doc in (("semantic_model.yaml", sm), ("ontology.yaml", on), ("mapping.yaml", mp)):
        (dst / f"{unit}.{suf}").write_text(fast_yaml_dump(doc), encoding="utf-8")


def run_selftest(harness_dir: Path, py_exe: str) -> None:
    """Comprehensive synthetic test covering ALL Codex P0/P1 proof obligations, typed replay, closure, and rand matching."""
    with tempfile.TemporaryDirectory(prefix="ob-contract-selftest-") as td:
        root = Path(td)
        lake = root / "lake"
        lake.mkdir()

        pd.DataFrame({"cust_id": ["001", "1", "C2", "C3"], "region": ["E", "W", "E", "W"], "amt": [10, 20, 30, 40], "tag_id": [1, 2, 1, 3], "store_id": [1.0, 2.0, 3.0, 1.0]}).to_parquet(lake / "orders.parquet", index=False)
        pd.DataFrame({"cust_id": ["001", "1", "C2", "C3"], "region": ["E", "W", "E", "W"], "name": ["A1", "A2", "B", "C"]}).to_csv(lake / "people.csv", index=False)
        pd.DataFrame({"id": [1, 2, 3], "label": ["X", "Y", "Z"]}).to_parquet(lake / "dim_a.parquet", index=False)
        pd.DataFrame({"id": [1, 2, 3], "label": ["P", "Q", "R"]}).to_parquet(lake / "dim_b.parquet", index=False)
        pd.DataFrame({"StoreID": [1, 2, 3], "sname": ["S1", "S2", "S3"]}).to_parquet(lake / "stores.parquet", index=False)
        pd.DataFrame({"Margin Multiplier": list(range(0, 20))}).to_parquet(lake / "slider_param.parquet", index=False)
        pd.DataFrame({"cust_id": ["001", "001", "C2", "C3"], "seg": ["S1", "S2", "S1", "S2"]}).to_parquet(lake / "segments.parquet", index=False)
        pd.DataFrame({"Sesason": ["Winter", "Summer"], "val": [100, 200]}).to_csv(lake / "transit.csv", index=False)
        pd.DataFrame({"Country": ["AFG", "ALB", "USA"], "1990": [0.3, 0.6, 0.8]}).to_csv(lake / "hdi.csv", index=False)
        # "OrderDate - Copy" + DATE vs midnight TIMESTAMP + strptime field expression + PIVOT CTE!
        pd.DataFrame({"OrderDate - Copy": ["2020-01-01 00:00:00", "2020-01-02 00:00:00"], "raw_mdy": ["01/01/2020", "01/02/2020"]}).to_csv(lake / "dates_raw.csv", index=False)
        pd.DataFrame({"Serial": ["F1", "F1", "F2", "F2"], "var": ["Model", "EventID", "Model", "EventID"], "val": ["M1", "10", "M2", "20"]}).to_csv(lake / "fans_long.csv", index=False)
        # Sparse join table (only 1 of 20 matches = 5% -> must be `unknown`, NOT `refuted`!)
        pd.DataFrame({"k": [f"K{i}" for i in range(20)]}).to_parquet(lake / "sparse_l.parquet", index=False)
        pd.DataFrame({"k": ["K0", "OTHER1", "OTHER2"]}).to_parquet(lake / "sparse_r.parquet", index=False)

        sm = {
            "version": "0.2.0.dev0", "name": "synth", "description": "Synthetic v3 test",
            "datasets": [
                {
                    "name": "orders", "source": "SELECT * FROM orders WHERE amt > 0", "primary_key": ["cust_id", "region"],
                    "unique_keys": [["cust_id", "region"], ["ghost_col"]],  # ghost_col UK MUST be pruned!
                    "fields": [
                        {"name": "cust_id", "datatype": "String", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "cust_id"}]}},
                        {"name": "region", "datatype": "String", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "region"}]}},
                        {"name": "amt", "datatype": "Integer", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "amt"}]}},
                        {"name": "tag_id", "datatype": "Integer", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "tag_id"}]}},
                        {"name": "store_id", "datatype": "Float", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "store_id"}]}},
                        {"name": "ghost_col", "datatype": "String", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "ghost_col"}]}},
                    ],
                    "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"source_kind": "parquet", "raw": {"path": "orders.parquet"}, "grain": ["cust_id", "region"]})}],
                },
                {
                    # String IDs '001' vs '1' MUST remain distinct -> unique grain on cust_id!
                    "name": "people", "source": "people.csv", "primary_key": ["cust_id"],
                    "fields": [
                        {"name": "cust_id", "datatype": "String", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "cust_id"}]}},
                        {"name": "region", "datatype": "String", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "region"}]}},
                    ],
                    "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"source_kind": "csv", "raw": {"path": "people.csv"}, "grain": ["cust_id"]})}],
                },
                {
                    "name": "dim_a", "source": "dim_a", "primary_key": ["id"],
                    "fields": [{"name": "id", "datatype": "Integer", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "id"}]}}],
                    "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"source_kind": "parquet", "raw": {"path": "dim_a.parquet"}, "grain": ["id"]})}],
                },
                {
                    "name": "dim_b", "source": "dim_b", "primary_key": ["id"],
                    "fields": [{"name": "id", "datatype": "Integer", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "id"}]}}],
                    "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"source_kind": "parquet", "raw": {"path": "dim_b.parquet"}, "grain": ["id"]})}],
                },
                {
                    "name": "stores", "source": "stores", "primary_key": ["StoreID"],
                    "fields": [{"name": "StoreID", "datatype": "Integer", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "StoreID"}]}}],
                    "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"source_kind": "parquet", "raw": {"path": "stores.parquet"}, "grain": ["StoreID"]})}],
                },
                {
                    "name": "slider_param", "source": "slider_param", "primary_key": ["Margin Multiplier"],
                    "fields": [{"name": "Margin Multiplier", "datatype": "Integer", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": '"Margin Multiplier"'}]}}],
                    "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"source_kind": "parquet", "raw": {"path": "slider_param.parquet"}, "grain": ["Margin Multiplier"]})}],
                },
                {
                    "name": "segments", "source": "segments",
                    "fields": [{"name": "cust_id", "datatype": "String", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "cust_id"}]}}],
                    "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"source_kind": "parquet", "raw": {"path": "segments.parquet"}})}],
                },
                {
                    "name": "transit", "source": "transit",
                    "fields": [
                        {"name": "Season", "datatype": "String", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": '"Sesason"'}]}},
                        {"name": "val", "datatype": "Integer", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "val"}]}},
                    ],
                    "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"source_kind": "csv", "raw": {"path": "transit.csv"}, "parse": {"header": True, "header_row": 1, "skiprows": 0}})}],
                },
                {
                    "name": "hdi", "source": "hdi.csv",
                    "fields": [
                        {"name": "country", "datatype": "String", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": '"Country"'}]}},
                        {"name": "y1990", "datatype": "Decimal", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": '"1990"'}]}},
                    ],
                    "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"source_kind": "csv", "raw": {"path": "hdi.csv"}})}],
                },
                {
                    # Tests BOTH "OrderDate - Copy" (quoted Copy!) AND strptime logical field expression!
                    "name": "dates_copy",
                    "source": 'SELECT CAST("OrderDate - Copy" AS DATE) AS "OrderDate - Copy", raw_mdy FROM read_csv(\'lake/dates_raw.csv\', header=true, all_varchar=true)',
                    "primary_key": ["OrderDate - Copy"],
                    "fields": [
                        {"name": "OrderDate - Copy", "datatype": "Date", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": '"OrderDate - Copy"'}]}},
                        {"name": "parsed_mdy", "datatype": "Date", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "CAST(strptime(raw_mdy, '%m/%d/%Y') AS DATE)"}]}},
                    ],
                    "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"source_kind": "csv", "raw": {"path": "lake/dates_raw.csv"}, "grain": ["OrderDate - Copy"]})}],
                },
                {
                    # Tests PIVOT inside CTE (requires TEMP TABLE!) -> 2 rows, unique Serial!
                    "name": "fans_pivot",
                    "source": "WITH w AS (PIVOT (SELECT * FROM read_csv('lake/fans_long.csv', header=true, all_varchar=true)) ON var USING FIRST(val) GROUP BY Serial) SELECT Serial, Model, CAST(EventID AS INTEGER) AS EventID FROM w",
                    "primary_key": ["Serial"],
                    "fields": [
                        {"name": "Serial", "datatype": "String", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "Serial"}]}},
                        {"name": "EventID", "datatype": "Integer", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "EventID"}]}},
                    ],
                    "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"source_kind": "csv", "raw": {"path": "lake/fans_long.csv"}, "grain": ["Serial"]})}],
                },
                {
                    "name": "sparse_l", "source": "sparse_l.parquet", "primary_key": ["k"],
                    "fields": [{"name": "k", "datatype": "String", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "k"}]}}],
                    "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"source_kind": "parquet", "raw": {"path": "sparse_l.parquet"}, "grain": ["k"]})}],
                },
                {
                    "name": "sparse_r", "source": "sparse_r.parquet", "primary_key": ["k"],
                    "fields": [{"name": "k", "datatype": "String", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "k"}]}}],
                    "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"source_kind": "parquet", "raw": {"path": "sparse_r.parquet"}, "grain": ["k"]})}],
                },
            ],
            "relationships": [
                # Float 1.0 == Int 1 typed equality (NOT false zero_match!) & NOT competing with slider_param!
                {"name": "orders_to_stores_typed", "from": "orders", "to": "stores", "from_columns": ["store_id"], "to_columns": ["StoreID"]},
                # String '001' vs '1' exact match without fake fanout!
                {"name": "orders_to_people_strid", "from": "orders", "to": "people", "from_columns": ["cust_id"], "to_columns": ["cust_id"]},
                # Left-side fanout violation on one_to_many (segments has dup cust_id '001' on left)!
                {"name": "segments_to_people_left_fanout", "from": "segments", "to": "people", "from_columns": ["cust_id"], "to_columns": ["cust_id"],
                 "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"cardinality": "one_to_many"})}]},
                # Right-side fanout violation (orders -> segments declared many_to_one)
                {"name": "orders_to_segments_right_fanout", "from": "orders", "to": "segments", "from_columns": ["cust_id"], "to_columns": ["cust_id"],
                 "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"cardinality": "many_to_one"})}]},
                # Valid M:N
                {"name": "orders_to_segments_m2m", "from": "orders", "to": "segments", "from_columns": ["cust_id"], "to_columns": ["cust_id"],
                 "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"cardinality": "many_to_many"})}]},
                # Competing target
                {"name": "orders_to_dim_a_competing", "from": "orders", "to": "dim_a", "from_columns": ["tag_id"], "to_columns": ["id"]},
                # strptime DATE self-join on dates_copy
                {"name": "dates_mdy_to_copy", "from": "dates_copy", "to": "dates_copy", "from_columns": ["parsed_mdy"], "to_columns": ["OrderDate - Copy"]},
                # Sparse coverage (5%, no fanout -> unknown, NOT refuted!)
                {"name": "sparse_join", "from": "sparse_l", "to": "sparse_r", "from_columns": ["k"], "to_columns": ["k"]},
            ],
            "metrics": [
                {"name": "total_amt", "datatype": "Integer", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "SUM(orders.amt)"}]}},
                {"name": "broken_met", "datatype": "Integer", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "SUM(orders.ghost_col)"}]}},
            ],
        }
        on = {
            "version": "0.2.0.dev0", "name": "SynthOnto",
            "ontology": [
                {"concept": "Order", "type": "EntityType", "description": "Order",
                 "relationships": [
                     {"name": "ghost_label", "verbalizes": ["Order has GhostLabel"], "roles": [{"concept": "GhostLabel"}]},
                     {"name": "amount", "verbalizes": ["Order has Amount"], "roles": [{"concept": "Amount"}]},
                 ]},
                {"concept": "GhostLabel", "type": "ValueType", "description": "Ghost label"},
                {"concept": "Amount", "type": "ValueType", "description": "Amount"},
                {"concept": "TransitRow", "type": "EntityType", "description": "Transit"},
            ],
        }
        mp = {
            "version": "0.2.0.dev0", "name": "SynthMap",
            "ontology_ref": {"name": "SynthOnto", "iri": "./synth.ontology.yaml"},
            "semantic_model_ref": {"name": "synth", "iri": "./synth.semantic_model.yaml"},
            "concept_mappings": [
                {"concept": "Order", "object_mappings": [{"expression": "orders.cust_id", "referent_mappings": [
                    {"relationship": "ghost_label", "expression": "orders.ghost_col"},
                    {"relationship": "amount", "expression": "orders.amt"},
                ]}]},
                {"concept": "TransitRow", "object_mappings": [{"expression": "transit.Season"}]},
            ],
            "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"conditional_mappings": [
                {"target": "Order.ghost_label", "roles": {"Order": "orders.cust_id", "GhostLabel": "orders.ghost_col"}},
                {"target": "Order.amount", "roles": {"Order": "orders.cust_id", "Amount": "orders.amt"}},
            ]})}],
        }

        verdicts = verify_ontology(sm, on, mp, lake)
        assert verdicts["datasets"]["dates_copy"]["status"] == "verified", verdicts["datasets"]["dates_copy"]
        assert verdicts["datasets"]["fans_pivot"]["status"] == "verified", verdicts["datasets"]["fans_pivot"]
        assert verdicts["grains"]["people"]["status"] == "verified", verdicts["grains"]["people"]
        assert verdicts["grains"]["fans_pivot"]["status"] == "verified", verdicts["grains"]["fans_pivot"]
        assert verdicts["joins"]["orders_to_stores_typed"]["status"] == "verified", verdicts["joins"]["orders_to_stores_typed"]
        assert verdicts["joins"]["orders_to_people_strid"]["status"] == "verified", verdicts["joins"]["orders_to_people_strid"]
        assert verdicts["joins"]["dates_mdy_to_copy"]["status"] == "verified", verdicts["joins"]["dates_mdy_to_copy"]
        assert verdicts["joins"]["segments_to_people_left_fanout"]["status"] == "refuted", verdicts["joins"]["segments_to_people_left_fanout"]
        assert verdicts["joins"]["orders_to_segments_right_fanout"]["status"] == "refuted", verdicts["joins"]["orders_to_segments_right_fanout"]
        assert verdicts["joins"]["sparse_join"]["status"] == "unknown", verdicts["joins"]["sparse_join"]
        assert verdicts["joins"]["orders_to_dim_a_competing"]["status"] == "unknown", verdicts["joins"]["orders_to_dim_a_competing"]
        assert verdicts["joins"]["orders_to_segments_m2m"]["status"] == "verified", verdicts["joins"]["orders_to_segments_m2m"]
        assert verdicts["metrics"]["total_amt"]["status"] == "verified"
        assert verdicts["metrics"]["broken_met"]["status"] == "refuted"

        variants = compile_variants(sm, on, mp, verdicts, seed=42)
        for mode in ("hard", "dual", "rand"):
            sm_c, on_c, mp_c, st = variants[mode]
            assert not check_semantic_closure(sm_c)
            out_m = root / f"out_{mode}"
            write_eob_bundle(out_m, "synth", sm_c, on_c, mp_c)
            ok, vres = validate_ossie_eob(out_m, "synth", harness_dir, py_exe)
            assert ok, f"{mode} failed Ossie/EOB validation: {vres}"
            if mode == "rand":
                assert st["match_delta_vs_hard"] == {"datasets": 0, "fields": 0, "grains": 0, "joins": 0, "metrics": 0}, st

        print("SELFTEST v3 PASSED: all Codex P0/P1 obligations (OrderDate-Copy, PIVOT, strptime, typed join, '001'!='1', left/right fanout, sparse=unknown, unique_keys closure, exact rand match)!")


def _compile_one_bundle(task: tuple) -> tuple[list[dict], dict | None]:
    cfg, r, ulake_str, lake_root_str, t1_dir_str, out_root_str, harness_dir_str, py_exe, seed = task
    ulake = Path(ulake_str).resolve()
    lake_root = Path(lake_root_str).resolve()
    t1_dir = Path(t1_dir_str).resolve()
    out_root = Path(out_root_str)
    harness_dir = Path(harness_dir_str)
    ds, u = r["dataset"], r["unit"]
    reg_rows: list[dict] = []

    # Strict root confinement check (P0 #2)
    if not ulake.is_relative_to(lake_root):
        raise ValueError(f"Lake path escapes root: {ulake}")

    src_eob = (t1_dir / "runs" / cfg / f"{ds}-{u}" / r["eob_dir"]).resolve() if r.get("eob_dir") else None
    if src_eob is not None and not src_eob.is_relative_to(t1_dir):
        raise ValueError(f"T1 eob path escapes root: {src_eob}")

    orig_dst = out_root / "runs" / cfg / f"{ds}-{u}" / "eob"
    if src_eob and src_eob.is_dir() and r["status"] in ("ok", "invalid"):
        orig_dst.parent.mkdir(parents=True, exist_ok=True)
        if orig_dst.is_symlink():
            orig_dst.unlink()
        if not orig_dst.exists():
            os.symlink(src_eob, orig_dst)
        reg_rows.append({
            "method": r["method"], "model": r["model"], "dataset": ds, "unit": u,
            "status": r["status"], "audit_clean": r.get("audit_clean", ""), "eob_dir": "eob",
            "check_eob": r.get("check_eob", ""),
        })
    else:
        reg_rows.append(dict(r))
        for mode in ("hard", "dual", "rand"):
            reg_rows.append({
                "method": f"{mode}_{r['method']}", "model": r["model"], "dataset": ds, "unit": u,
                "status": r["status"], "audit_clean": r.get("audit_clean", ""), "eob_dir": "", "check_eob": "",
            })
        return reg_rows, None

    sm_p = next(iter(sorted(src_eob.glob("*.semantic_model.yaml"))), None)
    on_p = next(iter(sorted(src_eob.glob("*.ontology.yaml"))), None)
    mp_p = next(iter(sorted(src_eob.glob("*.mapping.yaml"))), None)
    if not (sm_p and on_p and mp_p):
        return reg_rows, None

    # Sanitize BEFORE verification so compiler & auditor operate on the exact same sanitized snapshot!
    sm_san = sanitize_doc(fast_yaml_load(sm_p.read_text(encoding="utf-8")))
    on_san = sanitize_doc(fast_yaml_load(on_p.read_text(encoding="utf-8")))
    mp_san = sanitize_doc(fast_yaml_load(mp_p.read_text(encoding="utf-8")))

    verdicts = verify_ontology(sm_san, on_san, mp_san, ulake)
    unit_seed = int(hashlib.sha256(f"{cfg}:{ds}:{u}:{seed}".encode()).hexdigest()[:8], 16)
    variants = compile_variants(sm_san, on_san, mp_san, verdicts, seed=unit_seed)

    v_summary = {}
    for mode in ("hard", "dual", "rand"):
        sm_c, on_c, mp_c, st = variants[mode]
        m_method = f"{mode}_{r['method']}"
        m_cfg = f"{m_method}-{r['model']}"
        dst = out_root / "runs" / m_cfg / f"{ds}-{u}" / "eob"
        write_eob_bundle(dst, u, sm_c, on_c, mp_c)
        ok, vres = validate_ossie_eob(dst, u, harness_dir, py_exe)
        st_tag = "ok" if (ok and len(sm_c.get("datasets") or []) > 0) else "abstained_fallback"
        reg_rows.append({
            "method": m_method, "model": r["model"], "dataset": ds, "unit": u,
            "status": "ok" if st_tag == "ok" else "no_output",
            # Preserve upstream audit_clean provenance faithfully (never falsely stamp biomedical audit_clean=False as True!)
            "audit_clean": r.get("audit_clean", ""),
            "eob_dir": "eob" if st_tag == "ok" else "",
            "check_eob": vres.get("check_eob", "") if st_tag == "ok" else f"abstained({st_tag})",
        })
        v_summary[mode] = {"valid": ok, "status_tag": st_tag, "stats": st, "val_err": None if ok else vres}
    return reg_rows, {"config": cfg, "dataset": ds, "unit": u, "t1_status": r["status"], "audit_clean": r.get("audit_clean", ""), "verdicts": verdicts, "variants": v_summary}


def compile_registry(args: argparse.Namespace) -> None:
    lake_dir = Path(args.lake_dir).resolve()
    t1_dir = Path(args.t1_dir).resolve()
    out_root = Path(args.out_dir)
    harness_dir = Path(args.harness_dir)
    py_exe = args.python_bin or sys.executable

    rows = list(csv.DictReader((t1_dir / "summary.csv").open()))
    unit_filter = set(args.units) if args.units else None
    cfg_filter = set(args.configs)

    tasks = []
    for r in rows:
        cfg = f"{r['method']}-{r['model']}"
        if cfg not in cfg_filter:
            continue
        u_key = f"{r['dataset']}/{r['unit']}"
        if unit_filter and u_key not in unit_filter and r["unit"] not in unit_filter:
            continue
        ulake = lake_dir / r["dataset"] / r["unit"]
        if not ulake.is_dir():
            continue
        tasks.append((cfg, r, str(ulake), str(lake_dir), str(t1_dir), str(out_root), str(harness_dir), py_exe, args.seed))

    reg_rows: list[dict] = []
    ledger_recs: list[dict] = []
    print(f"Compiling {len(tasks)} (config, unit) bundles (jobs={args.jobs}) -> {out_root} ...", flush=True)
    with cf.ProcessPoolExecutor(max_workers=args.jobs) as pool:
        futs = [pool.submit(_compile_one_bundle, t) for t in tasks]
        for i, fut in enumerate(cf.as_completed(futs), 1):
            rrows, lrec = fut.result()
            reg_rows.extend(rrows)
            if lrec is not None:
                ledger_recs.append(lrec)
            if i % 20 == 0 or i == len(tasks):
                print(f"  compiled: {i}/{len(tasks)}", flush=True)

    out_root.mkdir(parents=True, exist_ok=True)
    with (out_root / "summary.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["method", "model", "dataset", "unit", "status", "audit_clean", "eob_dir", "check_eob"])
        w.writeheader()
        w.writerows(reg_rows)
    (out_root / "compile_ledger.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in ledger_recs) + "\n", encoding="utf-8"
    )
    ok_counts = defaultdict(int)
    abs_counts = defaultdict(int)
    by_cfg = defaultdict(lambda: defaultdict(int))
    rand_inexact = 0
    for rec in ledger_recs:
        for mode, info in rec["variants"].items():
            if info["status_tag"] == "ok":
                ok_counts[mode] += 1
                by_cfg[rec["config"]][f"{mode}_ok"] += 1
            else:
                abs_counts[mode] += 1
                by_cfg[rec["config"]][f"{mode}_abs"] += 1
        md = (rec["variants"].get("rand", {}).get("stats") or {}).get("match_delta_vs_hard") or {}
        if any(v != 0 for v in md.values()):
            rand_inexact += 1
    print(f"Done compiling {len(ledger_recs)} bundles. Valid compiled: {dict(ok_counts)} | Abstained/fallback: {dict(abs_counts)} | rand_inexact_units={rand_inexact}")
    for cfg_k, d in sorted(by_cfg.items()):
        print(f"  {cfg_k}: {dict(sorted(d.items()))}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--lake-dir")
    ap.add_argument("--t1-dir")
    ap.add_argument("--out-dir")
    ap.add_argument("--harness-dir", default="/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness")
    ap.add_argument("--python-bin", default=None)
    ap.add_argument("--configs", nargs="+", default=["codex-gpt", "ogda-deepseek"])
    ap.add_argument("--units", nargs="*", default=None)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()

    if args.selftest:
        run_selftest(Path(args.harness_dir), args.python_bin or sys.executable)
        return
    compile_registry(args)


if __name__ == "__main__":
    main()
