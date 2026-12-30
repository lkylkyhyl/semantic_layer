"""Structural diagnostics on field sets. No model, class lexicon or ontology lookup."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
import json


@dataclass
class Prediction:
    fields: set
    groups: dict
    projections: dict
    edges: set
    diagnostics: dict


def project(graph):
    """Read only realized native roots, never solver alternatives or labels."""
    index = {v["id"]: v for v in graph["objects"]}
    views = [index[r] for r in graph["roots"] if r.startswith("View:")]
    physical = {v["id"]: index[v["q"]]["args"][0] for v in views if v["kind"] == "physical"}
    by_owner = defaultdict(dict)
    counts = Counter()
    for key, f in index.items():
        if key.startswith("FieldRef:") and f["owner"] in physical.values():
            by_owner[f["owner"]][f["name"]] = f["raw"]
            counts[f["raw"]] += 1
    fields = {f for f, n in counts.items() if f and n == 1}
    groups, projections, edges = {}, {}, set()
    diagnostics = Counter(duplicate_or_blank=sum(n for f, n in counts.items() if not f or n > 1))
    entities = {}
    for view in views:
        kind = view["kind"]
        q = index[view["q"]]
        if kind == "entity" and q["op"] == "SCAN":
            owner = q["args"][0]
            entities[owner] = view["id"]
            groups[view["id"]] = set(by_owner[owner].values()) & fields
        if kind == "ENTITY_PROJECTION" and q["op"] == "PROJECT":
            slot = index[dict(view["slots"])["entity_bundle"]]
            if slot["exposure"] not in ("DIRECT", "CONDITIONAL"):
                diagnostics["unpublished_projection"] += 1
                continue
            scan, plan = map(index.__getitem__, q["args"])
            names = json.loads(plan["value_json"])
            columns = by_owner[scan["args"][0]]
            projections[view["id"]] = {columns[n] for n in names} & fields
        if kind in ("SAME_ROW_RELATION", "association") or view.get("binding") == "GUARDED_CONSTANT":
            diagnostics["undirected_or_nonentity_roles"] += 1
    # The residual scan is an explicit evaluation convention, not a new WG view.
    allocated = set().union(*projections.values())
    groups = {k: v - allocated for k, v in groups.items() if v - allocated}
    groups.update(projections)

    def endpoint(key):
        return entities.get(physical.get(key), key)

    for view in views:
        if view["kind"] != "relationship":
            continue
        slot = index[dict(view["slots"])["join_key"]]
        if slot["exposure"] not in ("DIRECT", "CONDITIONAL"):
            diagnostics["unpublished_relationship"] += 1
            continue
        roles = dict(view["roles"])
        a, b = endpoint(roles["src"]), endpoint(roles["dst"])
        edges.add((a, b))
        if a not in groups or b not in groups:
            diagnostics["unbound_endpoint_edges"] += 1
    return Prediction(fields, groups, projections, edges, dict(diagnostics))


def prf(tp, predicted, reference):
    return dict(tp=tp, predicted=predicted, reference=reference,
                precision=tp / predicted if predicted else None,
                recall=tp / reference if reference else None,
                f1=2 * tp / (predicted + reference) if predicted + reference else None)


def pairs(groups):
    return {p for fields in groups.values() for p in combinations(sorted(fields), 2)}


def align(pred, gold):
    """Mutual unique best Jaccard >= 1/2. Abstain on ties in either direction."""
    scores = {(a, b): Fraction(len(x & y), len(x | y))
              for a, x in pred.items() for b, y in gold.items() if x & y}

    def unique(reverse):
        hits = defaultdict(list)
        for (a, b), s in scores.items():
            if s >= Fraction(1, 2):
                k, v = (b, a) if reverse else (a, b)
                hits[k].append((s, v))
        best = {}
        for k, options in hits.items():
            top = max(s for s, _ in options)
            winners = [v for s, v in options if s == top]
            if len(winners) == 1:
                best[k] = winners[0]
        return best

    left, right = unique(False), unique(True)
    return {a: b for a, b in left.items() if right.get(b) == a}


def restrict(groups, scope):
    return {k: v & scope for k, v in groups.items() if v & scope}


def compare(pred, gold):
    anchors = gold["anchors"]
    scope = set().union(*anchors.values())
    groups = restrict(pred.groups, scope)
    explicit = restrict(pred.projections, scope)
    edges = gold["edges"]
    observed = {(a, b) for a, b in edges if a in anchors and b in anchors}
    match = align(groups, anchors)
    matched_edges = {(match[a], match[b]) for a, b in pred.edges if a in match and b in match}
    aligned_gold = {(a, b) for a, b in observed if a in match.values() and b in match.values()}
    hit = len(matched_edges & observed)
    metrics = dict(endpoint_alignment=prf(len(match), len(groups), len(anchors)),
                   directed=prf(hit, len(pred.edges), len(observed)),
                   directed_aligned_only=prf(hit, len(matched_edges), len(aligned_gold)))

    def pair_metric(key, p, g):
        x, y = pairs(p), pairs(g)
        metrics[key] = prf(len(x & y), len(x), len(y))

    pair_metric("same_uri", groups, anchors)
    pair_metric("same_uri_projection_only", explicit, anchors)
    # One-hop support is a separate structural proxy. A field with several
    # possible implicit neighbours cannot establish an exclusive owner.
    neighbours = defaultdict(set)
    for a, b in edges:
        for key, other in ((a, b), (b, a)):
            if key in anchors and other in gold["implicit"]:
                for f in anchors[key]:
                    neighbours[f].add(other)
    owners = defaultdict(set)
    for f, nodes in neighbours.items():
        if len(nodes) == 1:
            owners[next(iter(nodes))].add(f)
    owner_scope = set().union(*owners.values())
    pair_metric("same_implicit_neighbour", restrict(groups, owner_scope), owners)
    pair_metric("same_implicit_neighbour_projection_only", restrict(explicit, owner_scope), owners)
    supported = {k: v for k, v in owners.items() if len(v) >= 2}
    recovered = {a: b for a, b in align(explicit, supported).items()
                 if len(explicit[a] & supported[b]) >= 2}
    metrics["implicit_projection_overlap"] = prf(len(recovered), len(explicit), len(supported))
    counts = dict(gold["counts"])
    counts.update(physical_exact=len(pred.fields & gold["headers"]),
                  scorable_recovered=len(scope & pred.fields),
                  scorable_grouped=len(set().union(*groups.values())),
                  scorable_projected=len(set().union(*explicit.values())),
                  prediction_groups=len(pred.groups), groups_in_scope=len(groups),
                  aligned_nodes=len(match), predicted_edges=len(pred.edges),
                  gold_edges_both_aligned=len(aligned_gold), aligned_predicted_edges=len(matched_edges),
                  gold_edges_both_visible=len(observed), implicit_with_neighbour=len(set().union(*neighbours.values())),
                  implicit_unique_owner=len(owners), implicit_two_fields=len(supported),
                  fields_multiple_neighbours=sum(len(s) > 1 for s in neighbours.values()),
                  fields_unique_neighbour=len(owner_scope), implicit_projection_hits=len(recovered),
                  comparable_owner_pairs=len(owner_scope) * (len(owner_scope) - 1) // 2,
                  **pred.diagnostics)
    return dict(counts=counts, metrics=metrics, aligned=match, implicit_overlap=recovered,
                unique_neighbours={k: sorted(v) for k, v in owners.items()},
                recovered_fields=sorted(scope & pred.fields), groups={k: sorted(v) for k, v in groups.items()},
                directed_predictions=sorted(pred.edges))


def summarize(rows):
    counts = Counter()
    for row in rows:
        counts.update(row["counts"])
    metrics = {}
    for key in (rows[0]["metrics"] if rows else ()):
        values = [r["metrics"][key] for r in rows]
        micro = prf(*(sum(v[k] for v in values) for k in ("tp", "predicted", "reference")))
        defined = [v["f1"] for v in values if v["f1"] is not None]
        positives = [v["f1"] for v in values if v["reference"]]
        metrics[key] = dict(micro=micro, defined_f1_units=len(defined),
                            positive_reference_macro_f1=sum(positives) / len(positives) if positives else None,
                            macro_f1=sum(defined) / len(defined) if defined else None,
                            no_reference_units=sum(not v["reference"] for v in values))
    return dict(scored=len(rows), counts=dict(counts), metrics=metrics)
