"""P1 key opportunities. A UCC describes the observed bag, never its business namespace."""
from dataclasses import dataclass, field, replace
from itertools import combinations
from functools import lru_cache
from math import prod
import re

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from ..canonical import canonical_json, digest
from ..config import KEY_FIELDS, MAX_UCC, MAX_UCC_WIDTH
from ..evidence.scopes import observation
from ..ir import Completeness as C, EvidenceState as E, ObservationScope as S
from ..registry import _RANK
from ..v16_flags import enabled
from ..verify.structural import minimal_ucc, ucc


@lru_cache(maxsize=32768)
def tokens(name):
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])","_",name)
    return tuple(re.findall(r"[^\W_]+",words.casefold()))


def identifier(name):
    parts = tokens(name)
    return bool(parts and (parts[-1] in {"id","key","code","identifier","number","ref","reference","uuid","sk","bk"}
                           or parts[-1].endswith("id") and len(parts[-1])>=3))


@dataclass(frozen=True,slots=True)
class Context:
    root: str
    completeness: C
    scope: str
    schema: str | None = None
    grain: tuple = ("__wg_file_id","__wg_block_id","__wg_row_id")

    def at_anchors(self, objects, anchors):
        """A cross-source observation inherits the weakest participating source."""
        sources = (objects[getattr(objects[a],"owner",a)] for a in anchors)
        level = min((self.completeness,*(s.completeness for s in sources)),key=_RANK.get)
        return self if level==self.completeness else replace(self,completeness=level)

    def evidence(self,test,claim,*,declared=False,valid=True,support=None,anchors=()):
        declaration = declared and self.schema is not None
        root = self.schema if declaration else self.root
        level = C.SCHEMA_ONLY if declaration else self.completeness
        if declaration:
            # Two tables in one schema may declare exactly the same ordered key names.
            claim = (self.root,claim)
            state = E.DECLARED
        elif valid is None or level in (C.ABSENT,C.SCHEMA_ONLY):
            state = E.UNOBSERVABLE
        elif not valid:
            state = E.CONTRADICTED
        else:
            state = E.VERIFIED_INSTANCE if level==C.COMPLETE else E.SUPPORTED
        return observation(claim=canonical_json(claim),root=root,anchors=anchors or (root,),test=test,
                           scope=S.SCHEMA if declaration else S.LOGICAL,completeness=level,
                           scope_hash=self.scope,state=state,support=support)


@dataclass(frozen=True,slots=True)
class Key:
    columns: tuple
    kind: str
    valid: bool | None
    evidence: tuple
    nullable: bool = False

    @property
    def declared(self):
        return self.kind in ("PK","UNIQUE")

    @property
    def id(self):
        return ("l" if self.kind=="LOGICAL" else "k")+digest(self.columns)[:16]


@dataclass(slots=True)
class Relation:
    id: str
    name: str
    context: Context
    view: object
    members: tuple
    fields: dict
    index: object
    ddl: object = None
    layouts: tuple = ()
    keys: tuple = ()
    bundles: tuple = ()
    profiles: dict = field(default_factory=dict)
    pruned: dict = field(default_factory=dict)
    attributes: dict = field(default_factory=dict)
    logical: Key | None = None
    shadow: list = field(default_factory=list)
    diagnostics: dict = field(default_factory=dict)
    guards: dict = field(default_factory=dict)
    synthetic: frozenset = field(init=False)

    def __post_init__(self):
        self.synthetic = frozenset(h.name for h in self.members[0].headers if
            (not h.raw.strip() and not any(p.strip() for p in h.path))
            or re.fullmatch(r"column\d{3,}","".join(tokens(h.name)))) if self.members else frozenset()

    @property
    def suppressed(self):
        return {self.members[0].headers[i].name for plan in self.layouts for i in plan.suppress_join}

    @property
    def columns(self):
        return tuple(self.fields)

    def physical(self,names):
        if not self.ddl:
            return tuple(names)
        by_raw = {h.raw:h.name for h in self.members[0].headers}
        return tuple(by_raw.get(self.ddl.bindings.get(k,k),k) for k in names)


def _profile(index,names):
    """A collision in any subsample disproves uniqueness. Acceptance always uses the full P1."""
    n = min(index.rows,8192)
    # Include adjacent pairs as well as distant sections, useful for rolling file windows.
    if n<index.rows:
        starts = np.linspace(0,index.rows-2,n//2,dtype=np.int64)
        positions = pa.array(np.column_stack((starts,starts+1)).ravel())
    else:
        positions = None
    profiles,codes = {},{}
    for k in names:
        col = index.data[k]
        if pa.types.is_nested(col.type) or pa.types.is_null(col.type):
            continue
        if pa.types.is_string(col.type) and col.nbytes > (1 << 30):
            col = col.cast(pa.large_string())
        try:
            sample = pc.take(col,positions).combine_chunks() if positions is not None else col.combine_chunks()
        except pa.ArrowInvalid:
            col = col.cast(pa.large_string())
            sample = pc.take(col,positions).combine_chunks() if positions is not None else col.combine_chunks()
        if pa.types.is_dictionary(sample.type):
            sample = pc.dictionary_decode(sample)
        encoded = pc.dictionary_encode(sample)
        values = encoded.dictionary
        codes[k] = pc.fill_null(encoded.indices,0).to_numpy().astype(np.int64)
        integer = pa.types.is_integer(col.type)
        if (pa.types.is_string(sample.type) or pa.types.is_large_string(sample.type)) and len(values):
            integer = bool(pc.all(pc.match_substring_regex(values,r"^[+-]?[0-9]+$")).as_py())
        profiles[k] = dict(ndv=len(values),nulls=col.null_count,integer=integer,n=n,
                           blank=((pa.types.is_string(values.type) or pa.types.is_large_string(values.type)) and
                                  bool(pc.any(pc.equal(pc.utf8_trim_whitespace(values),"")).as_py())))
    return profiles,codes


def discover_keys(index, *, context=None, declared=(), suppress=(), profiles=None, pruned=None):
    """Declared items are (kind, ordered fields, nulls_distinct). No cap applies to declarations."""
    context = context or Context(index.table,C.COMPLETE,index.table)
    fields = index.data.column_names
    pruned = {} if pruned is None else pruned
    result,unique = [],[]
    for kind,cols,distinct in declared:
        cols = tuple(cols)
        visible = index.rows and set(cols)<=set(fields)
        valid = ucc(index,cols,primary=kind=="PK",nulls_distinct=distinct) if visible else None
        nullable = bool(visible and any(index.data[k].null_count for k in cols))
        ev = [context.evidence("UCC",cols,valid=valid)]
        if context.schema:
            ev.insert(0,context.evidence("DDL_"+kind,cols,declared=True))
        result.append(Key(cols,kind,valid,tuple(ev),nullable))
        if valid and not nullable:
            unique.append(frozenset(cols))
    if not index.rows or context.completeness in (C.ABSENT,C.SCHEMA_ONLY):
        pruned["NO_OBSERVATIONS"] = len(fields)
        return tuple(result)
    allowed = [k for k in fields if k not in suppress and not k.startswith("__wg_")]
    def rank(k):
        t = index.data[k]
        return bool(t.null_count),not identifier(k),not pa.types.is_integer(t.type),t.null_count,k
    eligible = [k for k in allowed if not pa.types.is_nested(index.data[k].type)]
    ordered = sorted(eligible,key=rank)
    stats,codes = _profile(index,ordered)
    if profiles is not None:
        profiles.update(stats)
    # Null-bearing unique projections are a separate lookup domain. A
    # collision in the non-nullable projection cannot prune this domain.
    for k in [k for k in ordered if k in stats and stats[k]["nulls"]][:KEY_FIELDS]:
        if (index.rows==stats[k]["nulls"] or any(a.columns==(k,) for a in result)
                or not ucc(index,(k,),primary=False)):
            continue
        freq = index.frequencies((k,))
        ev = context.evidence("NULLABLE_UCC",dict(column=k,nulls=freq.nulls,distinct=freq.ndv),
                              support=(freq.ndv,index.rows))
        result.append(Key((k,),"NULLABLE_LOOKUP",True,(ev,),nullable=True))
    cols = [k for k in stats if not stats[k]["nulls"] and (stats[k]["ndv"]>1 or index.rows==1)]
    cols.sort(key=lambda k:(not identifier(k),not stats[k]["integer"],-stats[k]["ndv"],k))
    pruned.update(UNSUPPORTED_TYPE=len(allowed)-len(stats),PRUNED_WIDTH=max(0,len(cols)-KEY_FIELDS))
    cols = cols[:KEY_FIELDS]
    count = 0
    sample_n = min(index.rows,8192)
    if cols and sample_n>1:
        # A single collision on the entire retained projection disproves every subset.
        order = np.lexsort(tuple(codes[k] for k in cols))
        same = np.ones(sample_n-1,dtype=bool)
        for k in cols:
            same &= np.diff(codes[k][order])==0
        if same.any():
            pruned["PROJECTION_COLLISION"] = 1
            return tuple(result)
    for width in range(1,min(MAX_UCC_WIDTH,len(cols))+1):
        for key in combinations(cols,width):
            if any(k.issubset(key) for k in unique):
                continue
            if prod(stats[k]["ndv"] for k in key)<sample_n:
                continue
            if width>1:
                packed = codes[key[0]]
                for name in key[1:]:
                    packed = (packed<<14) | codes[name]
                if np.unique(packed).size < sample_n:
                    continue
            if not minimal_ucc(index,key):
                continue
            ev = context.evidence("UCC",key,support=(index.rows,index.rows))
            result.append(Key(key,"UCC",True,(ev,)))
            unique.append(frozenset(key))
            count += 1
            if count==MAX_UCC:
                pruned["PRUNED_BUDGET"] = 1
                return tuple(result)
    if enabled("ma") and context.completeness == C.COMPLETE and not any(k.kind=="PK" for k in result):
        from .identity import wide_keys
        for key in wide_keys(index,cols,stats,unique):
            ev = context.evidence("UCC",key,support=(index.rows,index.rows))
            result.append(Key(key,"UCC",True,(ev,)))
            unique.append(frozenset(key))
            count += 1
            if count == MAX_UCC:
                pruned["PRUNED_BUDGET"] = 1
                break
    if not result:
        pruned["NO_IDENTITY"] = 1
    return tuple(result)


# Logical subjects describe the entity mentioned by a row. They are never
# inserted in Relation.keys, which is the finite domain of physical join keys.
_MARKERS = {"id","identifier","key","uuid","guid","code","uid","sk","bk"}
_QUALIFIERS = {"master","object","entity","record"}
_DIRECTIONS = {"parent","child","from","to","source","target","origin","destination",
               "predecessor","successor","left","right","start","end"}
_DESCRIPTIVE = {"name","title","description","label","caption","desc"}


@dataclass(frozen=True,slots=True)
class IdentifierRole:
    column: str
    stem: tuple
    qualifier: tuple
    descriptions: tuple = ()
    shared: tuple = ()


def identifier_role(name):
    """Read an identifier marker anywhere in a role-qualified heading."""
    parts = tokens(name)
    if set(parts)&{"seq","sequence","rank","index","ordinal","zip","postal","year","sort","position"}:
        return None
    marks = [i for i,w in enumerate(parts) if w in _MARKERS]
    if len(marks)!=1 or set(parts)&_DESCRIPTIVE:
        return None
    pos, = marks
    if any(w in {"count","total","sum","type","format","length","flag","date"} for w in parts[pos+1:]):
        return None
    words = parts[:pos]+parts[pos+1:]
    qualifiers = tuple(w for w in words if w in _DIRECTIONS or w.isdecimal())
    stem = tuple(w for w in words if w not in qualifiers and w not in _QUALIFIERS)
    return IdentifierRole(name,stem,qualifiers)


def _descriptions(role,roles,fields):
    stem = role.stem
    qualifiers = set(role.qualifier)
    for name in fields:
        if name==role.column:
            continue
        parts = tokens(name)
        if not parts or {w for w in parts if w in _DIRECTIONS or w.isdecimal()}!=qualifiers:
            continue
        rest = tuple(w for w in parts if w not in qualifiers)
        if (stem and rest==stem or rest and rest[-1] in _DESCRIPTIVE and
                (rest[:-1]==stem or len(roles)==1 and len(rest)==1)):
            yield name


def keyless(rel):
    return not (rel.ddl and rel.ddl.primary_key or any(
        k.valid is not False and not k.nullable and (k.declared or len(k.columns)==1 and identifier(k.columns[0]))
        for k in rel.keys
    ))


def logical_roles(rel):
    """Recover repeated role IDs only when their co-described entity is consistent."""
    from ..verify.structural import fd, STRICT_NULL

    roles = [r for c in rel.columns if c not in rel.synthetic and c not in rel.suppressed and (r:=identifier_role(c))]
    result = []
    for role in roles:
        c = role.column
        attrs = list(_descriptions(role,roles,rel.columns))
        if rel.index.rows:
            profile = rel.profiles.get(c,{})
            if profile.get("ndv",0)<2 or profile.get("nulls") or profile.get("blank"):
                continue
            data = rel.index.data[c]
            if pa.types.is_string(data.type) or pa.types.is_large_string(data.type):
                if pc.any(pc.match_substring_regex(data,r"(?i)^\s*(?:n/?a|null|none|nan|unknown|\?)?\s*$")).as_py():
                    continue
            usable = [x for x in attrs if rel.profiles.get(x,{}).get("ndv",0)>1]
            if any(fd(rel.index,(c,),x)[STRICT_NULL].errors for x in usable):
                continue
            attrs = usable
        result.append(IdentifierRole(c,role.stem,role.qualifier,tuple(attrs)))
    return tuple(result)


def logical_subject(rel,roles):
    """Prefer one clear subject. In a bridge the two roles remain separate."""
    candidates = []
    for r in roles:
        if r.qualifier:
            continue
        marker = tokens(r.column)
        direct = marker in (("id",),("uuid",),("identifier",),("uid",))
        single = len(rel.columns)==1
        named = bool(r.stem and "".join(tokens(rel.name)).rstrip("s")=="".join(r.stem).rstrip("s"))
        if len(roles)>1 and not (direct or named):
            # A well-described participant of a multi-role row need not be
            # the subject of the whole row.
            continue
        if not (single or r.descriptions or direct and not rel.index.rows or
                named and (r.shared or not rel.index.rows)):
            continue
        rank = (single,direct,named,bool(r.descriptions),bool(r.shared))
        candidates.append((rank,r))
    if not candidates:
        return
    best = max(rank for rank,_ in candidates)
    winners = [r for rank,r in candidates if rank==best]
    if len(winners)!=1:
        return
    r, = winners
    anchors = tuple(rel.fields[k].id for k in (r.column,*r.descriptions))
    observation = rel.context.evidence("LOGICAL_ID",
        dict(column=r.column,descriptions=r.descriptions,rows=rel.index.rows or None,
             namespace=r.stem,shared=[key for key,_ in r.shared]),anchors=anchors,
        valid=True if rel.index.rows else None)
    return Key((r.column,),"LOGICAL",True if rel.index.rows else None,
               (observation,*(ev for _,ev in r.shared)))
