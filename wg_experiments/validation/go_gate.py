"""WG-SPEC-1.0 §22. Run clean-room tests and both deterministic arms, then check observed evidence."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from time import perf_counter
from uuid import uuid4
from xml.etree import ElementTree as ET

# A file-path invocation needs the same package context and isolation as python -m.
if __name__ == "__main__" and not __package__:
    import sys
    launcher = os.path.join(os.path.dirname(__file__), "isolated.py")
    os.execv(sys.executable, [sys.executable, "-B", launcher, "-m", "wg_experiments.validation.go_gate"])

from ..runners.common import FIELDS, OUT, ROOT, isolate, manifest, require, save
from .behavior import DIFFERENTIAL, MINIMUM, inventory
from .leakage import imports, audit

MODES = ("l0_dm","l0_full")
AUDIT_KEYS = ("external_writes","forbidden_reads","tcp_connects","network_sockets")
AUDIT_JOBS = {"tests","ob","ob_repeat","burr","burr_repeat","dab"}


def gate_verdict(gates):
    """Keep the legacy and Phase-1 verdicts identical, including on partial runs."""
    passed_count = sum(g["passed"] is True for g in gates)
    complete = [g["number"] for g in gates] == list(range(1, 21))
    all_passed = complete and passed_count == 20
    return dict(all_passed=all_passed, passed=all_passed, passed_count=passed_count, gates=gates)


def revision():
    h = sha256()
    for package in ("witnessgraph","wg_experiments","tests"):
        for path in sorted((ROOT/package).rglob("*")):
            if path.suffix in (".py",".json"):
                h.update(str(path.relative_to(ROOT)).encode())
                h.update(path.read_bytes())
    return h.hexdigest()


def test_report(path):
    items = ET.parse(path).findall(".//testcase")
    failures = [i.get("name") for i in items if any(i.find(n) is not None for n in ("failure","error","skipped"))]
    require(items and not failures,failures)
    names = {x.get("name") for x in items}
    behaviors = {k[14:-1] for k in names if k.startswith("test_behavior[")}
    require(behaviors==inventory().keys(),"behavior inventory differs from JUnit")
    families = Counter(k.partition(".")[0] for k in behaviors)
    oracles = [x for x in DIFFERENTIAL if f"test_differential[{x}]" in names]
    info = dict(passed=len(items),failed=len(failures),families=families,distinct=len(behaviors),
                differential=oracles,audit_regressions=sum(".test_audit_" in i.get("classname","") for i in items),
                finite_cases=sum(k.startswith("test_solver_all_assignments[") for k in names),
                fault_stages=sorted(k[18:-1] for k in names if k.startswith("test_atomic_fault[")))
    return info,names


def check_manifest():
    ob,burr = manifest("ob_dev18"),manifest("burr_dev20")
    require(Counter(x["suite"] for x in ob)=={"bi-bench":8,"fdabench":4,"kramabench":6},"Dev-18")
    require(len({x["lake"] for x in ob})==18,"duplicate lake")
    require(len(burr)==len({x["unit"] for x in burr})==len({x["scenario_id"] for x in burr})==20,"Dev-20")
    return ob,burr


def reports(root,ob,burr):
    def read(name):
        return json.loads((root/name).read_text())
    lakes = [read("ob/"+x["lake"]+".json") for x in ob]
    units = [read("burr/"+x["unit"]+".json") for x in burr]
    require(all((x["suite"],x["lake"])==(y["suite"],y["lake"]) for x,y in zip(lakes,ob)),"wrong lake")
    require(all((x["unit"],x["scenario_id"])==(y["unit"],y["scenario_id"]) for x,y in zip(units,burr)),
            "wrong opaque unit")
    return lakes,units,read("dab.json")


def _run(label,run_id,command):
    print("audit start",label,flush=True)
    start = perf_counter()
    result = audit("phase1_"+run_id+"_"+label,command,env=dict(os.environ,WG_PHASE1_RUN=run_id))
    result["seconds"] = round(perf_counter()-start,4)
    save(OUT/run_id/("audit_"+label+".json"),result)
    print("audit pass",label,result,flush=True)
    return result


def collect(run,repeat):
    suite = OUT/run/"tests.xml"
    suite.parent.mkdir(parents=True)
    jobs = {"tests":(run,["-m","pytest","-q","tests/","--junitxml="+str(suite)])}
    for name in ("ob","burr","dab"):
        args = ["-m","wg_experiments.runners."+name]
        jobs[name] = run,args
        if name!="dab":  # The DAB runner already rebuilds from a fresh, task-blind registry.
            jobs[name+"_repeat"] = repeat,args
    with ThreadPoolExecutor(max_workers=6) as workers:
        running = {k:workers.submit(_run,k,*v) for k,v in jobs.items()}
        return {k:future.result() for k,future in running.items()}


def metrics(arms):
    return {key:sum(a["telemetry"][key] for a in arms) for key in FIELDS}


def paired(units):
    pairs = [x["pair"] for x in units]
    require(all(x["pool_hash"] and x["slots"]==x["joint_retained"]>0 and not x["joint_conflicts"]
                and x["local_retained"]+x["abstentions"]==x["slots"]
                for x in pairs),"joint replay failed")
    keys = ("slots","factors","checks","local_conflicts","joint_conflicts","different_slots","joint_cuts",
            "local_seconds","joint_seconds","abstentions","local_retained","joint_retained")
    return dict({k:sum(x[k] for x in pairs) for k in keys},units=len(pairs),
                local_infeasible=sum(bool(x["local_conflicts"]) for x in pairs),
                joint_infeasible=sum(bool(x["joint_conflicts"]) for x in pairs),
                feasible_tier1_ties=sum(x["tier1_delta"]==["0"]*4 for x in pairs),
                per_unit={x["unit"]:x["pair"] for x in units})


def loss_audit(root,arms):
    explanations = Counter()
    for a in arms:
        changes = json.loads((root/a["loss_log"]).read_text())
        require(len(changes)==a["telemetry"]["projection_losses"]+a["renamed"],"loss inventory")
        for value,reason in changes.values():
            if value!="RENAMED" and reason:
                label = reason if isinstance(reason,str) else json.dumps(reason,sort_keys=True,ensure_ascii=False)
                explanations[label] += 1
    return explanations


def summarize(run,repeat,audits,code,modules):
    ob,burr = check_manifest()
    lakes,units,context = reports(OUT/run,ob,burr)
    records = [*lakes,*units,context]
    by_mode = {m:[r[m] for r in records] for m in MODES}
    arms = [arm for rows in by_mode.values() for arm in rows]
    stats,names = test_report(OUT/run/"tests.xml")
    h1,h2 = paired(units),context["pair"]
    require(h2["equal"] and h2["direct"]["plan"]=="P8" and h2["shared"]["plan"]!="P8"
            and h2["direct"]["matched_pairs"]==h2["shared"]["matched_pairs"]>0
            and h2["direct"]["programs_verified"]==h2["shared"]["programs_verified"]==len(h2["subsets"])>1,
            "paired verifier workload")
    checked,diverged = 0,[]
    for r in records:
        label = r.get("unit",r.get("lake","context"))
        if r is context:
            other = r["repeat"]
        else:
            side = "ob" if "lake" in r else "burr"
            other = json.loads((OUT/repeat/side/(label+".json")).read_text())
        for m in MODES:
            checked += 1
            for k in ("native_hash","snapshot_id"):
                if r[m][k]!=other[m][k]:
                    diverged.append([label,m,k])
    explanations = loss_audit(OUT/run,arms)
    reasoned = explanations.total()
    gates = []
    def gate(label,ok,**evidence):
        gates.append(dict(number=len(gates)+1,name=label,passed=bool(ok),evidence=evidence))
    def tested(*cases):
        return set(cases)<=names
    clean = audits.keys()==AUDIT_JOBS and all(
        x["restricted"] and x["write_opens"] and not any(x[k] for k in AUDIT_KEYS) for x in audits.values())
    total = metrics(arms)
    finite = stats["finite_cases"]==128 and tested("test_higher_order_and_cross_component_oracle")
    gate("Input access",modules and clean,modules=modules,**{k:sum(x[k] for x in audits.values()) for k in AUDIT_KEYS})
    gate("Legacy repository writes",all(x["external_writes"]==0 for x in audits.values()),traces=len(audits))
    gate("Offline L0",clean and modules and code==revision(),llm_calls=0,tokens=0)
    gate("Distinct behaviors",stats["distinct"]>=120 and stats["families"]>=Counter(MINIMUM)
         and len(stats["differential"])==10,behaviors=stats["distinct"],pytest=stats["passed"],
         differential=len(stats["differential"]))
    gate("Optimality vs exhaustive",finite and tested("test_differential[exhaustive]"),finite_domains=stats["finite_cases"]+5000)
    gate("CEGIS soundness",finite and tested(
        "test_behavior[nogood_backbone.certified_cut_cannot_eliminate_unrelated_true_solutions]",
        "test_global_minimize_branch_condition","test_reverse_cuts"))
    gate("Backbone identification",finite and tested("test_differential[backbone]","test_tier_two_is_not_identification"))
    gate("25-leaf hub",tested("test_behavior[nogood_backbone.hub_25_equals_unsplit_reference]",
         "test_hub_conditioned","test_asymmetric_hub_with_independent_unsplit_oracle"))
    gate("Timeout behavior",tested("test_timeout_never_unsat","test_conditional_timeout_and_stale_cache",
                                  "test_verified_assignment_survives_slow_verifier"))
    gate("Native registration",all(x["telemetry"]["requested_sources"]==x["telemetry"]["registered_sources"]>0
                                   for x in arms),per_mode=metrics(by_mode["l0_full"])["registered_sources"])
    gate("Ordered DDL registration",all(x[m]["declarations"]==len(y["tables"]) and not x[m]["ddl_unsupported"]
          for x,y in zip(units,burr) for m in MODES),tables=sum(x["l0_full"]["declarations"] for x in units),
          composite=sum(x["l0_full"]["composite_declarations"] for x in units),
          **{k:sum(x["ddl"][k] for x in units) for k in ("columns","primary","unique","foreign")})
    gate("G1 reference closure",all(a["gates"]==[f"G{i}" for i in range(10)] for a in arms),releases=len(arms))
    gate("Folded file coverage",all(a["blocks"]==a["fold_members"] for a in arms),
         blocks=sum(x["blocks"] for x in by_mode["l0_full"]))
    joins = sum(r["l0_full"]["validation"]["native_match_checks"] for r in lakes)
    links = sum(len(r["l0_full"]["validation"]["matches"]) for r in lakes)
    gate("OB Dev-18",len(lakes)==18 and 0<joins<=links and all(v["passed"] and v["ossie"]==3 and v["eob_errors"]==0 and
         v["wg_duckdb_validation"]=="PASSED" and v["rows"] for r in lakes for m in MODES for v in [r[m]["validation"]]),
         lakes=len(lakes),arms=len(lakes)*2,native_match_checks=joins,physical_relationships=links)
    gate("Burr Dev-20",len(units)==20 and all(v["passed"] and v["classes"]>0 and v["properties"]>0 and v["rdf_triples"]>0
         for r in units for m in MODES for v in [r[m]["validation"]]),units=len(units),arms=len(units)*2)
    gate("Public contract",all(context[m]["telemetry"]["emitted_fields"]==44 for m in MODES)
         and all(v["passed"] and v["sources"]==7 and v["p50"]<=8000 and v["p95"]<=16000 and v["truncation"]==0
         and v["complete"]==v["roots"]>0 for v in (context[m]["validation"] for m in MODES)),
         dev_digest=context["digest"],**context["l0_full"]["validation"])
    gate("E0 preservation",all(r["e0"]["status"]=="COMPILED" and r["e0"]["readback_hash"]==r["l0_dm"]["readback_hash"]
         and not r["e0"]["changed"] and not r["e0"]["omitted"] and len(r["e0"]["corrupt"])==3
         and all(x["status"]=="E0_UNRECOVERABLE" and x["reasons"] for x in r["e0"]["corrupt"]) for r in lakes),
         controls=len(lakes),corrupt=sum(len(x["e0"]["corrupt"]) for x in lakes))
    gate("Atomic rollback",len(stats["fault_stages"])==5 and tested("test_readback_mismatch_preserves_current",
         "test_behavior[compile_snapshot.retry_after_immutable_move]"),stages=stats["fault_stages"])
    gate("No silent semantic losses",reasoned==total["projection_losses"] and tested(
         "test_critical_loss_is_never_silent","test_differential[projection]"),explained_losses=reasoned)
    gate("Reproducibility",checked==78 and not diverged,compared=checked,mismatches=diverged)
    summary = {}
    for r in records:
        name = r.get("unit",r.get("lake","context"))
        row = summary[name] = {}
        for m in MODES:
            a = r[m]
            row[m] = {k:v for k,v in a.items() if k!="validation"}
            v = a["validation"]
            row[m]["validation"] = {k:v[k] for k in v if k not in ("rows","matches","conditional_rows","metrics")}
            if "rows" in v:
                row[m]["validation"].update(rows=sum(v["rows"].values()),datasets=len(v["rows"]),
                                            relationships=len(v["matches"]),conditions=len(v["conditional_rows"]))
        if "e0" in r:
            row["e0"] = r["e0"]
        if "scenario_id" in r:
            row["scenario_id"] = r["scenario_id"]
            row["ddl"] = r["ddl"]
    return dict(**gate_verdict(gates),telemetry=total,by_mode={k:metrics(v) for k,v in by_mode.items()},
                loss_reasons=explanations,tests=stats,run=str((OUT/run).relative_to(ROOT)),repeat=str((OUT/repeat).relative_to(ROOT)),
                source_digest=code,audit=audits,paired=dict(e1=h1,verify=h2),results=summary)


def main():
    isolate(__spec__.name)
    check_manifest()
    modules,code = imports(),revision()
    run,repeat = uuid4().hex,uuid4().hex
    print("Phase 1",run,repeat,code,flush=True)
    audits = collect(run,repeat)
    report = summarize(run,repeat,audits,code,modules)
    save(ROOT/"PHASE1_GO_GATE.json",report)
    for gate in report["gates"]:
        print(gate["number"],"PASS" if gate["passed"] else "FAIL",gate["name"],gate["evidence"])
    require(report["all_passed"],"phase 1 no-go")
    print("20/20 PASS")


if __name__=="__main__":
    main()
