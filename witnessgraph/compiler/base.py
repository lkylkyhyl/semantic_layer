"""Targets use injected public validators. No evaluator dependencies in the native library."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum

from ..ir import ProjectionLossReport


class Loss(StrEnum):
    EXACT = "EXACT"
    RENAMED = "RENAMED"
    STRUCTURAL_LOSS = "STRUCTURAL_LOSS"
    SEMANTIC_LOSS = "SEMANTIC_LOSS"
    UNSUPPORTED = "UNSUPPORTED"
    REJECTED = "REJECTED"


@dataclass(slots=True)
class Projection:
    documents: dict
    coverage: dict[str, Loss]
    planned: tuple[str, ...]
    critical: tuple[str, ...] = ()
    reasons: dict | None = None

    def report(self, target, native_hash, readback_hash):
        emitted, omitted, changed = [], [], []
        for key, state in sorted(self.coverage.items()):
            if state in (Loss.UNSUPPORTED, Loss.REJECTED):
                omitted.append((key, state.value))
            else:
                emitted.append((key, state.value))
                if state != Loss.EXACT:
                    changed.append((key, state.value))
        return ProjectionLossReport(target=target, native_hash=native_hash, emitted=tuple(emitted),
                                    omitted=tuple(omitted), changed=tuple(changed), readback_hash=readback_hash)


class TargetCompiler(ABC):
    target: str
    validation: dict

    @abstractmethod
    def capabilities(self): ...

    @abstractmethod
    def project(self, native_snapshot) -> Projection: ...

    @abstractmethod
    def serialize(self, projection, staging_dir): ...

    @abstractmethod
    def validate(self, staging_dir) -> dict: ...

    @abstractmethod
    def readback(self, staging_dir) -> dict: ...

    def compare(self, projection, readback):
        return readback == projection.documents


def native_tables(graph):
    """Index the released physical anchors once, including every member of a folded scan."""
    from collections import defaultdict
    import json
    from ..ir import FieldRef, SourceRef

    fields, tables, sources = defaultdict(list), {}, {}
    for obj in graph.objects:
        if isinstance(obj, FieldRef):
            fields[obj.owner].append(obj)
    for source in graph.objects:
        if not isinstance(source, SourceRef):
            continue
        locator = json.loads(source.locator)
        if "blocks" not in locator:
            sources[source.path] = source
            continue
        columns = sorted(fields[source.id], key=lambda f: f.ordinal)
        schema = tuple((f.raw, f.name) for f in columns)
        for position, block, sheet, count in locator["blocks"]:
            tables[tuple(position)] = (schema, count)
    return sources, tables
