"""Reproducible paired comparative analysis across C 原版, C 格式修正, C 工程增强, WG v1.1 Auto/L0, E, O.

Reads exclusively from frozen archived CSV/JSONL files under:
- d:/semantic_layer/reports/coding_agent_repair_eval_20261217/
- d:/semantic_layer/reports/witnessgraph_v1_1_review_20261217/
- d:/semantic_layer/reports/witnessgraph_v1_1_eval_20261217/v1_1_eval/
- d:/semantic_layer/reports/witnessgraph_baselines_20261214/error_attribution/
"""
from __future__ import annotations

import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(r"d:\semantic_layer\reports")
OUT = ROOT / "coding_agent_repair_eval_20261217"
REV = ROOT / "witnessgraph_v1_1_review_20261217"
WG = ROOT / "witnessgraph_v1_1_eval_20261217" / "v1_1_eval"
ERR = ROOT / "witnessgraph_baselines_20261214" / "error_attribution"


def fval(x: Any) -> float | None:
    if x is None:
        return None
    s = str(x).strip()
    if not s or s.lower() in {"nan", "none", ""}:
        return None
    v = float(s)
    return None if math.isnan(v) else v


def mean(vals: list[float]) -> float:
    return sum(vals) / len(vals) if vals else 0.0


def ob_weighted_score(rows: list[dict[str, Any]], col: str) -> float:
    by_ds: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        by_ds[r["dataset"]].append(float(r[col]))
    suites = ["bi-bench", "fdabench", "kramabench"]
    return mean([mean(by_ds[s]) for s in suites if by_ds[s]])


def main() -> None:
    # =========================================================================
    # 1. OB-99 PAIRED ANALYSIS
    # =========================================================================
    ob_lakes = {}
    with (REV / "ob_lakes.csv").open(encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            key = (r["dataset"], r["unit"])
            ob_lakes[key] = {
                "dataset": r["dataset"],
                "unit": r["unit"],
                "C_orig": float(r["C"]),
                "O": float(r["O"]),
                "E": float(r["E"]),
                "WG_L0": float(r["wg_l0_full"]),
                "WG_Auto": float(r["wg_27b_auto"]),
                "C_orig_status": r["C_status"],
                "O_status": r["O_status"],
                "E_status": r["E_status"],
            }

    # Load c_repaired_27b OB records & concurrency segments
    ob_rep_recs = {}
    ob_rep_order = []
    for idx, ln in enumerate((OUT / "ob_c_repaired_27b" / "records.jsonl").read_text(encoding="utf-8").splitlines()):
        if not ln.strip():
            continue
        r = json.loads(ln)
        key = (r["dataset"], r["unit"])
        ob_rep_recs[key] = r
        ob_rep_order.append((idx, key))

    seg_by_key = {}
    for idx, key in ob_rep_order:
        if idx < 28:
            seg_by_key[key] = "seg1_w4"
        elif idx < 54:
            seg_by_key[key] = "seg2_w8"
        else:
            seg_by_key[key] = "seg3_w4"

    # Load c_repaired_27b exact OB scores from runs.jsonl (full precision) and verify against scores_11metrics.csv
    ob_rep_scores = {}
    for ln in (OUT / "ob_c_repaired_27b" / "scores-11metrics" / "runs.jsonl").read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        r = json.loads(ln)
        key = (r["dataset"], r["unit"])
        # Official score: objective if status == 'ok' else 0.0
        st = r.get("status")
        obj_raw = r.get("objective")
        # Compute from S/M/O if nested
        if obj_raw is None and isinstance(r.get("scores"), dict):
            obj_raw = r["scores"].get("objective")
        ob_rep_scores[key] = {"run_rec": r, "status": st}

    ob_rep_csv = {}
    with (OUT / "ob_c_repaired_27b" / "scores-11metrics" / "scores_11metrics.csv").open(encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            key = (r["dataset"], r["unit"])
            st = r["status"]
            obj = fval(r.get("objective"))
            ob_rep_csv[key] = {
                "status": st,
                "score": (obj if (st == "ok" and obj is not None) else 0.0),
                "raw_obj": obj,
                "S": fval(r.get("S")),
                "M": fval(r.get("M")),
                "O": fval(r.get("O")),
                "row": r,
            }

    # Combine into unified OB-99 table
    ob_rows = []
    for key in sorted(ob_lakes.keys()):
        base = ob_lakes[key]
        rep_r = ob_rep_recs[key]
        rep_s = ob_rep_csv[key]
        row = {
            **base,
            "C_fmt": base["C_orig"],  # 0 losslessly repairable OB format_error lakes (plan.md Section 5)
            "C_rep": rep_s["score"],
            "C_rep_status": rep_r["status"],
            "C_rep_audit_clean": rep_r.get("audit_clean"),
            "C_rep_fmt_valid": rep_r.get("format_valid"),
            "C_rep_ovf": rep_r.get("context_limit_exceeded"),
            "C_rep_sec": rep_r.get("seconds"),
            "C_rep_1st_valid": rep_r.get("first_valid_sec"),
            "C_rep_seg": seg_by_key[key],
            "delta_Crep_minus_Corig": round(rep_s["score"] - base["C_orig"], 6),
            "delta_WGAuto_minus_Crep": round(base["WG_Auto"] - rep_s["score"], 6),
        }
        ob_rows.append(row)

    # Write ob_99_paired.csv
    with (OUT / "ob_99_paired.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(ob_rows[0].keys()))
        w.writeheader()
        w.writerows(ob_rows)

    arms_ob = ["C_orig", "C_fmt", "C_rep", "E", "O", "WG_L0", "WG_Auto"]
    ob_summary: dict[str, Any] = {
        "n": len(ob_rows),
        "weighted_official": {a: round(ob_weighted_score(ob_rows, a), 4) for a in arms_ob},
        "unweighted_mean": {a: round(mean([r[a] for r in ob_rows]), 4) for a in arms_ob},
        "by_suite": {},
        "valid_counts": {
            "C_orig": sum(1 for r in ob_rows if r["C_orig_status"] == "ok"),
            "C_rep": sum(1 for r in ob_rows if r["C_rep_status"] == "ok"),
            "E": sum(1 for r in ob_rows if r["E_status"] == "ok"),
            "O": sum(1 for r in ob_rows if r["O_status"] == "ok"),
            "WG_L0": 99,
            "WG_Auto": 99,
        },
        "c_rep_statuses": dict(Counter(r["C_rep_status"] for r in ob_rows)),
        "c_orig_statuses": dict(Counter(r["C_orig_status"] for r in ob_rows)),
    }
    for ds in ("bi-bench", "fdabench", "kramabench"):
        sub = [r for r in ob_rows if r["dataset"] == ds]
        ob_summary["by_suite"][ds] = {
            "n": len(sub),
            "scores": {a: round(mean([r[a] for r in sub]), 4) for a in arms_ob},
            "valid": {
                "C_orig": sum(1 for r in sub if r["C_orig_status"] == "ok"),
                "C_rep": sum(1 for r in sub if r["C_rep_status"] == "ok"),
                "E": sum(1 for r in sub if r["E_status"] == "ok"),
                "O": sum(1 for r in sub if r["O_status"] == "ok"),
                "WG": len(sub),
            },
        }

    # OB Paired intersections & transitions
    both_c = [r for r in ob_rows if r["C_orig_status"] == "ok" and r["C_rep_status"] == "ok"]
    all_valid = [
        r for r in ob_rows
        if r["C_orig_status"] == "ok" and r["C_rep_status"] == "ok" and r["E_status"] == "ok" and r["O_status"] == "ok"
    ]
    newly_solved = [r for r in ob_rows if r["C_orig_status"] != "ok" and r["C_rep_status"] == "ok"]
    regressed_to_fail = [r for r in ob_rows if r["C_orig_status"] == "ok" and r["C_rep_status"] != "ok"]
    both_fail = [r for r in ob_rows if r["C_orig_status"] != "ok" and r["C_rep_status"] != "ok"]

    ob_summary["intersections"] = {
        "C_orig_and_C_rep_ok": {
            "n": len(both_c),
            "by_suite_n": dict(Counter(r["dataset"] for r in both_c)),
            "unweighted": {a: round(mean([r[a] for r in both_c]), 4) for a in arms_ob},
            "weighted": {a: round(ob_weighted_score(both_c, a), 4) for a in arms_ob},
        },
        "all_methods_common_valid": {
            "n": len(all_valid),
            "by_suite_n": dict(Counter(r["dataset"] for r in all_valid)),
            "unweighted": {a: round(mean([r[a] for r in all_valid]), 4) for a in arms_ob},
            "weighted": {a: round(ob_weighted_score(all_valid, a), 4) for a in arms_ob},
        },
        "C_rep_ok_only": {
            "n": sum(1 for r in ob_rows if r["C_rep_status"] == "ok"),
            "unweighted": {a: round(mean([r[a] for r in ob_rows if r["C_rep_status"] == "ok"]), 4) for a in arms_ob},
            "weighted": {a: round(ob_weighted_score([r for r in ob_rows if r["C_rep_status"] == "ok"], a), 4) for a in arms_ob},
        },
        "newly_solved": {
            "n": len(newly_solved),
            "by_suite": dict(Counter(r["dataset"] for r in newly_solved)),
            "orig_statuses": dict(Counter(r["C_orig_status"] for r in newly_solved)),
            "C_rep_mean": round(mean([r["C_rep"] for r in newly_solved]), 4),
            "WG_Auto_mean": round(mean([r["WG_Auto"] for r in newly_solved]), 4),
            "top_gains": [
                {"unit": f"{r['dataset']}/{r['unit']}", "orig_status": r["C_orig_status"], "C_rep": round(r["C_rep"], 4), "WG_Auto": round(r["WG_Auto"], 4)}
                for r in sorted(newly_solved, key=lambda x: -x["C_rep"])[:12]
            ],
        },
        "regressed_ok_to_fail": {
            "n": len(regressed_to_fail),
            "by_suite": dict(Counter(r["dataset"] for r in regressed_to_fail)),
            "new_statuses": dict(Counter(r["C_rep_status"] for r in regressed_to_fail)),
            "by_segment": dict(Counter(r["C_rep_seg"] for r in regressed_to_fail)),
            "C_orig_mean": round(mean([r["C_orig"] for r in regressed_to_fail]), 4),
            "items": [
                {"unit": f"{r['dataset']}/{r['unit']}", "C_orig": round(r["C_orig"], 4), "new_status": r["C_rep_status"], "seg": r["C_rep_seg"], "sec": r["C_rep_sec"]}
                for r in sorted(regressed_to_fail, key=lambda x: -x["C_orig"])
            ],
        },
        "both_fail": {
            "n": len(both_fail),
            "by_suite": dict(Counter(r["dataset"] for r in both_fail)),
            "pairs": dict(Counter(f"{r['C_orig_status']}->{r['C_rep_status']}" for r in both_fail)),
        },
    }

    # Concurrency segment breakdown (transparent reporting!)
    ob_summary["concurrency_segments"] = {}
    for seg in ("seg1_w4", "seg2_w8", "seg3_w4"):
        sub = [r for r in ob_rows if r["C_rep_seg"] == seg]
        ob_summary["concurrency_segments"][seg] = {
            "n": len(sub),
            "suites": dict(Counter(r["dataset"] for r in sub)),
            "statuses": dict(Counter(r["C_rep_status"] for r in sub)),
            "ok_rate": round(sum(1 for r in sub if r["C_rep_status"] == "ok") / len(sub), 4),
            "timeout_rate": round(sum(1 for r in sub if r["C_rep_status"] == "timeout") / len(sub), 4),
            "C_orig_ok": sum(1 for r in sub if r["C_orig_status"] == "ok"),
            "C_rep_mean": round(mean([r["C_rep"] for r in sub]), 4),
            "C_orig_mean": round(mean([r["C_orig"] for r in sub]), 4),
            "WG_Auto_mean": round(mean([r["WG_Auto"] for r in sub]), 4),
        }

    # Load 11-metric by_config rows for WG_Auto, WG_L0, C_rep, and historical C_orig / E / O
    def read_by_config(path: Path) -> dict[str, dict[str, str]]:
        out = {}
        if path.is_file():
            with path.open(encoding="utf-8-sig") as fh:
                for r in csv.DictReader(fh):
                    out[r["config"]] = r
        return out

    ob_summary["by_config_11metrics"] = {
        "C_rep": read_by_config(OUT / "ob_c_repaired_27b" / "scores-11metrics" / "by_config_11metrics.csv"),
        "WG_Auto": read_by_config(WG / "ob_full99_auto" / "wg_27b_auto" / "scores-11metrics" / "by_config_11metrics.csv"),
        "WG_L0": read_by_config(WG / "ob_full99_l0" / "wg_l0_full" / "scores-11metrics" / "by_config_11metrics.csv"),
    }

    # =========================================================================
    # 2. BURR-58 PAIRED ANALYSIS
    # =========================================================================
    burr_base = {}
    with (REV / "burr_scenarios.csv").open(encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            burr_base[r["scenario_id"]] = {
                "scenario_id": r["scenario_id"],
                "split": r["split"],
                "category": r["category"],
                "C_orig": float(r["C"]),
                "C_fmt": float(r["Cfmt"]),
                "O": float(r["O"]),
                "E": float(r["E"]),
                "WG_L0": float(r["wg_l0_full"]),
                "WG_Auto": float(r["wg_27b_auto"]),
                "C_orig_name": float(r["C_name_macro_f1"]),
                "O_name": float(r["O_name_macro_f1"]),
                "E_name": float(r["E_name_macro_f1"]),
                "WG_L0_name": float(r["wg_l0_full_name_macro_f1"]),
                "WG_Auto_name": float(r["wg_27b_auto_name_macro_f1"]),
            }

    # Load Burr statuses for C_orig, O, E from burr_174.csv
    burr_statuses: dict[str, dict[str, str]] = defaultdict(dict)
    with (ERR / "burr_174.csv").open(encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            sid = r.get("scenario_id")
            arm = r.get("baseline") or r.get("arm") or r.get("method")
            st = r.get("status")
            if sid and arm:
                burr_statuses[sid][arm] = st

    # Load c_format_fixed & c_repaired_27b Burr records
    burr_fmt_recs = {
        json.loads(l)["scenario_id"]: json.loads(l)
        for l in (OUT / "burr_c_format_fixed" / "records.jsonl").read_text(encoding="utf-8").splitlines()
        if l.strip()
    }
    burr_rep_recs = {
        json.loads(l)["scenario_id"]: json.loads(l)
        for l in (OUT / "burr_c_repaired_27b" / "records.jsonl").read_text(encoding="utf-8").splitlines()
        if l.strip()
    }

    burr_rows = []
    for sid in sorted(burr_base.keys()):
        b = burr_base[sid]
        rf = burr_fmt_recs[sid]
        rr = burr_rep_recs[sid]
        gt_rel = int(((rr.get("score") or {}).get("gt_counts") or {}).get("relations") or 0)
        mb_rep = rr["score"]["mapping_based"]
        nb_rep = rr["score"]["name_based"]
        mb_fmt = rf["score"]["mapping_based"]
        nb_fmt = rf["score"]["name_based"]
        st_map = burr_statuses.get(sid, {})
        c_orig_ok = (b["C_orig"] > 0) or (st_map.get("coding_agent_27b") == "ok") or (st_map.get("C") == "ok")
        # More exact: use burr_58.csv for C_orig status
        burr_rows.append({
            **b,
            "C_fmt_live": float(mb_fmt["macro_f1"]),
            "C_fmt_name": float(nb_fmt["macro_f1"]),
            "C_fmt_valid": bool(rf["score"]["valid"]),
            "C_rep": float(mb_rep["macro_f1"]),
            "C_rep_cls_f1": float(mb_rep["cls_f1"]),
            "C_rep_rel_f1": float(mb_rep["rel_f1"]),
            "C_rep_attr_f1": float(mb_rep["attr_f1"]),
            "C_rep_name": float(nb_rep["macro_f1"]),
            "C_rep_valid": bool(rr["score"]["valid"]),
            "C_rep_status": rr["run"]["status"],
            "C_rep_sec": rr["run"]["seconds"],
            "C_rep_receipt": rr["run"].get("receipt_hash_match"),
            "gt_relations": gt_rel,
            "rel_positive": gt_rel > 0,
            "O_valid": b["O"] > 0 or st_map.get("ogda_27b") == "ok" or st_map.get("O") == "ok",
            "E_valid": b["E"] > 0 or st_map.get("evo_coldstart_27b") == "ok" or st_map.get("E") == "ok",
        })

    # Attach exact C_orig status from plan/burr_58.csv
    c_orig_burr_st = {}
    with (ROOT / "coding_agent_repair_plan_20261217" / "burr_58.csv").open(encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            c_orig_burr_st[r["scenario_id"]] = (r["status"], r["cause"])
    for row in burr_rows:
        st, cause = c_orig_burr_st[row["scenario_id"]]
        row["C_orig_status"] = st
        row["C_orig_cause"] = cause
        row["C_orig_valid"] = (st == "ok")
        row["delta_Crep_minus_Corig"] = round(row["C_rep"] - row["C_orig"], 4)
        row["delta_Crep_minus_Cfmt"] = round(row["C_rep"] - row["C_fmt_live"], 4)
        row["delta_WGAuto_minus_Crep"] = round(row["WG_Auto"] - row["C_rep"], 4)

    with (OUT / "burr_58_paired.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(burr_rows[0].keys()))
        w.writeheader()
        w.writerows(burr_rows)

    arms_burr = ["C_orig", "C_fmt_live", "C_rep", "E", "O", "WG_L0", "WG_Auto"]

    def burr_slice_stats(sub: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "n": len(sub),
            "scores": {a: round(mean([r[a] for r in sub]), 4) for a in arms_burr},
        }

    burr_summary: dict[str, Any] = {
        "overall_58": burr_slice_stats(burr_rows),
        "micro_54": burr_slice_stats([r for r in burr_rows if r["split"] == "micro"]),
        "real_4": burr_slice_stats([r for r in burr_rows if r["split"] == "real_world"]),
        "rel_positive_all": burr_slice_stats([r for r in burr_rows if r["rel_positive"]]),
        "rel_positive_micro": burr_slice_stats([r for r in burr_rows if r["rel_positive"] and r["split"] == "micro"]),
        "rel_zero_micro": burr_slice_stats([r for r in burr_rows if not r["rel_positive"]]),
        "real_per_db": {
            r["scenario_id"]: {a: round(r[a], 4) for a in arms_burr}
            for r in burr_rows if r["split"] == "real_world"
        },
        "micro_by_category": {
            cat: burr_slice_stats([r for r in burr_rows if r["split"] == "micro" and r["category"] == cat])
            for cat in sorted({r["category"] for r in burr_rows if r["split"] == "micro"})
        },
        "valid_counts": {
            "C_orig": sum(1 for r in burr_rows if r["C_orig_valid"]),
            "C_fmt": sum(1 for r in burr_rows if r["C_fmt_valid"]),
            "C_rep": sum(1 for r in burr_rows if r["C_rep_valid"]),
            "O": sum(1 for r in burr_rows if r["O_valid"]),
            "E": sum(1 for r in burr_rows if r["E_valid"]),
            "WG_L0": 58,
            "WG_Auto": 58,
        },
        "intersections": {
            "C_orig_and_C_rep_valid": burr_slice_stats([r for r in burr_rows if r["C_orig_valid"] and r["C_rep_valid"]]),
            "C_fmt_and_C_rep_valid": burr_slice_stats([r for r in burr_rows if r["C_fmt_valid"] and r["C_rep_valid"]]),
            "all_methods_common_valid": burr_slice_stats([
                r for r in burr_rows if r["C_orig_valid"] and r["C_rep_valid"] and r["O_valid"] and r["E_valid"]
            ]),
            "newly_solved_vs_Corig": {
                "n": sum(1 for r in burr_rows if not r["C_orig_valid"] and r["C_rep_valid"]),
                "items": [
                    {"sid": r["scenario_id"], "cause": r["C_orig_cause"], "C_fmt": round(r["C_fmt_live"], 4), "C_rep": round(r["C_rep"], 4), "WG_Auto": round(r["WG_Auto"], 4)}
                    for r in burr_rows if not r["C_orig_valid"] and r["C_rep_valid"]
                ],
            },
            "improved_gt_0.05_on_Corig_valid": [
                {"sid": r["scenario_id"], "C_orig": round(r["C_orig"], 4), "C_rep": round(r["C_rep"], 4), "delta": r["delta_Crep_minus_Corig"]}
                for r in sorted(burr_rows, key=lambda x: -x["delta_Crep_minus_Corig"])
                if r["C_orig_valid"] and r["delta_Crep_minus_Corig"] > 0.05
            ],
            "regressed_gt_0.05_on_Corig_valid": [
                {"sid": r["scenario_id"], "C_orig": round(r["C_orig"], 4), "C_rep": round(r["C_rep"], 4), "delta": r["delta_Crep_minus_Corig"]}
                for r in sorted(burr_rows, key=lambda x: x["delta_Crep_minus_Corig"])
                if r["C_orig_valid"] and r["delta_Crep_minus_Corig"] < -0.05
            ],
        },
        "name_macro_f1_overall_58": {
            "C_orig": round(mean([r["C_orig_name"] for r in burr_rows]), 4),
            "C_fmt": round(mean([r["C_fmt_name"] for r in burr_rows]), 4),
            "C_rep": round(mean([r["C_rep_name"] for r in burr_rows]), 4),
            "E": round(mean([r["E_name"] for r in burr_rows]), 4),
            "O": round(mean([r["O_name"] for r in burr_rows]), 4),
            "WG_L0": round(mean([r["WG_L0_name"] for r in burr_rows]), 4),
            "WG_Auto": round(mean([r["WG_Auto_name"] for r in burr_rows]), 4),
        },
    }

    # =========================================================================
    # 3. RESOURCE / COST / LATENCY TELEMETRY (plan.md Section 5)
    # =========================================================================
    def sum_rep_ob() -> dict[str, Any]:
        recs = list(ob_rep_recs.values())
        wc = json.loads((OUT / "ob_c_repaired_27b" / "wall_clock.json").read_text(encoding="utf-8"))
        has_u = sum(1 for r in recs if (r.get("usage") or {}).get("input_tokens") is not None)
        return {
            "n": len(recs),
            "ok": sum(1 for r in recs if r["status"] == "ok"),
            "audit_failed": sum(1 for r in recs if r.get("audit_clean") is False),
            "timeouts_final": sum(1 for r in recs if r["status"] == "timeout"),
            "timeouts_any": sum(1 for r in recs if r.get("timed_out")),
            "overflows": sum(1 for r in recs if r.get("context_limit_exceeded")),
            "cum_sec": round(sum(float(r.get("seconds") or 0) for r in recs), 1),
            "mean_sec": round(mean([float(r.get("seconds") or 0) for r in recs]), 1),
            "wall_sec": wc.get("total_wall_sec"),
            "segments": wc.get("segments"),
            "usage_units": has_u,
            "input_tokens": sum(int((r.get("usage") or {}).get("input_tokens") or 0) for r in recs),
            "output_tokens": sum(int((r.get("usage") or {}).get("output_tokens") or 0) for r in recs),
            "turns": sum(int(r.get("num_turns") or 0) for r in recs),
            "tool_calls": sum(int(r.get("tool_calls") or 0) for r in recs),
            "tool_errors": sum(int(r.get("tool_errors") or 0) for r in recs),
            "transcript_tokens_est": sum(int(r.get("transcript_tokens_est") or 0) for r in recs),
            "first_valid_median_sec": round(
                sorted(float(r["first_valid_sec"]) for r in recs if r.get("first_valid_sec") is not None)[
                    len([r for r in recs if r.get("first_valid_sec") is not None]) // 2
                ],
                1,
            ),
        }

    def sum_rep_burr() -> dict[str, Any]:
        recs = list(burr_rep_recs.values())
        wc = json.loads((OUT / "burr_c_repaired_27b" / "wall_clock.json").read_text(encoding="utf-8"))
        runs = [r["run"] for r in recs]
        has_u = sum(1 for x in runs if (x.get("usage") or {}).get("input_tokens") is not None)
        return {
            "n": len(recs),
            "ok": sum(1 for x in runs if x["status"] == "ok"),
            "receipt_matches": sum(1 for x in runs if x.get("receipt_hash_match")),
            "overflows": sum(1 for x in runs if x.get("context_limit_exceeded")),
            "cum_sec": round(sum(float(x.get("seconds") or 0) for x in runs), 1),
            "mean_sec": round(mean([float(x.get("seconds") or 0) for x in runs]), 1),
            "wall_sec": wc.get("wall_sec"),
            "workers": wc.get("workers"),
            "usage_units": has_u,
            "input_tokens": sum(int((x.get("usage") or {}).get("input_tokens") or 0) for x in runs),
            "output_tokens": sum(int((x.get("usage") or {}).get("output_tokens") or 0) for x in runs),
            "turns": sum(int(x.get("num_turns") or 0) for x in runs),
            "tool_calls": sum(int(x.get("tool_calls") or 0) for x in runs),
            "tool_errors": sum(int(x.get("tool_errors") or 0) for x in runs),
            "transcript_tokens_est": sum(int(x.get("transcript_tokens_est") or 0) for x in runs),
        }

    def sum_wg_jsonl(path: Path, arm_filter: str | None = None) -> dict[str, Any]:
        rows = []
        for ln in path.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            r = json.loads(ln)
            if arm_filter and r.get("arm") != arm_filter:
                continue
            rows.append(r)
        secs = []
        calls = 0
        in_tok = 0
        out_tok = 0
        for r in rows:
            secs.append(float(r.get("seconds") or r.get("build_seconds") or r.get("elapsed_sec") or 0))
            llm = r.get("llm_usage") or r.get("llm") or r.get("llm_stats") or r.get("usage") or {}
            if isinstance(llm, dict):
                calls += int(llm.get("calls") or llm.get("total_calls") or llm.get("llm_calls") or llm.get("requests") or 0)
                in_tok += int(llm.get("prompt_tokens") or llm.get("input_tokens") or 0)
                out_tok += int(llm.get("completion_tokens") or llm.get("output_tokens") or 0)
        return {
            "n": len(rows),
            "cum_sec": round(sum(secs), 1),
            "calls": calls,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "sample_keys": sorted(rows[0].keys()) if rows else [],
        }

    resources = {
        "ob_c_repaired_27b": sum_rep_ob(),
        "burr_c_repaired_27b": sum_rep_burr(),
        "wg_ob_auto": sum_wg_jsonl(WG / "ob_full99_auto" / "records.jsonl"),
        "wg_ob_l0": sum_wg_jsonl(WG / "ob_full99_l0" / "records.jsonl"),
        "wg_burr_auto": sum_wg_jsonl(WG / "burr_full58_v1_1" / "records.jsonl", arm_filter="wg_27b_auto"),
        "wg_burr_l0": sum_wg_jsonl(WG / "burr_full58_v1_1" / "records.jsonl", arm_filter="wg_l0_full"),
    }

    payload = {"ob_99": ob_summary, "burr_58": burr_summary, "resources": resources}
    (OUT / "paired_comparison_summary.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
