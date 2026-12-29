"""Read the selected IR directly. Target names are resolved only at projection time."""
import json
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from itertools import product
from pathlib import PurePosixPath
import re

from ..canonical import canonical_json
from ..config import COUNT_LIMIT
from ..candidates.attributes import distinct_items
from ..candidates.keys import identifier
from ..candidates.hierarchy import extend, groups as abstract_groups
from ..candidates.measures import aggregate, numeric_marker, numeric_value, publication_aggregate
from ..ir import Backbone, Completeness, DecisionSlot, EvidenceState, ExposurePolicy, FieldRef, SourceRef, View
from ..recovery.detect import safe_name
from ..recovery.layouts import _period
from ..runtime.gates import guard_term
from ..verify.structural import NON_NULL_SUPPORT
from ..v16_flags import enabled
from ..verify.decomposition import verified_reference
from .base import Loss
from .publication import Detail
from .ob_checks import _eob, metric_ref, quote


class ProgramIndex:
    def __init__(self,graph,*,recovered=None):
        self.objects = {o.id:o for o in graph.objects}
        self.views = [v for v in graph.objects if isinstance(v,View) and v.kind!="physical"]
        self.files, self.rows, self.fields = {}, {}, {}
        self.annotations, self.properties, self.publications = {}, {}, {}
        self.observed = {}
        self.domains = {}
        self.unresolved = {}
        self.rejected_roles = set()
        ma = enabled("ma")
        for v in self.views:
            if v.kind=="entity":
                for key in v.evidence:
                    observation = self.objects[key]
                    if enabled("mb") and observation.test=="DOMAIN_REPLAY":
                        from ..verify.domains import validated_rules
                        fact = json.loads(observation.claim)
                        fid = fact["field"]
                        atom = self.objects[fact["atom"]]
                        plan = json.loads(atom.value_json)
                        if (atom.kind!="DOMAIN" or atom.anchors!=(fid,) or
                                observation.root!=self.objects[fid].owner or observation.root not in v.sources or
                                observation.state!=EvidenceState.VERIFIED_INSTANCE or
                                observation.support!=(plan["support"],plan["support"]) or
                                set(observation.anchors)!={fid,atom.id}):
                            raise ValueError("invalid domain replay")
                        rules = validated_rules(plan,self.objects[fid],self.objects,recovered)
                        self.domains[fid] = rules,plan["positive"]
                    if observation.test=="FIELD_SEMANTICS":
                        fact = json.loads(observation.claim)
                        self.observed.setdefault(fact["field"],{}).update(fact["items"])
            elif v.kind=="relationship":
                if v.guard or self.inclusion(v).get("kind")!="STRICT_FK":
                    self.unresolved.setdefault(v.sources[0],set()).update(x.name for x,y in self.pairs(v))
            elif v.kind=="ENTITY_PROJECTION":
                self.fields.setdefault(v.sources[0],{})
            meta = {}
            for _,sid in v.slots:
                slot = self.objects[sid]
                if slot.kind=="annotation" and slot.exposure in (ExposurePolicy.DIRECT,ExposurePolicy.CONDITIONAL):
                    item = json.loads(slot.selected)
                    for fid,attributes in item.pop("fields",{}).items():
                        self.properties.setdefault(fid,{}).update(attributes)
                    self.publications.update(item.pop("publication",{}))
                    meta.update(item)
            self.annotations[v.id] = meta
        for o in graph.objects:
            if isinstance(o,SourceRef):
                loc = json.loads(o.locator)
                if "blocks" in loc:
                    self.files[o.id] = tuple(tuple(block[0]) for block in loc["blocks"])
                    self.rows[o.id] = sum(block[3] for block in loc["blocks"])
            elif isinstance(o,FieldRef) and o.owner in self.fields:
                self.fields[o.owner][o.name] = o
            elif isinstance(o,DecisionSlot) and o.kind=="join_key" and (
                    o.selected=="OFF" or ma and o.backbone!=Backbone.DETERMINED):
                for key in o.evidence:
                    ev = self.objects[key]
                    if ma and ev.test=="IND" and o.backbone!=Backbone.DETERMINED:
                        claim = json.loads(ev.claim)
                        if isinstance(claim,dict):
                            self.unresolved.setdefault(ev.root,set()).update(x for x,_ in claim["columns"])
                    if ev.test=="BRANCH_PRESENCE" and o.selected=="OFF":
                        col = json.loads(ev.claim)["attribute"]
                        self.rejected_roles.update(f for f in ev.anchors if self.objects[f].name==col)

    def column(self,expr):
        node = self.objects[expr]
        return self.objects[node.args[1]]

    def exact_projection(self,view,keys,attrs):
        """A zero error rate on just the non-null slice cannot transfer ownership."""
        source, = view.sources
        if not attrs.isdisjoint(self.unresolved.get(source,())):
            return False
        if not attrs or self.objects[source].completeness!=Completeness.COMPLETE:
            return False
        rows = self.rows[source]
        slot = self.objects.get(dict(view.slots).get("entity_bundle"))
        if enabled("ma"):
            if not slot or not rows:
                return False
            for eid in slot.evidence:
                ev = self.objects[eid]
                if (ev.test!="LOSSLESS_OWNERSHIP" or ev.root!=source
                        or ev.state!=EvidenceState.VERIFIED_INSTANCE or ev.support!=(rows,rows)):
                    continue
                proof = json.loads(ev.claim)
                if (proof["selection"]==slot.selected and set(proof["key"])==set(keys)
                        and set(proof["attributes"])==attrs and proof["occurrences"]==rows):
                    break
            else:
                return False
        elif slot and slot.backbone!=Backbone.DETERMINED:
            return False
        key,proven = frozenset(keys),set()
        for eid in view.evidence:
            ev = self.objects[eid]
            if (ev.test!="APPROX_FD" or ev.root!=source or ev.state!=EvidenceState.VERIFIED_INSTANCE
                    or ev.completeness!=Completeness.COMPLETE or ev.support!=(rows,rows)):
                continue
            x,y,policy,errors = json.loads(ev.claim)
            determinant = {x} if isinstance(x,str) else set(x)
            if determinant==key and policy==NON_NULL_SUPPORT and not errors:
                proven.add(y)
        return attrs<=proven

    def participant_paths(self,view):
        if not enabled("ma") or not (paths:=self.fact(view,"PARTICIPANT_PATHS")):
            return
        for k in view.evidence:
            ev = self.objects[k]
            if (ev.completeness,ev.state) not in ((Completeness.COMPLETE,EvidenceState.VERIFIED_INSTANCE),
                                                 (Completeness.SAMPLE,EvidenceState.SUPPORTED)):
                return
        links = {self.selected(v,"join_key"):v for v in self.views
                 if v.kind=="relationship" and v.sources[0]==view.sources[0]}
        for path in paths:
            if path.get("basis") not in ("DECLARED_PAIR_KEY","DIRECTED_ROLES"):
                continue
            pair = [links.get(path[k]) for k in ("left","right")]
            if all(v and verified_reference(self,v,declared_incidence=True) for v in pair):
                yield tuple(pair)

    def pairs(self,view):
        return self.join_pairs(view.q)

    def join_pairs(self,query):
        def walk(key):
            expr = self.objects[key]
            if expr.op=="AND":
                for arg in expr.args:
                    yield from walk(arg)
            elif expr.op=="EQ":
                yield tuple(self.column(k) for k in expr.args)
            else:
                raise ValueError("unsupported link predicate")
        return tuple(walk(self.objects[query].args[3]))

    def guard(self,view):
        if enabled("mc") and view.kind=="GUARDED_SUBTYPE":
            if plan:=self.fact(view,"GUARD_POPULATION"):
                from ..verify.populations import population
                population(self.objects,view)
                return self.objects[plan["field"]],plan["value"]
        if term:=guard_term(self.objects,view):
            field,atom = term
            return field,json.loads(atom.value_json)

    def supported_guard(self,view,term=None):
        return self.guard_payload(view,term or self.guard(view)) is not None

    def guard_payload(self,view,term):
        """Return the exclusively owned fields, or None for an unsupported assertion."""
        if not term:
            return
        field,value = term
        link = view.kind=="relationship"
        role = "join_key" if link else "guard"
        slot = self.objects.get(dict(view.slots).get(role))
        if not slot or slot.kind!=role or slot.exposure not in (ExposurePolicy.DIRECT,ExposurePolicy.CONDITIONAL):
            return
        if link:
            inclusion = self.inclusion(view)
            if (slot.selected=="OFF" or inclusion.get("guard")!=[field.name,value]
                    or inclusion.get("kind")!="STRICT_FK"):
                return
            pairs = self.pairs(view)
            if (inclusion.get("columns")!=[[a.name,b.name] for a,b in pairs]
                    or inclusion.get("right")!=pairs[0][1].owner):
                return
        elif slot.selected!=view.kind:
            return
        pending = {self.column(k).id for r,k in view.roles if r.startswith("payload")}
        exclusive,verified = [],False
        for key in view.evidence:
            ev = self.objects[key]
            if ev.state not in (EvidenceState.DECLARED,EvidenceState.VERIFIED_INSTANCE,EvidenceState.SUPPORTED):
                continue
            if ev.test=="BRANCH_PRESENCE" and ev.root==field.owner and field.id in ev.anchors:
                fact = json.loads(ev.claim)
                if fact["discriminator"]!=field.name:
                    continue
                if link:
                    if fact.get("exclusive")==value and any(
                            x.id in ev.anchors and x.name==fact["attribute"] for x,_ in pairs):
                        return ()
                elif value in fact.get("separated",fact["values"]):
                    verified = True
                    if pending and value in fact.get("populated",()):
                        for fid in ev.anchors:
                            if fid in pending and self.objects[fid].name==fact["attribute"]:
                                pending.remove(fid)
                                if fact.get("exclusive")==value:
                                    exclusive.append(self.objects[fid])
            elif not link and ev.test in ("ROLE_DOMAIN","PREDICATE_ROLE"):
                claim = json.loads(ev.claim)
                owner = ev.root
                if ev.state==EvidenceState.DECLARED:
                    owner,claim = claim
                if isinstance(claim,dict):
                    col,values = claim["discriminator"],claim["values"]
                else:
                    col,values = claim
                if owner!=field.owner or col!=field.name or value not in values:
                    continue
                if view.kind=="GUARDED_CONSTANT" or (ev.test=="ROLE_DOMAIN" and
                        (ev.state==EvidenceState.DECLARED or isinstance(claim,dict) and claim.get("declared"))):
                    verified = True
            if verified and not pending:
                return exclusive

    def match_count(self,view):
        for key in view.evidence:
            evidence = self.objects[key]
            if evidence.test=="KEY_FREQ":
                return json.loads(evidence.claim)["pairs"]

    def inclusion(self,view):
        for key in view.evidence:
            evidence = self.objects[key]
            if evidence.test=="IND":
                if view.guard and (evidence.root!=view.sources[0] or evidence.state not in
                                   (EvidenceState.VERIFIED_INSTANCE,EvidenceState.SUPPORTED)):
                    return {}
                claim = json.loads(evidence.claim)
                if isinstance(claim,dict):
                    return claim
        return {}

    def fact(self,view,test):
        for key in view.evidence:
            evidence = self.objects[key]
            if evidence.test==test:
                return json.loads(evidence.claim)

    def physical_grain(self,view,binding):
        """Recover a supported UCC from the same slot as a repeated subject."""
        owner, = view.sources
        members = binding.members
        rows = sum(t.rows for t in members)
        if (not rows or self.objects[owner].completeness!=Completeness.COMPLETE or
                set(self.files[owner])!={t.locator for t in members}):
            return
        headers = {h.name:h for h in members[0].headers}
        subject = {self.column(k).name for k in view.k}
        identifiers = {c for c in headers if identifier(c)}
        dimensions = set(members[0].tags.get("grain_dimensions",()))
        excluded = set(members[0].tags.get("grain_excluded",()))
        participants = set()
        incoming = set()
        for edge in self.views:
            if edge.kind!="relationship" or owner not in edge.sources or edge.guard:
                continue
            if not any(self.objects[k].test=="IND" and self.objects[k].state==EvidenceState.VERIFIED_INSTANCE
                       for k in edge.evidence):
                continue
            ref = self.inclusion(edge)
            if ref.get("kind")!="STRICT_FK" or ref.get("source_nulls") or not ref.get("target_unique"):
                continue
            pairs = self.pairs(edge)
            if pairs[0][0].owner==owner:
                participants.update(x.name for x,_ in pairs)
            if pairs[0][1].owner==owner and len(pairs)>1:
                incoming.add(frozenset(y.name for _,y in pairs))
        slot = self.objects[dict(view.slots)["identity"]]
        supported = {}
        for key in slot.evidence:
            ev = self.objects[key]
            # Only minimal, non-null full-bag observations carry this support.
            # A nullable SQL UNIQUE or a sampled tuple is insufficient.
            if (ev.test!="UCC" or ev.root!=owner or ev.state!=EvidenceState.VERIFIED_INSTANCE or
                    ev.completeness!=Completeness.COMPLETE or ev.support!=(rows,rows)):
                continue
            columns = json.loads(ev.claim)
            group = frozenset(columns)
            if (not group <= headers.keys() or group & excluded
                    or any(aggregate(headers[c].raw) for c in group)):
                continue
            # An incoming composite reference anchors a physical key even
            # when its columns do not include the chosen subject identifier.
            supported_parts = group <= identifiers | participants | dimensions
            linked = group & participants or (subject < group and group & identifiers)
            if group in incoming or (supported_parts and linked):
                supported[group] = [headers[c].safe for c in columns]
        # An incoming reference can distinguish an otherwise ambiguous UCC.
        strongest = (incoming & supported.keys()) or supported.keys()
        if len(strongest)==1:
            return supported[next(iter(strongest))]

    def selected(self,view,role):
        return self.objects[dict(view.slots)[role]].selected

    def name(self,view,fallback,value=None):
        meta = self.annotations[view.id]
        if value is not None:
            return meta.get("labels",{}).get(canonical_json(value),fallback)
        return meta.get("label",fallback)


@dataclass(slots=True)
class _Projection:
    views: list
    keys: tuple
    attrs: set
    strong: bool
    owned: frozenset = frozenset()


def _projections(index,views,base,field):
    """Coalesce equal keys in native order. Keep the first ordered identity for references."""
    groups,primary = {},frozenset(base)
    for v in views:
        keys = tuple(index.column(k) for k in v.k)
        columns = tuple(map(field,keys))
        identity = frozenset(columns)
        if not identity or identity==primary:
            continue
        names = tuple(k.name for k in keys)
        plan = index.objects[index.objects[v.q].args[1]]
        attrs = set(json.loads(plan.value_json)).difference(names)
        fields = index.fields[v.sources[0]]
        group = groups.setdefault(identity,_Projection([],columns,set(),True))
        group.views.append(v)
        group.attrs.update(field(fields[c]) for c in attrs)
        group.strong &= index.exact_projection(v,names,attrs)
    keys = primary.union(*groups)
    counts = Counter(c for p in groups.values() if p.strong for c in p.attrs)
    for p in groups.values():
        if p.strong:
            p.owned = frozenset(c for c in p.attrs-keys if counts[c]==1)
    return groups.values()


class _Endpoints:
    """An ordered target key and an exclusively owned FK payload are different roles."""
    def __init__(self):
        self.targets = {}
        self.owners = {}

    def publish(self,table,projection,subject):
        self.targets[table,projection.keys] = subject
        for col in projection.owned:
            self.owners[table,col] = subject

    def resolve(self,a,b,pairs,src,dst,strict):
        if strict:
            owner = self.owners.get((a,pairs[0][0]))
            if owner and all(self.owners.get((a,x)) is owner for x,_ in pairs):
                src = owner
        return src,self.targets.get((b,tuple(y for _,y in pairs)),dst)


def _unique(label,names):
    base,n = label,1
    while label in names:
        n += 1
        label = f"{base}_{n}"
    names.add(label)
    return label


def _endpoint_name(detail, fallback):
    words = detail["stem"] or detail["qualifier"]
    return "".join(w.capitalize() for w in words) or fallback


def _unmapped(graph,coverage,reasons):
    for key in graph.roots:
        if key.startswith("Expr:") and key not in coverage:
            coverage[key] = Loss.UNSUPPORTED
            reasons[key] = "parameterized analytical contract retained in native IR"


def _literal(value):
    if isinstance(value,bool):
        return "TRUE" if value else "FALSE"
    return str(value) if isinstance(value,(int,float)) else "'"+value.replace("'","''")+"'"


def _guard_label(index,view,field,value):
    label = index.name(view,safe_name(f"{field.name}_{value}"),value)
    if (enabled("mc") and view.kind=="GUARDED_SUBTYPE" and view.k
            and field.name.casefold() in {"type","role","kind","subtype","class"}
            and isinstance(value,str) and re.fullmatch(r"[A-Za-z]{3,}",value)
            and not value.isupper() and value.casefold() not in {"true","false","unknown","other"}
            and label.replace("_","").casefold()==field.name.casefold()+value.casefold()
            and index.fact(view,"GUARD_POPULATION") and index.guard_payload(view,(field,value))):
        # An exclusive payload grounds the role. Keep opaque codes, qualified
        # discriminator names and any independent annotation intact.
        return value[:1].upper()+value[1:]
    return label


def _enum_clause(values):
    """Keep the exact lexical domain when a reader preserves physical strings.

    File-level readers can infer BOOLEAN for yes/no or DOUBLE for integers
    with missing cells, and spreadsheets serialize mixed-column booleans as
    TRUE/FALSE while openpyxl stringifies them as True/False.
    """
    raw_values = list(values)
    for value in values:
        if value in ("True","False"):
            for spelling in (value.upper(),value.lower()):
                if spelling not in raw_values:
                    raw_values.append(spelling)
    raw = ",".join(map(_literal,raw_values))
    aliases = set()
    boolean = {"yes":"true","no":"false","true":"true","false":"false","t":"true","f":"false"}
    for value in values:
        if not isinstance(value,str):
            continue
        if value.casefold() in boolean:
            aliases.add(boolean[value.casefold()])
        elif re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?",value):
            number = Decimal(value)
            rendered = str(float(number))
            if Decimal(rendered)==number:
                aliases.add(rendered)
            if number==number.to_integral_value():
                aliases.add(str(int(number)))
    aliases.difference_update(raw_values)
    if not aliases:
        return f"value IN ({raw})"
    typed = ",".join(map(_literal,sorted(aliases)))
    return (f"CAST(value AS VARCHAR) IN ({raw}) OR "
            f"(typeof(value) <> 'VARCHAR' AND CAST(value AS VARCHAR) IN ({typed}))")


def _layout_dataset(name,parent,physical,binding,plan):
    """Emit one fixed-coordinate query. Keep the original dataset addressable."""
    from .ob import extension,field
    t = binding.members[0]
    ext = _eob(physical)
    raw = name+"_raw"
    parse = dict(ext["parse"])
    ordinal = "column_ordinal"
    if plan["kind"]=="TRANSPOSE":
        attributes = plan["attributes"]
        cols = [safe_name(a) for a in attributes]
        while ordinal in cols:
            ordinal += "_"
        names = [f"c{i}" for i in range(len(t.headers))]
        parse = dict(header=False,delimiter=t.reader.delimiter,names=names,encoding=t.reader.encoding,
                     skiprows=t.block.start,nrows=t.rows+1,read_as_text=True,keep_default_na=False)
        fragments = []
        for i,source in enumerate(names[1:],1):
            expressions = [f"max({source}) FILTER (WHERE c0={_literal(a)}) AS {quote(c)}"
                           for a,c in zip(attributes,cols,strict=True)]
            fragments.append(f"SELECT {','.join(expressions)}, {i} AS {quote(ordinal)} FROM raw.{quote(raw)}")
        # Balance the tree even for the widest permitted layout.
        while len(fragments)>1:
            fragments = ["("+" UNION ALL ".join(fragments[i:i+2])+")" for i in range(0,len(fragments),2)]
        source = "SELECT * FROM "+fragments[0]+" AS transposed"
        fields = [field(c,c) for c in cols]+[field(ordinal,ordinal,"Integer")]
        keys = dict(primary_key=[cols[0]])
    else:
        positions = [g[0] for g in plan["groups"]]
        cols = [h.safe for h in t.headers]
        keep = [c for i,c in enumerate(cols) if i not in positions]
        occupied = set(keep)
        def fresh(s):
            while s in occupied:
                s += "_"
            occupied.add(s)
            return s
        period,ordinal,value,row = map(fresh,(safe_name(plan["period_type"]),ordinal,"value","row_ordinal"))
        tuples = [f"({_literal(label)},{i},w.{quote(cols[i])})"
                  for label,i in zip(plan["label_text"],positions,strict=True)]
        attrs = "".join(",w."+quote(c) for c in keep)
        source = (f"SELECT p.label AS {quote(period)},p.pos AS {quote(ordinal)},p.cell AS {quote(value)},"
                  f"w.{quote(row)}{attrs} FROM (SELECT *,row_number() OVER () AS {quote(row)} "
                  f"FROM core.{quote(parent)}) w CROSS JOIN LATERAL (VALUES {','.join(tuples)}) p(label,pos,cell)")
        fields = [field(period,period),field(ordinal,ordinal,"Integer"),field(value,value),
                  field(row,row,"Integer"),*(field(c,c) for c in keep)]
        keys = dict(unique_keys=[[row,ordinal]])
    meta = dict(source_kind=ext["source_kind"],raw=dict(path=binding.path,table=raw),parse=parse,
                logical_layout=plan,physical_dataset=parent)
    return dict(name=name,source=source,fields=fields,custom_extensions=extension(**meta),**keys)


def member_partitions(graph,*,index=None):
    """Members with identical neighborhoods can share one rectangular binding."""
    from collections import defaultdict
    index = index or ProgramIndex(graph)
    signatures = defaultdict(set)
    for sid,files in index.files.items():
        for loc in files:
            signatures[loc].add((sid,))
    for view in index.views:
        if view.kind!="relationship" or not (support:=index.fact(view,"MEMBER_SUPPORT")):
            continue
        for item in support["matrix"]:
            if item["supported"]:
                a,b = tuple(item["left"]),tuple(item["right"])
                signatures[a].add((view.id,0,b))
                signatures[b].add((view.id,1,a))
    return {key:frozenset(value) for key,value in signatures.items()}


def _is_wide_matrix(index,base,binding):
    """Keep wide cells on their source or unpivot, outside row occurrence mappings."""
    for view in index.views:
        if view.sources[0]!=base.sources[0]:
            continue
        if view.kind=="PERIOD_UNPIVOT":
            return True
        if view.kind=="UNPIVOT_PERIOD_GROUP" and (layout:=index.fact(view,"LAYOUT")) and layout[0]=="PERIOD":
            return True
    for member in binding.members:
        headers = member.headers
        if len(headers)<4:
            continue
        cells = sum(len(h.path)>=2 or _period(h.raw,True) is not None for h in headers)
        if 2*cells>=len(headers):
            return True
    return False


def ob_views(graph,bindings,doc,coverage,reasons,ledger,critical,*,index=None,domains=None,metric_checks=None):
    from .ob import _set_grain,expression,extension,relationship
    from .identities import family_key, namespace, occurrence, translate
    ma = enabled("ma")
    index = index or ProgramIndex(graph)
    sm,on,mp = doc["semantic_model"],doc["ontology"],doc["mapping"]
    datasets = {ds["name"]:ds for ds in sm["datasets"]}
    names = {t.locator:n for n,b in bindings.items() for t in b.members}
    for v in graph.objects:
        if isinstance(v,View) and v.kind=="physical":
            members = index.files[index.objects[v.q].args[0]]
            n = sum(p in names for p in members)
            coverage[v.id] = Loss.EXACT if n==len(members) else Loss.STRUCTURAL_LOSS if n else Loss.UNSUPPORTED
            if n!=len(members):
                reasons[v.id] = "PARTIAL_FAMILY" if n else "SOURCE_UNAVAILABLE"

    logical = {}
    for view in index.views:
        if view.kind not in ("UNPIVOT_PERIOD_GROUP","TRANSPOSE_TABLE"):
            continue
        expr = index.objects[view.q]
        plan = json.loads(index.objects[expr.args[1]].value_json)
        files = index.files[view.sources[0]]
        if plan["kind"] not in ("PERIOD","TRANSPOSE") or len(files)!=1 or files[0] not in names:
            continue
        parent = names[files[0]]
        name = _unique(parent+"_"+plan["kind"].lower(),set(datasets))
        ds = _layout_dataset(name,parent,datasets[parent],bindings[parent],plan)
        bindings[name] = bindings[parent]
        datasets[name] = ds
        sm["datasets"].append(ds)
        logical[view.id] = name
        index.files[view.id] = files
        for f in ds["fields"]:
            concept = name+"__"+f["name"]
            on["ontology"].append(dict(concept=concept,type="ValueType"))
            mp["concept_mappings"].append(dict(concept=concept,object_mappings=[dict(expression=name+"."+f["name"])]))
    def physical(sid):
        if sid in logical:
            return [logical[sid]]
        return sorted({names[p] for p in index.files[sid] if p in names})
    def field(name,col):
        if col.owner in logical:
            return datasets[name]["fields"][col.ordinal]["name"]
        return bindings[name].members[0].headers[col.ordinal].safe
    concepts = {c["concept"]:c for c in on["ontology"]}
    mappings = {c["concept"]:c for c in mp["concept_mappings"]}
    used, value_types, entities = set(concepts), {}, {}
    relationships = {r["name"] for r in sm.get("relationships",())}
    for fid in dict.fromkeys((*index.observed,*index.properties,*index.domains)):
        meta = index.properties.get(fid)
        if not meta:
            meta = index.observed.get(fid,{})
        elif observed := index.observed.get(fid):
            meta = observed | {k:v for k,v in meta.items() if v}
        if "na_values" in meta and "value_labels" in meta:
            meta = distinct_items(meta)
        col = index.objects[fid]
        for name in physical(col.owner):
            token = field(name,col)
            key = name+"__"+token
            if (name,token) in value_types:
                continue
            target = datasets[name]["fields"][col.ordinal]
            concept = concepts[key]
            if display := meta.get("label"):
                value_type = _unique("".join(x.capitalize() for x in name.split("_"))+
                                     display[:1].upper()+display[1:],used)
                value_types[name,token] = value_type
                concept.update(concept=value_type,description=meta["description"])
                mappings[key]["concept"] = value_type
                target.update(label=display,description=meta["description"])
            ext = _eob(target)
            if meta.get("unit"):
                unit = meta["unit"]
                if isinstance(unit,dict):
                    sibling = index.objects[unit["from_column"]]
                    if sibling.owner==col.owner:
                        ext["unit"] = {"from_column":name+"."+field(name,sibling)}
                else:
                    ext["unit"] = {"fixed":unit}
            if meta.get("value_labels"):
                ext["value_labels"] = meta["value_labels"]
            # Keep independently documented numeric exclusions in both the
            # field and the formula, even if an optional label was declined.
            confirmed = index.observed.get(fid,{}).get("na_values",())
            missing = {x for x in meta.get("na_values",()) if not numeric_marker(x)}
            missing.update(x for x in confirmed if numeric_marker(x))
            missing.difference_update(meta.get("value_labels",{}))
            if missing:
                ext["na_values"] = sorted(missing)
            if ext:
                target["custom_extensions"] = extension(**ext)
            requires = []
            if meta.get("enum"):
                values = meta["enum"]
                sql = _enum_clause(values)
                requires.append(sql)
                if enabled("mb") and domains is not None:
                    # Keep lexical membership independent of file-level type aliases.
                    outside = max(map(str,values),key=len)+"!"
                    probes = (outside,)
                    if {"0","1"}.issubset(values) and "2" not in values:
                        probes += ("2",)
                    domains[concept["concept"],sql] = (str(values[0]),probes)
            if enabled("mb") and fid in index.domains:
                from ..verify.domains import counterexample, lower
                rules,positive = index.domains[fid]
                sql = lower(rules)
                requires.append(sql)
                if domains is None:
                    raise ValueError("missing domain fixture registry")
                domains[concept["concept"],sql] = (positive,tuple(map(counterexample,rules)))
            elif not enabled("mb") and "compare" in meta:
                op,bound = meta["compare"]
                requires.append(f"CAST(value AS DECIMAL(38,12)) {op} {bound}")
            if requires:
                concept["requires"] = requires

    original = {n:dict(ds,fields=list(ds["fields"])) for n,ds in datasets.items()}
    shared, member_keys, local_ids, family_roles = {}, {}, {}, {}
    occurrences = set()

    def support_type(name,col):
        concept = _unique(name+"__"+col,used)
        value_types[name,col] = concept
        on["ontology"].append(dict(concept=concept,type="ValueType"))
        mp["concept_mappings"].append(dict(concept=concept,object_mappings=[dict(expression=name+"."+col)]))

    def entity(name,cols,label,meta=None,attributes=(),*,family=None,conditional=False):
        if family is not None:
            member = namespace(datasets[name],name)
            if (name,member) not in value_types:
                support_type(name,member)
            def register(concept):
                ext = _eob(datasets[name])
                ext.setdefault("member_subjects",{})[concept["concept"]] = cols[1:]
                datasets[name]["custom_extensions"] = extension(**ext)
            cols = [member,*cols]
            if family in shared:
                concept,master,attr_roles = shared[family]
                register(concept)
                refs = [dict(relationship=r,expression=name+"."+c)
                        for r,c in zip(concept["identify_by"],cols,strict=True)]
                obj = dict(referent_mappings=refs)
                master["object_mappings"].append(obj)
                # Reuse logical roles and bind them on this member's occurrence.
                props = []
                for f in attributes:
                    col = f["name"]
                    if col in cols:
                        continue
                    role,value_type = attr_roles[col]
                    props.append(dict(relationship=role,object_mapping=dict(
                        concept=value_type,expression=name+"."+col)))
                if props:
                    master["link_mappings"].append(dict(object_mapping=obj,children=props))
                return concept,dict(concept=concept["concept"],object_mappings=[obj],
                                    link_mappings=master["link_mappings"])

        label = _unique(label,used)
        def vt(col):
            return value_types.get((name,col),name+"__"+col)
        roles = [dict(name="by_"+col,roles=[dict(concept=vt(col))],verbalizes=[label+" has "+col])
                 for col in cols]
        concept = dict(concept=label,type="EntityType",relationships=roles)
        on["ontology"].append(concept)
        if meta:
            concept["description"] = meta["description"]
        taken = {r["name"] for r in roles}
        props,attr_roles = [],{}
        for f in attributes:
            col = f["name"]
            if col in cols:
                continue
            role = _unique(f.get("label",col),taken)
            value_type = vt(col)
            attr_roles[col] = role,value_type
            roles.append(dict(name=role,roles=[dict(concept=value_type)],verbalizes=[label+" has "+role]))
            if cols:
                props.append(dict(relationship=role,object_mapping=dict(concept=value_type,expression=name+"."+col)))
        if not cols:
            return concept,None
        concept["identify_by"] = ["by_"+col for col in cols]
        refs = [dict(relationship=r["name"],expression=name+"."+col) for col,r in zip(cols,roles)]
        obj = dict(referent_mappings=refs)
        mapping = dict(concept=label,object_mappings=[obj])
        if props:
            mapping["link_mappings"] = [dict(object_mapping=obj,children=props)]
        if not conditional:
            mp["concept_mappings"].append(mapping)
        if family is not None:
            register(concept)
            shared[family] = concept,mapping,attr_roles
            local_ids[concept["concept"]] = tuple(cols[1:])
            mapping.setdefault("link_mappings",[])
        return concept,mapping

    def connect(name,subject,target,cols,label=None,description=None,when=None,*,destination=None,
                reference=None):
        """Bind both sides of an ontology edge on the source occurrence."""
        src,mapping = subject
        dest,_ = target
        if ma and dest["concept"] in occurrences:
            return False
        if when and (not mapping or len(src["identify_by"])!=1 or len(cols)!=1
                     or dest.get("identify_by")!=["by_"+cols[0][1]]):
            return False
        related = dict(concept=dest["concept"])
        if label is None:
            label = "has_"+"_".join(x for x,_ in cols)
        else:
            related["name"] = _unique("related",{src["concept"]})
        # Physical links have per-shard names. An unlabelled FK has one logical
        # view across shards, even when several FKs point to the same concept.
        base_role = index.name(reference,reference.id) if reference else label
        edge = src["concept"],base_role,dest["concept"]
        role = family_roles.get(edge)
        if role is None:
            role = _unique(label,{r["name"] for r in src["relationships"]})
            text = description or f"{src['concept']} relates to {dest['concept']}"
            src["relationships"].append(dict(name=role,roles=[related],verbalizes=[text]))
            if src["concept"] in local_ids:
                family_roles[edge] = role
        if when:
            # A core link_mapping would assert this role on every occurrence.
            subject_ref = mapping["object_mappings"][0]["referent_mappings"][0]["expression"]
            conditions.append(dict(target=src["concept"]+"."+role,when=when,
                roles={src["concept"]:subject_ref,related["name"]:name+"."+cols[0][0]}))
            return True
        identity = dest.get("identify_by",[])
        if not mapping or not identity:
            return False
        local = local_ids.get(dest["concept"])
        canonical = list(local) if local else [k.removeprefix("by_") for k in identity]
        if (ma and [y for _,y in cols]!=canonical and reference and verified_reference(index,reference)
                and index.objects[dict(reference.slots)["join_key"]].backbone==Backbone.DETERMINED):
            ds = datasets[destination]
            unique = [ds.get("primary_key",[]),*ds.get("unique_keys",[])]
            if (canonical in unique and len(physical(index.pairs(reference)[0][1].owner))==1
                    and not _eob(ds).get("logical_layout") and not _eob(datasets[name]).get("logical_layout")
                    and destination in bases and not index.fact(bases[destination],"LOGICAL_ID")
                    and index.objects[dict(bases[destination].slots)["identity"]].backbone==Backbone.DETERMINED):
                translated = translate(datasets[name],original[name],original[destination],cols,canonical,label)
                if translated:
                    cols = translated
                    ledger[reference.id].setdefault("key_translations",[]).append(
                        dict(relationship=label,lookup=destination,canonical=canonical))
        if [y for _,y in cols]==canonical:
            refs = [dict(relationship="by_"+y,expression=name+"."+x) for x,y in cols]
            if local:
                if destination!=name:
                    if not destination or not reference or not verified_reference(index,reference):
                        return False
                    matrix = index.fact(reference,"MEMBER_SUPPORT")
                    if not matrix:
                        return False
                    targets = {tuple(t["right"]) for t in matrix["matrix"] if t["pairs"]
                               and tuple(t["left"]) in {m.locator for m in bindings[name].members}}
                    if targets!={m.locator for m in bindings[destination].members}:
                        return False
                column = namespace(datasets[name],destination)
                refs.insert(0,dict(relationship=identity[0],expression=name+"."+column))
            child = dict(relationship=role,object_mapping=dict(concept=dest["concept"],referent_mappings=refs))
            mapping.setdefault("link_mappings",[]).append(
                dict(object_mapping=mapping["object_mappings"][0],children=[child]))
            return True
        return False

    def same_row(name,view,plan):
        """Bind endpoints on one occurrence, without a synthetic self-join."""
        columns = {index.column(key).name:index.column(key) for _,key in view.roles}
        original = {h.name:f for h,f in zip(bindings[name].members[0].headers,datasets[name]["fields"])}
        mapped = {}
        owner = entities.get(name)
        for detail in plan["endpoints"]:
            c = detail["column"]
            col = field(name,columns[c])
            if owner and owner[0].get("identify_by")==["by_"+col]:
                mapped[c] = owner
                continue
            attrs = [original[k] for k in detail["descriptions"] if k in original]
            mapped[c] = entity(name,[col],_endpoint_name(detail,name+"_"+col),attributes=attrs)
        def link(subject,c):
            if not subject or subject is mapped[c]:
                return
            col = field(name,columns[c])
            connect(name,subject,mapped[c],[(col,col)])
        for x,y in plan["pairs"]:
            link(mapped[x],y)
        if (plan["payload"] or not plan["pairs"]) and not any(owner is item for item in mapped.values()):
            for c in mapped:
                link(owner,c)

    # Pass 1. A projected identity can describe a repeated entity without making
    # its columns a unique key of the physical dataset.
    groups, bases, pending, signatures = {}, {}, [], {}
    projected,participants_by_source,branches,referenced = {},{},{},{}
    endpoints = _Endpoints()
    for v in index.views:
        if v.id in logical:
            name = logical[v.id]
            ds = datasets[name]
            if v.kind=="TRANSPOSE_TABLE":
                entities[name] = entity(name,ds["primary_key"],name,attributes=ds["fields"])
            coverage[v.id] = Loss.EXACT
            critical.append(v.id)
            continue
        if v.kind not in ("entity","ENTITY_PROJECTION"):
            pending.append(v)
            continue
        scope = physical(v.sources[0])
        for name in scope:
            group = groups.setdefault(name,[])
            if v.kind=="entity":
                bases[name] = v
            else:
                group.append(v)
                coverage[v.id] = Loss.RENAMED
        if not scope:
            coverage[v.id],reasons[v.id] = Loss.UNSUPPORTED,"SOURCE_UNAVAILABLE"
    if ma:
        for base in {v.id:v for v in bases.values()}.values():
            family = physical(base.sources[0])
            if local := family_key(index,base,family,bindings,datasets):
                member_keys.update(dict.fromkeys(family,local))

    for name,group in groups.items():
        base = bases.get(name)
        ds = datasets[name]
        keys = base.k if base else ()
        if not ma and base and not keys:
            keys = next((p.k for p in group if p.k),())
        cols = member_keys.get(name) or [field(name,index.column(k)) for k in keys]
        projections = _projections(index,group,cols,lambda f:field(name,f)) if group else ()
        if base:
            family = physical(base.sources[0])
            if len(family)>1:
                ds["custom_extensions"] = extension(**_eob(ds),family_members=family)
            for key in base.evidence:
                obs = index.objects[key]
                if obs.test=="ENTITY_SIGNATURE" and obs.state in (EvidenceState.VERIFIED_INSTANCE,
                                                                  EvidenceState.SUPPORTED):
                    signatures[name] = base.sources[0],json.loads(obs.claim)
            meta = index.annotations[base.id]
            label = index.name(base,name)
            if meta:
                if len(index.files[base.sources[0]])>1:
                    # The annotation was proposed on the union's first header.
                    # A split physical member has its own source name.
                    label = name
                    meta = dict(meta,description=name.replace("_"," "))
                ds["description"] = meta["description"]
            if name in member_keys:
                # The member identifier is not a UCC on the union.
                ds["custom_extensions"] = extension(**_eob(ds),member_key=cols)
                if (base.k and not index.fact(base,"LOGICAL_ID")
                        and cols==[field(name,index.column(k)) for k in base.k]):
                    ds.setdefault("unique_keys",[]).append(cols)
            elif base.k and index.rows[base.sources[0]] and not index.fact(base,"LOGICAL_ID"):
                slot = index.objects[dict(base.slots)["identity"]]
                if slot.state==EvidenceState.DECLARED:
                    ds["primary_key"] = cols
                else:
                    ds.setdefault("unique_keys",[]).append(cols)
            elif base.k and (grain:=index.physical_grain(base,bindings[name])):
                _set_grain(ds,grain,True)
            attrs = list(ds["fields"])
            if projections and (base.k or ma):
                owned = {c for p in projections for c in p.owned}
                attrs = [f for f in attrs if f["name"] not in owned]
            # A repeated projection identifies its own subject only. Keep a
            # distinct base occurrence even when all projections are exact.
            occurrence_only = ma and not cols and not _is_wide_matrix(index,base,bindings[name])
            if occurrence_only:
                col = occurrence(ds)
                support_type(name,col)
                cols = [col]
            entities[name] = entity(name,cols,label,meta,attrs,
                                    family=base.sources[0] if name in member_keys else None)
            if ma and cols:
                concept = entities[name][0]["concept"]
                kind = "member" if name in member_keys else "occurrence" if occurrence_only else "subject"
                row = ledger.setdefault(base.id,dict(kind=base.kind,identity_kind=kind))
                row.setdefault("mappings",[]).append(dict(dataset=name,concept=concept,columns=cols))
                if occurrence_only:
                    occurrences.add(concept)
                    if Detail.OCCURRENCE_MAPPED not in row.setdefault("details",[]):
                        row["details"].append(Detail.OCCURRENCE_MAPPED)
            coverage[base.id] = Loss.RENAMED if cols else Loss.STRUCTURAL_LOSS
            if not cols:
                reasons[base.id] = "MISSING_BUSINESS_IDENTITY"
        for p in projections:
            if metric_checks is not None and len(p.keys)==1:
                projected.setdefault(name,{})[p.keys[0]] = p.strong
            v = p.views[0]
            attrs = [f for f in ds["fields"] if f["name"] in p.attrs]
            share = (base.sources[0],p.keys) if name in member_keys and p.strong else None
            subject = entity(name,p.keys,index.name(v,name+"_projection"),index.annotations[v.id],attrs,
                             family=share)
            entities.setdefault(name,subject)
            if enabled("p0"):
                for part in p.views:
                    ledger.setdefault(part.id,dict(kind=part.kind))["exact_projection"] = p.strong
            if p.strong:
                endpoints.publish(name,p,subject)
                if base and (base.k or ma):
                    connect(name,entities[name],subject,[(c,c) for c in p.keys],destination=name)

    def participants(name,view):
        for left,right in index.participant_paths(view):
            objects = []
            for edge in (left,right):
                pairs = index.pairs(edge)
                targets = physical(pairs[0][1].owner)
                if len(targets)!=1 or targets[0] not in entities:
                    break
                target = targets[0]
                concept,mapping = entities[target]
                if not mapping or concept.get("identify_by")!=["by_"+field(target,y) for _,y in pairs]:
                    break
                refs = [dict(relationship="by_"+field(target,y),expression=name+"."+field(name,x))
                        for x,y in pairs]
                objects.append((concept,mapping,dict(referent_mappings=refs)))
            if len(objects)!=2:
                continue
            (src,mapping,obj),(dst,_,dest) = objects
            role = _unique("via_"+name,{r["name"] for r in src["relationships"]})
            src["relationships"].append(dict(name=role,roles=[dict(concept=dst["concept"],
                name=_unique("participant",{src["concept"]}))],verbalizes=[
                f"{src['concept']} and {dst['concept']} participate in {name}"]))
            child = dict(relationship=role,object_mapping=dict(concept=dst["concept"],**dest))
            mapping.setdefault("link_mappings",[]).append(dict(object_mapping=obj,children=[child]))
            plan = dict(subject=src["concept"],role=role,target=dst["concept"],
                        edges=[left.id,right.id],semantics="EXISTS",
                        left=[field(name,x) for x,_ in index.pairs(left)],
                        right=[field(name,x) for x,_ in index.pairs(right)])
            ledger.setdefault(view.id,dict(kind=view.kind)).setdefault("participant_paths",[]).append(plan)
            ext = _eob(datasets[name])
            ext.setdefault("participant_paths",[]).append(plan)
            datasets[name]["custom_extensions"] = extension(**ext)

    # Group finalized, distinct subjects. Abstract concepts have no physical
    # identity and therefore need neither a dummy field nor a mapping.
    entity_concepts = {c["concept"]:c for c in on["ontology"] if c["type"]=="EntityType"}
    if enabled("mc"):
        from ..candidates.types import publish
        parents = publish(entities,signatures,used,_unique)
        on["ontology"].extend(parents)
        entity_concepts.update((c["concept"],c) for c in parents)
    else:
        for label,role,children in abstract_groups(entities,signatures):
            parent = _unique(label,used)
            concept = dict(concept=parent,type="EntityType",description="Shared role of a "+role+".")
            entity_concepts[parent] = concept
            on["ontology"].append(concept)
            for child in children:
                extend(child,parent,entity_concepts)

    # Pass 2. Resolve endpoints only after every table has an ontology subject.
    conditions = list(_eob(mp).get("conditional_mappings",()))
    populations = {}
    def predicate(name,col,value):
        return f'{quote(name)}.{quote(field(name,col))} = {_literal(value)}'

    def guarded(name,view):
        term = index.guard(view)
        if not index.supported_guard(view,term):
            return "MISSING_GUARD_EVIDENCE"
        col,value = term
        if name not in entities or any(index.column(k)==col for k in view.k):
            return "MISSING_GUARD_SUBJECT"
        parent,mapping = entities[name]
        label = _guard_label(index,view,col,value)
        if not view.k:
            # A witnessed distinction can survive at schema level without
            # inventing an identifier for duplicate physical occurrences.
            if view.kind=="GUARDED_SUBTYPE" and (not mapping or parent["concept"] in occurrences):
                on["ontology"].append(dict(concept=_unique(label,used),type="EntityType",
                                           extends=[parent["concept"]]))
            return "MISSING_GUARD_SUBJECT"
        keys = [field(name,index.column(k)) for k in view.k]
        if not mapping or parent["identify_by"]!=["by_"+k for k in keys]:
            return "GUARD_SUBJECT_MISMATCH"
        when = predicate(name,col,value)
        if view.kind=="GUARDED_SUBTYPE":
            attrs = [datasets[name]["fields"][index.column(k).ordinal]
                     for role,k in view.roles if role.startswith("payload")]
            filtered = enabled("mc")
            if filtered:
                from ..verify.populations import population
                proof = population(index.objects,view)
                if (not proof or len(physical(view.sources[0]))!=1
                        or index.fact(index.objects[dict(view.roles)["src"]],"LOGICAL_ID")):
                    return "UNVERIFIED_POPULATION"
                clause,size = proof
                when = clause.sql(lambda f:quote(name)+"."+quote(field(name,f)))
            child,child_map = entity(name,keys,label,index.annotations[view.id],attrs,conditional=filtered)
            child["extends"] = [parent["concept"]]
            target = child["concept"]
            if filtered:
                # A core object or link would also bind the complement of this branch.
                payload = [p for link in child_map.get("link_mappings",()) for p in link["children"]]
                if (metric_checks is not None and any(index.objects[k].test=="ROLE_DOMAIN"
                        and index.objects[k].state==EvidenceState.DECLARED for k in view.evidence)):
                    branches.setdefault(name,[]).append((target,field(name,col),when,size))
                populations[target] = dict(parent=parent["concept"],rows=size,payload=payload,
                                           discriminator=predicate(name,col,value))
            roles = {target:name+"."+keys[0]} if len(keys)==1 else {
                "by_"+k:name+"."+k for k in keys}
        else:
            # EOB binds one field per relationship role. A constant role is
            # a unary fact about the subject, never another entity population.
            if len(keys)!=1:
                return "COMPOSITE_CONDITIONAL_ROLE"
            role = _unique(label,{r["name"] for r in parent["relationships"]})
            parent["relationships"].append(dict(name=role,roles=[],
                verbalizes=[f"{parent['concept']} has {col.name} = {value}"]))
            target = parent["concept"]+"."+role
            roles = {parent["concept"]:name+"."+keys[0]}
        conditions.append(dict(target=target,when=when,roles=roles))

    match_checks = []
    identities = {}
    for v in pending:
        scope = physical(v.sources[0])
        meta = index.annotations[v.id]
        state = Loss.STRUCTURAL_LOSS if v.guard else Loss.UNSUPPORTED
        reason = "SOURCE_UNAVAILABLE" if not scope else "UNSUPPORTED_VIEW_KIND"
        if v.kind=="relationship":
            term = index.guard(v) if v.guard else None
            if v.guard and not index.supported_guard(v,term):
                coverage[v.id],reasons[v.id] = Loss.STRUCTURAL_LOSS,"UNSUPPORTED_JOIN_GUARD"
                continue
            pairs = index.pairs(v)
            card = index.selected(v,"cardinality")
            inclusion = index.inclusion(v)
            links = []
            left,right = physical(pairs[0][0].owner),physical(pairs[0][1].owner)
            left_full = all(p in names for p in index.files[pairs[0][0].owner])
            right_full = all(p in names for p in index.files[pairs[0][1].owner])
            reason = ("MISSING_LEFT_BINDING" if not left else "MISSING_RIGHT_BINDING" if not right
                      else "IDENTITY_JOIN")
            targets = []
            ledger[v.id] = dict(kind=v.kind,candidate=index.selected(v,"join_key"),
                sources=v.sources,members=[index.files[f.owner] for f in pairs[0]],
                ordinals=[(x.ordinal,y.ordinal) for x,y in pairs],targets=targets,
                native_matches=index.match_count(v),orphans=inclusion.get("orphans"),
                max_fanout=inclusion.get("max_fanout"),reference_kind=inclusion.get("kind"),
                completeness=[index.objects[s].completeness for s in v.sources])
            matrix = index.fact(v,"MEMBER_SUPPORT")
            support = {(tuple(r["left"]),tuple(r["right"])):r["pairs"] for r in matrix["matrix"]
                       if r["supported"]} if matrix else None
            if matrix:
                ledger[v.id].update(matrix=matrix["matrix"])
            expanded = set()
            mapped = True
            for a,b in product(left,right):
                if support is not None:
                    rectangle = {(l.locator,r.locator) for l in bindings[a].members for r in bindings[b].members}
                    if not rectangle.intersection(support):
                        continue
                    if not rectangle<=support.keys() or expanded.intersection(rectangle):
                        raise ValueError("member support is not a disjoint rectangle")
                    expanded.update(rectangle)
                cols = [(field(a,x),field(b,y)) for x,y in pairs]
                if a==b and all(x==y for x,y in cols):
                    continue
                rels = sm.setdefault("relationships",[])
                label = _unique(index.name(v,f"link_{len(rels)}"),relationships)
                when = predicate(a,*term) if term else None
                rels.append(relationship(label,a,b,cols,card,predicate=when))
                ref = {}
                if inclusion.get("kind") in ("PARTIAL_REF","NULLABLE_LOOKUP"):
                    # Counts on a split family cover its union. Mark every
                    # path, without claiming each fragment has the same IND.
                    ref["reference_kind"] = inclusion["kind"]
                    if len(left)==len(right)==1:
                        ref.update(coverage=inclusion["coverage"],orphans=inclusion["orphans"])
                    else:
                        ref.update(family_coverage=inclusion["coverage"],family_orphans=inclusion["orphans"])
                for field_name,members in (("source_nulls",left),("target_nulls",right)):
                    if inclusion.get(field_name) or inclusion.get("kind")=="NULLABLE_LOOKUP":
                        ref["scope"] = "non_null"
                        ref[field_name if len(members)==1 else "family_"+field_name] = inclusion[field_name]
                if ref:
                    # The IND denominator was measured on the filtered source.
                    # Keep that predicate separate from the join equalities.
                    if when:
                        ref["source_filter"] = when
                    rels[-1]["custom_extensions"] = extension(**_eob(rels[-1]),**ref)
                if (not when and len(cols)==1 and inclusion.get("kind")=="STRICT_FK" and not inclusion.get("orphans")
                        and identifier(pairs[0][0].name) and identifier(pairs[0][1].name)
                        and inclusion.get("matched_distinct",0)>=2
                        and inclusion["matched_distinct"]<inclusion["matched_rows"]):
                    identities.setdefault(a,set()).add(cols[0][0])
                    if metric_checks is not None and verified_reference(index,v):
                        participants_by_source.setdefault(a,set()).add(cols[0][0])
                        if a!=b and len(left)==len(right)==1:
                            referenced.setdefault(b,{}).setdefault(cols[0][1],set()).add(v.sources[0])
                if when:
                    mapped &= bool(a in entities and b in entities and
                        connect(a,entities[a],entities[b],cols,label,meta.get("description"),when))
                elif a in entities and b in entities:
                    src,dest = entities[a],entities[b]
                    if "entity_layout" in dict(v.slots) and index.selected(v,"entity_layout")=="PK_INHERITANCE":
                        extend(src[0],dest[0]["concept"],entity_concepts)
                    else:
                        src,dest = endpoints.resolve(a,b,cols,src,dest,inclusion.get("kind")=="STRICT_FK")
                    linked = connect(a,src,dest,cols,label,meta.get("description"),destination=b,reference=v)
                    if enabled("p0") and not linked:
                        detail = Detail.TARGET_KEY_MISMATCH if src[1] else Detail.MISSING_SOURCE_MAPPING
                        ledger[v.id].setdefault("details",[]).append(detail)
                elif enabled("p0"):
                    detail = Detail.MISSING_SOURCE_MAPPING if a not in entities else Detail.TARGET_KEY_MISMATCH
                    ledger[v.id].setdefault("details",[]).append(detail)
                links.append(rels[-1]["name"])
                targets.append(dict(name=label,left=a,right=b,columns=cols))
                state = Loss.EXACT
            if support is not None and left_full and right_full and expanded!=support.keys():
                raise ValueError("incomplete member support")
            if not mapped:
                state,reason = Loss.STRUCTURAL_LOSS,"GUARDED_JOIN_WITHOUT_ATOMIC_ROLES"
            elif left_full and right_full:
                critical.append(v.id)
            expected = index.match_count(v)
            if links and expected is not None:
                match_checks.append((tuple(links),expected if left_full and right_full else (0,expected)))
                if not (left_full and right_full):
                    state,reason = Loss.STRUCTURAL_LOSS,"PARTIAL_FAMILY"
        for name in scope:
            if v.kind in ("GUARDED_CONSTANT","GUARDED_SUBTYPE"):
                reason = guarded(name,v)
                state = Loss.STRUCTURAL_LOSS if reason else Loss.RENAMED
            elif v.kind=="SAME_ROW_RELATION":
                if plan:=index.fact(v,"LOGICAL_ENDPOINTS"):
                    same_row(name,v,plan)
                    if enabled("p0") and plan["rows"]:
                        ledger.setdefault(v.id,dict(kind=v.kind))["participant_paths"] = plan["pairs"]
                else:
                    for role,key in v.roles:
                        f = index.column(key)
                        fallback = name+"_"+role+"_"+v.id[-10:]
                        entity(name,[field(name,f)],index.properties.get(f.id,{}).get("label",fallback))
                state,reason = Loss.STRUCTURAL_LOSS,"co-located role identities, no synthetic equality join"
            elif v.kind=="UNPIVOT_PERIOD_GROUP":
                expr = index.objects[v.q]
                ext = _eob(datasets[name])
                ext["unpivot_plan"] = json.loads(index.objects[expr.args[1]].value_json)
                datasets[name]["custom_extensions"] = extension(**ext)
                state,reason = Loss.STRUCTURAL_LOSS,"wide cells and expansion plan retained, no long-form dataset"
            elif v.kind=="association":
                participants(name,v)
                state,reason = Loss.STRUCTURAL_LOSS,"reified association dataset with separate endpoint joins"
        coverage[v.id] = state
        if state not in (Loss.EXACT,Loss.RENAMED):
            reasons[v.id] = reason
    if enabled("mc"):
        from ..candidates.types import reduce_edges
        reduce_edges(c for c in on["ontology"] if c["type"]=="EntityType")
    for _,mapping,_ in shared.values():
        if not mapping["link_mappings"]:
            del mapping["link_mappings"]
    if conditions:
        extra = {"guarded_populations":populations} if populations else {}
        mp["custom_extensions"] = extension(conditional_mappings=conditions,**extra)
    metrics = sm.get("metrics",[])
    metric_names = {m["name"] for m in metrics}
    join_columns = {(r[side],col) for r in sm.get("relationships",()) for side in ("from","to")
                    for col in r[side+"_columns"]}
    documents = {}
    if metric_checks is not None:
        from ..candidates.metrics import Metric, document_reduction, inferred
        from ..verify.metrics import Reduction
        for v in pending:
            if v.kind=="document_contract" and len(v.sources)==1:
                documents.setdefault(v.sources[0],[]).append(v)
    for name,ds in datasets.items():
        if name in logical.values():
            continue
        members = bindings[name].members
        checked = [t.tags.get("numeric_measures",{}) for t in members if t.rows]
        measures = {c:spec for c,spec in checked[0].items()
                    if all(item.get(c)==spec for item in checked[1:])} if checked else {}
        keys = set(ds.get("primary_key",()))
        keys.update(c for group in ds.get("unique_keys",()) for c in group)
        keys.update(_eob(ds).get("grain",()))
        if name in entities:
            keys.update(k.removeprefix("by_") for k in entities[name][0].get("identify_by",()))
        grain = _eob(ds).get("grain") or ds.get("primary_key") or next(iter(ds.get("unique_keys",())),None)
        emitted_sql = set()
        def calculation(label,sql):
            emitted_sql.add(sql)
            ext = extension(inferred=True,input_dataset=name,**({"input_grain":grain} if grain else {}))
            metrics.append(dict(name=_unique(label,metric_names),expression=expression(sql),custom_extensions=ext))
        emitted = 0
        for h,f in zip(members[0].headers,ds["fields"]):
            if h.name not in measures or h.safe in keys or (name,h.safe) in join_columns:
                continue
            meta = _eob(f)
            # Arithmetic uses the verified physical domain even when the
            # optional presentation of a unit or sentinel was declined.
            measure = measures[h.name]
            op = publication_aggregate(h.raw,measure,meta)
            if not op:
                continue
            ref = numeric_value(metric_ref(name,h.safe),measure.formatted,measure.missing)
            sql = f"{op}({ref})"
            calculation(f"{op.lower()}_{name}_{h.safe}",sql)
            emitted += 1
            if emitted==4:
                break
        signature = signatures.get(name,(None,{}))[1]
        if signature.get("role")=="timed occurrence" or "timed occurrence" in signature.get("facets",()):
            # The verified occurrence grain counts duplicates. Prefer a
            # non-null grain field, then an explicitly totalized binding.
            fields = {h.name:h.safe for h in members[0].headers}
            bound = next((fields[k] for k in signature["grain"] if k in fields),ds["fields"][0]["name"])
            first = metric_ref(name,bound)
            counts = [("row_count_"+name,f"COUNT(COALESCE(CAST({first} AS VARCHAR), ''))")]
            for col in signature["measures"]:
                if col in fields and any(col in m.tags.get("nullable_measures",()) for m in members):
                    token = fields[col]
                    counts.append((f"non_null_{name}_{token}",f"COUNT({metric_ref(name,token)})"))
            # Distinct participants are measures of an observed fact. A
            # scheduling or association row alone justifies only its row count.
            for token in sorted(identities.get(name,()) if emitted else ()):
                counts.append((f"distinct_{name}_{token}",f"COUNT(DISTINCT {metric_ref(name,token)})"))
            for label,sql in counts[:COUNT_LIMIT]:
                calculation(label,sql)
        if metric_checks is None or name not in bases or len(members)!=1:
            continue
        source, = bases[name].sources
        t, = members
        if (index.objects[source].completeness!=Completeness.COMPLETE or not t.rows
                or t.locator not in index.files[source] or t.tags.get("eof")):
            continue
        eligible = {h.safe for h,f in zip(t.headers,ds["fields"])
                    if h.safe==f["name"] and not (_eob(f).keys() & {"na_values","value_labels","unit"})}
        additive = {h.safe for h in t.headers if h.safe not in keys and (name,h.safe) not in join_columns}
        def publish_metric(spec,when=None):
            op,col = spec.proof.op,spec.column
            if col not in eligible or op=="SUM" and col not in additive:
                return
            ref = metric_ref(name,col)
            if op=="COUNT_DISTINCT":
                label,sql = f"distinct_{name}_{col}",f"COUNT(DISTINCT {ref})"
            elif op=="SUM":
                if f"SUM({numeric_value(ref)})" in emitted_sql:
                    return
                label,sql = f"sum_{name}_{col}",f"SUM(CAST({ref} AS BIGINT))"
            elif op=="COUNT_IF" and when:
                label,sql = f"count_{name}_{safe_name(spec.population)}",f"COUNT(CASE WHEN {when} THEN 1 END)"
            else:
                return
            if sql in emitted_sql:
                return
            emitted_sql.add(sql)
            ext = extension(inferred=True,input_dataset=name,analytical_contract=spec.contract())
            key = _unique(label,metric_names)
            item = dict(name=key,expression=expression(sql),custom_extensions=ext)
            metric_checks[key] = canonical_json(item),name,spec.proof
            metrics.append(item)
            return key

        for v in documents.get(source,()):
            if len(index.files[source])!=1 or set(dict(v.slots))!={"program"}:
                continue
            slot = index.objects[dict(v.slots)["program"]]
            if (slot.selected!="ON" or slot.backbone!=Backbone.DETERMINED
                    or slot.param!="FIXED" or slot.exposure!=ExposurePolicy.DIRECT):
                continue
            if pair:=document_reduction(index.objects,v,t):
                f,proof = pair
                if key:=publish_metric(Metric(field(name,f),proof,v.evidence[0])):
                    coverage[v.id] = Loss.RENAMED
                    reasons.pop(v.id,None)
                    ledger.setdefault(v.id,{})["metric"] = key
        unique = list(ds.get("unique_keys",()))
        if ds.get("primary_key"):
            unique.append(ds["primary_key"])
        for spec in inferred(t,additive,projected.get(name,{}),participants_by_source.get(name,()),
                             referenced.get(name,{}),unique):
            publish_metric(spec)
        for target,col,when,size in branches.get(name,()):
            if 0<size<t.rows:
                proof = Reduction("COUNT_IF",t.rows,size,size)
                publish_metric(Metric(col,proof,"declared role",target),when)
    if metrics:
        sm["metrics"] = metrics
    _unmapped(graph,coverage,reasons)
    return match_checks


def _partial_guards(index,condition):
    """Check the whole choice before any child takes ownership of a property."""
    groups = {}
    for view in index.views:
        if view.kind not in ("GUARDED_SUBTYPE","GUARDED_CONSTANT"):
            continue
        term = index.guard(view)
        if not term:
            continue
        # A named boolean predicate asserts just its positive branch.
        if view.kind=="GUARDED_CONSTANT" and index.fact(view,"PREDICATE_ROLE"):
            continue
        field,value = term
        key = field.id,dict(view.slots).get("guard")
        groups.setdefault(key,[]).append((view,value))
    for (fid,_),items in groups.items():
        field = index.objects[fid]
        owner = field.owner
        supported = {}
        independent = False
        contrast = False
        observed = set()
        for view,value in items:
            for k in view.evidence:
                ev = index.objects[k]
                if ev.test=="BRANCH_PRESENCE" and ev.root==owner and fid in ev.anchors:
                    contrast = True
                if ev.test=="ROLE_DOMAIN" and ev.state==EvidenceState.DECLARED:
                    source,role = json.loads(ev.claim)
                    if source==owner and isinstance(role,dict) and role.get("discriminator")==field.name:
                        independent = True
                if ev.test=="DOMAIN" and ev.root==owner and ev.anchors==(fid,):
                    col,values = json.loads(ev.claim)
                    if col==field.name:
                        observed.update(map(canonical_json,values))
            fact = index.fact(view,"GUARD_POPULATION")
            if fact and fact.get("definition"):
                independent = True
            if condition(field,value) and index.supported_guard(view,(field,value)):
                supported[canonical_json(value)] = fact["count"] if fact else 0
        # Domain proposals may exclude lexical sentinels. Even when all
        # proposed subtypes bind, require a row witness before hiding the field.
        subtype = items[0][0].kind=="GUARDED_SUBTYPE"
        if not observed.issubset(supported) or (subtype and sum(supported.values())!=index.rows.get(owner)):
            # A partial contrast in sampled missingness alone cannot justify
            # retyping the subjects or transferring any of their attributes.
            uncertain = contrast and not independent and index.objects[owner].completeness==Completeness.SAMPLE
            yield field,tuple(view.id for view,_ in items) if uncertain else ()


def _binary_roles(index,view,fields):
    """REIFY and COLLAPSE carry the same left-deep physical join tree."""
    roles = dict(view.roles)
    if len(view.sources)!=3 or set(roles)!={"via","endpoint0","endpoint1"}:
        return
    outer = index.objects[view.q]
    if outer.op!="JOIN":
        return
    inner = index.objects[outer.args[1]]
    if (inner.op!="JOIN" or inner.args[1]!=index.objects[roles["via"]].q
            or inner.args[2]!=index.objects[roles["endpoint0"]].q
            or outer.args[2]!=index.objects[roles["endpoint1"]].q):
        return
    left,right = index.join_pairs(inner.id),index.pairs(view)
    source = view.sources[0]
    columns = [x.id for x,_ in (*left,*right)]
    # ProgramIndex.fields only indexes sources with an ENTITY_PROJECTION.
    # Check every physical field, including unpublished and boolean payloads.
    if len(columns)==len(set(columns)) and set(columns)==fields.get(source):
        return left,right


def _observed_pair(index,view,pair,entity,links):
    """Prove uniqueness and total, single-valued incidence on the observed bag."""
    source = view.sources[0]
    rows = index.rows.get(source)
    level = index.objects[source].completeness
    if (not rows or level not in (Completeness.SAMPLE,Completeness.COMPLETE)
            or not entity or entity.guard or len(links)!=2):
        return
    roles = dict(view.roles)
    if entity.q!=index.objects[roles["via"]].q:
        return
    columns = {x.name for side in pair for x,_ in side}
    identity = index.objects.get(dict(entity.slots).get("identity"))
    if not identity or identity.kind!="identity":
        return
    state = EvidenceState.SUPPORTED if level==Completeness.SAMPLE else EvidenceState.VERIFIED_INSTANCE
    # Discovery emits minimal UCCs, possibly a strict subset of the two roles.
    # The incidence checks below independently exclude nulls in *all* roles.
    for key in identity.evidence:
        ev = index.objects[key]
        if (ev.test=="UCC" and ev.root==source and ev.completeness==level and ev.state==state
                and ev.support==(rows,rows) and (ucc:=json.loads(ev.claim)) and set(ucc)<=columns):
            break
    else:
        return
    proof = [key]
    for i,side in enumerate(pair):
        target = view.sources[i+1]
        matches = [v for v in links if v.sources==(source,target) and index.pairs(v)==side]
        if len(matches)!=1:
            return
        link, = matches
        if (dict(link.roles)!={"src":roles["via"],"dst":roles[f"endpoint{i}"]}
                or not verified_reference(index,link,observed_incidence=True)):
            return
        proof.extend(link.evidence)
    return tuple(proof)


def burr_views(graph,model,coverage,reasons,*,ledger=None):
    from .burr import (_COLUMN, bind_identity, bridge, class_map, participant_bridge,
                       publication_role, reference_columns)
    from ..ir import SourceBindingKind as Binding
    index = ProgramIndex(graph)
    ma = enabled("ma")
    if ma:
        physical,entities,outgoing = {},{},{}
        pending,observations = {},{}
        deferred_positions,edge_order = {},{}
        for obj in graph.objects:
            if isinstance(obj,FieldRef):
                physical.setdefault(obj.owner,set()).add(obj.id)
        for view in index.views:
            if view.kind=="entity":
                entities[view.sources[0]] = view
            elif view.kind=="relationship":
                outgoing.setdefault(view.sources[0],[]).append(view)
    classes = {c["name"]:c for c in model["classes"]}
    names = {}
    for key in classes:
        name = key.removesuffix("_map")
        folded = name.casefold()
        names[folded] = name if folded not in names else None
    tables = {}
    for sid,files in index.files.items():
        stem = PurePosixPath(files[0][0]).stem
        tables[sid] = stem if stem+"_map" in classes else names.get(stem.casefold()) or stem
    def table(sid):
        return tables[sid]
    def attr(f):
        column = table(f.owner)+"."+f.raw
        return props.get(column.casefold(),{}).get("column",column)
    props = {a["column"].casefold():a for a in model["data_properties"]}
    for fid,meta in index.properties.items():
        prop = props.get(attr(index.objects[fid]).casefold())
        if prop:
            prop["property"] = meta["label"]
    aliases,groups = {},{}
    def canonical(name):
        while name in aliases:
            name = aliases[name]
        return name
    for v in index.views:
        if v.kind=="ENTITY_PROJECTION":
            groups.setdefault(table(v.sources[0])+"_map",[]).append(v)
        if v.kind=="entity":
            t = table(v.sources[0])
            name = t+"_map"
            if name in classes:
                classes[name]["class"] = index.name(v,classes[name]["class"])
                if bind_identity(classes[name],[attr(index.column(k)) for k in v.k]):
                    coverage[t] = Loss.RENAMED
                    reasons.pop(t,None)
        if v.kind=="horizontal_union":
            source,target = table(v.sources[1])+"_map",table(v.sources[0])+"_map"
        elif (v.kind=="relationship" and not v.guard and "entity_layout" in dict(v.slots)
              and index.selected(v,"entity_layout")=="SAME_CONCEPT"):
            a,b = index.pairs(v)[0]
            source,target = table(a.owner)+"_map",table(b.owner)+"_map"
        else:
            continue
        if source in classes and target in classes and canonical(source)!=canonical(target):
            aliases[canonical(source)] = canonical(target)
    # Resolve shared class URIs before any subclass names are captured.
    for source in aliases:
        classes[source]["class"] = classes[canonical(source)]["class"]
    rels = model["object_properties"]
    declared = {edge["mapping_id"] for edge in rels}
    inferred = {}
    joins = {tuple(x.get("join",())):x for x in rels}
    endpoints = _Endpoints()
    bindings = []
    for parent,views in groups.items():
        if parent not in classes:
            continue
        base = re.findall("@@(.*?)@@",classes[parent]["id"])
        # An already bound key needs neither another ClassMap nor a bridge.
        for v in views:
            coverage[v.id] = Loss.RENAMED
        for p in _projections(index,views,base,attr):
            if not p.strong or not all(re.fullmatch(_COLUMN,c) for c in p.keys):
                for v in p.views:
                    coverage[v.id] = Loss.STRUCTURAL_LOSS
                    reasons[v.id] = "projected identity unconfirmed or unrepresentable; row mapping retained"
                continue
            if ledger is not None:
                for part in p.views:
                    ledger[part.id] = dict(exact_projection=True)
            v = p.views[0]
            dest = "wg_"+v.id[-14:]+"_0"
            key = "_".join(c.split(".")[1] for c in p.keys)
            label = index.properties.get(index.column(v.k[0]).id,{}).get("label") if len(v.k)==1 else None
            concept = label[:1].upper()+label[1:] if label else safe_name(key)+"_entity"
            classes[dest] = class_map(dest,index.name(v,concept),p.keys)
            model["classes"].append(classes[dest])
            rels.append(bridge(dest+"_link",label or "has_"+safe_name(key),parent,dest,binding=Binding.SAME_ROW))
            for col in p.owned:
                if prop:=props.get(col.casefold()):
                    prop["belongsToClassMap"] = dest
            endpoints.publish(parent,p,dest)
    guarded, layouts, collapsed = set(), set(), {}
    class_names = {c["class"] for c in model["classes"]}
    constants,filters = {},{}
    inherited,keep_attributes = {},set()
    for view in index.views:
        if view.kind!="entity":
            continue
        for key in view.evidence:
            obs = index.objects[key]
            if obs.test!="BOOLEAN_FAMILY":
                continue
            plan = json.loads(obs.claim)
            label = "predicate:"+obs.id
            coverage[label] = Loss.SEMANTIC_LOSS
            reasons[label] = dict(reason="STATIC_IRI_UNVERIFIED",template=plan)
            keep_attributes.update(attr(index.objects[f]).casefold() for f in obs.anchors)

    def condition(f,value):
        col = attr(f)
        if not re.fullmatch(_COLUMN,col) or re.search(r'["\\\r\n\x00]',str(value)):
            return
        literal = _literal(str(value).lower() if isinstance(value,bool) else value)
        return [col+" = "+literal]

    withheld = set()
    if enabled("mc"):
        for field,blocked in _partial_guards(index,condition):
            keep_attributes.add(attr(field).casefold())
            withheld.update(blocked)

    def same_row(view,parent,tag,plan):
        columns = {index.column(key).name:index.column(key) for _,key in view.roles}
        fields = {f.name:f for f in index.objects.values() if getattr(f,"owner",None)==view.sources[0]}
        destinations = {}
        if not all(re.fullmatch(_COLUMN,attr(f)) for f in columns.values()):
            return False
        for i,detail in enumerate(plan["endpoints"]):
            c = detail["column"]
            f = columns[c]
            if classes[parent]["id"]==f"/@@{attr(f)}@@":
                destinations[c] = parent
                continue
            dest = tag+"_"+str(i)
            destinations[c] = dest
            concept = _endpoint_name(detail,safe_name(c)+"_entity")
            classes[dest] = class_map(dest,concept,[attr(f)])
            model["classes"].append(classes[dest])
            for name in detail["descriptions"]:
                if plan["rows"] and name not in plan["payload"]:
                    prop = props.get(attr(fields[name]).casefold())
                    if prop:
                        prop["belongsToClassMap"] = dest
        emitted = set()
        def link(src,c):
            dst = destinations[c]
            if src==dst or (src,dst) in emitted:
                return
            emitted.add((src,dst))
            prop = index.properties.get(columns[c].id,{}).get("label","has_"+safe_name(c))
            rels.append(bridge(tag+"_link_"+str(len(emitted)),prop,src,dst,binding=Binding.SAME_ROW))
        for x,y in plan["pairs"]:
            link(destinations[x],y)
        if plan["payload"] or not plan["pairs"]:
            for c in destinations:
                link(parent,c)
        elif parent not in destinations.values():
            # Retire a pure two-role bridge only after confirming that no
            # other selected edge still references the physical row subject.
            collapsed[parent] = set()
        return True

    def _defer(parent,v,pair,proof):
        pending[parent] = v,pair,proof
        deferred_positions[v.id] = len(rels)

    def _publish_path(v,path):
        rels.append(path)
        if ma and v.id in deferred_positions:
            edge_order[path["mapping_id"]] = deferred_positions[v.id]
        coverage[v.id] = Loss.RENAMED
        reasons.pop(v.id,None)
        if ledger is not None:
            ledger.setdefault(v.id,{}).setdefault("participant_paths",[]).append(path["mapping_id"])

    def _emit_reify(v,t,tag):
        for number,(left,right) in enumerate(index.participant_paths(v)):
            a,b = index.pairs(left),index.pairs(right)
            src,dst = table(a[0][1].owner)+"_map",table(b[0][1].owner)+"_map"
            if src not in classes or dst not in classes:
                continue
            path = participant_bridge(tag+"_"+str(number),index.name(v,"via_"+t),src,dst,
                                      [(attr(x),attr(y)) for x,y in a],
                                      [(attr(x),attr(y)) for x,y in b])
            if path:
                _publish_path(v,path)

    for v in index.views:
        t = table(v.sources[0])
        parent = t+"_map"
        tag = "wg_"+v.id[-14:]
        state = Loss.STRUCTURAL_LOSS if v.guard else Loss.UNSUPPORTED
        reason = "outside supported atomic projection"
        if parent not in classes:
            reason = "unavailable subject"
        elif v.kind=="entity":
            state = coverage.get(t,Loss.UNSUPPORTED)
            reason = reasons.get(t,"identity not expressible")
        elif v.kind=="ENTITY_PROJECTION":
            continue
        elif v.kind=="horizontal_union":
            destination = table(v.sources[1])+"_map"
            if destination in classes:
                state,reason = Loss.STRUCTURAL_LOSS,"shared class, separate physical subject maps"
        elif v.kind=="relationship":
            pairs = [(attr(a),attr(b)) for a,b in index.pairs(v)]
            target = pairs[0][1].split(".")[0]+"_map"
            eq = tuple(a+" = "+b for a,b in pairs)
            if v.guard:
                term = index.guard(v)
                filters[eq] = condition(*term) if index.supported_guard(v,term) else None
                if not filters[eq]:
                    coverage[v.id],reasons[v.id] = Loss.STRUCTURAL_LOSS,"UNSUPPORTED_JOIN_GUARD"
                    continue
            if target in classes and all(re.fullmatch(_COLUMN,c) for pair in pairs for c in pair):
                layout = index.selected(v,"entity_layout") if "entity_layout" in dict(v.slots) else None
                if not v.guard and layout in ("PK_INHERITANCE","SAME_CONCEPT"):
                    layouts.add(eq)
                    ancestor = classes[target]["class"]
                    if (layout=="PK_INHERITANCE" and classes[parent]["class"]!=ancestor
                            and ancestor not in classes[parent].get("subClassOf",())):
                        # Both maps use the same URI pattern skeleton.
                        # The ordered key occurrences must encode identical suffixes.
                        src = re.findall("@@(.*?)@@",classes[parent]["id"])
                        dst = re.findall("@@(.*?)@@",classes[target]["id"])
                        if not src or len(src)!=len(dst) or len(src)!=len(pairs) or dict(zip(src,dst))!=dict(pairs):
                            raise ValueError("incompatible inherited URI")
                        classes[parent].setdefault("subClassOf",[]).append(ancestor)
                        inherited.update(pairs)
                else:
                    inclusion = index.inclusion(v)
                    if eq not in joins:
                        rels.append(bridge(tag,index.name(v,"ref_"+"_".join(a.split(".")[1] for a,_ in pairs)),
                                           parent,target,pairs,binding=v.binding))
                        joins[eq] = rels[-1]
                        inferred[tag] = inclusion
                    else:
                        joins[eq]["property"] = index.name(v,joins[eq]["property"])
                    if endpoints.targets and not v.guard:
                        src,dst = endpoints.resolve(parent,target,pairs,parent,target,inclusion.get("kind")=="STRICT_FK")
                        if (src,dst)!=(parent,target):
                            bindings.append((joins[eq],src,dst))
                state,reason = Loss.STRUCTURAL_LOSS,"join retained, cardinality policy stays native"
        elif v.kind=="SAME_ROW_RELATION" and (plan:=index.fact(v,"LOGICAL_ENDPOINTS")):
            if same_row(v,parent,tag,plan):
                if ledger is not None and plan["rows"]:
                    ledger[v.id] = dict(participant_paths=plan["pairs"])
                state = Loss.RENAMED
        elif v.kind=="SAME_ROW_RELATION":
            keys = v.k or tuple(k for _,k in v.roles)
            if len(keys)==1 and classes[parent]["id"]==f"/@@{attr(index.column(keys[0]))}@@":
                state = Loss.RENAMED
            elif all(re.fullmatch(_COLUMN,attr(index.column(k))) for k in keys):
                for i,k in enumerate(keys):
                    f = index.column(k)
                    dest = tag+"_"+str(i)
                    name = index.properties.get(f.id,{}).get("label")
                    concept = name[:1].upper()+name[1:] if name else safe_name(f.name)+"_entity"
                    if len(keys)==1:
                        concept = index.name(v,concept)
                    model["classes"].append(class_map(dest,concept,[attr(f)]))
                    rels.append(bridge(dest+"_link",name or "has_"+safe_name(f.name),parent,dest,binding=Binding.SAME_ROW))
                state,reason = Loss.STRUCTURAL_LOSS,"same-row identity, FD exceptions remain in physical mapping"
        elif v.id in withheld:
            state,reason = Loss.STRUCTURAL_LOSS,"partial sample partition retained as source attributes"
        elif v.kind in ("GUARDED_CONSTANT","GUARDED_SUBTYPE"):
            keys = [attr(index.column(k)) for k in v.k]
            term = index.guard(v)
            payload = index.guard_payload(v,term)
            cond = condition(*term) if payload is not None else None
            if enabled("mc") and v.kind=="GUARDED_SUBTYPE":
                from ..verify.populations import population
                # The equality discriminator is equivalent to the native predicate
                # on the verified source. Never drop a guard to fit the adapter.
                if not population(index.objects,v):
                    cond = None
            if term:
                f,val = term
                col = attr(f)
            if cond and keys and col not in keys and keys==re.findall("@@(.*?)@@",classes[parent]["id"]):
                label = _guard_label(index,v,f,val)
                if v.kind=="GUARDED_CONSTANT":
                    label = _unique(label,constants.setdefault(parent,set()))
                    rels.append(dict(mapping_id=tag,property=index.name(v,safe_name(f.name)),belongsToClassMap=parent,
                                     constantValue=label,condition=cond))
                else:
                    classes[tag] = class_map(tag,_unique(label,class_names),keys,
                                             conditions=cond,parents=[classes[parent]["class"]])
                    model["classes"].append(classes[tag])
                    for field in payload:
                        prop = props.get(attr(field).casefold())
                        if prop and prop["belongsToClassMap"]==parent:
                            prop["belongsToClassMap"] = tag
                guarded.add(col.casefold())
                state = Loss.RENAMED
            else:
                state = Loss.STRUCTURAL_LOSS
                if term:
                    keep_attributes.add(col.casefold())
                reason = "guard lacks role evidence, an exact literal or a valid subject identity"
        elif v.kind=="association":
            coverage[v.id],reasons[v.id] = Loss.STRUCTURAL_LOSS,"association reified with physical endpoint maps"
            mode = None if v.guard else index.selected(v,"association")
            if mode=="REIFY":
                source = v.sources[0]
                pair = _binary_roles(index,v,physical) if ma else None
                proof = pair and _observed_pair(index,v,pair,entities.get(source),outgoing.get(source,()))
                if proof:
                    # Preserve a directed role's orientation without emitting a second path.
                    directed = next(index.participant_paths(v),None)
                    if directed:
                        pair = tuple(index.pairs(link) for link in directed)
                    _defer(parent,v,pair,proof)
                else:
                    _emit_reify(v,t,tag)
            elif ma and mode=="COLLAPSE":
                first = index.objects[v.q].args[1]
                _defer(parent,v,(index.join_pairs(first),index.pairs(v)),())
            elif mode=="COLLAPSE":
                first = index.objects[v.q].args[1]
                left,right = index.join_pairs(first),index.join_pairs(v.q)
                src,dst = table(left[0][1].owner)+"_map",table(right[0][1].owner)+"_map"
                path = [(attr(b),attr(a)) for a,b in left]+[(attr(a),attr(b)) for a,b in right]
                if (src!=dst and src in classes and dst in classes
                        and all(re.fullmatch(_COLUMN,c) for edge in path for c in edge)):
                    _publish_path(v,bridge(tag,index.name(v,"via_"+t),src,dst,path,binding=Binding.VIA_ASSOCIATION))
                    collapsed[parent] = {tuple(attr(a)+" = "+attr(b) for a,b in edge) for edge in (left,right)}
            continue
        coverage[v.id] = state
        if state not in (Loss.EXACT,Loss.RENAMED):
            reasons[v.id] = reason
    if ma and pending:
        # Rank before filtering. Stable ties put a deferred path immediately
        # after the last edge present when its association was visited.
        edge_order.update((r["mapping_id"],i) for i,r in enumerate(rels,1))
    # Direct mapping may have emitted the same DDL foreign key already.
    # Scope that bridge too, or withdraw it if the guard cannot round-trip.
    if filters or index.rejected_roles:
        rejected = {attr(index.objects[k]) for k in index.rejected_roles}
        for r in rels:
            eq = tuple(r.get("join",()))
            if cond:=filters.get(eq):
                r["condition"] = cond
            elif eq in filters or any(e.split(" = ")[0] in rejected for e in eq):
                layouts.add(eq)
                filters[eq] = None
    # Retire physical bridges only after all views (including incoming links) exist.
    for parent,edges in collapsed.items():
        concept = classes[parent]["class"]
        if (any(r.get("refersToClassMap")==parent or
                r["belongsToClassMap"]==parent and tuple(r.get("join",())) not in edges for r in rels)
                or any(concept in c.get("subClassOf",()) for c in model["classes"])):
            continue
        layouts.update(edges)
        model["classes"].remove(classes[parent])
        del classes[parent]
        name = parent.removesuffix("_map")
        coverage[name],reasons[name] = Loss.STRUCTURAL_LOSS,"association represented by its endpoint bridge"
    for r in rels:
        eq = tuple(r.get("join",()))
        if eq in layouts:
            key = r["mapping_id"]
            coverage[key] = Loss.STRUCTURAL_LOSS
            reasons[key] = "UNSUPPORTED_JOIN_GUARD" if eq in filters else "foreign key represented by selected topology"
    rels[:] = [r for r in rels if tuple(r.get("join",())) not in layouts]
    declarations = {name.rsplit(".",1)[-1]:json.loads(text) for name,text in graph.declarations}
    decisions = {attr(index.objects[fid]):role for fid,role in index.publications.items()}
    # Classify physical FK literals before changing their semantic subjects.
    references = reference_columns(rels,declared,inferred)
    for edge,src,dst in bindings:
        edge.update(belongsToClassMap=src,refersToClassMap=dst)
    if enabled("mc"):
        from .burr import participant_identifiers
        verified = set()
        for v in index.views:
            if v.kind=="relationship" and verified_reference(index,v,declared_incidence=True):
                pairs = index.pairs(v)
                if len(pairs)==1:
                    a,b = pairs[0]
                    verified.add((attr(a),attr(b)))
        for col in participant_identifiers(declarations,verified,rels):
            if references.get(col)=="DECLARED" and col not in decisions:
                references[col] = "PARTICIPANT"
    retained = []
    guarded.difference_update(keep_attributes)
    for prop in model["data_properties"]:
        col = prop["column"]
        owner,field = col.split(".")
        role = publication_role(declarations.get(owner,{}),owner,field,references.get(col),decisions.get(col))
        if col in inherited:
            dest,k = inherited[col].split(".")
            if publication_role(declarations.get(dest,{}),dest,k,None)=="SURROGATE":
                role = "SURROGATE"
        if prop["belongsToClassMap"] not in classes or col.casefold() in guarded:
            coverage[col],reasons[col] = Loss.STRUCTURAL_LOSS,"column represented by a guard or association"
        elif role=="SURROGATE":
            coverage[col],reasons[col] = Loss.STRUCTURAL_LOSS,"technical primary key retained in the subject URI"
        elif role=="REFERENCE":
            coverage[col],reasons[col] = Loss.STRUCTURAL_LOSS,"reference represented by the object property join"
        else:
            retained.append(prop)
    model["data_properties"] = retained
    if ma and pending:
        # Only the final projection knows all incoming links, retargeted joins,
        # guarded subclasses and literals that must stay on the row subject.
        def _retire(parent,path,left,right,*,override):
            if parent not in classes:
                return False
            concept = classes[parent]["class"]
            src,dst = path["belongsToClassMap"],path["refersToClassMap"]
            if (len({src,dst,parent})!=3
                    or classes[parent].get("condition") or classes[parent].get("subClassOf")
                    or any(concept in c.get("subClassOf",()) for c in model["classes"])
                    or any(r.get("refersToClassMap")==parent for r in rels)):
                return False
            expected = {(target,tuple(a+" = "+b for a,b in side))
                        for target,side in ((src,left),(dst,right))}
            edges = [r for r in rels if r["belongsToClassMap"]==parent]
            if (len(edges)!=2 or any(r.get("condition") for r in edges)
                    or {(r.get("refersToClassMap"),tuple(r.get("join",()))) for r in edges}!=expected):
                return False
            # Native COLLAPSE already assigned its key columns to the path.
            # A REIFY override may never withdraw a retained literal.
            consumed = set() if override else {a for a,b in left+right}
            attrs = [p for p in retained if p["belongsToClassMap"]==parent]
            if any(p["column"] not in consumed for p in attrs):
                return False
            rels[:] = [r for r in rels if r["belongsToClassMap"]!=parent]
            model["classes"].remove(classes.pop(parent))
            for prop in attrs:
                retained.remove(prop)
            # The physical joins are gone, including for roles already
            # classified as references during literal publication.
            for col,_ in left+right:
                coverage[col],reasons[col] = Loss.STRUCTURAL_LOSS,"column represented by a guard or association"
            for edge in edges:
                key = edge["mapping_id"]
                coverage[key],reasons[key] = Loss.STRUCTURAL_LOSS,"foreign key represented by selected topology"
            name = parent.removesuffix("_map")
            coverage[name],reasons[name] = Loss.STRUCTURAL_LOSS,"association represented by its endpoint bridge"
            return True

        for parent,(v,pair,proof) in pending.items():
            name = parent.removesuffix("_map")
            tag = "wg_"+v.id[-14:]
            src,dst = (table(side[0][1].owner)+"_map" for side in pair)
            left,right = ([(attr(a),attr(b)) for a,b in side] for side in pair)
            path = None
            if src in classes and dst in classes:
                path = participant_bridge(tag,index.name(v,"via_"+name),src,dst,left,right)
            if path and _retire(parent,path,left,right,override=bool(proof)):
                _publish_path(v,path)
                if ledger is not None:
                    observations[v.id] = proof
            elif proof:
                _emit_reify(v,name,tag)
            elif path and any(index.participant_paths(v)):
                # A witnessed native COLLAPSE path survives independently of
                # retirement, with its original unsuffixed mapping ID.
                _publish_path(v,path)
        rels.sort(key=lambda r:edge_order[r["mapping_id"]])
    if ledger is not None:
        from .publication import annotate
        for v in index.views:
            row = ledger.setdefault(v.id,{})
            row.update(kind=v.kind,terminal=coverage[v.id].value,reason=reasons.get(v.id))
            annotate(index,v,row,projection_evidence=observations.get(v.id,()) if ma else ())
    _unmapped(graph,coverage,reasons)
