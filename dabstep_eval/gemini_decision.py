"""Thread-safe asynchronous Gemini Decision Model client (Native Decisions API, Google REST & OpenAI-compat).

Default control path uses Google's specialized **`gemini-decision-1`** via the native
Gemini Decisions API (`POST /v1beta/decisions`, zero output tokens, calibrated probabilities,
`$0.10/1M` input tokens / `$0.00` output tokens). Generative Gemini models (e.g.,
`gemini-3.1-flash-lite`) remain supported for offline chart reading (`GEMINI_VISION_MODEL`)
and generative ablation runs (`api_mode="google"` or `"openai"`).

Hardened against Codex R1–R18 findings:
- Immutable `@dataclass(frozen=True) DecisionResult` + lock-serialized, CancelledError-safe
  concurrent `poll()` with monotonic absolute deadlines.
- Strict `api_mode` enum (`auto`/`decisions`/`google`/`openai`) and strict host-based credential boundary:
  `GEMINI_API_KEY` is NEVER sent to non-official hosts in ANY mode (only `generativelanguage.googleapis.com`,
  plus localhost/127.0.0.1 for local test stubs); third-party relays require `OPENAI_RELAY_API_KEY`.
- Crash-safe append-only `dm_usage_events.jsonl` bound at `submit()` time: repairs any truncated
  tail BEFORE appending; writes explicit `http_attempt_preparing` before HTTP send (so
  queued tasks timed out in `poll()` are never falsely billed as sent); checks `has_usage` so
  2xx responses missing usage metadata remain `provider_settled=False` (unknown usage).
- Exact model capability mapping (`gemini-decision-1` -> native Decisions API; `gemini-3.8-flash` &
  `gemini-3.7-flash` -> `low`, other 3.x -> `minimal`, 2.5 -> `thinkingBudget=0` / `reasoning_effort="none"`),
  exact provider-aware pricing lookup (third-party relays & unknown variants report `rate_known=False`),
  and single-read byte SHA verification in `read_chart_image`.
"""

from __future__ import annotations

import base64
import contextlib
import errno
import hashlib
import json
import math
import mimetypes
import os
import secrets
import stat
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

USD_TO_RMB = 6.7073  # PBOC midpoint 2026-12-07
PRICING_VERSION = "google_standard_2026-12-08"
COST_BASIS = "upper_bound_standard_input_rate"

DEFAULT_DECISION_MODEL = "gemini-decision-1"
DEFAULT_VISION_MODEL = "gemini-3.1-flash-lite"

ALLOWED_REASONS = ("GAP", "DUPLICATE", "SUFFICIENT", "CONFLICT", "BUDGET", "KEEP")
ALLOWED_API_MODES = frozenset({"auto", "decisions", "google", "openai"})

DECISION_REASON_CRITERIA: dict[str, str] = {
    "GAP": "Missing required evidence, unread source, or unverified information gap.",
    "DUPLICATE": "Redundant, repeated, or already-covered step or context block.",
    "SUFFICIENT": "Current evidence is sufficient to stop searching, finalize, or seal.",
    "CONFLICT": "Conflicting values, units, definitions, or sources require resolution.",
    "BUDGET": "Context size or remaining turn/token budget requires pruning or stopping.",
    "KEEP": "Keep current trajectory, context, or artifact unchanged.",
}

# Verified Gemini Developer API paid Standard rates ($ per 1M tokens, 2026-12-08)
GEMINI_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-decision-1": (0.10, 0.00),  # Decisions API: $0.10 / 1M input tokens, $0.00 output (0 output tokens)
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3-flash-preview": (0.50, 3.00),
    "gemini-3.6-flash": (0.75, 3.75),
    "gemini-3.7-flash": (0.75, 3.75),
    "gemini-3.8-flash": (0.75, 3.75),
}

ALLOWED_THINKING_LEVELS = frozenset({"minimal", "low", "medium", "high"})

_STATUS_RANK: dict[str, int] = {
    "missing_api_key": 0,
    "missing_openai_relay_api_key": 0,
    "missing_test_stub_api_key": 0,
    "untrusted_google_endpoint_host": 0,
    "poll_timeout": 1,
    "queued_deadline_expired": 2,
    "http_attempt_preparing": 3,
    "aborted_before_send": 4,
    "http_attempt_started": 5,
    "timeout": 6,
    "error": 7,
    "http_error": 7,
    "settled": 8,
}

_CONTROL_SYSTEM_PROMPT = (
    "You are a fast, strict external Decision Model controlling a Data Agent.\n"
    "Given the compact JSON state snapshot and legal candidate `actions` menu, pick the SINGLE best action.\n"
    "Rules:\n"
    "1. Choose ONLY an `id` present in `actions`.\n"
    "2. Echo the exact `sid` from the input snapshot.\n"
    "3. Choose one `reason` from: GAP, DUPLICATE, SUFFICIENT, CONFLICT, BUDGET, KEEP.\n"
    "4. Output ONLY valid JSON matching the schema — no prose, no markdown fences."
)


class _NoCrossOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block cross-origin HTTP redirects so auth headers are never leaked across origins."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        orig = urllib.parse.urlsplit(req.full_url)
        dest = urllib.parse.urlsplit(urllib.parse.urljoin(req.full_url, newurl))
        if (orig.scheme.lower(), orig.netloc.lower()) != (dest.scheme.lower(), dest.netloc.lower()):
            raise urllib.error.HTTPError(
                req.full_url,
                code,
                f"Blocked cross-origin redirect from {orig.netloc} to {dest.netloc}",
                headers,
                fp,
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_SAFE_OPENER = urllib.request.build_opener(_NoCrossOriginRedirectHandler())
_NO_PROXY_SAFE_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    _NoCrossOriginRedirectHandler(),
)


def redact_url(url: str) -> str:
    """Return scheme + host + path only (strip query string and userinfo)."""
    if not url:
        return "default-google"
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{host}{port}{parsed.path}"


def validate_endpoint_url(url: str, *, allow_local_http: bool = False) -> None:
    """Require HTTPS for production endpoints; permit HTTP loopback ONLY under explicit test-stub opt-in."""
    if not url:
        return
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if scheme == "https":
        return
    if allow_local_http and scheme == "http" and host in ("127.0.0.1", "localhost", "::1"):
        return
    raise ValueError(f"Insecure or unsupported endpoint URL scheme/host: {redact_url(url)}")


def _is_localhost_url(url: str) -> bool:
    if not url:
        return False
    parsed = urllib.parse.urlsplit(url)
    return parsed.scheme.lower() == "http" and (parsed.hostname or "").lower() in ("127.0.0.1", "localhost", "::1")


def _is_official_google_host(url: str) -> bool:
    if not url:
        return True
    parsed = urllib.parse.urlsplit(url)
    return (
        parsed.scheme.lower() == "https"
        and (parsed.hostname or "").lower() == "generativelanguage.googleapis.com"
        and parsed.port in (None, 443)
    )


def lookup_model_rates(model: str, *, provider: str = "google_official") -> tuple[float, float] | None:
    """Strict exact model & provider rate lookup (third-party relays & unknown suffixes return None)."""
    if provider != "google_official":
        return None
    norm = (model or "").strip().lower()
    return GEMINI_PRICING_PER_1M.get(norm)


def build_decision_schema(sid: str, action_ids: list[str]) -> dict[str, Any]:
    if not action_ids:
        raise ValueError("action_ids must be non-empty")
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["sid", "choice", "reason"],
        "properties": {
            "sid": {"type": "string", "enum": [sid]},
            "choice": {"type": "string", "enum": list(action_ids)},
            "reason": {"type": "string", "enum": list(ALLOWED_REASONS)},
        },
    }


def validate_decision_payload(
    raw_text: str,
    *,
    expected_sid: str,
    valid_action_ids: list[str],
) -> tuple[bool, dict[str, str], str]:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        lines = [ln for ln in text.splitlines() if not ln.strip().startswith("```")]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
    except Exception as exc:
        return False, {}, f"json_parse_error:{type(exc).__name__}"
    if not isinstance(parsed, dict):
        return False, {}, "schema_not_object"
    extra_keys = set(parsed.keys()) - {"sid", "choice", "reason"}
    if extra_keys:
        return False, {}, f"schema_extra_keys:{sorted(extra_keys)}"
    sid = parsed.get("sid")
    choice = parsed.get("choice")
    reason = parsed.get("reason")
    if sid != expected_sid:
        return False, {}, f"sid_mismatch:{sid!r}!={expected_sid!r}"
    if not isinstance(choice, str) or choice not in valid_action_ids:
        return False, {}, f"invalid_choice:{choice!r}"
    if not isinstance(reason, str) or reason not in ALLOWED_REASONS:
        return False, {}, f"invalid_reason:{reason!r}"
    return True, {"sid": sid, "choice": choice, "reason": reason}, ""


def _normalize_decision_action_ids(action_ids: list[str]) -> list[str]:
    """Deduplicate non-empty action IDs preserving caller order and respecting the Decisions API 255-option cap."""
    ordered_unique_ids: list[str] = []
    seen: set[str] = set()
    for aid in action_ids:
        s_id = str(aid)
        if s_id and s_id not in seen:
            seen.add(s_id)
            ordered_unique_ids.append(s_id)
        if len(ordered_unique_ids) >= 255:
            break
    return ordered_unique_ids


def build_decisions_api_payload(
    snapshot_json: str,
    *,
    model: str,
    action_ids: list[str],
) -> dict[str, Any]:
    """Build native Gemini Decisions API (`/v1beta/decisions`) payload for `gemini-decision-1`.

    Evaluates action selection (`choice`, 2-255 options) and reason classification (`choice`, 6 options)
    in ONE single-pass prefill request with zero output tokens and calibrated probabilities.
    """
    ordered_unique_ids = _normalize_decision_action_ids(action_ids)
    if not ordered_unique_ids:
        raise ValueError("action_ids must contain at least one non-empty action id")
    try:
        snap_obj = json.loads(snapshot_json)
    except Exception:
        snap_obj = {}
    raw_actions = snap_obj.get("actions") if isinstance(snap_obj, dict) else []
    desc_by_id: dict[str, str] = {}
    if isinstance(raw_actions, list):
        for act in raw_actions:
            if not isinstance(act, dict) or "id" not in act:
                continue
            aid = str(act["id"])
            parts: list[str] = []
            for k in ("op", "label", "ref", "target", "kind", "block_id", "desc", "description", "cost"):
                if k in act and act[k] not in (None, ""):
                    parts.append(f"{k}={act[k]}")
            desc_by_id[aid] = "; ".join(parts) if parts else aid

    questions: dict[str, Any] = {}
    # Decisions API `choice` requires 2-255 options; only attach `action` choice when >= 2 options exist
    if len(ordered_unique_ids) >= 2:
        action_criteria = {aid: desc_by_id.get(aid, aid) for aid in ordered_unique_ids}
        questions["action"] = {
            "type": "choice",
            "instructions": (
                "Select the SINGLE best next control action ID for the Data Agent based on the "
                "state snapshot, evidence coverage, budget, and candidate action definitions."
            ),
            "criteria": action_criteria,
        }
    questions["reason"] = {
        "type": "choice",
        "instructions": (
            "Independently classify the primary diagnostic reason governing the current state snapshot "
            "(GAP, DUPLICATE, SUFFICIENT, CONFLICT, BUDGET, or KEEP)."
        ),
        "criteria": dict(DECISION_REASON_CRITERIA),
    }
    return {
        "model": model,
        "input": f"External Data Agent Control Snapshot:\n{snapshot_json}",
        "questions": questions,
    }


@dataclass(frozen=True)
class DecisionResult:
    ok: bool
    sid: str
    request_id: str = ""
    choice: str = ""
    reason: str = ""
    error: str = ""
    t_send: float = 0.0
    t_recv: float = 0.0
    finished_mono: float = 0.0
    latency_s: float = 0.0
    prompt_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cached_tokens: int = 0
    raw_text: str = ""
    confidence: float | None = None
    probabilities: dict[str, float] | None = None


@dataclass
class DecisionHandle:
    request_id: str
    sid: str
    submitted_version: int
    action_ids: list[str]
    t_send: float
    t_send_mono: float
    deadline_s: float
    deadline_mono: float
    future: Future[DecisionResult]
    meta: dict[str, Any] = field(default_factory=dict)
    usage_log_path: Path | None = None
    usage_log_confine_root: Path | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _terminal_result: DecisionResult | None = field(default=None, repr=False)


def _is_symlink_or_junction_gd(path: Path) -> bool:
    """Return True if `path` is a POSIX symlink OR Windows symlink/NTFS junction reparse point."""
    try:
        if path.is_symlink():
            return True
    except OSError:
        return True
    try:
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            return True
        if os.name == "nt":
            file_attrs = getattr(st, "st_file_attributes", 0)
            if file_attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400):
                return True
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return False


def _win_final_path_from_handle_gd(handle: int) -> Path:
    import ctypes

    kernel32 = ctypes.windll.kernel32
    GetFinalPathNameByHandleW = kernel32.GetFinalPathNameByHandleW
    GetFinalPathNameByHandleW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
    GetFinalPathNameByHandleW.restype = ctypes.c_uint32
    buf_len = 512
    while True:
        buf = ctypes.create_unicode_buffer(buf_len)
        res = GetFinalPathNameByHandleW(handle, buf, buf_len, 0)
        if res == 0:
            raise OSError("GetFinalPathNameByHandleW failed while verifying confined log handle.")
        if res < buf_len:
            raw = buf.value
            if raw.startswith("\\\\?\\UNC\\"):
                raw = "\\\\" + raw[8:]
            elif raw.startswith("\\\\?\\"):
                raw = raw[4:]
            return Path(raw)
        buf_len = res + 1


def _win_final_path_from_fd_gd(fd: int) -> Path:
    import msvcrt

    return _win_final_path_from_handle_gd(msvcrt.get_osfhandle(fd))


def _win_pin_verified_dir_gd(verified_dir: Path, confine_r: Path) -> int:
    """Pin `verified_dir` WITHOUT FILE_SHARE_DELETE so Windows blocks concurrent directory rename/junction swap."""
    import ctypes

    class _BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("dwFileAttributes", ctypes.c_uint32),
            ("ftCreationTime", ctypes.c_uint64),
            ("ftLastAccessTime", ctypes.c_uint64),
            ("ftLastWriteTime", ctypes.c_uint64),
            ("dwVolumeSerialNumber", ctypes.c_uint32),
            ("nFileSizeHigh", ctypes.c_uint32),
            ("nFileSizeLow", ctypes.c_uint32),
            ("nNumberOfLinks", ctypes.c_uint32),
            ("nFileIndexHigh", ctypes.c_uint32),
            ("nFileIndexLow", ctypes.c_uint32),
        ]

    kernel32 = ctypes.windll.kernel32
    CreateFileW = kernel32.CreateFileW
    CreateFileW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    ]
    CreateFileW.restype = ctypes.c_void_p
    CloseHandle = kernel32.CloseHandle
    CloseHandle.argtypes = [ctypes.c_void_p]
    CloseHandle.restype = ctypes.c_int
    GetFileInformationByHandle = kernel32.GetFileInformationByHandle
    GetFileInformationByHandle.argtypes = [ctypes.c_void_p, ctypes.POINTER(_BY_HANDLE_FILE_INFORMATION)]
    GetFileInformationByHandle.restype = ctypes.c_int

    FILE_LIST_DIRECTORY = 0x0001
    FILE_SHARE_READ_WRITE = 0x0001 | 0x0002  # Deliberately OMIT FILE_SHARE_DELETE!
    OPEN_EXISTING = 3
    FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    FILE_ATTRIBUTE_DIRECTORY = 0x0010
    FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    handle = CreateFileW(
        str(verified_dir),
        FILE_LIST_DIRECTORY,
        FILE_SHARE_READ_WRITE,
        None,
        OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT,
        None,
    )
    if handle == INVALID_HANDLE_VALUE or not handle:
        raise OSError(f"Failed to pin verified output directory handle for `{verified_dir}`")
    try:
        info = _BY_HANDLE_FILE_INFORMATION()
        if not GetFileInformationByHandle(handle, ctypes.byref(info)):
            raise OSError(f"GetFileInformationByHandle failed for `{verified_dir}`")
        if (info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) or not (info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY):
            raise PermissionError(f"Output directory is a junction/reparse point or non-directory: `{verified_dir}`")
        final_p = _win_final_path_from_handle_gd(handle).resolve()
        if final_p != verified_dir or not final_p.is_relative_to(confine_r):
            raise PermissionError(f"Pinned output directory escaped `{confine_r}`: `{final_p}`")
        return int(handle)
    except Exception:
        CloseHandle(handle)
        raise


def _win_close_handle_gd(handle: int) -> None:
    import ctypes

    kernel32 = ctypes.windll.kernel32
    CloseHandle = kernel32.CloseHandle
    CloseHandle.argtypes = [ctypes.c_void_p]
    CloseHandle.restype = ctypes.c_int
    CloseHandle(handle)


def _open_posix_dir_nofollow_gd(target_dir: Path) -> int:
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parts = target_dir.parts
    if not parts or parts[0] != "/":
        raise PermissionError(f"Expected absolute POSIX path, got {target_dir!r}")
    cur_fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts[1:]:
            if part in ("", ".", ".."):
                raise PermissionError(f"Invalid path component {part!r} in {target_dir!r}")
            nxt_fd = os.open(part, dir_flags, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = nxt_fd
        return cur_fd
    except Exception:
        try:
            os.close(cur_fd)
        except OSError:
            pass
        raise


def _ensure_and_pin_posix_dir_gd(target_dir: Path, *, confine_root: Path | None = None) -> tuple[int, Path]:
    """Walk & create `target_dir` strictly from `/` via O_NOFOLLOW dir_fd without ever calling `.resolve()` first."""
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    if ".." in target_dir.parts or (confine_root is not None and ".." in confine_root.parts):
        raise PermissionError(f"Path traversal (`..`) refused in confined directory path: {target_dir!r}")
    raw_target = Path(os.path.abspath(str(target_dir)))
    if confine_root is not None:
        raw_root = Path(os.path.abspath(str(confine_root)))
        try:
            rel_parts = raw_target.relative_to(raw_root).parts
        except ValueError as exc:
            raise PermissionError(f"Output directory escapes `{confine_root}`: {target_dir}") from exc
        if any(p in ("", ".", "..") for p in rel_parts):
            raise PermissionError(f"Invalid output subdirectory component under `{confine_root}`: {target_dir}")
        walk_parts = list(raw_root.parts[1:]) + list(rel_parts)
    else:
        walk_parts = list(raw_target.parts[1:])

    if not raw_target.parts or raw_target.parts[0] != "/":
        raise PermissionError(f"Expected absolute POSIX path, got {raw_target!r}")
    cur_fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    cur_p = Path("/")
    try:
        for part in walk_parts:
            if part in ("", ".", ".."):
                raise PermissionError(f"Invalid path component {part!r} in {raw_target!r}")
            try:
                nxt_fd = os.open(part, dir_flags, dir_fd=cur_fd)
            except FileNotFoundError:
                try:
                    os.mkdir(part, 0o755, dir_fd=cur_fd)
                except FileExistsError:
                    pass
                nxt_fd = os.open(part, dir_flags, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = nxt_fd
            cur_p = cur_p / part
        return cur_fd, cur_p
    except OSError as exc:
        try:
            os.close(cur_fd)
        except OSError:
            pass
        if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.EACCES):
            raise PermissionError(f"Output directory symlink/escape blocked on `{raw_target}`: {exc}") from exc
        raise


def _ensure_confined_dir_win_gd(target_dir: Path, *, confine_root: Path | None = None) -> tuple[Path, Path]:
    if confine_root is not None:
        if _is_symlink_or_junction_gd(confine_root):
            raise PermissionError(f"Output root symlink/junction refused: {confine_root}")
        if confine_root.exists() and not confine_root.is_dir():
            raise PermissionError(f"Output root is not a real directory: {confine_root}")
        confine_root.mkdir(parents=True, exist_ok=True)
        root_r = confine_root.resolve()
        try:
            rel_parts = target_dir.relative_to(confine_root).parts
        except ValueError:
            try:
                rel_parts = target_dir.relative_to(root_r).parts
            except ValueError as exc:
                raise PermissionError(f"Output directory escaped `{confine_root}`: {target_dir}") from exc
        cur = confine_root
        for part in rel_parts:
            if part in ("", ".", ".."):
                raise PermissionError(f"Invalid output subdirectory component {part!r} under `{confine_root}`")
            cur = cur / part
            if _is_symlink_or_junction_gd(cur):
                raise PermissionError(f"Output subdirectory symlink/junction escapes `{confine_root}`: {cur}")
            if cur.exists():
                if not cur.is_dir():
                    raise PermissionError(f"Output subdirectory path is not a real directory: {cur}")
            else:
                cur.mkdir()
        cur_r = cur.resolve()
        if not cur_r.is_relative_to(root_r):
            raise PermissionError(f"Output directory escaped `{confine_root}`: {cur}")
        return cur_r, root_r
    if _is_symlink_or_junction_gd(target_dir):
        raise PermissionError(f"Output directory symlink/junction refused: {target_dir}")
    target_dir.mkdir(parents=True, exist_ok=True)
    if _is_symlink_or_junction_gd(target_dir):
        raise PermissionError(f"Output directory symlink/junction refused: {target_dir}")
    resolved = target_dir.resolve()
    return resolved, resolved


def _validate_leaf_name_gd(path: Path) -> str:
    leaf = path.name
    if not leaf or leaf in (".", "..") or "/" in leaf or "\\" in leaf:
        raise PermissionError(f"Invalid output filename: {path!r}")
    return leaf


@contextlib.contextmanager
def _cross_process_usage_log_lock_gd(path: Path, *, confine_root: Path | None = None):
    """Cross-process exclusive lock inside pinned confined directory covering read + tail-repair + append."""
    leaf = _validate_leaf_name_gd(path)
    lock_leaf = f".{leaf}.lock"
    if os.name != "nt" and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"):
        import fcntl  # type: ignore[import-not-found]

        dir_fd, verified_dir = _ensure_and_pin_posix_dir_gd(path.parent, confine_root=confine_root)
        lfd: int | None = None
        try:
            lflags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
            try:
                lfd = os.open(lock_leaf, lflags, 0o600, dir_fd=dir_fd)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.EACCES, errno.EISDIR, errno.ENXIO):
                    raise PermissionError(f"Refusing to lock symlink/FIFO `{verified_dir / lock_leaf}`: {exc}") from exc
                raise
            if not stat.S_ISREG(os.fstat(lfd).st_mode):
                raise PermissionError(f"Refusing non-regular lockfile `{verified_dir / lock_leaf}`")
            fcntl.flock(lfd, fcntl.LOCK_EX)
            try:
                yield dir_fd, verified_dir
            finally:
                try:
                    fcntl.flock(lfd, fcntl.LOCK_UN)
                except OSError:
                    pass
        finally:
            if lfd is not None:
                try:
                    os.close(lfd)
                except OSError:
                    pass
            try:
                os.close(dir_fd)
            except OSError:
                pass
        return

    verified_dir, confine_r = _ensure_confined_dir_win_gd(path.parent, confine_root=confine_root)
    dir_handle = _win_pin_verified_dir_gd(verified_dir, confine_r) if os.name == "nt" else None
    lfd_w: int | None = None
    locked = False
    try:
        lock_path = verified_dir / lock_leaf
        if _is_symlink_or_junction_gd(lock_path):
            raise PermissionError(f"Refusing to lock symlink/junction file: {lock_path}")
        lfd_w = os.open(str(lock_path), os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
        if not stat.S_ISREG(os.fstat(lfd_w).st_mode):
            raise PermissionError(f"Refusing non-regular lockfile: {lock_path}")
        if os.name == "nt":
            import msvcrt

            lfp = _win_final_path_from_fd_gd(lfd_w).resolve()
            if lfp.parent != verified_dir or not lfp.is_relative_to(confine_r):
                raise PermissionError(f"Lockfile escaped confined directory `{verified_dir}`: {lfp}")
            # Windows LockFile supports locking byte 0 beyond EOF on a 0-byte empty file (zero init write race!)
            os.lseek(lfd_w, 0, os.SEEK_SET)
            for _ in range(120):
                try:
                    msvcrt.locking(lfd_w, msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    time.sleep(0.025)
            if not locked:
                msvcrt.locking(lfd_w, msvcrt.LK_LOCK, 1)
                locked = True
        try:
            yield None, verified_dir
        finally:
            if locked and os.name == "nt":
                import msvcrt

                try:
                    os.lseek(lfd_w, 0, os.SEEK_SET)
                    msvcrt.locking(lfd_w, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
    finally:
        if lfd_w is not None:
            try:
                os.close(lfd_w)
            except OSError:
                pass
        if dir_handle is not None:
            _win_close_handle_gd(dir_handle)


def _append_bytes_confined_gd(path: Path, data: bytes, *, confine_root: Path | None = None) -> None:
    """Append bytes strictly to a non-symlink regular file inside a pinned confined directory (FIFO-safe!)."""
    leaf = _validate_leaf_name_gd(path)
    if os.name != "nt" and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"):
        dir_fd, verified_dir = _ensure_and_pin_posix_dir_gd(path.parent, confine_root=confine_root)
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
            try:
                fd = os.open(leaf, flags, 0o600, dir_fd=dir_fd)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.EACCES, errno.EISDIR, errno.ENXIO):
                    raise PermissionError(f"Refusing to append to symlink/FIFO/non-regular log `{verified_dir / leaf}`: {exc}") from exc
                raise
            closed_by_fdopen = False
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode):
                    raise PermissionError(f"Refusing to append to non-regular file `{verified_dir / leaf}`")
                closed_by_fdopen = True
                with os.fdopen(fd, "ab") as fh:
                    fh.write(data)
                    fh.flush()
                    os.fsync(fh.fileno())
            finally:
                if not closed_by_fdopen:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
        finally:
            try:
                os.close(dir_fd)
            except OSError:
                pass
        return

    verified_dir, confine_r = _ensure_confined_dir_win_gd(path.parent, confine_root=confine_root)
    dir_handle = _win_pin_verified_dir_gd(verified_dir, confine_r) if os.name == "nt" else None
    try:
        target = verified_dir / leaf
        if _is_symlink_or_junction_gd(target):
            raise PermissionError(f"Refusing to append to symlink/junction log: {target}")
        fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o600)
        closed_by_fdopen = False
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise PermissionError(f"Refusing to append to non-regular log: {target}")
            if os.name == "nt":
                final_p = _win_final_path_from_fd_gd(fd).resolve()
                if final_p.parent != verified_dir or final_p.name.lower() != leaf.lower() or not final_p.is_relative_to(confine_r):
                    raise PermissionError(f"Log append handle escaped confined directory `{verified_dir}`: {final_p}")
            closed_by_fdopen = True
            with os.fdopen(fd, "ab") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
        finally:
            if not closed_by_fdopen:
                try:
                    os.close(fd)
                except OSError:
                    pass
    finally:
        if dir_handle is not None:
            _win_close_handle_gd(dir_handle)


def _repair_usage_log_tail_if_needed(
    path: Path, *, confine_root: Path | None = None, _already_locked: bool = False
) -> None:
    """O(1) confined tail check on healthy logs; full LF-only recovery strictly under cross-process lock & pinned dir."""
    if not _already_locked:
        with _cross_process_usage_log_lock_gd(path, confine_root=confine_root):
            _repair_usage_log_tail_if_needed(path, confine_root=confine_root, _already_locked=True)
        return
    leaf = _validate_leaf_name_gd(path)
    if os.name != "nt" and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"):
        dir_fd, verified_dir = _ensure_and_pin_posix_dir_gd(path.parent, confine_root=confine_root)
        try:
            rflags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
            try:
                rfd = os.open(leaf, rflags, dir_fd=dir_fd)
            except FileNotFoundError:
                return
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.EACCES, errno.EISDIR, errno.ENXIO):
                    raise PermissionError(f"Refusing to inspect/repair symlink or non-regular log `{verified_dir / leaf}`: {exc}") from exc
                raise
            raw: bytes | None = None
            closed_r = False
            try:
                st = os.fstat(rfd)
                if not stat.S_ISREG(st.st_mode):
                    raise PermissionError(f"Refusing to repair non-regular log `{verified_dir / leaf}`")
                closed_r = True
                with os.fdopen(rfd, "rb") as fh:
                    fh.seek(0, os.SEEK_END)
                    size = fh.tell()
                    if size == 0:
                        return
                    read_start = max(0, size - 65536)
                    fh.seek(read_start)
                    tail = fh.read()
                    if tail.endswith(b"\n"):
                        prev_nl = tail.rfind(b"\n", 0, len(tail) - 1)
                        if prev_nl >= 0 or read_start == 0:
                            last_line = tail[prev_nl + 1 : -1].rstrip(b"\r")
                            try:
                                if not last_line.strip():
                                    return
                                parsed_tail = json.loads(last_line.decode("utf-8"))
                                if isinstance(parsed_tail, dict):
                                    return
                            except Exception:
                                pass
                    fh.seek(0)
                    raw = fh.read()
            finally:
                if not closed_r:
                    try:
                        os.close(rfd)
                    except OSError:
                        pass
            assert raw is not None
            good_lines: list[bytes] = []
            corrupt_lines: list[bytes] = []
            for chunk in raw.split(b"\n"):
                if not chunk.strip():
                    continue
                try:
                    obj = json.loads(chunk.rstrip(b"\r").decode("utf-8"))
                    if isinstance(obj, dict):
                        good_lines.append(json.dumps(obj, ensure_ascii=False).encode("utf-8"))
                    else:
                        corrupt_lines.append(chunk)
                except Exception:
                    corrupt_lines.append(chunk)
            if corrupt_lines:
                bak_leaf = f"{leaf}.corrupt.bak"
                try:
                    bfd = os.open(
                        bak_leaf,
                        os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0),
                        0o600,
                        dir_fd=dir_fd,
                    )
                except OSError as exc:
                    if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.EACCES, errno.EISDIR, errno.ENXIO):
                        raise PermissionError(f"Refusing to write corrupt backup symlink/FIFO `{verified_dir / bak_leaf}`: {exc}") from exc
                    raise
                closed_b = False
                try:
                    if not stat.S_ISREG(os.fstat(bfd).st_mode):
                        raise PermissionError(f"Refusing non-regular backup `{verified_dir / bak_leaf}`")
                    closed_b = True
                    with os.fdopen(bfd, "ab") as bfh:
                        for cl in corrupt_lines:
                            bfh.write(cl + b"\n")
                        bfh.flush()
                        os.fsync(bfh.fileno())
                finally:
                    if not closed_b:
                        try:
                            os.close(bfd)
                        except OSError:
                            pass
            tmp_leaf: str | None = None
            tfd: int | None = None
            closed_t = False
            try:
                for _ in range(32):
                    cand = f".{leaf}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
                    try:
                        tfd = os.open(cand, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dir_fd)
                        tmp_leaf = cand
                        break
                    except FileExistsError:
                        continue
                if tfd is None or tmp_leaf is None:
                    raise RuntimeError(f"Failed to allocate temp repair file in `{verified_dir}`")
                closed_t = True
                with os.fdopen(tfd, "wb") as tfh:
                    if good_lines:
                        tfh.write(b"\n".join(good_lines) + b"\n")
                    tfh.flush()
                    os.fsync(tfh.fileno())
                os.replace(tmp_leaf, leaf, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
                tmp_leaf = None
            except Exception:
                if tfd is not None and not closed_t:
                    try:
                        os.close(tfd)
                    except OSError:
                        pass
                if tmp_leaf is not None:
                    try:
                        os.unlink(tmp_leaf, dir_fd=dir_fd)
                    except OSError:
                        pass
                raise
        finally:
            try:
                os.close(dir_fd)
            except OSError:
                pass
        return

    verified_dir, confine_r = _ensure_confined_dir_win_gd(path.parent, confine_root=confine_root)
    dir_handle = _win_pin_verified_dir_gd(verified_dir, confine_r) if os.name == "nt" else None
    try:
        target = verified_dir / leaf
        if _is_symlink_or_junction_gd(target):
            raise PermissionError(f"Refusing to inspect/repair symlink/junction log: {target}")
        if not target.exists():
            return
        rfd = os.open(str(target), os.O_RDONLY | getattr(os, "O_BINARY", 0))
        closed_r = False
        raw_bytes: bytes | None = None
        try:
            if not stat.S_ISREG(os.fstat(rfd).st_mode):
                raise PermissionError(f"Refusing to repair non-regular log: {target}")
            if os.name == "nt":
                fp = _win_final_path_from_fd_gd(rfd).resolve()
                if fp.parent != verified_dir or not fp.is_relative_to(confine_r):
                    raise PermissionError(f"Usage log escaped confined directory `{verified_dir}`: {fp}")
            closed_r = True
            with os.fdopen(rfd, "rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                if size == 0:
                    return
                read_start = max(0, size - 65536)
                fh.seek(read_start)
                tail = fh.read()
                if tail.endswith(b"\n"):
                    prev_nl = tail.rfind(b"\n", 0, len(tail) - 1)
                    if prev_nl >= 0 or read_start == 0:
                        last_line = tail[prev_nl + 1 : -1].rstrip(b"\r")
                        try:
                            if not last_line.strip():
                                return
                            parsed_tail = json.loads(last_line.decode("utf-8"))
                            if isinstance(parsed_tail, dict):
                                return
                        except Exception:
                            pass
                fh.seek(0)
                raw_bytes = fh.read()
        finally:
            if not closed_r:
                try:
                    os.close(rfd)
                except OSError:
                    pass
        assert raw_bytes is not None
        good_lines_w: list[bytes] = []
        corrupt_lines_w: list[bytes] = []
        for chunk in raw_bytes.split(b"\n"):
            if not chunk.strip():
                continue
            try:
                obj = json.loads(chunk.rstrip(b"\r").decode("utf-8"))
                if isinstance(obj, dict):
                    good_lines_w.append(json.dumps(obj, ensure_ascii=False).encode("utf-8"))
                else:
                    corrupt_lines_w.append(chunk)
            except Exception:
                corrupt_lines_w.append(chunk)
        if corrupt_lines_w:
            bak = verified_dir / f"{leaf}.corrupt.bak"
            if _is_symlink_or_junction_gd(bak):
                raise PermissionError(f"Refusing to write corrupt backup symlink/junction: {bak}")
            bfd = os.open(str(bak), os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o600)
            closed_b = False
            try:
                if not stat.S_ISREG(os.fstat(bfd).st_mode):
                    raise PermissionError(f"Refusing non-regular backup: {bak}")
                if os.name == "nt":
                    bfp = _win_final_path_from_fd_gd(bfd).resolve()
                    if bfp.parent != verified_dir or not bfp.is_relative_to(confine_r):
                        raise PermissionError(f"Backup handle escaped confined directory `{verified_dir}`: {bfp}")
                closed_b = True
                with os.fdopen(bfd, "ab") as bfh:
                    for cl in corrupt_lines_w:
                        bfh.write(cl + b"\n")
                    bfh.flush()
                    os.fsync(bfh.fileno())
            finally:
                if not closed_b:
                    try:
                        os.close(bfd)
                    except OSError:
                        pass
        fd, tmp_name = tempfile.mkstemp(prefix=f".{leaf}.", suffix=".tmp", dir=str(verified_dir))
        tmp_path = Path(tmp_name)
        closed_t = False
        try:
            if os.name == "nt":
                tfp = _win_final_path_from_fd_gd(fd).resolve()
                if tfp.parent != verified_dir or not tfp.is_relative_to(confine_r):
                    raise PermissionError(f"Temp repair handle escaped confined directory `{verified_dir}`: {tfp}")
            closed_t = True
            with os.fdopen(fd, "wb") as fh:
                if good_lines_w:
                    fh.write(b"\n".join(good_lines_w) + b"\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, target)
        except Exception:
            if not closed_t:
                try:
                    os.close(fd)
                except OSError:
                    pass
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
    finally:
        if dir_handle is not None:
            _win_close_handle_gd(dir_handle)


_CREDENTIAL_SKIP_STATUSES = frozenset({
    "missing_api_key",
    "missing_openai_relay_api_key",
    "missing_test_stub_api_key",
    "untrusted_google_endpoint_host",
})

_DEADLINE_SKIP_STATUSES = frozenset({
    "queued_deadline_expired",
    "aborted_before_send",
})


class _DeadlineAbortedBeforeSend(Exception):
    """Raised internally when deadline expires AFTER serialization/logging and BEFORE opening a socket."""


_MAX_REASONABLE_TOKEN_COUNT = 10**12


def _safe_nonneg_int(val: Any, *, default: int | None = None) -> int | None:
    """Safely parse a bounded non-negative ASCII integer usage counter without ever overflowing or throwing."""
    if val is None:
        return default
    if isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val if (0 <= val <= _MAX_REASONABLE_TOKEN_COUNT) else None
    if isinstance(val, float):
        if not math.isfinite(val) or val < 0.0 or val > float(_MAX_REASONABLE_TOKEN_COUNT) or not val.is_integer():
            return None
        try:
            return int(val)
        except (ValueError, OverflowError, TypeError):
            return None
    if isinstance(val, str):
        s = val.strip()
        # Require ASCII digits & bounded length so '²' or 400-digit counts NEVER throw ValueError/OverflowError!
        if s and len(s) <= 13 and s.isascii() and s.isdigit():
            try:
                iv = int(s)
                return iv if (0 <= iv <= _MAX_REASONABLE_TOKEN_COUNT) else None
            except (ValueError, TypeError):
                return None
    return None


def _parse_optional_usage_field(d: dict[str, Any], key: str) -> int | None:
    """Distinguish omitted optional usage fields (0) from explicit `null` or malformed values (None -> unsettled)."""
    if key not in d:
        return 0
    val = d[key]
    if val is None:
        return None
    return _safe_nonneg_int(val, default=None)


def _parse_usage_from_obj(obj: Any) -> tuple[bool, int, int, int, int]:
    """Safely parse Google (`usageMetadata`) or OpenAI (`usage`) counters; explicit null or malformed counts return unsettled."""
    try:
        if not isinstance(obj, dict):
            return False, 0, 0, 0, 0
        meta = obj.get("usageMetadata")
        if isinstance(meta, dict) and "promptTokenCount" in meta:
            p_tok = _safe_nonneg_int(meta["promptTokenCount"], default=None)
            c_tok = _parse_optional_usage_field(meta, "candidatesTokenCount")
            t_tok = _parse_optional_usage_field(meta, "thoughtsTokenCount")
            cached_tok = _parse_optional_usage_field(meta, "cachedContentTokenCount")
            if p_tok is None or c_tok is None or t_tok is None or cached_tok is None:
                return False, 0, 0, 0, 0
            if cached_tok > p_tok:
                return False, 0, 0, 0, 0
            return True, p_tok, c_tok, t_tok, cached_tok
        usage = obj.get("usage")
        # 1) Official Gemini Decisions API `usage` (`total_input_tokens`, optional `total_output_tokens` / `total_cached_tokens`)
        if isinstance(usage, dict) and "total_input_tokens" in usage:
            p_tok = _safe_nonneg_int(usage["total_input_tokens"], default=None)
            c_tok = _parse_optional_usage_field(usage, "total_output_tokens")
            t_tok = _parse_optional_usage_field(usage, "total_thinking_tokens")
            cached_tok = _parse_optional_usage_field(usage, "total_cached_tokens")
            if p_tok is None or c_tok is None or t_tok is None or cached_tok is None:
                return False, 0, 0, 0, 0
            if cached_tok > p_tok:
                return False, 0, 0, 0, 0
            return True, p_tok, c_tok, t_tok, cached_tok
        # 2) CamelCase Decisions API variant (`promptTokens`, optional `candidatesTokens`)
        if isinstance(usage, dict) and "promptTokens" in usage:
            p_tok = _safe_nonneg_int(usage["promptTokens"], default=None)
            c_tok = _parse_optional_usage_field(usage, "candidatesTokens")
            t_tok = _parse_optional_usage_field(usage, "thoughtsTokens")
            cached_tok = _parse_optional_usage_field(usage, "cachedTokens")
            if p_tok is None or c_tok is None or t_tok is None or cached_tok is None:
                return False, 0, 0, 0, 0
            if cached_tok > p_tok:
                return False, 0, 0, 0, 0
            return True, p_tok, c_tok, t_tok, cached_tok
        # 3) OpenAI-compatible `usage` (`prompt_tokens` + `completion_tokens`)
        if isinstance(usage, dict) and "prompt_tokens" in usage and "completion_tokens" in usage:
            p_tok = _safe_nonneg_int(usage["prompt_tokens"], default=None)
            c_tok = _safe_nonneg_int(usage["completion_tokens"], default=None)
            details = usage.get("completion_tokens_details")
            if details is None:
                t_tok: int | None = 0
            elif isinstance(details, dict):
                t_tok = _parse_optional_usage_field(details, "reasoning_tokens")
            else:
                t_tok = None
            p_details = usage.get("prompt_tokens_details")
            if p_details is None:
                cached_tok: int | None = 0
            elif isinstance(p_details, dict):
                cached_tok = _parse_optional_usage_field(p_details, "cached_tokens")
            else:
                cached_tok = None
            if p_tok is None or c_tok is None or t_tok is None or cached_tok is None:
                return False, 0, 0, 0, 0
            # OpenAI spec: reasoning_tokens is a subset of completion_tokens, cached_tokens is a subset of prompt_tokens!
            if t_tok > c_tok or cached_tok > p_tok:
                return False, 0, 0, 0, 0
            c_tok -= t_tok
            return True, p_tok, c_tok, t_tok, cached_tok
    except Exception:
        return False, 0, 0, 0, 0
    return False, 0, 0, 0, 0


def _extract_error_usage(err_text: str) -> tuple[bool, int, int, int, int]:
    """Parse actual provider usage from an HTTP error JSON body if present; otherwise report unsettled."""
    if not err_text:
        return False, 0, 0, 0, 0
    try:
        obj = json.loads(err_text)
    except Exception:
        return False, 0, 0, 0, 0
    return _parse_usage_from_obj(obj)


def _extract_http_error_usage(exc: Exception) -> tuple[bool, bool, int, int, int, int]:
    """Shared HTTP error usage extractor for BOTH control and vision calls (handles Google & OpenAI JSON bodies)."""
    confirmed_sent = isinstance(exc, urllib.error.HTTPError)
    if not confirmed_sent:
        return False, False, 0, 0, 0, 0
    cached = getattr(exc, "_parsed_error_usage", None)
    if isinstance(cached, tuple) and len(cached) == 5:
        return True, bool(cached[0]), int(cached[1]), int(cached[2]), int(cached[3]), int(cached[4])
    err_raw = ""
    try:
        err_raw = exc.read().decode("utf-8", errors="replace")
    except Exception:
        pass
    has_u, pt, ct, tt, cached_t = _extract_error_usage(err_raw)
    try:
        setattr(exc, "_parsed_error_usage", (has_u, pt, ct, tt, cached_t))
    except Exception:
        pass
    return True, has_u, pt, ct, tt, cached_t


def summarize_persistent_usage_log(log_path: Path, *, kind: str = "control") -> dict[str, Any]:
    """Aggregate exact billing ledger separating logical requests, HTTP transport attempts, and non-send reasons."""
    by_attempt: dict[str, dict[str, Any]] = {}
    logical_requests: dict[str, dict[str, Any]] = {}
    req_to_attempts: dict[str, list[str]] = {}
    deferred_legacy_no_aid: list[dict[str, Any]] = []

    def _validate_event_tokens(rec: dict[str, Any]) -> tuple[bool, int, int, int, int]:
        if rec.get("provider_settled") is True:
            # Settled provider events MUST explicitly carry valid non-null prompt_tokens AND output_tokens!
            if "prompt_tokens" not in rec or "output_tokens" not in rec:
                return False, 0, 0, 0, 0
            pt = _safe_nonneg_int(rec["prompt_tokens"], default=None)
            ot = _safe_nonneg_int(rec["output_tokens"], default=None)
            tt = _parse_optional_usage_field(rec, "thinking_tokens")
            ct = _parse_optional_usage_field(rec, "cached_tokens")
        else:
            pt = _safe_nonneg_int(rec.get("prompt_tokens"), default=0)
            ot = _safe_nonneg_int(rec.get("output_tokens"), default=0)
            tt = _safe_nonneg_int(rec.get("thinking_tokens"), default=0)
            ct = _safe_nonneg_int(rec.get("cached_tokens"), default=0)
        if pt is None or ot is None or tt is None or ct is None:
            return False, 0, 0, 0, 0
        if ct > pt:
            return False, 0, 0, 0, 0
        return True, pt, ot, tt, ct

    def _merge_attempt(aid: str, ev: dict[str, Any]) -> None:
        ev_tok_ok, ep, eo, et, ec = _validate_event_tokens(ev)
        ev_settled_ok = (ev.get("provider_settled") is True) and ev_tok_ok
        ev_clean = dict(ev)
        ev_clean["_tokens_corrupt"] = not ev_tok_ok
        if ev_settled_ok:
            ev_clean["provider_settled"] = True
            ev_clean["prompt_tokens"] = ep
            ev_clean["output_tokens"] = eo
            ev_clean["thinking_tokens"] = et
            ev_clean["cached_tokens"] = ec
        else:
            # Never carry unverified/corrupt token counts into settled totals!
            ev_clean["provider_settled"] = False
            ev_clean["prompt_tokens"] = 0
            ev_clean["output_tokens"] = 0
            ev_clean["thinking_tokens"] = 0
            ev_clean["cached_tokens"] = 0

        prev = by_attempt.get(aid)
        if prev is None:
            by_attempt[aid] = ev_clean
            return
        merged = dict(prev)
        for k, v in ev_clean.items():
            if k in ("status", "provider_settled", "sent", "ok", "deadline_exceeded", "prompt_tokens", "output_tokens", "thinking_tokens", "cached_tokens", "_tokens_corrupt"):
                continue
            if v not in (None, ""):
                merged[k] = v

        # 1) Merge status / timeout / sent / ok independently of usage settlement
        prev_rank = _STATUS_RANK.get(str(prev.get("status", "")), 0)
        ev_rank = _STATUS_RANK.get(str(ev_clean.get("status", "")), 0)
        if ev_rank >= prev_rank:
            merged["status"] = ev_clean.get("status", prev.get("status"))
        merged["deadline_exceeded"] = bool(prev.get("deadline_exceeded") or ev_clean.get("deadline_exceeded"))

        # 2) Preserve one intact verified provider settlement tuple; NEVER let a duplicate corrupt `settled`
        #    event wipe out a prior valid settlement, and NEVER let an unsettled event inflate settled usage!
        prev_settled_ok = bool(prev.get("provider_settled")) and not bool(prev.get("_tokens_corrupt", False))
        if prev_settled_ok and ev_settled_ok:
            prev_total = (
                int(prev.get("prompt_tokens", 0))
                + int(prev.get("output_tokens", 0))
                + int(prev.get("thinking_tokens", 0))
            )
            ev_total = ep + eo + et
            if ev_total > prev_total:
                merged["prompt_tokens"] = ep
                merged["output_tokens"] = eo
                merged["thinking_tokens"] = et
                merged["cached_tokens"] = ec
            merged["provider_settled"] = True
            merged["_tokens_corrupt"] = False
        elif prev_settled_ok:
            # Keep prev's intact verified settlement completely untouched!
            merged["provider_settled"] = True
            merged["_tokens_corrupt"] = False
        elif ev_settled_ok:
            merged["provider_settled"] = True
            merged["_tokens_corrupt"] = False
            merged["prompt_tokens"] = ep
            merged["output_tokens"] = eo
            merged["thinking_tokens"] = et
            merged["cached_tokens"] = ec
        else:
            merged["provider_settled"] = False
            merged["_tokens_corrupt"] = bool(prev.get("_tokens_corrupt", False) or (not ev_tok_ok))
            merged["prompt_tokens"] = 0
            merged["output_tokens"] = 0
            merged["thinking_tokens"] = 0
            merged["cached_tokens"] = 0

        st_now = str(merged.get("status") or "")
        if merged["provider_settled"] or ev_clean.get("sent") is True or prev.get("sent") is True:
            merged["sent"] = True
        elif st_now in _DEADLINE_SKIP_STATUSES or st_now in _CREDENTIAL_SKIP_STATUSES:
            merged["sent"] = False
        elif ev_clean.get("sent") is False and prev.get("sent") is None and st_now not in ("timeout", "error", "http_attempt_preparing", "http_attempt_started"):
            merged["sent"] = False
        else:
            merged["sent"] = None
        merged["ok"] = bool((prev.get("ok") or ev_clean.get("ok")) and not merged["deadline_exceeded"])
        by_attempt[aid] = merged

    if log_path.is_file():
        raw_bytes = log_path.read_bytes()
        for raw_line in raw_bytes.split(b"\n"):
            if not raw_line.strip():
                continue
            try:
                ev = json.loads(raw_line.rstrip(b"\r").decode("utf-8", errors="replace"))
            except Exception:
                continue
            if not isinstance(ev, dict) or ev.get("kind", "control") != kind:
                continue
            rid = str(ev.get("request_id") or "")
            aid = str(ev.get("attempt_id") or "")
            ev_type = str(ev.get("event_type") or "")
            st = str(ev.get("status") or "")
            if not rid and not aid:
                continue
            req_key = rid or aid
            lrec = logical_requests.setdefault(
                req_key,
                {
                    "model": "",
                    "provider": "google_official",
                    "logical_timeout": False,
                    "cancelled_before_worker": False,
                    "missing_credentials": False,
                    "ok": False,
                },
            )
            if ev.get("model"):
                lrec["model"] = str(ev["model"])
            if ev.get("provider"):
                lrec["provider"] = str(ev["provider"])
            if ev.get("deadline_exceeded") or st in ("timeout", "poll_timeout", "queued_deadline_expired", "aborted_before_send"):
                lrec["logical_timeout"] = True
            if ev.get("cancelled_before_worker"):
                lrec["cancelled_before_worker"] = True
            if st in _CREDENTIAL_SKIP_STATUSES:
                lrec["missing_credentials"] = True
                continue
            if ev_type == "queued_expired" or (st == "queued_deadline_expired" and ev.get("sent") is False and not aid):
                lrec["queued_expired"] = True
                continue
            if ev_type == "logical_timeout":
                # Logical decision timeout NEVER contaminates completed HTTP attempts!
                continue
            if ev.get("ok") and not ev.get("deadline_exceeded"):
                lrec["ok"] = True
            if aid:
                if aid not in req_to_attempts.get(req_key, []):
                    req_to_attempts.setdefault(req_key, []).append(aid)
                _merge_attempt(aid, ev)
            else:
                deferred_legacy_no_aid.append(ev)

    for ev in deferred_legacy_no_aid:
        rid = str(ev.get("request_id") or "")
        if not rid:
            continue
        existing_aids = req_to_attempts.get(rid, [])
        if len(existing_aids) == 1:
            _merge_attempt(existing_aids[0], ev)
        else:
            if rid not in existing_aids:
                req_to_attempts.setdefault(rid, []).append(rid)
            _merge_attempt(rid, ev)

    models = sorted(
        {str(v.get("model", "")) for v in by_attempt.values() if v.get("model")}
        | {str(v.get("model", "")) for v in logical_requests.values() if v.get("model")}
    )
    providers = sorted(
        {str(v.get("provider", "google_official")) for v in by_attempt.values() if v.get("provider")}
        | {str(v.get("provider", "google_official")) for v in logical_requests.values() if v.get("provider")}
    )
    model_name = models[0] if len(models) == 1 else (",".join(models) if models else "unknown")
    provider_name = providers[0] if len(providers) == 1 else (",".join(providers) if providers else "google_official")

    real_http_attempts = {
        aid: v for aid, v in by_attempt.items()
        if str(v.get("status") or "") not in _DEADLINE_SKIP_STATUSES
    }
    calls_sent = sum(1 for v in real_http_attempts.values() if v.get("sent") is True)
    aborted_before_send = sum(
        1 for v in by_attempt.values()
        if v.get("status") == "aborted_before_send" and v.get("sent") is False
    )
    queued_expired_attempts = sum(
        1 for v in by_attempt.values()
        if v.get("sent") is False and str(v.get("status") or "") == "queued_deadline_expired"
    )
    queued_expired_logical = sum(
        1 for rk, lr in logical_requests.items()
        if (lr.get("queued_expired") or lr.get("cancelled_before_worker")) and rk not in req_to_attempts
    )
    skipped_expired = queued_expired_attempts + queued_expired_logical
    skipped_missing_creds = sum(1 for lr in logical_requests.values() if lr["missing_credentials"])
    sent_unknown = sum(1 for v in real_http_attempts.values() if v.get("sent") is None)
    ok_calls = sum(1 for v in real_http_attempts.values() if v.get("ok") and not v.get("deadline_exceeded"))
    # Real transport timeouts exclude pre-send skips/aborts (`sent is False`)!
    attempt_timeouts = sum(
        1 for v in real_http_attempts.values()
        if v.get("sent") is not False and (v.get("deadline_exceeded") or v.get("status") in ("timeout", "poll_timeout"))
    )
    logical_timeouts = sum(1 for lr in logical_requests.values() if lr["logical_timeout"])
    def _extract_bounded_ledger_tokens(rec: dict[str, Any]) -> tuple[bool, int, int, int, int]:
        pt = _safe_nonneg_int(rec.get("prompt_tokens"), default=0)
        ot = _safe_nonneg_int(rec.get("output_tokens"), default=0)
        tt = _safe_nonneg_int(rec.get("thinking_tokens"), default=0)
        ct = _safe_nonneg_int(rec.get("cached_tokens"), default=0)
        if pt is None or ot is None or tt is None or ct is None:
            return False, 0, 0, 0, 0
        return True, pt, ot, tt, ct

    unknown_usage = 0
    p_tok = 0
    o_tok = 0
    t_tok = 0
    c_tok = 0
    valid_attempt_tokens: dict[str, tuple[int, int, int, int]] = {}
    for aid, v in real_http_attempts.items():
        tok_ok, vp, vo, vt, vc = _extract_bounded_ledger_tokens(v)
        if not tok_ok:
            if v.get("sent") is not False:
                unknown_usage += 1
            continue
        valid_attempt_tokens[aid] = (vp, vo, vt, vc)
        p_tok += vp
        o_tok += vo
        t_tok += vt
        c_tok += vc
        if v.get("sent") is not False and not v.get("provider_settled"):
            unknown_usage += 1
    billed_out = o_tok + t_tok

    total_usd: float | None = 0.0
    rate_known = True
    for aid, v in real_http_attempts.items():
        prov = str(v.get("provider") or "google_official")
        rates = lookup_model_rates(str(v.get("model", "")), provider=prov)
        if rates is None:
            rate_known = False
            total_usd = None
            break
        in_r, out_r = rates
        vp, vo_base, vt, _ = valid_attempt_tokens.get(aid, (0, 0, 0, 0))
        vo = vo_base + vt
        total_usd += (vp / 1e6) * in_r + (vo / 1e6) * out_r

    return {
        "kind": kind,
        "provider": provider_name,
        "model": model_name,
        "pricing_version": PRICING_VERSION,
        "cost_basis": COST_BASIS,
        "rate_known": rate_known,
        "requests_total": len(logical_requests),
        "logical_requests_total": len(logical_requests),
        "http_attempts_total": len(real_http_attempts),
        "calls": calls_sent,
        "skipped_queued_expired": skipped_expired,
        "aborted_before_send": aborted_before_send,
        "skipped_missing_credentials": skipped_missing_creds,
        "sent_status_unknown": sent_unknown,
        "ok_calls": ok_calls,
        "timeouts": max(attempt_timeouts, logical_timeouts),
        "logical_timeouts": logical_timeouts,
        "http_attempt_timeouts": attempt_timeouts,
        "provider_usage_unknown_count": unknown_usage,
        "prompt_tokens": p_tok,
        "output_tokens": o_tok,
        "thinking_tokens": t_tok,
        "cached_tokens": c_tok,
        "billed_output_tokens": billed_out,
        "estimated_usd": round(total_usd, 6) if total_usd is not None else None,
        "estimated_rmb": round(total_usd * USD_TO_RMB, 4) if total_usd is not None else None,
    }


@dataclass
class UsageLedger:
    model: str
    provider: str = "google_official"
    calls: int = 0
    ok_calls: int = 0
    timeouts: int = 0
    errors: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cached_tokens: int = 0
    total_latency_s: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(
        self,
        *,
        ok: bool,
        timeout: bool = False,
        prompt_tokens: int = 0,
        output_tokens: int = 0,
        thinking_tokens: int = 0,
        cached_tokens: int = 0,
        latency_s: float = 0.0,
    ) -> None:
        with self._lock:
            self.calls += 1
            if ok:
                self.ok_calls += 1
            elif timeout:
                self.timeouts += 1
            else:
                self.errors += 1
            self.prompt_tokens += int(prompt_tokens)
            self.output_tokens += int(output_tokens)
            self.thinking_tokens += int(thinking_tokens)
            self.cached_tokens += int(cached_tokens)
            self.total_latency_s += float(latency_s)

    def summary(self) -> dict[str, Any]:
        rates = lookup_model_rates(self.model, provider=self.provider)
        with self._lock:
            billed_out = self.output_tokens + self.thinking_tokens
            usd = ((self.prompt_tokens / 1e6) * rates[0] + (billed_out / 1e6) * rates[1]) if rates is not None else None
            return {
                "provider": self.provider,
                "model": self.model,
                "pricing_version": PRICING_VERSION,
                "cost_basis": COST_BASIS,
                "rate_known": rates is not None,
                "calls": self.calls,
                "ok_calls": self.ok_calls,
                "timeouts": self.timeouts,
                "errors": self.errors,
                "prompt_tokens": self.prompt_tokens,
                "output_tokens": self.output_tokens,
                "thinking_tokens": self.thinking_tokens,
                "cached_tokens": self.cached_tokens,
                "billed_output_tokens": billed_out,
                "rate_per_1m_usd": {"input": rates[0], "output": rates[1]} if rates is not None else None,
                "estimated_usd": round(usd, 6) if usd is not None else None,
                "estimated_rmb": round(usd * USD_TO_RMB, 4) if usd is not None else None,
                "avg_latency_s": round(self.total_latency_s / max(1, self.calls), 3),
            }


class GeminiDecisionClient:
    """Async/sync Gemini client for 3-process Data Agent control and optional vision caching."""

    def __init__(
        self,
        *,
        api_key: str = "",
        relay_api_key: str = "",
        test_stub_api_key: str = "",
        allow_insecure_local_test_stub: bool = False,
        model: str = DEFAULT_DECISION_MODEL,
        vision_model: str = "",
        base_url: str = "",
        api_mode: str = "auto",  # strictly "auto" | "decisions" | "google" | "openai"
        deadline_s: float = 1.8,
        http_timeout_s: float = 5.0,
        max_output_tokens: int = 64,
        thinking_budget: int = 0,
        thinking_level: str = "minimal",
        max_concurrency: int = 12,
        usage_log_path: Path | None = None,
        clock=time.monotonic,
    ) -> None:
        self.base_url = (base_url or "").strip().rstrip("/")
        validate_endpoint_url(self.base_url, allow_local_http=allow_insecure_local_test_stub)

        mode_norm = (api_mode or "auto").strip().lower()
        if mode_norm not in ALLOWED_API_MODES:
            raise ValueError(f"Unsupported api_mode={api_mode!r}; allowed: {sorted(ALLOWED_API_MODES)}")

        tl_norm = (thinking_level or "minimal").strip().lower()
        if tl_norm not in ALLOWED_THINKING_LEVELS:
            raise ValueError(f"Unsupported thinking_level={thinking_level!r}; allowed: {sorted(ALLOWED_THINKING_LEVELS)}")

        self.model = (model or DEFAULT_DECISION_MODEL).strip()
        vm_in = (vision_model or "").strip()
        # Keep offline OCR vision model strictly independent of control-model ablations unless explicitly overridden!
        self.vision_model = vm_in if vm_in else DEFAULT_VISION_MODEL

        is_google_host = _is_official_google_host(self.base_url)
        is_local_test = bool(allow_insecure_local_test_stub and _is_localhost_url(self.base_url))
        parsed_path = urllib.parse.urlsplit(self.base_url).path.lower() if self.base_url else ""
        self._opener = _NO_PROXY_SAFE_OPENER if is_local_test else _SAFE_OPENER

        is_decision_model = self.model.lower().startswith("gemini-decision")
        if mode_norm == "auto":
            if self.base_url and ("/openai" in parsed_path or not (is_google_host or is_local_test)):
                self.api_mode = "openai"
            elif is_decision_model:
                self.api_mode = "decisions"
            else:
                self.api_mode = "google"
        else:
            self.api_mode = mode_norm

        # Validate (model, api_mode, base_url) compatibility BEFORE dispatch so legacy settings never misroute!
        if is_decision_model:
            if self.api_mode != "decisions":
                raise ValueError(
                    f"Model `{self.model}` requires the native Gemini Decisions API (`api_mode='decisions'`, "
                    f"`POST /v1beta/decisions`), incompatible with api_mode={self.api_mode!r} and "
                    f"base_url={redact_url(self.base_url)!r}. Unset GEMINI_BASE_URL (or remove `/openai`) "
                    f"for `gemini-decision-1`, or switch GEMINI_MODEL to a generative model."
                )
            if "/openai" in parsed_path or ":generatecontent" in parsed_path:
                raise ValueError(
                    f"Model `{self.model}` is incompatible with generation endpoint path `{redact_url(self.base_url)}`."
                )
        else:
            if self.api_mode == "decisions":
                raise ValueError(
                    f"api_mode='decisions' requires a `gemini-decision-*` model, got `{self.model}`."
                )
            if self.api_mode == "google" and "/openai" in parsed_path:
                raise ValueError(
                    f"api_mode='google' (`:generateContent`) is incompatible with OpenAI endpoint path `{redact_url(self.base_url)}`."
                )

        google_key = (api_key or "").strip()
        relay_key = (relay_api_key or "").strip()
        stub_key = (test_stub_api_key or "").strip()
        self._key_error: str = ""

        # Strict credential boundary: production Google key ONLY goes to official Google HTTPS host!
        # Local HTTP test stubs MUST opt in explicitly AND use dedicated `test_stub_api_key` / `relay_api_key`!
        if is_local_test:
            self.provider = "local_test_stub"
            if self.api_mode in ("google", "decisions"):
                self.api_key = stub_key
                if not self.api_key:
                    self._key_error = "missing_test_stub_api_key"
            else:
                self.api_key = relay_key or stub_key
                if not self.api_key:
                    self._key_error = "missing_openai_relay_api_key"
        elif self.api_mode in ("google", "decisions"):
            if is_google_host:
                self.provider = "google_official"
                self.api_key = google_key
                if not self.api_key:
                    self._key_error = "missing_api_key"
            else:
                self.provider = "untrusted_google_host"
                self.api_key = ""
                self._key_error = "untrusted_google_endpoint_host"
        else:
            if is_google_host:
                self.provider = "google_official"
                self.api_key = relay_key or google_key
                if not self.api_key:
                    self._key_error = "missing_api_key"
            else:
                self.provider = "openai_relay"
                self.api_key = relay_key
                if not self.api_key:
                    self._key_error = "missing_openai_relay_api_key"

        self.deadline_s = float(deadline_s)
        self.http_timeout_s = max(float(http_timeout_s), self.deadline_s + 1.0)
        self.max_output_tokens = int(max_output_tokens)
        self.max_concurrency = max(1, int(max_concurrency))
        self.thinking_budget = int(thinking_budget)
        self.thinking_level = tl_norm
        self._sem = threading.Semaphore(self.max_concurrency)
        self._pool = ThreadPoolExecutor(max_workers=max(2, self.max_concurrency), thread_name_prefix="gemini_dm")
        self._usage_log_path = Path(usage_log_path) if usage_log_path else None
        self._usage_log_confine_root: Path | None = None
        self._log_lock = threading.Lock()
        self._clock = clock
        self.control_usage = UsageLedger(model=self.model, provider=self.provider)
        self.vision_usage = UsageLedger(model=self.vision_model, provider=self.provider)

    @classmethod
    def from_env(cls, *, deadline_s: float | None = None, usage_log_path: Path | None = None) -> "GeminiDecisionClient":
        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
        relay_key = os.environ.get("OPENAI_RELAY_API_KEY") or ""
        model = os.environ.get("GEMINI_MODEL") or DEFAULT_DECISION_MODEL
        vision_model = os.environ.get("GEMINI_VISION_MODEL") or ""
        base_url = os.environ.get("GEMINI_BASE_URL") or ""
        api_mode = os.environ.get("GEMINI_API_MODE") or "auto"
        tb = int(os.environ.get("GEMINI_THINKING_BUDGET") or "0")
        tl = os.environ.get("GEMINI_THINKING_LEVEL") or "minimal"
        dl = float(deadline_s if deadline_s is not None else (os.environ.get("GEMINI_DEADLINE_S") or "1.8"))
        return cls(
            api_key=key,
            relay_api_key=relay_key,
            allow_insecure_local_test_stub=False,
            model=model,
            vision_model=vision_model,
            base_url=base_url,
            api_mode=api_mode,
            deadline_s=dl,
            thinking_budget=tb,
            thinking_level=tl,
            usage_log_path=usage_log_path,
        )

    def set_usage_log_path(self, path: Path | None, *, confine_root: Path | None = None) -> None:
        with self._log_lock:
            self._usage_log_path = Path(path) if path else None
            self._usage_log_confine_root = Path(confine_root) if confine_root else None

    def _get_usage_log_path(self) -> Path | None:
        with self._log_lock:
            return self._usage_log_path

    def _get_usage_log_binding(self) -> tuple[Path | None, Path | None]:
        with self._log_lock:
            return self._usage_log_path, self._usage_log_confine_root

    def _append_usage_event(
        self,
        event: dict[str, Any],
        *,
        log_path: Path | None = None,
        confine_root: Path | None = None,
    ) -> None:
        with self._log_lock:
            target = log_path if log_path is not None else self._usage_log_path
            if target is None:
                return
            if confine_root is not None:
                c_root: Path | None = confine_root
            elif log_path is None or log_path == self._usage_log_path:
                c_root = self._usage_log_confine_root
            else:
                c_root = target.parent
            with _cross_process_usage_log_lock_gd(target, confine_root=c_root):
                _repair_usage_log_tail_if_needed(target, confine_root=c_root, _already_locked=True)
                line_bytes = (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8")
                _append_bytes_confined_gd(target, line_bytes, confine_root=c_root)

    def close(self) -> None:
        self._pool.shutdown(wait=False)

    def _is_gemini_3_or_newer(self, model_name: str | None = None) -> bool:
        low = (model_name or self.model).lower()
        return low.startswith("gemini-3") or low.startswith("gemini-4")

    def _effective_thinking_level(self, model_name: str | None = None) -> str:
        """Validate model-specific Gemini 3.x thinkingLevel support (only flash-lite / 3-flash allow `minimal`)."""
        tl = self.thinking_level or "minimal"
        low = (model_name or self.model).lower()
        supports_minimal = (
            low.startswith("gemini-3.1-flash-lite")
            or low.startswith("gemini-3.5-flash-lite")
            or low.startswith("gemini-3-flash")
        )
        if tl == "minimal" and not supports_minimal:
            return "low"
        return tl

    def effective_config_summary(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "vision_model": self.vision_model,
            "api_mode": self.api_mode,
            "base_url_redacted": redact_url(self.base_url),
            "base_url_sha256": hashlib.sha256(self.base_url.encode("utf-8")).hexdigest() if self.base_url else "",
            "deadline_s": self.deadline_s,
            "http_timeout_s": self.http_timeout_s,
            "max_concurrency": self.max_concurrency,
            "max_output_tokens": self.max_output_tokens,
            "effective_thinking_level": self._effective_thinking_level() if self._is_gemini_3_or_newer() else None,
            "thinking_budget": self.thinking_budget,
            "openai_reasoning_effort": self._openai_reasoning_effort() if self.api_mode == "openai" else None,
        }

    def _openai_reasoning_effort(self, model_name: str | None = None) -> str | None:
        if self._is_gemini_3_or_newer(model_name):
            tl = self._effective_thinking_level(model_name)
            return tl if tl in ("none", "minimal", "low", "medium", "high") else None
        if self.thinking_budget == 0:
            return "none"
        return None

    # ------------------------------------------------------------------
    # Low-level HTTP transport (returns `(text, p, c, t, cached, err, has_usage)`)
    # ------------------------------------------------------------------

    def _call_google_decisions(
        self,
        *,
        snapshot_json: str,
        sid: str,
        action_ids: list[str],
        timeout_s: float,
        deadline_mono: float | None = None,
        attempt_ctx: dict[str, Any] | None = None,
    ) -> tuple[str, int, int, int, int, str, bool, float | None, dict[str, float] | None]:
        """Native Gemini Decisions API (`POST /v1beta/decisions`) for `gemini-decision-1` (0 output tokens)."""
        root = self.base_url or "https://generativelanguage.googleapis.com"
        if root.endswith("/decisions"):
            url = root
        elif root.endswith("/v1beta"):
            url = f"{root}/decisions"
        else:
            url = f"{root}/v1beta/decisions"

        ordered_unique_ids = _normalize_decision_action_ids(action_ids)
        if not ordered_unique_ids:
            return "", 0, 0, 0, 0, "empty_actions", False, None, None
        payload = build_decisions_api_payload(snapshot_json, model=self.model, action_ids=ordered_unique_ids)
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key},
        )
        eff_timeout = float(timeout_s)
        if deadline_mono is not None:
            rem_now = deadline_mono - self._clock()
            if rem_now <= 0.0:
                if attempt_ctx is not None:
                    self._append_usage_event(
                        {
                            "kind": attempt_ctx["kind"],
                            "request_id": attempt_ctx["request_id"],
                            "attempt_id": attempt_ctx["attempt_id"],
                            "sid": attempt_ctx.get("sid", ""),
                            "provider": self.provider,
                            "model": self.model,
                            "sent": False,
                            "ok": False,
                            "deadline_exceeded": True,
                            "provider_settled": False,
                            "status": "aborted_before_send",
                            **attempt_ctx.get("meta", {}),
                        },
                        log_path=attempt_ctx.get("log_path"),
                        confine_root=attempt_ctx.get("confine_root"),
                    )
                raise _DeadlineAbortedBeforeSend("deadline_exceeded_before_decisions_open")
            eff_timeout = max(0.1, min(eff_timeout, rem_now + 0.5))

        with self._opener.open(req, timeout=eff_timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))

        has_usage, p_tok, c_tok, t_tok, cached_tok = _parse_usage_from_obj(body)
        if not isinstance(body, dict):
            return "", p_tok, c_tok, t_tok, cached_tok, "decisions_non_object_response", has_usage, None, None
        answers = body.get("answers")
        if not isinstance(answers, dict):
            answers = body.get("decisions")
        if not isinstance(answers, dict):
            return "", p_tok, c_tok, t_tok, cached_tok, "decisions_missing_answers", has_usage, None, None

        confidence: float | None = None
        probs: dict[str, float] | None = None
        if len(ordered_unique_ids) == 1:
            chosen = ordered_unique_ids[0]
            confidence = 1.0
            probs = {chosen: 1.0}
        else:
            act_ans = answers.get("action")
            if not isinstance(act_ans, dict):
                return "", p_tok, c_tok, t_tok, cached_tok, "decisions_missing_action_answer", has_usage, None, None
            chosen_raw = act_ans.get("choice")
            if not isinstance(chosen_raw, str) or chosen_raw not in ordered_unique_ids:
                return "", p_tok, c_tok, t_tok, cached_tok, f"decisions_invalid_choice:{chosen_raw!r}", has_usage, None, None
            chosen = chosen_raw
            raw_probs = act_ans.get("probabilities")
            if isinstance(raw_probs, dict):
                clean_probs: dict[str, float] = {}
                for pk, pv in raw_probs.items():
                    if isinstance(pv, (int, float)) and not isinstance(pv, bool) and math.isfinite(float(pv)):
                        clean_probs[str(pk)] = round(float(pv), 6)
                if clean_probs:
                    probs = clean_probs
            raw_conf = act_ans.get("confidence")
            if isinstance(raw_conf, (int, float)) and not isinstance(raw_conf, bool) and math.isfinite(float(raw_conf)):
                confidence = round(float(raw_conf), 6)
            elif probs is not None and chosen in probs:
                confidence = probs[chosen]

        rsn_ans = answers.get("reason")
        if not isinstance(rsn_ans, dict):
            return "", p_tok, c_tok, t_tok, cached_tok, "decisions_missing_reason_answer", has_usage, confidence, probs
        reason_raw = rsn_ans.get("choice")
        if not isinstance(reason_raw, str) or reason_raw not in ALLOWED_REASONS:
            return "", p_tok, c_tok, t_tok, cached_tok, f"decisions_invalid_reason:{reason_raw!r}", has_usage, confidence, probs

        canonical_json = json.dumps({"sid": sid, "choice": chosen, "reason": reason_raw}, ensure_ascii=False)
        return canonical_json, p_tok, c_tok, t_tok, cached_tok, "", has_usage, confidence, probs

    def _call_google_rest(
        self,
        *,
        system_prompt: str,
        parts: list[dict[str, Any]],
        response_schema: dict[str, Any] | None,
        max_output_tokens: int,
        timeout_s: float,
        deadline_mono: float | None = None,
        attempt_ctx: dict[str, Any] | None = None,
        model_override: str | None = None,
    ) -> tuple[str, int, int, int, int, str, bool]:
        eff_model = (model_override or self.model).strip()
        root = self.base_url or "https://generativelanguage.googleapis.com"
        if root.endswith("/decisions"):
            root = root[: -len("/decisions")].rstrip("/")
        if root.endswith("/v1beta"):
            url = f"{root}/models/{eff_model}:generateContent"
        else:
            url = f"{root}/v1beta/models/{eff_model}:generateContent"

        gen_cfg: dict[str, Any] = {
            "temperature": 0.0,
            "maxOutputTokens": int(max_output_tokens),
        }
        if response_schema is not None:
            gen_cfg["responseMimeType"] = "application/json"
            gen_cfg["responseJsonSchema"] = response_schema

        if self._is_gemini_3_or_newer(eff_model):
            eff_tl = self._effective_thinking_level(eff_model)
            if eff_tl:
                gen_cfg["thinkingConfig"] = {"thinkingLevel": eff_tl}
        elif self.thinking_budget >= 0:
            gen_cfg["thinkingConfig"] = {"thinkingBudget": self.thinking_budget}

        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": gen_cfg,
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key},
        )
        # Re-check deadline AFTER full request serialization and IMMEDIATELY before socket open!
        eff_timeout = float(timeout_s)
        if deadline_mono is not None:
            rem_now = deadline_mono - self._clock()
            if rem_now <= 0.0:
                if attempt_ctx is not None:
                    self._append_usage_event(
                        {
                            "kind": attempt_ctx["kind"],
                            "request_id": attempt_ctx["request_id"],
                            "attempt_id": attempt_ctx["attempt_id"],
                            "sid": attempt_ctx.get("sid", ""),
                            "provider": self.provider,
                            "model": eff_model,
                            "sent": False,
                            "ok": False,
                            "deadline_exceeded": True,
                            "provider_settled": False,
                            "status": "aborted_before_send",
                            **attempt_ctx.get("meta", {}),
                        },
                        log_path=attempt_ctx.get("log_path"),
                        confine_root=attempt_ctx.get("confine_root"),
                    )
                raise _DeadlineAbortedBeforeSend("deadline_exceeded_before_google_open")
            eff_timeout = max(0.1, min(eff_timeout, rem_now + 0.5))
        with self._opener.open(req, timeout=eff_timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))

        has_usage, p_tok, c_tok, t_tok, cached_tok = _parse_usage_from_obj(body)

        cands = body.get("candidates") or []
        if not cands:
            block_reason = (body.get("promptFeedback") or {}).get("blockReason") or ""
            return "", p_tok, c_tok, t_tok, cached_tok, f"empty_candidates:blockReason={block_reason}", has_usage
        fin_reason = str(cands[0].get("finishReason") or "").upper()
        if fin_reason in ("SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"):
            return "", p_tok, c_tok, t_tok, cached_tok, f"refusal:finishReason={fin_reason}", has_usage
        if fin_reason == "MAX_TOKENS":
            return "", p_tok, c_tok, t_tok, cached_tok, "truncated:finishReason=MAX_TOKENS", has_usage

        content = cands[0].get("content") or {}
        out_parts = content.get("parts") or []
        text = "".join(str(p.get("text", "")) for p in out_parts if isinstance(p, dict) and not p.get("thought"))
        return text.strip(), p_tok, c_tok, t_tok, cached_tok, "", has_usage

    def _call_openai_compat(
        self,
        *,
        system_prompt: str,
        user_content: Any,
        response_schema: dict[str, Any] | None,
        max_output_tokens: int,
        timeout_s: float,
        deadline_mono: float | None = None,
        attempt_ctx: dict[str, Any] | None = None,
        model_override: str | None = None,
    ) -> tuple[str, int, int, int, int, str, bool]:
        eff_model = (model_override or self.model).strip()
        root = self.base_url or "https://generativelanguage.googleapis.com/v1beta/openai"
        url = root if root.endswith("/chat/completions") else f"{root}/chat/completions"
        payload: dict[str, Any] = {
            "model": eff_model,
            "temperature": 0.0,
            "max_tokens": int(max_output_tokens),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
        }
        effort = self._openai_reasoning_effort(eff_model)
        if effort:
            payload["reasoning_effort"] = effort
        if response_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "decision_choice",
                    "strict": True,
                    "schema": response_schema,
                },
            }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        t0 = self._clock()
        req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers)
        eff_timeout = float(timeout_s)
        if deadline_mono is not None:
            rem_now = deadline_mono - self._clock()
            if rem_now <= 0.0:
                if attempt_ctx is not None:
                    self._append_usage_event(
                        {
                            "kind": attempt_ctx["kind"],
                            "request_id": attempt_ctx["request_id"],
                            "attempt_id": attempt_ctx["attempt_id"],
                            "sid": attempt_ctx.get("sid", ""),
                            "provider": self.provider,
                            "model": eff_model,
                            "sent": False,
                            "ok": False,
                            "deadline_exceeded": True,
                            "provider_settled": False,
                            "status": "aborted_before_send",
                            **attempt_ctx.get("meta", {}),
                        },
                        log_path=attempt_ctx.get("log_path"),
                        confine_root=attempt_ctx.get("confine_root"),
                    )
                raise _DeadlineAbortedBeforeSend("deadline_exceeded_before_openai_open")
            eff_timeout = max(0.1, min(eff_timeout, rem_now + 0.5))
        try:
            with self._opener.open(req, timeout=eff_timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body_raw = ""
            try:
                err_body_raw = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            err_body = err_body_raw.lower()
            err_has_u, err_pt, err_ct, err_tt, err_cached = _extract_error_usage(err_body_raw)
            now_m = self._clock()
            rem_dl = (deadline_mono - now_m) if deadline_mono is not None else (timeout_s - (now_m - t0))
            schema_unsupported = exc.code == 400 and any(k in err_body for k in ("json_schema", "response_format", "strict", "reasoning_effort"))
            if schema_unsupported and response_schema is not None and rem_dl > 0.25:
                # Settle attempt #1 strictly from actual response usage (NEVER fabricate 0 settled tokens if usage absent!)
                if attempt_ctx is not None:
                    self._append_usage_event(
                        {
                            "kind": attempt_ctx["kind"],
                            "request_id": attempt_ctx["request_id"],
                            "attempt_id": attempt_ctx["attempt_id"],
                            "sid": attempt_ctx.get("sid", ""),
                            "provider": self.provider,
                            "model": eff_model,
                            "api_mode": self.api_mode,
                            "sent": True,
                            "ok": False,
                            "provider_settled": bool(err_has_u),
                            "status": "http_error",
                            "error": "http_400_schema_fallback",
                            "prompt_tokens": err_pt,
                            "output_tokens": err_ct,
                            "thinking_tokens": err_tt,
                            "cached_tokens": err_cached,
                            **attempt_ctx.get("meta", {}),
                        },
                        log_path=attempt_ctx.get("log_path"),
                        confine_root=attempt_ctx.get("confine_root"),
                    )
                # Serialize fallback req2 BEFORE persisting preparing marker & final pre-open deadline check!
                payload.pop("reasoning_effort", None)
                payload["response_format"] = {"type": "json_object"}
                req2 = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers)
                if attempt_ctx is not None:
                    retry_aid = f"{attempt_ctx['request_id']}#2"
                    attempt_ctx["attempt_id"] = retry_aid
                    self._append_usage_event(
                        {
                            "kind": attempt_ctx["kind"],
                            "request_id": attempt_ctx["request_id"],
                            "attempt_id": retry_aid,
                            "sid": attempt_ctx.get("sid", ""),
                            "provider": self.provider,
                            "model": eff_model,
                            "api_mode": self.api_mode,
                            "sent": None,
                            "ok": False,
                            "provider_settled": False,
                            "status": "http_attempt_preparing",
                            **attempt_ctx.get("meta", {}),
                        },
                        log_path=attempt_ctx.get("log_path"),
                        confine_root=attempt_ctx.get("confine_root"),
                    )
                rem_after_prep = (deadline_mono - self._clock()) if deadline_mono is not None else rem_dl
                if deadline_mono is not None and rem_after_prep <= 0.0:
                    if attempt_ctx is not None:
                        self._append_usage_event(
                            {
                                "kind": attempt_ctx["kind"],
                                "request_id": attempt_ctx["request_id"],
                                "attempt_id": attempt_ctx["attempt_id"],
                                "sid": attempt_ctx.get("sid", ""),
                                "provider": self.provider,
                                "model": eff_model,
                                "sent": False,
                                "ok": False,
                                "deadline_exceeded": True,
                                "provider_settled": False,
                                "status": "aborted_before_send",
                                **attempt_ctx.get("meta", {}),
                            },
                            log_path=attempt_ctx.get("log_path"),
                            confine_root=attempt_ctx.get("confine_root"),
                        )
                    raise _DeadlineAbortedBeforeSend("deadline_exceeded_before_fallback_dispatch") from exc
                with self._opener.open(req2, timeout=max(0.1, min(timeout_s, rem_after_prep + 0.5))) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
            else:
                setattr(exc, "_parsed_error_usage", (err_has_u, err_pt, err_ct, err_tt, err_cached))
                raise

        has_usage, p_tok, c_tok, t_tok, cached_tok = _parse_usage_from_obj(body)

        choices = body.get("choices") or []
        if not choices:
            return "", p_tok, c_tok, t_tok, cached_tok, "missing_choices", has_usage
        fin_reason = str(choices[0].get("finish_reason") or "").lower()
        msg = choices[0].get("message") or {}
        if msg.get("refusal"):
            return "", p_tok, c_tok, t_tok, cached_tok, f"refusal:{str(msg.get('refusal'))[:80]}", has_usage
        if fin_reason == "content_filter":
            return "", p_tok, c_tok, t_tok, cached_tok, "refusal:content_filter", has_usage
        if fin_reason == "length":
            return "", p_tok, c_tok, t_tok, cached_tok, "truncated:finish_reason=length", has_usage
        text = str(msg.get("content") or "").strip()
        return text, p_tok, c_tok, t_tok, cached_tok, "", has_usage

    # ------------------------------------------------------------------
    # Public Decision Control API (`decide_sync`, `submit`, `poll`)
    # ------------------------------------------------------------------

    def _execute_decision(
        self,
        snapshot_json: str,
        *,
        request_id: str,
        sid: str,
        action_ids: list[str],
        t_send: float,
        deadline_mono: float,
        meta: dict[str, Any],
        log_path: Path | None,
        confine_root: Path | None = None,
    ) -> DecisionResult:
        if not self.api_key:
            now_m = self._clock()
            err_code = self._key_error or "missing_api_key"
            self._append_usage_event(
                {
                    "kind": "control", "request_id": request_id, "sid": sid, "provider": self.provider,
                    "model": self.model, "sent": False, "ok": False, "provider_settled": False,
                    "status": err_code, **meta,
                },
                log_path=log_path,
                confine_root=confine_root,
            )
            return DecisionResult(ok=False, sid=sid, request_id=request_id, error=err_code, t_send=t_send, t_recv=time.time(), finished_mono=now_m)
        norm_action_ids = _normalize_decision_action_ids(action_ids)
        if not norm_action_ids:
            now_m = self._clock()
            return DecisionResult(ok=False, sid=sid, request_id=request_id, error="empty_actions", t_send=t_send, t_recv=time.time(), finished_mono=now_m)

        with self._sem:
            now_before = self._clock()
            if now_before >= deadline_mono:
                self._append_usage_event(
                    {
                        "kind": "control", "event_type": "queued_expired", "request_id": request_id, "sid": sid,
                        "provider": self.provider, "model": self.model, "sent": False, "ok": False,
                        "deadline_exceeded": True, "provider_settled": False, "status": "queued_deadline_expired", **meta,
                    },
                    log_path=log_path,
                    confine_root=confine_root,
                )
                return DecisionResult(
                    ok=False, sid=sid, request_id=request_id, error="queued_deadline_expired",
                    t_send=t_send, t_recv=time.time(), finished_mono=now_before,
                )

            first_aid = f"{request_id}#1"

            # Build schema BEFORE persisting preparing marker & pre-send deadline check!
            schema = build_decision_schema(sid, norm_action_ids)
            attempt_ctx: dict[str, Any] = {
                "kind": "control",
                "request_id": request_id,
                "attempt_id": first_aid,
                "sid": sid,
                "meta": meta,
                "log_path": log_path,
                "confine_root": confine_root,
            }
            self._append_usage_event(
                {
                    "kind": "control", "request_id": request_id, "attempt_id": attempt_ctx["attempt_id"], "sid": sid,
                    "provider": self.provider, "model": self.model, "api_mode": self.api_mode,
                    "sent": None, "ok": False, "provider_settled": False, "status": "http_attempt_preparing", **meta,
                },
                log_path=log_path,
                confine_root=confine_root,
            )
            t0_m = self._clock()
            if t0_m >= deadline_mono:
                self._append_usage_event(
                    {
                        "kind": "control", "request_id": request_id, "attempt_id": attempt_ctx["attempt_id"], "sid": sid,
                        "provider": self.provider, "model": self.model, "sent": False, "ok": False,
                        "deadline_exceeded": True, "provider_settled": False, "status": "aborted_before_send", **meta,
                    },
                    log_path=log_path,
                    confine_root=confine_root,
                )
                return DecisionResult(
                    ok=False, sid=sid, request_id=request_id, error="queued_deadline_expired",
                    t_send=t_send, t_recv=time.time(), finished_mono=t0_m,
                )

            http_timeout = max(0.5, min(self.http_timeout_s, max(0.5, (deadline_mono - t0_m) + 0.5)))
            try:
                conf_val: float | None = None
                probs_val: dict[str, float] | None = None
                if self.api_mode == "decisions":
                    raw_text, p_tok, c_tok, t_tok, cached_tok, resp_err, has_usage, conf_val, probs_val = self._call_google_decisions(
                        snapshot_json=snapshot_json,
                        sid=sid,
                        action_ids=norm_action_ids,
                        timeout_s=http_timeout,
                        deadline_mono=deadline_mono,
                        attempt_ctx=attempt_ctx,
                    )
                elif self.api_mode == "openai":
                    raw_text, p_tok, c_tok, t_tok, cached_tok, resp_err, has_usage = self._call_openai_compat(
                        system_prompt=_CONTROL_SYSTEM_PROMPT,
                        user_content=snapshot_json,
                        response_schema=schema,
                        max_output_tokens=self.max_output_tokens,
                        timeout_s=http_timeout,
                        deadline_mono=deadline_mono,
                        attempt_ctx=attempt_ctx,
                    )
                else:
                    raw_text, p_tok, c_tok, t_tok, cached_tok, resp_err, has_usage = self._call_google_rest(
                        system_prompt=_CONTROL_SYSTEM_PROMPT,
                        parts=[{"text": snapshot_json}],
                        response_schema=schema,
                        max_output_tokens=self.max_output_tokens,
                        timeout_s=http_timeout,
                        deadline_mono=deadline_mono,
                        attempt_ctx=attempt_ctx,
                    )
                fin_m = self._clock()
                t_recv = time.time()
                dt = fin_m - t0_m
                late = fin_m > deadline_mono
                if resp_err:
                    ok, parsed, err = False, {}, resp_err
                else:
                    ok, parsed, err = validate_decision_payload(raw_text, expected_sid=sid, valid_action_ids=norm_action_ids)
                eff_ok = ok and (not late)
                eff_err = "deadline_exceeded" if late else err
                self.control_usage.record(
                    ok=eff_ok, timeout=late,
                    prompt_tokens=p_tok, output_tokens=c_tok, thinking_tokens=t_tok, cached_tokens=cached_tok, latency_s=dt,
                )
                self._append_usage_event(
                    {
                        "kind": "control", "request_id": request_id, "attempt_id": attempt_ctx["attempt_id"], "sid": sid,
                        "provider": self.provider, "model": self.model, "api_mode": self.api_mode,
                        "sent": True, "ok": eff_ok, "deadline_exceeded": late, "provider_settled": bool(has_usage),
                        "status": "settled", "error": eff_err,
                        "prompt_tokens": p_tok, "output_tokens": c_tok, "thinking_tokens": t_tok, "cached_tokens": cached_tok,
                        "confidence": conf_val,
                        "latency_s": round(dt, 4), **meta,
                    },
                    log_path=log_path,
                    confine_root=confine_root,
                )
                if not eff_ok:
                    return DecisionResult(
                        ok=False, sid=sid, request_id=request_id, error=eff_err,
                        t_send=t_send, t_recv=t_recv, finished_mono=fin_m, latency_s=round(dt, 4),
                        prompt_tokens=p_tok, output_tokens=c_tok, thinking_tokens=t_tok, cached_tokens=cached_tok,
                        raw_text=raw_text, confidence=conf_val, probabilities=probs_val,
                    )
                return DecisionResult(
                    ok=True, sid=parsed["sid"], request_id=request_id, choice=parsed["choice"], reason=parsed["reason"],
                    t_send=t_send, t_recv=t_recv, finished_mono=fin_m, latency_s=round(dt, 4),
                    prompt_tokens=p_tok, output_tokens=c_tok, thinking_tokens=t_tok, cached_tokens=cached_tok,
                    raw_text=raw_text, confidence=conf_val, probabilities=probs_val,
                )
            except _DeadlineAbortedBeforeSend:
                fin_m = self._clock()
                return DecisionResult(
                    ok=False, sid=sid, request_id=request_id, error="queued_deadline_expired",
                    t_send=t_send, t_recv=time.time(), finished_mono=fin_m, latency_s=round(fin_m - t0_m, 4),
                )
            except TimeoutError:
                fin_m = self._clock()
                t_recv = time.time()
                self.control_usage.record(ok=False, timeout=True, latency_s=fin_m - t0_m)
                self._append_usage_event(
                    {
                        "kind": "control", "request_id": request_id, "attempt_id": attempt_ctx["attempt_id"], "sid": sid,
                        "provider": self.provider, "model": self.model, "sent": None, "ok": False,
                        "deadline_exceeded": True, "provider_settled": False, "status": "timeout",
                        "latency_s": round(fin_m - t0_m, 4), **meta,
                    },
                    log_path=log_path,
                    confine_root=confine_root,
                )
                return DecisionResult(ok=False, sid=sid, request_id=request_id, error="http_timeout", t_send=t_send, t_recv=t_recv, finished_mono=fin_m, latency_s=round(fin_m - t0_m, 4))
            except Exception as exc:
                fin_m = self._clock()
                t_recv = time.time()
                err_s = f"{type(exc).__name__}: {str(exc)[:160]}"
                confirmed_sent, err_has_u, err_pt, err_ct, err_tt, err_cached = _extract_http_error_usage(exc)
                self.control_usage.record(
                    ok=False, prompt_tokens=err_pt, output_tokens=err_ct, thinking_tokens=err_tt, cached_tokens=err_cached, latency_s=fin_m - t0_m,
                )
                self._append_usage_event(
                    {
                        "kind": "control", "request_id": request_id, "attempt_id": attempt_ctx["attempt_id"], "sid": sid,
                        "provider": self.provider, "model": self.model,
                        "sent": True if confirmed_sent else None,
                        "ok": False, "deadline_exceeded": False,
                        "provider_settled": bool(err_has_u), "status": "http_error" if confirmed_sent else "error",
                        "prompt_tokens": err_pt, "output_tokens": err_ct, "thinking_tokens": err_tt, "cached_tokens": err_cached,
                        "error": err_s, "latency_s": round(fin_m - t0_m, 4), **meta,
                    },
                    log_path=log_path,
                    confine_root=confine_root,
                )
                return DecisionResult(ok=False, sid=sid, request_id=request_id, error=err_s, t_send=t_send, t_recv=t_recv, finished_mono=fin_m, latency_s=round(fin_m - t0_m, 4))

    def submit(
        self,
        snapshot: dict[str, Any],
        *,
        submitted_version: int,
        deadline_s: float | None = None,
        meta: dict[str, Any] | None = None,
    ) -> DecisionHandle:
        dl = float(deadline_s if deadline_s is not None else self.deadline_s)
        t_send = time.time()
        t_send_mono = self._clock()
        deadline_mono = t_send_mono + dl
        req_id = uuid.uuid4().hex[:16]
        sid = str(snapshot["sid"])
        action_ids = [str(a["id"]) for a in snapshot.get("actions", [])]
        snapshot_json = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
        bound_log_path, bound_confine_root = self._get_usage_log_binding()
        meta_copy = dict(meta or {})
        fut = self._pool.submit(
            self._execute_decision,
            snapshot_json,
            request_id=req_id,
            sid=sid,
            action_ids=action_ids,
            t_send=t_send,
            deadline_mono=deadline_mono,
            meta=meta_copy,
            log_path=bound_log_path,
            confine_root=bound_confine_root,
        )
        return DecisionHandle(
            request_id=req_id,
            sid=sid,
            submitted_version=int(submitted_version),
            action_ids=action_ids,
            t_send=t_send,
            t_send_mono=t_send_mono,
            deadline_s=dl,
            deadline_mono=deadline_mono,
            future=fut,
            meta=meta_copy,
            usage_log_path=bound_log_path,
            usage_log_confine_root=bound_confine_root,
        )

    def _finalize_timeout(self, handle: DecisionHandle) -> DecisionResult:
        """Lock-serialized terminal timeout (does NOT falsely claim `sent=True` for semaphore-queued tasks!)."""
        with handle._lock:
            if handle._terminal_result is not None:
                return handle._terminal_result
            now_m = self._clock()
            cancelled = handle.future.cancel()
            to_res = DecisionResult(
                ok=False, sid=handle.sid, request_id=handle.request_id, error="deadline_exceeded",
                t_send=handle.t_send, t_recv=time.time(), finished_mono=now_m,
                latency_s=round(now_m - handle.t_send_mono, 4),
            )
            handle._terminal_result = to_res
            self._append_usage_event(
                {
                    "kind": "control",
                    "event_type": "logical_timeout",
                    "request_id": handle.request_id,
                    "sid": handle.sid,
                    "provider": self.provider,
                    "model": self.model,
                    "cancelled_before_worker": bool(cancelled),
                    "sent": False if cancelled else None,
                    "ok": False,
                    "deadline_exceeded": True,
                    "provider_settled": False,
                    "status": "queued_deadline_expired" if cancelled else "poll_timeout",
                    **handle.meta,
                },
                log_path=handle.usage_log_path,
                confine_root=handle.usage_log_confine_root,
            )
            return handle._terminal_result

    def _finalize_completed(self, handle: DecisionHandle, res: DecisionResult) -> DecisionResult:
        if res.finished_mono > handle.deadline_mono:
            res = DecisionResult(
                ok=False, sid=handle.sid, request_id=handle.request_id, error="deadline_exceeded",
                t_send=handle.t_send, t_recv=res.t_recv, finished_mono=res.finished_mono,
                latency_s=res.latency_s, prompt_tokens=res.prompt_tokens, output_tokens=res.output_tokens,
                thinking_tokens=res.thinking_tokens, cached_tokens=res.cached_tokens,
            )
        with handle._lock:
            if handle._terminal_result is None:
                handle._terminal_result = res
            return handle._terminal_result

    def poll(self, handle: DecisionHandle, *, wait_s: float = 0.0) -> DecisionResult | None:
        with handle._lock:
            if handle._terminal_result is not None:
                return handle._terminal_result

        if handle.future.done():
            try:
                res = handle.future.result()
            except CancelledError:
                return self._finalize_timeout(handle)
            return self._finalize_completed(handle, res)

        remaining = max(0.0, handle.deadline_mono - self._clock())
        effective_wait = min(max(0.0, float(wait_s)), remaining)
        if effective_wait > 0.0:
            try:
                res = handle.future.result(timeout=effective_wait)
                return self._finalize_completed(handle, res)
            except CancelledError:
                return self._finalize_timeout(handle)
            except FutureTimeout:
                pass

        if self._clock() >= handle.deadline_mono:
            return self._finalize_timeout(handle)
        return None

    def decide_sync(
        self,
        snapshot: dict[str, Any],
        *,
        deadline_s: float | None = None,
        meta: dict[str, Any] | None = None,
    ) -> DecisionResult:
        dl = float(deadline_s if deadline_s is not None else self.deadline_s)
        handle = self.submit(snapshot, submitted_version=0, deadline_s=dl, meta=meta)
        res = self.poll(handle, wait_s=dl)
        if res is None:
            return self._finalize_timeout(handle)
        return res

    # ------------------------------------------------------------------
    # Shared Offline Vision Chart-Reading Cache Helper (Single-Read SHA Verified)
    # ------------------------------------------------------------------

    def read_chart_image(
        self,
        image_path: Path,
        *,
        expected_sha256: str | None = None,
        max_output_tokens: int = 256,
    ) -> dict[str, Any]:
        """Read image ONCE, verify SHA-256 on exact sent bytes, and bill once per attempt."""
        if not self.api_key:
            return {"ok": False, "reading": "", "interval": None, "notes": self._key_error or "missing_api_key"}
        if self.vision_model.lower().startswith("gemini-decision"):
            return {
                "ok": False,
                "reading": "",
                "interval": None,
                "notes": f"vision_model_cannot_be_decision_model:{self.vision_model}",
            }
        raw_bytes = image_path.read_bytes()
        actual_sha = hashlib.sha256(raw_bytes).hexdigest()
        if expected_sha256 and actual_sha != expected_sha256:
            raise PermissionError(
                f"Vision image TOCTOU SHA-256 mismatch for {image_path}: expected={expected_sha256}, actual={actual_sha}"
            )
        mime = mimetypes.guess_type(str(image_path))[0] or "image/png"
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        prompt = (
            "Extract all quantitative chart/table readings from this image accurately.\n"
            "Return JSON with keys: `reading` (concise structured values with axes/units/years), "
            "`interval` (null if exact labels visible, else [low, high] numeric bounds), "
            "`notes` (units, footnotes, or unreadable warnings). Never invent values."
        )
        schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["reading", "interval", "notes"],
            "properties": {
                "reading": {"type": "string"},
                "interval": {
                    "anyOf": [
                        {"type": "array", "items": {"type": "number"}},
                        {"type": "null"},
                    ]
                },
                "notes": {"type": "string"},
            },
        }
        req_id = uuid.uuid4().hex[:16]
        bound_log_path, bound_confine_root = self._get_usage_log_binding()
        t0 = self._clock()
        with self._sem:
            v_ctx: dict[str, Any] = {
                "kind": "vision",
                "request_id": req_id,
                "attempt_id": req_id,
                "sid": "",
                "meta": {},
                "log_path": bound_log_path,
                "confine_root": bound_confine_root,
            }
            self._append_usage_event(
                {
                    "kind": "vision", "request_id": req_id, "attempt_id": v_ctx["attempt_id"], "provider": self.provider,
                    "model": self.vision_model, "sent": None, "ok": False, "provider_settled": False,
                    "status": "http_attempt_preparing",
                },
                log_path=bound_log_path,
                confine_root=bound_confine_root,
            )
            try:
                if self.api_mode == "openai":
                    user_content = [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    ]
                    text, p_tok, c_tok, t_tok, cached_tok, resp_err, has_usage = self._call_openai_compat(
                        system_prompt="You are a precise financial chart and document table reader.",
                        user_content=user_content,
                        response_schema=schema,
                        max_output_tokens=max_output_tokens,
                        timeout_s=30.0,
                        attempt_ctx=v_ctx,
                        model_override=self.vision_model,
                    )
                else:
                    parts = [{"text": prompt}, {"inlineData": {"mimeType": mime, "data": b64}}]
                    text, p_tok, c_tok, t_tok, cached_tok, resp_err, has_usage = self._call_google_rest(
                        system_prompt="You are a precise financial chart and document table reader.",
                        parts=parts,
                        response_schema=schema,
                        max_output_tokens=max_output_tokens,
                        timeout_s=30.0,
                        model_override=self.vision_model,
                    )
                dt = self._clock() - t0
                parsed = None
                parse_ok = False
                if not resp_err:
                    try:
                        parsed = json.loads(text)
                        parse_ok = (
                            isinstance(parsed, dict)
                            and set(parsed.keys()) == {"reading", "interval", "notes"}
                            and isinstance(parsed.get("reading"), str)
                            and isinstance(parsed.get("notes"), str)
                            and (
                                parsed.get("interval") is None
                                or (
                                    isinstance(parsed.get("interval"), list)
                                    and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in parsed["interval"])
                                )
                            )
                        )
                    except Exception:
                        parsed = None
                        parse_ok = False

                self.vision_usage.record(
                    ok=parse_ok, prompt_tokens=p_tok, output_tokens=c_tok, thinking_tokens=t_tok, cached_tokens=cached_tok, latency_s=dt,
                )
                self._append_usage_event(
                    {
                        "kind": "vision", "request_id": req_id, "attempt_id": v_ctx["attempt_id"], "provider": self.provider,
                        "model": self.vision_model, "sent": True, "ok": parse_ok, "provider_settled": bool(has_usage),
                        "status": "settled", "error": resp_err, "prompt_tokens": p_tok, "output_tokens": c_tok,
                        "thinking_tokens": t_tok, "cached_tokens": cached_tok, "latency_s": round(dt, 4),
                    },
                    log_path=bound_log_path,
                    confine_root=bound_confine_root,
                )
                if parse_ok and isinstance(parsed, dict):
                    return {
                        "ok": True,
                        "reading": str(parsed.get("reading", "")),
                        "interval": parsed.get("interval"),
                        "notes": str(parsed.get("notes", "")),
                        "image_sha256": actual_sha,
                    }
                return {"ok": False, "reading": "", "interval": None, "notes": resp_err or f"invalid_vision_json:{text[:120]}", "image_sha256": actual_sha}
            except Exception as exc:
                dt = self._clock() - t0
                confirmed_sent, err_has_u, err_pt, err_ct, err_tt, err_cached = _extract_http_error_usage(exc)
                self.vision_usage.record(
                    ok=False, prompt_tokens=err_pt, output_tokens=err_ct, thinking_tokens=err_tt, cached_tokens=err_cached, latency_s=dt,
                )
                self._append_usage_event(
                    {
                        "kind": "vision", "request_id": req_id, "attempt_id": v_ctx["attempt_id"], "provider": self.provider,
                        "model": self.vision_model, "sent": True if confirmed_sent else None, "ok": False,
                        "provider_settled": bool(err_has_u), "status": "http_error" if confirmed_sent else "error",
                        "prompt_tokens": err_pt, "output_tokens": err_ct, "thinking_tokens": err_tt, "cached_tokens": err_cached,
                        "error": f"{type(exc).__name__}: {str(exc)[:120]}",
                    },
                    log_path=bound_log_path,
                    confine_root=bound_confine_root,
                )
                return {"ok": False, "reading": "", "interval": None, "notes": f"{type(exc).__name__}: {exc}", "image_sha256": actual_sha}

    def control_usage_summary(self) -> dict[str, Any]:
        lp = self._get_usage_log_path()
        if lp is not None and lp.is_file():
            return summarize_persistent_usage_log(lp, kind="control")
        return self.control_usage.summary()

    def vision_usage_summary(self) -> dict[str, Any]:
        lp = self._get_usage_log_path()
        if lp is not None and lp.is_file():
            return summarize_persistent_usage_log(lp, kind="vision")
        return self.vision_usage.summary()
