"""Audit the released Sprint 4A smoke contract. No task or model access."""
from itertools import permutations
import json

from witnessgraph.induction.client import REJECTIONS
from witnessgraph.induction.policies import POLICY_VERSION
from witnessgraph.runtime.catalog import READABLE_BYTES, WitnessGraphLayer, wire_bytes
from ..runners.eval_27b_dab import _Monitor, _statistics
from ..runners.phase3 import _verify, _workspace, save
from .isolated import ROOT
from .official import catalog

RESULT = ROOT/"wg_experiments/results/sprint4a_smoke/dab"
ARM = "wg_27b_auto"
TAG = "RULE_TABLE_VACUOUS_EMPTY_WILDCARD_V2"


def require(condition,detail):
    if not condition:
        raise ValueError(detail)


def release(directory):
    info = json.loads((directory/"build.json").read_bytes())
    path = _verify(directory,info)
    require(info["target"]=="dab" and info["arm"]==ARM and not info["degraded"],"invalid release")
    return info,json.loads((path/"contract.json").read_bytes())


def stress(doc,ids,view):
    monitor = _Monitor(catalog(WitnessGraphLayer(doc,view)))
    report = {}
    for length in (3,4,5):
        results = [monitor.execute("resolve_semantics",dict(mentions=list(keys)))
                   for keys in permutations(ids,length)]
        report[length] = dict(requests=len(results),incomplete=sum(not p["complete"] for p in results),
                              inner_budget_pruned=sum(p["delivery"]["inner_budget_pruned"] for p in results),
                              outer_truncated=sum(bool(p.get("truncated")) for p in results),
                              max_bytes=max(map(wire_bytes,results)))
        if view!="raw":
            require(all(p["complete"] and not p["delivery"]["inner_budget_pruned"]
                        and p["delivery"]["returned_roots"]==p["delivery"]["requested_roots"]
                        for p in results),f"incomplete {view} multi-root delivery at length {length}")
    return report


def inspect(doc):
    layer = WitnessGraphLayer(doc,"readable_indexed")
    monitor = _Monitor(catalog(layer))
    nodes = {n["id"]:n for n in doc["nodes"]}
    sources = {s["id"]:s["name"] for s in doc["sources"]}
    assumptions = {s["id"]:s for s in doc["assumptions"]}
    fields,scope,collections = {},{},{}
    expected = {79:"card_scheme",85:"is_credit",86:"aci"}
    for n in nodes.values():
        bindings = n.get("roles",{})
        provenance = [(e["relative_path"],e["line_start"]) for e in n.get("provenance",())]
        require(("payments-readme.md",4) not in provenance,"preamble misbound")
        if "field" not in bindings:
            continue
        field = nodes[bindings["field"]]
        scan,column = field["args"]
        owner = sources[nodes[scan]["args"][0]]
        for path,line in provenance:
            if path=="manual.md" and line in expected:
                require((owner,column)==("fees.json",expected[line]),f"misbound {path}:{line}")
                scope[f"{path}:{line}"] = owner+"."+column
        if n.get("kind") not in ("scalar_rule","collection_rule"):
            continue
        if owner!="fees.json":
            require(not (owner=="payments.csv" and column in expected.values()),"cross-source propagation")
            continue
        fields[column] = n["id"]
        if n["kind"]=="scalar_rule":
            require(n["null_policy"]=="WILDCARD",column)
            if column=="is_credit":
                require(nodes[bindings["unrestricted"]]["args"]==[field["id"]],"wrong null operand")
            continue
        predicate = nodes[bindings["predicate"]]
        slot = assumptions[predicate["policies"]["empty_collection_policy"]]
        require(predicate["empty_collection_policy"]==predicate["null_policy"]=="WILDCARD",column)
        require((slot["selected"],slot["exposure"],slot["param"],slot["assumption_tag"])==
                ("WILDCARD","CONDITIONAL","OVERRIDABLE",TAG),slot)
        resolved = layer.resolve([n["id"]])
        require(resolved["executable"],f"unexecutable filter {column}")
        collections[column] = dict(id=n["id"],**{k:slot[k] for k in ("selected","exposure","param","assumption_tag")},
                                   **n["drift"]["satisfiability"])
    require(len(scope)==len(expected) and "is_credit" in fields,scope)
    require(set(collections)=={"account_type","merchant_category_code","aci"},collections)
    plans = [n for n in nodes.values() if n.get("kind")=="computation_steps"]
    plan, = [n for n in plans if "manual.md:92" in n["dependency_plan"]["citations"]]
    blueprint = layer.resolve([plan["id"]])
    require(not blueprint["executable"] and blueprint["needs_replay"],"unverified plan")
    require({"manual.md:95","manual.md:225"} <= set(plan["dependency_plan"]["citations"]),"missing anchors")
    require("before rule joins" in str(blueprint["summary"]["computation_steps"]),"missing preaggregation")
    require(TAG in str(blueprint["summary"]["active_policies"]),"policy absent from plan")
    browse = {q:monitor.execute("browse_semantics",{"query":q})["items"]
              for q in ("wildcard","empty","fee","is_credit","fraud","monthly")}
    for term,entries in browse.items():
        matches = set(r["id"] for r in entries)
        wanted = ({fields[k] for k in collections} if term in ("empty","wildcard") else
                  {fields["is_credit"]} if term=="is_credit" else {plan["id"]})
        require(matches & wanted,f"{term} missed {wanted}")
    sizes = {}
    for item in doc["catalog"]:
        key = item["id"]
        p = monitor.execute("resolve_semantics",{"mentions":[key]})
        sizes[key] = wire_bytes(p)
        require(p["complete"] and not p["delivery"]["inner_budget_pruned"],f"missing root {key}")
        require(not any(k in json.dumps(p) for k in ('"excerpt_sha256"','"proof"','"sha256"')),key)
    over = {k:v for k,v in sizes.items() if v>READABLE_BYTES}
    require(not over and not monitor.truncated,over)
    ids = [fields[k] for k in (*sorted(collections),"is_credit")]+[plan["id"]]
    return dict(manifest=layer.manifest(),scope=scope,readme_line_4_bound=False,
                scalar_rule=dict(field="fees.json.is_credit",id=fields["is_credit"],null_policy="WILDCARD"),
                collections=collections,plan_id=plan["id"],plan=blueprint["summary"],browse=browse,
                single_root=dict(chars=_statistics(monitor.sizes),utf8_bytes=_statistics(monitor.bytes),
                                 sizes=sizes,outer_truncated=monitor.truncated,inner_budget_pruned=0),
                multi_root_ids=ids,multi_root=stress(doc,ids,"readable_indexed"))


def main():
    directory = _workspace(RESULT)
    info,doc = release(directory/ARM/"builds/context")
    summary = json.loads((directory/ARM/"summary.json").read_bytes())
    require(summary["snapshot_id"]==info["snapshot_id"] and summary["run_options"]["smoke"],"mismatched smoke")
    require(summary["build_revision"]==info["build_revision"],"wrong build revision")
    require(info["config"]["build"]["policy"]==POLICY_VERSION=="automatic-v2","policy mismatch")
    usage = info["llm_usage"]
    require(usage["invalid_proposals"]==sum(usage[k] for k in REJECTIONS),"overlapping rejections")
    report = dict(snapshot_id=info["snapshot_id"],policy_version=POLICY_VERSION,**inspect(doc))
    archived = _workspace(ROOT/"wg_experiments/results/dev_eval_27b/dab_open200"/ARM/"builds/context")
    if (archived/"build.json").is_file():
        old,contract = release(archived)
        ids = ["n479","n486","n490","n566","n527"]
        report["archived"] = dict(snapshot_id=old["snapshot_id"],ids=ids,
                                  views={v:stress(contract,ids,v) for v in ("raw","readable","readable_indexed")})
    save(directory/"dab_scope.json",report)
    print(json.dumps({k:v for k,v in report.items() if k!="plan"},indent=2,ensure_ascii=False))


if __name__=="__main__":
    main()
