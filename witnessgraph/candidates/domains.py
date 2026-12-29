"""Closed, source-bound domain predicates. No observed extrema enter this grammar."""
from dataclasses import dataclass
from decimal import Decimal, localcontext
import re

from ..v16_flags import enabled
from .keys import tokens

_COMPARISONS = {"=", "<>", "<", "<=", ">", ">="}
_NUMBER = r"[+-]?[0-9]{1,20}(?:\.[0-9]{1,10})?"
_SIGNED = frozenset("""
    net profit loss balance change delta diff difference deviation relative growth return
    increased increase decrease decline gain variation variance margin offset displacement
    adjustment error residual anomaly trend rate gap spread signed signal correction
    score rating index rank temperature temp celsius fahrenheit coordinate coordinates
    latitude longitude lat lon lng altitude elevation position location axis x y z
    cost price sales amount income expense payment revenue debt credit debit cash stock
    bias shift lag lead timezone surplus deficit differences
    standardized normalised normalized log logit odds residuals excess
    pnl discount interest returns temperatures scores indices changes
    deltas profits balances negative reversed reversal
""".split())
_NON_QUANTITY = frozenset("""
    id key code uid uuid sku zip identifier ref number serial flag category class group
    status type band range bracket bucket bin label name text is has was
    predicted expected estimate estimated prediction sampled adjusted model
""".split())
_VERBS = frozenset("is has was were can did does supports contains allows requires".split())
_MODIFIERS = frozenset("""
    avg average mean median per percent pct weighted ratio percentage fractional share
    from until before after since overdue remaining relative minus versus
""".split())
_INDICATORS = {"flag","indicator","marker","bool","boolean"}
_NON_BOOLEAN = frozenset("""
    id identifier key uuid uid ref size weight amount format count counts total score
    volume payload quantity qty rate ratio pct percent percentage avg average mean sum
    number num level
""".split())
_ABSOLUTE_VETO = _MODIFIERS | _VERBS | _INDICATORS | {
    "binary","inverse","reactive","potential","binding","radial","reverse",
    "direction","directional","export","import","returned",
}
_MASS = {"kg","g","mg","ug","μg","lb","lbs","oz","ton","tons","tonne","tonnes"}
_STORAGE = {"b","byte","bytes","kb","mb","gb","tb"}
_POWER = {"w","kw","mw"}
_ENERGY = {"j","kj","wh","kwh","mwh"}
_AMOUNTS = _MASS | {None,"l","ml","gal","m3"}
_DIMENSIONS = {
    "size":_STORAGE, "power":_POWER, "energy":_ENERGY, "speed":{"m/s","km/h","mph"},
    "capacity":_STORAGE|_POWER|_ENERGY|_AMOUNTS, "quantity":_AMOUNTS, "qty":_AMOUNTS,
}


@dataclass(frozen=True, slots=True, order=True)
class Predicate:
    op: str
    arg: str = ""

    def __post_init__(self):
        if self.op in _COMPARISONS | {"step"}:
            if not re.fullmatch(_NUMBER,self.arg) or self.op=="step" and Decimal(self.arg)<=0:
                raise ValueError("invalid numeric literal")
        elif self.op=="in":
            entries = self.arg.split(",")
            if not 1<=len(entries)<=32 or not all(re.fullmatch(_NUMBER,x) for x in entries):
                raise ValueError("invalid finite domain")
        elif self.op=="digits":
            if not re.fullmatch(r"[1-9][0-9]?",self.arg):
                raise ValueError("invalid digit width")
        elif self.arg or not (self.op in {"date","iso_date"} or self.op=="boolean" and enabled("mb")):
            raise ValueError("unknown domain predicate")


def intersect(predicates):
    """Canonical conjunction. Drop implied inequalities and detect empty intervals."""
    rules = set(predicates)
    if not rules or len(rules)>16:
        raise ValueError("empty or oversized domain")
    if any(p.op in {"digits","date","iso_date","boolean"} for p in rules):
        if Predicate("iso_date") in rules:
            rules.discard(Predicate("date"))
        if len(rules)>1:
            raise ValueError("incompatible formats")
        return tuple(rules)
    lower = max(((Decimal(p.arg),p.op==">",p) for p in rules if p.op in (">",">=")),default=None)
    upper = min(((Decimal(p.arg),p.op=="<=",p) for p in rules if p.op in ("<","<=")),default=None)
    if lower and upper and (lower[0]>upper[0] or lower[0]==upper[0] and (lower[1] or not upper[1])):
        raise ValueError("empty interval")
    result = {b[2] for b in (lower,upper) if b}
    finite = None
    for p in rules:
        if p.op in ("=","in"):
            values = set(map(Decimal,p.arg.split(",")))
            finite = values if finite is None else finite & values
    if lower and upper and lower[0]==upper[0]:
        finite = {lower[0]} if finite is None else finite & {lower[0]}
    steps = [Decimal(p.arg) for p in rules if p.op=="step"]
    if finite is not None:
        for p in rules:
            if p.op=="<>":
                finite.discard(Decimal(p.arg))
        with localcontext() as ctx:
            ctx.prec = 48
            finite = {n for n in finite if (not lower or n>lower[0] or n==lower[0] and not lower[1])
                      and (not upper or n<upper[0] or n==upper[0] and upper[1])
                      and all(n % step==0 for step in steps)}
            if not finite:
                raise ValueError("empty finite domain")
            # Retain the original source atom, without manufacturing a new declaration.
            equivalent = [p for p in rules if p.op in ("=","in") and set(map(Decimal,p.arg.split(",")))==finite]
            if equivalent:
                return (min(equivalent),)
    elif steps and lower and upper:
        from math import lcm
        with localcontext() as ctx:
            ctx.prec = 48
            scale = 10**10
            step = lcm(*(int(x*scale) for x in steps))
            lo = -(-int(lower[0]*scale)//step)
            hi = int(upper[0]*scale)//step
            lo += int(lower[1] and lo*step==int(lower[0]*scale))
            hi -= int(not upper[1] and hi*step==int(upper[0]*scale))
            excluded = {int(Decimal(p.arg)*scale) for p in rules if p.op=="<>"}
            if hi-lo<len(excluded) and all(i*step in excluded for i in range(lo,hi+1)):
                raise ValueError("empty stepped interval")
    for p in rules:
        if p.op=="<>":
            n = Decimal(p.arg)
            if lower and (n<lower[0] or n==lower[0] and lower[1]):
                continue
            if upper and (n>upper[0] or n==upper[0] and not upper[1]):
                continue
        if p.op in ("=","<>","step","in"):
            result.add(p)
    return tuple(sorted(result))


def numeric_type(dtype):
    return re.fullmatch(r"(?:(?:small|big|tiny|huge)?(?:int|integer|serial)[248]?|"
                        r"decimal|numeric|float|real|double(?: precision)?)(?:\([^()]+\))?",dtype,re.I)


def checked_columns(ddl):
    """Respect even unsupported CHECK expressions, but only on the fields they mention."""
    from ..evidence.sql_tokens import _id, _tokens
    names = {c.casefold() for c in ddl.enums}
    names.update(_id(t).casefold() for expr in ddl.checks for t in _tokens(expr))
    return names.intersection(c.casefold() for c in ddl.columns)


def constrained(rel, raw):
    names = rel.diagnostics.get("checked_columns")
    if names is None and rel.ddl:
        names = checked_columns(rel.ddl)
    return raw.casefold() in (names or ())


def declared(column, checks, dtype):
    """Parse entire supported checks only. Never split a disjunction into assertions."""
    quoted = '"'+column.replace('"','""')+'"'
    names = [quoted]
    if re.fullmatch(r"[A-Za-z_]\w*",column):
        names.append(column)
    name = "(?:"+"|".join(map(re.escape,names))+")"
    if dtype.upper()=="DATE":
        yield Predicate("date"),dtype
    if not numeric_type(dtype):
        return
    literal = r"([+-]?\s*\d+(?:\.\d+)?)"
    atom = rf"{name}\s*(>=|<=|<>|=|<|>)\s*{literal}"
    for source in checks:
        text = source.strip()
        if m:=re.fullmatch(rf"{name}\s+IN\s*\(([^()]+)\)",text,re.I):
            values = [re.sub(r"^([+-])\s+",r"\1",v.strip()) for v in m[1].split(",")]
            if len(values)<=32 and all(re.fullmatch(_NUMBER,v) for v in values):
                yield Predicate("in",",".join(values)),source
            continue
        match = re.fullmatch(rf"{name}\s+BETWEEN\s+{literal}\s+AND\s+{literal}",text,re.I)
        if match:
            rows = [(">=",match[1]),("<=",match[2])]
        else:
            parts = re.split(r"\s+AND\s+",text,flags=re.I)
            matches = [re.fullmatch(atom,s,re.I) for s in parts]
            if len(parts)>8 or not all(matches):
                continue
            rows = [m.groups() for m in matches]
        rows = [(op,re.sub(r"\s","",n)) for op,n in rows]
        if all(re.fullmatch(_NUMBER,n) for _,n in rows):
            for op,n in rows:
                yield Predicate(op,n),source


def documented(text):
    """The caller resolves a unique field and supplies the original definition span."""
    body = text.partition(":")[2].strip().removesuffix(".").strip().lower()
    body = re.sub(r"^(?:values? (?:must be |are )|must be )","",body)
    body = body.removeprefix("in ")
    if m:=re.fullmatch(rf"(>=|<=|<>|=|<|>)\s*({_NUMBER})",body):
        return (Predicate(*m.groups()),)
    if m:=re.fullmatch(rf"([\[(])\s*({_NUMBER})\s*,\s*({_NUMBER})\s*([\])])",body):
        return (Predicate(">=" if m[1]=="[" else ">",m[2]),Predicate("<=" if m[4]=="]" else "<",m[3]))
    if m:=re.fullmatch(rf"between ({_NUMBER}) and ({_NUMBER}) inclusive",body):
        return (Predicate(">=",m[1]),Predicate("<=",m[2]))
    if m:=re.fullmatch(r"(positive|non[- ]?negative)( integer)?",body):
        return (Predicate(">" if m[1]=="positive" else ">=","0"),) + ((Predicate("step","1"),) if m[2] else ())
    if body=="integer":
        return (Predicate("step","1"),)
    if (m:=re.fullmatch(rf"(?:a multiple of|multiples of) ({_NUMBER})",body)) and Decimal(m[1])>0:
        return (Predicate("step",m[1]),)
    if m:=re.fullmatch(r"exactly ([1-9][0-9]?) digits",body):
        return (Predicate("digits",m[1]),)
    if body in ("yyyy-mm-dd","date in yyyy-mm-dd format","iso date (yyyy-mm-dd)"):
        return (Predicate("iso_date"),)
    return ()


def quantity(raw, unit):
    """Use the quantity head and explicit units. Signed or ambiguous modifiers veto inference."""
    parts = tokens(raw)
    if not parts or set(parts)&_SIGNED or unit is not None and not isinstance(unit,str):
        return ()
    phrase = parts[1:] if parts[0]=="total" else parts
    cardinality = len(phrase)>2 and phrase[:2] in {("number","of"),("count","of")}
    if set(phrase[2:] if cardinality else parts)&_NON_QUANTITY:
        return ()
    from .attributes import canonical_unit, header_unit
    if enabled("mb") and unit and "/" in unit and header_unit(raw)==unit and parts[-2:]==tokens(unit):
        parts = parts[:-2]
        if not parts:
            return ()
    elif unit and len(parts)>1 and canonical_unit(parts[-1])==unit:
        parts = parts[:-1]
    head = parts[-1]
    lower = Predicate(">=","0")
    if cardinality or head in {"count","counts","cardinality"} or phrase==("headcount",):
        # A relative offset or normalized statistic can look like a count.
        if unit or set(parts)&_MODIFIERS or enabled("mb") and parts[0] in _VERBS:
            return ()
        return (lower, Predicate("step","1"))
    # A stock can be reported in scaled units. Integrality does not follow.
    if phrase==("population",) and not unit:
        return (lower,)
    if parts in {("mass",),("weight",)} and unit in _MASS and header_unit(raw)==unit:
        return (lower,)
    if head in {"age","duration","latency"} and unit in {None,"years","months","weeks","days","h","hr","min","sec","ms","us","ns"}:
        return (lower,)
    if head in {"distance","length","width","diameter","radius"} and unit in {None,"mm","cm","m","km","ft","mi"}:
        return (lower,)
    if head=="frequency" and unit in {None,"hz","khz","mhz","ghz"}:
        return (lower,)
    if head=="probability" and not unit:
        return (lower,Predicate("<=","1"))
    if unit=="%" and head in {"share","proportion","fraction","completion","probability"}:
        return (lower,Predicate("<=","100"))
    # A fixed sibling unit can establish the dimension. No integrality
    # follows from scale, and a signed physical quantity is not a magnitude.
    if (enabled("mb") and unit in _DIMENSIONS.get(head,()) and not set(parts)&_ABSOLUTE_VETO
            and not (head=="energy" and "free" in parts)):
        return (lower,)
    return ()


def signed_description(text):
    """A signed interpretation in a field definition vetoes a header-only law."""
    terms = set(tokens(text.partition(":")[2]))
    return bool(terms & _SIGNED or enabled("mb") and terms & {"remaining","overdue","fiscal"})


def row_checks(rel):
    """Bind a binary order assertion to two distinct DDL columns of the same type family."""
    if not rel.ddl or not rel.context.schema:
        return
    by_raw = {f.raw:f for f in rel.fields.values()}
    bound = {c:by_raw[raw] for c,raw in rel.ddl.bindings.items() if raw in by_raw}
    identifier = r'(?:"(?:[^"]|"")+"|[a-zA-Z_]\w*)'
    for text in rel.ddl.checks:
        m = re.fullmatch(rf"({identifier})\s*(<=|>=|<|>)\s*({identifier})",text)
        if not m:
            continue
        left,right = (s[1:-1].replace('""','"') if s.startswith('"') else s for s in (m[1],m[3]))
        if left==right or left not in bound or right not in bound:
            continue
        types = [rel.ddl.columns[c].upper() for c in (left,right)]
        a,b = bound[left],bound[right]
        if all(numeric_type(t) for t in types):
            ua,ub = (rel.attributes[f.name] for f in (a,b))
            unit = ua.items.get("unit")
            if (unit!=ub.items.get("unit") or isinstance(unit,dict)
                    or "unit" in ua.conflict|ub.conflict):
                continue
            dtype = "DECIMAL(38,12)"
        elif types[0]==types[1] and types[0] in ("DATE","TIMESTAMP"):
            dtype = types[0]
        else:
            continue
        yield a,b,m[2],dtype,text


def boolean_role(raw):
    parts = tokens(raw)
    return bool(parts and (len(parts)>=2 and parts[0] in _VERBS or parts[-1] in _INDICATORS))


def boolean_encoding(raw, values, missing):
    """Require an explicit Boolean role, both states and no unexplained codes."""
    parts = tokens(raw)
    terms = set(parts)
    if not parts or terms & _SIGNED:
        return False
    if enabled("mb"):
        from .attributes import header_unit
        if not boolean_role(raw):
            return False
        if terms & _NON_BOOLEAN or header_unit(raw):
            return False
    elif (not terms & {"bool","boolean","binary"} or parts[-1] not in _INDICATORS
          or terms & {"id","identifier","key","size","weight","amount","format"}):
        return False
    if quantity(raw,None):
        return False
    return set(values)-set(missing)=={"0","1"}


def boolean_law(raw, dtype, values):
    """A physical Boolean has a different lexical representation from an integer bit."""
    if not enabled("mb"):
        return
    dtype = dtype.casefold()
    if dtype.startswith("dictionary<values="):
        dtype = dtype.split("=",1)[1].split(",",1)[0]
    if dtype in {"bool","boolean"} and set(values)=={"True","False"}:
        if boolean_encoding(raw,("0","1"),()):
            return Predicate("boolean")
    if (re.fullmatch(r"(?:u?int(?:8|16|32|64|2|4)?|(?:tiny|small|big|huge)?int(?:eger)?|bool(?:ean)?)(?:\(\d+\))?",dtype)
            and boolean_encoding(raw,values,())):
        return Predicate("in","0,1")


def codebook_law(codes):
    """Bind exact, distinct numeric keys. Never collapse two spellings of one code."""
    if (enabled("mb") and 2<=len(codes)<=32 and all(re.fullmatch(_NUMBER,k) for k in codes)
            and len(set(map(Decimal,codes)))==len(codes)):
        return Predicate("in",",".join(sorted(codes,key=Decimal)))


_NON_CALENDAR = _SIGNED | _NON_QUANTITY | _MODIFIERS | {
    "age","ages","fiscal","fy","duration","durations","elapsed","interval","period",
    "count","counts","total","quantity","qty","days","weeks","months","years","hours",
    "minutes","seconds","between","to","over","ago","ordinal",
}


def _calendar_prefix(prefix):
    return not prefix or (enabled("mb") and not set(prefix)&_NON_CALENDAR
                          and (prefix[-1] not in {"in","of"} or prefix[-2:]==("as","of")))


def date_prefix(raw):
    """The empty prefix denotes a bare date. None denotes a non-reference."""
    parts = tokens(raw)
    if parts[-2:] in {("date","time"),("date","stamp"),("time","stamp")}:
        prefix = parts[:-2]
    elif parts and (parts[-1] in {"date","datetime","timestamp","datestamp"}
                    or len(parts)>1 and parts[-1]=="at"):
        prefix = parts[:-1]
    else:
        return None
    if _calendar_prefix(prefix):
        return prefix


def calendar_source(raw):
    return date_prefix(raw) is not None


def _ordinal(parts):
    suffix = {"number","num","nr","no"}
    if parts and parts[-1] in suffix:
        parts = parts[:-1]
    elif len(parts)==4 and parts[1] in suffix:
        parts = parts[:1]+parts[2:]
    if len(parts)==1 and parts[0] in {"year","quarter","month","week","day","weekday"}:
        return parts[0]
    if parts==("week","day"):
        return "weekday"
    if len(parts)==3 and parts[1] in {"in","of"}:
        if parts[0] in {"month","week","quarter"} and parts[2]=="year":
            return parts[0]
        if parts[0]=="day" and parts[2] in {"week","month"}:
            return "weekday" if parts[2]=="week" else "day"


def calendar_role(raw):
    """Prefer the longest complete ordinal, including its containing period."""
    parts = tokens(raw)
    for size in range(min(4,len(parts)),0,-1):
        if part:=_ordinal(parts[-size:]):
            prefix = parts[:-size]
            if _calendar_prefix(prefix):
                return prefix,part
            break


def calendar_part(raw):
    if role:=calendar_role(raw):
        return role[1]


def calendar_reference(raw, sources):
    """Resolve by heading alone, before inspecting either column's values."""
    if role:=calendar_role(raw):
        prefix,part = role
        matches = [f for f in sources if (scope:=date_prefix(f.raw)) is not None
                   and (not prefix or prefix==scope)]
        if len(matches)==1:
            return matches[0],part


def calendar_law(part, convention):
    """Ranges belong to the verified calendar system, never its observed dates."""
    step = Predicate("step","1")
    if part=="year" and convention=="year":
        return (step,)
    if part=="weekday" and convention in {"iso","sun_zero","mon_zero","sun_one"}:
        first = 0 if convention.endswith("_zero") else 1
        return (Predicate(">=",str(first)),Predicate("<=",str(first+6)),step)
    upper = {"quarter":"4","month":"12","week":"53","day":"31"}
    if part in upper and convention==part:
        return (Predicate(">=","1"),Predicate("<=",upper[part]),step)
    return ()
