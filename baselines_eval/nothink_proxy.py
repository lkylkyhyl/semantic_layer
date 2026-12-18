"""Lightweight loopback proxy that injects `enable_thinking=False` on `/v1/chat/completions`.

Why this exists (scientific fairness + stability):
- `claude-qwen27b` (`/v1/messages`) already runs with `enable_thinking=False` via `ob_qwen_lb.py`.
- `evo_coldstart_builder` (`/v1/chat/completions`) already sends `chat_template_kwargs: {"enable_thinking": False}`.
- Official `ogda-ossie-adapted` calls `/v1/chat/completions` through LiteLLM without forwarding
  `chat_template_kwargs`, causing Qwen3.8-27B to emit 10k-16k character `<think>` monologues
  (120-390s per call) and burn its token budget/timeouts prematurely.

Binding strictly to `127.0.0.1:0` (ephemeral loopback port) keeps `OntologyBench/`, `OGDA/`,
and shared `ob_qwen_lb.py` 100% unmodified while enforcing identical `qwen3.8-27b-fp8`
(`enable_thinking=False`) inference across all three baselines.
"""

from __future__ import annotations

import http.client
import http.server
import json
import socketserver
import threading
import urllib.parse
from typing import Any

from .common import DEFAULT_MODEL, require_lb

_ACTIVE: set[str] = set()


def require_model_route(url: str, model: str = DEFAULT_MODEL) -> None:
    if url not in _ACTIVE or model != DEFAULT_MODEL:
        require_lb(url, model)


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _normalize_chat_body(raw_body: bytes) -> bytes:
    obj = json.loads(raw_body.decode("utf-8"))
    if not isinstance(obj, dict) or obj.get("model") != DEFAULT_MODEL:
        raise ValueError("Invalid chat request")
    ctk = dict(obj.get("chat_template_kwargs") or {})
    ctk["enable_thinking"] = False
    obj["chat_template_kwargs"] = ctk
    obj.pop("thinking", None)
    obj.pop("enable_thinking", None)
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


class NoThinkProxy:
    """Context-managed loopback HTTP proxy forwarding to local Qwen LB with thinking disabled."""

    def __init__(self, upstream_base_url: str, *, timeout: float = 600.0) -> None:
        require_lb(upstream_base_url)
        parsed = urllib.parse.urlparse(upstream_base_url.rstrip("/"))
        if parsed.hostname not in ("127.0.0.1", "localhost"):
            raise ValueError(f"NoThinkProxy only allows loopback upstream, got: {upstream_base_url!r}")
        self.upstream_host = parsed.hostname or "127.0.0.1"
        self.upstream_port = parsed.port or (443 if parsed.scheme == "https" else 80)
        self.upstream_scheme = parsed.scheme or "http"
        self.base_path = parsed.path.rstrip("/")
        self.timeout = timeout
        self._server: _ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}{self.base_path}"

    def start(self) -> str:
        if self._server is not None:
            return self.base_url
        upstream_host = self.upstream_host
        upstream_port = self.upstream_port
        timeout = self.timeout

        class _Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _proxy(self, method: str) -> None:
                self.close_connection = True
                if (method, self.path) not in {("POST", "/v1/chat/completions"), ("GET", "/v1/models")}:
                    self.send_error(404)
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    if self.headers.get("Transfer-Encoding") or not 0 <= length <= 32 * 1024**2:
                        raise ValueError
                    body = self.rfile.read(length)
                    if method == "POST":
                        body = _normalize_chat_body(body)
                except (ValueError, TypeError):
                    self.send_error(400)
                    return

                fwd_headers: dict[str, str] = {}
                for k, v in self.headers.items():
                    kl = k.lower()
                    if kl not in ("accept", "content-type", "user-agent"):
                        continue
                    fwd_headers[k] = v
                fwd_headers["Host"] = f"{upstream_host}:{upstream_port}"
                fwd_headers["Connection"] = "close"
                if body or method in ("POST", "PUT", "PATCH"):
                    fwd_headers["Content-Length"] = str(len(body))

                conn = http.client.HTTPConnection(upstream_host, upstream_port, timeout=timeout)
                started = False
                try:
                    conn.request(method, self.path, body=body if body else None, headers=fwd_headers)
                    resp = conn.getresponse()
                    if 300 <= resp.status < 400:
                        self.send_error(502, "Upstream redirect refused")
                        return
                    self.send_response(resp.status, resp.reason)
                    for hk, hv in resp.getheaders():
                        hl = hk.lower()
                        if hl in ("transfer-encoding", "connection", "content-length"):
                            continue
                        self.send_header(hk, hv)
                    if resp.length is not None:
                        self.send_header("Content-Length", str(resp.length))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    started = True
                    # read1 forwards the first SSE frame without waiting for the next token.
                    while chunk := resp.read1(65536):
                        self.wfile.write(chunk)
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    return
                except Exception as exc:  # noqa: BLE001
                    if started:
                        return
                    err = json.dumps({"error": f"NoThinkProxy error: {type(exc).__name__}"}).encode("utf-8")
                    try:
                        self.send_response(502)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(err)))
                        self.send_header("Connection", "close")
                        self.end_headers()
                        self.wfile.write(err)
                    except (BrokenPipeError, ConnectionResetError):
                        return
                finally:
                    conn.close()

            def do_GET(self) -> None:
                self._proxy("GET")

            def do_POST(self) -> None:
                self._proxy("POST")

        self._server = _ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        _ACTIVE.add(self.base_url)
        return self.base_url

    def stop(self) -> None:
        _ACTIVE.discard(self.base_url)
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None

    def __enter__(self) -> str:
        return self.start()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()
