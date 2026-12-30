"""Shared CLI, task-blind build processes, release verification and resumable records."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import perf_counter

from ..validation.isolated import ROOT, TMP, sandbox
from ..validation.official import BASE, CONTEXT, LAKES, PACKAGED, PUBLIC
from .revisions import versions

PYTHON = BASE/".venv/bin/python"
ARMS = ("wg_l0_full","wg_27b_auto","wg_27b_strict")
PORTS = (18188,18166,18080)
NEURAL_PORTS = (8001,8002)
DECISION_PORTS = (8003,)


def _workspace(path):
    p = Path(path).absolute()
    if (re.search(r"heldout|frozen|ground[-_ ]?truth|gold[-_ ]?ontology",str(p),re.I)
            or ".." in p.parts or ROOT not in p.parents):
        raise PermissionError("outputs must be under this checkout")
    if any(part.is_symlink() for part in (*p.parents,p)):
        raise PermissionError("linked output path")
    return p


def _environment():
    for key,sub in (("HOME","home"),("XDG_CACHE_HOME","cache"),("XDG_CONFIG_HOME","config"),
                    ("TMPDIR",""),("TEMP",""),("TMP",""),("EOB_CACHE","eob-cache"),("MPLCONFIGDIR","mpl")):
        folder = TMP/sub
        folder.mkdir(parents=True,exist_ok=True)
        os.environ[key] = str(folder)
    for key in tuple(os.environ):
        if key.lower() in ("http_proxy","https_proxy","all_proxy"):
            os.environ.pop(key)
    os.environ.update(PYTHONPATH=str(ROOT),PYTHONDONTWRITEBYTECODE="1",PYTHONNOUSERSITE="1",
                      PYTHONHASHSEED="0",NO_PROXY="127.0.0.1,localhost,::1",no_proxy="127.0.0.1,localhost,::1",
                      WANDB_MODE="disabled",WANDB_DISABLED="true",OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1")
    if str(BASE) not in sys.path:
        sys.path.insert(0,str(BASE))


def options(target):
    if sys.prefix != str(BASE/".venv") and PYTHON.is_file():
        os.execv(PYTHON,[str(PYTHON),"-B","-m",f"wg_experiments.runners.eval_27b_{target}",*sys.argv[1:]])
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke",action="store_true")
    parser.add_argument("--arms",nargs="+",choices=ARMS,default=list(ARMS[:2]))
    parser.add_argument("--base-url",default="auto")
    parser.add_argument("--workers",type=int,default=4)
    parser.add_argument("--out-dir",type=Path)
    if target=="dab":
        parser.add_argument("--split",choices=("open80","open200"),default="open80")
        parser.add_argument("--view",choices=("raw","readable","readable_indexed","readable_compact"))
        parser.add_argument("--mcp",action="store_true",help="discover readable_compact tools over stdio")
        parser.add_argument("--contract-path",type=Path,help="verified released contract.json for a single arm")
    else:
        parser.add_argument("--split",choices=("dev","full"),default="dev")
    args = parser.parse_args()
    if target=="dab":
        if args.mcp and args.view not in (None,"readable_compact"):
            parser.error("--mcp requires the readable_compact view")
        args.view = args.view or ("readable_compact" if args.mcp else "readable_indexed")
    if not 1<=args.workers<=4 or len(set(args.arms))!=len(args.arms):
        parser.error("Use one to four workers and distinct arms")
    neural_on = os.environ.get("WG_NEURAL")=="1"
    decision_on = os.environ.get("WG_DECISION")=="1"
    m2_mixed = os.environ.get("WG_M2")=="1" and os.environ.get("WG_M2_MIXED")=="1"
    sandbox(ports=(*(PORTS if target=="dab" or set(args.arms)!={"wg_l0_full"} else ()),*(NEURAL_PORTS if neural_on else ()),*(DECISION_PORTS if (decision_on or m2_mixed) else ())),null_sink=True)
    _environment()
    from witnessgraph.induction.client import endpoints
    endpoints(args.base_url)
    suffix = target + ("_"+args.split+"_"+args.view if target=="dab" else ("_full" if args.split=="full" else "")) + ("_smoke" if args.smoke else "")
    if target=="dab" and args.mcp:
        suffix += "_mcp"
    sprint = "sprint4a" if target=="dab" else "sprint3"
    args.out_dir = _workspace(args.out_dir or ROOT/"wg_experiments/results"/sprint/suffix)
    args.out_dir.mkdir(parents=True,exist_ok=True)
    args.versions = versions(target,getattr(args,"view",None),mcp=target=="dab" and args.mcp)
    return args


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+"\n")
    tmp.replace(path)


def records(path):
    """A torn final append can be dropped. Corruption before that point is fatal."""
    if not path.exists():
        return []
    rows = []
    with path.open("rb+") as f:
        while line := f.readline():
            try:
                rows.append(json.loads(line))
            except (ValueError,UnicodeError):
                if line.endswith(b"\n"):
                    raise
                f.truncate(f.tell()-len(line))
                break
            if not line.endswith(b"\n"):
                f.seek(0,os.SEEK_END)
                f.write(b"\n")
    return rows


def append(path,rec):
    with path.open("a") as stream:
        stream.write(json.dumps(rec,ensure_ascii=False,allow_nan=False)+"\n")
        stream.flush()
        os.fsync(stream.fileno())


def fingerprint(*values):
    return sha256(json.dumps(values,sort_keys=True).encode()).hexdigest()


def _build_signature(revision,target,unit,arm,manifest,*,neural_env):
    """Only neural settings can be blanked for the disabled-service resume check."""
    from witnessgraph.v16_flags import modules
    env = neural_env
    m2_tag = tuple(sorted((k,v) for k,v in env.items() if k.startswith("WG_M2"))) if env.get("WG_M2")=="1" else ()
    neural_tag = (env.get("WG_NEURAL","0"),env.get("WG_EMBED_MODEL",""),env.get("WG_RERANK_MODEL",""),
                  *(("d2",) if env.get("WG_DECISION")=="1" else ()),*m2_tag)
    v16_modules = sorted(modules())
    return fingerprint(revision,target,unit,arm,manifest,neural_tag,v16_modules),v16_modules


def _sources(target,unit):
    from witnessgraph.registry import SourceRegistry
    from witnessgraph.ir import Completeness as C
    if target=="burr" and re.fullmatch(r"unit_\d{3}",unit):
        r = SourceRegistry(PACKAGED/unit).scan(completeness=C.SAMPLE)
        r.register("schema.sql",completeness=C.SCHEMA_ONLY)
        return r
    if target=="ob" and re.fullmatch(r"[\w-]+/[\w-]+",unit):
        return SourceRegistry(LAKES/unit).scan()
    if target=="dab" and unit=="context":
        return SourceRegistry(CONTEXT,PUBLIC).scan()
    raise ValueError("invalid physical input")


def _verify(directory,info):
    from witnessgraph.canonical import digest,semantic_id
    from witnessgraph.runtime.snapshot import SnapshotStore,_inventory
    store = SnapshotStore(directory)
    manifest = store.load()
    current = manifest["snapshot"]
    if current["id"]!=info["snapshot_id"] or current["native_hash"]!=info["native_hash"]:
        raise ValueError("stale release")
    expected = info["snapshots"]
    if len(set(expected))!=len(expected) or len(expected)!=(1 if info["arm"]=="wg_l0_full" else 3):
        raise ValueError("missing epoch")
    target = info["target"]
    for i in reversed(range(len(expected))):
        sid = expected[i]
        if sid!=current["id"] or current["stage"]!="RELEASED" or semantic_id("Snapshot",current)!=sid:
            raise ValueError("unverified epoch")
        root = directory/"snapshots"/sid
        gates = json.loads((root/"gates.json").read_bytes())
        files = manifest["files"]
        output = {k:v for k,v in files.items() if k.startswith(target+"/")}
        if (not output or files["patch.json"]!=current["native_hash"] or
                dict(current["targets"])[target]!=digest(output) or
                current["gates"]!=[[k,digest(gates[k])] for k in (f"G{n}" for n in range(10))] or
                gates["G2"]["manifest"]!=info["manifest"] or not gates["G8"][target]["passed"]):
            raise ValueError("release certificate mismatch")
        if i==len(expected)-1 and digest(gates["G8"][target])!=digest(info["validation"]):
            raise ValueError("cached validation mismatch")
        if i:
            if current["parent"]!=expected[i-1] or not re.fullmatch(r"Snapshot:[0-9a-f]{64}",expected[i-1]):
                raise ValueError("broken epoch chain")
            parent = store.root/"snapshots"/expected[i-1]
            manifest = json.loads((parent/"manifest.json").read_bytes())
            if _inventory(parent)!=manifest["files"]:
                raise ValueError("corrupt parent")
            current = manifest["snapshot"]
    return directory/"snapshots"/info["snapshot_id"]/info["target"]


def _worker(job):
    # No task, scenario, gold path, or scoring code is passed to the builder process.
    arm,unit,target = (job[k] for k in ("arm","unit","target"))
    neural_on = os.environ.get("WG_NEURAL")=="1"
    decision_on = os.environ.get("WG_DECISION")=="1"
    m2_mixed = os.environ.get("WG_M2")=="1" and os.environ.get("WG_M2_MIXED")=="1"
    sandbox(ports=(*( () if arm=="wg_l0_full" else PORTS ), *(NEURAL_PORTS if neural_on else ()), *(DECISION_PORTS if (decision_on or m2_mixed) else ())))
    _environment()
    from witnessgraph.build import build, compile_ob, compile_burr, compile_dab
    from ..validation.official import OfficialOB, catalog
    from ..validation.burr_reader import burr_reader
    directory = _workspace(job["directory"])
    start = perf_counter()
    registry = _sources(target,unit)
    if target=="burr" and registry.sources["schema.sql"].sha256!=job["schema_hash"]:
        raise ValueError("packaged schema revision changed")
    provenance = job["versions"]
    signature,v16_modules = _build_signature(provenance["build_revision"],target,unit,arm,
                                             registry.manifest_hash,neural_env=os.environ)
    marker = directory/"build.json"
    if marker.is_file():
        info = json.loads(marker.read_bytes())
        if info["signature"]==signature and not info["degraded"]:
            if (info["target"],info["unit"],info["arm"],info["manifest"])!=(target,unit,arm,registry.manifest_hash):
                raise ValueError("stale build metadata")
            _verify(directory,info)
            print(arm,unit,"resume",info["snapshot_id"],flush=True)
            return
    client = None
    if arm!="wg_l0_full":
        from witnessgraph.induction.client import QwenClient
        client = QwenClient(job["base_url"],workers=job["workers"])
    from witnessgraph.induction.client import reset_neural_stats, get_neural_stats
    reset_neural_stats()
    mode = "l0_full" if arm=="wg_l0_full" else arm
    result = build(registry,mode=mode,llm_client=client,workers=job["workers"])
    if target=="ob":
        compiler = compile_ob(result,OfficialOB(registry))
    elif target=="burr":
        compiler = compile_burr(result,burr_reader)
    else:
        compiler = compile_dab(result,catalog)
    snap = result.release(directory,compiler)
    from witnessgraph.induction.client import COUNTERS
    usage = result.llm_usage or dict.fromkeys(COUNTERS,0) | dict(endpoint_used=None)
    epochs = list(result.epoch_telemetry) or [dict(epoch=0,llm_usage=usage)]
    info = dict(signature=signature,arm=arm,unit=unit,target=target,manifest=registry.manifest_hash,
                snapshot_id=snap.id,native_hash=snap.native_hash,snapshots=[s.id for s in result.snapshots],
                validation=compiler.validation,epochs=epochs,llm_usage=usage,neural_usage=get_neural_stats(),seconds=perf_counter()-start,
                degraded=any("fallback" in e for e in epochs),**provenance,
                build_options=dict(workers=job["workers"],base_url=job["base_url"],mode=mode,
                                   v16_modules=v16_modules),
                sources=[dict(path=k,sha256=v.sha256,kind=v.kind,completeness=str(v.completeness))
                         for k,v in sorted(registry.sources.items())])
    _verify(directory,info)
    save(marker,info)
    print(arm,unit,snap.stage,round(info["seconds"],2),"s",usage["calls"],"calls",flush=True)


def freeze(args,target,arm,unit,schema_hash=None):
    directory = args.out_dir/arm/"builds"/unit.replace("/","-")
    job = dict(target=target,arm=arm,unit=unit,directory=str(directory),schema_hash=schema_hash,
               workers=args.workers,base_url=args.base_url,versions=args.versions)
    # Disabled neural services: preserve an existing build's empty model-name
    # environment. The worker still checks revision, physical manifest, full
    # signature, degradation and the entire release chain before any resume.
    env = os.environ.copy()
    marker = directory/"build.json"
    if env.get("WG_NEURAL","0")=="0" and marker.is_file():
        previous = json.loads(marker.read_bytes())
        unconfigured,_ = _build_signature(args.versions["build_revision"],target,unit,arm,
                                           previous["manifest"],neural_env={})
        if previous["signature"]==unconfigured and not any(previous.get("neural_usage",{}).values()):
            env.pop("WG_EMBED_MODEL",None)
            env.pop("WG_RERANK_MODEL",None)
    subprocess.run([sys.executable,"-B","-m","wg_experiments.runners.phase3"],cwd=ROOT,
                   input=json.dumps(job),text=True,check=True,env=env)
    info = json.loads((directory/"build.json").read_text())
    return info,_verify(directory,info)


def build_stats(infos):
    from witnessgraph.induction.client import COUNTERS
    usage = {k:sum(i["llm_usage"].get(k,0) for i in infos) for k in COUNTERS}
    usage["endpoints"] = sorted({i["llm_usage"]["endpoint_used"] for i in infos if i["llm_usage"]["endpoint_used"]})
    n_keys = ("lakes","cols_encoded","candidates_retrieved","pairs_reranked","neg_anchors","gated_to_measure","verified_by_measure","rejected_by_measure","t4_slots_scored","t4_decisive","t4_voi_queued","d2_calls","d2_questions","d2_join_verified","d2_join_rejected","errors")
    n_tot = {k:sum((i.get("neural_usage") or {}).get(k,0) for i in infos) for k in n_keys}
    n_obs = sum((i.get("neural_usage") or {}).get("n_cal_obs",0) for i in infos)
    if n_obs:
        n_tot["brier_score"] = round(sum((i.get("neural_usage") or {}).get("brier_score",0)*(i.get("neural_usage") or {}).get("n_cal_obs",0) for i in infos)/n_obs, 4)
        n_tot["ece_5bin"] = round(sum((i.get("neural_usage") or {}).get("ece_5bin",0)*(i.get("neural_usage") or {}).get("n_cal_obs",0) for i in infos)/n_obs, 4)
    n_tot["n_cal_obs"] = n_obs
    return dict(build_seconds=sum(i["seconds"] for i in infos),llm_usage=usage,neural_usage=n_tot,
                degraded=sum(i["degraded"] for i in infos),
                builds=[dict(unit=i["unit"],snapshot_id=i["snapshot_id"],manifest=i["manifest"],
                             signature=i["signature"],build_revision=i.get("build_revision","legacy-unversioned"))
                        for i in infos])


def prediction_smoke(args,ready,export=None):
    """Optionally end a smoke run after verified release, before loading references."""
    if not args.smoke or os.environ.get("WG_SMOKE_VALIDATE_ONLY")!="1":
        return False
    if not ready or set(ready)!=set(args.arms):
        raise ValueError("incomplete smoke arms")
    summary = {}
    for arm,builds in ready.items():
        if len(builds)!=1:
            raise ValueError("expected one smoke build per arm")
        info,path = builds[0]
        if info["arm"]!=arm or path!=_verify(path.parents[2],info):
            raise ValueError("wrong prediction directory")
        if export:
            export(args.out_dir/arm,arm,builds)
        valid = int(info["validation"]["passed"] is True)
        summary[arm] = dict(total=1,valid=valid,errors=1-valid,scoring="SKIPPED",
                            validation=info["validation"],**build_stats([info]))
    finish(args,summary)
    return True


def finish(args,summary):
    for arm,report in summary.items():
        report.update(args.versions)
        report["run_options"] = dict(arm=arm,workers=args.workers,base_url=args.base_url,smoke=args.smoke)
        actual = {b["build_revision"] for b in report["builds"]}
        if actual!={report["build_revision"]}:
            report["current_build_revision"] = report["build_revision"]
            report["build_revision"] = next(iter(actual)) if len(actual)==1 else sorted(actual)
        save(args.out_dir/arm/"summary.json",report)
    save(args.out_dir/"summary.json",summary)
    print(json.dumps({k:{f:v for f,v in r.items() if f not in ("code","config","dependencies")}
                      for k,r in summary.items()},indent=2),flush=True)
    if any(v.get("degraded") or v.get("errors") for v in summary.values()):
        raise SystemExit("degraded build or scoring error, see summary.json")


if __name__=="__main__":
    _worker(json.load(sys.stdin))
