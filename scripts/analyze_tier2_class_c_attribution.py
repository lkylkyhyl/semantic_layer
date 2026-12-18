#!/usr/bin/env python3
"""Offline Root-Cause Attribution for Tier 2 Class-C Failures (v3 — Codex R2 Hardened).

Zero API cost. 100% strictly read-only by default (requires explicit `--write` to emit outputs):
- Uses pure read-only JSON/JSONL loaders (`load_json_readonly`, `load_jsonl_readonly`) enforcing
  `assert_not_frozen_heldout` on EVERY opened path (manifests, summaries, caches, docs, traces).
- Strictly separates the 3 benchmark strata (never merges heterogeneous coverage proxies).
- Enforces strict relative error bucketing without small-abs distortion (`test-336` fix).
- Separates validated chart vs table `read_region` calls and requires verified non-OOB full chart-block
  window coverage `[ch_off, len(ft))` for confirmed chart visibility.
- Separates strictly confirmed TF-IDF replay (`topk_known` & untruncated query) from default-`top_k=5` /
  truncated-query replay and top-15 lexical headroom.
- Keeps DABstep `manual.md:72-98` strictly verified by direct `read_file` line ranges (no `dm_prefetch`
  conflation) and distinguishes direct `read_file` from SQL/Python prefix hints.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

# Prevent Python from writing __pycache__ bytecode during read-only CLI runs
sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dabstep_eval.benchmark_io import assert_not_frozen_heldout, _tokenize
from dabstep_eval.decision_hooks import _DABSTEP_PROVENANCE_CATALOG
from dabstep_eval.run_decision_eval import _INFRA_FAIL_STATUSES, _record_dm_all_failed

PHASES: list[dict[str, Any]] = [
    {
        "phase_dir": "dabstep_b2_prune",
        "benchmark": "dabstep_b2",
        "process": "prune",
        "stratum": "III_dabstep_lake",
        "baseline_arm": "C0",
        "comp_arms": ["C2", "C3", "C5"],
        "extra_arms": ["C1", "C4"],
        "qa_subdir": "dabstep_b2_prune",
    },
    {
        "phase_dir": "dabstep_b2_search",
        "benchmark": "dabstep_b2",
        "process": "search",
        "stratum": "III_dabstep_lake",
        "baseline_arm": "R0",
        "comp_arms": ["R1", "R2", "R4"],
        "extra_arms": ["R3"],
        "qa_subdir": "dabstep_b2_search",
    },
    {
        "phase_dir": "docfinqa_prune",
        "benchmark": "docfinqa",
        "process": "prune",
        "stratum": "II_docfinqa_program",
        "baseline_arm": "C0",
        "comp_arms": ["C2", "C3", "C5"],
        "extra_arms": ["C1", "C4"],
        "qa_subdir": "docfinqa_prune",
    },
    {
        "phase_dir": "docfinqa_search",
        "benchmark": "docfinqa",
        "process": "search",
        "stratum": "II_docfinqa_program",
        "baseline_arm": "R0",
        "comp_arms": ["R1", "R2", "R4"],
        "extra_arms": ["R3"],
        "qa_subdir": "docfinqa_search",
    },
    {
        "phase_dir": "financebench_search",
        "benchmark": "financebench",
        "process": "search",
        "stratum": "I_explicit_evidence",
        "baseline_arm": "R0",
        "comp_arms": ["R1", "R2", "R4"],
        "extra_arms": ["R3"],
        "qa_subdir": "financebench_search",
    },
    {
        "phase_dir": "finmmdocr_construct",
        "benchmark": "finmmdocr",
        "process": "construct",
        "stratum": "I_explicit_evidence",
        "baseline_arm": "G0",
        "comp_arms": ["G1", "G2", "G4"],
        "extra_arms": ["G3"],
        "qa_subdir": "finmmdocr_downstream_qa",
    },
    {
        "phase_dir": "finmmdocr_search",
        "benchmark": "finmmdocr",
        "process": "search",
        "stratum": "I_explicit_evidence",
        "baseline_arm": "R0",
        "comp_arms": ["R1", "R2", "R4"],
        "extra_arms": ["R3"],
        "qa_subdir": "finmmdocr_search",
    },
]

_REFUSAL_RE = re.compile(
    r"(?:not\s+answerable|unanswerable|cannot\s+be\s+determined|insufficient\s+(?:information|evidence)|"
    r"not\s+provided|not\s+applicable|n/a|无法回答|证据不足|无法确定)",
    flags=re.IGNORECASE,
)
_TOOL_TAG_GARBAGE_RE = re.compile(r"(?:</?tool_call>|<function=|<parameter=|</function>)", flags=re.IGNORECASE)
_TRIVIAL_PROG_NUMS = frozenset({
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "12", "24", "30", "31",
    "50", "60", "90", "100", "365", "1000", "10000", "100000", "1000000", "1000000000",
    "0.0", "1.0", "2.0", "10.0", "100.0", "1000.0", "0.5", "0.01", "0.001",
})


def load_json_readonly(path: Path | str) -> Any:
    """Pure read-only JSON loader enforcing `assert_not_frozen_heldout` on every read."""
    p = assert_not_frozen_heldout(path)
    return json.loads(p.read_text(encoding="utf-8"))


def load_jsonl_readonly(path: Path, key_field: str) -> dict[str, dict[str, Any]]:
    """Pure read-only LF-split JSONL loader (NEVER modifies or repairs files on disk)."""
    p = assert_not_frozen_heldout(path)
    out: dict[str, dict[str, Any]] = {}
    if not p.is_file():
        return out
    for raw in p.read_bytes().split(b"\n"):
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw.rstrip(b"\r").decode("utf-8", errors="replace"))
        except Exception:
            continue
        if isinstance(obj, dict):
            k = str(obj.get(key_field, ""))
            if k:
                out[k] = obj
    return out


def exact_mcnemar_two_sided(b: int, c: int) -> float:
    """Exact two-sided binomial McNemar p-value for discordant pairs (b, c)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    # Sum_{i=0..k} C(n, i) * 0.5^n * 2
    tail = sum(math.comb(n, i) for i in range(k + 1)) * (0.5 ** n)
    return min(1.0, round(2.0 * tail, 6))


def extract_program_numbers(prog: str | None) -> list[str]:
    if not prog:
        return []
    code_lines = [re.sub(r"#.*$", "", ln) for ln in str(prog).splitlines()]
    code = "\n".join(code_lines)
    raw = re.findall(r"(?<![A-Za-z0-9_])(\d+(?:,\d{3})*(?:\.\d+)?)(?![A-Za-z0-9_])", code)
    out: list[str] = []
    for tok in raw:
        clean = tok.replace(",", "")
        if clean in _TRIVIAL_PROG_NUMS or re.fullmatch(r"(?:19\d\d|20[0-3]\d)", clean):
            continue
        try:
            val = float(clean)
        except ValueError:
            continue
        if abs(val) < 1e-9 or (val.is_integer() and 0 <= int(val) <= 12):
            continue
        if clean not in out:
            out.append(clean)
    return out


def _num_text_variants(num_str: str) -> list[str]:
    pats: set[str] = {num_str}
    if "." in num_str:
        s_trim = num_str.rstrip("0").rstrip(".")
        if s_trim:
            pats.add(s_trim)
        ip, fp = num_str.split(".", 1)
        if ip.isdigit() and len(ip) >= 4:
            pats.add(f"{int(ip):,}.{fp}")
            if s_trim and "." in s_trim:
                ip2, fp2 = s_trim.split(".", 1)
                if ip2.isdigit() and len(ip2) >= 4:
                    pats.add(f"{int(ip2):,}.{fp2}")
    elif num_str.isdigit() and len(num_str) >= 4:
        pats.add(f"{int(num_str):,}")
    return sorted(pats, key=len, reverse=True)


def text_contains_number(text: str, num_str: str) -> bool:
    if not text:
        return False
    for p in _num_text_variants(num_str):
        if re.search(rf"(?<![0-9.]){re.escape(p)}(?![0-9])", text):
            return True
    return False


def parse_numeric_scalar(raw: str | None) -> tuple[float | None, bool, float]:
    if not raw:
        return None, False, 1.0
    s = str(raw).strip()
    if not s or len(s) > 64:
        return None, False, 1.0
    neg_paren = False
    if s.startswith("(") and s.endswith(")"):
        neg_paren = True
        s = s[1:-1].strip()
    s = re.sub(r"^(?:USD|EUR|GBP|RMB|CNY|US\$|\$|€|£|¥)\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*(?:USD|EUR|GBP|RMB|CNY)$", "", s, flags=re.IGNORECASE)
    is_pct = False
    if s.endswith("%") or re.search(r"\b(?:percent|percentage|pct)\b$", s, flags=re.IGNORECASE):
        is_pct = True
        s = re.sub(r"(?:%|\s*\b(?:percent|percentage|pct)\b)$", "", s, flags=re.IGNORECASE).strip()
    unit_scale = 1.0
    m_unit = re.search(r"\s*(thousand|k|million|mn|mm|m|billion|bn|b|trillion|t)$", s, flags=re.IGNORECASE)
    if m_unit:
        u = m_unit.group(1).lower()
        unit_scale = {
            "k": 1e3, "thousand": 1e3,
            "m": 1e6, "mn": 1e6, "mm": 1e6, "million": 1e6,
            "b": 1e9, "bn": 1e9, "billion": 1e9,
            "t": 1e12, "trillion": 1e12,
        }.get(u, 1.0)
        s = s[: m_unit.start()].strip()
    s = s.replace(",", "").replace("$", "").strip()
    if not re.fullmatch(r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?", s):
        return None, False, 1.0
    try:
        val = float(s)
    except ValueError:
        return None, False, 1.0
    if neg_paren:
        val = -abs(val)
    return val, is_pct, unit_scale


def classify_answer_mismatch(
    pred_extracted: str,
    pred_raw: str,
    gold_str: str,
    status: str,
    unanswerable: bool = False,
) -> str:
    ans = (pred_extracted or "").strip()
    raw = (pred_raw or "").strip()
    if _TOOL_TAG_GARBAGE_RE.search(ans) or _TOOL_TAG_GARBAGE_RE.search(raw[:200]):
        return "hit_turn_limit_tool_call_leak" if status == "hit_turn_limit" else "tool_call_tag_leak"
    if not ans:
        return "empty_answer_turn_limit" if status == "hit_turn_limit" else "empty_answer"
    if not unanswerable and _REFUSAL_RE.search(ans):
        return "false_refusal"
    if unanswerable and not _REFUSAL_RE.search(ans):
        return "missed_unanswerable"

    gold_clean = (gold_str or "").strip()
    p_val, p_pct, p_scale = parse_numeric_scalar(ans)
    g_val, g_pct, g_scale = parse_numeric_scalar(gold_clean)

    if (
        ("," in gold_clean and re.fullmatch(r"[\d,\s.\[\]:A-Za-z-]+", gold_clean) and len(re.findall(r"\d+", gold_clean)) >= 4)
        or (gold_clean.startswith("[") and gold_clean.endswith("]") and ":" in gold_clean)
    ):
        return "partial_or_wrong_list_match"

    if p_val is None and g_val is None and len(gold_clean) >= 35 and len(ans) >= 4:
        if re.search(r"[A-Za-z]{3,}", ans) and re.search(r"[A-Za-z]{3,}", gold_clean):
            if ans.lower() in gold_clean.lower():
                return "concise_entity_in_prose_gold_candidate"
            ans_toks = set(_tokenize(ans))
            gold_toks = set(_tokenize(gold_clean))
            if len(ans_toks) >= 2 and len(ans_toks & gold_toks) / len(ans_toks) >= 0.65:
                return "concise_entity_in_prose_gold_candidate"

    if p_val is not None and g_val is not None:
        p_eff = p_val * p_scale
        g_eff = g_val * g_scale
        if g_eff != 0:
            rel_raw = abs(p_val - g_val) / abs(g_val)
            rel_eff = abs(p_eff - g_eff) / abs(g_eff)
            # Strict relative error <= 5% (never use abs<=0.02 shortcut, which misclassifies e.g. 0.00335 vs 0.001037)
            if rel_eff <= 0.05 or rel_raw <= 0.05:
                return "numeric_near_miss_le5pct"
            for fac in (100.0, 0.01):
                if abs(p_val * fac - g_val) / abs(g_val) <= 0.05:
                    return "numeric_percent_100x_scale"
                # Strict rounding match: round(p_val * fac, 2) == round(g_val, 2) (e.g. 1.46% -> 0.01 vs 0.01; NOT -1.42% -> -0.01 vs -0.02!)
                if (p_pct or g_pct) and abs(g_val) <= 0.1 and abs(round(p_val * fac, 2) - round(g_val, 2)) < 1e-9:
                    return "numeric_percent_100x_and_exact_round2"
            for fac in (1e3, 1e-3, 1e6, 1e-6, 1e9, 1e-9):
                if abs(p_eff * fac - g_eff) / abs(g_eff) <= 0.05:
                    return "numeric_unit_scale_10x3"
            if abs(p_eff + g_eff) / abs(g_eff) <= 0.05 or abs(p_val + g_val) / abs(g_val) <= 0.05:
                return "numeric_sign_flip"
            if rel_eff <= 0.25 or rel_raw <= 0.25:
                return "numeric_wrong_5_to_25pct"
        elif abs(p_eff) <= 1e-6:
            return "numeric_near_miss_le5pct"
        return "numeric_wrong_gt25pct"

    if status == "hit_turn_limit":
        return "wrong_answer_after_turn_limit"
    return "non_numeric_or_other_wrong"


def classify_stop_bucket(rec: dict[str, Any], error_sig: str) -> str:
    """Strictly mutually exclusive 3-way stop bucket for every Class-C record."""
    if rec.get("status") == "hit_turn_limit":
        return "hit_tl_tool_call_leak" if error_sig == "hit_turn_limit_tool_call_leak" else "hit_tl_non_leak"
    return "normal_stop_wrong"


def _classify_cross_arm_agreement(per_arm: dict[str, dict[str, Any]], active_arms: list[str]) -> str:
    if len(active_arms) <= 1:
        return "single_arm"
    answers = [str(per_arm[a]["extracted_answer"] or "").strip() for a in active_arms]
    sigs = [str(per_arm[a]["error_sig"] or "") for a in active_arms]
    if all(s == "hit_turn_limit_tool_call_leak" for s in sigs):
        return "all_comp_turn_limit_tool_call_leak"
    if len(set(answers)) == 1 and bool(answers[0]) and not _TOOL_TAG_GARBAGE_RE.search(answers[0]):
        return "all_comp_same_substantive_wrong_answer"
    return "comp_arms_divergent_wrong"


def render_page_full_and_chart_offset(
    page_obj: dict[str, Any],
    resolved_sid: str,
    vision_cache: dict[str, dict[str, Any]],
) -> tuple[str, int | None, set[str], set[str]]:
    """Replicate DocumentWorkspace.read_page rendering -> (full_text, chart_start_offset, valid_table_ids, valid_chart_ids)."""
    pg_no = int(page_obj.get("page", 0))
    parts = [f"=== {resolved_sid} Page {pg_no} ==="]
    if page_obj.get("text"):
        parts.append(str(page_obj["text"]))
    valid_table_ids: set[str] = set()
    valid_chart_ids: set[str] = set()
    for t in page_obj.get("tables") or []:
        tid = str(t.get("table_id", "table"))
        valid_table_ids.add(tid)
        parts.append(f"\n--- Table {tid} ---\n{t.get('markdown', json.dumps(t.get('rows', []), ensure_ascii=False))}")
    prefix_text = "\n".join(parts)
    charts = page_obj.get("charts") or []
    chart_start_offset: int | None = None
    if charts:
        chart_start_offset = len(prefix_text) + 1
        for c in charts:
            rid = str(c.get("region_id", "chart"))
            valid_chart_ids.add(rid)
            cap = str(c.get("caption", "") or "")
            img_sha = str(c.get("image_sha256", "") or "")
            cached = vision_cache.get(img_sha) if img_sha else None
            if cached and cached.get("ok", True):
                reading = str(cached.get("reading", "") or "")
                iv = cached.get("interval")
                notes = str(cached.get("notes", "") or "")
                iv_s = f" interval={iv}" if iv is not None else ""
                parts.append(f"\n[CHART {rid}] {cap} | cached_reading: {reading}{iv_s} {notes}".strip())
            else:
                parts.append(f"\n[CHART {rid}] {cap} (visual region available via read_region)".strip())
    return "\n".join(parts), chart_start_offset, valid_table_ids, valid_chart_ids


def parse_doc_trace_access(
    rec: dict[str, Any],
    valid_sids: set[str],
    doc_aliases: dict[str, str],
    valid_pages_by_sid: dict[str, set[int]] | None = None,
    valid_regions_by_page: dict[tuple[str, int], dict[str, set[str]]] | None = None,
) -> dict[str, Any]:
    """Parse `source_refs_read` + `trace` with strict page & typed table/chart region_id validation."""
    def _canon(s: str) -> str:
        return doc_aliases.get(s, s)

    canon_valid = {_canon(s) for s in valid_sids}

    strict_pages: set[tuple[str, int]] = set()
    for ref in rec.get("source_refs_read") or []:
        m = re.match(r"^(.+):p(\d+)$", str(ref))
        if m:
            strict_pages.add((_canon(m.group(1)), int(m.group(2))))

    opened_exact: set[tuple[str, int]] = set(strict_pages)
    opened_ambig: list[tuple[str, int, list[str]]] = []
    valid_chart_regions_exact: set[tuple[str, int]] = set()
    valid_table_regions_exact: set[tuple[str, int]] = set()
    ambig_chart_regions_truncated: set[tuple[str, int]] = set()
    invalid_region_calls = 0
    invalid_page_oob_calls = 0
    page_read_calls: list[dict[str, Any]] = []
    search_queries: list[dict[str, Any]] = []
    malformed_page_calls = 0
    truncated_page_arg_calls = 0
    truncated_sid_only_calls = 0
    python_doc_io_prefix_hint = False

    for t in rec.get("trace") or []:
        for ts in t.get("tools") or []:
            if ts.startswith("read_page(") or ts.startswith("read_region("):
                is_reg = ts.startswith("read_region(")
                m_pg = re.search(r"'page':\s*(\d+)", ts)
                if not m_pg:
                    if re.search(r"'page':\s*'", ts):
                        malformed_page_calls += 1
                    else:
                        truncated_page_arg_calls += 1
                    continue
                pg = int(m_pg.group(1))
                m_sid_full = re.search(r"'source_id':\s*'([^']+)'", ts)
                sid_resolved: str | None = None
                if m_sid_full:
                    raw_sid = _canon(m_sid_full.group(1))
                    if raw_sid in canon_valid:
                        sid_resolved = raw_sid
                    elif len(canon_valid) == 1 and raw_sid == "":
                        sid_resolved = next(iter(canon_valid))
                else:
                    m_sid_pref = re.search(r"'source_id':\s*'([^']*)\)$", ts)
                    if m_sid_pref:
                        pref = m_sid_pref.group(1)
                        matches = sorted(s for s in canon_valid if s.startswith(pref))
                        if len(matches) == 1:
                            sid_resolved = matches[0]
                        elif len(matches) > 1:
                            truncated_sid_only_calls += 1
                            opened_ambig.append((pref, pg, matches))
                    elif len(canon_valid) == 1:
                        sid_resolved = next(iter(canon_valid))

                if sid_resolved is None:
                    continue

                if valid_pages_by_sid is not None and sid_resolved in valid_pages_by_sid:
                    if pg not in valid_pages_by_sid[sid_resolved]:
                        invalid_page_oob_calls += 1
                        continue

                if is_reg:
                    m_rid_full = re.search(r"'region_id':\s*'([^']+)'", ts)
                    m_rid_pref = re.search(r"'region_id':\s*'([^']*)\)$", ts) if not m_rid_full else None
                    reg_info = valid_regions_by_page.get((sid_resolved, pg)) if valid_regions_by_page is not None else None
                    table_rids = reg_info["tables"] if reg_info is not None else None
                    chart_rids = reg_info["charts"] if reg_info is not None else None
                    all_rids = (table_rids | chart_rids) if (table_rids is not None and chart_rids is not None) else None
                    if m_rid_full:
                        rid = m_rid_full.group(1)
                        if all_rids is not None and rid not in all_rids:
                            # Invalid region_id (e.g. 'chart' instead of 'p14_c0') -> returns ERROR, NEVER counts as coverage!
                            invalid_region_calls += 1
                            continue
                        opened_exact.add((sid_resolved, pg))
                        if chart_rids is not None and rid in chart_rids:
                            valid_chart_regions_exact.add((sid_resolved, pg))
                        elif table_rids is not None and rid in table_rids:
                            valid_table_regions_exact.add((sid_resolved, pg))
                    elif m_rid_pref:
                        pref_r = m_rid_pref.group(1)
                        if all_rids is not None and not any(kr.startswith(pref_r) for kr in all_rids):
                            invalid_region_calls += 1
                            continue
                        opened_exact.add((sid_resolved, pg))
                        if chart_rids is None or any(kr.startswith(pref_r) for kr in chart_rids):
                            ambig_chart_regions_truncated.add((sid_resolved, pg))
                    else:
                        # region_id completely truncated before value -> mark ambiguous, NOT confirmed valid chart region
                        ambig_chart_regions_truncated.add((sid_resolved, pg))
                else:
                    opened_exact.add((sid_resolved, pg))
                    m_sc = re.search(r"'start_char':\s*(\d+)\s*[,}]", ts)
                    m_mc = re.search(r"'max_chars':\s*(\d+)\s*[,}]", ts)
                    sc_trunc = bool("'start_char'" in ts and not m_sc)
                    mc_trunc = bool("'max_chars'" in ts and not m_mc)
                    # Also detect if trace string hit 60-char truncation after page/source_id without showing optional start_char/max_chars
                    args_possibly_truncated = sc_trunc or mc_trunc or (not ts.endswith("})"))
                    page_read_calls.append({
                        "source_id": sid_resolved,
                        "page": pg,
                        "start_char": int(m_sc.group(1)) if m_sc else 0,
                        "max_chars": min(int(m_mc.group(1)), 12000) if m_mc else 4000,
                        "window_unverifiable": args_possibly_truncated,
                    })
            elif ts.startswith("search_text("):
                m_q = re.search(r"'query':\s*'([^']*)'", ts)
                q_trunc = False
                if m_q:
                    q_txt = m_q.group(1)
                else:
                    m_qt = re.search(r"'query':\s*'([^']*)\)$", ts)
                    q_txt = m_qt.group(1) if m_qt else ""
                    q_trunc = True
                m_sid = re.search(r"'source_id':\s*'([^']+)'", ts)
                # Require trailing ',' or '}' so truncated numeric prefixes like "'top_k': 1)" are NEVER marked topk_known!
                m_tk = re.search(r"'top_k':\s*(\d+)\s*[,}]", ts)
                # Default top_k in DocumentWorkspace.search_text / decision_hooks is 5; if args were truncated before top_k, mark unknown
                args_complete = ts.endswith("})")
                if m_tk:
                    eff_topk = max(1, min(int(m_tk.group(1)), 15))
                    topk_known = True
                elif args_complete:
                    eff_topk = 5
                    topk_known = True
                else:
                    eff_topk = 5  # conservative default when truncated; flagged separately via topk_known=False
                    topk_known = False
                search_queries.append({
                    "query": q_txt,
                    "truncated": q_trunc,
                    "source_id": _canon(m_sid.group(1)) if m_sid else None,
                    "top_k": eff_topk,
                    "topk_known": topk_known,
                })
            elif ts.startswith("run_python("):
                if any(k in ts for k in ("./data", "open(", "json.load", "os.listdir", "glob")):
                    python_doc_io_prefix_hint = True

    tc = rec.get("tool_counts") or {}
    return {
        "strict_pages": strict_pages,
        "opened_exact": opened_exact,
        "opened_ambig": opened_ambig,
        "valid_chart_regions_exact": valid_chart_regions_exact,
        "valid_table_regions_exact": valid_table_regions_exact,
        "ambig_chart_regions_truncated": ambig_chart_regions_truncated,
        "invalid_region_calls": invalid_region_calls,
        "invalid_page_oob_calls": invalid_page_oob_calls,
        "page_read_calls": page_read_calls,
        "search_queries": search_queries,
        "malformed_page_calls": malformed_page_calls,
        "truncated_page_arg_calls": truncated_page_arg_calls,
        "truncated_sid_only_calls": truncated_sid_only_calls,
        "python_doc_io_prefix_hint": python_doc_io_prefix_hint,
        "dm_prefetch_read_page": int(tc.get("dm_prefetch_read_page", 0) or 0),
        "dm_prefetch_read_region": int(tc.get("dm_prefetch_read_region", 0) or 0),
        "used_read_page": int(tc.get("read_page", 0) or 0) > 0,
        "used_read_region": int(tc.get("read_region", 0) or 0) > 0,
        "used_search_text": int(tc.get("search_text", 0) or 0) > 0,
        "used_run_python": int(tc.get("run_python", 0) or 0) > 0,
    }


def build_doc_tfidf_index(doc_json_paths: dict[str, Path], vision_cache: dict[str, dict[str, Any]]) -> dict[str, Any]:
    pages: list[dict[str, Any]] = []
    postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for sid, path in sorted(doc_json_paths.items()):
        data = load_json_readonly(path)
        for pg in data.get("pages") or []:
            text = str(pg.get("text", "") or "")
            tables_md = "\n".join(str(t.get("markdown", "")) for t in (pg.get("tables") or []))
            base_text = "\n".join(x for x in (text, tables_md) if x)
            toks = _tokenize(base_text)
            charts = pg.get("charts") or []
            if charts:
                chart_parts: list[str] = []
                for c in charts:
                    rid = str(c.get("region_id", "chart"))
                    cap = str(c.get("caption", "") or "")
                    img_sha = str(c.get("image_sha256", "") or "")
                    cached = vision_cache.get(img_sha) if img_sha else None
                    if cached and cached.get("ok", True):
                        reading = str(cached.get("reading", "") or "")
                        iv = cached.get("interval")
                        notes = str(cached.get("notes", "") or "")
                        iv_s = f" interval={iv}" if iv is not None else ""
                        chart_parts.append(f"[CHART {rid}] {cap} | cached_reading: {reading}{iv_s} {notes}".strip())
                    else:
                        chart_parts.append(f"[CHART {rid}] {cap} (visual region available via read_region)".strip())
                toks = list(toks) + _tokenize("\n".join(chart_parts))
            idx_id = len(pages)
            pages.append({"source_id": sid, "page": int(pg.get("page", 0))})
            for tok, tf in Counter(toks).items():
                postings[tok].append((idx_id, tf))
    return {"n_docs": max(1, len(pages)), "pages": pages, "postings": dict(postings)}


def replay_search_text(
    index: dict[str, Any],
    query: str,
    *,
    source_id: str | None = None,
    top_k: int = 15,
) -> list[tuple[str, int]]:
    q_toks = sorted(set(_tokenize(query)))
    pages = index.get("pages") or []
    postings = index.get("postings") or {}
    if not q_toks or not pages:
        return []
    n_docs = int(index["n_docs"])
    scores: dict[int, float] = defaultdict(float)
    for tok in q_toks:
        plist = postings.get(tok)
        if not plist:
            continue
        idf = math.log((n_docs + 1.0) / (len(plist) + 1.0)) + 1.0
        for idx_id, tf in plist:
            if source_id and pages[idx_id]["source_id"] != source_id:
                continue
            scores[idx_id] += (1.0 + math.log(tf)) * idf
    ranked = sorted(
        ((sc, pages[i]["source_id"], pages[i]["page"]) for i, sc in scores.items() if sc > 0),
        key=lambda x: (-x[0], x[1], x[2]),
    )
    return [(s, p) for _, s, p in ranked[:top_k]]


def load_phase_records(runs_root: Path, phase_cfg: dict[str, Any]) -> tuple[dict[str, dict[str, dict[str, Any]]], dict[str, Any], list[str]]:
    pdir = runs_root / phase_cfg["phase_dir"]
    qa_dir = runs_root / phase_cfg["qa_subdir"]
    rm = load_json_readonly(pdir / "run_manifest.json")
    summ = load_json_readonly(pdir / "summary.json")
    all_arms = [phase_cfg["baseline_arm"]] + phase_cfg["comp_arms"] + phase_cfg["extra_arms"]

    by_arm: dict[str, dict[str, dict[str, Any]]] = {}
    for a in all_arms:
        loaded = load_jsonl_readonly(qa_dir / f"{a}.jsonl", "case_id")
        loaded = {k: v for k, v in loaded.items() if str(v.get("arm", a)) == a}
        by_arm[a] = loaded

    if phase_cfg["phase_dir"] == "finmmdocr_construct":
        dqa_arms = summ["downstream_qa"]["arms"]
        for a in all_arms:
            active_eids = dqa_arms.get(a, {}).get("active_unit_execution_ids", {})
            if active_eids:
                by_arm[a] = {
                    cid: rec for cid, rec in by_arm[a].items()
                    if cid in active_eids and str(rec.get("execution_id") or "") == str(active_eids[cid])
                }
        common_cand = sorted(
            set(by_arm[phase_cfg["baseline_arm"]].keys()).intersection(
                *(set(by_arm[a].keys()) for a in phase_cfg["comp_arms"])
            )
        )
    else:
        arm_uids = rm.get("arm_unit_ids") or {}
        for a in all_arms:
            if a in arm_uids:
                allowed = set(arm_uids[a])
                by_arm[a] = {cid: rec for cid, rec in by_arm[a].items() if cid in allowed}
        common_cand = sorted(
            set(arm_uids[phase_cfg["baseline_arm"]]).intersection(
                *(set(arm_uids[a]) for a in phase_cfg["comp_arms"])
            )
        )

    valid_common: list[str] = []
    base_arm = phase_cfg["baseline_arm"]
    comp_arms = phase_cfg["comp_arms"]
    for cid in common_cand:
        if cid not in by_arm[base_arm] or not all(cid in by_arm[a] for a in comp_arms):
            continue
        if str(by_arm[base_arm][cid].get("status", "ok")) in _INFRA_FAIL_STATUSES or any(
            str(by_arm[a][cid].get("status", "ok")) in _INFRA_FAIL_STATUSES for a in comp_arms
        ):
            continue
        if any(
            _record_dm_all_failed(by_arm[a][cid], a) or bool(by_arm[a][cid].get("upstream_dm_all_failed", False))
            for a in comp_arms
        ):
            continue
        if bool(by_arm[base_arm][cid].get("needs_blind_audit")) or any(
            bool(by_arm[a][cid].get("needs_blind_audit")) for a in comp_arms
        ):
            continue
        valid_common.append(cid)

    return by_arm, summ, valid_common


def analyze_dabstep_case(
    case: dict[str, Any],
    gold: dict[str, Any],
    phase_cfg: dict[str, Any],
    arm_recs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Audit DABstep rule-file line-range reads vs direct file reads vs SQL/Python prefix hints."""
    q_low = str(case.get("question", "")).lower()
    req_catalog_files: set[str] = set()
    for entry in _DABSTEP_PROVENANCE_CATALOG:
        if any(kw in q_low for kw in entry["keywords"]):
            req_catalog_files.add(entry["file"])

    def _inspect_arm(rec: dict[str, Any]) -> dict[str, Any]:
        srr_files = set(rec.get("source_refs_read") or [])
        direct_read_files = set(srr_files)
        manual_ranges: list[tuple[int, int]] = []
        sql_or_py_tables: set[str] = set()
        for t in rec.get("trace") or []:
            for ts in t.get("tools") or []:
                if ts.startswith("read_file("):
                    m = re.search(r"'filename':\s*'([^']+)'", ts)
                    if m:
                        fn = Path(m.group(1)).name
                        direct_read_files.add(fn)
                        if fn == "manual.md":
                            m_sl = re.search(r"'start_line':\s*(\d+)\s*[,}]", ts)
                            m_el = re.search(r"'end_line':\s*(\d+)\s*[,}]", ts)
                            args_complete = ts.endswith("})")
                            if m_sl and m_el:
                                manual_ranges.append((int(m_sl.group(1)), int(m_el.group(1))))
                            elif args_complete:
                                sl = int(m_sl.group(1)) if m_sl else 1
                                el = int(m_el.group(1)) if m_el else (sl + 199)
                                manual_ranges.append((sl, el))
                            # If trace string was truncated before end_line, do NOT infer default end_line = start_line + 199!
                elif ts.startswith(("run_sql(", "run_python(")):
                    low = ts.lower()
                    for tbl, fname in (
                        ("payments", "payments.csv"),
                        ("fees", "fees.json"),
                        ("merchant_data", "merchant_data.json"),
                        ("acquirer_countries", "acquirer_countries.csv"),
                        ("merchant_category_codes", "merchant_category_codes.csv"),
                        ("manual.md", "manual.md"),
                        ("payments-readme", "payments-readme.md"),
                    ):
                        if tbl in low:
                            sql_or_py_tables.add(fname)
        tc = rec.get("tool_counts") or {}
        used_sql = int(tc.get("run_sql", 0) or 0) > 0
        used_py = int(tc.get("run_python", 0) or 0) > 0
        dm_pf = int(tc.get("dm_prefetch_read_file", 0) or 0)
        # Strictly require explicit direct read_file line-range covering 72-98 (NEVER conflate dm_prefetch with verified line range!)
        manual_72_98_covered = any(sl <= 72 and el >= 98 for sl, el in manual_ranges)
        manual_dm_prefetch_only_unverified = (not manual_ranges) and (dm_pf > 0) and ("manual.md" in srr_files)
        all_touched = direct_read_files | sql_or_py_tables
        err_sig = classify_answer_mismatch(
            str(rec.get("extracted_answer") or ""),
            str(rec.get("raw_answer") or ""),
            str(gold.get("gold") or ""),
            str(rec.get("status") or "ok"),
        )
        return {
            "direct_files_read": sorted(direct_read_files),
            "sql_or_py_tables_hint": sorted(sql_or_py_tables),
            "read_manual": "manual.md" in direct_read_files,
            "manual_72_98_covered": manual_72_98_covered,
            "manual_dm_prefetch_only_unverified": manual_dm_prefetch_only_unverified,
            "read_readme": "payments-readme.md" in direct_read_files,
            "direct_read_fees_json": "fees.json" in direct_read_files,
            "direct_read_merchant_data": "merchant_data.json" in direct_read_files,
            "direct_read_acquirer_countries": "acquirer_countries.csv" in direct_read_files,
            "any_hint_fees_json": "fees.json" in all_touched,
            "any_hint_merchant_data": "merchant_data.json" in all_touched,
            "any_hint_acquirer_countries": "acquirer_countries.csv" in all_touched,
            "req_catalog_all_hit": bool(req_catalog_files) and (req_catalog_files <= direct_read_files),
            "used_sql": used_sql,
            "used_python": used_py,
            "used_any_code": used_sql or used_py,
            "dm_prefetch_read_file": dm_pf,
            "hit_turn_limit": rec.get("status") == "hit_turn_limit",
            "stop_bucket": classify_stop_bucket(rec, err_sig),
            "turns": int(rec.get("turns", 0) or 0),
            "offload_events": int(rec.get("offload_events", 0) or 0),
            "restore_calls": int(rec.get("restore_calls", 0) or 0),
            "error_sig": err_sig,
            "extracted_answer": str(rec.get("extracted_answer") or ""),
        }

    base_arm = phase_cfg["baseline_arm"]
    comp_arms = [a for a in phase_cfg["comp_arms"] if a in arm_recs]
    active_arms = [base_arm, *comp_arms]
    per_arm = {a: _inspect_arm(r) for a, r in arm_recs.items()}
    base_info = per_arm[base_arm]
    det_arm = "R2" if "R2" in per_arm else ("C3" if "C3" in per_arm else base_arm)
    det_info = per_arm[det_arm]

    base_rule_and_code = base_info["read_manual"] and base_info["manual_72_98_covered"] and base_info["used_any_code"]
    any_rule_and_code = any(
        per_arm[a]["read_manual"] and per_arm[a]["manual_72_98_covered"] and per_arm[a]["used_any_code"]
        for a in active_arms
    )
    any_catalog_and_code = any(per_arm[a]["req_catalog_all_hit"] and per_arm[a]["used_any_code"] for a in active_arms)

    if any_catalog_and_code:
        any_proxy_st = "catalog_files_and_code_proxy"
    elif any_rule_and_code:
        any_proxy_st = "manual_72_98_and_code_proxy"
    elif any(per_arm[a]["used_any_code"] for a in active_arms):
        any_proxy_st = "code_only_no_manual_72_98"
    else:
        any_proxy_st = "no_manual_no_code"

    return {
        "stratum": "III_dabstep_lake",
        "family": case.get("family", "unknown"),
        "level": case.get("level", "unknown"),
        "req_catalog_files": sorted(req_catalog_files),
        "baseline_proxy_status": (
            "manual_72_98_and_code_proxy" if base_rule_and_code
            else ("manual_other_and_code" if (base_info["read_manual"] and base_info["used_any_code"]) else "code_only_no_manual")
        ),
        "best_comp_arm_proxy_status": any_proxy_st,
        "base_read_manual": base_info["read_manual"],
        "base_manual_72_98": base_info["manual_72_98_covered"],
        "det_read_manual": det_info["read_manual"],
        "det_req_catalog_all_hit": det_info["req_catalog_all_hit"],
        "base_hit_turn_limit": base_info["hit_turn_limit"],
        "base_stop_bucket": base_info["stop_bucket"],
        "base_error_sig": base_info["error_sig"],
        "cross_arm_agreement": _classify_cross_arm_agreement(per_arm, active_arms),
        "per_arm": per_arm,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Offline Tier 2 Class-C root-cause attribution (v3 Codex R2-hardened; strictly read-only by default)"
    )
    parser.add_argument("--base-dir", default="/data/workspace/yanmy/decision_eval_20261208")
    parser.add_argument(
        "--out-dir",
        default="/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/class_c_attribution_20261210",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Explicitly write summary JSON and per-case JSONL to --out-dir (default: pure read-only, zero disk writes).",
    )
    parser.add_argument(
        "--print-full-summary",
        action="store_true",
        help="Print full summary JSON payload to stdout instead of compact status header.",
    )
    args = parser.parse_args()

    base = Path(args.base_dir)
    bench_root = base / "data" / "decision_benchmarks" / "tier2"
    runs_root = base / "runs" / "decision_3proc_v3_20261207_tier2"
    out_dir = Path(args.out_dir)

    bench_data: dict[str, dict[str, Any]] = {}
    for bname in ("dabstep_b2", "docfinqa", "financebench", "finmmdocr"):
        bdir = bench_root / bname
        man = load_json_readonly(bdir / "manifest.json")
        cases = load_jsonl_readonly(bdir / "cases.jsonl", "case_id")
        golds = load_jsonl_readonly(bdir / "golds.jsonl", "case_id")
        vc_path = assert_not_frozen_heldout(bdir / "vision_cache.json")
        vc: dict[str, dict[str, Any]] = {}
        if vc_path.is_file():
            raw_vc = load_json_readonly(vc_path)
            vc = {k: v for k, v in raw_vc.items() if isinstance(v, dict) and v.get("ok", True)}
        bench_data[bname] = {
            "manifest": man,
            "doc_aliases": {str(k): str(v) for k, v in (man.get("doc_id_aliases") or {}).items()},
            "cases": cases,
            "golds": golds,
            "vision_cache": vc,
        }

    fb_sample_case = next(iter(bench_data["financebench"]["cases"].values()))
    fb_doc_paths = {s["source_id"]: Path(s["path"]) for s in fb_sample_case["allowed_sources"]}
    fb_tfidf_index = build_doc_tfidf_index(fb_doc_paths, bench_data["financebench"]["vision_cache"])
    fb_valid_pages = {s["source_id"]: set(range(1, int(s.get("page_count", 0) or 0) + 1)) for s in fb_sample_case["allowed_sources"]}

    fm_stage3a: dict[str, dict[str, dict[str, Any]]] = {
        ga: load_jsonl_readonly(runs_root / "finmmdocr_construct" / f"{ga}_artifacts.jsonl", "doc_id")
        for ga in ("G0", "G1", "G2", "G3", "G4")
    }

    parsed_doc_cache: dict[str, dict[str, Any]] = {}
    single_doc_tfidf_cache: dict[str, dict[str, Any]] = {}

    def get_parsed_doc(path_str: str) -> dict[str, Any]:
        if path_str not in parsed_doc_cache:
            parsed_doc_cache[path_str] = load_json_readonly(path_str)
        return parsed_doc_cache[path_str]

    def get_single_doc_tfidf(sid: str, path_str: str, vc: dict[str, dict[str, Any]]) -> dict[str, Any]:
        if path_str not in single_doc_tfidf_cache:
            single_doc_tfidf_cache[path_str] = build_doc_tfidf_index({sid: Path(path_str)}, vc)
        return single_doc_tfidf_cache[path_str]

    def evaluate_doc_case_explicit(
        bname: str,
        case: dict[str, Any],
        gold: dict[str, Any],
        phase_cfg: dict[str, Any],
        arm_recs: dict[str, dict[str, Any]],
        *,
        run_tfidf_replay: bool = True,
    ) -> dict[str, Any]:
        aliases = bench_data[bname]["doc_aliases"]
        vc = bench_data[bname]["vision_cache"]
        valid_sids = {s["source_id"] for s in case["allowed_sources"]}
        src_path_by_sid = {s["source_id"]: s["path"] for s in case["allowed_sources"]}

        if bname == "financebench":
            gold_pairs = {
                (aliases.get(e["doc_name"], e["doc_name"]), int(e["page"]))
                for e in (gold.get("evidence_pages") or [])
                if isinstance(e, dict) and e.get("page") is not None
            }
            visual_pairs: set[tuple[str, int]] = set()
            valid_pages_map = fb_valid_pages
        else:
            canon_doc = aliases.get(case["doc_id"], case["doc_id"])
            gold_pairs = {(canon_doc, int(p)) for p in (gold.get("evidence_pages") or [])}
            visual_pairs = {
                (canon_doc, int(p))
                for p in ((gold.get("extra") or {}).get("visual_evidence_pages") or [])
            }
            valid_pages_map = {
                canon_doc: set(range(1, int(case["allowed_sources"][0].get("page_count", 0) or 0) + 1))
            }

        doc_rendered_pages: dict[tuple[str, int], tuple[str, int | None]] = {}
        valid_regions_by_page: dict[tuple[str, int], dict[str, set[str]]] = {}
        if bname == "finmmdocr":
            canon_doc = aliases.get(case["doc_id"], case["doc_id"])
            doc_obj = get_parsed_doc(case["allowed_sources"][0]["path"])
            for pg in doc_obj.get("pages") or []:
                pno = int(pg.get("page", 0))
                ft, choff, vtids, vcids = render_page_full_and_chart_offset(pg, canon_doc, vc)
                doc_rendered_pages[(canon_doc, pno)] = (ft, choff)
                valid_regions_by_page[(canon_doc, pno)] = {"tables": vtids, "charts": vcids}
        else:
            for sid in {d for d, _ in gold_pairs}:
                if sid in src_path_by_sid:
                    doc_obj = get_parsed_doc(src_path_by_sid[sid])
                    for pg in doc_obj.get("pages") or []:
                        pno = int(pg.get("page", 0))
                        ft, choff, vtids, vcids = render_page_full_and_chart_offset(pg, sid, vc)
                        doc_rendered_pages[(sid, pno)] = (ft, choff)
                        valid_regions_by_page[(sid, pno)] = {"tables": vtids, "charts": vcids}

        def _inspect_arm(arm_name: str, rec: dict[str, Any]) -> dict[str, Any]:
            acc = parse_doc_trace_access(
                rec,
                valid_sids,
                aliases,
                valid_pages_by_sid=valid_pages_map,
                valid_regions_by_page=valid_regions_by_page,
            )
            sp = acc["strict_pages"]
            oe = acc["opened_exact"]
            vchart_reg = acc["valid_chart_regions_exact"]
            achart_reg = acc["ambig_chart_regions_truncated"]
            oa = acc["opened_ambig"]

            if not gold_pairs:
                strict_st = opened_st = "no_gold_evidence_label"
                adj1_hit = wrong_doc_only = ambig_could_hit = False
            else:
                strict_st = "all_gold_pages" if gold_pairs <= sp else ("partial_gold_pages" if gold_pairs & sp else "none_gold_pages")
                opened_st = "all_gold_pages" if gold_pairs <= oe else ("partial_gold_pages" if gold_pairs & oe else "none_gold_pages")
                adj_set = {(d, p + delta) for d, p in gold_pairs for delta in (-1, 1)}
                adj1_hit = bool(adj_set & oe)
                gold_docs = {d for d, _ in gold_pairs}
                opened_docs = {d for d, _ in oe}
                wrong_doc_only = bool(opened_docs) and not bool(gold_docs & opened_docs)
                ambig_could_hit = any((msid, pg) in gold_pairs for _, pg, mlist in oa for msid in mlist)

            # Strict visual/chart visibility check:
            # - Only EOF-complete `source_refs_read` OR validated CHART region_id (NEVER table region_id or invalid region_id)
            #   OR verified non-OOB `read_page` window fully covering [ch_off, len(ft)) counts as confirmed visible!
            vis_status = "not_visual"
            if visual_pairs:
                if not (visual_pairs & oe):
                    vis_status = "visual_page_not_opened"
                else:
                    per_vp: list[str] = []
                    for vp in sorted(visual_pairs):
                        if vp not in oe:
                            per_vp.append("not_opened")
                            continue
                        if vp in sp or vp in vchart_reg:
                            per_vp.append("confirmed_visible")
                            continue
                        ft, ch_off = doc_rendered_pages.get(vp, ("", None))
                        ft_len = len(ft)
                        calls_vp = [c for c in acc["page_read_calls"] if (c["source_id"], c["page"]) == vp]
                        if ch_off is None:
                            # Page has no [CHART ...] block; still require verified read_page (never credit table-only read_region)
                            if any((not c["window_unverifiable"]) and 0 <= c["start_char"] < ft_len for c in calls_vp):
                                per_vp.append("confirmed_visible")
                            else:
                                per_vp.append("unverifiable_trace_truncation")
                            continue
                        if any(
                            (not c["window_unverifiable"])
                            and 0 <= c["start_char"] < ft_len
                            and c["start_char"] <= ch_off
                            and (c["start_char"] + c["max_chars"]) >= ft_len
                            for c in calls_vp
                        ):
                            per_vp.append("confirmed_visible")
                        elif vp in achart_reg or any(c["window_unverifiable"] for c in calls_vp):
                            per_vp.append("unverifiable_trace_truncation")
                        else:
                            per_vp.append("confirmed_chart_truncated")
                    if all(x == "confirmed_visible" for x in per_vp):
                        vis_status = "visual_chart_confirmed_visible"
                    elif any(x == "confirmed_chart_truncated" for x in per_vp):
                        vis_status = "visual_page_opened_chart_confirmed_truncated"
                    elif any(x == "unverifiable_trace_truncation" for x in per_vp):
                        vis_status = "visual_visibility_unverifiable_trace_truncation"
                    else:
                        vis_status = "visual_partial_pages_opened"

            # TF-IDF replay separating strictly confirmed window/query vs assumed-default top_k vs top-15 headroom
            agent_confirmed_window_hit = False
            agent_assumed_topk_hit = False
            agent_top15_hit = False
            has_confirmed_untrunc_query = any(sq["topk_known"] and (not sq["truncated"]) for sq in acc["search_queries"])
            if run_tfidf_replay and gold_pairs and acc["search_queries"]:
                idx_ref = (
                    fb_tfidf_index
                    if bname == "financebench"
                    else get_single_doc_tfidf(aliases.get(case["doc_id"], case["doc_id"]), case["allowed_sources"][0]["path"], vc)
                )
                for sq in acc["search_queries"]:
                    if not sq["query"]:
                        continue
                    hits = replay_search_text(idx_ref, sq["query"], source_id=sq["source_id"], top_k=15)
                    if sq["topk_known"] and (not sq["truncated"]) and any(h in gold_pairs for h in hits[: sq["top_k"]]):
                        agent_confirmed_window_hit = True
                    if any(h in gold_pairs for h in hits[: sq["top_k"]]):
                        agent_assumed_topk_hit = True
                    if any(h in gold_pairs for h in hits[:15]):
                        agent_top15_hit = True

            err_sig = classify_answer_mismatch(
                str(rec.get("extracted_answer") or ""),
                str(rec.get("raw_answer") or ""),
                str(gold.get("gold") or ""),
                str(rec.get("status") or "ok"),
                bool(gold.get("unanswerable", False)),
            )
            return {
                "strict_status": strict_st,
                "opened_status": opened_st,
                "adj1_hit": adj1_hit,
                "wrong_doc_only": wrong_doc_only,
                "ambig_could_hit": ambig_could_hit,
                "visual_status": vis_status,
                "has_confirmed_untrunc_search_query": has_confirmed_untrunc_query,
                "agent_search_confirmed_window_hit": agent_confirmed_window_hit,
                "agent_search_assumed_default_topk_hit": agent_assumed_topk_hit,
                "agent_search_top15_headroom_hit": agent_top15_hit,
                "opened_pages_count": len(oe),
                "strict_pages_count": len(sp),
                "invalid_region_calls": acc["invalid_region_calls"],
                "invalid_page_oob_calls": acc["invalid_page_oob_calls"],
                "python_doc_io_prefix_hint": acc["python_doc_io_prefix_hint"],
                "dm_prefetch_read_page": acc["dm_prefetch_read_page"],
                "dm_prefetch_read_region": acc["dm_prefetch_read_region"],
                "malformed_page_calls": acc["malformed_page_calls"],
                "truncated_page_arg_calls": acc["truncated_page_arg_calls"],
                "used_read_page": acc["used_read_page"],
                "used_search_text": acc["used_search_text"],
                "used_run_python": acc["used_run_python"],
                "hit_turn_limit": rec.get("status") == "hit_turn_limit",
                "stop_bucket": classify_stop_bucket(rec, err_sig),
                "turns": int(rec.get("turns", 0) or 0),
                "error_sig": err_sig,
                "extracted_answer": str(rec.get("extracted_answer") or ""),
                "opened_pages_sample": sorted(f"{d}:p{p}" for d, p in oe)[:10],
            }

        base_arm = phase_cfg["baseline_arm"]
        comp_arms = [a for a in phase_cfg["comp_arms"] if a in arm_recs]
        active_arms = [base_arm, *comp_arms]
        per_arm = {a: _inspect_arm(a, r) for a, r in arm_recs.items()}

        q_hit_top5 = q_hit_top15 = False
        if run_tfidf_replay and gold_pairs:
            idx_ref = (
                fb_tfidf_index
                if bname == "financebench"
                else get_single_doc_tfidf(aliases.get(case["doc_id"], case["doc_id"]), case["allowed_sources"][0]["path"], vc)
            )
            q_hits = replay_search_text(idx_ref, case["question"], top_k=15)
            q_hit_top5 = any(h in gold_pairs for h in q_hits[:5])
            q_hit_top15 = any(h in gold_pairs for h in q_hits[:15])

        def _rank_st(st: str) -> int:
            return {"all_gold_pages": 3, "partial_gold_pages": 2, "none_gold_pages": 1, "no_gold_evidence_label": 0}.get(st, 0)

        best_opened_comp = max((per_arm[a]["opened_status"] for a in active_arms), key=_rank_st)
        best_strict_comp = max((per_arm[a]["strict_status"] for a in active_arms), key=_rank_st)

        stage3a_info: dict[str, Any] = {}
        if phase_cfg["phase_dir"] == "finmmdocr_construct" and gold_pairs:
            canon_doc = aliases.get(case["doc_id"], case["doc_id"])
            for ga in ("G0", "G1", "G2", "G3", "G4"):
                art = fm_stage3a[ga].get(canon_doc)
                if not art:
                    continue
                read_s = set()
                for ref in art.get("pages_read") or []:
                    m = re.match(r"^(.+):p(\d+)$", str(ref))
                    if m:
                        read_s.add((aliases.get(m.group(1), m.group(1)), int(m.group(2))))
                card_s = set()
                for c_obj in art.get("cards") or []:
                    if c_obj.get("probe") == "pass" and c_obj.get("status") in ("verified", "revision", "different_definition", "same_scope_conflict"):
                        for ref in c_obj.get("source_refs") or []:
                            m = re.match(r"^(.+):p(\d+)$", str(ref))
                            if m:
                                card_s.add((aliases.get(m.group(1), m.group(1)), int(m.group(2))))
                stage3a_info[ga] = {
                    "stage3a_pages_hit_any": bool(gold_pairs & read_s),
                    "stage3a_pages_hit_all": bool(gold_pairs <= read_s),
                    "verified_cards_hit_any": bool(gold_pairs & card_s),
                    "verified_cards_hit_all": bool(gold_pairs <= card_s),
                }

        return {
            "stratum": "I_explicit_evidence",
            "modality_bucket": case.get("modality_bucket", "unknown"),
            "gold_evidence_pages": sorted(f"{d}:p{p}" for d, p in gold_pairs),
            "gold_evidence_count": len(gold_pairs),
            "visual_evidence_pages": sorted(f"{d}:p{p}" for d, p in visual_pairs),
            "baseline_strict_status": per_arm[base_arm]["strict_status"],
            "baseline_opened_status": per_arm[base_arm]["opened_status"],
            "best_comp_arm_strict_status": best_strict_comp,
            "best_comp_arm_opened_status": best_opened_comp,
            "baseline_visual_status": per_arm[base_arm]["visual_status"],
            "raw_question_tfidf_hit_top5": q_hit_top5,
            "raw_question_tfidf_hit_top15": q_hit_top15,
            "base_error_sig": per_arm[base_arm]["error_sig"],
            "base_hit_turn_limit": per_arm[base_arm]["hit_turn_limit"],
            "base_stop_bucket": per_arm[base_arm]["stop_bucket"],
            "cross_arm_agreement": _classify_cross_arm_agreement(per_arm, active_arms),
            "stage3a_coverage": stage3a_info,
            "per_arm": per_arm,
        }

    def evaluate_docfinqa_case(
        case: dict[str, Any],
        gold: dict[str, Any],
        phase_cfg: dict[str, Any],
        arm_recs: dict[str, dict[str, Any]],
        *,
        run_tfidf_replay: bool = True,
    ) -> dict[str, Any]:
        sid = case["allowed_sources"][0]["source_id"]
        doc_path = case["allowed_sources"][0]["path"]
        doc_obj = get_parsed_doc(doc_path)
        valid_sids = {sid}
        valid_pages_map = {sid: set(range(1, int(case["allowed_sources"][0].get("page_count", 0) or 0) + 1))}
        prog = gold.get("reference_program")
        prog_nums = extract_program_numbers(prog)

        pg_num_hits: dict[int, set[str]] = {}
        num_doc_freq: Counter = Counter()
        if prog_nums:
            for pg in doc_obj.get("pages") or []:
                pno = int(pg.get("page", 0))
                txt = str(pg.get("text") or "")
                matched = {n for n in prog_nums if text_contains_number(txt, n)}
                if matched:
                    pg_num_hits[pno] = matched
                    for n in matched:
                        num_doc_freq[n] += 1

        loc_quality = "no_ref_program"
        target_pages: set[int] = set()
        strict_sharp_eligible = False
        low_collision_nums = [n for n in prog_nums if 0 < num_doc_freq[n] <= 10]
        if prog:
            if not prog_nums:
                loc_quality = "program_only_trivial_nums"
            elif not pg_num_hits:
                loc_quality = "program_nums_not_found_in_doc"
            else:
                max_single = max(len(m) for m in pg_num_hits.values())
                best_p = {p for p, m in pg_num_hits.items() if len(m) == max_single}
                best_cov = max_single
                if max_single < len(prog_nums):
                    pair_best_cov = max_single
                    pair_p: set[int] = set()
                    for p in sorted(pg_num_hits.keys()):
                        u = pg_num_hits[p] | pg_num_hits.get(p + 1, set())
                        if len(u) > pair_best_cov:
                            pair_best_cov = len(u)
                            pair_p = {p, p + 1}
                        elif len(u) == pair_best_cov and pair_best_cov > max_single:
                            pair_p |= {p, p + 1}
                    if pair_best_cov > max_single:
                        best_cov = pair_best_cov
                        best_p = pair_p
                target_pages = best_p
                if best_cov == len(prog_nums):
                    loc_quality = "localized_full_sharp_le6" if len(best_p) <= 6 else "localized_full_broad_gt6"
                    # Strict zero-collision tier: ALL prog nums found, <=6 target pages, AND at least one rare (df<=10) num (and all nums df<=10)
                    if len(best_p) <= 6 and len(low_collision_nums) == len(prog_nums):
                        strict_sharp_eligible = True
                else:
                    loc_quality = "localized_partial_nums_only"

        q_hit_top5 = q_hit_top15 = False
        if run_tfidf_replay and target_pages:
            idx_ref = get_single_doc_tfidf(sid, doc_path, {})
            q_hits = [p for _, p in replay_search_text(idx_ref, case["question"], top_k=15)]
            q_hit_top5 = bool(set(q_hits[:5]) & target_pages)
            q_hit_top15 = bool(set(q_hits[:15]) & target_pages)

        def _inspect_arm(arm_name: str, rec: dict[str, Any]) -> dict[str, Any]:
            acc = parse_doc_trace_access(rec, valid_sids, {}, valid_pages_by_sid=valid_pages_map)
            oe_pages = {p for _, p in acc["opened_exact"]}
            sp_pages = {p for _, p in acc["strict_pages"]}

            if not prog:
                ev_st = "unlocalized_no_ref_program"
            elif not prog_nums or not pg_num_hits:
                ev_st = "unlocalized_no_doc_match"
            else:
                opened_nums: set[str] = set()
                for p in oe_pages:
                    opened_nums |= pg_num_hits.get(p, set())
                if len(opened_nums) == len(prog_nums):
                    ev_st = "all_prog_operands_reached"
                elif len(opened_nums) > 0:
                    ev_st = "partial_prog_operands_reached"
                else:
                    ev_st = "zero_prog_operands_reached"

            agent_confirmed_window_hit = False
            agent_assumed_topk_hit = False
            agent_top15 = False
            has_confirmed_untrunc_query = any(sq["topk_known"] and (not sq["truncated"]) for sq in acc["search_queries"])
            if run_tfidf_replay and target_pages and acc["search_queries"]:
                idx_ref = get_single_doc_tfidf(sid, doc_path, {})
                for sq in acc["search_queries"]:
                    if not sq["query"]:
                        continue
                    hits = [p for _, p in replay_search_text(idx_ref, sq["query"], top_k=15)]
                    if sq["topk_known"] and (not sq["truncated"]) and (set(hits[: sq["top_k"]]) & target_pages):
                        agent_confirmed_window_hit = True
                    if set(hits[: sq["top_k"]]) & target_pages:
                        agent_assumed_topk_hit = True
                    if set(hits[:15]) & target_pages:
                        agent_top15 = True

            err_sig = classify_answer_mismatch(
                str(rec.get("extracted_answer") or ""),
                str(rec.get("raw_answer") or ""),
                str(gold.get("gold") or ""),
                str(rec.get("status") or "ok"),
            )
            return {
                "operand_status": ev_st,
                "strict_pages_count": len(sp_pages),
                "opened_pages_count": len(oe_pages),
                "hit_target_page": bool(oe_pages & target_pages),
                "has_confirmed_untrunc_search_query": has_confirmed_untrunc_query,
                "agent_search_confirmed_window_hit": agent_confirmed_window_hit,
                "agent_search_assumed_default_topk_hit": agent_assumed_topk_hit,
                "agent_search_top15_headroom_hit": agent_top15,
                "python_doc_io_prefix_hint": acc["python_doc_io_prefix_hint"],
                "dm_prefetch_read_page": acc["dm_prefetch_read_page"],
                "malformed_page_calls": acc["malformed_page_calls"],
                "used_run_python": acc["used_run_python"],
                "hit_turn_limit": rec.get("status") == "hit_turn_limit",
                "stop_bucket": classify_stop_bucket(rec, err_sig),
                "offload_events": int(rec.get("offload_events", 0) or 0),
                "restore_calls": int(rec.get("restore_calls", 0) or 0),
                "error_sig": err_sig,
                "extracted_answer": str(rec.get("extracted_answer") or ""),
            }

        base_arm = phase_cfg["baseline_arm"]
        comp_arms = [a for a in phase_cfg["comp_arms"] if a in arm_recs]
        active_arms = [base_arm, *comp_arms]
        per_arm = {a: _inspect_arm(a, r) for a, r in arm_recs.items()}

        def _rank_op(st: str) -> int:
            return {"all_prog_operands_reached": 3, "partial_prog_operands_reached": 2, "zero_prog_operands_reached": 1}.get(st, 0)

        best_op_comp = max((per_arm[a]["operand_status"] for a in active_arms), key=_rank_op)
        return {
            "stratum": "II_docfinqa_program",
            "page_count": int(case["allowed_sources"][0].get("page_count", 0) or 0),
            "has_ref_program": bool(prog),
            "localization_quality": loc_quality,
            "strict_sharp_eligible": strict_sharp_eligible,
            "max_operand_doc_freq": max(num_doc_freq.values()) if num_doc_freq else 0,
            "prog_nums_count": len(prog_nums),
            "target_pages_count": len(target_pages),
            "baseline_operand_status": per_arm[base_arm]["operand_status"],
            "best_comp_arm_operand_status": best_op_comp,
            "raw_question_tfidf_hit_top5": q_hit_top5,
            "raw_question_tfidf_hit_top15": q_hit_top15,
            "base_error_sig": per_arm[base_arm]["error_sig"],
            "base_hit_turn_limit": per_arm[base_arm]["hit_turn_limit"],
            "base_stop_bucket": per_arm[base_arm]["stop_bucket"],
            "cross_arm_agreement": _classify_cross_arm_agreement(per_arm, active_arms),
            "per_arm": per_arm,
        }

    # -----------------------------------------------------------------------
    # Main Loop Across All 7 Phases
    # -----------------------------------------------------------------------
    all_c_records: list[dict[str, Any]] = []
    phase_summaries: dict[str, Any] = {}
    calibration_summaries: dict[str, Any] = {}
    loaded_phases_cache: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}

    for pcfg in PHASES:
        pname = pcfg["phase_dir"]
        bname = pcfg["benchmark"]
        base_arm = pcfg["baseline_arm"]
        comp_arms = pcfg["comp_arms"]
        extra_arms = pcfg["extra_arms"]

        by_arm, summ, valid_common = load_phase_records(runs_root, pcfg)
        loaded_phases_cache[pname] = by_arm
        qa_summ = summ.get("downstream_qa", summ) if "downstream_qa" in summ else summ
        fb = qa_summ["failure_solvability_breakdown"]

        base_map = by_arm[base_arm]
        bf_ids = [cid for cid in valid_common if not base_map[cid].get("correct")]
        c_ids = [cid for cid in bf_ids if not any(by_arm[a][cid].get("correct") for a in comp_arms)]

        assert len(valid_common) == int(fb["evaluated_common_n"]), f"{pname} valid_common mismatch"
        assert len(bf_ids) == int(fb["baseline_failures_in_common"]), f"{pname} bf mismatch"
        assert len(c_ids) == int(fb["n_C_or_unknown_still_failed"]), f"{pname} Class-C mismatch"

        cases = bench_data[bname]["cases"]
        golds = bench_data[bname]["golds"]

        phase_c_recs: list[dict[str, Any]] = []
        extra_audit: dict[str, Counter] = {ea: Counter() for ea in extra_arms}

        for cid in c_ids:
            arm_recs = {a: by_arm[a][cid] for a in [base_arm, *comp_arms, *extra_arms] if cid in by_arm[a]}
            rescued_by: list[str] = []
            all_extra_valid_auto_failed = True
            for ea in extra_arms:
                if ea not in arm_recs:
                    extra_audit[ea]["missing"] += 1
                    all_extra_valid_auto_failed = False
                    continue
                erec = arm_recs[ea]
                if str(erec.get("status", "ok")) in _INFRA_FAIL_STATUSES:
                    extra_audit[ea]["infra_error"] += 1
                    all_extra_valid_auto_failed = False
                elif _record_dm_all_failed(erec, ea) or bool(erec.get("upstream_dm_all_failed", False)):
                    extra_audit[ea]["dm_all_failed"] += 1
                    all_extra_valid_auto_failed = False
                elif bool(erec.get("needs_blind_audit")):
                    extra_audit[ea]["needs_blind_audit"] += 1
                    all_extra_valid_auto_failed = False
                elif erec.get("correct"):
                    extra_audit[ea]["valid_auto_rescued"] += 1
                    rescued_by.append(ea)
                    all_extra_valid_auto_failed = False
                else:
                    extra_audit[ea]["valid_auto_failed"] += 1

            if pcfg["stratum"] == "I_explicit_evidence":
                diag = evaluate_doc_case_explicit(bname, cases[cid], golds[cid], pcfg, arm_recs)
            elif pcfg["stratum"] == "II_docfinqa_program":
                diag = evaluate_docfinqa_case(cases[cid], golds[cid], pcfg, arm_recs)
            else:
                diag = analyze_dabstep_case(cases[cid], golds[cid], pcfg, arm_recs)

            row = {
                "phase": pname,
                "benchmark": bname,
                "process": pcfg["process"],
                "case_id": cid,
                "doc_id": cases[cid].get("doc_id", ""),
                "gold": golds[cid].get("gold", ""),
                "rescued_by_extra_arm": rescued_by,
                "all_extra_arms_valid_auto_failed": all_extra_valid_auto_failed,
                **diag,
            }
            phase_c_recs.append(row)
            all_c_records.append(row)

        def _avg_tool_counts(cids: list[str]) -> dict[str, float]:
            tot = Counter()
            for xcid in cids:
                for k, v in (base_map[xcid].get("tool_counts") or {}).items():
                    tot[k] += int(v or 0)
            return {k: round(v / max(1, len(cids)), 2) for k, v in sorted(tot.items())}

        tl_cids = [r["case_id"] for r in phase_c_recs if r["base_hit_turn_limit"]]
        non_tl_cids = [r["case_id"] for r in phase_c_recs if not r["base_hit_turn_limit"]]
        stop_dist = dict(Counter(r["base_stop_bucket"] for r in phase_c_recs))
        assert sum(stop_dist.values()) == len(phase_c_recs)
        assert stop_dist.get("hit_tl_tool_call_leak", 0) + stop_dist.get("hit_tl_non_leak", 0) == len(tl_cids)
        assert stop_dist.get("normal_stop_wrong", 0) == len(non_tl_cids)

        normal_stop_recs = [r for r in phase_c_recs if r["base_stop_bucket"] == "normal_stop_wrong"]
        ps: dict[str, Any] = {
            "benchmark": bname,
            "process": pcfg["process"],
            "stratum": pcfg["stratum"],
            "evaluated_common_n": len(valid_common),
            "baseline_failures_in_common": len(bf_ids),
            "class_c_n": len(c_ids),
            "extra_arm_audit": {ea: dict(cnt) for ea, cnt in extra_audit.items()},
            "all_extra_arms_valid_auto_failed_n": sum(1 for r in phase_c_recs if r["all_extra_arms_valid_auto_failed"]),
            "base_stop_bucket_dist": stop_dist,
            "base_hit_turn_limit": len(tl_cids),
            "normal_stop_error_sig_dist": dict(Counter(r["base_error_sig"] for r in normal_stop_recs)),
            "cross_arm_agreement_dist": dict(Counter(r["cross_arm_agreement"] for r in phase_c_recs)),
            "base_error_sig_dist": dict(Counter(r["base_error_sig"] for r in phase_c_recs)),
            "base_avg_tools_hit_tl": _avg_tool_counts(tl_cids),
            "base_avg_tools_non_tl": _avg_tool_counts(non_tl_cids),
        }

        if pcfg["stratum"] == "I_explicit_evidence":
            ps["baseline_strict_dist"] = dict(Counter(r["baseline_strict_status"] for r in phase_c_recs))
            ps["baseline_opened_dist"] = dict(Counter(r["baseline_opened_status"] for r in phase_c_recs))
            ps["best_comp_arm_strict_dist"] = dict(Counter(r["best_comp_arm_strict_status"] for r in phase_c_recs))
            ps["best_comp_arm_opened_dist"] = dict(Counter(r["best_comp_arm_opened_status"] for r in phase_c_recs))
            ps["baseline_visual_dist"] = dict(Counter(r["baseline_visual_status"] for r in phase_c_recs))
            ps["modality_x_base_opened"] = {
                bk: dict(Counter(r["baseline_opened_status"] for r in phase_c_recs if r["modality_bucket"] == bk))
                for bk in sorted({r["modality_bucket"] for r in phase_c_recs})
            }
            # Exact cross-tab of baseline_opened_status x stop_bucket + normal_stop error sigs + python IO!
            ps["base_opened_x_stop_and_io"] = {}
            for st in ("all_gold_pages", "partial_gold_pages", "none_gold_pages"):
                grp = [r for r in phase_c_recs if r["baseline_opened_status"] == st]
                if not grp:
                    continue
                norm_g = [r for r in grp if r["base_stop_bucket"] == "normal_stop_wrong"]
                ps["base_opened_x_stop_and_io"][st] = {
                    "n": len(grp),
                    "avg_gold_pages": round(sum(r["gold_evidence_count"] for r in grp) / len(grp), 2),
                    "stop_bucket_dist": dict(Counter(r["base_stop_bucket"] for r in grp)),
                    "normal_stop_error_sigs": dict(Counter(r["base_error_sig"] for r in norm_g)),
                    "python_doc_io_prefix_hint": sum(1 for r in grp if r["per_arm"][base_arm]["python_doc_io_prefix_hint"]),
                    "invalid_region_calls_cases": sum(1 for r in grp if r["per_arm"][base_arm]["invalid_region_calls"] > 0),
                }
            none_recs = [r for r in phase_c_recs if r["baseline_opened_status"] == "none_gold_pages"]
            ps["base_none_subdiag"] = {
                "n": len(none_recs),
                "adj1_hit": sum(1 for r in none_recs if r["per_arm"][base_arm]["adj1_hit"]),
                "wrong_doc_only": sum(1 for r in none_recs if r["per_arm"][base_arm]["wrong_doc_only"]),
                "ambig_prefix_could_hit": sum(1 for r in none_recs if r["per_arm"][base_arm]["ambig_could_hit"]),
                "truncated_page_arg_calls": sum(1 for r in none_recs if r["per_arm"][base_arm]["truncated_page_arg_calls"] > 0),
                "python_doc_io_prefix_hint": sum(1 for r in none_recs if r["per_arm"][base_arm]["python_doc_io_prefix_hint"]),
                "raw_q_tfidf_top5": sum(1 for r in none_recs if r["raw_question_tfidf_hit_top5"]),
                "raw_q_tfidf_top15": sum(1 for r in none_recs if r["raw_question_tfidf_hit_top15"]),
                "agent_has_confirmed_untrunc_query": sum(1 for r in none_recs if r["per_arm"][base_arm]["has_confirmed_untrunc_search_query"]),
                "agent_confirmed_window_hit": sum(1 for r in none_recs if r["per_arm"][base_arm]["agent_search_confirmed_window_hit"]),
                "agent_assumed_default_topk_hit": sum(1 for r in none_recs if r["per_arm"][base_arm]["agent_search_assumed_default_topk_hit"]),
                "agent_top15_headroom_hit": sum(1 for r in none_recs if r["per_arm"][base_arm]["agent_search_top15_headroom_hit"]),
            }
            ps["dm_prefetch_observability"] = {
                a: {
                    "has_dm_prefetch": sum(1 for r in phase_c_recs if r["per_arm"][a]["dm_prefetch_read_page"] > 0),
                    "empty_srr": sum(1 for r in phase_c_recs if r["per_arm"][a]["strict_pages_count"] == 0),
                }
                for a in [base_arm, *comp_arms]
            }
            if pname == "finmmdocr_construct":
                s3_cov = {}
                for ga in ("G0", "G1", "G2", "G3", "G4"):
                    items = [r["stage3a_coverage"].get(ga) for r in phase_c_recs if ga in r["stage3a_coverage"]]
                    if items:
                        s3_cov[ga] = {
                            "n": len(items),
                            "stage3a_pages_hit_any": sum(1 for x in items if x["stage3a_pages_hit_any"]),
                            "verified_cards_hit_any": sum(1 for x in items if x["verified_cards_hit_any"]),
                        }
                ps["stage3a_gold_coverage"] = s3_cov

        elif pcfg["stratum"] == "II_docfinqa_program":
            ps["mean_page_count_class_c"] = round(sum(r["page_count"] for r in phase_c_recs) / len(phase_c_recs), 1)
            no_prog_recs = [r for r in phase_c_recs if not r["has_ref_program"]]
            has_prog_recs = [r for r in phase_c_recs if r["has_ref_program"]]
            ps["selection_bias_no_prog_vs_has_prog"] = {
                "no_prog": {
                    "n": len(no_prog_recs),
                    "mean_pages": round(sum(r["page_count"] for r in no_prog_recs) / max(1, len(no_prog_recs)), 1),
                    "hit_turn_limit": sum(1 for r in no_prog_recs if r["base_hit_turn_limit"]),
                    "used_run_python": sum(1 for r in no_prog_recs if r["per_arm"][base_arm]["used_run_python"]),
                },
                "has_prog": {
                    "n": len(has_prog_recs),
                    "mean_pages": round(sum(r["page_count"] for r in has_prog_recs) / max(1, len(has_prog_recs)), 1),
                    "hit_turn_limit": sum(1 for r in has_prog_recs if r["base_hit_turn_limit"]),
                    "used_run_python": sum(1 for r in has_prog_recs if r["per_arm"][base_arm]["used_run_python"]),
                },
            }
            ps["localization_quality_dist"] = dict(Counter(r["localization_quality"] for r in phase_c_recs))
            ps["baseline_operand_dist"] = dict(Counter(r["baseline_operand_status"] for r in phase_c_recs))
            ps["best_comp_arm_operand_dist"] = dict(Counter(r["best_comp_arm_operand_status"] for r in phase_c_recs))
            strict_recs = [r for r in phase_c_recs if r["strict_sharp_eligible"]]
            ps["strict_zero_collision_sensitivity"] = {
                "eligible_n": len(strict_recs),
                "baseline_operand_dist": dict(Counter(r["baseline_operand_status"] for r in strict_recs)),
                "best_comp_arm_operand_dist": dict(Counter(r["best_comp_arm_operand_status"] for r in strict_recs)),
            }
            loc_recs = [r for r in phase_c_recs if not r["baseline_operand_status"].startswith("unlocalized")]
            zero_recs = [r for r in loc_recs if r["baseline_operand_status"] == "zero_prog_operands_reached"]
            ps["localized_subdiag"] = {
                "localized_n": len(loc_recs),
                "full_matched_only_n": sum(1 for r in loc_recs if r["localization_quality"] in ("localized_full_sharp_le6", "localized_full_broad_gt6")),
                "partial_matched_only_n": sum(1 for r in loc_recs if r["localization_quality"] == "localized_partial_nums_only"),
                "zero_reached_n": len(zero_recs),
                "zero_raw_q_tfidf_top5": sum(1 for r in zero_recs if r["raw_question_tfidf_hit_top5"]),
                "zero_raw_q_tfidf_top15": sum(1 for r in zero_recs if r["raw_question_tfidf_hit_top15"]),
                "zero_has_confirmed_untrunc_query": sum(1 for r in zero_recs if r["per_arm"][base_arm]["has_confirmed_untrunc_search_query"]),
                "zero_agent_confirmed_window_hit": sum(1 for r in zero_recs if r["per_arm"][base_arm]["agent_search_confirmed_window_hit"]),
                "zero_agent_assumed_default_topk_hit": sum(1 for r in zero_recs if r["per_arm"][base_arm]["agent_search_assumed_default_topk_hit"]),
                "zero_agent_top15_headroom_hit": sum(1 for r in zero_recs if r["per_arm"][base_arm]["agent_search_top15_headroom_hit"]),
            }
            ps["base_operand_x_stop"] = {
                st: {
                    "n": sum(1 for r in phase_c_recs if r["baseline_operand_status"] == st),
                    "stop_bucket_dist": dict(Counter(r["base_stop_bucket"] for r in phase_c_recs if r["baseline_operand_status"] == st)),
                    "used_run_python": sum(1 for r in phase_c_recs if r["baseline_operand_status"] == st and r["per_arm"][base_arm]["used_run_python"]),
                }
                for st in sorted({r["baseline_operand_status"] for r in phase_c_recs})
            }

        else:  # DABstep
            ps["family_dist"] = dict(Counter(r["family"] for r in phase_c_recs))
            ps["level_dist"] = dict(Counter(r["level"] for r in phase_c_recs))
            ps["baseline_proxy_dist"] = dict(Counter(r["baseline_proxy_status"] for r in phase_c_recs))
            ps["best_comp_arm_proxy_dist"] = dict(Counter(r["best_comp_arm_proxy_status"] for r in phase_c_recs))
            ps["per_arm_summary"] = {
                a: {
                    "read_manual": sum(1 for r in phase_c_recs if a in r["per_arm"] and r["per_arm"][a]["read_manual"]),
                    "manual_72_98_covered": sum(1 for r in phase_c_recs if a in r["per_arm"] and r["per_arm"][a]["manual_72_98_covered"]),
                    "manual_dm_prefetch_only_unverified": sum(1 for r in phase_c_recs if a in r["per_arm"] and r["per_arm"][a]["manual_dm_prefetch_only_unverified"]),
                    "read_readme": sum(1 for r in phase_c_recs if a in r["per_arm"] and r["per_arm"][a]["read_readme"]),
                    "direct_read_fees_json": sum(1 for r in phase_c_recs if a in r["per_arm"] and r["per_arm"][a]["direct_read_fees_json"]),
                    "direct_read_merchant_data": sum(1 for r in phase_c_recs if a in r["per_arm"] and r["per_arm"][a]["direct_read_merchant_data"]),
                    "direct_read_acquirer_countries": sum(1 for r in phase_c_recs if a in r["per_arm"] and r["per_arm"][a]["direct_read_acquirer_countries"]),
                    "any_hint_fees_json": sum(1 for r in phase_c_recs if a in r["per_arm"] and r["per_arm"][a]["any_hint_fees_json"]),
                    "any_hint_merchant_data": sum(1 for r in phase_c_recs if a in r["per_arm"] and r["per_arm"][a]["any_hint_merchant_data"]),
                    "any_hint_acquirer_countries": sum(1 for r in phase_c_recs if a in r["per_arm"] and r["per_arm"][a]["any_hint_acquirer_countries"]),
                    "req_catalog_all_hit": sum(1 for r in phase_c_recs if a in r["per_arm"] and r["per_arm"][a]["req_catalog_all_hit"]),
                    "used_any_code": sum(1 for r in phase_c_recs if a in r["per_arm"] and r["per_arm"][a]["used_any_code"]),
                    "hit_turn_limit": sum(1 for r in phase_c_recs if a in r["per_arm"] and r["per_arm"][a]["hit_turn_limit"]),
                }
                for a in [base_arm, *comp_arms]
            }

        phase_summaries[pname] = ps

        # Calibration on ALL baseline auto-scored non-infra records
        cal_counts: dict[str, Counter] = {"CORRECT": Counter(), "WRONG_ALL_FULLSET": Counter()}
        for cid, rec in sorted(base_map.items()):
            if rec.get("needs_blind_audit") or str(rec.get("status", "ok")) in _INFRA_FAIL_STATUSES:
                continue
            bucket = "CORRECT" if rec.get("correct") else "WRONG_ALL_FULLSET"
            cal_counts[bucket]["total"] += 1
            if pcfg["stratum"] == "I_explicit_evidence":
                d1 = evaluate_doc_case_explicit(bname, cases[cid], golds[cid], pcfg, {base_arm: rec}, run_tfidf_replay=False)
                cal_counts[bucket][f"strict:{d1['baseline_strict_status']}"] += 1
                cal_counts[bucket][f"opened:{d1['baseline_opened_status']}"] += 1
                if bname == "financebench" and bucket == "CORRECT" and d1["baseline_opened_status"] == "none_gold_pages":
                    cal_counts[bucket]["correct_none_used_python" if d1["per_arm"][base_arm]["used_run_python"] else "correct_none_no_python"] += 1
            elif pcfg["stratum"] == "II_docfinqa_program":
                d1 = evaluate_docfinqa_case(cases[cid], golds[cid], pcfg, {base_arm: rec}, run_tfidf_replay=False)
                cal_counts[bucket][f"op:{d1['baseline_operand_status']}"] += 1
                if d1["strict_sharp_eligible"]:
                    cal_counts[bucket][f"strict_op:{d1['baseline_operand_status']}"] += 1
            else:
                d1 = analyze_dabstep_case(cases[cid], golds[cid], pcfg, {base_arm: rec})
                cal_counts[bucket][f"proxy:{d1['baseline_proxy_status']}"] += 1
                if d1["base_hit_turn_limit"]:
                    cal_counts[bucket]["hit_turn_limit"] += 1

        calibration_summaries[pname] = {k: dict(v) for k, v in cal_counts.items()}

    # -----------------------------------------------------------------------
    # Exact FinMMDocR Stage 3A Mechanism Audit: Paired G2 vs G0, Paired G2 vs R0,
    # AND Gold-Page-Count Stratified G2 Card-Hit vs Card-Miss (Codex R1 P0-4)
    # -----------------------------------------------------------------------
    fm_aliases = bench_data["finmmdocr"]["doc_aliases"]
    fm_cases = bench_data["finmmdocr"]["cases"]
    fm_golds = bench_data["finmmdocr"]["golds"]
    g0_map = loaded_phases_cache["finmmdocr_construct"]["G0"]
    g2_map = loaded_phases_cache["finmmdocr_construct"]["G2"]
    r0_fm_map = loaded_phases_cache["finmmdocr_search"]["R0"]

    def _valid_auto(rec: dict[str, Any] | None) -> bool:
        return (
            isinstance(rec, dict)
            and str(rec.get("status", "ok")) not in _INFRA_FAIL_STATUSES
            and not bool(rec.get("needs_blind_audit"))
        )

    def _paired_mcnemar(m_treat: dict[str, dict[str, Any]], m_base: dict[str, dict[str, Any]]) -> dict[str, Any]:
        shared = sorted(cid for cid in set(m_treat) & set(m_base) if _valid_auto(m_treat[cid]) and _valid_auto(m_base[cid]))
        t_ok = sum(1 for cid in shared if m_treat[cid].get("correct"))
        b_ok = sum(1 for cid in shared if m_base[cid].get("correct"))
        fixed = sum(1 for cid in shared if m_treat[cid].get("correct") and not m_base[cid].get("correct"))
        broken = sum(1 for cid in shared if not m_treat[cid].get("correct") and m_base[cid].get("correct"))
        return {
            "n": len(shared),
            "treat_correct": t_ok,
            "base_correct": b_ok,
            "treat_acc": round(t_ok / max(1, len(shared)), 4),
            "base_acc": round(b_ok / max(1, len(shared)), 4),
            "delta_pp": round((t_ok - b_ok) * 100.0 / max(1, len(shared)), 2),
            "fixed": fixed,
            "broken": broken,
            "mcnemar_exact_p": exact_mcnemar_two_sided(fixed, broken),
        }

    # Stratified G2 card-hit vs card-miss across ALL G2 valid auto-scored cases with gold evidence_pages (471 of 472; test-116 has empty evidence_pages)
    g2_strat: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    g2_vs_r0_by_card_hit: dict[str, Counter] = defaultdict(Counter)
    g2_excluded_from_card_strat: list[dict[str, Any]] = []
    for cid, rec in sorted(g2_map.items()):
        if not _valid_auto(rec):
            continue
        canon_doc = fm_aliases.get(fm_cases[cid]["doc_id"], fm_cases[cid]["doc_id"])
        gold_pairs = {(canon_doc, int(p)) for p in (fm_golds[cid].get("evidence_pages") or [])}
        art = fm_stage3a["G2"].get(canon_doc)
        if not gold_pairs:
            g2_excluded_from_card_strat.append({"case_id": cid, "doc_id": canon_doc, "reason": "empty_evidence_pages", "correct": bool(rec.get("correct")), "status": str(rec.get("status", ""))})
            continue
        if not art:
            g2_excluded_from_card_strat.append({"case_id": cid, "doc_id": canon_doc, "reason": "missing_stage3a_artifact", "correct": bool(rec.get("correct")), "status": str(rec.get("status", ""))})
            continue
        # Verify exact artifact_sha256 binding
        if str(rec.get("artifact_sha256") or "") != str(art.get("artifact_sha256") or ""):
            g2_excluded_from_card_strat.append({"case_id": cid, "doc_id": canon_doc, "reason": "artifact_sha256_mismatch", "correct": bool(rec.get("correct")), "status": str(rec.get("status", ""))})
            continue
        card_s = set()
        for c_obj in art.get("cards") or []:
            if c_obj.get("probe") == "pass" and c_obj.get("status") in ("verified", "revision", "different_definition", "same_scope_conflict"):
                for ref in c_obj.get("source_refs") or []:
                    m = re.match(r"^(.+):p(\d+)$", str(ref))
                    if m:
                        card_s.add((fm_aliases.get(m.group(1), m.group(1)), int(m.group(2))))
        hit_k = "card_hits_gold" if (gold_pairs & card_s) else "card_misses_gold"
        pg_bkt = "1_page" if len(gold_pairs) == 1 else ("2_pages" if len(gold_pairs) == 2 else "3plus_pages")
        g2_strat[hit_k][pg_bkt]["n"] += 1
        g2_strat[hit_k]["ALL"]["n"] += 1
        if rec.get("correct"):
            g2_strat[hit_k][pg_bkt]["correct"] += 1
            g2_strat[hit_k]["ALL"]["correct"] += 1
        # Paired G2 vs R0 within card_hit / card_miss
        if _valid_auto(r0_fm_map.get(cid)):
            g2_ok = bool(rec.get("correct"))
            r0_ok = bool(r0_fm_map[cid].get("correct"))
            g2_vs_r0_by_card_hit[hit_k]["n"] += 1
            g2_vs_r0_by_card_hit[hit_k]["g2_ok"] += int(g2_ok)
            g2_vs_r0_by_card_hit[hit_k]["r0_ok"] += int(r0_ok)
            if g2_ok and not r0_ok:
                g2_vs_r0_by_card_hit[hit_k]["fixed"] += 1
            elif r0_ok and not g2_ok:
                g2_vs_r0_by_card_hit[hit_k]["broken"] += 1

    fm_rm = load_json_readonly(runs_root / "finmmdocr_construct" / "run_manifest.json")
    fm_arm_doc_ids = fm_rm.get("arm_unit_ids") or {}
    g0_exp_cids = sorted(cid for cid, c in fm_cases.items() if fm_aliases.get(c["doc_id"], c["doc_id"]) in set(fm_arm_doc_ids.get("G0") or []))
    g2_exp_cids = sorted(cid for cid, c in fm_cases.items() if fm_aliases.get(c["doc_id"], c["doc_id"]) in set(fm_arm_doc_ids.get("G2") or []))

    def _fixed_denom_paired_auto(
        exp_cids: list[str],
        m_treat: dict[str, dict[str, Any]],
        m_base: dict[str, dict[str, Any]],
        *,
        base_must_be_present: bool = False,
    ) -> dict[str, Any]:
        """Fixed-denominator paired auto-scored comparison (upstream build / infra fails count as wrong, matching summary.json)."""
        shared = [cid for cid in exp_cids if (not base_must_be_present) or (cid in m_base)]
        auto_ids = [
            cid for cid in shared
            if not (cid in m_treat and bool(m_treat[cid].get("needs_blind_audit")))
            and not (cid in m_base and bool(m_base[cid].get("needs_blind_audit")))
        ]
        t_ok = sum(1 for cid in auto_ids if cid in m_treat and m_treat[cid].get("correct"))
        b_ok = sum(1 for cid in auto_ids if cid in m_base and m_base[cid].get("correct"))
        fixed = sum(1 for cid in auto_ids if (cid in m_treat and m_treat[cid].get("correct")) and not (cid in m_base and m_base[cid].get("correct")))
        broken = sum(1 for cid in auto_ids if not (cid in m_treat and m_treat[cid].get("correct")) and (cid in m_base and m_base[cid].get("correct")))
        return {
            "expected_shared_n": len(shared),
            "n": len(auto_ids),
            "treat_correct": t_ok,
            "base_correct": b_ok,
            "treat_acc": round(t_ok / max(1, len(auto_ids)), 4),
            "base_acc": round(b_ok / max(1, len(auto_ids)), 4),
            "delta_pp": round((t_ok - b_ok) * 100.0 / max(1, len(auto_ids)), 2),
            "fixed": fixed,
            "broken": broken,
            "mcnemar_exact_p": exact_mcnemar_two_sided(fixed, broken),
        }

    finmmdocr_g2_audit = {
        "fixed_denom_paired_G2_vs_G0_auto": _fixed_denom_paired_auto(sorted(set(g2_exp_cids) & set(g0_exp_cids)), g2_map, g0_map),
        "fixed_denom_paired_G2_vs_R0_auto": _fixed_denom_paired_auto(g2_exp_cids, g2_map, r0_fm_map, base_must_be_present=True),
        "fixed_denom_paired_G0_vs_R0_auto": _fixed_denom_paired_auto(g0_exp_cids, g0_map, r0_fm_map, base_must_be_present=True),
        "valid_build_only_paired_G2_vs_G0_auto": _paired_mcnemar(g2_map, g0_map),
        "valid_build_only_paired_G2_vs_R0_auto": _paired_mcnemar(g2_map, r0_fm_map),
        "valid_build_only_paired_G0_vs_R0_auto": _paired_mcnemar(g0_map, r0_fm_map),
        "g2_valid_auto_scored_n": sum(1 for r in g2_map.values() if _valid_auto(r)),
        "g2_card_strat_included_n": sum(bmap["ALL"]["n"] for bmap in g2_strat.values()),
        "g2_excluded_from_card_strat_cases": g2_excluded_from_card_strat,
        "g2_card_hit_stratified_by_gold_pages": {
            hk: {bk: dict(cnt) for bk, cnt in bmap.items()}
            for hk, bmap in g2_strat.items()
        },
        "paired_G2_vs_R0_by_card_hit": {
            hk: {
                **dict(cnt),
                "mcnemar_exact_p": exact_mcnemar_two_sided(cnt["fixed"], cnt["broken"]),
            }
            for hk, cnt in g2_vs_r0_by_card_hit.items()
        },
    }

    # -----------------------------------------------------------------------
    # Exact 280 hit_turn_limit partition (asserts sum == 280!)
    # -----------------------------------------------------------------------
    hit_tl_partition: Counter = Counter()
    for r in all_c_records:
        if not r["base_hit_turn_limit"]:
            continue
        if r["stratum"] == "I_explicit_evidence":
            st = r["baseline_opened_status"]
            if st == "all_gold_pages":
                hit_tl_partition["stratum_I_all_gold_pages"] += 1
            elif st in ("partial_gold_pages", "none_gold_pages"):
                hit_tl_partition["stratum_I_partial_or_none_gold_pages"] += 1
            else:
                hit_tl_partition["stratum_I_no_gold_label"] += 1
        elif r["stratum"] == "II_docfinqa_program":
            st = r["baseline_operand_status"]
            if st == "all_prog_operands_reached":
                hit_tl_partition["stratum_II_all_operands_reached"] += 1
            elif st in ("partial_prog_operands_reached", "zero_prog_operands_reached"):
                hit_tl_partition["stratum_II_partial_or_zero_operands"] += 1
            else:
                hit_tl_partition["stratum_II_unlocalized"] += 1
        else:
            if r["baseline_proxy_status"] == "manual_72_98_and_code_proxy":
                hit_tl_partition["stratum_III_manual_72_98_and_code"] += 1
            else:
                hit_tl_partition["stratum_III_other"] += 1

    overall_hit_tl = sum(1 for r in all_c_records if r["base_hit_turn_limit"])
    assert sum(hit_tl_partition.values()) == overall_hit_tl == 280

    # Deduplicated Unique Cases (272) — clearly noting cross-phase best-grade aggregation
    by_unique_case: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in all_c_records:
        by_unique_case[(r["benchmark"], r["case_id"])].append(r)

    unique_summary: dict[str, Counter] = defaultdict(Counter)
    for (bname, cid), rows in by_unique_case.items():
        rep = next((x for x in rows if x["process"] == "search"), rows[0])
        unique_summary[bname]["unique_class_c"] += 1
        if rep["stratum"] == "I_explicit_evidence":
            rank = {"all_gold_pages": 3, "partial_gold_pages": 2, "none_gold_pages": 1, "no_gold_evidence_label": 0}
            unique_summary[bname][f"best_phase_base_opened:{max((x['baseline_opened_status'] for x in rows), key=lambda s: rank.get(s, 0))}"] += 1
            unique_summary[bname][f"best_phase_comp_opened:{max((x['best_comp_arm_opened_status'] for x in rows), key=lambda s: rank.get(s, 0))}"] += 1
        elif rep["stratum"] == "II_docfinqa_program":
            rank = {"all_prog_operands_reached": 3, "partial_prog_operands_reached": 2, "zero_prog_operands_reached": 1}
            unique_summary[bname][f"best_phase_base_op:{max((x['baseline_operand_status'] for x in rows), key=lambda s: rank.get(s, 0))}"] += 1
            unique_summary[bname][f"best_phase_comp_op:{max((x['best_comp_arm_operand_status'] for x in rows), key=lambda s: rank.get(s, 0))}"] += 1
        else:
            rank = {"catalog_files_and_code_proxy": 4, "manual_72_98_and_code_proxy": 3, "code_only_no_manual_72_98": 2, "no_manual_no_code": 1}
            unique_summary[bname][f"best_phase_comp_proxy:{max((x['best_comp_arm_proxy_status'] for x in rows), key=lambda s: rank.get(s, 0))}"] += 1

    # FinanceBench blind-audit excluded transparency check
    fb_blind_r0 = [r for r in loaded_phases_cache["financebench_search"]["R0"].values() if r.get("needs_blind_audit") and str(r.get("status", "ok")) not in _INFRA_FAIL_STATUSES]
    fb_blind_opened = Counter()
    fb_cfg = next(p for p in PHASES if p["phase_dir"] == "financebench_search")
    for rec in fb_blind_r0:
        cid = rec["case_id"]
        d1 = evaluate_doc_case_explicit("financebench", bench_data["financebench"]["cases"][cid], bench_data["financebench"]["golds"][cid], fb_cfg, {"R0": rec}, run_tfidf_replay=False)
        fb_blind_opened[d1["baseline_opened_status"]] += 1

    # Combined DocFinQA Class-C page length & selection bias across both DocFinQA phases (108 instances)
    df_all_c = [r for r in all_c_records if r["benchmark"] == "docfinqa"]
    df_no_p = [r for r in df_all_c if not r["has_ref_program"]]
    df_has_p = [r for r in df_all_c if r["has_ref_program"]]

    overall_stop_dist = dict(Counter(r["base_stop_bucket"] for r in all_c_records))
    assert sum(overall_stop_dist.values()) == len(all_c_records) == 410

    summary_payload = {
        "schema_version": "class_c_attribution_v4_codex_r3_fixed",
        "total_class_c_instances": len(all_c_records),
        "total_unique_class_c_cases": len(by_unique_case),
        "excluded_arm_rescue_summary": {
            "rescued_by_excluded_arms_n": sum(1 for r in all_c_records if r["rescued_by_extra_arm"]),
            "no_extra_auto_rescue_observed_n": sum(1 for r in all_c_records if not r["rescued_by_extra_arm"]),
            "all_excluded_arms_valid_auto_failed_n": sum(1 for r in all_c_records if r["all_extra_arms_valid_auto_failed"]),
            "excluded_arm_missing_or_blind_or_dmfail_n": sum(
                1 for r in all_c_records if (not r["rescued_by_extra_arm"]) and (not r["all_extra_arms_valid_auto_failed"])
            ),
        },
        "overall_base_stop_bucket_dist": overall_stop_dist,
        "overall_base_hit_turn_limit": overall_hit_tl,
        "hit_turn_limit_exact_280_partition": dict(hit_tl_partition),
        "overall_cross_arm_agreement": dict(Counter(r["cross_arm_agreement"] for r in all_c_records)),
        "overall_base_error_sigs": dict(Counter(r["base_error_sig"] for r in all_c_records)),
        "docfinqa_108_selection_bias": {
            "all_108_mean_pages": round(sum(r["page_count"] for r in df_all_c) / len(df_all_c), 1),
            "no_prog_48": {
                "n": len(df_no_p),
                "mean_pages": round(sum(r["page_count"] for r in df_no_p) / len(df_no_p), 1),
                "hit_turn_limit": sum(1 for r in df_no_p if r["base_hit_turn_limit"]),
                "used_run_python": sum(1 for r in df_no_p if r["per_arm"]["R0" if r["process"] == "search" else "C0"]["used_run_python"]),
            },
            "has_prog_60": {
                "n": len(df_has_p),
                "mean_pages": round(sum(r["page_count"] for r in df_has_p) / len(df_has_p), 1),
                "hit_turn_limit": sum(1 for r in df_has_p if r["base_hit_turn_limit"]),
                "used_run_python": sum(1 for r in df_has_p if r["per_arm"]["R0" if r["process"] == "search" else "C0"]["used_run_python"]),
            },
        },
        "phases": phase_summaries,
        "unique_cases_by_benchmark": {k: dict(v) for k, v in unique_summary.items()},
        "calibration_baseline_correct_vs_wrong": calibration_summaries,
        "finmmdocr_g2_mechanism_audit": finmmdocr_g2_audit,
        "financebench_r0_blind_audit_excluded": {
            "n": len(fb_blind_r0),
            "opened_dist": dict(fb_blind_opened),
        },
    }

    if args.write:
        safe_out = assert_not_frozen_heldout(out_dir)
        resolved_out = safe_out.resolve()
        if resolved_out == bench_root.resolve() or resolved_out == runs_root.resolve():
            raise ValueError(f"Refusing to write directly into protected root directory: {resolved_out}")
        safe_out.mkdir(parents=True, exist_ok=True)
        (safe_out / "class_c_attribution_summary.json").write_text(
            json.dumps(summary_payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        with open(safe_out / "class_c_case_records.jsonl", "w", encoding="utf-8") as fh:
            for r in all_c_records:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    if args.print_full_summary:
        print(json.dumps(summary_payload, ensure_ascii=False, indent=2))
    else:
        print(json.dumps({
            "status": "OK",
            "mode": "write" if args.write else "read_only_dry_run",
            "schema_version": summary_payload["schema_version"],
            "total_class_c_instances": len(all_c_records),
            "total_unique_class_c_cases": len(by_unique_case),
            "stop_dist": overall_stop_dist,
            "excluded_arm_summary": summary_payload["excluded_arm_rescue_summary"],
        }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
