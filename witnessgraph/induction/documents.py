"""Source-only task construction, column profiles and document/domain reconciliation."""
from collections import defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal
import re

import pyarrow as pa
import pyarrow.compute as pc

from ..canonical import digest
from ..candidates.attributes import canonical_unit, genuine_label, header_unit
from ..candidates.keys import tokens
from ..runtime.typecheck import family
from ..v16_flags import enabled
from .blueprints import blueprints
from .policies import rule_veto, wildcard
from .sections import collection, definition_name, example_only, infer_sections, metadata, section_key, shape
from .reconcile import (FORMULA, check_equation, collection_drift, conjunctive_vacuity, enum_drift, membership_sensitivity, slice_clauses,
                        verified)
from .symbols import LocalSymbolRegistry
from .tasks import Patch, Task, words

_LIST = re.compile(r"\[([^\]\n]*,[^\]\n]*)\]")
_NUMBER = re.compile(r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?!\w|\.\d)")
_QUOTED = re.compile(r"(?<!\w)['\x60]([^'\x60\n]{1,64})['\x60]")
_DEFINITION = re.compile(r"[\x60*][\w -]+[\x60*]+:|\b(?:defined|means|equals|implies|must|if|rule|limit)\b",re.I)
_UNIT = re.compile(r"\b(?:units?(?: of|:| is)|currency:|measured in|expressed in|denominated in)"
                   r"\s*([a-zA-Z°%μ€£$]+(?:[/^][a-zA-Z0-9]+)?)(?!\w)",re.I)
_PAIR = re.compile(r"""['"`]?([\w.+-]{1,20})['"`]?\s*(?:=|:|\bmeans\b|\s[-–]\s)\s*['"`]?([^;,\n]{2,120}?)['"`]?""",re.I)


def _inline_book(clause):
    if clause.classification=="EXAMPLE" or ":" not in clause.text:
        return
    body = clause.text.partition(":")[2].strip().rstrip(".")
    parts = re.split(r"[,;\n]",body)
    if not 2<=len(parts)<=32:
        return
    pairs = {}
    for part in parts:
        m = _PAIR.fullmatch(part.strip())
        if not m or m[1] in pairs or not genuine_label(m[1],m[2]):
            return
        pairs[m[1]] = m[2].strip()
    return pairs


def _unit_text(clause):
    if clause.classification=="EXAMPLE":
        return
    if m:=_UNIT.search(clause.text):
        return canonical_unit(m[1])
    # "in" alone also introduces places and arbitrary free text.
    found = {u for m in re.finditer(r"\bin\s+([\w°%μ€£$/]+)(?:\s|[.,;:)]|$)",clause.text,re.I)
             if (u:=header_unit("("+m[1]+")"))}
    if len(found)==1:
        return next(iter(found))


def _field_data(rel, field):
    if rel.index is not None:
        return rel.index.data[field.name]
    arrays = [m.scan([field.name])[field.name] for m in rel.members]
    return arrays[0] if len(arrays)==1 else pa.chunked_array([a for col in arrays for a in col.chunks])


def _enum(clause):
    text = clause.text
    if m := _LIST.search(text):
        return tuple(x.strip(" \x60'\"") for x in m[1].split(","))
    if text.strip().startswith("|"):
        return tuple(row.split("|")[1].strip() for row in text.splitlines()[2:] if row.count("|")>=2)
    if clause.classification in ("EXAMPLE","ENUMERATION") or clause.exhaustive:
        return tuple(_QUOTED.findall(text.partition(":")[-1] or text))
    return ()


def _logical(rel, f, clauses):
    dtype, unit = f.dtype, f.unit
    declared = rel.members[0].types or ()
    if family(f)=="STRING" and f.ordinal<len(declared) and declared[f.ordinal]=="number":
        data = _field_data(rel,f)
        try:
            pc.cast(data,pa.decimal128(38,12))
            dtype = "DECIMAL"
        except pa.ArrowInvalid:
            pass
    if family(f)=="STRING" and any(re.search(r"\b(?:bool(?:ean)?|categorical|indicator)\b",c.text,re.I)
                                   for c in clauses):
        values = rel.profiles.get(f.name,{})
        if 0 < values.get("ndv",0) <= 2:
            vals = pc.unique(pc.drop_null(_field_data(rel,f))).to_pylist()
            if vals and {str(v).lower() for v in vals} <= {"true","false"}:
                dtype = "BOOL"
    units = {u for c in clauses if (u:=_unit_text(c))}
    if len(units)==1 and family(dtype)=="NUMERIC":
        unit = next(iter(units))
    elif unit is None and family(dtype)=="NUMERIC" and (hu:=header_unit(f.raw)):
        unit = hu
    return dtype,unit


@dataclass(frozen=True,slots=True)
class Finding:
    key: str
    field: object
    evidence: object
    report: dict
    docs: tuple
    peer: object = None

    @property
    def high(self):
        return self.report["status"] in ("HIGH_IMPACT_AMBIGUITY","ENUM_CONFLICT","DICTIONARY_GAP")


def _filter_field(field,description,by_name,logical):
    """Exclude row identities and result measures from an applicability rule."""
    desc = description.partition(":")[2].casefold()
    name = words(field.name)
    if re.search(r"\b(?:identifier|primary key|unique id|output|result|computed value|payload)\b",desc):
        return False
    if re.search(r"\b(?:id|identifier|uuid|description|comment|notes?|status|"
                 r"active|enabled|inactive|archived|disabled|priority)\b",name):
        return False
    if collection(field):
        return True
    if re.search(r"\b(?:bool(?:ean)?|categorical|applies|filter|condition|criterion|"
                 r"possible values|eligible|matches|restricts|specifies)\b",desc):
        return True
    dtype = family(logical.get(field.id,(field.dtype,None))[0])
    if dtype=="BOOL":
        return True
    peer = any(f.owner!=field.owner and not collection(f) for _,f in by_name[name])
    if dtype=="STRING":
        return bool(description or peer)
    return peer and not re.search(r"\b(?:amount|multiplied|divided|sum|output)\b",desc)


def _inactive(rel):
    for f in rel.fields.values():
        name = words(f.name)
        if re.search(r"\b(?:inactive|disabled|archived|reserved|priority|exclusive|expires?)\b",name):
            return "rule control flag"
        if re.search(r"\b(?:active|enabled|status|state)\b",name):
            flags = {str(v).casefold() for v in pc.unique(_field_data(rel,f)).to_pylist()}
            if flags & {"false","0","inactive","disabled","archived","reserved","expired","off","draft"}:
                return "inactive rules"
    return None


class Documents:
    def __init__(self, build, objects):
        self.objects = objects
        relations = build.pool.relations
        self.relations = {r.context.root:r for r in relations}
        self.fields = [(rel,f) for rel in relations for f in rel.fields.values()]
        self.by_name = defaultdict(list)
        self.clauses, self.by_field = [],defaultdict(list)
        for rel,f in self.fields:
            self.by_name[words(f.name)].append((rel,f))
        scope = build.graph.scopes[0]
        for file in build.recovered.values():
            if file.status=="TEXT_RESOURCE" and "decoded" in file.metadata:
                self.clauses.extend((c,c.evidence(file.source,scope))
                                    for c in slice_clauses(file.source,file.metadata["decoded"]))
        self.sections = dict(infer_sections(self.clauses,relations,self.by_name))
        self.primary = {}
        for section in self.sections.values():
            self.primary.update(section.definitions)
            for clause,ev in section.entries:
                if field := section.definitions.get(ev.id):
                    self.by_field[field.id].append((clause,ev))
        self.logical = {f.id:_logical(rel,f,[c for c,_ in self.by_field[f.id]])
                        for rel,f in self.fields if self.clauses}
        self.units = {}
        for rel,f in self.fields:
            if not rel.attributes[f.name].numeric:
                continue
            disclosed = {u:ev for c,ev in self.by_field[f.id] if (u:=_unit_text(c))}
            if len(disclosed)==1:
                self.units[f.id] = next(iter(disclosed.items()))
        self.filters, self.vacuity, self.rule_sections = {},{},{}
        self._scope_policies()
        self.dictionary = {}
        self.dictionary_conflicts = set()
        self.findings = list(self._drift())
        self.plans = tuple(blueprints(self,_field_data))

    def _scope_policies(self):
        for key,section in self.sections.items():
            if len(section.subjects)!=1:
                continue
            owner, = section.subjects
            rel = self.relations[owner]
            normative = [(c,e) for c,e in section.entries if not metadata(c) and not example_only(c)]
            general = [(c,e) for c,e in normative if wildcard((e,),"null_policy") and
                       (re.search(r"\b(?:a|any|all|each|every|the) (?:filter |rule )?(?:fields?|columns?|filters?|values?)\b",
                                  c.text,re.I) or re.match(r"^\s*[-*+]?\s*(?:if )?null\b",c.text,re.I))]
            text = "\n".join(c.text for c,_ in normative)
            descriptions = {section.definitions[e.id].id:c.text for c,e in normative
                            if e.id in section.definitions and section.definitions[e.id].owner==owner}
            title = " ".join((*key[1],rel.name))
            rules = bool(re.search(r"\b(?:rules?|polic(?:y|ies)|eligibility|criteria|"
                                   r"filters?|conditions?|restrictions?)\b",words(title+" "+text)))
            positive = bool(re.search(r"\b(?:appl(?:ies|y|icable)|matches|match|positive|membership|"
                                      r"allow(?:ed)?|filters?|criteria|must satisfy|conjunctive|eligible|"
                                      r"all conditions|must be in)\b",text,re.I))
            # Unrestricted NULLs are a local declaration, not evidence of the
            # meaning of [] in the absence of rule-table semantics.
            if not general:
                continue
            filters = []
            for f in rel.fields.values():
                desc = descriptions.get(f.id,"")
                if not rules and (not desc or not collection(f)):
                    continue
                if not _filter_field(f,desc,self.by_name,self.logical):
                    continue
                filters.append(f)
                for entry in general:
                    if entry not in self.by_field[f.id]:
                        self.by_field[f.id].append(entry)
                if rules:
                    self.filters[f.id] = key
            if not rules or not positive or len(filters)<2:
                continue
            self.rule_sections[key] = (rel,tuple(filters))
            veto = rule_veto("\n".join((*key[1],text)),[words(f.name) for f in filters]) or _inactive(rel)
            arrays = {f.id:_field_data(rel,f) for f in filters if collection(f)}
            counts = verified("logical-vacuity",lambda:conjunctive_vacuity(arrays)) if not veto else {}
            for fid in arrays:
                self.vacuity[fid] = dict(positive_conjunction=not veto,filter_count=len(filters),
                                         veto=veto,**counts.get(fid,{}))
                for c,ev in normative:
                    if (re.search(r"\bempty\b|\[\]",c.text,re.I)
                            and (ev.id not in self.primary or self.primary[ev.id].id==fid)
                            and (c,ev) not in self.by_field[fid]):
                        self.by_field[fid].append((c,ev))

    def empty_conditions(self,field):
        stats = self.vacuity.get(field.id,{})
        return dict(vacuous_rows=stats.get("vacuous_rows",0),empty_veto=bool(stats.get("veto")))

    def reconcile(self,program):
        """Derive applicability from physical boundaries, never merely from an opcode."""
        from .lowering import control
        check_equation(program,self.objects)
        objs = {o.id:o for o in program.objects}
        # A scalar homonym may participate in membership, never take over a
        # collection's definition. Enforce ownership after model binding too.
        subject = self.primary.get(program.origin.id)
        if subject:
            references = {o.args[1] for o in program.objects if getattr(o,"op",None)=="COL"}
            peer_filter = (
                not collection(subject)
                and bool(references)
                and subject.id in self.filters
                and all(self.objects[fid].owner != subject.owner for fid in references)
                and len({self.objects[fid].owner for fid in references}) == 1
            )
            if (subject.owner not in program.view.sources and not peer_filter) or (collection(subject) and subject.id not in references):
                raise ValueError("definition outside document subject")
            for fid in references:
                if fid!=subject.id and words(self.objects[fid].name)==words(subject.name):
                    if not (collection(subject) and any(getattr(o,"op",None)=="MEMBER_OF" and
                            objs[o.args[1]].op=="COL" and objs[o.args[1]].args[1]==subject.id
                            for o in program.objects)):
                        raise ValueError("homonym outside document subject")
        controls = {expr:dict(roles) for expr,roles in program.controls.items()}
        for expr,roles in controls.items():
            if "empty_collection_policy" in roles and len(roles["empty_collection_policy"].domain)>1:
                array = objs[objs[expr].args[-1]]
                if array.op=="COL":
                    linked = tuple(e for _,e in self.by_field[array.args[1]])
                    evidence = tuple(dict.fromkeys((program.origin,*linked)))
                    field = self.objects[array.args[1]]
                    roles["empty_collection_policy"] = control("empty_collection_policy",evidence,
                                                               **self.empty_conditions(field))
                    if "null_policy" in roles and len(roles["null_policy"].domain)>1 and wildcard(evidence,"null_policy"):
                        roles["null_policy"] = control("null_policy",evidence,fixed="WILDCARD")
            c = roles.get("interval_boundary")
            if c is None or len(c.domain)==1:
                continue
            fields = []
            for key in objs[expr].args[1:]:
                val = objs[key]
                while val.op in ("CAST","REF") and val.args[0] in objs:
                    val = objs[val.args[0]]
                if val.op=="COL":
                    fields.append(self.objects[val.args[1]])
            if len(fields)!=2 or fields[0].owner!=fields[1].owner:
                continue
            rel = next(r for r,f in self.fields if f==fields[0])
            def shared():
                pairs = set()
                for member in rel.members:
                    cols = member.scan([f.name for f in fields])
                    for a,b in zip(*[col.to_pylist() for col in cols.columns]):
                        if a is None or b is None:
                            continue
                        try:
                            lo,hi = Decimal(str(a)),Decimal(str(b))
                        except ArithmeticError:
                            return False
                        if not lo.is_finite() or not hi.is_finite() or lo>=hi:
                            return False
                        pairs.add((lo,hi))
                ordered = sorted(pairs)
                return len(ordered)>1 and all(a[1]==b[0] for a,b in zip(ordered,ordered[1:]))
            if verified("shared-interval",shared):
                proof = rel.context.evidence("SHARED_BOUNDARIES",[f.name for f in fields],
                                             anchors=tuple(f.id for f in fields))
                roles["interval_boundary"] = control("interval_boundary",(proof,),continuous=True)
        return replace(program,controls=controls)

    def _record_dictionary(self,field,pairs,origin,text):
        previous = self.dictionary.get(field.id)
        if previous and previous[0]!=pairs:
            self.dictionary.pop(field.id)
            self.dictionary_conflicts.add(field.id)
        if field.id not in self.dictionary_conflicts:
            self.dictionary[field.id] = (pairs,origin,text)

    def _drift(self):
        for rel,f in self.fields:
            rules = self.by_field[f.id]
            if collection(f):
                data = _field_data(rel,f)
                missing = rel.members[0].tags.get("missing",{}).get(f.name) if len(rel.members)==1 else None
                stats = verified("presence",lambda:collection_drift(data,missing))
                peers = [(r,c) for r,c in self.by_name[words(f.name)] if r is not rel and
                         family(c)==family(str(data.type.value_type))]
                peer = peers[0][1] if len(peers)==1 else None
                if peer and stats["policy_candidate"]:
                    facts = _field_data(peers[0][0],peer)
                    if len(facts):
                        report = membership_sensitivity(facts,data)
                        stats = collection_drift(data,missing,sens_match=report["Sens_match"]) | report
                if f.id in self.vacuity:
                    stats["satisfiability"] = self.vacuity[f.id]
                anchors = (f.id,) + ((peer.id,) if peer else ())
                ev = rel.context.evidence("COLLECTION_DRIFT",stats,anchors=anchors,valid=None if not stats["n"] else True)
                yield Finding("membership:"+f.id,f,ev,stats,tuple(e for _,e in rules),peer)
            else:
                if f.id in self.filters:
                    stats = dict(status="OBSERVED",nulls=_field_data(rel,f).null_count)
                    ev = rel.context.evidence("SCALAR_FILTER",stats,anchors=(f.id,))
                    peers = [c for r,c in self.by_name[words(f.name)] if r is not rel and
                             family(self.logical[c.id][0])==family(self.logical[f.id][0])]
                    yield Finding("scalar:"+f.id,f,ev,stats,tuple(e for _,e in rules),
                                  peers[0] if len(peers)==1 else None)
                for clause,origin in rules:
                    if enabled("mb") and clause.classification=="EXCEPTION":
                        continue
                    if pairs:=_inline_book(clause):
                        self._record_dictionary(f,pairs,origin,clause.text)
                    values = _enum(clause)
                    if len(values)<2 or rel.profiles.get(f.name,{}).get("ndv",500)>512:
                        continue
                    table = clause.text.lstrip().startswith("|")
                    def compare():
                        obs = pc.unique(pc.drop_null(_field_data(rel,f)))
                        return enum_drift(values,map(str,obs.to_pylist()),exhaustive=clause.exhaustive,
                                          dictionary=table and not clause.exhaustive)
                    report = verified("domain",compare)
                    if table and not example_only(clause) and len(values)<=32:
                        pairs = [[v.strip() for v in row.strip().strip("|").split("|")]
                                 for row in clause.text.splitlines()[2:]]
                        if len(set(values))==len(pairs) and all(len(row)==2 and all(row) for row in pairs):
                            self._record_dictionary(f,dict(pairs),origin,clause.text)
                    report["document"] = origin.id
                    ev = rel.context.evidence("ENUM_DRIFT",report,anchors=(f.id,origin.root),
                                              valid=report["status"]!="ENUM_CONFLICT")
                    yield Finding("enum:"+f.id+":"+origin.id,f,ev,report,(origin,))

    def tasks(self):
        if not self.clauses:
            return
        parts = [tokens(f.name) for _,f in self.fields]
        postings,primary = defaultdict(set),defaultdict(set)
        for i,(_,f) in enumerate(self.fields):
            for term in parts[i]:
                postings[term].add(i)
            for _,ev in self.by_field[f.id]:
                primary[ev.id].add(i)
        for clause,ev in self.clauses:
            if metadata(clause):
                continue
            text = clause.text
            seq = tokens(text)
            terms = set(seq)
            named = primary.get(ev.id,())
            candidates = set(named)
            for token in terms & postings.keys():
                candidates.update(postings[token])
            if not candidates:
                continue
            normalized = " "+" ".join(seq)+" "
            ranked = []
            subject = self.primary.get(ev.id)
            section = self.sections[section_key(clause)]
            defining = definition_name(clause)
            for i in candidates:
                rel,f = self.fields[i]
                if (not subject and words(f.name)==defining and shape(clause)=="collection"
                        and not collection(f)):
                    continue
                if subject and subject.owner!=f.owner and words(subject.name)==words(f.name):
                    if not (collection(subject) and re.search(r"\b(?:member|contains|includes|in the list)\b",
                                                              text,re.I)):
                        continue
                if (not subject and len(section.subjects)==1 and f.owner not in section.subjects
                        and any(peer.owner in section.subjects for _,peer in self.by_name[words(f.name)])):
                    continue
                overlap = len(set(parts[i]) & terms)
                exact = " "+" ".join(parts[i])+" " in normalized and len(f.name)>1
                score = 12*(i in named) + 8*exact + 4*overlap/max(1,len(parts[i]))
                if score:
                    ranked.append((score,rel,f))
            if not ranked or not (max(s for s,_,_ in ranked)>=12 or FORMULA.search(text)
                                   or _DEFINITION.search(text) and max(s for s,_,_ in ranked)>=4
                                   or clause.classification in ("SCOPE","ROUNDING","PARTICIPATION")):
                continue
            ranked.sort(key=lambda x:(-x[0],x[1].id,x[2].ordinal))
            reg = LocalSymbolRegistry("DocClauseToAST",self.objects)
            e = reg.add_evidence(ev,"DOC",text)
            groups = defaultdict(list)
            for _,r,f in ranked[:14]:
                groups[r.id].append((r,f))
            for items in groups.values():
                r = items[0][0]
                header = r.context.evidence("HEADER", [f.raw for _,f in items],anchors=tuple(f.id for _,f in items))
                h = reg.add_evidence(header,"HEADER",r.name)
                reg.add_symbol(self.objects[r.context.root],h,display=r.name)
                for _,f in items:
                    dtype,unit = self.logical[f.id]
                    reg.add_symbol(f,h,display=r.name+"."+f.name+(f" ({unit})" if unit else ""),dtype=dtype)
            self._atoms(reg,e,clause)
            yield Task("clause:"+ev.id,reg,document=clause,logical=self.logical)

    def _atoms(self,reg,e,clause):
        text = clause.text
        reg.plan("OUT",clause.concept,e)
        if formula := re.search(r"\b\w+\s*=\s*([\w .+/*()-]+)",text):
            for name in list(dict.fromkeys(re.findall(r"\b[A-Za-z_]\w*\b",formula[1])))[:8]:
                if words(name) not in self.by_name:
                    reg.literal(name,"DECIMAL",e,"TYPED_QUERY_PARAMETER",display=name+" (unbound operand)")
        for v in list(dict.fromkeys(_NUMBER.findall(text)))[:8]:
            value = Decimal(v) if "." in v else int(v)
            if str(value)==v:
                reg.literal(value,"DECIMAL" if "." in v else "INT64",e,"DOC_LITERAL",display=v)
        for v in list(dict.fromkeys(_QUOTED.findall(text)))[:6]:
            if words(v) not in self.by_name and not FORMULA.search(v) and not _NUMBER.fullmatch(v):
                reg.literal(v,"STRING",e,"DOC_LITERAL",display=v)
        if FORMULA.search(text):
            reg.literal(0,"DECIMAL",e,"MATHEMATICAL_IDENTITY",display="0 (additive identity only)")
        if m := _UNIT.search(text):
            reg.plan("UNIT",m[1],e)
        if m := re.search(r"\bround\w* (?:to )?(\d+) decimal places\b",text,re.I):
            reg.plan("PLAN",dict(mode="nearest",scale=int(m[1]),stage="output"),e)
        if clause.classification=="SCOPE" or re.search(r"\b(month|year|week|period|window|monthly)\b",text,re.I):
            reg.plan("ORDER",dict(order=[],frame="ROWS",lower="UNBOUNDED_PRECEDING",upper="UNBOUNDED_FOLLOWING",
                                  tie_policy="ALL",direction="ASC",nulls="LAST"),e,display="full partition")
            reg.plan("CLOCK",dict(calendar="civil",timezone="source"),e,display="source calendar")

    def review(self, programs, conflicts, observations):
        for origin,obs in observations.items():
            program = programs[origin]
            for stat in obs.boundaries:
                if stat["Sens_match"] < .01:
                    continue
                key = "clause:"+digest((origin,stat["expr"],"interval_boundary"))
                reg = LocalSymbolRegistry("L2ConflictArbitration",self.objects)
                e = reg.add_evidence(program.origin,"DOC")
                root = program.view.sources[0]
                rel = next(r for r,_ in self.fields if r.context.root==root)
                ev = rel.context.evidence("BOUNDARY_DRIFT",stat,anchors=(root,))
                reg.add_evidence(ev,"CONFLICT")
                ref = reg.add_symbol(self.objects[root],e)
                for v in ("CC","CO","OC","OO","UNRESOLVED"):
                    reg.add_option("PATCH",[ref],"Interval endpoints (C closed, O open): "+v,Patch(key,v))
                yield Task("review:"+key,reg,key)
        for event in self.findings:
            if not event.high:
                continue
            reg = LocalSymbolRegistry("L2ConflictArbitration",self.objects)
            e = reg.add_evidence(event.evidence,"CONFLICT")
            ref = reg.add_symbol(event.field,e)
            for doc in event.docs[:3]:
                reg.add_evidence(doc,"DOC")
            if event.key.startswith("membership:"):
                for value in ("EMPTY_SET","WILDCARD","UNRESOLVED"):
                    reg.add_option("PATCH",[ref],"Empty collection interpretation: "+value,Patch(event.key,value))
            else:
                reg.add_option("PATCH",[ref],"Retain observed domain and flag contradictory enumeration",Patch())
            yield Task("review:"+event.key,reg,event.key)
        for concept, alternatives in conflicts.items():
            reg = LocalSymbolRegistry("L2ConflictArbitration",self.objects)
            for sig,anchors in list(alternatives.items())[:8]:
                program = programs[anchors[0]]
                e = reg.add_evidence(program.origin,"DOC")
                ref = reg.add_symbol(self.objects[program.view.sources[0]],e)
                reg.add_option("PATCH",[ref],f"{program.name}: {program.result.op} ({program.result.unit})",
                               Patch("definition:"+concept,sig))
            yield Task("review:"+concept,reg,"definition:"+concept)


def check_constraint(rel, field, meta):
    from decimal import InvalidOperation
    from operator import eq, ge, gt, le, lt, ne
    compare = {"=":eq,"<>":ne,"<":lt,"<=":le,">":gt,">=":ge}
    values = pc.unique(pc.drop_null(_field_data(rel,field))).to_pylist()
    if enabled("mb"):
        from ..ir import Completeness
        if not values or rel.context.completeness!=Completeness.COMPLETE:
            return False
    if "enum" in meta and not set(map(str,values)) <= set(meta["enum"]):
        return False
    if "compare" in meta:
        op, bound = meta["compare"]
        if enabled("mb"):
            plan = rel.attributes[field.name].contract
            if not plan or (op,bound) not in plan["predicates"]:
                return False
        try:
            return all(compare[op](Decimal(str(v)),Decimal(bound)) for v in values)
        except InvalidOperation:
            return False
    return True
