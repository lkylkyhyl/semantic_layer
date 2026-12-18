"""Shared red-line guards, 4-port Qwen3.8-27B client, read-only lake sandbox, and manifest utilities."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Hard red-line patterns that must NEVER enter any builder workspace or open task loader.
FORBIDDEN_TASK_SUBSTRINGS = (
    "heldout_195_frozen",
    "heldout",
    "frozen",
)

FORBIDDEN_LAKE_SUBSTRINGS = (
    "heldout_195_frozen",
    "gold-ontology",
    "groundtruth",
    "map_d2rq.ttl",
    "mapping.json",
    "unfinished_",
)

DEFAULT_LB_BASE_URL = "http://127.0.0.1:18188/v1"
DEFAULT_MODEL = "qwen3.8-27b-fp8"
PROJECT = Path(__file__).resolve().parents[1]
LOCAL = PROJECT / ".localrun"
OB_HARNESS_ROOT = Path("/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness")
OPEN_NAMES = ("stratified_100.jsonl", "stratified_100_batch2_diverse.jsonl")


def require_lb(url: str, model: str = DEFAULT_MODEL) -> None:
    if url.rstrip("/") != DEFAULT_LB_BASE_URL or model != DEFAULT_MODEL:
        raise ValueError("Only the approved local Qwen model and LB are permitted")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise PermissionError("Model endpoint redirects are disabled")


def local_tmp() -> Path:
    path = LOCAL / "tmp"
    path.mkdir(parents=True, exist_ok=True)
    return path


def project_output(path: Path) -> Path:
    reject_links(path)
    out = path.resolve()
    if PROJECT not in out.parents:
        raise PermissionError("Run outputs must be inside this project")
    return out


def fresh_attempt(path: Path) -> None:
    path = project_output(path)
    if path.exists() and any(path.iterdir()):
        path.rename(path.with_name(f"{path.name}.previous-{time.time_ns()}"))
    path.mkdir(parents=True, exist_ok=True)


def child_env() -> dict[str, str]:
    """Pass through runtime dependencies only, never provider credentials or URL overrides."""
    env = {k: os.environ[k] for k in ("PATH", "LD_LIBRARY_PATH", "LANG", "LC_ALL", "TZ") if k in os.environ}
    tmp = str(local_tmp())
    env.update(HOME=str(LOCAL/"home"), XDG_CACHE_HOME=str(LOCAL/"cache"), TMPDIR=tmp, TMP=tmp, TEMP=tmp,
               PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", LITELLM_LOCAL_MODEL_COST_MAP="True",
               NO_PROXY="127.0.0.1,localhost,::1", no_proxy="127.0.0.1,localhost,::1",
               OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", NUMEXPR_NUM_THREADS="1")
    return env


def isolated_probe(command: list[str], run_dir: Path, reads: list[Path], writes: list[Path]) -> list[str]:
    """Use the same kernel policy as the official EOB sandbox, with network disabled."""
    if str(OB_HARNESS_ROOT) not in sys.path:
        sys.path.insert(0, str(OB_HARNESS_ROOT))
    from eob_t1.sandbox import Profile, python_roots, wrap
    profile = Profile(read_roots=[*map(str, reads), *python_roots(command[0])],
                      write_roots=list(map(str, writes)), network="deny")
    argv = wrap(command, profile, run_dir, backend="landlock")
    return [argv[0], "-B", *argv[1:]]


def read_records(path: Path) -> list[dict[str, Any]]:
    """Repair only a torn final append. Internal corruption needs investigation."""
    if not path.exists():
        return []
    rows = []
    with path.open("rb+") as stream:
        while line := stream.readline():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                if line.endswith(b"\n"):
                    raise
                stream.truncate(stream.tell() - len(line))
                break
            rows.append(row)
            if not line.endswith(b"\n"):
                stream.seek(0, os.SEEK_END)
                stream.write(b"\n")
                break
    return rows


def atomic_json(path: Path, obj: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def stop_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait(timeout=15)


def assert_not_frozen_task_path(path: Path | str) -> None:
    """Fail-closed guard preventing accidental reads of locked blind test sets."""
    p = Path(path)
    full_low = str(p).replace("\\", "/").lower()
    name_low = p.name.lower()
    if "heldout" in full_low or "frozen" in full_low.split("/")[:-1] or ".." in p.parts:
        raise PermissionError(f"RED_LINE_BLOCKED: Refusing to open locked frozen blind set: {path}")
    for pat in FORBIDDEN_TASK_SUBSTRINGS:
        if pat in name_low:
            raise PermissionError(
                f"RED_LINE_BLOCKED: Refusing to open locked/frozen task file matching {pat!r}: {path}"
            )
    if p.name not in OPEN_NAMES:
        raise PermissionError("Only Open-200 task file names are permitted")
    reject_links(p)


def reject_links(path: Path) -> None:
    for part in (*reversed(path.absolute().parents), path.absolute()):
        if part.is_symlink():
            raise PermissionError("Symlinks are forbidden in benchmark inputs")


def assert_clean_builder_workspace(workspace_dir: Path) -> None:
    """Verify no ground-truth or forbidden file leaked into a builder workspace."""
    reject_links(workspace_dir)
    if not workspace_dir.is_dir():
        raise FileNotFoundError("Missing builder lake")
    for p in workspace_dir.rglob("*"):
        rel = p.relative_to(workspace_dir).as_posix().lower()
        name = p.name.lower()
        if (p.is_symlink() or any(pat in rel for pat in FORBIDDEN_LAKE_SUBSTRINGS)
                or re.search(r"(^|[/_.-])(heldout|frozen|gold|gt|ground[_-]?truth|answers?|dev_noans|stratified_100)([./_-]|$)", rel)
                or re.search(r"(^|/)(tasks?|questions)([./_-]|$)", rel)
                or name.endswith((".ontology.yaml", ".mapping.yaml", ".semantic_model.yaml"))
                or name in (".env", "auth.json", ".llm_backends.json", "mappings.json")):
            raise PermissionError(f"LEAKAGE_GUARD: Forbidden file found in builder workspace: {rel}")
        if p.is_dir():
            continue
        if not p.is_file() or p.stat().st_nlink != 1:
            raise PermissionError(f"Unsafe builder input: {rel}")
        if name.endswith(".ttl") or (name == "meta.json" and "mappings" in rel):
            raise PermissionError(f"LEAKAGE_GUARD: Ground-truth mapping artifact found in workspace: {rel}")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def sha256_tree(root: Path) -> str:
    entries: list[dict[str, Any]] = []
    if root.is_file():
        entries.append({"path": root.name, "size": root.stat().st_size, "sha256": sha256_file(root)})
    elif root.is_dir():
        for child in sorted(root.rglob("*")):
            if child.is_file() and "__pycache__" not in child.parts:
                entries.append(
                    {
                        "path": child.relative_to(root).as_posix(),
                        "size": child.stat().st_size,
                        "sha256": sha256_file(child),
                    }
                )
    return hashlib.sha256(json.dumps(entries, sort_keys=True).encode("utf-8")).hexdigest()


@dataclass
class TokenUsage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    errors: int = 0
    seconds: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, prompt_tok: int, comp_tok: int, dt: float, ok: bool) -> None:
        with self._lock:
            self.calls += 1
            self.prompt_tokens += int(prompt_tok)
            self.completion_tokens += int(comp_tok)
            self.seconds += float(dt)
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
                "seconds": round(self.seconds, 2),
            }


class BuildDeadlineExceeded(TimeoutError):
    """The overall unit budget expired, independent of individual HTTP retries."""


class Qwen27BChatClient:
    """Thread-safe OpenAI /v1/chat/completions client strictly bypassing HTTP proxies for loopback LB."""

    def __init__(
        self,
        base_url: str = DEFAULT_LB_BASE_URL,
        model: str = DEFAULT_MODEL,
        api_key: str = "free-local-27b",
        enable_thinking: bool = False,
        timeout: float = 180.0,
        max_retries: int = 3,
    ) -> None:
        require_lb(base_url, model)
        if enable_thinking:
            raise ValueError("Thinking must be disabled")
        base = base_url.rstrip("/")
        self.endpoint_url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        self.model = model
        self.api_key = api_key
        self.enable_thinking = enable_thinking
        self.timeout = timeout
        self.max_retries = max_retries
        self.usage = TokenUsage()
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        self.deadline: float | None = None

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.0,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": self.enable_thinking},
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        last_err: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            t0 = time.time()
            try:
                req = urllib.request.Request(self.endpoint_url, data=body, headers=headers, method="POST")
                remaining = self.deadline - time.monotonic() if self.deadline else self.timeout
                if remaining <= 0:
                    raise BuildDeadlineExceeded("Builder deadline reached")
                with self._opener.open(req, timeout=min(self.timeout, remaining)) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                data = json.loads(raw)
                choice = (data.get("choices") or [{}])[0]
                msg = choice.get("message") or {}
                if not (msg.get("content") or msg.get("tool_calls")):
                    raise ValueError("Empty or invalid chat response")
                usage = data.get("usage") or {}
                p_tok = int(usage.get("prompt_tokens") or 0)
                c_tok = int(usage.get("completion_tokens") or 0)
                dt = time.time() - t0
                self.usage.record(p_tok, c_tok, dt, ok=True)
                return {
                    "role": msg.get("role", "assistant"),
                    "content": msg.get("content") or "",
                    "tool_calls": msg.get("tool_calls") or [],
                    "finish_reason": choice.get("finish_reason"),
                    "usage": {"prompt_tokens": p_tok, "completion_tokens": c_tok},
                }
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                self.usage.record(0, 0, time.time() - t0, ok=False)
                if self.deadline and time.monotonic() >= self.deadline:
                    raise BuildDeadlineExceeded("Builder deadline reached") from exc
                if attempt < self.max_retries:
                    time.sleep(min(2.0 * attempt, 8.0))
        raise RuntimeError(f"LLM call failed after {self.max_retries} retries: {last_err}")


class ReadOnlyLakeSandbox:
    """Isolated read-only data lake inspection sandbox (list_files, read_file, run_python).

    Used by EvoOntology cold-start builder so it can inspect arbitrary CSV, Parquet, Excel,
    SQL DDL, JSON, or Markdown files in `./lake` with bounded output and strict timeout.
    """

    def __init__(
        self,
        lake_dir: Path,
        python_bin: str | None = None,
        timeout_seconds: int = 45,
        max_output_chars: int = 12000,
    ) -> None:
        assert_clean_builder_workspace(lake_dir)
        self.lake_dir = lake_dir.resolve()
        self.python_bin = python_bin or sys.executable
        self.timeout_seconds = timeout_seconds
        self.max_output_chars = max_output_chars

    def list_files(self, max_files: int = 200, offset: int = 0) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for p in sorted(self.lake_dir.rglob("*")):
            if p.is_file():
                out.append(
                    {
                        "path": p.relative_to(self.lake_dir).as_posix(),
                        "size_bytes": p.stat().st_size,
                    }
                )
        out = out[max(0, offset):]
        if len(out) > max_files:
            return out[:max_files] + [{"path": f"... ({len(out) - max_files} more files)", "size_bytes": 0}]
        return out

    def _safe_path(self, rel_path: str) -> Path:
        raw = str(rel_path).strip().replace("\\", "/")
        if raw.startswith("./"):
            raw = raw[2:]
        if raw.startswith("lake/"):
            raw = raw[5:]
        if not raw or raw.startswith("/") or ".." in Path(raw).parts:
            raise ValueError(f"Path traversal blocked: {rel_path!r}")
        target = (self.lake_dir / raw).resolve()
        if target != self.lake_dir and self.lake_dir not in target.parents:
            raise ValueError(f"Path traversal blocked: {rel_path!r}")
        if not target.is_file():
            raise FileNotFoundError(f"File not found in lake: {rel_path!r}")
        return target

    def read_file(self, path: str, start_line: int = 1, end_line: int = 200) -> str:
        target = self._safe_path(path)
        s = max(1, int(start_line or 1))
        e = min(s + 299, max(s, int(end_line or (s + 199))))
        txt = f"# {target.relative_to(self.lake_dir).as_posix()} (requested lines {s}-{e})\n"
        with target.open(encoding="utf-8", errors="replace") as handle:
            idx = 1
            while idx <= e:
                chunk = handle.readline(self.max_output_chars + 1)
                if not chunk:
                    break
                if idx >= s:
                    txt += f"{idx}: {chunk}"
                    if len(txt) > self.max_output_chars:
                        break
                if chunk.endswith("\n"):
                    idx += 1
        if len(txt) > self.max_output_chars:
            txt = txt[: self.max_output_chars] + "\n... [TRUNCATED]"
        return txt

    def run_python(self, code: str) -> dict[str, Any]:
        """Run a short read-only analysis script with `./lake` symlinked into a temp workdir."""
        # Basic network/escape guard on top of isolated temp cwd
        blocked_patterns = (
            r"\burllib\.request\.urlopen\b",
            r"\brequests\.",
            r"\bhttpx\.",
            r"\bsocket\.create_connection\b",
            r"heldout_195_frozen",
            r"gold-ontology",
        )
        for pat in blocked_patterns:
            if re.search(pat, code):
                return {"returncode": 1, "stdout": "", "stderr": f"BLOCKED_BY_SANDBOX_POLICY: matched {pat}"}

        tmp_base = local_tmp()
        tmp_base.mkdir(parents=True, exist_ok=True)
        run_dir = Path(tempfile.mkdtemp(prefix="wg_sbx_", dir=str(tmp_base)))
        try:
            lake_link = run_dir / "lake"
            data_link = run_dir / "data"
            os.symlink(str(self.lake_dir), str(lake_link), target_is_directory=True)
            os.symlink(str(self.lake_dir), str(data_link), target_is_directory=True)

            script_path = run_dir / "_probe.py"
            script_path.write_text(code, encoding="utf-8")
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": str(run_dir),
                "TMPDIR": str(run_dir),
                "LAKE_DIR": str(lake_link),
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONIOENCODING": "utf-8",
                "OPENBLAS_NUM_THREADS": "1",
                "OMP_NUM_THREADS": "1",
            }
            argv = isolated_probe([self.python_bin, "-B", "-I", str(script_path)], run_dir,
                                  [self.lake_dir], [run_dir])
            with tempfile.TemporaryFile(dir=run_dir) as out, tempfile.TemporaryFile(dir=run_dir) as err:
                proc = subprocess.Popen(argv, cwd=run_dir, env=env, stdout=out, stderr=err,
                                        stdin=subprocess.DEVNULL, start_new_session=True)
                try:
                    proc.wait(timeout=self.timeout_seconds)
                finally:
                    stop_group(proc)
                out.seek(0)
                err.seek(0)
                stdout = out.read(4*self.max_output_chars+4).decode("utf-8", "replace")
                stderr = err.read(16004).decode("utf-8", "replace")
            if len(stdout) > self.max_output_chars:
                stdout = stdout[: self.max_output_chars] + "\n... [STDOUT TRUNCATED]"
            if len(stderr) > 4000:
                stderr = stderr[:4000] + "\n... [STDERR TRUNCATED]"
            return {"returncode": proc.returncode, "stdout": stdout, "stderr": stderr}
        except subprocess.TimeoutExpired:
            return {"returncode": -9, "stdout": "", "stderr": f"TIMEOUT after {self.timeout_seconds}s"}
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)
