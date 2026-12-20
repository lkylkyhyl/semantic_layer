"""Full OntologyBench Task T2 (311 audited downstream QA tasks across 94 lakes) controlled 27B evaluation.

Evaluates `--ontologies` (e.g. `none`, `pred:wg_27b_auto-qwen27b`, `gold`) on the identical
`Qwen3.8-27B-FP8` endpoint (`127.0.0.1:18188`, `temperature=0`, `enable_thinking=False`, isolated
Python execution over `./lake/` + `./ontology/` writing `./out/<qid>.json` + `<qid>.csv`), using ONLY
`questions_blind.jsonl` during solving, and then invokes the unmodified official `eob_t2.evaluate`
and `score_t2_official.py` paired 10,000-permutation scorer.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Lock
from time import perf_counter

from ..validation.isolated import ROOT
from ..validation.official import BASE, FOLLOWUP, LAKES, O
from .phase3 import PYTHON, save

T2_BLIND = FOLLOWUP / "OntologyBench-Data/downstream/questions_blind.jsonl"
T2_GOLD_QUESTIONS = FOLLOWUP / "OntologyBench-Data/downstream/questions.jsonl"
AGENT_PY = FOLLOWUP / ".home/envs/agent/bin/python"
SCRATCH_T2 = Path("/tmp/yanmy_wg_datasets/ob_t2_work")
_LOCK = Lock()


def _load_blind_questions(smoke: bool = False) -> list[dict]:
    rows = [json.loads(line) for line in T2_BLIND.read_text(encoding="utf-8").splitlines() if line.strip()]
    for r in rows:
        if {"gt", "gt_tables", "gt_files", "gt_variants", "orig_gt"} & r.keys():
            raise PermissionError("Ground-truth field detected in blind T2 file!")
    if smoke:
        picked = []
        seen_ds = set()
        for r in rows:
            if r["dataset"] not in seen_ds:
                picked.append(r)
                seen_ds.add(r["dataset"])
            if len(picked) == 3:
                break
        return picked
    return rows


_TOOL_RUN_PYTHON = {
    "type": "function",
    "function": {
        "name": "run_python",
        "description": (
            "Execute a Python 3 script inside the working directory (`./lake/` has the read-only data lake files, "
            "`./ontology/` has the 3 Ossie YAML files if provided, and `./out/` is where you write `<qid>.json` "
            "and `<qid>.csv`). Has pandas, pyarrow, duckdb, openpyxl, scipy, scikit-learn, pyyaml."
        ),
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string", "description": "Self-contained Python 3 script to execute"}},
            "required": ["code"],
        },
    },
}


def _exec_python_in_workdir(code: str, workdir: Path, timeout_s: int = 45) -> str:
    py = str(AGENT_PY if AGENT_PY.is_file() else PYTHON)
    script_file = workdir / "_step_exec.py"
    script_file.write_text(code, encoding="utf-8")
    env = {
        "PATH": f"{Path(py).parent}:/usr/local/bin:/usr/bin:/bin",
        "HOME": str(workdir),
        "TMPDIR": str(workdir),
        "TEMP": str(workdir),
        "TMP": str(workdir),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
        "LANG": "C.UTF-8",
    }
    try:
        proc = subprocess.run(
            [py, "-B", str(script_file)],
            cwd=str(workdir),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        out = (proc.stdout or "") + ("\n[STDERR]\n" + proc.stderr if proc.stderr else "")
        out = out.strip() or "(no stdout)"
        return f"exit_code={proc.returncode}\n{out[:5500]}"
    except subprocess.TimeoutExpired:
        return f"exit_code=124\nTimeoutExpired after {timeout_s}s"
    finally:
        script_file.unlink(missing_ok=True)


def _lake_overview(lake_dir: Path) -> str:
    files = sorted(p.relative_to(lake_dir).as_posix() for p in lake_dir.rglob("*") if p.is_file())
    shown = files[:40]
    more = f" ... (+{len(files) - 40} more files)" if len(files) > 40 else ""
    return ", ".join(shown) + more


def _ontology_preview(onto_dir: Path, onto_files: list[str]) -> str:
    if not onto_files:
        return "No ontology provided (`none`). Inspect `./lake/` directly via Python."
    chunks = [f"Ontology files in `./ontology/`: {', '.join(onto_files)}"]
    for fn in onto_files:
        txt = (onto_dir / fn).read_text(encoding="utf-8", errors="replace")
        chunks.append(f"--- ./ontology/{fn} (first 4500 chars; read full file via Python if truncated) ---\n{txt[:4500]}")
    return "\n\n".join(chunks)[:13000]


def _solve_batch(
    dataset: str,
    unit: str,
    batch_qs: list[dict],
    ontology_spec: str,
    t1_dir: Path,
    run_dir: Path,
    endpoint_url: str,
    max_turns: int = 8,
) -> dict:
    from dabstep_eval.llm import ChatClient

    if str(O) not in sys.path:
        sys.path.insert(0, str(O))
    os.environ["EOB_T1_DIR"] = str(t1_dir)
    os.environ["EOB_GOLD_DIR"] = str(FOLLOWUP / "OntologyBench-Data/gold-ontology")
    import importlib
    import eob_t2.agent_view as av
    av.T1 = Path(str(t1_dir))
    av.GOLD = FOLLOWUP / "OntologyBench-Data/gold-ontology"
    av._T1_INDEX = None

    rj_path = run_dir / "run.json"
    ans_dir = run_dir / "answers"
    if rj_path.is_file() and ans_dir.is_dir():
        rj = json.loads(rj_path.read_text(encoding="utf-8"))
        if rj.get("status") in ("ok", "partial") and rj.get("n_answer_files", 0) == len(batch_qs):
            return rj

    SCRATCH_T2.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f"t2_{dataset}_{unit}_", dir=str(SCRATCH_T2)))
    t0 = perf_counter()
    try:
        (work / "out").mkdir(parents=True, exist_ok=True)
        unit_lake = LAKES / dataset / unit
        # Read-only symlink or directory bind inside isolated scratch workdir
        os.symlink(unit_lake, work / "lake")

        onto_src, onto_status = av.resolve_ontology_dir(ontology_spec, dataset, unit)
        onto_files: list[str] = []
        if onto_src is not None:
            onto_files = av.export_agent_view(onto_src, work / "ontology", unit)

        tasks_payload = [
            {"id": q["qid"], "question": q["question"], "answer_type": q["answer_type"]}
            for q in batch_qs
        ]
        (work / "tasks.json").write_text(json.dumps(tasks_payload, ensure_ascii=False, indent=2), encoding="utf-8")

        sys_prompt = (
            "You are an expert enterprise data analyst answering questions over `./lake/` (read-only).\n"
            "Use `run_python` to inspect files, schemas, join keys, units, missing-value codes, and compute exact answers.\n"
            "For EVERY question in `./tasks.json`, write `./out/<qid>.json`:\n"
            '  {"id": "<qid>", "answer": <value>, "csv_file": "<qid>.csv (required when answer_type is table)", "notes": "..."}\n'
            "Format rules by `answer_type`:\n"
            "- `numeric_exact` / `numeric_approximate` / `scalar`: JSON number (or concise string if non-numeric). Follow requested rounding.\n"
            "- `string_exact` / `string_approximate`: single concise string.\n"
            "- `list_exact` / `list_approximate`: JSON array of numbers or strings.\n"
            "- `table`: write the full result table WITH HEADER ROW to `./out/<qid>.csv` AND set `\"csv_file\": \"<qid>.csv\"` in `./out/<qid>.json` "
            "(also set `\"answer\": {\"columns\": [...], \"rows\": [...]}`). Keep ONLY the columns requested by the question; do NOT round floats unless asked.\n"
            "When all `./out/<qid>.json` (and `.csv` for table questions) are verified on disk, reply `DONE`."
        )
        user_prompt = (
            f"Dataset: `{dataset}` | Data Lake Unit: `{unit}`\n"
            f"Files in `./lake/`: {_lake_overview(unit_lake)}\n\n"
            f"## Ontology Context\n{_ontology_preview(work / 'ontology', onto_files)}\n\n"
            f"## Questions (`./tasks.json`)\n{json.dumps(tasks_payload, ensure_ascii=False, indent=2)}"
        )

        client = ChatClient(endpoint_url=endpoint_url, enable_thinking=False, timeout=180.0)
        messages: list[dict] = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ]

        for turn in range(max_turns):
            resp = client.complete(messages, tools=[_TOOL_RUN_PYTHON], max_tokens=2048, temperature=0.0)
            if not resp["ok"]:
                break
            messages.append(resp["message"])
            tcalls = resp["tool_calls"]
            if not tcalls:
                missing_qids = [q["qid"] for q in batch_qs if not (work / "out" / f"{q['qid']}.json").is_file()]
                if not missing_qids:
                    break
                messages.append(
                    {
                        "role": "user",
                        "content": f"Missing output files for: {missing_qids}. Call `run_python` now to compute and write `./out/<qid>.json` (and `.csv` if table).",
                    }
                )
                continue

            for tc in tcalls:
                raw_args = (tc.get("function") or {}).get("arguments") or "{}"
                try:
                    fargs = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except Exception:
                    fargs = {}
                code = str(fargs.get("code") or "")
                obs = _exec_python_in_workdir(code, work)
                messages.append({"role": "tool", "tool_call_id": tc.get("id", f"tc_{turn}"), "content": obs})

        run_dir.mkdir(parents=True, exist_ok=True)
        if ans_dir.exists():
            shutil.rmtree(ans_dir)
        ans_dir.mkdir(parents=True, exist_ok=True)
        delivered = 0
        for q in batch_qs:
            jf = work / "out" / f"{q['qid']}.json"
            cf = work / "out" / f"{q['qid']}.csv"
            if jf.is_file():
                shutil.copy2(jf, ans_dir / jf.name)
                delivered += 1
            if cf.is_file():
                shutil.copy2(cf, ans_dir / cf.name)

        u = client.usage.to_dict()
        status = "ok" if delivered == len(batch_qs) else ("partial" if delivered > 0 else "no_output")
        rj = {
            "config": f"wgreact-qwen27b__{ontology_spec}",
            "method": "wgreact",
            "model": "qwen27b",
            "effort": "high",
            "dataset": dataset,
            "unit": unit,
            "ontology_spec": ontology_spec,
            "ontology_status": onto_status,
            "status": status,
            "audit_clean": True,
            "n_questions": len(batch_qs),
            "n_answer_files": delivered,
            "question_uids": [q["uid"] for q in batch_qs],
            "wall_seconds": round(perf_counter() - t0, 2),
            "usage_norm": {
                "input_total": u["prompt_tokens"],
                "input_uncached": u["prompt_tokens"],
                "cache_read": 0,
                "output_total": u["completion_tokens"],
                "model_calls": u["calls"],
                "cost_usd": 0.0,
            },
        }
        rj_path.write_text(json.dumps(rj, ensure_ascii=False, indent=2), encoding="utf-8")
        return rj
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main() -> None:
    if sys.prefix != str(BASE / ".venv") and PYTHON.is_file():
        os.execv(PYTHON, [str(PYTHON), "-B", "-m", "wg_experiments.runners.eval_27b_ob_t2", *sys.argv[1:]])
    dab_root = Path("/data/workspace/yanmy/decision_eval_20261208")
    if str(dab_root) not in sys.path:
        sys.path.insert(0, str(dab_root))

    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument(
        "--ontologies",
        nargs="+",
        default=["none", "pred:wg_27b_auto-qwen27b", "gold"],
    )
    ap.add_argument(
        "--t1-dir",
        type=Path,
        default=ROOT / "wg_experiments/results/v14_full_ob99/wg_27b_auto",
        help="T1 run directory containing summary.csv and runs/<cfg>/<ds>-<unit>/eob/",
    )
    ap.add_argument("--max-batch-size", type=int, default=3)
    ap.add_argument("--max-turns", type=int, default=8)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--base-url", default="auto")
    ap.add_argument("--runs-dir", type=Path, default=Path("/tmp/yanmy_wg_datasets/ob_t2_runs_v14"))
    ap.add_argument("--out-dir", type=Path, default=ROOT / "wg_experiments/results/v14_full_ob_t2_311")
    args = ap.parse_args()

    from witnessgraph.induction.client import endpoints
    route = endpoints(args.base_url)
    endpoint_url = route[0].rstrip("/") + "/chat/completions"

    questions = _load_blind_questions(smoke=args.smoke)
    by_unit: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for q in questions:
        by_unit[(q["dataset"], q["unit"])].append(q)

    jobs = []
    for (ds, unit), qs in sorted(by_unit.items()):
        qs.sort(key=lambda x: x["qid"])
        for off in range(0, len(qs), args.max_batch_size):
            batch = qs[off : off + args.max_batch_size]
            slug = f"{ds}-{unit}" + (f"__b{off // args.max_batch_size + 1:02d}" if len(qs) > args.max_batch_size else "")
            for onto in args.ontologies:
                arm_dir = f"wgreact-qwen27b__{onto.replace(':', '_')}"
                jobs.append((ds, unit, batch, onto, args.runs_dir / arm_dir / slug))

    print(f"OntologyBench T2: {len(questions)} questions -> {len(jobs)} unit-batches across {args.ontologies}", flush=True)
    args.runs_dir.mkdir(parents=True, exist_ok=True)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    done_cnt = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {
            pool.submit(_solve_batch, ds, unit, batch, onto, args.t1_dir, rdir, endpoint_url, args.max_turns): (ds, unit, onto)
            for (ds, unit, batch, onto, rdir) in jobs
        }
        for fut in as_completed(futs):
            rec = fut.result()
            with _LOCK:
                done_cnt += 1
                if done_cnt % 10 == 0 or done_cnt == len(jobs):
                    print(f"[T2] completed {done_cnt}/{len(jobs)} batches (last: {rec['ontology_spec']} {rec['dataset']}/{rec['unit']} -> {rec['n_answer_files']}/{rec['n_questions']})", flush=True)

    # Official evaluation via unmodified OntologyBench harness
    py = str(AGENT_PY if AGENT_PY.is_file() else PYTHON)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(O)
    subprocess.run(
        [py, "-B", "-m", "eob_t2.evaluate", "--runs-dir", str(args.runs_dir), "--questions", str(T2_GOLD_QUESTIONS)],
        env=env,
        check=True,
    )
    off_proc = subprocess.run(
        [py, "-B", str(O / "scripts/score_t2_official.py"), "--eval-jsonl", str(args.runs_dir / "eval.jsonl"), "--baseline", "none"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    shutil.copy2(args.runs_dir / "eval.jsonl", args.out_dir / "eval.jsonl")
    shutil.copy2(args.runs_dir / "summary.md", args.out_dir / "summary.md")
    (args.out_dir / "official_paired_report.txt").write_text(off_proc.stdout, encoding="utf-8")
    save(
        args.out_dir / "summary.json",
        {
            "n_questions": len(questions),
            "ontologies": args.ontologies,
            "t1_dir": str(args.t1_dir),
            "summary_md": (args.runs_dir / "summary.md").read_text(encoding="utf-8"),
            "official_paired_report": off_proc.stdout,
        },
    )
    print(off_proc.stdout)


if __name__ == "__main__":
    main()
