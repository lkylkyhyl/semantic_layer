"""Agent runners for DABstep evaluation:
1. Direct-Python-DuckDB ReAct (`direct_py`)
2. Google Research DS-STAR (`ds_star`) adapted cleanly for Qwen3.8-27B
3. EvoOntology MCP + DuckDB SQL (`evo_sql`) and Python+DuckDB (`evo_py`)
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from .llm import ChatClient
from .sandbox import DABstepWorkspace

_EXTERNAL = Path(__file__).resolve().parents[1] / "external"
if str(_EXTERNAL / "EvoOntology") not in sys.path:
    sys.path.insert(0, str(_EXTERNAL / "EvoOntology"))

# Load ds-star prompts via explicit path so module name `agents` never collides with dabstep_eval.agents
_ds_prompts_spec = importlib.util.spec_from_file_location(
    "ds_star_prompts",
    str(_EXTERNAL / "ds-star" / "agents" / "prompts.py"),
)
assert _ds_prompts_spec and _ds_prompts_spec.loader
ds_prompts = importlib.util.module_from_spec(_ds_prompts_spec)
_ds_prompts_spec.loader.exec_module(ds_prompts)

from evoontology.runtime.runtime import SemanticLayer  # type: ignore[import-not-found]


# ---------------------------------------------------------------------------
# Tool definitions (OpenAI function calling)
# ---------------------------------------------------------------------------

_TOOL_LIST_FILES = {
    "type": "function",
    "function": {
        "name": "list_files",
        "description": "List all available context files and sizes in ./data.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}

_TOOL_READ_FILE = {
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "Read a line slice from a context file in ./data (up to 300 lines per call).",
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "File name such as manual.md or fees.json"},
                "start_line": {"type": "integer", "description": "1-based start line"},
                "end_line": {"type": "integer", "description": "1-based inclusive end line"},
            },
            "required": ["filename"],
        },
    },
}

_TOOL_RUN_PYTHON = {
    "type": "function",
    "function": {
        "name": "run_python",
        "description": (
            "Execute a self-contained Python 3 script in an isolated sandbox where `./data` "
            "contains all context files (payments.csv, fees.json, merchant_data.json, "
            "acquirer_countries.csv, merchant_category_codes.csv, manual.md, payments-readme.md) "
            "and env var DABSTEP_DUCKDB_PATH points to a read-only DuckDB file."
        ),
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string", "description": "Complete Python script to run."}},
            "required": ["code"],
        },
    },
}

_TOOL_RUN_SQL = {
    "type": "function",
    "function": {
        "name": "run_sql",
        "description": (
            "Execute a read-only DuckDB SQL query against tables: "
            "payments, fees, merchant_data, acquirer_countries, merchant_category_codes."
        ),
        "parameters": {
            "type": "object",
            "properties": {"sql": {"type": "string", "description": "DuckDB SQL query"}},
            "required": ["sql"],
        },
    },
}

HARNESS_VERSION = "v2_clean_delivery_20261203_r4"

_TOOL_BROWSE_SEMANTICS = {
    "type": "function",
    "function": {
        "name": "browse_semantics",
        "description": "Discover semantic concepts, catalog entries, or entities in the semantic layer relevant to an analytical need.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "kind": {"type": "string", "enum": ["term", "mapping", "relation", "constraint", "all"]},
                "limit": {"type": "integer"},
            },
            "required": ["query"],
        },
    },
}

_TOOL_RESOLVE_SEMANTICS = {
    "type": "function",
    "function": {
        "name": "resolve_semantics",
        "description": (
            "Resolve selected semantic items to grounded definitions, mappings, relations, constraints, "
            "and supporting evidence. Supports optional pagination offsets/limits when results are truncated."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "mentions": {"type": "array", "items": {"type": "string"}},
                "context": {"type": "string"},
                "passage_offset": {"type": "integer", "description": "Optional character offset inside a truncated passage."},
                "passage_list_offset": {"type": "integer", "description": "Optional start index for linked source passages."},
                "passage_limit": {"type": "integer", "description": "Optional max linked passages per item."},
                "property_offset": {"type": "integer", "description": "Optional start index for class properties."},
                "property_limit": {"type": "integer", "description": "Optional max class properties per item."},
                "restriction_offset": {"type": "integer", "description": "Optional start index for class restrictions."},
                "restriction_limit": {"type": "integer", "description": "Optional max class restrictions per item."},
                "triple_offset": {"type": "integer", "description": "Optional start index for ranked triples."},
                "triple_limit": {"type": "integer", "description": "Optional max ranked triples per item."},
            },
            "required": ["mentions"],
        },
    },
}


# ---------------------------------------------------------------------------
# ReAct runner (`direct_py`, `evo_sql`, `evo_py`)
# ---------------------------------------------------------------------------


def _execute_tool(
    name: str,
    args: dict[str, Any],
    ws: DABstepWorkspace,
    layer: SemanticLayer | None,
) -> str:
    try:
        if name == "list_files":
            return json.dumps(ws.list_files(), ensure_ascii=False)
        if name == "read_file":
            return ws.read_file(
                str(args.get("filename", "")),
                int(args.get("start_line", 1) or 1),
                int(args.get("end_line", 200) or 200),
            )
        if name == "run_python":
            res = ws.run_python(str(args.get("code", "")))
            return json.dumps(res, ensure_ascii=False)
        if name == "run_sql":
            return ws.run_sql(str(args.get("sql", "")))
        if name == "browse_semantics" and layer is not None:
            res = layer.execute("browse_semantics", args)
            return json.dumps(res, ensure_ascii=False, default=str)
        if name == "resolve_semantics" and layer is not None:
            if isinstance(layer, SemanticLayer):
                clean_args = {"mentions": args.get("mentions", []), "context": args.get("context", "")}
                res = layer.execute("resolve_semantics", clean_args)
            else:
                res = layer.execute("resolve_semantics", args)
            return json.dumps(res, ensure_ascii=False, default=str)
        return f"ERROR: Unknown or unavailable tool {name!r}"
    except Exception as exc:
        return f"TOOL_ERROR: {type(exc).__name__}: {exc}"


def _build_react_system_prompt(arm: str, ws: DABstepWorkspace, layer: SemanticLayer | None) -> str:
    files_info = ", ".join(f"{f['name']} ({f['size_bytes']} B)" for f in ws.list_files())
    final_rule = (
        "3. When ready to answer, output ONLY the final answer string strictly matching "
        "the formatting guidelines — no explanation, no prefix, no markdown formatting."
    )
    if arm == "direct_py":
        return (
            "You are an expert financial data analyst answering DABstep questions.\n"
            f"Available files under `./data`: {files_info}.\n"
            "Available DuckDB tables (read-only): payments, fees, merchant_data, "
            "acquirer_countries, merchant_category_codes.\n\n"
            "Instructions:\n"
            "1. Always inspect relevant documentation (`manual.md`, `payments-readme.md`, JSON schemas) "
            "and verify actual data values before finalizing calculations.\n"
            "2. Use `run_python` and/or `run_sql` to compute exact answers. Never guess numbers.\n"
            + final_rule
        )
    if arm == "evo_sql":
        manifest = layer.manifest() if layer is not None else ""
        return (
            "You are an expert financial data analyst answering DABstep questions using a "
            "semantic ontology layer and read-only DuckDB SQL.\n"
            f"{manifest}\n\n"
            "DuckDB tables: payments, fees, merchant_data, acquirer_countries, merchant_category_codes.\n"
            "You also have `read_file` for raw docs if needed, and `run_sql` for DuckDB queries.\n"
            "Instructions:\n"
            "1. Start by calling `browse_semantics` / `resolve_semantics` for key domain concepts.\n"
            "2. Always verify assumptions with `run_sql` before answering.\n"
            + final_rule
        )
    if arm in ("evo_py", "rigor_py", "autoschemakg_py"):
        manifest = layer.manifest() if layer is not None else ""
        return (
            "You are an expert financial data analyst answering DABstep questions using a "
            "semantic ontology layer plus Python and DuckDB.\n"
            f"{manifest}\n\n"
            f"Context files under `./data`: {files_info}.\n"
            "DuckDB tables: payments, fees, merchant_data, acquirer_countries, merchant_category_codes.\n"
            "Instructions:\n"
            "1. Start by calling `browse_semantics` / `resolve_semantics` for key domain concepts.\n"
            "2. Use `run_python` and/or `run_sql` to compute exact answers from the data.\n"
            + final_rule
        )
    raise ValueError(f"Unknown ReAct arm: {arm}")


def run_react_task(
    task: dict[str, Any],
    arm: str,
    client: ChatClient,
    ws: DABstepWorkspace,
    layer: Any | None = None,
    max_turns: int = 10,
) -> dict[str, Any]:
    """Run one task under `direct_py`, `evo_sql`, `evo_py`, `rigor_py`, or `autoschemakg_py`."""
    if arm == "direct_py":
        tools = [_TOOL_LIST_FILES, _TOOL_READ_FILE, _TOOL_RUN_PYTHON, _TOOL_RUN_SQL]
    elif arm == "evo_sql":
        tools = [_TOOL_BROWSE_SEMANTICS, _TOOL_RESOLVE_SEMANTICS, _TOOL_RUN_SQL, _TOOL_READ_FILE]
    elif arm in ("evo_py", "rigor_py", "autoschemakg_py"):
        tools = [_TOOL_BROWSE_SEMANTICS, _TOOL_RESOLVE_SEMANTICS, _TOOL_RUN_PYTHON, _TOOL_RUN_SQL, _TOOL_READ_FILE]
    else:
        raise ValueError(f"Unsupported ReAct arm: {arm}")

    sys_prompt = _build_react_system_prompt(arm, ws, layer)
    user_prompt = (
        f"Question: {task['question']}\n\n"
        f"Formatting Guidelines: {task['guidelines']}\n\n"
        "Output ONLY the exact answer string required by the formatting guidelines."
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": user_prompt},
    ]

    t0 = time.time()
    trace: list[dict[str, Any]] = []
    tool_counts: dict[str, int] = {}
    tool_error_counts: dict[str, int] = {}
    prompt_toks = 0
    comp_toks = 0
    status = "ok"
    final_text = ""
    final_finish_reason: str | None = None
    final_error: str | None = None
    forced_final_used = False
    truncated_call_count = 0

    def _is_tool_error(tname: str, obs: str) -> bool:
        if obs.startswith(("ERROR:", "TOOL_ERROR:", "SQL_ERROR:")):
            return True
        if obs.lstrip().startswith("{"):
            try:
                parsed = json.loads(obs)
                if isinstance(parsed, dict):
                    if tname == "run_python" and int(parsed.get("returncode", 0)) != 0:
                        return True
                    if parsed.get("error"):
                        return True
            except Exception:
                return False
        return False

    for turn in range(1, max_turns + 1):
        resp = client.complete(messages, tools=tools, max_tokens=2048, temperature=0.0)
        prompt_toks += resp["prompt_tokens"]
        comp_toks += resp["completion_tokens"]
        turn_fr = resp.get("finish_reason")
        if turn_fr == "length":
            truncated_call_count += 1
        if not resp["ok"]:
            status = "llm_error"
            final_finish_reason = resp.get("finish_reason", "error")
            final_error = resp.get("error")
            trace.append({"turn": turn, "finish_reason": final_finish_reason, "error": final_error})
            break

        msg = resp["message"]
        tcalls = resp["tool_calls"]
        assistant_entry: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
        if tcalls:
            assistant_entry["tool_calls"] = tcalls
        messages.append(assistant_entry)

        if not tcalls:
            final_text = resp["content"]
            final_finish_reason = turn_fr
            trace.append({"turn": turn, "finish_reason": turn_fr, "assistant": final_text})
            break

        turn_tools = []
        for tc in tcalls:
            fn = tc.get("function", {})
            tname = str(fn.get("name", ""))
            raw_args = fn.get("arguments") or "{}"
            parse_err: str | None = None
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                if not isinstance(parsed_args, dict):
                    parse_err = f"Expected JSON object for tool arguments, got {type(parsed_args).__name__}"
                    parsed_args = {}
            except Exception as exc:
                parse_err = f"{type(exc).__name__}: {exc}"
                parsed_args = {}
            tool_counts[tname] = tool_counts.get(tname, 0) + 1
            if parse_err is not None:
                obs = f"TOOL_ERROR: Invalid JSON arguments for {tname}: {parse_err}"
                tool_error_counts[f"{tname}:invalid_json"] = tool_error_counts.get(f"{tname}:invalid_json", 0) + 1
            else:
                obs = _execute_tool(tname, parsed_args, ws, layer)
                if _is_tool_error(tname, obs):
                    tool_error_counts[tname] = tool_error_counts.get(tname, 0) + 1
            turn_tools.append({
                "tool": tname,
                "args": parsed_args,
                "arg_parse_error": parse_err,
                "obs_chars": len(obs),
                # Full `obs` is passed to the LLM; this flag indicates trace-log preview truncation only
                "trace_log_truncated": len(obs) > 1500,
                "output": obs[:1500],
            })
            messages.append({
                "role": "tool",
                "tool_call_id": tc.get("id", f"call_{turn}_{tname}"),
                "content": obs,
            })
        trace.append({"turn": turn, "finish_reason": turn_fr, "assistant": resp["content"], "tools": turn_tools})
    else:
        status = "hit_turn_limit"
        forced_final_used = True
        # Force one final answer strictly matching the same pure-answer protocol (no conflicting prefix, full 2048 token budget)
        messages.append({
            "role": "user",
            "content": (
                "You reached the tool budget. Output ONLY the exact final answer string strictly matching "
                "the formatting guidelines — no prefix, no explanation, no markdown formatting."
            ),
        })
        resp = client.complete(messages, tools=None, max_tokens=2048, temperature=0.0)
        prompt_toks += resp["prompt_tokens"]
        comp_toks += resp["completion_tokens"]
        final_finish_reason = resp.get("finish_reason")
        if final_finish_reason == "length":
            truncated_call_count += 1
        if not resp["ok"]:
            status = "hit_turn_limit_llm_error"
            final_error = resp.get("error")
            final_text = ""
        else:
            final_text = resp["content"]
        trace.append({
            "turn": max_turns + 1,
            "finish_reason": final_finish_reason,
            "forced_final_ok": bool(resp["ok"]),
            "forced_final": final_text,
            "error": final_error,
        })

    return {
        "task_id": str(task["task_id"]),
        "level": task.get("level"),
        "family": task.get("family"),
        "arm": arm,
        "harness_version": HARNESS_VERSION,
        "status": status,
        "forced_final_used": forced_final_used,
        "final_finish_reason": final_finish_reason,
        "final_truncation_detected": final_finish_reason == "length",
        "any_call_truncated": truncated_call_count > 0,
        "truncated_call_count": truncated_call_count,
        "final_error": final_error,
        "raw_answer": final_text,
        "turns": len(trace),
        "tool_counts": tool_counts,
        "tool_error_counts": tool_error_counts,
        "prompt_tokens": prompt_toks,
        "completion_tokens": comp_toks,
        "elapsed_s": round(time.time() - t0, 2),
        "trace": trace,
    }


# ---------------------------------------------------------------------------
# DS-STAR runner (`ds_star`) using upstream prompts with deadlock-free bounds
# ---------------------------------------------------------------------------


class _DSConfig:
    def __init__(self, task_name: str = "DABStep", debug_round: int = 3, max_round: int = 4) -> None:
        self.task = task_name
        self.debug_round = debug_round
        self.max_round = max_round


def _extract_python_block(text: str) -> str:
    m = re.search(r"```python\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    m2 = re.search(r"```\s*(.*?)```", text, flags=re.DOTALL)
    if m2:
        return m2.group(1).strip()
    return text.strip()


def _ds_context_manifest_sha(ws: DABstepWorkspace) -> str:
    h = hashlib.sha256()
    for p in sorted(ws.context_dir.iterdir(), key=lambda x: x.name):
        if p.is_file():
            st = p.stat()
            h.update(f"{p.name}:{st.st_size}:".encode("utf-8"))
            with open(p, "rb") as fh:
                while True:
                    chunk = fh.read(1 << 20)
                    if not chunk:
                        break
                    h.update(chunk)
    return h.hexdigest()


def _ds_complete(
    client: ChatClient,
    prompt: str,
    stats: dict[str, Any],
    max_tokens: int = 2048,
) -> dict[str, Any]:
    resp = client.complete([{"role": "user", "content": prompt}], max_tokens=max_tokens, temperature=0.0)
    stats["prompt_tokens"] += int(resp.get("prompt_tokens", 0))
    stats["completion_tokens"] += int(resp.get("completion_tokens", 0))
    fr = resp.get("finish_reason")
    stats["finish_reasons"].append(fr)
    if fr == "length":
        stats["truncated_call_count"] += 1
    if not resp.get("ok"):
        stats["llm_errors"].append(str(resp.get("error") or "unknown_llm_error"))
    return resp


def _parse_ds_verdict(resp: dict[str, Any]) -> str:
    """Return explicit verifier enum: 'yes', 'no', or 'error_or_ambiguous'."""
    if not resp.get("ok"):
        return "error_or_ambiguous"
    txt = (resp.get("content") or "").strip().lower()
    if not txt:
        return "error_or_ambiguous"
    if re.search(r"\bno\b", txt):
        return "no"
    if re.search(r"\byes\b", txt):
        return "yes"
    return "error_or_ambiguous"


def ds_star_analytics_cache_ready(cache_dir: Path, ws: DABstepWorkspace, model_name: str) -> dict[str, str] | None:
    """Return complete cached analytics dict if provenance matches and every context file is present, else None."""
    meta_path = cache_dir / "analytics_meta.json"
    if not meta_path.is_file():
        return None
    try:
        prev_meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    ctx_sha = _ds_context_manifest_sha(ws)
    if prev_meta.get("model") != model_name or prev_meta.get("context_manifest_sha256") != ctx_sha:
        return None
    filenames = [f["name"] for f in ws.list_files()]
    contexts: dict[str, str] = {}
    for fname in filenames:
        out_file = cache_dir / f"{fname}.txt"
        if not out_file.is_file() or out_file.stat().st_size == 0:
            return None
        txt = out_file.read_text(encoding="utf-8")
        if txt.startswith("[Analyzer failed"):
            return None
        contexts[fname] = txt
    return contexts


def build_ds_star_analytics(
    client: ChatClient,
    ws: DABstepWorkspace,
    cache_dir: Path,
    debug_round: int = 3,
    *,
    strict: bool = True,
) -> dict[str, str]:
    """Run DS-STAR's Analyzer agent in parallel across all context files with provenance-bound caching.

    When `strict=True` (default), any analyzer LLM or execution failure raises `RuntimeError`
    rather than silently injecting preview fallbacks or leaving partial uncached files.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    ctx_sha = _ds_context_manifest_sha(ws)
    model_name = getattr(client, "model", "unknown")

    ready = ds_star_analytics_cache_ready(cache_dir, ws, model_name)
    if ready is not None:
        return ready

    meta_path = cache_dir / "analytics_meta.json"
    cache_valid = False
    if meta_path.is_file():
        try:
            prev_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            cache_valid = (
                prev_meta.get("model") == model_name
                and prev_meta.get("context_manifest_sha256") == ctx_sha
            )
        except Exception:
            cache_valid = False

    if not cache_valid:
        for stale in cache_dir.glob("*.txt"):
            stale.unlink(missing_ok=True)
        meta_path.unlink(missing_ok=True)

    cfg = _DSConfig(debug_round=debug_round)
    filenames = [f["name"] for f in ws.list_files()]
    contexts: dict[str, str] = {}
    missing: list[str] = []

    for fname in filenames:
        out_file = cache_dir / f"{fname}.txt"
        if cache_valid and out_file.is_file() and out_file.stat().st_size > 0:
            txt = out_file.read_text(encoding="utf-8")
            if not txt.startswith("[Analyzer failed"):
                contexts[fname] = txt
                continue
        missing.append(fname)

    failures: dict[str, str] = {}

    def _analyze_one(fname: str) -> tuple[str, str, str | None]:
        stats: dict[str, Any] = {"prompt_tokens": 0, "completion_tokens": 0, "finish_reasons": [], "truncated_call_count": 0, "llm_errors": []}
        print(f"  [ds_star.analyzer] analyzing {fname}...", flush=True)
        prompt = ds_prompts.code_for_analyze(cfg, f"./data/{fname}")
        r_init = _ds_complete(client, prompt, stats)
        code = _extract_python_block(r_init["content"]) if r_init["ok"] else ""
        print(f"  [ds_star.analyzer] {fname} code_chars={len(code)}, running python...", flush=True)
        res = ws.run_python(code) if code else {"returncode": 1, "stdout": "", "stderr": r_init.get("error") or "Empty LLM code response"}
        print(f"  [ds_star.analyzer] {fname} initial rc={res['returncode']}", flush=True)
        dround = 0
        while res["returncode"] != 0 and dround < debug_round:
            r_bug = _ds_complete(client, ds_prompts.bug_summarization(cfg, fname, res["stderr"]), stats, max_tokens=512)
            if not r_bug["ok"]:
                break
            r_dbg = _ds_complete(client, ds_prompts.debug_for_analyze(cfg, code, r_bug["content"]), stats)
            if not r_dbg["ok"]:
                break
            code = _extract_python_block(r_dbg["content"])
            res = ws.run_python(code) if code else {"returncode": 1, "stdout": "", "stderr": "Empty LLM code response"}
            dround += 1
            print(f"  [ds_star.analyzer] {fname} debug {dround} rc={res['returncode']}", flush=True)

        if res["returncode"] == 0 and res["stdout"].strip():
            desc = res["stdout"].strip()
            (cache_dir / f"{fname}.txt").write_text(desc, encoding="utf-8")
            return fname, desc, None
        err_reason = "; ".join(stats["llm_errors"]) if stats["llm_errors"] else f"rc={res['returncode']}: {res['stderr'][:200]}"
        desc = f"[Analyzer failed ({err_reason}); preview]\n" + ws.read_file(fname, 1, 120)
        return fname, desc, err_reason

    if missing:
        with ThreadPoolExecutor(max_workers=min(7, len(missing))) as pool:
            for fname, desc, err in pool.map(_analyze_one, missing):
                contexts[fname] = desc
                if err is not None:
                    failures[fname] = err

    if failures and strict:
        raise RuntimeError(f"DS-STAR analyzer failed on {len(failures)} file(s): {failures}")

    meta_path.write_text(
        json.dumps(
            {
                "model": model_name,
                "context_manifest_sha256": ctx_sha,
                "files": sorted(contexts.keys()),
                "failed_files": failures,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return contexts


def _run_ds_coder(
    cfg: _DSConfig,
    client: ChatClient,
    ws: DABstepWorkspace,
    prompt: str,
    filenames: list[str],
    contexts: list[str],
    stats: dict[str, Any],
) -> tuple[str, str, int, str | None]:
    """Bounded DS-STAR coder + debug loop with explicit LLM error propagation."""
    r0 = _ds_complete(client, prompt, stats)
    if not r0["ok"]:
        return f"LLM_ERROR: {r0.get('error')}", "", -2, str(r0.get("error") or "llm_error")
    code = _extract_python_block(r0["content"])
    res = ws.run_python(code) if code else {"returncode": 1, "stdout": "", "stderr": "Empty LLM code response"}
    dround = 0
    while res["returncode"] != 0 and dround < cfg.debug_round:
        r_bug = _ds_complete(client, ds_prompts.bug_summarization(cfg, "intermediate", res["stderr"]), stats, max_tokens=512)
        if not r_bug["ok"]:
            return f"LLM_ERROR: {r_bug.get('error')}", code, -2, str(r_bug.get("error") or "llm_error")
        r_dbg = _ds_complete(
            client,
            ds_prompts.debug_with_context(cfg, code, r_bug["content"], filenames, contexts),
            stats,
        )
        if not r_dbg["ok"]:
            return f"LLM_ERROR: {r_dbg.get('error')}", code, -2, str(r_dbg.get("error") or "llm_error")
        code = _extract_python_block(r_dbg["content"])
        res = ws.run_python(code) if code else {"returncode": 1, "stdout": "", "stderr": "Empty LLM code response"}
        dround += 1
    out = res["stdout"] if res["returncode"] == 0 else f"EXEC_ERROR (rc={res['returncode']}): {res['stderr']}"
    return out, code, res["returncode"], None


def run_ds_star_task(
    task: dict[str, Any],
    client: ChatClient,
    ws: DABstepWorkspace,
    analytics: dict[str, str],
    max_round: int = 4,
    debug_round: int = 3,
) -> dict[str, Any]:
    """Execute one DABstep task with DS-STAR (bounded rounds, full error/truncation propagation)."""
    t0 = time.time()
    cfg = _DSConfig(debug_round=debug_round, max_round=max_round)
    filenames = sorted(analytics.keys())
    contexts = [analytics[f] for f in filenames]
    stats: dict[str, Any] = {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "finish_reasons": [],
        "truncated_call_count": 0,
        "llm_errors": [],
    }
    trace: list[dict[str, Any]] = []

    question = task["question"]
    guidelines = task["guidelines"]

    def _abort_record(err_msg: str) -> dict[str, Any]:
        last_fr = stats["finish_reasons"][-1] if stats["finish_reasons"] else "error"
        return {
            "task_id": str(task["task_id"]),
            "level": task.get("level"),
            "family": task.get("family"),
            "arm": "ds_star",
            "harness_version": HARNESS_VERSION,
            "status": "llm_error",
            "forced_final_used": False,
            "final_finish_reason": last_fr,
            "final_truncation_detected": False,
            "any_call_truncated": stats["truncated_call_count"] > 0,
            "truncated_call_count": stats["truncated_call_count"],
            "final_error": err_msg,
            "raw_answer": "",
            "turns": len(trace),
            "tool_counts": {"ds_star_rounds": len(trace)},
            "prompt_tokens": stats["prompt_tokens"],
            "completion_tokens": stats["completion_tokens"],
            "elapsed_s": round(time.time() - t0, 2),
            "trace": trace,
        }

    # Step 1: Initial plan + code + verify
    r_plan1 = _ds_complete(client, ds_prompts.initial_plan(cfg, question, filenames, contexts), stats, max_tokens=512)
    if not r_plan1["ok"]:
        trace.append({"round": 1, "stage": "initial_plan", "error": r_plan1.get("error")})
        return _abort_record(str(r_plan1.get("error") or "initial_plan_llm_error"))
    plan1 = r_plan1["content"]
    plans = [plan1]
    result, code, rc, coder_err = _run_ds_coder(
        cfg,
        client,
        ws,
        ds_prompts.initial_implementation(cfg, plan1, filenames, contexts),
        filenames,
        contexts,
        stats,
    )
    if coder_err is not None:
        trace.append({"round": 1, "stage": "initial_coder", "plan": plan1, "error": coder_err})
        return _abort_record(coder_err)

    r_ver = _ds_complete(client, ds_prompts.verify(cfg, plans, code, result, question), stats, max_tokens=64)
    verdict_enum = _parse_ds_verdict(r_ver)
    trace.append({
        "round": 1,
        "plan": plan1,
        "rc": rc,
        "stdout": result[:1200],
        "verify": r_ver["content"],
        "verify_enum": verdict_enum,
        "verify_ok": bool(r_ver["ok"]),
    })
    if not r_ver["ok"]:
        return _abort_record(str(r_ver.get("error") or "verify_llm_error"))

    rnd = 1
    while verdict_enum != "yes" and rnd < max_round:
        rnd += 1
        r_route = _ds_complete(client, ds_prompts.router(cfg, question, filenames, contexts, plans, result), stats, max_tokens=64)
        if not r_route["ok"]:
            trace.append({"round": rnd, "stage": "router", "error": r_route.get("error")})
            return _abort_record(str(r_route.get("error") or "router_llm_error"))
        routing = r_route["content"].strip()
        m_step = re.search(r"Step\s*(\d+)", routing, flags=re.IGNORECASE)
        if "add" not in routing.lower() and m_step:
            idx = max(1, min(len(plans), int(m_step.group(1))))
            plans = plans[: idx - 1]
        r_nplan = _ds_complete(client, ds_prompts.next_plan(cfg, question, filenames, contexts, plans, result), stats, max_tokens=512)
        if not r_nplan["ok"]:
            trace.append({"round": rnd, "stage": "next_plan", "error": r_nplan.get("error")})
            return _abort_record(str(r_nplan.get("error") or "next_plan_llm_error"))
        nplan = r_nplan["content"]
        plans.append(nplan)
        result, code, rc, coder_err = _run_ds_coder(
            cfg,
            client,
            ws,
            ds_prompts.implement(cfg, plans, filenames, contexts, code),
            filenames,
            contexts,
            stats,
        )
        if coder_err is not None:
            trace.append({"round": rnd, "stage": "coder", "plan": nplan, "error": coder_err})
            return _abort_record(coder_err)
        r_ver = _ds_complete(client, ds_prompts.verify(cfg, plans, code, result, question), stats, max_tokens=64)
        verdict_enum = _parse_ds_verdict(r_ver)
        trace.append({
            "round": rnd,
            "routing": routing,
            "plan": nplan,
            "rc": rc,
            "stdout": result[:1200],
            "verify": r_ver["content"],
            "verify_enum": verdict_enum,
            "verify_ok": bool(r_ver["ok"]),
        })
        if not r_ver["ok"]:
            return _abort_record(str(r_ver.get("error") or "verify_llm_error"))

    # Guideline matching (strict formatting, full 2048 token budget + finish_reason & ok check)
    mg_prompt = ds_prompts.match_guideline(cfg, code, result, question, guidelines) + (
        "\n- Output ONLY the exact final answer string matching the guidelines, with no prefix, no explanation, and no markdown fences."
    )
    final_resp = _ds_complete(client, mg_prompt, stats, max_tokens=2048)
    final_finish_reason = final_resp.get("finish_reason")
    final_error = None if final_resp["ok"] else final_resp.get("error")
    final_ans = final_resp["content"] if final_resp["ok"] else ""
    if not final_resp["ok"]:
        ds_status = "llm_error"
    else:
        ds_status = "ok" if rc == 0 else "exec_error"

    return {
        "task_id": str(task["task_id"]),
        "level": task.get("level"),
        "family": task.get("family"),
        "arm": "ds_star",
        "harness_version": HARNESS_VERSION,
        "status": ds_status,
        "forced_final_used": False,
        "final_finish_reason": final_finish_reason,
        "final_truncation_detected": final_finish_reason == "length",
        "any_call_truncated": stats["truncated_call_count"] > 0,
        "truncated_call_count": stats["truncated_call_count"],
        "final_error": final_error,
        "raw_answer": final_ans,
        "turns": len(trace),
        "tool_counts": {"ds_star_rounds": len(trace)},
        "prompt_tokens": stats["prompt_tokens"],
        "completion_tokens": stats["completion_tokens"],
        "elapsed_s": round(time.time() - t0, 2),
        "trace": trace,
    }
