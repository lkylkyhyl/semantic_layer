"""Official DABstep scorer wrapper plus typed, Decimal-based semantic audit.

Exposes clearly separated evaluation views so upstream benchmark quirks
(e.g., `dabstep_scorer.extract_numeric` dropping minus signs, `compare_strings`
using 1-word subset matching, and `compare_numeric` dropping trailing zeros via
`str(float(...))`) never silently corrupt scientific conclusions:

1. `official_correct`: verbatim vendored `question_scorer(raw_answer, gold)`.
2. `extracted_vendored_correct`: verbatim vendored `question_scorer(extracted_answer, gold)`
   (pure extracted-text accuracy; NOT unioned with `official_correct`).
3. `audited_raw_correct` / `audited_extracted_correct`: explicit answer-type-aware,
   Decimal-based semantic audit with single-factor counterfactual `audit_flags`.
4. `legacy_union_v1_correct`: explicit compatibility column (`official or extracted_vendored`)
   retained ONLY for auditing differences against historical v1 logs.

Numeric tolerance policy (`numeric_scalar`, `grouped_kv_list`, `kv_pair`):
- Opposite-signed non-zero numbers are ALWAYS rejected.
- Exact `Decimal` equality passes.
- When `gold` has fractional decimal places (`gold_dec > 0`) and `pred` has at least as
  many decimal places (`pred_dec >= gold_dec`), rounding `pred` to `gold_dec` decimal
  places (half-up or half-even) matching `gold` passes (e.g., `-6.66930400000000` vs
  `-6.67`, `0.05853600000000` vs `0.06`).
- For fractional `gold` (`gold_dec > 0`) where `pred` has tiny IEEE-754 double rounding
  noise (e.g., `2048.692272000005` vs `2048.69227200000000`), ONLY differences strictly
  smaller than half an ULP at `min(gold_dec, 10)` AND within `1e-12` relative IEEE-754
  noise pass (`diff < 0.5 * 10^(-min(gold_dec, 10))` and `diff <= max(1e-12, scale * 1e-12)`),
  mathematically preventing 1-unit errors at any specified precision up to 10 decimals
  across ALL orders of magnitude (e.g., `1000.000001` or `1e9.000001` vs `.000000`).
- Exact integer `gold` (`gold_dec == 0`) requires exact integer equality (`pred == gold`).
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, ROUND_HALF_UP
from pathlib import Path
from typing import Any

_VENDOR_DIR = (
    Path(__file__).resolve().parents[1]
    / "external"
    / "agentic-data-contracts"
    / "experiments"
    / "dabstep-contract-eval"
    / "vendor"
)
if str(_VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(_VENDOR_DIR))

from dabstep_scorer import question_scorer  # type: ignore[import-not-found]

SCORER_VERSION = "v3_typed_audited_20261202_r3"

# Pure signed numeric scalar supporting optional currency/unit, optional thousands commas, and scientific notation
_PURE_SIGNED_NUM_RE = re.compile(
    r"^\s*[\$€]?\s*"
    r"([-+]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)"
    r"\s*(?:%|eur|euros?)?\s*$",
    flags=re.IGNORECASE,
)

# Plain numeric without thousands commas (used inside ambiguous checks / non-scalar guards)
_PLAIN_NUM_RE = re.compile(
    r"^\s*[\$€]?\s*([-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)\s*(?:%|eur|euros?)?\s*$",
    flags=re.IGNORECASE,
)

_THOUSANDS_ONLY_RE = re.compile(r"^\s*[-+]?\d{1,3}(?:,\d{3})+\s*$")
_BRACKET_LIST_CUE_RE = re.compile(r"\[.*\]|square\s+brackets?|bracketed|in\s+brackets", flags=re.IGNORECASE)
_GROUPED_KV_GUIDELINE_RE = re.compile(
    r"\[[^\[\]]*:[^\[\]]*\]|broken\s+down\s+by\s+grouping|grouping_i\s*:",
    flags=re.IGNORECASE,
)
_KV_PAIR_GUIDELINE_RE = re.compile(r"\{[^}]+\}\s*:\s*\{[^}]+\}|format\s*:\s*\S+:\S+", flags=re.IGNORECASE)
_LIST_GUIDELINE_RE = re.compile(
    r"comma[\s-]+(?:delimited|separated)\s+list|list\s+of\s+(?:values|ids|fee\s+ids|merchants)|comma[\s-]+separated\s+(?:fee\s+ids|ids|values|list)",
    flags=re.IGNORECASE,
)
_NUMERIC_GUIDELINE_RE = re.compile(
    r"just\s+a\s+number|rounded\s+to\s+\d+\s+decimal|number\s+of\s+|percentage|delta|amount\s+in\s+",
    flags=re.IGNORECASE,
)


def _guidelines_want_brackets(guidelines: str) -> bool:
    return bool(_BRACKET_LIST_CUE_RE.search(guidelines or ""))


def infer_answer_type(gold: str, guidelines: str = "", explicit_type: str | None = None) -> tuple[str, list[str]]:
    """Deterministically infer task answer type from `explicit_type`, `guidelines`, and `gold`.

    Returns `(answer_type, type_flags)` where `answer_type` is one of:
    `grouped_kv_list`, `kv_pair`, `list`, `numeric_scalar`, `categorical`.
    """
    flags: list[str] = []
    if explicit_type:
        return explicit_type, flags

    g = (gold or "").strip()
    gl = (guidelines or "").strip()

    # 1. Grouped bracketed key:value list (`[FR: 71.18, GR: 77.56, ...]`)
    if _GROUPED_KV_GUIDELINE_RE.search(gl) or (g.startswith("[") and g.endswith("]") and ":" in g):
        return "grouped_kv_list", flags

    # 2. Single key:value pair (`NexPay:346.77`)
    if _KV_PAIR_GUIDELINE_RE.search(gl) or (":" in g and "," not in g and not g.startswith("http")):
        return "kv_pair", flags

    # 3. Explicit list guideline MUST take precedence over scalar thousands-comma parsing!
    #    Prevents `gold="1,234"` (two IDs: 1 and 234) from ever being parsed as scalar 1234.0.
    if _LIST_GUIDELINE_RE.search(gl):
        return "list", flags

    # 4. Explicit numeric guideline
    if _NUMERIC_GUIDELINE_RE.search(gl):
        # Note: numeric guidelines in DABstep often include `'Not Applicable'` fallback
        if _parse_pure_signed_decimal(g, allow_thousands=True)[0] is not None:
            return "numeric_scalar", flags
        return "categorical", flags

    # 5. Ambiguity guard when no guidelines were provided and gold looks like `1,234`
    if not gl and _THOUSANDS_ONLY_RE.match(g):
        flags.append("ambiguous_comma_gold_needs_audit")
        return "ambiguous", flags

    # 6. Plain numeric scalar (no ambiguous thousands comma unless clearly numeric)
    if _parse_pure_signed_decimal(g, allow_thousands=False)[0] is not None:
        return "numeric_scalar", flags

    # 7. Comma/semicolon separated list when gold contains delimiter (and not pure thousands number)
    if "," in g or ";" in g:
        return "list", flags

    return "categorical", flags


def _strip_wrappers(ans: str, guidelines: str = "") -> str:
    ans = ans.strip()
    ans = re.sub(r"^`+|`+$", "", ans).strip()
    ans = re.sub(r"^\*\*|\*\*$", "", ans).strip()
    if len(ans) >= 2 and ((ans[0] == '"' and ans[-1] == '"') or (ans[0] == "'" and ans[-1] == "'")):
        ans = ans[1:-1].strip()
    if ans.endswith(".") and not re.search(r"\d\.$", ans):
        ans = ans[:-1].strip()
    if ans.startswith("[") and ans.endswith("]") and ":" not in ans and not _guidelines_want_brackets(guidelines):
        ans = ans[1:-1].strip()
    return ans


def _is_clean_whole_payload(text: str, answer_type: str | None) -> bool:
    """Return True when the entire (possibly multi-line) stripped text is already a structured answer."""
    collapsed = re.sub(r"\s*\n\s*", " ", text.strip())
    if not collapsed:
        return False
    if answer_type == "grouped_kv_list":
        return collapsed.startswith("[") and collapsed.endswith("]") and ":" in collapsed
    if answer_type == "list":
        # Multi-line pure comma-separated list of tokens/numbers with no prose sentences
        if "\n" in text and "," in collapsed and not re.search(r"\b(?:because|therefore|however|based on|analysis)\b", collapsed, re.I):
            parts = [p.strip() for p in re.split(r"[,;]", re.sub(r"^\[|\]$", "", collapsed)) if p.strip()]
            return len(parts) >= 2 and all(len(p) <= 40 and not p.endswith(".") for p in parts)
    return False


def extract_final_answer(raw_text: str, guidelines: str = "", answer_type: str | None = None) -> str:
    """Extract clean final answer string from model outputs.

    Fixes P0/P1 edge cases:
    - Locates the LAST `FINAL_ANSWER:` marker (including an empty final marker, which
      returns `""` instead of falling back to an earlier answer).
    - Preserves multi-line structured payloads after `FINAL_ANSWER:` or when the entire
      response is a valid multi-line list/grouped-list.
    - Respects both literal `[...]` and natural-language bracket guidelines.
    """
    if not raw_text:
        return ""
    text = raw_text.strip()

    marker_matches = list(re.finditer(r"FINAL_ANSWER\s*:", text, flags=re.IGNORECASE))
    if marker_matches:
        after_last = text[marker_matches[-1].end():]
        # Empty submission after the final marker -> return "" (do NOT fall back to earlier marker!)
        if not after_last.strip():
            return ""
        # Keep lines until a blank line (preserves multi-line bracketed/list payloads, drops trailing prose paragraphs)
        payload_lines: list[str] = []
        started = False
        for ln in after_last.splitlines():
            s = ln.strip()
            if not s:
                if started:
                    break
                continue
            started = True
            payload_lines.append(s)
        ans = " ".join(payload_lines).strip()
        return _strip_wrappers(ans, guidelines=guidelines)

    # No explicit marker: if whole multi-line text is already a structured list/grouped list, keep it intact
    if _is_clean_whole_payload(text, answer_type):
        collapsed = re.sub(r"\s*\n\s*", " ", text)
        return _strip_wrappers(collapsed, guidelines=guidelines)

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    ans = lines[-1] if lines else text
    ans = re.sub(
        r"^(?:final\s+answer|answer)\s*(?::|\s+-\s+)\s*",
        "",
        ans,
        flags=re.IGNORECASE,
    ).strip()
    return _strip_wrappers(ans, guidelines=guidelines)


def _parse_pure_signed_decimal(text: str, *, allow_thousands: bool = True) -> tuple[Decimal | None, int]:
    """Parse a clean scalar signed Decimal (optional scientific notation) and explicit decimal places."""
    regex = _PURE_SIGNED_NUM_RE if allow_thousands else _PLAIN_NUM_RE
    m = regex.match((text or "").strip())
    if not m:
        return None, 0
    num_str = m.group(1).replace(",", "")
    try:
        val = Decimal(num_str)
    except InvalidOperation:
        return None, 0
    if not val.is_finite():
        return None, 0
    exp = val.as_tuple().exponent
    dec = -exp if isinstance(exp, int) and exp < 0 else 0
    return val, dec


def _compare_signed_decimal(
    pred_val: Decimal,
    pred_dec: int,
    gold_val: Decimal,
    gold_dec: int,
) -> tuple[bool, bool]:
    """Return `(matched, sign_flip_only)` using strict Decimal exact/rounding match + IEEE-754 1e-9 guard."""
    if pred_val != 0 and gold_val != 0 and (pred_val < 0) != (gold_val < 0):
        mag_match, _ = _compare_signed_decimal(abs(pred_val), pred_dec, abs(gold_val), gold_dec)
        return False, mag_match
    if pred_val == gold_val:
        return True, False
    # Exact integer gold (`gold_dec == 0`) MUST match exactly (rejects 1000001 vs 1000000 and 100.4 vs 100)
    if gold_dec == 0:
        return False, False
    # Fractional gold: when prediction has >= gold_dec decimals, exact rounding to gold_dec passes
    if pred_dec >= gold_dec:
        q = Decimal(10) ** (-gold_dec)
        try:
            r_up = pred_val.quantize(q, rounding=ROUND_HALF_UP)
            r_even = pred_val.quantize(q, rounding=ROUND_HALF_EVEN)
            if r_up == gold_val or r_even == gold_val:
                return True, False
        except InvalidOperation:
            pass
    # Strict ULP-bounded IEEE-754 double-precision noise guard ONLY:
    # NEVER swallows a 1-unit error at gold_dec (for any gold_dec <= 10 at ANY magnitude, e.g. 1000.000001 or 1e9.000001)
    diff = abs(pred_val - gold_val)
    scale = max(abs(pred_val), abs(gold_val))
    ulp_cap = Decimal("0.5") * (Decimal(10) ** (-min(gold_dec, 10)))
    ieee_noise_cap = max(Decimal("1e-12"), scale * Decimal("1e-12"))
    if diff < ulp_cap and diff <= ieee_noise_cap:
        return True, False
    return False, False


def _split_grouped_pairs(inner: str) -> list[str]:
    """Split `[FR: 1,234.56, GR: 77.56]` cleanly without breaking thousands commas inside values."""
    if not inner.strip():
        return []
    parts = re.split(r",\s*(?=[^,:]+:)", inner.strip())
    return [p.strip().rstrip(",").strip() for p in parts if p.strip().rstrip(",").strip()]


def _normalize_categorical(text: str, *, unwrap_single_bracket_quote: bool = False) -> str:
    s = (text or "").strip()
    if unwrap_single_bracket_quote:
        m = re.match(r"^\[\s*['\"]([^'\",]+)['\"]\s*\]$", s)
        if m:
            s = m.group(1).strip()
        elif re.match(r"^\[\s*([^\[\],:]+)\s*\]$", s):
            s = s[1:-1].strip()
    s = re.sub(r"^['\"`]+|['\"`]+$", "", s).strip()
    s = re.sub(r"\s+", " ", s)
    return s.lower()


def _audited_match(
    pred: str,
    gold: str,
    *,
    guidelines: str = "",
    answer_type: str | None = None,
) -> tuple[bool, str, list[str]]:
    """Typed, Decimal-based strict semantic audit returning `(matched, resolved_type, flags)`."""
    resolved_type, flags = infer_answer_type(gold, guidelines=guidelines, explicit_type=answer_type)
    p = (pred or "").strip()
    g = (gold or "").strip()
    if not p:
        return (g == ""), resolved_type, (flags + ["empty_prediction"] if g != "" else flags)

    if resolved_type == "ambiguous":
        return False, resolved_type, flags

    if resolved_type == "numeric_scalar":
        g_val, g_dec = _parse_pure_signed_decimal(g, allow_thousands=True)
        if g_val is None:
            flags.append("gold_not_numeric")
            return False, resolved_type, flags
        p_val, p_dec = _parse_pure_signed_decimal(p, allow_thousands=True)
        if p_val is None:
            flags.append("non_scalar_numeric_prediction")
            return False, resolved_type, flags
        ok, sign_bad = _compare_signed_decimal(p_val, p_dec, g_val, g_dec)
        if sign_bad:
            flags.append("sign_mismatch")
        return ok, resolved_type, flags

    if resolved_type == "grouped_kv_list":
        g_inner = g[1:-1].strip() if (g.startswith("[") and g.endswith("]")) else g
        p_inner = p[1:-1].strip() if (p.startswith("[") and p.endswith("]")) else p
        g_pairs = _split_grouped_pairs(g_inner)
        p_pairs = _split_grouped_pairs(p_inner)
        if len(g_pairs) != len(p_pairs):
            flags.append(f"grouped_list_len_mismatch:{len(p_pairs)}vs{len(g_pairs)}")
            return False, resolved_type, flags
        for gp, pp in zip(g_pairs, p_pairs):
            if ":" not in gp or ":" not in pp:
                flags.append("grouped_list_malformed")
                return False, resolved_type, flags
            gk, gv = gp.split(":", 1)
            pk, pv = pp.split(":", 1)
            if gk.strip().lower() != pk.strip().lower():
                flags.append("grouped_list_key_or_order_mismatch")
                return False, resolved_type, flags
            gv_d, gv_dec = _parse_pure_signed_decimal(gv, allow_thousands=True)
            pv_d, pv_dec = _parse_pure_signed_decimal(pv, allow_thousands=True)
            if gv_d is None or pv_d is None:
                if _normalize_categorical(gv) != _normalize_categorical(pv):
                    flags.append("grouped_list_val_mismatch")
                    return False, resolved_type, flags
            else:
                ok, sign_bad = _compare_signed_decimal(pv_d, pv_dec, gv_d, gv_dec)
                if not ok:
                    flags.append("sign_mismatch" if sign_bad else "grouped_list_val_mismatch")
                    return False, resolved_type, flags
        return True, resolved_type, flags

    if resolved_type == "kv_pair":
        if ":" not in g or ":" not in p:
            flags.append("missing_colon_kv")
            return False, resolved_type, flags
        gk, gv = g.split(":", 1)
        pk, pv = p.split(":", 1)
        if gk.strip().lower() != pk.strip().lower():
            flags.append("kv_key_mismatch")
            return False, resolved_type, flags
        gv_d, gv_dec = _parse_pure_signed_decimal(gv, allow_thousands=True)
        pv_d, pv_dec = _parse_pure_signed_decimal(pv, allow_thousands=True)
        if gv_d is not None and pv_d is not None:
            ok, sign_bad = _compare_signed_decimal(pv_d, pv_dec, gv_d, gv_dec)
            if sign_bad:
                flags.append("sign_mismatch")
            return ok, resolved_type, flags
        return _normalize_categorical(gv) == _normalize_categorical(pv), resolved_type, flags

    if resolved_type == "list":
        g_clean = re.sub(r"^\[|\]$", "", g).strip()
        p_clean = re.sub(r"^\[|\]$", "", p).strip()
        g_items = [re.sub(r"^['\"]|['\"]$", "", x.strip()).lower() for x in re.split(r"[,;]", g_clean) if x.strip()]
        p_items = [re.sub(r"^['\"]|['\"]$", "", x.strip()).lower() for x in re.split(r"[,;]", p_clean) if x.strip()]
        if Counter(p_items) == Counter(g_items):
            return True, resolved_type, flags
        if set(p_items) == set(g_items):
            flags.append(f"list_duplicate_items:{len(p_items)}vs{len(g_items)}")
            return False, resolved_type, flags
        flags.append(f"list_content_mismatch:{len(p_items)}vs{len(g_items)}")
        return False, resolved_type, flags

    # Categorical: exact punctuation-preserving match (only unwraps `['C']` single-element wrapper when gold uses it)
    unwrap_gold_wrapper = bool(re.match(r"^\[\s*['\"]?[^'\",:]+['\"]?\s*\]$", g))
    g_norm = _normalize_categorical(g, unwrap_single_bracket_quote=unwrap_gold_wrapper)
    p_norm = _normalize_categorical(p, unwrap_single_bracket_quote=unwrap_gold_wrapper)
    return (p_norm == g_norm), resolved_type, flags


def grade_prediction(
    raw_pred: str,
    gold: str,
    guidelines: str = "",
    answer_type: str | None = None,
) -> dict[str, Any]:
    """Return verbatim official, pure extracted-vendored, and strict typed audited verdicts."""
    raw_str = (raw_pred or "").strip()
    inferred_type, _ = infer_answer_type(gold, guidelines=guidelines, explicit_type=answer_type)
    ext_str = extract_final_answer(raw_str, guidelines=guidelines, answer_type=inferred_type)

    official_ok = bool(question_scorer(raw_str, gold))
    extracted_vendored_ok = bool(question_scorer(ext_str, gold))
    audited_raw_ok, resolved_type, raw_flags = _audited_match(
        raw_str, gold, guidelines=guidelines, answer_type=answer_type
    )
    audited_ext_ok, _, ext_flags = _audited_match(
        ext_str, gold, guidelines=guidelines, answer_type=answer_type
    )

    audit_flags: list[str] = []
    if resolved_type == "ambiguous":
        audit_flags.append("ambiguous_answer_type_needs_audit")
    if official_ok and not audited_ext_ok:
        audit_flags.append("official_vendored_false_positive")
    elif official_ok and not audited_raw_ok and audited_ext_ok:
        audit_flags.append("official_lenient_on_prefix_or_prose")
    if extracted_vendored_ok and not audited_ext_ok:
        audit_flags.append("extracted_vendored_false_positive")
    if audited_ext_ok and not extracted_vendored_ok:
        audit_flags.append("extracted_vendored_false_negative")
    elif audited_ext_ok and not official_ok and extracted_vendored_ok:
        # True single-factor counterfactual for leading `FINAL_ANSWER:` prefix
        if re.match(r"^FINAL_ANSWER\s*:", raw_str, flags=re.IGNORECASE):
            stripped_only = re.sub(r"^FINAL_ANSWER\s*:\s*", "", raw_str, count=1, flags=re.IGNORECASE).strip()
            if question_scorer(stripped_only, gold):
                audit_flags.append("official_penalized_by_final_answer_prefix_only")
            else:
                audit_flags.append("official_penalized_by_prefix_and_other_format")
        elif re.search(r"FINAL_ANSWER\s*:", raw_str, flags=re.IGNORECASE):
            audit_flags.append("official_penalized_by_prefix_and_prose")
        else:
            audit_flags.append("official_penalized_by_wrapper_or_prose")
    for f in raw_flags:
        if f == "sign_mismatch":
            audit_flags.append("sign_mismatch_raw")
    for f in ext_flags:
        if f == "sign_mismatch":
            audit_flags.append("sign_mismatch_extracted")

    return {
        "scorer_version": SCORER_VERSION,
        "answer_type": resolved_type,
        "raw_answer": raw_str,
        "extracted_answer": ext_str,
        "official_correct": official_ok,
        "extracted_vendored_correct": extracted_vendored_ok,
        # Explicit legacy union key (renamed from ambiguous `extracted_correct`)
        "legacy_union_v1_correct": bool(official_ok or extracted_vendored_ok),
        "audited_raw_correct": audited_raw_ok,
        "audited_extracted_correct": audited_ext_ok,
        "audit_flags": sorted(set(audit_flags)),
    }
