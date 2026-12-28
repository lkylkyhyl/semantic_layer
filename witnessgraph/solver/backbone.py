"""Reverse feasibility queries use only the first four objective coordinates."""
from dataclasses import dataclass
from itertools import product
from time import monotonic

from ..ir import Backbone


@dataclass(frozen=True, slots=True)
class ReverseProof:
    state: Backbone
    alternative: dict | None
    condition: tuple = ()
    reason: str = ""


def reverse_solve(verified, assignment, evidence, slot, *, condition=()):
    result = verified(exclude=(slot,assignment[slot]),pins=condition,lower=evidence)
    if result is None:
        return ReverseProof(Backbone.DETERMINED,None,condition)
    return ReverseProof(Backbone.UNDERDETERMINED,result[1],condition)


def backbone(verified, assignment, evidence, *, pins=()):
    proofs = {}
    for slot in sorted(assignment):
        try:
            proofs[slot] = reverse_solve(verified,assignment,evidence,slot,condition=pins)
        except TimeoutError as exc:
            proofs[slot] = ReverseProof(Backbone.UNKNOWN,None,pins,str(exc))
    return proofs


def proposition_backbone(verified, assignment, evidence, proposition, *, scope=None, pins=(),
                         domains=None, limit=256, seconds=1.0):
    """Reverse solve the disjunction of falsifying assignments on q's support.

    Each disjunct is a pin set, leaving all other variables free. No temporary
    negation becomes a permanent solver cut. Pass only the declared support
    to q so an omitted dependency cannot silently certify an assertion.
    """
    deadline = monotonic() + seconds
    if domains is None:
        domains = verified.__self__.domains
    keys = sorted(assignment if scope is None else set(scope))
    pins = tuple(pins)
    fixed = dict(pins)
    if any(assignment[k]!=v for k,v in pins):
        raise ValueError("incumbent does not satisfy pins")
    floor = tuple(evidence[:4])
    try:
        if not proposition({k:assignment[k] for k in keys}):
            return ReverseProof(Backbone.UNDERDETERMINED, assignment, pins, "false at incumbent")
        choices = [(fixed[k],) if k in fixed else domains[k] for k in keys]
        for n, values in enumerate(product(*choices)):
            if n >= limit or monotonic() >= deadline:
                raise TimeoutError("proposition budget")
            row = dict(zip(keys, values))
            if proposition(row):
                continue
            condition = (*pins, *((k,v) for k,v in row.items() if k not in fixed))
            result = verified(pins=condition, lower=floor)
            if monotonic() >= deadline:
                raise TimeoutError("proposition budget")
            if result is not None:
                if result[0][:4] != floor:
                    return ReverseProof(Backbone.UNKNOWN, None, pins, "stale optimum")
                return ReverseProof(Backbone.UNDERDETERMINED, result[1], pins)
        if monotonic() >= deadline:
            raise TimeoutError("proposition budget")
    except TimeoutError as exc:
        return ReverseProof(Backbone.UNKNOWN, None, pins, str(exc))
    return ReverseProof(Backbone.DETERMINED, None, pins)
