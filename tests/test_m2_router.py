"""Synthetic routing and induction checks. No model server required."""
from collections import namedtuple
from dataclasses import replace
import json
import math
import os
import random
from types import SimpleNamespace as NS

import pytest

from witnessgraph.build import build
from witnessgraph.candidates.topology import Pool
from witnessgraph.canonical import canonical_json
from witnessgraph.induction import client, engine, tasks
from witnessgraph.induction.router import RouterConfig, apply_program_decision, load_config, plan
from witnessgraph.induction.tasks import Patch, Task
from witnessgraph.ir import Backbone
from witnessgraph.registry import SourceRegistry

Evidence = namedtuple("Evidence", "id state anchors")


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for name in list(os.environ):
        if name.startswith("WG_M2"):
            monkeypatch.delenv(name)
    for name in ("WG_DECISION", "WG_NEURAL"):
        monkeypatch.setenv(name, "0")


def test_config(tmp_path, monkeypatch):
    monkeypatch.setenv("WG_M2_PROFILE", str(tmp_path / "profile"))
    for flag in ("0", "true", "01"):
        monkeypatch.setenv("WG_M2", flag)
        assert load_config() is None
    monkeypatch.setenv("WG_M2", "1")
    profile = RouterConfig().profile | dict(default_lambda=.4, default_mu=.6)
    (tmp_path / "profile").write_text(json.dumps(profile))
    assert load_config() == RouterConfig(profile=profile, lam=.4, mu=.6)
    for key, value in dict(LAMBDA="2", MU="0", MIXED="1", SEED="7",
                           POLICY="random", BUDGET_RATIO="0.5").items():
        monkeypatch.setenv("WG_M2_" + key, value)
    assert load_config() == RouterConfig(profile, 2., 0., .5, "random", 7, True)
    monkeypatch.setenv("WG_M2_BUDGET_RATIO", "1.1")
    with pytest.raises(ValueError):
        load_config()


def slot(kind="join_key", value="SET", state=Backbone.DETERMINED):
    pool = Pool((), ())
    pool.choices["x"] = NS(kind=kind, owner="r")
    sol = NS(backbone={"x": state}, assignment={"x": value})
    name = ("EntityBundleLabeling" if kind in ("entity_bundle", "entity_layout") else
            "ConditionalRoleJudgment" if kind == "guard" else "RelationTopologyChoice")
    reg = NS(task=name, options={"o0": NS(patch=Patch("x", value, {"label": "X"}))},
             evidence={"e0": Evidence("a", "SUPPORTED", ("p",)),
                       "e1": Evidence("b", "DECLARED", ("q",)),
                       "e2": Evidence("c", "CONTRADICTED", ("r",))})
    return Task("structure:x", reg, "x"), pool, sol


def one(task, pool, sol, **kwargs):
    decision, = plan([task], pool, sol, epoch=1, cfg=RouterConfig(**kwargs))
    return decision


@pytest.mark.parametrize("kind,value,program", [
    ("join_key", "SET", True), ("join_key", "OFF", False),
    ("association", "REIFY", True), ("association", "UNRESOLVED", False),
    ("entity_bundle", "BUNDLE", True), ("entity_bundle", "SINGLE", False),
    ("guard", "GUARDED_SUBTYPE", True), ("guard", "TRUE", False),
    ("entity_layout", "UNION", False), ("identity", "KEY", False),
    ("cardinality", "UU", False),
])
def test_determined(kind, value, program):
    task, pool, sol = slot(kind, value)
    d = one(task, pool, sol, policy="skip_det")
    assert d.U == 0
    if program:
        assert (d.action, d.option_id, d.reason) == ("Program", "o0", "determined_program")
        assert apply_program_decision(task, d) == (task, task.registry.options["o0"].patch,
            (task.registry.evidence["e0"], task.registry.evidence["e1"]))
    else:
        assert (d.action, d.reason) == ("Stop", "determined_no_meta")


@pytest.mark.parametrize("fault", ["anchor", "contradicted", "cap", "slot", "value", "metadata"])
def test_unsafe(fault):
    task, pool, sol = slot()
    reg = task.registry
    if fault == "cap":
        reg.options.clear()
    elif fault == "anchor":
        reg.evidence = {"e0": Evidence("a", "SUPPORTED", ())}
    elif fault == "contradicted":
        reg.evidence = {"e2": reg.evidence["e2"]}
    else:
        reg.options["o0"].patch = replace(reg.options["o0"].patch, **{fault: None})
    d = one(task, pool, sol)
    assert (d.action, d.reason) == ("Stop", "determined_no_safe_option")


def test_contested_and_unknown():
    task, pool, sol = slot()
    pool.contested["x"] = ()
    pool.traces["x"] = NS(comparisons=[dict(voi=.25), dict(voi=2)])
    d = one(task, pool, sol, policy="skip_det")
    assert (d.action, d.U) == ("27B", .25)
    pool.traces.clear()
    assert one(task, pool, sol).U == 1
    pool.relations = (NS(id="r", diagnostics={"t4_voi": {"x": ("SET", None, .7)}}),)
    assert one(task, pool, sol).U == .7
    pool.contested.clear()
    for state in (Backbone.UNKNOWN, Backbone.UNDERDETERMINED):
        sol.backbone["x"] = state
        assert one(task, pool, sol).action == "27B"


def test_prune_contested(monkeypatch):
    task, pool, sol = slot(value="OFF")
    pool.contested["x"] = ()
    monkeypatch.setenv("WG_M2", "1")
    assert one(task, pool, sol, prune_contested=False).action == "27B"
    monkeypatch.setenv("WG_M2_PRUNE_CONTESTED", "1")
    d, = plan([task], pool, sol, epoch=1)
    assert (d.action, d.reason, d.U, d.scores) == (
        "Stop", "protocol_invalid_contested", 0., {"Stop": 0.})


def test_prune_preserves_review_and_distinction():
    task, pool, sol = slot(value="OFF")
    pool.contested["x"] = ()
    cfg = RouterConfig(prune_contested=True)
    for epoch, t in ((2, task), (1, replace(task, distinction=()))):
        d, = plan([t], pool, sol, epoch=epoch, cfg=cfg)
        assert d.action == "27B"


def test_budget():
    fixed, pool, sol = slot()
    for i in range(5):
        pool.links[i] = True
        pool.choices[i] = NS(values={"on": NS(left="r", right=str(i)), "OFF": None})
        sol.assignment[i] = "on" if i < 4 else "OFF"
    tasks = [Task("entity:" + k, NS(task="EntityBundleLabeling"), k + ":identity")
             for k in ("z", "r", "a", "y")]
    tasks.append(fixed)
    for policy in ("m2", "u_only", "random"):
        cfg = RouterConfig(policy=policy, lam=100, budget_ratio=.5)
        def run(batch):
            return plan(batch, pool, sol, epoch=1, cfg=cfg)
        decisions = run(tasks)
        assert decisions[1].I == pytest.approx(1 + math.log1p(4))
        assert decisions[-1].action == "Program"
        selected = {d.key for d in decisions if d.action == "27B"}
        assert len(selected) == 2
        assert all(d.reason == "budget_cut_" + policy for d in decisions if d.action == "Stop")
        if policy == "m2":
            assert selected == {"entity:r", "entity:a"}
        elif policy == "u_only":
            assert selected == {"entity:z", "entity:y"}
        else:
            keys = sorted(t.key for t in tasks[:-1])
            random.Random(43).shuffle(keys)
            assert selected == set(keys[:2])
            assert run(reversed(tasks)) == decisions[::-1]


def test_d2_gate_and_sensitivity():
    task, pool, sol = slot(state=Backbone.UNKNOWN)
    cfg = RouterConfig(mixed=True, policy="skip_det", lam=10)
    for row in cfg.profile["tasks"].values():
        row["D2"].update(feasible=True, p=1., t=0., c=0.)
    reg = task.registry
    cases = [task, replace(task, key="entity:r"), replace(task, document=True),
             replace(task, registry=NS(task="EntityBundleLabeling"))]
    for d in plan(cases, pool, sol, epoch=1, cfg=cfg):
        assert d.action == "27B" and "D2" not in d.scores
    review = Task("review:x", NS(task="L2ConflictArbitration", evidence=reg.evidence))
    obs = {"a": NS(boundaries=[dict(Sens_match=.1), dict(Sens_match=.6)]),
           "other": NS(boundaries=[dict(Sens_match=1.)])}
    d, = plan([review], pool, sol, epoch=2, cfg=cfg, observations=obs)
    assert (d.action, d.I, d.U) == ("27B", 1.6, 1.)
    assert "D2" not in d.scores
    pub = replace(task, key="publication:r")
    d, = plan([pub], pool, sol, epoch=1, cfg=cfg)
    assert d.action == "D2"
    cfg.profile["tasks"][d.task_class]["D2"]["feasible"] = False
    assert plan([pub], pool, sol, epoch=1, cfg=cfg)[0].action == "27B"


@pytest.mark.parametrize("codes,unit,protocol,expected", [
    ((), None, True, "D2"), (("v",), None, True, "27B"),
    ((), "s", True, "27B"), ((), None, False, "27B"),
])
def test_attribute(codes, unit, protocol, expected):
    _, pool, sol = slot()
    req = dict(task="AttrSemanticsExtraction", symbols=[["s0","FIELD","X","INT64","e0"]],
               evidence=[["e0","STAT",'["s0",{"enum":[1]}]']], options=[["o0","LABEL",["s0"],"x"]])
    if protocol:
        req["protocol"] = "column-items-v1"
    task = Task("properties:r", NS(task=req["task"], request=lambda: req),
                attributes={"s0": NS(codes=codes, unit_symbol=unit)})
    d = one(task, pool, sol, mixed=True)
    assert (d.U, d.action) == (.5, expected)
    assert d.scores["27B"] == pytest.approx(.5 * .82 - .08 * 1.6 - .05 * 1.1)
    if expected == "D2":
        mock = client.QwenClient(transport=lambda *args: {"answers": {"q0": {"probabilities": {"YES": 1}}}})
        assert client._propose_with_decision2(mock, req, client.monotonic() + 10) == {
            "items": [["s0", "enum", "e0"]]}


def test_explicit_transport(monkeypatch):
    req = dict(task="ConditionalRoleJudgment", symbols=[["s0","FIELD","X","INT64","e0"]],
               evidence=[["e0","HEADER","x"]], options=[["o0","ROLE",["s0"],"x"]])
    urls = []
    def transport(url, data, timeout):
        urls.append(url)
        if url.endswith("/decisions"):
            return {"answers": {"pick": {"probabilities": {"o0": 1}}}}
        if url.endswith("/models"):
            return {"data": [{"id": client.MODEL}]}
        return {"choices": [{"message": {"content": '{"abstain":"AMBIGUOUS"}'}}]}
    monkeypatch.setattr(client, "_http", transport)
    mock = client.QwenClient()
    monkeypatch.setenv("WG_M2", "1")
    assert mock.propose(req, action="D2") == client.INVALID_PROPOSAL
    assert not urls
    monkeypatch.setenv("WG_M2_MIXED", "1")
    assert mock.propose(req, action="D2")["pick"] == "o0"
    assert urls[-1].endswith("/decisions")
    monkeypatch.setenv("WG_DECISION", "1")
    assert "abstain" in mock.propose(req, action="27B")
    assert urls[-1].endswith("/chat/completions")
    assert mock.propose(req)["pick"] == "o0"
    monkeypatch.setattr(client, "_propose_with_decision2", lambda *args: None)
    before = list(urls)
    assert mock.propose(req, action="D2") == client.INVALID_PROPOSAL
    assert urls == before and "D2" in mock.errors[-1]


def test_induce(tmp_path, monkeypatch):
    monkeypatch.setattr(tasks, "field_items", lambda *args: {})
    path = tmp_path / "r.csv"
    path.write_text("x,y\n1,11\n2,17\n3,23\n4,31\n")
    calls, patches = [], []
    original = engine.Enrichment.propose
    def track(self, task, patch, evidence):
        patches.append(task.key)
        return original(self, task, patch, evidence)
    monkeypatch.setattr(engine.Enrichment, "propose", track)
    def propose(req, **kwargs):
        calls.append((req, kwargs))
        return {"pick":"o0", "alt":[], "cite":["e0"]} if req["task"] == "EntityBundleLabeling" else {
            "abstain":"AMBIGUOUS"}
    def run():
        calls.clear()
        patches.clear()
        registry = SourceRegistry(tmp_path)
        registry.register(path.name)
        return build(registry, mode="wg_27b_strict", llm_client=propose, workers=1)
    base = run()
    baseline = canonical_json([e.graph.objects for e in base.epochs]), list(calls)
    assert calls and all(not kw for _, kw in calls)
    assert any(k.startswith("properties:") for k in patches)
    monkeypatch.setenv("WG_M2", "0")
    off = run()
    assert baseline == (canonical_json([e.graph.objects for e in off.epochs]), calls)
    assert all("m2_router" not in e.telemetry for e in off.epochs)
    monkeypatch.setenv("WG_M2", "1")
    monkeypatch.setenv("WG_M2_LAMBDA", "1e10")
    stopped = run()
    assert not calls and stopped.llm_usage["calls"] == 0
    assert not any(k.startswith(("entity:", "properties:")) for k in patches)
    for e in stopped.epochs[1:]:
        assert set(e.telemetry["m2_router"]["counts_by_action"]) <= {"Program", "Stop"}
        assert "fallback" not in e.telemetry
    monkeypatch.setenv("WG_M2_POLICY", "skip_det")
    active = run()
    assert calls and all(kw == {"action":"27B"} for _, kw in calls)
    info = active.epochs[1].telemetry
    assert info["label_only_batches"] > 0
    assert any(k.startswith("properties:") for k in patches)
    assert info["m2_router"]["counts_by_action"]["27B"] == sum(info["tasks"].values())


def test_tier_weights():
    struct_t, pool, sol = slot(kind="entity_bundle", value="BUNDLE", state=Backbone.UNDERDETERMINED)
    entity_t = Task("entity:r", NS(task="EntityBundleLabeling"), "r:identity")
    profile = RouterConfig().profile | dict(tier_weights={"EntityBundleLabeling_entity": 0.15})
    cfg = RouterConfig(profile=profile, policy="m2", budget_ratio=0.5)
    decs = plan([entity_t, struct_t], pool, sol, epoch=1, cfg=cfg)
    assert decs[0].I == pytest.approx(0.15)
    assert decs[1].I == pytest.approx(1.0)
    assert decs[0].action == "Stop" and decs[1].action == "27B"
