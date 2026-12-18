"""Offline 600-run regrade & statistical audit across all 6 local DABstep arms.

Reads existing `runs/dabstep_*_stratified_100.jsonl` files strictly read-only
(checking for duplicate `task_id` rows) and outputs:
- 3-tier typed Decimal audit (`official_correct`, `extracted_vendored_correct`,
  `audited_raw_correct`, `audited_extracted_correct`, `legacy_union_v1_correct`)
- 2x2 crosstabs and single-factor counterfactual `audit_flags`
- Exact two-sided McNemar p-values + Holm-Bonferroni adjusted p-values across
  the 7 exploratory comparisons + exact Bonett & Price (2012) Eq. 2 paired
  proportion-difference 95% CIs
- Dev-vs-test overlap check (`dev_noans.jsonl` vs `stratified_100.jsonl`)
- Complete universal-failure breakdown across all 9 strata
"""

from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from scipy.stats import binomtest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dabstep_eval.scorer import SCORER_VERSION, grade_prediction

LOCAL_ARMS = ["direct_py", "ds_star", "rigor_py", "autoschemakg_py", "evo_sql", "evo_py"]


def load_unique_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    """Load JSONL keyed by `task_id`, raising ValueError on duplicate IDs."""
    out: dict[str, dict[str, Any]] = {}
    with open(path, encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            if not line.strip():
                continue
            rec = json.loads(line)
            tid = str(rec["task_id"])
            if tid in out:
                raise ValueError(f"Duplicate task_id={tid} in {path} at line {lineno}")
            out[tid] = rec
    return out


def bonett_price_paired_ci(a_only: int, b_only: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """Exact Bonett & Price (2012, J. Biopharm. Stat. 22:115-121, Eq. 2) add-1 paired proportion difference 95% CI."""
    if n <= 0:
        return (0.0, 0.0)
    n_adj = n + 2.0
    p10 = (a_only + 1.0) / n_adj
    p01 = (b_only + 1.0) / n_adj
    diff_adj = p10 - p01
    se = math.sqrt(max(0.0, (p10 + p01 - diff_adj ** 2) / n_adj))
    lo = max(-1.0, diff_adj - z * se)
    hi = min(1.0, diff_adj + z * se)
    return (round(lo, 4), round(hi, 4))


def holm_bonferroni(pvals: list[float]) -> list[float]:
    """Return step-down Holm-Bonferroni adjusted p-values preserving input order."""
    m = len(pvals)
    indexed = sorted(enumerate(pvals), key=lambda x: x[1])
    adjusted = [0.0] * m
    running_max = 0.0
    for rank, (orig_idx, p) in enumerate(indexed):
        adj = min(1.0, p * (m - rank))
        running_max = max(running_max, adj)
        adjusted[orig_idx] = round(running_max, 6)
    return adjusted


def _check_dev_test_overlap(tasks: dict[str, dict[str, Any]]) -> dict[str, Any]:
    dev_path = ROOT / "data" / "dabstep" / "tasks" / "dev_noans.jsonl"
    if not dev_path.is_file():
        return {"checked": False, "reason": f"Missing {dev_path}"}
    dev = load_unique_jsonl(dev_path)
    norm = lambda s: re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", (s or "").lower())).strip()
    dev_ids = set(dev.keys())
    test_ids = set(tasks.keys())
    dev_q_exact = {v.get("question", "").strip().lower() for v in dev.values()}
    test_q_exact = {v.get("question", "").strip().lower() for v in tasks.values()}
    dev_q_norm = {norm(v.get("question", "")) for v in dev.values()}
    test_q_norm = {norm(v.get("question", "")) for v in tasks.values()}
    return {
        "checked": True,
        "dev_file": str(dev_path),
        "dev_count": len(dev),
        "test_count": len(tasks),
        "id_overlap": sorted(dev_ids & test_ids),
        "exact_question_overlap": len(dev_q_exact & test_q_exact),
        "normalized_question_overlap": len(dev_q_norm & test_q_norm),
    }


def main() -> int:
    tasks_path = ROOT / "data" / "dabstep" / "tasks" / "stratified_100.jsonl"
    tasks = load_unique_jsonl(tasks_path)
    tids_sorted = list(tasks.keys())

    regraded: dict[str, dict[str, dict[str, Any]]] = {}
    arm_summaries: dict[str, Any] = {}
    all_discrepancies: dict[str, list[dict[str, Any]]] = {}
    case_evidence: dict[str, dict[str, Any]] = {"1485": {}, "68": {}}

    for arm in LOCAL_ARMS:
        fp = ROOT / "runs" / f"dabstep_{arm}_stratified_100.jsonl"
        rows = load_unique_jsonl(fp)
        assert set(rows.keys()) == set(tasks.keys()), f"{arm} task_id set mismatch!"

        regraded[arm] = {}
        by_level: dict[str, Counter] = defaultdict(Counter)
        by_family: dict[str, Counter] = defaultdict(Counter)
        crosstabs = {
            "official_x_audited_ext_x_status": Counter(),
            "official_x_extracted_vendored": Counter(),
        }
        flag_counts = Counter()
        discrepancies: list[dict[str, Any]] = []

        for tid in tids_sorted:
            t = tasks[tid]
            r = rows[tid]
            g = grade_prediction(r.get("raw_answer", ""), str(t["gold"]), guidelines=str(t.get("guidelines", "")))
            g["status"] = r.get("status", "unknown")
            g["turns"] = r.get("turns", 0)
            g["v1_official_correct"] = bool(r.get("official_correct"))
            g["v1_extracted_correct"] = bool(r.get("extracted_correct"))
            regraded[arm][tid] = g

            if tid == "1485":
                items = [x.strip() for x in g["extracted_answer"].split(",") if x.strip()]
                case_evidence["1485"][arm] = {
                    "status": g["status"],
                    "item_count": len(items),
                    "gold_count": len([x for x in str(t["gold"]).split(",") if x.strip()]),
                    "audited_ext": g["audited_extracted_correct"],
                    "first_10": items[:10],
                }
            elif tid == "68":
                read_manual = any(
                    tl.get("tool") == "read_file" and "manual" in str(tl.get("args", {}))
                    for tr in (r.get("trace") or [])
                    for tl in (tr.get("tools") or [])
                )
                case_evidence["68"][arm] = {
                    "status": g["status"],
                    "turns": g["turns"],
                    "read_manual": read_manual,
                    "raw_answer_preview": g["raw_answer"][:120],
                    "extracted_answer": g["extracted_answer"],
                    "audited_ext": g["audited_extracted_correct"],
                }

            lvl = str(t["level"])
            fam = str(t["family"])
            for bucket in (by_level["all"], by_level[lvl], by_family[fam]):
                bucket["n"] += 1
                bucket["official"] += int(g["official_correct"])
                bucket["extracted_vendored"] += int(g["extracted_vendored_correct"])
                bucket["legacy_union_v1"] += int(g["v1_extracted_correct"])
                bucket["audited_raw"] += int(g["audited_raw_correct"])
                bucket["audited_ext"] += int(g["audited_extracted_correct"])

            crosstabs["official_x_audited_ext_x_status"][
                f"off={g['official_correct']}|aud_ext={g['audited_extracted_correct']}|st={g['status']}"
            ] += 1
            crosstabs["official_x_extracted_vendored"][
                f"off={g['official_correct']}|ext_v={g['extracted_vendored_correct']}"
            ] += 1
            for fl in g["audit_flags"]:
                flag_counts[fl] += 1

            if (
                g["official_correct"] != g["audited_raw_correct"]
                or g["extracted_vendored_correct"] != g["audited_extracted_correct"]
                or g["v1_extracted_correct"] != g["audited_extracted_correct"]
                or g["audit_flags"]
            ):
                discrepancies.append(
                    {
                        "task_id": tid,
                        "family": fam,
                        "answer_type": g["answer_type"],
                        "status": g["status"],
                        "gold": str(t["gold"])[:60],
                        "raw": g["raw_answer"][:120],
                        "ext": g["extracted_answer"][:80],
                        "v1_ext": g["v1_extracted_correct"],
                        "off": g["official_correct"],
                        "ext_vend": g["extracted_vendored_correct"],
                        "aud_raw": g["audited_raw_correct"],
                        "aud_ext": g["audited_extracted_correct"],
                        "flags": g["audit_flags"],
                    }
                )

        arm_summaries[arm] = {
            "by_level": {k: dict(v) for k, v in sorted(by_level.items())},
            "by_family": {k: dict(v) for k, v in sorted(by_family.items())},
            "flag_counts": dict(flag_counts),
            "crosstabs": {k: dict(v) for k, v in crosstabs.items()},
        }
        all_discrepancies[arm] = discrepancies

    pairs = [
        ("rigor_py", "direct_py"),
        ("autoschemakg_py", "direct_py"),
        ("rigor_py", "autoschemakg_py"),
        ("evo_py", "direct_py"),
        ("evo_py", "rigor_py"),
        ("evo_py", "autoschemakg_py"),
        ("evo_py", "evo_sql"),
    ]
    paired_stats: dict[str, list[dict[str, Any]]] = {"official_correct": [], "audited_extracted_correct": []}
    for metric in ("official_correct", "audited_extracted_correct"):
        raw_ps: list[float] = []
        rows_out: list[dict[str, Any]] = []
        for a, b in pairs:
            a_only = [tid for tid in tids_sorted if regraded[a][tid][metric] and not regraded[b][tid][metric]]
            b_only = [tid for tid in tids_sorted if regraded[b][tid][metric] and not regraded[a][tid][metric]]
            disc = len(a_only) + len(b_only)
            p = float(binomtest(min(len(a_only), len(b_only)), disc, 0.5).pvalue) if disc > 0 else 1.0
            ci = bonett_price_paired_ci(len(a_only), len(b_only), len(tids_sorted))
            raw_ps.append(p)
            rows_out.append(
                {
                    "a": a,
                    "b": b,
                    "a_only": len(a_only),
                    "b_only": len(b_only),
                    "net": len(a_only) - len(b_only),
                    "bonett_price_ci95": list(ci),
                    "mcnemar_exact_p": round(p, 6),
                }
            )
        holm_ps = holm_bonferroni(raw_ps)
        for row, hp in zip(rows_out, holm_ps):
            row["mcnemar_holm_p"] = hp
        paired_stats[metric] = rows_out

    universal_fail_by_family: dict[str, list[str]] = defaultdict(list)
    any_ok_aud = 0
    for tid in tids_sorted:
        if any(regraded[arm][tid]["audited_extracted_correct"] for arm in LOCAL_ARMS):
            any_ok_aud += 1
        else:
            universal_fail_by_family[str(tasks[tid]["family"])].append(tid)

    audit_out = {
        "scorer_version": SCORER_VERSION,
        "tasks_count": len(tids_sorted),
        "ci_method": "Bonett & Price (2012) Eq. 2 add-1 paired proportion difference 95% CI",
        "multiplicity_method": "Holm-Bonferroni step-down across 7 exploratory comparisons per metric",
        "dev_test_overlap": _check_dev_test_overlap(tasks),
        "case_evidence": case_evidence,
        "arm_summaries": arm_summaries,
        "paired_stats": paired_stats,
        "union_oracle_audited_ext": any_ok_aud,
        "universal_fail_count_audited_ext": len(tids_sorted) - any_ok_aud,
        "universal_fail_by_family": {k: v for k, v in sorted(universal_fail_by_family.items())},
        "discrepancies": all_discrepancies,
    }
    out_path = ROOT / "runs" / "offline_regrade_audit_20261202.json"
    out_path.write_text(json.dumps(audit_out, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"=== OFFLINE 600-RUN 3-TIER REGRADE AUDIT [scorer={SCORER_VERSION}] ===")
    print(f"Dev-vs-Test Overlap: {audit_out['dev_test_overlap']}")
    print(f"{'Arm':16s} | {'Off(vend)':9s} | {'AudRaw':6s} | {'v1Uni':5s} | {'ExtVend':7s} | {'AudExt':6s} | Flags")
    print("-" * 110)
    for arm in LOCAL_ARMS:
        s = arm_summaries[arm]["by_level"]["all"]
        fc = arm_summaries[arm]["flag_counts"]
        print(
            f"{arm:16s} | {s['official']:4d}/100  | {s['audited_raw']:3d}/100| "
            f"{s['legacy_union_v1']:2d}/100| {s['extracted_vendored']:4d}/100 | "
            f"{s['audited_ext']:3d}/100| {fc}"
        )

    print("\n=== PAIRED MCNEMAR (Exploratory Exact p + Holm-Bonferroni p + Bonett-Price 95% CI) ===")
    for metric in ("official_correct", "audited_extracted_correct"):
        print(f"  [{metric}]")
        for row in paired_stats[metric]:
            print(
                f"    {row['a']:15s} vs {row['b']:15s}: {row['a_only']:2d} vs {row['b_only']:2d} "
                f"(net {row['net']:+3d}, BP95%CI {row['bonett_price_ci95']}, "
                f"raw_p={row['mcnemar_exact_p']:.4g}, holm_p={row['mcnemar_holm_p']:.4g})"
            )

    print(
        f"\n=== UNIVERSAL FAILURES (Audited-Extracted): "
        f"{len(tids_sorted) - any_ok_aud}/100 failed by ALL 6 arms (Union Oracle={any_ok_aud}/100) ==="
    )
    for fam, tids in sorted(universal_fail_by_family.items()):
        tot = sum(1 for t in tasks.values() if t["family"] == fam)
        print(f"  {fam:28s}: {len(tids):2d}/{tot:2d} -> {tids}")

    print("\n=== ALL VENDORED FALSE POSITIVES (official or extracted_vendored != audited) ===")
    for arm in LOCAL_ARMS:
        fps = [
            d for d in all_discrepancies[arm]
            if "official_vendored_false_positive" in d["flags"]
            or "extracted_vendored_false_positive" in d["flags"]
            or d["v1_ext"] != d["aud_ext"]
        ]
        if fps:
            print(f"  [{arm}] ({len(fps)} cases):")
            for d in fps:
                print(
                    f"    task {d['task_id']} ({d['family']}, type={d['answer_type']}): gold={d['gold']} | ext={d['ext']} | "
                    f"v1_ext={d['v1_ext']} off={d['off']} ext_v={d['ext_vend']} aud_raw={d['aud_raw']} aud_ext={d['aud_ext']} flags={d['flags']}"
                )
    print(f"\nSaved full audit -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
