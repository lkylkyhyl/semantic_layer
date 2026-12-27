"""Full OntologyBench Task T2 (311 audited downstream QA tasks across 94 lakes) controlled 27B evaluation.

Protocol guarantees:
1. Blind question input: reads ONLY `questions_blind.jsonl` during solving (hard assertion against any GT keys).
2. Symmetric single-question protocol (`--max-batch-size 1`, `max_turns=8`, plus identical final-turn output-file
   guard across `none`, `pred:wg_27b_auto-qwen27b`, and `gold`) so multi-question lakes in FDABench/KramaBench
   never starve later questions of turns.
3. Complete structured Ossie YAML preview: parses all 3 YAML files (`semantic_model.yaml`, `ontology.yaml`,
   `mapping.yaml`) identically for `pred` and `gold` instead of truncating raw YAML at char 4500, surfacing all
   datasets (raw paths, parse hints, PKs/unique keys, PERIOD/TRANSPOSE layout views, field units/labels/NA codes),
   all relationships (with exact vs PARTIAL_REF distinction and automatic Chasm/Fan-Out warnings), and metrics.
4. Unmodified official scoring: invokes `eob_t2.evaluate` and `score_t2_official.py` (10,000-permutation paired test).
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from threading import Lock
from time import perf_counter
import yaml

from ..validation.isolated import ROOT
from ..validation.official import BASE, FOLLOWUP, LAKES, O
from .phase3 import PYTHON, save

T2_BLIND = FOLLOWUP / "OntologyBench-Data/downstream/questions_blind.jsonl"
T2_GOLD_QUESTIONS = FOLLOWUP / "OntologyBench-Data/downstream/questions.jsonl"
AGENT_PY = FOLLOWUP / ".home/envs/agent/bin/python"
SCRATCH_T2 = Path("/tmp/yanmy_wg_datasets/ob_t2_work")
_LOCK = Lock()

_MEASURE_WORDS = {
    "amount", "amt", "price", "cost", "total", "sum", "count", "cnt", "num", "qty", "quantity",
    "score", "points", "pts", "runs", "wickets", "lost", "won", "wins", "losses", "goals",
    "assists", "minutes", "seconds", "rank", "rating", "age", "weight", "height", "level",
    "rate", "ratio", "pct", "percent", "salary", "revenue", "profit", "value", "volume",
}
_ID_SUFFIXES = ("id", "_key", "_code", "_no", "_num", "uuid", "guid", "_ref", "_fk", "_pk", "code", "key")


def _load_blind_questions(smoke: bool = False) -> list[dict]:
    rows = [json.loads(line) for line in T2_BLIND.read_text(encoding="utf-8").splitlines() if line.strip()]
    for r in rows:
        if {"gt", "gt_tables", "gt_files", "gt_variants", "orig_gt"} & r.keys():
            raise PermissionError("Ground-truth field detected in blind T2 file!")
    if smoke:
        picked = [r for r in rows if r["qid"] in ("106024162", "107951886")]
        if len(picked) < 2:
            picked = rows[:2]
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
    shown = files[:45]
    more = f" ... (+{len(files) - 45} more files)" if len(files) > 45 else ""
    return ", ".join(shown) + more


def _parse_eob_ext(obj: dict) -> dict:
    for item in (obj.get("custom_extensions") or ()):
        if isinstance(item, dict) and item.get("vendor_name") == "EOB":
            raw = item.get("data")
            if isinstance(raw, dict):
                return raw
            if isinstance(raw, str):
                try:
                    return json.loads(raw)
                except Exception:
                    return {}
    return {}


def _toks(name: str) -> set[str]:
    parts = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name)).lower()
    return {t for t in re.split(r"[^a-z0-9]+", parts) if t}


def _ontology_preview(onto_dir: Path, onto_files: list[str], question_text: str = "") -> str:
    """Symmetric structured digest of Ossie semantic_model + ontology + mapping YAMLs."""
    if not onto_files:
        return "No ontology provided (`none`). Inspect `./lake/` directly via Python."

    sm_doc, on_doc, mp_doc = {}, {}, {}
    for fn in onto_files:
        p = onto_dir / fn
        if not p.is_file():
            continue
        try:
            loaded = yaml.safe_load(p.read_text(encoding="utf-8", errors="replace")) or {}
        except Exception:
            loaded = {}
        if not isinstance(loaded, dict):
            continue
        if "semantic_model" in fn:
            sm_doc = loaded
        elif "ontology" in fn:
            on_doc = loaded
        elif "mapping" in fn:
            mp_doc = loaded

    q_toks = _toks(question_text)
    sections = [f"Ontology YAML files in `./ontology/`: {', '.join(onto_files)} (full structured digest below; inspect `./ontology/` in Python if needed)"]

    if sm_doc.get("ai_context") or sm_doc.get("description"):
        ctx = sm_doc.get("ai_context") or sm_doc.get("description")
        sections.append(f"### Global Notes\n{str(ctx)[:800]}")

    # 1. Datasets, Raw File Paths, Grains/PKs, Layout Unpivots, and Field Semantics
    datasets = sm_doc.get("datasets") or []
    ds_uks: dict[str, set[tuple[str, ...]]] = defaultdict(set)

    def _ds_score(ds: dict) -> tuple[int, str]:
        nm = str(ds.get("name") or "")
        ext = _parse_eob_ext(ds)
        rpath = str((ext.get("raw") or {}).get("path") or "")
        hit = 2 if (nm.lower() in question_text.lower()) else (1 if ((_toks(nm) | _toks(rpath)) & q_toks) else 0)
        is_layout = 1 if ext.get("logical_layout") else 0
        return (-(hit + is_layout), nm)

    ds_lines = []
    layout_lines = []
    field_sem_lines = []

    for ds in sorted(datasets, key=_ds_score):
        nm = str(ds.get("name") or "")
        ext = _parse_eob_ext(ds)
        raw_info = ext.get("raw") or {}
        rpath = raw_info.get("path") or ""
        sheet = raw_info.get("sheet") or (ext.get("parse") or {}).get("sheet") or ""
        pks = []
        if ds.get("primary_key"):
            pk = ds["primary_key"] if isinstance(ds["primary_key"], list) else [ds["primary_key"]]
            pks.append(pk)
            ds_uks[nm].add(tuple(str(x) for x in pk))
        for uk in (ds.get("unique_keys") or ()):
            uk_l = uk if isinstance(uk, list) else [uk]
            if uk_l not in pks:
                pks.append(uk_l)
            ds_uks[nm].add(tuple(str(x) for x in uk_l))

        fnames = [str(f.get("name") or "") for f in (ds.get("fields") or ()) if isinstance(f, dict)]
        ll = ext.get("logical_layout")
        if isinstance(ll, dict) and ll.get("kind") in ("PERIOD", "TRANSPOSE"):
            lkind = ll["kind"]
            labels = ll.get("label_text") or []
            lbl_preview = f"{labels[0]} .. {labels[-1]} ({len(labels)} periods)" if len(labels) >= 2 else str(labels[:4])
            layout_lines.append(
                f"- **Logical {lkind} View `{nm}`**: wide/transposed columns represent `{lbl_preview}` -> unpivoted fields `{fnames[:8]}`. "
                f"When answering per-date/period/entity questions, melt/unpivot the wide columns into long rows rather than returning wide rows!"
            )
            continue

        loc = f"`./lake/{rpath}`" + (f" [sheet={sheet}]" if sheet else "") if rpath else f"SQL=`{str(ds.get('source',''))[:100]}`"
        pk_str = ("; ".join("(" + ", ".join(str(c) for c in k) + ")" for k in pks[:2])) if pks else "none verified (check duplicates before joining)"
        parse_info = ext.get("parse") or {}
        p_notes = []
        if parse_info.get("delimiter") and parse_info.get("delimiter") != ",":
            p_notes.append(f"sep={repr(parse_info['delimiter'])}")
        if parse_info.get("skip_rows"):
            p_notes.append(f"skip_rows={parse_info['skip_rows']}")
        p_note_s = f" ({', '.join(p_notes)})" if p_notes else ""
        cols_preview = ", ".join(fnames[:14]) + (f", ... (+{len(fnames)-14} cols)" if len(fnames) > 14 else "")
        desc_s = ""
        if ds.get("ai_context"):
            desc_s = f" | Note: {str(ds['ai_context'])[:180]}"
        elif ds.get("description"):
            desc_s = f" | {str(ds['description'])[:120]}"
        ds_lines.append(f"- `{nm}` -> {loc}{p_note_s} | Key/Grain: `{pk_str}` | Cols: [{cols_preview}]{desc_s}")

        for f in (ds.get("fields") or ()):
            if not isinstance(f, dict):
                continue
            fext = _parse_eob_ext(f)
            fmeta = []
            if fext.get("unit") or f.get("unit"):
                fmeta.append(f"unit={fext.get('unit') or f.get('unit')}")
            if fext.get("na_values"):
                fmeta.append(f"na_values={fext['na_values']}")
            if fext.get("value_labels"):
                fmeta.append(f"labels={str(fext['value_labels'])[:120]}")
            if f.get("ai_context"):
                fmeta.append(str(f["ai_context"])[:140])
            if fmeta:
                field_sem_lines.append(f"- `{nm}.{f.get('name')}`: {'; '.join(fmeta)}")

    if layout_lines:
        sections.append("### 1. Non-Normalized Wide / Transposed Table Alerts\n" + "\n".join(layout_lines[:10]))
    if ds_lines:
        sections.append("### 2. Datasets, File Paths & Verified Grains\n" + "\n".join(ds_lines[:35]))
    if field_sem_lines:
        sections.append("### 3. Field Units, Missing-Value Sentinels & Value Labels\n" + "\n".join(field_sem_lines[:25]))

    # 2. Relationships / Joins + Spurious Measure-Join Filter + Chasm / Non-Unique Fan-Out Warnings
    rels = sm_doc.get("relationships") or sm_doc.get("joins") or []
    exact_j_lines = []
    partial_j_lines = []
    by_target: dict[tuple[str, tuple[str, ...]], list[str]] = defaultdict(list)
    non_uk_warnings = []

    for r in rels:
        if not isinstance(r, dict):
            continue
        ft = str(r.get("from") or r.get("left") or "")
        tt = str(r.get("to") or r.get("right") or "")
        fcs = [str(c) for c in (r.get("from_columns") or r.get("left_columns") or ())]
        tcs = [str(c) for c in (r.get("to_columns") or r.get("right_columns") or ())]
        if not (ft and tt and fcs and tcs):
            continue
        rext = _parse_eob_ext(r)
        card = str(rext.get("cardinality") or r.get("cardinality") or "many_to_one")
        ref_kind = str(rext.get("reference_kind") or "")
        orphans = rext.get("orphans", 0) or 0
        cov = rext.get("coverage")
        ai_inst = ""
        if isinstance(r.get("ai_context"), dict) and r["ai_context"].get("instructions"):
            ai_inst = f" — Note: {str(r['ai_context']['instructions'])[:200]}"
        elif r.get("ai_context"):
            ai_inst = f" — Note: {str(r['ai_context'])[:200]}"

        # Check if measure-like column coincidentally matched an unrelated surrogate `id`
        sc, dc = fcs[0].lower(), tcs[0].lower()
        sc_toks = _toks(sc)
        dst_toks = _toks(tt) | _toks(dc)
        has_id_cue = sc == dc or sc.endswith(_ID_SUFFIXES) or ("id" in sc_toks) or bool(sc_toks & (dst_toks - {"id", "key", "table", "data"}))
        is_suspicious_measure = len(fcs) == 1 and ((bool(sc_toks & _MEASURE_WORDS) and not has_id_cue) or (dc == "id" and not has_id_cue and ref_kind == "PARTIAL_REF"))
        if is_suspicious_measure and not ai_inst:
            continue

        fc_s, tc_s = ", ".join(fcs), ", ".join(tcs)
        if ref_kind == "PARTIAL_REF" or (isinstance(cov, (int, float)) and cov < 0.999) or orphans:
            cov_s = f"cov={cov:.3f}, orphans={orphans}" if isinstance(cov, (int, float)) else f"orphans={orphans}"
            partial_j_lines.append(f"- `{ft}({fc_s})` -> `{tt}({tc_s})` [{card}, partial {cov_s}: prefer LEFT JOIN or verify overlap]{ai_inst}")
        else:
            exact_j_lines.append(f"- `{ft}({fc_s})` -> `{tt}({tc_s})` [{card}]{ai_inst}")

        if "many" in card or "N" in card:
            by_target[(tt, tuple(tcs))].append(ft)
        if ds_uks.get(tt) and tuple(tcs) not in ds_uks[tt] and not ai_inst:
            non_uk_warnings.append(f"- `{tt}({tc_s})` is NOT a verified unique key of `{tt}` — check/deduplicate `{tt}` on `({tc_s})` to avoid duplicate fan-out!")

    if exact_j_lines or partial_j_lines:
        j_block = exact_j_lines[:28] + partial_j_lines[:10]
        sections.append("### 4. Verified Cross-Table Join Paths\n" + "\n".join(j_block))

    fanout_warns = []
    for (ptbl, pcols), children in sorted(by_target.items()):
        dch = sorted(set(children) - {ptbl})
        if len(dch) >= 2:
            pcol_s = ", ".join(pcols)
            fanout_warns.append(
                f"- CHASM TRAP on `{ptbl}({pcol_s})`: `{', '.join(dch[:6])}` are ALL many-to-one detail tables of `{ptbl}`. "
                f"Pre-aggregate or deduplicate each detail table by `({pcol_s})` BEFORE joining them!"
            )
    all_warns = fanout_warns[:6] + list(dict.fromkeys(non_uk_warnings))[:6]
    if all_warns:
        sections.append("### 5. Join Fan-Out & Grain Warnings\n" + "\n".join(all_warns))

    # 3. Metrics & Conditional Mappings
    metrics = sm_doc.get("metrics") or []
    conds = _parse_eob_ext(mp_doc).get("conditional_mappings") or mp_doc.get("conditional_mappings") or []
    m_lines = []
    for m in metrics[:12]:
        if isinstance(m, dict):
            m_lines.append(f"- Metric `{m.get('name')}`: `{m.get('expression') or m.get('sql') or m}`")
    for cm in conds[:8]:
        if isinstance(cm, dict):
            m_lines.append(f"- Conditional `{cm.get('target') or cm.get('concept')}`: `{str(cm)[:180]}`")
    if m_lines:
        sections.append("### 6. Defined Metrics & Conditional Mappings\n" + "\n".join(m_lines))

    return "\n\n".join(sections)[:10500]


def _token_counts(response: dict) -> tuple[int, int]:
    """ChatClient returns flat counts. Also accept an OpenAI-style usage object."""
    usage = response.get("usage") or {}
    return (
        int(response.get("prompt_tokens", usage.get("prompt_tokens")) or 0),
        int(response.get("completion_tokens", usage.get("completion_tokens")) or 0),
    )


def _completed_batch(run_dir: Path, batch_qs: list[dict], ontology_spec: str, max_turns: int) -> dict | None:
    """Resume intact outcomes, including a model that used its whole budget without answering."""
    answers = run_dir / "answers"
    if not answers.is_dir():
        return None
    try:
        rec = json.loads((run_dir / "run.json").read_bytes())
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    uids = [f"{q['dataset']}/{q['unit']}/{q['qid']}" for q in batch_qs]
    if rec.get("question_uids") != uids or rec.get("ontology_spec") != ontology_spec:
        raise ValueError(f"T2 checkpoint belongs to a different batch or ontology: {run_dir}")
    delivered = sum((answers / f"{q['qid']}.json").is_file() for q in batch_qs)
    if rec.get("n_questions") != len(uids) or rec.get("n_answer_files") != delivered:
        return None
    if rec.get("status") == "ok" and delivered == len(uids):
        return rec
    # A final write attempt follows the ordinary turns. Only preserve a missing
    # answer if we can distinguish budget exhaustion from a failed request.
    usage = rec.get("usage") or {}
    if (rec.get("status") in ("no_output", "partial") and
            usage.get("calls") == max_turns + 1 and usage.get("failed_calls") == 0):
        return rec
    return None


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
    import eob_t2.agent_view as av
    av.T1 = Path(str(t1_dir))
    av.GOLD = FOLLOWUP / "OntologyBench-Data/gold-ontology"
    av._T1_INDEX = None

    ans_dir = run_dir / "answers"
    cached = _completed_batch(run_dir, batch_qs, ontology_spec, max_turns)
    if cached is not None:
        return cached

    SCRATCH_T2.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f"t2_{dataset}_{unit}_", dir=str(SCRATCH_T2)))
    t0 = perf_counter()
    try:
        (work / "out").mkdir(parents=True, exist_ok=True)
        unit_lake = LAKES / dataset / unit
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
        combined_q_text = " ".join(q["question"] for q in batch_qs)

        sys_prompt = (
            "You are an expert enterprise data analyst answering questions over `./lake/` (read-only).\n"
            "Use `run_python` to inspect files, schemas, string/currency formatting, join keys, fan-out/duplicates, and compute exact answers.\n"
            "For EVERY question in `./tasks.json`, you MUST write `./out/<qid>.json`:\n"
            '  {"id": "<qid>", "answer": <value>, "csv_file": "<qid>.csv (required when answer_type is table)", "notes": "..."}\n'
            "Format rules by `answer_type`:\n"
            "- `numeric_exact` / `numeric_approximate` / `scalar`: JSON float/int number (strip currency symbols/commas before numeric aggregation; follow requested rounding).\n"
            "- `string_exact` / `string_approximate`: single concise string.\n"
            "- `list_exact` / `list_approximate`: JSON array of numbers or strings.\n"
            "- `table`: write the full result table WITH HEADER ROW to `./out/<qid>.csv` AND set `\"csv_file\": \"<qid>.csv\"` in `./out/<qid>.json` "
            "(also set `\"answer\": {\"columns\": [...], \"rows\": [...]}`). Keep ONLY the columns requested by the question; for wide date/year tables, unpivot into long rows when the question asks for values per date/year.\n"
            "Always write `./out/<qid>.json` (and `.csv` for table questions) in Python as soon as you compute the verified result, then reply `DONE`."
        )
        user_prompt = (
            f"Dataset: `{dataset}` | Data Lake Unit: `{unit}`\n"
            f"Files in `./lake/`: {_lake_overview(unit_lake)}\n\n"
            f"## Ontology Context\n{_ontology_preview(work / 'ontology', onto_files, combined_q_text)}\n\n"
            f"## Question (`./tasks.json`)\n{json.dumps(tasks_payload, ensure_ascii=False, indent=2)}"
        )

        client = ChatClient(endpoint_url=endpoint_url, enable_thinking=False, timeout=180.0)
        messages: list[dict] = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ]

        total_in = 0
        total_out = 0
        calls = 0
        failed_calls = 0

        def _missing_outputs() -> list[str]:
            miss = []
            for q in batch_qs:
                jf = work / "out" / f"{q['qid']}.json"
                cf = work / "out" / f"{q['qid']}.csv"
                if not jf.is_file() or (q.get("answer_type") == "table" and not cf.is_file()):
                    miss.append(q["qid"])
            return miss

        for turn in range(max_turns):
            resp = client.complete(messages, tools=[_TOOL_RUN_PYTHON], max_tokens=2048, temperature=0.0)
            calls += 1
            prompt, completion = _token_counts(resp)
            total_in += prompt
            total_out += completion
            if not resp["ok"]:
                failed_calls += 1
                break
            messages.append(resp["message"])
            tcalls = resp["tool_calls"]
            if not tcalls:
                missing_qids = _missing_outputs()
                if not missing_qids:
                    break
                messages.append(
                    {
                        "role": "user",
                        "content": f"Missing output files for: {missing_qids}. Call `run_python` immediately to write `./out/<qid>.json` (and `./out/<qid>.csv` if answer_type is 'table').",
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

        # Symmetric final-turn forced write guard if turn budget exhausted before writing ./out/<qid>.json
        missing_end = _missing_outputs()
        if missing_end:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"FINAL STEP: Output files for {missing_end} are still missing on disk! "
                        "Immediately call `run_python` to compute and write `./out/<qid>.json` "
                        "(and `./out/<qid>.csv` with header if `answer_type == 'table'`) using everything you discovered so far."
                    ),
                }
            )
            resp = client.complete(messages, tools=[_TOOL_RUN_PYTHON], max_tokens=2048, temperature=0.0)
            calls += 1
            prompt, completion = _token_counts(resp)
            total_in += prompt
            total_out += completion
            failed_calls += int(not resp.get("ok"))
            if resp.get("ok"):
                for tc in (resp.get("tool_calls") or []):
                    raw_args = (tc.get("function") or {}).get("arguments") or "{}"
                    try:
                        fargs = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    except Exception:
                        fargs = {}
                    code = str(fargs.get("code") or "")
                    if code:
                        _exec_python_in_workdir(code, work)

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

        status = "ok" if delivered == len(batch_qs) else ("partial" if delivered > 0 else "no_output")
        wall_val = round(perf_counter() - t0, 2)
        rec = {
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
            "question_uids": [f"{q['dataset']}/{q['unit']}/{q['qid']}" for q in batch_qs],
            "wall_s": wall_val,
            "wall_seconds": wall_val,
            "usage": {
                "input_tokens": total_in,
                "uncached_input_tokens": total_in,
                "output_tokens": total_out,
                "calls": calls,
                "failed_calls": failed_calls,
            },
            "usage_norm": {
                "input_total": total_in,
                "input_uncached": total_in,
                "cache_read": 0,
                "output_total": total_out,
                "model_calls": calls,
                "cost_usd": 0.0,
            },
        }
        save(run_dir / "run.json", rec)
        return rec
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main() -> None:
    if sys.prefix != str(BASE / ".venv") and PYTHON.is_file():
        os.execv(PYTHON, [str(PYTHON), "-B", "-m", "wg_experiments.runners.eval_27b_ob_t2", *sys.argv[1:]])
    if str(BASE) not in sys.path:
        sys.path.insert(0, str(BASE))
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
    )
    ap.add_argument("--max-batch-size", type=int, default=1)
    ap.add_argument("--max-turns", type=int, default=8)
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--base-url", default="auto")
    ap.add_argument("--runs-dir", type=Path, default=Path("/tmp/yanmy_wg_datasets/ob_t2_runs_v14_v2"))
    ap.add_argument("--out-dir", type=Path, default=ROOT / "wg_experiments/results/v14_full_ob_t2_311_v2")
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
                if done_cnt % 25 == 0 or done_cnt == len(jobs):
                    print(f"[T2] completed {done_cnt}/{len(jobs)} jobs (last: {rec['ontology_spec']} {rec['dataset']}/{rec['unit']} -> {rec['n_answer_files']}/{rec['n_questions']})", flush=True)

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
