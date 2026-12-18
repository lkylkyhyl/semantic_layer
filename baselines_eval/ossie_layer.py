"""Symmetric 2-step `catalog_only` semantic layer adapter for Apache Ossie + EOB YAML bundles.

Matches the exact `manifest()` / `execute("browse_semantics", ...)` / `execute("resolve_semantics", ...)`
interface used by `EvoOntology`, `RIGOROntologyLayer`, and `AutoSchemaKGLayer` in `dabstep_eval`,
ensuring completely apples-to-apples downstream evaluation on DABstep across all 3 baselines.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

_DEFAULT_BROWSE_LIMIT = 6
_MAX_BROWSE_LIMIT = 6
_MAX_MENTIONS_PER_CALL = 5

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "between", "by", "for",
    "from", "how", "i", "in", "is", "many", "of", "on", "or", "per",
    "that", "the", "to", "was", "were", "what", "when", "where", "which",
    "who", "with",
}


def _tokens(text: str) -> set[str]:
    """Preserve single-letter domain codes (A-G, F, R) and digits while dropping stopwords."""
    out: set[str] = set()
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(text))
    spaced = spaced.replace("_", " ").replace("-", " ").replace(".", " ")
    for raw in re.findall(r"[A-Za-z0-9]+", spaced):
        if len(raw) == 1:
            if raw.isdigit() or raw.isupper() or raw.lower() not in _STOPWORDS:
                out.add(raw.lower())
            continue
        tok = raw.lower()
        if tok in _STOPWORDS:
            continue
        if len(tok) > 4 and tok.endswith("ies"):
            tok = tok[:-3] + "y"
        elif len(tok) > 3 and tok.endswith("s") and not tok.endswith(("ss", "us", "is")):
            tok = tok[:-1]
        out.add(tok)
    return out


def _extract_eob_blocks(obj: Any) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    if isinstance(obj, dict):
        for ext in obj.get("custom_extensions") or []:
            if isinstance(ext, dict) and ext.get("vendor_name") == "EOB":
                raw = ext.get("data")
                if isinstance(raw, str):
                    try:
                        parsed = json.loads(raw)
                        if isinstance(parsed, dict):
                            blocks.append(parsed)
                    except json.JSONDecodeError:
                        pass
                elif isinstance(raw, dict):
                    blocks.append(raw)
    return blocks


def _strip_internal_annotations(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strip internal provenance/confidence/review notes symmetrically with OB agent_view sanitization."""
    cleaned: list[dict[str, Any]] = []
    for blk in blocks:
        sub = _public(blk)
        if sub:
            cleaned.append(sub)
    return cleaned


def _public(value: Any) -> Any:
    if isinstance(value, list):
        return [_public(v) for v in value]
    if isinstance(value, dict):
        return {k: _public(v) for k, v in value.items()
                if k not in {"provenance", "confidence", "review_status", "review_notes", "custom_extensions"}}
    return value


class OssieSemanticLayer:
    """Read-only 2-step semantic layer wrapper over an Ossie+EOB 3-file YAML bundle."""

    def __init__(self, eob_dir: Path, prefix: str, *, catalog_only: bool = True) -> None:
        self.eob_dir = Path(eob_dir)
        self.prefix = prefix
        self.catalog_only = catalog_only
        self.version = "ossie_eob_v1"

        self.sm = self._load_yaml(self.eob_dir / f"{prefix}.semantic_model.yaml")
        self.ont = self._load_yaml(self.eob_dir / f"{prefix}.ontology.yaml")
        self.mp = self._load_yaml(self.eob_dir / f"{prefix}.mapping.yaml")

        self.items: dict[str, dict[str, Any]] = {}
        self.by_name: dict[str, list[str]] = {}
        self._index_bundle()

    @staticmethod
    def _load_yaml(path: Path) -> dict[str, Any]:
        if not path.is_file():
            raise ValueError(f"Incomplete Ossie bundle: {path.name}")
        data = yaml.safe_load(path.read_text(encoding="utf-8", errors="replace"))
        if not isinstance(data, dict):
            raise ValueError(f"Invalid Ossie component: {path.name}")
        return json.loads(json.dumps(data, default=str))

    def _add_item(self, item_id: str, kind: str, name: str, summary: str, detail: dict[str, Any], search_blob: str) -> None:
        if item_id in self.items:
            item_id = f"{item_id}:{len(self.items)}"
        self.items[item_id] = {
            "id": item_id,
            "kind": kind,
            "name": name,
            "summary": summary[:280],
            "detail": _public(detail),
            "tokens": _tokens(f"{item_id} {name} {summary} {search_blob}"),
        }
        self.by_name.setdefault(name.lower(), []).append(item_id)

    def _index_bundle(self) -> None:
        # 1. Semantic Model datasets (mapping kind="mapping" & "term")
        for ds in self.sm.get("datasets") or []:
            if not isinstance(ds, dict) or not ds.get("name"):
                continue
            ds_name = str(ds["name"])
            eob = _strip_internal_annotations(_extract_eob_blocks(ds))
            fields_info = []
            field_names = []
            for fld in ds.get("fields") or []:
                if not isinstance(fld, dict) or not fld.get("name"):
                    continue
                fname = str(fld["name"])
                field_names.append(fname)
                feob = _strip_internal_annotations(_extract_eob_blocks(fld))
                frec = {
                    "name": fname,
                    "datatype": fld.get("datatype"),
                    "description": fld.get("description") or "",
                    "ai_context": fld.get("ai_context") or "",
                    "expression": fld.get("expression"),
                }
                if feob:
                    frec["eob"] = feob
                fields_info.append(frec)
                # Also index high-semantics fields individually
                if fname:
                    self._add_item(
                        item_id=f"field:{ds_name}.{fname}",
                        kind="mapping",
                        name=f"{ds_name}.{fname}",
                        summary=f"Column {ds_name}.{fname} ({frec['datatype']}): {frec['description'] or frec['ai_context']}",
                        detail={"dataset": ds_name, **frec},
                        search_blob=json.dumps(frec, ensure_ascii=False),
                    )
            ds_detail = {
                "name": ds_name,
                "source": ds.get("source"),
                "primary_key": ds.get("primary_key"),
                "description": ds.get("description") or "",
                "ai_context": ds.get("ai_context") or "",
                "fields": fields_info,
                "eob": eob,
            }
            self._add_item(
                item_id=f"dataset:{ds_name}",
                kind="mapping",
                name=ds_name,
                summary=f"Dataset {ds_name} (pk={ds.get('primary_key')}, {len(fields_info)} fields): {ds.get('description') or ''}",
                detail=ds_detail,
                search_blob=" ".join(field_names) + " " + json.dumps(eob, ensure_ascii=False),
            )

        # 2. Semantic Model relationships (joins)
        for idx, rel in enumerate(self.sm.get("relationships") or []):
            if not isinstance(rel, dict):
                continue
            rname = str(rel.get("name") or f"join_{idx}")
            eob = _strip_internal_annotations(_extract_eob_blocks(rel))
            rdetail = {
                "name": rname,
                "from": rel.get("from"),
                "to": rel.get("to"),
                "from_columns": rel.get("from_columns"),
                "to_columns": rel.get("to_columns"),
                "description": rel.get("description") or "",
                "eob": eob,
            }
            self._add_item(
                item_id=f"join:{rname}",
                kind="relation",
                name=rname,
                summary=f"Join {rel.get('from')}({rel.get('from_columns')}) -> {rel.get('to')}({rel.get('to_columns')})",
                detail=rdetail,
                search_blob=json.dumps(rdetail, ensure_ascii=False),
            )

        # 3. Semantic Model derived metrics
        for idx, met in enumerate(self.sm.get("metrics") or []):
            if not isinstance(met, dict):
                continue
            mname = str(met.get("name") or f"metric_{idx}")
            mdetail = {
                "name": mname,
                "expression": met.get("expression"),
                "datatype": met.get("datatype"),
                "description": met.get("description") or "",
                "ai_context": met.get("ai_context") or "",
                "eob": _strip_internal_annotations(_extract_eob_blocks(met)),
            }
            self._add_item(
                item_id=f"metric:{mname}",
                kind="term",
                name=mname,
                summary=f"Metric {mname}: {mdetail['description'] or mdetail['expression']}",
                detail=mdetail,
                search_blob=json.dumps(mdetail, ensure_ascii=False),
            )

        # 4. Ontology concepts, relationships, and executable constraints
        if self.ont.get("requires"):
            rules = self.ont["requires"]
            self._add_item("constraint:global", "constraint", "global requirements",
                           "Ontology-wide constraints", {"requires": rules}, str(rules))
        for c in self.ont.get("ontology") or []:
            if not isinstance(c, dict) or not c.get("concept"):
                continue
            cname = str(c["concept"])
            ctype = str(c.get("type") or "Concept")
            reqs = c.get("requires") or []
            crels = c.get("relationships") or []
            for rel in crels:
                if isinstance(rel, dict) and rel.get("name"):
                    name = f"{cname}.{rel['name']}"
                    self._add_item(f"relation:{name}", "relation", name, name,
                                   {"owner": cname, **rel}, str(rel))
                    if rel.get("requires"):
                        self._add_item(f"constraint:{name}", "constraint", name+".requires",
                                       name, {"requires": rel["requires"]}, str(rel["requires"]))
            cdetail = {
                "concept": cname,
                "type": ctype,
                "extends": c.get("extends") or [],
                "identify_by": c.get("identify_by") or [],
                "description": c.get("description") or "",
                "requires": reqs,
                "relationships": crels,
            }
            self._add_item(
                item_id=f"concept:{cname}",
                kind="term",
                name=cname,
                summary=f"{ctype} {cname} (extends={c.get('extends') or []}): {c.get('description') or ''}",
                detail=cdetail,
                search_blob=json.dumps(cdetail, ensure_ascii=False),
            )
            if reqs:
                self._add_item(
                    item_id=f"constraint:{cname}",
                    kind="constraint",
                    name=f"{cname}.requires",
                    summary=f"Constraints on {cname}: {'; '.join(str(r) for r in reqs[:3])}",
                    detail={"concept": cname, "requires": reqs, "description": c.get("description") or ""},
                    search_blob=" ".join(str(r) for r in reqs),
                )

        # 5. Concept mappings & EOB conditional mappings
        for cm in self.mp.get("concept_mappings") or []:
            if not isinstance(cm, dict) or not cm.get("concept"):
                continue
            cname = str(cm["concept"])
            self._add_item(
                item_id=f"cmap:{cname}",
                kind="mapping",
                name=f"mapping:{cname}",
                summary=f"Physical column bindings for concept {cname}",
                detail=cm,
                search_blob=json.dumps(cm, ensure_ascii=False),
            )
        for blk in _strip_internal_annotations(_extract_eob_blocks(self.mp)):
            for note in blk.get("annotations") or []:
                if isinstance(note, dict) and note.get("target"):
                    name = str(note["target"])
                    self._add_item(f"note:{name}", "constraint", name, name, note, str(note))
            for idx, cond in enumerate(blk.get("conditional_mappings") or []):
                if not isinstance(cond, dict):
                    continue
                target = str(cond.get("target") or f"cond_{idx}")
                self._add_item(
                    item_id=f"condmap:{target}:{idx}",
                    kind="constraint",
                    name=f"conditional_mapping:{target}",
                    summary=f"Conditional mapping for {target}: when={cond.get('when')}",
                    detail=cond,
                    search_blob=json.dumps(cond, ensure_ascii=False),
                )

    def manifest(self) -> str:
        n_ds = len(self.sm.get("datasets") or [])
        n_join = len(self.sm.get("relationships") or [])
        n_met = len(self.sm.get("metrics") or [])
        n_con = len(self.ont.get("ontology") or [])
        return (
            f"Semantic Layer ({self.version}, {self.prefix}): "
            f"{n_ds} datasets, {n_join} joins, {n_met} metrics, {n_con} ontology concepts "
            f"({len(self.items)} indexed items).\n"
            "Use `browse_semantics(query, kind, limit)` to discover relevant IDs, then "
            "`resolve_semantics(mentions=[...], context=...)` to inspect grounded definitions, "
            "column bindings, joins, and constraints."
        )

    def _browse(self, query: str, kind: str = "all", limit: int = _DEFAULT_BROWSE_LIMIT) -> dict[str, Any]:
        query = query.strip()
        if not query:
            return {"status": "needs_query", "items": [], "returned": 0, "total_matched": 0}
        kind = kind.lower()
        if kind not in {"all", "term", "relation", "mapping", "constraint"}:
            kind = "term"
        qtoks = _tokens(query)
        lim = max(1, min(int(limit or _DEFAULT_BROWSE_LIMIT), _MAX_BROWSE_LIMIT))
        scored: list[tuple[float, str, dict[str, Any]]] = []
        for iid, item in self.items.items():
            if kind and kind != "all" and item["kind"] != kind:
                continue
            overlap = len(qtoks & item["tokens"])
            if overlap == 0:
                # Substring fallback for exact column/concept names
                ql = query.lower().strip()
                if ql and (ql in item["name"].lower() or ql in item["summary"].lower()):
                    overlap = 0.5
                else:
                    continue
            score = overlap / (1.0 + 0.03 * len(item["tokens"]))
            scored.append((score, iid, item))
        scored.sort(key=lambda x: (-x[0], x[1]))
        results = []
        for _, iid, item in scored[:lim]:
            entry = {"id": iid, "kind": item["kind"], "name": item["name"]}
            if not self.catalog_only:
                entry["summary"] = item["summary"]
                entry["detail"] = item["detail"]
            results.append(entry)
        return {
            "query": query,
            "kind": kind,
            "total_matched": len(scored),
            "returned": len(results),
            "items": results,
        }

    def _resolve(self, mentions: list[str], context: str = "") -> dict[str, Any]:
        if isinstance(mentions, str):
            mentions = [mentions]
        mentions = [str(m) for m in (mentions or [])]
        selected = mentions[:_MAX_MENTIONS_PER_CALL]
        deferred = mentions[_MAX_MENTIONS_PER_CALL:]
        resolved: list[dict[str, Any]] = []
        unresolved: list[str] = []
        for m in selected:
            if m in self.items:
                it = self.items[m]
                resolved.append({"id": it["id"], "kind": it["kind"], "name": it["name"], "detail": it["detail"]})
                continue
            ml = m.lower().strip()
            ids = self.by_name.get(ml)
            if ids:
                for iid in ids[:2]:
                    it = self.items[iid]
                    resolved.append({"id": it["id"], "kind": it["kind"], "name": it["name"], "detail": it["detail"]})
                continue
            # Token fallback top-1
            hit = self._browse(m, kind="all", limit=1)["items"]
            if hit:
                it = self.items[hit[0]["id"]]
                resolved.append({"id": it["id"], "kind": it["kind"], "name": it["name"], "detail": it["detail"]})
            else:
                unresolved.append(m)
        return {
            "resolved": resolved,
            "unresolved": unresolved,
            "deferred_mentions": deferred,
        }

    def execute(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "browse_semantics":
            return self._browse(
                query=str(args.get("query", "")),
                kind=str(args.get("kind", "term") or "term"),
                limit=int(args.get("limit", _DEFAULT_BROWSE_LIMIT) or _DEFAULT_BROWSE_LIMIT),
            )
        if tool_name == "resolve_semantics":
            return self._resolve(
                mentions=args.get("mentions") or [],
                context=str(args.get("context", "") or ""),
            )
        return {"error": f"Unknown tool: {tool_name}"}
