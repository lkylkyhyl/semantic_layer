"""Typed role, value-domain and composite proposals, verified on exact key frequencies."""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import lru_cache
from itertools import product
import re

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from ..canonical import digest
from ..config import JOIN_CANDIDATES, MAX_JOIN_WIDTH
from ..ir import Completeness as C, SourceBindingKind as Binding
from ..registry import _RANK
from ..runtime.typecheck import family
from ..solver.factors import cardinality_factor, cardinality_states
from ..verify.replay import fk_domain
from ..verify.structural import _compatible, equality_join
from .keys import identifier, identifier_role, tokens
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

    @property
    def source_cols(self):
        return tuple(a for a,_ in self.pairs)

    @property
    def id(self):
        return "j"+digest((self.left,self.right,self.pairs,self.match))[:16]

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


def measure(left,right,pairs,*,declared=False,match="SIMPLE",reference=True):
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
    level = min(left.context.completeness,right.context.completeness,key=_RANK.get)
    if left.index.rows and right.index.rows:
        stats = equality_join(left.index,right.index,a,b)
    if match=="FULL" and left.index.rows:
        _,invalid = fk_domain(left.index.data,a,match)
        partial = int(invalid.sum())
    lf = left.index.frequencies(a) if stats else None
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
    if valid is False and right.context.completeness!=C.COMPLETE:
        valid = None
    ctx = replace(left.context,completeness=level)
    claim = (right.context.root,pairs,match)
    alignment = max(_match(x,y,right.name,left.id==right.id) for x,y in pairs)
    support = (stats.left_rows-stats.zero,stats.left_rows-stats.nulls) if stats else None
    # A partial-null tuple refutes FULL on the referencing side alone.
    if partial:
        evidence = [left.context.evidence("MATCH_FULL",(claim,partial),valid=False)]
    else:
        inclusion = dict(right=right.context.root,columns=pairs,match=match,kind=kind,alignment=alignment,
                         target_unique=unique,matched_distinct=matched,target_distinct=rf.ndv if rf else 0)
        if stats:
            coverage = float(stats.ind_row) if stats.ind_row is not None else None
            inclusion.update(orphans=stats.zero-stats.nulls,nulls=stats.nulls,source_distinct=lf.ndv,
                             coverage=coverage,ind_row=coverage,matched_rows=support[0],non_null_rows=support[1],
                             ind_key=float(stats.ind_key) if stats.ind_key is not None else None)
        evidence = [ctx.evidence("IND",inclusion,anchors=(ctx.root,right.context.root),valid=valid,support=support)]
    if stats:
        measured = ctx.evidence("KEY_FREQ",dict(left=ctx.root,right=right.context.root,
            columns=pairs,pairs=stats.pairs,zero=stats.zero,multi=stats.multi,rows=stats.left_rows),
            anchors=(ctx.root,right.context.root))
        evidence.insert(0,measured)
    if declared and ctx.schema:
        evidence.insert(0,ctx.evidence("DDL_FK",claim,declared=True))
    return Join(left.id,right.id,pairs,stats,states,tuple(evidence),declared,match,partial,reference,
                kind,matched,rf.ndv if rf else 0,unique,alignment,bool(declared_u[1]))


@lru_cache(maxsize=16384)
def _words(name):
    word = "".join(tokens(name))
    return word if word.endswith(("ss","us","is","ies")) else word.removesuffix("s")


@lru_cache(maxsize=32768)
def _match(source,target,table,self_ref):
    x,y,t = _words(source),_words(target),_words(table)
    if not x or not y or self_ref and x==y:
        return 0
    if x==y:
        if x in {"id","key","name","value","number","index","code","column000"}:
            return 0
        return 9 if x in (t+"id",t+"code",t+"key") else 6
    if y in ("id","key","code","name","number","pid","uid") or identifier(target):
        if x in (t,t+"id",t+"key",t+"code",t+y):
            return 9
        if self_ref and x.endswith("id") and y=="id" and x!="id":
            return 4
    if identifier(target) and len(y)>3 and re.sub(r"\d+$","",x)==y:
        return 7
    # Match complete entity stems, including a numbered or qualified role on
    # either side of the stem. A substring inside an unrelated word is not a role.
    if not self_ref and (identifier(target) or y in ("id","key","code")):
        parts = tuple(_words(w) for w in tokens(source))
        if (role:=identifier_role(source)) and role.stem and role.qualifier:
            stem = _words("_".join(role.stem))
            if stem==t or len(tokens(target))>1 and stem==_words("_".join(tokens(target)[:-1])):
                return 8
        stems = [t]
        if len(tokens(target))>1:
            stems.append(_words("_".join(tokens(target)[:-1])))
        for stem in stems:
            if len(stem)<2 or stem in {"id","key","code","name","ref","number"}:
                continue
            if (stem in parts or re.sub(r"\d+$","",x)==stem or x.endswith(stem+"id")
                    or x.endswith(stem+"key")):
                return 8 if stem==t else 5
    if len(y)>3 and x.endswith(y) and identifier(target):
        return 5
    return 0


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
        if k not in right.fields:
            return ()
        candidates = []
        for x in left.columns:
            if x in left.suppressed:
                continue
            priority = _match(x,k,right.name,left.id==right.id)
            if priority==5 and _words(x)==_words(left.name) and not identifier(x):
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
                if col in rel.suppressed or p["ndv"]<MIN_MATCHED_KEYS:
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
        interval = profile.get("integer") and _dense_range(field)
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
                # Reused local surrogate namespaces (including opaque text
                # IDs) do not imply reciprocal foreign keys. Qualified roles
                # and independent declarations still use the name/DDL paths.
                if (_words(x) in {"id","key","uuid","identifier"} and _words(x)==_words(col)
                        and any(k.columns==(x,) and k.valid for k in left.keys)):
                    continue
                collision = False
                if left.profiles[x]["integer"] and interval:
                    # Surrogate sequences on two tables and short ordinal
                    # ranges included in a larger sequence are negative controls.
                    if identifier(x) and any(k.columns==(x,) and k.valid for k in left.keys):
                        continue
                    if len(sample)<n:
                        numbers = [int(v) for v in sample.to_pylist() if re.fullmatch(r"[+-]?[0-9]+",str(v))]
                        if numbers:
                            span = max(numbers)-min(numbers)+1
                            collision = (span*2<n and span<=4*len(numbers)
                                         or span==len(numbers) and span*5<4*n)
                yield left,((x,col),),collision


def _refinements(right,relations):
    """Recover minimal two-column keys missed by the bounded global UCC search.

    Restrict this pass to repeated identifiers and a co-occurring attribute
    on a source with the same role. Normal composite keys use _proposals too.
    """
    if not (right.pruned.get("PRUNED_WIDTH") or right.pruned.get("PRUNED_BUDGET")):
        return
    known = [set(k.columns) for k in right.keys if k.valid and not k.nullable]
    repeated = [x for x,p in right.profiles.items() if x not in right.suppressed and not p["nulls"]
                and 1<p["ndv"]<p["n"] and {x} not in known]
    tried = set()
    for x in repeated:
        if not identifier(x):
            continue
        for left in relations:
            if left is right or not _proposals(left,right,(x,)):
                continue
            shared = [y for y in repeated if y!=x and y in left.fields and y not in left.suppressed
                      and right.profiles[x]["ndv"]*right.profiles[y]["ndv"]>=right.profiles[x]["n"]]
            for y in sorted(shared,key=lambda col:(not identifier(col),col))[:JOIN_CANDIDATES]:
                key = frozenset((x,y))
                if key in tried or key in known:
                    continue
                tried.add(key)
                if right.index.unique_pli((x,y)):
                    yield (x,y)


def discover_joins(relations):
    """Declarations survive all inferred-width and candidate-count bounds."""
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
            item = measure(left,right,pairs,declared=True,match=fk.match)
            if item:
                out.append(item)
                seen.add((left.id,right.id,pairs))
    protected = {(j.left,frozenset(j.source_cols)) for j in out}
    declared_paths = defaultdict(list)
    for j in out:
        declared_paths[j.left,j.right].append(set(j.pairs))
        declared_paths[j.right,j.left].append({(b,a) for a,b in j.pairs})
    probes = _DomainProbes(relations)

    def consider(left,right,pairs,*,value_only=False,collision=False):
        role = left.id,frozenset(a for a,_ in pairs)
        key = left.id,right.id,pairs
        if role in protected or key in seen:
            return
        if value_only and any(aggregate(x) and identifier(y) for x,y in pairs):
            # A quantity inside an identifier's numeric range is not a
            # reference. Declarations and independently aligned roles remain.
            return
        seen.add(key)
        # A shard can make every part of a composite FK look individually
        # unique. Do not duplicate the declaration or reverse its projection.
        if any(set(pairs)<=path for path in declared_paths.get((left.id,right.id),())):
            return
        candidate = measure(left,right,pairs)
        if not candidate:
            return
        stats = candidate.stats
        if stats is None or not stats.pairs or stats.ind_row<Fraction(1,2):
            left.pruned["LOW_INCLUSION"] = left.pruned.get("LOW_INCLUSION",0)+1
            return
        if value_only and (candidate.kind=="UNVERIFIED" or candidate.matched_distinct<MIN_MATCHED_KEYS or collision):
            return
        out.append(candidate)
        # A shorter projection with duplicates is a replayable counterexample,
        # not an alternative way to publish the refined key.
        if len(pairs)>1:
            for pair in pairs:
                short_key = left.id,right.id,(pair,)
                if (not identifier(pair[1]) or short_key in seen
                        or (left.id,frozenset((pair[0],))) in protected):
                    continue
                seen.add(short_key)
                short = measure(left,right,(pair,))
                if short and short.fanout:
                    out.append(short)

    for right in relations:
        targets = [k.columns for k in right.keys if k.valid and not k.nullable and len(k.columns)<=MAX_JOIN_WIDTH]
        targets.extend(_refinements(right,relations))
        for target in targets:
            for left in relations:
                for pairs in _proposals(left,right,target):
                    consider(left,right,pairs)
            if len(target)==1 and not right.suppressed.intersection(target):
                for left,pairs,collision in probes.sources(right,target[0]):
                    consider(left,right,pairs,value_only=True,collision=collision)
    return tuple(out)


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
    if not paired and len(keys)==2:
        paired[keys[0]] = keys[1]
    counts = Counter(a for r in endpoints for a in r.descriptions)
    attrs = tuple(counts)
    # On observed rows each bound description has passed an exact FD.
    # A schema-only suggestion must leave the original row attributes intact.
    dependent = {a for a,n in counts.items() if n==1} if rel.index.rows else set()
    payload = [c for c in rel.columns if c not in keys and c not in dependent]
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
