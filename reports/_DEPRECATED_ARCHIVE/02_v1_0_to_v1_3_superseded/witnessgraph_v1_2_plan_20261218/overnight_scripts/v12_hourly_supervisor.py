#!/usr/bin/env python3
"""Hourly self-cleaning cron supervisor on aizoo for WitnessGraph v1.2 overnight run.

Installed as `30 * * * *` in aizoo crontab (survives local laptop power-off).
- If V1_2_OVERNIGHT_SUMMARY.md exists and all 4 full evals are complete -> logs DONE and removes its own cron line.
- If orchestrator PID is alive -> records hourly health snapshot (stage, quota, 27B port health, eval record counts).
- If orchestrator died unexpectedly:
    * If pytest + leakage pass -> launches detached Phase-3 resumable eval runner (0 Codex tokens).
    * Else if Codex quota < 76% -> triggers 1 bounded guarded Codex repair + eval pass (hard ceiling 78%).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

WORKDIR = Path("/data/workspace/yanmy/witnessgraph_v1")
PY = Path("/data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/python")
PROMPTS = WORKDIR / ".codex_prompts"
TMP = WORKDIR / ".tmp"
EVAL_ROOT = WORKDIR / "wg_experiments" / "results" / "v1_2_eval"
HOURLY_LOG = WORKDIR / "V1_2_HOURLY_MONITOR.log"
PID_FILE = TMP / "v12_overnight.pid"
STATUS_FILE = WORKDIR / "V1_2_OVERNIGHT_STATUS.md"
SUMMARY_FILE = WORKDIR / "V1_2_OVERNIGHT_SUMMARY.md"
CRON_TAG = "# WG_V12_HOURLY_SUPERVISOR"
HARD_QUOTA_PCT = 78


def ts() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def hlog(msg: str) -> None:
    line = f"[{ts()}] {msg}"
    with HOURLY_LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    print(line, flush=True)


def remove_self_from_crontab() -> None:
    cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    if cur.returncode != 0:
        return
    kept = [ln for ln in cur.stdout.splitlines() if CRON_TAG not in ln]
    body = "\n".join(kept).rstrip() + "\n"
    subprocess.run(["crontab", "-"], input=body, text=True, check=False)
    hlog("CRON_SELF_REMOVED: overnight pipeline complete.")


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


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


def eval_progress() -> dict[str, str]:
    out = {}
    for name in ("burr_full58", "ob_full99_l0", "ob_full99_auto", "dab_open200"):
        d = EVAL_ROOT / name
        if (d / "summary.json").is_file():
            out[name] = "DONE"
        elif (d / "records.jsonl").is_file():
            n = len([l for l in (d / "records.jsonl").read_text(errors="replace").splitlines() if l.strip()])
            out[name] = f"in_progress({n})"
        else:
            out[name] = "pending"
    return out


def check_ports() -> str:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    ok = []
    for port in (18188, 18166, 18080):
        try:
            with opener.open(f"http://127.0.0.1:{port}/health", timeout=3) as r:
                if r.status == 200:
                    ok.append(str(port))
        except Exception:
            pass
    return ",".join(ok) or "NONE"


def main() -> int:
    prog = eval_progress()
    qpct, cr = get_quota()
    ports = check_ports()
    pid = int(PID_FILE.read_text().strip()) if PID_FILE.is_file() and PID_FILE.read_text().strip().isdigit() else -1
    alive = pid > 0 and pid_alive(pid)

    stage = "UNKNOWN"
    if STATUS_FILE.is_file():
        for ln in STATUS_FILE.read_text(errors="replace").splitlines():
            if ln.startswith("- **Stage**:"):
                stage = ln.split(":", 1)[1].strip().strip("`")
                break

    hlog(f"CHECK pid={pid} alive={alive} stage={stage} quota={qpct}%/{HARD_QUOTA_PCT}% ports=[{ports}] eval={json.dumps(prog)}")

    # 1. All done -> clean self-removal from crontab
    if SUMMARY_FILE.is_file() and all(v == "DONE" for v in prog.values()):
        remove_self_from_crontab()
        return 0

    # 2. Orchestrator alive -> nothing to intervene
    if alive:
        return 0

    # 3. Orchestrator exited early -> auto-recover!
    hlog(f"RECOVERY_TRIGGERED: orchestrator not running and evals incomplete ({prog}).")
    env = os.environ.copy()
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(k, None)
    env.update(PYTHONPATH=str(WORKDIR), NO_PROXY="127.0.0.1,localhost,::1", PYTHONDONTWRITEBYTECODE="1")

    # Test if code currently passes pytest + leakage
    r_pt = subprocess.run([str(PY), "-B", "-m", "pytest", "-q", "tests/"], cwd=str(WORKDIR), env=env, capture_output=True, text=True, timeout=600)
    r_lk = subprocess.run(
        [str(PY), "-B", "-c", "from wg_experiments.validation.leakage import imports; assert imports() >= 45"],
        cwd=str(WORKDIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )

    if r_pt.returncode == 0 and r_lk.returncode == 0:
        hlog("RECOVERY_GATES_OK: Launching detached Phase-3 resumable eval completion (0 Codex tokens)...")
        resume_script = TMP / "v12_resume_eval_only.py"
        resume_script.write_text(
            "import sys\n"
            f"sys.path.insert(0, {str(PROMPTS)!r})\n"
            "import autonomous_v12_overnight as orch\n"
            "orch.log('=== HOURLY SUPERVISOR RESUMING PHASE-3 FULL EVALS (0 CODEX TOKENS) ===')\n"
            "jobs = [\n"
            "  ('burr_full58', ['-m','wg_experiments.runners.eval_27b_burr','--split','full','--arms','wg_l0_full','wg_27b_auto','--workers','4']),\n"
            "  ('ob_full99_l0', ['-m','wg_experiments.runners.eval_27b_ob','--split','full','--arms','wg_l0_full','--workers','4']),\n"
            "  ('ob_full99_auto', ['-m','wg_experiments.runners.eval_27b_ob','--split','full','--arms','wg_27b_auto','--workers','4']),\n"
            "  ('dab_open200', ['-m','wg_experiments.runners.eval_27b_dab','--split','open200','--view','readable_indexed','--arms','wg_27b_auto','--workers','4']),\n"
            "]\n"
            "for lbl, args in jobs:\n"
            "  od = orch.EVAL_ROOT / lbl\n"
            "  if (od / 'summary.json').is_file():\n"
            "    orch.log(f'RESUME_SKIP_DONE {lbl}')\n"
            "    continue\n"
            "  orch.run_eval_with_retry(lbl, args, od)\n"
            "orch.generate_overnight_summary()\n"
            "orch.write_status('ALL_DONE', 'Completed via hourly supervisor resume')\n",
            encoding="utf-8",
            newline="\n",
        )
        out_fh = (TMP / "v12_resume_eval.out").open("a", encoding="utf-8")
        proc = subprocess.Popen(
            [str(PY), "-u", str(resume_script)],
            cwd=str(WORKDIR),
            stdin=subprocess.DEVNULL,
            stdout=out_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        PID_FILE.write_text(str(proc.pid), encoding="utf-8")
        hlog(f"RECOVERY_EVAL_LAUNCHED pid={proc.pid}")
        return 0

    # Otherwise, gates failed -> if quota safely < 76%, run 1 guarded Codex repair + full eval pass!
    if 0 <= qpct < 76:
        hlog(f"RECOVERY_CODEX_REPAIR: pytest_rc={r_pt.returncode} leak_rc={r_lk.returncode} quota={qpct}%<76%; launching bounded repair+eval...")
        (TMP / "v12_gate_failure.log").write_text(
            f"PYTEST rc={r_pt.returncode}:\n{(r_pt.stdout + r_pt.stderr)[-3000:]}\n\n"
            f"LEAKAGE rc={r_lk.returncode}:\n{(r_lk.stdout + r_lk.stderr)[-1000:]}\n",
            encoding="utf-8",
        )
        repair_script = TMP / "v12_hourly_repair_and_eval.py"
        repair_script.write_text(
            "import sys\n"
            f"sys.path.insert(0, {str(PROMPTS)!r})\n"
            "import autonomous_v12_overnight as orch\n"
            "orch.log('=== HOURLY SUPERVISOR BOUNDED CODEX REPAIR PASS ===')\n"
            "orch.run_guarded_codex(orch.PROMPTS / 'v12_repair_prompt.md', orch.WORKDIR / 'V1_2_IMPL_REPORT.md', 'v12_hourly_repair', 1800)\n"
            "ok, msg = orch.check_v12_gates()\n"
            "if not ok:\n"
            "  orch.write_status('STOPPED_GATES_FAILED', 'Hourly repair still failed gates')\n"
            "  sys.exit(1)\n"
            "for lbl, args in [\n"
            "  ('burr_full58', ['-m','wg_experiments.runners.eval_27b_burr','--split','full','--arms','wg_l0_full','wg_27b_auto','--workers','4']),\n"
            "  ('ob_full99_l0', ['-m','wg_experiments.runners.eval_27b_ob','--split','full','--arms','wg_l0_full','--workers','4']),\n"
            "  ('ob_full99_auto', ['-m','wg_experiments.runners.eval_27b_ob','--split','full','--arms','wg_27b_auto','--workers','4']),\n"
            "  ('dab_open200', ['-m','wg_experiments.runners.eval_27b_dab','--split','open200','--view','readable_indexed','--arms','wg_27b_auto','--workers','4']),\n"
            "]:\n"
            "  od = orch.EVAL_ROOT / lbl\n"
            "  if not (od / 'summary.json').is_file():\n"
            "    orch.run_eval_with_retry(lbl, args, od)\n"
            "orch.generate_overnight_summary()\n"
            "orch.write_status('ALL_DONE', 'Completed after hourly supervisor repair')\n",
            encoding="utf-8",
            newline="\n",
        )
        out_fh = (TMP / "v12_hourly_repair.out").open("a", encoding="utf-8")
        proc = subprocess.Popen(
            [str(PY), "-u", str(repair_script)],
            cwd=str(WORKDIR),
            stdin=subprocess.DEVNULL,
            stdout=out_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        PID_FILE.write_text(str(proc.pid), encoding="utf-8")
        hlog(f"RECOVERY_REPAIR_LAUNCHED pid={proc.pid}")
    else:
        hlog(f"RECOVERY_STOPPED_QUOTA: gates failed and quota={qpct}% >= 76% (ceiling {HARD_QUOTA_PCT}%). Manual check needed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
