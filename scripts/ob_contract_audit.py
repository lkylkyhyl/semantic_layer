#!/usr/bin/env python3
"""Zero-Leakage Dual-Axis Executable Contract Auditor for OntologyBench T1 Ontologies.

Uses the EXACT same single-source-of-truth `verify_ontology` engine from `contract_compiler.py`
so audit statistics and compiled contract registries are 100% consistent.

Strictly mounts ONLY:
  - Masked data lake (`--lake-dir`)
  - Predicted T1 ontologies (`--t1-dir`, e.g., OntologyBench-Data/predicted-ontologies/t1)
NEVER reads gold ontologies, downstream questions, or ground-truth answers.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

# Import single-source-of-truth verifier from sibling module
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from contract_compiler import fast_yaml_load, parse_eob, sanitize_doc, verify_ontology
except ImportError:
    from ob_contract_compiler import fast_yaml_load, parse_eob, sanitize_doc, verify_ontology


def audit_one_run(args: tuple) -> dict:
    cfg, ds_name, unit, status, eob_dir_str, unit_lake_str, lake_root_str, t1_root_str = args
    rec: dict[str, Any] = {
        "config": cfg, "dataset": ds_name, "unit": unit, "t1_status": status,
        "datasets": 0, "parse_verified": 0, "parse_refuted": 0, "parse_unknown": 0,
        "fields_total": 0, "fields_verified": 0, "fields_renamed": 0, "fields_refuted": 0, "fields_unknown": 0,
        "grains_total": 0, "grains_verified": 0, "grains_refuted": 0, "grains_unknown": 0,
        "joins_total": 0, "joins_verified": 0, "joins_refuted_fanout": 0, "joins_refuted_other": 0,
        "joins_unknown_competing": 0, "joins_unknown_other": 0, "joins_valid_m2m": 0,
        "joins_nontrivial_verified": 0,
        "metrics_total": 0, "metrics_dep_verified": 0, "metrics_dep_refuted": 0, "metrics_dep_unknown": 0,
        "cond_mappings": 0, "hardcoded_where_ds": 0, "attr_sem_cols": 0,
        "nontrivial_ops": [],
        "refuted_examples": [],
    }
    if status not in ("ok", "invalid") or not eob_dir_str:
        return rec
    eob_dir = Path(eob_dir_str).resolve()
    unit_lake = Path(unit_lake_str).resolve()
    if not eob_dir.is_relative_to(Path(t1_root_str).resolve()) or not unit_lake.is_relative_to(Path(lake_root_str).resolve()):
        raise ValueError(f"Path escape rejected: {eob_dir} / {unit_lake}")
    sm_files = sorted(eob_dir.glob("*.semantic_model.yaml"))
    on_files = sorted(eob_dir.glob("*.ontology.yaml"))
    mp_files = sorted(eob_dir.glob("*.mapping.yaml"))
    if not sm_files:
        return rec
    try:
        sm = sanitize_doc(fast_yaml_load(sm_files[0].read_text(encoding="utf-8")))
        on = sanitize_doc(fast_yaml_load(on_files[0].read_text(encoding="utf-8"))) if on_files else {}
        mp = sanitize_doc(fast_yaml_load(mp_files[0].read_text(encoding="utf-8"))) if mp_files else {}
    except Exception as ex:
        rec["yaml_error"] = str(ex)[:120]
        return rec

    verdicts = verify_ontology(sm, on, mp, Path(unit_lake_str))

    dsets = sm.get("datasets") or []
    rec["datasets"] = len(dsets)
    ds_map = {str(ds.get("name") or f"ds_{i}"): ds for i, ds in enumerate(dsets)}

    for dname, dv in verdicts["datasets"].items():
        if dv.get("has_where"):
            rec["hardcoded_where_ds"] += 1
        st = dv["status"]
        if st == "verified":
            rec["parse_verified"] += 1
            ds_obj = ds_map.get(dname, {})
            p_ds = parse_eob(ds_obj).get("parse") or {}
            if (dv.get("n_files", 0) > 1) or dv.get("note") == "source_sql_duckdb" or (isinstance(p_ds, dict) and (p_ds.get("skiprows") or p_ds.get("nrows") or p_ds.get("sheet_name"))):
                rec["nontrivial_ops"].append(f"parse_or_sql_clean:{dname}({dv.get('note')})")
        elif st == "refuted":
            rec["parse_refuted"] += 1
            if len(rec["refuted_examples"]) < 6:
                rec["refuted_examples"].append(f"parse:{dname}:{dv.get('note')}")
        else:
            rec["parse_unknown"] += 1

    for ds_obj in dsets:
        for f in ds_obj.get("fields") or []:
            fe = parse_eob(f)
            if fe.get("unit") or fe.get("value_labels") or fe.get("na_values") or fe.get("sentinels"):
                rec["attr_sem_cols"] += 1

    for fkey, fv in verdicts["fields"].items():
        rec["fields_total"] += 1
        st = fv["status"]
        if st == "verified":
            rec["fields_verified"] += 1
            if fv.get("renamed"):
                rec["fields_renamed"] += 1
        elif st == "refuted":
            rec["fields_refuted"] += 1
            if len(rec["refuted_examples"]) < 6:
                rec["refuted_examples"].append(f"missing_col:{fkey}->{fv.get('raw_col')}")
        else:
            rec["fields_unknown"] += 1

    for dname, gv in verdicts["grains"].items():
        rec["grains_total"] += 1
        st = gv["status"]
        if st == "verified":
            rec["grains_verified"] += 1
            if len(gv.get("grain") or []) > 1:
                rec["nontrivial_ops"].append(f"composite_grain:{dname}({','.join(map(str, gv['grain']))})")
        elif st == "refuted":
            rec["grains_refuted"] += 1
            if len(rec["refuted_examples"]) < 6:
                rec["refuted_examples"].append(f"grain:{dname}:{gv.get('reason')}")
        else:
            rec["grains_unknown"] += 1

    rel_map = {str(r.get("name") or f"rel_{i}"): r for i, r in enumerate(sm.get("relationships") or [])}
    for rname, jv in verdicts["joins"].items():
        rec["joins_total"] += 1
        st = jv["status"]
        rsn = str(jv.get("reason") or "")
        rel = rel_map.get(rname, {})
        f_cols = [str(c) for c in (rel.get("from_columns") or [])]
        t_cols = [str(c) for c in (rel.get("to_columns") or [])]
        is_nt = (len(f_cols) > 1) or ([c.lower() for c in f_cols] != [c.lower() for c in t_cols])
        if st == "verified":
            if jv.get("is_m2m"):
                rec["joins_valid_m2m"] += 1
                if is_nt:
                    rec["nontrivial_ops"].append(f"verified_m2m:{rname}")
            else:
                rec["joins_verified"] += 1
                if is_nt:
                    rec["joins_nontrivial_verified"] += 1
                    rec["nontrivial_ops"].append(f"verified_nontrivial_join:{rname}({f_cols}->{t_cols})")
        elif st == "refuted":
            if rsn.startswith("fanout_violation"):
                rec["joins_refuted_fanout"] += 1
            else:
                rec["joins_refuted_other"] += 1
            if len(rec["refuted_examples"]) < 6:
                rec["refuted_examples"].append(f"join:{rname}:{rsn}")
        else:
            if rsn.startswith("competing_target"):
                rec["joins_unknown_competing"] += 1
            else:
                rec["joins_unknown_other"] += 1
                # Note: unverified non-equi joins are excluded from the replayable closed-op gate per Codex P1 review!

    met_map = {str(m.get("name") or f"met_{i}"): m for i, m in enumerate(sm.get("metrics") or [])}
    for mname, mv in verdicts["metrics"].items():
        rec["metrics_total"] += 1
        st = mv["status"]
        if st == "verified":
            rec["metrics_dep_verified"] += 1
            m_obj = met_map.get(mname, {})
            expr = m_obj.get("expression")
            expr_s = ""
            if isinstance(expr, dict) and expr.get("dialects"):
                expr_s = str(expr["dialects"][0].get("expression", ""))
            elif isinstance(expr, str):
                expr_s = expr
            if re.search(r"[/\*\-\+]|CASE\b|FILTER\b|DISTINCT\b", expr_s, re.I) or len(set(tuple(x) for x in (mv.get("refs") or []))) >= 2:
                rec["nontrivial_ops"].append(f"verified_metric:{mname}")
        elif st == "refuted":
            rec["metrics_dep_refuted"] += 1
        else:
            rec["metrics_dep_unknown"] += 1

    # Count EOB conditional_mappings across sm and mp
    def _count_cond(node: Any) -> int:
        cnt = 0
        if isinstance(node, dict):
            e = parse_eob(node)
            if isinstance(e.get("conditional_mappings"), list):
                cnt += len(e["conditional_mappings"])
            for k, v in node.items():
                if k != "custom_extensions":
                    cnt += _count_cond(v)
        elif isinstance(node, list):
            for x in node:
                cnt += _count_cond(x)
        return cnt

    rec["cond_mappings"] = _count_cond(sm) + _count_cond(mp)
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lake-dir", required=True)
    ap.add_argument("--t1-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()

    lake_dir = Path(args.lake_dir)
    t1_dir = Path(args.t1_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    built_units = set()
    for ds in ("bi-bench", "fdabench", "kramabench"):
        d = lake_dir / ds
        if d.is_dir():
            for u in d.iterdir():
                if u.is_dir() and any(u.rglob("*")):
                    built_units.add((ds, u.name))

    rows = list(csv.DictReader((t1_dir / "summary.csv").open()))
    jobs = []
    for r in rows:
        key = (r["dataset"], r["unit"])
        if key not in built_units:
            continue
        cfg = f"{r['method']}-{r['model']}"
        eob_dir = str(t1_dir / "runs" / cfg / f"{r['dataset']}-{r['unit']}" / r["eob_dir"]) if r.get("eob_dir") else ""
        jobs.append((cfg, r["dataset"], r["unit"], r["status"], eob_dir, str(lake_dir / r["dataset"] / r["unit"]), str(lake_dir), str(t1_dir)))

    t0 = time.time()
    print(f"Auditing {len(jobs)} T1 config-unit slots across {len(built_units)} built T2 units (jobs={args.jobs})...", flush=True)
    results = []
    with cf.ProcessPoolExecutor(max_workers=args.jobs) as pool:
        futs = [pool.submit(audit_one_run, j) for j in jobs]
        for i, fut in enumerate(cf.as_completed(futs), 1):
            results.append(fut.result())
            if i % 100 == 0 or i == len(jobs):
                print(f"  progress: {i}/{len(jobs)} ({time.time()-t0:.1f}s)", flush=True)

    (out_dir / "audit_runs.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in results) + "\n", encoding="utf-8"
    )

    by_cfg = defaultdict(list)
    for r in results:
        by_cfg[r["config"]].append(r)

    lines = [
        f"# Zero-Leakage DuckDB Dual-Axis Contract Audit v3 ({len(built_units)} Built T2 Units x 12 Builders = {len(results)} Slots)",
        "",
        "> Single-source-of-truth verifier (`contract_compiler.verify_ontology` v3): root-confined + DuckDB `enable_external_access=false`, safe TEMP-TABLE SQL replay (incl. PIVOT & inter-dataset deps), logical field expression projection, typed join equality, both-side cardinality checks, sparse coverage separated from validity, deterministic 120-dataset cap, and unverified non-equi joins excluded from replayable closed-op gate.",
        "",
        "| Config | Slots (ok/inv) | Parse V/R/U | Fld Ren/Ref/Unk | Grain V/R/U | Join V/FanR/OthR/CmpU/M2M | NT-Join | Met V/R/U | CondM | WHERE-DS | Units w/ >=1 NT-Op |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for cfg in sorted(by_cfg):
        rs = by_cfg[cfg]
        n_ok = sum(1 for r in rs if r["t1_status"] == "ok")
        n_inv = sum(1 for r in rs if r["t1_status"] == "invalid")
        pv = sum(r["parse_verified"] for r in rs)
        pr = sum(r["parse_refuted"] for r in rs)
        pu = sum(r["parse_unknown"] for r in rs)
        fren = sum(r["fields_renamed"] for r in rs)
        fref = sum(r["fields_refuted"] for r in rs)
        funk = sum(r["fields_unknown"] for r in rs)
        gv = sum(r["grains_verified"] for r in rs)
        gr = sum(r["grains_refuted"] for r in rs)
        gu = sum(r["grains_unknown"] for r in rs)
        jv = sum(r["joins_verified"] for r in rs)
        jf = sum(r["joins_refuted_fanout"] for r in rs)
        jo = sum(r["joins_refuted_other"] for r in rs)
        jc = sum(r["joins_unknown_competing"] for r in rs)
        jm = sum(r["joins_valid_m2m"] for r in rs)
        jnt = sum(r["joins_nontrivial_verified"] for r in rs)
        mv = sum(r["metrics_dep_verified"] for r in rs)
        mr = sum(r["metrics_dep_refuted"] for r in rs)
        mu = sum(r["metrics_dep_unknown"] for r in rs)
        cm = sum(r["cond_mappings"] for r in rs)
        wh = sum(r["hardcoded_where_ds"] for r in rs)
        u_nt = sum(1 for r in rs if len(r["nontrivial_ops"]) > 0)
        lines.append(
            f"| {cfg} | {len(rs)} ({n_ok}/{n_inv}) | {pv}/{pr}/{pu} | {fren}/{fref}/{funk} | {gv}/{gr}/{gu} | {jv}/{jf}/{jo}/{jc}/{jm} | {jnt} | {mv}/{mr}/{mu} | {cm} | {wh} | **{u_nt}/{len(rs)}** |"
        )

    lines.append("\n## Astra Gate Check (Units with >=1 Non-Trivial Replayable Closed Op, by Dataset)\n")
    for cfg in ("codex-gpt", "claude-claude", "codex-deepseek", "ogda-deepseek"):
        if cfg not in by_cfg:
            continue
        by_ds = defaultdict(list)
        for r in by_cfg[cfg]:
            by_ds[r["dataset"]].append(r)
        parts = []
        tot_nt = 0
        for ds in sorted(by_ds):
            sub = by_ds[ds]
            k = sum(1 for r in sub if r["nontrivial_ops"])
            tot_nt += k
            cats = Counter(op.split(":")[0] for r in sub for op in r["nontrivial_ops"])
            parts.append(f"{ds}: {k}/{len(sub)} {dict(cats)}")
        lines.append(f"- **`{cfg}`** ({tot_nt}/{len(by_cfg[cfg])} units): " + " | ".join(parts))

    lines.append("\n## Sample Live DuckDB Counterexamples (`codex-gpt`)\n")
    shown = 0
    for r in by_cfg.get("codex-gpt", []):
        for ex in r["refuted_examples"]:
            if "fanout" in ex or "not_unique" in ex or "zero_match" in ex or "low_overlap" in ex:
                lines.append(f"- `{r['dataset']}/{r['unit']}`: `{ex}`")
                shown += 1
                if shown >= 15:
                    break
        if shown >= 15:
            break

    report = "\n".join(lines) + "\n"
    (out_dir / "audit_report.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
