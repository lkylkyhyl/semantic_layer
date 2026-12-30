"""L3 candidates keep the wide source. Expansion is columnar and retains NULL cells."""
from calendar import month_name, month_abbr
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
import re

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from ..config import MIN_PERIODS, PERIOD_RATIO, TRANSPOSE_ROWS, TRANSPOSE_COLUMNS
from .detect import kind, safe_name

_MONTHS = {name.casefold(): i for seq in (month_name, month_abbr) for i, name in enumerate(seq) if name}


@dataclass(frozen=True, slots=True)
class Unpivot:
    kind: str
    labels: tuple
    groups: tuple
    roles: tuple
    suppress_join: frozenset = frozenset()
    period_type: str | None = None

    @property
    def program(self):
        return dict(kind=self.kind,labels=self.labels,groups=self.groups,roles=self.roles,
                    period_type=self.period_type,label_text=tuple(map(str,self.labels)))


def _period(text, origin):
    s = text.strip()
    if s.casefold() in _MONTHS:
        return "month", _MONTHS[s.casefold()]
    if re.fullmatch(r"(?:1[89]|20|21)\d\d",s):
        return "year", int(s)
    if re.fullmatch(r"(?:1[89]|20|21)\d\d[-/](?:0[1-9]|1[0-2])",s):
        return "year-month",s.replace("/","-")
    if re.fullmatch(r"Q[1-4]",s,re.I):
        return "quarter",s.upper()
    if re.fullmatch(r"\d{4}-Q[1-4]",s,re.I):
        return "year-quarter",s.upper()
    if re.fullmatch(r"FY\d{4}",s,re.I):
        return "fiscal",s.upper()
    if origin and (m := re.fullmatch(r"(?:week|w)\s*([1-9]|[1-4]\d|5[0-3])", s, re.I)):
        return "week", int(m[1])
    if re.match(r"\d{4}-\d\d-\d\d", s):
        try:
            return ("date", date.fromisoformat(s)) if len(s) == 10 else ("datetime", datetime.fromisoformat(s))
        except ValueError:
            return None


def unpivot_candidates(table, *, eligible=None, origin=None, row_locator=True):
    headers = table.headers
    cols = tuple(eligible) if eligible is not None else range(len(headers))
    groups = defaultdict(list)
    for i in cols:
        for level, token in enumerate(headers[i].path):
            if period := _period(token, origin):
                key = (period[0], level, headers[i].path[:level] + headers[i].path[level+1:])
                groups[key].append((i, period[1]))
    candidates = []
    for (period_type,_,_),items in groups.items():
        positions, labels = zip(*items)
        types = {table.types[i] for i in positions if i < len(table.types) and table.types[i]}
        if len(types) > 1 and table.data is not None:
            sentinels = pa.array(["NA","..","-",""])
            types = {table.types[i] for i in positions if i < len(table.types)
                     and table.types[i] and not (table.types[i] in ("text","string","large_string")
                     and not pc.any(pc.invert(pc.is_in(pc.drop_null(table.data.column(i)),sentinels))).as_py())}
        numeric = all(re.match(r"^(?:number|u?int|float|double|decimal)", t) for t in types)
        if (len(items) >= MIN_PERIODS and len(items) >= PERIOD_RATIO*len(cols)
                and (len(items) < len(headers) or row_locator) and len(set(labels)) == len(items)
                and (numeric or len(types) <= 1)):
            candidates.append(Unpivot("PERIOD", labels, tuple((i,) for i in positions),
                                      ("value",), frozenset(positions),period_type))
    # Match contiguous upper-level groups with identical ordered suffix roles.
    for level in range(max((len(h.path) for h in headers), default=0)-1):
        labeled = defaultdict(list)
        for i, h in enumerate(headers):
            if h.path[level]:
                labeled[h.path[:level],h.path[level]].append(i)
        by_roles = defaultdict(list)
        for label, pos in labeled.items():
            if pos[-1]-pos[0]+1 != len(pos):
                continue
            roles = tuple("__".join(headers[i].path[level+1:]) for i in pos)
            if all(roles) and len(set(roles)) == len(roles):
                by_roles[roles].append(("__".join((*label[0],label[1])),tuple(pos)))
        for roles, records in by_roles.items():
            if len(records) >= 2:
                labels, indices = zip(*records)
                candidates.append(Unpivot("GROUP", labels, indices, roles))
    return tuple(candidates)


@dataclass(frozen=True,slots=True)
class Transpose:
    attributes: tuple
    keys: tuple
    kind: str = "TRANSPOSE"

    @property
    def program(self):
        return dict(kind=self.kind,attributes=self.attributes,keys=self.keys)


def transpose_candidate(t):
    """Read the bounded, header-inclusive matrix. Only geometry is proposed here."""
    from ..candidates.keys import identifier,tokens
    from ..candidates.measures import aggregate

    r,c = t.rows+1,len(t.headers)
    if (not TRANSPOSE_ROWS[0]<=r<=TRANSPOSE_ROWS[1] or not TRANSPOSE_COLUMNS[0]<=c<=TRANSPOSE_COLUMNS[1]
            or not t.reader or t.block.depth!=1 or t.block.stop is not None or t.row_ids is not None
            or t.tags.get("ragged") or t.tags.get("bounded")):
        return
    data = t.scan()
    attrs = (t.headers[0].raw,*data.column(0).to_pylist())
    keys = tuple(h.raw for h in t.headers[1:])
    normalize = lambda v:"".join(tokens(v))
    if (not all(a and kind(a)=="text" and any(ch.isalpha() for ch in a) for a in attrs)
            or len(set(map(normalize,attrs)))!=r or len(set(map(safe_name,attrs)))!=r
            or not identifier(attrs[0]) or 2*sum(bool(aggregate(a)) for a in attrs[1:])>=r-1
            or not all(k.strip() for k in keys) or len(set(keys))!=c-1 or len(set(map(kind,keys)))!=1
            or any(normalize(k) in {"total","subtotal","grandtotal"} for k in keys)
            or all(_period(k,True) for k in keys)
            or set(map(normalize,keys))==set(map(normalize,attrs[1:]))):
        return
    for i in range(t.rows):
        types = {kind(col[i].as_py()) for col in data.columns[1:]}-{""}
        if len(types)!=1:
            return
    return Transpose(attrs,keys)


def unpivot_group(table, plan):
    data = table.scan()
    projected = {i for g in plan.groups for i in g}
    keep = [i for i in range(data.num_columns) if i not in projected]
    ids = table.row_ids if table.row_ids is not None else pa.array(np.arange(table.rows) + table.block.body)
    used = {table.headers[i].name.casefold() for i in keep}
    def fresh(name):
        while name.casefold() in used:
            name += "_"
        used.add(name.casefold())
        return name
    label_col,ordinal = (("period","column_ordinal") if plan.kind=="PERIOD" else ("group_label","group_ordinal"))
    label_col,ordinal = fresh(label_col),fresh(ordinal)
    roles = tuple(map(fresh,plan.roles))
    as_text = [any(pa.types.is_string(data.schema[i].type) or pa.types.is_large_string(data.schema[i].type)
                   for i in group) for group in zip(*plan.groups)]
    chunks = []
    for j, (label, pos) in enumerate(zip(plan.labels, plan.groups, strict=True)):
        out = {table.headers[i].name: data.column(i) for i in keep}
        out["__wg_row_id"] = ids
        out[label_col] = pa.repeat(label,table.rows)
        out[ordinal] = pa.repeat(pos[0] if plan.kind=="PERIOD" else j,table.rows)
        for role,i,text in zip(roles,pos,as_text,strict=True):
            out[role] = data.column(i).cast(pa.string()) if text else data.column(i)
        chunks.append(pa.table(out))
    return pa.concat_tables(chunks, promote_options="permissive")
