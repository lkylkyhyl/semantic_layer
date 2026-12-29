"""Full-instance predicate replay. Source text never supplies SQL."""
from collections import defaultdict
from decimal import Decimal, localcontext
from hashlib import sha256
from itertools import batched
import json
import re

import pyarrow as pa
import pyarrow.compute as pc

from ..canonical import canonical_json, digest, semantic_id
from ..candidates.attributes import _SENTINEL, genuine_label, text_enum_basis
from ..candidates.measures import numeric_marker
from ..candidates.domains import (Predicate, boolean_law, calendar_law, calendar_reference,
                                  calendar_source, codebook_law, constrained, declared,
                                  documented, intersect, quantity)
from ..ir import Atom, Completeness, Evidence, EvidenceState, FieldRef, SourceRef, View
from ..v16_flags import enabled
from .indexes import ColumnarIndex, qi


def _lexical_in(ref,values):
    literals = ",".join("'"+v.replace("'","''")+"'" for v in values)
    return f"CAST({ref} AS VARCHAR) IN ({literals})"


def enum_probes(values):
    outside = max(map(str,values),key=len)+"!"
    negatives = (outside,)
    if {"0","1"}.issubset(values) and "2" not in values:
        negatives += ("2",)
    return str(values[0]),negatives


def lower(rules, ref="value", *, preflight=False, missing=()):
    """Check exact conversion on input. Never publish a storage precision as a format law."""
    text = f"CAST({ref} AS VARCHAR)"
    if rules[0].op=="boolean":
        return f"lower({text}) IN ('true','false')"
    if rules[0].op=="digits":
        return f"regexp_full_match({text}, '[0-9]{{{rules[0].arg}}}')"
    if rules[0].op in ("date","iso_date"):
        valid = f"TRY_CAST({text} AS DATE) IS NOT NULL"
        if rules[0].op=="iso_date":
            return f"regexp_full_match({text}, '[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}') AND {valid}"
        return valid
    num = f"TRY_CAST({text} AS DECIMAL(38,12))"
    terms = [f"{num} IS NOT NULL"]
    if preflight:
        terms.append(f"regexp_full_match(trim({text}), '[+-]?[0-9]{{1,26}}([.][0-9]{{1,12}})?')")
    for p in rules:
        if p.op=="in":
            terms.append(f"{num} IN ({p.arg})")
        elif p.op=="step":
            terms.append(f"{num} % {p.arg} = 0")
        else:
            terms.append(f"{num} {p.op} {p.arg}")
    sql = " AND ".join(terms)
    if missing:
        # Only the exact spellings certified by the field decoder are outside
        # the numeric domain. No normalisation or numeric sentinel expansion.
        if (not enabled("mb") or len(rules)!=1 or rules[0].op!="in"
                or not all(re.fullmatch(_SENTINEL,v) or numeric_marker(v) for v in missing)):
            raise ValueError("invalid codebook missing values")
        sql = f"{_lexical_in(ref,missing)} OR ({sql})"
    return sql


def counterexample(p, missing=()):
    """One non-null separating input per primitive, including strict boundaries."""
    if p.op=="digits":
        return "0"*int(p.arg)+"x"
    if p.op=="boolean":
        return "2"
    if p.op in ("date","iso_date"):
        return "2023-02-29"
    if p.op=="in":
        entries = set(map(Decimal,p.arg.split(",")))
        return next(str(x) for x in range(len(entries)+len(missing)+1)
                    if x not in entries and str(x) not in missing)
    with localcontext() as ctx:
        ctx.prec = 38
        n = Decimal(p.arg)
        bad = {"<":n,">":n,"<=":n+1,">=":n-1,"=":n+1,"<>":n,"step":n/2}[p.op]
        return format(bad,"f")


def separates(con, sql, positive, negatives):
    # The domain grammar always starts from a lexical value. Binding an
    # integer probe through the physical type would round a fractional input.
    if positive is None or not negatives or None in negatives:
        return False
    values = [positive,*negatives]
    rows = con.execute(f"SELECT ({sql}) FROM unnest(?::VARCHAR[]) AS probes(value)",[values]).fetchall()
    return rows==[(True,)]+[(False,)]*len(negatives)


def member_support(rel, field, facts, index):
    """The folded scan must preserve the same physical meaning in every block."""
    if len(rel.members)==1:
        return []
    unit = facts.items.get("unit")
    if isinstance(unit,dict) or facts.conflict & {"unit","na_values","value_labels"}:
        return None
    column = index.data[field.name]
    missing = set(facts.confirmed_items().get("na_values",()))
    types, encodings, support = set(), set(), []
    start = 0
    for member in rel.members:
        i = field.ordinal
        if (member.source.completeness!=Completeness.COMPLETE or i>=len(member.headers)
                or member.headers[i].raw!=field.raw or member.headers[i].name!=field.name):
            return None
        if (member.types and i>=len(member.types)) or (member.units and i>=len(member.units)):
            return None
        if member.types and member.types[i]:
            types.add(member.types[i])
        if member.units and member.units[i] and member.units[i]!=unit:
            return None
        data = column.slice(start,member.rows)
        start += member.rows
        n = len(data)-data.null_count
        if not n or len(types)>1:
            return None
        if missing:
            raw = pc.cast(data,pa.string())
            hits = pc.filter(raw,pc.is_in(raw,value_set=pa.array(sorted(missing))))
            if len(hits)==n:
                return None
            if len(hits):
                encodings.add(frozenset(pc.unique(hits).to_pylist()))
        support.append([member.source.id,n])
    if start==len(column) and len(encodings)<=1:
        return support


def _book_proposal(field, facts, source, lookup=None):
    """The decoder, never the observed values alone, supplies the finite set."""
    labels = facts.items.get("value_labels",{})
    if (not facts.numeric or facts.formatted or not source.books or facts.conflict or source.conflict
            or any(len(v)>1 for f in (facts,source) for v in f.marker_meanings.values())):
        return
    missing = sorted(set(facts.domain).intersection(facts.confirmed_items().get("na_values",())))
    if set(facts.domain)-set(missing)!=labels.keys():
        return
    pairs = {k:v for book in source.books.values() for k,v in book.items()}
    if (any(pairs.get(k)!=v or source.items.get("value_labels",{}).get(k)!=v
            or not genuine_label(k,v) for k,v in labels.items())
            or len({v.strip().casefold() for v in labels.values()})<2):
        return
    if rule:=codebook_law(labels):
        origin = dict(kind="codebook",root=field.id,codes=rule.arg.split(","),decoder_hash=digest(labels),
                      sources=sorted(source.books),missing=missing)
        if lookup:
            origin["lookup"] = lookup
        yield rule,origin


def proposals(rel, field, facts, calendar=None):
    if rel.ddl and rel.context.schema and len(rel.view.evidence)==1:
        column = next((c for c,v in rel.ddl.bindings.items() if v==field.raw),None)
        if column:
            dtype = rel.ddl.columns[column]
            for rule,source in declared(column,rel.ddl.checks,dtype):
                yield rule,dict(kind="ddl",root=rel.context.schema,declaration=rel.view.evidence[0],
                                column=column,dtype=dtype,text=source)
    if len(rel.members)==1:
        for origin in facts.definitions:
            for rule in documented(origin["text"]):
                yield rule,origin
    if (constrained(rel,field.raw) or facts.formatted or facts.conflict
            or isinstance(facts.items.get("unit"),dict)):
        return
    if facts.items.get("value_labels"):
        yield from _book_proposal(field,facts,facts)
        return
    if facts.definitions or facts.confirmed_items().get("na_values"):
        return
    unit = facts.items.get("unit")
    if not unit and (rule:=boolean_law(field.raw,field.dtype,facts.domain)):
        yield rule,dict(kind="boolean",root=field.id,dtype=field.dtype,states=list(facts.domain))
        return
    if facts.numeric and not facts.codes:
        if not unit and calendar:
            yield from calendar.get(field.id,())
        for rule in quantity(field.raw,unit):
            yield rule,dict(kind="quantity",root=field.id,unit=unit)


def _scan(index,checks):
    """One full scan per bounded batch. Include every row of every physical block."""
    for batch in batched(checks.items(),32):
        fields = []
        for name,sql in batch:
            col = qi(name)
            fields.extend((f"count({col})",f"count(*) FILTER (WHERE {col} IS NOT NULL AND "
                           f"({sql}) IS NOT TRUE)",f"arg_min(CAST({col} AS VARCHAR),{qi(index.pos)})"))
        row, = index.con.execute(f"SELECT {','.join(fields)} FROM {qi(index.table)}").fetchall()
        for (name,_),(n,bad,positive) in zip(batch,batched(row,3),strict=True):
            yield name,n,bad,positive


def _replay(rel, index, candidates, conflicts, enums=None):
    pending, contracts = {}, {}
    checks = {name:_lexical_in(qi(name),rel.attributes[name].domain) for name in enums or ()}
    for name,pairs,members in candidates:
        try:
            rules = intersect(p for p,_ in pairs)
            origins = [next(o for p,o in pairs if p==rule) for rule in rules]
            missing = next((o["missing"] for o in origins if o["kind"]=="codebook"),())
            checks[name] = lower(rules,qi(name),preflight=True,missing=missing)
        except ValueError as exc:
            conflicts[name] = str(exc)
            continue
        pending[name] = rules,origins,members,missing
    for name,n,bad,positive in _scan(index,checks):
        if name in pending:
            rules,origins,members,missing = pending[name]
            sql = lower(rules,missing=missing)
            negatives = tuple(counterexample(p,missing) for p in rules)
            if missing:
                positive = next(o["codes"][0] for o in origins if o["kind"]=="codebook")
        else:
            values = rel.attributes[name].domain
            sql = _lexical_in("value",values)
            positive,negatives = enum_probes(values)
        if not n or bad or not separates(index.con,sql,positive,negatives):
            conflicts[name] = dict(support=n,violations=bad)
            continue
        if name not in pending:
            continue
        contracts[name] = dict(
            field=rel.fields[name].id, predicates=[(p.op,p.arg) for p in rules],
            origins=origins,support=n,positive=positive)
        if members:
            contracts[name]["members"] = members
    return contracts


def certify(rel):
    """A failed conjunction is never partially published."""
    if not enabled("mb") or rel.context.completeness!=Completeness.COMPLETE or not rel.members:
        return
    rows = list(certify_rows(rel))
    conflicts = {}
    calendar = calendar_evidence(rel)
    pending, enums = [], {}
    for name,facts in rel.attributes.items():
        field = rel.fields[name]
        pairs = list(proposals(rel,field,facts,calendar))
        if not pairs:
            if not facts.domain or not (basis:=text_enum_basis(rel,field,facts)):
                continue
        members = member_support(rel,field,facts,rel.index)
        if members is None:
            continue
        if not pairs:
            enums[name] = basis
        else:
            pending.append((name,pairs,members))
    contracts = _replay(rel,rel.index,pending,conflicts,enums)
    # Commit after the last check, including the last batch of a wide table.
    for name,facts in rel.attributes.items():
        facts.contract = contracts.get(name)
        if name in enums and name not in conflicts:
            facts.add("enum",list(facts.domain))
            facts.enum_basis = enums[name]
    for key,value in (("row_domains",rows),("domain_conflicts",conflicts)):
        if value:
            rel.diagnostics[key] = value
        else:
            rel.diagnostics.pop(key,None)


def certify_lookups(rel, selected, outgoing, relations, objects):
    """Only a selected, complete, single-valued lookup can ground a referencing field."""
    if not enabled("mb") or rel.context.completeness!=Completeness.COMPLETE:
        return
    def complete(r,name):
        anchors = selected[r.id][name].decoder_anchors(r.fields[name].id)
        return r.context.at_anchors(objects,anchors).completeness==Completeness.COMPLETE
    linked = selected[rel.id]
    candidates = {}
    for j in outgoing:
        if len(j.pairs)!=1:
            continue
        x,y = j.pairs[0]
        facts = linked[x]
        if facts is rel.attributes[x]:
            continue
        # A selected decoder can contradict an earlier local interpretation.
        if facts.contract and any(o["kind"] not in {"ddl","document"} for o in facts.contract["origins"]):
            facts.contract = None
        rhs = relations[j.right]
        if (j.kind!="STRICT_FK" or not j.target_unique or j.fanout or not (j.declared or j.alignment)
                or facts.contract or facts.definitions or "value_labels" not in facts.items
                or not complete(rel,x) or not complete(rhs,y) or constrained(rel,rel.fields[x].raw)):
            continue
        ind = next((e for e in j.evidence if e.test=="IND" and e.state==EvidenceState.VERIFIED_INSTANCE),None)
        if ind:
            lookup = dict(field=rhs.fields[y].id,inclusion=ind.id)
            pairs = list(_book_proposal(rel.fields[x],facts,selected[rhs.id][y],lookup))
            if pairs:
                candidates[x] = pairs
    if not candidates:
        return
    # Link selection happens after the discovery indexes have closed. Read only
    # the selected columns, preserving occurrence order and all physical blocks.
    tables = [m.scan(list(candidates)) for m in rel.members]
    with ColumnarIndex(pa.concat_tables(tables,promote_options="permissive")) as index:
        pending = [(x,pairs,members) for x,pairs in candidates.items()
                   if (members:=member_support(rel,rel.fields[x],linked[x],index)) is not None]
        for name,plan in _replay(rel,index,pending,{}).items():
            linked[name].contract = plan


class DomainBindings:
    """Index selected witnesses once, including all rival calendar headings."""
    def __init__(self,index):
        self.fields = defaultdict(list)
        self.decoders = {}
        self.replays = {}
        self.links = set()
        for obj in index.values():
            if isinstance(obj,FieldRef):
                self.fields[obj.owner].append(obj)
            elif isinstance(obj,View) and obj.kind=="entity":
                for key in obj.evidence:
                    ev = index[key]
                    if ev.test not in {"FIELD_DECODER","DOMAIN_REPLAY"}:
                        continue
                    claim = json.loads(ev.claim)
                    _bound(isinstance(claim,dict) and isinstance(claim.get("field"),str))
                    fid = claim["field"]
                    _bound(isinstance(index.get(fid),FieldRef) and ev.root==index[fid].owner
                           and ev.root in obj.sources and fid in ev.anchors)
                    if ev.test=="FIELD_DECODER":
                        _bound(fid not in self.decoders)
                        self.decoders[fid] = ev,claim
                    else:
                        _bound(isinstance(claim.get("atom"),str))
                        atom = index.get(claim["atom"])
                        _bound(isinstance(atom,Atom) and atom.id==claim["atom"] and atom.kind=="DOMAIN"
                               and atom.dtype=="BOOL" and atom.anchors==(fid,) and fid not in self.replays
                               and set(ev.anchors)=={fid,atom.id} and _verified(ev,ev.root))
                        self.replays[fid] = ev,atom
            elif isinstance(obj,View) and obj.kind=="relationship" and not obj.guard:
                self.links.update(obj.evidence)


def _bound(condition):
    if not condition:
        raise ValueError("unbound domain predicate")


def _verified(ev,root):
    return (isinstance(ev,Evidence) and ev.root==root and ev.state==EvidenceState.VERIFIED_INSTANCE
            and ev.completeness==Completeness.COMPLETE and semantic_id("Evidence",ev)==ev.id)


def _document(o,field,index,recovered):
    doc = index[o["root"]]
    _bound(len(json.loads(index[field.owner].locator)["blocks"])==1 and o["kind"]=="document"
           and isinstance(doc,SourceRef) and doc.sha256==o["source_sha256"] and o["field"]==field.id
           and o["start"]>=0 and o["end"]-o["start"]==len(o["text"])
           and sha256(o["text"].encode()).hexdigest()==o["sha256"])
    if recovered is not None:
        source = recovered[doc.path]
        if source.source.id!=doc.id or source.metadata["decoded"][o["start"]:o["end"]]!=o["text"]:
            raise ValueError("document span changed")


def _check_members(contract,field,index,recovered):
    owner = index[field.owner]
    _bound(isinstance(owner,SourceRef) and owner.completeness==Completeness.COMPLETE
           and semantic_id("SourceRef",owner)==owner.id)
    loc = json.loads(owner.locator)
    blocks = loc["blocks"]
    if len(blocks)==1:
        _bound(loc["operator"]=="SCAN" and "members" not in contract and contract["support"]<=blocks[0][3])
        return
    members = contract["members"]
    _bound(loc["operator"]=="FOLD_FAMILY" and len(blocks)==len(members)>1)
    for (key,n),(locator,_,_,rows) in zip(members,blocks,strict=True):
        source = index[key]
        _bound(isinstance(source,SourceRef) and source.path==locator[0] and source.kind==owner.kind
               and source.completeness==Completeness.COMPLETE and type(n) is int and 0<n<=rows
               and semantic_id("SourceRef",source)==key)
        if recovered is not None:
            physical = recovered[source.path]
            _bound(physical.source==source and physical.completeness==Completeness.COMPLETE
                   and any(t.locator==tuple(locator) and t.rows==rows and t.headers[field.ordinal].raw==field.raw
                           for t in physical.tables))
    _bound(sum(n for _,n in members)==contract["support"])


def _check_book(o,rule,field,index,bindings,recovered,support):
    from ..candidates.attributes import _numeric_definitions
    decoder,claim = bindings.decoders[field.id]
    labels = claim["decoded"]
    _bound(_verified(decoder,field.owner) and field.id in decoder.anchors and o["root"]==field.id
           and digest(labels)==o["decoder_hash"] and not claim["unresolved"] and sorted(claim["missing"])==o["missing"]
           and labels.keys()==set(o["codes"]) and rule==codebook_law(labels)
           and o["codes"]==rule.arg.split(",") and labels.keys().isdisjoint(o["missing"])
           and all(genuine_label(k,v) for k,v in labels.items())
           and len({v.strip().casefold() for v in labels.values()})>=2)
    if lookup:=o.get("lookup"):
        target = index[lookup["field"]]
        ind = index[lookup["inclusion"]]
        link = json.loads(ind.claim)
        _bound(isinstance(target,FieldRef) and semantic_id("FieldRef",target)==target.id==lookup["field"]
               and target.id in decoder.anchors
               and ind.id in bindings.links and ind.test=="IND" and _verified(ind,field.owner)
               and ind.support==(support,support) and link["columns"]==[[field.name,target.name]]
               and link["right"]==target.owner and not link.get("guard") and link["kind"]=="STRICT_FK"
               and link["target_unique"] and link["max_fanout"]==1 and not link["orphans"])
        field = target
        decoder,claim = bindings.decoders[field.id]
        _bound(_verified(decoder,field.owner) and all(claim["decoded"].get(k)==v for k,v in labels.items()))
    # A source can be a bound sibling or a verbatim field-local document
    # definition. Proposed model annotations are never dictionary witnesses.
    _bound(o["sources"] and set(o["sources"])<=set(decoder.anchors))
    documented_pairs = {}
    sibling = False
    for key in o["sources"]:
        source = index[key]
        if isinstance(source,FieldRef):
            from ..candidates.attributes import description_fields
            _bound(semantic_id("FieldRef",source)==source.id==key and source.owner==field.owner
                   and source in description_fields(field,bindings.fields[field.owner]))
            sibling = True
        else:
            spans = [d for d in claim["definitions"] if d["root"]==key]
            _bound(spans)
            for span in spans:
                _document(span,field,index,recovered)
                documented_pairs.update(_numeric_definitions(span["text"]))
    _bound(sibling or all(documented_pairs.get(k)==v for k,v in labels.items()))


def validated_rules(contract,field,index,recovered=None,*,bindings=None):
    """Bind a canonical plan to its complete physical scan and selected replay."""
    try:
        bindings = bindings or DomainBindings(index)
        rules = tuple(Predicate(*row) for row in contract["predicates"])
        n = contract["support"]
        _bound(isinstance(field,FieldRef) and contract["field"]==field.id and index[field.id]==field
               and semantic_id("FieldRef",field)==field.id and rules==intersect(rules)
               and type(n) is int and n>0 and isinstance(contract["positive"],str)
               and len(contract["origins"])==len(rules))
        _check_members(contract,field,index,recovered)
        for p,o in zip(rules,contract["origins"],strict=True):
            kind = o["kind"]
            if kind=="quantity":
                _bound(o["root"]==field.id and p in quantity(field.raw,o["unit"]))
            elif kind=="boolean":
                _bound(o["root"]==field.id and o["dtype"]==field.dtype and n>=2
                       and o["states"]==sorted(set(o["states"])) and p==boolean_law(field.raw,field.dtype,o["states"]))
            elif kind=="codebook":
                _check_book(o,p,field,index,bindings,recovered,n)
            elif kind=="calendar":
                date = index[o["reference"]]
                law = calendar_law(o["part"],o["convention"])
                _bound(isinstance(date,FieldRef) and semantic_id("FieldRef",date)==date.id==o["reference"]
                       and o["root"]==field.id and date.id!=field.id and date.owner==field.owner
                       and calendar_reference(field.raw,bindings.fields[field.owner])==(date,o["part"])
                       and o["order"] in _DATE_ORDERS and type(o["variety"]) is int and type(o["support"]) is int
                       and 2<=o["variety"]<=o["support"]==n and law and rules==intersect(law)
                       and all(origin==o for origin in contract["origins"]))
            elif kind=="ddl":
                ev = index[o["declaration"]]
                schema = json.loads(ev.claim)
                column = o["column"]
                _bound(column.casefold()==field.raw.casefold() and ev.test=="DDL"
                       and ev.state==EvidenceState.DECLARED and ev.root==o["root"]
                       and index[ev.root].kind=="sql" and schema["columns"].get(column)==o["dtype"]==field.dtype
                       and (p,o["text"]) in declared(column,schema["checks"],field.dtype))
            elif kind=="document":
                _document(o,field,index,recovered)
                _bound(p in documented(o["text"]))
            else:
                raise ValueError("unbound domain predicate")
        # Merely naming another valid order, convention or support is not a
        # replay. The selected evidence commits to every byte of the plan.
        ev,atom = bindings.replays[field.id]
        _bound(atom.value_json==canonical_json(contract) and semantic_id("Atom",atom)==atom.id and ev.support==(n,n))
        return rules
    except (KeyError,IndexError,AttributeError,TypeError) as exc:
        raise ValueError("unbound domain predicate") from exc


def certify_rows(rel):
    """Keep cross-column assertions native. Null operands lie outside their support."""
    from ..candidates.domains import row_checks
    for left,right,op,dtype,source in row_checks(rel):
        a,b = qi(left.name),qi(right.name)
        sql = f"TRY_CAST({a} AS {dtype}) {op} TRY_CAST({b} AS {dtype})"
        if dtype=="DECIMAL(38,12)":
            for c in (a,b):
                sql += f" AND regexp_full_match(trim(CAST({c} AS VARCHAR)), '[+-]?[0-9]{{1,26}}([.][0-9]{{1,12}})?')"
        (n,bad), = rel.index.con.execute(
            f"SELECT count(*),count(*) FILTER (WHERE ({sql}) IS NOT TRUE) FROM {qi(rel.index.table)} "
            f"WHERE {a} IS NOT NULL AND {b} IS NOT NULL").fetchall()
        if n and not bad:
            plan = dict(left=left.id,right=right.id,op=op,dtype=dtype,source=source,
                        schema=rel.context.schema,projection="native_only",support=n)
            yield plan


# These are private parse alternatives for grounding, not exported formats.
_DATE_ORDERS = {"ymd":"%Y-%m-%d","mdy":"%m-%d-%Y","dmy":"%d-%m-%Y"}
_WEEKDAYS = {"iso":"isodow(d)","sun_zero":"dayofweek(d)",
             "mon_zero":"isodow(d)-1","sun_one":"dayofweek(d)+1"}


def calendar_evidence(rel):
    """Bind an ordinal to one dated source with a unique, full-instance interpretation."""
    sources = [f for f in rel.fields.values() if calendar_source(f.raw)]
    groups = defaultdict(list)
    for field in rel.fields.values():
        if rel.attributes[field.name].numeric and (binding:=calendar_reference(field.raw,sources)):
            source,part = binding
            groups[source].append((field,part))
    result = {}
    for source,candidates in groups.items():
        if member_support(rel,source,rel.attributes[source.name],rel.index) is not None:
            result.update(_calendar_matches(rel,source,candidates))
    return result


def _calendar_matches(rel, source, candidates):
    table = qi(rel.index.table)
    date = qi(source.name)
    con = rel.index.con
    # Determine date order without consulting the proposed component. Reject
    # ambiguous local dates, invalid times and timezone-dependent conversions.
    text = f"trim(CAST({date} AS VARCHAR))"
    day = f"replace(regexp_extract({text}, '^[0-9/-]+'), '/', '-')"
    clock = r"([ T]([01][0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9]([.][0-9]+)?)?)?"
    dates = {}
    for order,fmt in _DATE_ORDERS.items():
        digits = [r"[0-9]{4}" if t=="y" else r"[0-9]{1,2}" for t in order]
        syntax = f"({'-'.join(digits)}|{'/'.join(digits)}){clock}"
        dates[order] = (f"CASE WHEN regexp_full_match({text}, '{syntax}') "
                        f"THEN TRY_STRPTIME({day}, '{fmt}') END")
    checks = ",".join(f"count({parsed})" for parsed in dates.values())
    (n,*valid), = con.execute(f"SELECT count({date}),{checks} FROM {table}").fetchall()
    options = [order for order,m in zip(dates,valid,strict=True) if m==n]
    if n<2 or len(options)!=1:
        return {}
    order, = options
    result = {}
    for field,part in candidates:
        col = qi(field.name)
        # Date expressions operate on an isolated pair of aliases. The
        # comparison cast is checked for exactness again by unary preflight.
        pairs = f"(SELECT {dates[order]} AS d,TRY_CAST({col} AS DECIMAL(38,12)) AS x FROM {table} WHERE {col} IS NOT NULL)"
        forms = _WEEKDAYS if part=="weekday" else {part:f"{part}(d)"}
        probes = ",".join(f"count(*) FILTER (WHERE (x = {sql}) IS NOT TRUE)" for sql in forms.values())
        (support,variety,*bad), = con.execute(f"SELECT count(*),count(DISTINCT x),{probes} FROM {pairs} AS pairs").fetchall()
        fits = [k for k,v in zip(forms,bad,strict=True) if not v]
        if variety<2 or len(fits)!=1:
            continue
        basis, = fits
        origin = dict(kind="calendar",root=field.id,reference=source.id,order=order,
                      part=part,convention=basis,support=support,variety=variety)
        result[field.id] = [(p,origin) for p in calendar_law(part,basis)]
    return result
