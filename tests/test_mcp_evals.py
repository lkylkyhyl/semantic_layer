"""Offline solver fixtures replace only the model. Semantic calls use actual MCP stdio."""
import json
import sqlite3
import sys
from types import SimpleNamespace

import pytest
import yaml

from wg_experiments.runners import eval_27b_dab as dab, eval_27b_fanout as fan, eval_27b_ob_t2 as t2
from wg_experiments.runners import mcp_dab, mcp_tools
from wg_experiments.runners.mcp_ontology import ontology_contract
from wg_experiments.runners.revisions import versions
from wg_experiments.validation.official import CONTEXT


def _ext(**data):
    return [dict(vendor_name="EOB", data=json.dumps(data))]


@pytest.fixture
def ontology(tmp_path):
    root = tmp_path/"published"
    root.mkdir()
    dataset = dict(name="trips", fields=[dict(name="zone", datatype="String", expression='"Zone ID"',
                                              custom_extensions=_ext(value_labels={"NW": "Northwest"}))],
                   unique_keys=[["zone"]], custom_extensions=_ext(
                       source_kind="csv", raw={"path": "trip.csv"}, parse={"header": False, "names": ["Zone ID"]},
                       provenance="never show"))
    model = dict(datasets=[dataset], metrics=[dict(name="trip_count", expression="COUNT(trips.zone)")])
    mapping = dict(concept_mappings=[dict(concept="Zone", object_mappings=[dict(expression="trips.zone")])])
    concepts = dict(ontology=[dict(concept="Zone", requires=["value IN ('NW','O''Brien')"])])
    for name, data in (("semantic_model", model), ("ontology", concepts), ("mapping", mapping)):
        (root/f"unit.{name}.yaml").write_text(yaml.safe_dump(data))
    return root


@pytest.fixture
def contract(tmp_path, ontology):
    path = tmp_path/"contract.json"
    doc = ontology_contract(ontology, [f.name for f in ontology.glob("*.yaml")])
    path.write_text(json.dumps(doc))
    return path


def _reply(name=None, **kwargs):
    fn = dict(name=name, arguments=json.dumps(kwargs))
    calls = [dict(id="call", type="function", function=fn)] if name else []
    msg = dict(role="assistant", content="" if calls else "1", tool_calls=calls)
    return dict(ok=True, message=msg, content=msg["content"], tool_calls=calls, prompt_tokens=7, completion_tokens=3)


class Chat:
    def __init__(self, *replies):
        self.replies = iter(replies)
        self.tools = []
        self.prompts = []

    def complete(self, messages, tools, **options):
        assert options == {"max_tokens": 2048, "temperature": 0.0}
        self.tools.append([t["function"]["name"] for t in tools or ()])
        self.prompts.append(json.dumps(messages))
        return next(self.replies)


def test_projected_bindings_domain_and_metrics(contract):
    with mcp_tools.connect(contract) as session:
        data = json.loads(session.call("wg_resolve_semantics", dict(mentions=["trips.zone"])))
        info, = data["bindings"].values()
        assert info["header"] == "Zone ID" and info["iloc"] == 0
        assert data["readers"]["trips"]["source"] == {"path": "trip.csv"}
        assert data["readers"]["trips"]["parse"] == {"header": False}
        assert info["value_labels"]["NW"] == "Northwest"
        assert info["allowed_values"] == ["NW", "O'Brien"]
        overview = json.loads(session.call("wg_catalog_overview", {}))
        assert overview["metrics"][0]["status"] == "NEEDS_CHECK"
        assert data["readers"]["trips"]["scope"] == overview["tables"][0]["scope"] == "published_model"
        plan = dict(tables=["trips"], filters=[dict(table="trips", column="zone", value="unknown")])
        result = json.loads(session.call("wg_check_query_plan", plan))
        assert result["issues"][0]["code"] == "outside_domain"
        assert "never show" not in str(overview) + str(data) + str(result)


def test_dab_mcp_keeps_guard_and_charges_all_turns(monkeypatch, contract):
    monkeypatch.syspath_prepend(str(CONTEXT.parents[2]))
    client = Chat(_reply("wg_resolve_semantics", mentions=["trips.zone"]), _reply())
    ws = SimpleNamespace(list_files=lambda: [])
    task = dict(question="How many?", guidelines="Just the number.")
    row = mcp_dab.solve(task, client, ws, contract, dict(dab.SOLVER_CONFIG, max_turns=1))
    assert "wg_catalog_overview" in client.tools[0] and "browse_semantics" not in client.tools[0]
    assert "wg_resolve_semantics" in client.prompts[0] and "Northwest" in client.prompts[1]
    assert client.tools[1] == [] and row["forced_final_used"] and row["prediction"] == "1"
    assert row["prompt_tokens"] == 14 and row["completion_tokens"] == 6
    assert row["delivery"][0]["complete"] and dab._delivery([row])["calls"] == 1
    assert mcp_tools.statistics([row])["calls"] == {"wg_resolve_semantics": 1}


def test_dab_mcp_solver_revision_is_separate():
    static = versions("dab", "readable_compact")
    mcp = versions("dab", "readable_compact", mcp=True)
    assert static["build_revision"] == mcp["build_revision"]
    assert static["scorer_revision"] == mcp["scorer_revision"]
    assert static["solver_revision"] != mcp["solver_revision"]
    assert not any("/mcp/" in k for k in static["code"]["build"])
    assert "witnessgraph/mcp/server.py" in mcp["code"]["solver"]


def test_fanout_discovers_tools_and_executes_sql(monkeypatch, tmp_path, contract):
    database = tmp_path/"trips.db"
    with sqlite3.connect(database) as db:
        db.executescript("CREATE TABLE trips(zone TEXT); INSERT INTO trips VALUES ('NW');")
    sql = "SELECT count(*) FROM trips"
    model = Chat(_reply("wg_catalog_overview", query="trips"), _reply("run_sql", sql=sql), _reply("submit_sql", sql=sql))
    monkeypatch.setitem(sys.modules, "dabstep_eval.llm", SimpleNamespace(ChatClient=lambda **kw: model))
    task = dict(id="q", db_id="demo", db_path=database, question="Count trips.")
    row = fan._solve_mcp_task(task, "wg_27b_auto", "unused", (contract, {"trips": "trips"}), 3)
    assert "wg_inspect_joins" in model.tools[0] and "table_count" in model.prompts[1]
    assert row["sql"].rstrip(";") == sql and row["usage"]["calls"] == 3
    assert [e["name"] for e in row["mcp"]["events"]] == ["wg_catalog_overview"]


def test_t2_uses_only_sanitized_predictions_and_resumes(monkeypatch, tmp_path, ontology):
    model = Chat(_reply("wg_catalog_overview", query="trips"),
                 _reply("run_python", code="""import json
with open('out/q.json', 'w') as f:
    json.dump({'id': 'q', 'answer': 1}, f)
"""))
    monkeypatch.setitem(sys.modules, "dabstep_eval.llm", SimpleNamespace(ChatClient=lambda **kw: model))
    monkeypatch.setattr(t2, "_resolve_ontology", lambda *args: (ontology, "pred_ok"))
    monkeypatch.setattr(t2, "LAKES", tmp_path)
    monkeypatch.setattr(t2, "SCRATCH_T2", tmp_path/"scratch")
    (tmp_path/"test"/"unit").mkdir(parents=True)
    q = dict(dataset="test", unit="unit", qid="q", question="Count.", answer_type="scalar")
    args = ("test", "unit", [q], "pred:test", tmp_path, tmp_path/"run", "unused")
    rec = t2._solve_batch(*args, max_turns=1, mcp=True)
    assert rec["outcome"] == "delivered" and rec["isolation"] == {"landlock": 1, "failed": 0}
    assert model.tools[1] == ["run_python"] and "wg_catalog_overview" in model.tools[0]
    assert "table_count" in model.prompts[1] and "never show" not in str(rec)
    assert [t["isolation"] for t in rec["tool_calls"]] == ["mcp_stdio", "landlock"]
    assert t2._solve_batch(*args, max_turns=1, mcp=True) == rec
    assert len(model.tools) == 2
    rec["mcp"]["events"][0]["sha256"] = "0"*64
    assert not t2._valid_trace(rec, 1)


def test_conditional_mappings_and_complex_domains_require_verification(ontology, tmp_path):
    path = ontology/"unit.mapping.yaml"
    mapping = yaml.safe_load(path.read_text())
    rule = dict(target="local", when="trips.zone <> 'remote'", roles={"pickup": "trips.zone"})
    mapping.update(custom_extensions=_ext(conditional_mappings=[rule]))
    path.write_text(yaml.safe_dump(mapping))
    path = ontology/"unit.ontology.yaml"
    concepts = yaml.safe_load(path.read_text())
    concepts["ontology"][0]["requires"].append("length(value) > 1")
    path.write_text(yaml.safe_dump(concepts))
    release = tmp_path/"contract.json"
    release.write_text(json.dumps(ontology_contract(ontology, [p.name for p in ontology.glob("*.yaml")])))
    with mcp_tools.connect(release) as session:
        data = json.loads(session.call("wg_resolve_semantics", dict(mentions=["local"])))
        root, = data["roots"]
        assert data["item_states"][root]["status"] == "NEEDS_CHECK"
        assert data["bindings"][root] == rule
        plan = dict(tables=["trips"], filters=[dict(table="trips", column="zone", value="NW")])
        issue, = json.loads(session.call("wg_check_query_plan", plan))["issues"]
        assert issue["code"] == "check_domain" and len(issue["requires"]) == 2
