"""Lexicographic factors. Missing configurations are static prohibitions."""
from dataclasses import dataclass, fields, is_dataclass
from fractions import Fraction
from itertools import product
from math import comb

from ..canonical import canonical_json
from ..evidence.scopes import evidence_key

ZERO = (0, 0, 0, 0, 0, 0)
CARD_MAXENT_V1 = "CARD_MAXENT_V1"
STATES = ("UU","UN","NU","NN")
_REWARD = ((4,0,0,0), (3,4,0,0), (3,0,4,0), (3,3,3,4))


@dataclass(frozen=True, slots=True)
class Factor:
    keys: tuple
    rows: dict
    evidence: str | None = None


def plus(a,b):
    return (a[0]+b[0],a[1]+b[1],a[2]+b[2],a[3]+b[3],a[4]+b[4],a[5]+b[5])


def score(d=0, i=0, s=0, loss=0, utility=0, mdl=0):
    return (d, i, s, -loss, utility, mdl)


def tabulate(domains, keys, evaluate):
    keys = tuple(keys)
    table = {}
    for row in product(*(domains[k] for k in keys)):
        value = evaluate(*row)
        if value is not None:
            table[row] = value
    return Factor(keys,table)


def dependency(domains, child, parent, *, owned=False):
    def compatible(c,p):
        if owned:
            return ZERO if (c=="OFF") == (p=="OFF") else None
        return ZERO if c=="OFF" or p!="OFF" else None
    return tabulate(domains,(child,parent),compatible)


def evidence_factors(domains, opportunities):
    """Freeze and deduplicate opportunities before search. Re-use never earns extra points."""
    frozen = {}
    for obs, tier, keys, test in opportunities:
        ident = evidence_key(obs)
        if ident in frozen:
            continue
        col = {"D":0,"I":1,"S":2}[tier]
        def evaluate(*row):
            return ZERO[:col] + (int(bool(test(*row))),) + ZERO[col+1:]
        local = tabulate(domains,keys,evaluate)
        frozen[ident] = Factor(local.keys,local.rows,ident)
    return tuple(frozen.values())


def coverage_loss(reference, observed, denominator, epsilon=Fraction(0)):
    if reference is None or not denominator:
        return None
    return max(Fraction(0), Fraction(reference-observed,denominator)-epsilon)


def cardinality_states(*, declared=(None,None), duplicates=(False,False), snapshot=None):
    """Only explicit statements and reliable counterexamples restrict long-term uniqueness.
    The caller may instead supply two complete, snapshot-specific truth values.
    """
    allowed = []
    for state in STATES:
        if all((d is None or d == s) and (not repeated or s == "N") and
               (snapshot is None or s == snapshot[i])
               for i,(s,d,repeated) in enumerate(zip(state,declared,duplicates,strict=True))):
            allowed.append(state)
    if not allowed:
        raise ValueError("cardinality contradiction")
    return tuple(allowed)


def cardinality_utilities(possible=STATES, legal=STATES):
    possible, legal = frozenset(possible), tuple(legal)
    if not possible or not legal or not possible.issubset(STATES):
        raise ValueError("cardinality contradiction")
    utilities = {c: Fraction(sum(_REWARD[STATES.index(c)][STATES.index(g)] for g in possible),
                             4*len(possible)) for c in legal}
    best = max(utilities.values())
    return {c:v-best for c,v in utilities.items()}


def cardinality_factor(slot, possible=STATES, legal=STATES, *, active=None):
    values = cardinality_utilities(possible,legal)
    if active is None:
        return Factor((slot,), {(c,):score(utility=v) for c,v in values.items()},CARD_MAXENT_V1)
    rows = {("ON",c):score(utility=v) for c,v in values.items()}
    rows["OFF","OFF"] = ZERO
    return Factor((active,slot),rows,CARD_MAXENT_V1)


def coding_gain(n, distinct_keys, attributes):
    """Each attribute supplies (NDV, minimum exception count) on the non-null key slice."""
    gain = 0
    for ndv, r in attributes:
        if not 0 <= r <= n:
            raise ValueError("exception count outside sample")
        bits = max(1, (ndv-1).bit_length())
        exceptions = (comb(n,r)-1).bit_length()
        gamma = 2*(r+1).bit_length()-1
        gain += (n-distinct_keys-r)*bits-exceptions-gamma if n else 0
    return gain


def structure_bits(nodes):
    ignored = {"id","name","description","evidence","physical_hash","sha256","runtime"}
    def normalize(x):
        if is_dataclass(x) and not isinstance(x, type):
            x = {f.name:getattr(x,f.name) for f in fields(x)}
        if isinstance(x, dict):
            return {k:normalize(v) for k,v in x.items() if k not in ignored}
        if isinstance(x, (tuple,list)):
            return [normalize(y) for y in x]
        return x
    return 8*len(canonical_json(normalize(nodes)).encode()) if nodes else 0


def mdl_gain(n, distinct_keys, attributes, added_nodes):
    return coding_gain(n,distinct_keys,attributes)-structure_bits(added_nodes)


def joint_mdl(bundles):
    """Selected bundles supply disjoint attribute gains and DAG nodes keyed by semantic ID."""
    owners, nodes, gain = set(), {}, 0
    for credits, added in bundles:
        if not owners.isdisjoint(credits):
            raise ValueError("double-counted physical attribute")
        owners.update(credits)
        gain += sum(credits.values())
        nodes.update(added)
    return gain-structure_bits([nodes[k] for k in sorted(nodes)])
