"""Offline unit tests for asymmetric Qwen3-Embedding-0.6B, CAC calibration, zero-hallucination verification, and T4 VoI."""
import numpy as np

from witnessgraph.induction import client as cl
from wg_experiments.validation.cases.helpers import model


def test_asymmetric_query_and_bare_target_cards():
    captured = []
    def fake_transport(url, payload, timeout=20.0):
        captured.append((url, payload))
        n = len(payload["input"])
        vecs = [[1.0 if j == (i % 4) else 0.1 for j in range(8)] for i in range(n)]
        return {"data": [{"index": i, "embedding": vecs[i]} for i in range(n)]}

    pool = cl.BatchVLLMPoolClient(transport=fake_transport)
    q_vecs, d_vecs = pool.embed_asymmetric(["table: fact | column: yr"], ["table: dim_year | column: Year"])
    assert q_vecs.shape == (1, 8) and d_vecs.shape == (1, 8)
    inputs = captured[0][1]["input"]
    assert inputs[0].startswith(cl.ASYM_QUERY_PREFIX)
    assert not inputs[1].startswith("Instruct:")
    assert inputs[1] == "table: dim_year | column: Year"


def test_cac_invariance_to_lake_logit_shift_and_scale():
    raw_cand = np.array([0.08, 0.015, 0.45])
    raw_neg = np.array([0.001, 0.003, 0.006, 0.015, 0.025, 0.040])
    p1, z1 = cl.calibrate_logits_cac(raw_cand, raw_neg)

    def shift_probs(p):
        l = np.log(p / (1.0 - p))
        l2 = 1.7 * l + 2.3
        return 1.0 / (1.0 + np.exp(-l2))

    p2, z2 = cl.calibrate_logits_cac(shift_probs(raw_cand), shift_probs(raw_neg))
    assert np.allclose(z1, z2, atol=1e-4)
    assert np.allclose(p1, p2, atol=1e-4)
    assert p1[2] > 0.55 > p1[0] > p1[1]


def test_neural_nomination_vetoed_by_pyarrow_measure_zero_hallucination(tmp_path, monkeypatch):
    def fake_transport(url, payload, timeout=20.0):
        if url.endswith("/embeddings"):
            n = len(payload["input"])
            return {"data": [{"index": i, "embedding": [1.0, 0.5, 0.2, 0.1]} for i in range(n)]}
        n = len(payload["text_1"])
        scores = [0.92 if i == 0 else 0.01 for i in range(n)]
        return {"data": [{"index": i, "score": s} for i, s in enumerate(scores)]}

    monkeypatch.setenv("WG_NEURAL", "1")
    monkeypatch.setattr(cl, "_neural_http", fake_transport)
    b = model(
        tmp_path,
        orders="fact_code,amt\nX1,10\nX2,20\nX3,30\nX4,40",
        catalog="cat_key,title\nK1,a\nK2,b\nK3,c\nK4,d",
    )
    selected = [
        b.pool.choices[k].values[b.solver.assignment[k]]
        for k in b.pool.links
        if b.pool.choices[k].values[b.solver.assignment[k]] is not None
    ]
    assert not selected


def test_neural_nomination_recovers_valid_synonym_fk(tmp_path, monkeypatch):
    def fake_transport(url, payload, timeout=20.0):
        if url.endswith("/embeddings"):
            out = []
            for i, txt in enumerate(payload["input"]):
                vec = [0.95, 0.2, 0.1, 0.0] if ("acq_ref" in txt or "bank_pk" in txt) else [0.0, 0.1, 0.9, 0.2]
                out.append({"index": i, "embedding": vec})
            return {"data": out}
        scores = []
        for a, b in zip(payload["text_1"], payload["text_2"]):
            scores.append(0.88 if ("acq_ref" in a and "bank_pk" in b) else 0.005)
        return {"data": [{"index": i, "score": s} for i, s in enumerate(scores)]}

    monkeypatch.setenv("WG_NEURAL", "1")
    monkeypatch.setattr(cl, "_neural_http", fake_transport)
    b = model(
        tmp_path,
        txns="txn_no,acq_ref,amt\nT1,BK01,10\nT2,BK02,20\nT3,BK01,15\nT4,BK03,40\nT5,BK04,12",
        banks="bank_pk,country\nBK01,DE\nBK02,FR\nBK03,NL\nBK04,ES",
    )
    selected = [
        b.pool.choices[k].values[b.solver.assignment[k]]
        for k in b.pool.links
        if b.pool.choices[k].values[b.solver.assignment[k]] is not None
    ]
    assert any(j.pairs == (("acq_ref", "bank_pk"),) and "NEURAL_CAC" in j.reasons for j in selected)


def test_virtual_layout_join_review_guard():
    from types import SimpleNamespace
    from witnessgraph.induction.review import _join_evidence

    left = SimpleNamespace(id="r_left", name="wide_stats", fields={}, context=SimpleNamespace(completeness="COMPLETE"))
    right = SimpleNamespace(id="r_right", name="dim_year", fields={}, context=SimpleNamespace(completeness="COMPLETE"))
    j1 = SimpleNamespace(id="j1", right="r_right", pairs=(("year", "Year"),), kind="STRICT_FK",
                         range_collision=False, left_layout="bundle_period_1", right_layout=None)
    j2 = SimpleNamespace(id="j2", right="r_right", pairs=(("year", "CalendarYear"),), kind="STRICT_FK",
                         range_collision=False, left_layout="bundle_period_1", right_layout=None)
    choice = SimpleNamespace(owner="r_left", values={"j1": j1, "j2": j2, "OFF": None})
    docs = SimpleNamespace(by_field={}, clauses=[SimpleNamespace(text="year references dim_year")])
    assert _join_evidence({"r_left": left, "r_right": right}, choice, ("j1", "j2"), docs) is None
