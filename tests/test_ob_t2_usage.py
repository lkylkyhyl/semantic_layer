"""Exercise T2 accounting, isolation and resumption with offline model responses."""

from collections import deque
from copy import deepcopy
import io
import json
import sys
from types import ModuleType
import urllib.request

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

def tool(args, name="run_python", cid="call"):
    return {"id": cid, "function": {"name": name, "arguments": args}}


def response(*calls):
    return dict(ok=True, prompt_tokens=15, completion_tokens=3, tool_calls=list(calls))


WRITE = response(tool({"code": "write"}))


@pytest.fixture
def fake_batch(monkeypatch, tmp_path):
    replies = deque()

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def complete(self, messages, **kwargs):
            run.history.append(deepcopy(messages))
            reply = replies.popleft()
            if isinstance(reply, Exception):
                raise reply
            return reply

    def write_answer(code, workdir, *, read_lake, timeout_s):
        run.executed.append(code)
        if code == "write":
            (workdir / "out" / "1.json").write_text(run.answer)
            if run.csv is not None:
                (workdir / "out" / "1.csv").write_text(run.csv)
        elif code == "launch":
            raise OSError("launch failed")
        else:
            assert code in ("error", "timeout", "noop")
        return dict(exit_code={"error": 3, "timeout": 124}.get(code, 0), timed_out=code=="timeout",
                    isolation="landlock", stdout="output", stderr="failure" if code=="error" else "",
                    stdout_truncated=False, stderr_truncated=False)

    for name, child in (("dabstep_eval", "llm"), ("eob_t2", "agent_view")):
        mod, sub = ModuleType(name), ModuleType(f"{name}.{child}")
        setattr(mod, child, sub)
        monkeypatch.setitem(sys.modules, name, mod)
        monkeypatch.setitem(sys.modules, sub.__name__, sub)
    sys.modules["dabstep_eval.llm"].ChatClient = FakeClient
    view = sys.modules["eob_t2.agent_view"]
    view.T1, view.GOLD, view._T1_INDEX = tmp_path, tmp_path, None
    view.resolve_ontology_dir = lambda *_: (None, "none")
    monkeypatch.setattr(sys, "path", sys.path.copy())
    for key in ("LAKES", "SCRATCH_T2", "FOLLOWUP", "O"):
        monkeypatch.setattr(t2, key, tmp_path)
    monkeypatch.setattr(t2, "_exec_python_in_workdir", write_answer)
    (tmp_path / "sample" / "unit").mkdir(parents=True)
    question = dict(dataset="sample", unit="unit", qid="1", question="1?", answer_type="scalar")

    def run(max_turns=1, kind="scalar", spec="none"):
        return t2._solve_batch("sample", "unit", [dict(question, answer_type=kind)], spec, tmp_path,
                               tmp_path / "run", "unused", max_turns=max_turns)

    run.executed, run.history = [], []
    run.answer, run.csv = '{"id":"1","answer":1}', None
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
    entry, = saved["tool_calls"]
    assert entry["turn"] == 2 and entry["final"] and entry["tool_call_id"] == "call"
    assert entry["exit_code"] == 0 and entry["execution_status"] == "ok" and not entry["timed_out"]
    assert saved["isolation"] == {"landlock": 1, "failed": 0} and saved["audit_clean"] is None
    assert saved["outcome"] == "delivered" and entry["answer_validation"]["1"]["status"] == "ok"
    assert entry["prompt_digest"] == saved["turns"][1]["prompt_digest"]
    assert run() == result


def test_exhausted_budget_is_a_completed_outcome(fake_batch):
    run, replies = fake_batch
    replies.extend([NO_FILE] * 9)
    result = run(max_turns=8)
    assert result["status"] == "no_output"
    assert result["outcome"] == "budget_exhausted"
    assert result["usage"]["calls"] == 9 and result["usage"]["failed_calls"] == 0
    assert not replies
    assert run(max_turns=8) == result


def test_final_call_failure_remains_resumable(fake_batch):
    run, replies = fake_batch
    replies.extend([NO_FILE, {"ok": False}])
    failed = run()
    assert failed["status"] == "no_output" and failed["usage"]["failed_calls"] == 1
    assert failed["outcome"] == "model_failure"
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


@pytest.mark.parametrize("args", [
    "{", '{"code":"write","code":"write"}', "null", "1", "[]", '"write"', None, [], 1, {},
    {"code": ""}, {"code": "\n \t"}, {"code": False}, {"code": 0}, {"code": None},
    {"code": {}}, {"code": "write", "extra": 1},
])
def test_malformed_arguments_never_execute_empty_code(fake_batch, args):
    run, replies = fake_batch
    replies.extend([NO_FILE, response(tool(args))])
    record = run()
    assert not run.executed and record["outcome"] == "tool_failure"
    entry, = record["tool_calls"]
    assert entry["final"] and entry["parse_status"] == "error"
    assert entry["execution_status"] == "not_executed" and entry["exit_code"] is None
    assert "argument error" in entry["stderr"] and not entry["timed_out"]
    # Exhausted symmetric budget with working isolation is completed (no free retry).
    assert run() == record and not replies


def test_nonobject_and_wrong_tool_are_recoverable(fake_batch):
    run, replies = fake_batch
    replies.extend([response(tool("[]", cid="a"), tool({"code": "write"}, "different", "b"),
                             tool({"code": ""}, cid=None)),
                    response(tool('{"code":"write"}'))])
    record = run()
    assert record["status"] == "ok" and run.executed == ["write"]
    assert [e["parse_status"] for e in record["tool_calls"]] == ["error"]*3 + ["ok"]
    assistant, *observations = run.history[1][2:-1]
    ids = [c["id"] for c in assistant["tool_calls"]]
    assert len(set(ids)) == 3 and ids[:2] == ["a", "b"]
    assert [m["tool_call_id"] for m in observations] == ids
    assert all(m["role"] == "tool" and "argument error" in m["content"] for m in observations)
    assert run() == record


@pytest.mark.parametrize("code,exit_code,status,outcome", [
    ("error", 3, "error", "tool_failure"),
    ("launch", None, "launch_error", "isolation_failure"),
])
def test_final_execution_failure_is_recorded(fake_batch, tmp_path, code, exit_code, status, outcome):
    run, replies = fake_batch
    replies.extend([response(tool(dict(code="noop"))), response(tool(dict(code=code)))])
    failed = run()
    assert failed["outcome"] == outcome and failed["usage"]["failed_calls"] == 0
    first, final = json.loads((tmp_path/"run/run.json").read_text())["tool_calls"]
    assert not first["final"] and first["stdout"] == "output"
    assert final["final"] and final["exit_code"] == exit_code and final["stderr"]
    assert final["execution_status"] == status and failed["isolation"]["failed"] == int(code=="launch")
    if outcome == "isolation_failure":
        replies.extend([NO_FILE, WRITE])
        assert run()["status"] == "ok"
    else:
        assert run() == failed and not replies


def test_final_timeout_is_distinguishable_from_no_write(fake_batch, tmp_path):
    run, replies = fake_batch
    replies.extend([NO_FILE, response(tool(dict(code="timeout")))])
    failed = run()
    entry, = failed["tool_calls"]
    assert entry["timed_out"] and entry["exit_code"] == 124 and entry["stdout"] == "output"
    assert failed["outcome"] == "tool_failure"
    assert run() == failed and not replies
    (tmp_path/"run/run.json").unlink()
    replies.extend([NO_FILE, response(tool(dict(code="noop")))])
    result = run()
    assert result["outcome"] == "budget_exhausted" and not result["tool_calls"][0]["timed_out"]
    assert run() == result


def test_valid_delivery_survives_subsequent_nonfatal_tool_error(fake_batch):
    run, replies = fake_batch
    replies.extend([WRITE, response(tool(dict(code="error"))),
                    dict(NO_FILE, message={"role": "assistant", "content": "DONE"})])
    record = run(max_turns=3)
    assert record["outcome"] == "delivered" and record["status"] == "ok"
    assert [e["execution_status"] for e in record["tool_calls"]] == ["ok", "error"]
    assert run(max_turns=3) == record


def test_model_exception_is_metered_and_retryable(fake_batch):
    run, replies = fake_batch
    replies.extend([NO_FILE, ConnectionError("abandoned")])
    failed = run()
    assert failed["outcome"] == "model_failure" and failed["turns"][-1]["final"]
    assert failed["usage"]["calls"] == 2 and failed["usage"]["failed_calls"] == 1
    replies.extend([NO_FILE, WRITE])
    assert run()["status"] == "ok"


TABLE = '{"id":"1","csv_file":"1.csv"}'


@pytest.mark.parametrize("kind,answer,csv", [
    ("scalar", "{", None), ("scalar", "{}", None), ("scalar", "[]", None),
    ("scalar", '{"id":"2","answer":1}', None), ("scalar", '{"id":"1","answer":true}', None),
    ("scalar", '{"id":"1","answer":1,"answer":2}', None), ("scalar", '{"id":"1","answer":NaN}', None),
    ("scalar", '{"id":"1","answer":1e400}', None), ("scalar", '{"id":"1","answer":""}', None),
    ("scalar", '{"id":"1","answer":2}', "col\n2\n"),
    ("numeric_exact", '{"id":"1","answer":"1"}', None), ("string_approximate", '{"id":"1","answer":1}', None),
    ("list_exact", '{"id":"1","answer":[[1]]}', None), ("list_approximate", '{"id":"1","answer":"[]"}', None),
    ("table", '{"id":"1","answer":{}}', "col\n1"), ("table", TABLE, None), ("table", TABLE, ""),
    ("table", TABLE, "\n"), ("table", TABLE, "col,\n1,2\n"), ("table", TABLE, "left,right\n1\n"),
    ("table", TABLE, 'a,b\n"x,y\n'), ("table", TABLE, "\x00\n"), ("table", TABLE, " \n"),
    ("table", '{"id":"1","csv_file":"../1.csv"}', "col\n2"),
])
def test_invalid_json_or_missing_csv_is_not_ok(fake_batch, tmp_path, kind, answer, csv):
    run, replies = fake_batch
    run.answer, run.csv = answer, csv
    replies.extend([NO_FILE, WRITE])
    record = run(kind=kind)
    assert record["status"] == "invalid" and record["outcome"] == "invalid_delivery"
    assert record["answer_validation"]["1"]["status"] == "invalid"
    assert record["n_answer_files"] == 0 and not list((tmp_path/"run/answers").iterdir())
    assert run(kind=kind) == record and not replies
    # Injecting an invalid file into answers/ invalidates the checkpoint cleanly.
    (tmp_path/"run/answers/1.json").write_text("{")
    run.answer, run.csv = '{"id":"1","answer":3}', None
    replies.extend([NO_FILE, WRITE])
    assert run()["status"] == "ok"


@pytest.mark.parametrize("kind,answer,csv", [
    ("scalar", '{"id":"1","answer":"uncertain"}', None),
    ("list_exact", '{"id":"1","answer":["item",1]}', None),
    ("numeric_approximate", '{"id":"1","answer":1.234567}', None),
    ("table", TABLE, 'label,count\n"one, two",3\n'), ("table", TABLE, "header\n"),
    ("table", '{"id":"1","csv_file":"1.csv","answer":{"rows":[]}}', "col\n1\n"),
])
def test_scalar_string_and_csv_only_official_contract(fake_batch, tmp_path, kind, answer, csv):
    run, replies = fake_batch
    run.answer, run.csv = answer, csv
    replies.extend([NO_FILE, WRITE])
    record = run(kind=kind)
    assert record["status"] == "ok" and run(kind=kind) == record
    assert (tmp_path/"run/answers/1.json").read_text() == answer
    if csv is not None:
        assert (tmp_path/"run/answers/1.csv").read_text() == csv
    prompt = run.history[0][0]["content"]
    assert all(s in prompt for s in ("./ontology/", "./lake/", "or a string", "CSV is authoritative",
                                     "optional", "Do not round"))


@pytest.mark.parametrize("file,replacement", [
    ("1.json", "{"), ("1.json", TABLE[:-1]+',"notes":"changed"}'),
    ("1.csv", ""), ("1.csv", "label\n2\n"), ("1.csv", None),
])
def test_resume_rejects_corrupt_delivery(fake_batch, tmp_path, file, replacement):
    run, replies = fake_batch
    run.answer, run.csv = TABLE, "label\n1\n"
    replies.extend([NO_FILE, WRITE])
    assert run(kind="table")["status"] == "ok"
    path = tmp_path/"run/answers"/file
    if replacement is None:
        path.unlink()
    else:
        path.write_text(replacement)
    replies.extend([NO_FILE, WRITE])
    assert run(kind="table")["status"] == "ok" and not replies
    assert path.read_text() == (run.csv if file.endswith(".csv") else run.answer)


def test_changed_ontology_invalidates_checkpoint(fake_batch):
    run, replies = fake_batch
    view = sys.modules["eob_t2.agent_view"]
    view.resolve_ontology_dir = lambda *_: ("source", "pred_ok")
    marker = "one"

    def export(src, dest, unit):
        dest.mkdir()
        (dest/"unit.semantic_model.yaml").write_text("datasets: []\n# "+marker)
        return ["unit.semantic_model.yaml"]

    view.export_agent_view = export
    replies.extend([NO_FILE, WRITE])
    first = run(spec="pred:test")
    assert run(spec="pred:test") == first
    marker = "two"
    replies.extend([NO_FILE, WRITE])
    second = run(spec="pred:test")
    assert not replies and second["prompt_digest"] == first["prompt_digest"]
    assert second["ontology_digest"] != first["ontology_digest"]
    assert second["checkpoint_fingerprint"] != first["checkpoint_fingerprint"]


def test_controller_change_or_missing_tool_trace_invalidates_resume(fake_batch, tmp_path):
    run, replies = fake_batch
    replies.extend([NO_FILE, WRITE])
    record = run()
    record["tool_calls"] = []
    (tmp_path/"run/run.json").write_text(json.dumps(record))
    replies.extend([NO_FILE, WRITE])
    assert run()["tool_calls"] and not replies
    replies.extend([NO_FILE, NO_FILE, WRITE])
    revised = run(max_turns=2)
    assert revised["checkpoint_fingerprint"] != record["checkpoint_fingerprint"]
    assert revised["usage"]["calls"] == 3 and not replies


@pytest.mark.parametrize("bad", [None, {"ok":True,"tool_calls":"bad"}, {"ok":True,"message":"text"},
                                 {"ok":True,"usage":[1]}, {"ok":True,"completion_tokens":-2},
                                 {"ok":True}, dict(NO_FILE,tool_calls={}), dict(NO_FILE,message=[]),
                                 dict(NO_FILE,usage=[]), dict(NO_FILE,prompt_tokens=-0.5),
                                 dict(NO_FILE,completion_tokens=True)])
def test_malformed_model_envelope_is_not_budget_exhaustion(fake_batch,bad):
    run, replies = fake_batch
    replies.extend([NO_FILE,bad])
    record = run()
    assert record["outcome"] == "model_failure" and record["usage"]["failed_calls"] == 1
    assert record["tool_calls"] == [] and not run.executed


def test_final_multicall_failure_cannot_be_hidden_by_a_noop(fake_batch):
    run, replies = fake_batch
    replies.extend([NO_FILE,response(tool(dict(code="timeout")),tool(dict(code="noop")))])
    record = run()
    assert record["outcome"] == "tool_failure" and record["usage"]["failed_calls"] == 0
    assert [entry["execution_status"] for entry in record["tool_calls"]] == ["timeout","ok"]
    assert len({e["tool_call_id"] for e in record["tool_calls"]}) == 2
    assert run() == record and not replies


def test_isolation_failure_stops_the_batch_before_any_later_calls(fake_batch):
    run, replies = fake_batch
    replies.append(response(tool({"code":"launch"}),tool({"code":"write"})))
    record = run()
    assert record["outcome"] == "isolation_failure" and record["usage"]["calls"] == 1
    assert run.executed == ["launch"] and record["n_answer_files"] == 0
    replies.extend([NO_FILE, WRITE])
    assert run()["outcome"] == "delivered" and not replies


@pytest.mark.parametrize("ledger,field", [("usage_norm","model_calls"), ("usage","uncached_input_tokens")])
def test_inconsistent_usage_invalidates_resume(fake_batch,tmp_path,ledger,field):
    run, replies = fake_batch
    replies.extend([NO_FILE,WRITE])
    record = run()
    record[ledger][field] += 1
    (tmp_path/"run/run.json").write_text(json.dumps(record))
    replies.append(WRITE)
    assert run()["usage"]["calls"]==1 and not replies


def test_ordinary_tool_success_and_private_thoughts_are_not_persisted(fake_batch,tmp_path):
    run, replies = fake_batch
    replies.extend([dict(WRITE,message={"role":"assistant","content":"","reasoning_content":"private notes"}),
                    dict(NO_FILE,message={"role":"assistant","content":"DONE"})])
    record = run(max_turns=3)
    assert record["outcome"] == "delivered" and record["usage"]["calls"] == 2
    entry, = record["tool_calls"]
    assert not entry["final"] and entry["turn"] == 1
    assert "private notes" not in (tmp_path/"run/run.json").read_text()
    assert run(max_turns=3) == record


def test_output_symlink_is_invalid_even_for_a_matching_payload(tmp_path):
    answers = tmp_path/"answers"
    answers.mkdir()
    external = tmp_path/"external"
    external.write_text('{"id":"1","answer":1}')
    (answers/"1.json").symlink_to(external)
    result = t2._validate_answer(answers, dict(qid="1",answer_type="scalar"))
    assert result["status"] == "invalid" and "symlink" in result["error"]


def test_ontology_resolver_state_is_restored_on_success_and_error(fake_batch, tmp_path):
    view = sys.modules["eob_t2.agent_view"]
    view._T1_INDEX = {"old": "index"}
    before = view.T1, view.GOLD, view._T1_INDEX
    def resolve(spec, dataset, unit):
        assert view._T1_INDEX is None and view.T1 == tmp_path/"fresh"
        view._T1_INDEX = {"new": "index"}
        if spec == "fail":
            raise ValueError("resolver failure")
        return None, spec
    view.resolve_ontology_dir = resolve
    assert t2._resolve_ontology(view, "none", "d", "u", tmp_path/"fresh") == (None, "none")
    assert (view.T1, view.GOLD, view._T1_INDEX) == before
    with pytest.raises(ValueError, match="resolver failure"):
        t2._resolve_ontology(view, "fail", "d", "u", tmp_path/"fresh")
    assert (view.T1, view.GOLD, view._T1_INDEX) == before


def test_answer_tool_lake_read_only_and_no_unrelated_data(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(t2.O))
    lake, work = tmp_path/"lake_data", tmp_path/"work"
    lake.mkdir()
    work.mkdir()
    (lake/"values.csv").write_text("col\n3\n4\n")
    (work/"lake").symlink_to(lake, target_is_directory=True)
    (work/"tasks.json").write_text("[]")
    (work/"ontology").mkdir()
    (work/"ontology"/"view.yaml").write_text("{}")
    (tmp_path/"unrelated").write_text("synthetic")
    code = """
import pandas as pd, pyarrow, duckdb, socket
from pathlib import Path
assert pd.read_csv('lake/values.csv').col.sum() == 7
assert duckdb.sql('select 7').fetchone()[0] == 7
Path('out/result').write_text('valid')
for action in [lambda:socket.socket(),
               lambda:Path('lake/values.csv').write_text('changed'),lambda:Path('../unrelated').read_text(),
               lambda:Path('tasks.json').write_text('changed'),lambda:Path('ontology/view.yaml').write_text('changed')]:
    try:
        action()
    except PermissionError:
        continue
    raise RuntimeError('missing isolation')
print('isolated tool OK')
"""
    msg=t2._exec_python_in_workdir(code,work,read_lake=lake)
    assert msg["exit_code"] == 0 and "isolated tool OK" in msg["stdout"], msg
    assert msg["isolation"] == "landlock" and not msg["timed_out"]
    assert (lake/"values.csv").read_text()=="col\n3\n4\n"
    assert (work/"out"/"result").read_text()=="valid"


def test_27b_chat_client_runs_both_turns_in_landlock_offline(tmp_path, monkeypatch):
    """Use the installed ChatClient and official sandbox, intercepting HTTP before any I/O."""
    monkeypatch.syspath_prepend(str(t2.O))
    monkeypatch.syspath_prepend(str(t2.BASE.parent/"decision_eval_20261208"))
    monkeypatch.setattr(t2,"LAKES",tmp_path/"lakes")
    monkeypatch.setattr(t2,"SCRATCH_T2",tmp_path/"scratch")
    lake = t2.LAKES/"sample"/"unit"
    lake.mkdir(parents=True)
    (lake/"values.csv").write_text("col\n3\n4\n")
    first = """
import csv
from pathlib import Path
with open('lake/values.csv') as f:
    total = sum(int(row['col']) for row in csv.DictReader(f))
Path('tmp/total').write_text(str(total))
print(total)
"""
    final = """
import json
from pathlib import Path
task, = json.loads(Path('tasks.json').read_text())
out = Path('out') / task['id']
out.with_suffix('.csv').write_text('total\\n' + Path('tmp/total').read_text() + '\\n')
out.with_suffix('.json').write_text(json.dumps(dict(id=task['id'],csv_file=out.name+'.csv')))
"""
    requests = []
    def offline(request, *, timeout):
        payload = json.loads(request.data)
        assert timeout==t2._MODEL_TIMEOUT and payload["chat_template_kwargs"]=={"enable_thinking":False}
        assert payload["tools"]==[t2._TOOL_RUN_PYTHON] and payload["tool_choice"]=="auto"
        assert all(payload[k]==v for k,v in t2._COMPLETION_OPTIONS.items())
        requests.append(payload)
        code = first if len(requests)==1 else final
        call = dict(tool(json.dumps({"code":code})),type="function")
        message = dict(role="assistant",content=None,tool_calls=[call])
        body = dict(choices=[dict(message=message,finish_reason="tool_calls")],
                    usage=dict(prompt_tokens=23,completion_tokens=4))
        return io.BytesIO(json.dumps(body).encode())

    monkeypatch.setattr(urllib.request,"urlopen",offline)
    question = dict(dataset="sample",unit="unit",qid="report",question="Compute the total.",answer_type="table")
    args = ("sample","unit",[question],"none",tmp_path,tmp_path/"run","http://unused.invalid/v1/chat/completions")
    record = t2._solve_batch(*args,max_turns=1)
    assert record["model"]=="qwen27b" and record["outcome"]=="delivered"
    assert record["isolation"]==dict(landlock=2,failed=0)
    assert [e["final"] for e in record["tool_calls"]]==[False,True]
    assert record["usage"]==dict(calls=2,failed_calls=0,input_tokens=46,uncached_input_tokens=46,output_tokens=8)
    assert (tmp_path/"run/answers/report.csv").read_text()=="total\n7\n"
    assert requests[1]["messages"][-2]["role"]=="tool" and "7\n" in requests[1]["messages"][-2]["content"]
    assert "FINAL STEP" in requests[1]["messages"][-1]["content"]
    assert t2._solve_batch(*args,max_turns=1)==record and len(requests)==2
    assert not list(t2.SCRATCH_T2.iterdir())


def test_tool_streams_and_timeouts_are_bounded(tmp_path):
    def execute(script, timeout=5):
        return t2._tool_result([sys.executable, "-B", "-c", script], tmp_path, {}, timeout)

    large = execute("import sys; print('a'*1000000); print('b'*1000000, file=sys.stderr); sys.exit(124)")
    assert large["exit_code"] == 124 and not large["timed_out"]
    assert large["stdout_truncated"] and large["stdout"] == "a"*t2._STDOUT_LIMIT
    assert large["stderr_truncated"] and large["stderr"] == "b"*t2._STDERR_LIMIT
    expired = execute("import time,sys; print('started',flush=True); "
                      "print('warning',file=sys.stderr,flush=True); time.sleep(20)", timeout=1)
    assert expired["exit_code"] == 124 and expired["timed_out"]
    assert expired["stdout"].strip() == "started" and expired["stderr"].strip() == "warning"
