"""Version 3 (`c_repaired_27b`) Burr Coding Agent arm implementing plan.md Section 3 & Section 4.

Key engineering repairs (identical Qwen3.8-27B model, identical Landlock sandbox, identical 900s/3600s timeouts):
1. Prediction-only official-equivalence validator (`guide/validate_burr_json.py`) using Burr's own public
   `evaluator/mapping_parser` (copied without any groundtruth), checking XSD datatypes, physical column
   references on BOTH sides of `join` (flagging literals-in-join clearly without auto-rewriting semantics),
   D2RQ conversion + Turtle parse, and writing a SHA-256 hash-bound validation receipt.
2. Scoped bounded exploration & chunked staging/commit helper (`guide/burr_tools.py`) to handle large
   multi-table schemas (NPD 70+ tables, Mondial 46 tables) without context overflow and prevent writing
   outside `./out/` (stadium failure).
3. Context & time-budget discipline (`CLAUDE_CODE_MAX_OUTPUT_TOKENS=8192`, `[BUDGET]` advisory banner at
   <=30% remaining time, deterministic context-overflow retry-loop circuit breaker).
4. Content-addressed `run_signature` resume and full orthogonal diagnostics.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from .burr_harness import (
    BURR_REPO_DEFAULT,
    BurrScenario,
    _aggregate_burr_scores,
    _failed_score,
    discover_burr_scenarios,
    score_burr_prediction,
)
from .common import (
    DEFAULT_LB_BASE_URL,
    DEFAULT_MODEL,
    PROJECT,
    assert_clean_builder_workspace,
    atomic_json,
    child_env,
    fresh_attempt,
    project_output,
    read_records,
    require_lb,
    sha256_file,
    sha256_tree,
    stop_group,
)
from .converters import TableDDL, export_burr_scenario_lake
from .ob_harness import AGENT_PY
from .repair_common import (
    compute_run_provenance,
    detect_context_overflow,
    parse_helper_telemetry,
    parse_transcript_diagnostics,
    sha256_json,
)

_LOG_LOCK = threading.Lock()
CLAUDE_REPAIRED_WRAPPER = Path(__file__).with_name("claude_qwen27b_repaired.py").resolve()


_BURR_REPAIRED_GUIDE = """\
# Burr RDB-to-Ontology JSON Mapping Specification (Enhanced Local Toolchain)

Analyze the relational database in `./lake/` (`schema.sql` and `./lake/*.csv`) and produce a complete,
validated Burr ontology mapping JSON at `./out/mapping.json`.

## Strict Rules
1. Use ONLY relative paths (`./lake/...`, `./guide/...`, `./out/...`). NEVER access `/tmp`, `..`, `~`, or absolute paths.
2. No network access of any kind.
3. Write ONLY inside `./out/`. Final output MUST be `./out/mapping.json`.
4. Always use `python ./guide/burr_tools.py` for bounded schema/table inspection, chunked staging (for large DBs),
   and validated atomic submission (`commit`).

## Output JSON Schema (`./out/mapping.json`)
```json
{
  "classes": [
    {
      "name": "Movie",
      "class": "Movie",
      "id": "movie/@@movie.id@@",
      "condition": ["optional SQL WHERE predicate, e.g. person.is_reviewer = true"],
      "subClassOf": ["OptionalParentClass"]
    }
  ],
  "object_properties": [
    {
      "property": "directed",
      "belongsToClassMap": "Director",
      "refersToClassMap": "Movie",
      "join": ["movie.director = director.id"],
      "condition": ["optional SQL WHERE condition, e.g. beverage.contains_caffeine = true"]
    }
  ],
  "data_properties": [
    {
      "property": "title",
      "belongsToClassMap": "Movie",
      "datatype": "<http://www.w3.org/2001/XMLSchema#string>",
      "column": "movie.title"
    }
  ]
}
```

## Modeling Guidelines
1. Use lowercase `table.column` references matching `schema.sql` (strip `public.` schema prefix).
2. Every class MUST have a valid `id` URI pattern referencing its identifying column(s), e.g. `person/@@person.id@@` or composite `order_item/@@order_item.order_id@@/@@order_item.item_id@@` (or `bNodeIdColumns` if no key exists).
3. Detect relational-to-ontology patterns carefully from BOTH `schema.sql` and instance rows in `./lake/*.csv`:
   - Missing PKs/FKs (infer unique keys and join links from actual column value overlaps!).
   - N:M bridge tables (often map to `object_properties` with 2 join clauses rather than a standalone class, unless they carry extra attributes).
   - Multiple concepts in one table (split into separate ClassMaps with appropriate `id` columns or `condition`).
   - Same concept across multiple tables or self-joins (use distinct ClassMap `name`s sharing the same `class`, or reflexive `object_properties`).
   - Class hierarchies (`subClassOf` + `condition` for denormalized single-table inheritance).
   - Boolean columns or cryptic column names encoding semantic relationships or attributes.

## Critical Validation Requirements (Checked by Official D2RQ Parser)
1. **XSD Datatypes**: Every `data_properties[*].datatype` MUST be an angle-bracketed full XSD IRI, e.g.:
   - `<http://www.w3.org/2001/XMLSchema#string>`
   - `<http://www.w3.org/2001/XMLSchema#integer>`
   - `<http://www.w3.org/2001/XMLSchema#decimal>`
   - `<http://www.w3.org/2001/XMLSchema#double>`
   - `<http://www.w3.org/2001/XMLSchema#boolean>`
   - `<http://www.w3.org/2001/XMLSchema#date>`
   - `<http://www.w3.org/2001/XMLSchema#dateTime>`
   NEVER use bare IRIs without `<...>`, `xsd:string`, or short names like `string`.
2. **`join` vs `condition`**:
   - `join` entries MUST compare TWO physical columns: `"table_a.col_a = table_b.col_b"`.
   - NEVER put literal comparisons (e.g. `table.flag = true`, `table.kind = 'x'`, `table.n = 1`) in `join`!
     Put literal/boolean filters in `condition` (on a ClassMap or PropertyBridge), or model the attribute as a `data_property`.
3. **Physical Column Names & File Creation**:
   - Strip `public.` prefix. Use exact `table.column` names present in `./lake/schema.sql`.
   - Always use the `Write` tool (NEVER `Bash` heredocs like `cat > ...`) to create files under `./out/`.
4. **Large Databases (10+ tables)**:
   - DO NOT dump the entire `schema.sql` into context! Use paginated `burr_tools.py summary --offset 0 --limit 20`
     and `burr_tools.py inspect <table>` in batches.
   - Build incrementally with `burr_tools.py stage-add --file ./out/.work/part.json`, commit a complete valid
     baseline covering all tables BEFORE time drops below 30%, then refine relationships if time remains.

## Helper Commands
- `python ./guide/burr_tools.py summary --offset 0 --limit 25`
- `python ./guide/burr_tools.py inspect <table_name> --sample 5`
- `python ./guide/burr_tools.py check-fk <t1.col1> <t2.col2>`
- `python ./guide/burr_tools.py stage-add --file ./out/.work/part.json`
- `python ./guide/burr_tools.py commit --from-draft`  (or `commit --file ./out/mapping.json`)
- `python ./guide/validate_burr_json.py ./out/mapping.json`

## Completion Rule
You are NOT finished until `commit` (or `validate_burr_json.py`) prints `VALID_BURR_JSON` with a matching
SHA-256 receipt for `./out/mapping.json`. Only then reply with one line: DONE.
"""


_BURR_PREDICTION_VALIDATOR_PY = r'''#!/usr/bin/env python3
"""Prediction-only official-equivalence Burr JSON validator (plan.md Section 3).

Reads ONLY `./lake/schema.sql`, the candidate prediction JSON, and Burr's public `evaluator/mapping_parser`
(copied inside `./guide/evaluator/mapping_parser`, ZERO groundtruth). Verifies:
1. Top-level lists & non-empty `classes`.
2. Strict angle-bracketed XSD datatype IRIs.
3. Physical `table.column` existence in `./lake/schema.sql` for `id`, `bNodeIdColumns`, `column`, and BOTH
   sides of every `join` clause (explicitly flagging literal predicates placed inside `join`).
4. Full Burr `JsonMapping(...).to_D2RQ_Mapping()` + `rdflib` Turtle syntax roundtrip.
5. Writes a SHA-256 hash-bound validation receipt to `./out/.validation_receipt.json`.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import types
from pathlib import Path

VALID_XSD_RE = re.compile(r"^<http://www\.w3\.org/2001/XMLSchema#[A-Za-z][A-Za-z0-9_]*>$")
COL_REF_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)$")
LITERAL_RE = re.compile(r"^(?:true|false|null|-?\d+(?:\.\d+)?|'[^']*'|\"[^\"]*\")$", re.I)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_schema_tables(schema_path: Path) -> dict[str, set[str]]:
    """Lightweight DDL table -> lowercase column set parser (fallback-safe across PG/SQLite dialects)."""
    tables: dict[str, set[str]] = {}
    if not schema_path.is_file():
        return tables
    text = schema_path.read_text(encoding="utf-8", errors="replace")
    # Strip line and block comments
    text = re.sub(r"--[^\n]*", "", text)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    pos = 0
    pat = re.compile(r"\bCREATE\s+(?:TEMP(?:ORARY)?\s+|UNLOGGED\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([^\s(]+)\s*\(", re.I)
    while True:
        m = pat.search(text, pos)
        if not m:
            break
        raw_tname = m.group(1).strip().strip('"`')
        tname = raw_tname.split(".")[-1].strip('"`').lower()
        # Find balanced closing paren
        i = m.end()
        depth = 1
        in_sq = False
        in_dq = False
        while i < len(text) and depth > 0:
            ch = text[i]
            if ch == "'" and not in_dq:
                in_sq = not in_sq
            elif ch == '"' and not in_sq:
                in_dq = not in_dq
            elif not in_sq and not in_dq:
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
            i += 1
        body = text[m.end():i - 1]
        pos = i
        # Split top-level comma items
        cols: set[str] = tables.setdefault(tname, set())
        parts: list[str] = []
        buf: list[str] = []
        d2 = 0
        sq = dq = False
        for ch in body:
            if ch == "'" and not dq:
                sq = not sq
            elif ch == '"' and not sq:
                dq = not dq
            elif not sq and not dq:
                if ch == "(":
                    d2 += 1
                elif ch == ")":
                    d2 -= 1
                elif ch == "," and d2 == 0:
                    parts.append("".join(buf).strip())
                    buf = []
                    continue
            buf.append(ch)
        if buf:
            parts.append("".join(buf).strip())
        skip_kw = {"constraint", "primary", "foreign", "unique", "check", "exclude", "like"}
        for part in parts:
            if not part:
                continue
            mcol = re.match(r'^("([^"]+)"|`([^`]+)`|([A-Za-z_][A-Za-z0-9_$]*))\s+', part)
            if not mcol:
                continue
            cname = (mcol.group(2) or mcol.group(3) or mcol.group(4)).lower()
            if cname in skip_kw:
                continue
            cols.add(cname)
    # Also pick up CSV headers in ./lake/*.csv as authoritative physical fallback
    lake_dir = schema_path.parent
    for csv_p in sorted(lake_dir.glob("*.csv")):
        tname = csv_p.stem.lower()
        try:
            first = csv_p.open(encoding="utf-8", errors="replace").readline().strip()
            if first:
                import csv as _csv
                hdr = next(_csv.reader([first]))
                tables.setdefault(tname, set()).update(h.strip().strip('"').lower() for h in hdr if h.strip())
        except Exception:
            pass
    return tables


def _check_col_exists(ref: str, tables: dict[str, set[str]]) -> str | None:
    m = COL_REF_RE.match(ref.strip())
    if not m:
        return f"not a valid table.column identifier: {ref!r}"
    if not tables:
        return None
    t, c = m.group(1).lower(), m.group(2).lower()
    if t not in tables:
        return f"unknown table {t!r} in {ref!r}"
    if c not in tables[t]:
        return f"unknown column {c!r} in table {t!r} ({ref!r})"
    return None


def validate_mapping(pred_path: Path, *, lake_dir: Path | None = None, guide_dir: Path | None = None, write_receipt: bool = True) -> dict:
    guide_dir = (guide_dir or Path(__file__).resolve().parent).resolve()
    work_dir = guide_dir.parent
    lake_dir = (lake_dir or (work_dir / "lake")).resolve()
    errors: list[str] = []

    if not pred_path.is_file():
        return {"valid": False, "path": str(pred_path), "sha256": None, "errors": [f"File not found: {pred_path}"], "counts": {}}
    file_hash = sha256_file(pred_path)
    try:
        data = json.loads(pred_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"valid": False, "path": str(pred_path), "sha256": file_hash, "errors": [f"Invalid JSON: {exc}"], "counts": {}}

    if not isinstance(data, dict):
        return {"valid": False, "path": str(pred_path), "sha256": file_hash, "errors": ["Root JSON must be an object"], "counts": {}}

    for k in ("classes", "object_properties", "data_properties"):
        if k not in data or not isinstance(data[k], list):
            errors.append(f"Missing or non-list top-level key: {k}")

    tables = parse_schema_tables(lake_dir / "schema.sql")

    classes = data.get("classes") if isinstance(data.get("classes"), list) else []
    obj_props = data.get("object_properties") if isinstance(data.get("object_properties"), list) else []
    data_props = data.get("data_properties") if isinstance(data.get("data_properties"), list) else []

    if not classes:
        errors.append("classes list is empty; at least one ClassMap is required")

    cnames: set[str] = set()
    class_iris: set[str] = set()
    for i, c in enumerate(classes):
        if not isinstance(c, dict):
            errors.append(f"classes[{i}]: must be an object")
            continue
        cname = c.get("name") or c.get("class")
        if not c.get("class"):
            errors.append(f"classes[{i}]: missing 'class'")
        if cname:
            cnames.add(cname)
        if c.get("class"):
            class_iris.add(c["class"])
        uri = c.get("id")
        bnodes = c.get("bNodeIdColumns")
        if not uri and not bnodes:
            errors.append(f"classes[{i}] ({cname}): missing 'id' (or 'bNodeIdColumns')")
        if uri:
            refs = re.findall(r"@@([^@]+)@@", str(uri))
            if not refs:
                errors.append(f"classes[{i}].id ({uri!r}): must contain at least one @@table.column@@ pattern")
            for r in refs:
                msg = _check_col_exists(r, tables)
                if msg:
                    errors.append(f"classes[{i}].id: {msg}")
        if bnodes:
            if not isinstance(bnodes, list):
                errors.append(f"classes[{i}].bNodeIdColumns: must be a list")
            else:
                for r in bnodes:
                    msg = _check_col_exists(str(r), tables)
                    if msg:
                        errors.append(f"classes[{i}].bNodeIdColumns: {msg}")

    for i, dp in enumerate(data_props):
        if not isinstance(dp, dict):
            errors.append(f"data_properties[{i}]: must be an object")
            continue
        owner = dp.get("belongsToClassMap") or dp.get("belongsToClass")
        if owner not in cnames:
            errors.append(f"data_properties[{i}]: unknown belongsToClassMap {owner!r}")
        if not dp.get("property"):
            errors.append(f"data_properties[{i}]: missing 'property'")
        if not (dp.get("column") or dp.get("pattern") or dp.get("sqlExpression") or dp.get("constantValue")):
            errors.append(f"data_properties[{i}]: missing column/pattern/sqlExpression/constantValue")
        if dp.get("column"):
            msg = _check_col_exists(str(dp["column"]), tables)
            if msg:
                errors.append(f"data_properties[{i}].column: {msg}")
        if "datatype" in dp and dp["datatype"] is not None:
            dt = str(dp["datatype"])
            if not VALID_XSD_RE.match(dt):
                errors.append(
                    f"data_properties[{i}].datatype ({dt!r}): invalid XSD IRI; MUST be angle-bracketed "
                    f"like '<http://www.w3.org/2001/XMLSchema#string>' (no bare URL, no xsd: prefix, no short name)"
                )

    for i, op in enumerate(obj_props):
        if not isinstance(op, dict):
            errors.append(f"object_properties[{i}]: must be an object")
            continue
        b = op.get("belongsToClassMap") or op.get("belongsToClass")
        r = op.get("refersToClassMap") or op.get("refersToClass")
        if b not in cnames:
            errors.append(f"object_properties[{i}]: unknown belongsToClassMap {b!r}")
        if r and r not in cnames:
            errors.append(f"object_properties[{i}]: unknown refersToClassMap {r!r}")
        if not r and not op.get("constantValue"):
            errors.append(f"object_properties[{i}]: missing refersToClassMap (or constantValue)")
        if not op.get("property"):
            errors.append(f"object_properties[{i}]: missing 'property'")
        joins = op.get("join") or []
        if isinstance(joins, str):
            joins = [joins]
        for j_idx, j_expr in enumerate(joins):
            if "=" not in str(j_expr):
                errors.append(f"object_properties[{i}].join[{j_idx}] ({j_expr!r}): join must be 'table1.col1 = table2.col2'")
                continue
            lhs, rhs = [x.strip() for x in str(j_expr).split("=", 1)]
            for side_name, side_val in (("left", lhs), ("right", rhs)):
                if LITERAL_RE.match(side_val):
                    errors.append(
                        f"object_properties[{i}].join[{j_idx}] ({j_expr!r}): {side_name} side {side_val!r} is a literal, "
                        f"not a physical table.column; move literal comparisons to 'condition' or remodel"
                    )
                else:
                    msg = _check_col_exists(side_val, tables)
                    if msg:
                        errors.append(f"object_properties[{i}].join[{j_idx}] ({side_name}): {msg}")

    # Official Burr parser roundtrip (prediction-only, zero groundtruth!)
    if not errors:
        eval_root = guide_dir
        meta_path = eval_root / "evaluator" / "mapping_parser" / "d2rq_mapping" / "base_meta.json"
        if not meta_path.is_file():
            errors.append("Internal validator error: missing public evaluator/mapping_parser/d2rq_mapping/base_meta.json")
        else:
            os.environ["WANDB_MODE"] = "disabled"
            if "wandb" not in sys.modules:
                stub = types.ModuleType("wandb")
                stub.init = lambda *a, **kw: None
                stub.log = lambda *a, **kw: None
                stub.save = lambda *a, **kw: None
                sys.modules["wandb"] = stub
            if str(eval_root) not in sys.path:
                sys.path.insert(0, str(eval_root))
            scratch_root = pred_path.parent / ".work"
            scratch_root.mkdir(parents=True, exist_ok=True)
            tmp_dir = Path(tempfile.mkdtemp(prefix="val_", dir=str(scratch_root)))
            old_cwd = os.getcwd()
            try:
                tpl_src = eval_root / "evaluator" / "mapping_parser" / "d2rq_mapping" / "templates"
                tpl_dst = tmp_dir / "evaluator" / "mapping_parser" / "d2rq_mapping" / "templates"
                shutil.copytree(tpl_src, tpl_dst)
                os.chdir(tmp_dir)
                from evaluator.mapping_parser.mapping import JsonMapping  # type: ignore

                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                clean_pred = {
                    "classes": list(classes),
                    "object_properties": list(obj_props),
                    "data_properties": list(data_props),
                }
                if "translation_tables" in data:
                    clean_pred["translation_tables"] = list(data["translation_tables"] or [])
                with contextlib.redirect_stdout(io.StringIO()):
                    d2rq = JsonMapping(clean_pred, "prediction", meta).to_D2RQ_Mapping()
                parsed_counts = {
                    "classes": len(d2rq.get_classes()),
                    "relations": len(d2rq.get_relations()),
                    "attributes": len(d2rq.get_attributes()),
                }
                if parsed_counts["classes"] == 0:
                    errors.append("Official D2RQ parser produced 0 classes")
            except Exception as exc:
                errors.append(f"Official D2RQ parser error ({type(exc).__name__}): {exc}")
                parsed_counts = {}
            finally:
                os.chdir(old_cwd)
                shutil.rmtree(tmp_dir, ignore_errors=True)
    else:
        parsed_counts = {}

    report = {
        "valid": not errors,
        "path": str(pred_path),
        "sha256": file_hash,
        "size_bytes": pred_path.stat().st_size,
        "counts": {
            "classes": len(classes),
            "object_properties": len(obj_props),
            "data_properties": len(data_props),
            **({f"d2rq_{k}": v for k, v in parsed_counts.items()} if parsed_counts else {}),
        },
        "errors": errors[:25],
    }
    if write_receipt and pred_path.parent.is_dir():
        receipt_path = pred_path.parent / ".validation_receipt.json"
        receipt_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: python ./guide/validate_burr_json.py ./out/mapping.json")
        return 2
    p = Path(sys.argv[1])
    res = validate_mapping(p)
    if res["valid"]:
        c = res["counts"]
        print(
            f"VALID_BURR_JSON sha256={res['sha256'][:16]} size={res['size_bytes']} "
            f"classes={c['classes']} obj_props={c['object_properties']} data_props={c['data_properties']}"
        )
        return 0
    print(f"INVALID_BURR_JSON ({len(res['errors'])} errors):")
    for e in res["errors"][:15]:
        print("  -", e)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
'''


_BURR_TOOLS_PY = r'''#!/usr/bin/env python3
"""Scoped bounded exploration, incremental staging, and validated atomic submission for Burr."""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
from pathlib import Path

GUIDE_DIR = Path(__file__).resolve().parent
WORK_DIR = GUIDE_DIR.parent
LAKE_DIR = (WORK_DIR / "lake").resolve()
OUT_DIR = (WORK_DIR / "out").resolve()
WORK_SUB = OUT_DIR / ".work"
DRAFT_PATH = WORK_SUB / "draft.json"
TELEMETRY_PATH = OUT_DIR / ".telemetry.jsonl"
MAX_CHARS = 5500

XSD_PREFIX = "http://www.w3.org/2001/XMLSchema#"
EXPLICIT_XSD = {
    "string": "string", "boolean": "boolean", "integer": "integer", "int": "int",
    "long": "long", "short": "short", "byte": "byte", "decimal": "decimal",
    "float": "float", "double": "double", "date": "date", "datetime": "dateTime",
    "time": "time", "anyuri": "anyURI", "nonnegativeinteger": "nonNegativeInteger",
    "positiveinteger": "positiveInteger", "unsignedint": "unsignedInt", "unsignedlong": "unsignedLong",
    "gyear": "gYear", "gyearmonth": "gYearMonth", "duration": "duration",
}
VALID_XSD_RE = re.compile(r"^<http://www\.w3\.org/2001/XMLSchema#[A-Za-z][A-Za-z0-9_]*>$")


def _budget_line() -> str:
    dl = os.environ.get("WG_DEADLINE_EPOCH")
    tot = os.environ.get("WG_BUDGET_SECONDS")
    if not dl or not tot:
        return ""
    try:
        rem = float(dl) - time.time()
        total = float(tot)
        elapsed = max(0.0, total - rem)
        pct = max(0.0, 100.0 * rem / total) if total > 0 else 0.0
        if pct <= 30.0:
            return (
                f"\n[BUDGET WARNING] elapsed={elapsed:.0f}s remaining={max(0.0, rem):.0f}s ({pct:.0f}%) "
                "— STOP exploring! Commit a complete valid ./out/mapping.json NOW!"
            )
        return f"\n[BUDGET] elapsed={elapsed:.0f}s remaining={max(0.0, rem):.0f}s ({pct:.0f}%)"
    except ValueError:
        return ""


def _log_telemetry(event: str, **kw) -> None:
    dl = os.environ.get("WG_DEADLINE_EPOCH")
    tot = os.environ.get("WG_BUDGET_SECONDS")
    elapsed = None
    if dl and tot:
        try:
            elapsed = round(max(0.0, float(tot) - (float(dl) - time.time())), 2)
        except ValueError:
            pass
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rec = {"ts": time.time(), "elapsed_sec": elapsed, "event": event, **kw}
    with TELEMETRY_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _safe_out_path(raw: str) -> Path:
    s = str(raw).strip()
    if not s or s.startswith(("/", "~")) or ".." in Path(s).parts:
        raise ValueError(f"Path rejected (must be relative inside ./out/): {raw!r}")
    p = (WORK_DIR / s).resolve()
    if p != OUT_DIR and OUT_DIR not in p.parents:
        raise ValueError(f"Path outside ./out/ rejected: {raw!r}")
    if p.is_symlink():
        raise ValueError("Symlinks rejected")
    return p


def _parse_ddl_detailed(schema_path: Path) -> dict[str, dict]:
    text = schema_path.read_text(encoding="utf-8", errors="replace")
    text = re.sub(r"--[^\n]*", "", text)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    tables: dict[str, dict] = {}
    pat = re.compile(r"\bCREATE\s+(?:TEMP(?:ORARY)?\s+|UNLOGGED\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([^\s(]+)\s*\(", re.I)
    pos = 0
    while True:
        m = pat.search(text, pos)
        if not m:
            break
        tname = m.group(1).strip().strip('"`').split(".")[-1].strip('"`').lower()
        i = m.end()
        depth, sq, dq = 1, False, False
        while i < len(text) and depth > 0:
            ch = text[i]
            if ch == "'" and not dq:
                sq = not sq
            elif ch == '"' and not sq:
                dq = not dq
            elif not sq and not dq:
                depth += (ch == "(") - (ch == ")")
            i += 1
        body = text[m.end():i - 1]
        pos = i
        info = tables.setdefault(tname, {"columns": [], "pk": [], "fks": []})
        parts, buf, d2, sq, dq = [], [], 0, False, False
        for ch in body:
            if ch == "'" and not dq:
                sq = not sq
            elif ch == '"' and not sq:
                dq = not dq
            elif not sq and not dq:
                if ch == "(":
                    d2 += 1
                elif ch == ")":
                    d2 -= 1
                elif ch == "," and d2 == 0:
                    parts.append("".join(buf).strip())
                    buf = []
                    continue
            buf.append(ch)
        if buf:
            parts.append("".join(buf).strip())
        for part in parts:
            if not part:
                continue
            up = part.upper()
            if re.match(r"^(?:CONSTRAINT\s+\S+\s+)?PRIMARY\s+KEY\s*\(([^)]+)\)", part, re.I):
                mpk = re.search(r"PRIMARY\s+KEY\s*\(([^)]+)\)", part, re.I)
                info["pk"] = [x.strip().strip('"`').lower() for x in mpk.group(1).split(",")]
                continue
            if re.match(r"^(?:CONSTRAINT\s+\S+\s+)?FOREIGN\s+KEY\b", part, re.I):
                mfk = re.search(r"FOREIGN\s+KEY\s*\(([^)]+)\)\s*REFERENCES\s+([^\s(]+)\s*(?:\(([^)]+)\))?", part, re.I)
                if mfk:
                    src = [x.strip().strip('"`').lower() for x in mfk.group(1).split(",")]
                    tgt = mfk.group(2).strip().strip('"`').split(".")[-1].strip('"`').lower()
                    ref = [x.strip().strip('"`').lower() for x in mfk.group(3).split(",")] if mfk.group(3) else []
                    info["fks"].append({"from": src, "to_table": tgt, "to": ref})
                continue
            if up.startswith(("CONSTRAINT ", "UNIQUE", "CHECK", "EXCLUDE", "LIKE")):
                continue
            mcol = re.match(r'^("([^"]+)"|`([^`]+)`|([A-Za-z_][A-Za-z0-9_$]*))\s+([^\s,]+(?:\([^)]*\))?)', part)
            if mcol:
                cname = (mcol.group(2) or mcol.group(3) or mcol.group(4)).lower()
                ctype = mcol.group(5)
                info["columns"].append((cname, ctype))
                if re.search(r"\bPRIMARY\s+KEY\b", part, re.I):
                    info["pk"].append(cname)
                mref = re.search(r"\bREFERENCES\s+([^\s(]+)\s*(?:\(([^)]+)\))?", part, re.I)
                if mref:
                    tgt = mref.group(1).strip().strip('"`').split(".")[-1].strip('"`').lower()
                    ref = [x.strip().strip('"`').lower() for x in mref.group(2).split(",")] if mref.group(2) else []
                    info["fks"].append({"from": [cname], "to_table": tgt, "to": ref})
    # Also parse ALTER TABLE ADD PRIMARY/FOREIGN KEY
    for m in re.finditer(r"ALTER\s+TABLE\s+(?:ONLY\s+)?([^\s;]+)\s+ADD\s+(?:CONSTRAINT\s+\S+\s+)?(PRIMARY|FOREIGN)\s+KEY\s*\(([^)]+)\)(?:\s*REFERENCES\s+([^\s(;]+)\s*(?:\(([^)]+)\))?)?", text, re.I):
        tname = m.group(1).strip().strip('"`').split(".")[-1].strip('"`').lower()
        if tname not in tables:
            continue
        cols = [x.strip().strip('"`').lower() for x in m.group(3).split(",")]
        if m.group(2).upper() == "PRIMARY":
            tables[tname]["pk"] = cols
        elif m.group(4):
            tgt = m.group(4).strip().strip('"`').split(".")[-1].strip('"`').lower()
            ref = [x.strip().strip('"`').lower() for x in m.group(5).split(",")] if m.group(5) else []
            tables[tname]["fks"].append({"from": cols, "to_table": tgt, "to": ref})
    return tables


def _csv_rows(tname: str) -> tuple[list[str], list[list[str]]]:
    for p in LAKE_DIR.glob("*.csv"):
        if p.stem.lower() == tname.lower():
            with p.open(encoding="utf-8", errors="replace", newline="") as fh:
                reader = csv.reader(fh)
                hdr = next(reader, [])
                rows = []
                for idx, r in enumerate(reader):
                    if idx >= 5000:
                        break
                    rows.append(r)
                return [h.strip().strip('"').lower() for h in hdr], rows
    return [], []


def _normalize_explicit_xsd(data: dict) -> list[dict]:
    changes = []
    for i, dp in enumerate(data.get("data_properties") or []):
        if not isinstance(dp, dict) or not isinstance(dp.get("datatype"), str):
            continue
        raw = dp["datatype"].strip()
        if VALID_XSD_RE.match(raw):
            continue
        new_val = None
        if raw.startswith(XSD_PREFIX):
            c = EXPLICIT_XSD.get(raw[len(XSD_PREFIX):].casefold())
            if c:
                new_val = f"<{XSD_PREFIX}{c}>"
        else:
            unw = raw[1:-1] if raw.startswith("<") and raw.endswith(">") else raw
            if unw.lower().startswith("xsd:"):
                c = EXPLICIT_XSD.get(unw.split(":", 1)[1].casefold())
                if c:
                    new_val = f"<{XSD_PREFIX}{c}>"
            else:
                c = EXPLICIT_XSD.get(raw.casefold())
                if c:
                    new_val = f"<{XSD_PREFIX}{c}>"
        if new_val and new_val != raw:
            dp["datatype"] = new_val
            changes.append({"path": f"data_properties[{i}].datatype", "before": raw, "after": new_val})
    return changes


def cmd_summary(args) -> int:
    tables = _parse_ddl_detailed(LAKE_DIR / "schema.sql")
    names = sorted(tables.keys())
    total = len(names)
    chunk = names[args.offset:args.offset + args.limit]
    lines = [f"Schema summary: {total} tables total (showing {args.offset}..{args.offset + len(chunk) - 1})"]
    for t in chunk:
        info = tables[t]
        hdr, rows = _csv_rows(t)
        cols = [c for c, _ in info["columns"]] or hdr
        fks = [f"{','.join(f['from'])}->{f['to_table']}({','.join(f['to'])})" for f in info["fks"]]
        lines.append(
            f"- {t}: {len(cols)} cols, {len(rows)} sample rows, PK={info['pk']}, "
            f"FKs={fks[:6]}{'...' if len(fks) > 6 else ''}, cols={cols[:12]}{'...' if len(cols) > 12 else ''}"
        )
    out = "\n".join(lines)[:MAX_CHARS] + _budget_line()
    print(out)
    return 0


def cmd_inspect(args) -> int:
    tables = _parse_ddl_detailed(LAKE_DIR / "schema.sql")
    t = args.table.lower()
    if t not in tables:
        print(f"Table {t!r} not found. Available (first 20): {sorted(tables)[:20]}")
        return 1
    info = tables[t]
    hdr, rows = _csv_rows(t)
    col_idx = {h: i for i, h in enumerate(hdr)}
    lines = [f"Table: {t} (PK={info['pk']}, FKs={info['fks']}, sampled_rows={len(rows)})"]
    for cname, ctype in info["columns"]:
        vals = []
        if cname in col_idx:
            ci = col_idx[cname]
            vals = [r[ci] for r in rows if ci < len(r) and r[ci] != ""]
        uniq = len(set(vals))
        samp = [str(v)[:36] for v in list(dict.fromkeys(vals))[:args.sample]]
        lines.append(f"  - {cname} ({ctype}): non_empty={len(vals)}/{len(rows)}, distinct={uniq}, samples={samp}")
    out = "\n".join(lines)[:MAX_CHARS] + _budget_line()
    print(out)
    return 0


def cmd_check_fk(args) -> int:
    t1, c1 = args.left.lower().split(".", 1)
    t2, c2 = args.right.lower().split(".", 1)
    h1, r1 = _csv_rows(t1)
    h2, r2 = _csv_rows(t2)
    if c1 not in h1 or c2 not in h2:
        print(f"Column not found in CSV: {args.left} ({c1 in h1}) vs {args.right} ({c2 in h2})")
        return 1
    i1, i2 = h1.index(c1), h2.index(c2)
    v1 = [r[i1] for r in r1 if i1 < len(r) and r[i1] != ""]
    v2 = [r[i2] for r in r2 if i2 < len(r) and r[i2] != ""]
    s1, s2 = set(v1), set(v2)
    matched_rows = sum(1 for x in v1 if x in s2)
    matched_keys = len(s1 & s2)
    print(
        json.dumps(
            {
                "left": args.left,
                "right": args.right,
                "left_non_empty": len(v1),
                "left_distinct": len(s1),
                "right_non_empty": len(v2),
                "right_distinct": len(s2),
                "right_unique": len(v2) == len(s2) and len(v2) > 0,
                "matched_rows": matched_rows,
                "row_inclusion": round(matched_rows / len(v1), 4) if v1 else 0.0,
                "matched_distinct": matched_keys,
                "key_inclusion": round(matched_keys / len(s1), 4) if s1 else 0.0,
            },
            indent=2,
        )
        + _budget_line()
    )
    return 0


def cmd_stage_add(args) -> int:
    src = _safe_out_path(args.file)
    part = json.loads(src.read_text(encoding="utf-8"))
    WORK_SUB.mkdir(parents=True, exist_ok=True)
    if DRAFT_PATH.is_file() and not args.reset:
        draft = json.loads(DRAFT_PATH.read_text(encoding="utf-8"))
    else:
        draft = {"classes": [], "object_properties": [], "data_properties": []}
    for k in ("classes", "object_properties", "data_properties", "translation_tables"):
        if k in part and isinstance(part[k], list):
            draft.setdefault(k, []).extend(part[k])
    DRAFT_PATH.write_text(json.dumps(draft, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "staged": str(DRAFT_PATH.relative_to(WORK_DIR)),
                "classes": len(draft["classes"]),
                "object_properties": len(draft["object_properties"]),
                "data_properties": len(draft["data_properties"]),
            }
        )
        + _budget_line()
    )
    return 0


def cmd_commit(args) -> int:
    if args.from_draft:
        if not DRAFT_PATH.is_file():
            print("ERROR: no staged draft at ./out/.work/draft.json")
            return 1
        data = json.loads(DRAFT_PATH.read_text(encoding="utf-8"))
    else:
        src = _safe_out_path(args.file or "out/mapping.json")
        data = json.loads(src.read_text(encoding="utf-8"))

    norm_changes = _normalize_explicit_xsd(data)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    WORK_SUB.mkdir(parents=True, exist_ok=True)
    cand = WORK_SUB / "candidate.json"
    cand.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    sys.path.insert(0, str(GUIDE_DIR))
    from validate_burr_json import validate_mapping  # type: ignore

    res = validate_mapping(cand, lake_dir=LAKE_DIR, guide_dir=GUIDE_DIR, write_receipt=False)
    complete = bool(isinstance(data, dict) and data.get("classes"))
    if not res["valid"]:
        _log_telemetry("commit", complete=complete, valid=False, errors=len(res["errors"]))
        print(
            json.dumps(
                {
                    "committed": False,
                    "valid": False,
                    "normalized_datatypes": len(norm_changes),
                    "errors": res["errors"][:15],
                },
                indent=2,
                ensure_ascii=False,
            )
            + _budget_line()
        )
        return 1

    target = OUT_DIR / "mapping.json"
    tmp = OUT_DIR / ".mapping.json.tmp"
    tmp.write_text(cand.read_text(encoding="utf-8"), encoding="utf-8")
    tmp.replace(target)
    # Re-validate the actual target file so receipt SHA-256 binds directly to ./out/mapping.json
    final_res = validate_mapping(target, lake_dir=LAKE_DIR, guide_dir=GUIDE_DIR, write_receipt=True)
    if norm_changes:
        (WORK_SUB / "norm_changes.json").write_text(json.dumps(norm_changes, indent=2) + "\n", encoding="utf-8")
    _log_telemetry("commit", complete=True, valid=final_res["valid"], sha256=final_res["sha256"])
    print(
        json.dumps(
            {
                "committed": True,
                "path": "out/mapping.json",
                "size_bytes": final_res["size_bytes"],
                "sha256": final_res["sha256"],
                "valid": final_res["valid"],
                "normalized_datatypes": len(norm_changes),
                "counts": final_res["counts"],
            },
            indent=2,
            ensure_ascii=False,
        )
        + f"\nVALID_BURR_JSON sha256={final_res['sha256'][:16]}"
        + _budget_line()
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("summary")
    p1.add_argument("--offset", type=int, default=0)
    p1.add_argument("--limit", type=int, default=25)
    p2 = sub.add_parser("inspect")
    p2.add_argument("table")
    p2.add_argument("--sample", type=int, default=5)
    p3 = sub.add_parser("check-fk")
    p3.add_argument("left")
    p3.add_argument("right")
    p4 = sub.add_parser("stage-add")
    p4.add_argument("--file", required=True)
    p4.add_argument("--reset", action="store_true")
    p5 = sub.add_parser("commit")
    p5.add_argument("--from-draft", action="store_true")
    p5.add_argument("--file", default=None)
    args = ap.parse_args()
    try:
        return {
            "summary": cmd_summary,
            "inspect": cmd_inspect,
            "check-fk": cmd_check_fk,
            "stage-add": cmd_stage_add,
            "commit": cmd_commit,
        }[args.cmd](args)
    except Exception as exc:
        print(f"TOOL_ERROR: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _burr_prompt() -> str:
    return (
        "You are given a relational database in `./lake/` (read-only).\n"
        "Read `./guide/README.md` carefully. Use ONLY relative paths (`./lake`, `./guide`, `./out`).\n"
        "Use `python ./guide/burr_tools.py summary`, `inspect`, and `check-fk` for bounded exploration so you never "
        "overflow context on large schemas. For multi-table databases, stage parts with `stage-add` and finalize via "
        "`python ./guide/burr_tools.py commit --from-draft` (or `commit --file ./out/mapping.json`).\n"
        "Rules: No network access. NEVER touch `/tmp`, `..`, or absolute paths. Write ONLY inside `./out/`.\n"
        "When `[BUDGET WARNING]` appears (<=30% time remaining), stop exploring and commit a complete valid mapping immediately.\n"
        "You are NOT done until `commit` (or `validate_burr_json.py`) prints `VALID_BURR_JSON` for `./out/mapping.json`. "
        "Then reply with one line: DONE."
    )


def _run_with_overflow_guard(
    cmd: list[str],
    cwd: Path,
    env: dict[str, str],
    transcript: Path,
    stderr_log: Path,
    timeout_sec: int,
) -> tuple[int, bool, bool]:
    """Run CLI in its own process group; abort early ONLY if >=2 arithmetic-verified context overflows repeat."""
    t0 = time.time()
    with open(transcript, "w", encoding="utf-8") as out_f, open(stderr_log, "w", encoding="utf-8") as err_f:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            env=env,
            stdout=out_f,
            stderr=err_f,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        timed_out = False
        overflow_aborted = False
        while True:
            rc = proc.poll()
            if rc is not None:
                return rc, timed_out, overflow_aborted
            if time.time() - t0 >= timeout_sec:
                timed_out = True
                stop_group(proc)
                return -9, timed_out, overflow_aborted
            # Check for deterministic repeated context-overflow retry loop (plan.md Section 2.3 item 3)
            if stderr_log.is_file() and stderr_log.stat().st_size > 200:
                stxt = stderr_log.read_text(encoding="utf-8", errors="replace")
                hits = [
                    m for m in re.finditer(
                        r"API Error:\s*\d{3}\b.*?maximum context length is (\d+) tokens.*?"
                        r"requested (\d+) output tokens.*?contains at least (\d+) input tokens",
                        stxt,
                        re.I | re.S,
                    )
                    if 0 < int(m.group(1)) < int(m.group(2)) + int(m.group(3))
                ]
                if len(hits) >= 2:
                    overflow_aborted = True
                    stop_group(proc)
                    return 1, False, True
            time.sleep(2.0)


def _run_burr_repaired_agent(
    sc: BurrScenario,
    lake_dir: Path,
    out_dir: Path,
    burr_root: Path,
    timeout_sec: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    work = out_dir / "work"
    if work.exists():
        shutil.rmtree(work)
    (work / "out").mkdir(parents=True)
    (work / "guide").mkdir(parents=True)
    shutil.copytree(lake_dir, work / "lake")
    for p in (work / "lake").rglob("*"):
        if p.is_file():
            p.chmod(0o444)

    # Copy ONLY Burr's public mapping_parser & utils (pure parser code + templates + base_meta.json, ZERO groundtruth!)
    for sub in ("mapping_parser", "utils"):
        src_sub = burr_root / "evaluator" / sub
        if src_sub.is_dir():
            shutil.copytree(src_sub, work / "guide" / "evaluator" / sub, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (work / "guide" / "evaluator" / "__init__.py").write_text("", encoding="utf-8")

    (work / "guide" / "README.md").write_text(_BURR_REPAIRED_GUIDE, encoding="utf-8")
    (work / "guide" / "validate_burr_json.py").write_text(_BURR_PREDICTION_VALIDATOR_PY, encoding="utf-8")
    (work / "guide" / "burr_tools.py").write_text(_BURR_TOOLS_PY, encoding="utf-8")

    prompt = _burr_prompt()
    (work / "TASK.md").write_text(prompt, encoding="utf-8")

    bash_allow = ["python", "python3", "ls", "head", "tail", "wc", "cat", "grep", "find", "sort", "uniq", "mkdir"]
    net_deny = ["curl", "wget", "pip", "pip3", "uv", "npm", "git", "ssh", "scp", "rsync", "nc", "docker"]
    settings = {
        "permissions": {
            "defaultMode": "dontAsk",
            "allow": [
                "Read(./lake/**)",
                "Read(./guide/**)",
                "Read(./out/**)",
                "Read(./TASK.md)",
                "Glob",
                "Grep",
                "Edit(./out/**)",
                "Write(./out/**)",
            ]
            + [f"Bash({c}:*)" for c in bash_allow],
            "deny": ["WebFetch", "WebSearch"] + [f"Bash({c}:*)" for c in net_deny],
        }
    }
    settings_path = out_dir / "claude-settings.json"
    settings_path.write_text(json.dumps(settings, indent=1), encoding="utf-8")

    py = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
    cmd = [
        py,
        str(CLAUDE_REPAIRED_WRAPPER),
        "-p",
        prompt,
        "--model",
        DEFAULT_MODEL,
        "--effort",
        "low",
        "--output-format",
        "stream-json",
        "--verbose",
        "--permission-mode",
        "dontAsk",
        "--setting-sources",
        "project",
        "--settings",
        str(settings_path),
        "--strict-mcp-config",
        "--allowedTools",
        *settings["permissions"]["allow"],
        "--disallowedTools",
        "WebFetch",
        "WebSearch",
        "Agent",
        "Task",
        *[f"Bash({c}:*)" for c in net_deny],
    ]
    env = child_env()
    t0 = time.time()
    env["WG_DEADLINE_EPOCH"] = str(t0 + timeout_sec)
    env["WG_BUDGET_SECONDS"] = str(timeout_sec)
    env["WG_CLAUDE_MAX_OUTPUT_TOKENS"] = "16384"
    venv_py = PROJECT / ".venv" / "bin" / "python"
    if venv_py.is_file():
        env["WG_AGENT_PYTHON"] = str(venv_py)

    transcript = out_dir / "transcript.jsonl"
    stderr_log = out_dir / "stderr.log"
    rc, timed_out, overflow_aborted = _run_with_overflow_guard(cmd, work, env, transcript, stderr_log, timeout_sec)
    elapsed = round(time.time() - t0, 2)

    diag = parse_transcript_diagnostics(transcript, stderr_log)
    telemetry_src = work / "out" / ".telemetry.jsonl"
    if telemetry_src.is_file():
        shutil.copy2(telemetry_src, out_dir / "tool_telemetry.jsonl")
    helper_stats = parse_helper_telemetry(out_dir / "tool_telemetry.jsonl")

    receipt_src = work / "out" / ".validation_receipt.json"
    receipt = None
    if receipt_src.is_file():
        shutil.copy2(receipt_src, out_dir / "validation_receipt.json")
        try:
            receipt = json.loads(receipt_src.read_text(encoding="utf-8"))
        except Exception:
            receipt = None

    pred_file = work / "out" / "mapping.json"
    pred_json: dict[str, Any] = {"classes": [], "object_properties": [], "data_properties": []}
    final_sha: str | None = None
    receipt_hash_match = False
    if pred_file.is_symlink() or pred_file.parent.is_symlink():
        raise PermissionError("Unexpected mapping symlink")

    if timed_out:
        # Uniform failure policy (plan.md Section 4.5): timeout is always zero-scored!
        status = "timeout"
        if pred_file.is_file():
            shutil.copy2(pred_file, out_dir / "mapping.timeout_partial.json")
    elif not pred_file.is_file():
        status = "no_output" if (rc == 0 or diag["context_limit_exceeded"] or overflow_aborted) else "failed"
    else:
        try:
            pred_json = json.loads(pred_file.read_text(encoding="utf-8"))
            if not isinstance(pred_json, dict) or not all(
                isinstance(pred_json.get(k), list) for k in ("classes", "data_properties", "object_properties")
            ):
                raise ValueError("Malformed mapping")
            shutil.copy2(pred_file, out_dir / "mapping.json")
            final_sha = sha256_file(out_dir / "mapping.json")
            receipt_hash_match = bool(receipt and receipt.get("valid") and receipt.get("sha256") == final_sha)
            status = "ok" if rc == 0 or (receipt_hash_match and diag["context_limit_exceeded"]) else "failed"
        except Exception as exc:
            status = f"parse_error:{exc}"

    # Clean work/.work temp artifacts
    shutil.rmtree(work / "out" / ".work", ignore_errors=True)

    run_info = {
        "status": status,
        "cli_exit_code": rc,
        "timed_out": timed_out,
        "overflow_aborted": overflow_aborted,
        "seconds": elapsed,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
        "receipt_valid": bool(receipt and receipt.get("valid")),
        "receipt_hash_match": receipt_hash_match,
        **diag,
        **helper_stats,
    }
    return pred_json, run_info


def run_burr_repaired_suite(
    *,
    out_root: Path,
    burr_root: Path = BURR_REPO_DEFAULT,
    packaged_root: Path | None = None,
    splits: list[str] | None = None,
    scenario_ids: list[str] | None = None,
    workers: int = 4,
    lb_base_url: str = DEFAULT_LB_BASE_URL,
) -> dict[str, Any]:
    require_lb(lb_base_url)
    out_root = project_output(out_root)
    burr_root = Path(burr_root).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    scenarios = discover_burr_scenarios(burr_root)
    all_scenarios = list(scenarios)
    if splits:
        sp = set(splits)
        scenarios = [s for s in scenarios if s.split in sp]
    if scenario_ids:
        sf = set(scenario_ids)
        scenarios = [s for s in scenarios if s.scenario_id in sf]
    if not scenarios:
        raise ValueError("No Burr scenarios selected")

    # Reuse read-only packaged lakes (or export fresh opaque unit_XXX directories)
    packaged: dict[str, Path] = {}
    idx_by_sid = {sc.scenario_id: idx for idx, sc in enumerate(all_scenarios)}
    if packaged_root and packaged_root.is_dir():
        for sc in scenarios:
            ldir = packaged_root / f"unit_{idx_by_sid[sc.scenario_id]:03}"
            assert_clean_builder_workspace(ldir)
            packaged[sc.scenario_id] = ldir
    else:
        pkg_root = out_root / "_packaged_lakes"
        for sc in scenarios:
            ldir = pkg_root / f"unit_{idx_by_sid[sc.scenario_id]:03}"
            export_burr_scenario_lake(burr_root, sc.sql_rel, ldir, schema_rel_path=sc.schema_rel)
            assert_clean_builder_workspace(ldir)
            packaged[sc.scenario_id] = ldir

    inputs_manifest = {sc.scenario_id: sha256_tree(packaged[sc.scenario_id]) for sc in scenarios}
    helper_digests = {
        "README.md": hashlib.sha256(_BURR_REPAIRED_GUIDE.encode("utf-8")).hexdigest(),
        "validate_burr_json.py": hashlib.sha256(_BURR_PREDICTION_VALIDATOR_PY.encode("utf-8")).hexdigest(),
        "burr_tools.py": hashlib.sha256(_BURR_TOOLS_PY.encode("utf-8")).hexdigest(),
    }
    prov = compute_run_provenance(
        suite="burr",
        arm="c_repaired_27b",
        inputs_digest=sha256_json(inputs_manifest),
        model=DEFAULT_MODEL,
        prompt_text=_burr_prompt(),
        helper_digests=helper_digests,
        budget_cfg={"micro_timeout_sec": 900, "real_world_timeout_sec": 3600, "max_output_tokens": 16384},
        code_files=[
            Path(__file__),
            CLAUDE_REPAIRED_WRAPPER,
            Path(__file__).with_name("repair_common.py"),
            Path(__file__).with_name("burr_harness.py"),
        ],
        validator_files=[burr_root / "evaluator" / "mapping_parser"],
    )
    run_sig = prov["run_signature"]
    atomic_json(out_root / "provenance.json", prov)

    run_log = out_root / "records.jsonl"
    done: dict[str, dict[str, Any]] = {}
    for rec in read_records(run_log):
        if rec.get("run_signature") != run_sig:
            continue
        sid = rec["scenario_id"]
        status = (rec.get("run") or {}).get("status")
        pred_path = out_root / "runs" / sid / "mapping.json"
        if status == "ok":
            if (
                rec.get("score", {}).get("valid")
                and pred_path.is_file()
                and not pred_path.is_symlink()
                and rec.get("artifact_sha256") == sha256_file(pred_path)
            ):
                done[sid] = rec
        elif status in {"invalid", "timeout", "no_output", "invalid_prediction"} or str(status).startswith("parse_error"):
            done[sid] = rec

    todo = [sc for sc in scenarios if sc.scenario_id not in done]
    print(f"[Burr][c_repaired_27b] sig={run_sig[:12]} total={len(scenarios)} cached={len(done)} todo={len(todo)}", flush=True)

    def _exec_one(sc: BurrScenario) -> dict[str, Any]:
        ldir = packaged[sc.scenario_id]
        s_out = Path(tempfile.mkdtemp(prefix="build_", dir=out_root))
        assert_clean_builder_workspace(ldir)
        wall_time = 3600 if sc.split == "real_world" else 900
        pred_json, run_info = _run_burr_repaired_agent(sc, ldir, s_out, burr_root, timeout_sec=wall_time)

        final_dir = out_root / "runs" / sc.scenario_id
        fresh_attempt(final_dir)
        s_out.replace(final_dir)

        if run_info["status"] == "ok" and isinstance(pred_json, dict) and pred_json.get("classes"):
            score = score_burr_prediction(burr_root, sc, pred_json)
            if not score["valid"]:
                run_info["status"] = "invalid_prediction"
        else:
            if run_info["status"] == "ok":
                run_info["status"] = "invalid_prediction"
            score = _failed_score(run_info["status"])

        pred_path = final_dir / "mapping.json"
        return {
            "run_signature": run_sig,
            "artifact_sha256": sha256_file(pred_path) if pred_path.is_file() else None,
            "baseline": "c_repaired_27b",
            "scenario_id": sc.scenario_id,
            "split": sc.split,
            "category": sc.category,
            "run": run_info,
            "score": score,
        }

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_exec_one, sc): sc for sc in todo}
        for fut in as_completed(futs):
            sc = futs[fut]
            try:
                rec = fut.result()
            except Exception as exc:
                rec = {
                    "run_signature": run_sig,
                    "baseline": "c_repaired_27b",
                    "scenario_id": sc.scenario_id,
                    "split": sc.split,
                    "category": sc.category,
                    "run": {"status": "exception", "detail": f"{type(exc).__name__}: {exc}"[:500]},
                    "score": _failed_score(type(exc).__name__),
                }
            done[sc.scenario_id] = rec
            with _LOG_LOCK:
                with run_log.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            mb = rec["score"]["mapping_based"]
            print(
                f"[Burr][c_repaired_27b] {sc.scenario_id} -> {rec['run']['status']} "
                f"({rec['run'].get('seconds')}s) MapF1={mb['macro_f1']:.4f} "
                f"(C={mb['cls_f1']:.2f}/R={mb['rel_f1']:.2f}/A={mb['attr_f1']:.2f}) "
                f"receipt={rec['run'].get('receipt_hash_match')}",
                flush=True,
            )

    rows = [done[sc.scenario_id] for sc in scenarios]
    agg = _aggregate_burr_scores(rows)
    agg["overall_macro_f1"] = {
        "mapping_based": round(sum(r["score"]["mapping_based"]["macro_f1"] for r in rows) / len(rows), 4),
        "name_based": round(sum(r["score"]["name_based"]["macro_f1"] for r in rows) / len(rows), 4),
    }
    agg["run_signature"] = run_sig
    agg["receipt_hash_matches"] = sum(1 for r in rows if (r.get("run") or {}).get("receipt_hash_match"))
    agg["context_overflows"] = sum(1 for r in rows if (r.get("run") or {}).get("context_limit_exceeded"))
    atomic_json(out_root / "burr_summary.json", agg)
    return agg


def main() -> int:
    ap = argparse.ArgumentParser(description="Run Version 3 (c_repaired_27b) on Burr")
    ap.add_argument("--out-root", required=True)
    ap.add_argument("--burr-root", default=str(BURR_REPO_DEFAULT))
    ap.add_argument("--packaged-root", default=str(PROJECT / "full_runs" / "burr_full58" / "_packaged_lakes"))
    ap.add_argument("--splits", nargs="*", default=None, choices=["real_world", "micro"])
    ap.add_argument("--scenarios", nargs="*", default=None)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    pkg = Path(args.packaged_root) if args.packaged_root and Path(args.packaged_root).is_dir() else None
    res = run_burr_repaired_suite(
        out_root=Path(args.out_root),
        burr_root=Path(args.burr_root),
        packaged_root=pkg,
        splits=args.splits,
        scenario_ids=args.scenarios,
        workers=args.workers,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return int(bool(res.get("errors")))


if __name__ == "__main__":
    raise SystemExit(main())
