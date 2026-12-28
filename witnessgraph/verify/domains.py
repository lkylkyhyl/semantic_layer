"""Full-instance predicate replay. Source text never supplies SQL."""
from decimal import Decimal, localcontext
from hashlib import sha256
from itertools import batched
import json

from ..candidates.domains import Predicate, declared, documented, intersect, quantity
from ..ir import Completeness, EvidenceState, FieldRef
from .indexes import qi


def lower(rules, ref="value", *, preflight=False):
    """Check exact conversion on input. Never publish a storage precision as a format law."""
    text = f"CAST({ref} AS VARCHAR)"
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
    return " AND ".join(terms)


def counterexample(p):
    """One non-null separating input per primitive, including strict boundaries."""
    if p.op=="digits":
        return "0"*int(p.arg)+"x"
    if p.op in ("date","iso_date"):
        return "2023-02-29"
    if p.op=="in":
        entries = set(map(Decimal,p.arg.split(",")))
        return next(str(x) for x in range(len(entries)+1) if x not in entries)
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


def proposals(rel, field, facts, calendar=None):
    if rel.ddl and rel.context.schema and len(rel.view.evidence)==1:
        column = next((c for c,v in rel.ddl.bindings.items() if v==field.raw),None)
        if column:
            dtype = rel.ddl.columns[column]
            for rule,source in declared(column,rel.ddl.checks,dtype):
                yield rule,dict(kind="ddl",root=rel.context.schema,declaration=rel.view.evidence[0],
                                column=column,dtype=dtype,text=source)
    for origin in facts.definitions:
        for rule in documented(origin["text"]):
            yield rule,origin
    if (facts.numeric and not facts.formatted and not facts.codes and not facts.items.get("value_labels")
            and "value_labels" not in facts.conflict and not facts.definitions
            and "unit" not in facts.conflict and not facts.confirmed_items().get("na_values")):
        unit = facts.items.get("unit")
        if not unit and calendar:
            yield from calendar.get(field.id,())
        for rule in quantity(field.raw,unit):
            yield rule,dict(kind="quantity",root=field.id,unit=unit)


def certify(rel):
    """Share a column scan across bounded batches. A failed conjunction is never partially published."""
    if rel.context.completeness!=Completeness.COMPLETE or len(rel.members)!=1:
        return
    rows = list(certify_rows(rel))
    conflicts, contracts = {}, {}
    calendar = calendar_evidence(rel)
    pending = []
    for name,facts in rel.attributes.items():
        field = rel.fields[name]
        pairs = list(proposals(rel,field,facts,calendar))
        if not pairs:
            continue
        try:
            rules = intersect(p for p,_ in pairs)
        except ValueError as exc:
            conflicts[name] = str(exc)
            continue
        origins = [next(o for p,o in pairs if p==rule) for rule in rules]
        pending.append((name,rules,origins))
    for batch in batched(pending,32):
        fields = []
        for name,rules,_ in batch:
            col = qi(name)
            fields.extend((f"count({col})",f"count(*) FILTER (WHERE {col} IS NOT NULL AND "
                           f"({lower(rules,col,preflight=True)}) IS NOT TRUE)",
                           f"arg_min(CAST({col} AS VARCHAR),{qi(rel.index.pos)})"))
        con = rel.index.con
        row, = con.execute(f"SELECT {','.join(fields)} FROM {qi(rel.index.table)}").fetchall()
        for (name,rules,origins),(n,bad,positive) in zip(batch,batched(row,3),strict=True):
            negatives = tuple(map(counterexample,rules))
            if not n or bad or not separates(con,lower(rules),positive,negatives):
                conflicts[name] = dict(support=n,violations=bad)
                continue
            contracts[name] = dict(
                field=rel.fields[name].id, predicates=[(p.op,p.arg) for p in rules],
                origins=origins,support=n,positive=positive)
    # Commit after the last check, including the last batch of a wide table.
    for name,facts in rel.attributes.items():
        facts.contract = contracts.get(name)
    for key,value in (("row_domains",rows),("domain_conflicts",conflicts)):
        if value:
            rel.diagnostics[key] = value
        else:
            rel.diagnostics.pop(key,None)


def validated_rules(contract,field,index,recovered=None):
    """Reject tampered plans even if their SQL would happen to pass on this sample."""
    rules = tuple(Predicate(*row) for row in contract["predicates"])
    if (contract["field"]!=field.id or rules!=intersect(rules) or contract["support"]<=0
            or index[field.owner].completeness!=Completeness.COMPLETE
            or not isinstance(contract["positive"],str)):
        raise ValueError("invalid domain contract")
    for p,o in zip(rules,contract["origins"],strict=True):
        if o["kind"]=="quantity":
            if o["root"]==field.id and p in quantity(field.raw,o["unit"]):
                continue
        elif o["kind"]=="calendar":
            from ..candidates.domains import calendar_part, calendar_source, calendar_law
            date = index[o["reference"]]
            if (isinstance(date,FieldRef) and o["root"]==field.id and date.id!=field.id and date.owner==field.owner
                    and calendar_source(date.raw) and o["order"] in _DATE_ORDERS
                    and 2<=o["variety"]<=o["support"]==contract["support"]
                    and o["part"]==calendar_part(field.raw) and p in calendar_law(o["part"],o["convention"])):
                continue
        elif o["kind"]=="ddl" and o["column"].casefold()==field.raw.casefold():
            ev = index[o["declaration"]]
            schema = json.loads(ev.claim)
            column = o["column"]
            if (ev.test=="DDL" and ev.state==EvidenceState.DECLARED and ev.root==o["root"]
                    and index[ev.root].kind=="sql" and schema["columns"].get(column)==o["dtype"]==field.dtype
                    and (p,o["text"]) in declared(column,schema["checks"],field.dtype)):
                continue
        elif o["kind"]=="document" and index[o["root"]].sha256==o["source_sha256"]:
            if recovered is not None:
                source = recovered[index[o["root"]].path]
                if (source.source.id!=o["root"] or
                        source.metadata["decoded"][o["start"]:o["end"]]!=o["text"]):
                    raise ValueError("document span changed")
            if (o["field"]==field.id and o["start"]>=0 and o["end"]-o["start"]==len(o["text"])
                    and sha256(o["text"].encode()).hexdigest()==o["sha256"] and p in documented(o["text"])):
                continue
        raise ValueError("unbound domain predicate")
    return rules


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
    from ..candidates.domains import calendar_part, calendar_source, calendar_law
    sources = [f for f in rel.fields.values() if calendar_source(f.raw)]
    candidates = [(f,part) for f in rel.fields.values()
                  if (part:=calendar_part(f.raw)) and rel.attributes[f.name].numeric]
    if len(sources)!=1 or not candidates:
        return {}
    source, = sources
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
