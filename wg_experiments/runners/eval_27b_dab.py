"""Task-blind context build followed by the lock-free public r4 evaluation."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from shutil import copyfile
from statistics import mean, median
import sys
from tempfile import TemporaryDirectory
from threading import local, get_ident
import urllib.request

from ..validation.official import CONTEXT, PUBLIC, catalog
from .revisions import intact, seal
from .phase3 import _sources, _verify, _workspace, TMP, append, build_stats, finish, fingerprint, freeze, options, records

DATA = CONTEXT.parent
OPEN = ("stratified_100.jsonl","stratified_100_batch2_diverse.jsonl")
OK = ("ok","hit_turn_limit")
SOLVER_CONFIG = dict(arm="rigor_py",max_turns=10,max_tokens=2048,enable_thinking=False,temperature=0.0)
DEV80 = "a5f11f0efcce84ec725db87bae99c7740b596ea60802eea480fb140b6420c9ab"


def assert_not_frozen_task_path(path):
    """Lexical exclusion precedes *all* filesystem calls, including stat and resolve."""
    text = str(path).replace("\\","/").casefold()
    if "heldout" in text or "frozen" in text:
        raise PermissionError("excluded task path")
    path = Path(path)
    if path.parent!=DATA/"tasks" or path.name not in OPEN or ".." in path.parts:
        raise PermissionError("expected an approved public split")
    if any(p.is_symlink() for p in (*reversed(path.parents),path)) or path.stat().st_nlink!=1:
        raise PermissionError("linked task input")
    return path


assert_not_frozen = assert_not_frozen_task_path


def _open_tasks(split,smoke):
    from .common import manifest
    if split not in ("open80","open200"):
        raise ValueError("expected an approved public split")
    tasks,hashes = [],[]
    for name in OPEN:
        path = assert_not_frozen_task_path(DATA/"tasks"/name)
        raw = path.read_bytes()
        hashes.append(sha256(raw).hexdigest())
        rows = [json.loads(row) for row in raw.splitlines() if row.strip()]
        if len(rows)!=100:
            raise ValueError("incomplete public batch")
        tasks.extend(rows)
    if len({str(t["task_id"]) for t in tasks})!=200:
        raise ValueError("duplicate public tasks")
    if split=="open80":
        selected = manifest("dab_dev80")
        order = selected["ids"]
        ids = set(order)
        if (len(ids)!=len(order) or order!=sorted(order,key=int) or
                sha256(("\n".join(order)+"\n").encode()).hexdigest()!=DEV80 or selected["sha256"]!=DEV80):
            raise ValueError("public dev digest changed")
        tasks = [t for t in tasks if str(t["task_id"]) in ids]
        if len(tasks)!=80:
            raise ValueError("public dev slice changed")
    if smoke:
        # Deterministic by public batch order, with representation of both strata.
        tasks = [next(t for t in tasks if str(t["level"]).casefold()==level) for level in ("easy","hard")]
    return tasks,hashes


class _Monitor:
    def __init__(self,layer):
        self.layer = layer
        self.sizes,self.bytes,self.delivery = [],[],[]
        self.native = getattr(layer,"layer",layer)
        self.readable = getattr(self.native,"view","raw")!="raw"
        self.truncated = 0

    def manifest(self):
        return self.native.manifest() if self.readable else self.layer.manifest()

    def execute(self,name,args):
        if name=="browse_semantics" and self.readable and not args.get("kind"):
            args = dict(args,kind="all")
        if isinstance(args.get("context"),dict):
            args = dict(args,context=json.dumps(args["context"],ensure_ascii=False))
        result = self.layer.execute(name,args)
        if name=="resolve_semantics":
            text = json.dumps(result,ensure_ascii=False,default=str)
            self.sizes.append(len(text))
            self.bytes.append(len(text.encode("utf-8")))
            mentions = args.get("mentions") or []
            mentions = [mentions] if isinstance(mentions,str) else mentions
            delivery = dict(requested_roots=mentions,returned_roots=[],budget_dropped_roots=[],
                            missing_refs=[],inner_budget_pruned=False) | result.get("delivery",{})
            outer = bool(result.get("truncated") or delivery.get("outer_truncated"))
            self.truncated += int(outer)
            self.delivery.append(dict(delivery,outer_truncated=outer,complete=bool(result.get("complete")),
                                      missing_params=result.get("missing_params",[]),
                                      invalid_params=result.get("invalid_params",{}),
                                      needs_replay=result.get("needs_replay",False)))
        return result


def _statistics(values):
    if not values:
        return dict(n=0,mean=None,p50=None,p95=None,max=None)
    return dict(n=len(values),mean=mean(values),p50=median(values),
                p95=sorted(values)[ceil(.95*len(values))-1],max=max(values))


def _accuracy(rows):
    n = len(rows)
    off = sum(r["official_correct"] for r in rows)
    aud = sum(r["audited_ext_correct"] for r in rows)
    return dict(n=n,official_correct=off,official_acc=off/n if n else None,
                audited_ext_correct=aud,audited_ext_acc=aud/n if n else None)


def _solve(task,client,workspace,layer):
    from dabstep_eval.agents import run_react_task
    monitor = _Monitor(layer)
    public = {k:task[k] for k in ("task_id","question","guidelines")}
    result = run_react_task(public,arm=SOLVER_CONFIG["arm"],client=client,ws=workspace,
                            layer=monitor,max_turns=SOLVER_CONFIG["max_turns"])
    record = {k:result.get(k) for k in ("status","turns","tool_counts","tool_error_counts","prompt_tokens",
                                         "completion_tokens","truncated_call_count","forced_final_used","elapsed_s")}
    return dict(record,prediction=result.get("raw_answer",""),resolve_chars=monitor.sizes,
                resolve_bytes=monitor.bytes,resolve_truncation=monitor.truncated,delivery=monitor.delivery)


def _grade(row,task):
    from dabstep_eval.scorer import grade_prediction
    answer = str(task["gold"]) if task.get("gold") is not None else str(task.get("answer") or "")
    grade = grade_prediction(row["prediction"],answer,task["guidelines"]) if row["status"] in OK else {}
    return dict(row,official_correct=bool(grade.get("official_correct",False)),
                audited_ext_correct=bool(grade.get("audited_extracted_correct",False)))


def _delivery(rows):
    data = [event for row in rows for event in row.get("delivery",())]
    totals = {k:sum(len(d[k]) for d in data) for k in ("requested_roots","returned_roots",
              "budget_dropped_roots","missing_refs","missing_params","invalid_params")}
    totals.update({k:sum(bool(d[k]) for d in data) for k in ("inner_budget_pruned","outer_truncated",
                                                              "needs_replay","complete")})
    totals.update(calls=len(data),zero_resolve_tasks=sum(not r.get("delivery") for r in rows))
    return totals


def _evaluate(args,arm,info,layer,tasks,hashes,route,*,mcp=False):
    from dabstep_eval.llm import ChatClient
    from dabstep_eval.sandbox import DABstepWorkspace
    from witnessgraph.induction.client import MODEL
    from witnessgraph.registry import file_hash
    db = DATA/"dabstep.duckdb"
    if db.is_symlink():
        raise PermissionError("linked database")
    revisions = {k:args.versions[k] for k in ("solver_revision","scorer_revision")}
    revisions["build_revision"] = info.get("build_revision","legacy-unversioned")
    solve_key = fingerprint(revisions["build_revision"],revisions["solver_revision"],info["snapshot_id"],file_hash(db),hashes)
    rev = fingerprint(solve_key,revisions["scorer_revision"])
    log = args.out_dir/"records.jsonl"
    ids = {str(t["task_id"]) for t in tasks}
    cached = {str(r["task_id"]):r for r in records(log) if r.get("arm")==arm and r.get("solve_key")==solve_key
              and r.get("status") in OK and str(r["task_id"]) in ids and intact(r)}
    done = {}
    for task in tasks:
        key = str(task["task_id"])
        if key in cached:
            row = cached[key]
            if row.get("revision")!=rev:
                # A scoring-only revision consumes the sealed prediction without a model call.
                row = seal(dict(_grade(row,task),**revisions,revision=rev))
                append(log,row)
            done[key] = row
    todo = [t for t in tasks if str(t["task_id"]) not in done]
    print(arm,args.view,len(done),"completed,",len(todo),"pending",flush=True)
    endpoint = route() if todo else next((r["endpoint"] for r in done.values() if r.get("endpoint")),None)
    worker = local()

    def run(task):
        if not hasattr(worker,"ws"):
            root = Path(tmp)/str(get_ident())
            root.mkdir()
            copy = root/db.name
            copyfile(db,copy)
            copy.chmod(0o400)
            worker.ws = DABstepWorkspace(context_dir=CONTEXT,duckdb_path=copy)
            worker.client = ChatClient(endpoint_url=endpoint+"/chat/completions",model=MODEL,
                                       enable_thinking=SOLVER_CONFIG["enable_thinking"],timeout=360.0)
        if mcp:
            from .mcp_dab import solve
            return _grade(solve(task,worker.client,worker.ws,layer,SOLVER_CONFIG),task)
        return _grade(_solve(task,worker.client,worker.ws,layer),task)

    with TemporaryDirectory(dir=TMP,prefix="r4-") as tmp, ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs = {pool.submit(run,t):t for t in todo}
        for future in as_completed(jobs):
            task = jobs[future]
            try:
                row = future.result()
            except Exception as exc:
                if mcp:
                    raise
                row = dict(status="worker_error",error=f"{type(exc).__name__}: {exc}"[:400],
                           official_correct=False,audited_ext_correct=False,prediction="")
            row.update(arm=arm,task_id=task["task_id"],level=task["level"],revision=rev,view=args.view,
                       snapshot_id=info["snapshot_id"],endpoint=endpoint,solve_key=solve_key,**revisions)
            row = seal(row)
            append(log,row)
            done[str(task["task_id"])] = row
            if len(done)%10==0 or len(done)==len(tasks):
                print(arm,"processed",len(done),"/",len(tasks),flush=True)
    if done.keys()!=ids or len(ids)!=len(tasks) or not all(intact(row) for row in done.values()):
        raise ValueError("incomplete or corrupt task records")
    rows = list(done.values())
    resolve = _statistics([n for r in rows for n in r.get("resolve_chars",[])])
    resolve["truncation"] = sum(r.get("resolve_truncation",0) for r in rows)
    resolve["utf8_bytes"] = _statistics([n for r in rows for n in r.get("resolve_bytes",[])])
    tools = Counter()
    for row in rows:
        tools.update(row.get("tool_error_counts") or {})
    result = dict(split=args.split,view=args.view,overall=_accuracy(rows),
                snapshot_id=info["snapshot_id"],task_digest=fingerprint(sorted(ids)),public_batches=hashes,
                records_digest=fingerprint(sorted(r["record_sha256"] for r in rows)),
                **{level:_accuracy([r for r in rows if r["level"].casefold()==level]) for level in ("easy","hard")},
                turns=_statistics([r["turns"] for r in rows if r.get("turns") is not None]),
                solver=dict(model=MODEL,endpoint=endpoint,workers=args.workers,**SOLVER_CONFIG,
                            prompt_tokens=sum(r.get("prompt_tokens") or 0 for r in rows),
                            completion_tokens=sum(r.get("completion_tokens") or 0 for r in rows)),
                hit_turn_limit=sum(r["status"].startswith("hit_turn_limit") for r in rows),
                forced_final_used=sum(bool(r.get("forced_final_used")) for r in rows),
                tool_error_counts=dict(tools),tool_error_tasks=sum(bool(r.get("tool_error_counts")) for r in rows),
                errors=sum(r["status"] not in OK for r in rows),catalog=info["validation"],resolve=resolve,
                delivery=_delivery(rows),**build_stats([info]))
    if mcp:
        from .mcp_tools import statistics
        result["mcp"] = statistics(rows)
    return result


def _contract(args,arm):
    if not args.contract_path:
        return freeze(args,"dab",arm,"context")
    if len(args.arms)!=1:
        raise ValueError("a pinned contract requires one arm")
    path = _workspace(args.contract_path)
    if path.name!="contract.json" or path.parent.name!="dab" or path.parents[2].name!="snapshots":
        raise ValueError("pin the contract.json of a released DAB build")
    directory = path.parents[3]
    info = json.loads((directory/"build.json").read_bytes())
    from witnessgraph.v16_flags import modules
    recorded = info.get("build_options",{}).get("v16_modules")
    if recorded is not None and recorded!=sorted(modules()):
        raise ValueError("pinned contract has mismatched WG_V16_MODULES")
    if ((info["target"],info["arm"],info["unit"])!=("dab",arm,"context")
            or info["degraded"] or info["manifest"]!=_sources("dab","context").manifest_hash
            or path.parent!=_verify(directory,info)):
        raise ValueError("pinned contract release or physical revision mismatch")
    return info,path.parent


def main():
    args = options("dab")
    from witnessgraph.runtime.catalog import WitnessGraphLayer
    from witnessgraph.induction.client import discover_endpoint,direct_opener
    ready = {}
    for arm in args.arms:
        info,path = _contract(args,arm)
        v = info["validation"]
        if not (v["passed"] and v["truncation"]==0 and v["p50"]<=8000 and v["p95"]<=16000 and
                v["complete"]==v["roots"] and v["sources"]==len(PUBLIC)):
            raise ValueError("catalog budget or closure gate failed")
        doc = json.loads((path/"contract.json").read_bytes())
        if {s["name"] for s in doc["sources"]}!=set(PUBLIC):
            raise ValueError("context inventory changed")
        layer = path/"contract.json" if args.mcp else catalog(WitnessGraphLayer(doc,view=args.view))
        ready[arm] = info,layer
    # First and only entry into the public task reader, after every requested arm passed G9.
    tasks,hashes = _open_tasks(args.split,args.smoke)
    sys.path.insert(0,str(DATA.parents[1]))
    urllib.request.install_opener(direct_opener())
    route = lru_cache(maxsize=1)(lambda:discover_endpoint(args.base_url))
    finish(args,{arm:_evaluate(args,arm,info,layer,tasks,hashes,route,mcp=args.mcp)
                 for arm,(info,layer) in ready.items()})


if __name__=="__main__":
    main()
