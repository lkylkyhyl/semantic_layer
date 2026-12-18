"""Stage 1 fixture tests for Coding Agent engineering repair & versioned harness (plan.md Section 5)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from baselines_eval.burr_harness import BURR_REPO_DEFAULT
from baselines_eval.burr_repair import (
    _BURR_PREDICTION_VALIDATOR_PY,
    _BURR_TOOLS_PY,
)
from baselines_eval.c_format_fixed import normalize_burr_prediction, normalize_xsd_datatype
from baselines_eval.ob_harness import OB_HARNESS
from baselines_eval.ob_repair import _OB_TOOLS_PY, OSSIE_FILES
from baselines_eval.repair_common import (
    compute_run_provenance,
    detect_context_overflow,
    parse_helper_telemetry,
    parse_transcript_diagnostics,
    score_ob_atomically,
)


def _setup_burr_work(tmp_path: Path) -> Path:
    work = tmp_path / "burr_work"
    (work / "lake").mkdir(parents=True)
    (work / "out").mkdir(parents=True)
    (work / "guide").mkdir(parents=True)
    (work / "lake" / "schema.sql").write_text(
        "CREATE TABLE beverage (id INT PRIMARY KEY, name TEXT, contains_sugar BOOLEAN);\n"
        "CREATE TABLE maker (id INT PRIMARY KEY, title TEXT);\n"
        "CREATE TABLE made_by (bev_id INT REFERENCES beverage(id), maker_id INT REFERENCES maker(id));\n",
        encoding="utf-8",
    )
    (work / "lake" / "beverage.csv").write_text("id,name,contains_sugar\n1,Cola,true\n2,Water,false\n", encoding="utf-8")
    (work / "lake" / "maker.csv").write_text("id,title\n10,Acme\n", encoding="utf-8")
    (work / "lake" / "made_by.csv").write_text("bev_id,maker_id\n1,10\n", encoding="utf-8")
    for sub in ("mapping_parser", "utils"):
        shutil.copytree(
            BURR_REPO_DEFAULT / "evaluator" / sub,
            work / "guide" / "evaluator" / sub,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    (work / "guide" / "evaluator" / "__init__.py").write_text("", encoding="utf-8")
    (work / "guide" / "validate_burr_json.py").write_text(_BURR_PREDICTION_VALIDATOR_PY, encoding="utf-8")
    (work / "guide" / "burr_tools.py").write_text(_BURR_TOOLS_PY, encoding="utf-8")
    return work


def test_c_format_fixed_normalizer_only_explicit_xsd():
    assert normalize_xsd_datatype("<http://www.w3.org/2001/XMLSchema#string>") == (
        "<http://www.w3.org/2001/XMLSchema#string>",
        None,
    )
    assert normalize_xsd_datatype("http://www.w3.org/2001/XMLSchema#decimal")[0] == "<http://www.w3.org/2001/XMLSchema#decimal>"
    assert normalize_xsd_datatype("xsd:int")[0] == "<http://www.w3.org/2001/XMLSchema#int>"
    assert normalize_xsd_datatype("string")[0] == "<http://www.w3.org/2001/XMLSchema#string>"
    # Never guesses unknown custom types
    assert normalize_xsd_datatype("my_custom_type") == ("my_custom_type", None)

    pred = {
        "classes": [{"name": "A", "class": "A", "id": "a/@@a.id@@"}],
        "object_properties": [{"property": "p", "belongsToClassMap": "A", "refersToClassMap": "A", "join": ["a.flag = true"]}],
        "data_properties": [
            {"property": "x", "belongsToClassMap": "A", "column": "a.x", "datatype": "string"},
            {"property": "y", "belongsToClassMap": "A", "column": "a.y", "datatype": "weird_unknown"},
        ],
    }
    norm, edits = normalize_burr_prediction(pred)
    assert len(edits) == 1 and edits[0]["after"] == "<http://www.w3.org/2001/XMLSchema#string>"
    assert norm["data_properties"][1]["datatype"] == "weird_unknown"
    # Semantics untouched
    assert norm["object_properties"] == pred["object_properties"]


def test_burr_validator_accepts_valid_and_rejects_bad_datatype_and_literal_join(tmp_path: Path):
    work = _setup_burr_work(tmp_path)
    valid_map = {
        "classes": [
            {"name": "Beverage", "class": "Beverage", "id": "beverage/@@beverage.id@@"},
            {"name": "Maker", "class": "Maker", "id": "maker/@@maker.id@@"},
        ],
        "object_properties": [
            {
                "property": "madeBy",
                "belongsToClassMap": "Beverage",
                "refersToClassMap": "Maker",
                "join": ["beverage.id = made_by.bev_id", "made_by.maker_id = maker.id"],
            }
        ],
        "data_properties": [
            {
                "property": "name",
                "belongsToClassMap": "Beverage",
                "column": "beverage.name",
                "datatype": "<http://www.w3.org/2001/XMLSchema#string>",
            }
        ],
    }
    out_p = work / "out" / "mapping.json"
    out_p.write_text(json.dumps(valid_map), encoding="utf-8")
    p = subprocess.run([sys.executable, "./guide/validate_burr_json.py", "./out/mapping.json"], cwd=work, capture_output=True, text=True)
    assert p.returncode == 0 and "VALID_BURR_JSON" in p.stdout
    receipt = json.loads((work / "out" / ".validation_receipt.json").read_text(encoding="utf-8"))
    assert receipt["valid"] is True and receipt["sha256"]

    # Negative 1: bare datatype IRI (Mondial / BadSyntax)
    bad_dt = json.loads(json.dumps(valid_map))
    bad_dt["data_properties"][0]["datatype"] = "http://www.w3.org/2001/XMLSchema#string"
    out_p.write_text(json.dumps(bad_dt), encoding="utf-8")
    p2 = subprocess.run([sys.executable, "./guide/validate_burr_json.py", "./out/mapping.json"], cwd=work, capture_output=True, text=True)
    assert p2.returncode != 0 and "angle-bracketed" in p2.stdout

    # Negative 2: literal comparison in join (beverages / process)
    bad_join = json.loads(json.dumps(valid_map))
    bad_join["object_properties"][0]["join"] = ["beverage.contains_sugar = true"]
    out_p.write_text(json.dumps(bad_join), encoding="utf-8")
    p3 = subprocess.run([sys.executable, "./guide/validate_burr_json.py", "./out/mapping.json"], cwd=work, capture_output=True, text=True)
    assert p3.returncode != 0 and "literal" in p3.stdout and "condition" in p3.stdout

    # Negative 3: path escape blocked in burr_tools.py (stadium)
    p4 = subprocess.run([sys.executable, "./guide/burr_tools.py", "commit", "--file", "../escape.json"], cwd=work, capture_output=True, text=True)
    assert p4.returncode != 0 and "rejected" in p4.stdout.lower()


def test_ob_tools_url_redaction_and_structured_yaml_publish(tmp_path: Path):
    work = tmp_path / "ob_work"
    (work / "lake").mkdir(parents=True)
    (work / "out" / ".scratch").mkdir(parents=True)
    guide = work / "guide"
    guide.mkdir(parents=True)
    shutil.copy(OB_HARNESS / "guide" / "check_eob.py", guide / "check_eob.py")
    for rel in OSSIE_FILES:
        (guide / "ossie" / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(OB_HARNESS / "guide" / "ossie" / rel, guide / "ossie" / rel)
    (guide / "ob_tools.py").write_text(_OB_TOOLS_PY, encoding="utf-8")

    (work / "lake" / "items.csv").write_text(
        "id,site_url,amount\n1,https://example.org/item/1,10\n2,https://example.org/item/2,20\n",
        encoding="utf-8",
    )

    # 1. Profile redacts raw URLs
    p_prof = subprocess.run([sys.executable, "./guide/ob_tools.py", "profile", "f0"], cwd=work, capture_output=True, text=True)
    assert p_prof.returncode == 0
    assert "https://" not in p_prof.stdout
    assert "[URL]" in p_prof.stdout and "[contains_urls]" in p_prof.stdout

    # 2. Path traversal & /tmp rejected
    p_esc = subprocess.run([sys.executable, "./guide/ob_tools.py", "stage", "ontology", "--file", "/tmp/x.json"], cwd=work, capture_output=True, text=True)
    assert p_esc.returncode != 0 and "rejected" in p_esc.stdout.lower()

    # 3. Structured JSON -> YAML safely quotes SQL with commas/colons (professional_basketball failure class)
    sm = {
        "name": "demo_sm",
        "version": "0.2.0.dev0",
        "datasets": [
            {
                "name": "items",
                "source": "raw.items_raw",
                "primary_key": ["id"],
                "fields": [
                    {"name": "id", "datatype": "Integer", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": '"id"'}]}},
                    {"name": "amount", "datatype": "Integer", "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": 'COALESCE("amount", 0)'}]}},
                ],
                "custom_extensions": [{"vendor_name": "EOB", "data": json.dumps({"source_kind": "csv", "raw": {"path": "items.csv", "table": "items_raw"}})}],
            }
        ],
        "metrics": [
            {
                "name": "total_amount",
                "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": "SUM(COALESCE(items.amount, 0))"}]},
            }
        ],
    }
    on = {
        "name": "demo_on",
        "version": "0.2.0.dev0",
        "ontology": [
            {"concept": "ItemId", "type": "ValueType", "description": "ID: primary key"},
            {"concept": "Item", "type": "EntityType", "identify_by": ["has_id"], "relationships": [{"name": "has_id", "roles": [{"concept": "ItemId"}], "verbalizes": ["Item has id"]}]},
        ],
    }
    mp = {
        "name": "demo_mp",
        "version": "0.2.0.dev0",
        "ontology_ref": {"name": "demo_on"},
        "semantic_model_ref": {"name": "demo_sm"},
        "concept_mappings": [
            {"concept": "ItemId", "object_mappings": [{"expression": "items.id"}]},
            {"concept": "Item", "object_mappings": [{"referent_mappings": [{"relationship": "has_id", "expression": "items.id"}]}]},
        ],
    }
    for layer, obj in (("semantic_model", sm), ("ontology", on), ("mapping", mp)):
        jp = work / "out" / ".scratch" / f"{layer}.json"
        jp.write_text(json.dumps(obj), encoding="utf-8")
        pr = subprocess.run([sys.executable, "./guide/ob_tools.py", "stage", layer, "--file", f"./out/.scratch/{layer}.json"], cwd=work, capture_output=True, text=True)
        assert pr.returncode == 0, pr.stdout + pr.stderr

    ppub = subprocess.run([sys.executable, "./guide/ob_tools.py", "publish", "demo"], cwd=work, capture_output=True, text=True)
    assert ppub.returncode == 0 and "ALL_FOUR_CHECKS_PASSED" in ppub.stdout, ppub.stdout + ppub.stderr
    for layer in ("semantic_model", "ontology", "mapping"):
        yf = work / "out" / f"demo.{layer}.yaml"
        assert yf.is_file()
        parsed = yaml.safe_load(yf.read_text(encoding="utf-8"))
        assert isinstance(parsed, dict)


def test_overflow_arithmetic_and_version_signature_invalidation(tmp_path: Path):
    # Real overflow with arithmetic proof
    ov = detect_context_overflow(
        "API Error: 500 maximum context length is 131072 tokens. However, you requested 32000 output tokens and your input contains at least 99073 input tokens."
    )
    assert ov["detected"] is True and ov["input_lower_bound"] == 99073
    # Generic HTTP 500 must NOT be misclassified as overflow
    assert detect_context_overflow("API Error: 500 Internal Server Error")["detected"] is False
    # Arithmetic that does NOT exceed ceiling must NOT trigger
    assert detect_context_overflow(
        "API Error: 500 maximum context length is 131072 tokens, requested 8192 output tokens, contains at least 50000 input tokens"
    )["detected"] is False

    f1 = tmp_path / "a.py"
    f1.write_text("x = 1\n", encoding="utf-8")
    p1 = compute_run_provenance(
        suite="burr", arm="c_repaired_27b", inputs_digest="abc", model="qwen3.8-27b-fp8",
        prompt_text="prompt v1", helper_digests={"h": "1"}, budget_cfg={"t": 900},
        code_files=[f1], validator_files=[],
    )
    p2 = compute_run_provenance(
        suite="burr", arm="c_repaired_27b", inputs_digest="abc", model="qwen3.8-27b-fp8",
        prompt_text="prompt v2", helper_digests={"h": "1"}, budget_cfg={"t": 900},
        code_files=[f1], validator_files=[],
    )
    assert p1["run_signature"] != p2["run_signature"]


def test_atomic_ob_scoring_preserves_previous_published_dir_on_failure(tmp_path: Path):
    from baselines_eval import common as _common
    orig_proj = _common.PROJECT
    try:
        _common.PROJECT = tmp_path
        arm_root = tmp_path / "arm_ob"
        arm_root.mkdir(parents=True)
        prev = arm_root / "scores-11metrics"
        prev.mkdir()
        (prev / "sentinel.txt").write_text("previous_good_publish", encoding="utf-8")
        bad_scorer = tmp_path / "bad_scorer.py"
        bad_scorer.write_text("import sys; sys.exit(2)\n", encoding="utf-8")
        info = score_ob_atomically(
            arm_root=arm_root,
            lake_dir=tmp_path,
            mtag="claude_repaired",
            modtag="qwen27b",
            results_map={("fdabench", "genes"): {"status": "ok"}},
            jobs=1,
            score_script=bad_scorer,
        )
        assert info["published"] is False and info["experiment_complete"] is False
        # Previous valid directory must remain completely intact!
        assert (prev / "sentinel.txt").read_text(encoding="utf-8") == "previous_good_publish"
    finally:
        _common.PROJECT = orig_proj
