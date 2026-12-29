"""Publication describes a scoped claim, independently of target coverage."""
from enum import StrEnum
import json

from ..ir import Backbone, Completeness, EvidenceState
from ..v16_flags import enabled


class Publication(StrEnum):
    CERTIFIED = "CERTIFIED"
    SNAPSHOT_OBSERVED = "SNAPSHOT_OBSERVED"
    UNRESOLVED = "UNRESOLVED"


class Detail(StrEnum):
    MISSING_BUSINESS_IDENTITY = "MISSING_BUSINESS_IDENTITY"
    OCCURRENCE_MAPPED = "OCCURRENCE_MAPPED"
    TARGET_KEY_MISMATCH = "TARGET_KEY_MISMATCH"
    MISSING_PARTICIPANT_PATH = "MISSING_PARTICIPANT_PATH"
    SAMPLE_ONLY_SUGGESTION = "SAMPLE_ONLY_SUGGESTION"
    UNRESOLVED_OWNERSHIP = "UNRESOLVED_OWNERSHIP"
    MISSING_SOURCE_MAPPING = "MISSING_SOURCE_MAPPING"


def publication_level(evidence, *, grounded, invariant, represented):
    evidence = tuple(evidence)
    if not evidence or any(e.state not in (EvidenceState.DECLARED, EvidenceState.VERIFIED_INSTANCE,
                                           EvidenceState.SUPPORTED) for e in evidence):
        return Publication.UNRESOLVED
    observed = [e for e in evidence if e.state != EvidenceState.DECLARED]
    if not observed:
        return Publication.UNRESOLVED
    if grounded and invariant and represented and all(
            e.state == EvidenceState.VERIFIED_INSTANCE and e.completeness == Completeness.COMPLETE
            for e in observed):
        return Publication.CERTIFIED
    return Publication.SNAPSHOT_OBSERVED


def annotate(index, view, row, *, projection_evidence=()):
    """Never use the terminal (physical coverage) as proof of semantic identity."""
    from .base import Loss

    evidence = [index.objects[k] for k in view.evidence]
    if projection_evidence and enabled("ma") and view.kind=="association":
        # A projected participant path can be supported by the identity and
        # incidence witnesses even when the native view has no path claim.
        evidence.extend(index.objects[k] for k in projection_evidence)
    slots = {role:index.objects[s] for role,s in view.slots}
    determinate = all(s.backbone == Backbone.DETERMINED for role,s in slots.items()
                      if s.kind != "annotation" and role != "cardinality")
    represented = row["terminal"] in (Loss.EXACT, Loss.RENAMED)
    grounded = False
    details = row.setdefault("details", [])
    if view.kind == "relationship":
        grounded = any(e.test == "DDL_FK" and e.state == EvidenceState.DECLARED for e in evidence)
        represented &= not details and index.inclusion(view).get("kind") == "STRICT_FK"
        if not grounded and any(e.state == EvidenceState.SUPPORTED for e in evidence):
            details.append(Detail.SAMPLE_ONLY_SUGGESTION)
    elif view.kind == "entity":
        slot = slots["identity"]
        if row.get("identity_kind")=="member":
            evidence = [e for e in evidence if e.test=="MEMBER_IDENTITY"]
        elif not view.k:
            evidence = [e for e in evidence if e.test=="OCCURRENCE_ID"]
            if row.get("identity_kind")!="subject":
                details.append(Detail.MISSING_BUSINESS_IDENTITY)
        else:
            # Other UCCs in the domain need not describe the selected identity.
            cols = [index.column(k).name for k in view.k]
            evidence = [e for e in evidence if e.test == "LOGICAL_ID"]
            evidence.extend(e for k in slot.evidence if (e:=index.objects[k]).test == "UCC"
                            and json.loads(e.claim) == cols)
            grounded = slot.state == EvidenceState.DECLARED
    elif view.kind == "ENTITY_PROJECTION":
        from ..candidates.keys import identifier
        determinate = row.get("exact_projection", False)
        grounded = any(identifier(index.column(k).name) for k in view.k)
        if not determinate:
            details.append(Detail.UNRESOLVED_OWNERSHIP)
    elif view.kind in ("association", "SAME_ROW_RELATION") and not row.get("participant_paths"):
        details.append(Detail.MISSING_PARTICIPANT_PATH)
    if any(index.objects[k].state==EvidenceState.UNOBSERVABLE for k in view.evidence):
        represented = False
    row["scope"] = [index.objects[s].completeness for s in view.sources]
    row["publication"] = publication_level(evidence, grounded=grounded, invariant=determinate,
                                           represented=represented)
