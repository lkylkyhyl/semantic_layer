"""Scope-dependent proof rules, independent of target projection."""
from ..canonical import digest
from ..config import GRAMMAR_VERSION, VERIFICATION_VERSION
from ..ir import (Backbone, Completeness as C, Evidence, EvidenceState as E, ExposurePolicy as X,
                  ObservationScope as S, make)


def scope_hash(*, data_hash, reader_hash, folding, namespace, time_scope, assumptions,
               grammar=GRAMMAR_VERSION, verification=VERIFICATION_VERSION):
    return digest((data_hash, reader_hash, folding, namespace, time_scope,
                   sorted(assumptions), grammar, verification))


def evidence_key(e):
    return digest((e.claim, e.root, e.scope_hash, e.test))


def deduplicate(evidence):
    result = {}
    for e in evidence:
        key = evidence_key(e)
        prior = result.setdefault(key, e)
        if (prior.state,prior.support,prior.scope,prior.completeness) != (e.state,e.support,e.scope,e.completeness):
            raise ValueError("incompatible observations of the same evidence unit")
    return result


def observation(*, claim, root, anchors, test, scope, completeness, scope_hash, state, support=None):
    e = make(Evidence, claim=claim, root=root, anchors=tuple(anchors), test=test,
             scope=scope, completeness=completeness, scope_hash=scope_hash, state=state,
             support=support if support and support[1] else None)
    validate_evidence(e)
    return e


def validate_evidence(e):
    if e.completeness == C.ABSENT and e.state != E.UNOBSERVABLE:
        raise ValueError("no observation available")
    if e.state == E.VERIFIED_INSTANCE and (
        e.completeness != C.COMPLETE or e.scope not in (S.PHYSICAL, S.LOGICAL, S.CANONICAL, S.SYNTHETIC)
    ):
        raise ValueError("instance proof requires complete observations in its own scope")
    if e.state == E.DECLARED and e.scope not in (S.SCHEMA, S.DOCUMENT):
        raise ValueError("a declaration requires a schema or document")
    if not e.anchors and e.state != E.UNOBSERVABLE:
        raise ValueError("evidence must be anchored")


def can_refute(*, missing=False, target=C.ABSENT, closed_world=False, reliable=True):
    return reliable and (not missing or target == C.COMPLETE or closed_world)


def validate_slot(slot):
    if slot.backbone == Backbone.UNDERDETERMINED and slot.state in (E.DECLARED,E.VERIFIED_INSTANCE):
        raise ValueError("ambiguous selection cannot assert a declaration or instance proof")
    if slot.state == E.UNDERDETERMINED and slot.backbone != Backbone.UNDERDETERMINED:
        raise ValueError("ambiguity requires a verified alternative")
    if slot.state == E.UNOBSERVABLE and slot.backbone != Backbone.UNKNOWN:
        raise ValueError("unobservable decision has no determination proof")
    if slot.state == E.UNOBSERVABLE and slot.exposure not in (X.CANDIDATE, X.BLOCKED):
        raise ValueError("missing execution prerequisite")
    if slot.backbone != Backbone.UNKNOWN and (not slot.proof or slot.selected is None):
        raise ValueError("missing solution certificate")
    if slot.state == E.CONTRADICTED and slot.exposure != X.BLOCKED:
        raise ValueError("confirmed conflict must be blocked")
    if slot.exposure == X.DIRECT and (slot.assumption_tag or slot.state != E.DECLARED
                                     or slot.backbone != Backbone.DETERMINED):
        raise ValueError("direct exposure requires determined hard evidence")
