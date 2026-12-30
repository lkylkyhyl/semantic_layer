"""Small read-only tools over the same compiled catalog as readable_compact."""
from collections import defaultdict, deque
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ..config import BROWSE_CAP, RESOLVE_CAP
from ..runtime.catalog import SECTIONS, WitnessGraphLayer, _tokens
from ..runtime.joins import JoinGraph, adjacency, path
from ..runtime.readable import drift_warnings


def bind_tables(contract, names):
    """Project a packaged contract onto actual SQL tables, retaining complete witness closures."""
    layer = WitnessGraphLayer(contract)
    physical = {s["id"]: names[s["name"]] for s in contract["sources"] if s["name"] in names}
    if not names or len(set(physical.values())) != len(names):
        raise ValueError("Table bindings must identify distinct contract sources")
    keep, items = set(), []
    for item in contract["catalog"]:
        closure, _ = layer._closure([item.get("root", item["id"])])
        if not physical.keys().isdisjoint(closure):
            keep.update(closure)
            title = item["name"]
            for source, table in names.items():
                if title == source or title.startswith((source+".", source+" ")):
                    title = table + title[len(source):]
                    break
            items.append(dict(item, name=title))
    view = {key: [row for row in contract.get(key, ()) if row["id"] in keep] for key in SECTIONS}
    view["sources"] = [dict(s, name=physical.get(s["id"], s["name"])) for s in view["sources"]]
    return dict(contract, **view, catalog=items)


class LookupFailure(ValueError):
    """A correctable request from a tool caller."""


class Inputs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


Name = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]
Pair = Annotated[list[Name], Field(min_length=2, max_length=2)]
Scalar = str | bool | int | float | None


class Overview(Inputs):
    query: str = ""
    kind: Literal["all", "constraint", "term", "relation", "mapping"] = "all"
    limit: int = Field(default=BROWSE_CAP, ge=1, le=BROWSE_CAP)
    offset: int = Field(default=0, ge=0, description="Table offset, or column offset for an exact table query.")


class Resolve(Inputs):
    mentions: list[Name] = Field(default_factory=list, max_length=RESOLVE_CAP)
    query: str = ""
    params: dict[str, Scalar] = Field(default_factory=dict)
    detail_offset: int = Field(default=0, ge=0)


Tables = Annotated[list[Name], Field(min_length=1, max_length=8)]


class Inspect(Inputs):
    tables: Tables
    offset: int = Field(default=0, ge=0, description="Path offset for additional join roles.")


class ProposedJoin(Inputs):
    left: Name
    right: Name
    on: list[Pair] = Field(min_length=1, description="All [left_column, right_column] equality pairs.")


class Aggregate(Inputs):
    table: Name
    column: Name = "*"
    op: Literal["sum", "count", "avg", "min", "max", "count_distinct"]


class Filter(Inputs):
    table: Name
    column: Name
    value: Scalar


class Plan(Inputs):
    tables: Tables
    joins: list[ProposedJoin] = Field(default_factory=list)
    aggregations: list[Aggregate] = Field(default_factory=list)
    filters: list[Filter] = Field(default_factory=list)


def _resolve(layer, mentions, params, detail_offset):
    answer = layer.resolve(mentions, dict(params=params, detail_offset=detail_offset))
    for key in answer["delivery"]["budget_dropped_roots"]:
        answer["item_states"][key] = dict(status="BLOCKED", next_action=(
            "Resolve fewer IDs or page through the table with wg_catalog_overview(query, offset)."))
    return answer


def _metrics(layer):
    arithmetic = {"SUM", "COUNT", "COUNT_ROWS", "AVG", "DIV", "RATIO", "ADD", "SUB", "MUL"}
    for item in layer._catalog.values():
        key = item.get("root", item["id"])
        node = layer._graph.get(key, {})
        if node.get("kind") not in ("document_contract", "metric"):
            continue
        closure, _ = layer._closure([key])
        if node["kind"] != "metric" and not any(layer._graph[k].get("op") in arithmetic for k in closure):
            continue
        state = _resolve(layer, [key], {}, 0)["item_states"][key]["status"]
        yield dict(id=item["id"], name=layer._names[item["id"]], status=state,
                   rowwise_verified=bool(node.get("rowwise_verified")))


def _risk(edge):
    left = ", ".join(x for x, _ in edge.pairs)
    right = ", ".join(y for _, y in edge.pairs)
    return (f"{edge.right} may repeat {edge.left} measures. For {edge.left} grain, filter on a distinct "
            f"set of matching keys or aggregate {edge.right} by ({right}) before joining to {edge.left} ({left}).")


def _first_fanout(graph, start):
    # Follow the joins in the proposed plan, including direct edges that a
    # shortest-path search would avoid. Never traverse a join back to its parent.
    queue = deque([start])
    seen = set()
    while queue:
        table = queue.popleft()
        if table in seen:
            continue
        seen.add(table)
        for edge in graph.get(table, ()):
            if edge.right in seen and edge.right != table:
                continue
            if edge.cardinality[1] == "N":
                return edge
            queue.append(edge.right)


class Catalog:
    def __init__(self, contract):
        if contract["schema"] != "wg-contract-1":
            raise ValueError("Expected wg-contract-1")
        self.layer = WitnessGraphLayer(contract, view="readable_compact")
        self.graph = JoinGraph(contract, layer=self.layer)
        self.index = [dict(id=i["id"], name=self.layer._names[i["id"]], kind=i["kind"])
                      for i in contract["catalog"]]
        self.metrics = list(_metrics(self.layer))
        self.params = {p["id"]: p for p in contract.get("params", ())}
        self.bindings = {i["id"]: i["binding"] for i in contract["catalog"] if "binding" in i}
        self.fields = {field: key for key, field in self.graph.columns.items()}
        self.scans = {self.layer._graph[n["args"][0]]["name"]: n["id"] for n in contract["nodes"]
                      if n.get("op") == "SCAN"}
        self.rules = defaultdict(list)
        self.drift = {}
        for n in contract["nodes"]:
            field = n.get("roles", {}).get("field")
            if field in self.graph.columns and "drift" in n:
                self.rules[self.graph.columns[field]].append(n)
                self.drift[n["id"]] = n["drift"]

    def _identifier(self, term):
        if term in self.layer._graph or term in self.layer._catalog:
            return term
        if table := self.graph.find(term):
            return self.scans[table]
        table, dot, column = term.rpartition(".")
        if dot:
            return self.fields.get((self.graph.find(table), column), term)
        return term

    def _search(self, query, kind="all", limit=BROWSE_CAP):
        if query and not any(kind == "all" or self.layer._catalog[key]["kind"] == kind
                             for word in _tokens(query) for key in self.layer._index.get(word, ())):
            return []
        return self.layer.browse(query, kind, limit)["items"]

    def _table(self, name):
        match = self.graph.find(name)
        if not match:
            raise LookupFailure(f"Unknown or ambiguous table {name!r}. Use a full name from wg_catalog_overview.")
        return match

    def _describe(self, name):
        table = self.graph.tables[name]
        data = dict(name=name, columns=len(table["fields"]), key=self.graph.keys.get(name))
        if name in self.graph.entities:
            data["entity"] = self.graph.entities[name]
        if scope := table.get("completeness") or table.get("scope"):
            data["scope"] = scope
        return data

    def overview(self, query="", kind="all", limit=BROWSE_CAP, offset=0):
        """Search names or concepts. Return catalog IDs, tables, keys, metrics and join topology."""
        items = self._search(query, kind, limit)
        tables = list(self.graph.tables)
        words = set(_tokens(query))
        if words:
            def score(name):
                fields = self.graph.tables[name]["fields"]
                return (name.casefold() == query.casefold(), len(words.intersection(_tokens(name))),
                        len(words.intersection(_tokens(" ".join(fields)))))
            tables.sort(key=score, reverse=True)
        table = self.graph.find(query)
        if table:
            selected = [table]
        else:
            selected = tables[offset:offset+limit]
        edges = [e for e in self.graph.edges if e.left in selected or e.right in selected]
        hits = {i["id"] for i in items}
        metrics = [m for m in self.metrics if not query or m["id"] in hits]
        overview = dict(table_count=len(tables), tables=[self._describe(t) for t in selected],
                        join_count=len(self.graph.edges), topology=[[e.left, e.label, e.right] for e in edges[:limit]],
                        metric_count=len(self.metrics), metrics=metrics[:limit], items=items)
        if table:
            fields = self.graph.tables[table]["fields"]
            overview["schema"] = {table: fields[offset:offset+64]}
            if len(fields) > offset+64:
                overview["next_offset"] = offset+64
        elif offset + limit < len(tables):
            overview["next_offset"] = offset+limit
        return overview

    def resolve(self, mentions, query, params, detail_offset):
        """Resolve IDs or exact terms, or search by query. Use each item's status, formula, rules and next_action."""
        if bool(mentions) == bool(query):
            raise LookupFailure("Supply either mentions or query.")
        candidates = []
        if query and self._identifier(query) in self.layer._graph:
            mentions = [self._identifier(query)]
        elif query:
            candidates = self._search(query)
            if not candidates:
                raise LookupFailure("No matching catalog entry. Try a field name or browse the catalog.")
            mentions = [i["id"] for i in candidates[:2]]
        else:
            mentions = [self._identifier(term) for term in mentions]
        for key, value in params.items():
            if key not in self.params:
                raise LookupFailure(f"Unknown parameter {key!r}. Use a parameter ID from resolve.")
            param = self.params[key]
            if "domain" in param and value not in param["domain"]:
                raise LookupFailure(f"{key} is outside its verified domain {param['domain']}.")
        answer = _resolve(self.layer, mentions, params, detail_offset)
        for term in mentions:
            if term in self.layer._graph or term in self.layer._catalog:
                continue
            options = [k for k, terms in self.layer._aliases.items() if term.casefold() in terms]
            if len(options) > 1:
                choices = [item for item in self.index if item["id"] in options]
                answer["item_states"][term] = dict(status="AMBIGUOUS", next_action="Choose a catalog ID.",
                                                   choices=choices[:BROWSE_CAP])
        if candidates:
            answer["search_matches"] = candidates
        roots = answer["roots"]
        if bindings := {r: self.bindings[r] for r in roots if r in self.bindings}:
            answer["bindings"] = bindings
        tables = dict.fromkeys(self.graph.columns[r][0] for r in roots if r in self.graph.columns)
        if readers := {t: self.bindings[self.scans[t]] for t in tables if self.scans[t] in self.bindings}:
            answer["readers"] = readers
        for root in roots:
            if root in self.drift:
                answer.setdefault("field_rules", {})[root] = self.drift[root]
            for rule in self.rules.get(self.graph.columns.get(root), ()):
                answer.setdefault("field_rules", {})[rule["id"]] = rule["drift"]
        return answer

    def inspect(self, tables, offset=0):
        """Inspect a table's incident joins or follow an ordered path across tables or entities. Check fanout both ways."""
        names = [self._table(t) for t in tables]
        paths, missing = [], []
        graph = self.graph.neighbors
        if len(names) == 1:
            paths = [[e] for e in graph.get(names[0], ())]
        for a, b in zip(names, names[1:]):
            direct = [e for e in graph.get(a, ()) if e.right == b]
            chain = path(graph, a, b)
            if chain and len(chain) > 1:
                paths.append(chain)
            paths.extend([e] for e in direct)
            if not direct and not chain:
                missing.append([a, b])
        page = paths[offset:offset+12]
        edges = [e for chain in page for e in chain]
        visited = dict.fromkeys([*names, *(e.right for e in edges)])
        advice = [_risk(x) for e in edges for x in (e, e.reverse()) if x.cardinality[1] == "N"]
        if any(e.sql_parameters for e in edges):
            advice.insert(0, "Conditional paths use SQL equality and all matches. Resolve each NEEDS_PARAMS "
                             "root with its sql_bag_params for that interpretation.")
        result = dict(tables=[self._describe(t) for t in visited],
                      paths=[[e.describe() for e in chain] for chain in page],
                      path_count=len(paths), no_verified_path=missing, guidance=list(dict.fromkeys(advice)),
                      scope="Equijoins only. Check nulls and unmatched rows before using an inner join.")
        if offset + len(page) < len(paths):
            result["next_offset"] = offset + len(page)
        return result

    def check(self, tables, joins, aggregations, filters):
        """Check a structured plan for missing keys, fanout and domain conflicts. No SQL is executed."""
        names = {self._table(name) for name in tables}
        issues, verified = [], []

        def component(name):
            table = self._table(name)
            if table not in names:
                raise LookupFailure(f"Include {name!r} in tables.")
            return table

        for join in joins:
            a, b = component(join["left"]), component(join["right"])
            pairs = {tuple(p) for p in join["on"]}
            options = [e for e in self.graph.neighbors.get(a, ()) if e.right == b]
            matched = next((e for e in options if set(e.pairs) == pairs), None)
            if matched:
                verified.append(matched)
                if matched.sql_parameters:
                    issues.append(dict(code="join_parameters", root=matched.root,
                                       sql_bag_params=dict(matched.sql_parameters)))
                if matched.scope == "sample":
                    issues.append(dict(code="sample_only", root=matched.root))
                if matched.scope == "published_model":
                    issues.append(dict(code="check_on_data", root=matched.root))
            else:
                partial = any(pairs < set(e.pairs) for e in options)
                issues.append(dict(code="partial_key" if partial else "unverified_join", left=a, right=b,
                                   expected=[e.pairs for e in options]))
        graph = adjacency(verified)
        start = min(names)
        if disconnected := sorted(t for t in names if t != start and not path(graph, start, t)):
            issues.append(dict(code="disconnected", tables=disconnected, from_table=start))
        for part in [*aggregations, *filters]:
            table, col = component(part["table"]), part["column"]
            if col not in self.graph.tables[table]["fields"] and not (col == "*" and part.get("op") == "count"):
                issues.append(dict(code="unknown_column", table=table, column=col))
                continue
            if part.get("op") in ("sum", "count", "avg") and (hazard := _first_fanout(graph, table)):
                issues.append(dict(code="fanout", aggregate=part, root=hazard.root, advice=_risk(hazard)))
            if "value" in part:
                binding = self.bindings.get(self.fields.get((table, col)), {})
                if "allowed_values" in binding and part["value"] not in binding["allowed_values"]:
                    issues.append(dict(code="outside_domain", filter=part, allowed=binding["allowed_values"]))
                elif "requires" in binding and "allowed_values" not in binding:
                    issues.append(dict(code="check_domain", filter=part, requires=binding["requires"]))
                for rule in self.rules.get((table, col), ()):
                    drift = rule["drift"]
                    if "allowed_values" in drift and part["value"] not in drift["allowed_values"]:
                        issues.append(dict(code="outside_domain", filter=part, root=rule["id"]))
                    elif part["value"] in drift.get("unobserved", ()):
                        issues.append(dict(code="unobserved_value", filter=part, root=rule["id"]))
                    elif warnings := list(drift_warnings(rule)):
                        issues.append(dict(code="check_domain", filter=part, root=rule["id"], warnings=warnings))
        return dict(status="review" if issues else "ok", issues=issues,
                    matched_joins=[e.describe() for e in verified],
                    scope="Static checks against this contract. Recheck coverage, nulls and filters on the data.")


TOOLS = {
    "wg_catalog_overview": (Overview, Catalog.overview),
    "wg_resolve_semantics": (Resolve, Catalog.resolve),
    "wg_inspect_joins": (Inspect, Catalog.inspect),
    "wg_check_query_plan": (Plan, Catalog.check),
}
