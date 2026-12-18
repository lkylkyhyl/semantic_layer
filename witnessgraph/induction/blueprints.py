"""Source-grounded instructions for transformations outside the expression grammar."""
from calendar import isleap
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re

import pyarrow.compute as pc

from ..canonical import digest
from ..runtime.typecheck import family
from .sections import collection, example_only, metadata
from .tasks import words

_NUMBER = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)\s*[kKmMbB%]?"
_INTERVAL = re.compile(rf"\s*(?:(?:[<>]=?|[≤≥])\s*{_NUMBER}|[\[(]?\s*{_NUMBER}\s*"
                       rf"(?:[-–—,]|\.\.|to)\s*{_NUMBER}\s*[\])]?)\s*",re.I)
_SCALE = {"k":1000, "m":1000000, "b":1000000000, "%":"1/100"}
_EQUATION = re.compile(r"\b([a-zA-Z_]\w*\s*=(?!=)\s*[\w .()+*/-]+)")
_PERIOD = re.compile(r"\b(?:monthly|months?|calendar|annual|periods?|per day|daily)\b",re.I)
_RATIO = re.compile(r"\b(?:ratio|proportion|share of|fraction of)\b",re.I)


def interval_encoding(values):
    """Distinguish literal categories from numeric bands in a mixed domain."""
    labels = sorted({str(v).strip() for v in values if v is not None})
    bands = [v for v in labels if _INTERVAL.fullmatch(v)]
    if not bands:
        return None
    scales = {s:n for s,n in _SCALE.items() if any(s in v.casefold() for v in bands)}
    literal = sorted(set(labels)-set(bands))
    ambiguous = any(not re.match(r"^[\[<>(≤≥]",v) for v in bands)
    return dict(kind="percentage" if "%" in scales else "numeric", scale=scales,
                bands=bands, literals=literal, boundary="UNRESOLVED" if ambiguous else "AS_WRITTEN")


def calendar_encoding(years, ordinals):
    """Validate a year/ordinal pair over the full physical domain."""
    distinct = set()
    for y,d in zip(years,ordinals,strict=True):
        if y is None or d is None:
            continue
        try:
            y,d = Decimal(str(y)),Decimal(str(d))
            if not (y.is_finite() and d.is_finite() and 1<=y<=9999 and 1<=d<=366
                    and y==int(y) and d==int(d) and (d<=365 or isleap(int(y)))):
                return False
        except (InvalidOperation,ValueError):
            return False
        distinct.add((y,d))
    return bool(distinct)


def _desc(docs,f):
    return words(" ".join([f.name,*(c.text for c,ev in docs.by_field[f.id]
                                    if docs.primary.get(ev.id)==f)]))


def _calendar(docs,rel,read):
    years,ordinals = [],[]
    for f in rel.fields.values():
        desc = _desc(docs,f)
        if re.search(r"\b(?:day (?:of (?:the )?)?year|ordinal day|day ordinal|doy)\b",desc):
            ordinals.append(f)
        elif re.search(r"\byear\b",desc):
            years.append(f)
    matches = [(y,d) for y in years for d in ordinals if
               calendar_encoding(read(rel,y).to_pylist(),read(rel,d).to_pylist())]
    return matches[0] if len(matches)==1 else None


def _terms(text):
    return {t for t in words(text).split() if len(t)>3} - {
        "rule","ratio","total","volume","value","values","monthly","when","that","this","type"}


def _related(text,terms):
    return any(a.startswith(b) or b.startswith(a) for a in _terms(text) for b in terms)


def _ref(c):
    return f"{c.relative_path}:{c.line_start}"


@dataclass(frozen=True)
class Blueprint:
    key: str
    owner: object
    fields: tuple
    citations: tuple
    filters: tuple
    body: dict


def blueprints(docs,read):
    """Construct one plan per cited calculation scope, never from a question."""
    for key,section in docs.sections.items():
        if len(section.subjects)!=1:
            continue
        owner = docs.relations[section.subjects[0]]
        clauses = [(c,e) for c,e in section.entries if not metadata(c) and not example_only(c)]
        equations = [(c,e,m[1].rstrip(". ")) for c,e in clauses if (m:=_EQUATION.search(c.text))]
        periods = [(c,e) for c,e in clauses if _PERIOD.search(c.text)]
        ratios = [(c,e) for c,e in clauses if _RATIO.search(c.text)]
        if not (equations or periods or ratios):
            continue
        defined = {f.id for f in section.definitions.values()}
        filters = tuple(f for f in owner.fields.values() if docs.filters.get(f.id)==key)
        used = {f.id:f for f in filters}
        intervals = {}
        for f in owner.fields.values():
            if f.id not in defined and f not in filters:
                continue
            if family(docs.logical[f.id][0])=="STRING":
                encoding = interval_encoding(pc.unique(read(owner,f)).to_pylist())
                if encoding:
                    intervals[f.name] = encoding
                    used[f.id] = f
        related = {owner.context.root:owner}
        for f in filters:
            peers = [(r,p) for r,p in docs.by_name[words(f.name)] if p.owner!=f.owner and not collection(p)]
            if len(peers)==1:
                rel,peer = peers[0]
                related[peer.owner] = rel
                used[peer.id] = peer
        calendars = [(r,cal) for r in related.values() if periods and (cal:=_calendar(docs,r,read))]
        if not intervals and not calendars:
            continue
        if not (filters or equations or ratios):
            continue
        anchors = {ev.id:(c,ev) for c,ev in [*periods,*ratios,*[pair[:2] for pair in equations]]}
        # A separate definition can settle the direction of a ratio described
        # elsewhere as simply "between" two quantities.
        terms = set().union(*(_terms(c.text) for c,e in ratios))
        definitions = [(c,e) for c,e in docs.clauses if _RATIO.search(c.text) and not example_only(c)
                       and re.search(r"\b(?:over|divided by|denominator)\b",c.text,re.I) and _related(c.text,terms)]
        for c,e in definitions:
            anchors[e.id] = c,e
        for _,_,formula in equations:
            for name in re.findall(r"\b[A-Za-z_]\w*\b",formula):
                for r,f in docs.by_name.get(words(name),()):
                    if f.owner==owner.context.root:
                        used[f.id] = f
        steps, calendar, grain, units, operands = [],{},[],{},{}
        if len(calendars)==1:
            fact,(year,ordinal) = calendars[0]
            used.update({year.id:year,ordinal.id:ordinal})
            path = fact.members[0].source.path
            calendar = dict(source=path,year=year.name,ordinal=ordinal.name,encoding="year + one-based day of year")
            steps.append(dict(grain="source row",action=f"Calendar month from Jan 1 of "
                              f"{year.name} + ({ordinal.name} - 1) days."))
            measures,flags = [],[]
            for f in fact.fields.values():
                if f in (year,ordinal):
                    continue
                desc = _desc(docs,f)
                dtype = family(docs.logical[f.id][0])
                if dtype=="NUMERIC" and re.search(r"\b(?:amount|quantity|volume|value|measure|units)\b",desc):
                    measures.append(f)
                if dtype=="BOOL" and _related(desc,terms):
                    flags.append(f)
                if (words(f.name) in words(section.text).split() and dtype=="STRING" and
                        any(p.owner in related and p.owner!=owner.context.root and p.owner!=f.owner
                            for _,p in docs.by_name[words(f.name)])):
                    grain.append(f.name)
                    for _,p in docs.by_name[words(f.name)]:
                        if p.owner in related:
                            used[p.id]=p
            grain.append("calendar month")
            action = "Aggregate at source grain before rule joins to avoid fanout."
            if len(measures)==1:
                m = measures[0]
                used[m.id] = m
                action += f" SUM({m.name})"
                for _,_,formula in equations:
                    for name in re.findall(r"\b[A-Za-z_]\w*\b",formula.partition("=")[2]):
                        if words(name) not in docs.by_name and re.search(
                                r"\b(?:amount|quantity|volume|value|measure|units)\b",words(name)):
                            operands[name] = dict(candidate=f"{path}.{m.name}",requires="confirm units")
                if len(flags)==1 and len(definitions)==1:
                    flag = flags[0]
                    used[flag.id] = flag
                    numerator = re.split(r"\b(?:over|divided by)\b",definitions[0][0].text,flags=re.I)[0]
                    if _related(_desc(docs,flag),_terms(numerator)):
                        action += f" and SUM({m.name}) FILTER (WHERE {flag.name}) / SUM({m.name})"
            steps.append(dict(grain=grain,action=action))
        elif periods:
            steps.append(dict(grain="source period",action="Aggregate before rule expansion. Confirm the calendar and keys."))
        if intervals:
            steps.append(dict(grain="rule field",action="Parse bands, keep literals, verify open/closed bounds."))
        if filters:
            steps.append(dict(grain="source row × rule",action="AND filters. Keep row and rule IDs."))
        for c,e,formula in equations:
            steps.append(dict(grain="matched pair",action=formula,cite=_ref(c)))
        if filters:
            steps.append(dict(grain="output",action="Sum matches only if explicitly additive."))
        sources = defaultdict(list)
        for f in used.values():
            sources[docs.objects[f.owner].path].append(f.name)
            if unit:=docs.logical[f.id][1]:
                units[f.name]=unit
            for c,e in docs.by_field[f.id]:
                if e.id in section.definitions or docs.primary.get(e.id)==f or re.search(r"\bnull\b",c.text,re.I):
                    anchors[e.id] = c,e
                    if match:=re.search(r"\b(?:specified|expressed|given|denominated|amount|quantity) in (?!this\b|the\b)"
                                        r"([A-Za-z]+)\b",c.text,re.I):
                        units[f.name] = match[1]
        for c,e in clauses:
            if re.search(r"\b(?:same (?:currency|units?)|conversion factor)\b",c.text,re.I):
                anchors[e.id] = c,e
        citations = tuple(sorted(anchors.values(),key=lambda pair:(pair[0].relative_path,pair[0].char_start)))
        heading = equations[0][2].partition("=")[0].strip() if equations else (key[1] or (owner.name,))[-1]
        body = dict(name=heading,source_columns={k:sorted(v) for k,v in sources.items()},
                    computation_steps=steps,calendar=calendar,intervals=intervals,units=units,operands=operands,
                    citations=list(dict.fromkeys(_ref(c) for c,_ in citations)),
                    ratio_definitions=[dict(cite=_ref(c),text=c.text) for c,e in definitions],
                    requires=["transformation replay","boundary and grain checks"])
        yield Blueprint("plan:"+digest(key),owner,tuple(used.values()),citations,filters,body)
