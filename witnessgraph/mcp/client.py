"""Synchronous stdio client for a single local WitnessGraph contract."""
from itertools import count
import json
from subprocess import PIPE, Popen
import sys

from . import PROTOCOL_VERSION, RPCError


class MCPClient:
    def __init__(self, contract, *, table_map=None):
        self.contract = contract
        self.table_map = table_map
        self._ids = count(1)

    def __enter__(self):
        command = [sys.executable, "-B", "-m", "witnessgraph.mcp", "--contract", str(self.contract)]
        if self.table_map is not None:
            command.extend(["--table-map", json.dumps(self.table_map)])
        self.process = Popen(command, stdin=PIPE, stdout=PIPE, encoding="utf-8")
        return self

    def __exit__(self, *exc):
        self.process.__exit__(*exc)
        if exc[0] is None and self.process.returncode:
            raise ChildProcessError(f"MCP server exited with {self.process.returncode}")

    def _send(self, message):
        line = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False, allow_nan=False)
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()

    def request(self, method, params=None):
        rid = next(self._ids)
        self._send(dict(id=rid, method=method, params={} if params is None else params))
        line = self.process.stdout.readline()
        if not line:
            raise EOFError("MCP server closed before replying")
        reply = json.loads(line)
        if reply.get("jsonrpc") != "2.0" or reply.get("id") != rid:
            raise ValueError("Mismatched MCP response")
        if "error" in reply:
            error = reply["error"]
            raise RPCError(error["code"], error["message"], error.get("data"))
        return reply["result"]

    def initialize(self):
        result = self.request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "witnessgraph-client", "version": "1.6"},
        })
        if result["protocolVersion"] != PROTOCOL_VERSION:
            raise ValueError("Unsupported MCP protocol version")
        self._send({"method": "notifications/initialized"})
        return result

    def list_tools(self):
        return self.request("tools/list")["tools"]

    def call_tool(self, name, arguments):
        return self.request("tools/call", dict(name=name, arguments=arguments))

    def list_resources(self):
        return self.request("resources/list")["resources"]

    def read_resource(self, uri):
        return self.request("resources/read", dict(uri=uri))["contents"]
