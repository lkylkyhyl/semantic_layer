"""Exercise the wire contract, telemetry and cache keys without a model endpoint."""
from copy import deepcopy
from decimal import Decimal
from itertools import permutations
import json
import sys
from types import SimpleNamespace

import pytest

from witnessgraph.build import build
from witnessgraph.compiler.dab import native_contract
from witnessgraph.induction.client import INVALID_PROPOSAL, QwenClient, REJECTIONS
from witnessgraph.induction.engine import _base, _finish, _proposals
from witnessgraph.runtime.catalog import SECTIONS, WitnessGraphLayer, wire_bytes
from witnessgraph.runtime.parameters import valid_scalar
from witnessgraph.registry import SourceRegistry
from wg_experiments.runners.eval_27b_dab import _Monitor, _delivery
from wg_experiments.runners.revisions import intact, layered_digests, seal, versions
from wg_experiments.validation.official import catalog


def scalar_contract(dtype):
    return dict(nodes=[dict(id="q",op="PARAM",args=["p"],dtype=dtype,checks=["c"])],
                params=[dict(id="p",name="amount",policy="REQUIRED",dtype=dtype)],
                checks=[dict(id="c",status="OBSERVED")],
                catalog=[dict(id="q",name="query amount",kind="constraint")])


@pytest.mark.parametrize("view",["readable","readable_indexed"])
def test_displayed_catalog_title_resolves_only_when_unique(view):
    doc = dict(nodes=[dict(id="rule",op="LIT",args=[1],kind="scalar_rule",null_policy="WILDCARD")],
               catalog=[dict(id="entry",root="rule",name="Rate",aliases=["cost rule"],kind="constraint")])
    layer = WitnessGraphLayer(doc,view)
    item, = layer.browse()["items"]
    assert item["name"]!="Rate"
    for mention in (item["name"].swapcase(),"Rate","COST RULE","entry","rule"):
        answer = layer.resolve(mention)
        assert answer["complete"] and answer["delivery"]["returned_roots"]==["rule"]
    assert not WitnessGraphLayer(doc,"raw").resolve(item["name"])["complete"]

    doc["nodes"].append(dict(doc["nodes"][0],id="other"))
    doc["catalog"].append(dict(id="duplicate",root="other",name="rate",kind="constraint"))
    ambiguous = WitnessGraphLayer(doc,view)
    assert len({row["name"].casefold() for row in ambiguous.browse()["items"]})==1
    missing = ambiguous.resolve(item["name"])
    assert not missing["complete"] and not missing["delivery"]["returned_roots"]
    assert missing["missing"]==[item["name"]]
    assert ambiguous.resolve("entry")["delivery"]["returned_roots"]==["rule"]


@pytest.mark.parametrize("dtype,valid,invalid",[
    ("DECIMAL", ["2.1",Decimal("4.2"),1,1.25], ["bad",True,[],float("nan"),"NaN","1e999"]),
    ("DECIMAL(5,2)", ["9.87","999.99","999.9900"], ["1000","1.234",1000]),
    ("decimal128(8, 3)", [Decimal("-200.002")], ["123456.00"]),
    ("INT64", [0,2**63-1,-(2**63)], [False,1.5,2**63,-(2**63)-1]),
    ("BIGINT", ["42",7], ["false",{},1.4]),
    ("DOUBLE", [2,-4.5,"0.005"], [float("inf"),"-Infinity","1e-9999",True]),
    ("BOOL", [True,False], ["true",0,1]),
    ("DATE", ["2024-02-29"], ["2023-02-29","2020-11-11T12:00",False]),
    ("TIMESTAMP", ["2023-01-02T03:04:05Z","2024-02-29 22:03:08"], ["2023-01-02","2020-02-31T00:01",12]),
    ("STRING", ["","text"], [1,{},True]),
])
def test_scalar_validation_and_replay_status(dtype,valid,invalid):
    doc = scalar_contract(dtype)
    layer = WitnessGraphLayer(doc,"readable")
    missing = layer.resolve(["q"])
    assert not missing["executable"] and missing["missing_params"]==["p"]
    for v in valid:
        assert layer.resolve(["q"],{"params":{"p":v}})["executable"]
    for v in [*invalid,None]:
        p = layer.resolve(["q"],{"params":{"p":v}})
        assert p["complete"] and not p["executable"] and "p" in p["invalid_params"]
        assert p["missing_params"]==[] and not p["needs_replay"]
    doc["checks"][0]["status"]="UNOBSERVABLE"
    p = WitnessGraphLayer(doc,"readable").resolve(["q"],{"params":{"p":valid[0]}})
    assert p["needs_replay"] and not p["executable"] and not p["missing_params"] and not p["invalid_params"]


def test_scalar_nullable_and_bounds():
    spec = dict(dtype="DECIMAL(6,1)",nullable=True,minimum=-10,maximum=0)
    assert all(valid_scalar(spec,v) for v in [-10,0,None])
    assert not any(valid_scalar(spec,v) for v in [-11,1,False,"bad"])


def test_disjoint_delivery_causes_and_monitor():
    doc = dict(nodes=[dict(id="a",op="LIT",args=["a"*10000]),dict(id="b",op="LIT",args=["b"*10000]),
                      dict(id="c",op="REF",args=["x"]),dict(id="d",op="LIT",args=[1])])
    native = WitnessGraphLayer(doc,"readable")
    monitor = _Monitor(catalog(native))
    a = monitor.execute("resolve_semantics",dict(mentions=["a","b"]))
    assert not a["complete"] and a["delivery"]["returned_roots"]==["a"]
    assert a["delivery"]["budget_dropped_roots"]==["b"] and not a["delivery"]["missing_refs"]
    b = monitor.execute("resolve_semantics",dict(mentions=["c","d"]))
    assert b["missing"]==b["delivery"]["missing_refs"]==["x"]
    assert not b["delivery"]["budget_dropped_roots"] and not b["delivery"]["inner_budget_pruned"]
    assert monitor.bytes == [wire_bytes(a),wire_bytes(b)]
    d = _delivery([dict(delivery=monitor.delivery),{}])
    assert d["requested_roots"]==4 and d["returned_roots"]==3
    assert d["inner_budget_pruned"]==d["missing_refs"]==d["budget_dropped_roots"]==d["zero_resolve_tasks"]==1
    assert d["outer_truncated"]==0 and d["complete"]==0
    monitor = _Monitor(SimpleNamespace(execute=lambda name,args:{"truncated":True}))
    monitor.execute("resolve_semantics",dict(mentions=["a"]))
    assert monitor.delivery[0]["outer_truncated"] and monitor.truncated==1


def _fixture(tmp_path):
    (tmp_path/"events.json").write_text('[{"segment":"z","amount":1,"blue":true},{"segment":"g","amount":2,"blue":false}]')
    (tmp_path/"rules.json").write_text('[{"segment":[],"blue":true,"factor":2},{"segment":["g"],"blue":null,"factor":5}]')
    (tmp_path/"guide.md").write_text("# Rules\n\nEach rule applies if all filters match.\n\n"
            "segment: list type. Allowed client codes.\nblue: bool. Qualification filter.\n\n"
            "If a field is null it applies to all possible values.\n\nPrice = factor * principal / 100.\n")
    def model(req):
        if req["task"]=="DocClauseToAST":
            if "Price =" in req["evidence"][0][2]:
                names = {s[3].split(" (")[0]:s[0] for s in req["symbols"]}
                ops = [("SCAN",names["rules"]),("COL","n0",names["rules.factor"]),("PARAM",names["principal"]),
                       ("LIT",names["100"]),("MUL","n1","n2"),("DIV","n4","n3")]
                return dict(nodes=[[list(op),["e0"]] for op in ops],root="n5",key=[],grain=[],guard=None,policies=[])
            return {"abstain":"AMBIGUOUS"}
        return dict(pick="o0",cite=["e0"],alt=[])
    return native_contract(build(SourceRegistry(tmp_path).scan(),mode="wg_27b_auto",llm_client=model).graph)


def test_same_snapshot_ablation_and_reachable_ir(tmp_path):
    doc = _fixture(tmp_path)
    original = deepcopy(doc)
    raw,pretty,indexed = (WitnessGraphLayer(doc,v) for v in ("raw","readable","readable_indexed"))
    for q in ("segment","blue","Price","empty","wildcard"):
        assert [r["id"] for r in raw.browse(q)["items"]]==[r["id"] for r in pretty.browse(q)["items"]]
    roots = [n["id"] for n in doc["nodes"] if n.get("kind") in ("document_contract","scalar_rule","collection_rule")]
    assert len(roots)==3
    collection = next(n["id"] for n in doc["nodes"] if n.get("kind")=="collection_rule")
    for q in ("empty","wildcard","collection","drift","client"):
        assert collection in {r["id"] for r in indexed.browse(q)["items"]}
    monitor = _Monitor(catalog(indexed))
    assert len(monitor.manifest().splitlines())==3 and "constraint" in monitor.manifest()
    assert "resolve_semantics" in monitor.manifest()
    for k in roots:
        resolved = monitor.execute("resolve_semantics",dict(mentions=[k]))
        assert resolved["schema"]=="wg-contract-1" and resolved["complete"] and set(SECTIONS)<=resolved.keys()
        assert wire_bytes(resolved)<=3072
        assert not any(s in json.dumps(resolved) for s in ("excerpt_sha256","proof","sha256"))
        if k==collection:
            assert "length(rules.segment) = 0" in resolved["summary"]["expression"]
            assert resolved["summary"]["active_policies"]["Sens_match"]==1.0
            assert "RULE_TABLE_VACUOUS_EMPTY_WILDCARD_V2" in str(resolved["summary"])
            p = next(p for p in resolved["params"] if p.get("name")=="empty_collection_policy")
            override = indexed.resolve([k],{"params":{p["id"]:"EMPTY_SET"}})
            assert "length(" not in override["summary"]["expression"]
        elif "principal" in resolved["summary"]["expression"]:
            assert resolved["summary"]["expression"]=="rules.factor * :principal / 100"
            assert not resolved["executable"] and resolved["needs_replay"]
        verbose = monitor.execute("resolve_semantics",dict(mentions=[k],context={"verbose":True}))
        assert "excerpt_sha256" in str(verbose) and "proof" in str(verbose)
    for ordered in permutations(roots):
        result = indexed.resolve(list(ordered))
        assert result["complete"] and not result["delivery"]["inner_budget_pruned"]
        assert result["delivery"]["returned_roots"]==result["delivery"]["requested_roots"]==list(ordered)
    assert doc==original


def test_independent_revisions_and_record_seals():
    a,b = versions("dab","raw"),versions("dab","readable")
    assert a["build_revision"]==b["build_revision"] and a["scorer_revision"]==b["scorer_revision"]
    assert a["solver_revision"]!=b["solver_revision"]
    for layer in ("solver","scorer","build"):
        code = deepcopy(a["code"])
        code[layer]["changed.py"]="abc"
        revisions = layered_digests(code,a["dependencies"],a["config"])
        assert [k for k,v in revisions.items() if a[k]!=v]==[layer+"_revision"]
    row = seal({"prediction":"1"})
    assert intact(row) and not intact(dict(row,prediction="2"))


def test_scoring_changes_reuse_prediction_but_solver_changes_do_not(tmp_path,monkeypatch):
    from wg_experiments.runners import eval_27b_dab as runner
    monkeypatch.setattr(runner,"TMP",tmp_path)
    monkeypatch.setattr(runner,"DATA",tmp_path)
    (tmp_path/"dabstep.duckdb").write_bytes(b"synthetic")
    monkeypatch.setitem(sys.modules,"dabstep_eval.llm",SimpleNamespace(ChatClient=lambda **_:None))
    monkeypatch.setitem(sys.modules,"dabstep_eval.sandbox",SimpleNamespace(DABstepWorkspace=lambda **_:None))
    calls = []
    def solve(*args):
        calls.append("solve")
        return dict(status="ok",prediction="3",forced_final_used=False)
    def grade(row,task):
        calls.append("grade")
        return dict(row,official_correct=True,audited_ext_correct=True)
    monkeypatch.setattr(runner,"_solve",solve)
    monkeypatch.setattr(runner,"_grade",grade)
    args = SimpleNamespace(out_dir=tmp_path,workers=1,split="synthetic",view="raw",
                           versions=dict(solver_revision="s1",scorer_revision="g1"))
    info = dict(snapshot_id="fixed",build_revision="b1",unit="unit",manifest="m",signature="sig",
                validation={},seconds=0,llm_usage={"endpoint_used":None},degraded=False)
    def run():
        result = runner._evaluate(args,"test",info,None,[dict(task_id="a",level="easy")],["hash"],lambda:"mock")
        assert result["errors"]==0 and result["overall"]["official_correct"]==1
        assert result["builds"][0]["build_revision"]=="b1"
    run()
    run()
    assert calls==["solve","grade"]
    args.versions["scorer_revision"]="g2"
    run()
    assert calls==["solve","grade","grade"]
    args.versions["solver_revision"]="s2"
    args.view = "readable"
    run()
    assert calls[-2:]==["solve","grade"] and len(calls)==5
    log = tmp_path/"records.jsonl"
    log.write_text(log.read_text().replace('"prediction": "3"','"prediction": "4"'))
    run()
    assert calls[-2:]==["solve","grade"] and len(calls)==7


def test_terminal_proposal_counts_are_disjoint():
    req = dict(task="EntityBundleLabeling",symbols=[["s0","SRC","REL","x","e0"]],
               evidence=[["e0","HEADER","items"]],options=[["o0","SINGLE",["s0"],"x"]])
    tasks = [SimpleNamespace(key=str(i),registry=SimpleNamespace(task=req["task"],request=lambda:req)) for i in range(4)]
    responses = iter([dict(abstain="AMBIGUOUS"),INVALID_PROPOSAL,dict(wrong=True),TimeoutError()])
    def call(req):
        response = next(responses)
        if isinstance(response,Exception):
            raise response
        return response
    info = _base(1)
    assert not list(_proposals(tasks,call,1,info))
    _finish(info,0)
    assert [info[k] for k in REJECTIONS]==[1,2,0,0]
    assert info["invalid_proposals"]==3 and info["abstains"]==1
    def failed(*args):
        raise TimeoutError()
    c = QwenClient(transport=failed)
    info = _base(1)
    assert not list(_proposals(tasks[:1],c,1,info))
    _finish(info,0)
    assert info["llm_usage"]["transport_errors"]==info["invalid_proposals"]==1
