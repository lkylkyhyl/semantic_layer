"""Symmetric read-only semantic layer adapters for RIGOR (OWL 2) and AutoSchemaKG (GraphML).

P0/P1 symmetry & fidelity guarantees (2026-12-02 r2):
1. Neutral, symmetric `manifest()` guiding 2-step `browse_semantics` -> `resolve_semantics`
   in default `catalog_only=True` mode (`limit=6`), plus `catalog_only=False` (`inline_detail`)
   for controlled interface ablations.
2. Tokenizer preserves single-letter business codes (`A`-`G`, `R`, `D`, `H`, `F`, `S`, `O`)
   AND single-digit numeric encodings (`0`, `1`, ...) while dropping stopwords (`"a"`, `"i"`).
3. RIGOR fidelity:
   - Keys items by full URI (zero namespace or class/property collision overwrites).
   - Preserves `Literal` values verbatim (never splits `"A/B"` via `_local_name`).
   - Recursively decodes OWL `Restriction`, `intersectionOf`, `unionOf`, `complementOf`,
     `oneOf`, and explicitly emits `unsupported_axiom(...)` for unrecognized anonymous BNodes.
   - Symmetrically indexes `owl:disjointWith`, `owl:equivalentClass`, `owl:equivalentProperty`.
   - Reports explicit truncation metadata (`*_total`, `*_returned`, `*_truncated`) and
     `deferred_mentions` for mentions beyond the per-call cap, with offset pagination.
4. AutoSchemaKG fidelity:
   - Deterministic short IDs (`e_0001`, `ev_0001`, `c_0001`, `p_0001`), full `passage`
     indexing, and full incident triple indexing ranked by query/context overlap.
   - Structured paginated `source_passages` with hit-centered windowing (retrieves matches
     past char 1,500) + explicit `offset`/`total_chars`/`truncated`/`next_offset` and
     `passage_offset` continuation support, plus `deferred_mentions` and triple counts.
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import networkx as nx
from rdflib import BNode, Graph, Literal, Namespace, OWL, RDF, RDFS, URIRef
from rdflib.collection import Collection

PROV = Namespace("http://www.w3.org/ns/prov#")
SKOS = Namespace("http://www.w3.org/2004/02/skos/core#")

_DEFAULT_BROWSE_LIMIT = 6
_MAX_BROWSE_LIMIT = 15
_MAX_MENTIONS_PER_CALL = 8
_PASSAGE_WINDOW_CHARS = 1500

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "between", "by", "for",
    "from", "how", "i", "in", "is", "many", "of", "on", "or", "per",
    "that", "the", "to", "was", "were", "what", "when", "where", "which",
    "who", "with",
}


def _tokens(text: str) -> set[str]:
    """Tokenize text while preserving single-letter business codes (A-G, F, R, ...) and digits (0, 1, ...)."""
    out: set[str] = set()
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(text))
    spaced = spaced.replace("_", " ").replace("-", " ")
    for raw_tok in re.findall(r"[A-Za-z0-9]+", spaced):
        if len(raw_tok) == 1:
            if raw_tok.isdigit() or raw_tok.isupper() or (raw_tok.isalpha() and raw_tok.lower() not in _STOPWORDS):
                out.add(raw_tok.lower())
            continue
        tok = raw_tok.lower()
        if tok in _STOPWORDS:
            continue
        if len(tok) > 4 and tok.endswith("ies"):
            tok = tok[:-3] + "y"
        elif len(tok) > 3 and tok.endswith("s") and not tok.endswith(("ss", "us", "is")):
            tok = tok[:-1]
        out.add(tok)
    return out


def _local_name(node: Any) -> str:
    if isinstance(node, Literal):
        return str(node)
    s = str(node)
    if "#" in s:
        return s.rsplit("#", 1)[-1]
    if "/" in s:
        return s.rstrip("/").rsplit("/", 1)[-1]
    return s


def _format_node_value(node: Any, *, use_full_uri: bool = False) -> str:
    if isinstance(node, Literal):
        return f'"{str(node)}"'
    if use_full_uri and isinstance(node, URIRef):
        return f"<{str(node)}>"
    return _local_name(node)


def _decode_owl_expr(g: Graph, node: Any, depth: int = 0, *, use_full_uri: bool = False) -> str:
    """Recursively decode OWL class expressions and restrictions; preserves full URIs when requested."""
    if isinstance(node, Literal):
        return f'"{str(node)}"'
    if isinstance(node, URIRef):
        return f"<{str(node)}>" if use_full_uri else _local_name(node)
    if not isinstance(node, BNode):
        return str(node)
    if depth > 4:
        return f"unsupported_axiom(max_depth:{str(node)[:12]})"

    # 1. OWL Restriction
    on_prop = next(g.objects(node, OWL.onProperty), None)
    if on_prop is not None:
        pname = _format_node_value(on_prop, use_full_uri=use_full_uri)
        filler_node = next(g.objects(node, OWL.onClass), None) or next(g.objects(node, OWL.onDataRange), None)
        filler_str = (
            f" {_decode_owl_expr(g, filler_node, depth + 1, use_full_uri=use_full_uri)}"
            if filler_node is not None
            else ""
        )
        parts: list[str] = []
        for pred, kw, qualified in (
            (OWL.someValuesFrom, "some", False),
            (OWL.allValuesFrom, "only", False),
            (OWL.hasValue, "value", False),
            (OWL.cardinality, "exactly", False),
            (OWL.minCardinality, "min", False),
            (OWL.maxCardinality, "max", False),
            (OWL.qualifiedCardinality, "exactly", True),
            (OWL.minQualifiedCardinality, "min", True),
            (OWL.maxQualifiedCardinality, "max", True),
        ):
            for val in g.objects(node, pred):
                if pred == OWL.hasValue:
                    val_str = _format_node_value(val, use_full_uri=use_full_uri)
                elif qualified or isinstance(val, Literal):
                    val_str = str(val)
                else:
                    val_str = _decode_owl_expr(g, val, depth + 1, use_full_uri=use_full_uri)
                parts.append(f"{pname} {kw} {val_str}{filler_str if qualified else ''}")
        return "; ".join(parts) if parts else f"Restriction({pname})"

    # 2. Boolean class constructors: intersectionOf / unionOf / complementOf / oneOf
    for pred, joiner in ((OWL.intersectionOf, " and "), (OWL.unionOf, " or ")):
        lst_head = next(g.objects(node, pred), None)
        if lst_head is not None:
            try:
                members = [_decode_owl_expr(g, m, depth + 1, use_full_uri=use_full_uri) for m in Collection(g, lst_head)]
                if members:
                    return "(" + joiner.join(members) + ")"
            except Exception:
                return f"unsupported_axiom(list:{str(node)[:12]})"

    comp = next(g.objects(node, OWL.complementOf), None)
    if comp is not None:
        return f"not ({_decode_owl_expr(g, comp, depth + 1, use_full_uri=use_full_uri)})"

    one_of = next(g.objects(node, OWL.oneOf), None)
    if one_of is not None:
        try:
            vals = [_format_node_value(m, use_full_uri=use_full_uri) for m in Collection(g, one_of)]
            if vals:
                return "{" + ", ".join(vals) + "}"
        except Exception:
            return f"unsupported_axiom(oneOf:{str(node)[:12]})"

    return f"unsupported_axiom({str(node)[:16]})"


# ---------------------------------------------------------------------------
# Camp 1: RIGOR OWL 2 Ontology Layer
# ---------------------------------------------------------------------------


class RIGOROntologyLayer:
    """Read-only semantic layer wrapper over a RIGOR-generated OWL 2 file."""

    def __init__(self, owl_path: Path, graph: Graph, *, catalog_only: bool = True) -> None:
        self.owl_path = owl_path
        self.graph = graph
        self.catalog_only = catalog_only
        self.version = "rigor_owl_v3"
        # Keyed by canonical URI (no namespace or class/property collision overwrites)
        self.items: dict[str, dict[str, Any]] = {}
        self.by_id: dict[str, dict[str, Any]] = {}
        self.class_props: dict[str, list[str]] = defaultdict(list)  # class_uri -> list[prop_uri]
        self._index_graph()

    @classmethod
    def load(cls, owl_path: str | Path, *, catalog_only: bool = True) -> "RIGOROntologyLayer":
        path = Path(owl_path)
        g = Graph()
        g.parse(str(path), format="xml")
        return cls(path, g, catalog_only=catalog_only)

    def _index_graph(self) -> None:
        g = self.graph

        # Collect all typed named entities first so duplicate local names get deterministic disambiguated IDs
        typed_nodes: list[tuple[URIRef, str]] = []
        for rdf_type, kind in (
            (OWL.Class, "class"),
            (OWL.DatatypeProperty, "datatype_property"),
            (OWL.ObjectProperty, "object_property"),
        ):
            for uri in sorted(set(g.subjects(RDF.type, rdf_type)), key=str):
                if isinstance(uri, URIRef):
                    typed_nodes.append((uri, kind))

        local_counts: dict[str, int] = defaultdict(int)
        for uri, _ in typed_nodes:
            local_counts[_local_name(uri).lower()] += 1

        # Build canonical ID per (uri, kind)
        used_ids: set[str] = set()
        uri_to_id: dict[str, str] = {}
        uri_kind_seen: set[str] = set()

        def _assign_id(uri: URIRef, kind: str) -> str:
            lname = _local_name(uri)
            cand = lname if local_counts[lname.lower()] == 1 else f"{kind}:{lname}"
            if cand.lower() in used_ids:
                # Full namespace suffix fallback if two namespaces declare the same kind+local_name
                ns_part = str(uri).rsplit("#", 1)[0] if "#" in str(uri) else str(uri).rsplit("/", 1)[0]
                ns_tag = re.sub(r"[^A-Za-z0-9]+", "_", ns_part).strip("_")[-16:] or "ns"
                cand = f"{ns_tag}:{cand}"
            idx = 2
            base = cand
            while cand.lower() in used_ids:
                cand = f"{base}_{idx}"
                idx += 1
            used_ids.add(cand.lower())
            return cand

        def _extract_common(subj: URIRef, kind: str) -> dict[str, Any]:
            cid = _assign_id(subj, kind)
            uri_str = str(subj)
            uri_to_id[uri_str] = cid
            labels = sorted({str(o).strip() for o in g.objects(subj, RDFS.label) if str(o).strip()})
            comments = sorted({str(o).strip() for o in g.objects(subj, RDFS.comment) if str(o).strip()})
            prov = sorted({str(o).strip() for o in g.objects(subj, PROV.wasDerivedFrom) if str(o).strip()})
            exact = sorted({str(o).strip() for o in g.objects(subj, SKOS.exactMatch) if str(o).strip()})
            return {
                "id": cid,
                "local_name": _local_name(subj),
                "uri": uri_str,
                "kind": kind,
                "labels": labels,
                "comments": comments,
                "provenance": prov,
                "exact_matches": exact,
            }

        for subj, kind in typed_nodes:
            key = f"{kind}::{subj}"
            if key in uri_kind_seen:
                continue
            uri_kind_seen.add(key)
            rec = _extract_common(subj, kind)
            if kind == "class":
                superclasses: list[str] = []
                superclass_uris: list[str] = []
                # Deduplicate restrictions strictly by full `uri_expr` so different namespaces NEVER collide
                restr_by_uri: dict[str, dict[str, str]] = {}

                def _add_restr(prefix: str, bnode: BNode) -> None:
                    r_expr = _decode_owl_expr(g, bnode, use_full_uri=False)
                    u_expr = _decode_owl_expr(g, bnode, use_full_uri=True)
                    if prefix:
                        r_expr = f"{prefix}({r_expr})"
                        u_expr = f"{prefix}({u_expr})"
                    restr_by_uri[u_expr] = {"expr": r_expr, "uri_expr": u_expr}

                for sc in g.objects(subj, RDFS.subClassOf):
                    if isinstance(sc, BNode):
                        _add_restr("", sc)
                    else:
                        superclasses.append(_local_name(sc))
                        superclass_uris.append(str(sc))
                eq_named: set[str] = set()
                eq_uris: set[str] = set()
                for eq in g.objects(subj, OWL.equivalentClass):
                    if isinstance(eq, BNode):
                        _add_restr("equivalent", eq)
                    else:
                        eq_named.add(_local_name(eq))
                        eq_uris.add(str(eq))
                # Bidirectional symmetric lookup for equivalentClass and disjointWith
                for eq_subj in g.subjects(OWL.equivalentClass, subj):
                    if isinstance(eq_subj, URIRef):
                        eq_named.add(_local_name(eq_subj))
                        eq_uris.add(str(eq_subj))
                disj: set[str] = set()
                disj_uris: set[str] = set()
                for o in g.objects(subj, OWL.disjointWith):
                    if isinstance(o, URIRef):
                        disj.add(_local_name(o))
                        disj_uris.add(str(o))
                    elif isinstance(o, BNode):
                        _add_restr("disjoint", o)
                for s_disj in g.subjects(OWL.disjointWith, subj):
                    if isinstance(s_disj, URIRef):
                        disj.add(_local_name(s_disj))
                        disj_uris.add(str(s_disj))

                rec["sub_class_of"] = sorted(set(superclasses))
                rec["sub_class_of_uris"] = sorted(set(superclass_uris))
                rec["restrictions"] = [restr_by_uri[k] for k in sorted(restr_by_uri.keys())]
                rec["disjoint_with"] = sorted(disj)
                rec["disjoint_with_uris"] = sorted(disj_uris)
                rec["equivalent_to"] = sorted(eq_named)
                rec["equivalent_to_uris"] = sorted(eq_uris)
            else:
                domains = sorted({_local_name(o) for o in g.objects(subj, RDFS.domain) if isinstance(o, URIRef)})
                domain_uris = sorted({str(o) for o in g.objects(subj, RDFS.domain) if isinstance(o, URIRef)})
                range_by_uri: dict[str, str] = {}
                for o in g.objects(subj, RDFS.range):
                    u_r = _decode_owl_expr(g, o, use_full_uri=True)
                    range_by_uri[u_r] = _decode_owl_expr(g, o, use_full_uri=False)
                range_uris_sorted = sorted(range_by_uri.keys())
                ranges = [range_by_uri[k] for k in range_uris_sorted]
                eq_props = {
                    _local_name(o) for o in g.objects(subj, OWL.equivalentProperty) if isinstance(o, URIRef)
                } | {
                    _local_name(s_eq) for s_eq in g.subjects(OWL.equivalentProperty, subj) if isinstance(s_eq, URIRef)
                }
                eq_prop_uris = {
                    str(o) for o in g.objects(subj, OWL.equivalentProperty) if isinstance(o, URIRef)
                } | {
                    str(s_eq) for s_eq in g.subjects(OWL.equivalentProperty, subj) if isinstance(s_eq, URIRef)
                }
                rec["domain"] = domains
                rec["domain_uris"] = domain_uris
                rec["range"] = ranges
                rec["range_uris"] = range_uris_sorted
                rec["sub_property_of"] = sorted(
                    {_local_name(o) for o in g.objects(subj, RDFS.subPropertyOf) if isinstance(o, URIRef)}
                )
                rec["sub_property_of_uris"] = sorted(
                    {str(o) for o in g.objects(subj, RDFS.subPropertyOf) if isinstance(o, URIRef)}
                )
                rec["equivalent_to"] = sorted(eq_props)
                rec["equivalent_to_uris"] = sorted(eq_prop_uris)
                for d_uri in domain_uris:
                    self.class_props[d_uri].append(key)

            self.items[key] = rec
            self.by_id[rec["id"].lower()] = rec

        for rec in self.items.values():
            restr_texts = [
                f"{r['expr']} {r['uri_expr']}" if isinstance(r, dict) else str(r)
                for r in rec.get("restrictions", [])
            ]
            blob = " ".join(
                [rec["id"], rec["local_name"]]
                + rec.get("labels", [])
                + rec.get("comments", [])
                + rec.get("provenance", [])
                + rec.get("exact_matches", [])
                + rec.get("domain", [])
                + rec.get("range", [])
                + rec.get("range_uris", [])
                + rec.get("sub_class_of", [])
                + restr_texts
                + rec.get("disjoint_with", [])
                + rec.get("equivalent_to", [])
            )
            rec["_name_tokens"] = _tokens(rec["id"] + " " + rec["local_name"] + " " + " ".join(rec.get("labels", [])))
            rec["_all_tokens"] = _tokens(blob)

    def counts(self) -> dict[str, int]:
        c = {"classes": 0, "datatype_properties": 0, "object_properties": 0, "triples": len(self.graph)}
        for rec in self.items.values():
            if rec["kind"] == "class":
                c["classes"] += 1
            elif rec["kind"] == "datatype_property":
                c["datatype_properties"] += 1
            elif rec["kind"] == "object_property":
                c["object_properties"] += 1
        return c

    def manifest(self) -> str:
        c = self.counts()
        top_classes = [r["id"] for r in self.items.values() if r["kind"] == "class"][:15]
        workflow = (
            "Workflow: call `browse_semantics` first to discover relevant catalog IDs, "
            "then call `resolve_semantics` on every ID you plan to use to retrieve full "
            "definitions, comments, provenance, restrictions, and attached properties."
            if self.catalog_only
            else "Workflow: call `browse_semantics` to search classes/properties and "
            "`resolve_semantics` for complete definitions, restrictions, and attached properties."
        )
        return (
            f"Semantic Layer: OWL 2 Ontology (triples={c['triples']}, classes={c['classes']}, "
            f"datatype_properties={c['datatype_properties']}, object_properties={c['object_properties']}).\n"
            f"Top classes: {', '.join(top_classes)}.\n"
            "Available semantic tools:\n"
            "- **browse_semantics**(query, kind, limit) — find up to 6 catalog items "
            "(classes, datatype properties, object properties, restrictions, alignments) relevant to a query.\n"
            "- **resolve_semantics**(mentions, context) — resolve exact IDs or concept mentions into "
            "definitions, comments, provenance, exact matches, restrictions, and attached properties.\n"
            f"{workflow}"
        )

    def _browse(self, query: str, kind: str = "all", limit: int = _DEFAULT_BROWSE_LIMIT) -> dict[str, Any]:
        q_toks = _tokens(query)
        q_low = query.lower().strip()
        k_low = str(kind or "all").lower()
        kind_map = {
            "all": {"class", "datatype_property", "object_property"},
            "term": {"class", "datatype_property"},
            "class": {"class"},
            "mapping": {"datatype_property", "class"},
            "relation": {"object_property", "class"},
            "constraint": {"class", "datatype_property", "object_property"},
        }
        allowed = kind_map.get(k_low, {"class", "datatype_property", "object_property"})

        scored: list[tuple[float, dict[str, Any]]] = []
        for rec in self.items.values():
            if rec["kind"] not in allowed:
                continue
            if k_low == "constraint" and not (
                rec.get("restrictions") or rec.get("disjoint_with") or rec.get("equivalent_to")
            ):
                continue
            name_hits = len(q_toks & rec["_name_tokens"])
            all_hits = len(q_toks & rec["_all_tokens"])
            score = name_hits * 3.0 + all_hits * 1.0
            if q_low and (q_low in rec["id"].lower() or q_low in rec["local_name"].lower()):
                score += 4.0
            if score > 0 or not q_toks:
                scored.append((score, rec))

        scored.sort(key=lambda x: (-x[0], x[1]["kind"] != "class", x[1]["id"]))
        cap = max(1, min(int(limit or _DEFAULT_BROWSE_LIMIT), _MAX_BROWSE_LIMIT))
        matches = []
        for score, rec in scored[:cap]:
            item: dict[str, Any] = {
                "id": rec["id"],
                "uri": rec["uri"],
                "kind": rec["kind"],
                "labels": rec["labels"][:3],
                "domain": rec.get("domain", []),
                "range": rec.get("range", []),
                "matched_tokens": sorted(q_toks & rec["_all_tokens"])[:8],
                "score": round(score, 2),
            }
            if rec["kind"] == "class":
                item["property_count"] = len(self.class_props.get(rec["uri"], []))
                item["restriction_count"] = len(rec.get("restrictions", []))
            if not self.catalog_only:
                item["comments"] = [c[:300] for c in rec["comments"][:3]]
                item["provenance"] = rec["provenance"][:2]
                item["exact_matches"] = rec["exact_matches"][:3]
            matches.append(item)
        return {
            "query": query,
            "kind": k_low,
            "mode": "catalog_only" if self.catalog_only else "inline_detail",
            "matches": matches,
            "returned": len(matches),
            "total_matches": len(scored),
            "truncated": len(scored) > len(matches),
            "total_indexed": len(self.items),
        }

    def _resolve(
        self,
        mentions: list[str],
        context: str = "",
        *,
        property_offset: int = 0,
        property_limit: int = 30,
        restriction_offset: int = 0,
        restriction_limit: int = 50,
    ) -> dict[str, Any]:
        ctx_toks = _tokens(context)
        all_mentions = [str(m).strip() for m in (mentions or []) if str(m).strip()]
        active_mentions = all_mentions[:_MAX_MENTIONS_PER_CALL]
        deferred_mentions = all_mentions[_MAX_MENTIONS_PER_CALL:]

        resolved: list[dict[str, Any]] = []
        unresolved: list[str] = []
        seen: set[str] = set()
        prop_off = max(0, int(property_offset))
        prop_lim = max(1, min(int(property_limit), 100))
        restr_off = max(0, int(restriction_offset))
        restr_lim = max(1, min(int(restriction_limit), 100))

        for m_raw in active_mentions:
            m_low = m_raw.lower()
            m_toks = _tokens(m_raw)
            chosen: list[dict[str, Any]] = []
            if m_low in self.by_id:
                chosen = [self.by_id[m_low]]
            else:
                exact_uri = [rec for rec in self.items.values() if rec["uri"].lower() == m_low]
                if exact_uri:
                    chosen = exact_uri[:1]
                else:
                    cands: list[tuple[float, dict[str, Any]]] = []
                    for rec in self.items.values():
                        s = 0.0
                        if m_low and (m_low == rec["local_name"].lower()):
                            s += 10.0
                        elif m_low and (m_low in rec["id"].lower() or m_low in rec["local_name"].lower()):
                            s += 5.0
                        s += len(m_toks & rec["_name_tokens"]) * 3.0 + len(m_toks & rec["_all_tokens"]) * 1.0
                        if s > 0 and ctx_toks:
                            s += 0.5 * len(ctx_toks & rec["_all_tokens"])
                        if s > 0:
                            cands.append((s, rec))
                    cands.sort(key=lambda x: (-x[0], x[1]["kind"] != "class", x[1]["id"]))
                    chosen = [rec for _, rec in cands[:2]]

            if not chosen:
                unresolved.append(m_raw)
                continue

            for rec in chosen:
                ukey = f"{rec['kind']}::{rec['uri']}"
                if ukey in seen:
                    continue
                seen.add(ukey)
                entry: dict[str, Any] = {
                    "mention": m_raw,
                    "id": rec["id"],
                    "uri": rec["uri"],
                    "kind": rec["kind"],
                    "labels": rec["labels"],
                    "comments": rec["comments"],
                    "provenance": rec["provenance"],
                    "exact_matches": rec["exact_matches"],
                }
                if rec["kind"] == "class":
                    all_restr = rec.get("restrictions", [])
                    restr_slice = all_restr[restr_off : restr_off + restr_lim]
                    entry["sub_class_of"] = rec.get("sub_class_of", [])
                    entry["sub_class_of_uris"] = rec.get("sub_class_of_uris", [])
                    entry["disjoint_with"] = rec.get("disjoint_with", [])
                    entry["disjoint_with_uris"] = rec.get("disjoint_with_uris", [])
                    entry["equivalent_to"] = rec.get("equivalent_to", [])
                    entry["equivalent_to_uris"] = rec.get("equivalent_to_uris", [])
                    entry["restrictions"] = restr_slice
                    entry["restrictions_total"] = len(all_restr)
                    entry["restrictions_offset"] = restr_off
                    entry["restrictions_returned"] = len(restr_slice)
                    entry["restrictions_truncated"] = (restr_off + len(restr_slice)) < len(all_restr)
                    if entry["restrictions_truncated"]:
                        entry["restrictions_next_offset"] = restr_off + len(restr_slice)

                    all_pkeys = sorted(self.class_props.get(rec["uri"], []), key=lambda k: self.items[k]["id"])
                    page_pkeys = all_pkeys[prop_off : prop_off + prop_lim]
                    props = []
                    for pkey in page_pkeys:
                        p = self.items[pkey]
                        props.append(
                            {
                                "id": p["id"],
                                "uri": p["uri"],
                                "kind": p["kind"],
                                "range": p.get("range", []),
                                "range_uris": p.get("range_uris", []),
                                "comments": p["comments"][:3],
                                "provenance": p["provenance"][:2],
                                "exact_matches": p["exact_matches"][:2],
                            }
                        )
                    entry["properties"] = props
                    entry["properties_total"] = len(all_pkeys)
                    entry["properties_offset"] = prop_off
                    entry["properties_returned"] = len(props)
                    entry["properties_truncated"] = (prop_off + len(props)) < len(all_pkeys)
                    if entry["properties_truncated"]:
                        entry["properties_next_offset"] = prop_off + len(props)
                else:
                    entry["domain"] = rec.get("domain", [])
                    entry["domain_uris"] = rec.get("domain_uris", [])
                    entry["range"] = rec.get("range", [])
                    entry["range_uris"] = rec.get("range_uris", [])
                    entry["sub_property_of"] = rec.get("sub_property_of", [])
                    entry["sub_property_of_uris"] = rec.get("sub_property_of_uris", [])
                    entry["equivalent_to"] = rec.get("equivalent_to", [])
                    entry["equivalent_to_uris"] = rec.get("equivalent_to_uris", [])
                resolved.append(entry)
        return {
            "resolved": resolved,
            "unresolved": unresolved,
            "deferred_mentions": deferred_mentions,
        }

    def execute(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "browse_semantics":
            return self._browse(
                query=str(args.get("query", "")),
                kind=str(args.get("kind", "all")),
                limit=int(args.get("limit", _DEFAULT_BROWSE_LIMIT) or _DEFAULT_BROWSE_LIMIT),
            )
        if tool_name == "resolve_semantics":
            mentions = args.get("mentions") or []
            if isinstance(mentions, str):
                mentions = [mentions]
            return self._resolve(
                mentions=[str(m) for m in mentions],
                context=str(args.get("context", "")),
                property_offset=int(args.get("property_offset", 0) or 0),
                property_limit=int(args.get("property_limit", 30) or 30),
                restriction_offset=int(args.get("restriction_offset", 0) or 0),
                restriction_limit=int(args.get("restriction_limit", 50) or 50),
            )
        return {"error": f"Unknown tool: {tool_name}"}


# ---------------------------------------------------------------------------
# Camp 2: AutoSchemaKG Graph + Induced Concept Schema Layer
# ---------------------------------------------------------------------------


def _slice_passage(
    full_text: str,
    target_toks: set[str],
    *,
    offset: int | None = None,
    window: int = _PASSAGE_WINDOW_CHARS,
) -> dict[str, Any]:
    """Return a hit-centered or offset-paginated passage window with full continuation metadata."""
    total = len(full_text)
    if offset is not None:
        start = max(0, min(int(offset), total))
    elif total <= window or not target_toks:
        start = 0
    else:
        # Find earliest position of any target token (preferring longer/more specific tokens)
        low = full_text.lower()
        best_pos: int | None = None
        for tok in sorted(target_toks, key=lambda t: (-len(t), t)):
            if len(tok) < 2:
                continue
            pos = low.find(tok)
            if pos != -1:
                best_pos = pos
                break
        if best_pos is None or best_pos < window - 200:
            start = 0
        else:
            start = max(0, min(best_pos - window // 3, total - window))
    end = min(total, start + window)
    chunk = full_text[start:end]
    return {
        "offset": start,
        "length": len(chunk),
        "total_chars": total,
        "truncated": end < total or start > 0,
        "has_more_after": end < total,
        "next_offset": end if end < total else None,
        "text": chunk,
    }


class AutoSchemaKGLayer:
    """Read-only semantic layer wrapper over an AutoSchemaKG GraphML artifact."""

    def __init__(self, graphml_path: Path, graph: nx.DiGraph, *, catalog_only: bool = True) -> None:
        self.graphml_path = graphml_path
        self.graph = graph
        self.catalog_only = catalog_only
        self.version = "autoschemakg_graphml_v3"
        self.nodes: dict[str, dict[str, Any]] = {}
        self.by_short_id: dict[str, dict[str, Any]] = {}
        self.passages: dict[str, str] = {}
        self.passage_short_ids: dict[str, str] = {}
        self._index_graph()

    @classmethod
    def load(cls, graphml_path: str | Path, *, catalog_only: bool = True) -> "AutoSchemaKGLayer":
        path = Path(graphml_path)
        g = nx.read_graphml(str(path))
        return cls(path, g, catalog_only=catalog_only)

    def _index_graph(self) -> None:
        G = self.graph
        type_prefixes = {"entity": "e", "event": "ev", "concept": "c", "passage": "p"}
        counters: dict[str, int] = defaultdict(int)

        # Pass 1: assign deterministic short IDs and register passages
        short_id_map: dict[str, str] = {}
        for nid, data in sorted(G.nodes(data=True), key=lambda x: str(x[0])):
            ntype = str(data.get("type", "unknown")).lower()
            label = str(data.get("id", nid)).strip()
            pref = type_prefixes.get(ntype, "n")
            counters[pref] += 1
            sid = f"{pref}_{counters[pref]:04d}"
            short_id_map[nid] = sid
            if ntype == "passage":
                self.passages[nid] = label
                self.passage_short_ids[nid] = sid

        # Pass 2: index edges and tokens
        for nid, data in sorted(G.nodes(data=True), key=lambda x: str(x[0])):
            ntype = str(data.get("type", "unknown")).lower()
            label = str(data.get("id", nid)).strip()
            short_id = short_id_map[nid]

            concepts: list[str] = []
            triples: list[str] = []
            linked_passages: list[str] = []
            linked_entities_count = 0

            if ntype == "passage":
                linked_passages.append(nid)
                for src, _, edata in G.in_edges(nid, data=True):
                    src_data = G.nodes[src]
                    src_label = str(src_data.get("id", src)).strip()
                    rel = str(edata.get("relation", edata.get("type", "mention_in"))).strip()
                    linked_entities_count += 1
                    triples.append(f"({src_label}) --[{rel}]--> ({short_id})")
            else:
                for _, dst, edata in G.out_edges(nid, data=True):
                    etype = str(edata.get("type", "")).lower()
                    rel = str(edata.get("relation", etype)).strip()
                    dst_data = G.nodes[dst]
                    dst_type = str(dst_data.get("type", "")).lower()
                    dst_label = str(dst_data.get("id", dst)).strip()
                    if dst_type == "passage":
                        linked_passages.append(dst)
                    elif dst_type == "concept":
                        concepts.append(dst_label)
                        triples.append(f"({label}) --[{rel}]--> ({dst_label})")
                    else:
                        triples.append(f"({label}) --[{rel}]--> ({dst_label})")

                for src, _, edata in G.in_edges(nid, data=True):
                    etype = str(edata.get("type", "")).lower()
                    rel = str(edata.get("relation", etype)).strip()
                    src_data = G.nodes[src]
                    src_type = str(src_data.get("type", "")).lower()
                    src_label = str(src_data.get("id", src)).strip()
                    if src_type == "passage":
                        linked_passages.append(src)
                    elif src_type == "concept":
                        concepts.append(src_label)
                        triples.append(f"({src_label}) --[{rel}]--> ({label})")
                    else:
                        triples.append(f"({src_label}) --[{rel}]--> ({label})")
                        if ntype == "concept":
                            for _, p_dst in G.out_edges(src):
                                if str(G.nodes[p_dst].get("type", "")).lower() == "passage":
                                    linked_passages.append(p_dst)

            concepts_uniq = sorted(set(concepts))
            triples_uniq = sorted(set(triples))
            passages_uniq = list(dict.fromkeys(linked_passages))
            search_blob = " ".join([label] + concepts_uniq + triples_uniq)
            rec = {
                "id": short_id,
                "nid": nid,
                "label": label,
                "type": ntype,
                "concepts": concepts_uniq,
                "triples": triples_uniq,
                "triple_tokens": [_tokens(tr) for tr in triples_uniq],
                "passages": passages_uniq,
                "linked_entity_count": linked_entities_count,
                "_label_tokens": _tokens(label[:250] if ntype == "passage" else label),
                "_all_tokens": _tokens(search_blob),
            }
            self.nodes[nid] = rec
            self.by_short_id[short_id.lower()] = rec

    def counts(self) -> dict[str, int]:
        out = {
            "entities": 0,
            "events": 0,
            "concepts": 0,
            "passages": len(self.passages),
            "edges": self.graph.number_of_edges(),
        }
        for rec in self.nodes.values():
            t = rec["type"]
            if t == "entity":
                out["entities"] += 1
            elif t == "event":
                out["events"] += 1
            elif t == "concept":
                out["concepts"] += 1
        return out

    def manifest(self) -> str:
        c = self.counts()
        workflow = (
            "Workflow: call `browse_semantics` first to discover relevant catalog IDs "
            "(e.g., `e_0012`, `ev_0045`, `c_0008`, `p_0003`), then call `resolve_semantics` "
            "on every ID you plan to use to retrieve query-ranked neighborhood triples, "
            "induced concepts, and grounded source passages (pass `passage_offset` to read beyond truncated windows)."
            if self.catalog_only
            else "Workflow: call `browse_semantics` to search entities/events/concepts/passages "
            "and `resolve_semantics` on specific IDs for full neighborhood triples and paginated source passages."
        )
        return (
            f"Semantic Layer: Knowledge Graph & Induced Schema "
            f"(entities={c['entities']}, events={c['events']}, concepts={c['concepts']}, "
            f"passages={c['passages']}, edges={c['edges']}).\n"
            "Available semantic tools:\n"
            "- **browse_semantics**(query, kind, limit) — find up to 6 relevant entities, events, "
            "induced concepts, or document passages with stable IDs.\n"
            "- **resolve_semantics**(mentions, context) — resolve exact IDs or mentions into "
            "query-ranked neighborhood triples, induced schema concepts, and grounded document passages.\n"
            f"{workflow}"
        )

    @staticmethod
    def _rank_triples(rec: dict[str, Any], target_toks: set[str], limit: int, offset: int = 0) -> list[str]:
        if not rec["triples"]:
            return []
        if not target_toks:
            return rec["triples"][offset : offset + limit]
        ranked = sorted(
            zip(rec["triples"], rec["triple_tokens"]),
            key=lambda pair: (-len(target_toks & pair[1]), len(pair[0]), pair[0]),
        )
        return [tr for tr, _ in ranked[offset : offset + limit]]

    def _browse(self, query: str, kind: str = "all", limit: int = _DEFAULT_BROWSE_LIMIT) -> dict[str, Any]:
        q_toks = _tokens(query)
        q_low = query.lower().strip()
        k_low = str(kind or "all").lower()
        kind_map = {
            "all": {"entity", "event", "concept", "passage"},
            "term": {"entity", "concept"},
            "mapping": {"entity", "event"},
            "relation": {"event", "entity"},
            "constraint": {"event", "passage", "concept"},
            "entity": {"entity"},
            "event": {"event"},
            "concept": {"concept"},
            "passage": {"passage"},
        }
        allowed = kind_map.get(k_low, {"entity", "event", "concept", "passage"})

        scored: list[tuple[float, dict[str, Any]]] = []
        for rec in self.nodes.values():
            if rec["type"] not in allowed:
                continue
            label_hits = len(q_toks & rec["_label_tokens"])
            all_hits = len(q_toks & rec["_all_tokens"])
            denom = max(1.0, (len(rec["_all_tokens"]) ** 0.25))
            score = (label_hits * 3.0 + all_hits * 1.0) / denom
            if q_low and q_low in rec["label"].lower():
                score += 4.0
            if score > 0 or not q_toks:
                scored.append((score, rec))

        scored.sort(key=lambda x: (-x[0], len(x[1]["label"]), x[1]["id"]))
        cap = max(1, min(int(limit or _DEFAULT_BROWSE_LIMIT), _MAX_BROWSE_LIMIT))
        matches = []
        for score, rec in scored[:cap]:
            lbl = rec["label"]
            item: dict[str, Any] = {
                "id": rec["id"],
                "type": rec["type"],
                "label": lbl[:140] + ("..." if len(lbl) > 140 else ""),
                "concept_count": len(rec["concepts"]),
                "triple_count": len(rec["triples"]),
                "matched_tokens": sorted(q_toks & rec["_all_tokens"])[:8],
                "score": round(score, 2),
            }
            if not self.catalog_only:
                item["induced_concepts"] = rec["concepts"][:6]
                item["sample_triples"] = self._rank_triples(rec, q_toks, 4)
            matches.append(item)
        return {
            "query": query,
            "kind": k_low,
            "mode": "catalog_only" if self.catalog_only else "inline_detail",
            "matches": matches,
            "returned": len(matches),
            "total_matches": len(scored),
            "truncated": len(scored) > len(matches),
            "total_nodes": len(self.nodes),
        }

    def _resolve(
        self,
        mentions: list[str],
        context: str = "",
        *,
        passage_offset: int | None = None,
        passage_list_offset: int = 0,
        passage_limit: int = 2,
        triple_offset: int = 0,
        triple_limit: int = 15,
    ) -> dict[str, Any]:
        ctx_toks = _tokens(context)
        all_mentions = [str(m).strip() for m in (mentions or []) if str(m).strip()]
        active_mentions = all_mentions[:_MAX_MENTIONS_PER_CALL]
        deferred_mentions = all_mentions[_MAX_MENTIONS_PER_CALL:]

        resolved: list[dict[str, Any]] = []
        unresolved: list[str] = []
        seen: set[str] = set()
        t_off = max(0, int(triple_offset))
        t_lim = max(1, min(int(triple_limit), 50))
        p_off = max(0, int(passage_list_offset))
        p_lim = max(1, min(int(passage_limit), 10))

        for m_raw in active_mentions:
            m_low = m_raw.lower()
            m_toks = _tokens(m_raw)
            rank_toks = m_toks | ctx_toks

            chosen: list[dict[str, Any]] = []
            if m_low in self.by_short_id:
                chosen = [self.by_short_id[m_low]]
            elif m_raw in self.nodes:
                chosen = [self.nodes[m_raw]]
            else:
                cands: list[tuple[float, dict[str, Any]]] = []
                for rec in self.nodes.values():
                    s = 0.0
                    if rec["label"].lower() == m_low:
                        s += 12.0
                    elif m_low and m_low in rec["label"].lower():
                        s += 5.0
                    denom = max(1.0, (len(rec["_all_tokens"]) ** 0.25))
                    s += (len(m_toks & rec["_label_tokens"]) * 3.0 + len(m_toks & rec["_all_tokens"]) * 1.0) / denom
                    if s > 0 and ctx_toks:
                        s += 0.5 * len(ctx_toks & rec["_all_tokens"]) / denom
                    if s > 0:
                        cands.append((s, rec))
                cands.sort(key=lambda x: (-x[0], len(x[1]["label"]), x[1]["id"]))
                chosen = [rec for _, rec in cands[:2]]

            if not chosen:
                unresolved.append(m_raw)
                continue

            for rec in chosen:
                if rec["nid"] in seen:
                    continue
                seen.add(rec["nid"])
                passage_objs: list[dict[str, Any]] = []
                if rec["type"] == "passage":
                    all_pids = [rec["nid"]]
                    win = _slice_passage(rec["label"], rank_toks, offset=passage_offset)
                    win["id"] = rec["id"]
                    passage_objs.append(win)
                    passages_total = 1
                    passages_truncated = False
                    passages_next_offset = None
                else:
                    all_pids = [pid for pid in rec["passages"] if pid in self.passages]
                    passages_total = len(all_pids)
                    for pid in all_pids[p_off : p_off + p_lim]:
                        win = _slice_passage(self.passages[pid], rank_toks, offset=passage_offset)
                        win["id"] = self.passage_short_ids.get(pid, pid)
                        passage_objs.append(win)
                    passages_truncated = (p_off + len(passage_objs)) < passages_total
                    passages_next_offset = (p_off + len(passage_objs)) if passages_truncated else None

                ranked_tr = self._rank_triples(rec, rank_toks, t_lim, offset=t_off)
                tr_trunc = (t_off + len(ranked_tr)) < len(rec["triples"])
                concepts_slice = rec["concepts"][:12]
                entry: dict[str, Any] = {
                    "mention": m_raw,
                    "id": rec["id"],
                    "label": rec["label"][:300] if rec["type"] == "passage" else rec["label"],
                    "type": rec["type"],
                    "induced_concepts": concepts_slice,
                    "concepts_total": len(rec["concepts"]),
                    "concepts_truncated": len(rec["concepts"]) > len(concepts_slice),
                    "triples": ranked_tr,
                    "triples_total": len(rec["triples"]),
                    "triples_offset": t_off,
                    "triples_returned": len(ranked_tr),
                    "triples_truncated": tr_trunc,
                    "source_passages": passage_objs,
                    "passages_total": passages_total,
                    "passages_offset": 0 if rec["type"] == "passage" else p_off,
                    "passages_returned": len(passage_objs),
                    "passages_truncated": passages_truncated,
                }
                if tr_trunc:
                    entry["triples_next_offset"] = t_off + len(ranked_tr)
                if passages_next_offset is not None:
                    entry["passages_next_offset"] = passages_next_offset
                resolved.append(entry)
        return {
            "resolved": resolved,
            "unresolved": unresolved,
            "deferred_mentions": deferred_mentions,
        }

    def execute(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "browse_semantics":
            return self._browse(
                query=str(args.get("query", "")),
                kind=str(args.get("kind", "all")),
                limit=int(args.get("limit", _DEFAULT_BROWSE_LIMIT) or _DEFAULT_BROWSE_LIMIT),
            )
        if tool_name == "resolve_semantics":
            mentions = args.get("mentions") or []
            if isinstance(mentions, str):
                mentions = [mentions]
            poff_raw = args.get("passage_offset")
            poff = int(poff_raw) if poff_raw is not None else None
            return self._resolve(
                mentions=[str(m) for m in mentions],
                context=str(args.get("context", "")),
                passage_offset=poff,
                passage_list_offset=int(args.get("passage_list_offset", 0) or 0),
                passage_limit=int(args.get("passage_limit", 2) or 2),
                triple_offset=int(args.get("triple_offset", 0) or 0),
                triple_limit=int(args.get("triple_limit", 15) or 15),
            )
        return {"error": f"Unknown tool: {tool_name}"}
