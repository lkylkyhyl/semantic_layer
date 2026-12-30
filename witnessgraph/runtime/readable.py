"""A presentation of typed contract nodes. No source reads or inference here."""
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import PurePosixPath
import json
import re

from ..config import RESOLVE_LIMIT
from .typecheck import POLICIES

_OP = {"OR":"OR","AND":"AND","EQ":"=","NE":"<>","LT":"<","LE":"<=","GT":">","GE":">=",
       "ADD":"+","SUB":"-","MUL":"*","DIV":"/","RATIO":"/"}
_PRECEDENCE = {k:p for p,ops in enumerate(("OR","AND","EQ NE LT LE GT GE","ADD SUB","MUL DIV RATIO"),1)
               for k in ops.split()}
_RULES = ("collection_rule","scalar_rule","domain_review")
_MATH = {"ADD","SUB","MUL","DIV","RATIO","COUNT","COUNT_ROWS","SUM","AVG","COUNT_DISTINCT","MIN","MAX"}
_INLINE_POLICIES = (*POLICIES,"rounding","multi_match_reducer")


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


class NeedsNodes(Exception):
    """An expression needs its original DAG instead of an inline rendering."""


def drift_warnings(node):
    stats = node.get("drift") or {}
    if stats.get("status") not in (None,"MATCH","OBSERVED"):
        yield stats["status"]
    for parent in (stats,node):
        if veto:=(parent.get("satisfiability") or {}).get("veto"):
            yield veto


class Renderer:
    """Precedence-aware formatting for the reachable expression DAG."""
    def __init__(self,graph,*,lossless=False,citations=None):
        self.graph = graph
        self.lossless = lossless
        self.citations = citations or {}
        self._stems = Counter(PurePosixPath(n.get("name",k)).stem for k,n in graph.items()
                              if "fields" in n) if lossless else {}
        self._param_names = Counter(n.get("name",k) for k,n in graph.items() if "policy" in n) if lossless else {}
        self.render = lru_cache(maxsize=None)(self._bounded if lossless else self._render)

    def source_label(self,name):
        stem = PurePosixPath(name).stem
        return name if self._stems.get(stem,0)>1 else stem

    def _bounded(self,key):
        # A tiny shared DAG can expand exponentially. Keep the DAG if even
        # the expression alone would overflow the entire response.
        value = self._render(key)
        if len(value)>RESOLVE_LIMIT:
            raise NeedsNodes
        return value

    def _operand_op(self,key):
        # A REF changes neither the precedence nor associativity of its child.
        node = self.graph.get(key,{})
        while self.lossless and node.get("op")=="REF":
            roles = node.get("roles",{})
            key = roles.get("result") or roles.get("predicate") or roles.get("field") or node["args"][0]
            node = self.graph.get(key,{})
        return node.get("op")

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
            if self.lossless and len(a)!=1:
                raise NeedsNodes
            if self.lossless and "predicate" in roles and self.graph.get(a[0],{}).get("op")=="JOIN":
                return r(a[0])
            return r(roles.get("result") or roles.get("predicate") or roles.get("field") or a[0])
        if op=="SCAN":
            return self.source_label(r(a[0]))
        if op=="COL":
            src = self.source(key,a[1])
            if self.lossless and self.graph.get(a[0],{}).get("op") not in (None,"SCAN"):
                return f"({r(a[0])}).{_identifier(a[1])}"
            return (_identifier(self.source_label(src))+"." if src else "")+_identifier(a[1])
        if op=="LIT":
            if self.lossless and n.get("inputs"):
                raise NeedsNodes
            if n.get("dtype")=="RID":
                if self.lossless and a[0]!=["source","member","block","row","expansion"]:
                    return _literal(a[0])
                if self.lossless and n.get("sources"):
                    return " × ".join(f"{self.source_label(r(k))} row" for k in n["sources"])
                return "row"
            if self.lossless:
                return _literal(a[0])
            return short(_literal(a[0]),96)
        if op=="PARAM":
            name = self.graph.get(a[0],{}).get("name",a[0])
            if self.lossless and self._param_names.get(name,0)>1:
                return f":{name}[{a[0]}]"
            return ":"+str(name)
        if op in _OP:
            values = []
            for i,v in enumerate(a):
                child = self._operand_op(v)
                sql = r(v)
                if (child in _OP and (_PRECEDENCE[child]<_PRECEDENCE[op] or
                                      (i and _PRECEDENCE[child]==_PRECEDENCE[op]))
                        or self.lossless and child in ("MEMBER_OF","RANGE_CONTAINS")):
                    sql = f"({sql})"
                values.append(sql)
            value = f"{values[0]} {_OP[op]} {values[1]}"
            if n.get("null_policy")=="WILDCARD":
                value = f"({value} OR {values[0]} IS NULL OR {values[1]} IS NULL)"
            return value if self.lossless else short(value,600)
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
            if self.lossless and plan.get("inputs"):
                outputs = []
                for label,k in plan["inputs"]:
                    alias = self.graph.get(label,{})
                    if alias.get("op")!="LIT" or not isinstance(alias["args"][0],str):
                        raise NeedsNodes
                    outputs.append(f"{r(k)} AS {_identifier(alias['args'][0])}")
                values = ", ".join(outputs)
            else:
                values = ", ".join(r(k) for _,k in plan["inputs"]) if plan.get("inputs") else r(a[-1])
            if self.lossless and self.graph.get(a[0],{}).get("op")!="SCAN":
                values += f" FROM ({r(a[0])})"
            if op=="PROJECT":
                return values
            part = self.graph.get(a[1],{})
            keys = ", ".join(map(r,part["inputs"])) if "inputs" in part else r(a[1])
            if self.lossless and op=="WINDOW" and len(a)>3:
                return f"{values} OVER (PARTITION BY {keys} {r(a[2])})"
            return f"{values} GROUP BY {keys}" if op=="GROUP_BY" else f"{values} OVER (PARTITION BY {keys})"
        if op in ("DATE_PART","PERIOD_OF"):
            date,period = a[:2] if a[0] in self.graph else (a[1],a[0])
            zone = f", {_literal(a[2])}" if self.lossless and len(a)>2 else ""
            return f"{'date_part' if op=='DATE_PART' else 'date_trunc'}('{period}', {r(date)}{zone})"
        if op=="ROUND":
            if self.lossless and isinstance(a[1],dict):
                return f"ROUND({r(a[0])}, {json.dumps(a[1],ensure_ascii=False)})"
            scale = a[1].get("scale") if isinstance(a[1],dict) else a[1]
            return f"ROUND({r(a[0])}, {scale})"
        if op in ("COUNT_ROWS","COUNT_DISTINCT","SUM","COUNT","AVG","MIN","MAX"):
            field = self.graph.get(a[0],{})
            input_key = a[0] if op=="COUNT_ROWS" else field["args"][0] if field.get("op")=="COL" else None
            value = "COUNT(*)" if op=="COUNT_ROWS" else f"COUNT(DISTINCT {r(a[0])})" if op=="COUNT_DISTINCT" else f"{op}({r(a[0])})"
            if self.lossless:
                return f"COUNT_ROWS({r(a[0])})" if op=="COUNT_ROWS" else value
            conditions = []
            while self.graph.get(input_key,{}).get("op")=="FILTER":
                input_key,pred = self.graph[input_key]["args"]
                conditions.append(r(pred))
            if conditions:
                value += " FILTER (WHERE "+" AND ".join(f"({p})" for p in conditions)+")"
            return value
        if self.lossless:
            if op not in ("NOT","UNION_ALL","UNNEST","UNPIVOT","TRANSPOSE","ARG_MIN","ARG_MAX"):
                raise NeedsNodes
            return f"{op}("+", ".join(r(v) for v in a)+")"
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


def _line_ranges(lines):
    """Compress consecutive line numbers without merging gaps or ranges."""
    if not all(s.isdecimal() for s in lines):
        return ",".join(lines)
    ranges = []
    for line in map(int,lines):
        if ranges and line==ranges[-1][1]+1:
            ranges[-1][1] = line
        else:
            ranges.append([line,line])
    return ",".join(str(a) if a==b else f"{a}-{b}" for a,b in ranges)


def _plan_summary(plan,*,lossless=False):
    active = {}
    for kind,rows in plan["active_policies"].items():
        groups = defaultdict(list)
        for row in rows:
            groups[_policy(row)].append(row.get("field",""))
        active[kind] = " | ".join(p+(" ("+", ".join(fields)+")" if any(fields) else "")
                                   for p,fields in groups.items())
    bag = plan["multi_match_policy"]
    if bag and lossless:
        groups = defaultdict(list)
        for role,row in bag.items():
            groups[row.get("param"),row.get("assumption_tag")].append(f"{role}={row['selected']}")
        active["multi_match_policy"] = " | ".join(
            " ".join(filter(None,[",".join(roles),*tags])) for tags,roles in groups.items())
    elif bag:
        active["multi_match_policy"] = " / ".join(v["selected"] for v in bag.values())+" "+", ".join(
            dict.fromkeys(" ".join(filter(None,[v["param"],v.get("assumption_tag")])) for v in bag.values()))
    intervals = {}
    for name,encoding in plan["intervals"].items():
        scales = ", ".join(k+"="+str(v) for k,v in encoding["scale"].items())
        if lossless:
            values = ", ".join([*encoding["bands"],*map(_literal,encoding["literals"])])
            intervals[name] = " ".join(filter(None,[encoding.get("kind"),values,scales,encoding["boundary"]]))
        else:
            values = ", ".join(encoding["bands"][:6]+encoding["literals"][:3])
            intervals[name] = short(" ".join(filter(None,[values,scales,encoding["boundary"]])),135)
    citations = defaultdict(list)
    for ref in plan["citations"]:
        path,_,line = ref.rpartition(":")
        citations[path].append(line)
    steps = plan["computation_steps"]
    expression = " / ".join(s["action"] for s in steps if "cite" in s) or plan["name"]
    data = dict(expression=expression,sources_and_columns=plan["source_columns"],
                grain=next((s["grain"] for s in steps if isinstance(s["grain"],list)),"source row"),
                active_policies=active,drift_warnings=plan["requires"],unresolved_params=plan["operands"],
                provenance=[f"{path}:{','.join(lines)}" for path,lines in citations.items()],
                computation_steps=[s["action"] for s in steps if "cite" not in s],intervals=intervals,units=plan["units"])
    if lossless:
        data["provenance"] = [f"{path}:{_line_ranges(lines)}" for path,lines in citations.items()]
        # As in the dense plan view, list simple identifiers inline. Keep
        # structured lists whenever a name would need escaping.
        data["sources_and_columns"] = {
            path:",".join(cols) if cols and all(c.isidentifier() for c in cols) else cols
            for path,cols in plan["source_columns"].items()}
        if steps and not any(isinstance(s["grain"],list) for s in steps):
            data["grain"] = steps[0]["grain"]
        if plan.get("calendar"):
            data["calendar"] = plan["calendar"]
        if plan.get("ratio_definitions"):
            data["ratio_definitions"] = [f"{r['cite']} {r['text']}" if isinstance(r,dict) and r.keys()=={"cite","text"} else r
                                         for r in plan["ratio_definitions"]]
    return data


def summary(root,closure,renderer,missing):
    graph = renderer.graph
    node = graph[root]
    if "dependency_plan" in node:
        return _plan_summary(node["dependency_plan"],lossless=renderer.lossless)
    sources,active = defaultdict(list),{}
    unresolved,drift,provenance = [],[],[]
    units = {}
    result = node.get("roles",{}).get("result",root)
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
        if renderer.lossless:
            drift.extend(drift_warnings(item))
            if item.get("unit") is not None:
                label = "result" if key in (root,result) else renderer.render(key)
                if label in units and units[label]!=item["unit"]:
                    raise NeedsNodes
                units[label] = item["unit"]
            for role in _INLINE_POLICIES:
                if role in item and role not in item.get("policies",{}):
                    active[role if role not in active else role+" "+key] = item[role]
    if not sources:
        sources = {graph[k].get("name",k):[] for k in sorted(closure) if "fields" in graph[k]}
    stats = node.get("drift",{})
    if not renderer.lossless and stats.get("status") not in ("MATCH","OBSERVED",None):
        drift.append(stats["status"])
    if "Sens_match" in stats:
        active["Sens_match"] = stats["Sens_match"]
    if sat:=stats.get("satisfiability"):
        if sat.get("veto"):
            if not renderer.lossless:
                drift.append(sat["veto"])
        elif "vacuous_rows" in sat:
            drift.append(f"{sat['vacuous_rows']} rows blocked by EMPTY_SET")
    if renderer.lossless:
        for key in sorted(closure):
            item = graph[key]
            for e in [*item.get("provenance",()),*(renderer.citations.get(k,{}) for k in item.get("citations",()))]:
                if "relative_path" in e and "line_start" in e:
                    line = str(e["line_start"])
                    if e.get("line_end",e["line_start"])!=e["line_start"]:
                        line += "-"+str(e["line_end"])
                    provenance.append(e["relative_path"]+":"+line)
        provenance = list(dict.fromkeys(provenance))
    else:
        anchors = sorted(node.get("provenance",()),key=lambda e:(e.get("classification")=="EXAMPLE",e["line_start"]))
        for e in anchors:
            provenance.append(f"{e['relative_path']}:{e['line_start']} "+short(e["text"],62))
    grain = [renderer.render(k) for k in node.get("grain",())]
    if renderer.lossless and grain and all(graph.get(k,{}).get("dtype")=="RID" for k in node["grain"]):
        grain = " × ".join(grain)
    if not grain or set(grain)=={"row"}:
        grain = " × ".join(f"{renderer.source_label(k)} row" for k in sources)
        target = graph.get(node.get("roles",{}).get("result"),node)
        if target.get("op") in ("SUM","AVG","COUNT","COUNT_ROWS","COUNT_DISTINCT","MIN","MAX"):
            grain = "aggregate"
    expr = renderer.render(root)
    if node.get("kind")=="scalar_rule" and "predicate" not in node.get("roles",{}):
        expr += " IS NULL → unrestricted"
    data = dict(expression=expr if renderer.lossless else short(expr,512),
                sources_and_columns=dict(sources),grain=grain,active_policies=active,
                drift_warnings=drift,unresolved_params=unresolved,provenance=provenance)
    if renderer.lossless:
        dtype = graph.get(result,{}).get("dtype")
        if dtype and dtype!="REL":
            data["dtype"] = dtype
        if units:
            data["units"] = units
        if node.get("key"):
            data["key"] = [renderer.render(k) for k in node["key"]]
        if node.get("guard"):
            data["guard"] = renderer.render(node["guard"])
        for field in ("binding","label","definition_choice","applicable","rowwise_verified"):
            if field in node:
                data[field] = node[field]
        if node.get("binding"):
            data["roles"] = {role:renderer.render(k) for role,k in node.get("roles",{}).items()}
    return data
