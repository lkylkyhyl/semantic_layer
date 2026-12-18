"""A presentation of typed contract nodes. No source reads or inference here."""
from collections import defaultdict
from functools import lru_cache
from pathlib import PurePosixPath
import json
import re

_OP = {"OR":"OR","AND":"AND","EQ":"=","NE":"<>","LT":"<","LE":"<=","GT":">","GE":">=",
       "ADD":"+","SUB":"-","MUL":"*","DIV":"/","RATIO":"/"}
_PRECEDENCE = {k:p for p,ops in enumerate(("OR","AND","EQ NE LT LE GT GE","ADD SUB","MUL DIV RATIO"),1)
               for k in ops.split()}
_RULES = ("collection_rule","scalar_rule","domain_review")
_MATH = {"ADD","SUB","MUL","DIV","RATIO","COUNT","COUNT_ROWS","SUM","AVG","COUNT_DISTINCT","MIN","MAX"}


def short(text,limit):
    text = " ".join(str(text).split())
    return text if len(text)<=limit else text[:limit-1]+"…"


def _literal(value):
    if isinstance(value,dict) and "$decimal" in value:
        return value["$decimal"]
    if isinstance(value,str):
        return "'"+value.replace("'","''")+"'"
    return "NULL" if value is None else str(value)


def _identifier(value):
    return value if re.fullmatch(r"[A-Za-z_]\w*",value) else '"'+value.replace('"','""')+'"'


class Renderer:
    """Precedence-aware formatting for the reachable expression DAG."""
    def __init__(self,graph):
        self.graph = graph
        self.render = lru_cache(maxsize=None)(self._render)

    def source(self,key,column=None):
        node = self.graph.get(key,{})
        if "fields" in node:
            return node.get("name",key)
        if "owner" in node:
            return self.source(node["owner"])
        args = node.get("args",())
        if node.get("op")=="JOIN":
            choices = [self.source(k,column) for k in args[1:3]]
            hits = [s for s in choices if s and any(column in n.get("fields",()) for n in self.graph.values()
                                                     if n.get("name")==s)]
            return hits[0] if len(hits)==1 else None
        if node.get("op") in ("COL","SCAN","REF","FILTER","GROUP_BY","PROJECT","WINDOW","UNNEST") and args:
            return self.source(args[0],column)
        return None

    def _render(self,key):
        n = self.graph.get(key,{})
        op,a = n.get("op"),n.get("args",())
        r = self.render
        if not op:
            return n.get("name",key)
        if op=="REF":
            roles = n.get("roles",{})
            return r(roles.get("result") or roles.get("predicate") or roles.get("field") or a[0])
        if op=="SCAN":
            return PurePosixPath(r(a[0])).stem
        if op=="COL":
            src = self.source(key,a[1])
            return (_identifier(PurePosixPath(src).stem)+"." if src else "")+_identifier(a[1])
        if op=="LIT":
            if n.get("dtype")=="RID":
                return "row"
            return short(_literal(a[0]),96)
        if op=="PARAM":
            return ":"+str(self.graph.get(a[0],{}).get("name",a[0]))
        if op in _OP:
            values = []
            for i,v in enumerate(a):
                child = self.graph.get(v,{}).get("op")
                sql = r(v)
                if child in _OP and (_PRECEDENCE[child]<_PRECEDENCE[op] or
                                     (i and _PRECEDENCE[child]==_PRECEDENCE[op])):
                    sql = f"({sql})"
                values.append(sql)
            value = f"{values[0]} {_OP[op]} {values[1]}"
            if n.get("null_policy")=="WILDCARD":
                value = f"({value} OR {values[0]} IS NULL OR {values[1]} IS NULL)"
            return short(value,600)
        if op=="MEMBER_OF":
            item,items = map(r,a)
            parts = [f"list_contains({items}, {item})"]
            if n.get("null_policy")=="WILDCARD":
                parts.append(f"{items} IS NULL")
            if n.get("empty_collection_policy")=="WILDCARD":
                parts.append(f"length({items}) = 0")
            return " OR ".join(parts)
        if op=="IS_NULL":
            return r(a[0])+" IS NULL"
        if op=="IS_EMPTY":
            return f"length({r(a[0])}) = 0"
        if op=="CAST":
            return f"CAST({r(a[0])} AS {a[1]})"
        if op=="CASE":
            return f"CASE WHEN {r(a[0])} THEN {r(a[1])} ELSE {r(a[2])} END"
        if op=="RANGE_CONTAINS":
            x,lo,hi = map(r,a)
            boundary = n.get("interval_boundary")
            if boundary in ("CC","CO","OC","OO"):
                return f"{lo} {'<=' if boundary[0]=='C' else '<'} {x} {'<=' if boundary[1]=='C' else '<'} {hi}"
            return f"range_contains({x}, {lo}, {hi}, :interval_boundary)"
        if op=="FILTER":
            return f"{r(a[0])} WHERE {r(a[1])}"
        if op=="JOIN":
            return f"{r(a[1])} {a[0]} JOIN {r(a[2])} ON {r(a[3])}"
        if op in ("PROJECT","GROUP_BY","WINDOW"):
            plan = self.graph.get(a[-1],{})
            values = ", ".join(r(k) for _,k in plan["inputs"]) if plan.get("inputs") else r(a[-1])
            if op=="PROJECT":
                return values
            part = self.graph.get(a[1],{})
            keys = ", ".join(map(r,part["inputs"])) if "inputs" in part else r(a[1])
            return f"{values} GROUP BY {keys}" if op=="GROUP_BY" else f"{values} OVER (PARTITION BY {keys})"
        if op in ("DATE_PART","PERIOD_OF"):
            date,period = a[:2] if a[0] in self.graph else (a[1],a[0])
            return f"{'date_part' if op=='DATE_PART' else 'date_trunc'}('{period}', {r(date)})"
        if op=="ROUND":
            scale = a[1].get("scale") if isinstance(a[1],dict) else a[1]
            return f"ROUND({r(a[0])}, {scale})"
        if op in ("COUNT_ROWS","COUNT_DISTINCT","SUM","COUNT","AVG","MIN","MAX"):
            field = self.graph.get(a[0],{})
            input_key = a[0] if op=="COUNT_ROWS" else field["args"][0] if field.get("op")=="COL" else None
            value = "COUNT(*)" if op=="COUNT_ROWS" else f"COUNT(DISTINCT {r(a[0])})" if op=="COUNT_DISTINCT" else f"{op}({r(a[0])})"
            conditions = []
            while self.graph.get(input_key,{}).get("op")=="FILTER":
                input_key,pred = self.graph[input_key]["args"]
                conditions.append(r(pred))
            if conditions:
                value += " FILTER (WHERE "+" AND ".join(f"({p})" for p in conditions)+")"
            return value
        return short(f"{op}("+", ".join(r(v) for v in a)+")",600)


def title(node,original,renderer):
    kind = node.get("kind")
    if kind=="computation_steps":
        plan = node["dependency_plan"]
        hint = " · ".join(s["action"] for s in plan["computation_steps"] if "cite" in s)
        return short(original+(" · "+hint if hint else "")+" (plan, verify boundaries)",175)
    if kind in _RULES:
        predicate = renderer.graph.get(node.get("roles",{}).get("predicate"),{})
        hints = [f"{k}={src[role]}" for role,k in (("null_policy","NULL"),("empty_collection_policy","empty"))
                 for src in (node,predicate) if role in src]
        status = node.get("drift",{}).get("status")
        if status not in ("OBSERVED","MATCH",None):
            hints.append(status)
        return short(" · ".join([original,*hints]),155)
    return original


def keywords(node,closure,graph,citations):
    """Only add terms supported by this particular root or its evidence."""
    kind = node.get("kind")
    if kind=="computation_steps":
        plan = node["dependency_plan"]
        yield "computation steps"
        if plan["intervals"]:
            yield "range interval boundary"
        if plan["ratio_definitions"]:
            yield "ratio"
        for step in plan["computation_steps"]:
            yield step["action"]
            if "cite" in step:
                yield "formula"
        for k in node.get("citations",()):
            yield citations.get(k,{}).get("text","")
        for role,values in plan["active_policies"].items():
            yield role
            for value in values:
                yield value["selected"]
    if kind=="collection_rule":
        yield "empty collection membership"
    drift = node.get("drift",{})
    if drift.get("status") not in (None,"OBSERVED","MATCH"):
        yield "drift conflict "+drift["status"]
    for e in node.get("provenance",()):
        yield e["text"]
        if e["classification"]=="FORMULA":
            yield "formula"
    for key in closure:
        part = graph[key]
        op = part.get("op")
        if op=="COL" and kind:
            yield part["args"][1]
        if op in _MATH and kind=="document_contract":
            yield "formula "+op
        if op in ("DIV","RATIO"):
            yield "ratio"
        if op=="RANGE_CONTAINS":
            yield "range boundary"
        if "selected" in part and "kind" in part:
            yield part["kind"]
            yield str(part["selected"])
            if part.get("assumption_tag"):
                yield part["assumption_tag"]


def _policy(value):
    result = str(value.get("selected"))
    if value.get("param"):
        result += " "+value["param"]
    if value.get("assumption_tag"):
        result += " "+value["assumption_tag"]
    return result


def _plan_summary(plan):
    active = {}
    for kind,rows in plan["active_policies"].items():
        groups = defaultdict(list)
        for row in rows:
            groups[_policy(row)].append(row.get("field",""))
        active[kind] = " | ".join(p+(" ("+", ".join(fields)+")" if any(fields) else "")
                                   for p,fields in groups.items())
    bag = plan["multi_match_policy"]
    if bag:
        active["multi_match_policy"] = " / ".join(v["selected"] for v in bag.values())+" "+", ".join(
            dict.fromkeys(" ".join(filter(None,[v["param"],v.get("assumption_tag")])) for v in bag.values()))
    intervals = {}
    for name,encoding in plan["intervals"].items():
        values = ", ".join(encoding["bands"][:6]+encoding["literals"][:3])
        scales = ", ".join(k+"="+str(v) for k,v in encoding["scale"].items())
        intervals[name] = short(" ".join(filter(None,[values,scales,encoding["boundary"]])),135)
    citations = defaultdict(list)
    for ref in plan["citations"]:
        path,_,line = ref.rpartition(":")
        citations[path].append(line)
    steps = plan["computation_steps"]
    expression = " / ".join(s["action"] for s in steps if "cite" in s) or plan["name"]
    return dict(expression=expression,sources_and_columns=plan["source_columns"],
                grain=next((s["grain"] for s in steps if isinstance(s["grain"],list)),"source row"),
                active_policies=active,drift_warnings=plan["requires"],unresolved_params=plan["operands"],
                provenance=[f"{path}:{','.join(lines)}" for path,lines in citations.items()],
                computation_steps=[s["action"] for s in steps if "cite" not in s],intervals=intervals,units=plan["units"])


def summary(root,closure,renderer,missing):
    graph = renderer.graph
    node = graph[root]
    if "dependency_plan" in node:
        return _plan_summary(node["dependency_plan"])
    sources,active = defaultdict(list),{}
    unresolved,drift,provenance = [],[],[]
    for key in sorted(closure):
        item = graph[key]
        if item.get("op")=="COL":
            name = item["args"][1]
            src = renderer.source(key,name)
            if src and name not in sources[src]:
                sources[src].append(name)
        if "selected" in item and item.get("kind") not in ("program","ratio_denominator"):
            role = item["kind"]
            val = _policy(item)
            if role in active and val!=active[role]:
                role += " "+key
            active[role] = val
        if key in missing:
            unresolved.append(item.get("name",key))
    if not sources:
        sources = {graph[k].get("name",k):[] for k in sorted(closure) if "fields" in graph[k]}
    stats = node.get("drift",{})
    if stats.get("status") not in ("MATCH","OBSERVED",None):
        drift.append(stats["status"])
    if "Sens_match" in stats:
        active["Sens_match"] = stats["Sens_match"]
    if sat:=stats.get("satisfiability"):
        if sat.get("veto"):
            drift.append(sat["veto"])
        elif "vacuous_rows" in sat:
            drift.append(f"{sat['vacuous_rows']} rows blocked by EMPTY_SET")
    anchors = sorted(node.get("provenance",()),key=lambda e:(e.get("classification")=="EXAMPLE",e["line_start"]))
    for e in anchors:
        provenance.append(f"{e['relative_path']}:{e['line_start']} "+short(e["text"],62))
    grain = [renderer.render(k) for k in node.get("grain",())]
    if not grain or set(grain)=={"row"}:
        grain = " × ".join(f"{PurePosixPath(k).stem} row" for k in sources)
        target = graph.get(node.get("roles",{}).get("result"),node)
        if target.get("op") in ("SUM","AVG","COUNT","COUNT_ROWS","COUNT_DISTINCT","MIN","MAX"):
            grain = "aggregate"
    expr = renderer.render(root)
    if node.get("kind")=="scalar_rule" and "predicate" not in node.get("roles",{}):
        expr += " IS NULL → unrestricted"
    return dict(expression=short(expr,512),sources_and_columns=dict(sources),grain=grain,
                active_policies=active,drift_warnings=drift,unresolved_params=unresolved,provenance=provenance)
