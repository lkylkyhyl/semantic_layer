#!/usr/bin/env python3
"""Compact Executable Semantic Contract Distiller for OntologyBench (Codex Step-2 Pilot).

Preserves 100% official Apache Ossie + `check_eob.py` validity (zero modifications to upstream harness!)
while eliminating the 3-file YAML Context Bloat Tax (targeting 4-10x fewer agent-visible bytes):

  - `compact`:
      * Keeps ONLY DuckDB-verified datasets (exact `raw.path`, minimal `parse` keys, verified `source` SQL,
        verified minimal `primary_key`/`grain`), verified fields (stripping verbose prose descriptions),
        verified relationships (with concise M:N guard), and verified metrics (with exact SQL formulas).
      * Exposes unverified `unknown` datasets ONLY as a compact 1-line `ai_context.instructions` raw-file
        index for on-demand inspection, plus concise `[Overridable Scope]` tag on `WHERE`-filtered datasets.
      * Distills `ontology.yaml` and `mapping.yaml` to minimal valid Ossie stubs (~0.4 KB instead of ~62 KB).
  - `compact_rand`:
      * Applies the EXACT SAME boilerplate distillation (same minimal ontology/mapping stubs, same stripped
        prose descriptions) on top of our constraint-matched `rand` pruned bundle so `compact_rand / compact`
        byte ratio stays ~1.00x (isolating DuckDB physical verification from pure context compression!).
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import copy
import csv
import json
import os
import statistics
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from contract_compiler import (
        append_ai_instruction,
        check_semantic_closure,
        fast_yaml_dump,
        fast_yaml_load,
        parse_eob,
        set_eob,
        validate_ossie_eob,
        write_eob_bundle,
    )
except ImportError:
    from ob_contract_compiler import (
        append_ai_instruction,
        check_semantic_closure,
        fast_yaml_dump,
        fast_yaml_load,
        parse_eob,
        set_eob,
        validate_ossie_eob,
        write_eob_bundle,
    )

ESSENTIAL_PARSE_KEYS = {"delimiter", "sep", "encoding", "skiprows", "header", "header_row", "sheet", "sheet_name", "usecols", "nrows", "na_values", "data_row_ranges"}


def _compact_eob_ds(ds: dict) -> None:
    """Keep ONLY physically actionable EOB keys (raw.path, essential parse keys, grain) — strip verbose transforms/prose."""
    e = parse_eob(ds)
    if not e:
        ds.pop("custom_extensions", None)
        return
    compact_e: dict[str, Any] = {}
    if "source_kind" in e:
        compact_e["source_kind"] = e["source_kind"]
    if "raw" in e:
        raw = e["raw"]
        if isinstance(raw, dict):
            r2 = {k: v for k, v in raw.items() if k in ("path", "paths", "file", "files", "glob", "table", "relation")}
            if r2:
                compact_e["raw"] = r2
        elif raw:
            compact_e["raw"] = raw
    if isinstance(e.get("parse"), dict):
        p2 = {k: v for k, v in e["parse"].items() if k in ESSENTIAL_PARSE_KEYS}
        if p2:
            compact_e["parse"] = p2
    if "grain" in e:
        compact_e["grain"] = e["grain"]
    set_eob(ds, compact_e)


def _compact_eob_rel(rel: dict) -> None:
    e = parse_eob(rel)
    if not e:
        rel.pop("custom_extensions", None)
        return
    compact_e = {k: v for k, v in e.items() if k in ("cardinality", "join_type")}
    set_eob(rel, compact_e)


def _compact_eob_field(f: dict) -> None:
    """Keep ONLY physically actionable field semantics (unit, value_labels, na_values, sentinels)."""
    e = parse_eob(f)
    if not e:
        f.pop("custom_extensions", None)
        return
    compact_e = {k: v for k, v in e.items() if k in ("unit", "value_labels", "na_values", "sentinels")}
    set_eob(f, compact_e)


def _truncate_desc(val: Any, max_len: int = 80) -> str | None:
    if not isinstance(val, str):
        return None
    s = " ".join(val.split())
    if not s:
        return None
    if len(s) <= max_len:
        return s
    return s[: max_len - 3].rstrip() + "..."


def _minimal_valid_ontology_and_mapping(sm: dict, unit: str) -> tuple[dict, dict]:
    """Emit minimal valid Ossie ontology.yaml + mapping.yaml (~0.4 KB) passing validate.py & check_eob.py with 0 errors."""
    sm_name = str(sm.get("name") or unit)
    dsets = sm.get("datasets") or []
    first_ds = dsets[0] if dsets else None
    first_f = (first_ds.get("fields") or [None])[0] if first_ds else None

    on = {
        "version": "0.2.0.dev0",
        "name": f"{unit}_contract_ontology",
        "ontology": [
            {
                "concept": "PrimaryRecord",
                "type": "EntityType",
                "description": f"Compact executable semantic contract anchor for {unit}.",
            }
        ],
    }
    cm = []
    if first_ds and first_f:
        cm.append({
            "concept": "PrimaryRecord",
            "object_mappings": [{"expression": f"{first_ds['name']}.{first_f['name']}"}],
        })
    mp = {
        "version": "0.2.0.dev0",
        "name": f"{unit}_contract_mapping",
        "ontology_ref": {"name": on["name"], "iri": f"./{unit}.ontology.yaml"},
        "semantic_model_ref": {"name": sm_name, "iri": f"./{unit}.semantic_model.yaml"},
        "concept_mappings": cm,
    }
    return on, mp


def distill_semantic_model(
    sm_in: dict,
    verdicts: dict | None,
    orig_sm: dict | None,
    *,
    is_verified_contract: bool,
) -> dict:
    """Distill semantic_model.yaml into a lean executable contract (4-10x smaller than raw Ossie triplet)."""
    sm = copy.deepcopy(sm_in)
    sm.pop("custom_extensions", None)
    d_desc = _truncate_desc(sm.get("description"), 100)
    if d_desc:
        sm["description"] = d_desc
    else:
        sm.pop("description", None)
    sm.pop("ai_context", None)

    kept_ds_names = set()
    for ds in sm.get("datasets") or []:
        dname = str(ds.get("name") or "")
        kept_ds_names.add(dname)
        ds.pop("description", None)
        ds.pop("ai_context", None)
        _compact_eob_ds(ds)

        # Compact fields: strip verbose descriptions & non-essential metadata; keep name, datatype, expression, dimension/time
        for f in ds.get("fields") or []:
            f.pop("description", None)
            f.pop("ai_context", None)
            _compact_eob_field(f)

        # Concise overridable-scope tag ONLY on verified contract when dataset SQL has WHERE
        if is_verified_contract and verdicts:
            dv = verdicts["datasets"].get(dname, {})
            if dv.get("has_where"):
                append_ai_instruction(ds, "[Overridable Scope] Default WHERE in source SQL; override if query scope differs.")

    # Compact relationships
    m2m_notes = []
    for rel in sm.get("relationships") or []:
        rname = str(rel.get("name") or "")
        rel.pop("description", None)
        rel.pop("ai_context", None)
        _compact_eob_rel(rel)
        if is_verified_contract and verdicts:
            jv = verdicts["joins"].get(rname, {})
            if jv.get("is_m2m"):
                m2m_notes.append(f"{rname}({rel.get('from')}->{rel.get('to')},max_m={jv.get('max_m')})")

    # Compact metrics (keep short description <= 60 chars + exact SQL expression!)
    for met in sm.get("metrics") or []:
        md = _truncate_desc(met.get("description"), 60)
        if md:
            met["description"] = md
        else:
            met.pop("description", None)
        met.pop("custom_extensions", None)
        met.pop("ai_context", None)

    # Concise top-level caveats ONLY for verified contract: M:N guard + compact unknown-source index for on-demand inspection
    if is_verified_contract and verdicts and orig_sm:
        if m2m_notes:
            append_ai_instruction(sm, f"[M:N Guard] Pre-aggregate/dedup before summing: {'; '.join(m2m_notes[:6])}.")
        unk_files = []
        for ods in orig_sm.get("datasets") or []:
            odn = str(ods.get("name") or "")
            if odn not in kept_ds_names and verdicts["datasets"].get(odn, {}).get("status") == "unknown":
                raw = parse_eob(ods).get("raw")
                p = raw.get("path") if isinstance(raw, dict) else (raw if isinstance(raw, str) else odn)
                unk_files.append(f"{odn}({p})")
        if unk_files:
            append_ai_instruction(sm, f"[Unverified Sources — inspect ./lake/ directly if needed]: {', '.join(unk_files[:10])}.")
        unk_joins = [
            f"{rn}({jv.get('reason','')[:40]})"
            for rn, jv in verdicts["joins"].items()
            if jv.get("status") == "unknown"
        ]
        if unk_joins:
            append_ai_instruction(sm, f"[Withheld Unverified/Ambiguous Joins]: {'; '.join(unk_joins[:6])}.")

    assert not check_semantic_closure(sm), f"Compact closure error: {check_semantic_closure(sm)[:5]}"
    return sm


def _distill_one(task: tuple) -> tuple[list[dict], dict]:
    cfg, ds, u, base_reg_str, out_reg_str, harness_dir_str, py_exe, verdicts, row_meta = task
    base_reg = Path(base_reg_str)
    out_reg = Path(out_reg_str)
    harness_dir = Path(harness_dir_str)
    m_base, mod = cfg.split("-", 1)

    orig_eob = base_reg / "runs" / cfg / f"{ds}-{u}" / "eob"
    hard_eob = base_reg / "runs" / f"hard_{m_base}-{mod}" / f"{ds}-{u}" / "eob"
    rand_eob = base_reg / "runs" / f"rand_{m_base}-{mod}" / f"{ds}-{u}" / "eob"

    orig_sm = fast_yaml_load((orig_eob / f"{u}.semantic_model.yaml").read_text(encoding="utf-8"))
    hard_sm = fast_yaml_load((hard_eob / f"{u}.semantic_model.yaml").read_text(encoding="utf-8"))
    rand_sm = fast_yaml_load((rand_eob / f"{u}.semantic_model.yaml").read_text(encoding="utf-8"))

    reg_rows: list[dict] = []
    # Symlink orig into out_reg cleanly
    orig_dst = out_reg / "runs" / cfg / f"{ds}-{u}" / "eob"
    orig_dst.parent.mkdir(parents=True, exist_ok=True)
    if orig_dst.is_symlink():
        orig_dst.unlink()
    if not orig_dst.exists():
        os.symlink(orig_eob.resolve(), orig_dst)
    reg_rows.append(dict(row_meta))

    stats = {"config": cfg, "dataset": ds, "unit": u}
    stats["orig_bytes"] = sum(p.stat().st_size for p in orig_eob.glob("*.yaml"))

    for tag, src_sm, is_ver in (("compact", hard_sm, True), ("compact_rand", rand_sm, False)):
        c_sm = distill_semantic_model(src_sm, verdicts, orig_sm, is_verified_contract=is_ver)
        c_on, c_mp = _minimal_valid_ontology_and_mapping(c_sm, u)
        m_method = f"{tag}_{m_base}"
        m_cfg = f"{m_method}-{mod}"
        dst = out_reg / "runs" / m_cfg / f"{ds}-{u}" / "eob"
        write_eob_bundle(dst, u, c_sm, c_on, c_mp)
        ok, vres = validate_ossie_eob(dst, u, harness_dir, py_exe)
        assert ok, f"{m_cfg} {ds}/{u} failed Ossie/check_eob: {vres}"
        stats[f"{tag}_bytes"] = sum(p.stat().st_size for p in dst.glob("*.yaml"))
        reg_rows.append({
            "method": m_method, "model": mod, "dataset": ds, "unit": u,
            "status": "ok",
            "audit_clean": row_meta.get("audit_clean", ""),
            "eob_dir": "eob",
            "check_eob": vres.get("check_eob", ""),
        })
    return reg_rows, stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-registry", required=True)
    ap.add_argument("--out-registry", required=True)
    ap.add_argument("--slice", required=True)
    ap.add_argument("--configs", nargs="+", default=["codex-gpt"])
    ap.add_argument("--harness-dir", default="/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness")
    ap.add_argument("--python-bin", default=None)
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()

    base_reg = Path(args.base_registry)
    out_reg = Path(args.out_registry)
    harness_dir = Path(args.harness_dir)
    py_exe = args.python_bin or sys.executable

    qs = [json.loads(l) for l in Path(args.slice).read_text(encoding="utf-8").splitlines() if l.strip()]
    target_units = {(q["dataset"], q["unit"]) for q in qs}

    verdict_map = {}
    for ln in (base_reg / "compile_ledger.jsonl").read_text(encoding="utf-8").splitlines():
        if ln.strip():
            r = json.loads(ln)
            verdict_map[(r["config"], r["dataset"], r["unit"])] = r["verdicts"]

    orig_rows = {}
    with (base_reg / "summary.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            cfg = f"{r['method']}-{r['model']}"
            if cfg in args.configs and (r["dataset"], r["unit"]) in target_units:
                orig_rows[(cfg, r["dataset"], r["unit"])] = r

    tasks = []
    for (cfg, ds, u), rmeta in sorted(orig_rows.items()):
        tasks.append((cfg, ds, u, str(base_reg), str(out_reg), str(harness_dir), py_exe, verdict_map[(cfg, ds, u)], rmeta))

    print(f"Distilling {len(tasks)} bundles -> {out_reg} (jobs={args.jobs})...", flush=True)
    all_rows, all_stats = [], []
    with cf.ProcessPoolExecutor(max_workers=args.jobs) as pool:
        for rrows, st in pool.map(_distill_one, tasks):
            all_rows.extend(rrows)
            all_stats.append(st)

    out_reg.mkdir(parents=True, exist_ok=True)
    with (out_reg / "summary.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["method", "model", "dataset", "unit", "status", "audit_clean", "eob_dir", "check_eob"])
        w.writeheader()
        w.writerows(all_rows)
    (out_reg / "distill_stats.json").write_text(json.dumps(all_stats, indent=2), encoding="utf-8")

    # Verify export_agent_view byte sizes and compression ratio!
    sys.path.insert(0, str(harness_dir))
    os.environ["EOB_T1_DIR"] = str(out_reg)
    from eob_t2.agent_view import export_agent_view, resolve_ontology_dir

    for cfg in args.configs:
        m_base, mod = cfg.split("-", 1)
        sub = [s for s in all_stats if s["config"] == cfg]
        exp_sizes = {"orig": [], "compact": [], "compact_rand": []}
        with tempfile.TemporaryDirectory(prefix="distill-av-") as td:
            for s in sub:
                ds, u = s["dataset"], s["unit"]
                for lbl, spec in (("orig", f"pred:{cfg}"), ("compact", f"pred:compact_{m_base}-{mod}"), ("compact_rand", f"pred:compact_rand_{m_base}-{mod}")):
                    odir, ost = resolve_ontology_dir(spec, ds, u)
                    assert odir is not None and ost in ("pred_ok", "pred_invalid_used"), (lbl, ds, u, ost)
                    dst = Path(td) / f"{lbl}_{ds}_{u}"
                    export_agent_view(Path(odir), dst, u)
                    exp_sizes[lbl].append(sum(p.stat().st_size for p in dst.glob("*.yaml")))
        ratios_comp = [o / c for o, c in zip(exp_sizes["orig"], exp_sizes["compact"]) if c > 0]
        ratios_rc = [r / c for c, r in zip(exp_sizes["compact"], exp_sizes["compact_rand"]) if c > 0]
        print(f"\n=== DISTILLATION VERIFIED ({cfg}, n={len(sub)} units, 100% Ossie+check_eob 0 errors) ===")
        for lbl in ("orig", "compact", "compact_rand"):
            arr = exp_sizes[lbl]
            print(f"  {lbl:14s}: mean={statistics.mean(arr):8.0f}B  median={statistics.median(arr):8.0f}B  sum={sum(arr):8d}B")
        print(f"  Compression (orig / compact)      : mean={statistics.mean(ratios_comp):.2f}x  median={statistics.median(ratios_comp):.2f}x  (total {sum(exp_sizes['orig'])/sum(exp_sizes['compact']):.2f}x)")
        print(f"  Control parity (rand / compact)   : mean={statistics.mean(ratios_rc):.3f}  median={statistics.median(ratios_rc):.3f}  min={min(ratios_rc):.3f}  max={max(ratios_rc):.3f}")


if __name__ == "__main__":
    main()
