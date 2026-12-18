from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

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
    "SAME_ROW SELF_REFERENCE DIRECT_JOIN VIA_ASSOCIATION GUARDED_CONSTANT")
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
