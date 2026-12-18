"""Opaque packaged inputs first, isolated public scoring only after every release."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import subprocess
from statistics import mean

from .phase3 import TMP, append, build_stats, finish, freeze, options, prediction_smoke, records
from .revisions import intact, seal


def _score(item, info, prediction):
    from baselines_eval.burr_harness import BurrScenario, score_burr_prediction
    from ..validation.official import BURR
    # Reconstruct the public harness descriptors without crawling any answer directories.
    sid = item["scenario_id"]
    split, category, *rest = sid.split("__")
    if split=="micro":
        base = "/".join(["micro_benchmark",category,*rest])
        scenario = BurrScenario(sid,split,category,base+"/schema.sql",None,base+"/mapping.json",
                                "evaluator/mapping_parser/d2rq_mapping/base_meta.json")
    else:
        folder,sql,schema,gt,meta = {
            "iswc":("iswc","real_world__iswc__original.sql",None,"groundtruth.ttl","meta.json"),
            "mondial":("mondial","real_world__mondial__fk.sql","schema_pg_fks.sql","mappings","mappings/meta.json"),
            "npd":("npd_factpages","real_world__npd__original_2.sql","schema_real_world__npd__original.sql",
                   "map_d2rq.ttl","meta.json"),
            "rba":("rba","create.sql",None,"mappings","mappings/meta.json"),
        }[category]
        base = "real-world/"+folder+"/"
        scenario = BurrScenario(sid,split,category,base+sql,base+schema if schema else None,base+gt,base+meta)
    try:
        score = score_burr_prediction(BURR,scenario,json.loads(prediction.read_bytes()))
    except subprocess.CalledProcessError as exc:
        raise RuntimeError("public scorer error: "+exc.stderr.strip().splitlines()[-1][:300]) from exc
    return dict(arm=info["arm"],unit=item["unit"],scenario_id=sid,split=split,category=category,
                snapshot_id=info["snapshot_id"],seconds=info["seconds"],llm_usage=info["llm_usage"],score=score)


def aggregate(scores,family):
    """Micro precision and recall use separate prediction and reference supports."""
    macro,micro = {},{}
    totals = [0.0]*4
    def f1(nums):
        phit,pcount,rhit,rcount = nums
        if not pcount and not rcount:
            return None
        p = phit/pcount if pcount else 0
        r = rhit/rcount if rcount else 0
        return 2*p*r/(p+r) if p+r else 0.0
    for label,key in (("cls","classes"),("rel","relations"),("attr","attributes")):
        macro[label] = mean(s[family][label+"_f1"] for s in scores)
        counts = [0.0]*4
        for score in scores:
            pred = score.get("pred_counts",{}).get(key,0)
            truth = score.get("gt_counts",{}).get(key,0)
            row = [pred*score[family][label+"_precision"],pred,truth*score[family][label+"_recall"],truth]
            counts = [a+b for a,b in zip(counts,row)]
        totals = [a+b for a,b in zip(totals,counts)]
        micro[label] = f1(counts)
    macro["overall"] = mean(s[family]["macro_f1"] for s in scores)
    micro["overall"] = f1(totals)
    return dict(micro_f1=micro,macro_f1=macro)


def main():
    args = options("burr")
    from .common import manifest
    units = manifest("burr_full58" if args.split=="full" else "burr_dev20")[:1 if args.smoke else None]
    ready = {arm:[freeze(args,"burr",arm,i["unit"],i["schema_sha256"]) for i in units] for arm in args.arms}
    if prediction_smoke(args,ready):
        return
    from baselines_eval import common
    # The helper uses common.LOCAL for both its temporary cwd and its child environment.
    common.LOCAL = TMP/"burr_scorer"
    log = args.out_dir/"records.jsonl"
    revisions = {k:args.versions[k] for k in ("build_revision","solver_revision","scorer_revision")}
    cache = {(r["arm"],r["unit"],r["scenario_id"],r["snapshot_id"]):r for r in records(log)
             if intact(r) and r["score"]["valid"] and all(r.get(k)==v for k,v in revisions.items())}
    summary = {}
    for arm,builds in ready.items():
        rows = []
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            jobs = []
            for item,(info,path) in zip(units,builds,strict=True):
                rec = cache.get((arm,item["unit"],item["scenario_id"],info["snapshot_id"]))
                if rec:
                    rows.append(rec)
                else:
                    jobs.append(pool.submit(_score,item,info,path/"prediction.json"))
            for future in as_completed(jobs):
                rec = seal(dict(future.result(),**revisions))
                append(log,rec)
                rows.append(rec)
        if (len(rows)!=len(units) or {r["unit"] for r in rows}!={item["unit"] for item in units}
                or not all(intact(row) for row in rows)):
            raise ValueError("incomplete or corrupt evaluation records")
        scores = [r["score"] for r in rows]
        valid = sum(s["valid"] for s in scores)
        summary[arm] = dict(total=len(rows),valid=valid,valid_rate=valid/len(rows),errors=len(rows)-valid,
                            mapping=aggregate(scores,"mapping_based"),name=aggregate(scores,"name_based"),
                            **build_stats([info for info,path in builds]))
    finish(args,summary)


if __name__=="__main__":
    main()
