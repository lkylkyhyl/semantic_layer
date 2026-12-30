"""Project a sanitized Ossie agent view into a lookup contract for the T2 MCP arm."""
from collections import defaultdict
import re

import yaml

from witnessgraph.compiler.ob import CARDINALITY
from .eval_27b_ob_t2 import _parse_eob_ext, _sql_text

_CARDS = {label: code for code, label in CARDINALITY.items()}
_QUOTED = r"'(?:[^']|'')*'"
_ENUM = re.compile(rf"value\s+IN\s*\(\s*{_QUOTED}(?:\s*,\s*{_QUOTED})*\s*\)", re.I)


def _annotations(ontology, mapping):
    concepts = {c["concept"]: c for c in ontology["ontology"]}
    fields = defaultdict(list)
    for entry in mapping["concept_mappings"]:
        concept = concepts[entry["concept"]]
        for obj in entry.get("object_mappings", ()):
            if "expression" in obj:
                fields[obj["expression"]].append(concept)
    return fields


def _fields(table, extra, annotations):
    parse = extra.get("parse", {})
    names = parse.get("names", []) if parse.get("header") is False else []
    positions = {v: i for i, v in enumerate(names)} if len(set(names)) == len(names) else {}
    anchors = {a["internal_safe_name"]: a["raw_header"] for a in extra.get("column_anchors", ())}
    for field in table["fields"]:
        col = field["name"]
        ref = f"{table['name']}.{col}"
        expr = _sql_text(field["expression"])
        info = dict(expression=expr, **_parse_eob_ext(field))
        aliases = [col]
        if re.fullmatch(r'"(?:[^"]|"")*"', expr):
            reader = expr[1:-1].replace('""', '"')
            info["header"] = anchors.get(col) or reader
            aliases.append(info["header"])
            if reader in positions:
                info["iloc"] = positions[reader]
        if field.get("label"):
            aliases.append(field["label"])
        for concept in annotations[ref]:
            aliases.append(concept["concept"])
            if rules := concept.get("requires"):
                info.setdefault("requires", []).extend(rules)
        rules = info.get("requires", ())
        if len(rules) == 1 and _ENUM.fullmatch(rules[0]):
            info["allowed_values"] = [s[1:-1].replace("''", "'") for s in re.findall(_QUOTED, rules[0])]
        yield col, dict(name=ref, dtype=field["datatype"], aliases=list(dict.fromkeys(aliases)),
                        description=field.get("description", ""), binding=info)


def ontology_contract(directory, files):
    """The exported view carries published structure. No evaluator, raw T1 or native annotations enter."""
    docs = {name.split(".")[-2]: yaml.safe_load((directory/name).read_text()) for name in files}
    model = docs["semantic_model"]
    annotations = _annotations(docs["ontology"], docs["mapping"])
    sources, nodes, catalog = [], [], []
    scans, cols = {}, {}

    def node(op, *args, **metadata):
        key = f"n{len(nodes)}"
        nodes.append(dict(id=key, op=op, args=list(args), **metadata))
        return key

    for ds in model["datasets"]:
        name, extra = ds["name"], _parse_eob_ext(ds)
        sid = f"s{len(sources)}"
        sources.append(dict(id=sid, name=name, fields=[f["name"] for f in ds["fields"]],
                            scope="published_model", checks=["published"]))
        scans[name] = node("SCAN", sid)
        reader = {k: v for k, v in extra["parse"].items() if k != "names"}
        binding = dict(source=extra["raw"], parse=reader, kind=extra["source_kind"], scope="published_model")
        scope = ("physical_dataset", "family_members", "member_key", "key_translations", "identity_kind",
                 "identity_scope", "occurrence_key", "completeness", "accepted_rows")
        binding.update({k: extra[k] for k in scope if k in extra})
        if layout := extra.get("logical_layout"):
            binding["layout"] = layout["kind"]
        catalog.append(dict(id=scans[name], kind="mapping", name=name, binding=binding))
        for col, item in _fields(ds, extra, annotations):
            key = node("COL", scans[name], col, dtype=item["dtype"])
            cols[name, col] = key
            catalog.append(dict(id=key, kind="term", **item))
        unique = ds.get("primary_key") or next(iter(ds.get("unique_keys", ())), ())
        node("REF", scans[name], kind="entity", key=[cols[name, c] for c in unique], checks=["published"])

    for relation in model.get("relationships", ()):
        a, b = relation["from"], relation["to"]
        extra = _parse_eob_ext(relation)
        if extra["join_type"] != "equi":
            # A key-only edge would silently discard the residual predicate.
            root = node("LIT", extra["condition"], checks=["predicate"])
            catalog.append(dict(id=root, name=relation["name"], aliases=[a, b], kind="constraint", binding=extra))
            continue
        pairs = zip(relation["from_columns"], relation["to_columns"], strict=True)
        terms = [node("EQ", cols[a, x], cols[b, y]) for x, y in pairs]
        pred = terms[0] if len(terms) == 1 else node("AND", *terms)
        join = node("JOIN", "INNER", scans[a], scans[b], pred)
        root = node("REF", join, kind="relationship", cardinality=_CARDS[extra["cardinality"]],
                    binding="SELF_REFERENCE" if a == b else "DIRECT_JOIN", checks=["published"])
        catalog.append(dict(id=root, name=relation["name"], aliases=[a, b], kind="relation", binding=extra))
    for rule in _parse_eob_ext(docs["mapping"]).get("conditional_mappings", ()):
        root = node("LIT", rule["when"], checks=["predicate"])
        catalog.append(dict(id=root, name=rule["target"], kind="constraint", binding=rule,
                            aliases=list(rule["roles"].values())))
    for metric in model.get("metrics", ()):
        sql = _sql_text(metric["expression"])
        root = node("LIT", sql, kind="metric", checks=["inferred"])
        catalog.append(dict(id=root, name=metric["name"], kind="constraint", description=sql,
                            binding=dict(sql=sql, **_parse_eob_ext(metric))))
    checks = [dict(id="published", status="OBSERVED", scope="published_model"),
              dict(id="predicate", status="UNOBSERVABLE", reason="Verify the full predicate on the data."),
              dict(id="inferred", status="UNOBSERVABLE", reason="Check the inferred metric at the requested grain.")]
    return dict(schema="wg-contract-1", sources=sources, nodes=nodes, catalog=catalog, checks=checks)
