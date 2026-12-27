"""Exercise T2 accounting without accessing questions, ontologies or a model."""

import json
import sys
from types import ModuleType

import pytest

from wg_experiments.runners import eval_27b_ob_t2 as t2


@pytest.mark.parametrize(("response", "expected"), [
    ({"prompt_tokens": 17, "completion_tokens": 3}, (17, 3)),
    ({"usage": {"prompt_tokens": 21, "completion_tokens": 7}}, (21, 7)),
    ({"prompt_tokens": 4, "usage": {"prompt_tokens": 4, "completion_tokens": 1}}, (4, 1)),
    ({"ok": False, "usage": None}, (0, 0)),
])
def test_token_counts(response, expected):
    assert t2._token_counts(response) == expected


def test_normal_and_final_turn_accounting(monkeypatch, tmp_path):
    replies = iter([
        dict(ok=True, prompt_tokens=10, completion_tokens=2, tool_calls=[],
             message={"role": "assistant", "content": "No file yet."}),
        dict(ok=True, prompt_tokens=15, completion_tokens=3,
             tool_calls=[{"function": {"arguments": {"code": "write"}}}]),
    ])

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def complete(self, messages, **kwargs):
            return next(replies)

    def write_answer(code, workdir):
        assert code == "write"
        (workdir / "out" / "1.json").write_text('{"id":"1","answer":1}')

    for name, child in (("dabstep_eval", "llm"), ("eob_t2", "agent_view")):
        mod, sub = ModuleType(name), ModuleType(f"{name}.{child}")
        setattr(mod, child, sub)
        monkeypatch.setitem(sys.modules, name, mod)
        monkeypatch.setitem(sys.modules, sub.__name__, sub)
    sys.modules["dabstep_eval.llm"].ChatClient = FakeClient
    sys.modules["eob_t2.agent_view"].resolve_ontology_dir = lambda *_: (None, "none")
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setenv("EOB_T1_DIR", str(tmp_path))
    monkeypatch.setenv("EOB_GOLD_DIR", str(tmp_path))
    for key in ("LAKES", "SCRATCH_T2", "FOLLOWUP", "O"):
        monkeypatch.setattr(t2, key, tmp_path)
    monkeypatch.setattr(t2, "_exec_python_in_workdir", write_answer)
    (tmp_path / "sample" / "unit").mkdir(parents=True)
    question = dict(dataset="sample", unit="unit", qid="1", question="1?", answer_type="scalar")
    result = t2._solve_batch("sample", "unit", [question], "none", tmp_path,
                             tmp_path / "run", "unused", max_turns=1)
    assert result["status"] == "ok"
    assert result["usage"] == dict(input_tokens=25, uncached_input_tokens=25,
                                    output_tokens=5, calls=2, failed_calls=0)
    saved = json.loads((tmp_path / "run" / "run.json").read_text())
    assert saved["usage_norm"]["input_total"] == 25
    assert saved["usage_norm"]["output_total"] == 5
