"""Direct, bounded loopback transport for the finite induction protocol."""
from collections import Counter
from json import loads
import re
from threading import Lock, local
from time import monotonic
from urllib.parse import urlsplit
import urllib.request

from ..canonical import canonical_json
from .prompts import render, fits, repair
from .schemas import CAPS, ValidationError, bind, error_location, validate_request

PORTS = (18188, 18166, 18080)
MODEL = "qwen3.8-27b-fp8"
INVALID_PROPOSAL = "INVALID_PROPOSAL"
REJECTIONS = ("transport_errors","schema_invalid","lowering_errors","verification_rejected")
COUNTERS = ("calls", "prompt_tokens", "completion_tokens", "repairs", "invalid_proposals", "abstains", "elapsed_s",
            *REJECTIONS)


def check_port(port):
    if port == 18045:
        raise PermissionError("port 18045 is forbidden")
    if port not in PORTS:
        raise PermissionError("unapproved local port")
    return port


def endpoints(base_url="auto"):
    ports = PORTS
    if base_url not in ("auto", None):
        url = urlsplit(str(base_url))
        port = check_port(url.port)
        if (url.scheme != "http" or url.hostname not in ("127.0.0.1","localhost") or
                url.username is not None or url.query or url.fragment or url.path.rstrip("/") not in ("","/v1")):
            raise PermissionError("only direct local model endpoints are allowed")
        ports = (port, *(p for p in PORTS if p != port))
    return tuple(f"http://127.0.0.1:{check_port(port)}/v1" for port in ports)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise PermissionError("model redirects are forbidden")


def direct_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def _http(url, data, timeout):
    req = urllib.request.Request(url, data=canonical_json(data).encode() if data else None,
                                 headers={"Content-Type":"application/json","Authorization":"Bearer free-local-27b"})
    with direct_opener().open(req, timeout=timeout) as response:
        return loads(response.read(1 << 20))


def _payload(messages, cap):
    return dict(model=MODEL, messages=messages, temperature=0, max_tokens=cap,
                chat_template_kwargs={"enable_thinking":False})


def _remaining(deadline):
    seconds = deadline - monotonic()
    if seconds <= 0:
        raise TimeoutError("micro-task deadline")
    return seconds


def _probe(base, transport, deadline, chat):
    doc = transport(base+"/models", None, min(4, _remaining(deadline)))
    if not any(row.get("id") == MODEL for row in doc["data"]):
        return False
    if not chat:
        return True
    request = _payload([{"role":"user","content":"Reply with OK only."}], 8)
    response = transport(base+"/chat/completions", request, min(15, _remaining(deadline)))
    return bool(response["choices"][0]["message"]["content"].strip())


_ERRORS = (OSError, ValueError, KeyError, IndexError, AttributeError, TypeError)


def discover_endpoint(base_url="auto", *, transport=None):
    deadline = monotonic()+60
    for base in endpoints(base_url):
        try:
            if _probe(base, transport or _http, deadline, True):
                return base
        except _ERRORS:
            continue
    raise ConnectionError(f"no healthy {MODEL} endpoint on {PORTS}")


def _unique(items):
    if len(items) != len(dict(items)):
        raise ValueError("/: duplicate JSON key")
    return dict(items)


def extract_json(content):
    text = content.strip()
    if match := re.fullmatch(r"\x60{3}(?:json)?\s*(.*?)\s*\x60{3}", text, re.I|re.S):
        text = match[1]
    return loads(text, object_pairs_hook=_unique)


class QwenClient:
    def __init__(self, base_url="auto", *, workers=4, timeout=60, transport=None):
        self.bases = endpoints(base_url)
        self.timeout = min(60, timeout)
        self.workers = workers
        self.transport = transport or _http
        self._usage = Counter(dict.fromkeys(COUNTERS, 0))
        self._lock, self._routing = Lock(), Lock()
        self._outcome = local()
        self._ready, self._down = set(), set()
        self.endpoint_used = None
        self.errors = []

    @property
    def rejection(self):
        return getattr(self._outcome,"rejection",None)

    @property
    def usage(self):
        with self._lock:
            return dict(self._usage, endpoint_used=self.endpoint_used)

    def _count(self, **kw):
        with self._lock:
            self._usage.update(kw)

    def _send(self, messages, cap, deadline):
        for base in self.bases:
            try:
                with self._routing:
                    if base in self._down:
                        continue
                    if base not in self._ready:
                        if not _probe(base, self.transport, deadline, False):
                            self._down.add(base)
                            continue
                        self._ready.add(base)
                timeout = _remaining(deadline)
                self._count(calls=1)
                response = self.transport(base+"/chat/completions", _payload(messages, cap), timeout)
                usage = response.get("usage") or {}
                self._count(prompt_tokens=int(usage.get("prompt_tokens",0)),
                            completion_tokens=int(usage.get("completion_tokens",0)))
                choice = response["choices"][0]
                text = choice["message"]["content"]
                if not isinstance(text,str):
                    raise ValueError("empty completion")
                with self._lock:
                    self.endpoint_used = base
                return text, choice.get("finish_reason") == "length" or int(usage.get("completion_tokens",0)) > cap
            except _ERRORS:
                with self._routing:
                    self._down.add(base)
        raise ConnectionError("no eligible completion endpoint")

    def propose(self, req):
        start = monotonic()
        self._outcome.rejection = None
        try:
            validate_request(req)
            task = req["task"]
            messages = render(req)
            for attempt in range(2):
                if not fits(task, messages):
                    raise ValueError("/input: token budget exceeded")
                if attempt:
                    self._count(repairs=1)
                raw, overflow = self._send(messages, CAPS[task][1], start+self.timeout)
                try:
                    if overflow:
                        raise ValueError("/: output exceeded token cap")
                    result = extract_json(raw)
                    bind(req, result)
                    if "abstain" in result:
                        self._count(abstains=1)
                    return result
                except (ValidationError, ValueError) as exc:
                    if attempt:
                        raise
                    messages = repair(messages, raw, error_location(exc), task)
        except Exception as exc:
            category = "transport_errors" if isinstance(exc,OSError) else "schema_invalid"
            self._outcome.rejection = category
            with self._lock:
                self.errors.append(error_location(exc))
                self._usage["invalid_proposals"] += 1
                self._usage[category] += 1
            return INVALID_PROPOSAL
        finally:
            self._count(elapsed_s=monotonic()-start)

    __call__ = propose
