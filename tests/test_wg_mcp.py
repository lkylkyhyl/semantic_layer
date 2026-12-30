"""End-to-end tests use the real server process with synthetic contract witnesses."""
import json
import subprocess
import sys

import pytest

from witnessgraph.mcp import PROTOCOL_VERSION, RPCError
from witnessgraph.mcp.client import MCPClient
from witnessgraph.mcp.server import META, MODERN


def contract():
    doc = dict(schema="wg-contract-1", sources=[], nodes=[], catalog=[],
               checks=[dict(id="seen", status="OBSERVED"), dict(id="ok", status="PASS"),
                       dict(id="review", status="UNOBSERVABLE", reason="needs a witness")],
               params=[dict(id="factor", policy="REQUIRED", dtype="INTEGER", domain=[1, 10])],
               unresolved=[dict(id="choice", kind="unit", exposure="CANDIDATE", domain=["g", "kg"]),
                           dict(id="deny", kind="scope", exposure="BLOCKED")])

    def node(nid, op, *args, **data):
        doc["nodes"].append(dict(id=nid, op=op, args=list(args), **data))

    def table(key, name, fields):
        doc["sources"].append(dict(id="s"+key, name=name, fields=fields, checks=["seen"]))
        node(key, "SCAN", "s"+key)
        for col in fields:
            node(key+col, "COL", key, col)
            doc["catalog"].append(dict(id=key+col, name=name+"."+col, kind="term", aliases=[col]))

    def link(key, a, b, pairs, card="NU", check="ok"):
        terms = []
        for i, pair in enumerate(pairs):
            terms.append(key+str(i))
            node(terms[-1], "EQ", *pair)
        node(key+"eq", "AND", *terms)
        node(key+"join", "JOIN", "INNER", a, b, key+"eq")
        node(key, "REF", key+"join", kind="relationship", binding="DIRECT_JOIN",
             cardinality=card, checks=[check])
        doc["catalog"].append(dict(id=key, kind="relation", name=key))

    table("a", "accounts.csv", ["tenant", "id", "region", "balance"])
    table("b", "bills.csv", ["tenant", "account", "id", "amount"])
    table("c", "lines.csv", ["bill", "item"])
    table("d", "unlinked.csv", ["item"])
    node("acct", "REF", "a", kind="entity", label="Customer", key=["atenant", "aid"], checks=["ok"])
    link("ba", "b", "a", [("btenant", "atenant"), ("aid", "baccount")])
    link("cb", "c", "b", [("cbill", "bid")])
    link("ca", "c", "a", [("citem", "aid")], "NN")
    link("cd", "c", "d", [("citem", "ditem")], check="review")
    node("scale", "PARAM", "factor")
    node("cost", "MUL", "bamount", "scale")
    node("formula", "REF", "cost", kind="document_contract", checks=["ok"], rowwise_verified=True)
    node("pending", "REF", "bamount", checks=["review"])
    node("undecided", "REF", "cbill", unresolved=["choice"])
    node("restricted", "REF", "a", unresolved=["deny"])
    node("domain", "REF", "aregion", kind="domain_review", roles={"field": "aregion"},
         drift=dict(status="DOC_EXAMPLE_DRIFT", unobserved=["east"], extra=["north"]))
    for key, name in (("formula", "Adjusted cost 调整额"), ("domain", "Regional codebook")):
        doc["catalog"].append(dict(id=key, name=name, kind="constraint"))
    return doc


@pytest.fixture
def release(tmp_path):
    path = tmp_path / "contract.json"
    path.write_text(json.dumps(contract(), ensure_ascii=False))
    return path


@pytest.fixture
def client(release):
    with MCPClient(release) as connection:
        connection.initialize()
        yield connection
    assert connection.process.returncode == 0


def invoke(client, tool, **arguments):
    result = client.call_tool("wg_"+tool, arguments)
    assert result["isError"] is False, result
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    return result["structuredContent"]


def test_stdio_lifecycle_discovery_and_resources(release):
    original = release.read_bytes()
    with MCPClient(release) as c:
        assert c.request("ping") == {}
        with pytest.raises(RPCError) as invalid:
            c.request("initialize", dict(protocolVersion=PROTOCOL_VERSION, capabilities={}, clientInfo={}))
        assert invalid.value.code == -32602
        greeting = c.initialize()
        assert greeting["protocolVersion"] == PROTOCOL_VERSION
        assert set(greeting["capabilities"]) == {"tools", "resources"}
        tools = c.list_tools()
        assert {t["name"] for t in tools} == {
            "wg_catalog_overview", "wg_resolve_semantics", "wg_inspect_joins", "wg_check_query_plan"}
        assert all(t["annotations"]["readOnlyHint"] and t["inputSchema"]["type"] == "object" for t in tools)
        resources = c.list_resources()
        assert len(resources) == 2
        for r in resources:
            content, = c.read_resource(r["uri"])
            assert content["uri"] == r["uri"] and content["mimeType"] == "application/json"
            assert json.loads(content["text"])
        with pytest.raises(RPCError) as err:
            c.read_resource(release.as_uri())
        assert err.value.code == -32002
        assert c.request("ping") == {}
    assert release.read_bytes() == original


def test_stdio_json_errors_notifications_and_metadata(release):
    meta = {META+"protocolVersion": MODERN, META+"clientCapabilities": {}}
    req = lambda method, rid, **params: json.dumps(dict(jsonrpc="2.0", method=method, params=params, id=rid))
    payload = [
        "{", "[]", req("ping", True), req("ping", None), '{"jsonrpc":"2.0","method":"notifications/cancelled"}',
        req("server/discover", "discovery", _meta=meta), req("tools/list", 3, _meta=meta),
        req("ping", 4, _meta={META+"protocolVersion": MODERN}),
        req("tools/list", 5, _meta={**meta, META+"protocolVersion": "2045-01-01"}),
        req("resources/read", 6, uri="file:///secret", _meta=meta),
        req("initialize", 7, clientInfo={"name": "a", "version": "1"}, protocolVersion="future", capabilities={}),
        '{"jsonrpc":"2.0","method":"notifications/initialized"}', req("bogus", 8), req("ping", "完成"),
    ]
    result = subprocess.run([sys.executable, "-B", "-m", "witnessgraph.mcp", "--contract", str(release)],
                            input="\n".join(payload)+"\n", capture_output=True, check=True, timeout=15, encoding="utf-8")
    replies = [json.loads(s) for s in result.stdout.splitlines()]
    assert result.stderr == "" and len(replies) == len(payload)-2
    assert [r["error"]["code"] for r in replies[:4]] == [-32700, -32600, -32600, -32600]
    assert replies[4]["id"] == "discovery" and MODERN in replies[4]["result"]["supportedVersions"]
    assert replies[5]["result"]["resultType"] == "complete" and len(replies[5]["result"]["tools"]) == 4
    assert replies[5]["result"]["cacheScope"] == "private" and replies[5]["result"]["ttlMs"] == 0
    assert [r["error"]["code"] for r in replies[6:9]] == [-32602, -32022, -32602]
    assert replies[9]["result"]["protocolVersion"] == PROTOCOL_VERSION
    assert replies[10]["error"]["code"] == -32601
    assert replies[11] == dict(jsonrpc="2.0", id="完成", result={})


def test_search_resolve_and_replay_all_states(client):
    first = invoke(client, "catalog_overview", limit=2)
    last = invoke(client, "catalog_overview", limit=2, offset=first["next_offset"])
    assert "next_offset" not in last
    assert len({t["name"] for t in first["tables"] + last["tables"]}) == first["table_count"] == 4
    data = invoke(client, "catalog_overview", query="调整额")
    assert data["items"][0]["id"] == "formula"
    assert data["metrics"][0]["rowwise_verified"]
    assert invoke(client, "catalog_overview", query="Customer")["schema"]["accounts.csv"][-1] == "balance"
    data = invoke(client, "resolve_semantics", mentions=["a", "formula", "pending", "undecided", "restricted"])
    assert {s["status"] for s in data["item_states"].values()} == {
        "EXECUTABLE", "NEEDS_PARAMS", "NEEDS_CHECK", "AMBIGUOUS", "BLOCKED"}
    assert data["missing_params"] == ["factor"]
    fixed = invoke(client, "resolve_semantics", mentions=["formula"], params={"factor": 10})
    assert fixed["item_states"]["formula"]["status"] == "EXECUTABLE" and fixed["summary"]
    assert invoke(client, "resolve_semantics", query="调整额")["search_matches"][0]["id"] == "formula"
    ambiguous = invoke(client, "resolve_semantics", mentions=["id", "balance"])["item_states"]
    assert ambiguous["abalance"]["status"] == "EXECUTABLE"
    assert {c["id"] for c in ambiguous["id"]["choices"]} == {"aid", "bid"}
    assert invoke(client, "resolve_semantics", mentions=["region"])["field_rules"]["domain"]["extra"] == ["north"]


def test_tool_failures_are_actionable_and_connection_survives(client):
    with pytest.raises(RPCError) as err:
        client.call_tool("write", {})
    assert err.value.code == -32602
    for name, args in [
        ("wg_catalog_overview", {"limit": -1}), ("wg_inspect_joins", {"tables": ["unseen"]}),
        ("wg_resolve_semantics", {"mentions": ["formula"], "params": {"factor": 123}}),
        ("wg_resolve_semantics", {"query": "unknownzzzz"}), ("wg_resolve_semantics", {}),
        ("wg_check_query_plan", {"tables": ["a"], "sql": "DROP TABLE a"})]:
        result = client.call_tool(name, args)
        assert result["isError"] and result["structuredContent"]["error"]
    assert client.request("ping") == {}


def test_paths_respect_keys_direction_and_review_status(client):
    data = invoke(client, "inspect_joins", tables=["Customer", "lines", "unlinked"])
    chain, direct = data["paths"]
    assert [e["root"] for e in chain] == ["ba", "cb"]
    assert chain[0]["on"] == [["tenant", "tenant"], ["id", "account"]]
    assert chain[0]["cardinality"] == "1:N" and chain[0]["may_repeat"] == ["accounts.csv"]
    assert direct[0]["cardinality"] == "M:N" and set(direct[0]["may_repeat"]) == {"lines.csv", "accounts.csv"}
    assert data["no_verified_path"] == [["lines.csv", "unlinked.csv"]]
    assert "aggregate bills.csv by (tenant, account)" in data["guidance"][0]
    assert {t["name"] for t in data["tables"]} == {"accounts.csv", "bills.csv", "lines.csv", "unlinked.csv"}


def test_check_proposed_plan(client):
    plan = dict(tables=["accounts", "bills"], joins=[dict(left="bills", right="accounts", on=[["account", "id"]])],
                aggregations=[dict(op="sum", column="balance", table="accounts")])
    check = lambda: invoke(client, "check_query_plan", **plan)
    assert {i["code"] for i in check()["issues"]} == {"partial_key", "disconnected"}
    plan["joins"][0]["on"].append(["tenant", "tenant"])
    assert [i["code"] for i in check()["issues"]] == ["fanout"]
    plan["aggregations"] = [dict(op="sum", column="amount", table="bills")]
    assert check()["status"] == "ok"
    plan["filters"] = [dict(table="accounts", column="region", value="east")]
    assert [i["code"] for i in check()["issues"]] == ["unobserved_value"]
    plan["tables"].append("lines")
    plan["joins"].append(dict(left="bills", right="lines", on=[["id", "bill"]]))
    assert {i["code"] for i in check()["issues"]} == {"fanout", "unobserved_value"}


def test_qualified_column_resolution_and_unknown_names(client):
    reply = invoke(client, "resolve_semantics", mentions=["Customer.region", "bills.amount", "absent"])
    assert reply["item_states"]["aregion"]["status"] == "EXECUTABLE"
    assert reply["item_states"]["bamount"]["status"] == "EXECUTABLE"
    assert reply["item_states"]["absent"]["status"] == "BLOCKED"
    data = invoke(client, "resolve_semantics", query="domain")
    assert data["field_rules"]["domain"]["unobserved"] == ["east"]


def test_failed_dependencies_and_residual_predicates_never_become_keys(release):
    doc = contract()
    for node in doc["nodes"]:
        if node["id"] == "baccount":
            node["checks"] = ["review"]
        if node["id"] == "caeq":
            node["args"].append("range")
    doc["nodes"].append(dict(id="range", op="GT", args=["citem", "aid"]))
    release.write_text(json.dumps(doc))
    with MCPClient(release) as c:
        c.initialize()
        data = invoke(c, "inspect_joins", tables=["accounts", "lines"])
        assert data["paths"] == [] and data["no_verified_path"] == [["accounts.csv", "lines.csv"]]


def test_sql_binding_keeps_real_edges_and_excludes_document_tables(release):
    doc = contract()
    doc["sources"].append(dict(id="notes", name="descriptions.csv", fields=["definition"]))
    doc["nodes"].append(dict(id="metadata", op="SCAN", args=["notes"]))
    doc["catalog"].append(dict(id="metadata", name="descriptions.csv", kind="mapping"))
    release.write_text(json.dumps(doc))
    names = {k+".csv": k for k in ("accounts", "bills", "lines", "unlinked")}
    with MCPClient(release, table_map=names) as c:
        c.initialize()
        data = invoke(c, "catalog_overview")
        assert data["table_count"] == 4 and data["join_count"] == 3
        assert "descriptions.csv" not in c.read_resource("witnessgraph://catalog/index")[0]["text"]
        assert invoke(c, "inspect_joins", tables=["bills", "accounts"])["paths"][0][0]["right"] == "accounts"


def test_wide_table_keeps_column_pages_whole(release):
    doc = contract()
    cols = [f"quantity_{i:04d}_international_measure" for i in range(700)]
    doc["sources"][0]["fields"].extend(cols)
    release.write_text(json.dumps(doc))
    with MCPClient(release) as c:
        c.initialize()
        first = invoke(c, "catalog_overview", query="accounts")
        second = invoke(c, "catalog_overview", query="accounts", offset=first["next_offset"])
        assert first["schema"]["accounts.csv"] + second["schema"]["accounts.csv"] == doc["sources"][0]["fields"][:128]
        reply = invoke(c, "resolve_semantics", mentions=["accounts"])
        assert reply["item_states"]["a"]["status"] == "BLOCKED"
        assert "page" in reply["item_states"]["a"]["next_action"]


def test_compiler_release_round_trip(tmp_path):
    from witnessgraph.build import build, compile_dab
    from witnessgraph.registry import SourceRegistry
    from witnessgraph.runtime.catalog import WitnessGraphLayer

    lake = tmp_path / "input"
    lake.mkdir()
    (lake / "customers.csv").write_text("customer_id,region\n" + "".join(
        f"C{i},R{i%3}\n" for i in range(8)))
    (lake / "invoices.csv").write_text("invoice_id,customer_id,amount\n" + "".join(
        f"I{i},C{i%8},{i%5}\n" for i in range(24)))
    built = build(SourceRegistry(lake).scan(), mode="l0_full")
    compiler = compile_dab(built, lambda layer: layer)
    snapshot = built.release(tmp_path / "store", compiler)
    source = tmp_path / "store" / "snapshots" / snapshot.id / "dab" / "contract.json"
    native = WitnessGraphLayer(compiler.last_readback, view="readable_compact")
    with MCPClient(source) as c:
        c.initialize()
        result = invoke(c, "inspect_joins", tables=["customers", "invoices"])
        (edge,), = result["paths"]
        assert edge["cardinality"] == "1:N" and edge["may_repeat"] == ["customers.csv"]
        assert edge["on"] == [["customer_id", "customer_id"]]
        assert native.resolve([edge["root"]])["executable"]
        actual = invoke(c, "resolve_semantics", mentions=["invoices.amount"])
        expected = native.resolve(actual["roots"])
        assert actual["roots"] and all(actual[k] == v for k, v in expected.items())


def test_conditional_path_preserves_required_policies_and_sample_scope(release):
    doc = contract()
    doc["sources"][1]["completeness"] = "SAMPLE"
    doc["unresolved"].append(dict(id="matches", kind="multiplicity", exposure="CANDIDATE"))
    doc["params"].append(dict(id="how", slot="matches", name="multiplicity", policy="REQUIRED",
                              domain=["AT_MOST_ONE", "ALL_MATCHES"]))
    join = next(n for n in doc["nodes"] if n["id"] == "bajoin")
    join.update(policies={"multiplicity": "matches"}, params=["how"], unresolved=["matches"])
    release.write_text(json.dumps(doc))
    with MCPClient(release) as c:
        c.initialize()
        query = dict(mentions=["ba"])
        data = invoke(c, "inspect_joins", tables=["accounts", "bills"])
        edge = data["paths"][0][0]
        assert edge["scope"] == "sample" and edge["sql_bag_params"] == {"how": "ALL_MATCHES"}
        assert edge["status"] == "NEEDS_PARAMS"
        actual = invoke(c, "resolve_semantics", **query, params=edge["sql_bag_params"])
        assert actual["item_states"]["ba"]["status"] == "EXECUTABLE"
        assert invoke(c, "resolve_semantics", **query)["item_states"]["ba"]["status"] == "NEEDS_PARAMS"
        plan = invoke(c, "check_query_plan", tables=["accounts", "bills"],
                      joins=[dict(left="accounts", right="bills", on=edge["on"])])
        assert plan["status"] == "review"
        assert {issue["code"] for issue in plan["issues"]} == {"sample_only", "join_parameters"}


def test_parallel_join_roles_remain_addressable(release):
    doc = contract()
    original = next(n for n in doc["nodes"] if n["id"] == "ba")
    for i in range(14):
        doc["nodes"].append(dict(original, id=f"extra{i}"))
    release.write_text(json.dumps(doc))
    with MCPClient(release) as c:
        c.initialize()
        args = dict(tables=["accounts", "bills"])
        first = invoke(c, "inspect_joins", **args)
        last = invoke(c, "inspect_joins", offset=first["next_offset"], **args)
        assert "next_offset" not in last
        paths = first["paths"] + last["paths"]
        assert first["path_count"] == len(paths) == 15
        assert len({edge["root"] for edge, in paths}) == len(paths)


def test_oversized_metric_has_the_same_delivery_state_in_overview_and_resolve(release):
    doc = contract()
    doc["nodes"].append(dict(id="wide", op="LIT", args=["x" * 50000], checks=["ok"], kind="metric"))
    doc["catalog"].append(dict(id="wide", name="Large metric", kind="constraint"))
    release.write_text(json.dumps(doc))
    with MCPClient(release) as c:
        c.initialize()
        entry = next(m for m in invoke(c, "catalog_overview")["metrics"] if m["id"] == "wide")
        answer = invoke(c, "resolve_semantics", mentions=["wide"])
        assert answer["delivery"]["budget_dropped_roots"] == ["wide"]
        assert entry["status"] == answer["item_states"]["wide"]["status"] == "BLOCKED"


def test_plan_uses_native_domain_drift_and_veto(release):
    doc = contract()
    domain = next(n for n in doc["nodes"] if n["id"] == "domain")
    domain["drift"] = dict(status="MATCH", unobserved=[])
    doc["nodes"].append(dict(id="rule", op="REF", args=["aid"], kind="scalar_rule", roles={"field": "aid"},
                             drift=dict(status="OBSERVED", satisfiability={"veto": "conflicting policies"})))
    release.write_text(json.dumps(doc))
    with MCPClient(release) as c:
        c.initialize()
        def check(column, value):
            return invoke(c, "check_query_plan", tables=["accounts"],
                          filters=[dict(table="accounts", column=column, value=value)])
        assert check("region", "north")["status"] == "ok"
        issue, = check("id", 7)["issues"]
        assert issue["code"] == "check_domain" and issue["warnings"] == ["conflicting policies"]
