"""The opt-in prediction boundary is narrow, audited and fail-closed."""
import json
from types import SimpleNamespace

import pytest

from wg_experiments.runners import phase3


@pytest.mark.parametrize("smoke,opt_in",[(False,"1"),(True,"0"),(True,None)])
def test_existing_evaluation_paths_are_unaffected(monkeypatch,smoke,opt_in):
    if opt_in is None:
        monkeypatch.delenv("WG_SMOKE_VALIDATE_ONLY",raising=False)
    else:
        monkeypatch.setenv("WG_SMOKE_VALIDATE_ONLY",opt_in)
    assert not phase3.prediction_smoke(SimpleNamespace(smoke=smoke),{})


def smoke_args(path):
    return SimpleNamespace(arms=["wg_l0_full"],smoke=True,out_dir=path,base_url="auto",workers=2,
                           versions={"build_revision":"new"})


def smoke_build(tmp_path):
    info = dict(arm="wg_l0_full",snapshot_id="example",signature="example",manifest="example",
                validation={"passed":True},build_revision="new",seconds=0.1,unit="item",
                llm_usage={"endpoint_used":None},degraded=False)
    return info,tmp_path/"snapshots"/"example"/"ob"


def test_opt_in_verifies_before_export_and_marks_unscored(monkeypatch,tmp_path):
    monkeypatch.setenv("WG_SMOKE_VALIDATE_ONLY","1")
    args = smoke_args(tmp_path)
    info,path = smoke_build(tmp_path)
    calls = []
    def verify(folder,record):
        assert folder==tmp_path and record==info
        calls.append("verify")
        return path
    monkeypatch.setattr(phase3,"_verify",verify)
    assert phase3.prediction_smoke(args,{info["arm"]:[(info,path)]},lambda *a:calls.append("export"))
    assert calls==["verify","export"]
    item = json.loads((tmp_path/"summary.json").read_bytes())[info["arm"]]
    assert item["scoring"]=="SKIPPED" and item["valid"]==1 and item["errors"]==item["degraded"]==0
    assert not (tmp_path/"records.jsonl").exists()


@pytest.mark.parametrize("bad",["empty","wrong_snapshot","error","degraded"])
def test_prediction_smoke_rejects_incomplete_corrupt_or_degraded_builds(monkeypatch,tmp_path,bad):
    monkeypatch.setenv("WG_SMOKE_VALIDATE_ONLY","1")
    args = smoke_args(tmp_path)
    info,path = smoke_build(tmp_path)
    monkeypatch.setattr(phase3,"_verify",lambda *a:tmp_path if bad=="wrong_snapshot" else path)
    info.update(validation={"passed":bad!="error"},degraded=bad=="degraded")
    ready = {} if bad=="empty" else {info["arm"]:[(info,path)]}
    with pytest.raises(ValueError if bad in ("empty","wrong_snapshot") else SystemExit):
        phase3.prediction_smoke(args,ready)
