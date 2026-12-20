"""G7 and G8. A successful serializer alone cannot certify a projection."""
from .base import Loss
from ..canonical import canonical_json, digest


def prepare(compiler, graph, path):
    plan = compiler.project(graph)
    if not plan.documents or not plan.planned or set(plan.planned) != plan.coverage.keys():
        raise ValueError("projection coverage is incomplete")
    if any(plan.coverage[k] not in (Loss.EXACT, Loss.RENAMED) for k in plan.critical):
        raise ValueError("critical projection loss")
    if not any(state in (Loss.EXACT, Loss.RENAMED) for state in plan.coverage.values()):
        raise ValueError("empty supported projection")
    path.mkdir(parents=True, exist_ok=True)
    compiler.serialize(plan, path)
    return plan


def roundtrip(compiler, plan, path, native_hash):
    compiler.validation = {}
    compiler._validated = None
    compiler.validation = compiler.validate(path)
    if not compiler.validation.get("passed"):
        raise ValueError(f"{compiler.target} validation failed: {compiler.validation}")
    observed = compiler._validated if compiler._validated is not None else compiler.readback(path)
    compiler._validated = None
    compiler.last_readback = observed
    if not compiler.compare(plan, observed):
        raise ValueError(f"{compiler.target} readback mismatch")
    report = plan.report(compiler.target, native_hash, digest(observed))
    (path / "projection.json").write_text(canonical_json({"loss": report, "reasons": plan.reasons or {}}))
    return report
