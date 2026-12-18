"""Full Burr (SIGMOD 2026) benchmark harness for the 3 unified Qwen3.8-27B baselines.

Covers ALL 58 Burr scenarios:
- 4 real-world databases: `iswc`, `mondial` (FK), `npd` (original), `rba` (SAP enterprise)
- 54 unique micro-benchmark scenarios across all 8 modeling categories

Baselines (all routed strictly to free 4-port Qwen3.8-27B LB http://127.0.0.1:18188):
1. `coding_agent_27b`: Landlock-sandboxed official `claude-qwen27b` given read-only packaged scenario
   (`schema.sql` + table CSVs, ZERO GT) + Burr JSON mapping format spec + syntax-only validator.
2. `ogda_27b`: Official `ogda build` (`ogda-ossie-adapted` + OB patches) over packaged scenario lake,
   deterministically compiled to Burr JSON via `ossie_to_burr_json`.
3. `evo_coldstart_27b`: Official cold-start synthetic-workload `EvoOntology-Builder` (`limit=12`) over
   packaged scenario lake, deterministically compiled to Burr JSON via `evo_to_burr_json`.

Scoring:
- Uses Burr's exact official `JsonMapping` -> `D2RQMapping` -> `MappingBasedPrecision/Recall/F1`
  and `NameBasedPrecision/Recall/F1` across Class (C), Relation (R), and Attribute (A).
- Pure Python, zero Postgres server required, zero modifications to Burr repo, thread-safe temp CWD.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .common import (
    DEFAULT_LB_BASE_URL, DEFAULT_MODEL, PROJECT, assert_clean_builder_workspace, atomic_json,
    child_env, fresh_attempt, local_tmp, project_output, read_records, require_lb, sha256_file, stop_group,
)
from .converters import (
    TableDDL,
    evo_to_burr_json,
    export_burr_scenario_lake,
    ossie_to_burr_json,
)
from .evo_coldstart_builder import build_evo_unit
from .nothink_proxy import NoThinkProxy, require_model_route
from .ob_harness import (
    AGENT_PY,
    CLAUDE_QWEN27B_BIN,
    EVO_REPO_DEFAULT,
    OB_FOLLOWUP_ROOT,
    OB_HARNESS,
    OB_T1_HOME,
    write_isolated_models_yaml,
)

BURR_REPO_DEFAULT = Path(
    os.environ.get("WG_BURR_REPO", "/data/workspace/yanmy/ontologybench_followup/benchmarks_inspect/Burr")
)

_LOG_LOCK = threading.Lock()


@dataclass(frozen=True)
class BurrScenario:
    scenario_id: str
    split: str  # "real_world" | "micro"
    category: str
    sql_rel: str
    schema_rel: str | None
    gt_rel: str
    meta_rel: str


def discover_burr_scenarios(burr_root: Path = BURR_REPO_DEFAULT) -> list[BurrScenario]:
    """Deterministically discover the exact 4 real-world DBs + 54 unique micro-benchmark scenarios."""
    burr_root = Path(burr_root).resolve()
    scenarios: list[BurrScenario] = []

    # 1. Exact 4 real-world databases from Burr config_template.py
    rw_defs = [
        ("real_world__iswc", "iswc", "real-world/iswc/real_world__iswc__original.sql", None, "real-world/iswc/groundtruth.ttl", "real-world/iswc/meta.json"),
        ("real_world__mondial", "mondial", "real-world/mondial/real_world__mondial__fk.sql", "real-world/mondial/schema_pg_fks.sql", "real-world/mondial/mappings", "real-world/mondial/mappings/meta.json"),
        ("real_world__npd", "npd", "real-world/npd_factpages/real_world__npd__original_2.sql", "real-world/npd_factpages/schema_real_world__npd__original.sql", "real-world/npd_factpages/map_d2rq.ttl", "real-world/npd_factpages/meta.json"),
        ("real_world__rba", "rba", "real-world/rba/create.sql", None, "real-world/rba/mappings", "real-world/rba/mappings/meta.json"),
    ]
    for sid, cat, sql_rel, schema_rel, gt_rel, meta_rel in rw_defs:
        if (burr_root / sql_rel).exists() and (burr_root / gt_rel).exists():
            scenarios.append(
                BurrScenario(
                    scenario_id=sid,
                    split="real_world",
                    category=cat,
                    sql_rel=sql_rel,
                    schema_rel=schema_rel,
                    gt_rel=gt_rel,
                    meta_rel=meta_rel,
                )
            )

    # 2. Exact deduplicated 54 micro-benchmark scenarios (every folder with both schema.sql and mapping.json)
    seen_sql: set[Path] = set()
    base_meta = "evaluator/mapping_parser/d2rq_mapping/base_meta.json"
    for mp in sorted(burr_root.glob("micro_benchmark/**/mapping.json")):
        sql_p = mp.parent / "schema.sql"
        if not sql_p.is_file():
            continue
        r_sql = sql_p.resolve()
        if r_sql in seen_sql:
            continue
        seen_sql.add(r_sql)
        rel_dir = mp.parent.relative_to(burr_root / "micro_benchmark").as_posix()
        cat = rel_dir.split("/", 1)[0]
        sid = "micro__" + rel_dir.replace("/", "__")
        scenarios.append(
            BurrScenario(
                scenario_id=sid,
                split="micro",
                category=cat,
                sql_rel=sql_p.relative_to(burr_root).as_posix(),
                schema_rel=None,
                gt_rel=mp.relative_to(burr_root).as_posix(),
                meta_rel=base_meta,
            )
        )
    return scenarios


def _ensure_wandb_noop() -> None:
    """Ensure Burr's `import wandb` works offline with zero telemetry even if wandb is not installed."""
    os.environ["WANDB_MODE"] = "disabled"
    if "wandb" not in sys.modules:
        try:
            import wandb  # noqa: F401
        except ImportError:
            stub = types.ModuleType("wandb")
            stub.init = lambda *a, **kw: None  # type: ignore[attr-defined]
            stub.log = lambda *a, **kw: None  # type: ignore[attr-defined]
            stub.save = lambda *a, **kw: None  # type: ignore[attr-defined]
            sys.modules["wandb"] = stub


def _load_burr_gt_mapping(burr_root: Path, sc: BurrScenario):
    from evaluator.mapping_parser.mapping import D2RQMapping, JsonMapping  # type: ignore[import-not-found]

    meta = json.loads((burr_root / sc.meta_rel).read_text(encoding="utf-8"))
    gt_path = burr_root / sc.gt_rel
    if gt_path.is_file() and gt_path.suffix == ".json":
        data = json.loads(gt_path.read_text(encoding="utf-8"))
        return JsonMapping(data, sc.scenario_id, meta).to_D2RQ_Mapping(), meta
    if gt_path.is_file() and gt_path.suffix == ".ttl":
        return D2RQMapping(str(gt_path), sc.scenario_id, meta), meta
    if gt_path.is_dir():
        merged: dict[str, Any] = {}
        for fn in sorted(os.listdir(gt_path)):
            if fn.endswith(".json") and fn != "meta.json":
                data = json.loads((gt_path / fn).read_text(encoding="utf-8"))
                for k, v in data.items():
                    if k in merged and isinstance(v, list) and isinstance(merged[k], list):
                        merged[k].extend(v)
                    elif k in merged and isinstance(v, dict) and isinstance(merged[k], dict):
                        merged[k].update(v)
                    else:
                        merged[k] = v
        return JsonMapping(merged, sc.scenario_id, meta).to_D2RQ_Mapping(), meta
    raise ValueError(f"Unsupported Burr GT path: {gt_path}")


def _failed_score(reason: str) -> dict[str, Any]:
    keys = [f"{k}_{metric}" for k in ("cls", "rel", "attr") for metric in ("precision", "recall", "f1")]
    zero = dict.fromkeys([*keys, "macro_f1"], 0.0)
    return {"valid": False, "error": reason[:500], "mapping_based": zero, "name_based": zero.copy()}


def score_burr_prediction(burr_root: Path, sc: BurrScenario, pred_json: dict[str, Any]) -> dict[str, Any]:
    """Keep Burr's relative templates, cwd and generated TTL files private to a short-lived process."""
    env = child_env()
    env["PYTHONPATH"] = str(PROJECT)
    with tempfile.TemporaryDirectory(prefix="burr_score_", dir=local_tmp()) as tmp:
        root = burr_root.resolve()
        os.symlink(root/"evaluator", Path(tmp)/"evaluator", target_is_directory=True)
        proc = subprocess.run(
            [sys.executable, "-B", "-c", "from baselines_eval.burr_harness import _score_worker; _score_worker()"],
            cwd=tmp, env=env, input=json.dumps([str(root), vars(sc), pred_json]),
            text=True, capture_output=True, timeout=600, check=True,
        )
        return json.loads(proc.stdout)


def _score_worker():
    import contextlib
    root, data, pred = json.load(sys.stdin)
    with open(os.devnull, "w") as null, contextlib.redirect_stdout(null):
        score = _official_score(Path(root), BurrScenario(**data), pred)
    print(json.dumps(score))


def _official_score(burr_root: Path, sc: BurrScenario, pred_json: dict[str, Any]) -> dict[str, Any]:
    _ensure_wandb_noop()
    burr_root = Path(burr_root).resolve()
    if str(burr_root) not in sys.path:
        sys.path.insert(0, str(burr_root))

    from evaluator.mapping_parser.mapping import JsonMapping  # type: ignore[import-not-found]
    from evaluator.metrics.mapping_based import MappingBasedPrecision, MappingBasedRecall  # type: ignore[import-not-found]
    from evaluator.metrics.metric import F1Score  # type: ignore[import-not-found]
    from evaluator.metrics.name_based import NameBasedPrecision, NameBasedRecall  # type: ignore[import-not-found]

    gt_d2rq, meta = _load_burr_gt_mapping(burr_root, sc)
    try:
        clean_pred = {
            "classes": list(pred_json.get("classes") or []),
            "object_properties": list(pred_json.get("object_properties") or []),
            "data_properties": list(pred_json.get("data_properties") or []),
        }
        if "translation_tables" in pred_json:
            clean_pred["translation_tables"] = list(pred_json["translation_tables"] or [])
        pred_d2rq = JsonMapping(clean_pred, sc.scenario_id, meta).to_D2RQ_Mapping()

        def _calc(P_cls, R_cls):
            cp = P_cls()(gt_d2rq.get_classes(), pred_d2rq.get_classes())
            cr = R_cls()(gt_d2rq.get_classes(), pred_d2rq.get_classes())
            cf = F1Score()(cp, cr)
            rp = P_cls()(gt_d2rq.get_relations(), pred_d2rq.get_relations())
            rr = R_cls()(gt_d2rq.get_relations(), pred_d2rq.get_relations())
            rf = F1Score()(rp, rr)
            ap = P_cls()(gt_d2rq.get_attributes(), pred_d2rq.get_attributes())
            ar = R_cls()(gt_d2rq.get_attributes(), pred_d2rq.get_attributes())
            af = F1Score()(ap, ar)
            return {
                "cls_precision": round(float(cp), 4),
                "cls_recall": round(float(cr), 4),
                "cls_f1": round(float(cf), 4),
                "rel_precision": round(float(rp), 4),
                "rel_recall": round(float(rr), 4),
                "rel_f1": round(float(rf), 4),
                "attr_precision": round(float(ap), 4),
                "attr_recall": round(float(ar), 4),
                "attr_f1": round(float(af), 4),
                "macro_f1": round((float(cf) + float(rf) + float(af)) / 3.0, 4),
            }

        return {
            "valid": True,
            "gt_counts": {
                "classes": len(gt_d2rq.get_classes()),
                "relations": len(gt_d2rq.get_relations()),
                "attributes": len(gt_d2rq.get_attributes()),
            },
            "pred_counts": {
                "classes": len(pred_d2rq.get_classes()),
                "relations": len(pred_d2rq.get_relations()),
                "attributes": len(pred_d2rq.get_attributes()),
            },
            "mapping_based": _calc(MappingBasedPrecision, MappingBasedRecall),
            "name_based": _calc(NameBasedPrecision, NameBasedRecall),
        }
    except Exception as exc:
        return _failed_score(f"{type(exc).__name__}: {exc}")


_BURR_AGENT_GUIDE = """\
# Burr RDB-to-Ontology JSON Mapping Specification

You must analyze the relational database in `./lake/` (`schema.sql` and any table `.csv` files) and write
a complete, accurate ontology mapping to `./out/mapping.json`.

## Output JSON Format (`./out/mapping.json`)
```json
{
  "classes": [
    {
      "name": "Movie",
      "class": "Movie",
      "id": "movie/@@movie.id@@",
      "condition": ["optional SQL WHERE predicate, e.g. person.is_reviewer = true"],
      "subClassOf": ["OptionalParentClass"]
    }
  ],
  "object_properties": [
    {
      "property": "directed",
      "belongsToClassMap": "Director",
      "refersToClassMap": "Movie",
      "join": ["movie.director = director.id"],
      "condition": ["optional SQL WHERE condition"]
    }
  ],
  "data_properties": [
    {
      "property": "title",
      "belongsToClassMap": "Movie",
      "datatype": "<http://www.w3.org/2001/XMLSchema#string>",
      "column": "movie.title"
    }
  ]
}
```

## Modeling Guidelines
1. Use lowercase `table.column` references matching `schema.sql` (strip `public.` schema prefix).
2. Every class MUST have a valid `id` URI pattern referencing its identifying column(s), e.g. `person/@@person.id@@` or composite `order_item/@@order_item.order_id@@/@@order_item.item_id@@`.
3. Detect relational-to-ontology patterns carefully from BOTH `schema.sql` and instance rows in `./lake/*.csv`:
   - Missing PKs/FKs (infer unique keys and join links from actual column value overlaps!).
   - N:M bridge tables (often map to object_properties with 2 join clauses rather than a standalone class, unless they carry extra attributes).
   - Multiple concepts in one table (split into separate ClassMaps with appropriate `id` columns or `condition`).
   - Same concept across multiple tables or self-joins (use distinct ClassMap `name`s sharing the same `class`, or reflexive `object_properties`).
   - Class hierarchies (`subClassOf` + `condition` for denormalized single-table inheritance).
   - Boolean columns or cryptic column names encoding semantic relationships or attributes.
4. Before finishing, run `python ./guide/validate_burr_json.py ./out/mapping.json` and fix ALL errors.
   When validation prints `VALID_BURR_JSON`, reply with one line: DONE.
"""

_BURR_SYNTAX_VALIDATOR_PY = """\
import json, sys, re
p = sys.argv[1]
data = json.load(open(p, encoding="utf-8"))
errs = []
for k in ("classes", "object_properties", "data_properties"):
    if k not in data or not isinstance(data[k], list):
        errs.append(f"Missing or non-list top-level key: {k}")
cnames = set()
for i, c in enumerate(data.get("classes", [])):
    if not isinstance(c, dict): errs.append(f"classes[{i}] not dict"); continue
    if not c.get("class") or not c.get("id"): errs.append(f"classes[{i}] missing class or id")
    if "@@" not in str(c.get("id", "")): errs.append(f"classes[{i}].id must contain @@table.col@@")
    cnames.add(c.get("name") or c.get("class"))
for i, dp in enumerate(data.get("data_properties", [])):
    if not isinstance(dp, dict): errs.append(f"data_properties[{i}] not dict"); continue
    owner = dp.get("belongsToClassMap") or dp.get("belongsToClass")
    if owner not in cnames: errs.append(f"data_properties[{i}] unknown class: {owner}")
    if not dp.get("property"): errs.append(f"data_properties[{i}] missing property")
    if not (dp.get("column") or dp.get("pattern") or dp.get("sqlExpression") or dp.get("constantValue")):
        errs.append(f"data_properties[{i}] missing column/pattern/sqlExpression/constantValue")
for i, op in enumerate(data.get("object_properties", [])):
    if not isinstance(op, dict): errs.append(f"object_properties[{i}] not dict"); continue
    b = op.get("belongsToClassMap") or op.get("belongsToClass")
    r = op.get("refersToClassMap") or op.get("refersToClass")
    if b not in cnames or r not in cnames: errs.append(f"object_properties[{i}] unknown class: {b} -> {r}")
    if not op.get("property"): errs.append(f"object_properties[{i}] missing property")
if errs:
    print("INVALID:", "\\n".join(errs))
    sys.exit(1)
print(f"VALID_BURR_JSON: classes={len(data['classes'])} obj_props={len(data['object_properties'])} data_props={len(data['data_properties'])}")
"""


def _run_burr_coding_agent(
    sc: BurrScenario,
    lake_dir: Path,
    out_dir: Path,
    timeout_sec: int = 600,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run Landlock-sandboxed official `claude-qwen27b` on one packaged Burr scenario."""
    work = out_dir / "work"
    if work.exists():
        shutil.rmtree(work)
    (work / "out").mkdir(parents=True)
    (work / "guide").mkdir(parents=True)
    shutil.copytree(lake_dir, work / "lake")
    for p in (work / "lake").rglob("*"):
        if p.is_file():
            p.chmod(0o444)
    (work / "guide" / "README.md").write_text(_BURR_AGENT_GUIDE, encoding="utf-8")
    (work / "guide" / "validate_burr_json.py").write_text(_BURR_SYNTAX_VALIDATOR_PY, encoding="utf-8")

    prompt = (
        "You are given a relational database in `./lake/` (read-only).\n"
        "Read `./guide/README.md` carefully, inspect `./lake/schema.sql` and all `./lake/*.csv` files using Python "
        "or file tools, and write the Burr ontology mapping JSON to `./out/mapping.json`.\n"
        "Rules: No network access. Read ONLY `./lake/` and `./guide/`. Write ONLY `./out/mapping.json`.\n"
        "Validate with `python ./guide/validate_burr_json.py ./out/mapping.json` before finishing."
    )
    (work / "TASK.md").write_text(prompt, encoding="utf-8")

    bash_allow = ["python", "python3", "ls", "head", "tail", "wc", "cat", "grep", "find", "sort", "uniq"]
    net_deny = ["curl", "wget", "pip", "git", "ssh", "nc", "docker"]
    settings = {
        "permissions": {
            "defaultMode": "dontAsk",
            "allow": [
                "Read(./lake/**)", "Read(./guide/**)", "Read(./out/**)", "Read(./TASK.md)",
                "Glob", "Grep", "Edit(./out/**)", "Write(./out/**)",
            ] + [f"Bash({c}:*)" for c in bash_allow],
            "deny": ["WebFetch", "WebSearch"] + [f"Bash({c}:*)" for c in net_deny],
        }
    }
    settings_path = out_dir / "claude-settings.json"
    settings_path.write_text(json.dumps(settings, indent=1), encoding="utf-8")

    cmd = [
        str(CLAUDE_QWEN27B_BIN),
        "-p", prompt,
        "--model", DEFAULT_MODEL,
        "--effort", "low",
        "--output-format", "stream-json",
        "--verbose",
        "--permission-mode", "dontAsk",
        "--setting-sources", "project",
        "--settings", str(settings_path),
        "--strict-mcp-config",
        "--allowedTools", *settings["permissions"]["allow"],
        "--disallowedTools", "WebFetch", "WebSearch", "Agent", "Task", *[f"Bash({c}:*)" for c in net_deny],
    ]
    transcript = out_dir / "transcript.jsonl"
    stderr_log = out_dir / "stderr.log"
    t0 = time.time()
    with open(transcript, "w", encoding="utf-8") as out_f, open(stderr_log, "w", encoding="utf-8") as err_f:
        proc = subprocess.Popen(cmd, cwd=str(work), env=child_env(), stdout=out_f, stderr=err_f, stdin=subprocess.DEVNULL, start_new_session=True)
        timed_out = False
        try:
            rc = proc.wait(timeout=timeout_sec)
        except subprocess.TimeoutExpired:
            timed_out = True
            stop_group(proc)
            rc = -9
    elapsed = round(time.time() - t0, 2)

    usage: dict[str, Any] = {}
    for ln in transcript.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            ev = json.loads(ln)
            if ev.get("type") == "result":
                usage = ev.get("usage") or {}
        except Exception:
            pass

    pred_file = work / "out" / "mapping.json"
    pred_json: dict[str, Any] = {"classes": [], "object_properties": [], "data_properties": []}
    status = "ok"
    if pred_file.is_symlink() or pred_file.parent.is_symlink():
        raise PermissionError("Unexpected mapping symlink")
    if timed_out and not pred_file.is_file():
        status = "timeout"
    elif not pred_file.is_file():
        status = "no_output" if rc == 0 else "failed"
    else:
        try:
            pred_json = json.loads(pred_file.read_text(encoding="utf-8"))
            if not isinstance(pred_json, dict) or not all(isinstance(pred_json.get(k),list) for k in ("classes","data_properties","object_properties")):
                raise ValueError("Malformed mapping")
            shutil.copy2(pred_file, out_dir / "mapping.json")
            status = "timeout_ckpt" if timed_out else ("ok" if rc == 0 else "failed")
        except Exception as exc:  # noqa: BLE001
            status = f"parse_error:{exc}"
    return pred_json, {"status": status, "rc": rc, "seconds": elapsed, "usage": usage}


def _run_burr_ogda(
    sc: BurrScenario,
    lake_dir: Path,
    ddl_tables: dict[str, TableDDL],
    meta: dict[str, Any],
    out_dir: Path,
    models_yaml: Path,
    ogda_base_url: str = DEFAULT_LB_BASE_URL,
    timeout_sec: int = 900,
    max_passes: int = 8,
    budget_tokens: int = 1_000_000,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run official `ogda-ossie-adapted` on packaged Burr lake and compile Ossie YAML -> Burr JSON."""
    t0 = time.time()
    require_model_route(ogda_base_url)
    ogda_py = OB_T1_HOME / "envs" / "ogda" / "bin" / "python"
    raw_dir = out_dir / "ogda_raw"
    scratch = out_dir / "ogda_scratch"
    raw_dir.mkdir(parents=True, exist_ok=True)
    scratch.mkdir(parents=True, exist_ok=True)

    cfg = {
        "llm": {
            "model": DEFAULT_MODEL,
            "base_url": ogda_base_url.rstrip("/"),
            "api_key_env": "WG_LOCAL_27B_KEY",
            "max_output_tokens": 0,
            "timeout_seconds": 480,
        },
        "construction": {
            "max_tokens": budget_tokens,
            "max_passes": max_passes,
            "agent": {"max_steps": 15, "cell_timeout_seconds": 60, "memory_mb": 4096},
        },
    }
    cfg_path = out_dir / "ogda-config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    env = child_env()
    env.update(
        {
            "OGDA_SANDBOX": "eob",
            "PYTHONPATH": str(OB_HARNESS),
            "WG_LOCAL_27B_KEY": "free-local-27b",
            "EOB_T1_HOME": str(OB_T1_HOME),
            "EOB_MODELS_CONFIG": str(models_yaml),
            "LITELLM_LOCAL_MODEL_COST_MAP": "True",
            "NO_PROXY": "127.0.0.1,localhost,::1",
            "no_proxy": "127.0.0.1,localhost,::1",
        }
    )
    cmd = [
        str(ogda_py),
        "-m", "ogda", "build",
        "--config", str(cfg_path),
        "--lake", str(lake_dir),
        "--lake-id", "relational_lake",
        "--output", str(raw_dir),
        "--scratch", str(scratch),
        "--max-passes", str(max_passes),
    ]
    with open(raw_dir / "stdout.log", "w") as out_f, open(raw_dir / "stderr.log", "w") as err_f:
        proc = subprocess.Popen(cmd, cwd=str(OB_T1_HOME / "vendor" / "ogda"), env=env, stdout=out_f, stderr=err_f, stdin=subprocess.DEVNULL, start_new_session=True)
        timed_out = False
        try:
            rc = proc.wait(timeout=timeout_sec)
        except subprocess.TimeoutExpired:
            timed_out = True
            stop_group(proc)
            rc = -9
    elapsed = round(time.time() - t0, 2)

    store_dir = raw_dir / "ontology"
    sm_p, ont_p, mp_p = store_dir / "semantic_model.yaml", store_dir / "ontology.yaml", store_dir / "mapping.yaml"
    summary_p = raw_dir / "construction-summary.json"
    summary = json.loads(summary_p.read_text(encoding="utf-8")) if summary_p.is_file() else {}

    pred_json: dict[str, Any] = {"classes": [], "object_properties": [], "data_properties": []}
    if sm_p.is_file() and ont_p.is_file() and mp_p.is_file():
        sm = yaml.safe_load(sm_p.read_text(encoding="utf-8")) or {}
        ont = yaml.safe_load(ont_p.read_text(encoding="utf-8")) or {}
        mp = yaml.safe_load(mp_p.read_text(encoding="utf-8")) or {}
        pred_json = ossie_to_burr_json(sm, ont, mp, ddl_tables, meta)
        (out_dir / "mapping.json").write_text(json.dumps(pred_json, indent=2, ensure_ascii=False), encoding="utf-8")
        status = "timeout_ckpt" if timed_out else ("ok" if rc == 0 else "failed")
    else:
        status = "timeout" if timed_out else ("no_output" if rc == 0 else "failed")
    return pred_json, {"status": status, "rc": rc, "seconds": elapsed, "usage": summary.get("llm_usage", {})}


def _run_burr_evo_coldstart(
    sc: BurrScenario,
    lake_dir: Path,
    ddl_tables: dict[str, TableDDL],
    meta: dict[str, Any],
    out_dir: Path,
    evo_repo_root: Path,
    lb_base_url: str,
    explore_turns: int = 8,
    commit_turns: int = 8,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run official cold-start EvoOntology Builder on packaged Burr lake and compile -> Burr JSON."""
    evo_store = out_dir / "evo_store"
    build_meta = build_evo_unit(
        lake_dir,
        evo_store,
        unit_name="relational_lake",
        wall_timeout=3600 if sc.split == "real_world" else 900,
        evo_repo_root=evo_repo_root,
        base_url=lb_base_url,
        model=DEFAULT_MODEL,
        python_bin=str(AGENT_PY if AGENT_PY.exists() else sys.executable),
        explore_turns=explore_turns,
        commit_turns=commit_turns,
        workload_limit=12,
    )
    if not build_meta.get("validated_final"):
        return {}, {
            "status": build_meta.get("status", "invalid"),
            "detail": build_meta.get("detail", "Cold-start store validation failed"),
            "seconds": build_meta.get("elapsed_seconds"),
            "usage": build_meta.get("usage", {}),
        }
    pred_json = evo_to_burr_json(evo_store / "versions" / "ontology_v0", ddl_tables, meta)
    (out_dir / "mapping.json").write_text(json.dumps(pred_json, indent=2, ensure_ascii=False), encoding="utf-8")
    return pred_json, {
        "status": "ok",
        "seconds": build_meta.get("elapsed_seconds"),
        "usage": build_meta.get("usage", {}),
    }


def _aggregate_burr_scores(records: list[dict[str, Any]]) -> dict[str, Any]:
    def _avg(recs: list[dict[str, Any]], family: str) -> dict[str, float]:
        if not recs:
            return {}
        keys = ("cls_precision", "cls_recall", "cls_f1", "rel_precision", "rel_recall", "rel_f1", "attr_precision", "attr_recall", "attr_f1", "macro_f1")
        return {k: round(sum(r["score"][family][k] for r in recs) / len(recs), 4) for k in keys}

    rw = [r for r in records if r["split"] == "real_world"]
    micro = [r for r in records if r["split"] == "micro"]
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for r in micro:
        by_cat.setdefault(r["category"], []).append(r)
    return {
        "total_scenarios": len(records),
        "errors": sum(r["run"]["status"] in {"failed", "exception", "scorer_error"} for r in records),
        "statuses": {k: sum(r["run"]["status"] == k for r in records) for k in sorted({r["run"]["status"] for r in records})},
        "valid_scored": sum(1 for r in records if r["score"].get("valid")),
        "real_world": {
            "n": len(rw),
            "mapping_based": _avg(rw, "mapping_based"),
            "name_based": _avg(rw, "name_based"),
            "per_db": {r["scenario_id"]: r["score"]["mapping_based"] for r in rw},
        },
        "micro_all": {
            "n": len(micro),
            "mapping_based": _avg(micro, "mapping_based"),
            "name_based": _avg(micro, "name_based"),
            "by_category_macro_f1": {cat: _avg(lst, "mapping_based")["macro_f1"] for cat, lst in sorted(by_cat.items())},
        },
    }


def run_burr_suite(
    *,
    baselines: list[str],
    out_root: Path,
    burr_root: Path = BURR_REPO_DEFAULT,
    evo_repo_root: Path = EVO_REPO_DEFAULT,
    splits: list[str] | None = None,
    scenario_ids: list[str] | None = None,
    workers: int = 4,
    lb_base_url: str = DEFAULT_LB_BASE_URL,
) -> dict[str, Any]:
    require_lb(lb_base_url)
    if not baselines or not set(baselines) <= {"coding_agent_27b", "ogda_27b", "evo_coldstart_27b"}:
        raise ValueError("Unknown or empty Burr baseline list")
    out_root = project_output(out_root)
    burr_root = Path(burr_root).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    models_yaml = write_isolated_models_yaml(out_root / "models_qwen27b.yaml", lb_base_url=lb_base_url)

    scenarios = discover_burr_scenarios(burr_root)
    if splits:
        sp = set(splits)
        scenarios = [s for s in scenarios if s.split in sp]
    if scenario_ids:
        sf = set(scenario_ids)
        scenarios = [s for s in scenarios if s.scenario_id in sf]

    if not scenarios or (not splits and not scenario_ids and
                         (len(scenarios) != 58 or sum(s.split == "micro" for s in scenarios) != 54)):
        raise ValueError("Unexpected Burr inventory")
    # Opaque IDs prevent micro category names from disclosing the modeling pattern.
    packaged: dict[str, tuple[Path, dict[str, TableDDL], dict[str, Any]]] = {}
    pkg_root = out_root / "_packaged_lakes"
    for idx, sc in enumerate(scenarios):
        ldir = pkg_root / f"unit_{idx:03}"
        ddls = export_burr_scenario_lake(burr_root, sc.sql_rel, ldir, schema_rel_path=sc.schema_rel)
        packaged[sc.scenario_id] = (ldir, ddls, {})

    ogda_proxy: NoThinkProxy | None = None
    ogda_base_url = lb_base_url
    ogda_models_yaml = models_yaml
    if "ogda_27b" in baselines:
        ogda_proxy = NoThinkProxy(lb_base_url)
        ogda_base_url = ogda_proxy.start()
        ogda_models_yaml = write_isolated_models_yaml(out_root / "models_ogda_nothink_qwen27b.yaml", lb_base_url=ogda_base_url)

    overall: dict[str, Any] = {}
    try:
      for bl in baselines:
        bl_root = out_root / bl
        bl_root.mkdir(parents=True, exist_ok=True)
        run_log = bl_root / "records.jsonl"

        done: dict[str, dict[str, Any]] = {}
        latest = {r["scenario_id"]: r for r in read_records(run_log)}
        for sc in scenarios:
            rec = latest.get(sc.scenario_id, {})
            status = rec.get("run", {}).get("status")
            pred_path = bl_root/"runs"/sc.scenario_id/"mapping.json"
            if status in {"ok", "timeout_ckpt"}:
                if (rec["score"].get("valid") and pred_path.is_file() and not pred_path.is_symlink()
                        and rec.get("artifact_sha256") == sha256_file(pred_path)):
                    done[sc.scenario_id] = rec
            elif status in {"invalid", "timeout", "no_output", "invalid_prediction"} or str(status).startswith("parse_error"):
                done[sc.scenario_id] = rec

        todo = [sc for sc in scenarios if sc.scenario_id not in done]
        print(f"[Burr][{bl}] total={len(scenarios)} done={len(done)} todo={len(todo)}", flush=True)

        def _exec_one(sc: BurrScenario) -> dict[str, Any]:
            ldir, ddls, meta = packaged[sc.scenario_id]
            # CLI tools can inspect the absolute cwd. Publish the named folder
            # only after the builder is finished and its sandbox has exited.
            s_out = Path(tempfile.mkdtemp(prefix="build_", dir=bl_root))
            assert_clean_builder_workspace(ldir)
            wall_time = 3600 if sc.split == "real_world" else 900
            if bl == "coding_agent_27b":
                pred_json, run_info = _run_burr_coding_agent(sc, ldir, s_out, timeout_sec=wall_time)
            elif bl == "ogda_27b":
                pred_json, run_info = _run_burr_ogda(
                    sc, ldir, ddls, meta, s_out, ogda_models_yaml,
                    ogda_base_url=ogda_base_url, timeout_sec=wall_time,
                )
            elif bl == "evo_coldstart_27b":
                pred_json, run_info = _run_burr_evo_coldstart(sc, ldir, ddls, meta, s_out, evo_repo_root, lb_base_url)
            else:
                raise ValueError(f"Unknown Burr baseline: {bl}")

            final_dir = bl_root/"runs"/sc.scenario_id
            fresh_attempt(final_dir)
            s_out.replace(final_dir)
            s_out = final_dir
            usable = run_info["status"] in {"ok", "timeout_ckpt"}
            if usable and isinstance(pred_json, dict) and pred_json.get("classes"):
                score = score_burr_prediction(burr_root, sc, pred_json)
                if not score["valid"]:
                    run_info["status"] = "invalid_prediction"
            else:
                if usable:
                    run_info["status"] = "invalid_prediction"
                score = _failed_score(run_info["status"])
            pred_path = s_out/"mapping.json"
            return {
                "artifact_sha256": sha256_file(pred_path) if pred_path.is_file() else None,
                "baseline": bl,
                "scenario_id": sc.scenario_id,
                "split": sc.split,
                "category": sc.category,
                "run": run_info,
                "score": score,
            }

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(_exec_one, sc): sc for sc in todo}
            for fut in as_completed(futs):
                sc = futs[fut]
                try:
                    rec = fut.result()
                except Exception as exc:  # noqa: BLE001
                    rec = {
                        "baseline": bl,
                        "scenario_id": sc.scenario_id,
                        "split": sc.split,
                        "category": sc.category,
                        "run": {"status": "exception", "detail": f"{type(exc).__name__}: {exc}"[:500]},
                        "score": _failed_score(type(exc).__name__),
                    }
                done[sc.scenario_id] = rec
                with _LOG_LOCK:
                    with open(run_log, "a", encoding="utf-8") as fh:
                        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                mb = rec["score"]["mapping_based"]
                print(
                    f"[Burr][{bl}] {sc.scenario_id} -> {rec['run']['status']} "
                    f"MapF1(C/R/A)={mb['cls_f1']:.2f}/{mb['rel_f1']:.2f}/{mb['attr_f1']:.2f}",
                    flush=True,
                )

        agg = _aggregate_burr_scores(list(done.values()))
        atomic_json(bl_root / "burr_summary.json", agg)
        overall[bl] = agg
        atomic_json(out_root / "burr_suite_summary.json", overall)
    finally:
        if ogda_proxy is not None:
            ogda_proxy.stop()

    return overall


def main() -> int:
    ap = argparse.ArgumentParser(description="Run unified 3-baseline Burr suite on Qwen3.8-27B")
    ap.add_argument("--baselines", nargs="+", default=["coding_agent_27b", "ogda_27b", "evo_coldstart_27b"])
    ap.add_argument("--out-root", required=True)
    ap.add_argument("--burr-root", default=str(BURR_REPO_DEFAULT))
    ap.add_argument("--evo-repo-root", default=str(EVO_REPO_DEFAULT))
    ap.add_argument("--splits", nargs="*", default=None, choices=["real_world", "micro"])
    ap.add_argument("--scenarios", nargs="*", default=None)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    res = run_burr_suite(
        baselines=args.baselines,
        out_root=Path(args.out_root),
        burr_root=Path(args.burr_root),
        evo_repo_root=Path(args.evo_repo_root),
        splits=args.splits,
        scenario_ids=args.scenarios,
        workers=args.workers,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return int(any(r["errors"] or not r["valid_scored"] for r in res.values()))


if __name__ == "__main__":
    raise SystemExit(main())
