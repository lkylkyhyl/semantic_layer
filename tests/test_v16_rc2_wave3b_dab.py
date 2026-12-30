"""Contract presentation tests. All inputs and solver responses are synthetic."""
from copy import deepcopy
from hashlib import sha256
import json
import sys
from types import SimpleNamespace

import pytest

from witnessgraph.config import RESOLVE_LIMIT
from witnessgraph.runtime.catalog import SECTIONS, WitnessGraphLayer, size, wire_bytes
from wg_experiments.runners import eval_27b_dab as dab
from wg_experiments.runners import phase3
from wg_experiments.validation.official import catalog


def contract():
    return dict(
        sources=[dict(id="src", name="readings.csv", fields=["level", "region"], checks=["seen"])],
        nodes=[
            dict(id="scan", op="SCAN", args=["src"]),
            dict(id="field", op="COL", args=["scan", "level"], dtype="DECIMAL"),
            dict(id="factor", op="PARAM", args=["scale"]),
            dict(id="product", op="MUL", args=["field", "factor"], unit="m"),
            dict(id="formula", op="REF", args=["product"], kind="document_contract",
                 provenance=[dict(relative_path="notes.md", line_start=3, classification="FORMULA",
                                  text="Altitude is scaled by calibration.")], citations=["proof"]),
            dict(id="ready", op="LIT", args=[1], checks=["pass"]),
            dict(id="pending", op="REF", args=["field"], checks=["verify"]),
            dict(id="uncertain", op="REF", args=["field"], unresolved=["choice"]),
            dict(id="denied", op="REF", args=["product"], unresolved=["forbidden"]),
            dict(id="broken", op="REF", args=["absent"]),
            dict(id="lower", op="LIT", args=[1]),
            dict(id="upper", op="LIT", args=[10]),
            dict(id="band", op="RANGE_CONTAINS", args=["field", "lower", "upper"],
                 params=["edge"], unresolved=["boundary"], policies={"interval_boundary": "boundary"}),
            dict(id="rule", op="REF", args=["field"], kind="scalar_rule", null_policy="WILDCARD"),
            dict(id="large", op="LIT", args=["x" * 9700]),
            dict(id="other", op="LIT", args=["y" * 9700]),
        ],
        params=[dict(id="scale", name="coefficient", dtype="DECIMAL", policy="REQUIRED"),
                dict(id="edge", name="interval_boundary", slot="boundary", domain=["CO", "CC"],
                     policy="REQUIRED")],
        checks=[dict(id="pass", status="PASS"), dict(id="seen", status="OBSERVED"),
                dict(id="verify", status="UNOBSERVABLE", reason="confirm scope")],
        unresolved=[dict(id="choice", kind="format", exposure="CANDIDATE", domain=["A", "B"]),
                    dict(id="boundary", kind="interval_boundary", exposure="CANDIDATE"),
                    dict(id="forbidden", kind="access", exposure="BLOCKED")],
        citations={"proof": dict(relative_path="notes.md", line_start=3, text="source evidence",
                                 excerpt_sha256="evidence digest")},
        catalog=[dict(id="term", root="field", name="Level", aliases=["Height"], kind="term",
                      related=["rule", "large"]),
                 dict(id="formula", name="Adjustment", kind="constraint"),
                 dict(id="rule", name="Check level", kind="constraint"),
                 dict(id="large", name="Detailed note", kind="constraint")])


def legacy_digest(view):
    layer = WitnessGraphLayer(contract(), view)
    replies = [layer.manifest(), layer.browse("calibration"), layer.browse("height"), layer.browse()]
    replies.extend(layer.resolve(ids, context) for ids, context in [
        ("HEIGHT", None), ("band", {"params": {"edge": "CC"}}),
        (["ready", "formula", "pending", "uncertain", "denied"], None),
        (["broken", "absent"], None), (["large", "other"], None),
        ("formula", {"params": {"scale": 2}}), ("formula", {"params": {"scale": "invalid"}}),
        ("formula", {"verbose": True})])
    return sha256(json.dumps(replies, ensure_ascii=False).encode()).hexdigest()


@pytest.mark.parametrize("view,expected", [
    ("raw", "7bfd453660811490c725e73b3b3ee7f7ba01263c1358c139de77d553df32b8b0"),
    ("readable", "83938ad0e2616d6a89f9503c7e2fae82e36928231e9bb040ef892f4d80329509"),
    ("readable_indexed", "66d25ab1fb031246e3e670763b053a88b0e94c84bd326146c3385b960e32ad6c"),
])
def test_original_wire_bytes(view, expected):
    # Unsorted wire JSON recorded from ea88f35, including key and list order.
    assert legacy_digest(view) == expected


def resolve_pair(doc, mentions, context=None):
    before = deepcopy(doc)
    indexed, compact = [WitnessGraphLayer(doc, v).resolve(mentions, context)
                        for v in ("readable_indexed", "readable_compact")]
    assert doc == before
    for key in ("schema", "roots", "missing", "missing_params", "invalid_params",
                "complete", "executable", "needs_replay", "delivery"):
        assert compact[key] == indexed[key], key
    assert ("related_constraints" in compact) == ("related_constraints" in indexed)
    assert compact.get("related_constraints") == indexed.get("related_constraints")
    assert all(isinstance(compact[k], list) for k in SECTIONS)
    assert size(compact) <= RESOLVE_LIMIT
    if not (context or {}).get("verbose"):
        assert set(compact["item_states"]) == set(indexed["roots"])
    return indexed, compact


def test_index_and_related_constraints():
    doc = contract()
    indexed, compact = [WitnessGraphLayer(doc, v) for v in ("readable_indexed", "readable_compact")]
    for query in ("calibration", "height", "level", "formula", "unknown", ""):
        assert compact.browse(query) == indexed.browse(query)
    assert compact.browse("calibration")["items"][0]["id"] == "formula"
    _, result = resolve_pair(doc, "HEIGHT")
    assert result["roots"] == ["field", "rule"]
    assert result["delivery"]["requested_roots"] == ["field"]
    assert result["related_constraints"] == [dict(id="large", name="Detailed note")]
    assert result["item_states"]["rule"]["status"] == "EXECUTABLE"
    assert result["summary"]["rule"]["active_policies"]["null_policy"] == "WILDCARD"
    for status in ("EXECUTABLE", "NEEDS_PARAMS", "AMBIGUOUS", "NEEDS_CHECK", "BLOCKED"):
        assert status in compact.overview() and status in compact.manifest()


@pytest.mark.parametrize("mentions", [
    ["ready", "formula"], ["pending", "ready"], ["ready", "formula", "pending", "uncertain", "denied"],
])
def test_independent_states(mentions):
    _, result = resolve_pair(contract(), mentions)
    states = result["item_states"]
    assert not result["executable"] and result["complete"]
    assert result["needs_replay"] == ("pending" in mentions)
    expected = dict(ready="EXECUTABLE", formula="NEEDS_PARAMS", pending="NEEDS_CHECK",
                    uncertain="AMBIGUOUS", denied="BLOCKED")
    assert {k:v["status"] for k, v in states.items()} == {k:expected[k] for k in mentions}
    assert set(states["ready"]) == {"status", "next_action"}
    assert all(row["next_action"] for row in states.values())
    if "formula" in states:
        assert states["formula"]["missing_params"] == [dict(id="scale", name="coefficient", dtype="DECIMAL")]
    if "pending" in states:
        assert states["pending"]["checks_needed"] == ["verify"]
        assert {c["id"] for c in result["checks"]} == {"seen", "verify"}
    if "uncertain" in states:
        assert states["uncertain"]["unresolved"] == ["choice"]
        assert {s["id"] for s in result["unresolved"]} == {"choice", "forbidden"}
        assert states["denied"]["missing_params"] == states["formula"]["missing_params"]


def test_missing_root_and_transitive_missing_reference():
    doc = contract()
    doc["nodes"].append(dict(id="parent", op="REF", args=["broken"]))
    _, result = resolve_pair(doc, ["parent", "ready", "unknown"])
    assert result["missing"] == ["absent", "unknown"]
    states = result["item_states"]
    assert states["parent"]["status"] == states["unknown"]["status"] == "BLOCKED"
    assert states["parent"]["missing"] == ["absent"]
    assert states["ready"]["status"] == "EXECUTABLE"


def test_substitution_invalid_params_and_inapplicable_choices():
    doc = contract()
    doc["nodes"].append(dict(id="variant", op="REF", args=["field"], params=["pick"],
                             policies={"definition": "choice"}, definition_choice="A", unresolved=["choice"]))
    doc["params"].append(dict(id="pick", name="definition", policy="REQUIRED", slot="choice", domain=["A", "B"]))
    roots = ["formula", "band", "variant"]
    _, invalid = resolve_pair(doc, roots, {"params": {"scale": "bad", "edge": "CO", "pick": "B"}})
    states = invalid["item_states"]
    assert states["formula"]["status"] == "NEEDS_PARAMS"
    assert states["formula"]["invalid_params"] == {"scale": "expected DECIMAL"}
    assert states["variant"]["status"] == "BLOCKED" and not invalid["unresolved"]
    assert states["band"]["status"] == "EXECUTABLE"
    assert invalid["summary"]["band"]["expression"] == "1 <= readings.level < 10"
    assert {r["selected"] for r in invalid["assumptions"] if r["supplied"]} == {"CO", "B"}
    values = {"scale": 0, "edge": "CC", "pick": "A"}
    _, supplied = resolve_pair(doc, roots, {"params": values})
    assert supplied["executable"] and all(s["status"] == "EXECUTABLE" for s in supplied["item_states"].values())
    assert {p["id"]:p["value"] for p in supplied["params"]} == values
    assert supplied["summary"]["band"]["expression"] == "1 <= readings.level <= 10"


@pytest.mark.parametrize("warning", [
    dict(drift={"status": "MISMATCH"}),
    dict(drift={"status": "OBSERVED", "satisfiability": {"veto": "empty input"}}),
    dict(satisfiability={"veto": "conflict"}),
])
def test_nested_drift_and_veto_preserve_batch_flags(warning):
    doc = contract()
    doc["nodes"].extend([dict(id="warning", op="REF", args=["field"], **warning),
                         dict(id="wrapped", op="REF", args=["warning"])])
    _, p = resolve_pair(doc, ["ready", "wrapped"])
    assert p["executable"] and not p["needs_replay"]
    assert p["item_states"]["ready"]["status"] == "EXECUTABLE"
    assert p["item_states"]["wrapped"]["status"] == "NEEDS_CHECK"
    assert p["item_states"]["wrapped"]["checks_needed"] == ["warning"]
    assert p["summary"]["wrapped"]["drift_warnings"]


def test_priority_before_and_after_slot_resolution():
    doc = contract()
    doc["nodes"].append(dict(id="mixed", op="REF", args=["formula"], unresolved=["choice"], checks=["verify"]))
    _, p = resolve_pair(doc, "mixed")
    assert p["item_states"]["mixed"]["status"] == "NEEDS_PARAMS"
    _, p = resolve_pair(doc, "mixed", {"params": {"scale": 3}})
    assert p["item_states"]["mixed"]["status"] == "AMBIGUOUS"
    assert p["item_states"]["mixed"]["checks_needed"] == ["verify"]
    doc["params"].append(dict(id="pick", name="format", slot="choice", domain=["A", "B"], policy="OVERRIDABLE"))
    doc["nodes"][-1]["params"] = ["pick"]
    _, p = resolve_pair(doc, "mixed", {"params": {"scale": 3, "pick": "B"}})
    assert p["item_states"]["mixed"]["status"] == "NEEDS_CHECK"
    assert not p["unresolved"] and p["assumptions"][0]["selected"] == "B"


def test_verbose_returns_detail_and_citations():
    doc = contract()
    indexed, verbose = resolve_pair(doc, "formula", {"verbose": True, "params": {"scale": 2}})
    assert verbose == indexed and verbose["citations"] == doc["citations"]
    assert {n["op"] for n in verbose["nodes"]} == {"SCAN", "COL", "REF", "PARAM", "MUL"}
    _, compact = resolve_pair(doc, "formula")
    assert compact["summary"]["provenance"] == ["notes.md:3"]
    assert not compact["nodes"]


def test_selection_precedes_presentation_budget_and_cap():
    doc = contract()
    _, result = resolve_pair(doc, ["large", "other"])
    assert result["roots"] == ["large"] and result["delivery"]["budget_dropped_roots"] == ["other"]
    assert result["delivery"]["inner_budget_pruned"] and not result["complete"]
    assert result["item_states"]["large"]["status"] == "EXECUTABLE"
    assert result["summary"]["expression"] == "'" + "x" * 9700 + "'"
    _, capped = resolve_pair(doc, ["ready", "broken", "pending", "formula", "band", "denied"])
    assert capped["delivery"]["budget_dropped_roots"] == ["denied"]
    doc["nodes"].append(dict(id="huge", op="LIT", args=["a" * RESOLVE_LIMIT]))
    _, overflow = resolve_pair(doc, "huge")
    assert overflow["roots"] == [] and overflow["delivery"]["budget_dropped_roots"] == ["huge"]


def test_complete_formula_literals_and_interval_plan():
    doc = contract()
    formula = "field"
    expected = "readings.level"
    for i in range(32):
        col = f"sample_at_position_{i}"
        doc["sources"][0]["fields"].append(col)
        doc["nodes"].extend([
            dict(id=f"x{i}", op="COL", args=["scan", col], dtype="DECIMAL"),
            dict(id=f"a{i}", op="ADD", args=[formula, f"x{i}"], dtype="DECIMAL")])
        formula = f"a{i}"
        expected += " + readings." + col
    literal = "preserve   spaces " + "ä" * 155 + " end"
    bands = [f"[{i * 1000}.125,{(i + 1) * 1000}.125)" for i in range(15)]
    literals = ["zero", "manual", "unknown", "fallback", literal]
    plan = dict(name="bands", source_columns={"readings.csv": ["level"]}, units={"level": "m"},
                operands={}, requires=["validate"], citations=["notes.md:3"], ratio_definitions=[],
                active_policies={}, multi_match_policy={},
                computation_steps=[dict(action="scale", grain=["region"], cite="notes.md:3")],
                intervals={"level": dict(bands=bands, literals=literals, scale={"k": 1000}, boundary="CO")})
    doc["nodes"].extend([dict(id="plan", op="REF", args=["scan"], kind="computation_steps", dependency_plan=plan),
                         dict(id="lit", op="LIT", args=[literal]),
                         dict(id="out", op="REF", args=[formula], unit="m", grain=["field"])])
    indexed, result = resolve_pair(doc, ["out", "plan", "lit"])
    assert len(expected) > 600 and "…" in indexed["summary"]["out"]["expression"]
    assert not result["nodes"] and wire_bytes(result) < 0.6 * wire_bytes(indexed)
    assert "…" not in json.dumps(result["summary"], ensure_ascii=False)
    out = result["summary"]["out"]
    assert out["expression"] == expected and out["grain"] == ["readings.level"]
    assert "m" in out["units"].values()
    assert set(out["sources_and_columns"]["readings.csv"]) == set(doc["sources"][0]["fields"]) - {"region"}
    assert result["summary"]["lit"]["expression"] == "'" + literal + "'"
    rendered = result["summary"]["plan"]
    interval = rendered["intervals"]["level"]
    assert len(interval) > 135 and all(text in interval for text in [*bands, *literals, "k=1000", "CO"])
    assert rendered["units"] == plan["units"] and rendered["grain"] == ["region"]


def test_projection_and_ref_preserve_precedence_and_policy():
    doc = contract()
    doc["nodes"].extend([
        dict(id="delta", op="SUB", args=["upper", "field"]),
        dict(id="wrapper", op="REF", args=["delta"]),
        dict(id="quotient", op="DIV", args=["field", "wrapper"], zero_denominator_policy="ERROR"),
        dict(id="alias", op="LIT", args=["relative level"], dtype="OUT"),
        dict(id="outputs", op="LIT", args=["OUTPUTS"], inputs=[["alias", "quotient"]]),
        dict(id="project", op="PROJECT", args=["scan", "outputs"])])
    _, result = resolve_pair(doc, "project")
    assert result["summary"]["expression"] == 'readings.level / (10 - readings.level) AS "relative level"'
    assert result["summary"]["active_policies"]["zero_denominator_policy"] == "ERROR"
    assert not result["nodes"]


@pytest.mark.parametrize("depth", [9, 18])
def test_shared_dag_instead_of_truncated_or_over_budget_expression(depth):
    doc = contract()
    child = "field"
    for i in range(depth):
        doc["nodes"].append(dict(id=f"op{i}", op="ADD", args=[child, child]))
        child = f"op{i}"
    doc["nodes"].append(dict(id="copy", op="REF", args=[child]))
    _, result = resolve_pair(doc, [child, "copy"])
    assert result["complete"] and not result["delivery"]["inner_budget_pruned"]
    assert "detail_overflow" not in result and "…" not in str(result["summary"])
    assert {s["ast_root"] for s in result["summary"].values()} == {child, "copy"}
    assert len(result["nodes"]) == len({n["id"] for n in result["nodes"]}) == depth + 3
    assert result["sources"][0]["id"] == "src"


def test_unknown_expression_keeps_only_its_dependencies():
    doc = contract()
    doc["nodes"].extend([dict(id="extension", op="CUSTOM", args=["field"], transform="special"),
                         dict(id="another", op="REF", args=["extension"])])
    _, result = resolve_pair(doc, ["ready", "extension", "another"])
    assert {n["id"] for n in result["nodes"]} == {"scan", "field", "extension", "another"}
    assert result["summary"]["extension"] == {"ast_root": "extension"}
    assert result["summary"]["ready"]["expression"] == "1"


def test_compact_monitor_tracks_flags_and_bytes():
    monitor = dab._Monitor(catalog(WitnessGraphLayer(contract(), "readable_compact")))
    assert "item_states" in monitor.manifest()
    assert monitor.execute("browse_semantics", {"query": "calibration"})["items"][0]["id"] == "formula"
    p = monitor.execute("resolve_semantics", dict(mentions=["ready", "pending", "formula"],
                                                  context={"params": {"scale": 2}}))
    assert not p["executable"] and p["item_states"]["formula"]["status"] == "EXECUTABLE"
    assert monitor.delivery == [dict(p["delivery"], complete=True, missing_params=[], invalid_params={},
                                     needs_replay=True)]
    assert monitor.sizes == [size(p)] and monitor.bytes == [wire_bytes(p)] and monitor.truncated == 0
    assert dab._delivery([dict(delivery=monitor.delivery)])["returned_roots"] == 3


def test_view_cli_and_cache_isolation(monkeypatch, tmp_path):
    monkeypatch.setattr(phase3, "PYTHON", tmp_path / "unused")
    monkeypatch.setattr(phase3, "ROOT", tmp_path)
    monkeypatch.setattr(phase3, "sandbox", lambda **kw: None)
    monkeypatch.setattr(phase3, "_environment", lambda: None)
    monkeypatch.setattr(dab, "DATA", tmp_path)
    monkeypatch.setattr(dab, "TMP", tmp_path)
    (tmp_path / "dabstep.duckdb").write_bytes(b"fixture")
    monkeypatch.setitem(sys.modules, "dabstep_eval.llm", SimpleNamespace(ChatClient=lambda **kw: None))
    monkeypatch.setitem(sys.modules, "dabstep_eval.sandbox", SimpleNamespace(DABstepWorkspace=lambda **kw: None))
    monkeypatch.setattr(dab, "_solve", lambda *a: dict(status="ok", forced_final_used=False))
    monkeypatch.setattr(dab, "_grade", lambda row, _: dict(row, official_correct=True, audited_ext_correct=True))
    info = dict(snapshot_id="same", unit="context", build_revision="build", manifest="m", signature="sig",
                validation={}, seconds=0, llm_usage={"endpoint_used": None}, degraded=False)
    directory = tmp_path / "test"
    for view in (None, "readable_compact", "readable_indexed", "readable_compact"):
        argv = ["test", "--out-dir", str(directory)]
        if view:
            argv.extend(["--view", view])
        monkeypatch.setattr(sys, "argv", argv)
        args = phase3.options("dab")
        assert args.view == (view or "readable_indexed")
        dab._evaluate(args, "test", info, None, [dict(task_id="a", level="easy")], ["hash"], lambda: "mock")
    rows = phase3.records(directory / "records.jsonl")
    assert [r["view"] for r in rows] == ["readable_indexed", "readable_compact"]
    assert rows[0]["solver_revision"] != rows[1]["solver_revision"]
    assert rows[0]["solve_key"] != rows[1]["solve_key"]


def test_compact_bytes_cannot_admit_a_related_constraint():
    doc = contract()
    child = "field"
    for i in range(48):
        doc["nodes"].append(dict(id=f"add{i}", op="ADD", args=[child, "ready"], dtype="DECIMAL"))
        child = f"add{i}"
    doc["catalog"][0]["related"] = [child]
    doc["catalog"].append(dict(id=child, name="Increment", kind="constraint"))
    indexed, compact = resolve_pair(doc, ["field", child])
    assert wire_bytes(compact) < 3072 < wire_bytes(indexed)
    _, result = resolve_pair(doc, "term")
    assert result["roots"] == ["field"]
    assert result["related_constraints"] == [dict(id=child, name="Increment")]


def test_large_parameter_set_keeps_every_spec_and_state_under_budget():
    ids = [f"p{i}" for i in range(160)]
    doc = dict(nodes=[dict(id="root", op="LIT", args=[1], params=ids)],
               params=[dict(id=k, name=k, policy="REQUIRED", dtype="INT") for k in ids])
    _, result = resolve_pair(doc, "root")
    assert not result.get("detail_overflow")
    assert set(result["missing_params"]) == {p["id"] for p in result["params"]} == set(ids)
    assert result["item_states"]["root"]["missing_params"] == [
        dict(id=k, name=k, dtype="INT") for k in result["missing_params"]]


def test_default_override_is_visible_even_when_equal_to_default():
    doc = contract()
    doc["params"][1].update(policy="OVERRIDABLE", value="CO")
    slot = doc["unresolved"].pop(1)
    doc["assumptions"] = [dict(slot, selected="CO", param="OVERRIDABLE", exposure="CONDITIONAL")]
    band = next(n for n in doc["nodes"] if n["id"] == "band")
    band.update(unresolved=[], assumptions=["boundary"], interval_boundary="CO")
    for boundary in ("CC", "CO"):
        _, p = resolve_pair(doc, "band", {"params": {"edge": boundary}})
        assert p["params"][0]["value"] == p["assumptions"][0]["selected"] == boundary
        assert p["assumptions"][0]["supplied"] and p["item_states"]["band"]["status"] == "EXECUTABLE"
        assert boundary in p["summary"]["active_policies"]["interval_boundary"]


def test_blocked_slot_cannot_move_to_assumptions():
    doc = contract()
    doc["params"].append(dict(id="p", policy="REQUIRED", slot="forbidden", domain=["yes"]))
    doc["nodes"].append(dict(id="view", op="REF", args=["denied"], params=["p"]))
    _, result = resolve_pair(doc, ["view", "ready"], {"params": {"p": "yes", "scale": 1}})
    assert result["item_states"]["view"]["status"] == "BLOCKED"
    assert result["item_states"]["ready"]["status"] == "EXECUTABLE"
    assert result["unresolved"][0]["exposure"] == "BLOCKED"


def test_projection_missing_output_label_requires_nodes():
    doc = contract()
    doc["nodes"].extend([dict(id="out", op="LIT", args=["OUTPUTS"], inputs=[["unknown", "field"]]),
                         dict(id="view", op="PROJECT", args=["scan", "out"])])
    _, result = resolve_pair(doc, "view")
    assert result["item_states"]["view"]["status"] == "BLOCKED"
    assert result["summary"] == {"ast_root": "view"}
    assert {n["id"] for n in result["nodes"]} == {"scan", "field", "out", "view"}


def test_same_named_sources_and_nested_citation_are_distinct():
    doc = contract()
    doc["sources"].append(dict(id="other_src", name="archive/readings.csv", fields=["level"]))
    doc["nodes"].extend([
        dict(id="other_scan", op="SCAN", args=["other_src"]),
        dict(id="other_level", op="COL", args=["other_scan", "level"]),
        dict(id="delta", op="SUB", args=["formula", "other_level"], unit="m")])
    doc["citations"]["proof"]["line_end"] = 7
    _, result = resolve_pair(doc, "delta", {"params": {"scale": 2}})
    data = result["summary"]
    assert data["expression"] == '"readings.csv".level * :coefficient - "archive/readings.csv".level'
    assert data["units"]["result"] == "m"
    assert data["provenance"] == ["notes.md:3", "notes.md:3-7"]
    assert data["sources_and_columns"] == {"readings.csv": ["level"], "archive/readings.csv": ["level"]}


def test_nonexistent_column_and_shared_failed_check_are_scoped():
    doc = contract()
    doc["nodes"].extend([
        dict(id="unused_field", op="COL", args=["scan", "unknown"]),
        dict(id="both", op="ADD", args=["pending", "field"])])
    _, p = resolve_pair(doc, ["both", "pending", "unused_field", "field"])
    assert p["item_states"]["field"]["status"] == "EXECUTABLE"
    assert p["item_states"]["unused_field"]["missing"] == ["src.unknown"]
    assert p["item_states"]["unused_field"]["status"] == "BLOCKED"
    assert p["item_states"]["both"]["checks_needed"] == p["item_states"]["pending"]["checks_needed"] == ["verify"]
    assert len([c for c in p["checks"] if c["id"] == "verify"]) == 1


def test_direct_source_and_scan_keep_schema():
    for root in ("src", "scan"):
        _, p = resolve_pair(contract(), root)
        assert p["sources"][0]["fields"] == ["level", "region"]


def test_oversize_plan_pages_reassemble_full_details_without_reselection():
    # Only six bands were visible when indexed selection made its decision.
    # Here even the bands by themselves exceed an entire response.
    bands = [f"({i},{i + 1}]" for i in range(2000)]
    literal = 'quote " slash \\ newline\n 日本語'
    plan = dict(name="tiers", source_columns={"measurements": ["base,raw", "target"]}, units={"target": "m"},
                operands={}, requires=["review"], citations=["spec:10", "spec:11", "spec:12", "spec:20"],
                ratio_definitions=[dict(cite="spec:11", text="target / base")],
                calendar=dict(source="events", period="week"),
                active_policies={}, multi_match_policy=dict(
                    multiplicity=dict(selected="ALL_MATCHES", param="OVERRIDABLE"),
                    deduplication=dict(selected="NONE", param="OVERRIDABLE")),
                computation_steps=[dict(action="target = base * scale", grain="sample", cite="spec:10")],
                intervals={"target": dict(bands=bands, literals=[literal], scale={}, boundary="OC")})
    doc = contract()
    doc["nodes"].append(dict(id="plan", op="REF", args=["scan"], kind="computation_steps",
                             dependency_plan=plan, checks=["verify"]))
    offset, fragments = 0, []
    while offset is not None:
        _, p = resolve_pair(doc, ["plan", "ready"], {"detail_offset": offset})
        assert p["item_states"]["plan"]["status"] == "NEEDS_CHECK"
        assert p["item_states"]["ready"]["status"] == "EXECUTABLE"
        page = p["detail_overflow"]
        assert page["offset"] == offset and page["json"]
        fragments.append(page["json"])
        assert page["next_offset"] in (None, offset + len(page["json"]))
        offset = page["next_offset"]
    assert len(fragments) > 1
    full = json.loads("".join(fragments))["summary"]["plan"]
    assert full["intervals"]["target"] == ", ".join(bands) + ", '" + literal + "' OC"
    assert full["expression"] == "target = base * scale"
    assert full["provenance"] == ["spec:10-12,20"]
    assert full["calendar"] == plan["calendar"] and full["grain"] == "sample"
    assert full["sources_and_columns"] == plan["source_columns"]
    assert full["ratio_definitions"] == ["spec:11 target / base"]
    assert all(v in full["active_policies"]["multi_match_policy"]
               for v in ("multiplicity=ALL_MATCHES", "deduplication=NONE", "OVERRIDABLE"))


def test_compact_bytes_cannot_restore_budget_dropped_roots():
    doc = contract()
    roots = []
    for j in range(5):
        child = "field"
        doc["nodes"].append(dict(id=f"const{j}", op="LIT", args=[j]))
        for i in range(50):
            key = f"sum{j}_{i}"
            doc["nodes"].append(dict(id=key, op="ADD", args=[child, f"const{j}"], dtype="DECIMAL"))
            child = key
        roots.append(child)
    indexed, result = resolve_pair(doc, roots)
    assert result["roots"] == roots[:3] and result["delivery"]["budget_dropped_roots"] == roots[3:]
    assert result["delivery"]["inner_budget_pruned"] and not result["delivery"]["missing_refs"]
    assert size(result) < 0.2 * size(indexed)
    assert all(s["status"] == "EXECUTABLE" for s in result["item_states"].values())


def test_same_named_params_keep_their_distinct_bindings():
    doc = contract()
    doc["params"].append(dict(id="second", name="coefficient", dtype="DECIMAL", policy="REQUIRED"))
    doc["nodes"].append(dict(id="second_factor", op="PARAM", args=["second"]))
    _, result = resolve_pair(doc, ["factor", "second_factor"], {"params": {"scale": 2, "second": 7}})
    assert result["summary"]["factor"]["expression"] == ":coefficient[scale]"
    assert result["summary"]["second_factor"]["expression"] == ":coefficient[second]"
    assert {p["id"]:p["value"] for p in result["params"]} == {"scale": 2, "second": 7}
    assert not result["nodes"]
