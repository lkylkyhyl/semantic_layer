"""Declarative contract projection. The adapter never receives task text during construction."""
import json
import re
from statistics import median
from math import ceil

from ..canonical import canonical_json
from ..config import RESOLVE_LIMIT
from ..ir import Atom, DecisionSlot, ExposurePolicy, Expr, FieldRef, ParamPolicy, SourceRef, View
from ..runtime.typecheck import POLICIES
from ..runtime.catalog import SECTIONS, WitnessGraphLayer, size
from ..runtime.gates import ARITY, references, require
from .base import Loss, Projection, TargetCompiler, native_tables


def physical_contract(recoveries):
    nodes, sources, catalog = [], [], []
    for path, item in recoveries.items():
        for t in item.tables:
            sid, root = f"s{len(sources)}", f"r{len(sources)}"
            sources.append({"id": sid, "name": path, "fields": list(t.names)})
            nodes.append({"id": root, "op": "SCAN", "args": [sid], "dtype": "REL"})
            catalog.append({"id": root, "name": path, "kind": "mapping"})
            for i, name in enumerate(t.names):
                key = f"f{len(nodes)}"
                dtype = t.types[i] if t.types and not t.reader else "string"
                nodes.append({"id": key, "op": "COL", "args": [root, name], "dtype": dtype})
                catalog.append({"id": key, "name": name, "kind": "term", "aliases": [path+"."+name],
                                "dtype": dtype})
    return dict(nodes=nodes, sources=sources, catalog=catalog, params=[], checks=[], assumptions=[], unresolved=[])


def _referenced_fields(view,objects):
    """Follow expression inputs only. A SCAN does not cite every field in its source."""
    todo,seen = list(references(view)),set()
    while todo:
        key = todo.pop()
        if key in seen:
            continue
        seen.add(key)
        obj = objects[key]
        if isinstance(obj,Expr):
            if obj.op=="COL":
                yield obj.args[1]
            todo.extend(obj.args)
        elif isinstance(obj,Atom) and obj.kind in ("KEYS","OUTPUTS"):
            items = json.loads(obj.value_json)
            todo.extend(items if obj.kind=="KEYS" else [item[1] for item in items])


def native_contract(graph):
    """Translate typed IR once. Local IDs are stable in deterministic native order."""
    objects = {o.id:o for o in graph.objects}
    local = {k:f"n{i}" for i,k in enumerate(objects)}
    doc = {k:[] for k in (*SECTIONS,"catalog")}
    sources,fields,scan,cols,checks = {},{}, {}, {}, {}
    for o in graph.objects:
        if isinstance(o,FieldRef):
            fields.setdefault(o.owner,[]).append(o)
        elif isinstance(o,Expr) and o.op=="SCAN":
            scan[o.args[0]] = o.id
        elif isinstance(o,Expr) and o.op=="COL":
            cols[o.args] = o.id
    explanations = dict(graph.explanations)
    for name,status,scope in graph.checks:
        cid = "c"+str(len(checks))
        checks[name] = cid
        check = dict(id=cid,name=name,status=status,scope=scope)
        if name in explanations:
            check["reason"] = explanations[name]
        doc["checks"].append(check)

    terms, subjects, constraints = {}, {}, []
    def catalog(key,name,kind,**kw):
        item = dict(id=key,name=name,kind=kind,**kw)
        doc["catalog"].append(item)
        return item

    for o in graph.objects:
        if not isinstance(o,SourceRef) or o.id not in scan:
            continue
        ordered = sorted(fields.get(o.id,()),key=lambda f:f.ordinal)
        locator = json.loads(o.locator)
        files = [row[0][0] for row in locator.get("blocks",())] or [o.path]
        source = dict(id=local[o.id],name=o.path,fields=[f.name for f in ordered],
                      sha256=o.sha256,completeness=str(o.completeness))
        if len(files)>1:
            source["members"] = files
        source["checks"] = [checks[p] for p in files if p in checks]
        doc["sources"].append(source)
        sources[o.id] = source
        catalog(local[scan[o.id]],o.path,"mapping")
        for f in ordered:
            col = cols.get((scan[o.id],f.id))
            key = local[col] if col else local[f.id]
            if not col:
                doc["nodes"].append(dict(id=key,op="COL",args=[local[scan[o.id]],f.name],dtype=f.dtype))
            terms[f.id] = catalog(key,f"{o.path}.{f.name}","term",aliases=[f.name],dtype=f.dtype)
            name = f.name.casefold()
            subjects[name] = f.id if name not in subjects else None

    policies, resources = {}, {}
    attributes = set(POLICIES) | {"unit","rounding","multi_match_reducer","ratio_denominator"}
    parameters = {}
    for o in graph.objects:
        key = local[o.id]
        if isinstance(o,DecisionSlot):
            if o.kind=="annotation":
                continue
            section = ("unresolved" if o.exposure in (ExposurePolicy.CANDIDATE,ExposurePolicy.BLOCKED)
                       else "assumptions")
            policies[o.id] = section
            value = "UNRESOLVED" if section=="unresolved" and "UNRESOLVED" in o.domain else local.get(o.selected,o.selected)
            domain = [local.get(v,v) for v in o.domain]
            doc[section].append(dict(id=key,kind=o.kind,selected=value,domain=domain,param=str(o.param),
                                     exposure=o.exposure.value,backbone=o.backbone.value,state=o.state.value,
                                     assumption_tag=o.assumption_tag,proof=o.proof))
            if o.param!=ParamPolicy.FIXED:
                param = dict(id="p"+key,name=o.kind,policy=str(o.param),slot=key,
                             domain=[v for v in domain if v!="UNRESOLVED"])
                if o.param==ParamPolicy.OVERRIDABLE:
                    param["value"] = value
                parameters[o.id] = param["id"]
                doc["params"].append(param)
        elif isinstance(o,Atom) and o.kind=="TEXT_RESOURCE":
            source = objects[o.anchors[0]]
            resources[source.id] = key
            info = json.loads(o.value_json)
            if len(canonical_json(info.get("headings",())))>1500:
                info.pop("headings")
            doc["sources"].append(dict(id=key,name=source.path,kind=o.kind,fields=[],sha256=source.sha256,
                                       **info))
            catalog(key,source.path,"constraint",description="text resource")
        elif isinstance(o,Atom) and o.kind=="PARAM":
            doc["params"].append(dict(id=key,name=json.loads(o.value_json),dtype=o.dtype,policy="REQUIRED"))
        elif isinstance(o,Atom) and o.kind!="DEPENDENCY_PLAN":
            anchors = [local[x] for x in o.anchors if x in sources]
            value = json.loads(o.value_json)
            node = dict(id=key,op="LIT",args=[value],dtype=o.dtype,sources=anchors)
            if o.kind in ("OUTPUTS","KEYS"):
                node["inputs"] = ([local[v] for v in value] if o.kind=="KEYS" else
                                  [[local[s],local[v]] for s,v in value])
                node["args"] = [o.kind]
            doc["nodes"].append(node)

    def attach(node,slots):
        for role,sid in slots:
            slot = objects[sid]
            if slot.kind=="annotation":
                if slot.selected!="OFF":
                    meta = json.loads(slot.selected)
                    if "label" in meta:
                        node["label"] = meta["label"]
                continue
            if sid in checks:
                node.setdefault("checks",[]).append(checks[sid])
            node.setdefault(policies[sid],[]).append(local[sid])
            node.setdefault("policies",{})[role] = local[sid]
            if sid in parameters:
                node.setdefault("params",[]).append(parameters[sid])
            if role in attributes:
                value = slot.selected if policies[sid]!="unresolved" else "UNRESOLVED"
                node[role] = local.get(value,value)
                if role=="rounding" and value.startswith("{"):
                    node[role] = json.loads(value)
                if role=="zero_denominator_policy" and value=="NULL":
                    node["undefined_on_zero"] = True
                if value in local:
                    node.setdefault("deps",[]).append(local[value])

    labels = {}
    literals = {"CAST":(1,),"ROUND":(1,),"DATE_PART":(0,1,2),"PERIOD_OF":(0,1,2),"JOIN":(0,)}
    for o in graph.objects:
        key = local[o.id]
        if isinstance(o,Expr):
            args = [local[k] for k in o.args]
            if o.op=="COL":
                args[1] = objects[o.args[1]].name
            elif o.op=="LIT":
                args = [json.loads(objects[o.args[0]].value_json)]
            for i in literals.get(o.op,()):
                a = objects[o.args[i]]
                if isinstance(a,Atom):
                    args[i] = json.loads(a.value_json)
            node = dict(id=key,op=o.op,args=args,dtype=o.dtype)
            if o.unit is not None:
                node["unit"] = o.unit
            if o.op=="LIT":
                node["deps"] = [local[o.args[0]]]
            if o.op=="SCAN":
                labels[o.id] = sources[o.args[0]]["name"]
            elif o.op=="COL":
                owner = sources.get(objects[o.args[1]].owner)
                labels[o.id] = (owner["name"]+"." if owner else "")+args[1]
            else:
                labels[o.id] = next((labels[k] for k in reversed(o.args) if labels.get(k)),"")
            if o.id in graph.roots and o.op not in ("SCAN","COL"):
                catalog(key,(o.op.lower()+" "+labels[o.id]).strip(),"constraint" if o.dtype!="REL" else "mapping")
        elif isinstance(o,View):
            node = dict(id=key,op="REF",args=[local[o.q]],dtype="REL",kind=o.kind,
                        key=[local[k] for k in o.k],grain=[local[k] for k in o.g])
            if o.guard:
                node["guard"] = local[o.guard]
            if o.id in checks:
                node["checks"] = [checks[o.id]]
                if o.kind=="document_contract":
                    node["rowwise_verified"] = True
            if o.kind=="computation_steps":
                node["dependency_plan"] = json.loads(objects[dict(o.roles)["plan"]].value_json)
                node["sources"] = [local[x] for x in o.sources]
            elif o.roles:
                node["roles"] = {role:local[v] for role,v in o.roles}
                node["deps"] = list(node["roles"].values())
                if o.kind=="document_contract" and "alternative" in node["roles"]:
                    node["definition_choice"] = json.loads(objects[dict(o.roles)["alternative"]].value_json)
            if o.binding:
                node["binding"] = o.binding.value
            source = objects[o.sources[0]]
            title = source.path+" "+o.kind
            kind = "relation" if o.binding else "mapping"
            classification = None
            if o.kind=="computation_steps":
                plan = node["dependency_plan"]
                title = plan["name"]+" computation steps · "+", ".join(plan["intervals"])
                kind = "constraint"
            for eid in o.evidence:
                ev = objects[eid]
                if ev.test=="DOCUMENT_CLAUSE":
                    anchor = json.loads(ev.claim)
                    if o.kind=="computation_steps":
                        doc.setdefault("citations",{})[local[eid]] = anchor
                        node.setdefault("citations",[]).append(local[eid])
                        if resources[ev.root] not in node["sources"]:
                            node["sources"].append(resources[ev.root])
                        continue
                    node.setdefault("provenance",[]).append(anchor)
                    node.setdefault("sources",[]).append(resources[ev.root])
                    if o.kind=="document_contract":
                        text = re.sub(r"^\s*(?:[-+*]|\d+[.)])\s+","",anchor["text"])
                        text = re.sub(r"\*\*(.+?)\*\*",r"\1",text).replace(chr(96),"")
                        title = " ".join(text.split())[:120]
                        classification = anchor.get("classification")
                        kind = "constraint"
                elif ev.test in ("ENUM_DRIFT","COLLECTION_DRIFT","SCALAR_FILTER"):
                    node["drift"] = json.loads(ev.claim)
                    node.setdefault("checks",[]).append(checks[eid])
                    title = o.kind+" "+labels.get(dict(o.roles)["field"],source.path)
                    kind = "constraint"
            item = catalog(key,title,kind)
            if classification=="EXAMPLE":
                item["priority"] = 0
            elif classification=="FORMULA":
                # The left side of an explicit equation is an exact lookup term.
                if match := re.search(r"\b([^\W\d]\w*)\s*=(?!=)",title):
                    item["aliases"] = [match[1]]
            if o.kind in ("domain_review","collection_rule","scalar_rule","document_contract"):
                constraints.append((o,item,classification))
        else:
            continue
        attach(node,o.slots)
        doc["nodes"].append(node)
    # Navigation edges live only in the catalog. Adding them to COL dependencies
    # would turn every field referenced by a constraint into a dependency cycle.
    for view,item,kind in sorted(constraints,key=lambda row:(row[0].kind=="document_contract",row[2]!="FORMULA")):
        if kind=="EXAMPLE":
            continue
        fields_used = set(_referenced_fields(view,objects))
        # A definition can name its output while the expression reads only inputs.
        # An unqualified heading must identify exactly one physical field.
        if view.kind=="document_contract":
            heading,colon,_ = item["name"].partition(":")
            if colon and (fid := subjects.get(heading.strip().casefold())):
                fields_used.add(fid)
        for fid in fields_used:
            if fid in terms:
                terms[fid].setdefault("related",[]).append(item["id"])
    doc["schema"] = "wg-contract-1"
    return doc


class DABCompiler(TargetCompiler):
    target = "dab"

    def __init__(self, contract=None, wrapper=lambda layer:layer):
        self.contract, self.wrapper = contract, wrapper

    def capabilities(self):
        return {"schema": "wg-contract-1", "max_chars": RESOLVE_LIMIT, "declarative": True}

    def project(self, native_snapshot):
        contract = self.contract
        if contract is None:
            contract = native_contract(native_snapshot)
        elif native_snapshot is not None:
            _, tables = native_tables(native_snapshot)
            available = {}
            for loc,(schema,_) in tables.items():
                available.setdefault(loc[0],[]).append({name for _, name in schema})
            for source in self.contract["sources"]:
                require(any(set(source["fields"]) <= fields for fields in available.get(source["name"],())),
                        "unbound contract source")
        catalog = contract["catalog"]
        require(catalog, "no contract roots")
        keys = tuple(row["id"] for row in catalog)
        require(len(keys) == len(set(keys)), "duplicate catalog item")
        return Projection(contract,dict.fromkeys(keys,Loss.EXACT),keys)

    def serialize(self, projection, staging_dir):
        (staging_dir / "contract.json").write_text(canonical_json(projection.documents))

    def readback(self, staging_dir):
        return json.loads((staging_dir / "contract.json").read_text())

    def validate(self, staging_dir):
        doc = self._validated = self.readback(staging_dir)
        for node in doc["nodes"]:
            require(ARITY.get(node["op"]) == len(node["args"]), "invalid contract operator or arity")
        native = WitnessGraphLayer(doc)
        layer = self.wrapper(native)
        sizes = []
        complete = executable = 0
        browse = layer.execute("browse_semantics", dict(query="", kind="all", limit=12))
        require(0 < len(browse["items"]) <= 6, "invalid catalog")
        for item in doc["catalog"]:
            args = dict(mentions=[item["id"]], context="")
            payload = layer.execute("resolve_semantics", args)
            require(payload == native.execute("resolve_semantics", args) and not payload.get("truncated"),
                    "catalog changed the payload")
            require(size(payload) <= RESOLVE_LIMIT and payload["schema"] == "wg-contract-1", "contract budget")
            require(payload["complete"] or payload["missing"] and not payload["executable"], "invalid closure")
            complete += payload["complete"]
            executable += payload["executable"]
            sizes.append(size(payload))
        sizes.sort()
        return dict(passed=True, roots=len(sizes), p50=median(sizes), p95=sizes[ceil(.95*len(sizes))-1],
                    maximum=max(sizes),truncation=0,complete=complete,executable=executable,
                    sources=len(doc["sources"]))
