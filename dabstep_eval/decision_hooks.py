"""Unified 3-process Decision Model hooks (`search`, `prune`, `construct`), transactional
atomic context manager, strict single-commit guard, and deterministic baselines.

Hardened against Codex R1 P0/P1 findings (2026-12-07 r2):
- Single commit-point guard verifying `res.ok`, `res.sid == sid`, `submitted_version == current_version`,
  monotonic deadline (`res.finished_mono <= handle.deadline_mono`), and legal action menu membership.
- Transactional `AtomicContextManager`: normalizes tool calls (globally unique IDs, valid JSON object
  arguments), validates full OpenAI/vLLM protocol BEFORE committing `append_block` or `restore_block`,
  rolls back on failure, counts full rendered tokens + tool schemas in `active_tokens()`, fixes `C1`
  sliding window strictly over unpinned blocks, and bounds restore pinning TTL without duplicating output.
- Zero snapshot race (`copy.deepcopy` on caller thread), identical hard-pinning & identical pre-tool
  checkpoint triggers across `C2`/`C3`/`C4`/`C5`, plus honest trace-only menus for `R1`/`G1`.
- True `FIRST_COMPLETED` speculative overlap for `R1`/`R4` and `G1`/`G4` with `spec_fut.cancel()`
  and separate `dm_block_s` vs `spec_discard_wait_s` accounting.
- Error/partial-read/bounds guards in `SearchTracker`; strict `hit_turn_limit` response validation;
  strict `build_status` (`ok`/`partial`/`build_error`), strict boolean `verified` check, and page-bound
  `source_refs` validation in `run_construct_doc_job`.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import threading
import time
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait as futures_wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .agents import (
    _TOOL_LIST_FILES,
    _TOOL_READ_FILE,
    _TOOL_RUN_PYTHON,
    _TOOL_RUN_SQL,
    _execute_tool,
)
from .benchmark_io import Case, DocJob, DocumentWorkspace, open_workspace
from .gemini_decision import DecisionHandle, DecisionResult, GeminiDecisionClient
from .llm import ChatClient
from .sandbox import DABstepWorkspace

# ---------------------------------------------------------------------------
# Tool Definitions for Document Workspaces & Context Restoration
# ---------------------------------------------------------------------------

_TOOL_DOC_LIST_SOURCES = {
    "type": "function",
    "function": {
        "name": "list_sources",
        "description": "List available documents/sources with page, table, and chart counts.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}

_TOOL_DOC_SEARCH_TEXT = {
    "type": "function",
    "function": {
        "name": "search_text",
        "description": "Lexical keyword search over allowed document pages. Returns top matching page refs and snippets.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "source_id": {"type": "string", "description": "Optional specific source_id to restrict search."},
                "top_k": {"type": "integer", "description": "Number of top hits (1-15)."},
            },
            "required": ["query"],
        },
    },
}

_TOOL_DOC_READ_PAGE = {
    "type": "function",
    "function": {
        "name": "read_page",
        "description": "Read text, extracted tables, and chart anchors from a specific document page.",
        "parameters": {
            "type": "object",
            "properties": {
                "source_id": {"type": "string"},
                "page": {"type": "integer"},
                "start_char": {"type": "integer"},
                "max_chars": {"type": "integer"},
            },
            "required": ["source_id", "page"],
        },
    },
}

_TOOL_DOC_READ_REGION = {
    "type": "function",
    "function": {
        "name": "read_region",
        "description": "Inspect a specific table_id or chart region_id on a page (including shared chart readings if available).",
        "parameters": {
            "type": "object",
            "properties": {
                "source_id": {"type": "string"},
                "page": {"type": "integer"},
                "region_id": {"type": "string"},
            },
            "required": ["source_id", "page", "region_id"],
        },
    },
}

_TOOL_DOC_RUN_PYTHON = {
    "type": "function",
    "function": {
        "name": "run_python",
        "description": "Execute a self-contained Python 3 calculation script in an isolated read-only sandbox (`./data` contains allowed doc JSONs).",
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string"}},
            "required": ["code"],
        },
    },
}

_TOOL_RESTORE_CONTEXT_BLOCK = {
    "type": "function",
    "function": {
        "name": "restore_context_block",
        "description": "Restore a previously offloaded historical tool block by its block_id (e.g., 'b2') into active history.",
        "parameters": {
            "type": "object",
            "properties": {"block_id": {"type": "string"}},
            "required": ["block_id"],
        },
    },
}


# ---------------------------------------------------------------------------
# DABstep Observable Source Provenance Index (ZERO gold answers; raw file lines)
# ---------------------------------------------------------------------------

_DABSTEP_PROVENANCE_CATALOG: list[dict[str, Any]] = [
    {
        "id": "u_fee_notes",
        "kind": "filter",
        "keywords": ("fee", "rate", "credit", "debit", "aci", "intracountry", "average", "delta", "total", "applicable", "scheme"),
        "source_ref": "manual.md:72-98",
        "file": "manual.md",
        "start_line": 72,
        "end_line": 98,
        "desc": "Fee rule schema, formula, natural-month grain, and null=all matching notes",
    },
    {
        "id": "u_account_type",
        "kind": "scope",
        "keywords": ("account", "merchant", "fee", "applicable", "delta", "total"),
        "source_ref": "manual.md:23-37",
        "file": "manual.md",
        "start_line": 23,
        "end_line": 37,
        "desc": "Account type codes (R/D/H/F/S/O)",
    },
    {
        "id": "u_aci_codes",
        "kind": "filter",
        "keywords": ("aci", "authorization", "3-d", "recurring", "fee", "delta"),
        "source_ref": "manual.md:55-70",
        "file": "manual.md",
        "start_line": 55,
        "end_line": 70,
        "desc": "ACI code table (A-G)",
    },
    {
        "id": "u_payments_schema",
        "kind": "schema",
        "keywords": ("payment", "transaction", "day", "month", "fraud", "volume", "country", "eur", "merchant", "fee", "total"),
        "source_ref": "payments-readme.md:1-80",
        "file": "payments-readme.md",
        "start_line": 1,
        "end_line": 80,
        "desc": "Payments table column definitions and semantics",
    },
    {
        "id": "u_merchant_data",
        "kind": "join_key",
        "keywords": ("merchant", "capture", "delay", "account", "mcc", "acquirer", "fee", "delta", "total"),
        "source_ref": "merchant_data.json:1-80",
        "file": "merchant_data.json",
        "start_line": 1,
        "end_line": 80,
        "desc": "Merchant attributes (capture_delay, account_type, mcc, acquirer)",
    },
    {
        "id": "u_acquirer_countries",
        "kind": "join_key",
        "keywords": ("intracountry", "domestic", "country", "acquirer", "issuer", "fee", "total"),
        "source_ref": "acquirer_countries.csv:1-30",
        "file": "acquirer_countries.csv",
        "start_line": 1,
        "end_line": 30,
        "desc": "Acquirer to country code mapping",
    },
]

_HARD_PIN_DEPS = frozenset({"u_fee_notes", "u_payments_schema", "u_merchant_data"})
_DOWNSTREAM_ALLOWED_CARD_STATUSES = frozenset({
    "verified",
    "revision",
    "different_definition",
    "same_scope_conflict",
})


# ---------------------------------------------------------------------------
# Helpers & Single Commit-Point Decision Validator
# ---------------------------------------------------------------------------


def _est_tokens(obj: Any) -> int:
    if isinstance(obj, str):
        return max(1, len(obj) // 4)
    return max(1, len(json.dumps(obj, ensure_ascii=False)) // 4)


def _safe_int(val: Any, default: int | None = None) -> int | None:
    if isinstance(val, bool) or val is None:
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _is_tool_error(tname: str, obs: str) -> bool:
    if not isinstance(obs, str):
        return True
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


def _check_decision_commit(
    res: DecisionResult | None,
    *,
    expected_sid: str,
    submitted_version: int,
    current_version: int,
    deadline_mono: float | None,
    valid_action_ids: list[str],
) -> tuple[bool, str]:
    """Single canonical commit guard checking ok, sid, version equality, deadline, and legal menu."""
    if res is None:
        return False, "deadline_exceeded"
    if not res.ok:
        return False, res.error or "dm_error"
    if deadline_mono is not None and res.finished_mono > deadline_mono:
        return False, "deadline_exceeded"
    if res.sid != expected_sid or submitted_version != current_version:
        return False, "stale_version"
    if res.choice not in valid_action_ids:
        return False, "illegal_choice"
    return True, ""


def _reject_non_rfc8259_constant(tok: str) -> Any:
    raise ValueError(f"Non-RFC8259 JSON constant: {tok}")


def _strict_json_loads(raw: str) -> Any:
    return json.loads(raw, parse_constant=_reject_non_rfc8259_constant)


def _strict_json_dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, allow_nan=False)


def _normalize_tool_calls(
    raw_tcalls: list[Any],
    *,
    turn: int,
    used_ids: set[str],
) -> tuple[list[dict[str, Any]], list[tuple[str, str, dict[str, Any], str | None]]]:
    """Normalize tool calls into strict OpenAI/vLLM-valid envelopes before execution & history commit.

    Returns:
      - `normalized_tcalls`: clean list safe for `assistant["tool_calls"]` (unique IDs, valid JSON string args)
      - `exec_specs`: list of `(tc_id, tool_name, parsed_args_dict, parse_error_or_None)`
    """
    normalized: list[dict[str, Any]] = []
    specs: list[tuple[str, str, dict[str, Any], str | None]] = []

    for idx, raw_tc in enumerate(raw_tcalls):
        tc = raw_tc if isinstance(raw_tc, dict) else {}
        fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
        tname = str(fn.get("name") or "").strip() or f"unknown_tool_{idx}"

        cand_id = str(tc.get("id") or "").strip()
        if not cand_id or cand_id in used_ids:
            seq = 0
            while True:
                cand_id = f"call_t{turn}_{idx}_{seq}"
                if cand_id not in used_ids:
                    break
                seq += 1
        used_ids.add(cand_id)

        raw_args = fn.get("arguments")
        parsed_args: dict[str, Any] = {}
        parse_err: str | None = None
        if raw_args is None or raw_args == "":
            parsed_args = {}
        elif isinstance(raw_args, dict):
            try:
                _strict_json_dumps(raw_args)
                parsed_args = dict(raw_args)
            except Exception as exc:
                parse_err = f"TOOL_ERROR: non-RFC8259/unserializable arguments for `{tname}`: {type(exc).__name__}"
        elif isinstance(raw_args, str):
            try:
                loaded = _strict_json_loads(raw_args)
                if isinstance(loaded, dict):
                    _strict_json_dumps(loaded)
                    parsed_args = loaded
                else:
                    parse_err = f"TOOL_ERROR: tool `{tname}` arguments must be a JSON object, got {type(loaded).__name__}."
            except Exception as exc:
                parse_err = f"TOOL_ERROR: malformed/truncated JSON arguments for `{tname}`: {type(exc).__name__}"
        else:
            parse_err = f"TOOL_ERROR: unsupported arguments type {type(raw_args).__name__} for `{tname}`."

        clean_args_str = _strict_json_dumps(parsed_args)
        normalized.append({
            "id": cand_id,
            "type": "function",
            "function": {
                "name": tname,
                "arguments": clean_args_str,
            },
        })
        specs.append((cand_id, tname, parsed_args, parse_err))
    return normalized, specs


def _execute_unified_tool(
    name: str,
    args: dict[str, Any],
    ws: DABstepWorkspace | DocumentWorkspace,
    ctx_mgr: "AtomicContextManager | None" = None,
    *,
    current_turn: int = 0,
) -> str:
    try:
        if name == "restore_context_block" and ctx_mgr is not None:
            bid = str(args.get("block_id", ""))
            return ctx_mgr.restore_block(bid, current_turn=current_turn)
        if isinstance(ws, DABstepWorkspace):
            return _execute_tool(name, args, ws, None)
        if name == "list_sources":
            return json.dumps(ws.list_sources(), ensure_ascii=False)
        if name == "search_text":
            top_k = _safe_int(args.get("top_k"), 5)
            if top_k is None:
                return f"ERROR: Invalid top_k {args.get('top_k')!r}"
            res = ws.search_text(
                str(args.get("query", "")),
                source_id=args.get("source_id") or None,
                top_k=top_k,
            )
            return json.dumps(res, ensure_ascii=False)
        if name == "read_page":
            pg = _safe_int(args.get("page"), None)
            if pg is None:
                return f"ERROR: Invalid page number {args.get('page')!r}"
            sc = _safe_int(args.get("start_char"), 0) or 0
            mc = _safe_int(args.get("max_chars"), 4000) or 4000
            return ws.read_page(str(args.get("source_id", "")), pg, sc, mc)
        if name == "read_region":
            pg = _safe_int(args.get("page"), None)
            if pg is None:
                return f"ERROR: Invalid page number {args.get('page')!r}"
            return ws.read_region(str(args.get("source_id", "")), pg, str(args.get("region_id", "")))
        if name == "run_python":
            res = ws.run_python(str(args.get("code", "")))
            return json.dumps(res, ensure_ascii=False)
        return f"ERROR: Unknown or unavailable tool {name!r}"
    except Exception as exc:
        return f"TOOL_ERROR: {type(exc).__name__}: {exc}"


# ---------------------------------------------------------------------------
# Transactional Atomic Context Manager & Protocol Validator (Process 2: Prune)
# ---------------------------------------------------------------------------


_LATE_SPEC_LOG_LOCK = threading.Lock()


def _append_late_spec_event(log_path: Path | None, rec: dict[str, Any]) -> None:
    if log_path is None:
        return
    try:
        from dabstep_eval.gemini_decision import _append_bytes_confined_gd

        line_bytes = (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8")
        with _LATE_SPEC_LOG_LOCK:
            _append_bytes_confined_gd(log_path, line_bytes, confine_root=log_path.parent)
    except Exception:
        pass


def validate_openai_tool_protocol(messages: list[dict[str, Any]]) -> tuple[bool, str]:
    """Verify strict OpenAI/vLLM tool-call pairing, message content types, global ID uniqueness, and JSON object arguments."""
    if len(messages) < 2:
        return False, "too_few_messages"
    if not isinstance(messages[0], dict) or not isinstance(messages[1], dict):
        return False, "non_dict_prefix_message"
    if messages[0].get("role") != "system" or messages[1].get("role") != "user":
        return False, "invalid_prefix_roles"
    if not isinstance(messages[0].get("content"), str) or not isinstance(messages[1].get("content"), str):
        return False, "invalid_prefix_content_type"

    seen_global_ids: set[str] = set()
    i = 2
    prev_role = "user"
    while i < len(messages):
        m = messages[i]
        if not isinstance(m, dict):
            return False, f"non_dict_message_at_{i}"
        role = m.get("role")
        if role == "tool":
            return False, f"orphan_tool_at_{i}"
        if role == "assistant":
            if prev_role == "assistant":
                return False, f"consecutive_assistant_at_{i}"
            has_tcalls = "tool_calls" in m and m["tool_calls"] is not None
            if has_tcalls:
                if not isinstance(m.get("content"), (str, type(None))):
                    return False, f"invalid_assistant_content_at_{i}"
                tcalls = m["tool_calls"]
                if not isinstance(tcalls, list) or len(tcalls) == 0:
                    return False, f"invalid_tool_calls_container_at_{i}"
                expected_ids: list[str] = []
                for tc in tcalls:
                    if not isinstance(tc, dict):
                        return False, f"tool_call_not_dict_at_{i}"
                    if tc.get("type") != "function":
                        return False, f"invalid_tool_call_type_at_{i}"
                    tid = tc.get("id")
                    if not isinstance(tid, str) or not tid.strip():
                        return False, f"invalid_tool_call_id_at_{i}"
                    if tid in seen_global_ids:
                        return False, f"duplicate_global_tool_call_id:{tid}"
                    seen_global_ids.add(tid)
                    expected_ids.append(tid)
                    fn = tc.get("function")
                    if not isinstance(fn, dict) or not isinstance(fn.get("name"), str) or not fn["name"].strip():
                        return False, f"invalid_tool_function_at_{i}"
                    raw_args = fn.get("arguments")
                    if not isinstance(raw_args, str):
                        return False, f"non_string_tool_arguments_at_{i}"
                    try:
                        parsed_args = _strict_json_loads(raw_args)
                    except Exception:
                        return False, f"invalid_json_tool_arguments_at_{i}"
                    if not isinstance(parsed_args, dict):
                        return False, f"non_object_tool_arguments_at_{i}"

                j = i + 1
                got_ids: list[str] = []
                while j < len(messages) and isinstance(messages[j], dict) and messages[j].get("role") == "tool":
                    t_id = messages[j].get("tool_call_id")
                    if not isinstance(t_id, str) or not t_id.strip():
                        return False, f"invalid_tool_result_id_at_{j}"
                    if not isinstance(messages[j].get("content"), str):
                        return False, f"non_string_tool_content_at_{j}"
                    got_ids.append(t_id)
                    j += 1
                if set(got_ids) != set(expected_ids) or len(got_ids) != len(expected_ids):
                    return False, f"tool_call_mismatch_at_{i}:expected={expected_ids},got={got_ids}"
                prev_role = "tool"
                i = j
                continue
            if not isinstance(m.get("content"), str):
                return False, f"invalid_assistant_content_at_{i}"
            prev_role = "assistant"
            i += 1
            continue
        if role == "user":
            if not isinstance(m.get("content"), str):
                return False, f"invalid_user_content_at_{i}"
            if "tool_calls" in m and m["tool_calls"] is not None:
                return False, f"user_with_tool_calls_at_{i}"
            prev_role = "user"
            i += 1
            continue
        return False, f"unknown_role_{role}_at_{i}"
    return True, ""


@dataclass
class ContextBlock:
    block_id: str
    turn: int
    assistant_msg: dict[str, Any]
    tool_msgs: list[dict[str, Any]]
    tokens: int
    closed: bool = True
    pinned: bool = False
    pin_until_turn: int | None = None  # Bounded TTL pin for restored blocks (None = not TTL-pinned)
    deps: list[str] = field(default_factory=list)
    offloaded: bool = False
    summary: str = ""
    restored_count: int = 0


class AtomicContextManager:
    """Transactional manager for indivisible tool-call blocks with protocol validation & rollback."""

    def __init__(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        target_tokens: int = 8000,
        tool_schema_tokens: int = 0,
        restore_pin_ttl: int = 2,
    ) -> None:
        self.system_prompt = system_prompt
        self.base_user_prompt = user_prompt
        self.target_tokens = int(target_tokens)
        self.tool_schema_tokens = int(tool_schema_tokens)
        self.restore_pin_ttl = max(1, int(restore_pin_ttl))
        self.blocks: list[ContextBlock] = []
        self.extra_user_notes: list[str] = []
        self.pinned_facts: list[str] = []
        self.protocol_errors: int = 0
        self.restore_calls: int = 0
        self.offload_events: int = 0
        self.blocks_version: int = 0
        self._last_valid_messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": self.base_user_prompt},
        ]

    def tick_turn(self, current_turn: int) -> None:
        """Expire temporary restore-pin TTLs so restored blocks do not permanently crowd context."""
        for b in self.blocks:
            if b.pin_until_turn is not None and current_turn > b.pin_until_turn:
                b.pin_until_turn = None

    def is_effectively_pinned(self, b: ContextBlock) -> bool:
        return bool(b.pinned or (b.pin_until_turn is not None))

    def append_block(
        self,
        *,
        turn: int,
        assistant_msg: dict[str, Any],
        tool_msgs: list[dict[str, Any]],
        summary: str,
        deps: list[str] | None = None,
        pinned: bool = False,
    ) -> ContextBlock | None:
        """Transactionally validate & append a complete `(assistant + tool_msgs)` block."""
        if not isinstance(assistant_msg, dict) or assistant_msg.get("role") != "assistant":
            self.protocol_errors += 1
            return None
        if not isinstance(tool_msgs, list) or any(not isinstance(tm, dict) or tm.get("role") != "tool" for tm in tool_msgs):
            self.protocol_errors += 1
            return None
        bid = f"b{len(self.blocks) + 1}"
        toks = _est_tokens(assistant_msg) + sum(_est_tokens(tm) for tm in tool_msgs)
        blk = ContextBlock(
            block_id=bid,
            turn=turn,
            assistant_msg=copy.deepcopy(assistant_msg),
            tool_msgs=copy.deepcopy(tool_msgs),
            tokens=toks,
            closed=True,
            pinned=bool(pinned),
            deps=list(deps or []),
            offloaded=False,
            summary=summary,
        )
        self.blocks.append(blk)
        rendered = self._build_messages_unchecked()
        ok, _ = validate_openai_tool_protocol(rendered)
        if not ok:
            # Strict transactional rollback: do NOT commit bad block or advance version!
            self.blocks.pop()
            self.protocol_errors += 1
            return None
        self._last_valid_messages = rendered
        self.blocks_version += 1
        return blk

    def add_pinned_fact(self, fact: str) -> None:
        if fact and fact not in self.pinned_facts:
            self.pinned_facts.append(fact)

    def add_guidance_note(self, note: str) -> None:
        if note:
            self.extra_user_notes.append(note)

    def active_tokens(self) -> int:
        """Accurate rendered budget including system/user/pinned facts, offloaded index, active blocks & tool schemas."""
        return _est_tokens(self._build_messages_unchecked()) + self.tool_schema_tokens

    def completed_block_count(self) -> int:
        return sum(1 for b in self.blocks if b.closed)

    def eligible_offload_blocks(self, *, keep_last_n: int = 0) -> list[ContextBlock]:
        window = self.blocks[: max(0, len(self.blocks) - keep_last_n)] if keep_last_n > 0 else self.blocks
        return [b for b in window if b.closed and not b.offloaded and not self.is_effectively_pinned(b)]

    def offload_blocks(self, block_ids: list[str]) -> tuple[list[str], str]:
        """Transactionally offload specified closed, unpinned blocks while validating protocol invariants."""
        id_set = set(block_ids)
        snapshot_flags = [b.offloaded for b in self.blocks]
        changed: list[str] = []
        for b in self.blocks:
            if b.block_id in id_set and b.closed and not self.is_effectively_pinned(b) and not b.offloaded:
                b.offloaded = True
                changed.append(b.block_id)
        if not changed:
            return [], "no_eligible_blocks"

        rendered = self._build_messages_unchecked()
        ok, err = validate_openai_tool_protocol(rendered)
        if not ok:
            for b, prev_flag in zip(self.blocks, snapshot_flags):
                b.offloaded = prev_flag
            self.protocol_errors += 1
            return [], f"protocol_rollback:{err}"

        self._last_valid_messages = rendered
        self.offload_events += 1
        self.blocks_version += 1
        return changed, ""

    def restore_block(self, block_id: str, *, current_turn: int = 0) -> str:
        """Transactionally restore an offloaded block into active history with bounded pin TTL."""
        for b in self.blocks:
            if b.block_id == block_id:
                prev_state = (b.offloaded, b.pin_until_turn, b.restored_count)
                b.offloaded = False
                b.pin_until_turn = current_turn + self.restore_pin_ttl
                b.restored_count += 1
                rendered = self._build_messages_unchecked()
                ok, err = validate_openai_tool_protocol(rendered)
                if not ok:
                    b.offloaded, b.pin_until_turn, b.restored_count = prev_state
                    self.protocol_errors += 1
                    return f"ERROR: protocol_rollback:{err}"
                self._last_valid_messages = rendered
                self.restore_calls += 1
                self.blocks_version += 1
                # Return compact confirmation only (full block is now back in active message history!)
                return json.dumps(
                    {
                        "restored": True,
                        "block_id": b.block_id,
                        "turn": b.turn,
                        "summary": b.summary,
                        "pin_until_turn": b.pin_until_turn,
                        "note": "Original tool call and full outputs are restored into active message history.",
                    },
                    ensure_ascii=False,
                )
        return f"ERROR: Unknown block_id {block_id!r}"

    def apply_sliding_window(self, keep_last_n: int = 2) -> list[str]:
        """Fixed baseline (`C1`): offload oldest UNPINNED complete blocks until rendered tokens <= target_tokens."""
        offloaded_all: list[str] = []
        eligible = self.eligible_offload_blocks(keep_last_n=keep_last_n)
        for b in eligible:
            if self.active_tokens() <= self.target_tokens:
                break
            changed, _ = self.offload_blocks([b.block_id])
            if changed:
                offloaded_all.extend(changed)
        return offloaded_all

    def _build_messages_unchecked(self) -> list[dict[str, Any]]:
        user_sections = [self.base_user_prompt]
        if self.pinned_facts:
            user_sections.append("Pinned Verified Facts / Active Constraints:\n" + "\n".join(f"- {f}" for f in self.pinned_facts))
        offloaded_lines = [
            f"- {b.block_id} (turn {b.turn}, ~{b.tokens} tok): {b.summary} [call restore_context_block('{b.block_id}') if needed]"
            for b in self.blocks
            if b.offloaded
        ]
        if offloaded_lines:
            user_sections.append("Offloaded Historical Blocks (recoverable):\n" + "\n".join(offloaded_lines))
        if self.extra_user_notes:
            user_sections.append("Control / Provenance Guidance:\n" + "\n".join(f"- {n}" for n in self.extra_user_notes[-4:]))

        msgs: list[dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": "\n\n".join(user_sections)},
        ]
        for b in self.blocks:
            if b.offloaded:
                continue
            msgs.append(copy.deepcopy(b.assistant_msg))
            for tm in b.tool_msgs:
                msgs.append(copy.deepcopy(tm))
        return msgs

    def render_messages(self) -> list[dict[str, Any]]:
        msgs = self._build_messages_unchecked()
        ok, _ = validate_openai_tool_protocol(msgs)
        if not ok:
            self.protocol_errors += 1
            return copy.deepcopy(self._last_valid_messages)
        self._last_valid_messages = msgs
        return msgs

    def block_state_for_dm(self) -> dict[str, Any]:
        return {
            "blocks": [
                {
                    "id": b.block_id,
                    "tokens": b.tokens,
                    "closed": b.closed,
                    "pinned": self.is_effectively_pinned(b),
                    "offloaded": b.offloaded,
                    "deps": list(b.deps[:4]),
                }
                for b in self.blocks[-10:]
            ],
            "active_tokens": self.active_tokens(),
            "target_tokens": self.target_tokens,
        }


# ---------------------------------------------------------------------------
# Search State & Action Menu Generator (Process 1)
# ---------------------------------------------------------------------------


def _line_range_covered(read_ranges: list[tuple[int, int]], start: int, end: int) -> bool:
    """Require 100% contiguous line coverage of `[start, end]` (middle-elided gaps NEVER pass!)."""
    if start > end or not read_ranges:
        return False
    merged: list[tuple[int, int]] = []
    for s, e in sorted(read_ranges):
        if not merged or s > merged[-1][1] + 1:
            merged.append((s, e))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
    return any(s <= start and e >= end for s, e in merged)


class SearchTracker:
    """Tracks observable provenance coverage, open dependencies, duplicates, and version `v`."""

    def __init__(self, case: Case, ws: DABstepWorkspace | DocumentWorkspace) -> None:
        self.case = case
        self.ws = ws
        self.version: int = 0
        self.tool_calls_used: int = 0
        self.read_file_ranges: dict[str, list[tuple[int, int]]] = {}
        self.read_doc_pages: set[tuple[str, int]] = set()
        self.partial_doc_pages: set[tuple[str, int]] = set()
        self.read_doc_page_intervals: dict[tuple[str, int], list[tuple[int, int]]] = {}
        self.read_doc_page_eof_offset: dict[tuple[str, int], int] = {}
        self.read_doc_regions: set[tuple[str, int, str]] = set()
        self.unavailable_doc_regions: set[tuple[str, int, str]] = set()
        self.search_hits: list[dict[str, Any]] = []
        self.op_counts: dict[str, int] = {}
        self.recent_trace: list[dict[str, str]] = []
        self.used_code: bool = False
        self.stop_search_applied: bool = False

    def sid(self, phase: str = "search") -> str:
        return f"{self.case.benchmark}/{self.case.case_id}/{phase}/{self.version}"

    def snapshot_trace(self) -> list[dict[str, str]]:
        """Immutable copy of recent trace so background threads never observe live mutations."""
        return [dict(item) for item in self.recent_trace]

    def record_tool_obs(self, tname: str, args: dict[str, Any], obs: str) -> list[str]:
        """Update observable state from one executed tool call; error outputs NEVER mark coverage."""
        self.tool_calls_used += 1
        is_err = _is_tool_error(tname, obs)
        sig_ref = ""
        deps: list[str] = []

        if tname == "read_file":
            fn = str(args.get("filename", ""))
            sl = _safe_int(args.get("start_line"), 1) or 1
            el = _safe_int(args.get("end_line"), 200) or 200
            sig_ref = f"{fn}:{sl}-{el}"
            if not is_err:
                # Record ONLY 100%-complete lines (handles real sandbox._truncate `\n... [truncated N chars] ...\n`!)
                recorded_any = False
                if "... [truncated" in obs:
                    m_real = re.search(r"\n\.\.\.\s*\[truncated[^\]]*\]\s*\.\.\.\n", obs)
                    if m_real:
                        raw_head = obs[:m_real.start()]
                        raw_tail = obs[m_real.end():]
                    else:
                        raw_head, _, after_tok = obs.partition("... [truncated")
                        raw_tail = re.sub(r"^[^\]]*\]\s*\.\.\.", "", after_tok)
                    # Final line of raw_head touches the cut -> keep ONLY strictly preceding lines unless raw_head ended on `\n`
                    head_complete = "\n".join(raw_head.split("\n")[:-1])
                    # First segment of raw_tail touches the cut -> keep ONLY lines strictly after the first `\n`
                    tail_complete = "\n".join(raw_tail.split("\n")[1:])
                    head_nums = [int(x) for x in re.findall(r"(?m)^(\d+):", head_complete)]
                    tail_nums = [int(x) for x in re.findall(r"(?m)^(\d+):", tail_complete)]
                    if head_nums:
                        self.read_file_ranges.setdefault(fn, []).append((min(head_nums), max(head_nums)))
                        recorded_any = True
                    if tail_nums:
                        self.read_file_ranges.setdefault(fn, []).append((min(tail_nums), max(tail_nums)))
                        recorded_any = True
                else:
                    m_hdr = re.match(r"^\[[^\]]+\s+lines\s+(\d+)-(\d+)\s+of\s+(\d+)\]", obs)
                    actual_sl = int(m_hdr.group(1)) if m_hdr else sl
                    actual_el = int(m_hdr.group(2)) if m_hdr else el
                    if actual_el >= actual_sl:
                        self.read_file_ranges.setdefault(fn, []).append((actual_sl, actual_el))
                        recorded_any = True
                if recorded_any:
                    if "manual.md" in fn:
                        deps.append("u_fee_notes")
                    elif "merchant_data" in fn:
                        deps.append("u_merchant_data")
                    elif "payments-readme" in fn:
                        deps.append("u_payments_schema")
        elif tname == "read_page":
            sid = str(args.get("source_id", ""))
            if isinstance(self.ws, DocumentWorkspace):
                sid = self.ws._resolve_sid(sid)
            pg = _safe_int(args.get("page"), None)
            sc = max(0, _safe_int(args.get("start_char"), 0) or 0)
            sig_ref = f"{sid}:p{pg}" if pg is not None else f"{sid}:p?"
            if not is_err and pg is not None and len(obs) > 0:
                m_trunc = re.search(r"\.\.\.\s*\[truncated\s+\d+\s+chars;\s+next\s+start_char=(\d+)\]", obs)
                if m_trunc:
                    end_c = int(m_trunc.group(1))
                else:
                    end_c = sc + len(obs)
                    prev_eof = self.read_doc_page_eof_offset.get((sid, pg), 0)
                    self.read_doc_page_eof_offset[(sid, pg)] = max(prev_eof, end_c)
                if end_c > sc:
                    ivs = self.read_doc_page_intervals.setdefault((sid, pg), [])
                    ivs.append((sc, end_c))
                    ivs.sort()
                    merged: list[tuple[int, int]] = []
                    for s_i, e_i in ivs:
                        if not merged or s_i > merged[-1][1]:
                            merged.append((s_i, e_i))
                        else:
                            merged[-1] = (merged[-1][0], max(merged[-1][1], e_i))
                    self.read_doc_page_intervals[(sid, pg)] = merged
                    eof_off = self.read_doc_page_eof_offset.get((sid, pg))
                    fully_covered = (eof_off is not None) and any(s_i == 0 and e_i >= eof_off for s_i, e_i in merged)
                    if fully_covered:
                        self.read_doc_pages.add((sid, pg))
                        self.partial_doc_pages.discard((sid, pg))
                    else:
                        self.partial_doc_pages.add((sid, pg))
                    deps.append(sig_ref)
        elif tname == "read_region":
            sid = str(args.get("source_id", ""))
            if isinstance(self.ws, DocumentWorkspace):
                sid = self.ws._resolve_sid(sid)
            pg = _safe_int(args.get("page"), None)
            rid = str(args.get("region_id", ""))
            sig_ref = f"{sid}:p{pg}:{rid}" if pg is not None else f"{sid}:p?:{rid}"
            missing_vision = "UNAVAILABLE_NO_VISION_CACHE" in obs
            if missing_vision and pg is not None:
                self.unavailable_doc_regions.add((sid, pg, rid))
            elif not is_err and pg is not None:
                self.read_doc_regions.add((sid, pg, rid))
                deps.append(sig_ref)
        elif tname == "search_text":
            q = str(args.get("query", ""))[:40]
            sig_ref = f"q:{q}"
            if not is_err:
                try:
                    hits = json.loads(obs)
                    if isinstance(hits, list):
                        for h in hits:
                            if isinstance(h, dict) and h.get("source_id") and h.get("page") is not None:
                                self.search_hits.append(h)
                except Exception:
                    pass
        elif tname in ("run_python", "run_sql"):
            self.used_code = True
            sig_ref = tname
            if not is_err:
                deps.append("exec_result")
        else:
            sig_ref = tname

        op_key = f"{tname}:{sig_ref}"
        self.op_counts[op_key] = self.op_counts.get(op_key, 0) + 1
        res_tag = "err" if is_err else ("repeat" if self.op_counts[op_key] > 1 else "ok")
        self.recent_trace = [*self.recent_trace[-5:], {"op": tname, "ref": sig_ref[:48], "result": res_tag}]
        self.version += 1
        return deps

    def build_trace_only_menu(self) -> list[dict[str, Any]]:
        """Honest trace-only menu for `R1`: uses ONLY recent trace & basic source list (NO gap catalog!)."""
        actions: list[dict[str, Any]] = [{"id": "a0", "op": "CONTINUE", "ref": "", "cost": 0}]
        if isinstance(self.ws, DABstepWorkspace):
            # Offer generic file starts from workspace file list without catalog line-range gaps
            for f in self.ws.list_files()[:3]:
                if len(actions) < 4:
                    actions.append({"id": f"a{len(actions)}", "op": "READ", "ref": f"{f['name']}:1-120", "cost": 1})
            has_any_read = bool(self.read_file_ranges)
        else:
            # Offer top raw search hit pages (not gap-filtered) or source page 1
            seen: set[str] = set()
            for h in self.search_hits[:3]:
                ref = f"{h['source_id']}:p{int(h['page'])}"
                if ref not in seen and len(actions) < 4:
                    seen.add(ref)
                    actions.append({"id": f"a{len(actions)}", "op": "READ", "ref": ref, "cost": 1})
            if not seen and self.case.allowed_sources:
                s0 = self.case.allowed_sources[0].source_id
                actions.append({"id": f"a{len(actions)}", "op": "READ", "ref": f"{s0}:p1", "cost": 1})
            has_any_read = bool(self.read_doc_pages or self.partial_doc_pages)
        if has_any_read and not self.stop_search_applied and len(actions) < 6:
            actions.append({"id": f"a{len(actions)}", "op": "STOP_SEARCH", "ref": "", "cost": 0})
        return actions[:6]

    def build_structured_state_and_menu(self) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Build observable structured state AND legal candidate action menu (<= 6 actions, zero gold)."""
        open_items: list[dict[str, Any]] = []
        checked: list[str] = []
        actions: list[dict[str, Any]] = [{"id": "a0", "op": "CONTINUE", "ref": "", "cost": 0}]

        if isinstance(self.ws, DABstepWorkspace):
            q_low = self.case.question.lower()
            for entry in _DABSTEP_PROVENANCE_CATALOG:
                if not any(kw in q_low for kw in entry["keywords"]):
                    continue
                ranges = self.read_file_ranges.get(entry["file"], [])
                if _line_range_covered(ranges, entry["start_line"], entry["end_line"]):
                    checked.append(entry["id"])
                else:
                    open_items.append({
                        "id": entry["id"],
                        "kind": entry["kind"],
                        "status": "missing_evidence",
                        "refs": [entry["source_ref"]],
                    })
                    if len(actions) < 5:
                        actions.append({
                            "id": f"a{len(actions)}",
                            "op": "READ",
                            "ref": entry["source_ref"],
                            "cost": 1,
                        })
            has_any_read = bool(self.read_file_ranges)
        else:
            seen_refs: set[str] = set()
            for h in self.search_hits:
                sid = str(h["source_id"])
                pg = _safe_int(h.get("page"), None)
                if pg is None:
                    continue
                valid_pgs = self.ws.valid_pages(sid)
                if valid_pgs and pg not in valid_pgs:
                    continue
                ref = f"{sid}:p{pg}"
                if (sid, pg) in self.read_doc_pages:
                    if ref not in checked:
                        checked.append(ref)
                    if (
                        h.get("has_charts")
                        and (sid, pg, f"p{pg}_c0") not in self.read_doc_regions
                        and (sid, pg, f"p{pg}_c0") not in self.unavailable_doc_regions
                    ):
                        creg = f"{sid}:p{pg}:p{pg}_c0"
                        if creg not in seen_refs and len(actions) < 5:
                            seen_refs.add(creg)
                            open_items.append({"id": f"u_chart_{pg}", "kind": "chart", "status": "missing_evidence", "refs": [creg]})
                            actions.append({"id": f"a{len(actions)}", "op": "REREAD", "ref": creg, "cost": 2})
                    # Bounds-checked adjacent page expansion!
                    nxt_pg = pg + 1
                    nxt_ref = f"{sid}:p{nxt_pg}"
                    if (
                        (not valid_pgs or nxt_pg in valid_pgs)
                        and (sid, nxt_pg) not in self.read_doc_pages
                        and nxt_ref not in seen_refs
                        and len(actions) < 5
                    ):
                        seen_refs.add(nxt_ref)
                        open_items.append({"id": f"u_adj_{nxt_pg}", "kind": "cross_page", "status": "missing_evidence", "refs": [nxt_ref]})
                        actions.append({"id": f"a{len(actions)}", "op": "EXPAND", "ref": nxt_ref, "cost": 1})
                else:
                    if ref not in seen_refs and len(actions) < 5:
                        seen_refs.add(ref)
                        open_items.append({"id": f"u_page_{pg}", "kind": "evidence_page", "status": "missing_evidence", "refs": [ref]})
                        actions.append({"id": f"a{len(actions)}", "op": "READ", "ref": ref, "cost": 1})
            if not self.search_hits and self.case.allowed_sources and len(actions) < 5:
                s0 = self.case.allowed_sources[0].source_id
                valid_pgs = self.ws.valid_pages(s0)
                if (1 in valid_pgs or not valid_pgs) and (s0, 1) not in self.read_doc_pages:
                    ref0 = f"{s0}:p1"
                    open_items.append({"id": "u_first_page", "kind": "evidence_page", "status": "missing_evidence", "refs": [ref0]})
                    actions.append({"id": f"a{len(actions)}", "op": "READ", "ref": ref0, "cost": 1})
            has_any_read = bool(self.read_doc_pages or self.partial_doc_pages)

        if has_any_read and not self.stop_search_applied and len(actions) < 6:
            actions.append({"id": f"a{len(actions)}", "op": "STOP_SEARCH", "ref": "", "cost": 0})

        has_repeat = any(r.get("result") == "repeat" for r in self.recent_trace[-3:])
        state = {
            "open": open_items[:6],
            "checked": checked[:8],
            "complete": (len(open_items) == 0 and has_any_read),
            "duplicate_detected": has_repeat,
        }
        return state, actions[:6]


def _deterministic_search_policy(state: dict[str, Any], actions: list[dict[str, Any]]) -> tuple[str, str]:
    """`R2` baseline: prioritize result-critical gaps by kind then reading cost; stop if complete+duplicate."""
    open_items = state.get("open") or []
    priority = {"filter": 0, "chart": 1, "scope": 2, "join_key": 3, "evidence_page": 4, "cross_page": 5, "schema": 6}
    ref_to_prio: dict[str, int] = {}
    for item in open_items:
        p = priority.get(str(item.get("kind", "")), 9)
        for rf in item.get("refs") or []:
            ref_to_prio[str(rf)] = min(p, ref_to_prio.get(str(rf), 9))

    fetch_cands = [a for a in actions if a["op"] in ("READ", "REREAD", "EXPAND")]
    if fetch_cands:
        fetch_cands.sort(key=lambda a: (ref_to_prio.get(str(a["ref"]), 9), int(a.get("cost", 1)), a["id"]))
        return str(fetch_cands[0]["id"]), "GAP"
    if state.get("complete") or state.get("duplicate_detected"):
        for a in actions:
            if a["op"] == "STOP_SEARCH":
                return str(a["id"]), "SUFFICIENT" if state.get("complete") else "DUPLICATE"
    return "a0", "KEEP"


def _apply_search_action(
    action: dict[str, Any],
    ws: DABstepWorkspace | DocumentWorkspace,
    tracker: SearchTracker,
    ctx_mgr: AtomicContextManager,
    tool_counts: dict[str, int],
) -> tuple[bool, str]:
    """Execute a validated search control action (never pins ERROR text; tracks prefetch tool counts)."""
    op = str(action.get("op", "CONTINUE"))
    ref = str(action.get("ref", ""))
    if op == "CONTINUE":
        return False, "noop_continue"
    if op == "STOP_SEARCH":
        tracker.stop_search_applied = True
        ctx_mgr.add_guidance_note(
            "Exploration sufficiency check passed. Stop repeated schema/file lookups and compute/verify the exact final answer now."
        )
        tracker.version += 1
        return True, ""
    if op in ("READ", "EXPAND") and isinstance(ws, DABstepWorkspace):
        m = re.match(r"^([^:]+):(\d+)-(\d+)$", ref)
        if not m:
            return False, f"invalid_ref:{ref}"
        fn, sl, el = m.group(1), int(m.group(2)), int(m.group(3))
        tool_counts["dm_prefetch_read_file"] = tool_counts.get("dm_prefetch_read_file", 0) + 1
        content = ws.read_file(fn, sl, el)
        if _is_tool_error("read_file", content):
            tracker.record_tool_obs("read_file", {"filename": fn, "start_line": sl, "end_line": el}, content)
            return False, content[:120]
        delivered = content[:1400]
        if len(content) > 1400:
            last_nl = delivered.rfind("\n")
            if last_nl > 0:
                delivered = delivered[:last_nl]
            delivered = delivered + "\n... [truncated]"
        tracker.record_tool_obs("read_file", {"filename": fn, "start_line": sl, "end_line": el}, delivered)
        ctx_mgr.add_pinned_fact(f"Provenance {ref}:\n{delivered}")
        return True, ""
    if op in ("READ", "EXPAND") and isinstance(ws, DocumentWorkspace):
        m = re.match(r"^(.+):p(\d+)$", ref)
        if not m:
            return False, f"invalid_ref:{ref}"
        sid, pg = m.group(1), int(m.group(2))
        tool_counts["dm_prefetch_read_page"] = tool_counts.get("dm_prefetch_read_page", 0) + 1
        # Advance start_char past any already-covered leading prefix so partial pages actually progress!
        ivs = tracker.read_doc_page_intervals.get((sid, pg), [])
        next_sc = ivs[0][1] if (ivs and ivs[0][0] == 0) else 0
        content = ws.read_page(sid, pg, next_sc, 1500)
        tracker.record_tool_obs("read_page", {"source_id": sid, "page": pg, "start_char": next_sc, "max_chars": 1500}, content)
        if _is_tool_error("read_page", content):
            return False, content[:120]
        ctx_mgr.add_pinned_fact(f"Provenance {ref} (chars {next_sc}+):\n{content}")
        return True, ""
    if op == "REREAD" and isinstance(ws, DocumentWorkspace):
        m = re.match(r"^(.+):p(\d+):(.+)$", ref)
        if not m:
            return False, f"invalid_ref:{ref}"
        sid, pg, rid = m.group(1), int(m.group(2)), m.group(3)
        tool_counts["dm_prefetch_read_region"] = tool_counts.get("dm_prefetch_read_region", 0) + 1
        content = ws.read_region(sid, pg, rid)
        tracker.record_tool_obs("read_region", {"source_id": sid, "page": pg, "region_id": rid}, content)
        if _is_tool_error("read_region", content):
            return False, content[:120]
        if "UNAVAILABLE_NO_VISION_CACHE" in content:
            return False, "unavailable_no_vision_cache"
        ctx_mgr.add_pinned_fact(f"Visual/Region Provenance {ref}:\n{content[:1500]}")
        return True, ""
    return False, f"unsupported_op:{op}"


# ---------------------------------------------------------------------------
# Unified QA Runner for Process 1 (`search`: R0-R4) & Process 2 (`prune`: C0-C5)
# ---------------------------------------------------------------------------


def _filter_downstream_cards(rule_cards: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Allow ONLY verified (`probe=='pass'`) cards in approved statuses into Stage 3B downstream QA."""
    if not rule_cards:
        return []
    out: list[dict[str, Any]] = []
    for c in rule_cards:
        if not isinstance(c, dict):
            continue
        st = str(c.get("status") or "")
        probe = str(c.get("probe") or "")
        if st not in _DOWNSTREAM_ALLOWED_CARD_STATUSES:
            continue
        if probe != "pass":
            continue
        out.append(c)
    return out


def _doc_pages_sha256(doc_obj: dict[str, Any]) -> str:
    """Compute canonical SHA-256 directly from disk-verified parsed document `pages` (never trusts self-reported meta)."""
    return hashlib.sha256(
        json.dumps(doc_obj.get("pages", []), sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _validate_downstream_cards_for_case(
    case: Case,
    cards: list[dict[str, Any]],
    ws: DABstepWorkspace | DocumentWorkspace | None = None,
    *,
    verified_source_aliases: dict[str, str] | None = None,
) -> None:
    """Bind-verify EVERY downstream card's `(source_id, page_no, verified_sha256)` against disk-verified case sources."""
    if not cards:
        return
    if not isinstance(ws, DocumentWorkspace):
        raise ValueError(
            f"Downstream rule cards require a disk-verified DocumentWorkspace for case {case.case_id!r} "
            f"(got {type(ws).__name__})."
        )
    bound_sources: dict[str, dict[str, Any]] = {}
    for s in case.allowed_sources:
        sid = str(s.source_id or "")
        if not sid:
            continue
        if sid not in ws._docs:
            raise ValueError(
                f"Bound case source {sid!r} is missing from DocumentWorkspace for case {case.case_id!r}."
            )
        bound_sources[sid] = {
            "sha256": str(s.sha256 or "").strip(),
            "pages_sha256": _doc_pages_sha256(ws._docs[sid]),
            "valid_pages": ws.valid_pages(sid),
        }
    for canon_sid, case_sid in (verified_source_aliases or {}).items():
        c_id = str(canon_sid or "").strip()
        t_id = str(case_sid or "").strip()
        if not c_id or not t_id:
            continue
        if t_id not in bound_sources:
            raise ValueError(
                f"Verified source alias {c_id!r} -> {t_id!r} does not target an allowed source of case {case.case_id!r}."
            )
        if c_id in bound_sources and bound_sources[c_id] != bound_sources[t_id]:
            raise ValueError(
                f"Conflicting verified source alias {c_id!r} -> {t_id!r} for case {case.case_id!r}."
            )
        bound_sources[c_id] = bound_sources[t_id]

    for card in cards:
        cid = str(card.get("card_id") or "")
        refs = card.get("source_refs")
        if not isinstance(refs, list) or not refs:
            raise ValueError(
                f"Downstream rule card {cid!r} missing required `source_refs` for case {case.case_id!r}."
            )
        card_sha = str(card.get("source_sha256") or "").strip()
        if not card_sha:
            raise ValueError(
                f"Downstream rule card {cid!r} missing required `source_sha256` for case {case.case_id!r}."
            )
        card_pages_sha = str(card.get("source_pages_sha256") or "").strip()
        ref_shas = card.get("source_ref_shas") if isinstance(card.get("source_ref_shas"), dict) else {}
        ref_pages_shas = card.get("source_ref_pages_shas") if isinstance(card.get("source_ref_pages_shas"), dict) else {}

        parsed_refs: list[tuple[str, int]] = []
        distinct_sids: list[str] = []
        for ref in refs:
            ref_s = str(ref or "").strip()
            m_ref = re.match(r"^(.+):p(\d+)$", ref_s)
            if not m_ref:
                raise ValueError(
                    f"Downstream rule card {cid!r} has invalid source_ref {ref_s!r} (expected '<source_id>:p<page>')."
                )
            src_id = m_ref.group(1)
            pg_no = int(m_ref.group(2))
            b_src = bound_sources.get(src_id)
            if b_src is None:
                raise ValueError(
                    f"Downstream rule card {cid!r} references unauthorized source {ref_s!r} "
                    f"(source_id={src_id!r} not in case {case.case_id!r} allowed_sources={sorted(bound_sources.keys())})."
                )
            if not b_src["valid_pages"] or pg_no not in b_src["valid_pages"]:
                raise ValueError(
                    f"Downstream rule card {cid!r} references invalid/out-of-bounds page {ref_s!r} for case {case.case_id!r}."
                )
            parsed_refs.append((src_id, pg_no))
            if src_id not in distinct_sids:
                distinct_sids.append(src_id)

        primary_sid = parsed_refs[0][0]
        for src_id in distinct_sids:
            b_src = bound_sources[src_id]
            if src_id in ref_shas:
                rsha = str(ref_shas[src_id] or "").strip()
            elif len(distinct_sids) == 1 and src_id == primary_sid:
                rsha = card_sha
            else:
                raise ValueError(
                    f"Downstream rule card {cid!r} missing required `source_ref_shas[{src_id!r}]` "
                    f"for multi-source binding in case {case.case_id!r}."
                )
            if src_id in ref_pages_shas:
                r_pages_sha = str(ref_pages_shas[src_id] or "").strip()
            elif src_id == primary_sid:
                r_pages_sha = card_pages_sha
            else:
                r_pages_sha = ""
            sha_ok = bool(rsha and b_src["sha256"] and rsha == b_src["sha256"])
            pages_ok = bool(r_pages_sha and b_src["pages_sha256"] and r_pages_sha == b_src["pages_sha256"])
            if not (sha_ok or pages_ok):
                raise ValueError(
                    f"Downstream rule card {cid!r} digest does not match bound source {src_id!r} "
                    f"(got sha={rsha!r}, expected={b_src['sha256']!r}) in case {case.case_id!r}."
                )

        primary_src = bound_sources[primary_sid]
        primary_pages_sha = str(ref_pages_shas.get(primary_sid) or card_pages_sha).strip()
        primary_match = bool(primary_src["sha256"] and card_sha == primary_src["sha256"]) or bool(
            primary_pages_sha and primary_src["pages_sha256"] and primary_pages_sha == primary_src["pages_sha256"]
        )
        if not primary_match:
            raise ValueError(
                f"Downstream rule card {cid!r} source_sha256={card_sha!r} does not match bound source "
                f"{primary_sid!r} (expected {primary_src['sha256']!r}) in case {case.case_id!r}."
            )


def _build_qa_prompts_and_tools(
    case: Case,
    ws: DABstepWorkspace | DocumentWorkspace,
    *,
    enable_restore_tool: bool = False,
    rule_cards: list[dict[str, Any]] | None = None,
    verified_source_aliases: dict[str, str] | None = None,
) -> tuple[str, str, list[dict[str, Any]]]:
    clean_cards = _filter_downstream_cards(rule_cards)
    _validate_downstream_cards_for_case(case, clean_cards, ws, verified_source_aliases=verified_source_aliases)
    if isinstance(ws, DABstepWorkspace):
        files_info = ", ".join(f"{f['name']} ({f['size_bytes']} B)" for f in ws.list_files())
        sys_prompt = (
            "You are an expert financial data analyst answering DABstep questions.\n"
            f"Available files under `./data`: {files_info}.\n"
            "Available DuckDB tables (read-only): payments, fees, merchant_data, acquirer_countries, merchant_category_codes.\n"
            "Instructions:\n"
            "1. Inspect relevant rules in `manual.md` / `payments-readme.md` and verify data values before finalizing.\n"
            "2. Use `run_python` and/or `run_sql` to compute exact answers. Never guess numbers.\n"
            "3. When ready, output ONLY the exact final answer string matching formatting guidelines."
        )
        tools = [_TOOL_LIST_FILES, _TOOL_READ_FILE, _TOOL_RUN_PYTHON, _TOOL_RUN_SQL]
    else:
        src_summary = json.dumps(ws.list_sources(), ensure_ascii=False)
        cards_block = ""
        if clean_cards:
            compact_cards = [
                {k: c.get(k) for k in ("card_id", "kind", "definition", "unit", "period", "applicability", "status", "source_refs")}
                for c in clean_cards
            ][:20]
            cards_block = f"\nFrozen Document Rule Cards (verified & conflict-preserved):\n{json.dumps(compact_cards, ensure_ascii=False)}\n"
        sys_prompt = (
            "You are an expert multimodal financial and document analyst.\n"
            f"Available read-only sources: {src_summary}\n"
            f"{cards_block}"
            "Instructions:\n"
            "1. Use `search_text`, `read_page`, and `read_region` to locate and verify exact figures, tables, charts, units, and footnotes.\n"
            "2. Use `run_python` for exact multi-step arithmetic.\n"
            "3. If the document genuinely lacks required evidence, answer 'Not answerable'.\n"
            "4. When ready, output ONLY the concise final answer string — no explanation or markdown."
        )
        tools = [_TOOL_DOC_LIST_SOURCES, _TOOL_DOC_SEARCH_TEXT, _TOOL_DOC_READ_PAGE, _TOOL_DOC_READ_REGION, _TOOL_DOC_RUN_PYTHON]

    if enable_restore_tool:
        tools = [*tools, _TOOL_RESTORE_CONTEXT_BLOCK]

    user_prompt = (
        f"Question: {case.question}\n\n"
        f"Formatting Guidelines: {case.guidelines}\n\n"
        "Output ONLY the exact final answer string."
    )
    return sys_prompt, user_prompt, tools


def run_qa_case_with_hooks(
    case: Case,
    *,
    phase: str,  # "search" | "prune" | "downstream_qa"
    arm: str,
    main_client: ChatClient,
    dm_client: GeminiDecisionClient | None = None,
    max_turns: int = 10,
    max_dm_calls: int = 2,
    prune_token_threshold: int = 12000,
    prune_block_threshold: int = 4,
    prune_target_tokens: int = 8000,
    vision_cache: dict[str, dict[str, Any]] | None = None,
    rule_cards: list[dict[str, Any]] | None = None,
    controlled_prefix_blocks: list[dict[str, Any]] | None = None,
    allow_synthetic_dabstep: bool = False,
    spec_discard_settle_timeout_s: float = 10.0,
    late_spec_log_path: Path | None = None,
    execution_id: str | None = None,
    verified_source_aliases: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run one QA case under any arm of Process 1 (`R0`-`R4`), Process 2 (`C0`-`C5`), or Stage 3B downstream QA."""
    execution_id = execution_id or uuid.uuid4().hex[:12]
    clean_cards = _filter_downstream_cards(rule_cards)
    ws = open_workspace(
        case,
        vision_cache=vision_cache,
        rule_cards=None,
        allow_synthetic_dabstep=allow_synthetic_dabstep,
        source_aliases=verified_source_aliases,
    )
    _validate_downstream_cards_for_case(case, clean_cards, ws, verified_source_aliases=verified_source_aliases)
    if isinstance(ws, DocumentWorkspace) and clean_cards:
        ws.rule_cards = list(clean_cards)
    is_prune = phase == "prune" and arm in ("C1", "C2", "C3", "C4", "C5")
    sys_prompt, user_prompt, tools = _build_qa_prompts_and_tools(
        case,
        ws,
        enable_restore_tool=is_prune,
        rule_cards=clean_cards,
        verified_source_aliases=verified_source_aliases,
    )
    ctx_mgr = AtomicContextManager(
        sys_prompt,
        user_prompt,
        target_tokens=prune_target_tokens,
        tool_schema_tokens=_est_tokens(tools),
    )
    tracker = SearchTracker(case, ws)
    used_tool_call_ids: set[str] = set()

    # Optional controlled-prefix injection (strictly validated + continuability probed before turn 1!)
    if controlled_prefix_blocks:
        for p_idx, pb in enumerate(controlled_prefix_blocks, start=1):
            if not isinstance(pb, dict) or "assistant_msg" not in pb or "tool_msgs" not in pb:
                raise ValueError(f"Invalid controlled_prefix_block at index {p_idx}: missing assistant_msg/tool_msgs")
            if not isinstance(pb["assistant_msg"], dict) or pb["assistant_msg"].get("role") != "assistant":
                raise ValueError(f"Invalid controlled_prefix_block at index {p_idx}: assistant_msg must be role='assistant'")
            if not isinstance(pb["tool_msgs"], list) or len(pb["tool_msgs"]) == 0:
                raise ValueError(f"Invalid controlled_prefix_block at index {p_idx}: tool_msgs must be a non-empty list")
            norm_a = copy.deepcopy(pb["assistant_msg"])
            if not isinstance(norm_a.get("tool_calls"), list) or len(norm_a["tool_calls"]) == 0:
                raise ValueError(f"Invalid controlled_prefix_block at index {p_idx}: assistant_msg must have non-empty tool_calls")
            for tc in norm_a["tool_calls"]:
                if not isinstance(tc, dict) or tc.get("type") != "function":
                    raise ValueError(f"Invalid controlled_prefix_block at index {p_idx}: tool_call missing type='function'")
                if tc.get("id"):
                    used_tool_call_ids.add(str(tc["id"]))
            committed_pref = ctx_mgr.append_block(
                turn=p_idx,
                assistant_msg=norm_a,
                tool_msgs=pb["tool_msgs"],
                summary=pb.get("summary", f"prefix_{p_idx}"),
                deps=pb.get("deps", []),
                pinned=bool(pb.get("pinned", False)),
            )
            if committed_pref is None:
                raise ValueError(f"Invalid controlled_prefix_block at index {p_idx}: failed OpenAI tool protocol validation")
        # Probe continuability: next model turn MUST be able to append an assistant turn cleanly!
        ok_cont, err_cont = validate_openai_tool_protocol([*ctx_mgr.render_messages(), {"role": "assistant", "content": "probe"}])
        if not ok_cont:
            raise ValueError(f"Invalid controlled_prefix_blocks: prefix is not continuable ({err_cont})")

    t0 = time.monotonic()
    prompt_toks = 0
    comp_toks = 0
    discarded_prompt_toks = 0
    discarded_comp_toks = 0
    dm_block_s = 0.0
    spec_discard_wait_s = 0.0
    spec_discard_unknown_usage_count = 0
    dm_calls_used = 0
    prune_triggered = False
    decision_events: list[dict[str, Any]] = []
    trace: list[dict[str, Any]] = []
    tool_counts: dict[str, int] = {}
    status = "ok"
    final_text = ""
    final_error: str | None = None
    final_finish_reason: str | None = None
    spec_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="spec_main")
    doomed_spec_futs: list[Any] = []
    dm_meta = {"phase": phase, "arm": arm, "unit_id": case.case_id}

    pending_spec_resp: dict[str, Any] | None = None

    def _build_prune_snapshot(v_snap: int, turn_idx: int, eligible: list[ContextBlock]) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
        sid = f"{case.benchmark}/{case.case_id}/prune/{v_snap}"
        cands = sorted(eligible, key=lambda b: (-b.tokens, b.turn))[:4]
        actions = [{"id": "a0", "op": "KEEP", "ref": "", "cost": 0}]
        for b in cands:
            actions.append({"id": f"a{len(actions)}", "op": "OFFLOAD", "ref": b.block_id, "cost": 0})
        if len(cands) >= 2 and len(actions) < 6:
            pair_ref = ",".join(b.block_id for b in cands[:2])
            actions.append({"id": f"a{len(actions)}", "op": "OFFLOAD", "ref": pair_ref, "cost": 0})
        snap = {
            "sid": sid,
            "phase": "prune",
            "task": case.question[:240],
            "budget": {"turns_left": max(1, max_turns - turn_idx + 1), "ctx_left": max(0, 32000 - ctx_mgr.active_tokens())},
            "trace": tracker.snapshot_trace(),
            "state": {} if arm == "C2" else ctx_mgr.block_state_for_dm(),
            "actions": actions[:6],
        }
        return sid, actions[:6], snap

    def _apply_prune_result(
        res: DecisionResult | None,
        *,
        sid: str,
        v_snap: int,
        deadline_mono: float | None,
        actions: list[dict[str, Any]],
        t_send_fallback: float,
        request_id_fallback: str = "",
    ) -> None:
        applied = False
        valid_ids = [a["id"] for a in actions]
        ok_commit, rej = _check_decision_commit(
            res,
            expected_sid=sid,
            submitted_version=v_snap,
            current_version=ctx_mgr.blocks_version,
            deadline_mono=deadline_mono,
            valid_action_ids=valid_ids,
        )
        if ok_commit and res is not None:
            act = next((a for a in actions if a["id"] == res.choice), None)
            if act is not None and act["op"] == "OFFLOAD":
                bids = [x.strip() for x in str(act["ref"]).split(",") if x.strip()]
                changed, rej = ctx_mgr.offload_blocks(bids)
                applied = bool(changed)
        decision_events.append({
            "phase": "prune", "arm": arm, "sid": sid, "v": v_snap,
            "request_id": (res.request_id if (res and res.request_id) else request_id_fallback),
            "dm_ok": bool(res is not None and res.ok),
            "candidate_ids": valid_ids,
            "chosen": res.choice if res else "", "reason": res.reason if res else "", "applied": applied,
            "reject_reason": rej, "t_send": res.t_send if res else t_send_fallback,
            "t_recv": res.t_recv if res else time.time(), "t_apply": time.time(),
            "dm_prompt_tokens": res.prompt_tokens if res else 0,
            "dm_output_tokens": res.output_tokens if res else 0,
            "dm_thinking_tokens": res.thinking_tokens if res else 0,
        })

    def _run_pre_turn_sliding_window() -> None:
        """Handles fixed pre-turn sliding window baseline (`C1`) ONLY; `C2`/`C3`/`C4`/`C5` share the exact tool checkpoint."""
        nonlocal prune_triggered
        if phase != "prune" or arm != "C1":
            return
        over_thresh = (
            ctx_mgr.active_tokens() >= prune_token_threshold
            or ctx_mgr.completed_block_count() >= prune_block_threshold
        )
        eligible = ctx_mgr.eligible_offload_blocks(keep_last_n=2)
        if not (over_thresh and eligible):
            return
        prune_triggered = True
        changed = ctx_mgr.apply_sliding_window(keep_last_n=2)
        decision_events.append({
            "phase": "prune", "arm": arm, "v": ctx_mgr.blocks_version,
            "chosen": f"sliding:{changed}", "applied": bool(changed), "reject_reason": "",
        })

    try:
        for turn in range(1, max_turns + 1):
            ctx_mgr.tick_turn(turn)
            _run_pre_turn_sliding_window()

            # --- Main 27B Turn (either fresh call or accepted speculative call) ---
            if pending_spec_resp is not None:
                resp = pending_spec_resp
                pending_spec_resp = None
            else:
                messages = ctx_mgr.render_messages()
                resp = main_client.complete(messages, tools=tools, max_tokens=2048, temperature=0.0)
                prompt_toks += resp["prompt_tokens"]
                comp_toks += resp["completion_tokens"]

            if not resp["ok"]:
                status = "llm_error"
                final_finish_reason = resp.get("finish_reason", "error")
                final_error = resp.get("error")
                trace.append({"turn": turn, "error": final_error})
                break

            msg = resp["message"]
            raw_tcalls = resp["tool_calls"]
            if not raw_tcalls:
                final_finish_reason = resp.get("finish_reason")
                if final_finish_reason == "length":
                    status = "llm_error"
                    final_error = "truncated_final_answer_finish_reason_length"
                    final_text = ""
                else:
                    final_text = resp["content"]
                trace.append({"turn": turn, "assistant": final_text[:1000], "finish_reason": final_finish_reason})
                break

            # Normalize tool-call envelopes BEFORE execution & history commit (fixes P0 #3)
            norm_tcalls, exec_specs = _normalize_tool_calls(raw_tcalls, turn=turn, used_ids=used_tool_call_ids)
            assistant_entry: dict[str, Any] = {
                "role": "assistant",
                "content": msg.get("content") or "",
                "tool_calls": norm_tcalls,
            }

            # --- Identical Pre-Tool Snapshot, Action Menu & Post-Tool Commit Point for `C3` (det), `C4` (sync), and `C2`/`C5` (async) ---
            pending_prune_async: tuple[DecisionHandle, list[dict[str, Any]], str] | None = None
            pending_prune_sync: tuple[DecisionResult, list[dict[str, Any]], int, str, float] | None = None
            pending_prune_det: tuple[dict[str, Any], list[str], int, str] | None = None
            if phase == "prune" and arm in ("C2", "C3", "C4", "C5") and dm_calls_used < max_dm_calls:
                over_thresh_cp = (
                    ctx_mgr.active_tokens() >= prune_token_threshold
                    or (ctx_mgr.completed_block_count() + 1) >= prune_block_threshold
                )
                eligible_cp = ctx_mgr.eligible_offload_blocks(keep_last_n=0)
                if over_thresh_cp and eligible_cp:
                    v_snap = ctx_mgr.blocks_version
                    sid, actions, snap = _build_prune_snapshot(v_snap, turn + 1, eligible_cp)
                    if arm == "C3":
                        # Pick strictly from the EXACT SAME candidate menu `actions` as C2/C4/C5!
                        prune_triggered = True
                        dm_calls_used += 1
                        blk_by_id = {b.block_id: b for b in eligible_cp}
                        offload_acts = [a for a in actions if a["op"] == "OFFLOAD"]
                        if offload_acts:
                            def _det_action_score(act_item: dict[str, Any]) -> tuple[int, int, int, str]:
                                bids = [x.strip() for x in str(act_item["ref"]).split(",") if x.strip()]
                                blks = [blk_by_id[bid] for bid in bids if bid in blk_by_id]
                                total_deps = sum(len(b.deps) for b in blks)
                                total_toks = sum(b.tokens for b in blks)
                                earliest_t = min((b.turn for b in blks), default=999999)
                                return (total_deps, -total_toks, earliest_t, str(act_item["id"]))
                            best_act = min(offload_acts, key=_det_action_score)
                        else:
                            best_act = actions[0]
                        pending_prune_det = (best_act, [a["id"] for a in actions], v_snap, sid)
                    elif dm_client is not None:
                        prune_triggered = True
                        dm_calls_used += 1
                        if arm == "C4":
                            # Strict synchronous blocking BEFORE tools run, committed at exact same post-tool point as C3/C5!
                            t_w0 = time.monotonic()
                            t_send_wall = time.time()
                            p_res = dm_client.decide_sync(snap, meta=dm_meta)
                            dm_block_s += time.monotonic() - t_w0
                            pending_prune_sync = (p_res, actions, v_snap, sid, t_send_wall)
                        else:
                            handle = dm_client.submit(snap, submitted_version=v_snap, meta=dm_meta)
                            pending_prune_async = (handle, actions, sid)

            # Execute all tool calls in this turn atomically (overlapped with async prune handle if active)
            tool_msgs: list[dict[str, Any]] = []
            turn_deps: list[str] = []
            turn_summaries: list[str] = []
            for tc_id, tname, parsed_args, parse_err in exec_specs:
                tool_counts[tname] = tool_counts.get(tname, 0) + 1
                if parse_err is not None:
                    obs = parse_err
                else:
                    obs = _execute_unified_tool(tname, parsed_args, ws, ctx_mgr if is_prune else None, current_turn=turn)
                deps = tracker.record_tool_obs(tname, parsed_args, obs)
                turn_deps.extend(deps)
                turn_summaries.append(f"{tname}({str(parsed_args)[:60]})")
                tool_msgs.append({"role": "tool", "tool_call_id": tc_id, "content": obs})

            # Commit prune at the EXACT SAME post-tool / pre-append checkpoint for C2, C3, C4, and C5!
            if pending_prune_det is not None:
                best_act, valid_ids_det, p_vsnap, p_sid = pending_prune_det
                if p_vsnap != ctx_mgr.blocks_version:
                    applied_det = False
                    rej_det = "stale_version"
                elif best_act["op"] == "OFFLOAD":
                    pick_ids = [x.strip() for x in str(best_act["ref"]).split(",") if x.strip()]
                    changed_det, rej_det = ctx_mgr.offload_blocks(pick_ids)
                    applied_det = bool(changed_det)
                else:
                    applied_det = False
                    rej_det = ""
                decision_events.append({
                    "phase": "prune", "arm": arm, "sid": p_sid, "v": p_vsnap,
                    "request_id": "",
                    "candidate_ids": valid_ids_det,
                    "chosen": str(best_act["id"]), "reason": "BUDGET" if best_act["op"] == "OFFLOAD" else "KEEP",
                    "applied": applied_det, "reject_reason": rej_det,
                    "t_apply": time.time(),
                })
                pending_prune_det = None
            elif pending_prune_sync is not None:
                p_res, p_actions, p_vsnap, p_sid, p_tsend = pending_prune_sync
                _apply_prune_result(
                    p_res,
                    sid=p_sid,
                    v_snap=p_vsnap,
                    deadline_mono=None,
                    actions=p_actions,
                    t_send_fallback=p_tsend,
                )
                pending_prune_sync = None
            elif pending_prune_async is not None and dm_client is not None:
                p_handle, p_actions, p_sid = pending_prune_async
                t_w0 = time.monotonic()
                p_res = dm_client.poll(p_handle, wait_s=p_handle.deadline_s)
                dm_block_s += time.monotonic() - t_w0
                _apply_prune_result(
                    p_res,
                    sid=p_sid,
                    v_snap=p_handle.submitted_version,
                    deadline_mono=p_handle.deadline_mono,
                    actions=p_actions,
                    t_send_fallback=p_handle.t_send,
                    request_id_fallback=p_handle.request_id,
                )
                pending_prune_async = None

            # IDENTICAL hard-pinning rule across C2, C3, C4, C5 (eliminates C2 vs C5 pinning confound!)
            pin_blk = (phase == "prune" and arm in ("C2", "C3", "C4", "C5")) and any(d in _HARD_PIN_DEPS for d in turn_deps)
            committed_blk = ctx_mgr.append_block(
                turn=turn,
                assistant_msg=assistant_entry,
                tool_msgs=tool_msgs,
                summary="; ".join(turn_summaries)[:140],
                deps=list(dict.fromkeys(turn_deps)),
                pinned=pin_blk,
            )
            if committed_blk is None:
                status = "llm_error"
                final_error = "context_protocol_append_rejected"
                trace.append({"turn": turn, "error": final_error})
                break
            trace.append({"turn": turn, "tools": turn_summaries, "v": tracker.version})

            # --- Process 1: Search & Exploration Control Hook (`R1`-`R4`) ---
            if phase == "search" and arm in ("R1", "R2", "R3", "R4") and dm_calls_used < max_dm_calls and turn < max_turns:
                state, structured_actions = tracker.build_structured_state_and_menu()
                # Identical trigger condition AND structured-action gate across R1, R2, R3, R4!
                should_trigger = (
                    ((turn == 1) or bool(state.get("open")) or bool(state.get("duplicate_detected")))
                    and (len(structured_actions) > 1)
                )
                if arm == "R1":
                    actions = tracker.build_trace_only_menu()
                    menu_mode = "trace_only"
                else:
                    actions = structured_actions
                    menu_mode = "structured_state"

                if should_trigger and len(actions) > 1:
                    dm_calls_used += 1
                    v_snap = tracker.version
                    sid = tracker.sid("search")
                    valid_ids = [a["id"] for a in actions]

                    if arm == "R2":
                        choice_id, reason_code = _deterministic_search_policy(state, actions)
                        act = next((a for a in actions if a["id"] == choice_id), actions[0])
                        applied, rej = _apply_search_action(act, ws, tracker, ctx_mgr, tool_counts)
                        decision_events.append({
                            "phase": "search", "arm": arm, "menu_mode": menu_mode, "sid": sid, "v": v_snap,
                            "request_id": "",
                            "candidate_ids": valid_ids,
                            "chosen": choice_id, "reason": reason_code, "applied": applied,
                            "reject_reason": rej, "t_apply": time.time(),
                        })
                    elif dm_client is not None:
                        snap = {
                            "sid": sid,
                            "phase": "search",
                            "task": case.question[:260],
                            "budget": {
                                "turns_left": max_turns - turn,
                                "tool_calls_used": tracker.tool_calls_used,
                                "ctx_left": max(0, 32000 - ctx_mgr.active_tokens()),
                            },
                            "trace": tracker.snapshot_trace(),
                            "state": {} if arm == "R1" else state,
                            "actions": actions,
                        }
                        if arm == "R3":
                            t_w0 = time.monotonic()
                            res = dm_client.decide_sync(snap, meta=dm_meta)
                            dm_block_s += time.monotonic() - t_w0
                            ok_c, rej = _check_decision_commit(
                                res,
                                expected_sid=sid,
                                submitted_version=v_snap,
                                current_version=tracker.version,
                                deadline_mono=None,
                                valid_action_ids=valid_ids,
                            )
                            applied = False
                            if ok_c:
                                act = next((a for a in actions if a["id"] == res.choice), actions[0])
                                applied, rej = _apply_search_action(act, ws, tracker, ctx_mgr, tool_counts)
                            decision_events.append({
                                "phase": "search", "arm": arm, "menu_mode": menu_mode, "sid": sid, "v": v_snap,
                                "request_id": res.request_id,
                                "dm_ok": bool(res.ok),
                                "candidate_ids": valid_ids,
                                "chosen": res.choice, "reason": res.reason, "applied": applied,
                                "reject_reason": rej, "t_send": res.t_send, "t_recv": res.t_recv,
                                "t_apply": time.time(), "dm_prompt_tokens": res.prompt_tokens,
                                "dm_output_tokens": res.output_tokens, "dm_thinking_tokens": res.thinking_tokens,
                            })
                        else:
                            # Async (`R1` / `R4`): true FIRST_COMPLETED overlap; non-blocking in-flight discard!
                            handle = dm_client.submit(snap, submitted_version=v_snap, meta=dm_meta)
                            spec_messages = ctx_mgr.render_messages()
                            spec_fut = spec_pool.submit(
                                main_client.complete,
                                spec_messages,
                                tools=tools,
                                max_tokens=2048,
                                temperature=0.0,
                            )

                            rem = max(0.0, handle.deadline_mono - dm_client._clock())
                            done_futs, _ = futures_wait({handle.future, spec_fut}, timeout=rem, return_when=FIRST_COMPLETED)

                            spec_resp: dict[str, Any] | None = None
                            spec_cancelled = False
                            spec_deferred_discard = False
                            res: DecisionResult | None = None

                            if handle.future in done_futs:
                                res = dm_client.poll(handle, wait_s=0.0)
                            else:
                                if spec_fut in done_futs:
                                    spec_resp = spec_fut.result()
                                t_b0 = time.monotonic()
                                res = dm_client.poll(handle, wait_s=max(0.0, handle.deadline_mono - dm_client._clock()))
                                dm_block_s += time.monotonic() - t_b0

                            ok_c, rej = _check_decision_commit(
                                res,
                                expected_sid=sid,
                                submitted_version=handle.submitted_version,
                                current_version=tracker.version,
                                deadline_mono=handle.deadline_mono,
                                valid_action_ids=valid_ids,
                            )
                            applied = False
                            redirect_applied = False
                            if ok_c and res is not None:
                                act = next((a for a in actions if a["id"] == res.choice), actions[0])
                                if act["op"] != "CONTINUE":
                                    # Attempt non-blocking cancel BEFORE running redirect action (off critical path!)
                                    if spec_resp is None:
                                        spec_cancelled = spec_fut.cancel()
                                    redirect_applied, rej = _apply_search_action(act, ws, tracker, ctx_mgr, tool_counts)
                                    applied = redirect_applied

                            if redirect_applied:
                                if spec_resp is not None:
                                    discarded_prompt_toks += spec_resp["prompt_tokens"]
                                    discarded_comp_toks += spec_resp["completion_tokens"]
                                    prompt_toks += spec_resp["prompt_tokens"]
                                    comp_toks += spec_resp["completion_tokens"]
                                elif not spec_cancelled:
                                    # Do NOT block next turn's work waiting for doomed speculative call; settle in finally!
                                    doomed_spec_futs.append(spec_fut)
                                    spec_deferred_discard = True
                                pending_spec_resp = None
                            else:
                                # If spec_fut was already cancelled before redirect failed, issue fresh call next turn (NEVER call .result() on cancelled future!)
                                if spec_cancelled:
                                    pending_spec_resp = None
                                else:
                                    if spec_resp is None:
                                        spec_resp = spec_fut.result()
                                    prompt_toks += spec_resp["prompt_tokens"]
                                    comp_toks += spec_resp["completion_tokens"]
                                    pending_spec_resp = spec_resp

                            decision_events.append({
                                "phase": "search", "arm": arm, "menu_mode": menu_mode, "sid": sid, "v": v_snap,
                                "request_id": (res.request_id if (res and res.request_id) else handle.request_id),
                                "dm_ok": bool(res is not None and res.ok),
                                "candidate_ids": valid_ids,
                                "chosen": res.choice if res else "", "reason": res.reason if res else "",
                                "applied": applied, "reject_reason": rej,
                                "speculative_discarded": redirect_applied,
                                "speculative_cancelled": spec_cancelled,
                                "speculative_deferred_discard": spec_deferred_discard,
                                "t_send": handle.t_send, "t_recv": res.t_recv if res else time.time(),
                                "t_apply": time.time(),
                                "dm_prompt_tokens": res.prompt_tokens if res else 0,
                                "dm_output_tokens": res.output_tokens if res else 0,
                                "dm_thinking_tokens": res.thinking_tokens if res else 0,
                            })
        else:
            status = "hit_turn_limit"
            ctx_mgr.add_guidance_note(
                "You reached the tool budget. Output ONLY the exact final answer string matching formatting guidelines."
            )
            resp = main_client.complete(ctx_mgr.render_messages(), tools=None, max_tokens=2048, temperature=0.0)
            prompt_toks += resp["prompt_tokens"]
            comp_toks += resp["completion_tokens"]
            final_finish_reason = resp.get("finish_reason")
            if not resp["ok"]:
                status = "hit_turn_limit_llm_error"
                final_error = resp.get("error")
                final_text = ""
            elif resp.get("tool_calls"):
                status = "hit_turn_limit_invalid"
                final_error = "unexpected_tool_calls_on_final_turn"
                final_text = ""
            elif final_finish_reason == "length":
                status = "hit_turn_limit_invalid"
                final_error = "truncated_final_answer_finish_reason_length"
                final_text = ""
            else:
                final_text = resp["content"]
    finally:
        # Settle any deferred in-flight discarded speculative futures honestly (recording wait & late callbacks even on timeout!)
        for dfut in doomed_spec_futs:
            if not dfut.cancelled():
                t_dw0 = time.monotonic()
                try:
                    dresp = dfut.result(timeout=spec_discard_settle_timeout_s)
                    if isinstance(dresp, dict):
                        discarded_prompt_toks += int(dresp.get("prompt_tokens", 0))
                        discarded_comp_toks += int(dresp.get("completion_tokens", 0))
                        prompt_toks += int(dresp.get("prompt_tokens", 0))
                        comp_toks += int(dresp.get("completion_tokens", 0))
                    else:
                        spec_discard_unknown_usage_count += 1
                except Exception as exc:
                    spec_discard_unknown_usage_count += 1
                    spec_id = uuid.uuid4().hex
                    _append_late_spec_event(
                        late_spec_log_path,
                        {
                            "spec_id": spec_id,
                            "execution_id": execution_id,
                            "phase": phase,
                            "arm": arm,
                            "unit_id": case.case_id,
                            "status": "discard_settle_timeout",
                            "error": f"{type(exc).__name__}",
                            "ts": time.time(),
                        },
                    )
                    if late_spec_log_path is not None:
                        def _on_late_qa_spec(f, _sid=spec_id, _eid=execution_id, _lp=late_spec_log_path, _cid=case.case_id, _ph=phase, _arm=arm):
                            try:
                                lr = f.result()
                                if isinstance(lr, dict):
                                    _append_late_spec_event(
                                        _lp,
                                        {
                                            "spec_id": _sid, "execution_id": _eid, "phase": _ph, "arm": _arm, "unit_id": _cid,
                                            "status": "late_settled",
                                            "prompt_tokens": int(lr.get("prompt_tokens", 0)),
                                            "completion_tokens": int(lr.get("completion_tokens", 0)),
                                            "ts": time.time(),
                                        },
                                    )
                            except Exception as lexc:
                                _append_late_spec_event(
                                    _lp,
                                    {
                                        "spec_id": _sid, "execution_id": _eid, "phase": _ph, "arm": _arm, "unit_id": _cid,
                                        "status": "late_error", "error": f"{type(lexc).__name__}", "ts": time.time(),
                                    },
                                )
                        dfut.add_done_callback(_on_late_qa_spec)
                finally:
                    spec_discard_wait_s += max(0.0, time.monotonic() - t_dw0)
        spec_pool.shutdown(wait=False)

    return {
        "execution_id": execution_id,
        "case_id": case.case_id,
        "doc_id": case.doc_id,
        "benchmark": case.benchmark,
        "modality_bucket": case.modality_bucket,
        "family": case.family,
        "phase": phase,
        "arm": arm,
        "status": status,
        "raw_answer": final_text,
        "final_finish_reason": final_finish_reason,
        "final_error": final_error,
        "turns": len(trace),
        "tool_calls_used": tracker.tool_calls_used,
        "tool_counts": tool_counts,
        "prompt_tokens": prompt_toks,
        "completion_tokens": comp_toks,
        "discarded_prompt_tokens": discarded_prompt_toks,
        "discarded_completion_tokens": discarded_comp_toks,
        "dm_calls_used": dm_calls_used,
        "dm_block_s": round(dm_block_s, 4),
        "spec_discard_wait_s": round(spec_discard_wait_s, 4),
        "spec_discard_unknown_usage_count": spec_discard_unknown_usage_count,
        "prune_triggered": prune_triggered,
        "offload_events": ctx_mgr.offload_events,
        "restore_calls": ctx_mgr.restore_calls,
        "protocol_errors": ctx_mgr.protocol_errors,
        "source_refs_read": sorted(list(tracker.read_file_ranges.keys()) + [f"{s}:p{p}" for s, p in tracker.read_doc_pages]),
        "decision_events": decision_events,
        "elapsed_s": round(time.monotonic() - t0, 3),
        "trace": trace,
    }


# ---------------------------------------------------------------------------
# Process 3: Document-Level Ontology / Rule-Card Construction (`G0`-`G4`)
# ---------------------------------------------------------------------------


_RULE_EXTRACTION_PROMPT = (
    "You are a document semantic-layer builder. Given document excerpts ONLY (never any QA question), "
    "extract 1 to 4 concise, verifiable calculation & reporting rule cards.\n"
    "Return a compact valid JSON array of 1 to 4 objects (keep each definition under 30 words). Follow this exact key order:\n"
    "[{\"card_id\":\"c1\",\"definition\":\"concise verifiable rule\",\"kind\":\"unit|period|definition|applicability|wildcard|aggregation|conflict\","
    "\"applicability\":\"scope\",\"period\":\"period\",\"unit\":\"unit\",\"source_refs\":[\"<exact Allowed source_refs>\"],\"status\":\"proposed\"}]\n"
    "Allowed status values: proposed, revision, different_definition, same_scope_conflict, missing_evidence.\n"
    "Every source_refs list MUST be non-empty and contain ONLY exact strings copied verbatim from Allowed source_refs.\n"
    "Output ONLY the raw valid JSON array with no markdown fences or extra text."
)

_RULE_VERIFY_PROMPT = (
    "Verify whether the candidate rule card is directly supported by the provided source page excerpts.\n"
    "Return JSON: {\"verified\": true|false, \"status\": \"verified\"|\"revision\"|\"different_definition\"|\"same_scope_conflict\"|\"missing_evidence\", \"refined_definition\": \"...\", \"notes\": \"...\"}"
)

_ALLOWED_CONFLICT_OR_MISSING_STATUSES = frozenset({
    "revision",
    "different_definition",
    "same_scope_conflict",
    "missing_evidence",
})


def _extract_json_payload(text: str) -> Any:
    s = (text or "").strip()
    if s.startswith("```"):
        lines = [ln for ln in s.splitlines() if not ln.strip().startswith("```")]
        s = "\n".join(lines).strip()
    try:
        return json.loads(s)
    except Exception:
        m = re.search(r"(\[.*\]|\{.*\})", s, flags=re.DOTALL)
        if m:
            blob = m.group(1)
            try:
                return json.loads(blob)
            except Exception:
                # If a JSON array has 1 malformed item alongside valid rule-card objects, salvage the complete valid objects.
                if blob.startswith("[") and blob.endswith("]"):
                    dec = json.JSONDecoder()
                    salvaged: list[dict[str, Any]] = []
                    pos = 1
                    n = len(blob)
                    while pos < n:
                        brace = blob.find("{", pos)
                        if brace < 0:
                            break
                        try:
                            obj, end = dec.raw_decode(blob, brace)
                            if isinstance(obj, dict) and "definition" in obj and "source_refs" in obj:
                                salvaged.append(obj)
                            pos = max(brace + 1, end)
                        except Exception:
                            pos = brace + 1
                    if salvaged:
                        return salvaged
                return None
    return None


def _select_candidate_pages(ws: DocumentWorkspace, *, max_pages: int = 8) -> list[tuple[str, int]]:
    """Select rule-bearing pages (tables, units, notes, charts, first pages) purely from document content."""
    rule_queries = [
        "million thousand percent unit currency fiscal year period",
        "note footnote basis adjusted definition total revenue fee",
        "table chart figure restated revised",
    ]
    ranked: list[tuple[str, int]] = []
    seen: set[tuple[str, int]] = set()
    if ws.sources:
        first_sid = ws.sources[0].source_id
        if 1 in ws.valid_pages(first_sid):
            ranked.append((first_sid, 1))
            seen.add((first_sid, 1))
    for q in rule_queries:
        for h in ws.search_text(q, top_k=5):
            key = (str(h["source_id"]), int(h["page"]))
            if key not in seen:
                seen.add(key)
                ranked.append(key)
            if len(ranked) >= max_pages:
                return ranked
    return ranked[:max_pages]


def _validate_card_source_refs(
    raw_refs: Any,
    *,
    ws: DocumentWorkspace,
    fallback_batch: list[tuple[str, int]],
) -> tuple[bool, list[str]]:
    """Strictly validate card `source_refs` against pages inspected in `fallback_batch` (NEVER silently substitutes bad refs)."""
    batch_set = {f"{s}:p{p}" for s, p in fallback_batch if p in ws.valid_pages(s)}
    if not isinstance(raw_refs, list) or not raw_refs:
        return False, []
    valid_refs: list[str] = []
    for rf in raw_refs:
        if not isinstance(rf, str):
            return False, []
        m = re.match(r"^(.+):p(\d+)$", rf.strip())
        if not m:
            return False, []
        canon = f"{m.group(1)}:p{int(m.group(2))}"
        if canon not in batch_set:
            return False, []
        if canon not in valid_refs:
            valid_refs.append(canon)
    return bool(valid_refs), valid_refs


def run_construct_doc_job(
    job: DocJob,
    *,
    arm: str,  # "G0" | "G1" | "G2" | "G3" | "G4"
    main_client: ChatClient,
    dm_client: GeminiDecisionClient | None = None,
    max_dm_calls: int = 3,
    max_pages_budget: int = 6,
    vision_cache: dict[str, dict[str, Any]] | None = None,
    spec_discard_settle_timeout_s: float = 10.0,
    late_spec_log_path: Path | None = None,
    execution_id: str | None = None,
) -> dict[str, Any]:
    """Build a frozen, provenance-grounded rule-card artifact from `DocJob` ONLY (zero QA leakage)."""
    execution_id = execution_id or uuid.uuid4().hex[:12]
    ws = open_workspace(job, vision_cache=vision_cache)
    if not isinstance(ws, DocumentWorkspace):
        raise TypeError("run_construct_doc_job requires a DocumentWorkspace")

    t0 = time.monotonic()
    cand_pages = _select_candidate_pages(ws, max_pages=max_pages_budget)
    read_pages: list[tuple[str, int]] = []
    verified_pages: list[tuple[str, int]] = []
    cards: list[dict[str, Any]] = []
    used_card_ids: set[str] = set()
    version = 0
    prompt_toks = 0
    comp_toks = 0
    discarded_prompt_toks = 0
    discarded_comp_toks = 0
    dm_block_s = 0.0
    spec_discard_wait_s = 0.0
    spec_discard_unknown_usage_count = 0
    dm_calls_used = 0
    extract_errors = 0
    verify_errors = 0
    build_error_msg = ""
    decision_events: list[dict[str, Any]] = []
    recent_trace: list[dict[str, str]] = []
    spec_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="spec_build")
    doomed_build_futs: list[Any] = []
    dm_meta = {"phase": "construct", "arm": arm, "unit_id": job.doc_id}
    source_sha_map = {s.source_id: s.sha256 for s in job.sources}
    source_pages_sha_map = {
        sid: _doc_pages_sha256(doc_obj) for sid, doc_obj in ws._docs.items()
    }

    def _commit_extracted_cards(new_cards: list[dict[str, Any]]) -> None:
        """Mint globally unique `card_id`s on the main thread so VERIFY/DEFER never collide."""
        for card in new_cards:
            cand_id = str(card.get("card_id") or "").strip()
            if not cand_id or cand_id in used_card_ids:
                seq = len(used_card_ids) + 1
                while f"r{seq}" in used_card_ids:
                    seq += 1
                cand_id = f"r{seq}"
            used_card_ids.add(cand_id)
            card["card_id"] = cand_id
            cards.append(card)

    def _extract_batch(page_batch: list[tuple[str, int]]) -> tuple[bool, list[dict[str, Any]], str, int, int]:
        excerpts = [ws.read_page(sid, pg, 0, 2200) for sid, pg in page_batch]
        allowed_refs = [f"{sid}:p{pg}" for sid, pg in page_batch]
        msgs = [
            {"role": "system", "content": _RULE_EXTRACTION_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Build Spec: {job.build_spec}\n"
                    f"Allowed source_refs (MUST copy exact strings verbatim from this list): "
                    f"{json.dumps(allowed_refs, ensure_ascii=False)}\n\n"
                    + "\n\n".join(excerpts)
                ),
            },
        ]
        r = main_client.complete(msgs, tools=None, max_tokens=2048, temperature=0.0)
        if not r["ok"]:
            return False, [], str(r.get("error") or "extract_llm_error"), r["prompt_tokens"], r["completion_tokens"]
        if r.get("finish_reason") == "length":
            return False, [], "extract_truncated_finish_reason_length", r["prompt_tokens"], r["completion_tokens"]
        parsed = _extract_json_payload(r["content"])
        if not isinstance(parsed, list):
            return False, [], "extract_invalid_json_array", r["prompt_tokens"], r["completion_tokens"]
        out_cards: list[dict[str, Any]] = []
        for c_i, item in enumerate(parsed[:6]):
            if not isinstance(item, dict) or not isinstance(item.get("definition"), str) or not item["definition"].strip():
                return False, [], "extract_invalid_card_objects", r["prompt_tokens"], r["completion_tokens"]
            refs_ok, refs = _validate_card_source_refs(item.get("source_refs"), ws=ws, fallback_batch=page_batch)
            if not refs_ok:
                return False, [], "extract_invalid_source_refs", r["prompt_tokens"], r["completion_tokens"]
            src_sid = refs[0].rsplit(":p", 1)[0] if refs else (page_batch[0][0] if page_batch else "")
            ref_sids = {r.rsplit(":p", 1)[0] for r in refs}
            ref_shas = {r_sid: source_sha_map.get(r_sid, "") for r_sid in ref_sids}
            ref_pages_shas = {r_sid: source_pages_sha_map.get(r_sid, "") for r_sid in ref_sids}
            # Extraction ALWAYS produces unverified `proposed`/`pending` cards; downstream requires explicit verification!
            out_cards.append({
                "card_id": str(item.get("card_id") or "").strip(),
                "kind": str(item.get("kind") or "definition"),
                "definition": item["definition"].strip(),
                "applicability": str(item.get("applicability") or "document"),
                "period": str(item.get("period") or "unspecified"),
                "unit": str(item.get("unit") or "unspecified"),
                "source_refs": refs,
                "source_version": job.sources[0].version if job.sources else "v1",
                "source_sha256": source_sha_map.get(src_sid, ""),
                "source_pages_sha256": source_pages_sha_map.get(src_sid, ""),
                "source_ref_shas": ref_shas,
                "source_ref_pages_shas": ref_pages_shas,
                "status": "proposed",
                "probe": "pending",
            })
        return True, out_cards, "", r["prompt_tokens"], r["completion_tokens"]

    def _verify_card(card: dict[str, Any]) -> tuple[bool, bool, int, int]:
        """Verify card against ALL its bound `source_refs`; enforce strict bool/status consistency & non-truncation."""
        refs = card.get("source_refs") or []
        excerpts: list[str] = []
        for rf in refs:
            m = re.match(r"^(.+):p(\d+)$", str(rf))
            if m:
                sid, pg = m.group(1), int(m.group(2))
                if pg in ws.valid_pages(sid):
                    excerpts.append(ws.read_page(sid, pg, 0, 2200))
                    if (sid, pg) not in verified_pages:
                        verified_pages.append((sid, pg))
                    if (sid, pg) not in read_pages:
                        read_pages.append((sid, pg))
        if not excerpts and read_pages:
            s0, p0 = read_pages[0]
            excerpts.append(ws.read_page(s0, p0, 0, 2200))
        msgs = [
            {"role": "system", "content": _RULE_VERIFY_PROMPT},
            {"role": "user", "content": f"Candidate Card:\n{json.dumps(card, ensure_ascii=False)}\n\nSource Excerpts:\n" + "\n\n".join(excerpts)},
        ]
        r = main_client.complete(msgs, tools=None, max_tokens=768, temperature=0.0)
        if not r["ok"] or r.get("finish_reason") == "length":
            card["probe"] = "verify_error"
            return False, False, r["prompt_tokens"], r["completion_tokens"]
        parsed = _extract_json_payload(r["content"])
        if not isinstance(parsed, dict) or not isinstance(parsed.get("verified"), bool):
            card["probe"] = "verify_error"
            return False, False, r["prompt_tokens"], r["completion_tokens"]

        verified_bool: bool = parsed["verified"]
        raw_st = str(parsed.get("status") or "")
        if verified_bool is True:
            # Strict invariant: verified=True may set `verified` or a verified conflict/revision status
            card["status"] = raw_st if raw_st in _DOWNSTREAM_ALLOWED_CARD_STATUSES else "verified"
            card["probe"] = "pass"
        else:
            # Strict invariant: verified=False MUST NEVER be marked `status="verified"`!
            card["status"] = raw_st if raw_st in _ALLOWED_CONFLICT_OR_MISSING_STATUSES else "missing_evidence"
            card["probe"] = "fail"
        if parsed.get("refined_definition"):
            card["definition"] = str(parsed["refined_definition"])
        return True, verified_bool, r["prompt_tokens"], r["completion_tokens"]

    def _build_construct_menu_trace_only(remaining_pages: list[tuple[str, int]]) -> list[dict[str, Any]]:
        """Honest trace-only menu for `G1`: NO structured conflict-pair discovery or open-kind state."""
        actions: list[dict[str, Any]] = [{"id": "a0", "op": "CONTINUE", "ref": "", "cost": 1}]
        pending = [c for c in cards if c.get("probe") == "pending"]
        if pending:
            actions.append({"id": f"a{len(actions)}", "op": "VERIFY", "ref": pending[0]["card_id"], "cost": 1})
        if remaining_pages and len(actions) < 4:
            ns, np = remaining_pages[0]
            actions.append({"id": f"a{len(actions)}", "op": "READ_ALT", "ref": f"{ns}:p{np}", "cost": 1})
        if len(actions) < 6:
            actions.append({"id": f"a{len(actions)}", "op": "SEAL", "ref": "", "cost": 0})
        return actions[:6]

    def _build_construct_state_and_menu(remaining_pages: list[tuple[str, int]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        actions: list[dict[str, Any]] = [{"id": "a0", "op": "CONTINUE", "ref": "", "cost": 1}]
        unverified = [c for c in cards if c.get("probe") == "pending" and c.get("status") not in ("verified", "deferred")]
        for c in unverified[:2]:
            actions.append({"id": f"a{len(actions)}", "op": "VERIFY", "ref": c["card_id"], "cost": 1})
        if remaining_pages and len(actions) < 5:
            ns, np = remaining_pages[0]
            actions.append({"id": f"a{len(actions)}", "op": "READ_ALT", "ref": f"{ns}:p{np}", "cost": 1})
        by_kind: dict[str, list[dict[str, Any]]] = {}
        for c in cards:
            by_kind.setdefault(str(c.get("kind", "")), []).append(c)
        for k_cards in by_kind.values():
            if len(k_cards) >= 2 and len(actions) < 5:
                actions.append({
                    "id": f"a{len(actions)}",
                    "op": "KEEP_BOTH",
                    "ref": f"{k_cards[0]['card_id']},{k_cards[1]['card_id']}",
                    "cost": 0,
                })
                break
        if unverified and len(actions) < 5:
            actions.append({"id": f"a{len(actions)}", "op": "DEFER", "ref": unverified[-1]["card_id"], "cost": 0})
        if len(actions) < 6:
            actions.append({"id": f"a{len(actions)}", "op": "SEAL", "ref": "", "cost": 0})

        verified_cnt = sum(1 for c in cards if c.get("status") == "verified" and c.get("probe") == "pass")
        open_kinds = [k for k in ("unit", "period", "applicability") if not any(c.get("kind") == k and c.get("status") == "verified" and c.get("probe") == "pass" for c in cards)]
        state = {
            "cards": [
                {"id": c["card_id"], "kind": c["kind"], "status": c["status"], "refs": list(c["source_refs"][:2]), "probe": c["probe"]}
                for c in cards[:8]
            ],
            "open": open_kinds,
            "pages_left": len(remaining_pages),
            "verified_count": verified_cnt,
        }
        return state, actions[:6]

    build_status = "ok"
    try:
        batch1 = cand_pages[:2]
        remaining = list(cand_pages[2:])
        if not batch1:
            build_status = "build_error"
            build_error_msg = "no_candidate_pages"
        else:
            ok1, new_cards, err1, pt, ct = _extract_batch(batch1)
            prompt_toks += pt
            comp_toks += ct
            if not ok1:
                extract_errors += 1
                build_status = "build_error"
                build_error_msg = err1
            else:
                _commit_extracted_cards(new_cards)
                read_pages.extend(batch1)
                recent_trace = [*recent_trace[-5:], {"op": "extract_batch", "ref": f"{len(batch1)}p", "result": f"{len(new_cards)}c"}]
                version += 1

        if build_status == "ok":
            if arm == "G0":
                if remaining:
                    b2 = remaining[:2]
                    ok2, nc, err2, pt, ct = _extract_batch(b2)
                    prompt_toks += pt
                    comp_toks += ct
                    if ok2:
                        _commit_extracted_cards(nc)
                        read_pages.extend(b2)
                        remaining = remaining[len(b2):]
                        version += 1
                    else:
                        extract_errors += 1
                        build_error_msg = err2
                for c in [x for x in cards if x["probe"] == "pending"][:2]:
                    v_ok, _, pt, ct = _verify_card(c)
                    prompt_toks += pt
                    comp_toks += ct
                    if not v_ok:
                        verify_errors += 1
                    version += 1
            else:
                for step in range(max_dm_calls):
                    state, structured_actions = _build_construct_state_and_menu(remaining)
                    if arm == "G1":
                        actions = _build_construct_menu_trace_only(remaining)
                        menu_mode = "trace_only"
                    else:
                        actions = structured_actions
                        menu_mode = "structured_state"
                    v_snap = version
                    sid = f"{job.benchmark}/{job.doc_id}/construct/{v_snap}"
                    valid_ids = [a["id"] for a in actions]

                    chosen_id = "a0"
                    reason_code = "KEEP"
                    res: DecisionResult | None = None
                    req_id = ""
                    rej = ""
                    spec_batch_fut = None
                    spec_batch_pages: list[tuple[str, int]] = []
                    spec_out: tuple[bool, list[dict[str, Any]], str, int, int] | None = None
                    spec_cancelled = False

                    if arm == "G2":
                        verify_a = [a for a in actions if a["op"] == "VERIFY"]
                        alt_a = [a for a in actions if a["op"] == "READ_ALT"]
                        seal_a = [a for a in actions if a["op"] == "SEAL"]
                        if verify_a:
                            chosen_id, reason_code = verify_a[0]["id"], "GAP"
                        elif state["open"] and alt_a:
                            chosen_id, reason_code = alt_a[0]["id"], "GAP"
                        elif seal_a:
                            chosen_id, reason_code = seal_a[0]["id"], "SUFFICIENT"
                    elif dm_client is not None:
                        dm_calls_used += 1
                        snap = {
                            "sid": sid,
                            "phase": "construct",
                            "task": job.build_spec[:240],  # Allowlisted template ONLY — NEVER any QA question!
                            "budget": {"steps_left": max_dm_calls - step, "pages_left": len(remaining)},
                            "trace": [dict(x) for x in recent_trace[-6:]],
                            "state": {} if arm == "G1" else state,
                            "actions": actions,
                        }
                        if arm == "G3":
                            t_w0 = time.monotonic()
                            res = dm_client.decide_sync(snap, meta=dm_meta)
                            req_id = res.request_id
                            dm_block_s += time.monotonic() - t_w0
                            ok_c, rej = _check_decision_commit(
                                res,
                                expected_sid=sid,
                                submitted_version=v_snap,
                                current_version=version,
                                deadline_mono=None,
                                valid_action_ids=valid_ids,
                            )
                            if ok_c:
                                chosen_id, reason_code = res.choice, res.reason
                        else:
                            # Async G1 / G4: true FIRST_COMPLETED overlap; non-blocking in-flight discard!
                            handle = dm_client.submit(snap, submitted_version=v_snap, meta=dm_meta)
                            req_id = handle.request_id
                            if remaining:
                                spec_batch_pages = remaining[:1]
                                spec_batch_fut = spec_pool.submit(_extract_batch, spec_batch_pages)
                                rem = max(0.0, handle.deadline_mono - dm_client._clock())
                                done_futs, _ = futures_wait({handle.future, spec_batch_fut}, timeout=rem, return_when=FIRST_COMPLETED)
                                if handle.future in done_futs:
                                    res = dm_client.poll(handle, wait_s=0.0)
                                else:
                                    if spec_batch_fut in done_futs:
                                        spec_out = spec_batch_fut.result()
                                    t_b0 = time.monotonic()
                                    res = dm_client.poll(handle, wait_s=max(0.0, handle.deadline_mono - dm_client._clock()))
                                    dm_block_s += time.monotonic() - t_b0
                            else:
                                t_b0 = time.monotonic()
                                res = dm_client.poll(handle, wait_s=handle.deadline_s)
                                dm_block_s += time.monotonic() - t_b0

                            if res and res.request_id:
                                req_id = res.request_id
                            ok_c, rej = _check_decision_commit(
                                res,
                                expected_sid=sid,
                                submitted_version=handle.submitted_version,
                                current_version=version,
                                deadline_mono=handle.deadline_mono,
                                valid_action_ids=valid_ids,
                            )
                            if ok_c and res is not None:
                                chosen_id, reason_code = res.choice, res.reason

                    act = next((a for a in actions if a["id"] == chosen_id), actions[0])
                    applied = False
                    op = act["op"]

                    if spec_batch_fut is not None:
                        if op in ("CONTINUE", "READ_ALT"):
                            if spec_out is None:
                                spec_out = spec_batch_fut.result()
                            s_ok, s_cards, s_err, s_pt, s_ct = spec_out
                            prompt_toks += s_pt
                            comp_toks += s_ct
                            if s_ok:
                                _commit_extracted_cards(s_cards)
                                read_pages.extend(spec_batch_pages)
                                remaining = remaining[len(spec_batch_pages):]
                                recent_trace = [*recent_trace[-5:], {"op": "extract_batch", "ref": f"{len(spec_batch_pages)}p", "result": f"{len(s_cards)}c"}]
                                version += 1
                                applied = True
                            else:
                                extract_errors += 1
                                build_error_msg = s_err
                        else:
                            # Discard doomed speculative extraction off the critical path!
                            if spec_out is not None:
                                _, _, _, s_pt, s_ct = spec_out
                                prompt_toks += s_pt
                                comp_toks += s_ct
                                discarded_prompt_toks += s_pt
                                discarded_comp_toks += s_ct
                            else:
                                spec_cancelled = spec_batch_fut.cancel()
                                if not spec_cancelled:
                                    doomed_build_futs.append(spec_batch_fut)

                    if op == "VERIFY":
                        tgt = next((c for c in cards if c["card_id"] == act["ref"]), None)
                        if tgt is not None:
                            v_ok, _, pt, ct = _verify_card(tgt)
                            prompt_toks += pt
                            comp_toks += ct
                            if not v_ok:
                                verify_errors += 1
                            recent_trace = [*recent_trace[-5:], {"op": "verify", "ref": tgt["card_id"], "result": tgt["status"]}]
                            version += 1
                            applied = v_ok
                    elif op in ("CONTINUE", "READ_ALT") and spec_batch_fut is None and remaining:
                        # Only pop `remaining` on success — identical failure retry semantics to G4!
                        nxt = remaining[:1]
                        ok_n, nc, err_n, pt, ct = _extract_batch(nxt)
                        prompt_toks += pt
                        comp_toks += ct
                        if ok_n:
                            _commit_extracted_cards(nc)
                            read_pages.extend(nxt)
                            remaining = remaining[len(nxt):]
                            recent_trace = [*recent_trace[-5:], {"op": "extract_batch", "ref": f"{len(nxt)}p", "result": f"{len(nc)}c"}]
                            version += 1
                            applied = True
                        else:
                            extract_errors += 1
                            build_error_msg = err_n
                    elif op == "KEEP_BOTH":
                        pair_ids = set(str(act["ref"]).split(","))
                        for c in cards:
                            if c["card_id"] in pair_ids and c["status"] == "proposed":
                                c["status"] = "different_definition"
                        recent_trace = [*recent_trace[-5:], {"op": "keep_both", "ref": str(act["ref"])[:32], "result": "ok"}]
                        version += 1
                        applied = True
                    elif op == "DEFER":
                        tgt = next((c for c in cards if c["card_id"] == act["ref"]), None)
                        if tgt is not None:
                            tgt["status"] = "deferred"
                            recent_trace = [*recent_trace[-5:], {"op": "defer", "ref": tgt["card_id"], "result": "deferred"}]
                            version += 1
                            applied = True
                    elif op == "SEAL":
                        applied = True
                        decision_events.append({
                            "phase": "construct", "arm": arm, "menu_mode": menu_mode, "sid": sid, "v": v_snap,
                            "request_id": req_id,
                            "dm_ok": bool(res is not None and res.ok) if arm not in ("G0", "G2") else True,
                            "candidate_ids": valid_ids, "chosen": chosen_id,
                            "reason": reason_code, "applied": True, "reject_reason": rej,
                            "speculative_cancelled": spec_cancelled,
                            "t_apply": time.time(),
                            "dm_prompt_tokens": res.prompt_tokens if res else 0,
                            "dm_output_tokens": res.output_tokens if res else 0,
                            "dm_thinking_tokens": res.thinking_tokens if res else 0,
                        })
                        break

                    decision_events.append({
                        "phase": "construct", "arm": arm, "menu_mode": menu_mode, "sid": sid, "v": v_snap,
                        "request_id": req_id,
                        "dm_ok": bool(res is not None and res.ok) if arm not in ("G0", "G2") else True,
                        "candidate_ids": valid_ids, "chosen": chosen_id,
                        "reason": reason_code, "applied": applied, "reject_reason": rej,
                        "speculative_cancelled": spec_cancelled,
                        "t_apply": time.time(),
                        "dm_prompt_tokens": res.prompt_tokens if res else 0,
                        "dm_output_tokens": res.output_tokens if res else 0,
                        "dm_thinking_tokens": res.thinking_tokens if res else 0,
                    })

            if build_status == "ok":
                if not cards and extract_errors > 0:
                    build_status = "build_error"
                elif extract_errors > 0 or verify_errors > 0:
                    build_status = "partial"
    finally:
        for dfut in doomed_build_futs:
            if not dfut.cancelled():
                t_dw0 = time.monotonic()
                try:
                    dout = dfut.result(timeout=spec_discard_settle_timeout_s)
                    if isinstance(dout, tuple) and len(dout) >= 5:
                        s_pt, s_ct = int(dout[3]), int(dout[4])
                        discarded_prompt_toks += s_pt
                        discarded_comp_toks += s_ct
                        prompt_toks += s_pt
                        comp_toks += s_ct
                    else:
                        spec_discard_unknown_usage_count += 1
                except Exception as exc:
                    spec_discard_unknown_usage_count += 1
                    spec_id = uuid.uuid4().hex
                    _append_late_spec_event(
                        late_spec_log_path,
                        {
                            "spec_id": spec_id,
                            "execution_id": execution_id,
                            "phase": "construct",
                            "arm": arm,
                            "unit_id": job.doc_id,
                            "status": "discard_settle_timeout",
                            "error": f"{type(exc).__name__}",
                            "ts": time.time(),
                        },
                    )
                    if late_spec_log_path is not None:
                        def _on_late_build_spec(f, _sid=spec_id, _eid=execution_id, _lp=late_spec_log_path, _did=job.doc_id, _arm=arm):
                            try:
                                lo = f.result()
                                if isinstance(lo, tuple) and len(lo) >= 5:
                                    _append_late_spec_event(
                                        _lp,
                                        {
                                            "spec_id": _sid, "execution_id": _eid, "phase": "construct", "arm": _arm, "unit_id": _did,
                                            "status": "late_settled",
                                            "prompt_tokens": int(lo[3]),
                                            "completion_tokens": int(lo[4]),
                                            "ts": time.time(),
                                        },
                                    )
                            except Exception as lexc:
                                _append_late_spec_event(
                                    _lp,
                                    {
                                        "spec_id": _sid, "execution_id": _eid, "phase": "construct", "arm": _arm, "unit_id": _did,
                                        "status": "late_error", "error": f"{type(lexc).__name__}", "ts": time.time(),
                                    },
                                )
                        dfut.add_done_callback(_on_late_build_spec)
                finally:
                    spec_discard_wait_s += max(0.0, time.monotonic() - t_dw0)
        spec_pool.shutdown(wait=False)

    artifact_sha = hashlib.sha256(json.dumps(cards, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    dedup_pages = list(dict.fromkeys(f"{s}:p{p}" for s, p in read_pages))
    dedup_verified_pages = list(dict.fromkeys(f"{s}:p{p}" for s, p in verified_pages))
    return {
        "execution_id": execution_id,
        "doc_id": job.doc_id,
        "benchmark": job.benchmark,
        "cluster_id": job.cluster_id,
        "phase": "construct",
        "arm": arm,
        "build_status": build_status,
        "build_error": build_error_msg,
        "source_doc_shas": dict(source_sha_map),
        "cards": cards,
        "artifact_sha256": artifact_sha,
        "pages_read": dedup_pages,
        "verified_pages_read": dedup_verified_pages,
        "num_cards": len(cards),
        "num_verified": sum(1 for c in cards if c.get("status") == "verified" and c.get("probe") == "pass"),
        "num_conflicts_preserved": sum(1 for c in cards if c.get("status") in ("revision", "different_definition", "same_scope_conflict")),
        "num_missing_or_deferred": sum(1 for c in cards if c.get("status") in ("missing_evidence", "deferred")),
        "extract_errors": extract_errors,
        "verify_errors": verify_errors,
        "prompt_tokens": prompt_toks,
        "completion_tokens": comp_toks,
        "discarded_prompt_tokens": discarded_prompt_toks,
        "discarded_completion_tokens": discarded_comp_toks,
        "dm_calls_used": dm_calls_used,
        "dm_block_s": round(dm_block_s, 4),
        "spec_discard_wait_s": round(spec_discard_wait_s, 4),
        "spec_discard_unknown_usage_count": spec_discard_unknown_usage_count,
        "decision_events": decision_events,
        "elapsed_s": round(time.monotonic() - t0, 3),
    }
