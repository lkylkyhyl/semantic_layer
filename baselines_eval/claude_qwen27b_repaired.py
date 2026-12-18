#!/usr/bin/env python3
"""Landlock-sandboxed Claude Code CLI wrapper for the enhanced `c_repaired_27b` arm.

Identical kernel Landlock isolation and identical free 4-port Qwen3.8-27B LB (127.0.0.1:18188)
as official `claude-qwen27b`. Does NOT increase model context (131,072) or alter endpoints.
Only adds client-side output reservation (`CLAUDE_CODE_MAX_OUTPUT_TOKENS=8192`) and passes
read-only wall-clock deadline metadata (`WG_DEADLINE_EPOCH`, `WG_BUDGET_SECONDS`) so helper
tools can advise transitioning from exploration to submission before timeout.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

BASE = Path("/data/workspace/yanmy/ontologybench_followup")
HARNESS = BASE / "OntologyBench" / "harness"
APPS_DIR = Path("/data/workspace/yanmy/apps")
CLAUDE_JS = APPS_DIR / "npm-global" / "bin" / "claude"
AGENT_PY = BASE / ".home" / "envs" / "agent" / "bin" / "python"
LAUNCH = HARNESS / "eob_t1" / "sandbox" / "launch.py"
LB_PORT = 18188
LB_URL = f"http://127.0.0.1:{LB_PORT}"

sys.path.insert(0, str(HARNESS))
from eob_t1.sandbox import python_roots, runtime_roots  # noqa: E402


def main() -> int:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"{LB_URL}/health", timeout=5) as r:
            if r.status != 200:
                raise RuntimeError(f"LB /health status={r.status}")
    except Exception as exc:
        print(f"FAIL_CLOSED: free Qwen3.8-27B LB unreachable at {LB_URL}: {exc}", file=sys.stderr)
        return 126

    workdir = Path(os.getcwd()).resolve()
    out_dir = workdir / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_args = list(sys.argv[1:])

    max_out_tokens = os.environ.get("WG_CLAUDE_MAX_OUTPUT_TOKENS", "16384")
    deadline_epoch = os.environ.get("WG_DEADLINE_EPOCH", "")
    budget_seconds = os.environ.get("WG_BUDGET_SECONDS", "")
    agent_py = Path(os.environ.get("WG_AGENT_PYTHON") or str(AGENT_PY))

    pid_tag = f"{os.getpid()}_{os.urandom(3).hex()}"
    run_home = workdir / f".claude_home_{pid_tag}"
    run_tmp = workdir / f".claude_tmp_{pid_tag}"
    run_home.mkdir(parents=True, exist_ok=True)
    run_tmp.mkdir(parents=True, exist_ok=True)
    (run_home / ".claude.json").write_text(
        json.dumps({"hasCompletedOnboarding": True, "theme": "dark", "autoUpdates": False}),
        encoding="utf-8",
    )

    shared_env = {
        "ANTHROPIC_BASE_URL": LB_URL,
        "ANTHROPIC_AUTH_TOKEN": "free-local-27b",
        "ANTHROPIC_API_KEY": "free-local-27b",
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": max_out_tokens,
        "TMPDIR": str(run_tmp),
        "CLAUDE_CODE_TMPDIR": str(run_tmp),
        "TMPPREFIX": str(run_tmp / "zsh"),
        "SHELL": "/bin/bash",
        "HOME": str(run_home),
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_TELEMETRY": "1",
        "DISABLE_ERROR_REPORTING": "1",
        "DISABLE_AUTOUPDATER": "1",
    }
    if deadline_epoch:
        shared_env["WG_DEADLINE_EPOCH"] = deadline_epoch
    if budget_seconds:
        shared_env["WG_BUDGET_SECONDS"] = budget_seconds

    settings_file = None
    for i, arg in enumerate(raw_args):
        if arg == "--settings" and i + 1 < len(raw_args):
            settings_file = Path(raw_args[i + 1]).resolve()
            try:
                sdata = json.loads(settings_file.read_text(encoding="utf-8"))
                sdata.setdefault("env", {}).update(shared_env)
                settings_file.write_text(json.dumps(sdata, indent=1), encoding="utf-8")
            except Exception:
                pass
            break

    env = {
        "PATH": f"{agent_py.parent}:{BASE / '.home/envs/agent/bin'}:{APPS_DIR / 'node/bin'}:{APPS_DIR / 'npm-global/bin'}:{APPS_DIR / 'bin'}:/usr/local/bin:/usr/bin:/bin",
        "USER": os.environ.get("USER", "aizoo"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TERM": "xterm-256color",
        "TEMP": str(run_tmp),
        "TMP": str(run_tmp),
        "NO_PROXY": "127.0.0.1,localhost,::1",
        "no_proxy": "127.0.0.1,localhost,::1",
        **shared_env,
    }

    extra_reads = [
        str(APPS_DIR),
        str(BASE / ".home"),
        str(workdir),
        str(run_home),
        str(run_tmp),
        "/dev",
        "/proc/self",
        "/proc/cpuinfo",
        "/proc/meminfo",
        "/proc/stat",
        "/sys/devices/system/cpu",
        "/sys/devices/system/node",
        "/sys/fs/cgroup",
        "/usr/share",
    ]
    if settings_file:
        extra_reads.append(str(settings_file.parent))

    read_roots = [
        p for p in dict.fromkeys(
            runtime_roots() + python_roots(str(AGENT_PY)) + python_roots(str(agent_py)) + extra_reads
        ) if os.path.exists(p)
    ]
    write_roots = [p for p in [str(out_dir), str(run_home), str(run_tmp), "/dev/null"] if os.path.exists(p)]

    cfg = {
        "backend": "landlock",
        "read_roots": read_roots,
        "write_roots": write_roots,
        "network": "llm_only",
        "proxy": {"port": LB_PORT},
        "local_ports": [LB_PORT],
        "cwd": str(workdir),
    }
    fd, cfg_path = tempfile.mkstemp(prefix="eob-cl27b-rep-", suffix=".json", dir=str(run_tmp))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        cmd = [str(AGENT_PY), "-I", str(LAUNCH), cfg_path, "--", str(CLAUDE_JS), *raw_args]
        res = subprocess.run(cmd, env=env)
        return res.returncode
    finally:
        shutil.rmtree(run_home, ignore_errors=True)
        shutil.rmtree(run_tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
