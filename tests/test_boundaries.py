from dataclasses import replace, FrozenInstanceError
from datetime import datetime, date
from decimal import Decimal
from fractions import Fraction
import json
import pytest

from witnessgraph.canonical import canonical_json, semantic_id
from witnessgraph.compiler.base import TargetCompiler, Loss, Projection
from witnessgraph.evidence.scopes import (deduplicate, can_refute, observation, scope_hash,
                                          validate_evidence, validate_slot)
from witnessgraph.ir import (Atom, Expr, EvidenceState as State, ObservationScope as Scope, Stage,
                             Completeness as C, Backbone, DecisionSlot, ExposurePolicy, ParamPolicy, make)
from witnessgraph.registry import SourceRegistry
from witnessgraph.runtime.gates import NativeGraph, Gates
from witnessgraph.runtime.snapshot import SnapshotStore, affected, transition


def test_canonical_types_and_order():
    data = [date(2020, 1, 1), datetime(2020, 1, 1), b"x", Fraction(4, 6), Decimal("1.20")]
    assert json.loads(canonical_json(data)) == [
        {"$date": "2020-01-01"}, {"$datetime": "2020-01-01T00:00:00"}, {"$bytes": "78"},
        {"$fraction": [2, 3]}, {"$decimal": "1.20"}]
    for x in (float("nan"), float("inf"), Decimal("NaN")):
        with pytest.raises(ValueError):
            canonical_json(x)
    a = dict(id="x", roles=[("r", "2"), ("a", "3")], args=["x", "y"])
    b = dict(a, roles=list(reversed(a["roles"])), id="b", runtime=123)
    assert semantic_id("x", a) == semantic_id("x", b)
    assert semantic_id("x", a) != semantic_id("x", dict(a, args=["y", "x"]))


@pytest.fixture
def fixture(tmp_path):
    lake = tmp_path / "lake"
    lake.mkdir()
    (lake / "t.csv").write_text("a,b\n1,2\n")
    r = SourceRegistry(lake).scan()
    ref = r.sources["t.csv"]
    node = make(Expr, op="SCAN", args=(ref.id,), dtype="REL", slots=(), unit=None)
    return r, NativeGraph((ref, node), (node.id,))


def test_hash_once_and_stale_source(fixture, monkeypatch):
    reg, graph = fixture
    ref = graph.objects[0]
    monkeypatch.setattr("witnessgraph.registry.file_hash", lambda p: pytest.fail("rehash"))
    assert reg.register("t.csv") == ref
    with pytest.raises(FrozenInstanceError):
        ref.path = "bad"
    (reg.root / "t.csv").write_text("changed")
    with pytest.raises(OSError):
        reg.verify(ref)


@pytest.mark.parametrize("name", ["../x", "a/../x", "heldout.csv", "FROZEN.csv", "gold-ontology/a",
                                  "groundtruth.ttl", "map_d2rq.ttl", "mapping.json", "mappings/foo", "/x"], ids=[str(i) for i in range(10)])
def test_guard_before_io(fixture, name):
    with pytest.raises(PermissionError):
        fixture[0].register(name)


def test_guard_links_and_allowlist(fixture):
    reg = fixture[0]
    (reg.root / "alias").symlink_to("t.csv")
    with pytest.raises(PermissionError):
        reg.scan()
    with pytest.raises(PermissionError):
        SourceRegistry(reg.root, ["other"]).register("t.csv")
    assert list(SourceRegistry(reg.root, ["t.csv"]).scan().sources) == ["t.csv"]


def test_scope_matrix():
    args = dict(data_hash="s", reader_hash="r", folding="f", namespace="n", time_scope="t", assumptions=[])
    h = scope_hash(**args)
    for key in args:
        assert h != scope_hash(**(args | {key: ["x"] if key == "assumptions" else "x"}))
    e = observation(claim="x", root="r", anchors=["s"], test="UCC", scope=Scope.LOGICAL,
                    completeness=C.COMPLETE, scope_hash=h, state=State.VERIFIED_INSTANCE, support=(0, 0))
    assert e.support is None and len(deduplicate([e, replace(e, id="b")])) == 1
    for c in (C.SAMPLE, C.PARTIAL, C.SCHEMA_ONLY, C.ABSENT):
        with pytest.raises(ValueError):
            validate_evidence(replace(e, completeness=c))
    assert can_refute(target=C.SAMPLE) and not can_refute(missing=True, target=C.SAMPLE)
    assert can_refute(missing=True, closed_world=True)


def test_slot_evidence_is_independent_of_tie_break():
    s = make(DecisionSlot, kind="guard", domain=("TRUE", "OFF"), selected="TRUE",
             backbone=Backbone.DETERMINED, state=State.SUPPORTED, param=ParamPolicy.FIXED,
             exposure=ExposurePolicy.CONDITIONAL, evidence=(), proof="certificate")
    validate_slot(s)
    with pytest.raises(ValueError):
        validate_slot(replace(s, state=State.UNDERDETERMINED))
    with pytest.raises(ValueError):
        validate_slot(replace(s, exposure=ExposurePolicy.DIRECT))


class Echo(TargetCompiler):
    target = "dab"

    def capabilities(self):
        return {"SCAN"}

    def project(self, graph):
        return Projection({"root": graph.roots[0]}, {graph.roots[0]: Loss.EXACT}, graph.roots)

    def serialize(self, plan, path):
        (path / "model.json").write_text(json.dumps(plan.documents))

    def validate(self, path):
        return {"passed": True}

    def readback(self, path):
        return json.loads((path / "model.json").read_text())


@pytest.mark.parametrize("step", ["NATIVE", "PROJECTED", "before_move", "before_current", "after_current"])
def test_atomic_fault(tmp_path, fixture, step):
    registry, graph = fixture
    store = SnapshotStore(tmp_path / "run")
    snap = store.commit(graph, registry, [Echo()])

    def fail(at):
        if step == at:
            raise OSError(at)

    with pytest.raises(OSError):
        store.commit(graph, registry, [Echo()], fault=fail)
    assert store.load()["snapshot"]["id"] == snap.id
    assert list((store.root / "rejected").glob("*/failure.json"))
    assert store.commit(graph, registry, [Echo()]).parent == snap.id


def test_native_rejections(fixture):
    r, g = fixture
    source, scan = g.objects
    for bad in (replace(scan, op="EXEC"), replace(scan, args=(scan.id,)), replace(scan, args=("gone",)),
                replace(scan, dtype="BOOL"), replace(source, sha256="x")):
        graph = replace(g, objects=tuple(bad if o.id == bad.id else o for o in g.objects))
        with pytest.raises((ValueError, PermissionError)):
            Gates(graph, r).native()
    literal = make(Atom, value_json="1", anchors=(), kind="LIT", dtype="INT")
    with pytest.raises(ValueError, match="unanchored"):
        Gates(replace(g, objects=g.objects + (literal,)), r).native()


def test_invalid_transition_and_invalidation():
    assert affected(["a"], [("b", "a"), ("c", "b"), ("d", "x")]) == {"a", "b", "c"}
    with pytest.raises(ValueError):
        transition(Stage.DRAFT, Stage.RELEASED)
