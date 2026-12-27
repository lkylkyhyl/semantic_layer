from dataclasses import dataclass
from enum import StrEnum
from typing import Literal
import json

from .canonical import canonical_json, semantic_id

def enum(name, words):
    return StrEnum(name, {s: s for s in words.split()})

ObservationScope = enum("ObservationScope",
    "SCHEMA DOCUMENT PHYSICAL LOGICAL CANONICAL SYNTHETIC")
Completeness = enum("Completeness", "ABSENT SCHEMA_ONLY SAMPLE PARTIAL COMPLETE")
EvidenceState = enum("EvidenceState",
    "DECLARED VERIFIED_INSTANCE SUPPORTED UNDERDETERMINED CONTRADICTED UNOBSERVABLE")
ParamPolicy = enum("ParamPolicy", "FIXED REQUIRED OVERRIDABLE")
ExposurePolicy = enum("ExposurePolicy", "DIRECT CONDITIONAL CANDIDATE BLOCKED")
SourceBindingKind = enum("SourceBindingKind",
    "SAME_ROW SELF_REFERENCE DIRECT_JOIN VIA_ASSOCIATION GUARDED_CONSTANT GUARDED_SUBTYPE")
Backbone = enum("Backbone", "DETERMINED UNDERDETERMINED UNKNOWN")
Stage = enum("Stage", "DRAFT NATIVE PROJECTED RELEASED REJECTED")
IDs = tuple[str, ...]
Pairs = tuple[tuple[str, str], ...]
Target = Literal["ob", "burr", "dab"]
frozen = dataclass(frozen=True, slots=True, kw_only=True)

@frozen
class SourceRef:
    id: str
    kind: str
    path: str
    sha256: str
    locator: str
    completeness: Completeness

@frozen
class FieldRef:
    id: str
    owner: str
    ordinal: int
    raw: str
    name: str
    dtype: str
    unit: str | None
    nullable: bool | None
    lineage: IDs

@frozen
class Atom:
    id: str
    kind: str
    dtype: str
    value_json: str
    anchors: IDs

@frozen
class Expr:
    id: str
    op: str
    args: IDs
    dtype: str
    unit: str | None
    slots: Pairs

@frozen
class View:
    id: str
    kind: str
    q: str
    k: IDs
    g: IDs
    guard: str | None
    namespace: str | None
    binding: SourceBindingKind | None
    roles: Pairs
    slots: Pairs
    sources: IDs
    evidence: IDs

@frozen
class Evidence:
    id: str
    claim: str
    root: str
    anchors: IDs
    test: str
    scope: ObservationScope
    completeness: Completeness
    scope_hash: str
    state: EvidenceState
    support: tuple[int, int] | None

@frozen
class DecisionSlot:
    id: str
    kind: str
    domain: IDs
    selected: str | None
    backbone: Backbone
    state: EvidenceState
    param: ParamPolicy
    exposure: ExposurePolicy
    evidence: IDs
    proof: str | None
    assumption_tag: str | None = None

@frozen
class ConflictWitness:
    id: str
    check: str
    scope_hash: str
    anchors: IDs
    expected: str
    observed: str
    replay: str
    support: Pairs

@frozen
class ConflictClause:
    id: str
    scope_hash: str
    forbidden: Pairs
    witness: str
    minimal: bool

@frozen
class ProjectionLossReport:
    target: Target
    native_hash: str
    emitted: Pairs
    omitted: Pairs
    changed: Pairs
    readback_hash: str

@frozen
class Snapshot:
    id: str
    parent: str | None
    stage: Stage
    revision: str
    native_hash: str
    roots: IDs
    dependencies: Pairs
    gates: Pairs
    targets: Pairs
    losses: tuple[ProjectionLossReport, ...]


def make(cls, **values):
    """Construct an immutable, content-addressed object, ordering only unordered edges."""

    if cls is DecisionSlot:
        values.setdefault("assumption_tag", None)
    for key, value in values.items():
        if isinstance(value,(list,tuple)):
            values[key] = tuple(tuple(x) if isinstance(x,list) else x for x in value)
    for key in ("evidence", "roles", "slots", "anchors", "forbidden"):
        if key in values:
            values[key] = tuple(sorted(values[key]))
    obj = cls(**(values | {"id": semantic_id(cls.__name__, values)}))
    validate(obj)
    return obj


def validate(obj):
    """Local checks only. Cross-object invariants belong to commit gates."""

    if isinstance(obj, ProjectionLossReport):
        if obj.target not in ("ob", "burr", "dab"):
            raise ValueError("invalid projection target")
        return
    if not isinstance(obj.id, str) or not obj.id:
        raise ValueError("empty object ID")
    if isinstance(obj, (SourceRef, Evidence)) and obj.completeness not in Completeness:
        raise ValueError("invalid completeness")
    if isinstance(obj, Evidence) and (obj.scope not in ObservationScope or obj.state not in EvidenceState
                                      or not obj.scope_hash):
        raise ValueError("invalid observation")
    if isinstance(obj, View) and obj.binding is not None and obj.binding not in SourceBindingKind:
        raise ValueError("unknown binding")
    if isinstance(obj, FieldRef) and (obj.ordinal < 0 or not obj.name):
        raise ValueError("invalid field position or name")
    if isinstance(obj, (SourceRef, Atom)):
        encoded = obj.locator if isinstance(obj, SourceRef) else obj.value_json
        if canonical_json(json.loads(encoded)) != encoded:
            raise ValueError("noncanonical locator or constant")
    if isinstance(obj, DecisionSlot):
        if (obj.backbone not in Backbone or obj.state not in EvidenceState
                or obj.param not in ParamPolicy or obj.exposure not in ExposurePolicy):
            raise ValueError("invalid decision policy")
        if not obj.domain or len(set(obj.domain)) != len(obj.domain):
            raise ValueError("invalid finite domain")
        if obj.selected is not None and obj.selected not in obj.domain:
            raise ValueError("choice outside domain")
    if isinstance(obj, Evidence) and obj.support is not None:
        n, d = obj.support
        if d <= 0 or n < 0:
            raise ValueError("use None for unobservable support")
    if isinstance(obj, ConflictWitness) and len(dict(obj.support)) != len(obj.support):
        raise ValueError("witness has conflicting assignments")
    if isinstance(obj, ConflictClause):
        if tuple(sorted(obj.forbidden)) != obj.forbidden or len(dict(obj.forbidden)) != len(obj.forbidden):
            raise ValueError("clause requires ordered unique slots")
    if isinstance(obj, (View, Expr)):
        if len(dict(obj.slots)) != len(obj.slots):
            raise ValueError("duplicate decision role")
        if isinstance(obj, View) and len(dict(obj.roles)) != len(obj.roles):
            raise ValueError("duplicate binding role")
