"""Closed descriptions of entity populations and the direct inheritance order."""
from collections import defaultdict
from graphlib import TopologicalSorter
from itertools import combinations


def concepts(incidence):
    """Enumerate closed nonempty intents locally, without a global powerset."""
    extents = defaultdict(set)
    for entity,features in incidence.items():
        for feature in features:
            extents[feature].add(entity)
    # Every supported conjunction occurs within at least one entity's signature.
    seen = set()
    for features in incidence.values():
        for size in range(1,len(features)+1):
            for terms in combinations(sorted(features),size):
                extent = frozenset.intersection(*(frozenset(extents[t]) for t in terms))
                if extent in seen:
                    continue
                seen.add(extent)
                intent = frozenset.intersection(*(frozenset(incidence[e]) for e in extent))
                yield intent,extent


def lattice(entities, signatures):
    """Charge for one shared definition and a membership per independent subject."""
    data,owners,strong = {},{},set()
    for name,(owner,s) in sorted(signatures.items()):
        if name not in entities or not s.get("facets"):
            continue
        key = entities[name][0]["concept"]
        roles = {(role,tuple(s["group"]) if role=="participant association" else ())
                 for role in s["facets"]}
        # An entity assembled from members can assert only their common facets.
        data[key] = data.get(key,roles)&roles
        owners[key] = owner
        if s["strong"]:
            strong.add(key)
    accepted = {}
    for intent,extent in concepts(data):
        size = len({owners[e] for e in extent})
        # Each feature encodes a role plus its two independent witness positions.
        cost = 3*len(intent)
        if size*cost<=cost+size:
            # A single time-stamped fact with multiple verified participant
            # relations already supplies distinct structural witnesses.
            if not (strong & extent and ("timed occurrence",()) in intent):
                continue
            if len(intent)>1:
                continue
        accepted[intent] = extent
    return accepted


def publish(entities,signatures,used,unique):
    mapping = {c["concept"]:c for c,_ in entities.values()}
    groups = lattice(entities,signatures)
    parents = {}
    for intent in sorted(groups,key=lambda x:(len(x),sorted(x))):
        role = " and ".join(r for r,_ in sorted(intent))
        label = unique("".join(t.capitalize() for t in role.split()),used)
        parents[intent] = dict(concept=label,type="EntityType",description="Shared role of a "+role+".")
    for intent,parent in parents.items():
        for child in sorted(groups[intent]):
            mapping[child].setdefault("extends",[]).append(parent["concept"])
        supers = [p["concept"] for other,p in parents.items() if other<intent]
        if supers:
            parent["extends"] = supers
    return list(parents.values())


def reduce_edges(items):
    """Validate before changing anything. Keep incomparable parents and remove shortcuts."""
    nodes = {c["concept"]:c for c in items}
    edges = {k:tuple(dict.fromkeys(c.get("extends",()))) for k,c in nodes.items()}
    ancestors,keep = {},{}
    for key in TopologicalSorter(edges).static_order():
        if key not in nodes:
            raise ValueError("unknown parent")
        indirect = set().union(*(ancestors[p] for p in edges[key]))
        ancestors[key] = indirect.union(edges[key])
        keep[key] = [p for p in edges[key] if p not in indirect]
    for key,parents in keep.items():
        if parents:
            nodes[key]["extends"] = parents


def participant_role(child,parent):
    """A role of a person is semantically distinct from an attribute bundle about one."""
    from .keys import tokens
    subject = {"party","parties","person","people","individual","individuals","staff",
               "participant","participants","members","member","actor","actors"}
    roles = set("""
        applicant assignee attendee author buyer candidate client contributor contractor
        customer delegate director donor editor employee employer instructor manager
        officer operator organizer owner partner patient provider recipient representative
        researcher resident reviewer seller speaker student supplier teacher tenant volunteer
    """.split())
    # These are semantic head classes, never sufficient evidence for an edge.
    # An address or a profile of a participant does not itself play that role.
    heads = [tokens(r.name) for r in (child,parent)]
    if not all(heads):
        return False
    role,base = (parts[-1] for parts in heads)
    return base in subject and role.removesuffix("s") in roles


def specialization(child,parent,join,pool):
    """Check an independently named role over exactly the same parent keys."""
    import pyarrow as pa
    import pyarrow.compute as pc
    from .keys import tokens
    from ..registry import _RANK
    ctx = min((child.context,parent.context),key=lambda c:_RANK[c.completeness])
    roots = (child.context.root,parent.context.root)
    def evidence(basis,anchors):
        return ctx.evidence("ROLE_SPECIALIZATION",dict(child=roots[0],parent=roots[1],
            basis=basis,columns=join.pairs),anchors=roots+anchors,
            support=(join.matched_distinct,join.target_ndv))
    if len(join.pairs)==1 and join.matched_distinct<join.target_ndv:
        a,b = join.pairs[0]
        src,dst = child.index.data[a],parent.index.data[b]
        if src.type==dst.type:
            members = pc.is_in(dst,value_set=src,skip_nulls=True)
            child_type = tuple(t.removesuffix("s") for t in tokens(child.name))
            for col in parent.columns:
                if not set(tokens(col)) & {"type","role","subtype","class","kind"}:
                    continue
                dtype = parent.index.data[col].type
                if not child_type or not (pa.types.is_string(dtype) or pa.types.is_large_string(dtype)):
                    continue
                for value in parent.attributes[col].domain:
                    if tuple(t.removesuffix("s") for t in tokens(value))!=child_type:
                        continue
                    mask = pc.fill_null(pc.equal(parent.index.data[col],value),False)
                    if pc.all(pc.equal(mask,members)).as_py():
                        return evidence("parent discriminator",(parent.fields[col].id,))
    if participant_role(child,parent):
        # A separate declared relation can require the specialized role
        # even if every current parent happens to play that role.
        for edge in sorted(pool.joins,key=lambda j:j.id):
            if (edge.declared and edge.right==child.id and edge.left!=parent.id and not edge.guard
                    and edge.target_unique and edge.kind=="STRICT_FK" and edge.matched_distinct
                    and tuple(y for _,y in edge.pairs)==join.source_cols):
                source = next(r for r in pool.relations if r.id==edge.left)
                ctx = min((source.context,ctx),key=lambda c:_RANK[c.completeness])
                return evidence("referenced participant",tuple(source.fields[a].id for a,_ in edge.pairs))
