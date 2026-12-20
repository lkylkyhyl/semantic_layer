"""Build from physical lakes, then run the unmodified public 11-metric evaluation."""
import csv
import json
import os
from shutil import copyfile
import subprocess
import sys

from ..validation.official import BASE, LAKES, FOLLOWUP, O
from .phase3 import TMP, append, build_stats, finish, fingerprint, freeze, options, prediction_smoke, records, save
from .revisions import intact, output_digests, seal


def _export(root,arm,builds):
    tag = "qwen27b" if arm!="wg_l0_full" else "local"
    entries = []
    for info,path in builds:
        ds,unit = info["unit"].split("/")
        out = root/"runs"/f"{arm}-{tag}"/f"{ds}-{unit}"/"eob"
        out.mkdir(parents=True,exist_ok=True)
        for part in ("semantic_model","ontology","mapping"):
            src,dest = path/f"model.{part}.yaml",out/f"{unit}.{part}.yaml"
            if not dest.is_file() or src.read_bytes()!=dest.read_bytes():
                tmp = dest.with_suffix(".part")
                copyfile(src,tmp)
                tmp.replace(dest)
        entries.append([arm,tag,ds,unit,"ok","","eob","validated"])
    with (root/"summary.csv").open("w",newline="") as f:
        writer = csv.writer(f)
        writer.writerow("method model dataset unit status audit_clean eob_dir check_eob".split())
        writer.writerows(entries)


def _score(root,workers,builds,revisions):
    from baselines_eval.ob_harness import AGENT_PY
    scores = root/"scores-11metrics"
    scores.mkdir(exist_ok=True)
    marker = scores/"verified.json"
    expected = sorted((info["unit"],info["snapshot_id"]) for info,path in builds)
    revision = fingerprint(expected,revisions)
    paths = [scores/name for name in ("scores_11metrics.csv","by_config_11metrics.csv")]
    outputs = [*paths,scores/"runs.jsonl",root/"score_report.txt"]
    previous_marker = json.loads(marker.read_bytes()) if marker.is_file() else {}
    if not (previous_marker.get("revision")==revision and all(p.is_file() for p in outputs) and
            previous_marker.get("outputs")==output_digests(outputs)):
        py = str(AGENT_PY if AGENT_PY.exists() else sys.executable)
        env = {k:os.environ[k] for k in ("PATH","HOME","XDG_CACHE_HOME","TMPDIR","TEMP","TMP","LD_LIBRARY_PATH",
                                         "OPENBLAS_NUM_THREADS","OMP_NUM_THREADS","LANG") if k in os.environ}
        env.update(PYTHONPATH=str(O),PYTHONDONTWRITEBYTECODE="1",PYTHONNOUSERSITE="1",
                   EOB_CACHE=str(TMP/"eob-cache"),EOB_T1_DIR=str(root))
        previous = scores/"runs.jsonl"
        if previous.exists():
            previous.replace(scores/"runs.previous.jsonl")
        # These are the public harness's configured defaults. Only its subprocess reads references.
        scorer = [py,"-B",str(BASE/"bin/score_ob.py"),"--t1-dir",str(root),"--out-dir",str(scores),
                  "--gold-dir",str(FOLLOWUP/"OntologyBench-Data/gold-ontology"),"--lake-dir",str(LAKES),
                  "--meta-dir",str(FOLLOWUP/"OntologyBench-Data/evaluation"),"--jobs",str(workers),
                  "--rescore","--fresh-parse"]
        report = [py,"-B",str(O/"scripts/score_report_11metrics.py"),"--in-dir",str(scores)]
        for cmd,log,timeout in ((scorer,"score_t1.log",14400),(report,"score_report.txt",600)):
            with (root/log).open("w") as f:
                subprocess.run(cmd,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=timeout,check=True)
        raw = [json.loads(line) for line in previous.read_bytes().splitlines() if line]
        if len(raw)!=len(builds) or any(not r.get("score") or (r["score"].get("parse") or {}).get("error")
                                       for r in raw):
            raise ValueError(f"incomplete or invalid public score, see {root/'score_t1.log'}")
    data = []
    for p in paths:
        with p.open() as f:
            data.append(list(csv.DictReader(f)))
    rows,aggregate = data
    if len(aggregate)!=1:
        raise ValueError("expected one official configuration per arm")
    actual = {(row["dataset"],row["unit"]):row for row in rows}
    if len(actual)!=len(rows) or sorted("/".join(k) for k in actual)!=[unit for unit,_ in expected]:
        raise ValueError("unexpected units in score output")
    hashes = output_digests(outputs)
    save(marker,dict(revision=revision,outputs=hashes,units=expected,**revisions))
    return actual,aggregate[0],fingerprint(hashes)


def main():
    args = options("ob")
    from .common import manifest
    items = manifest("ob_full99" if args.split=="full" else "ob_dev18")
    units = [i["suite"]+"/"+i["lake"] for i in items]
    if args.smoke:
        units = [next(u for u in units if u=="fdabench/genes")]
    ready = {arm:[freeze(args,"ob",arm,unit) for unit in units] for arm in args.arms}
    if prediction_smoke(args,ready,_export):
        return
    summary,log = {},args.out_dir/"records.jsonl"
    revisions = {k:args.versions[k] for k in ("build_revision","solver_revision","scorer_revision")}
    done = {(r["arm"],r["dataset"],r["unit"],r["snapshot_id"],r["outputs_digest"]) for r in records(log)
            if intact(r) and all(r.get(k)==v for k,v in revisions.items())}
    for arm,builds in ready.items():
        root = args.out_dir/arm
        _export(root,arm,builds)
        rows,metrics,outputs_digest = _score(root,args.workers,builds,revisions)
        for info,path in builds:
            ds,unit = info["unit"].split("/")
            if (arm,ds,unit,info["snapshot_id"],outputs_digest) not in done:
                append(log,seal(dict(arm=arm,dataset=ds,unit=unit,snapshot_id=info["snapshot_id"],
                                seconds=info["seconds"],llm_usage=info["llm_usage"],metrics=rows[ds,unit],
                                outputs_digest=outputs_digest,**revisions)))
        summary[arm] = dict(total=len(builds),valid=len(rows),errors=len(builds)-len(rows),metrics=metrics,
                            score_report=str((root/"score_report.txt").relative_to(args.out_dir)),
                            **build_stats([i for i,_ in builds]))
    finish(args,summary)


if __name__=="__main__":
    main()
