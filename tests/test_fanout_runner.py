"""Task-blind SQL packaging, build identity and solver metering."""
import json
import sqlite3
import sys
from types import SimpleNamespace

import pyarrow.parquet as pq
import pytest

from wg_experiments.runners import eval_27b_fanout as runner


def _db(tmp_path):
    path = tmp_path / "demo.sqlite"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE "event log" (id INTEGER PRIMARY KEY, n, payload BLOB);
            INSERT INTO "event log" VALUES (1, 1, X'CA'), (2, 'x', NULL), (3, 2, NULL);
        """)
    return path


def test_packaging_tracks_source_content_and_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "PACKAGED_ROOT", tmp_path / "pkg")
    path = _db(tmp_path)
    desc = tmp_path / "database_description"
    desc.mkdir()
    note = desc / "info.csv"
    note.write_text("field,description\nn,number")
    monkeypatch.setattr(runner, "SAMPLE_CAP", 2)
    pkg, sample, names = runner._package_sqlite_db("bench", "demo", path)
    assert names == {"event_log": "event log"} and sample == {"event_log.parquet": True}
    data = pkg / "event_log.parquet"
    assert pq.read_table(data).to_pydict() == {"id": [1, 2], "n": ["1", "x"], "payload": ["ca", None]}
    size = path.stat().st_size
    with sqlite3.connect(path) as db:
        db.execute('UPDATE "event log" SET n=9 WHERE id=1')
    assert size == path.stat().st_size
    runner._package_sqlite_db("bench", "demo", path)
    assert pq.read_table(data)["n"][0].as_py() == "9"
    note.write_text("field,description\nn,serial")
    runner._package_sqlite_db("bench", "demo", path)
    assert (pkg / "desc_info.csv").read_bytes() == note.read_bytes()
    monkeypatch.setattr(runner, "SAMPLE_CAP", 3)
    _, sample, _ = runner._package_sqlite_db("bench", "demo", path)
    assert not sample[data.name] and pq.read_table(data).num_rows == 3


@pytest.mark.parametrize("turns", [1, 2])
def test_control_meters_flat_chat_usage_including_forced_final(tmp_path, monkeypatch, turns):
    calls = []

    class Client:
        def __init__(self, **options):
            assert not options["enable_thinking"]

        def complete(self, messages, tools, **options):
            assert options == {"max_tokens": 2048, "temperature": 0.0}
            calls.append([t["function"]["name"] for t in tools])
            name = "submit_sql" if len(calls) == 2 else "run_sql"
            sql = 'SELECT count(*) FROM "event log"'
            tc = {"id": "c", "function": {"name": name, "arguments": json.dumps({"sql": sql})}}
            return dict(ok=True, message={"role": "assistant", "tool_calls": [tc]},
                        tool_calls=[tc], prompt_tokens=11, completion_tokens=3)

    monkeypatch.setitem(sys.modules, "dabstep_eval.llm", SimpleNamespace(ChatClient=Client))
    task = dict(id="q", db_id="demo", db_path=_db(tmp_path), question="Count events.")
    record = runner._solve_one_task(task, "no_graph", "unused", None, turns)
    assert calls == [["run_sql", "submit_sql"], ["submit_sql"] if turns == 1 else calls[0]]
    assert record["usage"] == dict(calls=2, prompt_tokens=22, completion_tokens=6)
    assert record["sql"].rstrip(";") == 'SELECT count(*) FROM "event log"'


def test_resume_requires_same_revision_v16_modules_and_m2_policy(tmp_path, monkeypatch):
    from witnessgraph.induction import client
    from witnessgraph.ir import Completeness
    from witnessgraph.registry import SourceRegistry

    monkeypatch.setattr(runner, "PACKAGED_ROOT", tmp_path/"pkg")
    monkeypatch.setattr(runner, "sandbox", lambda **kw: None)
    monkeypatch.setattr(runner, "_environment", lambda: None)
    monkeypatch.setattr(runner, "versions", lambda target: {"build_revision": "rev1"})
    monkeypatch.setenv("WG_M2", "1")
    monkeypatch.setenv("WG_M2_BUDGET_RATIO", "0.5")
    monkeypatch.setenv("WG_V16_MODULES", "mb,ma")
    pkg, sampled, _ = runner._package_sqlite_db("bench", "demo", _db(tmp_path))
    registry = SourceRegistry(pkg, allowed=["event_log.parquet", "schema.sql"])
    registry.register("event_log.parquet")
    registry.register("schema.sql", completeness=Completeness.SCHEMA_ONLY)
    signature, _ = runner._build_signature(
        "rev1", "dab", "bench/demo", "wg_27b_auto", registry.manifest_hash, neural_env=runner.os.environ
    )
    directory = tmp_path/"release"
    marker = dict(signature=signature, degraded=False, snapshot_id="snap")
    runner.save(directory/"build.json", marker)
    verified = []
    monkeypatch.setattr(runner, "_verify", lambda path, info: verified.append((path, info)))

    def rebuild(url):
        raise RuntimeError("expected new build")

    monkeypatch.setattr(client, "endpoints", rebuild)
    args = ("bench", "demo", pkg, json.dumps(sampled), directory, "offline")
    monkeypatch.setenv("WG_V16_MODULES", "ma,mb")
    runner._build_worker(*args)
    assert verified == [(directory, marker)]
    for key, value in [("WG_M2_BUDGET_RATIO", "1"), ("WG_V16_MODULES", "none")]:
        with monkeypatch.context() as trial:
            trial.setenv(key, value)
            with pytest.raises(RuntimeError, match="expected new build"):
                runner._build_worker(*args)
    monkeypatch.setattr(runner, "versions", lambda target: {"build_revision": "rev2"})
    with pytest.raises(RuntimeError, match="expected new build"):
        runner._build_worker(*args)
