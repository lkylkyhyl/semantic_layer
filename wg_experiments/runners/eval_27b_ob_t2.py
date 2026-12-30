"""Full OntologyBench Task T2 (311 audited downstream QA tasks across 94 lakes) controlled 27B evaluation.

Protocol guarantees:
1. Blind question input: reads ONLY `questions_blind.jsonl` during solving (hard assertion against any GT keys).
2. Symmetric single-question protocol (`--max-batch-size 1`, `max_turns=8`, plus identical final-turn output-file
   guard across `none`, `pred:wg_27b_auto-qwen27b`, and `gold`) so multi-question lakes in FDABench/KramaBench
   never starve later questions of turns.
3. Bounded structured preview of the three sanitized Ossie YAML files, rendered identically for both arms.
4. Unmodified official scoring: invokes `eob_t2.evaluate` and `score_t2_official.py` (10,000-permutation paired test).
"""
from __future__ import annotations

import argparse
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack
import csv
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
from threading import Lock
from time import perf_counter
import yaml

from ..validation.isolated import ROOT
from ..validation.official import BASE, FOLLOWUP, LAKES, O
from .phase3 import PYTHON, fingerprint, save

T2_BLIND = FOLLOWUP / "OntologyBench-Data/downstream/questions_blind.jsonl"
T2_GOLD_QUESTIONS = FOLLOWUP / "OntologyBench-Data/downstream/questions.jsonl"
AGENT_PY = FOLLOWUP / ".home/envs/agent/bin/python"
SCRATCH_T2 = ROOT / ".tmp" / "ob_t2_work"
_RESOLVE_LOCK = Lock()
_TOOL_TIMEOUT = 45
_STDOUT_LIMIT = 4000
_STDERR_LIMIT = 1400
_ANSWER_PREVIEW_CHARS = 3800
_MODEL = "qwen27b"
_COMPLETION_OPTIONS = dict(max_tokens=2048, temperature=0.0)
_MODEL_TIMEOUT = 180.0


def _load_blind_questions(smoke: bool = False) -> list[dict]:
    rows = [json.loads(line) for line in T2_BLIND.read_text(encoding="utf-8").splitlines() if line.strip()]
    for r in rows:
        if {"gt", "gt_tables", "gt_files", "gt_variants", "orig_gt"} & r.keys():
            raise PermissionError("Ground-truth field detected in blind T2 file!")
    return rows[:2] if smoke else rows


_TOOL_RUN_PYTHON = {
    "type": "function",
    "function": {
        "name": "run_python",
        "description": (
            "Execute a Python 3 script inside the working directory (`./lake/` has the read-only data lake files, "
            "`./ontology/` has the 3 Ossie YAML files if provided, and `./out/` is where you write `<qid>.json` "
            "and `<qid>.csv`). Has pandas, pyarrow, duckdb, openpyxl, scipy, scikit-learn, pyyaml."
        ),
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string", "description": "Self-contained Python 3 script to execute"}},
            "required": ["code"],
            "additionalProperties": False,
        },
    },
}


def _exec_python_in_workdir(code: str, workdir: Path, timeout_s: int = _TOOL_TIMEOUT, *,
                            read_lake: Path) -> dict:
    from eob_t1.sandbox import Profile, python_roots, wrap
    if (workdir/"lake").resolve(strict=True) != read_lake.resolve(strict=True):
        raise ValueError("Unexpected tool lake link")
    scratch, output = workdir / "tmp", workdir / "out"
    for path in (scratch, output):
        if path.is_symlink():
            raise ValueError("Unexpected tool directory link")
        path.mkdir(exist_ok=True)
    py = str(AGENT_PY if AGENT_PY.is_file() else PYTHON)
    script_file = workdir / "_step_exec.py"
    script_file.unlink(missing_ok=True)
    with script_file.open("x", encoding="utf-8") as script:
        script.write(code)
    env = {
        "PATH": f"{Path(py).parent}:/usr/local/bin:/usr/bin:/bin",
        "HOME": str(scratch),
        "TMPDIR": str(scratch),
        "TEMP": str(scratch),
        "TMP": str(scratch),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
        "LANG": "C.UTF-8",
    }
    try:
        command = [py, "-B", str(script_file)]
        profile = Profile(read_roots=[str(workdir), str(read_lake.resolve()), *python_roots(py)],
                          write_roots=[str(output), str(scratch)], network="deny", cwd=str(workdir))
        with tempfile.TemporaryDirectory(dir=workdir.parent, prefix="profile_") as directory:
            command = wrap(command, profile, directory, backend="landlock")
            result = _tool_result(command, workdir, env, timeout_s)
            failed = result["exit_code"] == 125 and result["stderr"].startswith("SANDBOX_SETUP_FAILED:")
            result["isolation"] = "failed" if failed else "landlock"
            return result
    finally:
        script_file.unlink(missing_ok=True)


def _tool_result(command, workdir, env, timeout_s):
    """Drain both pipes without buffering unbounded output in memory or on disk."""
    stdout, stderr = bytearray(), bytearray()
    with subprocess.Popen(command, cwd=workdir, env=env, stdin=subprocess.DEVNULL, start_new_session=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc, selectors.DefaultSelector() as pipes:
        pipes.register(proc.stdout, selectors.EVENT_READ, (stdout, _STDOUT_LIMIT))
        pipes.register(proc.stderr, selectors.EVENT_READ, (stderr, _STDERR_LIMIT))
        deadline = perf_counter()+timeout_s
        try:
            while pipes.get_map():
                remaining = deadline-perf_counter()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(command, timeout_s)
                for key, _ in pipes.select(remaining):
                    buf, limit = key.data
                    chunk = key.fileobj.read1(65536)
                    if not chunk:
                        pipes.unregister(key.fileobj)
                    elif len(buf) <= limit:
                        buf.extend(chunk[:limit+1-len(buf)])
            proc.wait(timeout=max(0, deadline-perf_counter()))
            exit_code, timed_out = proc.returncode, False
        except subprocess.TimeoutExpired:
            # Descendants may still hold pipes or be writing output files.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            exit_code, timed_out = 124, True
    return dict(exit_code=exit_code, timed_out=timed_out,
                stdout=stdout[:_STDOUT_LIMIT].decode("utf-8", "replace"),
                stderr=stderr[:_STDERR_LIMIT].decode("utf-8", "replace"),
                stdout_truncated=len(stdout)>_STDOUT_LIMIT, stderr_truncated=len(stderr)>_STDERR_LIMIT)


def _strict_json(raw):
    def unique(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError("duplicate JSON key")
            obj[k] = v
        return obj

    def invalid_constant(_):
        raise ValueError("non-finite JSON number")

    def finite_float(token):
        number = float(token)
        if not math.isfinite(number):
            invalid_constant(token)
        return number

    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid_constant, parse_float=finite_float)


def _tool_code(call):
    fn = call.get("function")
    if (call.get("type", "function") != "function" or not isinstance(fn, dict)
            or fn.get("name") != "run_python"):
        raise ValueError("expected the run_python function")
    args = fn.get("arguments")
    if isinstance(args, str):
        args = _strict_json(args)
    if not isinstance(args, dict) or set(args) != {"code"}:
        raise ValueError("arguments must be a JSON object containing only code")
    if not isinstance(args["code"], str) or not args["code"].strip():
        raise ValueError("code must be a nonempty string")
    return args["code"]


def _dispatch_tool(call, work, lake, *, turn, final, session=None):
    """One transport and execution contract for every turn, including the guard."""
    fn = call.get("function")
    entry = dict(turn=turn, final=final, tool_call_id=call["id"],
                 name=fn.get("name") if isinstance(fn, dict) else None,
                 parse_status="ok", execution_status="not_executed", isolation="not_executed",
                 exit_code=None, timed_out=False, stdout="", stderr="",
                 stdout_truncated=False, stderr_truncated=False)
    try:
        if (session is not None and isinstance(entry["name"], str) and entry["name"] in session.names
                and call.get("type", "function") == "function"):
            args = fn.get("arguments", {})
            if isinstance(args, str):
                args = _strict_json(args)
            if not isinstance(args, dict):
                raise ValueError("expected an argument object")
            code = None
        else:
            code = _tool_code(call)
    except (ValueError, RecursionError) as exc:
        entry.update(parse_status="error", stderr=f"Tool argument error: {exc}"[:_STDERR_LIMIT])
    else:
        if code is None:
            text = session.call(entry["name"], args)
            event = session.events[-1]
            # Deliver the full bounded MCP response. Only the ledger preview is clipped.
            entry.update(isolation="mcp_stdio", execution_status="error" if event["is_error"] else "ok",
                         response_sha256=event["sha256"], stdout=text[:_STDOUT_LIMIT],
                         truncated=len(text)>_STDOUT_LIMIT, stdout_truncated=len(text)>_STDOUT_LIMIT)
            return dict(role="tool", tool_call_id=call["id"], content=text), entry
        try:
            entry.update(_exec_python_in_workdir(code, work, timeout_s=_TOOL_TIMEOUT, read_lake=lake))
            if entry["isolation"] == "failed":
                entry["execution_status"] = "isolation_error"
            elif entry["timed_out"]:
                entry["execution_status"] = "timeout"
            else:
                entry["execution_status"] = "ok" if entry["exit_code"] == 0 else "error"
        except (OSError, RuntimeError, ValueError, ImportError, subprocess.SubprocessError) as exc:
            entry.update(execution_status="launch_error", isolation="failed",
                         stderr=f"Tool launch error: {type(exc).__name__}: {exc}"[:_STDERR_LIMIT])
    entry["truncated"] = entry["stdout_truncated"] or entry["stderr_truncated"]
    lines = [f"exit_code={entry['exit_code']} status={entry['execution_status']}"]
    if entry["timed_out"]:
        lines.append(f"TimeoutExpired after {_TOOL_TIMEOUT}s")
    lines.append(entry["stdout"] or "(no stdout)")
    if entry["stdout_truncated"]:
        lines.append("[stdout truncated]")
    if entry["stderr"]:
        lines.extend(("[STDERR]", entry["stderr"]))
    if entry["stderr_truncated"]:
        lines.append("[stderr truncated]")
    message = dict(role="tool", tool_call_id=call["id"], content="\n".join(lines))
    return message, entry


def _lake_overview(lake_dir: Path) -> str:
    files = sorted(p.relative_to(lake_dir).as_posix() for p in lake_dir.rglob("*") if p.is_file())
    shown = files[:45]
    more = f" ... (+{len(files) - 45} more files)" if len(files) > 45 else ""
    return ", ".join(shown) + more


def _parse_eob_ext(obj: dict) -> dict:
    """Both native and sanitized Ossie documents may contain JSON strings."""
    result = {}
    for item in obj.get("custom_extensions") or ():
        if not isinstance(item, dict) or item.get("vendor_name") != "EOB":
            continue
        raw = item.get("data")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                continue
        if isinstance(raw, dict):
            result.update(raw)
    return result


def _preview_terms(name: str) -> list[str]:
    parts = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name)).casefold()
    return re.findall(r"[^\W_]+", parts)


def _items(value):
    if isinstance(value, (list, tuple)):
        return value
    return () if value is None else (value,)


def _readable(value):
    if isinstance(value, dict):
        if "dialects" in value and (sql := _sql_text(value)):
            return sql
        return ", ".join(f"{k}={_readable(v)}" for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return ", ".join(_readable(v) for v in value)
    return " ".join(str(value).strip().splitlines()) if value is not None else ""


def _spelling(text):
    """Ignore case and word separators, retaining signs, units and punctuation."""
    return re.sub(r"[\s_]+", "", str(text)).casefold()


def _notes(obj):
    description = _readable(obj.get("description"))
    notes = [] if _spelling(description) == _spelling(obj.get("name", "")) else [description]
    ctx = obj.get("ai_context")
    if isinstance(ctx, dict):
        notes.append(_readable(ctx.get("instructions")))
        for key in ("synonyms", "examples"):
            if ctx.get(key):
                notes.append(f"{key}={_readable(ctx[key])}")
    elif ctx:
        notes.append(_readable(ctx))
    for key in ("synonyms", "requires"):
        if obj.get(key):
            notes.append(f"{key}={_readable(obj[key])}")
    return " | ".join(dict.fromkeys(filter(None, notes)))


def _sql_text(expression):
    if isinstance(expression, str):
        return expression.strip()
    if not isinstance(expression, dict):
        return ""
    dialects = expression.get("dialects")
    if isinstance(dialects, dict):
        dialects = [dict(dialect=k, expression=v) for k, v in dialects.items()]
    options = [v for v in _items(dialects) if isinstance(v, dict) and v.get("expression")]
    if options:
        return _sql_text(next((v for v in options if v.get("dialect") == "ANSI_SQL"), options[0])["expression"])
    return _sql_text(expression.get("expression") or expression.get("sql"))


def _generated_columns(ext):
    """Only the outputs of a namespace or key translation are synthetic."""
    generated = set(_items(ext.get("occurrence_key")))
    namespaces = ext.get("member_namespaces") or {}
    if isinstance(namespaces, dict):
        generated.update(namespaces.values())
    for translation in _items(ext.get("key_translations")):
        if isinstance(translation, dict):
            generated.update(_items(translation.get("columns")))
    return generated


def _physical_field(col, info, anchors, generated, positions):
    if col in generated or info.get("derived") or info.get("synthetic"):
        return None, None
    expr = _sql_text(info.get("expression"))
    if re.fullmatch(r'"(?:[^"]|"")*"', expr):
        expr = expr[1:-1].replace('""', '"')
    elif expr and not re.fullmatch(r"[A-Za-z_]\w*", expr):
        return None, None
    reader = info.get("physical_column") or expr or col
    raw = anchors.get(col) or reader
    return (raw if raw != col else None), positions.get(reader)


def _location(lake, ds, ext):
    raw, parse = ext.get("raw") or {}, ext.get("parse") or {}
    path = raw.get("path")
    if path:
        relative = Path(path)
        mounted = False
        if not relative.is_absolute() and ".." not in relative.parts:
            try:
                files = lake.glob(path) if any(c in path for c in "*?[") else [lake / path]
                mounted = any(p.is_file() and p.resolve().is_relative_to(lake.resolve()) for p in files)
            except (OSError, ValueError, RuntimeError):
                pass
        location = f"`./lake/{path}`" if mounted else f"source metadata `{path}` (not mounted)"
        if raw.get("table") and (not mounted or ext.get("source_kind") == "sqlite"):
            location += f" table={raw['table']}"
    else:
        location = "source metadata " + _readable(ds["source"]) if ds.get("source") else ""
    notes = []
    if sheet := raw.get("sheet", parse.get("sheet")):
        notes.append(f"sheet={sheet}")
    if parse.get("delimiter") and parse["delimiter"] != ",":
        notes.append("delimiter=" + json.dumps(parse["delimiter"], ensure_ascii=False))
    for key in ("skiprows", "skip_rows", "nrows", "encoding", "header", "keep_default_na",
                "na_values", "na_strings"):
        if key in parse:
            notes.append(f"{key}={_readable(parse[key])}")
    if "na_values" in ext:
        notes.append("na_values=" + _readable(ext["na_values"]))
    return " | ".join(filter(None, [location, *notes]))


def _cardinality(value):
    """Interpret both Ossie directions and the IR's unique/many pair codes."""
    token = re.sub(r"[\s-]+", "_", str(value or "").strip().casefold())
    for direction, aliases in (
        ("many_to_one", ("nu", "n:1", "m:1", "*:1", "n_to_1", "m_to_1")),
        ("one_to_many", ("un", "1:n", "1:m", "1:*", "1_to_n", "1_to_m")),
        ("many_to_many", ("nn", "m:n", "n:m", "n:n", "*:*", "m_to_n", "n_to_m")),
        ("one_to_one", ("uu", "1:1", "1_to_1")),
    ):
        if token == direction or token in aliases:
            return direction
    return "unknown"


def _tuple_text(columns):
    return "(" + ", ".join(map(str, columns)) + ")"


def _join_preview(relationships, keys, families, nullable_fields, add):
    by_parent = defaultdict(dict)
    for rel in relationships:
        if not isinstance(rel, dict):
            continue
        left, right = rel.get("from") or rel.get("left"), rel.get("to") or rel.get("right")
        xs = _items(rel.get("from_columns") or rel.get("left_columns"))
        ys = _items(rel.get("to_columns") or rel.get("right_columns"))
        if not left or not right or not xs or len(xs) != len(ys):
            continue
        info = rel | _parse_eob_ext(rel)
        card = _cardinality(info.get("cardinality"))
        kind = str(info.get("reference_kind") or "").upper()
        flags = [card]
        if kind:
            flags.append(kind)
        scope = str(info.get("scope") or "").casefold()
        partial = kind in {"PARTIAL_REF", "PARTIAL"} or scope == "partial" or bool(info.get("partial"))
        nullable = kind in {"NULLABLE_LOOKUP", "NULLABLE"} or scope in {"non_null", "nullable"} or any(
            info.get(k) for k in ("nullable", "source_nullable", "target_nullable", "source_nulls", "target_nulls",
                                  "family_source_nulls", "family_target_nulls"))
        nullable |= any((table, col) in nullable_fields for table, cols in ((left, xs), (right, ys)) for col in cols)
        for prefix in ("", "family_"):
            coverage = info.get(prefix+"coverage")
            if coverage is not None:
                partial |= coverage != 1
            partial |= bool(info.get(prefix+"orphans"))
        if partial:
            flags.append("partial")
        if nullable:
            flags.append("nullable")
        for key in ("scope", "coverage", "orphans", "family_coverage", "family_orphans",
                    "source_nulls", "target_nulls", "family_source_nulls", "family_target_nulls", "max_fanout"):
            if key in info:
                flags.append(f"{key}={_readable(info[key])}")
        condition = info.get("condition") or info.get("predicate") or info.get("when") or info.get("guard")
        conditional = (condition or info.get("conditional") or kind in {"CONDITIONAL", "GUARDED"}
                       or scope in {"conditional", "guarded"}
                       or str(info.get("join_type", "equi")).casefold() != "equi")
        if conditional:
            flags.append("conditional" + (" on " + (_sql_text(condition) or _readable(condition)) if condition else ""))
        if card == "many_to_many":
            flags.append("both sides may multiply rows")
        a, b = left + _tuple_text(xs), right + _tuple_text(ys)
        notes = _notes(rel)
        line = f"`{a}` -> `{b}` [{', '.join(flags)}]"
        tables = (left, right)
        add("Join paths", line + (f" | {notes}" if notes else ""), left, tables=tables,
            refs=[f"{table}.{col}" for table, cols in ((left, xs), (right, ys)) for col in cols])
        if partial or nullable or conditional or card == "unknown" or card == "many_to_many":
            continue
        # Pair order is significant within a mapping, but not for uniqueness.
        if card == "one_to_many":
            left, right, xs, ys = right, left, ys, xs
        parent = right + _tuple_text(ys)
        fanout = info.get("max_fanout")
        if (info.get("target_duplicates") or isinstance(fanout, (int, float)) and fanout > 1) and card != "one_to_many":
            add("Join fan-out and grain", f"Observed multiple matches on `{parent}`. Check the matching rows.",
                right, tables=tables)
            continue
        if not any(k <= frozenset(ys) for k in keys.get(right, ())):
            add("Join fan-out and grain", f"`{parent}` is not published as a key. Check uniqueness in the data.",
                right, tables=tables)
        if card == "one_to_one" or left == right:
            continue
        pairs = sorted(zip(ys, xs))
        group = right, tuple(y for y, _ in pairs)
        child = left + _tuple_text(x for _, x in pairs)
        by_parent[group][child] = left
    for (table, columns), children in sorted(by_parent.items()):
        if len({families.get(name, name) for name in children.values()}) < 2:
            continue
        details = ", ".join(f"`{name}`" for name in children)
        add("Join fan-out and grain",
            f"Joining {details} through `{table}{_tuple_text(columns)}` can multiply rows. "
            "Check grain and keys. Keep rows for predicates and entity counts. "
            "Measures may need separate groups.", table, tables=(table, *children.values()))


def _question_matcher(question):
    """Whole names and synonyms are stronger evidence than words in prose."""
    terms = _preview_terms(question)
    phrase = " " + " ".join(terms) + " "
    words = set(terms)

    def match(obj, *names):
        if not words:
            return 0
        ctx = obj.get("ai_context")
        synonyms = _items(ctx.get("synonyms")) if isinstance(ctx, dict) else ()
        best = 0
        for name in (*names, *_items(obj.get("synonyms")), *synonyms):
            if name and (tokens := _preview_terms(name)) and " " + " ".join(tokens) + " " in phrase:
                best = max(best, 1 + len(tokens))
        if best:
            return best
        return int(any(len(w) >= 4 and w in words for name in (*names, _notes(obj))
                       if name for w in _preview_terms(name)))

    return words, match


def _join_focus(edges, focus):
    """Find shortest connections between hits, then their immediate neighbors."""
    graph = defaultdict(set)
    for left, right in edges:
        graph[left].add(right)
        graph[right].add(left)
    hits = {name for name in graph if focus.get(name)}
    neighbors = {neighbor for name in hits for neighbor in graph[name]}
    # Incidental matches in notes should not displace a route between named endpoints.
    hits = {name for name in hits if focus[name] > 1} or hits
    paths = set()
    for start in sorted(hits):
        parents = {start: None}
        queue = deque([start])
        while queue:
            node = queue.popleft()
            if node in hits and node != start:
                end = node
                while (prev := parents[end]) is not None:
                    paths.add((prev, end))
                    paths.add((end, prev))
                    end = prev
                continue
            for neighbor in sorted(graph[node]):
                if neighbor not in parents:
                    parents[neighbor] = node
                    queue.append(neighbor)
    return paths, neighbors


def _rank_sections(sections, focus, words):
    edges = (tables for _, tables, *_ in sections.get("Join paths", {}).values())
    paths, neighbors = _join_focus(edges, focus)
    bridges = {a for a, _ in paths}
    ordered = {}
    for title, entries in sections.items():
        # Round-robin across datasets within each priority, never across priorities.
        bands = defaultdict(lambda: defaultdict(list))
        for line, (group, tables, refs, hit, important) in entries.items():
            direct = max([hit, *(focus.get(ref, 0) for ref in refs)])
            related = max((focus.get(t, 0) for t in tables), default=0)
            bridge = any(t in bridges for t in tables)
            near = any(t in neighbors for t in tables)
            if title in ("Datasets, paths and grain", "Dataset notes", "Logical layouts"):
                band = (hit > 1, related, bridge, near)
            elif title in ("Join paths", "Join fan-out and grain"):
                on_path = any((tables[0], t) in paths for t in tables[1:])
                band = (on_path, related, direct, near)
            elif title in ("Inferred calculations", "Ontology calculations"):
                band = (hit > 1, direct > 1)
            else:
                band = (direct > 1, important, direct, related, bridge, near)
            overlap = len(words.intersection(_preview_terms(line))) if words else 0
            bands[band][group].append(((hit, direct, related, overlap), line))
        lines = []
        for band in sorted(bands, reverse=True):
            groups = [sorted(items, key=lambda x: x[0], reverse=True) for items in bands[band].values()]
            queues = [deque(items) for items in sorted(groups, key=lambda items: items[0][0], reverse=True)]
            while queues:
                lines.extend(q.popleft()[1] for q in queues)
                queues = [q for q in queues if q]
        ordered[title] = lines
    return ordered


def _bounded_sections(header, sections, focus, words, budget, duplicates):
    """Spend on decision facts, then summaries, then column chunks. Never slice a fact."""
    core = ("Notes", "Datasets, paths and grain", "Dataset notes", "Logical layouts", "Join paths",
            "Join fan-out and grain", "Field semantics", "Conditional mappings", "Ontology calculations")
    summary = ("Concepts and constraints", "Inferred calculations", "Concept mappings")
    ordered = _rank_sections(sections, focus, words)
    titles = [t for t in (*core, *summary, "Columns") if t in ordered]

    def omitted(n):
        return f"(... {n} more omitted)"

    def compact_concepts(entries, included):
        # A description can only be dropped if the matching field actually fit.
        if not duplicates:
            return
        shown = set(included.get("Field semantics", ()))
        title = "Concepts and constraints"
        compact = []
        for line in entries[title]:
            if line in duplicates:
                sources, shorter = duplicates[line]
                if not shown.isdisjoint(sources):
                    line = shorter
            if line:
                compact.append(line)
        entries[title] = compact

    def render(entries, included):
        blocks = [header]
        for title in titles:
            if not entries[title]:
                continue
            rows = included[title]
            missing = len(entries[title])-len(rows)
            blocks.append("\n".join([f"### {title}", *rows, *([omitted(missing)] if missing else [])]))
        return "\n\n".join(blocks)

    # A short final row may be smaller than its omission marker.
    full = ordered.copy()
    compact_concepts(full, full)
    if len(text := render(full, full)) <= budget:
        return text
    included = {t: [] for t in titles}
    remaining = budget - len(render(ordered, included))
    if remaining < 0:
        marker = omitted(sum(map(len, ordered.values())))
        if len(header)+2+len(marker) <= budget:
            return header+"\n\n"+marker
        return marker if len(marker) <= budget else ""

    def cost(title, line):
        missing = len(ordered[title]) - len(included[title])
        # The last entry replaces the omission marker, including its newline.
        after = len(omitted(missing-1))+1 if missing > 1 else 0
        return len(line) + after - len(omitted(missing))

    # Weight by characters, allowing for longer path/parse/key and semantic rows.
    weights = {"Datasets, paths and grain": 3, "Field semantics": 2.5, "Join paths": 2}
    spent = defaultdict(int)

    def take(title, line):
        nonlocal remaining
        delta = cost(title, line)
        remaining -= delta
        spent[title] += delta
        included[title].append(line)

    def allocate(tier):
        pending = {t: deque(ordered[t][len(included[t]):]) for t in tier if t in ordered}
        while pending:
            choices = {}
            for title, queue in list(pending.items()):
                while queue and cost(title, queue[0]) > remaining:
                    queue.popleft()
                if queue:
                    choices[title] = (spent[title] + cost(title, queue[0])) / weights.get(title, 1)
                else:
                    del pending[title]
            if choices:
                title = min(choices, key=choices.get)
                take(title, pending[title].popleft())

    # Keep one connected set of structural facts when it fits. In particular,
    # many short paths should not displace their one long fan-out warning.
    notes = ("Notes", "Dataset notes")
    first = [t for t in core if t in ordered and t not in notes]
    if sum(cost(t, ordered[t][0]) for t in first) <= remaining:
        for title in first:
            take(title, ordered[title][0])
        # A calculation named explicitly in the question can accompany its
        # inputs once there is room for the first row of every core section.
        inferred = "Inferred calculations"
        if inferred in ordered:
            line = ordered[inferred][0]
            _, _, _, hit, _ = sections[inferred][line]
            note_cost = sum(cost(t, ordered[t][0]) for t in notes if t in ordered)
            if hit > 1 and cost(inferred, line) + note_cost <= remaining:
                take(inferred, line)
    # A referenced field is only actionable if its physical spelling survives.
    show_columns = words and any(important for *_, important in sections.get("Columns", {}).values())
    allocate((*core, "Columns") if show_columns else core)
    compact_concepts(ordered, included)
    remaining = budget - len(render(ordered, included))
    allocate(summary)
    if not show_columns:
        allocate(("Columns",))
    return render(ordered, included)


def _mapping_text(mapping):
    if not isinstance(mapping, dict):
        return _readable(mapping)
    if expr := _sql_text(mapping.get("expression")):
        return expr
    parts = []
    for ref in mapping.get("referent_mappings") or ():
        parts.append(f"{ref.get('relationship')}={_mapping_text(ref)}")
    return ", ".join(parts) or _readable(mapping)


def _column_refs(sql, fields, inputs=None):
    """Resolve mappings and metric inputs without guessing between same-named fields."""
    table, _, col = sql.partition(".")
    if col in fields.get(table, ()):
        return {sql}
    from witnessgraph.compiler.ob_checks import _references
    refs = _references(sql)
    if inputs is not None:
        # Do not treat string literals, functions or qualified names as bare columns.
        ident = r'"(?:[^"]|"")*"|[A-Za-z_]\w*'
        token = rf"'(?:[^']|'')*'|(?:{ident})\s*\.\s*(?:{ident})|(?:{ident})\s*\(|({ident})"
        bare = {m[1][1:-1].replace('""', '"') if m[1].startswith('"') else m[1]
                for m in re.finditer(token, sql) if m[1]}
        scope = inputs or {ref.partition(".")[0] for ref in refs} or fields
        for col in bare:
            owners = [name for name in scope if col in fields.get(name, ())]
            if len(owners) == 1:
                refs.add(f"{owners[0]}.{col}")
    return refs


def _concept_preview(ontology, mapping, fields, descriptions, match, add):
    concepts = {c["concept"]: c for c in ontology.get("ontology") or () if isinstance(c, dict) and c.get("concept")}
    described = set()
    entries = [m for m in mapping.get("concept_mappings") or () if isinstance(m, dict)]
    identities = {}
    bindings = defaultdict(set)
    duplicates = {}
    for entry in entries:
        name = entry.get("concept")
        objects = entry.get("object_mappings") or ()
        for obj in objects:
            bindings[name].update(_column_refs(_mapping_text(obj), fields))
        for link in entry.get("link_mappings") or ():
            for child in link.get("children") or ():
                obj = child.get("object_mapping") or {}
                if isinstance(obj, dict) and obj.get("concept"):
                    bindings[obj["concept"]].update(_column_refs(_mapping_text(obj), fields))
        if len(objects) == 1 and isinstance(objects[0], dict):
            refs = objects[0].get("referent_mappings")
            if refs and [r.get("relationship") for r in refs] == concepts.get(name, {}).get("identify_by"):
                identities[name] = objects[0]
    for name, item in concepts.items():
        refs = bindings[name]
        parts = [_notes(item)]
        if item.get("extends"):
            parts.append("extends=" + _readable(item["extends"]))
        if item.get("identify_by"):
            roles = _mapping_text(identities[name]) if name in identities else _readable(item["identify_by"])
            parts.append("identify_by " + roles)
        if any(parts):
            described.add(name)
            prefix = f"`{name}` | "
            line = add("Concepts and constraints", prefix + " | ".join(filter(None, parts)), name,
                       refs=refs, hit=match(item, name),
                       important=bool(item.get("requires") or item.get("extends") or item.get("identify_by")))
            desc = _readable(item.get("description"))
            sources = {descriptions[r][1] for r in refs if r in descriptions and descriptions[r][0] == desc}
            if sources:
                parts[0] = _notes(item | {"description": None})
                short = " | ".join(filter(None, parts))
                duplicates[line] = (sources, "- " + prefix + short if short else "")
    direct = defaultdict(list)
    for item in entries:
        concept = item.get("concept", "")
        for obj in item.get("object_mappings") or ():
            if obj is identities.get(concept):
                continue
            ref = _mapping_text(obj)
            dataset, _, column = ref.partition(".")
            if (column in fields.get(dataset, ()) and concept == dataset+"__"+column
                    and concept not in described):
                direct[dataset, None].append(column)
            elif ref:
                add("Concept mappings", f"`{concept}` <- `{ref}`", dataset.split("=")[-1],
                    refs=_column_refs(ref, fields), hit=match({}, concept), important=True)
        for link in item.get("link_mappings") or ():
            for child in link.get("children") or ():
                obj = child.get("object_mapping") or {}
                ref = _mapping_text(obj)
                role = child.get("relationship")
                if not ref or not role:
                    continue
                target = obj.get("concept") if isinstance(obj, dict) else None
                dataset, _, column = ref.partition(".")
                if (role == column and column in fields.get(dataset, ())
                        and target in (None, dataset+"__"+column)):
                    direct[dataset, concept].append(column)
                else:
                    suffix = f" (target `{target}`)" if target else ""
                    add("Concept mappings", f"`{concept}.{role}` <- `{ref}`"+suffix, concept,
                        refs=_column_refs(ref, fields), hit=match({}, role, target), important=True)
    # Collapse only mechanically reversible copies of the column list.
    # Non-trivial aliases, predicates and constrained concepts stay explicit.
    if len(fields) >= 3 and all(set(direct.get((d, None), ())) == cols for d, cols in fields.items()):
        add("Concept mappings", "Each value concept `<dataset>__<column>` maps to `<dataset>.<column>`.",
            important=True)
        for d in fields:
            del direct[d, None]
    for (dataset, owner), columns in direct.items():
        pattern = f"`{owner}.<column>`" if owner else f"`{dataset}__<column>`"
        excluded = sorted(fields[dataset] - set(columns))
        if len(columns) > 2 and len(excluded) < min(5, len(columns)):
            suffix = " except " + ", ".join(excluded) if excluded else ""
            add("Concept mappings", f"{pattern} <- all columns of `{dataset}`"+suffix, dataset, important=True)
        else:
            for i in range(0, len(columns), 12):
                cols = columns[i:i+12]
                if len(cols) == 1:
                    text = pattern.replace("<column>", cols[0])+f" <- `{dataset}.{cols[0]}`"
                else:
                    text = f"{pattern} <- `{dataset}` columns " + ", ".join(cols)
                add("Concept mappings", text, dataset, refs=[f"{dataset}.{c}" for c in cols])
    conditions = _parse_eob_ext(mapping).get("conditional_mappings") or mapping.get("conditional_mappings") or ()
    for item in conditions:
        if isinstance(item, dict):
            name = item.get("target") or item.get("concept", "")
            when = item.get("when") or item.get("condition")
            condition = _sql_text(when) or _readable(when)
            roles = _readable(item.get("roles"))
            add("Conditional mappings", f"`{name}` when `{condition}`" + (" | " + roles if roles else ""), name,
                refs=_column_refs(condition + " " + roles, fields), hit=match({}, name))
    return duplicates


def _ontology_preview(onto_dir: Path, onto_files: list[str], question_text: str = "", *,
                      lake_dir: Path | None = None, max_chars: int = 5600) -> str:
    """Symmetric digest of the three sanitized Ossie documents and mounted paths."""
    if not onto_files:
        notice = "No ontology provided (`none`). Inspect `./lake/` directly via Python."
        return notice if len(notice) <= max_chars else ""
    lake = lake_dir if lake_dir is not None else onto_dir.parent / "lake"
    header = ("Use this index of `./ontology/` first. Verify calculations against `./lake/` with Python. "
              "Read physical headers exactly. Check the YAML for omitted details.")
    sections = defaultdict(dict)
    words, match = _question_matcher(question_text)
    focus = defaultdict(int)

    def add(section, text, group="", *, tables=(), refs=(), hit=0, important=False):
        tables = tables or tuple(dict.fromkeys(r.partition(".")[0] for r in refs)) or (group,)
        if hit:
            for key in (*tables, *refs):
                focus[key] = max(focus[key], hit)
        if text:
            line = "- " + text
            sections[section][line] = (group, tables, refs, hit, important)
            return line

    docs = {}
    for fn in onto_files:
        try:
            loaded = yaml.safe_load((onto_dir / fn).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, yaml.YAMLError):
            add("Notes", f"Could not read `{fn}`. Inspect the file directly.")
            continue
        if isinstance(loaded, dict):
            kind = Path(fn).stem.split(".")[-1]
            if "datasets" in loaded:
                kind = "semantic_model"
            elif "concept_mappings" in loaded:
                kind = "mapping"
            elif "ontology" in loaded:
                kind = "ontology"
            docs[kind] = loaded
    for kind in sorted(docs):
        add("Notes", _notes(docs[kind]))
    model = docs.get("semantic_model", {})
    keys, grains, families, fields = defaultdict(set), {}, {}, defaultdict(set)
    descriptions = {}
    nullable_fields = set()
    for ds in model.get("datasets") or ():
        if not isinstance(ds, dict) or not ds.get("name"):
            continue
        name = ds["name"]
        ext = _parse_eob_ext(ds)
        if ext.get("family_members"):
            families[name] = frozenset(_items(ext["family_members"]))
        details = [_location(lake, ds, ext)]
        for kind, entries in (("primary key", [ds.get("primary_key")]), ("unique key", ds.get("unique_keys") or ())):
            for key in entries:
                if key and frozenset(_items(key)) not in keys[name]:
                    columns = _items(key)
                    keys[name].add(frozenset(columns))
                    grains.setdefault(name, columns)
                    details.append(kind + " " + _tuple_text(columns))
        grain = ext.get("grain") or ds.get("grain")
        if grain:
            grains[name] = _items(grain)
            unique = ext.get("grain_unique", ds.get("grain_unique")) is True
            if unique:
                keys[name].add(frozenset(grains[name]))
            qualifier = " (unique)" if unique else " (uniqueness unspecified)"
            if not unique and frozenset(grains[name]) in keys[name]:
                qualifier = ""  # The same tuple was already published as a key.
            details.append("grain " + _tuple_text(grains[name]) + qualifier)
        if not keys[name]:
            details.append("no unique key published")
        if name in families:
            details.append("member of a shared source family")
        add("Datasets, paths and grain", f"`{name}` | " + " | ".join(filter(None, details)), name,
            hit=match(ds, name))
        if notes := _notes(ds):
            add("Dataset notes", f"`{name}` | {notes}", name)
        layout = ext.get("logical_layout") or ext.get("unpivot_plan")
        if isinstance(layout, dict):
            labels = layout.get("label_text") or ()
            periods = f" | {labels[0]} to {labels[-1]} ({len(labels)} labels)" if labels else ""
            add("Logical layouts", f"`{name}` | {layout.get('kind')} | Check the long-form layout "
                f"before using wide or transposed values{periods}", name)
        columns = []
        generated = _generated_columns(ext)
        anchors = {a.get("internal_safe_name"): a.get("raw_header") for a in ext.get("column_anchors") or ()}
        parse = ext.get("parse") or {}
        names = (parse.get("names") or ()) if parse.get("header") is False else ()
        positions = {n: i for i, n in enumerate(names)} if len(set(names)) == len(names) else {}
        for field in ds.get("fields") or ():
            if not isinstance(field, dict) or not field.get("name"):
                continue
            col = field["name"]
            fields[name].add(col)
            info = field | _parse_eob_ext(field)
            if info.get("nullable") or info.get("null_count") or info.get("nulls"):
                nullable_fields.add((name, col))
            ref = f"{name}.{col}"
            physical, index = _physical_field(col, info, anchors, generated, positions)
            label = f"{col} (physical `{physical}`)" if physical else col
            if index is not None:
                label += f" [iloc {index}]"
            hit = match(field, col, physical, field.get("label"))
            columns.append((ref, label, physical is not None or index is not None, hit))
            field_notes = [_notes(field)]
            if field.get("label") and _spelling(field["label"]) not in {_spelling(col), _spelling(physical or "")}:
                field_notes.append("label=" + _readable(field["label"]))
            executable = bool(field.get("requires"))
            for key in ("unit", "na_values", "value_labels", "requires"):
                value = info.get(key, (info.get("parse") or {}).get(key))
                if key == "requires" and field.get("requires"):
                    continue
                if value or value == 0:
                    field_notes.append(f"{key}={_readable(value)}")
                    executable = True
            notes = " | ".join(filter(None, field_notes))
            line = add("Field semantics", f"`{ref}` | {notes}" if notes else "", name, refs=(ref,),
                       hit=hit, important=executable)
            if line and field.get("description"):
                descriptions[ref] = (_readable(field["description"]), line)
        # Keep requested columns together without making them pay for adjacent fields.
        for selected in (True, False):
            group = [c for c in columns if bool(c[3]) == selected]
            for pos in range(0, len(group), 12):
                refs, labels, aliases, _ = zip(*group[pos:pos+12])
                add("Columns", f"`{name}` | " + ", ".join(labels), name, refs=refs,
                    important=selected or any(aliases))

    _join_preview(model.get("relationships") or model.get("joins") or (), keys, families, nullable_fields, add)
    for metric in model.get("metrics") or ():
        if not isinstance(metric, dict):
            continue
        sql = _sql_text(metric.get("expression") or metric.get("sql"))
        if not sql:
            continue
        ext = metric | _parse_eob_ext(metric)
        inputs = _items(ext.get("input_dataset") or metric.get("dataset"))
        refs = _column_refs(sql, fields, inputs)
        if not inputs:
            inputs = sorted({ref.partition(".")[0] for ref in refs})
        scopes = []
        for dataset in inputs:
            grain = ext.get("input_grain") or grains.get(dataset)
            scopes.append(dataset + (" grain " + _tuple_text(grain) if grain else " rows (grain unspecified)"))
        notes = _notes(metric)
        inferred = ext.get("inferred", not notes)
        add("Inferred calculations" if inferred else "Ontology calculations",
            f"`{metric.get('name')}` | input {', '.join(scopes) or 'unspecified'} | `{sql}`"
            + (f" | {notes}" if notes else ""), ", ".join(inputs), tables=inputs, refs=refs,
            hit=match(metric, metric.get("name")))
    duplicates = _concept_preview(docs.get("ontology", {}), docs.get("mapping", {}), fields, descriptions, match, add)
    return _bounded_sections(header, sections, focus, words, max_chars, duplicates)


def _token_counts(response: dict) -> tuple[int, int]:
    """ChatClient returns flat counts. Also accept an OpenAI-style usage object."""
    usage = response.get("usage")
    if usage is None:
        usage = {}
    if not isinstance(usage, dict):
        raise ValueError("Invalid usage object")

    def count(key):
        value = response.get(key, usage.get(key))
        if value is None:
            return 0
        if isinstance(value, str) and value.isdecimal():
            value = int(value)
        if type(value) is not int or value < 0:
            raise ValueError("Invalid model token count")
        return value

    return count("prompt_tokens"), count("completion_tokens")


def _normalized_usage(usage):
    return dict(input_total=usage["input_tokens"], input_uncached=usage["uncached_input_tokens"],
                cache_read=0, output_total=usage["output_tokens"], model_calls=usage["calls"], cost_usd=0.0)


def _file_digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _validate_answer(directory, question):
    """Check only the public delivery contract. No answer key is consulted."""
    qid, kind = question["qid"], question["answer_type"]
    jf, cf = directory / f"{qid}.json", directory / f"{qid}.csv"
    if directory.is_symlink() or jf.is_symlink() or cf.is_symlink():
        return dict(status="invalid", error="output must not be a symlink")
    if not jf.exists() and not cf.exists():
        return dict(status="missing", error="missing answer JSON")
    if not jf.is_file():
        return dict(status="invalid", error="expected a regular answer JSON file")

    def number(value):
        return type(value) is int or type(value) is float and math.isfinite(value)

    def text(value):
        return isinstance(value, str) and bool(value.strip())

    try:
        raw = jf.read_bytes()
        answer = _strict_json(raw.decode("utf-8"))
        if not isinstance(answer, dict) or answer.get("id") != qid:
            raise ValueError("expected a JSON object with the matching question id")
        details = dict(status="ok", json_sha256=hashlib.sha256(raw).hexdigest())
        value = answer.get("answer")
        if kind == "table":
            if answer.get("csv_file") != cf.name or not cf.is_file():
                raise ValueError(f"expected csv_file={cf.name} and a regular CSV file")
            with cf.open("r", encoding="utf-8-sig", newline="") as stream:
                rows = csv.reader(stream, strict=True)
                header = next(rows, None)
                if not header or not all(col.strip() and "\x00" not in col for col in header):
                    raise ValueError("CSV requires a nonempty header row")
                for row in rows:
                    if len(row) != len(header) or any("\x00" in cell for cell in row):
                        raise ValueError("invalid CSV row or width")
            # The CSV is authoritative. The JSON may omit inline columns and rows.
            details["csv_sha256"] = _file_digest(cf)
            return details
        valid = (kind == "scalar" and (number(value) or text(value))
                 or kind in ("numeric_exact", "numeric_approximate") and number(value)
                 or kind in ("string_exact", "string_approximate") and text(value)
                 or kind in ("list_exact", "list_approximate") and isinstance(value, list)
                 and all(number(v) or isinstance(v, str) for v in value))
        if not valid:
            raise ValueError(f"expected an answer of type {kind}")
        if answer.get("csv_file") or cf.exists():
            raise ValueError("unexpected CSV for a non-table answer")
        return details
    except (OSError, ValueError, csv.Error, RecursionError) as exc:
        return dict(status="invalid", error=str(exc)[:300])


def _validate_delivery(directory, questions):
    return {q["qid"]: _validate_answer(directory, q) for q in questions}


def _controller_config(max_turns):
    harness = ["eob_t2/agent_view.py", "eob_t2/evaluate.py", "eob_t2/runner.py",
               "eob_t1/sandbox/__init__.py", "eob_t1/sandbox/launch.py"]
    limits = dict(**_COMPLETION_OPTIONS, timeout=_MODEL_TIMEOUT, enable_thinking=False)
    return dict(max_turns=max_turns, final_turns=1, tool_timeout_s=_TOOL_TIMEOUT,
                stdout_limit=_STDOUT_LIMIT, stderr_limit=_STDERR_LIMIT, tool=_TOOL_RUN_PYTHON,
                sandbox="landlock", network="deny", model_options=limits,
                controller=_file_digest(Path(__file__)),
                harness={p:_file_digest(O/p) for p in harness if (O/p).is_file()})


def _checkpoint_digest(record):
    return fingerprint(*(record.get(k) for k in ("controller_config", "model", "run_revision",
        "question_uids", "ontology_spec", "ontology_status", "ontology_digest", "prompt_digest")))


def _valid_trace(rec, max_turns):
    """Check the call ledger before admitting a completed checkpoint."""
    usage, turns, trace = rec["usage"], rec["turns"], rec["tool_calls"]
    calls = usage["calls"]
    if (usage["failed_calls"] != 0 or type(calls) is not int or not 1 <= calls <= max_turns+1
            or usage["uncached_input_tokens"] != usage["input_tokens"] or rec["usage_norm"] != _normalized_usage(usage)
            or not isinstance(turns, list) or len(turns) != calls or not isinstance(trace, list)
            or turns[0]["prompt_digest"] != rec["prompt_digest"] or rec["model"] != _MODEL):
        return False
    expected = []
    for i, event in enumerate(turns, 1):
        ids = event["tool_call_ids"]
        if (event["turn"] != i or event["final"] is not (i == max_turns+1) or event["ok"] is not True
                or not isinstance(ids, list) or len(set(ids)) != len(ids)
                or not all(isinstance(cid, str) and cid.strip() for cid in ids)
                or not re.fullmatch("[0-9a-f]{64}", event["prompt_digest"])
                or any(type(event[k]) is not int or event[k] < 0 for k in ("prompt_tokens", "completion_tokens"))):
            return False
        expected.extend((event, cid) for cid in ids)
    if (len(trace) != len(expected)
            or sum(t["prompt_tokens"] for t in turns) != usage["input_tokens"]
            or sum(t["completion_tokens"] for t in turns) != usage["output_tokens"]):
        return False
    isolated = 0
    semantic = []
    for entry, (event, cid) in zip(trace, expected):
        if (any(entry[k] != event[k] for k in ("turn", "final", "prompt_digest"))
                or entry["tool_call_id"] != cid
                or entry["answer_validation"].keys() != rec["answer_validation"].keys()
                or any(type(entry[k]) is not bool for k in
                       ("timed_out", "stdout_truncated", "stderr_truncated", "truncated"))
                or entry["truncated"] != (entry["stdout_truncated"] or entry["stderr_truncated"])
                or not isinstance(entry["stdout"], str) or len(entry["stdout"]) > _STDOUT_LIMIT
                or not isinstance(entry["stderr"], str) or len(entry["stderr"]) > _STDERR_LIMIT):
            return False
        status, code = entry["execution_status"], entry["exit_code"]
        if entry["parse_status"] == "error":
            if (status != "not_executed" or code is not None or entry["timed_out"]
                    or entry["isolation"] != "not_executed" or not entry["stderr"]):
                return False
            continue
        if entry["isolation"] == "mcp_stdio":
            if (entry["parse_status"] != "ok" or entry["final"] or entry["name"] not in rec["controller_config"]["mcp"]["names"]
                    or code is not None or entry["timed_out"] or status not in ("ok", "error")):
                return False
            semantic.append((entry["name"], entry["response_sha256"], status == "error"))
            continue
        if (entry["parse_status"] != "ok" or entry["name"] != "run_python" or type(code) is not int
                or entry["isolation"] != "landlock" or entry["timed_out"] and code != 124
                or status != ("timeout" if entry["timed_out"] else "error" if code else "ok")):
            return False
        isolated += 1
    if "mcp" in rec["controller_config"]:
        from .revisions import intact
        events = rec["mcp"]["events"]
        if not intact(rec) or semantic != [(e["name"], e["sha256"], e["is_error"]) for e in events]:
            return False
    return (rec["isolation"] == dict(landlock=isolated, failed=0)
            and rec["post_hoc_audit"] == "not_run" and rec["audit_clean"] is None
            and (not trace or trace[-1]["answer_validation"] == rec["answer_validation"])
            and (isolated or not rec["n_answer_files"])
            and rec["outcome"] == _outcome(usage, trace, rec["answer_validation"], max_turns))


def _completed_batch(run_dir: Path, batch_qs: list[dict], ontology_spec: str, max_turns: int,
                     expected_digest: str | None = None) -> dict | None:
    """Resume validated answers or proven exhaustion of the symmetric budget."""
    answers = run_dir / "answers"
    if not answers.is_dir() or answers.is_symlink():
        return None
    try:
        rec = _strict_json((run_dir / "run.json").read_bytes())
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(rec, dict):
        return None
    uids = [f"{q['dataset']}/{q['unit']}/{q['qid']}" for q in batch_qs]
    if rec.get("question_uids", uids) != uids or rec.get("ontology_spec", ontology_spec) != ontology_spec:
        raise ValueError(f"T2 checkpoint belongs to a different batch or ontology: {run_dir}")
    if "question_uids" not in rec or "ontology_spec" not in rec:
        return None
    try:
        if (rec["checkpoint_fingerprint"] != _checkpoint_digest(rec)
                or expected_digest is not None and rec["checkpoint_fingerprint"] != expected_digest
                or rec["controller_config"]["max_turns"] != max_turns
                or not re.fullmatch("[0-9a-f]{64}", rec["ontology_digest"])
                or not _valid_trace(rec, max_turns)):
            return None
    except (KeyError, TypeError, ValueError, AttributeError):
        # A torn or legacy record is not evidence of a completed run.
        return None
    validation = _validate_delivery(answers, batch_qs)
    delivered = sum(item["status"] == "ok" for item in validation.values())
    recorded = rec["answer_validation"]
    # Only valid answers are copied into answers/; invalid or missing outputs
    # must remain absent from the official scoring directory.
    synced = (isinstance(recorded, dict) and recorded.keys() == validation.keys()
              and all(validation[q] == v if v.get("status") == "ok" else validation[q]["status"] == "missing"
                      for q, v in recorded.items()))
    if not synced or rec.get("n_questions") != len(uids) or rec["n_answer_files"] != delivered:
        return None
    if rec.get("outcome") == "delivered" and rec.get("status") == "ok" and delivered == len(uids):
        return rec
    if rec["usage"]["calls"] == max_turns + 1:
        if (rec["outcome"] == "invalid_delivery" and rec.get("status") == "invalid"
                and any(v["status"] == "invalid" for v in recorded.values())):
            return rec
        if (rec["outcome"] in ("budget_exhausted", "tool_failure") and delivered < len(uids)
                and rec.get("status") == ("partial" if delivered else "no_output")
                and all(v["status"] != "invalid" for v in recorded.values())):
            return rec
    return None


_SYSTEM_PROMPT = """You are an enterprise data analyst. Use `run_python` to answer every question in `./tasks.json`.
If provided, read `./ontology/` first to understand parsing, field meanings, grain and joins. Verify calculations directly against the read-only `./lake/`. Inspect file formats, keys, duplicates, missing values and units. Do not guess or use the network.
Write one JSON object to `./out/<qid>.json` with the exact `"id": "<qid>"` and a brief optional `notes` field. Use the requested answer type.
- For `numeric_exact` and `numeric_approximate` write a JSON number in `answer`.
- For `scalar` write a JSON number or a string for a nonnumeric answer.
- For `string_exact` and `string_approximate` write a concise string in `answer`.
- For `list_exact` and `list_approximate` write a JSON array of numbers or strings in `answer`.
- For `table` write the full result with a header row to `./out/<qid>.csv` and set `"csv_file": "<qid>.csv"` in the JSON. The CSV is authoritative. Inline `answer` columns and rows are optional. Include only the requested columns.
Do not round unless the question requests it. Write only under `./out/`. Verify the files in Python before replying `DONE`."""


def _run_turns(client, messages, questions, work, lake, max_turns, session=None):
    """Keep the final write guard inside the same metered and validated loop."""
    trace, turns = [], []
    usage = dict(input_tokens=0, uncached_input_tokens=0, output_tokens=0, calls=0, failed_calls=0)
    validation = _validate_delivery(work/"out", questions)
    for turn in range(1, max_turns+2):
        final = turn == max_turns+1
        errors = {qid:v["error"] for qid,v in validation.items() if v["status"] != "ok"}
        if final and not errors:
            break
        if final or (turn > 1 and messages[-1]["role"] != "tool" and errors):
            messages.append(dict(role="user", content=("FINAL STEP. " if final else "") +
                f"Delivery checks failed for {json.dumps(errors, ensure_ascii=False)}. "
                "Use run_python to compute and write the required valid JSON and any required CSV with a header now."))
        tools = [_TOOL_RUN_PYTHON]
        if session is not None and not final:
            tools.extend(session.functions)
        event = dict(turn=turn, final=final, prompt_digest=fingerprint(messages, *tools),
                     tool_call_ids=[])
        turns.append(event)
        usage["calls"] += 1
        prompt = completion = 0
        try:
            resp = client.complete(messages, tools=tools, **_COMPLETION_OPTIONS)
            if not isinstance(resp, dict):
                raise ValueError("Missing model response")
            prompt, completion = _token_counts(resp)
            assistant = resp.get("message", {"role":"assistant","content":resp.get("content")})
            if not isinstance(assistant, dict) or assistant.get("role", "assistant") != "assistant":
                raise ValueError("Invalid assistant message")
            assistant = {"role":"assistant", **assistant}
            calls = resp.get("tool_calls", assistant.get("tool_calls"))
            if calls is None:
                calls = []
            if not isinstance(calls, list):
                raise ValueError("Invalid tool-call envelope")
            content = assistant.get("content")
            if resp.get("ok") is True and not calls and not (isinstance(content, str) and content.strip()):
                raise ValueError("Empty assistant message")
        except (OSError, http.client.HTTPException, ValueError, RuntimeError, TypeError, OverflowError) as exc:
            resp = dict(ok=False, error=type(exc).__name__)
        usage["input_tokens"] += prompt
        usage["uncached_input_tokens"] += prompt
        usage["output_tokens"] += completion
        event.update(ok=resp.get("ok") is True, prompt_tokens=prompt, completion_tokens=completion)
        if not event["ok"]:
            event["error"] = str(resp.get("error") or "model request failed")[:300]
            usage["failed_calls"] += 1
            break
        if not calls:
            messages.append(assistant)
            if not errors:
                break
            continue
        # Some clients omit IDs. Use the same generated ID in the assistant
        # message, tool observation and durable trace, including multi-call turns.
        assistant["tool_calls"] = []
        for i, raw in enumerate(calls):
            call = dict(raw) if isinstance(raw, dict) else {}
            cid = call.get("id")
            if not isinstance(cid, str) or not cid.strip() or cid in event["tool_call_ids"]:
                cid = f"tc_{turn}_{i}"
                while cid in event["tool_call_ids"]:
                    cid += "_"
                call["id"] = cid
            event["tool_call_ids"].append(cid)
            assistant["tool_calls"].append(call)
        messages.append(assistant)
        for call in assistant["tool_calls"]:
            observation, entry = _dispatch_tool(call, work, lake, turn=turn, final=final,
                                                session=None if final else session)
            validation = _validate_delivery(work/"out", questions)
            entry["answer_validation"] = validation
            entry["prompt_digest"] = event["prompt_digest"]
            trace.append(entry)
            invalid = {k:v["error"] for k,v in validation.items() if v["status"] == "invalid"}
            if invalid:
                observation["content"] += "\nDelivery errors: " + json.dumps(invalid, ensure_ascii=False)
            messages.append(observation)
            if entry["isolation"] == "failed":
                return usage, turns, trace, validation
    return usage, turns, trace, validation


def _outcome(usage, trace, validation, max_turns):
    delivered = sum(v["status"] == "ok" for v in validation.values())
    if usage["failed_calls"]:
        return "model_failure"
    if any(t["isolation"] == "failed" for t in trace):
        return "isolation_failure"
    if any(v["status"] == "invalid" for v in validation.values()):
        return "invalid_delivery"
    if delivered == len(validation):
        return "delivered"
    if usage["calls"] == max_turns + 1:
        final_turn = [t for t in trace if t["turn"] == usage["calls"]]
        if any(t["execution_status"] != "ok" for t in final_turn):
            return "tool_failure"
        return "budget_exhausted"
    raise ValueError("Incomplete T2 controller outcome")


def _resolve_ontology(av, spec, dataset, unit, t1_dir):
    # The official resolver uses a process-global index. Keep its cache and
    # paths scoped to one resolution, even when several arms start together.
    with _RESOLVE_LOCK:
        previous = av.T1, av.GOLD, av._T1_INDEX
        try:
            av.T1, av.GOLD, av._T1_INDEX = t1_dir, FOLLOWUP / "OntologyBench-Data/gold-ontology", None
            return av.resolve_ontology_dir(spec, dataset, unit)
        finally:
            av.T1, av.GOLD, av._T1_INDEX = previous


def _solve_batch(
    dataset: str,
    unit: str,
    batch_qs: list[dict],
    ontology_spec: str,
    t1_dir: Path,
    run_dir: Path,
    endpoint_url: str,
    max_turns: int = 8,
    run_revision: str | None = None,
    *, mcp: bool = False,
) -> dict:
    if str(O) not in sys.path:
        sys.path.insert(0, str(O))
    import eob_t2.agent_view as av

    ans_dir = run_dir / "answers"
    if (not batch_qs or len({q["qid"] for q in batch_qs}) != len(batch_qs)
            or any(not q["qid"] or Path(q["qid"]).name != q["qid"] for q in batch_qs)):
        raise ValueError("Expected a nonempty batch with safe output names")
    SCRATCH_T2.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        work = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix=f"t2_{dataset}_{unit}_", dir=SCRATCH_T2)))
        t0 = perf_counter()
        (work / "out").mkdir(parents=True, exist_ok=True)
        unit_lake = LAKES / dataset / unit
        os.symlink(unit_lake, work / "lake")
        onto_src, onto_status = _resolve_ontology(av, ontology_spec, dataset, unit, t1_dir)
        onto_files: list[str] = []
        if onto_src is not None:
            onto_files = av.export_agent_view(onto_src, work / "ontology", unit)

        tasks_payload = [
            {"id": q["qid"], "question": q["question"], "answer_type": q["answer_type"]}
            for q in batch_qs
        ]
        (work / "tasks.json").write_text(json.dumps(tasks_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        combined_q_text = " ".join(q["question"] for q in batch_qs)

        session = None
        config = _controller_config(max_turns)
        tools = [_TOOL_RUN_PYTHON]
        if mcp and ontology_spec.startswith("pred:"):
            from .mcp_ontology import ontology_contract
            from .mcp_tools import connect
            from .revisions import mcp_sources
            if onto_status != "pred_ok":
                raise ValueError("MCP requires a valid predicted T1 agent view")
            private = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=SCRATCH_T2)))
            contract = private / "contract.json"
            save(contract, ontology_contract(work/"ontology", onto_files))
            session = stack.enter_context(connect(contract))
            tools.extend(session.functions)
            config["mcp"] = dict(**session.identity, names=sorted(session.names),
                                 revision=fingerprint(mcp_sources("ob_t2")))
            preview = (session.instructions + " Use these tools first for field names and physical bindings. "
                       "The same sanitized definitions are in ./ontology/. Verify inferred metrics on ./lake/.")
        else:
            preview = _ontology_preview(work / "ontology", onto_files, combined_q_text,
                                        max_chars=_ANSWER_PREVIEW_CHARS)
        user_prompt = (
            f"Dataset `{dataset}` | Lake unit `{unit}`\n"
            f"Files in `./lake/` include {_lake_overview(unit_lake)}\n\n"
            f"## Ontology context\n{preview}\n\n"
            f"## Questions (`./tasks.json`)\n{json.dumps(tasks_payload, ensure_ascii=False, indent=2)}"
        )
        messages = [dict(role="system", content=_SYSTEM_PROMPT), dict(role="user", content=user_prompt)]
        # Digest the entire sanitized view, including entries omitted from the
        # bounded prompt. No private source annotations enter the checkpoint.
        rec = dict(model=_MODEL, run_revision=run_revision, ontology_spec=ontology_spec,
                   ontology_status=onto_status,
                   question_uids=[f"{q['dataset']}/{q['unit']}/{q['qid']}" for q in batch_qs],
                   prompt_digest=fingerprint(messages, *tools),
                   ontology_digest=fingerprint({fn:_file_digest(work/"ontology"/fn) for fn in onto_files}),
                   controller_config=config)
        rec["checkpoint_fingerprint"] = _checkpoint_digest(rec)
        cached = _completed_batch(run_dir, batch_qs, ontology_spec, max_turns, rec["checkpoint_fingerprint"])
        if cached is not None:
            return cached

        from dabstep_eval.llm import ChatClient
        client = ChatClient(endpoint_url=endpoint_url, enable_thinking=False, timeout=_MODEL_TIMEOUT)
        usage, turns, trace, validation = _run_turns(client, messages, batch_qs, work, unit_lake, max_turns, session)
        outcome = _outcome(usage, trace, validation, max_turns)
        if ans_dir.is_symlink():
            raise ValueError("Unexpected T2 checkpoint directory link")
        if ans_dir.exists():
            shutil.rmtree(ans_dir)
        ans_dir.mkdir(parents=True)
        # Only valid files enter the official scoring directory. Keep invalid
        # delivery diagnostics in run.json so partial files cannot be scored.
        delivered = 0
        for qid, check in validation.items():
            if check["status"] != "ok":
                continue
            for suffix in ("json", "csv"):
                if suffix+"_sha256" in check:
                    file = work / "out" / f"{qid}.{suffix}"
                    shutil.copyfile(file, ans_dir/file.name, follow_symlinks=False)
                    if (ans_dir/file.name).is_symlink() or _file_digest(ans_dir/file.name) != check[suffix+"_sha256"]:
                        raise ValueError("Answer changed during delivery")
            delivered += 1
        status = "partial" if delivered else "no_output"
        if outcome == "delivered":
            status = "ok"
        elif outcome == "invalid_delivery" or delivered == len(batch_qs):
            status = "invalid"
        wall = round(perf_counter()-t0, 2)
        rec.update(config=f"wgreact-{_MODEL}__{ontology_spec}", method="wgreact", effort="high",
                   dataset=dataset, unit=unit, status=status, outcome=outcome, n_questions=len(batch_qs),
                   n_answer_files=delivered, answer_validation=validation, turns=turns, tool_calls=trace,
                   wall_s=wall, wall_seconds=wall, usage=usage,
                   # This controller enforces an execution sandbox. It has no
                   # official CLI transcript on which to run a post-hoc audit.
                   audit_clean=None, post_hoc_audit="not_run",
                   isolation=dict(landlock=sum(t["isolation"] == "landlock" for t in trace),
                                  failed=sum(t["isolation"] == "failed" for t in trace)),
                   usage_norm=_normalized_usage(usage))
        if session is not None:
            from .revisions import seal
            rec = seal(dict(rec, mcp=session.record()))
        save(run_dir / "run.json", rec)
        return rec


def main() -> None:
    if sys.prefix != str(BASE / ".venv") and PYTHON.is_file():
        os.execv(PYTHON, [str(PYTHON), "-B", "-m", "wg_experiments.runners.eval_27b_ob_t2", *sys.argv[1:]])
    if str(BASE) not in sys.path:
        sys.path.insert(0, str(BASE))
    dab_root = Path("/data/workspace/yanmy/decision_eval_20261208")
    if str(dab_root) not in sys.path:
        sys.path.insert(0, str(dab_root))

    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--mcp", action="store_true", help="use stdio tools for the predicted ontology arm")
    ap.add_argument(
        "--ontologies",
        nargs="+",
        default=["none", "pred:wg_27b_auto-qwen27b", "gold"],
    )
    ap.add_argument(
        "--t1-dir",
        type=Path,
        default=ROOT / "wg_experiments/results/v14_full_ob99/wg_27b_auto",
    )
    ap.add_argument("--max-batch-size", type=int, default=1)
    ap.add_argument("--max-turns", type=int, default=8)
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--base-url", default="auto")
    ap.add_argument("--runs-dir", type=Path, default=Path("/tmp/yanmy_wg_datasets/ob_t2_runs_v14_v2"))
    ap.add_argument("--out-dir", type=Path, default=ROOT / "wg_experiments/results/v14_full_ob_t2_311_v2")
    args = ap.parse_args()

    from witnessgraph.induction.client import endpoints
    route = endpoints(args.base_url)
    endpoint_url = route[0].rstrip("/") + "/chat/completions"

    questions = _load_blind_questions(smoke=args.smoke)
    by_unit: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for q in questions:
        by_unit[(q["dataset"], q["unit"])].append(q)

    jobs = []
    for (ds, unit), qs in sorted(by_unit.items()):
        qs.sort(key=lambda x: x["qid"])
        for off in range(0, len(qs), args.max_batch_size):
            batch = qs[off : off + args.max_batch_size]
            slug = f"{ds}-{unit}" + (f"__b{off // args.max_batch_size + 1:02d}" if len(qs) > args.max_batch_size else "")
            for onto in args.ontologies:
                arm_dir = f"wgreact-{_MODEL}__{onto.replace(':', '_')}"
                jobs.append((ds, unit, batch, onto, args.runs_dir / arm_dir / slug))

    print(f"OntologyBench T2: {len(questions)} questions -> {len(jobs)} unit-batches across {args.ontologies}", flush=True)
    args.runs_dir.mkdir(parents=True, exist_ok=True)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    done_cnt = 0
    mcp_records = []
    incomplete = defaultdict(int)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {
            pool.submit(_solve_batch, ds, unit, batch, onto, args.t1_dir, rdir, endpoint_url,
                        args.max_turns, mcp=args.mcp): (ds, unit, onto)
            for (ds, unit, batch, onto, rdir) in jobs
        }
        for fut in as_completed(futs):
            rec = fut.result()
            if "mcp" in rec:
                mcp_records.append({"mcp": rec["mcp"]})
            if rec["outcome"] in ("model_failure", "isolation_failure"):
                incomplete[rec["outcome"]] += 1
            done_cnt += 1
            if done_cnt % 25 == 0 or done_cnt == len(jobs):
                print(f"[T2] completed {done_cnt}/{len(jobs)} jobs (last: {rec['ontology_spec']} {rec['dataset']}/{rec['unit']} -> {rec['n_answer_files']}/{rec['n_questions']})", flush=True)

    if incomplete:
        raise ValueError(f"Retry incomplete T2 batches before scoring: {dict(incomplete)}")
    py = str(AGENT_PY if AGENT_PY.is_file() else PYTHON)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(O)
    subprocess.run(
        [py, "-B", "-m", "eob_t2.evaluate", "--runs-dir", str(args.runs_dir), "--questions", str(T2_GOLD_QUESTIONS)],
        env=env,
        check=True,
    )
    off_proc = subprocess.run(
        [py, "-B", str(O / "scripts/score_t2_official.py"), "--eval-jsonl", str(args.runs_dir / "eval.jsonl"), "--baseline", "none"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    shutil.copy2(args.runs_dir / "eval.jsonl", args.out_dir / "eval.jsonl")
    shutil.copy2(args.runs_dir / "summary.md", args.out_dir / "summary.md")
    (args.out_dir / "official_paired_report.txt").write_text(off_proc.stdout, encoding="utf-8")
    if args.mcp:
        from .mcp_tools import statistics
    save(
        args.out_dir / "summary.json",
        {
            "n_questions": len(questions),
            **({"mcp": statistics(mcp_records)} if args.mcp else {}),
            "model": _MODEL,
            "ontologies": args.ontologies,
            "t1_dir": str(args.t1_dir),
            "summary_md": (args.runs_dir / "summary.md").read_text(encoding="utf-8"),
            "official_paired_report": off_proc.stdout,
        },
    )
    print(off_proc.stdout)


if __name__ == "__main__":
    main()
