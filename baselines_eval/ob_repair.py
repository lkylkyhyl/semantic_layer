"""Version 3 (`c_repaired_27b`) OntologyBench T1 Coding Agent arm implementing plan.md Section 2 & Section 4.

Key engineering repairs (identical Qwen3.8-27B model, identical Landlock sandbox, identical unmodified
`eob_t1.audit.audit()` auditor, identical 1,800s per-lake timeout):
1. Bounded relative-path local explorer (`guide/ob_tools.py`): inspects `./lake/` manifest by file ID,
   profiles columns in memory (NEVER `/tmp`), redacts raw `http(s)://` URL literals in previews to `[URL]`
   so agents do not copy URLs into tool calls and trigger false network audit flags, and caps every output.
2. Structured JSON -> deterministic YAML compiler & atomic 3-file publisher (`guide/ob_tools.py stage` / `publish`):
   eliminates unquoted colon/comma YAML syntax failures (e.g., `professional_basketball`), verifies roundtrip
   parsing, runs all 4 official Ossie + EOB checks sequentially returning concise object-path errors, and
   atomically publishes all 3 YAML files together from one consistent revision.
3. Context & time-budget discipline (`CLAUDE_CODE_MAX_OUTPUT_TOKENS=8192`, `[BUDGET]` advisory banner at
   <=30% remaining time, deterministic context-overflow retry-loop circuit breaker).
4. Content-addressed `run_signature` resume, orthogonal diagnostics, and atomic staged OB scoring.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from .burr_repair import CLAUDE_REPAIRED_WRAPPER, _run_with_overflow_guard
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
    sha256_tree,
)
from .ob_harness import (
    AGENT_PY,
    OB_HARNESS,
    OB_LAKE_DIR,
    OB_T1_HOME,
    _TERMINAL_FAILURES,
    _validate_eob_bundle,
    complete_bundle,
    discover_ob_units,
)
from .repair_common import (
    compute_run_provenance,
    parse_helper_telemetry,
    parse_transcript_diagnostics,
    score_ob_atomically,
    sha256_json,
)

_SUMMARY_LOCK = threading.Lock()
OSSIE_FILES = [
    "validation/validate.py",
    "core-spec/ossie-schema.json",
    "ontology/ontology.json",
    "ontology/mapping.json",
]


_OB_TOOLS_PY = r'''#!/usr/bin/env python3
"""Scoped bounded lake explorer + structured JSON->YAML compiler & atomic publisher for OB T1."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import yaml

GUIDE_DIR = Path(__file__).resolve().parent
WORK_DIR = GUIDE_DIR.parent
LAKE_DIR = (WORK_DIR / "lake").resolve()
OUT_DIR = (WORK_DIR / "out").resolve()
SCRATCH_DIR = OUT_DIR / ".scratch"
TELEMETRY_PATH = OUT_DIR / ".telemetry.jsonl"
MAX_CHARS = 5800

_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.I)


def _redact_urls(val: Any) -> tuple[Any, bool]:
    if not isinstance(val, str):
        return val, False
    if _URL_RE.search(val):
        return _URL_RE.sub("[URL]", val), True
    return val, False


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
                "— STOP exploring! Publish a complete valid 3-file bundle NOW via `ob_tools.py publish`!"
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
    if not s or s.startswith(("/", "~", "$")) or ".." in Path(s).parts:
        raise ValueError(f"Path rejected (must be relative under ./out/): {raw!r}")
    p = (WORK_DIR / s).resolve()
    if p != OUT_DIR and OUT_DIR not in p.parents:
        raise ValueError(f"Path outside ./out/ rejected: {raw!r}")
    if p.is_symlink():
        raise ValueError("Symlinks rejected")
    return p


def _manifest() -> list[dict[str, Any]]:
    files = []
    for idx, p in enumerate(sorted(x for x in LAKE_DIR.rglob("*") if x.is_file())):
        if p.is_symlink():
            continue
        files.append(
            {
                "id": f"f{idx}",
                "path": p.relative_to(LAKE_DIR).as_posix(),
                "ext": p.suffix.lower(),
                "bytes": p.stat().st_size,
            }
        )
    return files


def _resolve_file(file_ref: str) -> tuple[str, Path]:
    mf = _manifest()
    by_id = {m["id"]: m["path"] for m in mf}
    ref_norm = file_ref.strip()
    if ref_norm.isdigit() and f"f{ref_norm}" in by_id:
        ref_norm = f"f{ref_norm}"
    if ref_norm in by_id:
        rel = by_id[ref_norm]
    else:
        rel = ref_norm.lstrip("./")
        if rel.startswith("lake/"):
            rel = rel[5:]
        if rel.startswith("/") or ".." in Path(rel).parts:
            raise ValueError(f"Path outside ./lake/ rejected: {file_ref!r}")
    target = (LAKE_DIR / rel).resolve()
    if LAKE_DIR not in target.parents or not target.is_file() or target.is_symlink():
        raise FileNotFoundError(f"Lake file not found: {file_ref!r}")
    return rel, target


def _load_df(path: Path, *, sheet: str | None = None, max_rows: int = 50000):
    import pandas as pd

    ext = path.suffix.lower()
    if ext == ".parquet":
        import pyarrow.parquet as pq

        pf = pq.ParquetFile(path)
        if pf.metadata.num_rows <= max_rows:
            return pf.read().to_pandas(), pf.metadata.num_rows
        batches = []
        seen = 0
        for batch in pf.iter_batches(batch_size=min(max_rows, 10000)):
            batches.append(batch.to_pandas())
            seen += batch.num_rows
            if seen >= max_rows:
                break
        return pd.concat(batches, ignore_index=True).head(max_rows), pf.metadata.num_rows
    if ext in (".xlsx", ".xlsm", ".xls"):
        df = pd.read_excel(path, sheet_name=sheet or 0, nrows=max_rows)
        return df, len(df)
    if ext == ".json":
        try:
            df = pd.read_json(path, lines=True, nrows=max_rows)
        except Exception:
            df = pd.read_json(path)
        return df.head(max_rows), len(df)
    # Delimited CSV/TSV/TXT
    sep = "\t" if ext == ".tsv" else None
    for enc in ("utf-8-sig", "latin1"):
        try:
            df = pd.read_csv(path, sep=sep, engine="python" if sep is None else "c", nrows=max_rows, encoding=enc, low_memory=False)
            return df, len(df)
        except Exception:
            continue
    df = pd.read_csv(path, sep=",", nrows=max_rows, encoding="latin1", on_bad_lines="skip", low_memory=False)
    return df, len(df)


def cmd_inspect_lake(args) -> int:
    mf = _manifest()
    total = len(mf)
    ext_counts: dict[str, int] = {}
    for m in mf:
        ext_counts[m["ext"]] = ext_counts.get(m["ext"], 0) + 1
    chunk = mf[args.offset:args.offset + args.limit]
    lines = [f"Lake manifest: {total} files (by_ext={ext_counts}), showing {args.offset}..{args.offset + len(chunk) - 1}"]
    for m in chunk:
        extra = ""
        p = LAKE_DIR / m["path"]
        if m["ext"] in (".xlsx", ".xlsm"):
            try:
                import openpyxl

                wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
                extra = f" sheets={wb.sheetnames[:10]}"
                wb.close()
            except Exception as exc:
                extra = f" sheet_err={type(exc).__name__}"
        elif m["ext"] == ".parquet":
            try:
                import pyarrow.parquet as pq

                pf = pq.ParquetFile(p)
                extra = f" rows={pf.metadata.num_rows} cols={pf.metadata.num_columns}"
            except Exception:
                pass
        lines.append(f"- {m['id']}: {m['path']} ({m['bytes']} B, {m['ext']}{extra})")
    print("\n".join(lines)[:MAX_CHARS] + _budget_line())
    return 0


def cmd_profile(args) -> int:
    blocks: list[str] = []
    for fref in args.files:
        rel, path = _resolve_file(fref)
        if path.suffix.lower() in (".md", ".txt", ".sql", ".ddl") and args.raw_lines > 0:
            txt_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[:args.raw_lines]
            redacted = [_redact_urls(l)[0] for l in txt_lines]
            blocks.append(f"File {rel} (first {len(redacted)} lines, URLs redacted):\n" + "\n".join(redacted))
            continue
        df, total_rows = _load_df(path, sheet=args.sheet, max_rows=args.max_rows)
        cols = list(df.columns)
        c_start, c_end = args.col_offset, args.col_offset + args.col_limit
        lines = [
            f"Profile {rel} (sheet={args.sheet or 'default'}, sampled_rows={len(df)}/{total_rows}, "
            f"total_cols={len(cols)}, showing cols {c_start}..{min(len(cols), c_end) - 1})"
        ]
        for col in cols[c_start:c_end]:
            s = df[col]
            nn = int(s.notna().sum())
            ndv = int(s.nunique(dropna=True))
            raw_vals = s.dropna().unique()[:args.sample].tolist()
            samps = []
            has_url = False
            for v in raw_vals:
                rv, flagged = _redact_urls(str(v)[:50])
                has_url = has_url or flagged
                samps.append(rv)
            u_tag = " [contains_urls]" if has_url else ""
            lines.append(f"  - {col!r} ({s.dtype}): non_null={nn}/{len(df)}, ndv={ndv}, samples={samps}{u_tag}")
        blocks.append("\n".join(lines))
    print("\n\n".join(blocks)[:MAX_CHARS] + _budget_line())
    return 0


def cmd_check_join(args) -> int:
    rel1, p1 = _resolve_file(args.file1)
    rel2, p2 = _resolve_file(args.file2)
    df1, _ = _load_df(p1, sheet=args.sheet1, max_rows=50000)
    df2, _ = _load_df(p2, sheet=args.sheet2, max_rows=50000)
    if args.col1 not in df1.columns or args.col2 not in df2.columns:
        print(f"Column not found: {args.col1} in {rel1} ({args.col1 in df1.columns}), {args.col2} in {rel2} ({args.col2 in df2.columns})")
        return 1
    s1 = df1[args.col1].dropna().astype(str)
    s2 = df2[args.col2].dropna().astype(str)
    u1, u2 = set(s1), set(s2)
    matched_rows = int(s1.isin(u2).sum())
    matched_keys = len(u1 & u2)
    print(
        json.dumps(
            {
                "left": f"{rel1}.{args.col1}",
                "right": f"{rel2}.{args.col2}",
                "left_non_null": len(s1),
                "left_ndv": len(u1),
                "left_unique": len(s1) == len(u1) and len(s1) > 0,
                "right_non_null": len(s2),
                "right_ndv": len(u2),
                "right_unique": len(s2) == len(u2) and len(s2) > 0,
                "matched_rows": matched_rows,
                "row_inclusion": round(matched_rows / len(s1), 4) if len(s1) else 0.0,
                "matched_distinct": matched_keys,
                "key_inclusion": round(matched_keys / len(u1), 4) if len(u1) else 0.0,
            },
            indent=2,
        )
        + _budget_line()
    )
    return 0


def _merge_layer(base: dict, part: dict, layer: str) -> dict:
    list_keys = {
        "semantic_model": ("datasets", "relationships", "metrics", "custom_extensions"),
        "ontology": ("ontology", "custom_extensions"),
        "mapping": ("concept_mappings", "custom_extensions"),
    }[layer]
    out = dict(base)
    for k, v in part.items():
        if k in list_keys and isinstance(v, list) and isinstance(out.get(k), list):
            out[k] = list(out[k]) + v
        else:
            out[k] = v
    return out


def cmd_stage(args) -> int:
    src = _safe_out_path(args.file)
    # Reject duplicate JSON keys strictly (plan.md Section 2.4)
    def _no_dupes(pairs):
        d = {}
        for k, v in pairs:
            if k in d:
                raise ValueError(f"Duplicate JSON key: {k!r}")
            d[k] = v
        return d

    obj = json.loads(src.read_text(encoding="utf-8"), object_pairs_hook=_no_dupes)
    if not isinstance(obj, dict):
        raise ValueError("Staged layer JSON must be an object")
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    dst = SCRATCH_DIR / f"staged.{args.layer}.json"
    if args.merge and dst.is_file():
        prev = json.loads(dst.read_text(encoding="utf-8"))
        obj = _merge_layer(prev, obj, args.layer)
    dst.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    summary = {k: (len(v) if isinstance(v, list) else v) for k, v in obj.items() if k != "custom_extensions"}
    print(json.dumps({"staged": args.layer, "summary": summary}, ensure_ascii=False) + _budget_line())
    return 0


def _run_official_checks(check_dir: Path, unit: str) -> dict[str, Any]:
    py = sys.executable
    ossie_dir = GUIDE_DIR / "ossie"
    ossie_res: dict[str, Any] = {}
    errors: list[str] = []
    for kind, schema in (
        ("semantic_model", None),
        ("ontology", "ontology/ontology.json"),
        ("mapping", "ontology/mapping.json"),
    ):
        yf = check_dir / f"{unit}.{kind}.yaml"
        if not yf.is_file():
            ossie_res[kind] = "MISSING"
            errors.append(f"{kind}: missing file")
            continue
        argv = [py, str(ossie_dir / "validation" / "validate.py")]
        if schema:
            argv += ["--schema", str(ossie_dir / schema)]
        argv.append(str(yf))
        done = subprocess.run(argv, capture_output=True, text=True, timeout=120)
        if done.returncode == 0 and "Validation PASSED" in done.stdout:
            ossie_res[kind] = "PASSED"
        else:
            lines = [ln.strip() for ln in (done.stdout + "\n" + done.stderr).splitlines() if ln.strip()]
            picked = [ln for ln in lines if ln.startswith("[") or "Error" in ln or "FAILED" in ln][:5] or lines[:5]
            ossie_res[kind] = picked
            for ln in picked:
                errors.append(f"ossie.{kind}: {ln[:180]}")

    chk = subprocess.run([py, str(GUIDE_DIR / "check_eob.py"), str(check_dir), unit], capture_output=True, text=True, timeout=120)
    chk_lines = [ln.strip() for ln in (chk.stdout + "\n" + chk.stderr).splitlines() if ln.strip()]
    chk_summary = chk_lines[-1] if chk_lines else "check_eob empty"
    if chk.returncode != 0 or not chk_summary.endswith(" 0 errors"):
        seen_eob: set[str] = set()
        for ln in chk_lines:
            if ln == chk_summary:
                continue
            if "error" in ln.lower() or "missing" in ln.lower() or "unknown" in ln.lower() or "invalid" in ln.lower() or ln.startswith(("-", "!", "*")):
                item = f"check_eob: {ln[:180]}"
                if item not in seen_eob:
                    seen_eob.add(item)
                    errors.append(item)
                if len(seen_eob) >= 20:
                    break
        if not any(e.startswith("check_eob:") for e in errors):
            errors.append(f"check_eob: {chk_summary[:180]}")

    is_valid = chk.returncode == 0 and chk_summary.endswith(" 0 errors") and all(v == "PASSED" for v in ossie_res.values())
    return {"valid": is_valid, "ossie": ossie_res, "check_eob": chk_summary, "errors": errors[:25]}


def _serialize_yaml_checked(obj: dict, path: Path) -> None:
    text = yaml.safe_dump(obj, sort_keys=False, allow_unicode=True, width=1000)
    # Roundtrip check to guarantee deterministic parse equivalence (plan.md Section 2.4)
    back = yaml.safe_load(text)
    if back != obj:
        raise ValueError(f"YAML roundtrip mismatch for {path.name}")
    path.write_text(text, encoding="utf-8")


def cmd_publish(args) -> int:
    unit = args.unit
    layers = ("semantic_model", "ontology", "mapping")
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    chk_dir = SCRATCH_DIR / f"check_{os.getpid()}"
    if chk_dir.exists():
        shutil.rmtree(chk_dir)
    chk_dir.mkdir(parents=True)

    missing = [l for l in layers if not (SCRATCH_DIR / f"staged.{l}.json").is_file()]
    if missing:
        print(json.dumps({"published": False, "valid": False, "errors": [f"Missing staged layer JSON: {missing}"]}) + _budget_line())
        return 1

    try:
        loaded: dict[str, dict] = {}
        for layer in layers:
            obj = json.loads((SCRATCH_DIR / f"staged.{layer}.json").read_text(encoding="utf-8"))
            loaded[layer] = obj
            _serialize_yaml_checked(obj, chk_dir / f"{unit}.{layer}.yaml")
        # Reject trivially empty bundles (plan.md Section 2.3 #5)
        empty_errs = []
        if not loaded["semantic_model"].get("datasets"):
            empty_errs.append("semantic_model.datasets is empty")
        if not loaded["ontology"].get("ontology"):
            empty_errs.append("ontology.ontology (concepts/relationships) is empty")
        if not loaded["mapping"].get("concept_mappings"):
            empty_errs.append("mapping.concept_mappings is empty")
        if empty_errs:
            _log_telemetry("publish", complete=True, valid=False, errors=len(empty_errs))
            print(json.dumps({"published": False, "valid": False, "errors": empty_errs}) + _budget_line())
            return 1
        res = _run_official_checks(chk_dir, unit)
        _log_telemetry("publish", complete=True, valid=res["valid"], errors=len(res["errors"]))
        if not res["valid"]:
            print(json.dumps({"published": False, **res}, indent=2, ensure_ascii=False)[:MAX_CHARS] + _budget_line())
            return 1
        # Atomic consistent 3-file publish: stage into temp names in ./out/ then replace all 3 together
        tmps = []
        for layer in layers:
            src = chk_dir / f"{unit}.{layer}.yaml"
            dst = OUT_DIR / f"{unit}.{layer}.yaml"
            tmp = OUT_DIR / f".{unit}.{layer}.yaml.tmp"
            shutil.copy2(src, tmp)
            tmps.append((tmp, dst))
        for tmp, dst in tmps:
            tmp.replace(dst)
        print(
            json.dumps(
                {
                    "published": True,
                    "valid": True,
                    "files": [f"out/{unit}.{l}.yaml" for l in layers],
                    "check_eob": res["check_eob"],
                    "ossie": res["ossie"],
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\nALL_FOUR_CHECKS_PASSED"
            + _budget_line()
        )
        return 0
    finally:
        shutil.rmtree(chk_dir, ignore_errors=True)


def cmd_validate_out(args) -> int:
    unit = args.unit
    layers = ("semantic_model", "ontology", "mapping")
    complete = all((OUT_DIR / f"{unit}.{l}.yaml").is_file() for l in layers)
    res = _run_official_checks(OUT_DIR, unit)
    _log_telemetry("validate", complete=complete, valid=res["valid"], errors=len(res["errors"]))
    print(json.dumps(res, indent=2, ensure_ascii=False)[:MAX_CHARS] + ("\nALL_FOUR_CHECKS_PASSED" if res["valid"] else "") + _budget_line())
    return 0 if res["valid"] else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("inspect-lake")
    p1.add_argument("--offset", type=int, default=0)
    p1.add_argument("--limit", type=int, default=30)
    p2 = sub.add_parser("profile")
    p2.add_argument("files", nargs="+")
    p2.add_argument("--sheet", default=None)
    p2.add_argument("--col-offset", type=int, default=0)
    p2.add_argument("--col-limit", type=int, default=25)
    p2.add_argument("--sample", type=int, default=3)
    p2.add_argument("--max-rows", type=int, default=20000)
    p2.add_argument("--raw-lines", type=int, default=60)
    p3 = sub.add_parser("check-join")
    p3.add_argument("file1")
    p3.add_argument("col1")
    p3.add_argument("file2")
    p3.add_argument("col2")
    p3.add_argument("--sheet1", default=None)
    p3.add_argument("--sheet2", default=None)
    p4 = sub.add_parser("stage")
    p4.add_argument("layer", choices=["semantic_model", "ontology", "mapping"])
    p4.add_argument("--file", required=True)
    p4.add_argument("--merge", action="store_true")
    p5 = sub.add_parser("publish")
    p5.add_argument("unit")
    p6 = sub.add_parser("validate-out")
    p6.add_argument("unit")
    args = ap.parse_args()
    try:
        return {
            "inspect-lake": cmd_inspect_lake,
            "profile": cmd_profile,
            "check-join": cmd_check_join,
            "stage": cmd_stage,
            "publish": cmd_publish,
            "validate-out": cmd_validate_out,
        }[args.cmd](args)
    except Exception as exc:
        print(f"TOOL_ERROR: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _ob_repaired_prompt(unit: str) -> str:
    return (
        "You are given a data lake: the files under `./lake/` (read-only). Build an ontology of this lake from scratch.\n\n"
        "Write exactly three files into `./out/`:\n"
        f"- `./out/{unit}.semantic_model.yaml` — the core layer: one dataset per logical table (how each file is read: format,\n"
        "  header rows, sheets, transforms), its fields with datatypes and descriptions, and the joins between datasets\n"
        "  (`relationships`, with cardinality and any non-equality condition);\n"
        f"- `./out/{unit}.ontology.yaml` — the concepts (entity and value types, identifiers) and their relationships;\n"
        f"- `./out/{unit}.mapping.yaml` — how dataset fields map to concepts and relationships.\n\n"
        "The format is Apache Ossie (three layers) with the EOB extensions described in `./guide/README.md`; complete\n"
        "examples are in `./guide/examples/`. Infer everything from the data itself: check keys for uniqueness, check how\n"
        "many values of a candidate join key are found on the other side, look at value distributions, units, codes and\n"
        "sentinel values. Put your evidence and uncertainty in EOB `note` / `confidence`, not in descriptions.\n\n"
        "STRICT AUDIT & ISOLATION RULES (post-hoc transcript audit discards ANY violation):\n"
        "1. NEVER use absolute paths (e.g. `/data/...`, `/tmp/...`), `~`, `$HOME`, or `..`. Use ONLY relative paths (`./lake/...`, `./guide/...`, `./out/...`).\n"
        "2. NEVER write to `/tmp`! Keep scripts in memory or put temporary drafts ONLY inside `./out/.scratch/`.\n"
        "3. NO network access of any kind and NEVER import `urllib`, `requests`, `httpx`, or `socket`. NEVER copy raw `http://` or `https://` URLs from data samples into commands, scripts, regexes, or YAML text (describe URL columns conceptually as 'web URL' instead).\n"
        "4. Read ONLY `./lake/` and `./guide/`. Write ONLY inside `./out/`. Always use the `Write` tool (NEVER `Bash` heredocs like `cat > ...`) to create files under `./out/.scratch/`.\n\n"
        "RECOMMENDED WORKFLOW (prevents YAML syntax errors, context overflow, and timeout):\n"
        "1. Explore with bounded helper commands (never dump entire CSVs or huge schemas into context):\n"
        "   - `python ./guide/ob_tools.py inspect-lake --offset 0 --limit 30`\n"
        "   - `python ./guide/ob_tools.py profile f0 f1 f2 --col-offset 0 --col-limit 25` (supports one or multiple file IDs)\n"
        "   - `python ./guide/ob_tools.py check-join <file_id1> <col1> <file_id2> <col2>`\n"
        "2. Build each layer as clean structured JSON in `./out/.scratch/` (avoid hand-writing tricky YAML quotes/colons!). "
        "For wide/multi-table lakes, write a compact Python generator script in `./out/.scratch/` via the `Write` tool that reads column names directly from `./lake/` and writes the JSONs, or split with `--merge`. Stage via:\n"
        "   - `python ./guide/ob_tools.py stage semantic_model --file ./out/.scratch/sm.json` (use `--merge` for multi-batch large lakes)\n"
        "   - `python ./guide/ob_tools.py stage ontology --file ./out/.scratch/on.json`\n"
        "   - `python ./guide/ob_tools.py stage mapping --file ./out/.scratch/mp.json`\n"
        "3. Serialize, roundtrip-check, run all 4 official Ossie + EOB checks, and atomically publish all 3 files together:\n"
        f"   - `python ./guide/ob_tools.py publish {unit}`\n"
        f"   (Or if you edit YAML directly, run `python ./guide/ob_tools.py validate-out {unit}`.)\n"
        "4. BUDGET DISCIPLINE: Watch the `[BUDGET]` line printed by `ob_tools.py`. When remaining time drops below 30% (`[BUDGET WARNING]`), "
        "STOP exploring immediately and publish a complete valid 3-file bundle covering all discovered files first; refine only if time remains.\n\n"
        "When `publish` (or `validate-out`) prints `ALL_FOUR_CHECKS_PASSED`, stop and reply with one line: DONE."
    )


def _prepare_ob_repaired_workdir(unit: str, unit_lake: Path, out_unit_dir: Path) -> Path:
    format_dir = OB_HARNESS / "guide"
    ossie_dir = format_dir / "ossie"
    work = out_unit_dir / "work"
    if work.exists():
        shutil.rmtree(work)
    (work / "out").mkdir(parents=True)
    shutil.copytree(unit_lake, work / "lake")
    guide = work / "guide"
    (guide / "examples").mkdir(parents=True)
    shutil.copy(format_dir / "README.md", guide / "README.md")
    shutil.copy(format_dir / "check_eob.py", guide / "check_eob.py")
    for p in sorted((format_dir / "examples").glob("*.yaml")):
        shutil.copy(p, guide / "examples" / p.name)
    for rel in OSSIE_FILES:
        (guide / "ossie" / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ossie_dir / rel, guide / "ossie" / rel)
    (guide / "ob_tools.py").write_text(_OB_TOOLS_PY, encoding="utf-8")
    (work / "TASK.md").write_text(_ob_repaired_prompt(unit), encoding="utf-8")
    for p in (work / "lake").rglob("*"):
        if p.is_file():
            p.chmod(0o444)
    return work


def _run_ob_repaired_unit(
    *,
    dataset: str,
    unit: str,
    lake_dir: Path,
    out_unit_dir: Path,
    timeout_sec: int,
    run_sig: str,
) -> dict[str, Any]:
    if str(OB_HARNESS) not in sys.path:
        sys.path.insert(0, str(OB_HARNESS))
    from eob_t1.audit import audit as official_audit  # unmodified official OB auditor!

    unit_lake = lake_dir / dataset / unit
    assert_clean_builder_workspace(unit_lake)
    fresh_attempt(out_unit_dir)
    work = _prepare_ob_repaired_workdir(unit, unit_lake, out_unit_dir)
    prompt = (work / "TASK.md").read_text(encoding="utf-8")

    bash_allow = [
        "python", "python3", "ls", "head", "tail", "wc", "cat", "file",
        "sort", "uniq", "cut", "awk", "grep", "mkdir", "cp", "mv", "echo", "find",
    ]
    net_deny = [
        "curl", "wget", "pip", "pip3", "uv", "npm", "npx", "pnpm", "yarn", "git",
        "ssh", "scp", "rsync", "nc", "ncat", "telnet", "ftp", "open", "brew",
        "conda", "mamba", "apt", "apt-get", "yum", "docker", "kubectl",
    ]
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
    settings_path = out_unit_dir / "claude-settings.json"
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

    transcript = out_unit_dir / "transcript.jsonl"
    stderr_log = out_unit_dir / "stderr.log"
    exit_code, timed_out, overflow_aborted = _run_with_overflow_guard(cmd, work, env, transcript, stderr_log, timeout_sec)
    elapsed = round(time.time() - t0, 2)

    # Save helper telemetry and clean private scratch before collecting deliverables
    telemetry_src = work / "out" / ".telemetry.jsonl"
    if telemetry_src.is_file():
        shutil.copy2(telemetry_src, out_unit_dir / "tool_telemetry.jsonl")
    shutil.rmtree(work / "out" / ".scratch", ignore_errors=True)
    if telemetry_src.is_file():
        telemetry_src.unlink()

    # Exact unmodified official OB post-hoc audit (plan.md Section 2.2)
    audit_report = official_audit([transcript], [str(work), str(work.resolve())])
    (out_unit_dir / "audit.json").write_text(json.dumps(audit_report, indent=1, ensure_ascii=False), encoding="utf-8")

    produced = [work / "out" / f"{unit}.{k}.yaml" for k in ("semantic_model", "ontology", "mapping")]
    eob_dir = out_unit_dir / "eob"
    eob_dir.mkdir(exist_ok=True)
    files_present: list[str] = []
    for p in produced:
        if p.is_file() and not p.is_symlink():
            shutil.copy2(p, eob_dir / p.name)
            files_present.append(p.name)

    has_all = complete_bundle(eob_dir, unit)
    if has_all:
        check_line, ossie_res, format_valid = _validate_eob_bundle(eob_dir, unit)
    else:
        check_line, ossie_res, format_valid = "missing files", {}, False

    diag = parse_transcript_diagnostics(transcript, stderr_log)
    helper_stats = parse_helper_telemetry(out_unit_dir / "tool_telemetry.jsonl")

    # Official status decision order matching eob_t1/methods/agent_cli.py:150-161 + plan.md Section 2.1!
    audit_clean = bool(audit_report.get("clean"))
    if not audit_clean:
        official_status = "audit_failed"
        detail = f"audit flags {audit_report.get('counts')}"
    elif timed_out:
        official_status = "timeout"
        detail = f"wall-clock limit reached; files present: {files_present}"
    elif not has_all:
        official_status = "no_output" if (exit_code == 0 or diag["context_limit_exceeded"] or overflow_aborted) else "failed"
        detail = "missing one or more of the three required YAML files"
    elif not format_valid:
        official_status = "format_error"
        detail = f"ossie={ossie_res} check_eob={check_line}"
    else:
        official_status = "ok"
        detail = check_line

    cli_info = {
        "cli": "claude-repaired",
        "model_id": DEFAULT_MODEL,
        "effort": "low",
        "exit": exit_code,
        "timed_out": timed_out,
        "overflow_aborted": overflow_aborted,
        "audit": {"clean": audit_clean, "counts": audit_report.get("counts", {})},
        "check_eob": check_line,
        "ossie": ossie_res,
        "files_present": files_present,
        **diag,
        **helper_stats,
    }
    atomic_json(out_unit_dir / "cli-info.json", cli_info)

    rec = {
        "run_signature": run_sig,
        "baseline": "c_repaired_27b",
        "dataset": dataset,
        "unit": unit,
        "status": official_status,
        "cli_exit_code": exit_code,
        "timed_out": timed_out,
        "overflow_aborted": overflow_aborted,
        "audit_clean": audit_clean,
        "audit_counts": audit_report.get("counts", {}),
        "files_present": files_present,
        "complete_bundle": has_all,
        "format_valid": format_valid,
        "check_eob": check_line,
        "ossie": ossie_res,
        "seconds": elapsed,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
        "detail": detail[:500],
        "out_dir": str(out_unit_dir),
        "artifact_sha256": sha256_tree(eob_dir) if has_all else None,
        **diag,
        **helper_stats,
    }
    atomic_json(out_unit_dir / "run.json", rec)
    return rec


def _write_ob_summary_csv(arm_root: Path, mtag: str, modtag: str, records: list[dict[str, Any]]) -> Path:
    summary_path = arm_root / "summary.csv"
    tmp_path = arm_root / "summary.csv.tmp"
    fields = ["method", "model", "dataset", "unit", "status", "audit_clean", "eob_dir", "check_eob"]
    with tmp_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in sorted(records, key=lambda x: (x["dataset"], x["unit"])):
            w.writerow(
                {
                    "method": mtag,
                    "model": modtag,
                    "dataset": r["dataset"],
                    "unit": r["unit"],
                    "status": r["status"],
                    "audit_clean": "" if r.get("audit_clean") is None else str(r["audit_clean"]),
                    "eob_dir": "eob",
                    "check_eob": str(r.get("detail", "")).replace("\n", " ")[:240],
                }
            )
    tmp_path.replace(summary_path)
    return summary_path


def run_ob_repaired_suite(
    *,
    out_root: Path,
    lake_dir: Path = OB_LAKE_DIR,
    datasets: list[str] | None = None,
    units_filter: list[str] | None = None,
    workers: int = 4,
    timeout_sec: int = 1800,
    lb_base_url: str = DEFAULT_LB_BASE_URL,
    score_after: bool = True,
) -> dict[str, Any]:
    require_lb(lb_base_url)
    out_root = project_output(out_root)
    all_units = discover_ob_units(lake_dir, datasets=datasets)
    if units_filter:
        uf = set(units_filter)
        all_units = [(ds, u) for ds, u in all_units if u in uf or f"{ds}/{u}" in uf]
    if not all_units:
        raise ValueError("No OB units selected")
    if not datasets and not units_filter and lake_dir == OB_LAKE_DIR:
        if Counter(ds for ds, _ in all_units) != {"bi-bench": 83, "fdabench": 10, "kramabench": 6}:
            raise ValueError("Incomplete OB materialization")
    for ds, u in all_units:
        assert_clean_builder_workspace(lake_dir / ds / u)

    out_root.mkdir(parents=True, exist_ok=True)
    mtag, modtag = "claude_repaired", "qwen27b"

    inputs_manifest = {f"{ds}/{u}": sha256_tree(lake_dir / ds / u) for ds, u in all_units}
    helper_digests = {"ob_tools.py": hashlib.sha256(_OB_TOOLS_PY.encode("utf-8")).hexdigest()}
    prov = compute_run_provenance(
        suite="ob",
        arm="c_repaired_27b",
        inputs_digest=sha256_json(inputs_manifest),
        model=DEFAULT_MODEL,
        prompt_text=_ob_repaired_prompt("{unit}"),
        helper_digests=helper_digests,
        budget_cfg={"timeout_sec": timeout_sec, "max_output_tokens": 16384},
        code_files=[
            Path(__file__),
            CLAUDE_REPAIRED_WRAPPER,
            Path(__file__).with_name("repair_common.py"),
            Path(__file__).with_name("ob_harness.py"),
        ],
        validator_files=[
            OB_HARNESS / "eob_t1" / "audit.py",
            OB_HARNESS / "guide" / "check_eob.py",
            OB_HARNESS / "guide" / "ossie" / "validation" / "validate.py",
        ],
    )
    run_sig = prov["run_signature"]
    atomic_json(out_root / "provenance.json", prov)

    run_log = out_root / "records.jsonl"
    existing: dict[tuple[str, str], dict[str, Any]] = {}
    for rec in read_records(run_log):
        if rec.get("run_signature") != run_sig:
            continue
        pair = (rec["dataset"], rec["unit"])
        unit_eob = out_root / "runs" / f"{mtag}-{modtag}" / f"{pair[0]}-{pair[1]}" / "eob"
        if (
            rec.get("status") == "ok"
            and complete_bundle(unit_eob, pair[1])
            and rec.get("artifact_sha256") == sha256_tree(unit_eob)
        ):
            existing[pair] = rec
        elif rec.get("status") in _TERMINAL_FAILURES:
            existing[pair] = rec

    todo = [p for p in all_units if p not in existing]
    print(f"[OB][c_repaired_27b] sig={run_sig[:12]} total={len(all_units)} cached={len(existing)} todo={len(todo)}", flush=True)

    results_map = dict(existing)

    def _exec_one(pair: tuple[str, str]) -> dict[str, Any]:
        ds, u = pair
        unit_out = out_root / "runs" / f"{mtag}-{modtag}" / f"{ds}-{u}"
        return _run_ob_repaired_unit(
            dataset=ds,
            unit=u,
            lake_dir=lake_dir,
            out_unit_dir=unit_out,
            timeout_sec=timeout_sec,
            run_sig=run_sig,
        )

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_exec_one, pair): pair for pair in todo}
        for fut in as_completed(futs):
            pair = futs[fut]
            try:
                rec = fut.result()
            except Exception as exc:
                rec = {
                    "run_signature": run_sig,
                    "baseline": "c_repaired_27b",
                    "dataset": pair[0],
                    "unit": pair[1],
                    "status": "failed",
                    "seconds": 0.0,
                    "detail": f"{type(exc).__name__}: {exc}"[:500],
                }
            results_map[pair] = rec
            with _SUMMARY_LOCK:
                with run_log.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(
                f"[OB][c_repaired_27b] {pair[0]}/{pair[1]} -> {rec['status']} "
                f"({rec.get('seconds')}s, audit={rec.get('audit_clean')}, fmt={rec.get('format_valid')}, "
                f"ovf={rec.get('context_limit_exceeded')}, 1st_valid={rec.get('first_valid_sec')}s)",
                flush=True,
            )

    all_recs = [results_map[p] for p in all_units]
    _write_ob_summary_csv(out_root, mtag, modtag, all_recs)

    score_info: dict[str, Any] = {}
    if score_after:
        score_info = score_ob_atomically(
            arm_root=out_root,
            lake_dir=lake_dir,
            mtag=mtag,
            modtag=modtag,
            results_map=results_map,
            jobs=min(workers * 2, 8),
        )

    statuses = Counter(r["status"] for r in all_recs)
    errors = sum(n for s, n in statuses.items() if s != "ok" and s not in _TERMINAL_FAILURES)
    summary = {
        "arm": "c_repaired_27b",
        "run_signature": run_sig,
        "total": len(all_recs),
        "ok": statuses["ok"],
        "errors": errors,
        "statuses": dict(sorted(statuses.items())),
        "audit_failures": sum(1 for r in all_recs if r.get("audit_clean") is False),
        "timeouts": sum(1 for r in all_recs if r.get("timed_out")),
        "context_overflows": sum(1 for r in all_recs if r.get("context_limit_exceeded")),
        "score": score_info,
    }
    atomic_json(out_root / "arm_summary.json", summary)
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="Run Version 3 (c_repaired_27b) on OntologyBench T1")
    ap.add_argument("--out-root", required=True)
    ap.add_argument("--lake-dir", default=str(OB_LAKE_DIR))
    ap.add_argument("--datasets", nargs="*", default=None)
    ap.add_argument("--units", nargs="*", default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--no-score", action="store_true")
    args = ap.parse_args()
    res = run_ob_repaired_suite(
        out_root=Path(args.out_root),
        lake_dir=Path(args.lake_dir),
        datasets=args.datasets,
        units_filter=args.units,
        workers=args.workers,
        timeout_sec=args.timeout,
        score_after=not args.no_score,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    sc = res.get("score") or {}
    if res["errors"] or (sc and not sc.get("published")):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
