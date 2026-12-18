"""Version 2 (`C 格式修正` / `c_format_fixed`): strictly semantics-preserving datatype/format normalization.

Implements plan.md Section 3 & Section 5:
- Operates ONLY on frozen archived `C 原版` predictions (never mutating `full_runs/`).
- Only normalizes explicit, supported XSD datatype equivalents in `data_properties[*].datatype`
  into valid angle-bracketed `<http://www.w3.org/2001/XMLSchema#<T>>` IRIs.
- Preserves already-valid values untouched; NEVER guesses unknown types; NEVER alters `classes`,
  `object_properties`, `join`, or `condition`.
- Archives `original.json`, `changes.json`, and `normalized.json` per scenario.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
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
from .common import PROJECT, atomic_json, project_output, sha256_file
from .repair_common import compute_run_provenance, sha256_json

XSD_PREFIX = "http://www.w3.org/2001/XMLSchema#"

# Explicit, unambiguous XSD local-name map (case-folded -> canonical XSD local name).
# Never guesses arbitrary or unknown domain types.
EXPLICIT_XSD_TYPES: dict[str, str] = {
    "string": "string",
    "boolean": "boolean",
    "integer": "integer",
    "int": "int",
    "long": "long",
    "short": "short",
    "byte": "byte",
    "decimal": "decimal",
    "float": "float",
    "double": "double",
    "date": "date",
    "datetime": "dateTime",
    "time": "time",
    "anyuri": "anyURI",
    "nonnegativeinteger": "nonNegativeInteger",
    "positiveinteger": "positiveInteger",
    "unsignedint": "unsignedInt",
    "unsignedlong": "unsignedLong",
    "gyear": "gYear",
    "gyearmonth": "gYearMonth",
    "duration": "duration",
    "hexbinary": "hexBinary",
    "base64binary": "base64Binary",
}

_VALID_BRACKETED_XSD = re.compile(r"^<http://www\.w3\.org/2001/XMLSchema#[A-Za-z][A-Za-z0-9_]*>$")


def normalize_xsd_datatype(raw: Any) -> tuple[Any, str | None]:
    """Return `(normalized_value, change_reason)` for explicit supported XSD datatype forms.

    Preserves valid values untouched and leaves unsupported/unknown values unchanged (no guessing).
    """
    if not isinstance(raw, str):
        return raw, None
    s = raw.strip()
    if _VALID_BRACKETED_XSD.match(s):
        return s, None
    # 1. Bare full XSD IRI without `<...>`
    if s.startswith(XSD_PREFIX):
        local = s[len(XSD_PREFIX):]
        canon = EXPLICIT_XSD_TYPES.get(local.casefold())
        if canon:
            return f"<{XSD_PREFIX}{canon}>", "wrapped_bare_xsd_iri"
        return raw, None
    # 2. Prefixed `xsd:<type>` (optionally wrapped in `<...>`)
    unwrapped = s[1:-1] if s.startswith("<") and s.endswith(">") else s
    if unwrapped.lower().startswith("xsd:"):
        local = unwrapped.split(":", 1)[1]
        canon = EXPLICIT_XSD_TYPES.get(local.casefold())
        if canon:
            return f"<{XSD_PREFIX}{canon}>", "expanded_xsd_prefix"
        return raw, None
    # 3. Explicit short XSD primitive type name (e.g., "string", "integer", "dateTime")
    canon = EXPLICIT_XSD_TYPES.get(s.casefold())
    if canon:
        return f"<{XSD_PREFIX}{canon}>", "expanded_short_xsd_type"
    return raw, None


def normalize_burr_prediction(pred: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Normalize ONLY explicit XSD datatype fields in `data_properties`, preserving all semantics."""
    out = copy.deepcopy(pred)
    changes: list[dict[str, Any]] = []
    dps = out.get("data_properties")
    if isinstance(dps, list):
        for idx, dp in enumerate(dps):
            if not isinstance(dp, dict) or "datatype" not in dp:
                continue
            before = dp["datatype"]
            after, reason = normalize_xsd_datatype(before)
            if reason is not None and after != before:
                dp["datatype"] = after
                changes.append(
                    {
                        "path": f"data_properties[{idx}].datatype",
                        "property": dp.get("property"),
                        "belongsToClassMap": dp.get("belongsToClassMap") or dp.get("belongsToClass"),
                        "before": before,
                        "after": after,
                        "reason": reason,
                    }
                )
    return out, changes


def run_burr_c_format_fixed(
    *,
    source_c_root: Path,
    out_root: Path,
    burr_root: Path = BURR_REPO_DEFAULT,
    scenario_ids: list[str] | None = None,
    workers: int = 4,
) -> dict[str, Any]:
    """Evaluate Version 2 (`c_format_fixed`) across frozen archived `C 原版` Burr predictions."""
    out_root = project_output(out_root)
    source_c_root = Path(source_c_root).resolve()
    burr_root = Path(burr_root).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    scenarios = discover_burr_scenarios(burr_root)
    if scenario_ids:
        sf = set(scenario_ids)
        scenarios = [s for s in scenarios if s.scenario_id in sf]

    # Read archived C records to preserve original statuses on non-format failures (no_output, parse_error, etc.)
    orig_records = {
        r["scenario_id"]: r
        for r in [json.loads(l) for l in (source_c_root / "records.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    }

    inputs_manifest = {
        sc.scenario_id: (
            sha256_file(source_c_root / "runs" / sc.scenario_id / "mapping.json")
            if (source_c_root / "runs" / sc.scenario_id / "mapping.json").is_file()
            else None
        )
        for sc in scenarios
    }
    prov = compute_run_provenance(
        suite="burr",
        arm="c_format_fixed",
        inputs_digest=sha256_json(inputs_manifest),
        model="none-deterministic-normalizer",
        prompt_text="",
        helper_digests={},
        budget_cfg={"llm_calls": 0},
        code_files=[Path(__file__), Path(__file__).with_name("burr_harness.py"), Path(__file__).with_name("repair_common.py")],
        validator_files=[],
        extra_config={"source_c_root": str(source_c_root)},
    )
    atomic_json(out_root / "provenance.json", prov)

    def _process(sc: BurrScenario) -> dict[str, Any]:
        orig_rec = orig_records.get(sc.scenario_id, {})
        orig_status = (orig_rec.get("run") or {}).get("status", "missing")
        src_map = source_c_root / "runs" / sc.scenario_id / "mapping.json"
        run_dir = out_root / "runs" / sc.scenario_id
        run_dir.mkdir(parents=True, exist_ok=True)

        if not src_map.is_file() or orig_status in {"no_output", "timeout"} or str(orig_status).startswith("parse_error"):
            atomic_json(run_dir / "changes.json", {"changed": False, "reason": f"preserved_{orig_status}", "edits": []})
            return {
                "run_signature": prov["run_signature"],
                "baseline": "c_format_fixed",
                "scenario_id": sc.scenario_id,
                "split": sc.split,
                "category": sc.category,
                "original_status": orig_status,
                "changes_count": 0,
                "run": {"status": orig_status, "seconds": 0.0, "usage": None},
                "score": copy.deepcopy(orig_rec.get("score") or _failed_score(orig_status)),
            }

        raw_pred = json.loads(src_map.read_text(encoding="utf-8"))
        norm_pred, edits = normalize_burr_prediction(raw_pred)
        atomic_json(run_dir / "original.json", raw_pred)
        atomic_json(run_dir / "changes.json", {"changed": bool(edits), "edits": edits})
        atomic_json(run_dir / "normalized.json", norm_pred)

        if not edits:
            # Exact original prediction -> keep original score verbatim or re-score identically
            score = score_burr_prediction(burr_root, sc, norm_pred) if raw_pred.get("classes") else _failed_score("empty_classes")
        else:
            score = score_burr_prediction(burr_root, sc, norm_pred) if norm_pred.get("classes") else _failed_score("empty_classes")

        status = "ok" if score.get("valid") else "invalid_prediction"
        return {
            "run_signature": prov["run_signature"],
            "artifact_sha256": sha256_file(run_dir / "normalized.json"),
            "original_sha256": sha256_file(run_dir / "original.json"),
            "baseline": "c_format_fixed",
            "scenario_id": sc.scenario_id,
            "split": sc.split,
            "category": sc.category,
            "original_status": orig_status,
            "changes_count": len(edits),
            "run": {"status": status, "seconds": 0.0, "usage": None},
            "score": score,
        }

    records_out: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_process, sc): sc for sc in scenarios}
        for fut in as_completed(futs):
            records_out.append(fut.result())

    records_out.sort(key=lambda r: r["scenario_id"])
    with (out_root / "records.jsonl").open("w", encoding="utf-8") as fh:
        for r in records_out:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    agg = _aggregate_burr_scores(records_out)
    # Add overall_all58 macro average explicitly for clarity alongside real_world & micro_all
    all_map = round(sum(r["score"]["mapping_based"]["macro_f1"] for r in records_out) / len(records_out), 4)
    all_name = round(sum(r["score"]["name_based"]["macro_f1"] for r in records_out) / len(records_out), 4)
    agg["overall_macro_f1"] = {"mapping_based": all_map, "name_based": all_name}
    agg["run_signature"] = prov["run_signature"]
    agg["changed_scenarios"] = [r["scenario_id"] for r in records_out if r["changes_count"] > 0]
    agg["recovered_valid"] = [
        r["scenario_id"] for r in records_out if r["original_status"] != "ok" and r["score"].get("valid")
    ]
    atomic_json(out_root / "burr_summary.json", agg)
    return agg


def main() -> int:
    ap = argparse.ArgumentParser(description="Run Version 2 (c_format_fixed) deterministic normalizer on Burr")
    ap.add_argument(
        "--source-c-root",
        default=str(PROJECT / "full_runs" / "burr_full58" / "coding_agent_27b"),
    )
    ap.add_argument("--out-root", required=True)
    ap.add_argument("--burr-root", default=str(BURR_REPO_DEFAULT))
    ap.add_argument("--scenarios", nargs="*", default=None)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    res = run_burr_c_format_fixed(
        source_c_root=Path(args.source_c_root),
        out_root=Path(args.out_root),
        burr_root=Path(args.burr_root),
        scenario_ids=args.scenarios,
        workers=args.workers,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
