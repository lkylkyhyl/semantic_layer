"""Generate bounded choices from the physical inventory and the existing structural pool."""
from dataclasses import dataclass
import json
import re

from ..canonical import canonical_json
from ..candidates.keys import tokens
from ..ir import Backbone, EvidenceState
from ..recovery.detect import safe_name
from .attributes import field_items
from .prompts import fits, render
from .symbols import LocalSymbolRegistry


@dataclass(frozen=True,slots=True)
class Task:
    key: str
    registry: LocalSymbolRegistry
    target: str = ""
    document: object = None
    logical: dict | None = None
    distinction: tuple | None = None
    attributes: dict | None = None


@dataclass(frozen=True,slots=True)
class Patch:
    slot: str = ""
    value: str = ""
    metadata: dict | None = None
    item: str = ""


def words(name):
    return " ".join(tokens(name))


def label(name, *, entity=False):
    parts = tokens(name)
    if not parts:
        return safe_name(name)
    text = "".join(w.capitalize() for w in parts)[:80]
    if text[0].isdigit():
        text = "C"+text
    return text if entity else text[:1].lower()+text[1:]


def singular(name):
    if name.endswith("ies") and len(name)>4:
        return name[:-3]+"y"
    if len(name)>3 and name.endswith("s") and not name.endswith(("ss","us","is")):
        return name[:-1]
    return name


def context(reg, rel, columns, *, prefix=""):
    cols = tuple(dict.fromkeys(c for c in columns if c in rel.fields))[:30]
    fields = [rel.fields[c] for c in cols]
    claim = dict(source=rel.name, fields=[f.raw for f in fields])
    if rel.ddl:
        claim.update(primary=rel.ddl.primary_key, unique=rel.ddl.unique)
    ev = rel.context.evidence("HEADER",claim,declared=bool(rel.ddl),
                              anchors=tuple(f.id for f in fields) or (rel.context.root,))
    # Wide batches already show every header in the symbol table.
    if len(fields)>15 and reg.task=="AttrSemanticsExtraction":
        claim = {k:v for k,v in claim.items() if k!="fields"}
    e = reg.add_evidence(ev,"DDL" if rel.ddl else "HEADER",canonical_json(claim))
    refs = [reg.add_symbol(reg.objects[rel.context.root],e,display=rel.name)]
    refs.extend(reg.add_symbol(f,e,display=prefix+f.raw if f.raw else f.name) for f in fields)
    return refs


def _properties(rel, fields, dictionary):
    """Source-local candidates; proposals are split before joint verification."""
    from .attributes import _document_pairs
    props = {}
    for f in fields:
        item = dict(label=label(f.name),description=words(f.raw) or f.name)
        observed = rel.attributes[f.name]
        item.update(observed.items)
        if f.id in dictionary and (mapping:=_document_pairs(dictionary[f.id][0],observed.domain)):
            item["value_labels"] = mapping
        props[f.id] = item
    return props


def presentation(pool, objects, dictionary=None, units=None):
    dictionary, units = dictionary or {}, units or {}
    # Anchor sets are canonically sorted. A lookup's first anchor can be a
    # description from a different source, never assume it is the subject.
    observations, signatures = {}, {}
    for o in objects.values():
        test = getattr(o,"test",None)
        if test=="FIELD_SEMANTICS":
            fact = json.loads(o.claim)
            observations.setdefault(fact["field"],[]).append((fact["items"],o.anchors))
        elif test=="ENTITY_SIGNATURE":
            signatures[o.root] = o
    for rel in pool.relations:
        reg = LocalSymbolRegistry("EntityBundleLabeling",objects)
        refs = context(reg,rel,rel.columns[:12])
        if role := signatures.get(rel.context.root):
            reg.add_evidence(role,"STAT")
        chosen = label(singular(rel.name),entity=True)
        names = [chosen,label(rel.name,entity=True)]
        if rel.ddl:
            names.append(label(rel.ddl.name.split(".")[-1],entity=True))
        for name in dict.fromkeys(names):
            meta = dict(label=name,description=words(rel.name) or rel.name)
            reg.add_option("SINGLE",refs,f"One row describes {name}",Patch(metadata=meta))
        reg.add_option("DISTINCT",refs,"Keep physical occurrences only, no semantic label",Patch())
        yield Task("entity:"+rel.id,reg,rel.id+":identity")

        # A non-primary alternate key that is also an FK has independent
        # evidence for both roles. Ordinary IDs and references need no call.
        if rel.ddl:
            unique = {c for key in rel.ddl.unique for c in key}
            references = {}
            for fk in rel.ddl.foreign_keys:
                for col in fk.columns:
                    references.setdefault(col,[]).append((fk.target,fk.pairs))
            for col,links in references.items():
                if col not in unique or col in rel.ddl.primary_key or tokens(col)[-1:] in (("id",),("fk",)):
                    continue
                physical, = rel.physical((col,))
                if physical not in rel.fields:
                    continue
                reg = LocalSymbolRegistry("ConditionalRoleJudgment",objects)
                refs = context(reg,rel,[physical])
                ev = rel.context.evidence("REFERENCE_ROLE",(col,links),declared=True)
                reg.add_evidence(ev,"DDL")
                for role,text in (("KEY_ATTRIBUTE","Keep this alternate key as a business attribute too"),
                                  ("REFERENCE","Use only the relationship for this reference")):
                    reg.add_option("ROLE",refs,text,Patch(metadata=dict(publication={rel.fields[physical].id:role})))
                yield Task(f"publication:{rel.id}:{col}",reg,rel.id+":identity")

        start,width = 0,24
        while start<len(rel.columns):
            cols = rel.columns[start:start+width]
            reg = LocalSymbolRegistry("AttrSemanticsExtraction",objects,per_item=True)
            refs = context(reg,rel,cols)
            items = field_items(reg,rel,refs,observations,dictionary,units)
            labels = {f.id:dict(label=label(f.name),description=words(f.raw) or f.name)
                      for f in (rel.fields[c] for c in cols)}
            reg.add_option("LABEL",refs[:1],"Verify source labels and proposed items independently",
                           Patch(metadata=dict(fields=labels)))
            reg.add_option("LABEL",refs[:1],"Keep physical names only",Patch())
            if len(cols)>1 and not fits(reg.task,render(reg.request())):
                width = len(cols)//2
                continue
            yield Task(f"properties:{rel.id}:{start}",reg,rel.id+":identity",attributes=items)
            start,width = start+len(cols),24


def _alternative(pool, rel, key, choice, value, obj, subject=()):
    kind, text, meta = "BIND",value,None
    if choice.kind=="identity":
        kind, text = ("KEY","Ordered identity "+canonical_json(obj.columns)) if obj else ("UNRESOLVED","Occurrence only")
    elif choice.kind=="entity_bundle":
        kind = "BUNDLE" if obj else "SINGLE"
        text = "Keep one row subject without separate participants"
        if obj and obj.projections:
            # A shared decision does not name the individual subjects.
            text = " + ".join(f"{p.mode} on {p.key}, attributes {p.attributes}" for p in obj.projections)
        elif obj:
            name = "_".join(obj.key)
            meta = dict(label=label(name or rel.name,entity=True),description=words(name or rel.name))
            text = f"{obj.mode} on {obj.key}, attributes {obj.attributes}"
    elif choice.kind=="guard":
        kind = "ROLE" if not obj else "SUBTYPE" if value=="GUARDED_SUBTYPE" else "GUARD"
        text = "Keep the column as an ordinary attribute"
        if obj:
            col, vals = obj
            action = "specialize the same subject" if kind=="SUBTYPE" else "assert a constant role on the subject"
            text = f"{value} would {action} {canonical_json(subject)} when {col} equals one of {canonical_json(vals)}"
            if kind=="SUBTYPE" and (payloads:=rel.guards[col].payloads):
                text += " with populated fields by value "+canonical_json([(v,payloads.get(v,())) for v in vals])
            meta = dict(label=label(col),description=words(col),
                        labels={canonical_json(v):label(f"{col}_{v}",entity=True) for v in vals})
    elif choice.kind=="entity_layout":
        kind = {"PK_INHERITANCE":"INHERIT","SAME_CONCEPT":"SAME_CONCEPT","LOCAL":"DISTINCT",
                "UNION":"UNION"}.get(value,"DISTINCT")
        text = value
    elif choice.kind=="cardinality":
        kind = "CARD" if value!="OFF" else "UNRESOLVED"
        text = "U=unique, N=many, left then right: "+value
    elif choice.kind=="join_key":
        if obj:
            dst = next(r.name for r in pool.relations if r.id==obj.right)
            stem = "_".join(a for a,b in obj.pairs)
            role = re.sub(r"_(?:id|key|ref)$","",stem,flags=re.I) or dst
            name = label(role if role.casefold() not in ("id","key") else dst)
            meta = dict(label=name,description=f"{rel.name} to {dst} on {obj.pairs}")
            text = f"{obj.binding} to {dst} on {obj.pairs}, role {name}, {obj.kind}"
            if obj.guard:
                text += f" only when {obj.guard[0]} = {canonical_json(obj.guard[1])}"
            if obj.stats and obj.stats.ind_row is not None:
                text += f", {obj.stats.zero-obj.stats.nulls} orphans, {obj.matched_distinct} distinct matches"
        else:
            kind,text = "UNRESOLVED","No link"
    elif choice.kind=="association":
        kind = value
        meta = dict(label=label(rel.name),description=words(rel.name))
    return kind,text,Patch(key,value,meta)


def structural(pool, solution, objects, *, high_only=False, docs=None):
    if high_only:
        from .review import reviews
        yield from reviews(pool,solution,objects,docs)
        return
    relations = {r.id:r for r in pool.relations}
    backbone = solution.backbone
    for key, choice in pool.choices.items():
        kind = choice.kind
        if kind=="guard" and len(choice.values)==1:
            continue
        if kind not in ("identity","guard","entity_bundle","association","join_key","cardinality","entity_layout"):
            continue
        rel = relations[choice.owner]
        ambiguous = backbone[key]==Backbone.UNDERDETERMINED
        if kind=="cardinality" and solution.assignment[key]=="OFF":
            # A multiplicity preference is conditional on an actual link.
            continue
        if kind in ("identity","cardinality") and not ambiguous and solution.assignment[key]!="UNRESOLVED":
            continue
        elif kind in ("entity_bundle","entity_layout"):
            task = "EntityBundleLabeling"
        elif kind=="guard":
            task = "ConditionalRoleJudgment"
        else:
            task = "RelationTopologyChoice"
        reg = LocalSymbolRegistry(task,objects)
        columns = []
        subject = ()
        if kind=="guard":
            identity = rel.id+":identity"
            selected = pool.choices[identity].values[solution.assignment[identity]]
            subject = selected.columns if selected else ()
            col = next(obj[0] for obj in choice.values.values() if obj)
            columns.extend((col,*subject))
            columns.extend(c for fields in rel.guards[col].payloads.values() for c in fields)
        for obj in choice.values.values():
            if not obj:
                continue
            if kind=="identity":
                columns.extend(obj.columns)
            elif kind=="join_key":
                columns.extend(a for a,_ in obj.pairs)
                if obj.guard:
                    columns.append(obj.guard[0])
            elif kind=="entity_bundle":
                columns.extend((*obj.key,*obj.attributes))
        refs = context(reg,rel,columns or rel.columns[:6])
        if kind in ("cardinality","entity_layout","association"):
            for link in pool.topology.get(key,(key.split(":")[0],)):
                if link in pool.links and len(refs)<16:
                    j = next(x for x in pool.choices[link].values.values() if x)
                    extra = context(reg,relations[j.right],[b for a,b in j.pairs])
                    refs.extend(extra[:max(0,16-len(refs))])
        if kind=="join_key":
            for j in choice.values.values():
                if j and len(refs)<16:
                    extra = context(reg,relations[j.right],[b for a,b in j.pairs])
                    refs.extend(extra[:16-len(refs)])
        options = list(choice.values.items())
        if kind=="entity_bundle" and any(e.test=="LOGICAL_ENDPOINTS" for e in choice.evidence):
            # Present the structural proposal before its simpler alternative.
            # Schema-only co-location is explicit and makes no row-count claim.
            options.sort(key=lambda pair:pair[0]!=solution.assignment[key])
        for ev in choice.evidence[:3]:
            if ev.state!=EvidenceState.CONTRADICTED:
                if ev.test=="LOGICAL_ENDPOINTS":
                    plan = json.loads(ev.claim)
                    peers = {r.context.root:r.name for r in pool.relations}
                    facts = [[d["column"],d["descriptions"],[peers[k] for k in d["shared"]]]
                             for d in plan["endpoints"]]
                    text = canonical_json(dict(rows=plan["rows"],roles_descriptions_peers=facts,pairs=plan["pairs"]))
                    reg.add_evidence(ev,"STAT" if plan["rows"] else "HEADER",text)
                elif ev.test!="SHARED_ID_DOMAIN":
                    reg.add_evidence(ev,"DDL" if ev.scope=="SCHEMA" else "STAT",ev.claim[:380])
        for value,obj in options:
            tag,text,patch = _alternative(pool,rel,key,choice,value,obj,subject)
            reg.add_option(tag,refs[:16],text,patch)
            if len(reg.options)==reg.cap:
                break
        yield Task("structure:"+key,reg,key)
