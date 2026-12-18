"""Run from remote dev_eval_27b/ using python3 -B -. Reads frozen predictions, telemetry, numeric scoring outputs only."""

from pathlib import Path
import json, hashlib
from collections import Counter


def read(p):
    return json.loads(Path(p).read_bytes())


def num(d):
    return {k: v for k, v in d.items() if isinstance(v, (int, float))}


out = {"joins": [], "epochs": [], "contracts": {}, "burr": {}, "digests": {}}
gate = read("../../../PHASE1_GO_GATE.json")
out["phase1"] = {k: gate[k] for k in ("passed", "passed_count", "source_digest")}
out["phase1"]["e1"] = num(gate["paired"]["e1"])
out["phase1"]["verify"] = gate["paired"]["verify"]
for run in ["ob_dev18_v3", "burr_dev20", "dab_open200", "dab_open80"]:
    root = Path(run)
    out["digests"][run] = hashlib.sha256((root / "records.jsonl").read_bytes()).hexdigest()
    for arm in ["wg_l0_full", "wg_27b_auto"]:
        if run == "dab_open200" and arm == "wg_l0_full":
            continue
        if run.startswith("ob"):
            for line in (root / arm / "scores-11metrics/runs.jsonl").read_text().splitlines():
                r = json.loads(line)
                s = r["score"]
                j = s["joins"]
                l = s["layers"]
                x = dict(
                    arm=arm,
                    unit=r["unit"],
                    dataset=r["dataset"],
                    edge=num(j),
                    semantic=num(j["semantic"]),
                    card=num(j["cardinality"]),
                    types=num(j["join_type"]),
                    coverage=num(s["coverage"]),
                    constraints=num(l["value_types"]["constraints"]),
                )
                for key in (
                    "grain_lenient",
                    "column_binding",
                    "conditional_mapping",
                    "relations",
                    "hierarchy",
                    "metrics",
                ):
                    x[key] = num(l[key])
                out["joins"].append(x)
        for build in sorted((root / arm / "builds").glob("*/build.json")):
            b = read(build)
            p = build.parent / "snapshots" / b["snapshot_id"]
            for e in b["epochs"]:
                out["epochs"].append(
                    dict(
                        run=run,
                        arm=arm,
                        unit=build.parent.name,
                        snapshot=b["snapshot_id"],
                        **num(e),
                        tasks=e.get("tasks"),
                        assumptions=e.get("assumptions"),
                        calls=e.get("llm_usage", {}).get("calls")
                    )
                )
            if run.startswith("dab"):
                doc = read(p / "dab/contract.json")
                out["contracts"][run + arm] = dict(
                    snapshot=b["snapshot_id"],
                    native=b["native_hash"],
                    ops=Counter(x["op"] for x in doc["nodes"]),
                )
                if run == "dab_open200":
                    out["open200_graph"] = doc
            if run.startswith("burr"):
                d = read(p / "burr/prediction.json")
                out["burr"][arm + build.parent.name] = dict(
                    conditions=(
                        sorted(y for x in d["classes"] for y in x.get("condition", []))
                        if build.parent.name == "unit_031"
                        else None
                    ),
                    classes=len(d["classes"]),
                    guards=sum(bool(x.get("condition")) for x in d["classes"]),
                    object=len(d["object_properties"]),
                    data=len(d["data_properties"]),
                )
                if build.parent.name == "unit_031":
                    out["burr"][arm + build.parent.name]["prediction"] = d
print(json.dumps(out, ensure_ascii=True, separators=(",", ":")))
