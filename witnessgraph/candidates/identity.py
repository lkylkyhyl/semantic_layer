"""Physical witnesses for keys, member-local namespaces and participant roles."""
from itertools import combinations
from time import monotonic

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from ..config import MAX_UCC_WIDTH
from ..ir import Completeness, EvidenceState
from ..recovery.folding import path_template
from ..verify.structural import minimal_ucc
from .keys import identifier_role


def _blank(data):
    if pa.types.is_dictionary(data.type):
        data = pc.dictionary_decode(data)
    return (pa.types.is_string(data.type) or pa.types.is_large_string(data.type)) and pc.any(
        pc.equal(pc.utf8_trim_whitespace(data),"")).as_py()


def wide_keys(index, columns, stats, known, *, width=6, probes=32, seconds=.5):
    """CEGIS on a bounded role vocabulary, in increasing hitting-set size.

    Every retained difference set comes from two real occurrences. Supersets
    of a known UCC cannot be minimal. Neither a probe nor a budget exit is a
    positive witness. Bound the work of a single uninterruptible sort too.
    """
    start = monotonic()
    if index.rows > 250_000:
        return
    roles = [k for k in columns if identifier_role(k) and not stats[k]["blank"]
             and not stats[k]["nulls"] and k not in index.missing][:12]
    if len(roles) <= MAX_UCC_WIDTH:
        return
    roles = [k for k in roles if not _blank(index.domain(k))]
    if len(roles) <= MAX_UCC_WIDTH:
        return
    codes = {k:index.column(k).codes.to_numpy() for k in roles}
    constraints = []
    for size in range(1, min(width, 6, len(roles)) + 1):
        for key in combinations(roles, size):
            if probes <= 0 or monotonic() - start >= seconds:
                return
            if any(k.issubset(key) for k in known) or any(d.isdisjoint(key) for d in constraints):
                continue
            probes -= 1
            order = np.lexsort(tuple(codes[k] for k in key))
            equal = np.ones(len(order)-1, dtype=bool)
            for k in key:
                equal &= np.diff(codes[k][order]) == 0
            collisions = np.flatnonzero(equal)
            if not len(collisions):
                if size > MAX_UCC_WIDTH and minimal_ucc(index, key) and monotonic() - start < seconds:
                    yield key
                continue
            for pos in collisions[:32]:
                a,b = order[pos:pos+2]
                diff = frozenset(k for k in roles if codes[k][a] != codes[k][b])
                if not diff:
                    return
                if diff not in constraints:
                    constraints.append(diff)


def member_identity(rel):
    """Prove local keys separately. Never add them to the union's UCC domain."""
    members = rel.members
    if (len(members) < 2 or rel.context.completeness != Completeness.COMPLETE
            or any(not m.rows for m in members)):
        return
    first = members[0]
    if any((m.names,m.types,m.units) != (first.names,first.types,first.units) for m in members):
        return
    common_name = len({path_template(m.source.path) for m in members}) == 1
    roles = []
    for col in rel.columns:
        role = identifier_role(col)
        if (not role or role.qualifier or not (common_name or role.stem)
                or col in rel.synthetic | rel.suppressed or rel.profiles.get(col,{}).get("blank",True)):
            continue
        data = rel.index.data[col]
        if data.null_count or any(col in m.tags.get("missing",{}) for m in members):
            continue
        if _blank(data):
            continue
        roles.append(col)
    if not roles or len(roles)>8:
        return
    # Member boundaries are those of the original ordered UNION ALL.
    chunks = []
    offset = 0
    for member in members:
        chunks.append(rel.index.data.slice(offset,member.rows))
        offset += member.rows
    def unique(chunk,key):
        if len(key)==1:
            return pc.count_distinct(chunk[key[0]]).as_py()==chunk.num_rows
        return chunk.select(key).group_by(list(key)).aggregate([]).num_rows==chunk.num_rows
    candidates = []
    remaining = 32
    for width in range(1,min(MAX_UCC_WIDTH,len(roles))+1):
        for key in combinations(roles,width):
            if not remaining:
                return
            remaining -= 1
            if all(unique(chunk,key) for chunk in chunks):
                candidates.append(key)
        if candidates:
            break
    if len(candidates)!=1:
        return
    key, = candidates
    return rel.context.evidence("MEMBER_IDENTITY",dict(key=key, members=[
        dict(locator=m.locator, rows=m.rows) for m in members]), support=(rel.index.rows,rel.index.rows),
        anchors=tuple(rel.fields[c].id for c in key))


def participant_paths(rel, joins):
    """Only project a pair distinguished independently of its co-occurrence."""
    from .joins import _PAIRS
    from .keys import tokens

    if rel.context.completeness not in (Completeness.COMPLETE,Completeness.SAMPLE):
        return
    directions = [tokens(j.source_cols[0]) for j in joins if len(j.source_cols)==1]
    for a,b in combinations(joins,2):
        if any(not j.declared or j.guard or j.left==j.right or j.kind!="STRICT_FK"
               or not j.stats or j.stats.pairs<=0 or j.stats.nulls or j.stats.zero or j.stats.multi
               or j.evidence[-1].completeness not in (Completeness.COMPLETE,Completeness.SAMPLE)
               or j.evidence[-1].state not in (EvidenceState.VERIFIED_INSTANCE,EvidenceState.SUPPORTED)
               for j in (a,b)):
            continue
        left,right = set(a.source_cols),set(b.source_cols)
        if not left.isdisjoint(right):
            continue
        # A declared participant-pair key (possibly within a larger relation)
        # or complementary directed roles can ground the existential path.
        if any(k.declared and k.valid and not k.nullable and set(k.columns)==left|right for k in rel.keys):
            yield a,b,"DECLARED_PAIR_KEY"
            continue
        if len(left)==len(right)==1:
            x,y = tokens(a.source_cols[0]),tokens(b.source_cols[0])
            for start,end in _PAIRS:
                if any(sum(token in words for words in directions)!=1 for token in (start,end)):
                    continue
                if start in x and end in y:
                    yield a,b,"DIRECTED_ROLES"
                    break
                if start in y and end in x:
                    yield b,a,"DIRECTED_ROLES"
                    break
