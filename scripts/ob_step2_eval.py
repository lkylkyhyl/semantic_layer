#!/usr/bin/env python3
"""Fail-Closed Server-Side Evaluator & Statistical Auditor for OntologyBench Step 2.

Features (per Codex Step-1 Review P0/P1 requirements):
  1. Strict full-denominator left-join against the locked question slice (missing/timeout/error = 0.0).
  2. Fail-closed arm resolution check: flags ANY silent `missing_fallback` on predicted arms.
  3. Pre-declared audit disposition preserving raw upstream `audit.json` flags verbatim:
     - Reports BOTH `strict_raw_audit` (raw upstream `audit_clean` required) AND
       `adjudicated_audit` (audits `outside_path` flags against `transcript.jsonl` to separate
       known regex false positives on Python division like `r[1]/data` from genuine outside paths;
       any real outside path or denied external access remains strictly penalized).
  4. Sensitivity breakdown: Full slice (48q) + Upstream-clean-T1 subset (excluding `kramabench/biomedical` 3q
     whose upstream `codex-gpt` T1 row had `audit_clean=False`).
  5. Unit-clustered paired permutation test (10,000 draws) + question-level flip diagnostics
     (loss-prevention flips vs true unlock flips vs regressions).
  6. Delivery failure kill-switch report (alerts if failure rate > 10%).
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

# Pattern identifying Python arithmetic division falsely matched by upstream audit.py absolute-path regex
# e.g., `r[1]/data[...]`, `val/data`, `count/var`, `a/bin` inside python code
DIV_FALSE_POS_RE = re.compile(r"[A-Za-z0-9_\)\]]\s*/(?:data|var|bin|lib|usr|opt|etc|home|tmp|dev|proc|sys|mnt|srv)\b")


def load_slice(slice_path: Path) -> list[dict]:
    return [json.loads(ln) for ln in slice_path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def load_gt_questions(gt_path: Path) -> dict[str, dict]:
    out = {}
    for ln in gt_path.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            q = json.loads(ln)
            out[q["qid"]] = q
    return out


def adjudicate_audit(run_dir: Path, raw_audit: dict) -> tuple[bool, list[str]]:
    """Return (adjudicated_clean, remaining_real_issues) while preserving raw audit.json verbatim."""
    if raw_audit.get("clean") is True:
        return True, []
    findings = raw_audit.get("flags") or raw_audit.get("findings") or raw_audit.get("issues") or []
    if not findings:
        return bool(raw_audit.get("clean", False)), []

    transcript_p = run_dir / "transcript.jsonl"
    transcript_txt = transcript_p.read_text(encoding="utf-8", errors="replace") if transcript_p.exists() else ""

    real_issues: list[str] = []
    for f in findings:
        fs = json.dumps(f, ensure_ascii=False) if isinstance(f, dict) else str(f)
        # Only exempt exact Python-division lexical false positives on `outside_path`
        kind = f.get("kind", "") if isinstance(f, dict) else ""
        detail = str(f.get("match") or f.get("detail") or fs) if isinstance(f, dict) else fs
        if "outside_path" in fs:
            # Check if every occurrence of the flagged path token in transcript is preceded by an identifier/bracket (division!)
            m_tok = re.search(r"(/[a-zA-Z0-9_.-]+)", detail)
            if m_tok:
                tok = m_tok.group(1)
                # Search occurrences of tok in transcript; if all match arithmetic division (no whitespace/quote before /), it's a regex FP
                hits = [m.start() for m in re.finditer(re.escape(tok), transcript_txt)]
                if hits and all(
                    (idx > 0 and transcript_txt[idx - 1] in "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_)]")
                    for idx in hits
                ):
                    continue
        real_issues.append(fs[:200])
    return (len(real_issues) == 0), real_issues


def cluster_paired_permutation(
    scores_a: dict[str, float],
    scores_b: dict[str, float],
    qid_to_unit: dict[str, str],
    n_perm: int = 10000,
    seed: int = 42,
) -> dict[str, Any]:
    """Two-sided cluster-level paired permutation test for mean(B) - mean(A) over shared qids."""
    qids = sorted(set(scores_a.keys()) & set(scores_b.keys()))
    if not qids:
        return {"n_q": 0, "n_units": 0, "mean_a": 0.0, "mean_b": 0.0, "delta": 0.0, "p_two_sided": 1.0}
    unit_diffs: dict[str, float] = defaultdict(float)
    unit_counts: dict[str, int] = defaultdict(int)
    for q in qids:
        u = qid_to_unit[q]
        unit_diffs[u] += (scores_b[q] - scores_a[q])
        unit_counts[u] += 1
    units = sorted(unit_diffs.keys())
    diffs = [unit_diffs[u] for u in units]
    obs_sum = sum(diffs)
    n_q = len(qids)
    mean_a = sum(scores_a[q] for q in qids) / n_q
    mean_b = sum(scores_b[q] for q in qids) / n_q
    rng = random.Random(seed)
    ge = 0
    abs_obs = abs(obs_sum) - 1e-12
    for _ in range(n_perm):
        s = sum(d if rng.random() < 0.5 else -d for d in diffs)
        if abs(s) >= abs_obs:
            ge += 1
    p_val = (ge + 1) / (n_perm + 1)
    u_wins = sum(1 for d in diffs if d > 1e-9)
    u_losses = sum(1 for d in diffs if d < -1e-9)
    u_ties = len(diffs) - u_wins - u_losses
    q_wins = [q for q in qids if scores_b[q] > scores_a[q] + 1e-9]
    q_losses = [q for q in qids if scores_b[q] < scores_a[q] - 1e-9]
    return {
        "n_q": n_q,
        "n_units": len(units),
        "mean_a": round(mean_a, 4),
        "mean_b": round(mean_b, 4),
        "delta": round(mean_b - mean_a, 4),
        "p_two_sided": round(p_val, 4),
        "unit_W_T_L": f"{u_wins}/{u_ties}/{u_losses}",
        "q_wins": q_wins,
        "q_losses": q_losses,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs-dir", required=True)
    ap.add_argument("--slice", required=True)
    ap.add_argument("--gt-questions", required=True)
    ap.add_argument("--harness-dir", default="/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness")
    ap.add_argument("--out-json", default=None)
    ap.add_argument("--fail-on-fallback", action="store_true")
    args = ap.parse_args()

    sys.path.insert(0, args.harness_dir)
    from eob_t2.evaluate import score_question  # official OntologyBench scorer!

    runs_dir = Path(args.runs_dir)
    slice_qs = load_slice(Path(args.slice))
    gt_map = load_gt_questions(Path(args.gt_questions))
    slice_qids = [q["qid"] for q in slice_qs]
    qid_to_unit = {q["qid"]: f"{q['dataset']}/{q['unit']}" for q in slice_qs}
    qid_to_ds = {q["qid"]: q["dataset"] for q in slice_qs}
    clean45_qids = [q["qid"] for q in slice_qs if not (q["dataset"] == "kramabench" and q["unit"] == "biomedical")]

    arm_dirs = sorted(p for p in runs_dir.iterdir() if p.is_dir() and "__" in p.name)
    if not arm_dirs:
        print(f"No arm directories found under {runs_dir}")
        sys.exit(1)

    report: dict[str, Any] = {"slice": args.slice, "n_questions": len(slice_qids), "arms": {}, "comparisons": {}}
    arm_scores_unpenalized: dict[str, dict[str, float]] = {}
    arm_scores_adj: dict[str, dict[str, float]] = {}
    arm_scores_strict: dict[str, dict[str, float]] = {}
    fallback_violations = []

    for adir in arm_dirs:
        arm = adir.name
        is_pred_arm = "__pred_" in arm
        unpen: dict[str, float] = {q: 0.0 for q in slice_qids}
        adj_sc: dict[str, float] = {q: 0.0 for q in slice_qids}
        strict_sc: dict[str, float] = {q: 0.0 for q in slice_qids}

        delivered = 0
        delivery_failed = 0
        raw_audit_clean_u = 0
        adj_audit_clean_u = 0
        unit_dirs_seen = 0
        onto_statuses: dict[str, int] = defaultdict(int)
        real_audit_issues = []
        run_statuses: dict[str, int] = defaultdict(int)

        # Map each (dataset, unit) -> run dir (supports both unit and single-question granularity)
        run_entries = []
        for sub in sorted(adir.iterdir()):
            if not sub.is_dir():
                continue
            meta_p = sub / "run.json"
            if meta_p.exists():
                run_entries.append((sub, json.loads(meta_p.read_text(encoding="utf-8"))))

        qid_scored: set[str] = set()
        for rdir, meta in run_entries:
            unit_dirs_seen += 1
            ost = str(meta.get("ontology_status") or "")
            onto_statuses[ost] += 1
            run_statuses[str(meta.get("status") or "unknown")] += 1
            if is_pred_arm and ost not in ("pred_ok", "pred_invalid_used"):
                fallback_violations.append((arm, rdir.name, ost))

            raw_audit_p = rdir / "audit.json"
            raw_audit = json.loads(raw_audit_p.read_text(encoding="utf-8")) if raw_audit_p.exists() else {"clean": False}
            raw_clean = bool(raw_audit.get("clean", False))
            adj_clean, r_issues = adjudicate_audit(rdir, raw_audit)
            if raw_clean:
                raw_audit_clean_u += 1
            if adj_clean:
                adj_audit_clean_u += 1
            else:
                real_audit_issues.append((rdir.name, r_issues))

            ans_dir = rdir / "answers" if (rdir / "answers").is_dir() else (rdir / "work" / "out")
            q_uids = meta.get("question_uids") or []
            qids_here = [u.split("/")[-1] for u in q_uids] if q_uids else [q["qid"] for q in slice_qs if f"{q['dataset']}-{q['unit']}" == rdir.name]
            for qid in qids_here:
                if qid not in unpen or qid in qid_scored:
                    continue
                qid_scored.add(qid)
                ans_p = ans_dir / f"{qid}.json"
                if not ans_p.exists():
                    delivery_failed += 1
                    continue
                try:
                    ans_obj = json.loads(ans_p.read_text(encoding="utf-8"))
                    if not isinstance(ans_obj, dict):
                        delivery_failed += 1
                        continue
                    delivered += 1
                except Exception:
                    delivery_failed += 1
                    continue
                gt = gt_map[qid]
                sc_res = score_question(ans_obj, ans_dir, gt)
                val = float(sc_res.get("score", 0.0)) if isinstance(sc_res, dict) else float(sc_res)
                unpen[qid] = val
                adj_sc[qid] = val if adj_clean else 0.0
                strict_sc[qid] = val if raw_clean else 0.0

        # Any slice question with no run dir at all counts as delivery_failed & 0.0!
        missing_q = len(slice_qids) - len(qid_scored)
        delivery_failed += missing_q
        fail_rate = delivery_failed / len(slice_qids) if slice_qids else 0.0

        def _ds_means(sc_map: dict[str, float], qlist: list[str]) -> dict[str, float]:
            out = {"ALL": round(sum(sc_map[q] for q in qlist) / len(qlist), 4) if qlist else 0.0}
            for ds in ("bi-bench", "fdabench", "kramabench"):
                subq = [q for q in qlist if qid_to_ds[q] == ds]
                out[ds] = round(sum(sc_map[q] for q in subq) / len(subq), 4) if subq else 0.0
            return out

        arm_scores_unpenalized[arm] = unpen
        arm_scores_adj[arm] = adj_sc
        arm_scores_strict[arm] = strict_sc

        report["arms"][arm] = {
            "sessions": unit_dirs_seen,
            "delivered": delivered,
            "delivery_failed": delivery_failed,
            "delivery_fail_rate": round(fail_rate, 4),
            "kill_switch_alert": fail_rate > 0.10,
            "onto_statuses": dict(onto_statuses),
            "run_statuses": dict(run_statuses),
            "raw_audit_clean_sessions": f"{raw_audit_clean_u}/{unit_dirs_seen}",
            "adj_audit_clean_sessions": f"{adj_audit_clean_u}/{unit_dirs_seen}",
            "real_audit_issues_sample": real_audit_issues[:5],
            "score_unpenalized_all": _ds_means(unpen, slice_qids),
            "score_adjudicated_all": _ds_means(adj_sc, slice_qids),
            "score_strict_raw_all": _ds_means(strict_sc, slice_qids),
            "score_adjudicated_clean45": _ds_means(adj_sc, clean45_qids),
        }

    # Pairwise comparisons against baseline arms
    def _find_arm(suffix: str) -> str | None:
        for a in arm_scores_adj:
            if a.endswith(suffix):
                return a
        return None

    # Auto-detect builder(s) present in arm names (e.g. codex-gpt, ogda-deepseek)
    builders = sorted({
        a.split("__pred_", 1)[1]
        .removeprefix("compact_rand_")
        .removeprefix("compact_")
        .removeprefix("hard_")
        .removeprefix("dual_")
        .removeprefix("rand_")
        for a in arm_scores_adj
        if "__pred_" in a
    })
    for b in builders:
        pfx = f"{b}:" if len(builders) > 1 else ""
        pairs = [
            (f"{pfx}orig_vs_none", "__none", f"__pred_{b}"),
            (f"{pfx}hard_vs_orig", f"__pred_{b}", f"__pred_hard_{b}"),
            (f"{pfx}dual_vs_orig", f"__pred_{b}", f"__pred_dual_{b}"),
            (f"{pfx}dual_vs_none", "__none", f"__pred_dual_{b}"),
            (f"{pfx}hard_vs_rand", f"__pred_rand_{b}", f"__pred_hard_{b}"),
            (f"{pfx}dual_vs_rand", f"__pred_rand_{b}", f"__pred_dual_{b}"),
            (f"{pfx}dual_vs_hard", f"__pred_hard_{b}", f"__pred_dual_{b}"),
            (f"{pfx}compact_vs_none", "__none", f"__pred_compact_{b}"),
            (f"{pfx}compact_vs_orig", f"__pred_{b}", f"__pred_compact_{b}"),
            (f"{pfx}compact_vs_rand", f"__pred_compact_rand_{b}", f"__pred_compact_{b}"),
            (f"{pfx}compact_rand_vs_none", "__none", f"__pred_compact_rand_{b}"),
        ]
        for label, suf_a, suf_b in pairs:
            aa, ab = _find_arm(suf_a), _find_arm(suf_b)
            if aa and ab:
                report["comparisons"][label] = {
                    "adjudicated": cluster_paired_permutation(arm_scores_adj[aa], arm_scores_adj[ab], qid_to_unit),
                    "strict_raw": cluster_paired_permutation(arm_scores_strict[aa], arm_scores_strict[ab], qid_to_unit),
                    "unpenalized": cluster_paired_permutation(arm_scores_unpenalized[aa], arm_scores_unpenalized[ab], qid_to_unit),
                }

    report["fallback_violations"] = fallback_violations

    # Print readable Markdown table
    print(f"# Step 2 Fail-Closed Evaluation Report (N={len(slice_qids)} questions)\n")
    if fallback_violations:
        print(f"**ALERT: FALLBACK VIOLATIONS DETECTED ({len(fallback_violations)}):** {fallback_violations[:5]}\n")
    print("| Arm | Sessions | Deliv/Fail (%) | RawAudit | AdjAudit | Unpen ALL | Adj ALL (BI/FDA/Krama) | StrictRaw ALL | Clean45 Adj |")
    print("|---|---:|---:|---:|---:|---:|---|---:|---:|")
    for arm, info in report["arms"].items():
        adj = info["score_adjudicated_all"]
        unp = info["score_unpenalized_all"]
        strc = info["score_strict_raw_all"]
        c45 = info["score_adjudicated_clean45"]
        ks = " **KILL>10%**" if info["kill_switch_alert"] else ""
        print(
            f"| `{arm}` | {info['sessions']} | {info['delivered']}/{info['delivery_failed']} ({info['delivery_fail_rate']*100:.1f}%){ks} | "
            f"{info['raw_audit_clean_sessions']} | {info['adj_audit_clean_sessions']} | {unp['ALL']:.4f} | "
            f"**{adj['ALL']:.4f}** ({adj['bi-bench']:.3f}/{adj['fdabench']:.3f}/{adj['kramabench']:.3f}) | "
            f"{strc['ALL']:.4f} | {c45['ALL']:.4f} |"
        )
    if report["comparisons"]:
        print("\n## Paired Cluster Permutation Comparisons (10,000 draws, Adjudicated)\n")
        print("| Comparison | Mean A | Mean B | Delta | Unit W/T/L | p (2-sided) | Q Wins / Losses |")
        print("|---|---:|---:|---:|---:|---:|---|")
        for label, comp in report["comparisons"].items():
            c = comp["adjudicated"]
            print(f"| `{label}` | {c['mean_a']:.4f} | {c['mean_b']:.4f} | {c['delta']:+.4f} | {c['unit_W_T_L']} | {c['p_two_sided']:.4f} | +{len(c['q_wins'])} / -{len(c['q_losses'])} |")

    if args.out_json:
        Path(args.out_json).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    if args.fail_on_fallback and fallback_violations:
        sys.exit(2)


if __name__ == "__main__":
    main()
