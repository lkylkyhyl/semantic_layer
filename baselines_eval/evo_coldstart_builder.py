"""Official-protocol Cold-Start EvoOntology Builder (Qwen3.8-27B, zero-leakage).

Strictly implements EvoOntology's official `rolling_trajectory` cold-start specification
(`SKILL.md` + `workload-experience.md` + `ontology-schema.md`):
- Zero access to any real benchmark questions, answers, or gold ontologies.
- Stage 1 (Cold-Start Workload Synthesis, limit=12): inspects read-only files/schemas/sample rows
  in `./lake` and synthesizes up to 12 evidence-backed analytical/structural questions.
- Stage 2 (Workload-Guided Data Probing): probes candidate tables, primary/composite keys,
  join inclusion overlaps, value distributions, filters, units, codes, hierarchies, and formulas.
- Stage 3 (5-File Commitment + Official Validation): writes `evidence.json`, `terms.json`,
  `mappings.json`, `relations.json`, `constraints.json` into `versions/ontology_v0/` and validates
  with `evoontology.validate.validate()`.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

from .common import (
    BuildDeadlineExceeded,
    DEFAULT_LB_BASE_URL,
    DEFAULT_MODEL,
    Qwen27BChatClient,
    ReadOnlyLakeSandbox,
    assert_clean_builder_workspace,
    atomic_json,
    fresh_attempt,
    require_lb,
)

PARTS = ("evidence", "terms", "mappings", "relations", "constraints")


class IncompleteWorkload(RuntimeError):
    """The model exhausted the exploration turns without the required evidence."""


def build_evo_unit(lake_dir: Path, out_root: Path, **options: Any) -> dict[str, Any]:
    """Keep genuine budget failures in Burr and OB denominators across restarts."""
    started = time.monotonic()
    try:
        return build_evo_coldstart(lake_dir, out_root, **options)
    except (BuildDeadlineExceeded, IncompleteWorkload) as exc:
        progress = out_root / "progress.json"
        last = json.loads(progress.read_text(encoding="utf-8")) if progress.is_file() else {}
        meta = {
            "unit": options["unit_name"],
            "validated_final": False,
            "status": "timeout" if isinstance(exc, BuildDeadlineExceeded) else "invalid",
            "detail": str(exc),
            "elapsed_seconds": round(time.monotonic() - started, 2),
            "synthetic_questions": last.get("synthetic_questions", 0),
            "usage": last.get("usage", {}),
            "usage_partial": True,
        }
        atomic_json(out_root / "build_meta.json", meta)
        return meta


def _import_evo_validate(evo_repo_root: Path):
    if str(evo_repo_root) not in sys.path:
        sys.path.insert(0, str(evo_repo_root))
    from evoontology.validate import validate  # type: ignore[import-not-found]

    return validate


_TOOL_LIST_FILES = {
    "type": "function",
    "function": {
        "name": "list_files",
        "description": "List the next 100 lake files and sizes, starting at zero-based offset.",
        "parameters": {"type": "object", "properties": {"offset": {"type": "integer"}}, "required": []},
    },
}

_TOOL_READ_FILE = {
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "Read a slice of lines (up to 300 lines) from a text/SQL/JSON/CSV/Markdown file in `./lake`.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative path under `./lake`."},
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
            },
            "required": ["path"],
        },
    },
}

_TOOL_RUN_PYTHON = {
    "type": "function",
    "function": {
        "name": "run_python",
        "description": (
            "Run a read-only Python 3 script (pandas, duckdb, pyarrow, openpyxl, json available) "
            "to profile files in `./lake`, check key uniqueness, join key overlaps, value distributions, "
            "hierarchies, units, sentinels, and formulas."
        ),
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string"}},
            "required": ["code"],
        },
    },
}

_TOOL_SAVE_WORKLOAD = {
    "type": "function",
    "function": {
        "name": "save_synthetic_workload",
        "description": (
            "Persist up to 12 evidence-grounded synthetic analytical/structural questions "
            "(EvoOntology rolling_trajectory cold-start mode, limit=12)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "questions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "question": {"type": "string"},
                            "topics": {"type": "array", "items": {"type": "string"}},
                            "source_ref": {"type": "string"},
                        },
                        "required": ["id", "question"],
                    },
                }
            },
            "required": ["questions"],
        },
    },
}

_TOOL_SAVE_PART = {
    "type": "function",
    "function": {
        "name": "save_ontology_part",
        "description": (
            "Save one of the 5 EvoOntology JSON files (`evidence`, `terms`, `mappings`, `relations`, "
            "or `constraints`) to `versions/ontology_v0/<kind>.json`."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["evidence", "terms", "mappings", "relations", "constraints"],
                },
                "records": {"type": "array", "items": {"type": "object"}},
                "mode": {"type": "string", "enum": ["upsert", "replace"],
                         "description": "Default upsert merges by id. Use replace only for a complete rewrite."},
            },
            "required": ["kind", "records"],
        },
    },
}

_TOOL_VALIDATE = {
    "type": "function",
    "function": {
        "name": "validate_ontology",
        "description": "Run official `evoontology.validate.validate()` on `versions/ontology_v0`.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}

_VALID_REL_TYPES = {"association", "hierarchy", "composition", "equivalence", "derivation"}

_SCHEMA_GUIDE = """\
EvoOntology Content Layer v1 Schema (5 JSON list files in versions/ontology_v0/):
1. evidence.json:
   [{"id": "ev_1", "source": "<file or table>", "query": "<inspection script/query>",
     "result": "<observed reproducible summary>", "validation_method": "python_probe|schema_inspection|doc_quote"}]
2. terms.json:
   [{"id": "t_order", "name": "Order", "type": "entity|concept|metric|dimension|category",
     "definition": "...", "scope": "...", "aliases": [...], "evidence": ["ev_1"]}]
   - For domain entities/classes set type="entity".
   - For derived/aggregated metrics set type="metric" and include formula/aggregation in definition.
   - For attributes/value concepts set type="dimension" or "category" or "concept".
3. mappings.json:
   [{"id": "m_order_id", "term_id": "t_order", "database_source": "<source>",
     "table": "<exact table or relative file stem>", "column": "<exact physical column name>",
     "grain": "<primary key column(s), comma-separated if composite>",
     "semantic_filter": "<optional SQL-style filter condition if subset/conditional>",
     "aggregation_semantics": "<optional aggregation meaning / expression for metrics>",
     "validation": {"description": "...", "evidence": ["ev_1"], "confidence": "high|medium|low"}}]
   - IMPORTANT: Record exact physical table and column names verified from `./lake`!
   - For every entity table, map its identifying primary-key column(s) in `grain` and map its key attributes.
4. relations.json:
   [{"id": "r_1", "source": "<source term_id>", "relation_type": "association|hierarchy|composition|equivalence|derivation",
     "target": "<target term_id>",
     "connection_condition": "<exact physical join e.g. orders.customer_id = customers.id, or empty for hierarchy>",
     "description": "...", "evidence": ["ev_1"]}]
   - Use relation_type="hierarchy" when source extends/is-a target (subclass -> superclass).
   - Use relation_type="association" or "composition" with exact `tableA.colA = tableB.colB` in `connection_condition` for joins/FKs.
   - Use relation_type="derivation" for derived metrics referencing source terms.
5. constraints.json:
   [{"id": "c_1", "target": "<term_id or mapping_id>", "constraint_type": "domain_rule|value_range|wildcard|sentinel|unit|cardinality",
     "trigger_keywords": ["..."], "severity": "warn|block|info", "scope": "<table.column or concept>",
     "description": "<exact verified rule / SQL predicate / sentinel / unit>", "evidence": ["ev_1"]}]

ALL cross-references MUST resolve:
- Every evidence id referenced in terms/mappings/relations/constraints MUST exist in evidence.json.
- Every mapping.term_id MUST exist in terms.json.
- Every relation.source and relation.target MUST exist in terms.json.
- Every constraint.target MUST exist in terms.json or mappings.json.
- Every record MUST have a unique non-empty string `id`.
"""


def _init_store(out_root: Path) -> Path:
    out_root.mkdir(parents=True, exist_ok=True)
    vdir = out_root / "versions" / "ontology_v0"
    vdir.mkdir(parents=True, exist_ok=True)
    (out_root / "active.json").write_text(
        json.dumps({"active_version": "ontology_v0"}, indent=2), encoding="utf-8"
    )
    for fn in ("evidence.json", "terms.json", "mappings.json", "relations.json", "constraints.json"):
        p = vdir / fn
        if not p.exists():
            p.write_text("[]\n", encoding="utf-8")
    return vdir


def _normalize_records(kind: str, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Light structural sanitization (unique string IDs, valid relation_type) without inventing semantics."""
    seen: set[str] = set()
    cleaned: list[dict[str, Any]] = []
    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            continue
        item = dict(rec)
        rid = str(item.get("id") or f"{kind[:2]}_{idx+1}").strip()
        if rid in seen:
            suffix = 2
            while f"{rid}_{suffix}" in seen:
                suffix += 1
            rid = f"{rid}_{suffix}"
        seen.add(rid)
        item["id"] = rid
        if kind == "relations":
            rt = str(item.get("relation_type") or "association").strip().lower()
            if rt not in _VALID_REL_TYPES:
                rt = "association"
            item["relation_type"] = rt
        cleaned.append(item)
    return cleaned


def _repair_dangling_refs_fallback(vdir: Path) -> dict[str, Any]:
    """Deterministic last-resort reference cleanup ONLY if agent ran out of commit turns with dangling IDs.

    Removes unresolved refs rather than inventing fake records; logs exact drops for audit transparency.
    """
    drops: list[str] = []
    data: dict[str, list[dict[str, Any]]] = {}
    for kind in ("evidence", "terms", "mappings", "relations", "constraints"):
        p = vdir / f"{kind}.json"
        try:
            loaded = json.loads(p.read_text(encoding="utf-8"))
            data[kind] = _normalize_records(kind, loaded if isinstance(loaded, list) else [])
        except Exception:
            data[kind] = []

    ev_ids = {r["id"] for r in data["evidence"]}
    term_ids = {r["id"] for r in data["terms"]}

    def _filter_ev(val: Any) -> Any:
        if isinstance(val, list):
            kept = [x for x in val if str(x) in ev_ids]
            if len(kept) != len(val):
                drops.append(f"dropped_ev_refs:{len(val)-len(kept)}")
            return kept
        if isinstance(val, dict):
            out = dict(val)
            for k in ("source_refs", "evidence"):
                if isinstance(out.get(k), list):
                    out[k] = [x for x in out[k] if str(x) in ev_ids]
            return out
        return val

    for t in data["terms"]:
        if "evidence" in t:
            t["evidence"] = _filter_ev(t["evidence"])

    valid_mappings: list[dict[str, Any]] = []
    for m in data["mappings"]:
        if m.get("term_id") and m["term_id"] not in term_ids:
            drops.append(f"dropped_mapping:{m['id']}(missing_term:{m.get('term_id')})")
            continue
        if "evidence" in m:
            m["evidence"] = _filter_ev(m["evidence"])
        if "evidence_refs" in m:
            m["evidence_refs"] = _filter_ev(m["evidence_refs"])
        if isinstance(m.get("validation"), dict):
            m["validation"] = _filter_ev(m["validation"])
        valid_mappings.append(m)
    data["mappings"] = valid_mappings
    map_ids = {r["id"] for r in data["mappings"]}

    valid_rels: list[dict[str, Any]] = []
    for r in data["relations"]:
        if (r.get("source") and r["source"] not in term_ids) or (r.get("target") and r["target"] not in term_ids):
            drops.append(f"dropped_relation:{r['id']}")
            continue
        if "evidence" in r:
            r["evidence"] = _filter_ev(r["evidence"])
        valid_rels.append(r)
    data["relations"] = valid_rels

    valid_cons: list[dict[str, Any]] = []
    for c in data["constraints"]:
        tgt = c.get("target")
        if tgt and tgt not in term_ids and tgt not in map_ids:
            drops.append(f"dropped_constraint:{c['id']}")
            continue
        if "evidence" in c:
            c["evidence"] = _filter_ev(c["evidence"])
        valid_cons.append(c)
    data["constraints"] = valid_cons

    for kind, recs in data.items():
        (vdir / f"{kind}.json").write_text(json.dumps(recs, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"repaired": bool(drops), "drops": drops}


def _schema_catalog(lake: Path) -> tuple[str, int]:
    """Compact lossless table/column/PK/FK index from the same public DDL all arms see."""
    from .converters import parse_sql_ddl
    path = lake / "schema.sql"
    if not path.is_file():
        return "", 0
    tables = parse_sql_ddl(path.read_text(encoding="utf-8"))
    lines = []
    for table in tables.values():
        fks = ["+".join(fk["cols"]) + "->" + fk["ref_table"] + "." + "+".join(fk["ref_cols"])
               for fk in table.foreign_keys]
        lines.append(f"{table.name}({','.join(c for c, _ in table.columns)}) PK={','.join(table.primary_key)} FK={';'.join(fks)}")
    return "\n".join(lines), len(tables)


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit//2] + "\n...[truncated]...\n" + text[-limit//2:]


def _bound_history(messages: list[dict[str, Any]], limit: int = 42000) -> None:
    """Compress old observations/arguments without orphaning tool replies or dropping the dossier."""
    size = 0
    for msg in reversed(messages[2:]):
        size += len(json.dumps(msg, ensure_ascii=False))
        if size <= limit:
            continue
        msg["content"] = _clip(str(msg.get("content") or ""), 300)
        for call in msg.get("tool_calls", []):
            fn = call["function"]
            if len(str(fn.get("arguments", ""))) > 600:
                fn["arguments"] = json.dumps({"note": "Earlier arguments omitted. See tool result."})


def _arguments(tc: dict[str, Any]) -> dict[str, Any]:
    raw = tc["function"].get("arguments") or "{}"
    if isinstance(raw, dict):
        return raw
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def build_evo_coldstart(
    lake_dir: Path,
    out_root: Path,
    *,
    unit_name: str,
    evo_repo_root: Path,
    base_url: str = DEFAULT_LB_BASE_URL,
    model: str = DEFAULT_MODEL,
    python_bin: str | None = None,
    explore_turns: int = 10,
    commit_turns: int = 10,
    workload_limit: int = 12,
    timeout_per_call: float = 480.0,
    wall_timeout: int = 2700,
) -> dict[str, Any]:
    """Run cold-start synthetic-workload EvoOntology construction on any masked read-only lake."""
    t0 = time.time()
    require_lb(base_url, model)
    if not 1 <= workload_limit <= 12:
        raise ValueError("Expected a synthetic workload limit of 1..12")
    assert_clean_builder_workspace(lake_dir)
    lake_dir = Path(lake_dir).resolve()
    fresh_attempt(out_root)
    out_root = Path(out_root).resolve()

    validate_fn = _import_evo_validate(evo_repo_root)
    sandbox = ReadOnlyLakeSandbox(lake_dir, python_bin=python_bin)
    client = Qwen27BChatClient(base_url=base_url, model=model, enable_thinking=False, timeout=timeout_per_call)
    client.deadline = time.monotonic() + wall_timeout
    vdir = _init_store(out_root)

    catalog, table_count = _schema_catalog(lake_dir)
    files = sandbox.list_files(max_files=100)
    if table_count >= 30 or len(files) >= 30:
        explore_turns = max(explore_turns, 14)
        commit_turns = max(commit_turns, 24)
    else:
        commit_turns = max(commit_turns, 12)
    files_listing = "\n".join(f"- {f['path']} ({f['size_bytes']} B)" for f in files)

    synthetic_workload: list[dict[str, Any]] = []
    saved_kinds: set[str] = set()
    trace: list[dict[str, Any]] = []

    def _run_tool(name: str, args: dict[str, Any], *, allowed: set[str] | None = None) -> str:
        if allowed is not None and name not in allowed:
            missing = sorted({"evidence", "terms", "mappings", "relations", "constraints"} - saved_kinds)
            return json.dumps(
                {
                    "error": "TOOL_DISABLED_IN_THIS_STAGE",
                    "disallowed_tool": name,
                    "allowed_tools": sorted(allowed),
                    "missing_ontology_parts": missing,
                    "instruction": (
                        "Stage 1 exploration is CLOSED. Do NOT call run_python/read_file/list_files. "
                        f"Call `save_ontology_part` immediately for each missing part: {missing}, "
                        "then call `validate_ontology`."
                    ),
                },
                ensure_ascii=False,
            )
        try:
            if name == "list_files":
                return json.dumps(sandbox.list_files(max_files=100, offset=int(args.get("offset", 0))), ensure_ascii=False)
            if name == "read_file":
                return sandbox.read_file(
                    str(args.get("path", "")),
                    int(args.get("start_line", 1) or 1),
                    int(args.get("end_line", 200) or 200),
                )
            if name == "run_python":
                return json.dumps(sandbox.run_python(str(args.get("code", ""))), ensure_ascii=False)
            if name == "save_synthetic_workload":
                if not inspected:
                    return json.dumps({"ok": False, "error": "Inspect the lake before proposing questions"})
                qs = args.get("questions") or []
                if not isinstance(qs, list):
                    return json.dumps({"ok": False, "error": "questions must be a list"})
                valid = []
                for idx, q in enumerate(qs, 1):
                    if len(valid) >= workload_limit:
                        break
                    if isinstance(q, dict) and isinstance(q.get("question"), str) and q["question"].strip():
                        valid.append(
                            {
                                "id": str(q.get("id") or f"syn_q{idx}"),
                                "question": str(q["question"]).strip(),
                                "topics": list(q.get("topics") or []),
                                "source_ref": str(q.get("source_ref") or ""),
                                "provenance": "synthetic",
                            }
                        )
                if not valid:
                    return json.dumps({"ok": False, "error": "At least one non-empty question is required"})
                synthetic_workload[:] = valid
                atomic_json(out_root / "synthetic_workload.json", synthetic_workload)
                return json.dumps({"ok": True, "saved_questions": len(synthetic_workload)})
            if name == "save_ontology_part":
                kind = str(args.get("kind", "")).strip()
                if kind not in ("evidence", "terms", "mappings", "relations", "constraints"):
                    return json.dumps({"ok": False, "error": f"Unknown kind: {kind!r}"})
                recs = args.get("records")
                if not isinstance(recs, list):
                    return json.dumps({"ok": False, "error": "records must be a JSON list"})
                norm = _normalize_records(kind, recs)
                path = vdir / f"{kind}.json"
                if kind in saved_kinds and args.get("mode") != "replace":
                    merged = {r["id"]: r for r in json.loads(path.read_text())}
                    merged.update({r["id"]: r for r in norm})
                    norm = list(merged.values())
                atomic_json(path, norm)
                saved_kinds.add(kind)
                return json.dumps({"ok": True, "kind": kind, "count": len(norm),
                                   "missing": sorted(set(PARTS)-saved_kinds), "ids": [r["id"] for r in norm][:150]})
            if name == "validate_ontology":
                rep = validate_fn(out_root, version="ontology_v0")
                return json.dumps(rep, ensure_ascii=False)
            return json.dumps({"error": f"Unknown tool {name!r}"})
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"error": f"{type(exc).__name__}: {exc}"})

    # Stage 1: Cold-start synthetic workload synthesis + data-environment probing
    sys_prompt = (
        "You are the official EvoOntology Builder Agent running in cold-start `rolling_trajectory` mode.\n"
        f"Target data unit: `{unit_name}`.\n"
        "You have ONLY read-only access to raw files under `./lake`. There are NO external benchmark questions.\n"
        "Follow EvoOntology's two-step cold-start protocol:\n"
        f"1. Inspect files, schemas, SQL DDLs (if any), docs, and sample rows using `read_file`/`run_python`, "
        f"then call `save_synthetic_workload` with up to {workload_limit} diverse, evidence-grounded analytical & "
        "structural questions covering entities, grains/primary keys, cross-table joins, derived metrics, "
        "hierarchies, conditional/filter semantics, units, coded values, and domain constraints.\n"
        "2. Probe the data in `./lake` via Python/DuckDB to verify every table's grain/primary keys, "
        "exact join column overlaps and cardinalities, value distributions, null/wildcard/sentinel meanings, "
        "hierarchies, and formulas. Record only reproducible observations.\n\n"
        f"Files in `./lake`:\n{files_listing}\n\n"
        f"Physical index from schema.sql (when available):\n{catalog}\n\n"
        f"{_SCHEMA_GUIDE}"
    )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys_prompt},
        {
            "role": "user",
            "content": (
                "Stage 1 (Cold-Start Workload Synthesis & Evidence Probing): "
                "Inspect the files in `./lake`, call `save_synthetic_workload` with up to "
                f"{workload_limit} evidence-grounded questions, and run Python probes to verify "
                "tables, columns, primary keys/grains, cross-table joins, hierarchies, filters, "
                "metrics, and domain constraints. When done probing, reply `STAGE1_READY`."
            ),
        },
    ]

    stage1_allowed = {"list_files", "read_file", "run_python", "save_synthetic_workload"}
    stage1_tools = [_TOOL_LIST_FILES, _TOOL_READ_FILE, _TOOL_RUN_PYTHON, _TOOL_SAVE_WORKLOAD]
    inspected = False
    for turn in range(1, explore_turns + 3):
        if turn > explore_turns and inspected and synthetic_workload:
            break
        force = inspected and not synthetic_workload and turn >= max(3, explore_turns // 2)
        if force:
            messages.append({"role": "user", "content": "Save the synthetic workload now using the evidence above, before more probes."})
        _bound_history(messages)
        resp = client.complete(messages, tools=[_TOOL_SAVE_WORKLOAD] if force else stage1_tools,
                               max_tokens=4096, temperature=0.0)
        msg_entry: dict[str, Any] = {"role": "assistant", "content": resp["content"]}
        if resp["tool_calls"]:
            msg_entry["tool_calls"] = resp["tool_calls"]
        messages.append(msg_entry)
        trace.append({"stage": 1, "turn": turn, "tool_calls": [tc["function"]["name"] for tc in resp["tool_calls"]]})
        if not resp["tool_calls"]:
            if synthetic_workload and inspected:
                break
            messages.append({"role": "user", "content": "Inspect lake evidence and save non-empty synthetic questions first."})
            continue
        for tc in resp["tool_calls"]:
            fname = tc["function"]["name"]
            fargs = _arguments(tc)
            out = _run_tool(fname, fargs, allowed=stage1_allowed)
            if (fname == "read_file" and out.startswith("# ")) or (fname == "run_python" and json.loads(out).get("returncode") == 0):
                inspected = True
            messages.append({"role": "tool", "tool_call_id": tc["id"], "name": fname, "content": out})
        atomic_json(out_root/"progress.json", {"stage": 1, "turn": turn, "inspected": inspected,
                    "synthetic_questions": len(synthetic_workload), "usage": client.usage.to_dict()})

    if not synthetic_workload or not inspected:
        atomic_json(out_root/"incomplete.json", {"trace": trace, "inspected": inspected, "questions": len(synthetic_workload)})
        raise IncompleteWorkload("Cold-start requires observed data and a non-empty synthetic workload")
    # Stage 2: Incremental 5-file commit + official validate_ontology loop
    # Summarize Stage 1 observations into a clean user message without prior run_python tool_calls
    # so 27B never in-context-imitates Stage-1 exploration tool calls during commitment.
    stage1_notes: list[str] = []
    for m in messages[2:]:
        role = m.get("role")
        if role == "assistant" and (m.get("content") or "").strip():
            stage1_notes.append(f"[Analyst Note] {str(m['content']).strip()[:2500]}")
        elif role == "tool":
            tname = m.get("name", "tool")
            tcontent = str(m.get("content") or "").strip()
            stage1_notes.append(f"[Observation from {tname}] {_clip(tcontent, 4500)}")
    per_note = max(256, 32000 // max(1, len(stage1_notes)))
    dossier = "\n\n".join(_clip(note, per_note) for note in stage1_notes)
    workload = json.dumps(synthetic_workload, ensure_ascii=False)

    stage2_messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys_prompt},
        {
            "role": "user",
            "content": (
                "Stage 1 exploration is COMPLETE. Below is your verified evidence dossier from `./lake`:\n\n"
                f"Synthetic workload:\n{workload}\n\n{dossier}\n\n"
                "---\n"
                "Stage 2 (Evidence-Grounded Commitment & Validation): "
                "ONLY `save_ontology_part` and `validate_ontology` are available now.\n"
                "Write compact batches of up to 20 records per tool call. Upsert by ID across calls. "
                "Finish each file before the next. Empty arrays are allowed for relations/constraints if unsupported. "
                "Use mode=replace only for a whole-file rewrite. Save each file explicitly, even if empty.\n"
                "Commit ALL FIVE EvoOntology JSON files using `save_ontology_part` in order: "
                "1) `evidence`, 2) `terms`, 3) `mappings`, 4) `relations`, 5) `constraints`.\n"
                "Make sure EVERY table/entity (`type='entity'`), key/grain, physical column mapping, cross-table join "
                "(with exact `tableA.colA = tableB.colB` in `connection_condition`), hierarchy (`relation_type='hierarchy'`), "
                "derived metric, and verified domain constraint/sentinel/unit is captured faithfully.\n"
                "After saving all 5 files, call `validate_ontology` and fix every reported error until `passed: true`."
            ),
        },
    ]

    stage2_allowed = {"save_ontology_part", "validate_ontology"}
    stage2_tools = [_TOOL_SAVE_PART, _TOOL_VALIDATE]
    validated_by_agent = False
    for turn in range(1, commit_turns + 1):
        _bound_history(stage2_messages, 28000)
        resp = client.complete(stage2_messages, tools=stage2_tools, max_tokens=8192, temperature=0.0)
        msg_entry = {"role": "assistant", "content": resp["content"]}
        if resp["tool_calls"]:
            msg_entry["tool_calls"] = resp["tool_calls"]
        stage2_messages.append(msg_entry)
        trace.append({"stage": 2, "turn": turn, "finish": resp.get("finish_reason"),
                      "tool_calls": [tc["function"]["name"] for tc in resp["tool_calls"]]})
        if resp.get("finish_reason") == "length":
            stage2_messages.pop()
            stage2_messages.append({"role": "user", "content": "Last call truncated and discarded. Retry with batches of at most 8 records."})
            continue
        if not resp["tool_calls"]:
            if len(saved_kinds) == 5:
                rep = validate_fn(out_root, version="ontology_v0")
                if rep.get("passed"):
                    validated_by_agent = True
                    break
                stage2_messages.append(
                    {
                        "role": "user",
                        "content": f"`validate_ontology` failed with errors: {json.dumps(rep['errors'][:15])}. Fix and re-save.",
                    }
                )
            else:
                missing = sorted({"evidence", "terms", "mappings", "relations", "constraints"} - saved_kinds)
                stage2_messages.append(
                    {
                        "role": "user",
                        "content": f"Missing ontology parts: {missing}. Call `save_ontology_part` for each missing part, then `validate_ontology`.",
                    }
                )
            continue
        for tc in resp["tool_calls"]:
            fname = tc["function"]["name"]
            fargs = _arguments(tc)
            if fname == "save_ontology_part":
                validated_by_agent = False
            out = _run_tool(fname, fargs, allowed=stage2_allowed)
            stage2_messages.append({"role": "tool", "tool_call_id": tc["id"], "name": fname, "content": out})
            if fname == "validate_ontology":
                try:
                    if len(saved_kinds) == 5 and json.loads(out).get("passed"):
                        validated_by_agent = True
                except Exception:
                    pass
        atomic_json(out_root/"progress.json", {"stage": 2, "turn": turn, "saved_kinds": sorted(saved_kinds),
                    "synthetic_questions": len(synthetic_workload), "usage": client.usage.to_dict()})
        if validated_by_agent and len(saved_kinds) == 5:
            break

    pre_repair_val = validate_fn(out_root, version="ontology_v0")
    repair_info: dict[str, Any] = {"repaired": False, "drops": []}
    if not pre_repair_val.get("passed"):
        repair_info = _repair_dangling_refs_fallback(vdir)
    final_val = validate_fn(out_root, version="ontology_v0")

    counts = {}
    for kind in ("evidence", "terms", "mappings", "relations", "constraints"):
        try:
            counts[kind] = len(json.loads((vdir / f"{kind}.json").read_text(encoding="utf-8")))
        except Exception:
            counts[kind] = 0

    non_empty = all(counts[k] > 0 for k in ("evidence", "terms", "mappings")) and set(PARTS) == saved_kinds
    meta = {
        "unit": unit_name,
        "mode": "rolling_trajectory_coldstart",
        "workload_limit": workload_limit,
        "synthetic_questions": len(synthetic_workload),
        "catalog_tables": table_count,
        "catalog_chars": len(catalog),
        "dossier_chars": len(dossier),
        "explore_turns": explore_turns, "commit_turns": commit_turns,
        "model": model,
        "saved_kinds": sorted(saved_kinds),
        "counts": counts,
        "validated_pre_repair": bool(pre_repair_val.get("passed")) and non_empty,
        "repair_info": repair_info,
        "validated_final": bool(final_val.get("passed")) and non_empty,
        "validation_errors": final_val.get("errors", []) + ([] if non_empty else ["Missing parts or empty evidence, terms or mappings"]),
        "usage": client.usage.to_dict(),
        "elapsed_seconds": round(time.time() - t0, 2),
        "trace": trace,
    }
    atomic_json(out_root / "build_meta.json", meta)
    return meta
