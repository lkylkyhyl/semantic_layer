"""Thread-safe OpenAI-compatible client for Qwen3.8-27B via SSH tunnel to aizoo:18080."""

from __future__ import annotations

import http.client
import json
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any


def _port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class SSHTunnel:
    """Context manager maintaining a local port forward to remote 18080."""

    def __init__(
        self,
        ssh_host: str = "aizoo@10.102.37.115",
        local_port: int = 18180,
        remote_port: int = 18080,
    ) -> None:
        self.ssh_host = ssh_host
        self.local_port = local_port
        self.remote_port = remote_port
        self._proc: subprocess.Popen | None = None

    def __enter__(self) -> str:
        if not _port_open("127.0.0.1", self.local_port):
            self._proc = subprocess.Popen(
                [
                    "ssh",
                    "-N",
                    "-q",
                    "-o",
                    "BatchMode=yes",
                    "-o",
                    "ExitOnForwardFailure=yes",
                    "-o",
                    "ServerAliveInterval=30",
                    "-L",
                    f"{self.local_port}:127.0.0.1:{self.remote_port}",
                    self.ssh_host,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            deadline = time.time() + 12.0
            while time.time() < deadline:
                if _port_open("127.0.0.1", self.local_port):
                    break
                time.sleep(0.2)
            else:
                self.__exit__(None, None, None)
                raise RuntimeError(
                    f"Failed to open SSH tunnel 127.0.0.1:{self.local_port} -> {self.ssh_host}:{self.remote_port}"
                )
        return f"http://127.0.0.1:{self.local_port}/v1/chat/completions"

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=3)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None


@dataclass
class LLMUsage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    errors: int = 0
    total_seconds: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, p: int, c: int, dt: float, ok: bool) -> None:
        with self._lock:
            self.calls += 1
            self.prompt_tokens += p
            self.completion_tokens += c
            self.total_seconds += dt
            if not ok:
                self.errors += 1

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            return {
                "calls": self.calls,
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.prompt_tokens + self.completion_tokens,
                "errors": self.errors,
                "total_seconds": round(self.total_seconds, 2),
            }


class ChatClient:
    """Thread-safe OpenAI chat/completions client supporting multi-turn messages and tools."""

    def __init__(
        self,
        endpoint_url: str,
        model: str = "qwen3.8-27b-fp8",
        enable_thinking: bool = False,
        timeout: float = 120.0,
        max_retries: int = 3,
    ) -> None:
        self.endpoint_url = endpoint_url
        self.model = model
        self.enable_thinking = enable_thinking
        self.timeout = timeout
        self.max_retries = max_retries
        self.usage = LLMUsage()

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 2048,
        temperature: float = 0.0,
    ) -> dict[str, Any]:
        """Execute one chat/completions call and return standardized message + usage."""
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "chat_template_kwargs": {"enable_thinking": self.enable_thinking},
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        raw_body = json.dumps(payload).encode("utf-8")
        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            t0 = time.time()
            req = urllib.request.Request(
                self.endpoint_url,
                data=raw_body,
                headers={"Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                dt = time.time() - t0
                if not isinstance(body, dict):
                    raise ValueError(f"Expected JSON object response, got {type(body).__name__}")
                choices = body.get("choices")
                if not isinstance(choices, list) or not choices:
                    raise ValueError("Response missing non-empty 'choices' list")
                choice = choices[0]
                if not isinstance(choice, dict):
                    raise ValueError(f"Expected dict choice, got {type(choice).__name__}")
                msg = choice.get("message")
                if not isinstance(msg, dict):
                    raise ValueError(f"Expected dict message, got {type(msg).__name__}")
                usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
                p_tok = int(usage.get("prompt_tokens") or 0)
                c_tok = int(usage.get("completion_tokens") or 0)
                content_val = msg.get("content")
                content_str = content_val.strip() if isinstance(content_val, str) else ""
                tool_calls_val = msg.get("tool_calls")
                tool_calls = tool_calls_val if isinstance(tool_calls_val, list) else []
                if not content_str and not tool_calls:
                    raise ValueError("Assistant message contains neither non-empty content nor tool_calls")
                finish_reason = choice.get("finish_reason")
                # Record successful attempt ONLY after full response schema validation succeeds
                self.usage.add(p_tok, c_tok, dt, ok=True)
                return {
                    "ok": True,
                    "message": msg,
                    "content": content_str,
                    "tool_calls": tool_calls,
                    "finish_reason": finish_reason,
                    "prompt_tokens": p_tok,
                    "completion_tokens": c_tok,
                    "seconds": round(dt, 3),
                }
            except (
                urllib.error.URLError,
                urllib.error.HTTPError,
                http.client.HTTPException,
                OSError,
                TimeoutError,
                json.JSONDecodeError,
                KeyError,
                IndexError,
                TypeError,
                ValueError,
                AttributeError,
            ) as exc:
                self.usage.add(0, 0, time.time() - t0, ok=False)
                last_err = exc
                time.sleep(1.0 * (attempt + 1))

        return {
            "ok": False,
            "error": f"{type(last_err).__name__}: {last_err}",
            "message": {"role": "assistant", "content": ""},
            "content": "",
            "tool_calls": [],
            "finish_reason": "error",
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "seconds": 0.0,
        }
