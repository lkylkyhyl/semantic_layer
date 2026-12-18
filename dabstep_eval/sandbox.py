"""Isolated Python, DuckDB SQL, and File access tools for DABstep agents.

Isolation & Threat-Model Guarantees (2026-12-03 r7):
1. DuckDB SQL (`run_sql`): connects `read_only=True` inside exception handling
   with atomic engine config
   `{"threads": 2, "enable_external_access": False, "lock_configuration": True}`
   so concurrent threads safely share the locked read-only `DatabaseInstance`
   without `SET lock_configuration` races, while hard-blocking external
   filesystem / HTTP / `ATTACH` reads and preventing `SET` unlock via
   multi-statement SQL. Connection setup failures return structured `SQL_ERROR:`
   without stripping security config.
2. Python (`run_python`):
   - Materializes a per-call isolated temporary directory (`tmp_dir`) containing
     read-only (`0o444`) copies of `./data/*` and `dabstep.duckdb` (zero live
     links to host context files, zero concurrent cleanup races on shared files).
   - Sanitizes child environment variables to expose only isolated temp paths.
   - Launches user code through a closure-encapsulated policy bootstrap that:
     (a) locks `duckdb.default_connection` AND wraps `duckdb.connect` / `_duckdb.connect`
         with idempotent, mutex-guarded typed `current_setting(...)` verification
         (`enable_external_access is False`, `lock_configuration is True`, every
         entry in `allowed_directories` and `allowed_paths` confined to `tmp_dir`),
         explicit `close()` on lock failure, and host DB path rejection;
     (b) installs a `sys.addaudithook` blocking reads/writes outside `{tmp_dir,
         python_runtime_dirs}` (explicitly blocking host workspace paths such as
         `tasks/stratified_100.jsonl`), writes/chmod/truncate/utime to read-only
         `./data` and `dabstep.duckdb` (including NTFS ADS prefixes), `os.chdir`
         outside `tmp_dir`, hardlink/symlink aliasing (`os.link`, `os.symlink`),
         and `subprocess.Popen`/`os.system`/`os.spawn`/`os.posix_spawn`/`os.exec`/
         `os.fork`/`os.forkpty`/`os.startfile`/`socket.connect`/`socket.bind`
         (while allowing `numpy`/`pandas`/`duckdb` imports);
     (c) keeps ALL policy state, builtins, and C-level path canonicalization
         primitives (`os.fspath`, `nt._getfullpathname`, `nt._getfinalpathname`,
         or POSIX `posix.getcwd`/`lstat`/`readlink`) inside closure cells with
         ZERO `LOAD_GLOBAL` ops and ZERO calls into mutable Python stdlib
         modules (`os.path`, `ntpath`, `posixpath`, `os.fsdecode`), so ordinary
         `__globals__` or `os.path.*` monkeypatching cannot tamper with policy
         checks or retrieve `_orig_dk_connect`.
   - Honest threat-model boundary: on native Windows without OS containers, this
     provides strong accidental-leakage and ordinary data-analysis isolation for
     LLM agents (blocking ordinary Python `open`/`os.*` AND DuckDB
     `read_csv`/`read_text`/`ATTACH`/`connect` access to host gold files or
     shared data). It is NOT an OS-kernel sandbox against adversarial code
     performing Python closure-cell introspection, `ctypes`/native C escapes,
     or OS-level `dir_fd`/TOCTOU races. For adversarial untrusted code, execute
     inside a Linux/Docker container mounting only `context/` read-only.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import duckdb

DATA_ROOT = Path(__file__).resolve().parents[1] / "data" / "dabstep"
CONTEXT_DIR = DATA_ROOT / "context"
DUCKDB_PATH = DATA_ROOT / "dabstep.duckdb"

MAX_OUTPUT_CHARS = 26000
DEFAULT_TIMEOUT_S = 45

# Atomic engine-level configuration passed to duckdb.connect() in run_sql().
# Passing lock options at connection-init time avoids cross-thread
# InvalidInputException races when multiple worker threads share a read-only
# DatabaseInstance for the same dabstep.duckdb path.
_RUN_SQL_DUCKDB_CONFIG: dict[str, Any] = {
    "threads": 2,
    "enable_external_access": False,
    "lock_configuration": True,
}

_AUDIT_BOOTSTRAP = r'''
def _install_sandbox_policy():
    import os as _os
    import pathlib as _pathlib
    import sys as _sys
    import threading as _threading

    # Capture ALL builtins and C-level OS primitives into closure cells so policy
    # functions emit ZERO LOAD_GLOBAL instructions and call ZERO Python stdlib
    # helpers (completely immune to __globals__ and os.path / ntpath / os.fsdecode
    # monkeypatching).
    _type = type
    _isinstance = isinstance
    _int = int
    _str = str
    _bytes = bytes
    _any = any
    _list = list
    _dict = dict
    _len = len
    _Exception = Exception
    _PermissionError = PermissionError
    _fspath = _os.fspath
    _str_getitem = _str.__getitem__
    _bytes_getitem = _bytes.__getitem__
    _bytes_decode = _bytes.decode
    _SLICE_ALL = slice(None)
    _FS_ENC = _str(_sys.getfilesystemencoding() or "utf-8")
    _FS_ERR = "surrogateescape"
    _sep = _str(_os.sep)
    _IS_NT = _os.name == "nt"
    _O_WRITE_MASK = _os.O_WRONLY | _os.O_RDWR | _os.O_CREAT | _os.O_TRUNC | _os.O_APPEND

    def _decode_path(raw_path):
        if _type(raw_path) is _str:
            s = raw_path
        elif _isinstance(raw_path, _str):
            s = _str_getitem(raw_path, _SLICE_ALL)
        elif _type(raw_path) is _bytes:
            try:
                s = _bytes_decode(raw_path, _FS_ENC, _FS_ERR)
            except _Exception:
                return None
        elif _isinstance(raw_path, _bytes):
            try:
                s = _bytes_decode(_bytes_getitem(raw_path, _SLICE_ALL), _FS_ENC, _FS_ERR)
            except _Exception:
                return None
        else:
            try:
                p = _fspath(raw_path)
            except _Exception:
                return None
            if _type(p) is _str:
                s = p
            elif _isinstance(p, _str):
                s = _str_getitem(p, _SLICE_ALL)
            elif _type(p) is _bytes:
                try:
                    s = _bytes_decode(p, _FS_ENC, _FS_ERR)
                except _Exception:
                    return None
            elif _isinstance(p, _bytes):
                try:
                    s = _bytes_decode(_bytes_getitem(p, _SLICE_ALL), _FS_ENC, _FS_ERR)
                except _Exception:
                    return None
            else:
                return None
        return s if s else None

    if _IS_NT:
        import nt as _nt
        _nt_getfullpathname = _nt._getfullpathname
        _nt_getfinalpathname = _nt._getfinalpathname

        def _strip_win_prefix(p):
            if p.startswith("\\\\?\\UNC\\") or p.startswith("\\\\?\\unc\\"):
                return "\\\\" + p[8:]
            if p.startswith("\\\\?\\") or p.startswith("\\\\.\\"):
                return p[4:]
            return p

        def _canon_path(s):
            try:
                full = _nt_getfullpathname(s)
            except _Exception:
                return None
            try:
                fin = _strip_win_prefix(_nt_getfinalpathname(full)).replace("/", "\\")
                return (fin.rstrip("\\") if _len(fin) > 3 else fin).lower()
            except _Exception:
                pass
            cur = _strip_win_prefix(full).replace("/", "\\")
            is_unc = cur.startswith("\\\\")
            body = cur[2:] if is_unc else cur
            parts = []
            for seg in body.split("\\"):
                if not seg or seg == ".":
                    continue
                if seg == "..":
                    min_keep = 2 if is_unc else (1 if parts and parts[0].endswith(":") else 0)
                    if _len(parts) > min_keep:
                        parts.pop()
                    continue
                parts.append(seg)
            tail = []
            resolved = None
            while parts:
                if not is_unc and _len(parts) == 1 and parts[0].endswith(":"):
                    cand = parts[0] + "\\"
                else:
                    cand = ("\\\\" if is_unc else "") + "\\".join(parts)
                try:
                    resolved = _strip_win_prefix(_nt_getfinalpathname(cand))
                    break
                except _Exception:
                    tail.append(parts.pop())
            if resolved is not None:
                tail.reverse()
                base = resolved.replace("/", "\\").rstrip("\\")
                out = base + ("\\" + "\\".join(tail) if tail else "")
            else:
                tail.reverse()
                out = ("\\\\" if is_unc else "") + "\\".join(tail)
            out = out.replace("/", "\\")
            if _len(out) > 3:
                out = out.rstrip("\\")
            return out.lower() if out else None
    else:
        import posix as _posix
        _posix_getcwd = _posix.getcwd
        _posix_lstat = _posix.lstat
        _posix_readlink = _posix.readlink
        _S_IFMT = 0o170000
        _S_IFLNK = 0o120000

        def _canon_path(s):
            try:
                cur = s if s.startswith("/") else (_posix_getcwd().rstrip("/") + "/" + s)
            except _Exception:
                return None
            seen = 0
            while seen < 40:
                parts = []
                restarted = False
                segs = cur.split("/")
                idx = 0
                n_segs = _len(segs)
                while idx < n_segs:
                    seg = segs[idx]
                    idx += 1
                    if not seg or seg == ".":
                        continue
                    if seg == "..":
                        if parts:
                            parts.pop()
                        continue
                    parts.append(seg)
                    cand = "/" + "/".join(parts)
                    try:
                        st = _posix_lstat(cand)
                    except _Exception:
                        continue
                    if (st.st_mode & _S_IFMT) == _S_IFLNK:
                        try:
                            target = _posix_readlink(cand)
                        except _Exception:
                            return None
                        rest = segs[idx:]
                        if target.startswith("/"):
                            cur = target + ("/" + "/".join(rest) if rest else "")
                        else:
                            parent = "/" + "/".join(parts[:-1])
                            cur = parent.rstrip("/") + "/" + target + ("/" + "/".join(rest) if rest else "")
                        seen += 1
                        restarted = True
                        break
                if not restarted:
                    return "/" + "/".join(parts)
            return None

    def _under(path_norm, root_norm):
        if path_norm == root_norm:
            return True
        if root_norm.endswith(_sep):
            return path_norm.startswith(root_norm)
        return path_norm.startswith(root_norm + _sep)

    def _resolve_target(raw_path):
        s = _decode_path(raw_path)
        if s is None:
            return None
        return _canon_path(s)

    _TMP_ROOT = _resolve_target(_os.environ["_DABSTEP_ISO_ROOT"])
    _RO_DATA = _resolve_target(_os.environ["DABSTEP_CONTEXT_DIR"])
    _RO_DB = _resolve_target(_os.environ["DABSTEP_DUCKDB_PATH"])
    if not _TMP_ROOT or not _RO_DATA or not _RO_DB:
        raise _PermissionError("Sandbox failed to resolve isolated workspace roots")
    _RO_DB_ADS_PREFIX = _RO_DB + ":"
    _HOST_BLOCKED = tuple(
        rn
        for p in _os.environ.get("_DABSTEP_BLOCKED_ROOTS", "").split(_os.pathsep)
        if p
        for rn in (_resolve_target(p),)
        if rn
    )
    _runtime_list = []
    for _rp in (_sys.prefix, _sys.base_prefix, _sys.exec_prefix, getattr(_sys, "base_exec_prefix", "")):
        if _rp:
            _rn = _resolve_target(_rp)
            if _rn:
                _runtime_list.append(_rn)
    for _sp in _sys.path:
        if _sp and _os.path.isdir(_sp):
            _norm_sp = _resolve_target(_sp)
            if _norm_sp and not _any(_under(_norm_sp, b) for b in _HOST_BLOCKED):
                _runtime_list.append(_norm_sp)
    _RUNTIME_ALLOWED = tuple(dict.fromkeys(_runtime_list))

    _RESTRICTED_EVENTS = frozenset((
        "subprocess.Popen",
        "os.system",
        "os.spawn",
        "os.posix_spawn",
        "os.exec",
        "os.fork",
        "os.forkpty",
        "os.startfile",
        "socket.connect",
        "socket.bind",
        "os.link",
        "os.symlink",
    ))
    _FS_MUTATION_EVENTS = frozenset((
        "os.chmod",
        "os.remove",
        "os.unlink",
        "os.rmdir",
        "os.mkdir",
        "os.rename",
        "os.replace",
        "os.truncate",
        "os.utime",
        "os.listdir",
        "os.scandir",
    ))
    _DIR_INSPECT_EVENTS = frozenset(("os.listdir", "os.scandir"))
    _TWO_PATH_EVENTS = frozenset(("os.rename", "os.replace"))
    _FD_MUTATION_EVENTS = frozenset(("os.chmod", "os.truncate", "os.utime"))
    _WRITE_MODES = ("w", "a", "x", "+")

    def _audit_hook(event, args):
        if event in _RESTRICTED_EVENTS:
            raise _PermissionError(f"Sandbox blocked restricted operation: {event}")
        if event == "os.chdir":
            norm = _resolve_target(args[0]) if args else None
            if norm is None or not _under(norm, _TMP_ROOT):
                raise _PermissionError(f"Sandbox blocked chdir outside isolated workspace: {args[0] if args else ''}")
            return
        if event == "open":
            path_arg, mode_arg, flags_arg = args[0], args[1], args[2]
            if _type(path_arg) is _int:
                return
            norm = _resolve_target(path_arg)
            if norm is None:
                raise _PermissionError(f"Sandbox blocked unresolvable open target: {path_arg}")
            is_write = False
            if _isinstance(mode_arg, _str) and _any(ch in mode_arg for ch in _WRITE_MODES):
                is_write = True
            if _isinstance(flags_arg, _int) and (flags_arg & _O_WRITE_MASK):
                is_write = True
            if is_write:
                if (
                    not _under(norm, _TMP_ROOT)
                    or _under(norm, _RO_DATA)
                    or norm == _RO_DB
                    or norm.startswith(_RO_DB_ADS_PREFIX)
                ):
                    raise _PermissionError(f"Sandbox blocked write outside writable temp root: {path_arg}")
                return
            # Read check: allow isolated temp root or Python runtime/site-packages, NEVER host workspace/blocked roots
            if _under(norm, _TMP_ROOT):
                return
            if _any(_under(norm, b) for b in _HOST_BLOCKED):
                raise _PermissionError(f"Sandbox blocked host workspace read: {path_arg}")
            if _any(_under(norm, rt) for rt in _RUNTIME_ALLOWED):
                return
            raise _PermissionError(f"Sandbox blocked read outside isolated workspace: {path_arg}")
        if event in _FS_MUTATION_EVENTS:
            if event in _DIR_INSPECT_EVENTS:
                target_arg = args[0] if args else None
                if _type(target_arg) is _int:
                    return
                norm = _resolve_target("." if target_arg is None else target_arg)
                if norm is None:
                    raise _PermissionError(f"Sandbox blocked unresolvable directory inspection: {target_arg}")
                if _under(norm, _TMP_ROOT) or (
                    _any(_under(norm, rt) for rt in _RUNTIME_ALLOWED)
                    and not _any(_under(norm, b) for b in _HOST_BLOCKED)
                ):
                    return
                raise _PermissionError(f"Sandbox blocked directory inspection outside isolated workspace: {target_arg}")
            check_args = args[:2] if event in _TWO_PATH_EVENTS else args[:1]
            for a in check_args:
                if event in _FD_MUTATION_EVENTS and _type(a) is _int:
                    continue
                norm = _resolve_target(a)
                if (
                    norm is None
                    or not _under(norm, _TMP_ROOT)
                    or _under(norm, _RO_DATA)
                    or norm == _RO_DB
                    or norm.startswith(_RO_DB_ADS_PREFIX)
                ):
                    raise _PermissionError(f"Sandbox blocked filesystem mutation ({event}): {a}")

    _script_path = _os.environ.pop("_DABSTEP_SCRIPT_PATH")
    _code_src = _pathlib.Path(_script_path).read_text(encoding="utf-8")
    _os.environ.pop("_DABSTEP_ISO_ROOT", None)
    _os.environ.pop("_DABSTEP_BLOCKED_ROOTS", None)

    # Lock DuckDB engine connections (both default_connection and duckdb.connect / _duckdb.connect)
    # BEFORE executing user code so ordinary DuckDB calls cannot read host files outside _TMP_ROOT.
    try:
        import duckdb as _dk
        _ISO_POSIX = _pathlib.Path(_TMP_ROOT).as_posix().replace("'", "''")
        _LOCK_SQL = (
            f"SET allowed_directories = ['{_ISO_POSIX}']",
            "SET enable_external_access = false",
            "SET lock_configuration = true",
        )
        _FORBIDDEN_CFG = frozenset(("enable_external_access", "allowed_directories", "allowed_paths", "lock_configuration"))
        _MEM_NAMES = frozenset(("", ":memory:"))
        _DK_LOCK = _threading.Lock()

        def _is_con_locked_to_iso(_con):
            _row = _con.execute(
                "SELECT current_setting('enable_external_access'), "
                "current_setting('lock_configuration'), "
                "current_setting('allowed_directories'), "
                "current_setting('allowed_paths')"
            ).fetchone()
            if _row is None or _len(_row) != 4:
                return False
            _ext_acc, _locked, _dirs, _paths = _row
            if _ext_acc is not False:
                return False
            if _locked is not True:
                return False
            if not _isinstance(_dirs, _list) or not _dirs:
                return False
            for _d in _dirs:
                _norm = _resolve_target(_d)
                if _norm is None or not _under(_norm, _TMP_ROOT):
                    return False
            if not _isinstance(_paths, _list):
                return False
            for _p in _paths:
                _norm_p = _resolve_target(_p)
                if _norm_p is None or not _under(_norm_p, _TMP_ROOT):
                    return False
            return True

        def _lock_duckdb_con(_con):
            with _DK_LOCK:
                if _is_con_locked_to_iso(_con):
                    return _con
                for _stmt in _LOCK_SQL:
                    _con.execute(_stmt)
                if not _is_con_locked_to_iso(_con):
                    raise _PermissionError("Sandbox failed to verify locked DuckDB configuration")
                return _con

        # Lock DuckDB's module-level default connection (used by duckdb.sql / query / execute / read_csv / read_json)
        _def_con = _dk.default_connection() if callable(getattr(_dk, "default_connection", None)) else _dk.default_connection
        _lock_duckdb_con(_def_con)

        _orig_dk_connect = _dk.connect

        def _sandboxed_dk_connect(database=":memory:", read_only=False, config=None):
            if database is None or (_type(database) is _str and database == ""):
                _db_str = ":memory:"
            else:
                _db_str = _decode_path(database)
                if _db_str is None:
                    raise _PermissionError(f"Sandbox blocked invalid DuckDB database path: {database}")
            if _db_str not in _MEM_NAMES:
                _norm_db = _canon_path(_db_str)
                if _norm_db is None or not _under(_norm_db, _TMP_ROOT):
                    raise _PermissionError(f"Sandbox blocked DuckDB database outside isolated workspace: {database}")
                if _norm_db == _RO_DB or _norm_db.startswith(_RO_DB_ADS_PREFIX) or _under(_norm_db, _RO_DATA):
                    read_only = True
            _clean_cfg = None
            if _isinstance(config, _dict):
                _clean_cfg = {}
                for _ck, _cv in config.items():
                    _ks = _ck if _type(_ck) is _str else (_str_getitem(_ck, _SLICE_ALL) if _isinstance(_ck, _str) else _str(_ck))
                    if _ks.lower() not in _FORBIDDEN_CFG:
                        _clean_cfg[_ks] = _cv
            _con = (
                _orig_dk_connect(_db_str, read_only=read_only, config=_clean_cfg)
                if _clean_cfg is not None
                else _orig_dk_connect(_db_str, read_only=read_only)
            )
            try:
                return _lock_duckdb_con(_con)
            except _Exception:
                try:
                    _con.close()
                except _Exception:
                    pass
                raise

        _dk.connect = _sandboxed_dk_connect
        if hasattr(_dk, "set_default_connection"):
            def _blocked_set_default(*_a, **_kw):
                raise _PermissionError("Sandbox blocked replacing locked DuckDB default connection")
            _dk.set_default_connection = _blocked_set_default
        try:
            import _duckdb as _dk_c
            _dk_c.connect = _sandboxed_dk_connect
            if hasattr(_dk_c, "set_default_connection"):
                _dk_c.set_default_connection = _blocked_set_default
        except _Exception:
            pass
    except ImportError:
        pass

    _sys.addaudithook(_audit_hook)
    return _code_src, _script_path


_CODE_SRC, _SCRIPT_PATH = _install_sandbox_policy()
del _install_sandbox_policy
_NS = {"__name__": "__main__", "__file__": _SCRIPT_PATH}
exec(compile(_CODE_SRC, _SCRIPT_PATH, "exec"), _NS)
'''


def _truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2 - 40
    return text[:half] + f"\n... [truncated {len(text) - limit} chars] ...\n" + text[-half:]


def _force_remove_tree(path: Path) -> None:
    def _on_err(func: Any, fpath: str, _exc: Any) -> None:
        try:
            os.chmod(fpath, stat.S_IWRITE | stat.S_IREAD)
            func(fpath)
        except Exception:
            pass

    if path.exists():
        shutil.rmtree(path, onerror=_on_err)


class DABstepWorkspace:
    """Provides isolated file, external-access-locked DuckDB SQL, and sandboxed Python execution."""

    def __init__(self, context_dir: Path = CONTEXT_DIR, duckdb_path: Path = DUCKDB_PATH) -> None:
        self.context_dir = context_dir.resolve()
        self.duckdb_path = duckdb_path.resolve()
        self._project_root = Path(__file__).resolve().parents[1].resolve()

    def list_files(self) -> list[dict[str, Any]]:
        out = []
        for p in sorted(self.context_dir.iterdir()):
            if p.is_file():
                out.append({"name": p.name, "size_bytes": p.stat().st_size})
        return out

    def read_file(self, filename: str, start_line: int = 1, end_line: int = 200) -> str:
        name = Path(filename).name
        target = (self.context_dir / name).resolve()
        if not target.is_file() or target.parent != self.context_dir:
            return f"ERROR: File not found: {filename}. Available: {[f['name'] for f in self.list_files()]}"
        start_line = max(1, int(start_line))
        end_line = max(start_line, min(start_line + 300, int(end_line)))
        lines = []
        total = 0
        with open(target, encoding="utf-8", errors="replace") as fh:
            for idx, line in enumerate(fh, 1):
                total = idx
                if start_line <= idx <= end_line:
                    lines.append(f"{idx}: {line.rstrip()}")
        header = f"[{name} lines {start_line}-{min(end_line, total)} of {total}]\n"
        return _truncate(header + "\n".join(lines))

    def run_sql(self, sql: str, max_rows: int = 100) -> str:
        sql_clean = (sql or "").strip()
        if not sql_clean:
            return "ERROR: Empty SQL query."
        con = None
        try:
            con = duckdb.connect(
                str(self.duckdb_path),
                read_only=True,
                config=_RUN_SQL_DUCKDB_CONFIG,
            )
            cur = con.execute(sql_clean)
            if cur.description is None:
                return "OK (no rows returned)."
            cols = [d[0] for d in cur.description]
            rows = cur.fetchmany(max_rows + 1)
            truncated = len(rows) > max_rows
            if truncated:
                rows = rows[:max_rows]
            lines = [" | ".join(cols), "-" * min(80, len(" | ".join(cols)))]
            for r in rows:
                lines.append(" | ".join(str(v) for v in r))
            if truncated:
                lines.append(f"... (showing first {max_rows} rows; use LIMIT or aggregation)")
            return _truncate("\n".join(lines))
        except Exception as exc:
            return f"SQL_ERROR: {type(exc).__name__}: {exc}"
        finally:
            if con is not None:
                con.close()

    def run_python(self, code: str, timeout_s: int = DEFAULT_TIMEOUT_S) -> dict[str, Any]:
        """Run self-contained Python code in an isolated temp dir with audit-hook filesystem/process guard."""
        code_clean = (code or "").strip()
        if code_clean.startswith("```"):
            lines = code_clean.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            code_clean = "\n".join(lines)

        tmp_dir = Path(tempfile.mkdtemp(prefix="dabstep_py_iso_"))
        try:
            iso_data = tmp_dir / "data"
            iso_data.mkdir(parents=True, exist_ok=True)
            for src in sorted(self.context_dir.iterdir()):
                if src.is_file():
                    dst = iso_data / src.name
                    shutil.copy2(src, dst)
                    try:
                        os.chmod(dst, stat.S_IREAD)
                    except OSError:
                        pass

            iso_db = tmp_dir / "dabstep.duckdb"
            if self.duckdb_path.is_file():
                shutil.copy2(self.duckdb_path, iso_db)
                try:
                    os.chmod(iso_db, stat.S_IREAD)
                except OSError:
                    pass

            script_path = tmp_dir / "run_task.py"
            script_path.write_text(code_clean, encoding="utf-8")
            bootstrap_path = tmp_dir / "_sandbox_bootstrap.py"
            bootstrap_path.write_text(_AUDIT_BOOTSTRAP, encoding="utf-8")

            keep_keys = (
                "PATH",
                "PATHEXT",
                "SYSTEMROOT",
                "WINDIR",
                "COMSPEC",
                "CONDA_PREFIX",
                "VIRTUAL_ENV",
                "LD_LIBRARY_PATH",
            )
            env = {k: os.environ[k] for k in keep_keys if k in os.environ}
            env["TEMP"] = str(tmp_dir)
            env["TMP"] = str(tmp_dir)
            env["PYTHONIOENCODING"] = "utf-8"
            env["DABSTEP_CONTEXT_DIR"] = str(iso_data)
            env["DABSTEP_DUCKDB_PATH"] = str(iso_db)
            env["_DABSTEP_ISO_ROOT"] = str(tmp_dir)
            env["_DABSTEP_SCRIPT_PATH"] = str(script_path)
            blocked = {str(self._project_root), str(self.context_dir.parent), str(self.context_dir)}
            env["_DABSTEP_BLOCKED_ROOTS"] = os.pathsep.join(sorted(blocked))

            proc = subprocess.run(
                [sys.executable, "-I", str(bootstrap_path)],
                cwd=str(tmp_dir),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
            )
            return {
                "returncode": proc.returncode,
                "stdout": _truncate(proc.stdout or ""),
                "stderr": _truncate(proc.stderr or ""),
            }
        except subprocess.TimeoutExpired:
            return {
                "returncode": -1,
                "stdout": "",
                "stderr": f"TIMEOUT after {timeout_s}s",
            }
        finally:
            _force_remove_tree(tmp_dir)
