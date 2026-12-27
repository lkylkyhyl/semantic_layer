"""Exercise T2 accounting and resumption with synthetic data and a fake client."""

from collections import deque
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


NO_FILE = dict(ok=True, prompt_tokens=10, completion_tokens=2, tool_calls=[],
               message={"role": "assistant", "content": "No file yet."})
WRITE = dict(ok=True, prompt_tokens=15, completion_tokens=3,
             tool_calls=[{"function": {"arguments": {"code": "write"}}}])


@pytest.fixture
def fake_batch(monkeypatch, tmp_path):
    replies = deque()

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def complete(self, messages, **kwargs):
            return replies.popleft()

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

    def run(max_turns=1):
        return t2._solve_batch("sample", "unit", [question], "none", tmp_path,
                               tmp_path / "run", "unused", max_turns=max_turns)

    return run, replies


def test_normal_and_final_turn_accounting(fake_batch, tmp_path):
    run, replies = fake_batch
    replies.extend([NO_FILE, WRITE])
    result = run()
    assert result["status"] == "ok"
    assert result["usage"] == dict(input_tokens=25, uncached_input_tokens=25,
                                    output_tokens=5, calls=2, failed_calls=0)
    saved = json.loads((tmp_path / "run" / "run.json").read_text())
    assert saved["usage_norm"]["input_total"] == 25
    assert saved["usage_norm"]["output_total"] == 5
    assert run() == result


def test_exhausted_budget_is_a_completed_outcome(fake_batch):
    run, replies = fake_batch
    replies.extend([NO_FILE] * 9)
    result = run(max_turns=8)
    assert result["status"] == "no_output"
    assert result["usage"]["calls"] == 9 and result["usage"]["failed_calls"] == 0
    assert not replies
    assert run(max_turns=8) == result


def test_final_call_failure_remains_resumable(fake_batch):
    run, replies = fake_batch
    replies.extend([NO_FILE, {"ok": False}])
    failed = run()
    assert failed["status"] == "no_output" and failed["usage"]["failed_calls"] == 1
    replies.extend([NO_FILE, WRITE])
    assert run()["status"] == "ok"


@pytest.mark.parametrize("field,value", [("question_uids", ["other"]), ("ontology_spec", "other")])
def test_different_batch_is_never_overwritten(fake_batch, tmp_path, field, value):
    run, replies = fake_batch
    replies.extend([NO_FILE, WRITE])
    record = run()
    record[field] = value
    path = tmp_path / "run/run.json"
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="different batch or ontology"):
        run()
    assert json.loads(path.read_text()) == record


@pytest.mark.parametrize("missing", ["answer", "torn_record"])
def test_incomplete_checkpoint_is_recovered(fake_batch, tmp_path, missing):
    run, replies = fake_batch
    replies.extend([NO_FILE, WRITE])
    assert run()["status"] == "ok"
    if missing == "answer":
        (tmp_path / "run/answers/1.json").unlink()
    else:
        (tmp_path / "run/run.json").write_text('{"status":')
    replies.extend([NO_FILE, WRITE])
    assert run()["status"] == "ok" and not replies
    assert (tmp_path / "run/answers/1.json").is_file()
