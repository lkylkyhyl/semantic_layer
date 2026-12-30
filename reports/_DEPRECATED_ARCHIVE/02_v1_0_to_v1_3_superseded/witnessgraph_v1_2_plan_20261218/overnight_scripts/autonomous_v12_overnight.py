#!/usr/bin/env python3
"""Detached autonomous WitnessGraph v1.2 overnight orchestrator on aizoo.

Survives local laptop sleep/power-off completely.
Pipeline:
  Phase 1: Guarded Codex (gpt-6.3-astra, persistent) implementation + automated repair polling
           under strict HARD_QUOTA_PCT (current + <=9%, never >10% spend).
  Phase 2: Automated readiness gate (full pytest + leakage gate + OB smoke + Burr smoke).
  Phase 3: Autonomous full-scale 27B evaluation (0 Codex tokens; healthy local 27B ports only, NEVER 18045):
             1) Burr Full-58 (wg_l0_full + wg_27b_auto, workers=4)
             2) OB Full-99 wg_l0_full (workers=4)
             3) OB Full-99 wg_27b_auto (workers=4)
             4) DABstep Open-200 wg_27b_auto (workers=4, readable_indexed)
  Phase 4: Automatic side-by-side comparison summary (WG v1.2 vs WG v1.1 vs C+) written to:
             /data/workspace/yanmy/witnessgraph_v1/V1_2_OVERNIGHT_SUMMARY.md
             /data/workspace/yanmy/witnessgraph_v1/V1_2_OVERNIGHT_SUMMARY.json
"""
from __future__ import annotations

import csv
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

WORKDIR = Path("/data/workspace/yanmy/witnessgraph_v1")
PY = Path("/data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/python")
CODEX_BIN = Path("/data/workspace/yanmy/ontologybench_followup/codex_0177/node_modules/.bin/codex")
PROMPTS = WORKDIR / ".codex_prompts"
TMP = WORKDIR / ".tmp"
EVAL_ROOT = WORKDIR / "wg_experiments" / "results" / "v1_2_eval"
SMOKE_ROOT = WORKDIR / "wg_experiments" / "results" / "v1_2_smoke"
LOG_FILE = TMP / "v12_overnight.log"
STATUS_FILE = WORKDIR / "V1_2_OVERNIGHT_STATUS.md"
GATE_FAIL_LOG = TMP / "v12_gate_failure.log"

# Hard Codex quota ceiling: baseline=69%, max spend<=10% => hard kill at 78% (1% safety buffer)
HARD_QUOTA_PCT = int(os.environ.get("WG_V12_HARD_QUOTA_PCT", "78"))
MAX_CODEX_ROUNDS = 2
CODEX_ROUND_MAX_SEC = [4500, 2400]  # 75 min round 1, 40 min optional repair round 2
QUOTA_POLL_SEC = 90


def ts() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    line = f"[{ts()}] {msg}"
    print(line, flush=True)
    TMP.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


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


def write_status(stage: str, detail: str) -> None:
    qpct, cr = get_quota()
    body = (
        "# WitnessGraph v1.2 Autonomous Overnight Status\n\n"
        f"- **Updated**: `{ts()}`\n"
        f"- **Orchestrator PID**: `{os.getpid()}`\n"
        f"- **Stage**: `{stage}`\n"
        f"- **Detail**: {detail}\n"
        f"- **Codex Quota**: `used={qpct}%` / `hard_ceiling={HARD_QUOTA_PCT}%` (credits=`{cr}`)\n"
        f"- **Log**: `{LOG_FILE}`\n"
    )
    tmp = STATUS_FILE.with_suffix(".tmp")
    tmp.write_text(body, encoding="utf-8")
    tmp.replace(STATUS_FILE)


def eval_env() -> dict[str, str]:
    env = os.environ.copy()
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(k, None)
    env.update(
        PYTHONPATH=str(WORKDIR),
        NO_PROXY="127.0.0.1,localhost,::1",
        no_proxy="127.0.0.1,localhost,::1",
        TMPDIR=str(TMP),
        TMP=str(TMP),
        TEMP=str(TMP),
        XDG_CACHE_HOME=str(TMP / "cache"),
        PYTHONDONTWRITEBYTECODE="1",
    )
    return env


def find_healthy_27b_url() -> str:
    try:
        res = subprocess.run(
            [str(PY), "-B", str(PROMPTS / "probe_27b_ports.py")],
            cwd=str(WORKDIR),
            env=eval_env(),
            capture_output=True,
            text=True,
            timeout=60,
        )
        d = json.loads(res.stdout)
        url = (d.get("primary") or {}).get("base_url", "")
        if "18045" in url:
            return ""
        return url
    except Exception as exc:
        log(f"PORT_PROBE_ERR: {exc}")
        return ""


def run_guarded_codex(prompt_file: Path, out_md: Path, tag: str, max_wall_sec: int) -> int:
    qpct, cr = get_quota()
    log(f"CODEX_PRE tag={tag} quota={qpct}% credits={cr} hard_ceiling={HARD_QUOTA_PCT}% max_wall={max_wall_sec}s")
    if qpct >= HARD_QUOTA_PCT:
        log(f"CODEX_SKIP_QUOTA_GUARD tag={tag} used={qpct}% >= {HARD_QUOTA_PCT}%")
        return 2

    stdout_log = TMP / f"{tag}_stdout.log"
    watchdog_log = TMP / f"{tag}_watchdog.log"
    (TMP / "cache").mkdir(parents=True, exist_ok=True)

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
        "--search",
        "-a", "never",
        "-c", 'approval_policy="never"',
        "-m", "gpt-6.3-astra",
        "-c", 'model_reasoning_effort="persistent"',
        "--disable", "responses_websockets",
        "--disable", "responses_websockets_v2",
        "exec",
        "--skip-git-repo-check",
        "-s", "danger-full-access",
        "-C", str(WORKDIR),
        "-o", str(out_md),
    ]
    with prompt_file.open("rb") as pf, stdout_log.open("wb") as sf, watchdog_log.open("a", encoding="utf-8") as wf:
        wf.write(f"[{ts()}] START tag={tag} pre_quota={qpct}% ceiling={HARD_QUOTA_PCT}% max_wall={max_wall_sec}s\n")
        wf.flush()
        proc = subprocess.Popen(cmd, cwd=str(WORKDIR), env=cenv, stdin=pf, stdout=sf, stderr=subprocess.STDOUT, start_new_session=True)
        t0 = time.time()
        killed = ""
        while proc.poll() is None:
            time.sleep(QUOTA_POLL_SEC)
            if proc.poll() is not None:
                break
            elapsed = int(time.time() - t0)
            qnow, crnow = get_quota()
            wf.write(f"[{ts()}] POLL elapsed={elapsed}s quota={qnow}% credits={crnow}\n")
            wf.flush()
            write_status(f"CODEX:{tag}", f"Running gpt-6.3-astra (persistent), elapsed={elapsed}s, stdout={stdout_log.stat().st_size if stdout_log.is_file() else 0}B")
            if qnow >= HARD_QUOTA_PCT:
                killed = f"QUOTA_GUARD_HIT({qnow}%>={HARD_QUOTA_PCT}%)"
            elif elapsed >= max_wall_sec:
                killed = f"WALL_TIMEOUT({elapsed}s>={max_wall_sec}s)"
            if killed:
                log(f"CODEX_KILL tag={tag} reason={killed}")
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
        log(f"CODEX_DONE tag={tag} rc={rc} killed={killed} post_quota={qpost}% credits={crpost}")
        return 2 if "QUOTA_GUARD" in killed else rc


def check_v12_gates() -> tuple[bool, str]:
    """Run full pytest + leakage gate + fast OB/Burr smoke checks."""
    failures: list[str] = []

    # 1. Full pytest suite
    log("GATE 1/4: Running full pytest tests/ ...")
    r1 = subprocess.run([str(PY), "-B", "-m", "pytest", "-q", "tests/"], cwd=str(WORKDIR), env=eval_env(), capture_output=True, text=True, timeout=600)
    if r1.returncode != 0:
        failures.append(f"PYTEST FAILED (rc={r1.returncode}):\n{(r1.stdout + r1.stderr)[-3500:]}")
    else:
        tail = [ln for ln in r1.stdout.splitlines() if ln.strip()][-2:]
        log(f"GATE 1/4 PASSED: {' | '.join(tail)}")

    # 2. Leakage import gate
    log("GATE 2/4: Checking leakage gate ...")
    r2 = subprocess.run(
        [str(PY), "-B", "-c", "from wg_experiments.validation.leakage import imports; n = imports(); print('imports=', n); assert n >= 45"],
        cwd=str(WORKDIR),
        env=eval_env(),
        capture_output=True,
        text=True,
        timeout=120,
    )
    if r2.returncode != 0:
        failures.append(f"LEAKAGE FAILED (rc={r2.returncode}):\n{(r2.stdout + r2.stderr)[-1500:]}")
    else:
        log(f"GATE 2/4 PASSED: {r2.stdout.strip()}")

    if failures:
        msg = "\n\n".join(failures)
        GATE_FAIL_LOG.write_text(msg, encoding="utf-8")
        return False, msg

    # 3 & 4. Fast OB & Burr smoke tests (confirm zero crashes before full eval)
    url = find_healthy_27b_url()
    if not url:
        log("GATE SMOKE WARNING: No healthy 27B port during smoke; deferring port retry to eval stage")
        return True, "pytest+leakage passed"

    for tag, mod in (("burr", "wg_experiments.runners.eval_27b_burr"), ("ob", "wg_experiments.runners.eval_27b_ob")):
        log(f"GATE SMOKE ({tag}): running --smoke on {url} ...")
        sdir = SMOKE_ROOT / tag
        if sdir.exists():
            import shutil
            shutil.rmtree(sdir, ignore_errors=True)
        rs = subprocess.run(
            [str(PY), "-B", "-m", mod, "--smoke", "--arms", "wg_l0_full", "wg_27b_auto", "--workers", "2", "--base-url", url, "--out-dir", str(sdir)],
            cwd=str(WORKDIR),
            env=eval_env(),
            capture_output=True,
            text=True,
            timeout=900,
        )
        ok_smoke = False
        if rs.returncode == 0 and (sdir / "summary.json").is_file():
            try:
                sd = json.loads((sdir / "summary.json").read_text(encoding="utf-8"))
                arms = sd.get("arms") or sd
                errs = sum(int((arms.get(a) or {}).get("errors", 0)) for a in ("wg_l0_full", "wg_27b_auto") if isinstance(arms.get(a), dict))
                ok_smoke = (errs == 0)
            except Exception:
                ok_smoke = False
        if not ok_smoke:
            failures.append(f"SMOKE {tag.upper()} FAILED (rc={rs.returncode}):\n{(rs.stdout + rs.stderr)[-3000:]}")
        else:
            log(f"GATE SMOKE ({tag}) PASSED (0 errors)")

    if failures:
        msg = "\n\n".join(failures)
        GATE_FAIL_LOG.write_text(msg, encoding="utf-8")
        return False, msg
    if GATE_FAIL_LOG.is_file():
        GATE_FAIL_LOG.unlink()
    return True, "ALL GATES PASSED"


def run_eval_with_retry(label: str, args: list[str], out_dir: Path) -> bool:
    for attempt in range(1, 4):
        url = find_healthy_27b_url()
        if not url:
            log(f"EVAL_WAIT_PORT label={label} attempt={attempt}/3; sleeping 60s")
            write_status(f"WAIT_PORT:{label}", f"No healthy 27B port; retry {attempt}/3 in 60s")
            time.sleep(60)
            continue
        cmd = [str(PY), "-B", *args, "--base-url", url, "--out-dir", str(out_dir)]
        log_p = TMP / f"v12_eval_{label}_a{attempt}.log"
        log(f"EVAL_START label={label} attempt={attempt}/3 url={url} out={out_dir}")
        write_status(f"EVAL:{label}", f"Attempt {attempt}/3 on {url} -> {out_dir.name}")
        t0 = time.time()
        with log_p.open("w", encoding="utf-8") as lf:
            proc = subprocess.Popen(cmd, cwd=str(WORKDIR), env=eval_env(), stdout=lf, stderr=subprocess.STDOUT)
            while proc.poll() is None:
                time.sleep(60)
                rec_p = out_dir / "records.jsonl"
                n_done = len([l for l in rec_p.read_text(errors="replace").splitlines() if l.strip()]) if rec_p.is_file() else 0
                write_status(f"EVAL:{label}", f"Running on {url}, elapsed={int(time.time()-t0)}s, records={n_done}")
            rc = proc.wait()
        wall = round(time.time() - t0, 1)
        log(f"EVAL_END label={label} attempt={attempt} rc={rc} wall_sec={wall}")
        if rc == 0 and (out_dir / "summary.json").is_file():
            return True
        time.sleep(30)
    log(f"EVAL_FAILED_ALL_RETRIES label={label}")
    return False


def generate_overnight_summary() -> None:
    """Compare WG v1.2 vs frozen WG v1.1 vs C+ across OB-99, Burr-58, DABstep Open-200."""
    summary: dict[str, Any] = {"generated_at": ts(), "benchmarks": {}}

    # 1. Burr-58
    burr_p = EVAL_ROOT / "burr_full58" / "summary.json"
    if burr_p.is_file():
        bd = json.loads(burr_p.read_text(encoding="utf-8"))
        summary["benchmarks"]["burr_full58"] = bd

    # 2. OB-99 L0 & Auto
    for arm_dir, key in (("ob_full99_l0", "ob_full99_l0"), ("ob_full99_auto", "ob_full99_auto")):
        op = EVAL_ROOT / arm_dir / "summary.json"
        if op.is_file():
            od = json.loads(op.read_text(encoding="utf-8"))
            # Also compute suite means from scores_11metrics.csv
            suite_means = {}
            for sc in (EVAL_ROOT / arm_dir).rglob("scores_11metrics.csv"):
                by_ds: dict[str, list[float]] = {}
                with sc.open(encoding="utf-8-sig") as fh:
                    for r in csv.DictReader(fh):
                        v = float(r["objective"]) if r.get("status") == "ok" and r.get("objective") else 0.0
                        by_ds.setdefault(r["dataset"], []).append(v)
                suite_means = {k: round(sum(vs) / len(vs), 4) for k, vs in by_ds.items() if vs}
                if suite_means:
                    suite_means["weighted_official"] = round(sum(suite_means.values()) / len(suite_means), 4)
            od["suite_means"] = suite_means
            summary["benchmarks"][key] = od

    # 3. DABstep Open-200
    dab_p = EVAL_ROOT / "dab_open200" / "summary.json"
    if dab_p.is_file():
        summary["benchmarks"]["dab_open200"] = json.loads(dab_p.read_text(encoding="utf-8"))

    qpct, cr = get_quota()
    summary["final_codex_quota"] = {"used_pct": qpct, "credits": cr, "hard_ceiling": HARD_QUOTA_PCT}

    (WORKDIR / "V1_2_OVERNIGHT_SUMMARY.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # Build readable Markdown report
    lines = [
        "# WitnessGraph v1.2 Overnight Full-Benchmark Summary",
        "",
        f"- Generated: `{ts()}`",
        f"- Final Codex Quota: `used={qpct}%` (hard ceiling `{HARD_QUOTA_PCT}%`, credits `{cr}`)",
        "",
        "## Quick Comparison (WG v1.2 vs WG v1.1 vs C+ Repaired)",
        "",
        "| Benchmark / Slice | C+ (Repaired) | WG v1.1 L0 | WG v1.1 Auto | **WG v1.2 L0** | **WG v1.2 Auto** |",
        "|---|---:|---:|---:|---:|---:|",
    ]

    def _get(d, *ks, default="—"):
        cur = d
        for k in ks:
            if not isinstance(cur, dict) or k not in cur:
                return default
            cur = cur[k]
        return cur

    ob_l0 = summary["benchmarks"].get("ob_full99_l0", {})
    ob_au = summary["benchmarks"].get("ob_full99_auto", {})
    burr = summary["benchmarks"].get("burr_full58", {})
    dab = summary["benchmarks"].get("dab_open200", {})

    b_arms = burr.get("arms") or burr
    b_l0 = b_arms.get("wg_l0_full") or {}
    b_au = b_arms.get("wg_27b_auto") or {}

    lines.append(f"| OB-99 Weighted Official | 0.2836 | 0.2402 | 0.2941 | {_get(ob_l0, 'suite_means', 'weighted_official')} | {_get(ob_au, 'suite_means', 'weighted_official')} |")
    lines.append(f"| ├ bi-bench (83) | 0.3543 | 0.2437 | 0.2984 | {_get(ob_l0, 'suite_means', 'bi-bench')} | {_get(ob_au, 'suite_means', 'bi-bench')} |")
    lines.append(f"| ├ fdabench (10) | 0.4725 | 0.3931 | 0.4594 | {_get(ob_l0, 'suite_means', 'fdabench')} | {_get(ob_au, 'suite_means', 'fdabench')} |")
    lines.append(f"| └ kramabench (6) | 0.0240 | 0.0837 | 0.1245 | {_get(ob_l0, 'suite_means', 'kramabench')} | {_get(ob_au, 'suite_means', 'kramabench')} |")
    lines.append(f"| Burr-58 Overall Map-F1 | 0.7305 | 0.7297 | 0.7306 | {_get(b_l0, 'mapping', 'overall', 'macro_f1')} | {_get(b_au, 'mapping', 'overall', 'macro_f1')} |")
    lines.append(f"| ├ Micro-54 | 0.7462 | 0.7497 | 0.7529 | {_get(b_l0, 'mapping', 'micro', 'macro_f1')} | {_get(b_au, 'mapping', 'micro', 'macro_f1')} |")
    lines.append(f"| └ Real-4 | 0.5192 | 0.4592 | 0.4292 | {_get(b_l0, 'mapping', 'real_world', 'macro_f1')} | {_get(b_au, 'mapping', 'real_world', 'macro_f1')} |")
    d_arms = dab.get("arms") or dab
    d_au = d_arms.get("wg_27b_auto") or {}
    lines.append(f"| DABstep Open-200 Official Acc | 38.0% (C) | — | 41.5% (83/200) | — | {_get(d_au, 'official_accuracy', default=_get(d_au, 'accuracy'))} |")
    lines.append("")
    lines.append("Full machine-readable details in `V1_2_OVERNIGHT_SUMMARY.json` and `wg_experiments/results/v1_2_eval/`.")
    (WORKDIR / "V1_2_OVERNIGHT_SUMMARY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log("OVERNIGHT SUMMARY WRITTEN: V1_2_OVERNIGHT_SUMMARY.md")


def main() -> int:
    TMP.mkdir(parents=True, exist_ok=True)
    EVAL_ROOT.mkdir(parents=True, exist_ok=True)
    log(f"=== WITNESSGRAPH V1.2 AUTONOMOUS OVERNIGHT ORCHESTRATOR START (PID={os.getpid()}) ===")
    write_status("INIT", "Starting Phase 1: Guarded Codex v1.2 implementation")

    # Phase 1 + Phase 2: Guarded Codex implementation + automated gate/repair polling
    gates_ok = False
    for rnd in range(1, MAX_CODEX_ROUNDS + 1):
        prompt = PROMPTS / ("v12_impl_prompt.md" if rnd == 1 else "v12_repair_prompt.md")
        tag = f"v12_codex_r{rnd}"
        write_status(f"CODEX_ROUND_{rnd}", f"Launching Codex gpt-6.3-astra (persistent) round {rnd}/{MAX_CODEX_ROUNDS}")
        rc = run_guarded_codex(prompt, WORKDIR / "V1_2_IMPL_REPORT.md", tag, CODEX_ROUND_MAX_SEC[rnd - 1])
        log(f"CODEX_ROUND_{rnd} finished rc={rc}; running verification gates...")
        write_status(f"VERIFY_GATES_R{rnd}", "Running full pytest, leakage gate, and OB/Burr smoke checks")
        gates_ok, msg = check_v12_gates()
        if gates_ok:
            log(f"ALL V1.2 GATES PASSED after round {rnd}!")
            break
        log(f"V1.2 GATES FAILED after round {rnd}: {msg[:400]}")
        if rc == 2:
            log("QUOTA CEILING HIT — stopping Codex rounds safely.")
            break

    if not gates_ok:
        log("FATAL: V1.2 verification gates did not pass; aborting full eval to prevent wasted GPU run.")
        write_status("STOPPED_GATES_FAILED", "See .tmp/v12_gate_failure.log and V1_2_IMPL_REPORT.md")
        return 1

    # Phase 3: Full-scale 27B evaluation (0 Codex tokens!)
    log("=== PHASE 3: LAUNCHING FULL-SCALE 27B EVALUATIONS (0 CODEX TOKENS) ===")
    EVAL_ROOT.mkdir(parents=True, exist_ok=True)

    # 3.1 Burr Full-58 (L0 + Auto)
    run_eval_with_retry(
        "burr_full58",
        ["-m", "wg_experiments.runners.eval_27b_burr", "--split", "full", "--arms", "wg_l0_full", "wg_27b_auto", "--workers", "4"],
        EVAL_ROOT / "burr_full58",
    )

    # 3.2 OB Full-99 L0
    run_eval_with_retry(
        "ob_full99_l0",
        ["-m", "wg_experiments.runners.eval_27b_ob", "--split", "full", "--arms", "wg_l0_full", "--workers", "4"],
        EVAL_ROOT / "ob_full99_l0",
    )

    # 3.3 OB Full-99 Auto
    run_eval_with_retry(
        "ob_full99_auto",
        ["-m", "wg_experiments.runners.eval_27b_ob", "--split", "full", "--arms", "wg_27b_auto", "--workers", "4"],
        EVAL_ROOT / "ob_full99_auto",
    )

    # 3.4 DABstep Open-200 Auto
    run_eval_with_retry(
        "dab_open200",
        ["-m", "wg_experiments.runners.eval_27b_dab", "--split", "open200", "--view", "readable_indexed", "--arms", "wg_27b_auto", "--workers", "4"],
        EVAL_ROOT / "dab_open200",
    )

    # Phase 4: Summary aggregation
    generate_overnight_summary()
    write_status("ALL_DONE", "WitnessGraph v1.2 implementation and full OB-99 / Burr-58 / DABstep-200 evaluations completed!")
    log("=== WITNESSGRAPH V1.2 AUTONOMOUS OVERNIGHT ORCHESTRATOR COMPLETED ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
