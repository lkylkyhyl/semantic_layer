"""Only globally certified supports can be deleted from the search space."""
from dataclasses import dataclass, replace
from itertools import product
from math import prod
from time import monotonic

from ..config import MINIMIZE_MAX_COMPLETIONS, MINIMIZE_MAX_SECONDS
from ..ir import ConflictClause, ConflictWitness, make


@dataclass(frozen=True, slots=True)
class Violation:
    witness: ConflictWitness
    replay: object = None
    certified_slice: bool = False
    condition: tuple = ()


@dataclass(frozen=True, slots=True)
class Violations:
    items: tuple


def dependency_slice(root, edges, decisions):
    seen, todo = set(), [root]
    while todo:
        node = todo.pop()
        if node not in seen:
            seen.add(node)
            todo.extend(edges.get(node, ()))
    return tuple((i,decisions[i]) for i in sorted(seen & decisions.keys()))


def counterexample(check, scope, anchors, expected, observed, replay_id, support, *,
                   replay=None, certified=False, condition=()):
    condition = tuple(condition)
    support = set(support) | set(condition)
    w = make(ConflictWitness,check=check,scope_hash=scope,anchors=tuple(anchors),expected=str(expected),
             observed=str(observed),replay=replay_id,support=tuple(sorted(support)))
    return Violation(w,replay,certified,tuple(condition))


def bind_support(violation, assignment, pins):
    """Make the replay record itself carry every premise used in a learned conditional cut."""
    w = violation.witness
    support = set(w.support if violation.certified_slice else assignment.items())
    support.update(pins)
    support.update(violation.condition)
    if support == set(w.support):
        return violation
    witness = make(ConflictWitness, check=w.check, scope_hash=w.scope_hash, anchors=w.anchors,
                   expected=w.expected, observed=w.observed, replay=w.replay, support=tuple(sorted(support)))
    return replace(violation, witness=witness)


def minimize_support(violation, assignment, domains, factors=(), *,
                     completions=MINIMIZE_MAX_COMPLETIONS, seconds=MINIMIZE_MAX_SECONDS):
    """Deletion proof always uses F0 and original domains, even during reverse queries.

    A True result from replay means this same obligation is violated. A timeout, None
    or exhaustion leaves the literal intact. A branch condition is an ordinary literal.
    """
    w = violation.witness
    deadline = monotonic()+seconds
    core = set(w.support if violation.certified_slice else assignment.items())
    core.update(violation.condition)
    if not all(assignment[i] == a for i,a in core):
        raise ValueError("counterexample does not separate current assignment")
    complete = violation.replay is not None
    if complete:
        # An unrelated disconnected component can retain the known static completion.
        related = {k for k,_ in core}
        if not violation.certified_slice:
            related.update(domains)
        factors = [f for f in factors if len(f.rows) != prod(len(domains[k]) for k in f.keys)]
        relevant = set()
        change = True
        while change:
            before = len(related)
            for j, f in enumerate(factors):
                if j not in relevant and not related.isdisjoint(f.keys):
                    relevant.add(j)
                    related.update(f.keys)
            change = len(related) > before
        fs = [factors[i] for i in sorted(relevant)]
        order = tuple(sorted(related))
        cache = {tuple(assignment[i] for i in order):True}
        literals = sorted(core)
        for number, lit in enumerate(literals):
            pinned = dict(core - {lit})
            free = tuple(sorted(related - pinned.keys()))
            proved = True
            trial = dict(assignment)
            trial.update(pinned)
            for values in product(*(domains[i] for i in free)):
                if monotonic() >= deadline:
                    complete = proved = False
                    break
                trial.update(zip(free,values))
                if not all(tuple(trial[i] for i in f.keys) in f.rows for f in fs):
                    continue
                key = tuple(trial[i] for i in order)
                if key not in cache:
                    if completions <= 0:
                        complete = proved = False
                        break
                    completions -= 1
                    try:
                        cache[key] = violation.replay(trial.copy())
                    except (TimeoutError,MemoryError):
                        cache[key] = None
                if cache[key] is None or monotonic() >= deadline:
                    complete = proved = False
                    break
                if not cache[key]:
                    proved = False
                    break
            if proved:
                core.remove(lit)
            if completions <= 0 or monotonic() >= deadline:
                if number+1 < len(literals):
                    complete = False
                break
    return make(ConflictClause, scope_hash=w.scope_hash, forbidden=tuple(sorted(core)), witness=w.id, minimal=complete)
