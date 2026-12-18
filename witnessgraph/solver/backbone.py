"""Reverse feasibility queries use only the first four objective coordinates."""
from dataclasses import dataclass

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
