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
                # Coextensive secondary features need not warrant a compound
                # type. Retain the independently supported occurrence alone.
                timed = ("timed occurrence",())
                if any(timed in data[e] for e in data.keys()-extent):
                    continue
                intent = frozenset({timed})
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


def shared_description(child, parent, join, pool):
    """Corroborate a declared dependent key by an independent identifying label."""
    import pyarrow as pa
    import pyarrow.compute as pc
    from .keys import tokens
    from .identity import _blank
    from ..registry import _RANK
    if (len(join.pairs)!=1 or join.matched_distinct<3 or join.target_ndv!=parent.index.rows
            or join.left_layout or join.right_layout or participant_role(child,parent)):
        return
    x,y = join.pairs[0]
    # An arbitrary ID collision, or the name of a referenced participant,
    # is insufficient. Require a qualified key and the same named subject.
    def subject(name):
        return tuple(s.removesuffix("s") for s in tokens(name))
    src,dst = subject(child.name),subject(parent.name)
    if (not dst or src[:len(dst)]!=dst or len(src)<=len(dst)
            or tokens(x)!=tokens(y) or "".join(dst) not in "".join(tokens(x))
            or any(j.declared and j.right==child.id for j in pool.joins)):
        return
    left,right = child.index.data[x],parent.index.data[y]
    if (left.type!=right.type or left.null_count or right.null_count or _blank(left) or _blank(right)):
        return
    def labels(rel, key):
        for c in rel.columns:
            if c==key or c in rel.synthetic or not c.casefold().endswith(("name","title","label")):
                continue
            data = rel.index.data[c]
            if pa.types.is_string(data.type) or pa.types.is_large_string(data.type):
                yield c
    positions = pc.index_in(left,value_set=right,skip_nulls=True)
    if positions.null_count:
        return
    matches = []
    for a in labels(child,x):
        first = child.index.data[a]
        for b in labels(parent,y):
            # A differently qualified label describes a different role. Opaque
            # compact headings carry no separate qualifier to compare.
            if tokens(a)[:-1]!=tokens(b)[:-1]:
                continue
            second = parent.index.data[b]
            if first.type!=second.type:
                continue
            other = pc.take(second,positions)
            if first.null_count or other.null_count or not pc.all(pc.equal(first,other)).as_py():
                if a.casefold()==b.casefold():
                    return
                continue
            if (_blank(first) or pc.count_distinct(first).as_py()!=len(first)
                    or pc.count_distinct(second).as_py()!=len(second)):
                continue
            if (pc.all(pc.match_substring_regex(first,r"^[+-]?[0-9]+$")).as_py()
                    or first.type==left.type and pc.all(pc.equal(first,left)).as_py()):
                continue
            matches.append((a,b))
    if len(matches)!=1:
        return
    a,b = matches[0]
    ctx = min((child.context,parent.context),key=lambda c:_RANK[c.completeness])
    roots = child.context.root,parent.context.root
    fields = child.fields[a].id,parent.fields[b].id
    return ctx.evidence("SHARED_DESCRIPTION",
        dict(child=roots[0],parent=roots[1],columns=join.pairs,labels=fields),
        anchors=roots+fields,support=(join.matched_distinct,join.target_ndv))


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
