"""Small deterministic lexical catalog with whole-contract retrieval."""
from collections import Counter, defaultdict
from graphlib import TopologicalSorter
import json
from math import log
import re

from ..canonical import canonical_json
from ..config import BROWSE_CAP, RESOLVE_CAP, RESOLVE_LIMIT, RESOLVE_TARGET
from .parameters import valid_scalar
from .readable import Renderer, keywords, short, summary, title

VIEWS = ("raw","readable","readable_indexed")
READABLE_BYTES = 3*1024

SECTIONS = ("nodes", "sources", "params", "checks", "assumptions", "unresolved")
_TEXT = {"description", "evidence_text", "examples", "notes"}
_REFS = {"deps", "sources", "key", "grain", "guard", "checks", "policies", "roles", "args", "params", "assumptions",
         "unresolved", "reducer", "time_scope", "predicate", "inputs", "unit_conversion", "participation",
         "ratio_denominator", "multi_match_reducer", "slot","row_grain"}


_REQUIRED_REFS = {"args", "deps", "sources", "key", "grain", "guard", "checks", "params", "assumptions",
                  "unresolved", "predicate", "inputs", "unit_conversion"}


def size(payload):
    return len(json.dumps(payload, ensure_ascii=False, default=str))


def wire_bytes(payload):
    return len(json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"))


def _tokens(text):
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])"," ",str(text))
    return re.findall(r"[^\W_]+",words.casefold())


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)


def _rename(value, mapping):
    if isinstance(value, str):
        return mapping.get(value, value)
    if isinstance(value, (list, tuple)):
        return [_rename(x, mapping) for x in value]
    if isinstance(value, dict):
        return {k: _rename(v, mapping) for k, v in value.items()}
    return value


_ARG_REFS = {"LIT":slice(0),"CAST":slice(1),"ROUND":slice(1),"COL":slice(1),"JOIN":slice(1,None)}


def _arg_refs(node):
    if node.get("op") in ("DATE_PART","PERIOD_OF"):
        # Legacy readback puts the period first. New projections use §12's timestamp first.
        period = ("YEAR","QUARTER","MONTH","WEEK","DAY","DOY","HOUR")
        return slice(1,2) if str(node["args"][0]).upper() in period else slice(1)
    return _ARG_REFS.get(node.get("op"),slice(None))


def _rewrite(node, mapping):
    result = dict(node)
    for key in node.keys() & (_REFS | {"id"}):
        if key == "args":
            index = _arg_refs(node)
            result[key] = list(node[key])
            result[key][index] = _rename(node[key][index],mapping)
        else:
            result[key] = _rename(node[key], mapping)
    if node.get("kind",node.get("name")) in ("multi_match_reducer","ratio_denominator"):
        for key in node.keys() & {"selected","domain","value"}:
            result[key] = _rename(node[key],mapping)
    return result


def _budget(payload):
    """Remove prose, share common expressions, then shorten internal references."""
    if size(payload) <= RESOLVE_TARGET:
        return payload
    for section in SECTIONS:
        payload[section] = [{k: v for k, v in node.items() if k not in _TEXT} for node in payload[section]]
    if size(payload) <= RESOLVE_TARGET:
        return payload
    seen, alias, shared = {}, {}, []
    for node in payload["nodes"]:
        node = _rewrite(node, alias)
        key = canonical_json({k: v for k,v in node.items() if k != "id"})
        if key in seen and node["id"] not in payload["roots"]:
            alias[node["id"]] = seen[key]
        else:
            seen[key] = node["id"]
            shared.append(node)
    payload["nodes"] = shared
    for section in SECTIONS[1:]:
        payload[section] = [_rewrite(x, alias) for x in payload[section]]
    if size(payload) <= RESOLVE_TARGET:
        return payload
    reserved = {x["id"] for section in SECTIONS for x in payload[section]}
    mapping = {}
    for node in payload["nodes"]:
        key = node["id"]
        if key in payload["roots"]:
            continue
        new = f"_{len(mapping)}"
        while new in reserved:
            new = "_" + new
        mapping[key] = new
    for section in SECTIONS:
        payload[section] = [_rewrite(n, mapping) for n in payload[section]]
    return payload


def _dense(payload,summaries):
    """Factor repeated metadata. A RID REF over an anchored literal is
    equivalent to that literal. Never remove a requested or shared node."""
    nodes = {n["id"]:n for n in payload["nodes"]}
    refs = Counter(k for n in nodes.values() for role in n.keys() & _REFS for k in _strings(n[role]))
    document = any(n.get("kind")=="document_contract" for n in nodes.values())
    for n in list(nodes.values()):
        if n.get("op")=="REF" and n.get("dtype")=="RID":
            k = n["args"][0]
            src = nodes.get(k,{})
            if src.get("op")=="LIT" and refs[k]==1 and k not in payload["roots"]:
                n.update(src,id=n["id"])
                del nodes[k]
        for key in ("key","grain","sources"):
            if not n.get(key):
                n.pop(key,None)
        if "sources" in n:
            n["sources"] = list(dict.fromkeys(n["sources"]))
        slots = n.get("assumptions",[])+n.get("unresolved",[])
        if "policies" in n and set(n["policies"].values())==set(slots):
            n.pop("policies")
        if slots and all(any(p.get("slot")==s for s in slots) for p in payload["params"] if p["id"] in n.get("params",())):
            n.pop("params",None)
    # WG physical grain has one canonical occurrence locator per source.
    # Inline that locator by source ID, preserving ordered bag identity.
    physical = {k:n["sources"][0] for k,n in nodes.items() if n.get("dtype")=="RID"
                and n.get("args")==[["source","member","block","row","expansion"]]
                and len(n.get("sources",()))==1 and k not in payload["roots"]}
    for n in nodes.values():
        if n.get("grain") and set(n["grain"])<=physical.keys():
            grain = n.pop("grain")
            n["row_grain"] = [physical[k] for k in grain]
            refs.subtract(grain)
    payload["nodes"] = [n for k,n in nodes.items() if k not in physical or refs[k]]
    for s in payload["sources"]:
        s.pop("completeness",None)
        s.pop("checks",None)
        if len(summaries)==1 and "computation_steps" in next(iter(summaries.values())):
            # The plan lists the full column projection in sources_and_columns.
            s["fields"] = []
    for s in payload["assumptions"]:
        if s.get("kind")!="empty_collection_policy":
            s.pop("exposure",None)
            s.pop("state",None)
            if s.get("param")!="FIXED":
                s.pop("param",None)
        if not document and s.get("assumption_tag")=="PRESERVE_MATCH_BAG_V1":
            s.pop("assumption_tag")
        if document:
            s.setdefault("assumption_tag",None)
    for p in payload["params"]:
        if "slot" in p and p.get("policy")=="OVERRIDABLE":
            p.pop("value",None)
            p.pop("domain",None)
            if not document and p.get("name") in ("multiplicity","deduplication","multi_match_reducer"):
                p.pop("name")
                p.pop("policy")
    for data in summaries.values():
        if "computation_steps" in data:
            continue
        data["provenance"] = [short(p,48) if not i else p.split(" ",1)[0]
                              for i,p in enumerate(data["provenance"][:2])]
        policies = data["active_policies"]
        for role in ("join_key","view_active"):
            policies.pop(role,None)
        bag = [k for k,v in policies.items() if isinstance(v,str) and v.endswith(" PRESERVE_MATCH_BAG_V1")]
        if len(bag)>1:
            values = [policies.pop(k).split()[0] for k in bag]
            policies["multi_match_policy"] = "/".join(values)+" OVERRIDABLE PRESERVE_MATCH_BAG_V1"
    if wire_bytes(payload)>READABLE_BYTES and len(summaries)==1:
        data, = summaries.values()
        if "computation_steps" in data:
            for check in payload["checks"]:
                check.pop("reason",None)
            data["sources_and_columns"] = {k:",".join(v) for k,v in data["sources_and_columns"].items()}
        else:
            by_column = defaultdict(list)
            for name,fields in data["sources_and_columns"].items():
                for field in fields:
                    by_column[field].append(name)
            if by_column:
                data["sources_and_columns"] = [", ".join(names)+" → "+col for col,names in by_column.items()]
            for n in payload["nodes"]:
                if n.get("op")=="JOIN" and "assumptions" in n:
                    for role in ("deduplication","multiplicity"):
                        if any(s["id"] in n["assumptions"] and s.get("kind")==role and s.get("selected")==n.get(role)
                               for s in payload["assumptions"]):
                            n.pop(role,None)


class WitnessGraphLayer:
    def __init__(self, snapshot, view="raw", *, legacy=False):
        """The legacy API and immutable build gate use raw. Evaluation selects
        a presentation explicitly, without rebuilding or editing the snapshot."""
        if view not in VIEWS:
            raise ValueError("invalid contract view")
        if legacy:
            # Rebuild the complete lexical index and dependency order from
            # the original surface. Filtering after scoring changes IDF and
            # lets new aliases capture previously unambiguous mentions.
            snapshot = snapshot.get("legacy_snapshot", snapshot)
            snapshot = {**snapshot, **{
                section:[row for row in snapshot.get(section, ()) if row.get("introduced_in") != "v1.6"]
                for section in (*SECTIONS, "catalog")}}
        self.view = view
        self._citations = snapshot.get("citations",{})
        self._catalog = {row["id"]: row for row in snapshot.get("catalog", ())}
        self._graph = {}
        self._section = {}
        for section in SECTIONS:
            for row in snapshot.get(section, ()):
                key = row["id"]
                if key in self._graph:
                    raise ValueError(f"duplicate ID {key}")
                self._graph[key] = row
                self._section[key] = section
        self._deps = {}
        self._missing = {}
        for k, row in self._graph.items():
            refs = list(row.get("deps", ()))
            for name in row.keys() & _REFS - {"deps"}:
                val = row[name]
                if name == "args":
                    val = val[_arg_refs(row)]
                refs.extend(v for v in _strings(val) if name in _REQUIRED_REFS or v in self._graph)
            self._deps[k] = tuple(sorted(set(refs) & self._graph.keys()))
            self._missing[k] = sorted(set(refs) - self._graph.keys())
        self._order = tuple(TopologicalSorter(self._deps).static_order())
        for k in self._order:
            node = self._graph[k]
            if node.get("op") == "COL":
                rel, col = node["args"]
                scan = self._graph.get(rel, {})
                if scan.get("op") == "SCAN":
                    source = self._graph.get(scan["args"][0])
                    if source and col not in source["fields"]:
                        self._missing[k].append(f"{source['id']}.{col}")
        self._index = defaultdict(dict)
        self._lengths = {}
        self._aliases = {}
        self._names = {}
        renderer = Renderer(self._graph)
        for key, item in self._catalog.items():
            root = item.get("root",key)
            node = self._graph.get(root,{})
            self._names[key] = (item["name"] if view=="raw" else title(node,item["name"],renderer))
            aliases = [item["name"], *item.get("aliases", ())]
            words = _tokens(" ".join(aliases + [item.get("dtype", ""), item.get("kind", "")]))
            self._aliases[key] = {s.casefold() for s in (*aliases, self._names[key])}
            self._lengths[key] = len(words)
            weights = Counter(words)
            for word in _tokens(item.get("description","")):
                weights[word] += .25
            if view=="readable_indexed" and node:
                terms = keywords(node,self._closure([root])[0],self._graph,self._citations)
                for word in set(_tokens(" ".join(terms))):
                    weights[word] += 1
                if node.get("kind")=="computation_steps":
                    for word in _tokens(self._names[key]):
                        weights[word] += 2
            for word,count in weights.items():
                self._index[word][key] = count
        self._avg = sum(self._lengths.values()) / max(1, len(self._catalog)) or 1

    def manifest(self):
        counts = Counter(n.get("kind") for n in self._graph.values())
        formulas = 0
        for n in self._graph.values():
            if n.get("kind")!="document_contract":
                continue
            nodes = [self._graph[k] for k in self._closure([n["id"]])[0]]
            if (any(v.get("op") in ("SUM","COUNT","AVG","DIV","RATIO","ADD","SUB","MUL","COUNT_ROWS")
                    for v in nodes) and any(v.get("status") in ("OBSERVED","PASS") for v in nodes)
                    and not any(v.get("status") and v["status"] not in ("OBSERVED","PASS") for v in nodes)):
                formulas += 1
        nsrc = sum(v=="sources" for v in self._section.values())
        return (f"wg-contract-1 · {nsrc} sources · {formulas} replayed document_contract formulas · "
                f"{counts['collection_rule']} collection_rule, {counts['scalar_rule']} scalar_rule, "
                f"{counts['domain_review']} domain_review · {counts['computation_steps']} calculation plans\n"
                "Use browse_semantics(query, kind='all') for relevant constraint IDs, formulas and filter policies.\n"
                "Before writing SQL/Python, call resolve_semantics(mentions, context) on those constraints "
                "to check grain, defaults, drift and missing inputs.")

    def browse(self, query="", kind="all", limit=BROWSE_CAP):
        text, words = str(query).strip().casefold(), _tokens(query)
        scores = Counter()
        for word in words:
            posting = self._index.get(word, {})
            idf = log(1 + (len(self._catalog)-len(posting)+.5)/(len(posting)+.5))
            for key, tf in posting.items():
                scores[key] += idf * tf * 2.2 / (tf + 1.2*(.25+.75*self._lengths[key]/self._avg))
        def rank(key):
            row = self._catalog[key]
            bonus = 3*(text in self._aliases[key]) + int(row.get("dtype", "").casefold() in words)
            if row["kind"]=="constraint" and scores[key]>0:
                bonus += .35
            return row.get("priority")==0, -(scores[key]+bonus), key
        keys = [k for k, row in self._catalog.items() if kind == "all" or row["kind"] == kind]
        if words:
            matches = [k for k in keys if scores[k]>0 or text in self._aliases[k]]
            if matches:
                keys = matches
        return {"items": [dict(id=k,name=self._names[k],kind=self._catalog[k]["kind"])
                          for k in sorted(keys, key=rank)[:max(1, min(limit, BROWSE_CAP))]]}

    def _closure(self, roots):
        todo, selected, missing = list(roots), set(), set()
        while todo:
            key = todo.pop()
            if key in selected:
                continue
            if key not in self._graph:
                missing.add(key)
                continue
            selected.add(key)
            missing.update(self._missing[key])
            todo.extend(self._deps[key])
        return selected,missing

    def _payload(self, roots, supplied):
        selected,missing = self._closure(roots)
        payload = {k: [] for k in SECTIONS}
        for k in self._order:
            if k in selected:
                payload[self._section[k]].append(self._graph[k])
        required,invalid = [],{}
        replacements = {}
        for i, p in enumerate(payload["params"]):
            if p["id"] in supplied and p.get("policy") != "FIXED":
                value = supplied[p["id"]]
                if "domain" in p and value not in p["domain"]:
                    raise ValueError("parameter outside verified domain")
                if not valid_scalar(p,value):
                    invalid[p["id"]] = "expected "+p.get("dtype","non-null scalar")
                    continue
                payload["params"][i] = dict(p, value=value)
                if "slot" in p:
                    replacements[p["slot"]] = value
            elif p.get("policy") == "REQUIRED" and "value" not in p:
                required.append(p["id"])
        blocked = any(row.get("status") not in ("PASS","OBSERVED") for row in payload["checks"])
        replay = blocked
        if replacements:
            resolved = {r["id"] for r in payload["unresolved"]
                        if r["id"] in replacements and r.get("exposure")!="BLOCKED"}
            for i,node in enumerate(payload["nodes"]):
                changes = {k:replacements[v] for k,v in node.get("policies",{}).items() if v in replacements}
                if "definition" in changes and changes["definition"]!=node.get("definition_choice"):
                    changes["applicable"] = False
                    blocked = True
                moved = [k for k in node.get("unresolved",()) if k in resolved]
                if moved:
                    changes.update(assumptions=[*node.get("assumptions",()),*moved],
                                   unresolved=[k for k in node["unresolved"] if k not in resolved])
                if changes:
                    payload["nodes"][i] = node | changes
                    if "zero_denominator_policy" in changes:
                        payload["nodes"][i]["undefined_on_zero"] = changes["zero_denominator_policy"]=="NULL"
            payload["assumptions"].extend(r for r in payload["unresolved"] if r["id"] in resolved)
            payload["unresolved"] = [r for r in payload["unresolved"] if r["id"] not in resolved]
            for i,row in enumerate(payload["assumptions"]):
                if row["id"] in replacements:
                    payload["assumptions"][i] = dict(row,selected=replacements[row["id"]],
                                                      exposure="CONDITIONAL",supplied=True)
        payload.update(schema="wg-contract-1", roots=roots, missing=sorted(missing),missing_params=required,
                       invalid_params=invalid,needs_replay=replay,complete=not missing,
                       executable=not (missing or required or invalid or payload["unresolved"] or blocked))
        return payload

    def _readable(self,payload):
        # Summarize before compression so supplied overrides and all evidence are visible.
        graph = {n["id"]:n for section in SECTIONS for n in payload[section]}
        renderer = Renderer(graph)
        unresolved = set(payload["missing_params"]) | payload["invalid_params"].keys()
        summaries = {k:summary(k,self._closure([k])[0],renderer,unresolved)
                     for k in payload["roots"] if k in graph}
        payload["summary"] = next(iter(summaries.values())) if len(summaries)==1 else summaries
        columns = defaultdict(set)
        for data in summaries.values():
            for name,fields in data["sources_and_columns"].items():
                columns[name].update(fields)
        # A field projection carries just the used schema. A direct source
        # request still returns the full inventory.
        def compact_source(s):
            fields = columns.get(s.get("name"))
            return {k:([col for col in v if col in fields] if k=="fields" and fields else v)
                    for k,v in s.items() if k in ("id","name","fields","checks","completeness")}
        payload["params"] = [p.copy() for p in payload["params"]]
        payload["sources"] = [compact_source(s) for s in payload["sources"]]
        payload["checks"] = [{k:v for k,v in c.items() if k in ("id","status","reason")}
                             for c in payload["checks"]]
        for section in ("assumptions","unresolved"):
            payload[section] = [{k:v for k,v in item.items() if k not in ("domain","proof","backbone") and v is not None}
                                for item in payload[section]]
        nodes = []
        for node in payload["nodes"]:
            item = {k:v for k,v in node.items() if k not in _TEXT | {
                "provenance","citations","dependency_plan","drift","sha256","proof","excerpt_sha256"}}
            if item.get("deps") and set(item["deps"])==set(item.get("roles",{}).values()):
                del item["deps"]
            nodes.append(item)
        payload["nodes"] = nodes
        target = READABLE_BYTES*max(1,len(payload["roots"]))
        if wire_bytes(payload)>target:
            _dense(payload,summaries)
        return _budget(payload) if size(payload)>RESOLVE_LIMIT else payload

    def resolve(self, mentions, context=None):
        if isinstance(context,str) and context.lstrip().startswith("{"):
            try:
                context = json.loads(context)
            except json.JSONDecodeError:
                context = None
        context = context if isinstance(context,dict) else {}
        supplied = context.get("params") or {}
        if not isinstance(supplied,dict):
            raise ValueError("expected a parameter object")
        verbose = context.get("verbose") is True
        requested, related = [], []
        for key in ([mentions] if isinstance(mentions,str) else mentions):
            if key not in self._graph and key not in self._catalog:
                exact = [k for k, words in self._aliases.items() if str(key).casefold() in words]
                if len(exact) == 1:
                    key = exact[0]
            item = self._catalog.get(key,{})
            root = item.get("root",key)
            if root not in requested:
                requested.append(root)
            if item.get("kind")=="term":
                related.extend(item.get("related",()))

        def project(roots):
            p = self._payload(roots,supplied)
            retained = [r for r in roots if r in self._graph]
            dropped = [k for k in requested if k not in roots]
            p["delivery"] = dict(requested_roots=requested,returned_roots=retained,
                                 budget_dropped_roots=dropped,missing_refs=p["missing"],
                                 outer_truncated=False,inner_budget_pruned=bool(dropped))
            if dropped:
                p.update(missing=sorted(set(p["missing"])|set(dropped)),complete=False,executable=False)
            if verbose:
                if refs:=(set(k for n in p["nodes"] for k in n.get("citations",()))):
                    p["citations"] = {k:self._citations[k] for k in sorted(refs)}
                    if size(p)>RESOLVE_LIMIT:
                        p["citations"] = {k:{f:c[f] for f in ("relative_path","line_start","excerpt_sha256")}
                                          for k,c in p["citations"].items()}
                return p
            if self.view!="raw":
                return self._readable(p)
            return _budget(p)

        roots = requested[:RESOLVE_CAP]
        while roots:
            payload = project(roots)
            if size(payload) <= RESOLVE_LIMIT:
                if related and payload["complete"] and not verbose:
                    links = []
                    for key in dict.fromkeys(related):
                        item = self._catalog.get(key,{})
                        root = item.get("root",key)
                        if item.get("kind")!="constraint" or root in payload["roots"]:
                            continue
                        candidate = project([*payload["roots"],root])
                        fits = (size(candidate)<=RESOLVE_TARGET if self.view=="raw" else
                                wire_bytes(candidate)<=READABLE_BYTES)
                        if candidate["complete"] and fits:
                            payload = candidate
                        elif self.view!="raw" and root in self._graph:
                            links.append(dict(id=root,name=self._names[key]))
                    if links:
                        expanded = payload | dict(related_constraints=links)
                        if wire_bytes(expanded)<=READABLE_BYTES:
                            payload = expanded
                        elif wire_bytes(payload | dict(related_constraints=[r["id"] for r in links]))<=READABLE_BYTES:
                            payload["related_constraints"] = [r["id"] for r in links]
                return payload
            roots = roots[:-1]
        # No closure fits. Report actual missing references separately from
        # valid but undeliverable roots and offer smaller dependency lookups.
        payload = project([])
        missing = self._closure(requested)[1]
        payload["delivery"]["missing_refs"] = sorted(missing)
        payload.update(complete=False, executable=False,missing=[])
        for key in dict.fromkeys([*(self._deps.get(requested[0],()) if requested else ()),*requested]):
            if size(payload)+size(key)+2>RESOLVE_LIMIT:
                break
            payload["missing"].append(key)
        if not payload["missing"]:
            payload["missing"] = ["unknown"]
        if size(payload)>RESOLVE_LIMIT:
            for k,v in payload["delivery"].items():
                if isinstance(v,list):
                    payload["delivery"][k] = [short(x,96) for x in v[:RESOLVE_CAP]]
        return payload

    def execute(self, name, args):
        if name == "browse_semantics":
            return self.browse(args.get("query", ""), args.get("kind", "all"), int(args.get("limit", BROWSE_CAP)))
        if name != "resolve_semantics":
            raise KeyError(name)
        mentions = args.get("mentions", ())
        return self.resolve([mentions] if isinstance(mentions, str) else mentions, args.get("context"))
