#!/usr/bin/env python3
"""Guarded implementation runner for remote Codex gpt-6.3-astra (max).
Baseline quota=7%; user cap<=5% spend (final<=12%).
Hard-kills immediately if primary_window used_percent >= HARD_QUOTA_PCT (default 11%, leaving >=1% buffer).
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

WORKDIR = Path("/data/workspace/yanmy/witnessgraph_v1")
CODEX_BIN = Path("/data/workspace/yanmy/ontologybench_followup/codex_0177/node_modules/.bin/codex")
TMP = WORKDIR / ".tmp"
HARD_QUOTA_PCT = int(os.environ.get("WG_V13_HARD_QUOTA_PCT", "11"))
POLL_SEC = 15
MAX_WALL_SEC = int(os.environ.get("WG_V13_MAX_WALL_SEC", "3600"))


def ts() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_quota() -> tuple[int, str]:
    try:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": "http://127.0.0.1:17890", "https": "http://127.0.0.1:17890"})
        )
        auth = json.loads((Path.home() / ".codex" / "auth.json").read_text(encoding="utf-8"))
        tok = auth.get("tokens", {}).get("access_token") or auth.get("OPENAI_API_KEY")
        acc = auth.get("tokens", {}).get("account_id")
        req = urllib.request.Request("https://chatgpt.com/backend-api/wham/usage")
        req.add_header("Authorization", f"Bearer {tok}")
        if acc:
            req.add_header("ChatGPT-Account-Id", acc)
        req.add_header("User-Agent", "codex-cli/0.177.4")
        d = json.loads(opener.open(req, timeout=20).read().decode("utf-8"))
        pw = (d.get("rate_limit") or {}).get("primary_window") or {}
        cr = str((d.get("credits") or {}).get("balance", ""))
        return int(pw.get("used_percent") or 0), cr
    except Exception as exc:
        return -1, f"err:{exc}"


def main() -> int:
    if len(sys.argv) < 4:
        print("usage: run_v13_impl_astramax.py <prompt_md> <out_md> <tag>", file=sys.stderr)
        return 1
    prompt_file = Path(sys.argv[1])
    out_md = Path(sys.argv[2])
    tag = sys.argv[3]
    TMP.mkdir(parents=True, exist_ok=True)
    (TMP / "cache").mkdir(parents=True, exist_ok=True)
    stdout_log = TMP / f"{tag}_stdout.log"
    watchdog_log = TMP / f"{tag}_watchdog.log"

    qpct, cr = get_quota()
    with watchdog_log.open("w", encoding="utf-8") as wf:
        wf.write(f"[{ts()}] PRE tag={tag} model=gpt-6.3-astra effort=max quota={qpct}% ceiling={HARD_QUOTA_PCT}% credits={cr}\n")
        wf.flush()
        if qpct >= HARD_QUOTA_PCT:
            wf.write(f"[{ts()}] SKIP_QUOTA_GUARD used={qpct}% >= {HARD_QUOTA_PCT}%\n")
            print(f"SKIP_QUOTA_GUARD used={qpct}% >= {HARD_QUOTA_PCT}%", flush=True)
            return 2

        cenv = os.environ.copy()
        cenv.update(
            HTTP_PROXY="http://127.0.0.1:17890",
            HTTPS_PROXY="http://127.0.0.1:17890",
            NO_PROXY="127.0.0.1,localhost,::1",
            TMPDIR=str(TMP),
            TMP=str(TMP),
            TEMP=str(TMP),
            XDG_CACHE_HOME=str(TMP / "cache"),
        )
        cmd = [
            str(CODEX_BIN),
            "-a", "never",
            "-c", 'approval_policy="never"',
            "-m", "gpt-6.3-astra",
            "-c", 'model_reasoning_effort="max"',
            "--disable", "responses_websockets",
            "--disable", "responses_websockets_v2",
            "exec",
            "--skip-git-repo-check",
            "-s", "danger-full-access",
            "-C", str(WORKDIR),
            "-o", str(out_md),
        ]
        with prompt_file.open("rb") as pf, stdout_log.open("wb") as sf:
            proc = subprocess.Popen(cmd, cwd=str(WORKDIR), env=cenv, stdin=pf, stdout=sf, stderr=subprocess.STDOUT, start_new_session=True)
            t0 = time.time()
            killed = ""
            while proc.poll() is None:
                time.sleep(POLL_SEC)
                if proc.poll() is not None:
                    break
                elapsed = int(time.time() - t0)
                qnow, crnow = get_quota()
                sz = stdout_log.stat().st_size if stdout_log.is_file() else 0
                wf.write(f"[{ts()}] POLL elapsed={elapsed}s quota={qnow}% credits={crnow} stdout={sz}B\n")
                wf.flush()
                if qnow >= HARD_QUOTA_PCT:
                    killed = f"QUOTA_GUARD_HIT({qnow}%>={HARD_QUOTA_PCT}%)"
                elif elapsed >= MAX_WALL_SEC:
                    killed = f"WALL_TIMEOUT({elapsed}s>={MAX_WALL_SEC}s)"
                if killed:
                    wf.write(f"[{ts()}] KILL reason={killed}\n")
                    wf.flush()
                    try:
                        os.killpg(proc.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    time.sleep(5)
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    break
            rc = proc.wait()
            qpost, crpost = get_quota()
            wf.write(f"[{ts()}] DONE rc={rc} killed={killed} post_quota={qpost}% credits={crpost}\n")
            wf.flush()
            print(f"DONE tag={tag} rc={rc} killed={killed} post_quota={qpost}% out_bytes={out_md.stat().st_size if out_md.is_file() else 0}", flush=True)
            return 2 if "QUOTA_GUARD" in killed else rc


if __name__ == "__main__":
    raise SystemExit(main())
