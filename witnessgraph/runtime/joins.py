"""Read equijoins and entity keys from a released contract without querying its data."""
from collections import defaultdict
from dataclasses import dataclass, replace
from heapq import heappop, heappush
from pathlib import Path

from .catalog import WitnessGraphLayer


@dataclass(frozen=True, order=True)
class Join:
    left: str
    right: str
    pairs: tuple[tuple[str, str], ...]
    cardinality: str
    root: str
    checks: tuple[str, ...]
    scope: str
    sql_parameters: tuple[tuple[str, str], ...] = ()

    def reverse(self):
        return replace(self, left=self.right, right=self.left, pairs=tuple((b, a) for a, b in self.pairs),
                       cardinality=self.cardinality[::-1])

    @property
    def label(self):
        return {"NU": "N:1", "UN": "1:N", "NN": "M:N", "UU": "1:1"}[self.cardinality]

    @property
    def fanout(self):
        """Which input's measures can be repeated by matching the other bag?"""
        return tuple(side for side, other in zip((self.left, self.right), self.cardinality[::-1])
                     if other == "N")

    def describe(self):
        data = dict(left=self.left, right=self.right, on=self.pairs, cardinality=self.label,
                    may_repeat=self.fanout, root=self.root, checks=self.checks, scope=self.scope)
        if self.sql_parameters:
            data.update(status="NEEDS_PARAMS", sql_bag_params=dict(self.sql_parameters))
        return data


def adjacency(edges):
    neighbors = defaultdict(list)
    for edge in sorted(edges):
        neighbors[edge.left].append(edge)
        if edge.left != edge.right:
            neighbors[edge.right].append(edge.reverse())
    return neighbors


def path(neighbors, start, end):
    """Prefer short paths without an M:N edge or two detail branches at a shared parent."""
    queue = [(0, (), start, False)]
    seen = set()
    while queue:
        cost, chain, table, many = heappop(queue)
        if table == end:
            return chain
        if (table, many) in seen:
            continue
        seen.add((table, many))
        for edge in neighbors.get(table, ()):
            joint_many = many or edge.cardinality[0] == "N"
            if (edge.right, joint_many) in seen:
                continue
            cross_product = joint_many and edge.cardinality[1] == "N"
            step = 1 + 2 * cross_product + (edge.scope == "sample")
            heappush(queue, (cost + step, chain + (edge,), edge.right, joint_many))
    return ()


def _pairs(nodes, columns, predicate, left, right):
    """An incomplete conjunction is never a usable join condition."""
    pairs = []
    todo = [predicate]
    while todo:
        node = nodes[todo.pop()]
        if node["op"] == "AND":
            todo.extend(reversed(node["args"]))
            continue
        if node["op"] != "EQ" or not all(a in columns for a in node["args"]):
            return ()
        (a, x), (b, y) = (columns[i] for i in node["args"])
        if (a, b) == (left, right):
            pairs.append((x, y))
        elif (a, b) == (right, left):
            pairs.append((y, x))
        else:
            return ()
    return tuple(pairs)


# A plain SQL equality returns all matching rows, with no implicit reducer or DISTINCT.
_SQL_BAG = dict(null_policy="SQL3VL", multiplicity="ALL_MATCHES",
                deduplication="NONE", multi_match_reducer="KEEP_BAG")


def _join_parameters(layer, root, join):
    """Resolve only the join's own SQL bag policies. Never fill a key, cardinality or filter."""
    payload = layer._payload([root], {})
    if payload["executable"]:
        return ()
    policies = join.get("policies", {})
    params = {}
    for param in payload["params"]:
        name = param.get("name")
        if param["id"] not in payload["missing_params"] or name not in _SQL_BAG:
            continue
        if name not in policies or param.get("slot") != policies[name] or _SQL_BAG[name] not in param.get("domain", ()):
            return None
        params[param["id"]] = _SQL_BAG[name]
    if params and layer._payload([root], params)["executable"]:
        return tuple(params.items())


class JoinGraph:
    def __init__(self, contract, *, layer=None):
        layer = layer or WitnessGraphLayer(contract)
        sources = {s["id"]: s for s in contract["sources"] if s.get("kind") != "TEXT_RESOURCE"}
        self.tables = {s["name"]: s for s in sources.values()}
        self.names = defaultdict(set)
        for name in self.tables:
            for alias in (name, Path(name).stem):
                self.names[alias.casefold()].add(name)
        self.keys = {}
        self.entities = {}
        self.edges = []
        nodes = {n["id"]: n for n in contract["nodes"]}
        checks = {c["id"]: c for c in contract.get("checks", ())}
        scans = {i: sources[n["args"][0]]["name"] for i, n in nodes.items()
                 if n.get("op") == "SCAN" and n["args"][0] in sources}
        self.columns = {i: (scans[n["args"][0]], n["args"][1]) for i, n in nodes.items()
                        if n.get("op") == "COL" and n["args"][0] in scans}
        for node in nodes.values():
            if node.get("op") != "REF" or node.get("guard") or node.get("unresolved"):
                continue
            proof = tuple(node.get("checks", ()))
            child = node["args"][0]
            if node.get("kind") == "entity" and child in scans:
                table = scans[child]
                if label := node.get("label"):
                    self.names[label.casefold()].add(table)
                    self.entities[table] = label
                keys = node.get("key", ())
                if proof and keys and layer._payload([node["id"]], {})["executable"]:
                    if all(k in self.columns and self.columns[k][0] == table for k in keys):
                        self.keys[table] = tuple(self.columns[k][1] for k in keys)
            if not proof or node.get("binding") not in ("DIRECT_JOIN", "SELF_REFERENCE"):
                continue
            join = nodes[child]
            card = node.get("cardinality")
            if join.get("op") != "JOIN" or card not in ("UU", "UN", "NU", "NN"):
                continue
            params = _join_parameters(layer, node["id"], join)
            if params is None:
                continue
            _, a, b, predicate = join["args"]
            if a not in scans or b not in scans:
                continue
            left, right = scans[a], scans[b]
            pairs = _pairs(nodes, self.columns, predicate, left, right)
            if not pairs:
                continue
            scope = "contract"
            if any(self.tables[t].get("completeness") == "SAMPLE" for t in (left, right)):
                scope = "sample"
            elif any(checks[c].get("scope") == "published_model" for c in proof):
                scope = "published_model"
            self.edges.append(Join(left, right, pairs, card, node["id"], proof, scope, params))
        self.neighbors = adjacency(self.edges)

    def find(self, name):
        if name in self.tables:
            return name
        matches = self.names.get(name.casefold(), set())
        return next(iter(matches)) if len(matches) == 1 else None
