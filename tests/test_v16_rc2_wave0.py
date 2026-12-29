"""Ablation cache isolation with synthetic sources and no model endpoints."""
import json
import sys
from types import SimpleNamespace

import pytest

from wg_experiments.runners import eval_27b_dab as dab
from wg_experiments.runners import eval_27b_ob_relbench as relbench
from wg_experiments.runners import phase3, revisions


@pytest.mark.parametrize("target", ["ob", "burr", "dab"])
def test_only_build_revision_tracks_normalized_modules(monkeypatch, target):
    def version(raw):
        monkeypatch.setenv("WG_V16_MODULES", raw)
        return revisions.versions(target)

    full = version("all")
    assert full["config"]["build"]["v16_modules"] == ["ma", "mb", "mc", "me"]
    assert full["build_revision"] == version("ma,mb,mc,me")["build_revision"]
    assert version("ma,mb")["build_revision"] == version("mb,ma")["build_revision"]
    subset, off = version("ma,mc,me"), version("none")
    assert off["config"]["build"]["v16_modules"] == []
    runs = (full, subset, off)
    assert len({r["build_revision"] for r in runs}) == 3
    for key in ("solver_revision", "scorer_revision"):
        assert len({r[key] for r in runs}) == 1


@pytest.mark.parametrize("runner", [phase3, relbench], ids=["phase3", "relbench"])
def test_worker_resume_in_same_directory(tmp_path, monkeypatch, runner):
    for key in ("WG_NEURAL", "WG_DECISION", "WG_M2", "WG_EMBED_MODEL", "WG_RERANK_MODEL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(runner, "sandbox", lambda **kwargs: None)
    monkeypatch.setattr(runner, "_environment", lambda: None)
    monkeypatch.setattr(phase3, "ROOT", tmp_path)
    monkeypatch.setattr(phase3, "LAKES", tmp_path / "lakes")
    unit, arm = "relbench/sample", "wg_l0_full"
    lake = phase3.LAKES / unit
    lake.mkdir(parents=True)
    (lake / "items.csv").write_text("item_id,qty\n1,4\n2,3\n")
    directory = tmp_path / "build"
    # Keep the revision fixed so it cannot mask a missing worker signature input.
    provenance = dict(build_revision="fixed")
    monkeypatch.setattr(revisions, "versions", lambda target: provenance)

    def run(raw):
        monkeypatch.setenv("WG_V16_MODULES", raw)
        if runner is phase3:
            runner._worker(dict(target="ob", arm=arm, unit=unit, directory=str(directory),
                                workers=1, base_url="auto", versions=provenance))
        else:
            runner._build_one_worker(phase3.LAKES, unit, arm, directory, "auto")
        return json.loads((directory / "build.json").read_bytes())

    first = run("ma,mb")
    assert first["build_options"]["v16_modules"] == ["ma", "mb"]
    assert run("mb,ma") == first
    other = run("ma,mc")
    off = run("none")
    assert off["build_options"]["v16_modules"] == []
    for key in ("signature", "snapshot_id"):
        assert len({r[key] for r in (first, other, off)}) == 3
    assert run("none") == off


def test_freeze_preserves_empty_model_names_only_for_matching_modules(tmp_path, monkeypatch):
    arm, unit = "wg_l0_full", "sample/items"
    args = SimpleNamespace(out_dir=tmp_path, workers=1, base_url="auto", versions={"build_revision": "fixed"})
    marker = tmp_path / arm / "builds" / "sample-items" / "build.json"
    inputs = ("fixed", "ob", unit, arm, "manifest", ("0", "", ""))
    monkeypatch.setenv("WG_NEURAL", "0")
    monkeypatch.setenv("WG_EMBED_MODEL", "embed")
    monkeypatch.setenv("WG_RERANK_MODEL", "rerank")
    monkeypatch.setenv("WG_V16_MODULES", "mb,ma")
    environments = []
    monkeypatch.setattr(phase3, "subprocess", SimpleNamespace(run=lambda *a, **kw: environments.append(kw["env"])))
    monkeypatch.setattr(phase3, "_verify", lambda *a: None)

    for signature in (phase3.fingerprint(*inputs, ["ma", "mb"]),
                      phase3.fingerprint(*inputs, []), phase3.fingerprint(*inputs)):
        phase3.save(marker, dict(signature=signature, manifest="manifest"))
        phase3.freeze(args, "ob", arm, unit)
    assert [(e.get("WG_EMBED_MODEL"), e.get("WG_RERANK_MODEL")) for e in environments] == [
        (None, None), ("embed", "rerank"), ("embed", "rerank")]


def test_dab_pinned_contract_requires_matching_modules(tmp_path, monkeypatch):
    monkeypatch.setattr(phase3, "ROOT", tmp_path)
    monkeypatch.setenv("WG_V16_MODULES", "none")
    arm = "wg_l0_full"
    path = tmp_path / "snapshots" / "id" / "dab" / "contract.json"
    args = SimpleNamespace(contract_path=path, arms=[arm])
    monkeypatch.setattr(dab, "_sources", lambda *a: SimpleNamespace(manifest_hash="m"))
    monkeypatch.setattr(dab, "_verify", lambda *a: path.parent)
    info = dict(arm=arm, target="dab", unit="context", manifest="m", degraded=False)
    phase3.save(tmp_path / "build.json", dict(info, build_options={"v16_modules": ["ma"]}))
    with pytest.raises(ValueError, match="WG_V16_MODULES"):
        dab._contract(args, arm)

    for options in ({}, {"v16_modules": []}):
        phase3.save(tmp_path / "build.json", dict(info, build_options=options))
        assert dab._contract(args, arm)[1] == path.parent


def test_dab_predictions_are_isolated_even_for_identical_snapshot_ids(tmp_path, monkeypatch):
    monkeypatch.setattr(dab, "DATA", tmp_path)
    monkeypatch.setattr(dab, "TMP", tmp_path)
    (tmp_path / "dabstep.duckdb").write_bytes(b"synthetic")
    monkeypatch.setitem(sys.modules, "dabstep_eval.llm", SimpleNamespace(ChatClient=lambda **kw: None))
    monkeypatch.setitem(sys.modules, "dabstep_eval.sandbox", SimpleNamespace(DABstepWorkspace=lambda **kw: None))
    monkeypatch.setattr(dab, "_solve", lambda *a: dict(status="ok", forced_final_used=False))
    monkeypatch.setattr(dab, "_grade", lambda row, task: dict(row, official_correct=True, audited_ext_correct=True))
    args = SimpleNamespace(out_dir=tmp_path, workers=1, split="sample", view="raw",
                           versions=dict(solver_revision="s", scorer_revision="g"))
    for revision in ("a", "a", "b"):
        info = dict(snapshot_id="fixed", build_revision=revision, unit="context", manifest="m", signature="sig",
                    validation={}, seconds=0, llm_usage={"endpoint_used": None}, degraded=False)
        dab._evaluate(args, "test", info, None, [dict(task_id="q", level="easy")], ["hash"], lambda: "mock")
    assert [r["build_revision"] for r in phase3.records(tmp_path / "records.jsonl")] == ["a", "b"]
