"""Offline only. CSV headers and four annotation files, no ontology or descriptions."""
import csv
from collections import Counter, defaultdict
import json
import re

from .common import digest


def headers(path):
    # Fixed dialect set and deterministic tie order, independent of the annotations.
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = []
        for sep in (",", ";", "\t", "|"):
            stream.seek(0)
            rows.append((next(csv.reader(stream, delimiter=sep)), sep))
        return max(rows, key=lambda item: len(item[0]))


def turtle(raw):
    from rdflib import Graph
    from rdflib.plugins.parsers.notation3 import BadSyntax
    try:
        return Graph().parse(data=raw, format="turtle"), 0
    except BadSyntax:
        # Turtle PN_LOCAL requires escaped parentheses. Preserve IRIs and strings.
        token = re.compile(r'''(?s)""".*?"""|\x27{3}.*?\x27{3}|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|<[^>]*>|\#[^\n]*|(?<!\S)(?:vcslam|plasma):[^\s;,"']+''')
        def escape(m):
            if m[0].startswith(("vcslam:", "plasma:")):
                return re.sub(r"(?<!\\)([()])", r"\\\1", m[0])
            return m[0]
        text = raw.decode("utf-8-sig")
        fixed = token.sub(escape, text)
        if text == fixed:
            raise
        return Graph().parse(data=fixed, format="turtle"), len(fixed) - len(text)


def bind(columns, aliases, mapping, ignored, labels, nodes):
    """Only an injective CSV -> JSON label -> (path, typed URI) chain anchors a field."""
    candidates = defaultdict(set)
    for m in mapping:
        candidates[m["originalLabel"]].add((tuple(m.get("path") or []), m["concept"]))
    freq = Counter(columns)
    dest = Counter(aliases.get(k) for k in columns)
    accepted, excluded = {}, Counter()
    for key in columns:
        label = aliases.get(key)
        if not key or freq[key] != 1:
            reason = "blank_or_duplicate_header"
        elif not label:
            reason = "missing_alias"
        elif label in ignored or key in ignored:
            reason = "ignored"
        elif dest[label] != 1:
            reason = "alias_collision"
        elif not candidates.get(label):
            reason = "no_mapping"
        elif len(candidates[label]) != 1:
            reason = "ambiguous_role_or_path"
        else:
            path, uri = next(iter(candidates[label]))
            if uri not in nodes or label not in labels.get(uri, ()):
                reason = "ttl_disagreement"
            else:
                accepted[key] = (uri, label, path)
                continue
        excluded["excluded_" + reason] += 1
    return accepted, excluded


def load_reference(root, unit):
    from rdflib import RDF, URIRef
    csv_path = root / "rawdata_csv_samples" / (unit + ".csv")
    paths = dict(ttl=root / "semantic_models" / (unit + ".ttl"),
                 mapping=root / "mappings" / (unit + "_mapped_attributes.json"),
                 aliases=root / "csv_json_mappings" / (unit + ".json"),
                 ignored=root / "ignored_attributes" / (unit + "_unmapped_attributes.json"))
    if any(p.resolve() != p for p in [csv_path, *paths.values()]):
        raise PermissionError("linked reference")
    raw = {k: p.read_bytes() for k, p in paths.items()}
    columns, sep = headers(csv_path)
    mappings, aliases, ignored = (json.loads(raw[k]) for k in ("mapping", "aliases", "ignored"))
    graph, escaped = turtle(raw["ttl"])
    ns = dict(graph.namespaces())
    plasma, vc = str(ns["plasma"]), str(ns["vcslam"])
    labels, types = defaultdict(set), defaultdict(set)
    edges = set()
    relations = 0
    for s, p, o in graph:
        if p == RDF.type and isinstance(o, URIRef) and str(o).startswith(plasma):
            types[str(s)].add(str(o))
        elif str(p) == vc + "originalLabel":
            labels[str(s)].add(str(o))
        elif str(p).startswith(plasma) and isinstance(o, URIRef):
            edges.add((str(s), str(o)))
            relations += 1
    nodes = set(types)
    typed = {(a, b) for a, b in edges if a in nodes and b in nodes}
    anchors = defaultdict(set)
    accepted, excluded = bind(columns, aliases, mappings, set(ignored), labels, nodes)
    for field, (uri, _, _) in accepted.items():
        anchors[uri].add(field)
    mapped = {m["concept"] for m in mappings}
    implicit = nodes - mapped - set(labels)
    distinct = {(m["concept"], m["originalLabel"], tuple(m.get("path") or [])) for m in mappings}
    visible = set(accepted.values())
    counts = dict(csv_columns=len(columns), unique_nonblank_headers=sum(
        1 for x, n in Counter(columns).items() if x and n == 1),
        mappings_total=len(mappings), distinct_mappings=len(distinct), visible_mappings=len(visible),
        nested_mappings=sum(bool(p) for _, _, p in distinct),
        nested_invisible_or_ambiguous=sum(bool(t[2]) for t in distinct - visible),
        ignored_entries=len(ignored), scorable_fields=len(accepted), typed_nodes=len(nodes),
        anchored_nodes=len(anchors), implicit_nodes=len(implicit),
        unanchored_explicit_nodes=len(nodes) - len(implicit) - len(anchors),
        reference_relations=relations, reference_pairs=len(edges), typed_pairs=len(typed),
        untyped_pairs=len(edges) - len(typed), escaped_parentheses=escaped, **excluded)
    return dict(headers=set(columns), anchors=dict(anchors), implicit=implicit, edges=typed,
                counts=counts, delimiter=sep, hashes={k: digest(v) for k, v in raw.items()})
