"""Lower a finite, locally bound clause to a typed DAG before it can enter search."""
from collections import defaultdict
from dataclasses import dataclass
from graphlib import TopologicalSorter
import json
import re

from ..canonical import canonical_json, digest
from ..ir import Atom, Expr, View, make
from ..runtime.gates import references, require
from ..runtime.typecheck import BOOLEANS, COMPARISONS, POLICIES, RELATIONS, family, typecheck
from .policies import Policy, normative, wildcard
from .schemas import bind

_AGG = set("SUM MIN MAX AVG COUNT COUNT_DISTINCT COUNT_ROWS ARG_MIN ARG_MAX".split())
_TARGET = {
    "empty_collection_policy":{"MEMBER_OF","IS_EMPTY","UNNEST"},
    "null_policy":COMPARISONS | {"MEMBER_OF","JOIN","FILTER","RANGE_CONTAINS","IS_NULL"},
    "interval_boundary":{"RANGE_CONTAINS"}, "zero_denominator_policy":{"DIV","RATIO"},
    "time_scope":_AGG | {"WINDOW","GROUP_BY","FILTER","DATE_PART","PERIOD_OF","RATIO"},
    "filter_scope":{"FILTER","GROUP_BY","WINDOW"}, "participation":{"JOIN","FILTER","MEMBER_OF"},
    "multiplicity":{"JOIN","UNNEST"}, "deduplication":{"JOIN","UNNEST","UNION_ALL","GROUP_BY"},
    "multi_match_reducer":{"JOIN","UNNEST","GROUP_BY"}, "parameter_policy":{"PARAM"},
}
_IMPLICIT = {
    "JOIN":("null_policy","multiplicity","deduplication","multi_match_reducer"),
    "UNNEST":("multiplicity","deduplication","multi_match_reducer"),
    "MEMBER_OF":("empty_collection_policy","null_policy"),
    "RANGE_CONTAINS":("interval_boundary",), "DIV":("zero_denominator_policy",),
    "RATIO":("zero_denominator_policy",),
}
_COLLECTION = ("list","large_list","array","fixed_size_list")


def _value(obj):
    return json.loads(obj.value_json)


def _nodes(tree):
    if isinstance(tree,list):
        for value in tree:
            yield from _nodes(value)
    elif isinstance(tree,str) and re.fullmatch(r"n\d+",tree):
        yield tree


def _unit(op,a,b):
    if op in ("DIV","RATIO"):
        if a == b:
            return "1" if a else None
        return a if b in (None,"1") else f"{a or '1'}/{b}"
    return b if a in (None,"1") else a if b in (None,"1") else a+"*"+b


def _type(op, args):
    if op in RELATIONS:
        if op=="UNNEST":
            require(args[1].dtype.lower().startswith(_COLLECTION),"UNNEST requires a collection")
        return "REL",None
    if op=="COL":
        return args[1].dtype,args[1].unit
    if op in ("MEMBER_OF","IS_EMPTY"):
        require(args[-1].dtype.lower().startswith(_COLLECTION),"expected a collection")
        if op=="MEMBER_OF":
            inner = re.search(r"<(?:[^:>]+:\s*)?([^>]+)>",args[1].dtype)
            if inner:
                require(family(args[0]) == family(inner[1]),"membership type")
    if op in BOOLEANS:
        return "BOOL",None
    if op.startswith("COUNT"):
        return "INT64","count"
    if op in ("DATE_PART","PERIOD_OF"):
        require(family(args[0]) in ("DATE","TIMESTAMP"),"expected a temporal expression")
        return ("INT64" if op=="DATE_PART" else "TIMESTAMP" if _value(args[1])=="HOUR" else "DATE"),None
    if op=="CAST":
        target = _value(args[1])
        require(target in ("DECIMAL","BIGINT","DOUBLE","BOOL","DATE","TIMESTAMP","STRING"),"unsupported cast")
        return target,getattr(args[0],"unit",None)
    if op=="ROUND":
        p = _value(args[1])
        require(isinstance(p,dict) and {"mode","scale","stage"} <= p.keys(),"missing round plan")
    if op in ("RATIO","DIV","MUL"):
        return "DECIMAL", _unit(op,args[0].unit,args[1].unit)
    if op in ("ARG_MIN","ARG_MAX"):
        require(args[1].dtype!="REL","order key required")
    first = args[1] if op=="CASE" else args[0]
    if op=="CASE" and family(first)=="NULL":
        first = args[2]
    require(first.dtype!="REL","scalar required")
    return ("DECIMAL" if op=="AVG" else first.dtype),getattr(first,"unit",None)


@dataclass(frozen=True,slots=True)
class Control:
    domain: tuple
    policy: Policy


def control(kind, evidence=(), *, fixed=None, **conditions):
    if fixed is not None:
        domain = (fixed,)
    elif kind == "multi_match_reducer":
        domain = ("KEEP_BAG","ERROR","UNRESOLVED")
        if conditions.get("sum_node"):
            domain += (conditions["sum_node"],)
    elif kind == "rounding":
        domain = ("EXACT","UNRESOLVED")
    else:
        domain = (*POLICIES[kind].split(),"UNRESOLVED")
    return Control(domain,Policy(kind,tuple(evidence),**conditions))


def _explicit(kind, value, ev):
    text = " ".join(normative((ev,)))
    if not text:
        return False
    if kind in ("unit","rounding"):
        return True
    if kind == "interval_boundary":
        pair = dict(CC="[]",CO="[)",OC="(]",OO="()")[value]
        if re.search(re.escape(pair[0])+r"[^()\[\]]+,[^()\[\]]+"+re.escape(pair[1]),text):
            return True
    if kind in ("null_policy","empty_collection_policy") and value=="WILDCARD":
        return wildcard((ev,),kind)
    if kind=="zero_denominator_policy" and not re.search(r"\b(divis(or|ion)|denominator|divid\w*)\b.*\b(zero|0)\b",text):
        return False
    if kind=="parameter_policy" and "parameter" not in text:
        return False
    return bool(re.search(r"\b"+re.escape(value.lower()).replace("_",r"[_ ]")+r"\b",text))


def _reducer(input_relation, outputs, origin, objects):
    """An upper scalar reduction is distinct from retaining every input match."""
    if input_relation.op not in ("JOIN","UNNEST"):
        return None
    text = " ".join(normative((origin,)))
    # Two explicit aggregates inside a ratio already reduce the input bag.
    # "sum of ... / sum of ..." does not request an extra sum of the ratios.
    if (len(outputs)==1 and outputs[0].op in ("DIV","RATIO")
            and all(objects[k].op in _AGG for k in outputs[0].args)
            and re.search(r"\bratio\b|\bdivided by\b|/",text)):
        return None
    additive = bool(re.search(r"\b(?:additive|sum of|sum all|total of)\b",text))
    scalar = bool(re.search(r"\b(?:scalar|single (?:value|result)|one value)\b",text))
    if not (additive or scalar):
        return None
    sums = [o for o in outputs if o.op=="SUM"]
    compatible = len(sums)==1 and bool(sums[0].unit)
    return control("multi_match_reducer",(origin,),additive=additive,same_unit=compatible,
                   scalar=True,sum_node=sums[0].id if additive and compatible else None)


@dataclass(frozen=True,slots=True)
class AggregateInput:
    """The input bag of one aggregate. FILTERs may share a scan, never a WHERE."""
    relation: str
    base: str
    filters: tuple
    grain: tuple


def row_inputs(key, objects):
    """Stop at relation boundaries. In particular a predicate's columns are not
    additional inputs of a COUNT_ROWS over that predicate's FILTER."""
    obj = objects[key]
    if not isinstance(obj,Expr):
        return set()
    if obj.op in ("COL","COUNT_ROWS"):
        return {obj.args[0]}
    if obj.dtype=="REL":
        return {key}
    return set().union(*(row_inputs(k,objects) for k in obj.args))


def relation_lineage(key, objects):
    rel = objects[key]
    yield key
    if rel.op in ("FILTER","UNNEST","PROJECT","WINDOW"):
        yield from relation_lineage(rel.args[0],objects)
    elif rel.op=="JOIN":
        for child in rel.args[1:3]:
            yield from relation_lineage(child,objects)


def _row_relation(inputs, objects):
    # A referenced join may contain both the owning scan and joined columns.
    # Two unrelated row sets must never be combined by insertion order.
    bound = [k for k in inputs if inputs <= set(relation_lineage(k,objects))]
    require(len(bound)==1,"combine sources through an explicit join")
    return bound[0]


def _aggregate_inputs(objects, result, grain):
    driver = result.args[0] if result.op in ("GROUP_BY","WINDOW","PROJECT") else None
    if result.op in ("GROUP_BY","WINDOW"):
        grain = tuple(_value(objects[result.args[1]]))
    aggregates = [obj for obj in objects.values() if isinstance(obj,Expr) and obj.op in _AGG]
    bindings = {obj.id:row_inputs(obj.id,objects) for obj in aggregates}
    # A projection can supply the implicit bag of a plain column reduction.
    # Once an aggregate specifies a different bag, keep every operand's own
    # binding. Rebinding just the ancestor scans would also filter (or fan out)
    # an independent denominator.
    implicit = (driver and len({frozenset(b) for b in bindings.values()})==1
                and all(obj.op!="COUNT_ROWS" for obj in aggregates))
    scopes = {}
    for obj in aggregates:
        inputs = bindings[obj.id]
        if implicit and inputs <= set(relation_lineage(driver,objects)):
            inputs = {driver}
        relation = base = _row_relation(inputs,objects)
        filters = []
        while objects[base].op=="FILTER":
            filters.append(base)
            base = objects[base].args[0]
        scopes[obj.id] = AggregateInput(relation,base,tuple(reversed(filters)),grain)
    return scopes


@dataclass(frozen=True,slots=True)
class DocProgram:
    name: str
    view: View
    result: Expr
    objects: tuple
    dependencies: tuple
    controls: dict
    origin: object
    signature: str
    aggregate_inputs: dict

    def emit(self, add, bind_slot, *, extra=()):
        """Re-address a DAG after joint solving, preserving all nested output references."""
        ids, edges = {}, []
        for obj in self.objects:
            previous = obj.id
            if isinstance(obj, Atom) and obj.kind in ("OUTPUTS","KEYS"):
                values = _value(obj)
                mapped = ([ids.get(k,k) for k in values] if obj.kind=="KEYS" else
                          [[s,ids.get(k,k)] for s,k in values])
                obj = make(Atom,kind=obj.kind,dtype=obj.dtype,value_json=canonical_json(mapped),anchors=obj.anchors)
            if isinstance(obj, Expr):
                attrs = tuple((role,bind_slot(previous,role,ids)) for role in self.controls.get(previous,{}))
                obj = make(Expr,op=obj.op,args=tuple(ids.get(i,i) for i in obj.args),
                           dtype=obj.dtype,unit=obj.unit,slots=attrs)
            ids[previous] = add(obj)
        for node, dep in self.dependencies:
            edges.append((ids.get(node,node),ids.get(dep,dep)))
        v = self.view
        roles = [(k,ids[r]) for k,r in v.roles]
        if any(k=="definition" for k,_ in extra):
            option = digest((self.signature,v.sources))
            atom = make(Atom,kind="DEFINITION_OPTION",dtype="STRING",value_json=canonical_json(option),
                        anchors=(self.origin.id,))
            roles.append(("alternative",add(atom)))
        view = make(View, kind=v.kind,q=ids[v.q], k=tuple(ids[k] for k in v.k),g=tuple(ids[k] for k in v.g),
                    guard=ids.get(v.guard),namespace=v.namespace,binding=None,
                    roles=roles,slots=extra,sources=v.sources,evidence=v.evidence)
        add(view,root=True)
        return view,edges


def _untyped_param(expr, created):
    if not isinstance(expr, Expr) or expr.unit is not None:
        return False
    if expr.op == "PARAM":
        return True
    if expr.op in ("MUL", "DIV", "CAST", "REF", "ROUND"):
        return any(_untyped_param(created.get(a), created) for a in expr.args)
    return False


def lower_doc(registry, response, *, name=None, logical=None):
    """G1–G4 on a proposal. The output contains no model-authored names, code or raw constants."""
    bind(registry.request(),response)
    if registry.task!="DocClauseToAST" or "nodes" not in response:
        raise ValueError("expected a document AST")
    logical = logical or {}
    physical, created, nodes, edges = registry.objects, {}, {}, []
    origins = {key:ev for key,ev in registry.evidence.items() if ev.scope=="DOCUMENT"}
    require(origins,"no source document")
    origin = next(iter(origins.values()))
    name = name or "definition"
    extras, sources, controls = defaultdict(dict), {}, defaultdict(dict)
    paths, identities = {}, {}
    reachable = {response["root"], *response["key"], *response["grain"]}
    if response["guard"]:
        reachable.add(response["guard"])
    for target,kind,value,ev in response["policies"]:
        extras[target][kind] = value, registry.evidence[ev]
        if kind=="multi_match_reducer" and value.startswith("n"):
            reachable.add(value)
    for i in reversed(range(len(response["nodes"]))):
        if f"n{i}" in reachable:
            reachable.update(_nodes(response["nodes"][i][0]))
    require(len(reachable)==len(response["nodes"]),"detached AST node")
    for ev in registry.evidence.values():
        created[ev.id] = ev

    def add(o):
        if o.id not in physical:
            created[o.id] = o
        return o

    def atom(kind,value,refs=()):
        a = add(make(Atom,kind=kind,dtype=kind,value_json=canonical_json(value),anchors=(origin.id,)))
        edges.extend((a.id,k) for k in refs)
        return a

    def symbol(key,*kinds):
        return add(registry.resolve(key,*kinds))

    def expression(op, args, dtype=None, unit=None):
        if dtype is None:
            dtype, unit = _type(op,args)
        obj = make(Expr,op=op,args=tuple(a.id for a in args),dtype=dtype,unit=unit,slots=())
        created[obj.id] = obj
        return obj

    def outputs(pairs):
        values = [(symbol(s,"OUT").id,nodes[k].id) for s,k in pairs]
        require(len({s for s,_ in values})==len(values),"duplicate output name")
        require(all(nodes[k].dtype!="REL" for _,k in pairs),"relation as output")
        return atom("OUTPUTS",values,[k for row in values for k in row])

    for i,(node,cite) in enumerate(response["nodes"]):
        key, (op,*raw) = f"n{i}",node
        require(set(cite) & origins.keys() or op in ("SCAN","COL","REF"), "missing clause citation")
        if op=="SCAN":
            src = symbol(raw[0],"SRC")
            sources[src.id] = key
            args = [src]
        elif op=="COL":
            args = [nodes[raw[0]],symbol(raw[1],"FIELD")]
        elif op in ("LIT","PARAM","REF"):
            args = [symbol(raw[0],"EXPR" if op=="REF" else op)]
            if getattr(args[0],"kind",None)=="MATHEMATICAL_IDENTITY":
                identities[key] = _value(args[0])
        elif op in ("CAST","ROUND","UNPIVOT"):
            args = [nodes[raw[0]],symbol(raw[1],"TYPE" if op=="CAST" else "PLAN")]
        elif op in ("DATE_PART","PERIOD_OF"):
            args = [nodes[raw[0]], atom("PERIOD",raw[1]),symbol(raw[2],"CLOCK")]
        elif op=="PROJECT":
            args = [nodes[raw[0]], outputs(raw[1])]
        elif op in ("GROUP_BY","WINDOW"):
            ids = [nodes[k].id for k in raw[1]]
            require(all(nodes[k].dtype!="REL" for k in raw[1]),"invalid partition key")
            args = [nodes[raw[0]],atom("KEYS",ids,ids)]
            if op=="WINDOW":
                frame = symbol(raw[2],"ORDER")
                require({"order","frame","lower","upper","tie_policy"} <= _value(frame).keys(),"incomplete frame")
                args.append(frame)
            args.append(outputs(raw[-1]))
        elif op=="JOIN":
            args = [atom("JOIN_MODE",raw[0]),*(nodes[n] for n in raw[1:])]
        else:
            args = [nodes[n] for n in raw]
        for ref in _nodes(raw):
            if ref in identities:
                v = identities[ref]
                valid = (op in ("AND","OR","CASE") if isinstance(v,bool) else
                         v==0 and op in ("CASE","ADD","SUB") or v==1 and op in ("CASE","MUL"))
                require(valid,"unjustified identity")
                if v==0 and not isinstance(v,bool):
                    i = raw.index(ref)
                    peer = args[3-i] if op=="CASE" and i else args[1-i]
                    require(family(peer)=="NUMERIC","identity requires a numeric operand")
                    if peer.unit:
                        args[i] = expression("REF",(args[i],),peer.dtype,peer.unit)
        if op in ("ADD","SUB","CASE"):
            p0,p1 = (1,2) if op=="CASE" else (0,1)
            a,b = args[p0],args[p1]
            if family(a)=="NUMERIC" and family(b)=="NUMERIC":
                if a.unit and b.unit is None and _untyped_param(b,created):
                    args[p1] = expression("REF",(b,),b.dtype,a.unit)
                elif b.unit and a.unit is None and _untyped_param(a,created):
                    args[p0] = expression("REF",(a,),a.dtype,b.unit)
        obj = expression(op,args)
        if op=="COL" and args[1].id in logical:
            dtype,unit = logical[args[1].id]
            if dtype != obj.dtype:
                obj = expression("CAST",(obj,atom("TYPE",dtype)),dtype,unit)
            elif unit and obj.unit != unit:
                obj = expression("REF",(obj,),obj.dtype,unit)
        for kind,(value,ev) in extras[key].items():
            require(op in _TARGET.get(kind,{op}),"invalid policy target")
            if kind in ("unit","rounding"):
                raw_value = _value(symbol(value,"UNIT" if kind=="unit" else "PLAN"))
                if kind=="unit":
                    require(isinstance(raw_value,str) and obj.unit in (None,raw_value),"unit conflict")
                    if obj.unit is None:
                        obj = expression("REF",(obj,),obj.dtype,raw_value)
                value = raw_value if isinstance(raw_value,str) else canonical_json(raw_value)
            if kind=="parameter_policy":
                require(value=="REQUIRED","missing registered parameter default")
            if kind=="multi_match_reducer" and value.startswith("n"):
                require(value in nodes and nodes[value].op in _AGG,"expected a bound aggregate")
                require(nodes[value].op.lower() in " ".join(normative((ev,))),"missing reducer evidence")
                value = nodes[value].id
            elif not _explicit(kind,value,ev):
                raise ValueError("unsubstantiated policy")
            proposed = control(kind,(ev,),fixed=value)
            require(controls[obj.id].get(kind,proposed)==proposed,"inconsistent policy on shared expression")
            controls[obj.id][kind] = proposed
        for kind in _IMPLICIT.get(op,()):
            controls[obj.id].setdefault(kind,control(kind,(origin,)))
        if op in ("GROUP_BY","PROJECT"):
            reduction = _reducer(args[0],[nodes[k] for _,k in raw[-1]],origin,created)
            if reduction:
                controls[obj.id].setdefault("multi_match_reducer",reduction)
        if key==response["root"] and family(obj)=="NUMERIC" and op in ("DIV","RATIO","MUL","ADD","SUM","AVG"):
            controls[obj.id].setdefault("rounding",control("rounding",(origin,)))
        if op=="RATIO":
            controls[obj.id]["ratio_denominator"] = control("ratio_denominator",(origin,),fixed=args[1].id)
        nodes[key] = obj
        paths[key] = ({args[0].id} if op=="SCAN" else set().union(*(paths[k] for k in _nodes(raw))))
        if op in ("GROUP_BY","WINDOW","PROJECT","FILTER","UNNEST"):
            require(paths[key] <= paths[raw[0]],"expression outside input scope")
        if op=="JOIN":
            left,right,pred = (paths[k] for k in raw[1:])
            require(pred <= left | right and pred & left and pred & right,"unbound join predicate")
        if op=="GROUP_BY" and key==response["root"] and response["grain"]:
            require(set(raw[1])==set(response["grain"]),"inconsistent grouping grain")
    result = nodes[response["root"]]
    require(sources and response["root"] not in identities,"unbound document rule")
    kinds = lambda field: tuple(nodes[k].id for k in response[field])
    aggregates = _aggregate_inputs(created,result,kinds("grain"))
    q = result
    roles = [("result",result.id)]
    if result.dtype!="REL":
        if aggregates:
            # q is the view anchor. The result DAG retains each exact input;
            # independent bases also get explicit names in the materialized view.
            bases = sorted({a.base for a in aggregates.values()})
            q = created[bases[0]]
            if len(bases)>1:
                roles.extend((f"input{i}",base) for i,base in enumerate(bases))
        else:
            q = created[_row_relation(row_inputs(result.id,created),created)]
    for ref in [*response["key"],*response["grain"]]:
        require(nodes[ref].dtype!="REL" and paths[ref] <= paths[response["root"]],"out-of-scope grain")
    guard = nodes.get(response["guard"])
    if guard:
        require(family(guard)=="BOOL" and paths[response["guard"]] <= paths[response["root"]],"invalid guard")
    scope = tuple(sources)
    view = make(View,kind="document_contract",q=q.id,k=kinds("key"),g=kinds("grain"),
                guard=guard.id if guard else None,namespace=digest(scope) if response["key"] else None,
                binding=None,roles=roles,slots=(),sources=scope,evidence=(origin.id,))
    # Visit just the transitive slice, even for a very large physical inventory.
    graph, todo = {}, [*created,view.id]
    added = {**created,view.id:view}
    while todo:
        k = todo.pop()
        if k not in graph:
            item = added.get(k) or physical[k]
            graph[k] = item
            todo.extend(references(item))
    order = TopologicalSorter({k:tuple(references(o)) for k,o in graph.items()}).static_order()
    typecheck(graph,order)
    # Compare definitions independently of their provenance. Repeating an identical
    # formula at another offset neither creates a conflict nor proves a new interpretation.
    semantic = {}
    for obj in created.values():
        if isinstance(obj,Atom):
            val = _value(obj)
            if obj.kind=="OUTPUTS":
                val = [(semantic.get(a,a),semantic.get(b,b)) for a,b in val]
            if obj.kind=="KEYS":
                val = [semantic.get(a,a) for a in val]
            semantic[obj.id] = digest((obj.kind,obj.dtype,val))
        if isinstance(obj,Expr):
            attrs = [(k,[semantic.get(v,v) for v in c.domain]) for k,c in sorted(controls.get(obj.id,{}).items())]
            semantic[obj.id] = digest((obj.op,[semantic.get(a,a) for a in obj.args],obj.dtype,obj.unit,attrs))
    signature = digest((semantic[result.id],[semantic[k] for k in view.k],[semantic[k] for k in view.g],
                        semantic.get(view.guard),scope))
    return DocProgram(name,view,result,tuple(created.values()),tuple(edges),dict(controls),origin,signature,aggregates)
