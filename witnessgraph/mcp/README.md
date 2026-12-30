# WitnessGraph MCP

Serve one released `wg-contract-1` file over stdio. The server uses Python and Pydantic. It builds a read-only index in memory and never opens the data files named in a contract. Launch it from a checkout containing `witnessgraph` or from an environment with the package on `PYTHONPATH`.

```sh
python -m witnessgraph.mcp --contract /absolute/path/to/contract.json
```

Use the local client to check discovery and make a request. Each instance owns one subprocess and issues one request at a time. Closing the context closes the pipes and waits for the server.

```python
from witnessgraph.mcp.client import MCPClient

with MCPClient("contract.json") as client:
    client.initialize()
    print([tool["name"] for tool in client.list_tools()])
    response = client.call_tool("wg_catalog_overview", {})
    items = response["structuredContent"]["items"]
    if items:
        reply = client.call_tool("wg_resolve_semantics", {"mentions": [items[0]["id"]]})
        print(reply["structuredContent"])
```

## What the tools return

| Tool | Arguments | Interpretation |
| --- | --- | --- |
| `wg_catalog_overview` | Optional `query`, `kind` and `limit` | Catalog IDs, entities, key columns, metrics and join topology. Pass `next_offset` back as `offset` to read more tables or, for an exact table name, more columns. |
| `wg_resolve_semantics` | `mentions` with up to five IDs or exact terms, or one free-text `query`. Optional `params` and `detail_offset` | Native `readable_compact` summaries, per-item state, dependencies, parameters, domain warnings and delivery accounting. Check search matches before using a formula. |
| `wg_inspect_joins` | `tables` with one to eight table names or entity labels, optional path `offset` | One name lists incident joins. Multiple names request connecting paths in order. Pass `next_offset` back as `offset` to retrieve further roles. Each edge includes the complete key pairs, cardinality in traversal order, scope, checks and which input measures may repeat. |
| `wg_check_query_plan` | `tables` and optional `joins`, `aggregations`, `filters` | Compares a structured plan to known keys and rules. A clean result covers only the checks in this contract. The tool does not run SQL. |

For example, this plan sums an order-level measure after joining detail rows.

```json
{
  "tables": ["orders", "lines"],
  "joins": [{"left": "orders", "right": "lines", "on": [["tenant", "tenant"], ["id", "order_id"]]}],
  "aggregations": [{"table": "orders", "column": "total", "op": "sum"}],
  "filters": [{"table": "orders", "column": "status", "value": "open"}]
}
```

If several lines can match one order, pre-aggregate lines by both key columns before summing order totals. For a presence test, filter on a distinct set of matching keys. A correlated scan of a large unindexed table can be expensive. Check unmatched rows and null keys separately. An absent path means this contract does not establish the requested equijoin. A sampled key or an inferred formula still needs verification at the intended grain.

Some contracts verify the keys and their observed cardinality while leaving the query's treatment of duplicates and null keys open. An edge marked `NEEDS_PARAMS` includes `sql_bag_params` for ordinary SQL equality, all matching rows and no implicit deduplication. Pass these as `params` with the edge's `root` to check that interpretation. The original contract stays unchanged. For a different policy, inspect the allowed values first.

Read `item_states` separately for each root. `EXECUTABLE` permits direct use under the listed assumptions. `NEEDS_PARAMS` names the required values, `NEEDS_CHECK` identifies evidence to verify, `AMBIGUOUS` calls for a choice, and `BLOCKED` identifies an unavailable definition or missing dependency. When the delivery budget drops an ID, request it separately or use the paged schema.

## Transport and evaluation

The client follows the [2025-11-25 lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) and sends `notifications/initialized` after `initialize`. The server also handles [2026-07-28 discovery](https://modelcontextprotocol.io/specification/2026-07-28/server/discover) with [per-request metadata](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning). Messages are UTF-8 JSON-RPC 2.0 lines. Replies include text and structured JSON. Unknown methods or tool names return protocol errors. Invalid tool arguments return actionable tool errors. Only `witnessgraph://catalog/overview` and `witnessgraph://catalog/index` are readable resources.

Use `--mcp` in the DAB, SQL fanout or OB T2 evaluation runner. Each model task discovers the server's tools and records calls, response digests, timings and errors. The ordinary task tools retain their execution limits. DAB accepts a pinned release with `--contract-path`. For SQL, the host passes a JSON `--table-map` from packaged source names to real SQL identifiers so supporting documentation stays outside the table list. For OB, only the predicted arm uses MCP and its input is the sanitized three-file T1 agent view. Tables, readers and equijoins carry `published_model` scope. Field lookup includes physical reader settings, file bindings, codebooks and units where published. A conditional mapping or a join with a residual predicate remains a constraint requiring a data check. The plan checker tests explicit literal domains and surfaces compound predicates for review. Predicted metrics also require a data check.

Run the offline stdio and runner tests with `python -m pytest -q tests/test_wg_mcp.py tests/test_mcp_evals.py`.
