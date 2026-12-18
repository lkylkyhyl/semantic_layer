"""Headless EvoOntology `build-ontology` runner for DABstep using Qwen3.8-27B.

Strictly follows EvoOntology's SKILL.md + ontology-schema.md rules:
- Input: ONLY DABstep context files + answer-free `dev_noans.jsonl` seed questions.
- Zero access to `stratified_100.jsonl` or `golded_401.jsonl`.
- Two-stage execution:
  Stage 1 (Exploration, <=8 turns): explore docs, schemas, and data values.
  Stage 2 (Incremental Commit + Validation repair): save each of the 5 JSON files
    (`evidence`, `terms`, `mappings`, `relations`, `constraints`) via compact tool calls
    and verify `evoontology.validate.validate()` passes.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "external" / "EvoOntology") not in sys.path:
    sys.path.insert(0, str(ROOT / "external" / "EvoOntology"))

from dabstep_eval.llm import ChatClient, SSHTunnel
from dabstep_eval.sandbox import DABstepWorkspace
from evoontology.validate import validate  # type: ignore[import-not-found]


_TOOL_READ_FILE = {
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "Read lines from a context file in ./data (up to 300 lines per call).",
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {"type": "string"},
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
            },
            "required": ["filename"],
        },
    },
}

_TOOL_RUN_SQL = {
    "type": "function",
    "function": {
        "name": "run_sql",
        "description": "Run read-only DuckDB SQL against payments, fees, merchant_data, acquirer_countries, merchant_category_codes.",
        "parameters": {
            "type": "object",
            "properties": {"sql": {"type": "string"}},
            "required": ["sql"],
        },
    },
}

_TOOL_RUN_PYTHON = {
    "type": "function",
    "function": {
        "name": "run_python",
        "description": "Run Python 3 script in read-only sandbox with ./data context files.",
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string"}},
            "required": ["code"],
        },
    },
}

_TOOL_SAVE_PART = {
    "type": "function",
    "function": {
        "name": "save_ontology_part",
        "description": "Save one of the 5 EvoOntology JSON files (`evidence`, `terms`, `mappings`, `relations`, or `constraints`).",
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["evidence", "terms", "mappings", "relations", "constraints"],
                },
                "records": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["kind", "records"],
        },
    },
}

_TOOL_VALIDATE = {
    "type": "function",
    "function": {
        "name": "validate_ontology",
        "description": "Validate that all 5 JSON files exist, parse, and resolve cross-references cleanly.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}


def _init_store(out_root: Path) -> Path:
    out_root.mkdir(parents=True, exist_ok=True)
    vdir = out_root / "versions" / "ontology_v0"
    vdir.mkdir(parents=True, exist_ok=True)
    (out_root / "active.json").write_text(json.dumps({"active_version": "ontology_v0"}, indent=2), encoding="utf-8")
    return vdir


def main() -> int:
    parser = argparse.ArgumentParser(description="Build EvoOntology store for DABstep")
    parser.add_argument("--out-root", default=str(ROOT / "runs" / "dabstep_evo_store"))
    parser.add_argument("--seed", default=str(ROOT / "data" / "dabstep" / "tasks" / "dev_noans.jsonl"))
    parser.add_argument("--explore-turns", type=int, default=8)
    parser.add_argument("--commit-turns", type=int, default=10)
    parser.add_argument("--model", default="qwen3.8-27b-fp8")
    parser.add_argument("--local-port", type=int, default=18181)
    args = parser.parse_args()

    out_root = Path(args.out_root)
    vdir = _init_store(out_root)
    ws = DABstepWorkspace()
    seed_rows = [json.loads(l) for l in open(args.seed, encoding="utf-8") if l.strip()]
    seed_text = "\n".join(f"- [{r['task_id']}] ({r['level']}) {r['question']}" for r in seed_rows)

    sys_prompt = (
        "You are executing EvoOntology's `build-ontology` workflow.\n"
        "Construct a reusable, evidence-grounded ontology layer under EvoOntology's five-record schema:\n"
        "1. `evidence.json`: [{id, source, query, result, validation_method}]\n"
        "2. `terms.json`: [{id, name, type (concept|metric|entity|dimension|category), definition, scope, aliases, evidence: [ev_id]}]\n"
        "3. `mappings.json`: [{id, term_id, database_source, table, column, semantic_filter, aggregation_semantics, grain, evidence_refs: [ev_id]}]\n"
        "4. `relations.json`: [{id, source (term_id), relation_type (association|hierarchy|composition|equivalence|derivation), target (term_id), connection_condition, description, evidence: [ev_id]}]\n"
        "5. `constraints.json`: [{id, target (term_id or mapping_id), constraint_type (enum_semantics|data_quality|business_rule|unit|scope), trigger_keywords: [...], severity (block|warn|info), scope, confidence, description, evidence: [ev_id]}]\n\n"
        "STRICT EvoOntology SKILL.md RULES:\n"
        "- Do NOT embed SQL templates, WHERE clauses, or question-specific answers in semantic fields.\n"
        "- Every evidence id referenced MUST exist in `evidence.json`.\n"
        "- Every `relation.source/target`, `mapping.term_id`, `constraint.target` MUST resolve to valid ids.\n"
        "- Explore docs (`manual.md`, `payments-readme.md`) and probe real data (`fees.json`, `merchant_data.json`, `payments`) first.\n"
        "- Save each part incrementally using `save_ontology_part` in order: evidence -> terms -> mappings -> relations -> constraints, then call `validate_ontology`."
    )

    files_desc = "\n".join(f"- {f['name']} ({f['size_bytes']} bytes)" for f in ws.list_files())
    user_prompt = (
        f"Data workspace files in `./data` (DuckDB tables: payments, fees, merchant_data, "
        f"acquirer_countries, merchant_category_codes):\n{files_desc}\n\n"
        f"Seed Workload Questions (answers withheld):\n{seed_text}\n\n"
        f"Explore for up to {args.explore_turns} turns, then save the 5 JSON files incrementally and call `validate_ontology`."
    )

    explore_tools = [_TOOL_READ_FILE, _TOOL_RUN_SQL, _TOOL_RUN_PYTHON, _TOOL_SAVE_PART, _TOOL_VALIDATE]
    commit_tools = [_TOOL_SAVE_PART, _TOOL_VALIDATE]
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": user_prompt},
    ]

    saved_parts: dict[str, int] = {}
    trace: list[dict[str, Any]] = []
    t0 = time.time()
    saved_ok = False
    total_turns = args.explore_turns + args.commit_turns

    with SSHTunnel(local_port=args.local_port) as endpoint_url:
        client = ChatClient(endpoint_url, model=args.model, enable_thinking=False, timeout=360.0, max_retries=2)
        for turn in range(1, total_turns + 1):
            in_commit = turn > args.explore_turns
            tools = commit_tools if in_commit else explore_tools
            if turn == args.explore_turns + 1:
                missing_parts = [k for k in ("evidence", "terms", "mappings", "relations", "constraints") if k not in saved_parts]
                messages.append({
                    "role": "user",
                    "content": (
                        "Exploration budget finished. Do NOT explore more. "
                        f"Save the remaining parts ONE AT A TIME via `save_ontology_part` (next: `{missing_parts[0]}`). "
                        "Keep to 8-12 concise records per file with short 1-sentence descriptions. "
                        "Once all 5 are saved, call `validate_ontology`."
                    ),
                })

            print(f"[build_evo] turn {turn}/{total_turns} (commit={in_commit}, saved={list(saved_parts.keys())})...", flush=True)
            resp = client.complete(messages, tools=tools, max_tokens=2500, temperature=0.0)
            if not resp["ok"]:
                print(f"[build_evo] LLM error: {resp.get('error')}", flush=True)
                continue

            msg = resp["message"]
            tcalls = resp["tool_calls"]
            entry: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
            if tcalls:
                entry["tool_calls"] = tcalls
            messages.append(entry)

            if not tcalls:
                trace.append({"turn": turn, "assistant": resp["content"][:400]})
                missing_parts = [k for k in ("evidence", "terms", "mappings", "relations", "constraints") if k not in saved_parts]
                nudge = (
                    f"Call `save_ontology_part` for next missing part `{missing_parts[0]}`."
                    if missing_parts
                    else "All 5 parts saved. Call `validate_ontology` now."
                )
                messages.append({"role": "user", "content": nudge})
                continue

            turn_tools = []
            for tc in tcalls:
                fn = tc.get("function", {})
                tname = str(fn.get("name", ""))
                try:
                    pargs = json.loads(fn.get("arguments") or "{}")
                except Exception as exc:
                    pargs = {}
                    obs = f"JSON_PARSE_ERROR: {exc}"
                else:
                    if tname == "read_file":
                        obs = ws.read_file(str(pargs.get("filename", "")), int(pargs.get("start_line", 1) or 1), int(pargs.get("end_line", 250) or 250))
                    elif tname == "run_sql":
                        obs = ws.run_sql(str(pargs.get("sql", "")))
                    elif tname == "run_python":
                        obs = json.dumps(ws.run_python(str(pargs.get("code", ""))), ensure_ascii=False)
                    elif tname == "save_ontology_part":
                        kind = str(pargs.get("kind", "")).strip()
                        recs = pargs.get("records") or []
                        if kind in ("evidence", "terms", "mappings", "relations", "constraints"):
                            (vdir / f"{kind}.json").write_text(json.dumps(recs, ensure_ascii=False, indent=2), encoding="utf-8")
                            saved_parts[kind] = len(recs)
                            obs = json.dumps({"saved": kind, "count": len(recs), "saved_parts": saved_parts})
                            print(f"  [build_evo] saved {kind}.json ({len(recs)} records)", flush=True)
                        else:
                            obs = f"ERROR: invalid kind {kind!r}"
                    elif tname == "validate_ontology":
                        report = validate(str(out_root), version="ontology_v0")
                        saved_ok = bool(report.get("passed"))
                        obs = json.dumps({"validation": report, "counts": saved_parts}, ensure_ascii=False)
                        print(f"  [build_evo] validate passed={saved_ok} errors={report.get('errors')}", flush=True)
                    else:
                        obs = f"Unknown tool: {tname}"
                print(f"  [build_evo] tool={tname} obs_len={len(obs)}", flush=True)
                turn_tools.append({"tool": tname, "obs": obs[:500]})
                messages.append({"role": "tool", "tool_call_id": tc.get("id", f"call_{turn}"), "content": obs})
            trace.append({"turn": turn, "tools": turn_tools})
            if saved_ok:
                break

        meta = {
            "model": args.model,
            "elapsed_s": round(time.time() - t0, 2),
            "saved_ok": saved_ok,
            "saved_parts": saved_parts,
            "usage": client.usage.to_dict(),
            "trace": trace,
        }

    (out_root / "build_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[build_evo] Done in {time.time()-t0:.1f}s | saved_ok={saved_ok} | parts={saved_parts}", flush=True)
    return 0 if saved_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
