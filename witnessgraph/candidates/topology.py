"""Finite structural alternatives, their dependencies, and scoped physical obligations."""
from collections import defaultdict
from dataclasses import dataclass, field, replace
from fractions import Fraction
import re

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from ..canonical import canonical_json, digest
from ..config import BOOLEAN_FAMILY_MIN, DISCRIMINATOR_NDV, IDENTITY_CANDIDATES, JOIN_CANDIDATES
from ..ir import Completeness as C, EvidenceState as E
from ..recovery.folding import LogicalSourceView, PhysicalFileFamily, canonical_events
from ..runtime.typecheck import family as type_family
from ..registry import _RANK
from ..solver.factors import Factor, ZERO, score, tabulate, CARD_MAXENT_V1
from ..verify.conflicts import counterexample
from ..verify.dispatch import AdaptiveWitnessVerify, Check, Verification
from ..v16_flags import enabled
from ..verify.decomposition import lossless_projection
from ..verify.indexes import qi
from ..verify.structural import equality_join
from .bundles import joint_projections
from .identity import member_identity
from .keys import identifier, tokens
from .measures import Measure, aggregate, numeric_value

NA_TOKENS = ("", "-", "?", "n/a", "na", "null", "none", "nan", "unknown")


def missing_token(value):
    return value is None or isinstance(value,str) and value.strip().casefold() in NA_TOKENS


def missing_strings(data):
    return pc.match_substring_regex(data,r"(?i)^\s*(?:-|\?|n/?a|null|none|nan|unknown)?\s*$")


def numeric_strings(data,missing=None):
    numeric = pc.match_substring_regex(data,r"^\s*[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?\s*$")
    if missing is None:
        missing = missing_strings(data)
    return pc.any(numeric).as_py() and pc.all(pc.or_(numeric,missing)).as_py()


@dataclass(slots=True)
class Choice:
    kind: str
    owner: str
    values: dict
    evidence: tuple
    declared: bool = False


@dataclass(slots=True)
class Pool:
    relations: tuple
    joins: tuple
    domains: dict = field(default_factory=dict)
    choices: dict = field(default_factory=dict)
    factors: list = field(default_factory=list)
    checks: list = field(default_factory=list)
    links: dict = field(default_factory=dict)
    topology: dict = field(default_factory=dict)
    alignments: dict = field(default_factory=dict)
    # Statistically indistinguishable alternatives. Keep them in the
    # solver for counterfactuals even when none can yet be published.
    contested: dict = field(default_factory=dict)
    traces: dict = field(default_factory=dict)
    boolean_families: dict = field(default_factory=dict)
    independent: set = field(default_factory=set)

    def add(self,name,kind,rel,values,ratings,evidence=(),declared=False):
        if name in self.domains or not values:
            raise ValueError(f"invalid decision {name}")
        self.domains[name] = tuple(values)
        self.choices[name] = Choice(kind,rel.id,values,tuple(evidence),declared)
        if ratings:
            self.factors.append(Factor((name,),{(v,):ratings.get(v,ZERO) for v in values}))
        return name

    def verifier(self):
        return AdaptiveWitnessVerify(self.checks)

    @property
    def fingerprint(self):
        return digest((self.domains,[(f.keys,sorted(f.rows.items()),f.evidence) for f in self.factors],
                       [(c.id,c.variables,c.dependencies,c.batch) for c in self.checks],
                       {k:[e.id for e in v.evidence] for k,v in self.choices.items()}))

    def obligation(self,rel,variables,name,plan,observe,anchors=(),dependencies=()):
        """observe depends only on the stated variables and immutable revision statistics."""
        def evaluate(h):
            failure = observe(h)
            if failure is None:
                return Verification("PASS",plan)
            expected,actual = failure
            support = tuple((k,h[k]) for k in variables)
            return Verification("VIOLATION",plan,counterexample(name,rel.context.scope,
                anchors or (rel.context.root,),expected,actual,rel.view.q,support,
                certified=True,replay=lambda trial:observe(trial)==failure))
        self.checks.append(Check(name,tuple(variables),(rel.context.scope,plan),evaluate,dependencies))


def _identity(pool,rel,references):
    possible = [k for k in rel.keys if k.valid is not False and not k.nullable and set(k.columns)<=set(rel.fields)]
    if enabled("mc") and rel.index.rows and not any(k.kind=="PK" for k in possible):
        # A blank can be unique on a bag but cannot identify a subject. The
        # profile is sampled and a model preference can override a soft penalty.
        from .identity import _blank
        fields = {c for k in possible if not k.declared for c in k.columns}
        absent = {c for c in fields if _blank(rel.index.data[c])}
        possible = [k for k in possible if k.declared or absent.isdisjoint(k.columns)]
    primary = [k for k in possible if k.kind=="PK"]
    def strength(k):
        external = frozenset(k.columns) in references
        marked = any(identifier(x) and rel.members[0].headers[rel.columns.index(x)].raw for x in k.columns)
        return int(external)+int(marked)
    # Accidental uniqueness is an observation about the bag. Keep it in the domain,
    # but prefer abstention unless an identifier or referenced role supports the identity.
    inferred = sorted((k for k in possible if not k.declared),key=lambda k:(-strength(k),len(k.columns),k.id))
    legal = primary or [k for k in possible if k.declared]+inferred[:IDENTITY_CANDIDATES]
    if rel.logical and not primary:
        legal.append(rel.logical)
    if len(inferred)>IDENTITY_CANDIDATES:
        rel.pruned["IDENTITY_LIMIT"] = len(inferred)-IDENTITY_CANDIDATES
    values = {k.id:k for k in legal}
    if not primary:
        values["UNRESOLVED"] = None
    ratings = {}
    for k in legal:
        if k.kind=="LOGICAL":
            # An observed dependency gives a subject projection, never proof
            # of a row key. Compare the FD at its own level of completeness,
            # so an accidentally unique extension with a measure cannot win
            # solely by being observed in the complete bag.
            observed = k.valid is True
            ratings[k.id] = score(i=int(observed and rel.context.completeness==C.COMPLETE),
                                  s=int(observed and rel.context.completeness!=C.COMPLETE),
                                  utility=3,mdl=-1)
            continue
        backed = k.declared or (strength(k)>0 and not any(rel.profiles.get(n,{}).get("blank") for n in k.columns))
        observed = bool(backed and k.valid)
        ratings[k.id] = score(d=int(k.declared),i=int(observed and rel.context.completeness==C.COMPLETE),
                              s=int(observed and rel.context.completeness!=C.COMPLETE),
                              utility=strength(k)+int(len(k.columns)>1 and all(map(identifier,k.columns)))
                                      if backed else 0,mdl=-len(k.columns))
    ev = tuple(e for k in rel.keys for e in k.evidence)+(rel.logical.evidence if rel.logical else ())
    slot = pool.add(rel.id+":identity","identity",rel,values,ratings,ev,bool(primary and rel.context.schema))
    def observe(h):
        key = values[h[slot]]
        return ("unique","duplicate") if key and key.valid is False else None
    pool.obligation(rel,(slot,),slot,"P1",observe)


def _rank(j):
    s = j.stats
    return (j.declared, j.kind!="UNVERIFIED", not j.range_collision, j.kind=="STRICT_FK",
            (s.ind_key or 0) if s else 0, (s.ind_row or 0) if s else 0,
            j.matched_distinct, _role_strength(j), j.target_ndv>10, j.target_declared,
            j.alignment, Fraction(j.matched_distinct,j.target_ndv or 1))


def _role_strength(j):
    # A table-qualified role or a complete composite context can distinguish
    # two equally covering targets. A larger superset and an arbitrary PK
    # on the target cannot. Generic ID-to-ID matches carry no role signal.
    shared = sum(tokens(a)==tokens(b) for a,b in j.pairs)
    return (j.alignment == 9, j.alignment >= 8,
            shared if len(j.pairs)>1 else 0, j.alignment >= 6)


def _tied(items):
    # Candidates in a competition have the same ordered source domain
    # (possibly permuted). Compare both row and distinct-key inclusion.
    support = _rank(items[0])[:7]
    return tuple(j for j in items if _rank(j)[:7]==support)


def _competition(items):
    ranked = sorted(items,key=lambda j:j.id)
    ranked.sort(key=_rank,reverse=True)
    best = ranked[0]
    tied = _tied(ranked)
    unresolved = best.range_collision or (not best.declared and len(tied)>1 and
        (_role_strength(best)==_role_strength(tied[1]) or
         best.target_ndv<=10 and best.alignment<8 and not best.target_declared))
    return ranked,unresolved


def _link(pool,rel,items,unresolved):
    # Preserve the complete rival set for review. Truncating the solver
    # domain must not turn a partial comparison into a unique winner.
    rivals = tuple(j.id for j in _tied(items)) if unresolved else ()
    items = items[:JOIN_CANDIDATES]
    declared = items[0].declared
    key = f"link{len(pool.links)}"
    card = key+":cardinality"
    options = {j.id:j for j in items}
    cards = dict.fromkeys(c for j in items for c in j.states)
    ratings,rows = {},{}
    for rank,j in enumerate(items):
        s = j.stats
        complete = j.evidence[-1].state==E.VERIFIED_INSTANCE
        supported = s is not None and s.pairs>0
        tier = 0 if j.range_collision else 2 if j.kind=="STRICT_FK" else 1
        # Do not let preference for a label switch away from a separately
        # verified winner to a statistically dominated or unaligned target.
        ratings[j.id] = score(d=int(j.declared),i=tier*int(complete),s=tier*int(supported and not complete),
                              loss=int(rank>0 and not unresolved and items[0].kind!="UNVERIFIED"),
                              utility=Fraction(len(items)-rank,len(items)),mdl=-len(j.pairs))
        for (c,),v in j.factor(card).rows.items():
            rows[j.id,c] = v
    if not declared or any(j.partial or j.fanout or j.evidence[-1].state==E.CONTRADICTED for j in items):
        options["OFF"] = cards["OFF"] = None
        rows["OFF","OFF"] = ZERO
        if unresolved:
            ratings["OFF"] = (*ratings[items[0].id][:4],2,0)
            pool.contested[key] = rivals
    evidence = tuple(e for j in items for e in j.evidence)
    pool.add(key,"join_key",rel,options,ratings,evidence,bool(declared))
    pool.add(card,"cardinality",rel,cards,None,evidence)
    pool.factors.append(Factor((key,card),rows,CARD_MAXENT_V1))
    pool.links[key] = card

    def observe(h):
        j = options[h[key]]
        if not j:
            return None
        if j.partial:
            return "MATCH FULL",j.partial
        if j.reference and j.fanout:
            return "one target per occurrence",j.fanout
        if not j.declared and j.reference and not j.target_unique:
            return "unique target",j.target_ndv
        if not j.declared and j.reference and j.kind=="UNVERIFIED":
            return "verified key and row coverage",j.stats.zero-j.stats.nulls
        if j.evidence[-1].state==E.CONTRADICTED:
            return "non-null inclusion",j.stats.zero-j.stats.nulls
        return None
    anchors = tuple(dict.fromkeys(a for j in items for a in j.evidence[-1].anchors))
    pool.obligation(rel,(key,),key,"P2",observe,anchors=anchors)
    return key


def _bridge(pool,rel,endpoints,referenced):
    names = tuple(k for k,_ in endpoints)
    roles = {a for _,j in endpoints for a,_ in j.pairs}
    payload = set(rel.columns)-roles
    covered = any(set(k.columns)<=roles for k in rel.keys if k.valid is not False and not k.nullable)
    if enabled("ma"):
        # A sampled UCC cannot discharge multiplicity for an unseen population.
        covered = covered and all(j.left!=j.right and not j.guard for _,j in endpoints) and any(
            set(k.columns)<=roles and not k.nullable and k.valid and
            (k.declared or rel.context.completeness==C.COMPLETE) for k in rel.keys)
    modes = ["REIFY","UNRESOLVED"]
    if len(endpoints)==2 and not payload and covered and not referenced:
        modes.insert(0,"COLLAPSE")
    name = rel.id+":association"
    ev = tuple(e for _,j in endpoints for e in j.evidence)
    ratings = {m:score(s=int(m!="UNRESOLVED"),utility=int(m==modes[0])) for m in modes}
    pool.add(name,"association",rel,dict.fromkeys(modes,names),ratings,ev)
    pool.topology[name] = names
    for key in names:
        pool.factors.append(tabulate(pool.domains,(name,key),lambda m,j:
            ZERO if m=="UNRESOLVED" or j!="OFF" else None))


def _inheritance_candidates(relations,joins):
    """Require multiple proper child roles and independently declared, acyclic identity edges."""
    peers = defaultdict(list)
    graph = defaultdict(set)
    for j in joins:
        if not j.declared or j.guard or j.left==j.right:
            continue
        child,parent = relations[j.left],relations[j.right]
        if not child.ddl or not parent.ddl:
            continue
        if (child.physical(child.ddl.primary_key)!=j.source_cols or
                parent.physical(parent.ddl.primary_key)!=tuple(y for _,y in j.pairs)):
            continue
        graph[j.left].add(j.right)
        payload = set(child.columns)-set(parent.columns)-set(j.source_cols)
        others = [fk for fk in child.ddl.foreign_keys if child.physical(fk.columns)!=j.source_cols]
        if (not payload or any(fk.target==parent.ddl.name for fk in others)
                or not payload.difference(*(child.physical(fk.columns) for fk in others))
                or j.kind!="STRICT_FK" or j.stats.nulls or not 0<j.matched_distinct<j.target_ndv
                or child.index.rows!=j.matched_distinct):
            continue
        if enabled("mc"):
            from .types import participant_role
            if not j.target_unique or not participant_role(child,parent):
                continue
        peers[j.right].append(j)
    def reaches(start,end):
        seen,stack = set(),[start]
        while stack:
            node = stack.pop()
            if node==end:
                return True
            if node not in seen:
                stack.extend(graph.get(node,()))
                seen.add(node)
        return False
    eligible = {}
    for parent,items in peers.items():
        valid = [j for j in items if graph[j.left]=={parent} and not reaches(parent,j.left)]
        if len({relations[j.left].name for j in valid})>=2:
            for j in valid:
                eligible[j.id] = tuple(relations[s.left].context.root for s in valid)
    return eligible


def _hierarchy(pool,rel,key,j,target,eligible):
    if not rel.ddl or not j.declared or j.guard or rel is target or not target.ddl:
        return
    src,dst = rel.physical(rel.ddl.primary_key),target.physical(target.ddl.primary_key)
    if set(src)!={x for x,_ in j.pairs} or set(dst)!={y for _,y in j.pairs}:
        return
    name = key+":layout"
    options = ("LOCAL","SAME_CONCEPT")
    if len(src)==len(dst)==len(j.pairs) and dict(zip(src,dst))==dict(j.pairs):
        options += ("PK_INHERITANCE",)
    evidence = j.evidence
    ratings = {}
    if any(f.target==target.ddl.name and rel.physical(f.columns)!=j.source_cols for f in rel.ddl.foreign_keys):
        # A second participant cannot be silently converted to the same subject.
        options = ("LOCAL",)
    elif "PK_INHERITANCE" in options and j.id in eligible:
        anchors = (*eligible[j.id],target.context.root)
        ctx = min((r.context for r in pool.relations if r.context.root in anchors),key=lambda c:_RANK[c.completeness])
        ev = ctx.evidence("DECLARED_SUBSET_ROLES",dict(child=rel.context.root,parent=target.context.root,
            siblings=eligible[j.id],support=j.matched_distinct,parent_keys=j.target_ndv),anchors=anchors)
        evidence = (*evidence,ev)
        ratings["PK_INHERITANCE"] = score(s=1)
    if enabled("mc") and len(options)>1:
        from .types import participant_role, shared_description, specialization
        reason = name+":explanation"
        alternatives = ("REFERENCE","OPTIONAL_EXTENSION","VERTICAL_PARTITION","SPECIALIZATION")
        exact = (j.kind=="STRICT_FK" and j.target_unique and not j.stats.nulls
                 and rel.index.rows==j.matched_distinct>0)
        supported = {("LOCAL","REFERENCE")}
        if exact:
            full = j.matched_distinct==j.target_ndv
            if "PK_INHERITANCE" in options:
                witness = None if ratings else specialization(rel,target,j,pool)
                if witness:
                    evidence = (*evidence,witness)
                    if j.matched_distinct<j.target_ndv:
                        ratings["PK_INHERITANCE"] = score(s=1)
                if witness or ratings or (j.matched_distinct<j.target_ndv and participant_role(rel,target)):
                    supported.add(("PK_INHERITANCE","SPECIALIZATION"))
                if full:
                    # Coextensive keys leave a partition possible. Resolve
                    # ties toward the reference without claiming certainty.
                    supported.add(("SAME_CONCEPT","VERTICAL_PARTITION"))
                if not witness and not ratings:
                    shared = shared_description(rel,target,j,pool)
                    if shared:
                        evidence = (*evidence,shared)
                        ratings["SAME_CONCEPT"] = score(s=1)
                        if not full:
                            supported.add(("SAME_CONCEPT","OPTIONAL_EXTENSION"))
                    elif full:
                        ratings["LOCAL"] = score(utility=1)
        pool.add(reason,"identity_explanation",rel,dict.fromkeys(alternatives,key),{},evidence)
        pool.factors.append(Factor((name,reason),dict.fromkeys(supported,ZERO)))
    pool.add(name,"entity_layout",rel,dict.fromkeys(options,key),ratings,evidence)
    pool.topology[name] = (key,)
    pool.factors.append(tabulate(pool.domains,(name,key),lambda m,v:ZERO if m=="LOCAL" or v!="OFF" else None))


def _declared_domain(rel,col):
    if not rel.ddl:
        return ()
    name = next((k for k,v in rel.ddl.bindings.items() if v==rel.fields[col].raw),col)
    if name in rel.ddl.enums:
        return rel.ddl.enums[name]
    # A simple exhaustive CHECK is equivalent to a declared string domain.
    literal = r"'(?:[^']|'')*'"
    for check in rel.ddl.checks:
        match = re.fullmatch(rf'"?{re.escape(name)}"?\s+IN\s*\(({literal}(?:\s*,\s*{literal})*)\)',check,re.I)
        if match:
            return tuple(s[1:-1].replace("''","'") for s in re.findall(literal,match[1]))
    return ()


def discriminators(rel):
    for col in rel.columns:
        words = set(tokens(col))
        raw = rel.index.data[col]
        if pa.types.is_nested(raw.type):
            continue
        hint = words & {"role","type","class","kind","category","subtype","status","flag"}
        boolean = (pa.types.is_boolean(raw.type) or type_family(rel.fields[col])=="BOOL"
                   or words & {"has","is","contains","supports","can","flag"})
        declared = rel.attributes[col].items.get("enum",()) if rel.ddl else ()
        if not hint and not boolean and not declared:
            continue
        if rel.index.rows:
            if rel.profiles.get(col,{}).get("ndv",0)>DISCRIMINATOR_NDV+len(NA_TOKENS):
                continue
            vals = pc.unique(pc.drop_null(raw))
            if len(vals)>DISCRIMINATOR_NDV+len(NA_TOKENS) or not declared and len(vals)==rel.index.rows:
                continue
            observed = vals.to_pylist()
        else:
            observed = declared
        values = tuple(v for v in observed if not missing_token(v))
        if enabled("mc") and values:
            from ..verify.populations import distinct_literals
            if not distinct_literals(rel.fields[col],observed):
                continue
        if 2<=len(values)<=DISCRIMINATOR_NDV and all(isinstance(x,(str,int,bool)) for x in values):
            values = tuple(sorted(values,key=canonical_json))
            yield col,values,bool(boolean)


def predicate_values(col, values):
    """Require a named predicate and its two truth values, not just low NDV."""
    words = set(tokens(col))
    if len(words)<2 or not words & {"is","has","supports","contains","can","flag"}:
        return ()
    true = {"true","1","yes","t","y"}
    false = {"false","0","no","f","n"}
    domain = {str(v).strip().casefold() for v in values}
    if not (domain <= true|false and domain & true and domain & false):
        return ()
    return tuple(v for v in values if str(v).strip().casefold() in true)


def _presence(rel,missing):
    """Reuse the text profile's masks across local discriminators."""
    refs = {rel.ddl.bindings.get(c,c) for fk in rel.ddl.foreign_keys for c in fk.columns} if rel.ddl and missing else ()
    for other,field in zip(rel.columns,rel.index.data.columns):
        mask = missing.get(other)
        if other in rel.synthetic or mask is None and not field.null_count:
            continue
        # A nonempty lexical sentinel can be an actual referenced key.
        referenced = mask is not None and rel.fields[other].raw in refs
        if referenced:
            mask = pc.equal(field,"")
        present = pc.is_valid(field) if mask is None else pc.invert(pc.fill_null(mask,True))
        size = pc.sum(present).as_py()
        if 2<=size<=rel.index.rows-2:
            empty = rel.index.rows-size-field.null_count
            physical = referenced or not empty or pc.sum(pc.equal(field,"")).as_py()==empty
            yield other,(present,size,physical)


def _branches(rel,col,values,presence):
    """Require the same attribute to separate repeated groups in every shard."""
    if not presence:
        return
    raw = rel.index.data[col]
    codes = pc.index_in(raw,value_set=pa.array(values,type=raw.type))
    groups = pc.fill_null(codes,len(values)).to_numpy()
    parts,offset = [],0
    for member in rel.members:
        if not member.rows:
            continue
        part = slice(offset,offset+member.rows)
        offset += member.rows
        counts = np.bincount(groups[part],minlength=len(values))[:len(values)]
        if (counts>=2).sum()<2:
            return
        parts.append((part,counts))
    for other,(mask,size,physical) in presence.items():
        if other==col:
            continue
        present = mask.to_numpy()
        high = low = np.ones(len(values),dtype=bool)
        support = []
        for part,counts in parts:
            filled = np.bincount(groups[part][present[part]],minlength=len(values))[:len(values)]
            high = high & (counts>=2) & (10*filled>=9*counts)
            low = low & (counts>=2) & (10*filled<=counts)
            if not high.any() or not low.any():
                break
            support.append((counts.tolist(),filled.tolist()))
        else:
            # Two rare, pure groups in an otherwise mixed column would also
            # satisfy a pairwise test. Require the separation to explain the
            # populated discriminator in each member.
            separated = high|low
            if any(10*counts[separated].sum()<9*counts.sum() for _,counts in parts):
                continue
            stable = tuple(v for v,ok in zip(values,separated) if ok)
            populated = tuple(v for v,ok in zip(values,high) if ok)
            # A statistical contrast supports a subtype. Only an exact partition
            # of *all* populated occurrences can scope a foreign-key assertion.
            exclusive = None
            if physical and len(populated)==1:
                i = values.index(populated[0])
                if size==sum(c[i] for c,_ in support)==sum(f[i] for _,f in support):
                    exclusive = populated[0]
            evidence = rel.context.evidence("BRANCH_PRESENCE",
                dict(discriminator=col,attribute=other,values=values,shard_counts_and_present=support,
                     separated=stable,populated=populated,exclusive=exclusive),
                anchors=(rel.fields[col].id,rel.fields[other].id))
            yield other,stable,populated,exclusive,evidence


def _guard_candidates(rel,presence):
    claimed = set()
    for col,values,boolean in discriminators(rel):
        branches = list(_branches(rel,col,values,presence))
        claimed.add(col)
        claimed.update(b[0] for b in branches)
        yield col,values,boolean,branches
    # A physical split can identify a discriminator with no lexical hint.
    # Probe only unclaimed masks whose support equals a whole value group.
    by_size = defaultdict(dict)
    for c,witness in presence.items():
        _,size,physical = witness
        if physical and c not in claimed:
            by_size[size][c] = witness
    if not by_size:
        return
    matches,owners = {},{}
    for col,facts in rel.attributes.items():
        values = facts.domain
        if (col in claimed or col in presence or col in rel.synthetic or identifier(col)
                or not 2<=len(values)<=DISCRIMINATOR_NDV or facts.numeric or any(map(missing_token,values))):
            continue
        raw = rel.index.data[col]
        if not (pa.types.is_string(raw.type) or pa.types.is_large_string(raw.type)):
            continue
        sizes = set(pc.value_counts(raw).field("counts").to_pylist())
        masks = {k:v for n in sorted(sizes & by_size.keys()) for k,v in by_size[n].items()}
        for branch in _branches(rel,col,values,masks):
            other,_,_,literal,_ = branch
            if literal is not None:
                owners[other] = col if other not in owners else None
                matches.setdefault(col,[]).append(branch)
    # Equally good explanations of one mask cannot name two sets of subtypes.
    for col,items in matches.items():
        branches = [b for b in items if owners[b[0]]==col]
        if branches:
            yield col,rel.attributes[col].domain,False,branches


@dataclass(slots=True)
class Guard:
    options: dict
    preferred: str
    evidence: tuple
    payloads: dict
    exclusive: dict
    counts: dict = field(default_factory=dict)
    definitions: dict = field(default_factory=dict)


def discover_guards(rel,missing):
    """Freeze local witnesses once, before measuring nominated references."""
    presence = dict(_presence(rel,missing)) if rel.index.rows>=4 else {}
    guards,definitions = {},{}
    if enabled("mc"):
        from ..verify.populations import verified_definitions
        definitions = verified_definitions(rel)
    for col,values,boolean,branches in _guard_candidates(rel,presence):
        field = rel.fields[col]
        evidence = [rel.context.evidence("DOMAIN",(col,values),declared=not rel.index.rows,
                                        anchors=(field.id,) if rel.index.rows else ())]
        role = bool(set(tokens(col)) & {"role","subtype"})
        declared = rel.attributes[col].items.get("enum",()) if rel.ddl else ()
        explicit = role and declared and set(values)<=set(declared)
        predicate = predicate_values(col,values) if boolean else ()
        stable,exclusive,payloads = set(),{},defaultdict(list)
        for other,separated,populated,literal,ev in branches:
            evidence.append(ev)
            stable.update(separated)
            for value in populated:
                payloads[value].append(other)
            if literal is not None:
                exclusive[other] = (literal,ev)
        if explicit:
            evidence.insert(1,rel.context.evidence("ROLE_DOMAIN",
                dict(discriminator=col,values=declared,declared=True),declared=True))
        elif role and rel.index.rows and not stable:
            evidence.append(rel.context.evidence("ROLE_DOMAIN",(col,values),anchors=(field.id,)))
        if predicate:
            values = predicate
            evidence.insert(1,rel.context.evidence("PREDICATE_ROLE",(col,values),anchors=(field.id,)))
        subtypes = tuple(v for v in values if explicit or v in stable)
        options = {"TRUE":None}
        if subtypes:
            options["GUARDED_SUBTYPE"] = (col,subtypes)
        if predicate or subtypes or role and rel.index.rows:
            options["GUARDED_CONSTANT"] = (col,subtypes or values)
        preferred = "TRUE"
        if subtypes and not predicate:
            preferred = "GUARDED_SUBTYPE"
        elif predicate and type_family(field)=="BOOL" and any(v in payloads for v in predicate):
            preferred = "GUARDED_CONSTANT"
        counts = {}
        if enabled("mc") and subtypes and rel.index.rows:
            counts = {r["values"]:r["counts"] for r in pc.value_counts(rel.index.data[col]).to_pylist()
                      if r["values"] in subtypes}
        plans = {v:definitions[col,v] for v in counts if (col,v) in definitions}
        guards[col] = Guard(options,preferred,tuple(evidence),dict(payloads),exclusive,counts,plans)
    return guards


def _measure_fields(rel,discriminators):
    # Projection runs after the index is closed. Verify each member separately
    # because a folded scan can become several datasets on export.
    candidates, small_domains = {}, {}
    for col,f in rel.fields.items():
        if col in discriminators or identifier(col) or type_family(f)=="BOOL":
            continue
        facts = rel.attributes.get(col)
        unit = facts.items.get("unit") if facts else None
        if isinstance(unit,dict) or facts and "unit" in facts.conflict:
            # Different physical scales require conversion before aggregation.
            continue
        if not aggregate(f.raw,unit):
            continue
        if facts and (facts.numeric or facts.formatted):
            items = facts.confirmed_items()
            missing = tuple(items.get("na_values",()))
            domain = [x.strip() for x in facts.domain if not missing_token(x) and x not in missing]
            if domain and all(re.fullmatch(r"[+-]?\d+(?:\.0+)?",x) for x in domain):
                size = len({int(x.partition(".")[0]) for x in domain})
                if size<=32:
                    small_domains[col] = size
            candidates[col] = Measure(unit,facts.formatted,missing,
                categorical=bool(facts.codes or items.get("value_labels") or _declared_domain(rel,col)),
                padded=any(re.match(r"[+-]?0\d",x) for x in domain))
        elif not facts and type_family(f)=="NUMERIC":
            candidates[col] = Measure(unit,False,())
    if not candidates:
        return
    checks = []
    for c,m in candidates.items():
        s = numeric_value(qi(c),m.formatted,m.missing)
        checks.append(f"isfinite(avg({s})) AND isfinite(sum({s}))")
        # Count actual numerical observations. Missing tokens and physical
        # nulls supply no evidence of a repeated scale.
        checks.append(f"count({s}) > {small_domains[c]}" if c in small_domains else "false")
    offset = 0
    for member in rel.members:
        data = rel.index.data.slice(offset,member.rows)
        offset += member.rows
        if member.rows:
            row, = rel.index.con.from_arrow(data.select(list(candidates))).aggregate(",".join(checks)).fetchall()
            member.tags["numeric_measures"] = {
                c:candidates[c]._replace(repeated_integers=repeated)
                for c,ok,repeated in zip(candidates,row[::2],row[1::2],strict=True) if ok}
            member.tags["nullable_measures"] = tuple(c for c in member.tags["numeric_measures"]
                if data[c].null_count and not candidates[c].missing)


def boolean_families(rel):
    """Repeated predicate with distinct object parameters and an exact two-sided truth domain."""
    if not any(k.valid and not k.nullable and (k.declared or all(map(identifier,k.columns))) for k in rel.keys):
        return {}
    groups = defaultdict(list)
    for col in rel.columns:
        parts = tokens(col)
        if (len(parts)<2 or col in rel.synthetic or rel.profiles.get(col,{}).get("ndv",0)>4
                or not rel.index.rows):
            continue
        raw = rel.index.data[col]
        if pa.types.is_nested(raw.type):
            continue
        values = pc.unique(pc.drop_null(raw))
        if len(values)>4:
            continue
        domain = {str(v).casefold() for v in values.to_pylist()}
        if domain not in ({"0","1"},{"true","false"},{"t","f"},{"y","n"},{"yes","no"}):
            continue
        for i in range(1,len(parts)):
            groups[parts[:i]].append((parts[i:],col))
    families,covered = {},set()
    for prefix,items in sorted(groups.items(),key=lambda p:(-len(p[0]),p[0])):
        items = [(obj,c) for obj,c in items if c not in covered]
        if len({obj for obj,_ in items})>=BOOLEAN_FAMILY_MIN:
            families[prefix] = tuple(items)
            covered.update(c for _,c in items)
    return families


def _structures(pool,rel,references):
    if rel.logical and rel.context.completeness==C.COMPLETE:
        # Preserve structural support before the index closes. These facts
        # do not participate in the choice of a business identifier.
        dimensions, excluded = [], []
        for c,facts in rel.attributes.items():
            items = facts.confirmed_items()
            if items.get("na_values") or rel.profiles.get(c,{}).get("blank") or items.get("unit"):
                excluded.append(c)
            elif facts.temporal or items.get("value_labels") or _declared_domain(rel,c):
                dimensions.append(c)
            elif tokens(c)[-1:]==("year",) and rel.profiles.get(c,{}).get("integer"):
                years = pc.cast(rel.index.data[c],pa.string())
                if pc.all(pc.match_substring_regex(years,r"^[1-9][0-9]{3}$")).as_py():
                    dimensions.append(c)
        for member in rel.members:
            member.tags["grain_dimensions"] = tuple(dimensions)
            member.tags["grain_excluded"] = tuple(excluded)
    if families:=boolean_families(rel):
        pool.boolean_families[rel.id] = families
    _measure_fields(rel,rel.guards)
    if enabled("me"):
        from .metrics import observe
        observe(rel)
    if any(type_family(f)=="NUMERIC" for f in rel.fields.values()) or "number" in rel.members[0].types:
        pool.add(rel.id+":zero","zero_denominator_policy",rel,dict.fromkeys(("NULL","ERROR","ZERO","UNRESOLVED")),
                 {"UNRESOLVED":score(utility=1)})
    rel.bundles = tuple(b for b in rel.bundles if b.supported(references))
    if enabled("ma") and rel.context.completeness == C.COMPLETE:
        if witness := member_identity(rel):
            rel.diagnostics["member_identity"] = witness
        rel.diagnostics["lossless"] = {
            part.id for b in rel.bundles for part in b.projections or (b,)
            if part.mode == "ENTITY_PROJECTION" and part.evidence
            and all(e.state == E.VERIFIED_INSTANCE and e.support == (rel.index.rows,rel.index.rows)
                    for e in part.evidence)
            and lossless_projection(rel.index,part.key,part.attributes)}
    if rel.bundles:
        name = rel.id+":bundle"
        options = rel.bundles
        if len(options)>1 and rel.context.completeness==C.COMPLETE:
            options = joint_projections(options,rel.index.rows)
        values = {"SINGLE":None,**{b.id:b for b in options}}
        ratings = {}
        for b in options:
            if b.projections:
                ratings[b.id] = score(s=len(b.projections),mdl=b.gain)
            elif b.mode=="TRANSPOSE_TABLE":
                ratings[b.id] = score(mdl=-1)
            elif any(e.test=="LOGICAL_ENDPOINTS" for e in b.evidence):
                ratings[b.id] = score(s=int(bool(rel.index.rows)),utility=2)
            else:
                ratings[b.id] = score(s=int(b.mode!="ENTITY_PROJECTION" or b.gain>0),mdl=b.gain)
        ev = tuple(e for b in rel.bundles for e in b.evidence)
        pool.add(name,"entity_bundle",rel,values,ratings,ev)
    for col,guard in rel.guards.items():
        name = rel.id+":guard:"+col
        pool.add(name,"guard",rel,guard.options,{guard.preferred:score(utility=1)},guard.evidence)
    if len(rel.members)>1:
        family = PhysicalFileFamily(rel.members,rel.name)
        keys = [k.columns for k in rel.keys if k.valid and not k.nullable]
        temporal = [c for c in rel.columns if set(tokens(c)) & {"timestamp","datetime","time","date"}]
        key = (temporal[0],) if temporal else keys[0] if keys else ()
        event = canonical_events(LogicalSourceView(family),key,con=rel.index.con)
        evidence = rel.context.evidence("PARTITION_OVERLAP",(key,event.overlap),valid=True if key else None)
        modes = ("DISTINCT","DISJOINT_PARTITIONS","OVERLAPPING_WINDOWS","SNAPSHOT_VERSIONS")
        preferred = "OVERLAPPING_WINDOWS" if event.overlap else "DISJOINT_PARTITIONS" if keys else "DISTINCT"
        name = rel.id+":family"
        pool.add(name,"family",rel,dict.fromkeys(modes,key),{preferred:score(utility=1)},(evidence,))
        overlap = event.overlap
        def observe(h):
            if h[name]=="DISJOINT_PARTITIONS" and overlap:
                return 0,overlap
        pool.obligation(rel,(name,),name,"P1",observe)


def _alignments(pool,relations):
    # Identically declared, numbered versions can share a concept, never a deduplicated bag.
    groups = defaultdict(list)
    for r in relations:
        if not r.ddl or not r.ddl.primary_key:
            continue
        name = re.sub(r"[_-]?\d+$","",r.name.casefold())
        if name and set(r.ddl.primary_key)<=set(r.ddl.bindable_columns):
            groups[name,r.columns,tuple(f.dtype for f in r.fields.values()),r.ddl.primary_key].append(r)
    for group in groups.values():
        for a,b in zip(group,group[1:]):
            name = a.id+":"+b.id+":alignment"
            keys = a.physical(a.ddl.primary_key)
            overlap = None
            if a.index.rows and b.index.rows:
                overlap = equality_join(a.index,b.index,keys,keys).pairs
            ev = a.context.evidence("SCHEMA_ALIGNMENT",(a.ddl.name,b.ddl.name,keys),declared=True)
            evidence = [ev]
            if overlap is not None:
                weaker = min((a.context,b.context),key=lambda c:_RANK[c.completeness])
                evidence.append(weaker.evidence("SHARED_KEYS",(keys,overlap),anchors=(a.context.root,b.context.root)))
            pool.add(name,"entity_layout",a,{"DISTINCT":None,"SAME_CONCEPT":(a.id,b.id)},
                     {"SAME_CONCEPT":score(utility=1)},evidence)
            pool.alignments[name] = (a.id,b.id)
            for r in (a,b):
                identity = r.id+":identity"
                pool.factors.append(tabulate(pool.domains,(name,identity),lambda m,v:
                    ZERO if m=="DISTINCT" or v!="UNRESOLVED" else None))


def _layout_dependencies(pool,key,relations):
    # SINGLE and ordinary semantic bundles use the original physical layout.
    # A single finite slot makes the three interpretations mutually exclusive.
    options = pool.choices[key].values
    for rid in sorted({r for j in options.values() if j for r in (j.left,j.right)}):
        slot = rid+":bundle"
        if slot not in pool.domains:
            continue
        transpose = {b.id for b in relations[rid].bundles if b.mode=="TRANSPOSE_TABLE"}
        requirements = {v:(j.left_layout if j.left==rid else j.right_layout)
                        for v,j in options.items() if j and rid in (j.left,j.right)}
        if not transpose and not any(requirements.values()):
            continue
        def legal(value,layout):
            if value not in requirements:
                return ZERO
            required = requirements[value]
            if required:
                return ZERO if required==layout else None
            return None if layout in transpose else ZERO
        pool.factors.append(tabulate(pool.domains,(key,slot),legal))


def member_key_verified(rel,col,*,key_only=False):
    """Equality of all payload cells, including order, is sufficient for replicas."""
    if len(rel.members)==1:
        return rel.index.unique_pli((col,))
    head = rel.members[0].scan()
    if not len(head) or head[col].null_count or pc.count_distinct(head[col]).as_py()!=len(head):
        return False
    if key_only:
        return all(t.scan()[col].equals(head[col]) for t in rel.members[1:])
    return all(t.scan().equals(head) for t in rel.members[1:])


def _stars(relations,joins):
    from .joins import _words
    from .keys import identifier_role

    centers = defaultdict(set)
    divergent = set()
    by_id = {r.id:r for r in relations}
    for r in relations:
        parts = tokens(re.sub(r"\s*\(\d+\)$","",r.name))
        if parts[:1] in (("dim",),("tbl",)):
            parts = parts[1:]
        name = _words("_".join(parts))
        for c in r.columns:
            role = identifier_role(c)
            if (not role or role.qualifier or not role.stem or c in r.synthetic or
                    _words("_".join(role.stem))!=name):
                continue
            if r.ddl and r.ddl.primary_key and r.physical(r.ddl.primary_key)!=(c,):
                continue
            if not member_key_verified(r,c):
                if len(r.members)==1 or not member_key_verified(r,c,key_only=True):
                    continue
                divergent.add((r.id,_words(c)))
            centers[_words(c)].add(r.id)
    potential = defaultdict(dict)
    for j in joins:
        if (j.declared or j.guard or j.kind!="STRICT_FK" or len(j.pairs)!=1 or j.left==j.right
                or j.left_layout or j.right_layout):
            continue
        x,y = j.pairs[0]
        role = _words(x)
        if _words(y)!=role or len(centers.get(role,()))!=1:
            continue
        hub, = centers[role]
        # A single center is the referenced key. Identical replicas are
        # unique only within each member, so only the outward FK is valid.
        if len(by_id[hub].members)==1:
            if j.right!=hub:
                continue
            satellite,col = by_id[j.left],x
        else:
            if j.left!=hub:
                continue
            satellite,col = by_id[j.right],y
        if (not member_key_verified(satellite,col) or not set(satellite.columns)-{col}
                or j.stats.nulls or j.matched_distinct<2):
            continue
        potential[hub,role][satellite.id] = j
    stars,blocked = {},set()
    for (hub,role),peers in potential.items():
        if len(peers)<2:
            continue
        # Matching keys with divergent payloads cannot certify a replica
        # star, nor do they justify a clique between its satellites.
        blocked.update((rid,other,role) for rid in peers for other in peers if rid!=other)
        if (hub,role) in divergent:
            continue
        center = by_id[hub]
        for rid,j in peers.items():
            satellite = by_id[rid]
            if any(satellite.index.data.equals(by_id[other].index.data) for other in peers if rid!=other):
                continue
            ctx = min((center.context,satellite.context),key=lambda c:_RANK[c.completeness])
            x,y = j.pairs[0]
            ev = ctx.evidence("HUB_SATELLITE",dict(hub=center.context.root,key=(x if j.left==hub else y,),
                members=[t.locator for t in center.members],satellite=satellite.context.root,
                member_key_verified=True,member_rows=[t.rows for t in center.members]),
                anchors=(center.context.root,satellite.context.root))
            stars[j.id] = replace(j,evidence=(ev,*j.evidence))
            by_id[j.right].diagnostics.setdefault("filtered_roles",{}).setdefault((y,),{})[
                j.left,x] = ("HUB_SATELLITE_REVERSE",)
            blocked.add((j.right,j.left,role))
    filtered = [stars.get(j.id,j) for j in joins if j.declared or len(j.pairs)!=1 or
                (j.left,j.right,_words(j.source_cols[0])) not in blocked]
    return filtered,set(stars)


def _independent_lookups(items,by_id,paths):
    """Separate nonredundant functions with distinct, exact source payload evidence."""
    if len(items)<2 or len(items)>JOIN_CANDIDATES or len(items[0].pairs)!=1:
        return
    from ..induction.review import _corroboration
    proven,fields = [],set()
    for j in items:
        if (j.kind!="STRICT_FK" or j.guard or j.declared or j.matched_distinct<5 or j.left_layout or j.right_layout
                or any((j.right,k.right) in paths or (k.right,j.right) in paths for k in items if j!=k)):
            return
        src,dst = by_id[j.left],by_id[j.right]
        found = [(x,y,n) for x,y,m,n in _corroboration(src,dst,j) if m==n==j.stats.left_rows]
        if len(found)!=1 or found[0][0] in fields:
            return
        x,y,n = found[0]
        if any(src.index.data[x].equals(src.index.data[z]) for z in fields):
            return
        fields.add(x)
        ctx = min((src.context,dst.context),key=lambda c:_RANK[c.completeness])
        ev = ctx.evidence("INDEPENDENT_LOOKUP",dict(payload=(x,y),pairs=j.pairs,rows=n),
                          anchors=(src.fields[x].id,dst.fields[y].id))
        proven.append(replace(j,evidence=(ev,*j.evidence)))
    return proven


def _demote_equivalent_paths(pool,by_id):
    """Keep raw alternatives and their evidence, conditional on actual selection."""
    from .joins import equivalent_label_path
    complete,partial = defaultdict(list),[]
    for slot in pool.links:
        for item in pool.choices[slot].values.values():
            if item and item.kind=="STRICT_FK":
                complete[item.left,item.right].append((slot,item))
            elif item and item.kind=="PARTIAL_REF" and not item.declared:
                partial.append((slot,item))
    for slot,alternate in partial:
        left,right = by_id[alternate.left],by_id[alternate.right]
        for other,full in complete[left.id,right.id]:
            if slot==other:
                continue
            proof = equivalent_label_path(left,right,full,alternate)
            if proof:
                pool.choices[slot].evidence += (proof,)
                pool.factors.append(tabulate(pool.domains,(other,slot),
                    lambda a,b: None if a==full.id and b==alternate.id else ZERO))


def generate(relations,joins):
    joins,stars = _stars(relations,joins)
    pool = Pool(tuple(relations),tuple(joins))
    by_id = {r.id:r for r in relations}
    grouped = defaultdict(list)
    declared = {(j.left,frozenset(j.source_cols)) for j in joins if j.declared}
    for j in joins:
        # Preserve every declared role, even two declarations on the same
        # columns. Inferred alternatives compete across all destination tables.
        role = j.left,frozenset(j.source_cols)
        if j.declared:
            grouped[j.left,j.id].append(j)
        elif j.id in stars:
            grouped[j.left,j.source_cols,j.right].append(j)
        elif role not in declared:
            grouped[role].append(j)
    paths = {(j.left,j.right) for j in joins if j.kind=="STRICT_FK" and not j.guard}
    adjacent = defaultdict(set)
    for a,b in paths:
        adjacent[a].add(b)
    paths |= {(a,c) for a,b in paths for c in adjacent.get(b,())}
    groups = []
    for group in grouped.values():
        functions = _independent_lookups(group,by_id,paths)
        if functions:
            groups.extend(([item],False) for item in functions)
            pool.independent.update(item.id for item in functions)
        else:
            groups.append(_competition(group))
    pool.independent.update(stars)
    referenced = defaultdict(set)
    for items,unresolved in groups:
        j = items[0]
        if j.left!=j.right and (j.declared or not unresolved and j.kind!="UNVERIFIED"):
            referenced[j.right].add(frozenset(b for _,b in j.pairs))
    for rel in relations:
        _identity(pool,rel,referenced[rel.id])
        _structures(pool,rel,referenced[rel.id])
    _alignments(pool,relations)
    outgoing = defaultdict(list)
    targets = {j.right for j in joins if j.declared}
    eligible = _inheritance_candidates(by_id,joins)
    for items,unresolved in groups:
        item = items[0]
        rel = by_id[item.left]
        key = _link(pool,rel,items,unresolved)
        _layout_dependencies(pool,key,by_id)
        if (item.id not in pool.independent and not item.guard and not item.left_layout and not item.right_layout
                and item.kind!="NULLABLE_LOOKUP" and
                (item.declared or not unresolved and item.kind=="STRICT_FK")):
            outgoing[item.left].append((key,item))
        _hierarchy(pool,rel,key,item,by_id[item.right],eligible)
    _demote_equivalent_paths(pool,by_id)
    for rel in relations:
        for bundle in rel.bundles:
            if bundle.mode!="TRANSPOSE_TABLE":
                continue
            slot = rel.id+":bundle"
            links = {key:{v for v,j in pool.choices[key].values.items() if j and j.right_layout==bundle.id}
                     for key in pool.links}
            links = {k:ids for k,ids in links.items() if ids}
            def anchored(h,slot=slot,layout=bundle.id,links=links):
                if h[slot]==layout and not any(h[k] in ids for k,ids in links.items()):
                    return "external anchor","none selected"
            pool.obligation(rel,(slot,*links),slot+":anchor","P2",anchored)
    for name,endpoints in outgoing.items():
        rel = by_id[name]
        declared = [(k,v) for k,v in endpoints if v.declared]
        if declared:
            endpoints = declared
        independent = {v.source_cols for k,v in endpoints}
        if len(independent)>=2 and (declared or any(
                not k.nullable and set(k.columns)<={a for cols in independent for a in cols} for k in rel.keys)):
            _bridge(pool,rel,endpoints,name in targets)
    return pool
