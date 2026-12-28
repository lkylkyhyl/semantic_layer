"""Column-local, full-domain witnesses for units, missing tokens and codebooks."""
from collections import defaultdict
from dataclasses import dataclass, field, replace
import re

import pyarrow as pa
import pyarrow.compute as pc

from ..ir import Completeness
from .hierarchy import temporal_values
from .keys import identifier, tokens
from .measures import CATEGORY_TERMS, SUSPECT_NUMBER, numeric_marker
from .topology import _declared_domain, missing_strings, missing_token, numeric_strings

# An empty CSV cell is part of the physical encoding. Only explicit nonempty
# lexemes can be a semantic sentinel. Keep the actual spelling for publication.
_SENTINEL = r"(?i)^\s*(?:\?|n/?a|null|none|nan|unknown|not available|not applicable)\s*$"
_MISSING = r"(?:missing(?: values?| data)?|not (?:available|applicable|reported)|no data|n/?a|null)(?: code| sentinel)?"
_CURRENCY = set("usd eur gbp aud cad nzd chf jpy cny rmb inr krw hkd sgd zar brl mxn sek nok dkk pln try rub".split())
_UNITS = set("""
    kg g mg ug μg µg lb lbs oz tonne tonnes ton tons
    m mm cm km mi ft in yd miles metres meters kilometers metres m2 m3 km2 km3 m² m³ km² km³
    l ml dl gal liter liters litre litres gallons
    ms us ns sec min h hr hrs seconds minutes hours days weeks months years
    hz khz mhz ghz bytes kb mb gb tb mbps gbps
    deg degrees °c °f k °celsius pa kpa mpa bar psi mmhg w kw mw kwh mwh wh j kj kcal
    km/h m/s mph rpm bpm db mol ppm ppb mg/l g/l kg/m2 percent pct percentage bps
    dollars euros yen pounds cents % $ € £ ¥ ₹
""".split()) | _CURRENCY
_ALIASES = {"kilograms":"kg","kilogram":"kg","grams":"g","gram":"g","kilometres":"km",
            "kilometers":"km","meters":"m","metres":"m","miles":"mi","milliseconds":"ms",
            "seconds":"sec","second":"sec","minutes":"min","hours":"h","hrs":"h",
            "percent":"%","percentage":"%","pct":"%","dollars":"usd","euros":"eur","rmb":"cny"}
_CURRENCY_SIGNS = {"$":"usd","€":"eur","£":"gbp","₹":"inr"}
_AMOUNT = {"amount","price","cost","sales","revenue","fee","charge","payment","expense","tax",
           "balance","income","profit","wage","salary","total","spend","value","amt"}
_DESCR = {"name","label","description","desc","meaning","caption","title","text"}
_PLACEHOLDER = {"unknown","unspecified","undefined","n/a","na","none","null","other","missing","tbd",
                "not available","placeholder","not applicable"}
_NUM = r"[+-]?(?:(?:\d+|[1-9]\d{0,2}(?:,\d{3})+)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_VALUE = re.compile(rf"\s*([^\d\s.,+\-]{{1,12}})?\s*{_NUM}\s*([^\d\s.,+\-][^\s]{{0,13}})?\s*$")
_MAX_CODES = 96


@dataclass(slots=True)
class FieldFacts:
    items: dict = field(default_factory=dict)
    codes: tuple = ()
    domain: tuple = ()
    suspect_missing: tuple = ()
    marker_meanings: dict = field(default_factory=dict)
    anchors: dict = field(default_factory=dict)
    numeric: bool = False
    formatted: bool = False
    temporal: bool = False
    conflict: set = field(default_factory=set)

    def confirmed_items(self):
        """A code's spelling is never evidence that the code means missing."""
        items = self.items.copy()
        missing = {x for x in items.pop("na_values",()) if not numeric_marker(x)}
        missing.update(x for x in self.suspect_missing
                       if self.marker_meanings.get(numeric_marker(x))=={True})
        if missing:
            items["na_values"] = sorted(missing)
        return distinct_items(items)

    def define_marker(self, code, meaning, source):
        """Conflicting independent definitions veto just the affected token."""
        marker = numeric_marker(code)
        if marker and any(numeric_marker(x)==marker for x in self.suspect_missing):
            missing = bool(re.fullmatch(_MISSING,meaning.strip(),re.I))
            self.marker_meanings.setdefault(marker,set()).add(missing)
            if missing:
                self.anchors["na_values"] = tuple(dict.fromkeys((*self.anchors.get("na_values",()),source)))

    def add(self, kind, value, *anchors):
        if kind in self.conflict:
            return
        if kind in self.items and self.items[kind]!=value:
            self.items.pop(kind)
            self.anchors.pop(kind,None)
            self.conflict.add(kind)
            return
        self.items[kind] = value
        self.anchors[kind] = tuple(dict.fromkeys((*self.anchors.get(kind,()),*anchors)))


def canonical_unit(s):
    word = s.strip().casefold()
    return _ALIASES.get(word,word)


def _unit(s):
    s = s.strip().casefold()
    if "/" in s and all(re.sub(r"\^?[23]$","",p) in _UNITS for p in s.split("/")):
        return s
    return canonical_unit(s) if s in _UNITS or s in _ALIASES else None


def header_unit(raw):
    """Distinguish unit symbols from arbitrary parenthetical qualifiers."""
    raw = raw.strip()
    if m := re.search(r"[([]\s*([^()\[\]]{1,24}?)\s*[])]\s*$",raw):
        return _unit(m[1])
    if m := re.search(r"[%$€£¥₹]",raw):
        return m[0]
    tail = re.split(r"[\s_.-]+",raw)[-1]
    if tail==raw and len(parts:=tokens(raw))>1:
        tail = parts[-1]
    if tail!=raw and (len(tail)>1 or "_" in raw or tail.isupper()) and tail.casefold()!="in":
        if found := _unit(tail):
            return found
    head_parts = [p.casefold() for p in re.split(r"[\s_.-]+",raw) if p]
    if len(head_parts) == 1:
        head_parts = list(tokens(raw))
    if len(head_parts) >= 2 and head_parts[0] in _CURRENCY and head_parts[-1] in _AMOUNT:
        return canonical_unit(head_parts[0])
    return None


def unit_field(name):
    """Numbered role IDs and code columns can look like prefixed quantities."""
    return not identifier(name) and not any(
        re.fullmatch(r"(?:id|key|ref|uuid|uid|identifier|code|sku|isbn|zip|postal|rank)\d*",w)
        for w in tokens(name))


def _value_unit(data):
    """Use a cheap counterexample probe before testing all observed cells."""
    sample = data.slice(0,32).to_pylist()
    first = next((str(v).strip() for v in sample if not missing_token(v)),None)
    if first is None and len(data)>len(sample):
        i = pc.index(missing_strings(data),False).as_py()
        if i>=0:
            first = data[i].as_py().strip()
    if not first or not (m:=_VALUE.fullmatch(first)) or bool(m[1])==bool(m[2]):
        return None
    token = m[1] or m[2]
    if not (unit:=_unit(token)):
        return None
    if m[1] and unit not in _CURRENCY and unit not in _CURRENCY_SIGNS and unit not in {"¥","%"}:
        # Physical symbols normally follow a magnitude. An initial letter
        # followed by a number is also the common shape of a catalog code.
        return None
    symbol = re.escape(token)
    pattern = symbol+r"\s*"+_NUM if m[1] else _NUM+r"\s*"+symbol
    same = pc.match_substring_regex(data,r"(?i)^\s*"+pattern+r"\s*$")
    return unit if pc.all(pc.or_(same,missing_strings(data))).as_py() else None


def genuine_label(code, text):
    if not isinstance(text,str) or not (2<=len(text.strip())<=120):
        return False
    s = text.strip().casefold()
    if (s in _PLACEHOLDER or re.fullmatch(_MISSING,s) or not any(c.isalpha() for c in s)
            or any(ord(c)<32 for c in text)):
        return False
    key = re.sub(r"[\W_]+","",str(code).casefold())
    if not key or re.sub(r"[\W_]+","",s)==key:
        return False
    return not re.fullmatch(r"(?:(?:value|code|type|label|level|category|class|option|group)[ _:#-]*)+"+
                            re.escape(key),s)


def _small_domain(data, stats):
    if not len(data) or stats.get("ndv",0)>_MAX_CODES+8 or pa.types.is_nested(data.type):
        return ()
    values = pc.unique(pc.drop_null(data))
    if len(values)>_MAX_CODES+8:
        return ()
    return tuple(sorted(str(v) for v in values.to_pylist()))


def _domain_code(name, domain):
    if not domain or not 2<=len(domain)<=_MAX_CODES:
        return False
    terms = set(tokens(name))
    if terms & {"id","uuid","key","zip","postal","year","rank","index","number"}:
        return False
    if not all(re.fullmatch(r"[\w.+-]{1,10}",x) for x in domain):
        return False
    if terms & CATEGORY_TERMS:
        return True
    return (len(domain)<=16 and max(map(len,domain))<=3 and
            (any(x.isalpha() for x in domain) or bool(terms & {"is","has","can","enabled","active"})))


def _lookup_domains(name, facts):
    # Short codes can coincide with a sentinel spelling. Give an actual
    # lookup the opportunity to explain the whole domain before filtering.
    full = tuple(c for c in facts.domain if c.strip())
    if full!=facts.codes and (_domain_code(name,full) or
            facts.numeric and 2<=len(full)<=_MAX_CODES and all(re.fullmatch(r"[+-]?\d+",x) for x in full)):
        yield full
    if facts.codes:
        yield facts.codes


def distinct_items(items):
    """An explicit decoding and a missing-value assertion are mutually exclusive."""
    result = items.copy()
    if "value_labels" in items and "na_values" in items:
        left = [x for x in items["na_values"] if x not in items["value_labels"]]
        if left:
            result["na_values"] = left
        else:
            del result["na_values"]
    return result


def _declared(rel, f, facts):
    if not rel.ddl:
        return
    col = next((k for k,v in rel.ddl.bindings.items() if v==f.raw), f.name)
    if (vals:=_declared_domain(rel,f.name)) and len(vals)<=32:
        facts.add("enum",list(vals))
    for expr in rel.ddl.checks:
        match = re.fullmatch(r'\s*"?'+re.escape(col)+r'"?\s*(>=|<=|<>|=|<|>)\s*(-?\d+(?:\.\d+)?)\s*',expr,re.I)
        if match:
            facts.add("compare",list(match.groups()))


def _observe(rel, f, data, missing):
    facts = FieldFacts(temporal=temporal_values(f.name,data))
    _declared(rel,f,facts)
    text = pa.types.is_string(data.type) or pa.types.is_large_string(data.type)
    number = pa.types.is_integer(data.type) or pa.types.is_floating(data.type) or pa.types.is_decimal(data.type)
    if not (text or number or pa.types.is_boolean(data.type)) or not len(data):
        return facts
    profile = rel.profiles.get(f.name,{})
    domain = _small_domain(data,profile)
    if all(len(v)<=40 for v in domain):
        facts.domain = domain
    if text:
        empty = missing_strings(data)
        if missing is not None and pc.any(empty).as_py():
            missing[f.name] = empty
        hits = pc.match_substring_regex(data,_SENTINEL)
        if pc.any(hits).as_py():
            facts.add("na_values",sorted(pc.unique(pc.filter(data,hits)).to_pylist()))
        suspects = pc.match_substring_regex(data,r"^\s*"+SUSPECT_NUMBER+r"\s*$")
        if pc.any(suspects).as_py():
            facts.suspect_missing = tuple(sorted(pc.unique(pc.filter(data,suspects)).to_pylist()))
    elif number:
        # Keep observations separate from confirmed encodings. In particular,
        # never pass large signed integers through a lossy float cast.
        if (low:=pc.min(data).as_py()) is not None and low<=-999:
            if pa.types.is_integer(data.type):
                sentinels = pc.is_in(pc.cast(data,pa.int64()),value_set=pa.array([-999,-9999,-99999],type=pa.int64()))
            else:
                sentinels = pc.is_in(pc.cast(data,pa.float64(),safe=False),value_set=pa.array([-999.,-9999.,-99999.]))
            if pc.any(sentinels).as_py():
                values = pc.unique(pc.filter(data,sentinels)).to_pylist()
                facts.suspect_missing = tuple(sorted(str(v) for v in values if numeric_marker(v)))
    observed = tuple(x for x in domain if not missing_token(x) and x not in facts.items.get("na_values",()))
    if _domain_code(f.name,observed):
        facts.codes = observed
    facts.numeric = bool(number or text and numeric_strings(data,empty))
    if (text and not facts.numeric and pc.any(pc.match_substring(data,",")).as_py() and
            pc.all(pc.or_(pc.match_substring_regex(data,r"^\s*"+_NUM+r"\s*$"),empty)).as_py()):
        facts.numeric = facts.formatted = True
    eligible = unit_field(f.name)
    if eligible and facts.numeric and (unit:=header_unit(f.raw)):
        facts.add("unit",unit)
    elif eligible and text and not facts.numeric and (unit:=_value_unit(data)):
        facts.formatted = True
        explicit = header_unit(f.raw)
        if explicit and _CURRENCY_SIGNS.get(unit,unit)==explicit:
            unit = explicit
        facts.add("unit",unit)
        if explicit:
            facts.add("unit",explicit)
    limit = min(12,len(data)//5)
    if (text and rel.context.completeness==Completeness.COMPLETE and len(data)>=20
            and data.null_count==0 and not identifier(f.name) and not rel.ddl
            and len(observed)>=2 and len(domain)<=limit and
            all(v and v==v.strip() and len(v)<=40 and not re.search(r"""[\r\n\x00'"]""",v) for v in domain)):
        facts.add("enum",list(domain))
    return facts


def _numeric_definitions(text):
    """Only explicit field-local definitions can explain a numeric code."""
    text = text.replace(chr(96),"").replace("**","").strip()
    if text.startswith("|"):
        for row in text.splitlines()[2:]:
            cells = [s.strip() for s in row.strip().strip("|").split("|")]
            if len(cells)==2 and re.fullmatch(_NUM,cells[0]):
                yield tuple(cells)
        return
    for part in re.split(r"[,;\n]|\.\s+",text.partition(":")[2]):
        part = part.strip().rstrip(".")
        code = rf"['\"]?({_NUM})['\"]?"
        match = re.fullmatch(code+r"\s*(?:=|:|means|indicates|denotes|represents|is|for)\s*(.+)",part,re.I)
        if match:
            yield match[1],match[2].strip(" '\"")
        elif match:=re.fullmatch(rf"({_MISSING})\s*(?:=|:|is|are|(?:is |are )?(?:encoded|coded|represented) as)\s*"+code,part,re.I):
            yield match[2],match[1]


def ground_numeric_attributes(relations, recovered):
    """Bind numerical declarations to observed values using the document section resolver."""
    # A declaration about one named member does not cover an entire folded scan.
    candidates = {r.fields[c].id:f for r in relations if len(r.members)==1
                  for c,f in r.attributes.items() if f.suspect_missing or f.numeric and f.domain}
    docs = [d for d in recovered.values() if d.status=="TEXT_RESOURCE" and d.metadata.get("decoded")]
    if not candidates or not docs:
        return
    from ..induction.documents import _unit_text
    from ..induction.reconcile import slice_clauses
    from ..induction.sections import infer_sections
    by_name = defaultdict(list)
    for rel in relations:
        for f in rel.fields.values():
            by_name[" ".join(tokens(f.name))].append((rel,f))
    clauses = [(c,c.evidence(doc.source,relations[0].context.scope))
               for doc in docs for c in slice_clauses(doc.source,doc.metadata["decoded"])]
    for _,section in infer_sections(clauses,relations,by_name):
        for clause,ev in section.entries:
            col = section.definitions.get(ev.id)
            if not col or col.id not in candidates or clause.classification=="EXAMPLE":
                continue
            facts = candidates[col.id]
            if facts.numeric and unit_field(col.name) and (unit:=_unit_text(clause)) and _unit(unit):
                facts.add("unit",unit,ev.root)
            labels = {}
            for code,meaning in _numeric_definitions(clause.text):
                facts.define_marker(code,meaning,ev.root)
                if code in facts.domain and genuine_label(code,meaning):
                    labels[code] = meaning
            if len(set(labels.values()))>=2:
                facts.add("value_labels",labels,ev.root)


def _book(codes, descriptions, domain):
    """Test an exact functional dependency on every non-missing code."""
    if not (pa.types.is_string(descriptions.type) or pa.types.is_large_string(descriptions.type)):
        return None
    keys = pc.cast(codes,pa.string())
    active = pc.is_in(keys,value_set=pa.array(domain))
    x,y = pc.filter(keys,active),pc.filter(descriptions,active)
    if not len(y) or y.null_count:
        return None
    first = pc.index_in(x,value_set=x)
    if not pc.all(pc.equal(y,pc.take(y,first))).as_py():
        return None
    labels = pc.take(y,pc.index_in(pa.array(domain),value_set=x)).to_pylist()
    if not all(genuine_label(c,t) or (numeric_marker(c) and t and re.fullmatch(_MISSING,t.strip(),re.I))
               for c,t in zip(domain,labels)):
        return None
    if len(set(t.casefold().strip() for t in labels))<2:
        return None
    return dict(zip(domain,labels))


def observe_attributes(rel,missing=None):
    """Scan while the P1 index is live, retaining only small, typed facts."""
    data = rel.index.data
    result = {c:_observe(rel,f,data[c],missing) for c,f in rel.fields.items()}
    parts = {c:tokens(c) for c in rel.columns}
    units,labels = [],[]
    for c,p in parts.items():
        if p and p[-1] in _DESCR:
            labels.append(c)
        if p and (p[-1] in {"currency","unit","uom","ccy"} or p[-2:] in (("currency","code"),("unit","code"))):
            units.append(c)
    numeric = {c for c,a in result.items() if a.numeric and unit_field(c)}
    for c,facts in result.items():
        domains = tuple(_lookup_domains(c,facts))
        if domains:
            stem = tuple(t for t in parts[c] if t not in {"code","cd","abbr","abbreviation"})
            named = [k for k in labels if k!=c and parts[k][:-1]==stem]
            if not named and (set(parts[c])&CATEGORY_TERMS or len(parts)==2) and len(labels)==1:
                named = [k for k in labels if k!=c and len(parts[k])==1]
            for k in named:
                for domain in domains:
                    if mapping:=_book(data[c],data[k],domain):
                        if parts[k][:-1]==stem or set(parts[c])&CATEGORY_TERMS:
                            for code,meaning in mapping.items():
                                facts.define_marker(code,meaning,rel.fields[k].id)
                        decoded = {code:text for code,text in mapping.items() if genuine_label(code,text)}
                        if len(set(v.casefold().strip() for v in decoded.values()))>=2:
                            facts.add("value_labels",decoded,rel.fields[k].id)
                        break
        if c not in numeric or c in units:
            continue
        for sibling in units:
            p = parts[sibling]
            prefix = p[:-2] if p[-1]=="code" else p[:-1]
            currency = bool({"currency","ccy"} & set(p))
            if prefix:
                if parts[c][:len(prefix)]!=prefix:
                    continue
            elif not (set(parts[c])&_AMOUNT if currency else len(numeric)==1):
                continue
            domain = _small_domain(data[sibling],rel.profiles.get(sibling,{}))
            values = {_unit(v) for v in domain if not missing_token(v)}
            if not values or None in values or currency and not values<=(_CURRENCY|set(_CURRENCY_SIGNS)):
                continue
            if any(missing_token(v) for v in domain) or data[sibling].null_count:
                continue
            value = next(iter(values)) if len(values)==1 else {"from_column":rel.fields[sibling].id}
            facts.add("unit",value,rel.fields[sibling].id)
    return result


def linked_facts(rel, outgoing, relations):
    """A validated code lookup may explain the referencing column as well."""
    result = dict(rel.attributes)
    for j in outgoing:
        if len(j.pairs)!=1 or j.fanout or not (j.declared or j.alignment):
            continue
        x,y = j.pairs[0]
        rhs = relations[j.right]
        source, target = result.get(x),rhs.attributes.get(y)
        if not source or not target or not (book:=target.items.get("value_labels")):
            continue
        for codes in _lookup_domains(x,source):
            if not set(codes)<=book.keys():
                continue
            if source is rel.attributes[x]:
                result[x] = source = replace(source,items=source.items.copy(),anchors=source.anchors.copy(),
                                              conflict=source.conflict.copy())
            source.add("value_labels",{k:book[k] for k in codes},
                       rhs.fields[y].id,*target.anchors["value_labels"])
            break
    return result
