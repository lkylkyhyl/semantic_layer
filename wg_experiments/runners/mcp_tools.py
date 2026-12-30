"""One stdio MCP session per question. Expose only the server's discovered tools."""
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
from time import perf_counter

from witnessgraph.mcp.client import MCPClient
from witnessgraph.registry import file_hash
from .phase3 import fingerprint


class ToolSession:
    def __init__(self, client):
        self.client = client
        greeting = client.initialize()
        discovered = client.list_tools()
        self.functions = [dict(type="function", function=dict(
            name=t["name"], description=t["description"], parameters=t["inputSchema"]
        )) for t in discovered]
        self.names = {t["name"] for t in discovered}
        self.identity = dict(protocol=greeting["protocolVersion"], server=greeting["serverInfo"],
                             contract_sha256=file_hash(client.contract), tools_sha256=fingerprint(discovered))
        if client.table_map is not None:
            self.identity["table_map_sha256"] = fingerprint(client.table_map)
        self.instructions = greeting["instructions"]
        self.events = []

    def manifest(self):
        return self.instructions

    def call(self, name, args):
        start = perf_counter()
        result = self.client.call_tool(name, args)
        text = result["content"][0]["text"]
        raw = text.encode("utf-8")
        self.events.append(dict(name=name, arguments=args, is_error=result["isError"], bytes=len(raw),
                                sha256=sha256(raw).hexdigest(), seconds=round(perf_counter()-start, 6)))
        return text

    def record(self):
        return dict(**self.identity, events=self.events)


@contextmanager
def connect(contract, *, table_map=None):
    with MCPClient(contract, table_map=table_map) as client:
        yield ToolSession(client)


def statistics(records):
    sessions = [r["mcp"] for r in records if "mcp" in r]
    events = [e for s in sessions for e in s["events"]]
    return dict(sessions=len(sessions), tasks_using_tools=sum(bool(s["events"]) for s in sessions),
                calls=dict(Counter(e["name"] for e in events)), errors=sum(e["is_error"] for e in events),
                response_bytes=sum(e["bytes"] for e in events),
                roundtrip_s=round(sum(e["seconds"] for e in events), 3))
