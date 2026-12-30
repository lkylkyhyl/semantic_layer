"""Typed role, value-domain and composite proposals, verified on exact key frequencies."""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import lru_cache
from itertools import combinations, product
import re

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from ..canonical import digest
from ..config import (JOIN_CANDIDATES, MAX_JOIN_WIDTH, MEMBER_PAIR_LIMIT, MIN_DENSITY, SHORT_RANGE,
                      EXTERNAL_ANCHOR_KEYS, SHADOW_WIDTH, SHADOW_PROBES)
from ..sql import bindings
from ..ir import Completeness as C, SourceBindingKind as Binding
from ..registry import _RANK
from ..v16_flags import enabled
from ..runtime.typecheck import family
from ..solver.factors import cardinality_factor, cardinality_states
from ..verify.indexes import qi
from ..verify.replay import fk_domain
from ..verify.structural import _compatible, difference_sets, equality_join, minimal_ucc
from .keys import _DESCRIPTIVE, _MARKERS, identifier, identifier_role, tokens
from .measures import aggregate

MIN_ROW_INCLUSION = Fraction(9,10)
MIN_KEY_INCLUSION = Fraction(4,5)
MIN_MATCHED_KEYS = 5


@dataclass(frozen=True,slots=True)
class Join:
    left: str
    right: str
    pairs: tuple
    stats: object
    states: tuple
    evidence: tuple
    declared: bool = False
    match: str = "SIMPLE"
    partial: int = 0
    reference: bool = True
    kind: str = "UNVERIFIED"
    matched_distinct: int = 0
    target_ndv: int = 0
    target_unique: bool = False
    alignment: int = 0
    target_declared: bool = False
    range_collision: bool = False
    reasons: tuple = ()
    risks: tuple = ()
    left_layout: str | None = None
    right_layout: str | None = None
    guard: tuple | None = None

    @property
    def source_cols(self):
        return tuple(a for a,_ in self.pairs)

    @property
    def id(self):
        parts = (self.left,self.right,self.pairs,self.match)
        if self.left_layout or self.right_layout:
            parts += (self.left_layout,self.right_layout)
        if self.guard:
            parts += (self.guard,)
        return "j"+digest(parts)[:16]

    @property
    def binding(self):
        return Binding.SELF_REFERENCE if self.left==self.right else Binding.DIRECT_JOIN

    @property
    def fanout(self):
        return self.stats.multi if self.stats else 0

    def factor(self,slot):
        return cardinality_factor(slot,self.states,self.states)


def _unique(rel,names):
    return any(k.declared and k.valid is not False and set(k.columns)<=set(names) for k in rel.keys)


def measure(left,right,pairs,*,declared=False,match="SIMPLE",reference=True,fallback_alignment=0,branch=None):
    pairs = tuple(pairs)
    a,b = tuple(zip(*pairs,strict=True))
    if left.id==right.id and a==b:
        raise ValueError("self-reference needs a distinct role")
    if not declared and (len(a)>MAX_JOIN_WIDTH or not left.suppressed.isdisjoint(a)
                         or not right.suppressed.isdisjoint(b)):
        return None
    if not set(a)<=left.fields.keys() or not set(b)<=right.fields.keys():
        return None
    stats,partial = None,0
    guard = branch[0] if branch else None
    level = min(left.context.completeness,right.context.completeness,key=_RANK.get)
    if left.index.rows and right.index.rows:
        stats = equality_join(left.index,right.index,a,b,guard=guard)
    if match=="FULL" and left.index.rows:
        _,invalid = fk_domain(left.index.data,a,match)
        partial = int(invalid.sum())
    lf = left.index.frequencies(a,guard) if stats else None
    rf = right.index.frequencies(b) if stats else None
    ldup = bool(lf and lf.max_frequency>1)
    rdup = bool(rf and rf.max_frequency>1)
    declared_u = tuple("U" if _unique(r,k) else None for r,k in ((left,a),(right,b)))
    snapshot = None
    if stats and level==C.COMPLETE:
        snapshot = ("N" if ldup else "U","N" if rdup else "U")
    states = cardinality_states(declared=declared_u,duplicates=(ldup,rdup),snapshot=snapshot)
    kind = "UNVERIFIED"
    matched = int(lf.ndv*stats.ind_key) if lf and stats.ind_key else 0
    unique = bool(rf and rf.max_frequency==1)
    valid = None
    if stats and stats.ind_row is not None and not partial:
        valid = stats.ind_row==1
        if unique and valid:
            kind = "STRICT_FK"
        elif (unique and stats.ind_row>=MIN_ROW_INCLUSION and stats.ind_key>=MIN_KEY_INCLUSION
              and matched>=MIN_MATCHED_KEYS):
            # This claim concerns coverage of a semantic reference. It does
            # not certify the (stronger) universal inclusion dependency.
            kind,valid = "PARTIAL_REF",True
    if rf and rf.nulls and kind!="UNVERIFIED":
        kind = "NULLABLE_LOOKUP"
    if valid is False and right.context.completeness!=C.COMPLETE:
        valid = None
    ctx = replace(left.context,completeness=level)
    claim = (right.context.root,pairs,match)
    alignment = max(_match(x,y,right.name,left.id==right.id) for x,y in pairs)
    if not alignment and len(pairs)==1 and not declared:
        alignment = _contained_role(a[0],b[0],right) or fallback_alignment
    support = (stats.left_rows-stats.zero,stats.left_rows-stats.nulls) if stats else None
    # A partial-null tuple refutes FULL on the referencing side alone.
    if partial:
        evidence = [left.context.evidence("MATCH_FULL",(claim,partial),valid=False)]
    else:
        inclusion = dict(right=right.context.root,columns=pairs,match=match,kind=kind,alignment=alignment,
                         target_unique=unique,matched_distinct=matched,target_distinct=rf.ndv if rf else 0)
        if guard:
            inclusion["guard"] = guard
        if stats:
            coverage = float(stats.ind_row) if stats.ind_row is not None else None
            inclusion.update(orphans=stats.zero-stats.nulls,nulls=stats.nulls,source_distinct=lf.ndv,
                             target_nulls=rf.nulls,source_nulls=stats.nulls,max_fanout=stats.max_fanout,
                             scope="non_null" if stats.nulls or rf.nulls else "observed",
                             coverage=coverage,ind_row=coverage,matched_rows=support[0],non_null_rows=support[1],
                             ind_key=float(stats.ind_key) if stats.ind_key is not None else None)
        evidence = [ctx.evidence("IND",inclusion,anchors=(ctx.root,right.context.root),valid=valid,support=support)]
    if stats:
        counts = dict(left=ctx.root,right=right.context.root,columns=pairs,pairs=stats.pairs,
                      zero=stats.zero,multi=stats.multi,rows=stats.left_rows)
        if guard:
            counts["guard"] = guard
        evidence.insert(0,ctx.evidence("KEY_FREQ",counts,anchors=(ctx.root,right.context.root)))
    if declared and ctx.schema:
        evidence.insert(0,ctx.evidence("DDL_FK",claim,declared=True))
    if branch:
        evidence.insert(0,branch[1])
    return Join(left.id,right.id,pairs,stats,states,tuple(evidence),declared,match,partial,reference,
                kind,matched,rf.ndv if rf else 0,unique,alignment,bool(declared_u[1]),guard=guard)


_GENERIC = {"id","index","key","code","uuid","identifier"}
_TIME = {"year","month","day","date","week","quarter","hour","minute","timestamp","datetime"}
_PROXY = {"id","sk","bk","key","uuid","identifier"}
_NON_ENTITY = {"postal","postcode","zip","zipcode","weekday","ordinal","position","rank","quantity",
               "count","qty","amount","latitude","longitude","sequence","index"}


def _singular(w):
    if len(w)<4 or w.endswith(("ss","us","is")) or w in {"series","species","news","ties","movies"}:
        return w
    if re.search(r"[^aeiou]ies$",w):
        return w[:-3]+"y"
    if w.endswith(("sses","xes","ches","shes","zes")) or w in {"statuses","campuses","buses","bonuses"}:
        return w[:-2]
    return w.removesuffix("s")


@lru_cache(maxsize=16384)
def _parts(name):
    return tuple(map(_singular,tokens(name)))


@lru_cache(maxsize=16384)
def _words(name):
    return "".join(_parts(name))


@lru_cache(maxsize=16384)
def _compound(name):
    word = "".join(tokens(name))
    return word if word.endswith(("ss","us","is","ies")) else word.removesuffix("s")


def _contains(parts,needle):
    width = len(needle)
    return bool(width and any(parts[i:i+width]==needle for i in range(len(parts)-width+1)))


def _grain(name):
    return tuple(w for w in _parts(name) if w in _TIME)


def _contained_role(x,y,right):
    """Keep both qualifiers. Only complete token spans can nominate a role."""
    a,b = _parts(x),_parts(y)
    if (_words(y) in _GENERIC|{"number","name","value"} or not _contains(a,b)
            or len(a)==len(b) or _grain(x)!=_grain(y)):
        return 0
    if _grain(y):
        return 7
    if identifier(y):
        return 5
    if (len(_words(y))>=3 and not aggregate(y) and not right.profiles.get(y,{}).get("integer")
            and (_contains(_parts(right.name),b) or len(right.columns)<=3)):
        return 3
    return 0


@lru_cache(maxsize=32768)
def _match(source,target,table,self_ref):
    x,y,t = _words(source),_words(target),_words(table)
    if not x or not y or any(re.fullmatch(r"column\d{3,}",s) for s in (x,y)):
        return 0
    if x==y or _compound(source)==_compound(target):
        if self_ref or y in _GENERIC|{"name","value","number"}:
            return 0
        exact = tokens(source)==tokens(target)
        return (9 if exact else 8) if y in (t+"id",t+"code",t+"key",t+"sk",t+"bk") else (6 if exact else 5)
    if _grain(source) and _grain(target) and _grain(source)!=_grain(target):
        return 0
    if y in ("id","key","code","name","number","pid","uid") or identifier(target):
        if x in (t,t+"id",t+"key",t+"code",t+y):
            return 9
        if self_ref and x.endswith("id") and y=="id" and x!="id":
            return 4
    if identifier(target) and len(y)>3 and re.sub(r"\d+$","",x)==y:
        return 7
    if not self_ref and (identifier(target) or y in ("id","key","code")):
        parts,other = _parts(source),_parts(target)
        stems = [_parts(table)]
        if len(other)>1 and other[-1] in _PROXY|{"code","ref","number"}:
            stems.append(other[:-1])
        for stem in stems:
            word = "".join(stem)
            if len(word)<2 or word in _GENERIC|{"name","ref","number"}:
                continue
            if _contains(parts,stem) or re.sub(r"\d+$","",x)==word:
                return 8 if word==t else 5
        if len(y)>3 and x.endswith(y) and identifier(target) and not set(parts)&(_NON_ENTITY|_TIME):
            return 5
    return 0


def _stem(col,table):
    parts = _parts(col)
    if len(parts)>1 and parts[-1] in _PROXY:
        return frozenset(w for w in parts[:-1] if len(w)>=3 and w not in _GENERIC)
    # Compressed suffixes need an independent word boundary in the table role.
    if len(parts)==1:
        for word in _parts(table):
            if len(word)>=3 and any(parts[0]==word+m for m in _PROXY):
                return frozenset((word,))
    return frozenset()


def _single_key(rel,col):
    return any(k.columns==(col,) and k.valid and not k.nullable for k in rel.keys)


def _conflict(left,x,right,y):
    if _words(x)==_words(y) and _words(x) in {"name","value","number"}:
        return _words(x)!="name" or _single_key(left,x)
    if _compound(x)==_compound(y) and _compound(x) not in _GENERIC|{"name","value","number"}:
        return False
    a,b = _stem(x,left.name),_stem(y,right.name)
    if _grain(x) and _grain(y) and _grain(x)!=_grain(y):
        return True
    if identifier(y) and (aggregate(x) or set(_parts(x)) & (_NON_ENTITY|_TIME)):
        return True
    return bool(a and b and a.isdisjoint(b))


def _namespace(left,x,right,y):
    """Independent entity name or a second exact, nonconstant description."""
    a,b = _parts(left.name),_parts(right.name)
    common = set(a)&set(b)-{"table","data","dim","fact","file","list","record"}
    if (a==b or (a and b and a[-1]==b[-1] and a[-1] in common and len(a[-1])>2
                    and not a[-1].isnumeric())):
        return "ENTITY_NAMESPACE"
    return _descriptor_namespace(left,x,right,y)


def _descriptor_namespace(left,x,right,y):
    for values,taken in _matched_descriptors(left,x,right,y):
        if not values.null_count and pc.count_distinct(values).as_py()>=3 and values.equals(taken):
            return "DESCRIPTOR_NAMESPACE"


def _matched_descriptors(left,x,right,y):
    if not left.index.rows or not right.index.rows:
        return
    def unpack(values):
        return pc.dictionary_decode(values) if pa.types.is_dictionary(values.type) else values
    idx = None
    for col in left.columns:
        if (col in (x,y) or col not in right.fields or col in left.synthetic|right.synthetic
                or not set(_parts(col)) & {"name","description","desc","label","caption","title","email"}
                or not _compatible_columns(left,col,right,col)):
            continue
        if idx is None:
            idx = pc.index_in(unpack(left.index.data[x]),value_set=unpack(right.index.data[y]),skip_nulls=True)
            mask = pc.is_valid(idx)
            idx = pc.filter(idx,mask)
        yield unpack(pc.filter(left.index.data[col],mask)),unpack(pc.take(right.index.data[col],idx))


def _descriptor_contradiction(left,x,right,y):
    """Only populated, varying descriptions on matched keys can contradict a namespace."""
    def present(values):
        if pa.types.is_string(values.type) or pa.types.is_large_string(values.type):
            return pc.not_equal(pc.utf8_trim_whitespace(values),"")
        return pc.is_valid(values)
    for lhs,rhs in _matched_descriptors(left,x,right,y):
        comparable = pc.and_(present(lhs),present(rhs))
        a,b = pc.filter(lhs,comparable),pc.filter(rhs,comparable)
        if (pc.count_distinct(a).as_py()>=3 and pc.count_distinct(b).as_py()>=3
                and 2*pc.sum(pc.equal(a,b)).as_py()<len(a)):
            return True
    return False


def _compatible_columns(left,x,right,y):
    a,b = left.index.data[x].type,right.index.data[y].type
    if not _compatible(a,b) or pa.types.is_nested(a) or pa.types.is_nested(b):
        return False
    # CSV retains raw text even when two declarations disagree on the type.
    if left.ddl and right.ddl:
        fa,fb = family(left.fields[x]),family(right.fields[y])
        if fa!=fb and {fa,fb}<={"BOOL","STRING","NUMERIC","DATE","TIMESTAMP"}:
            return False
    return True


def _proposals(left,right,target):
    if len(target)>MAX_JOIN_WIDTH or not right.suppressed.isdisjoint(target):
        return ()
    options = []
    for k in target:
        if k not in right.fields or k in right.synthetic:
            return ()
        candidates = []
        for x in left.columns:
            if x in left.suppressed or x in left.synthetic:
                continue
            priority = _match(x,k,right.name,left.id==right.id)
            if len(target)==1 and not priority and left is not right:
                priority = _contained_role(x,k,right)
            if priority==5 and _words(x)!=_words(k) and _words(x)==_words(left.name) and not identifier(x):
                continue
            if not priority and len(target)>1 and left.id!=right.id and x.casefold()==k.casefold():
                priority = 3
            if priority and _compatible_columns(left,x,right,k):
                candidates.append((-priority,x))
        if not candidates:
            return ()
        options.append(sorted(candidates))
    if len(options)==1:
        return [((x,target[0]),) for _,x in options[0]]
    # For a tuple, reserve the budget separately for each anchor role.
    anchor = max(range(len(target)),key=lambda i:(identifier(target[i]),len(options[i])))
    proposals = []
    for role in options[anchor]:
        words = set(tokens(role[1]))-set(tokens(target[anchor]))
        choices = [[role] if i==anchor else sorted(cols,key=lambda p:(
            -len(words.intersection(tokens(p[1]))),p))[:JOIN_CANDIDATES] for i,cols in enumerate(options)]
        for row in product(*choices):
            names = tuple(x for _,x in row)
            if len(set(names))==len(names):
                proposals.append(tuple(zip(names,target)))
    return proposals


def _dense_range(data):
    """A few outliers must not disguise a densely occupied integer range."""
    try:
        numbers = pc.cast(data,pa.int64())
    except (pa.ArrowInvalid,pa.ArrowNotImplementedError):
        return False
    if len(data)<20:
        bounds = pc.min_max(numbers).as_py()
        return bounds["max"]-bounds["min"]+1==len(data)
    low,high = pc.quantile(numbers,q=[.05,.95],interpolation="nearest").to_pylist()
    return high-low<=len(data)*.95


class _DomainProbes:
    """Batch all distinct source probes of a type against one target hash set.

    The bounded sample only proposes pairs. P2 subsequently joins full
    histograms, with no approximate counts entering the evidence or the IR.
    """
    def __init__(self,relations):
        batches = defaultdict(list)
        for rel in relations:
            n = rel.index.rows
            if n<MIN_MATCHED_KEYS:
                continue
            positions = np.linspace(0,n-1,512,dtype=np.int64) if n>512 else None
            for col,p in rel.profiles.items():
                if col in rel.synthetic or col in rel.suppressed or p["ndv"]<MIN_MATCHED_KEYS:
                    continue
                data = rel.index.data[col]
                if pa.types.is_boolean(data.type) or pa.types.is_dictionary(data.type):
                    continue
                sample = pc.take(data,positions) if positions is not None else data
                counts = pc.value_counts(pc.drop_null(sample))
                if len(counts)>=MIN_MATCHED_KEYS:
                    batches[data.type].append((rel,col,counts.field("values"),counts.field("counts")))
        self.batches = {}
        for typ,rows in batches.items():
            lengths = np.array([len(v) for _,_,v,_ in rows])
            offsets = np.cumsum(lengths)-lengths
            counts = pa.concat_arrays([n for _,_,_,n in rows]).to_numpy()
            self.batches[typ] = (rows,pa.concat_arrays([v for _,_,v,_ in rows]),lengths,
                                 offsets,counts,np.add.reduceat(counts,offsets))

    def sources(self,right,col):
        field = right.index.data[col]
        n = right.index.rows
        profile = right.profiles.get(col,{})
        if (n<6 or n<10 and profile.get("integer") or profile.get("blank")
                or pa.types.is_boolean(field.type) or pa.types.is_dictionary(field.type)):
            return
        if col in right.synthetic:
            return
        interval = bool((domain:=_integer_domain(right,col)) and domain[2])
        if interval and not identifier(col) and not _unique(right,(col,)):
            return
        for typ,(rows,values,lengths,offsets,counts,totals) in self.batches.items():
            if not _compatible(typ,field.type):
                continue
            try:
                hits = pc.is_in(values,value_set=field)
            except (pa.ArrowInvalid,pa.ArrowNotImplementedError):
                # Some Arrow releases cannot build a mixed-width integer
                # lookup. Normalize only the probe, never the actual join.
                if not (pa.types.is_integer(typ) and pa.types.is_integer(field.type)):
                    continue
                hits = pc.is_in(pc.cast(values,pa.string()),value_set=pc.cast(field,pa.string()))
            mask = hits.to_numpy(zero_copy_only=False)
            matched = np.add.reduceat(mask,offsets)
            # One rare orphan can exceed 10% of a small distinct domain but
            # represent less than 0.1% of occurrences. Test both supports.
            covered = np.add.reduceat(mask*counts,offsets)
            for i in np.flatnonzero((10*matched>=9*lengths) | (10*covered>=9*totals)):
                left,x,sample,_ = rows[i]
                if left is right or not _compatible_columns(left,x,right,col):
                    continue
                yield left,((x,col),),bool(interval and _collision(left,x,right,col))


def _integer_domain(rel,col):
    """Use the full, cached histogram. Noncanonical spellings stay lexical."""
    cache = rel.diagnostics.setdefault("density",{})
    if col not in cache:
        cache[col] = None
        if not rel.profiles.get(col,{}).get("integer"):
            return
        values = rel.index.frequencies((col,)).frequencies["k0"]
        if not len(values):
            return
        try:
            numbers = pc.cast(values,pa.int64())
            if ((pa.types.is_string(values.type) or pa.types.is_large_string(values.type))
                    and not pc.all(pc.equal(pc.cast(numbers,values.type),values)).as_py()):
                return
        except (pa.ArrowInvalid,pa.ArrowNotImplementedError):
            return
        bounds = pc.min_max(numbers).as_py()
        span = bounds["max"]-bounds["min"]+1
        cache[col] = (span,len(values),_dense_range(numbers))
    return cache[col]


def _collision(left,x,right,y):
    target = _integer_domain(right,y)
    if not target or not target[2]:
        return False
    source = _integer_domain(left,x)
    if not source:
        return False
    span,ndv,dense = source
    return ((span<SHORT_RANGE*target[0] and ndv>=MIN_DENSITY*span)
            or dense and 5*span<4*target[1]
            or identifier(x) and any(k.columns==(x,) and k.valid for k in left.keys))


def _dense_statistic(left,x,right,y):
    """A dense surrogate range can explain inclusion of unrelated integer payloads."""
    if (not identifier(y) or identifier(x) or identifier_role(x) or _parts(y)[-1] in {"code","ref","reference"}
            or not left.profiles.get(x,{}).get("integer") or _match(x,y,right.name,False)
            or _contained_role(x,y,right)):
        return False
    target = _integer_domain(right,y)
    if not target or not target[2]:
        return False
    source = left.index.frequencies((x,))
    # A shared suffix of table names need not imply the same namespace at
    # different grains. Require an exact role or corroborating descriptor.
    return (source.max_frequency>1 and _integer_domain(left,x) is not None
            and _parts(left.name)!=_parts(right.name)
            and not _descriptor_namespace(left,x,right,y))


def equivalent_label_path(left,right,complete,alternate):
    """Certify that a same-role label reaches exactly the ID's row on every hit."""
    if (alternate.declared or complete.kind!="STRICT_FK" or alternate.kind!="PARTIAL_REF"
            or not complete.reference or not alternate.reference
            or any(j.guard or j.left_layout or j.right_layout for j in (complete,alternate))
            or not complete.stats or not alternate.stats or complete.stats.zero
            or left.context.completeness!=C.COMPLETE
            or right.context.completeness!=C.COMPLETE):
        return
    # Composite paths may share context columns. Only replace one role,
    # retaining every qualifier (including direction and role numbers).
    a = set(complete.pairs)-set(alternate.pairs)
    b = set(alternate.pairs)-set(complete.pairs)
    if len(a)!=1 or len(b)!=1:
        return
    (key,_), = a
    (label,_), = b
    k,l = tokens(key),tokens(label)
    if (len(k)<2 or not l or k[-1] not in _PROXY|{"code","ref","reference","number"}
            or l[-1] not in {"name","label","title","description","caption"} or k[:-1]!=l[:-1]):
        return
    # The alternate has at most one target per row. Comparing the complete
    # target key on that row avoids relying on similar marginal frequencies.
    match = " AND ".join(f"l.{qi(x)} = r.{qi(y)}" for x,y in alternate.pairs)
    differs = " OR ".join(f"l.{qi(x)} IS DISTINCT FROM r.{qi(y)}" for x,y in complete.pairs)
    con = left.index.con
    with bindings(con,src=left.index.data,dst=right.index.data) as (src,dst):
        (hits,errors), = con.execute(f"SELECT count(*), count(*) FILTER (WHERE {differs}) "
                                     f"FROM {src} l JOIN {dst} r ON {match}").fetchall()
    if hits and hits==alternate.stats.pairs and not errors:
        return left.context.evidence("EQUIVALENT_LABEL_PATH",
            dict(complete=complete.pairs,alternate=alternate.pairs,matched_rows=hits),
            anchors=(left.context.root,right.context.root),support=(hits,hits))


def _refinements(right,relations):
    """Recover minimal two-column keys missed by the bounded global UCC search.

    Restrict this pass to repeated identifiers and a co-occurring attribute
    on a source with the same role. Normal composite keys use _proposals too.
    """
    if not (right.pruned.get("PRUNED_WIDTH") or right.pruned.get("PRUNED_BUDGET")):
        return
    known = [set(k.columns) for k in right.keys if k.valid and not k.nullable]
    repeated = [x for x,p in right.profiles.items() if x not in right.synthetic and x not in right.suppressed and not p["nulls"]
                and 1<p["ndv"]<p["n"] and {x} not in known]
    tried = set()
    for x in repeated:
        if not identifier(x):
            continue
        for left in relations:
            if left is right or not _proposals(left,right,(x,)):
                continue
            shared = [y for y in repeated if y!=x and y in left.fields and y not in left.synthetic and y not in left.suppressed
                      and right.profiles[x]["ndv"]*right.profiles[y]["ndv"]>=right.profiles[x]["n"]]
            for y in sorted(shared,key=lambda col:(not identifier(col),col))[:JOIN_CANDIDATES]:
                key = frozenset((x,y))
                if key in tried or key in known:
                    continue
                tried.add(key)
                if right.index.unique_pli((x,y)):
                    yield (x,y)


def _weak_sample_overlap(left,right,pairs):
    """A generated integer interval is not corroboration of a sampled FK."""
    if all(r.context.completeness==C.COMPLETE for r in (left,right)):
        return False
    for x,y in pairs:
        if not all(r.profiles.get(c,{}).get("integer") for r,c in ((left,x),(right,y))):
            return False
        meaningful = set(_parts(x)) - _GENERIC - _NON_ENTITY - {"seq","row","number","serial","fk","pk"}
        if (meaningful and _match(x,y,right.name,left is right)>=6
                or _descriptor_namespace(left,x,right,y)):
            return False
        domain = _integer_domain(right,y)
        if domain and domain[1]>=MIN_MATCHED_KEYS and not domain[2] and domain[1]<MIN_DENSITY*domain[0]:
            # Sparse non-sequential codes carry more information than serial numbers.
            numbers = pc.cast(right.index.frequencies((y,)).frequencies["k0"],pa.int64())
            if len(np.unique(np.diff(np.sort(numbers.to_numpy()))))>1:
                return False
    return True


def discover_joins(relations):
    """Declarations survive all inferred-width and candidate-count bounds."""
    # filtered_roles records rejected targets. A branch never nominates a
    # target or bypasses those exclusions. It scopes an existing role only.
    branches = {}
    for rel in relations:
        for col,plan in rel.guards.items():
            for x,(value,ev) in plan.exclusive.items():
                # Equivalent witnesses select the same physical occurrences.
                branches.setdefault((rel.id,x),((col,value),ev))

    def scope(left,pairs):
        if branches:
            for x,_ in pairs:
                if branch:=branches.get((left.id,x)):
                    return branch

    out,seen = [],set()
    declared = {r.ddl.name:r for r in relations if r.ddl}
    for left in relations:
        for fk in left.ddl.foreign_keys if left.ddl else ():
            right = declared.get(fk.target)
            if right is None:
                left.pruned["UNBOUND_FK"] = left.pruned.get("UNBOUND_FK",0)+1
                continue
            pairs = tuple(zip(left.physical(fk.columns),right.physical(fk.referenced),strict=True))
            if left is right and all(a==b for a,b in pairs):
                left.pruned["IDENTITY_FK"] = left.pruned.get("IDENTITY_FK",0)+1
                continue
            item = measure(left,right,pairs,declared=True,match=fk.match,branch=scope(left,pairs))
            if item:
                out.append(item)
                seen.add((left.id,right.id,pairs))
    guard_samples = enabled("ma") and any(r.diagnostics.get("schema_has_fk") or r.ddl and r.ddl.foreign_keys
                                          for r in relations)
    protected = {(j.left,frozenset(j.source_cols)) for j in out}
    declared_paths = defaultdict(list)
    for j in out:
        declared_paths[j.left,j.right].append(set(j.pairs))
        declared_paths[j.right,j.left].append({(b,a) for a,b in j.pairs})
    primary = {r.id:set(k.columns) for r in relations for k in r.keys if k.kind=="PK"}

    def sample_conflict(left,right,pairs):
        if not guard_samples or all(r.context.completeness==C.COMPLETE for r in (left,right)):
            return
        if right.id in primary and {y for _,y in pairs}!=primary[right.id]:
            return "SAMPLE_NON_PK_TARGET"
        if (left.id,right.id) in declared_paths:
            words = {word for pair in pairs for col in pair for word in tokens(col)}
            if words & _DESCRIPTIVE and not words & (_MARKERS | {"number","ref","reference","fk","pk"}):
                return "SAMPLE_DESCRIPTOR"

    by_id = {r.id:r for r in relations}
    probes = _DomainProbes(relations)
    proposals = {}
    member_freq = {}

    def consider(left,right,pairs,reason,collision=False):
        role = left.id,frozenset(a for a,_ in pairs)
        key = left.id,right.id,tuple(sorted(pairs))
        if role in protected or key in seen or any(
                set(pairs)<=path for path in declared_paths.get((left.id,right.id),())):
            return
        _,_,_,reasons,risks = proposals.setdefault(key,(left,right,pairs,set(),set()))
        reasons.add(reason)
        if collision:
            risks.add("range_collision")

    for right in relations:
        targets = [k.columns for k in right.keys if k.valid and len(k.columns)<=MAX_JOIN_WIDTH]
        targets.extend(_refinements(right,relations))
        for target in dict.fromkeys(targets):
            for left in relations:
                for pairs in _proposals(left,right,target):
                    x,y = pairs[0]
                    reason = "COMPOSITE" if len(pairs)>1 else (
                        "TEMPORAL" if _grain(y) else "IDENTIFIER" if identifier(y) else "NATURAL_DIM")
                    consider(left,right,pairs,reason)
                if (len(target)==1 and left is not right and _words(target[0]) in _GENERIC
                        and target[0] not in right.synthetic|right.suppressed):
                    y = target[0]
                    for x in left.columns:
                        if (x not in left.synthetic|left.suppressed and _words(x)==_words(y)
                                and _compatible_columns(left,x,right,y)):
                            consider(left,right,((x,y),),"GENERIC")
            if len(target)==1 and not right.suppressed.intersection(target):
                for left,pairs,collision in probes.sources(right,target[0]):
                    consider(left,right,pairs,"VALUE",collision)

    neural_cal = {}
    pending_d2_joins = []
    import os as _os
    _decision_on = _os.environ.get("WG_DECISION") == "1"
    if _os.environ.get("WG_NEURAL") == "1":
        from ..induction.client import propose_calibrated_neural_joins
        strong_keys = {k for k,(_,_,_,r,_) in proposals.items() if not (r <= {"VALUE","GENERIC"})} | seen
        for left,right,pairs,cal_p,z_val in propose_calibrated_neural_joins(
                relations,strong_keys,_compatible_columns,
                per_lake_budget=28 if _decision_on else 18,
                min_cal_p=0.45 if _decision_on else 0.52):
            x,y = pairs[0]
            if identifier(y) and (aggregate(x) or set(_parts(x)) & _NON_ENTITY):
                continue
            ld,rd = _integer_domain(left,x),_integer_domain(right,y)
            if _single_key(left,x) and ld and ld[2] and rd and rd[2] and _conflict(left,x,right,y):
                continue
            if identifier(y) and not identifier(x) and not _grain(x) and rd and rd[2] and cal_p < 0.82:
                continue
            if len(_grain(x))>1 and _grain(y) and _grain(x)!=_grain(y):
                continue
            if _words(x)==_words(y) and _words(y) in _GENERIC:
                domains = _integer_domain(left,x),_integer_domain(right,y)
                if all(d and d[2] for d in domains) or cal_p<0.62 or _descriptor_contradiction(left,x,right,y):
                    continue
            consider(left,right,pairs,"NEURAL_CAC")
            neural_cal[left.id,right.id,tuple(sorted(pairs))] = (cal_p,z_val)

    for key,(left,right,pairs,reasons,risks) in proposals.items():
        x,y = pairs[0]
        conflict = sample_conflict(left,right,pairs)
        if not conflict and guard_samples and _weak_sample_overlap(left,right,pairs):
            conflict = "SAMPLE_RANGE_OVERLAP"
        if conflict:
            left.pruned[conflict] = left.pruned.get(conflict,0)+1
            continue
        weak = reasons <= {"VALUE","GENERIC"}
        generic = len(pairs)==1 and _words(x)==_words(y) and _words(y) in _GENERIC
        if weak:
            if _conflict(left,x,right,y):
                risks.add("role_conflict")
            if not risks and not generic and _dense_statistic(left,x,right,y):
                risks.add("dense_surrogate_overlap")
            if generic and not risks:
                ld,rd = _integer_domain(left,x),_integer_domain(right,y)
                if all(d and d[2] for d in (ld,rd)) or _descriptor_contradiction(left,x,right,y):
                    risks.add("local_namespace")
                elif _single_key(left,x) or _words(x)=="index" or (ld and ld[2]) or "VALUE" not in reasons:
                    if anchor:=_namespace(left,x,right,y):
                        reasons.add(anchor)
                    else:
                        risks.add("local_namespace")
            if risks:
                filtered = left.diagnostics.setdefault("filtered_roles",{})
                filtered.setdefault((x,),{})[right.id,y] = tuple(sorted(risks))
                for reason in risks:
                    left.pruned[reason] = left.pruned.get(reason,0)+1
                continue
        fallback = (6 if neural_cal[key][0]>=0.78 else 5) if key in neural_cal else 0
        branch = scope(left,pairs)
        if branch and weak:
            continue
        candidate = measure(left,right,pairs,fallback_alignment=fallback,branch=branch)
        if not candidate:
            if key in neural_cal:
                from ..induction.client import record_neural_verification
                record_neural_verification(neural_cal[key][0], False)
            continue
        seen.add(key)
        stats = candidate.stats
        if stats is None or not stats.pairs or stats.ind_row<Fraction(1,2):
            if key in neural_cal:
                from ..induction.client import record_neural_verification
                record_neural_verification(neural_cal[key][0], False)
            left.pruned["LOW_INCLUSION"] = left.pruned.get("LOW_INCLUSION",0)+1
            continue
        if branch and (candidate.kind!="STRICT_FK" or candidate.matched_distinct<2 or not candidate.alignment):
            continue
        if key in neural_cal:
            from ..induction.client import record_neural_verification
            record_neural_verification(
                neural_cal[key][0],
                candidate.kind!="UNVERIFIED" and not candidate.range_collision,
            )
        if weak and (candidate.kind=="UNVERIFIED" or
                     candidate.matched_distinct<MIN_MATCHED_KEYS and "VALUE" in reasons):
            continue
        if "NEURAL_CAC" in reasons and reasons <= {"NEURAL_CAC","VALUE","GENERIC"}:
            if candidate.kind=="UNVERIFIED" or candidate.range_collision:
                continue
        if candidate.kind!="UNVERIFIED":
            witness = _member_support(left,right,candidate,member_freq)
            if witness:
                candidate = replace(candidate,evidence=(witness,*candidate.evidence))
        cand_final = replace(candidate,reasons=tuple(sorted(reasons)),risks=tuple(sorted(risks)))
        if _decision_on and "NEURAL_CAC" in reasons and reasons <= {"NEURAL_CAC","VALUE","GENERIC"}:
            pending_d2_joins.append((left,right,cand_final,neural_cal.get(key,(0.5,0.0))[0]))
        else:
            out.append(cand_final)
    if pending_d2_joins:
        from ..induction.client import verify_neural_joins_decision2
        out.extend(verify_neural_joins_decision2(pending_d2_joins))
    # Replay shorter counterexamples only after all independent nominations.
    for candidate in tuple(out):
        if candidate.declared or len(candidate.pairs)==1:
            continue
        left,right = by_id[candidate.left],by_id[candidate.right]
        for pair in candidate.pairs:
            key = left.id,right.id,(pair,)
            if (not identifier(pair[1]) or key in seen or key in proposals
                    or (left.id,frozenset((pair[0],))) in protected or sample_conflict(left,right,(pair,))):
                continue
            seen.add(key)
            short = measure(left,right,(pair,),branch=scope(left,(pair,)))
            if short and short.fanout:
                out.append(short)
    _shadow(relations)
    out.extend(j for j in _layout_joins(relations) if not sample_conflict(by_id[j.left],by_id[j.right],j.pairs))
    return tuple(out)


def _layout_joins(relations):
    from ..verify.indexes import ColumnarIndex, KeyFrequencyIndex
    from .bundles import Bundle

    for rel in relations:
        if len(rel.members)!=1 or not rel.index.rows or rel.members[0].tags.get("eof_truncated"):
            continue
        period_links = []
        for b in rel.bundles:
            plan = b.layout
            if not plan or plan.kind!="PERIOD":
                continue
            x = plan.period_type
            labels = pa.array(plan.program["label_text"])
            # One observation per heading, weighted by all occurrences,
            # including those whose measure cell is blank or NULL.
            with ColumnarIndex({x:labels},con=rel.index.con) as idx:
                k = (x,)
                freq = pa.table({"k0":labels,"freq":pa.repeat(rel.index.rows,len(labels))})
                idx._freq[k] = KeyFrequencyIndex(k,freq,0,rel.index.rows)
                idx.rows = len(labels)*rel.index.rows
                virtual = replace(rel,fields={x:None},index=idx,keys=(),layouts=(),ddl=None)
                for peer in relations:
                    if peer is rel:
                        continue
                    for key in peer.keys:
                        if not key.valid or key.nullable or len(key.columns)!=1:
                            continue
                        y, = key.columns
                        if (y in peer.synthetic or _parts(y)!=_parts(x)
                                or not _compatible(labels.type,peer.index.data[y].type)):
                            continue
                        j = measure(virtual,peer,((x,y),))
                        if j and j.kind=="STRICT_FK":
                            period_links.append(replace(j,left_layout=b.id,reasons=("PERIOD",)))
        plan = rel.diagnostics.get("transpose")
        if not plan:
            yield from period_links
            continue
        y = plan.attributes[0]
        stem = identifier_role(y)
        if not stem or not stem.stem or y in rel.synthetic:
            yield from period_links
            continue
        anchors = []
        with ColumnarIndex({y:pa.array(plan.keys)},con=rel.index.con) as idx:
            if not idx.unique_pli((y,)):
                yield from period_links
                continue
            virtual = replace(rel,index=idx,keys=(),layouts=(),fields={y:None})
            for peer in relations:
                if peer is rel:
                    continue
                for x in peer.columns:
                    role = identifier_role(x)
                    if (not role or not role.stem or x in peer.synthetic|peer.suppressed
                            or not _compatible(peer.index.data[x].type,idx.data[y].type)
                            or _conflict(peer,x,rel,y)):
                        continue
                    a,b = tuple(map(_singular,role.stem)),tuple(map(_singular,stem.stem))
                    if a!=b and (len(plan.attributes)==2 or not _contains(a,b)):
                        continue
                    j = measure(peer,virtual,((x,y),))
                    if j and j.kind=="STRICT_FK" and j.matched_distinct>=EXTERNAL_ANCHOR_KEYS:
                        anchors.append(j)
        if anchors and not period_links:
            ev = rel.context.evidence("TRANSPOSE_LAYOUT",plan.program)
            bundle = Bundle("TRANSPOSE_TABLE",(),rel.columns,0,("EXTERNAL_ANCHOR",),plan,(ev,))
            rel.bundles = (bundle,*rel.bundles)
            for j in anchors:
                yield replace(j,right_layout=bundle.id,reasons=("EXTERNAL_ANCHOR",))
        elif not anchors:
            yield from period_links


def _member_support(left,right,j,cache):
    """Factor exact member histograms once per projected key, including empty members."""
    m,n = len(left.members),len(right.members)
    if not 1<m*n<=MEMBER_PAIR_LIMIT:
        return
    def grouped(rel,cols,guard=None):
        key = rel.id,cols,guard
        if key not in cache:
            if len(rel.members)==1:
                freq = rel.index.frequencies(cols,guard).frequencies
                cache[key] = freq.append_column("member",pa.repeat(0,len(freq)))
            else:
                from ..verify.indexes import key_sql, nonnull
                parts = []
                for i,t in enumerate(rel.members):
                    data = t.scan((*cols,guard[0]) if guard and guard[0] not in cols else cols)
                    if guard:
                        col,value = guard
                        data = data.filter(pc.equal(data[col],value))
                    with bindings(rel.index.con,data=data) as (name,):
                        sql = f"SELECT {key_sql(cols)},count(*) freq,{i} AS member FROM {name} WHERE {nonnull(cols)} GROUP BY ALL"
                        parts.append(rel.index.con.sql(sql).to_arrow_table())
                cache[key] = pa.concat_tables(parts,promote_options="permissive")
        return cache[key]
    a,b = (tuple(x) for x in zip(*j.pairs))
    on = ",".join(f"k{i}" for i in range(len(a)))
    con = left.index.con
    with bindings(con,l=grouped(left,a,j.guard),r=grouped(right,b)) as (lhs,rhs):
        rows = con.execute(f"""SELECT l.member,r.member,count(*),sum(l.freq*r.freq),max(l.freq),max(r.freq)
            FROM {lhs} l JOIN {rhs} r USING ({on}) GROUP BY 1,2""").fetchall()
    observed = {(i,k):(d,p,u,v) for i,k,d,p,u,v in rows}
    matrix = []
    for i,l in enumerate(left.members):
        for k,r in enumerate(right.members):
            d,p,u,v = observed.get((i,k),(0,0,0,0))
            matrix.append(dict(left=l.locator,right=r.locator,distinct=d,pairs=p,left_max=u,right_max=v,
                               supported=bool(p or not l.rows or not r.rows)))
    if sum(x["pairs"] for x in matrix)!=j.stats.pairs:
        raise ValueError("member frequency conservation failed")
    ctx = min((left.context,right.context),key=lambda c:_RANK[c.completeness])
    return ctx.evidence("MEMBER_SUPPORT",dict(columns=j.pairs,matrix=matrix),
                        anchors=(left.context.root,right.context.root))


def _shadow(relations):
    """Local counterexamples only. No new physical keys or solver values."""
    for right in relations:
        if not right.index.rows or right.index.rows>100_000:
            continue
        repeated = [c for c,p in right.profiles.items() if not p["nulls"] and 1<p["ndv"]<p["n"]
                    and c not in right.synthetic|right.suppressed]
        repeated.sort(key=lambda c:(not identifier(c),c))
        budget = SHADOW_PROBES
        for left in relations:
            if left is right or not budget or not left.index.rows:
                continue
            shared = [c for c in repeated if c in left.profiles and c not in left.synthetic|left.suppressed
                      and _compatible_columns(left,c,right,c)]
            for x in shared:
                if not budget or not identifier(x) or left.id>=right.id:
                    continue
                p = left.profiles[x]
                if 1<p["ndv"]<p["n"]:
                    budget -= 1
                    s = equality_join(left.index,right.index,(x,),(x,))
                    lf = left.index.frequencies((x,)).frequencies
                    rf = right.index.frequencies((x,)).frequencies
                    repeated_left = lf.filter(pc.greater(lf["freq"],1))["k0"]
                    repeated_right = rf.filter(pc.greater(rf["freq"],1))["k0"]
                    if (s.multi and len(repeated_left) and
                            pc.any(pc.is_in(repeated_left,value_set=repeated_right)).as_py()):
                        right.shadow.append(dict(kind="DOMAIN_ASSOCIATION",left=left.id,columns=[x],
                            pairs=s.pairs,fanout=s.max_fanout,coverage=float(s.ind_row),grain="occurrence_pair"))
            if len(shared)<SHADOW_WIDTH or not any(map(identifier,shared)):
                continue
            for key in combinations(shared[:SHADOW_PROBES],SHADOW_WIDTH):
                if not budget:
                    break
                if any(k.valid and not k.nullable and set(k.columns)<=set(key) for k in right.keys):
                    continue
                budget -= 1
                seed = key[:-1]
                if right.index.unique_pli(seed):
                    continue
                differences = difference_sets(right.index,seed,limit=32)
                if not differences or not all(key[-1] in d for d in differences):
                    continue
                if minimal_ucc(right.index,key):
                    s = equality_join(left.index,right.index,key,key)
                    right.shadow.append(dict(kind="WIDTH_4",left=left.id,columns=key,scope=right.context.scope,
                        minimal=True,witnesses=len(differences),pairs=s.pairs,orphans=s.zero-s.nulls,
                        coverage=float(s.ind_row or 0),distinct_coverage=float(s.ind_key or 0)))


def _shared_role(left, a, right, b):
    """Prove namespace compatibility without joining two repeated bags."""
    x,y = a.column,b.column
    if family(left.fields[x])!=family(right.fields[y]):
        return
    ctx = replace(left.context,completeness=min(left.context.completeness,
                  right.context.completeness,key=_RANK.get))
    anchors = [left.fields[x].id,right.fields[y].id]
    matches = None
    if left.index.rows and right.index.rows:
        col,peer = left.index.data[x],right.index.data[y]
        if col.type!=peer.type:
            return
        local,foreign = pc.unique(col),pc.unique(peer)
        overlap = pc.filter(local,pc.is_in(local,value_set=foreign))
        matches = len(overlap)
        if matches<2 or matches*10<9*min(len(local),len(foreign)):
            return
        # A shared label must agree on every key that the two sources share.
        descriptive = False
        for name in a.descriptions:
            for other in b.descriptions:
                if tokens(name)[-1:]!=tokens(other)[-1:]:
                    continue
                lhs,rhs = left.index.data[name],right.index.data[other]
                if lhs.type!=rhs.type:
                    continue
                lvalue = pc.take(lhs,pc.index_in(overlap,value_set=col))
                rvalue = pc.take(rhs,pc.index_in(overlap,value_set=peer))
                if pc.any(pc.not_equal(lvalue,rvalue)).as_py():
                    return
                if pc.count_distinct(lvalue).as_py()>=2:
                    anchors.extend([left.fields[name].id,right.fields[other].id])
                    descriptive = True
        if not descriptive and (matches<3 or left.profiles[x]["integer"] and
                                 _dense_range(local) and _dense_range(foreign)):
            return
    elif not (left.ddl and right.ddl and tokens(x)==tokens(y)):
        return
    return ctx.evidence("SHARED_ID_DOMAIN",dict(columns=[x,y],peer=right.context.root,overlap=matches),
                        anchors=tuple(anchors),valid=True if matches is not None else None)


_PAIRS = (("parent","child"),("source","target"),("from","to"),("origin","destination"),
          ("predecessor","successor"),("left","right"),("start","end"))


def _acyclic(rel,x,y):
    """One pass over paired IDs, with no cartesian expansion."""
    from graphlib import CycleError, TopologicalSorter
    if not rel.index.rows:
        return True
    lhs,rhs = rel.index.data[x],rel.index.data[y]
    if lhs.type!=rhs.type:
        return False
    # Memory tracks distinct edges, even on a long history of repetitions.
    predecessors = defaultdict(set)
    for start in range(0,len(lhs),8192):
        for a,b in zip(lhs.slice(start,8192).to_pylist(),rhs.slice(start,8192).to_pylist()):
            if a==b:
                return False
            predecessors[b].add(a)
    try:
        TopologicalSorter(predecessors).prepare()
    except CycleError:
        return False
    return True


def _endpoints(rel,roles,blocked):
    """Project a sparse set of co-located roles, never all pairs of fields."""
    paired = {}
    directions = defaultdict(list)
    for role in roles:
        if len(role.qualifier)==1:
            directions[role.stem,role.qualifier[0]].append(role.column)
    for first,second in _PAIRS:
        for (stem,direction),sources in directions.items():
            if direction!=first or not (targets:=directions.get((stem,second))):
                continue
            if len(sources)!=1 or len(targets)!=1:
                continue
            x,y = sources[0],targets[0]
            if _acyclic(rel,x,y):
                paired[x] = y
            else:
                blocked.update((x,y))
    roles = [r for r in roles if r.column not in blocked]
    qualified = {c for pair in paired.items() for c in pair}
    bare_pair = len(roles)==2 and all(r.stem and not r.qualifier and
        not set(r.stem)&{"status","flag","type","kind","category"} for r in roles)
    endpoints = [r for r in roles if r.column in qualified or r.descriptions or r.shared or bare_pair]
    if len(endpoints)<2:
        return
    keys = [r.column for r in endpoints]
    counts = Counter(a for r in endpoints for a in r.descriptions)
    attrs = tuple(counts)
    # On observed rows each bound description has passed an exact FD.
    # A schema-only suggestion must leave the original row attributes intact.
    dependent = {a for a,n in counts.items() if n==1} if rel.index.rows else set()
    payload = [c for c in rel.columns if c not in keys and c not in dependent]
    if not paired and len(keys)==2 and (not enabled("ma") or not payload
                                       or all(r.shared or r.descriptions for r in endpoints)):
        paired[keys[0]] = keys[1]
    if enabled("ma") and not paired and not any(r.descriptions or r.shared for r in endpoints):
        return
    detail = [dict(column=r.column,stem=r.stem,qualifier=r.qualifier,descriptions=r.descriptions,
                   shared=[k for k,_ in r.shared]) for r in endpoints]
    anchors = tuple(rel.fields[c].id for c in (*keys,*attrs))
    ev = rel.context.evidence("LOGICAL_ENDPOINTS",
        dict(endpoints=detail,pairs=list(paired.items()),payload=payload,rows=rel.index.rows or None),
        anchors=anchors,valid=True if rel.index.rows else None)
    from .bundles import Bundle
    witnesses = tuple(dict.fromkeys(e for r in endpoints for _,e in r.shared))
    return Bundle("SAME_ROW_RELATION",tuple(keys),attrs,0,("IDENTIFIER_STRUCTURE","SAME_ROW"),
                  evidence=(ev,*witnesses))


def discover_logical(relations, joins):
    """Keep repeated business IDs outside the UCC/IND search space."""
    from .keys import keyless, logical_roles, logical_subject
    groups = defaultdict(list)
    existing = {(j.left,x) for j in joins if j.declared or j.kind=="STRICT_FK" and j.alignment>=6
                for x,_ in j.pairs}
    roles = {}
    for rel in relations:
        if not keyless(rel):
            continue
        roles[rel.id] = tuple(a for a in logical_roles(rel) if (rel.id,a.column) not in existing)
        for role in roles[rel.id]:
            if role.stem:
                groups[role.stem].append((rel,role))
    for rel in relations:
        if rel.id not in roles:
            continue
        validated = []
        for a in roles[rel.id]:
            for right,b in groups.get(a.stem,()):
                if right is rel or a.qualifier!=b.qualifier:
                    continue
                if evidence:=_shared_role(rel,a,right,b):
                    a = replace(a,shared=((right.context.root,evidence),))
                    break
            validated.append(a)
        rel.logical = logical_subject(rel,validated)
        valid = {a.column for a in validated}
        blocked = {c for c in rel.columns if c not in valid and identifier_role(c)}
        endpoints = _endpoints(rel,validated,blocked)
        # A contradictory role cannot re-enter via a weaker template. Keep
        # unrelated projections and templates from independent pairs.
        covered = set(endpoints.key) if endpoints else set()
        keep = (b for b in rel.bundles if b.mode!="SAME_ROW_RELATION" or
                (blocked.isdisjoint(b.key) and not set(b.key)<=covered))
        rel.bundles = (endpoints,*keep) if endpoints else tuple(keep)
