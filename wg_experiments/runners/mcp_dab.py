"""Public DABstep ReAct budget with the semantic tools supplied by an MCP subprocess."""
from collections import Counter
import json
from time import perf_counter

from .mcp_tools import connect


_FINAL = ("You reached the tool budget. Output ONLY the exact final answer string strictly matching "
          "the formatting guidelines — no prefix, no explanation, no markdown formatting.")


def _delivery(data):
    return dict(**data["delivery"], complete=data["complete"], missing_params=data["missing_params"],
                invalid_params=data["invalid_params"], needs_replay=data["needs_replay"])


def _observe(fn, ws, session):
    from dabstep_eval.agents import _execute_tool
    name = fn["name"]
    raw = fn.get("arguments") or "{}"
    try:
        args = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        return "TOOL_ERROR: Invalid JSON arguments", True
    if not isinstance(args, dict):
        return "TOOL_ERROR: Expected an argument object", True
    if name in session.names:
        text = session.call(name, args)
        return text, session.events[-1]["is_error"]
    text = _execute_tool(name, args, ws, None)
    failed = text.startswith(("ERROR:", "TOOL_ERROR:", "SQL_ERROR:"))
    if name == "run_python" and not failed:
        failed = json.loads(text)["returncode"] != 0
    return text, failed


def solve(task, client, ws, contract, settings):
    from dabstep_eval import agents
    start = perf_counter()
    counts, errors = Counter(), Counter()
    chars, sizes, delivered = [], [], []
    prompt = completion = truncated = 0
    answer = ""
    with connect(contract) as session:
        system = agents._build_react_system_prompt(settings["arm"], ws, session)
        system = system.replace("`browse_semantics` / `resolve_semantics`",
                                "`wg_catalog_overview` / `wg_resolve_semantics`")
        user = (f"Question: {task['question']}\n\nFormatting Guidelines: {task['guidelines']}\n\n"
                "Output ONLY the exact answer string required by the formatting guidelines.")
        messages = [dict(role="system", content=system), dict(role="user", content=user)]
        tools = [*session.functions, agents._TOOL_RUN_PYTHON, agents._TOOL_RUN_SQL, agents._TOOL_READ_FILE]
        for turn in range(1, settings["max_turns"]+2):
            forced = turn > settings["max_turns"]
            if forced:
                messages.append(dict(role="user", content=_FINAL))
            reply = client.complete(messages, tools=None if forced else tools, max_tokens=settings["max_tokens"],
                                    temperature=settings["temperature"])
            prompt += reply["prompt_tokens"]
            completion += reply["completion_tokens"]
            truncated += reply.get("finish_reason") == "length"
            if not reply["ok"]:
                status = "hit_turn_limit_llm_error" if forced else "llm_error"
                break
            calls = reply["tool_calls"]
            if forced or not calls:
                answer = reply["content"]
                status = "hit_turn_limit" if forced else "ok"
                break
            messages.append(dict(role="assistant", content=reply["message"].get("content") or "", tool_calls=calls))
            for call in calls:
                name = call["function"]["name"]
                counts[name] += 1
                text, failed = _observe(call["function"], ws, session)
                if failed:
                    errors[name] += 1
                elif name == "wg_resolve_semantics":
                    chars.append(len(text))
                    sizes.append(len(text.encode("utf-8")))
                    delivered.append(_delivery(json.loads(text)))
                messages.append(dict(role="tool", tool_call_id=call.get("id", f"call_{turn}_{name}"), content=text))
    return dict(status=status, prediction=answer, turns=turn, forced_final_used=forced,
                elapsed_s=round(perf_counter()-start, 2), tool_counts=dict(counts), tool_error_counts=dict(errors),
                prompt_tokens=prompt, completion_tokens=completion, truncated_call_count=truncated,
                resolve_chars=chars, resolve_bytes=sizes, delivery=delivered, mcp=session.record(),
                resolve_truncation=sum(d["outer_truncated"] for d in delivered))
