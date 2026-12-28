"""Wide-table alternatives. Never throw away the direct physical occurrence view."""
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations

import numpy as np
import pyarrow as pa

from ..canonical import digest
from ..v16_flags import enabled
from ..config import APPROX_FD_ERROR, BUNDLE_CANDIDATES, NON_NULL_ROWS, REPEATED_GROUPS, REPEAT_SUPPORT
from ..ir import EvidenceState
from ..solver.factors import coding_gain, structure_bits
from ..verify.indexes import ColumnarIndex
from ..verify.structural import NON_NULL_SUPPORT, fd
from .keys import identifier, tokens


@dataclass(frozen=True,slots=True)
class Bundle:
    mode: str
    key: tuple
    attributes: tuple
    gain: int
    support: tuple
    layout: object = None
    evidence: tuple = ()
    projections: tuple = ()

    @property
    def id(self):
        if self.projections:
            return "b"+digest(tuple((p.key,p.attributes) for p in self.projections))[:16]
        return "b"+digest((self.mode,self.key,self.attributes,self.layout.program if self.layout else None))[:16]

    def supported(self,references):
        if self.mode!="ENTITY_PROJECTION":
            return True
        dependent = set(self.attributes)-set(self.key)
        return bool(dependent or frozenset(self.key) in references or
                    any(e.state=="DECLARED" and e.test in ("DDL_ENTITY","DOC_ENTITY") for e in self.evidence))


def _joint(parts):
    return Bundle("ENTITY_PROJECTIONS",tuple(k for b in parts for k in b.key),
                  tuple(a for b in parts for a in b.attributes),sum(b.gain for b in parts),
                  parts[0].support,evidence=tuple(e for b in parts for e in b.evidence),projections=tuple(parts))


def joint_projections(bundles,rows):
    """Enumerate equal-coverage alternatives only in the bounded projection domain."""
    if any(b.layout or "SAME_ROW" in b.support for b in bundles):
        return bundles
    parts = [b for b in bundles if b.mode=="ENTITY_PROJECTION" and b.gain>0
             and "IDENTIFIER_STRUCTURE" in b.support and b.evidence
             and all(e.state==EvidenceState.VERIFIED_INSTANCE and e.support==(rows,rows) for e in b.evidence)]
    if len(parts)<2:
        return bundles

    def disjoint(group):
        seen = set()
        for b in group:
            if not seen.isdisjoint(b.key) or not seen.isdisjoint(b.attributes):
                return False
            seen.update(b.key)
            seen.update(b.attributes)
        return True

    if disjoint(parts):
        joint = _joint(parts)
        return tuple(joint if b is parts[0] else b for b in bundles if b not in parts[1:])
    if enabled("ma") and len(parts)==len(bundles)<=BUNDLE_CANDIDATES:
        # Do not break ties by enumeration order or truncate a competing set.
        for size in range(len(parts)-1,1,-1):
            alternatives = [group for group in combinations(parts,size) if disjoint(group)]
            if alternatives:
                if len(alternatives)<=BUNDLE_CANDIDATES:
                    return tuple(_joint(group) for group in alternatives)
                break
    return bundles


def _roles(names):
    """Repeated prefix/suffix templates with a distinct identity column in each role."""
    groups = defaultdict(dict)
    for name in names:
        words = tokens(name)
        if len(words)>1:
            groups["prefix",words[0]][words[1:]] = name
            groups["suffix",words[-1]][words[:-1]] = name
    for (side,a),left in groups.items():
        for (direction,b),right in groups.items():
            if side!=direction or a>=b:
                continue
            common = sorted(left.keys() & right.keys())
            keys = [role for role in common if identifier("_".join(role))]
            if keys and len(common)>=2:
                k = keys[0]
                yield (left[k],right[k]),tuple(g[role] for g in (left,right) for role in common if role!=k)


def _eligible(rel):
    index = rel.index
    profiles = rel.profiles
    fields = [x for x in rel.columns if x in profiles and x not in rel.suppressed]
    keys = {k.columns[0] for k in rel.keys if len(k.columns)==1}
    for pos,x in enumerate(fields):
        p = profiles[x]
        if (x in keys or p["ndv"]<REPEATED_GROUPS or p["n"]<NON_NULL_ROWS
                or p["ndv"]>p["n"]*(1-REPEAT_SUPPORT/2)):
            continue
        marked = identifier(x)
        if not marked and (p["integer"] or not (pa.types.is_string(index.data[x].type) or pa.types.is_large_string(index.data[x].type))):
            continue
        if not marked and (p["ndv"]<3 or len(fields)<4):
            continue
        role = tokens(x)[:-1]
        others = sorted((v for v in fields if v!=x and v not in keys and profiles[v]["ndv"]>1),
                        key=lambda v:(not (role and tokens(v)[:len(role)]==role),abs(fields.index(v)-pos),v))
        if others:
            yield x,others[:BUNDLE_CANDIDATES],marked


def _supported(stat):
    return (stat.nonnull_rows>=NON_NULL_ROWS and stat.repeated_groups>=REPEATED_GROUPS
            and stat.repeat_support>=REPEAT_SUPPORT and stat.epsilon<=APPROX_FD_ERROR)


def _projections(rel):
    index = rel.index
    candidates = list(_eligible(rel))
    if not candidates:
        return
    # The small probe ranks opportunities only. All reported errors and gains use full counts.
    probe = index
    if index.rows>4096:
        pos = np.linspace(0,index.rows-1,4096,dtype=np.int64)
        probe = ColumnarIndex(index.data.take(pos),con=index.con)
    try:
        for x,others,marked in candidates:
            attributes,observations = [],[]
            gain = 0
            for y in others:
                if probe is not index:
                    rough = fd(probe,(x,),y)[NON_NULL_SUPPORT]
                    if rough.epsilon is None or rough.epsilon>APPROX_FD_ERROR*2:
                        continue
                stat = fd(index,(x,),y)[NON_NULL_SUPPORT]
                if not _supported(stat):
                    continue
                # A nearly unique descriptive column can look predictive
                # because singleton groups dilute errors in the repeated rows.
                # A bare label needs an actual dependency to supply identity.
                if not marked and stat.errors:
                    continue
                gain += coding_gain(stat.rows,stat.groups,[(stat.value_ndv,stat.errors)])
                attributes.append(y)
                observations.append(rel.context.evidence("APPROX_FD",(x,y,stat.policy,stat.errors),
                                    support=(stat.rows-stat.errors,stat.rows)))
            if len(attributes)<(1 if marked else 2) or len(attributes)+1>=len(rel.fields):
                continue
            # A non-ID determinant needs a repeated dependent bundle as a second signal.
            support = ("APPROX_FD","IDENTIFIER_STRUCTURE" if marked else "REPEATED_BUNDLE")
            added = [{"op":"PROJECT","key":rel.columns.index(x),
                      "attributes":[rel.columns.index(a) for a in attributes]}]
            yield Bundle("ENTITY_PROJECTION",(x,),tuple(attributes),gain-structure_bits(added),
                         support,evidence=tuple(observations))
    finally:
        if probe is not index:
            probe.close()


def discover_bundles(rel):
    options = []
    for layout in rel.layouts:
        cols = tuple(rel.columns[i] for group in layout.groups for i in group)
        ev = rel.context.evidence("LAYOUT",(layout.kind,cols))
        options.append(Bundle("UNPIVOT_PERIOD_GROUP",(),cols,-structure_bits(layout.program),
                              ("REPEATED_BUNDLE",),layout,(ev,)))
    for key,attrs in _roles(rel.columns):
        ev = rel.context.evidence("ROLE_TEMPLATE",(key,attrs))
        options.append(Bundle("SAME_ROW_RELATION",key,attrs,-structure_bits((key,attrs)),
                              ("IDENTIFIER_STRUCTURE","REPEATED_BUNDLE"),evidence=(ev,)))
    options.extend(_projections(rel))
    options.sort(key=lambda b:(b.mode=="ENTITY_PROJECTION",-b.gain,b.id))
    if len(options)>BUNDLE_CANDIDATES:
        rel.pruned["BUNDLE_LIMIT"] = len(options)-BUNDLE_CANDIDATES
    return tuple(options[:BUNDLE_CANDIDATES])
