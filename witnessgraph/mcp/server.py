"""One immutable contract per process. Stdout contains only JSON-RPC responses."""
import json

from pydantic import ValidationError

from . import PROTOCOL_VERSION, RPCError
from .semantics import Catalog, LookupFailure, TOOLS

MODERN = "2026-07-28"
META = "io.modelcontextprotocol/"
INFO = {"name": "witnessgraph", "version": "1.6"}
CAPABILITIES = {"tools": {}, "resources": {}}
INSTRUCTIONS = ("Find relevant IDs with wg_catalog_overview(query). Before computing, call "
                "wg_resolve_semantics(mentions) for formulas, filters and field bindings. Use EXECUTABLE "
                "entries independently and follow next_action for the others. Check grain and join direction.")
RESOURCES = {
    "witnessgraph://catalog/overview": "Contract overview",
    "witnessgraph://catalog/index": "Catalog IDs and names",
}


def _encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _error(rid, code, message, data=None):
    error = dict(code=code, message=message)
    if data is not None:
        error["data"] = data
    return dict(jsonrpc="2.0", id=rid, error=error)


def _invalid_number(token):
    raise ValueError(token)


def _call(catalog, params):
    name = params.get("name")
    if not isinstance(name, str) or name not in TOOLS:
        raise RPCError(-32602, "Unknown tool")
    schema, handler = TOOLS[name]
    try:
        args = schema.model_validate(params.get("arguments", {}))
        value = handler(catalog, **args.model_dump())
    except ValidationError as exc:
        errors = [dict(field=list(e["loc"]), issue=e["msg"]) for e in exc.errors()]
        value = dict(error="Invalid tool arguments", issues=errors)
    except LookupFailure as exc:
        value = dict(error=str(exc))
    return dict(content=[dict(type="text", text=_encode(value))],
                structuredContent=value, isError="error" in value)


def _tools():
    return [dict(name=name, description=handler.__doc__, inputSchema=schema.model_json_schema(),
                 annotations=dict(readOnlyHint=True, destructiveHint=False, openWorldHint=False))
            for name, (schema, handler) in TOOLS.items()]


class Server:
    def __init__(self, contract):
        self.catalog = Catalog(contract)
        self.state = "new"

    def _dispatch(self, method, params, modern):
        if modern:
            if method == "server/discover":
                return dict(supportedVersions=[MODERN, PROTOCOL_VERSION], capabilities=CAPABILITIES,
                            _meta={META + "serverInfo": INFO}, instructions=INSTRUCTIONS)
        elif method == "initialize":
            if self.state != "new":
                raise RPCError(-32600, "Already initialized")
            client = params.get("clientInfo")
            if not (isinstance(params.get("protocolVersion"), str)
                    and isinstance(client, dict) and all(isinstance(client.get(k), str) for k in ("name", "version"))
                    and isinstance(params.get("capabilities"), dict)):
                raise RPCError(-32602, "Expected protocolVersion, clientInfo with name and version, and capabilities")
            self.state = "negotiated"
            return dict(protocolVersion=PROTOCOL_VERSION, capabilities=CAPABILITIES,
                        serverInfo=INFO, instructions=INSTRUCTIONS)
        elif self.state != "ready" and method != "ping":
            raise RPCError(-32602, "Initialize the connection or provide MCP request metadata")
        if method == "ping":
            return {}
        if method in ("tools/list", "resources/list") and params.get("cursor") is not None:
            raise RPCError(-32602, "Invalid cursor")
        if method == "tools/list":
            return dict(tools=_tools())
        if method == "tools/call":
            return _call(self.catalog, params)
        if method == "resources/list":
            return dict(resources=[dict(uri=k, name=v, mimeType="application/json") for k, v in RESOURCES.items()])
        if method == "resources/read":
            uri = params.get("uri")
            if not isinstance(uri, str):
                raise RPCError(-32602, "Expected resource URI")
            if uri not in RESOURCES:
                raise RPCError(-32602 if modern else -32002, "Resource not found", dict(uri=uri))
            value = self.catalog.index if uri.endswith("/index") else self.catalog.overview()
            return dict(contents=[dict(uri=uri, mimeType="application/json", text=_encode(value))])
        raise RPCError(-32601, "Method not found")

    def handle(self, request):
        if (not isinstance(request, dict) or request.get("jsonrpc") != "2.0"
                or not isinstance(request.get("method"), str)
                or "id" in request and type(request["id"]) not in (int, str)):
            return _error(None, -32600, "Invalid request")
        method = request["method"]
        if "id" not in request:
            if method == "notifications/initialized" and self.state == "negotiated":
                self.state = "ready"
            return None
        rid = request["id"]
        params = request.get("params", {})
        if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
            return _error(rid, -32602, "Expected object parameters")
        meta = params.get("_meta", {})
        modern = META + "protocolVersion" in meta
        if modern:
            version = meta[META + "protocolVersion"]
            if version != MODERN:
                return _error(rid, -32022, "Unsupported protocol version",
                              dict(requested=version, supported=[MODERN, PROTOCOL_VERSION]))
            if not isinstance(meta.get(META + "clientCapabilities"), dict):
                return _error(rid, -32602, "Expected clientCapabilities")
        try:
            result = self._dispatch(method, params, modern)
        except RPCError as exc:
            return _error(rid, exc.code, str(exc), exc.data)
        if modern:
            result["resultType"] = "complete"
            if method in ("server/discover", "tools/list", "resources/list", "resources/read"):
                result.update(cacheScope="private", ttlMs=0)
        return dict(jsonrpc="2.0", id=rid, result=result)

    def serve(self, incoming, outgoing):
        for line in incoming:
            try:
                request = json.loads(line.decode("utf-8"), parse_constant=_invalid_number)
            except ValueError:
                response = _error(None, -32700, "Parse error")
            else:
                response = self.handle(request)
            if response is not None:
                outgoing.write((_encode(response) + "\n").encode("utf-8"))
                outgoing.flush()
