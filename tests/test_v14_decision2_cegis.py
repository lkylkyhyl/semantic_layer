"""Unit tests for Decision-2 calibrated routing, CEGIS-AST repair hints, and source-grounded blueprints."""
from witnessgraph.induction import client as cl
from witnessgraph.induction.prompts import repair


def test_cegis_ast_repair_hints():
    msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "translate"}]
    h1 = repair(msgs, "{}", "semantic check: relation as output", "DocClauseToAST")
    assert "scalar expression nodes" in h1[-1]["content"]
    h2 = repair(msgs, "{}", "semantic check: detached AST node", "DocClauseToAST")
    assert "transitively reachable" in h2[-1]["content"]
    h3 = repair(msgs, "{}", "semantic check: numeric input required", "DocClauseToAST")
    assert "COUNT_ROWS" in h3[-1]["content"]


def test_decision2_guarded_constant_conservative_threshold(monkeypatch):
    req = {
        "task": "ConditionalRoleJudgment",
        "symbols": [["s0", "SRC", "tbl", "tbl", "e0"], ["s1", "FIELD", "status", "status", "e0"]],
        "evidence": [["e0", "HEADER", '{"source":"tbl","fields":["status"]}']],
        "options": [
            ["o0", "GUARD", ["s0", "s1"], 'GUARDED_CONSTANT on status for ["A"]'],
            ["o1", "ROLE", ["s0", "s1"], "Keep the column as an ordinary attribute"],
        ],
    }
    monkeypatch.setattr(
        cl,
        "_call_decision2",
        lambda txt, q, timeout=45: (
            {"pick": {"probabilities": {"o0": 0.74, "o1": 0.20, "ABSTAIN": 0.06}}},
            120,
        ),
    )
    qc = cl.QwenClient()
    res = cl._propose_with_decision2(qc, req, cl.monotonic() + 30)
    assert res["pick"] == "o1"
    assert res["cite"] == ["e0"]


def test_decision2_l2_arbitration_cites_distinguishing_evidence(monkeypatch):
    req = {
        "task": "L2ConflictArbitration",
        "symbols": [["s0", "SRC", "orders", "orders", "e1"], ["s1", "FIELD", "cid", "cid", "e1"]],
        "evidence": [
            ["e0", "WITNESS", '{"test":"T4","winner":"j1"}'],
            ["e1", "HEADER", '{"source":"orders","fields":["cid"]}'],
        ],
        "options": [
            ["o0", "PATCH", ["s0", "s1"], "BIND to customers on (('cid','id'),)"],
            ["o1", "PATCH", ["s0", "s1"], "OFF"],
        ],
    }
    monkeypatch.setattr(
        cl,
        "_call_decision2",
        lambda txt, q, timeout=45: (
            {"pick": {"probabilities": {"o0": 0.81, "o1": 0.12, "ABSTAIN": 0.07}}},
            150,
        ),
    )
    qc = cl.QwenClient()
    res = cl._propose_with_decision2(qc, req, cl.monotonic() + 30)
    assert res["pick"] == "o0"
    assert "e0" in res["cite"]
