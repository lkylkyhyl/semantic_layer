"""Paired, descriptive analysis of already-scored public development runs. No model or scoring jobs."""

import json, csv, ast, itertools, math, statistics, hashlib
from pathlib import Path
from collections import Counter, defaultdict
from statistics import mean, median

a = Path(__file__).resolve().parent
v = a.parent / "witnessgraph_v1_eval_20261216"
b = a.parent / "witnessgraph_baselines_20261214/error_attribution"


def data(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def lines(folder):
    return [
        json.loads(l) for l in (v / folder / "records.jsonl").read_text(encoding="utf-8-sig").splitlines()
    ]


def csvrows(name):
    with (b / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


ev = data(a / "evidence.json")
w = "wg_27b_auto"
l = "wg_l0_full"
ob = "ob_dev18_v3"
bu = "burr_dev20"
d = "dab_open200"
d8 = "dab_open80"
graph = ev["open200_graph"]


import re, random


def dump(file, rows):
    rows = list(rows)
    with (a / file).open("w", encoding="utf-8-sig", newline="") as f:
        q = csv.DictWriter(f, fieldnames=list(rows[0]))
        q.writeheader()
        q.writerows(rows)


def p_exact(x, y):
    n = x + y
    return min(1, 2 * sum(math.comb(n, t) for t in range(min(x, y) + 1)) / 2**n)


def wins(diff, eps=0.00001):
    return (sum(t > eps for t in diff), sum(abs(t) <= eps for t in diff), sum(t < -eps for t in diff))


def rd(x):
    return round(x, 5)


def boot(groups):
    rng = random.Random(20261216)
    dist = sorted(
        sum(sum(rng.choices(g, k=len(g))) / len(g) for g in groups) / len(groups) for t in range(10000)
    )
    return rd(dist[249]), rd(dist[9749])


for run, h in ev["digests"].items():
    assert hashlib.sha256((v / run / "records.jsonl").read_bytes()).hexdigest() == h
print("OB")
V = {arm: {r["unit"]: r for r in lines(ob) if r["arm"] == arm} for arm in [l, w]}
K = sorted(V[w])
vs = {k: V[w][k]["dataset"] for k in K}
groups = sorted(set(vs.values()))
size = Counter(vs.values())
wt = {k: 1 / 3 / size[vs[k]] for k in K}
old = {
    arm: {r["unit"]: r for r in csvrows("ob_297.csv") if r["arm"] == arm and r["unit"] in K} for arm in "COE"
}
models = ["C", "O", "E", l, w]
M = {**old, **{arm: {k: V[arm][k]["metrics"] for k in K} for arm in V}}
L = [
    "parse grain_lenient join_semantic_f1 attr_semantics metrics",
    "column_binding concept_match conditional_mapping",
    "relations hierarchy constraints",
]
L = [g.split() for g in L]


def obj(x):
    return mean(
        mean(float(x[k]) for k in layer if x[k] != "") for layer in L if any(x[k] != "" for k in layer)
    )


def val(arm, k):
    if arm in old:
        return float(M[arm][k]["main"])
    res = obj(M[arm][k])
    assert abs(res - float(M[arm][k]["objective"])) < 0.0006
    return res


def meanob(arm, keys=K):
    return sum(wt[k] * val(arm, k) for k in keys)


def groupavg(arm, keys):
    return mean(mean(val(arm, k) for k in keys if vs[k] == g) for g in set(vs[k] for k in keys))


def metric(arm, key):
    vals = []
    for g in groups:
        x = [
            (float(M[arm][k][key]) if M[arm][k][key] else None) if M[arm][k]["status"] == "ok" else 0
            for k in K
            if vs[k] == g
        ]
        if any(v is not None for v in x):
            vals.append(mean(t for t in x if t is not None))
    return mean(vals)


def sec(arm, k):
    return float((old if arm in old else V)[arm][k]["seconds"])


def sub(k):
    return vs[k]


for arm in models:
    assert set(K) == set(M[arm]) and len(K) == 18
    keyok = [k for k in K if M[arm][k]["status"] == "ok"]
    print(
        arm,
        "main",
        rd(meanob(arm)),
        "subsets",
        [rd(mean(val(arm, k) for k in K if vs[k] == g)) for g in groups],
        "join",
        rd(metric(arm, "join_semantic_f1")),
        "sec",
        rd(sum(sec(arm, k) for k in K)),
        "ok",
        len(keyok),
    )
    if arm == w:
        continue
    diff = [val(w, k) - val(arm, k) for k in K]
    print(
        "paired W vs",
        arm,
        "WDL",
        wins(diff, 0.00051),
        "diff",
        rd(meanob(w) - meanob(arm)),
        "bootstrap CI",
        boot([[val(w, k) - val(arm, k) for k in K if vs[k] == g] for g in groups]),
    )
    print(
        "conditional plain W vs",
        arm,
        rd(mean(val(w, k) for k in keyok)),
        rd(mean(val(arm, k) for k in keyok)),
        "weighted",
        rd(groupavg(w, keyok)),
        rd(groupavg(arm, keyok)),
        "contrib common/failure",
        rd(meanob(w, keyok) - meanob(arm, keyok)),
        rd(meanob(w) - meanob(w, keyok)),
        "speed ratio",
        rd(sum(sec(arm, k) for k in keyok) / sum(sec(w, k) for k in keyok)),
    )
print("per unit")
for k in K:
    print(k, *(round(val(arm, k), 3) for arm in models))
dump(
    "ob_paired.csv",
    [
        dict(
            dataset=vs[k],
            unit=k,
            **{arm: val(arm, k) for arm in models},
            **{arm + "_status": M[arm][k]["status"] for arm in old},
            **{arm + "_seconds": sec(arm, k) for arm in models},
            weight=wt[k],
            delta_C_wtd=wt[k] * (val(w, k) - val("C", k)),
            delta_L0_wtd=wt[k] * (val(w, k) - val(l, k))
        )
        for k in K
    ],
)


def contrib(arm, layer, t):
    return sum(
        wt[k] / 3 * float(M[arm][k][t]) / sum(M[arm][k][u] != "" for u in layer)
        for k in K
        if M[arm][k]["status"] == "ok" and M[arm][k][t] != ""
    )


metrics = []
for layer in L:
    for t in layer:
        assert all(bool(M[l][k][t]) == bool(M[w][k][t]) for k in K)
        gain = contrib(w, layer, t) - contrib(l, layer, t)
        ceiling = sum(wt[k] / 3 / sum(M[w][k][u] != "" for u in layer) for k in K if M[w][k][t] != "")
        metrics.append(
            dict(
                metric=t,
                **{arm: rd(metric(arm, t)) for arm in models},
                delta_w_vs_l0=rd(gain),
                delta_w_vs_C=rd(contrib(w, layer, t) - contrib("C", layer, t)),
                remaining_w=rd(ceiling - contrib(w, layer, t))
            )
        )
        print(t, *list(metrics[-1].values())[1:])
dump("ob_attribution.csv", metrics)
print("gain, remaining", sum(x["delta_w_vs_l0"] for x in metrics), sum(x["remaining_w"] for x in metrics))
for arm in (l, w):
    rr = [r for r in ev["joins"] if r["arm"] == arm]
    for metricname in (
        "edge",
        "semantic",
        "coverage",
        "grain_lenient",
        "metrics",
        "hierarchy",
        "conditional_mapping",
        "relations",
        "constraints",
        "column_binding",
    ):
        print(
            arm,
            metricname,
            {
                k: v
                for k, v in sum([Counter(x[metricname]) for x in rr], Counter()).items()
                if k not in ["p", "r", "f1", "rate", "partial_recall"]
            },
        )
    for g in groups + ["all"]:
        part = [r for r in rr if r["dataset"] == g or g == "all"]
        print(
            arm,
            g,
            [(k, sum(r["edge"][k] for r in part)) for k in ("tp", "pred", "gold")],
            sum(r["semantic"]["tp_eff"] for r in part),
            "macp/r",
            mean(r["semantic"]["p"] for r in part),
            mean(r["semantic"]["r"] for r in part),
        )
dump(
    "ob_joins.csv",
    [
        dict(
            unit=r["unit"],
            arm=r["arm"],
            dataset=r["dataset"],
            pred=r["edge"]["pred"],
            reference=r["edge"]["gold"],
            tp=r["edge"]["tp"],
            effective_tp=r["semantic"]["tp_eff"],
            semantic_p=r["semantic"]["p"],
            semantic_r=r["semantic"]["r"],
            semantic_f1=r["semantic"]["f1"],
        )
        for r in ev["joins"]
    ],
)


print("\nBURR")
bb = {arm: {x["scenario_id"]: x for x in lines(bu) if x["arm"] == arm} for arm in (w, l)}
IDS = sorted(bb[l])
bm = {
    arm: {x["scenario_id"]: x for x in csvrows("burr_174.csv") if x["arm"] == arm and x["scenario_id"] in IDS}
    for arm in "COE"
}
for arm in (w, l):
    bm[arm] = {i: bb[arm][i]["score"]["mapping_based"] for i in IDS}
bm["C_fmt"] = {i: {"macro_f1": bm["C"][i]["normalized"]} for i in IDS}
for arm in bm:
    assert set(bm[arm]) == set(IDS) and len(IDS) == 20
R = [i for i in IDS if i.startswith("real_world")]
U = [i for i in IDS if i not in R]
P = [i for i in U if bb[l][i]["score"]["gt_counts"]["relations"] > 0]


def bv(arm, i, t="macro_f1"):
    return float(bm[arm][i][t])


def bmean(arm, ids, t="macro_f1"):
    return mean(bv(arm, i, t) for i in ids)


def brev(arm, ids):
    return [rd(bmean(arm, ids, k)) for k in ("macro_f1", "cls_f1", "rel_f1", "attr_f1")]


print("positive", len(P))
for arm in models:
    print(arm, "all", brev(arm, IDS), "micro", brev(arm, U), "real", brev(arm, R), "pos", brev(arm, P))
    if arm in old:
        ok = [i for i in IDS if bm[arm][i]["valid"] == "True"]
        print("ok", len(ok), [rd(bmean(k, ok)) for k in [arm, l, w]])
print("C_fmt", *[rd(bmean("C_fmt", i)) for i in (IDS, U, R)])
for test in [w, l]:
    for ref in ["C", "O", "C_fmt", l]:
        if ref == test:
            continue
        delta = [bv(test, i) - bv(ref, i) for i in IDS]
        print(
            test,
            ref,
            rd(mean(delta)),
            wins(delta),
            "CI",
            boot([delta]),
            "exclude NPD",
            rd(mean(bv(test, i) - bv(ref, i) for i in IDS if not i.endswith("__npd"))),
        )
for i in IDS:
    print(
        bb[w][i]["unit"],
        i,
        *(bv(k, i) for k in ("C_fmt", "O", l, w)),
        [bv(arm, i, "rel_f1") for arm in ("C", "O", l, w)],
        "Δcounts",
        [
            bb[w][i]["score"]["pred_counts"][k] - bb[l][i]["score"]["pred_counts"][k]
            for k in ["classes", "relations", "attributes"]
        ]
    )
dump(
    "burr_paired.csv",
    [
        dict(
            scenario=i,
            unit=bb[w][i]["unit"],
            ref_rel=bb[l][i]["score"]["gt_counts"]["relations"],
            **{k: bv(k, i) for k in bm},
            **{k + "_" + t: bv(k, i, t) for k in models for t in ["cls_f1", "rel_f1", "attr_f1"]},
            delta_auto_l0=rd(bv(w, i) - bv(l, i)),
            calls=bb[w][i]["llm_usage"]["calls"]
        )
        for i in IDS
    ],
)
for i in R:
    x = bb[w][i]["score"]
    print(
        i,
        x["gt_counts"],
        x["pred_counts"],
        [bv(w, i, t) for t in ("cls_recall", "rel_recall", "attr_recall")],
    )


print("\nDAB")
t = {r["task_id"]: r for r in csvrows("dab_200_paired.csv")}
pred = {str(r["task_id"]): r for r in lines(d)}
keys = sorted(t, key=int)
assert set(pred) == set(keys) and len(keys) == len(lines(d)) == 200
assert {x["snapshot_id"] for x in pred.values()} == {ev["contracts"][d + w]["snapshot"]}
basearms = "COED"


def valid(i, arm=w, kind="audited_ext"):
    m = kind + "_correct"
    return int(pred[i][m] if arm == w else t[i][arm + "_" + m] == "True")


def succ(s, arm=w, kind="audited_ext"):
    return sum(valid(i, arm, kind) for i in s)


def limit(i, arm=w):
    return int((pred[i]["status"] if arm == w else t[i][arm + "_status"]) == "hit_turn_limit")


def datum(i, var, arm=w):
    return pred[i][var] if arm == w else ast.literal_eval(t[i][arm + "_" + var])


def idx(sub):
    return [i for i in keys if t[i]["sub"] == sub]


def fam(s):
    return [i for i in keys if t[i]["family"] == s]


fee = {r["task_id"]: r for r in csvrows("fee_wildcards.csv")}
pipe = set(data(b / "fee_pipeline.json")["base"]["tasks"])
complex41 = idx("steer") + idx("total_fees") + idx("counterfactual_aci")
b2path = a.parents[1] / "data/dabstep/tasks/stratified_100_batch2_diverse.jsonl"
b2 = {
    str(json.loads(line)["task_id"])
    for line in b2path.read_text(encoding="utf-8-sig").splitlines()
    if line.strip()
}
assert len(b2) == 100 and b2 <= set(keys)
assert set(fee).isdisjoint(pipe) and set(fee) | pipe <= set(keys)
print("pipe", Counter(t[i]["sub"] for i in pipe))


def fingerprint(i):
    if i not in fee:
        return ""
    for k in ["wild", "strict"]:
        x = ast.literal_eval(fee[i][k])
        v = pred[i]["prediction"]
        try:
            if (
                x == sorted(int(j) for j in re.findall(r"\d+", str(v)))
                if isinstance(x, list)
                else abs(x - float(v)) <= 0.00000051
            ):
                return k[0].upper()
        except (TypeError, ValueError):
            pass
    return "other"


print(
    "fingerprint", Counter((t[i]["sub"], fingerprint(i)) for i in fee), Counter(fingerprint(i) for i in fee)
)
print("fingerprint E", Counter((t[i]["sub"], fee[i]["E"]) for i in fee))
print("audited x fingerprint WG", Counter((valid(i), fingerprint(i)) for i in fee))


def drow(group, s):
    diff = [valid(i) - valid(i, "E") for i in s]
    wp, tt, lo = wins(diff)
    return dict(
        group=group,
        N=len(s),
        **{arm: succ(s, arm) for arm in [*basearms, w]},
        delta_E=sum(diff),
        both=succ(s) - wp,
        WG_only=wp,
        E_only=lo,
        neither=len(s) - succ(s) - lo,
        WG_limit=sum(limit(i) for i in s),
        E_limit=sum(limit(i, "E") for i in s),
        WG_official=succ(s, w, "official"),
        E_official=succ(s, "E", "official"),
        p=round(p_exact(wp, lo), 8)
    )


slices = {
    "all": keys,
    "easy": [i for i in keys if t[i]["level"] == "easy"],
    "hard": [i for i in keys if t[i]["level"] == "hard"],
    "batch2": b2,
    "complex41": complex41,
    "static41": fee,
    "transaction57": pipe,
    "other102": set(keys) - pipe - set(fee),
    "no_fee_static_no_complex_no_transaction": set(keys) - pipe - set(fee) - set(complex41),
}
families = {k: fam(k) for k in sorted({r["family"] for r in t.values()})}
subs = {k: idx(k) for k in sorted({r["sub"] for r in t.values()})}
outrows = [drow(k, i) for k, i in {**slices, **families, **subs}.items()]
dump("dab_breakdown.csv", outrows)
print(*outrows[0].keys())
for r in outrows:
    print(*r.values())
dels = [succ(s) - succ(s, "E") for s in families.values()]
print(
    "family sign flip",
    dels,
    mean(
        abs(sum(a * b for a, b in zip(dels, sign))) >= abs(sum(dels))
        for sign in itertools.product([-1, 1], repeat=len(dels))
    ),
)
for arm in basearms:
    delta = [valid(i) - valid(i, arm) for i in keys]
    x, _, y = wins(delta)
    print(
        "WG vs",
        arm,
        "wins,ties,losses",
        wins(delta),
        "p",
        p_exact(x, y),
        "CI",
        boot([delta]),
        "baseline official",
        succ(keys, arm, "official"),
    )
dump(
    "dab_paired.csv",
    [
        dict(
            task_id=i,
            batch2=int(i in b2),
            sub=t[i]["sub"],
            family=t[i]["family"],
            complex41=int(i in complex41),
            static41=int(i in fee),
            transaction57=int(i in pipe),
            WG_fingerprint=fingerprint(i),
            E_fingerprint=fee.get(i, {}).get("E", ""),
            **{arm: valid(i, arm) for arm in [*basearms, w]},
            delta_E=valid(i) - valid(i, "E"),
            WG_official=valid(i, w, "official"),
            E_official=valid(i, "E", "official"),
            WG_limit=limit(i),
            E_limit=limit(i, "E"),
            WG_errors=sum(pred[i]["tool_error_counts"].values()),
            WG_resolves=len(pred[i]["resolve_chars"]),
            WG_prompt=pred[i]["prompt_tokens"],
            E_prompt=t[i]["E_prompt_tokens"]
        )
        for i in keys
    ],
)


def per(array, p):
    return sorted(array)[math.ceil(len(array) * p) - 1]


def toolrow(gr, s, arm):
    calls = sum((Counter(datum(i, "tool_counts", arm)) for i in s), Counter())
    err = sum((Counter(datum(i, "tool_error_counts", arm)) for i in s), Counter())
    chars = [v for i in s for v in pred[i]["resolve_chars"]] if arm == w else []
    return dict(
        group=gr,
        arm=arm,
        N=len(s),
        correct=succ(s, arm),
        hit_limit=sum(limit(i, arm) for i in s),
        limit_correct=sum(limit(i, arm) * valid(i, arm) for i in s),
        turns_median=median(datum(i, "turns", arm) for i in s),
        prompt_mean=rd(mean(datum(i, "prompt_tokens", arm) for i in s)),
        tool_errors=sum(err.values()),
        tasks_with_tool_error=sum(bool(datum(i, "tool_error_counts", arm)) for i in s),
        trunc_calls=sum(datum(i, "truncated_call_count", arm) for i in s),
        resolve_tasks=sum(bool(datum(i, "tool_counts", arm).get("resolve_semantics", 0)) for i in s),
        read_tasks=sum(bool(datum(i, "tool_counts", arm).get("read_file", 0)) for i in s),
        read_repeat=sum(datum(i, "tool_counts", arm).get("read_file", 0) > 1 for i in s),
        p50_resolve=per(chars, 0.5) if chars else "",
        p95_resolve=per(chars, 0.95) if chars else "",
        mean_resolve=rd(mean(chars)) if chars else "",
        resolve_trunc=sum(pred[i]["resolve_truncation"] for i in s) if arm == w else "",
        calls=dict(sorted(calls.items())),
        errors=dict(sorted(err.items())),
    )


tools = [toolrow(gr, s, arm) for gr, s in slices.items() for arm in ("E", w)]
dump("dab_tools.csv", tools)
for i in tools[:2] + tools[8:10]:
    print(i)
print(
    "forced", Counter((r["status"], r["forced_final_used"], r["audited_ext_correct"]) for r in pred.values())
)
for k in ["all", "complex41", "static41", "transaction57", "other102"]:
    s = slices[k]
    print("resolve evidence", k, Counter((bool(pred[i]["resolve_chars"]), valid(i), limit(i)) for i in s))
o8 = {arm: {str(r["task_id"]): r for r in lines(d8) if r["arm"] == arm} for arm in (w, l)}
k8 = set(o8[w])
assert k8 == set(o8[l]) and k8 <= set(keys) and len(k8) == 80
for arm, rows in o8.items():
    print(
        "80",
        arm,
        Counter((r["level"], r["audited_ext_correct"]) for r in rows.values()),
        Counter(r["snapshot_id"][:16] for r in rows.values()),
    )
print(
    "80 overlap",
    sum(valid(i, "E") for i in k8),
    sum(valid(i) for i in k8),
    wins([int(o8[w][i]["audited_ext_correct"]) - int(o8[l][i]["audited_ext_correct"]) for i in k8]),
    wins([valid(i) - int(o8[w][i]["audited_ext_correct"]) for i in k8]),
)
print("80 snapshots", [(k, x["snapshot"][:20], x["native"][:12]) for k, x in ev["contracts"].items()])


print("\nAdditional checks")
print("OB raw objective w/o status filter:", sum(wt[k] * float(M["C"][k]["objective"] or 0) for k in K))
print(
    "OB failures with non-zero residuals",
    [
        (k, M["C"][k]["status"], M["C"][k]["objective"])
        for k in K
        if M["C"][k]["status"] != "ok" and float(M["C"][k]["objective"] or 0)
    ],
)
for k in K:
    m0, m1 = [next(x for x in ev["joins"] if x["unit"] == k and x["arm"] == arm) for arm in [l, w]]
    assert m0["semantic"] == m1["semantic"] and m0["edge"] == m1["edge"]
print(
    "OB F1, delta, semantic precision dataset-equal",
    metric(w, "join_semantic_f1"),
    metric(w, "join_semantic_f1") - metric("E", "join_semantic_f1"),
    sum(wt[x["unit"]] * x["semantic"]["p"] for x in ev["joins"] if x["arm"] == w),
)
auto = [x for x in ev["joins"] if x["arm"] == w]
print(
    "OB violation cases",
    [(r["unit"], r["constraints"]["pred_violated"]) for r in auto if r["constraints"]["pred_violated"]],
)
print(
    "OB excluding legal",
    sum(r["semantic"]["tp_eff"] for r in auto if r["unit"] != "legal"),
    sum(r["edge"]["pred"] for r in auto if r["unit"] != "legal"),
)
for key in ("hierarchy", "metrics", "conditional_mapping", "relations"):
    scored = [x[key] for x in auto if M[w][x["unit"]][key] != ""]
    print(key, len(scored), sum((Counter(r) for r in scored), Counter()))
for arm in (l, w):
    shapes = [x for x in data(a / "metric_shapes.json") if x["arm"] == arm]
    assert {x["unit"] for x in shapes} == set(K)
    print(
        "OB emitter",
        arm,
        {k: sum(x[k] for x in shapes) for k in ["metrics", "quoted", "counts", "avgs", "unquoted_prefix"]},
    )
for run in (ob, bu, d):
    if run != d:
        print(
            run,
            "build total seconds, LLM calls",
            [
                (
                    arm,
                    rd(sum(r["seconds"] for r in lines(run) if r["arm"] == arm)),
                    sum(r["llm_usage"]["calls"] for r in lines(run) if r["arm"] == arm),
                )
                for arm in (l, w)
            ],
        )
    for epoch in [1, 2]:
        er = [r for r in ev["epochs"] if r["arm"] == w and r["run"] == run and r["epoch"] == epoch]
        print(
            run,
            epoch,
            sum((Counter(r["tasks"] or {}) for r in er), Counter()),
            {
                k: sum(x.get(k, 0) for x in er)
                for k in [
                    "calls",
                    "effective_evidence_delta",
                    "resolved_slots",
                    "new_conflicts",
                    "accepted_documents",
                ]
            },
        )
for arm in [l, w]:
    print("Burr omissions", arm, {k: rd(mean(bv(arm, i) - bv("O", i) for i in IDS if i != k)) for k in R})
    print("Real4 deltas vs normalized", arm, {i: rd(bv(arm, i) - bv("C_fmt", i)) for i in R})
    print("Real4 attr changes", [(i, bv(arm, i, "attr_f1")) for i in R])
    print(
        "Burr remaining for .77",
        arm,
        (0.77 * 54 - bmean(arm, U) * 16) / 38,
        "real total gap .42",
        (0.42 - bmean(arm, R)) * 4,
    )
    print("Burr 031", arm, ev["burr"][arm + "unit_031"]["conditions"], ev["burr"][arm + "unit_031"]["object"])
print(
    "OB remaining weighted mean for .32, assuming unchanged existing dev",
    (0.32 * 3 - sum(val(w, i) / {"bi-bench": 83, "fdabench": 10, "kramabench": 6}[vs[i]] for i in K))
    / (75 / 83 + 6 / 10),
)
print(
    "57 diagnostic exact",
    [
        (k, sum(int(v["exact"]) for v in row["tasks"].values()))
        for k, row in data(b / "fee_pipeline.json").items()
    ],
)
wgstatic = set(fee)
print(
    "DAB reachability: static only, transaction only, E-only correction, 98 needed, static 22 requires transaction",
    succ(keys) + len(fee) - succ(fee),
    succ(keys) + len(pipe) - succ(pipe),
    sum(max(valid(i), valid(i, "E")) for i in keys),
    93 - succ(slices["other102"]),
    93 - succ(slices["other102"]) - 22,
)
print(
    "DAB strict matches by axis",
    Counter(("null" if t[i]["sub"] == "mean_credit" else "array", fingerprint(i)) for i in fee),
)
print(
    "DAB diagnostics",
    [
        (i, round(v["rate"], 4) if "rate" in v else v.get("selected"), v.get("state"))
        for i, v in ((v["id"], v) for v in graph["assumptions"])
        if i in ["n131", "n139", "n147"]
    ],
)
view = {x["id"]: x for sect in ["nodes", "params"] for x in graph[sect]}
print("DAB operators", Counter(x["op"] for x in graph["nodes"]))
for x in graph["nodes"]:
    if x["op"] in ("JOIN", "MEMBER_OF", "RATIO"):
        print(
            x["id"],
            x["op"],
            [view.get(i, {}).get("op") for i in x["args"]],
            x.get("empty_collection_policy"),
            x.get("null_policy"),
        )
for i in ("n556", "n557", "n558", "n560", "n561", "n562", "n565", "n566", "n527"):
    x = view[i]
    print(i, x.get("op"), x.get("args"), x.get("name"), x.get("policy"))
print("Phase 1", ev["phase1"]["passed_count"], ev["phase1"]["e1"])
ve = ev["phase1"]["verify"]
print(
    "Paired verification",
    ve["equal"],
    ve["direct"]["programs"],
    ve["direct"]["matched_pairs"],
    ve["shared"]["matched_pairs"],
    ve["direct"]["seconds"] / ve["shared"]["seconds"],
)
import sys

sys.path.insert(0, str(a.parents[1]))
from witnessgraph.runtime.catalog import WitnessGraphLayer

layer = WitnessGraphLayer(graph)
print(
    "Catalog token postings",
    [(key, len(layer._index.get(key, {}))) for key in ["wildcard", "empty", "fraud", "fee", "credit"]],
)


def closure(root):
    seen = set()

    def visit(i):
        if i in seen:
            return
        seen.add(i)
        for j in layer._deps[i]:
            visit(j)

    visit(root)
    return [layer._graph[i] for i in sorted(seen)]


rootrows = []
for r in graph["catalog"]:
    c = closure(r.get("root", r["id"]))
    count = Counter(n.get("op") for n in c)
    rootrows.append(
        dict(
            id=r["id"],
            kind=r["kind"],
            size=len(c),
            joins=count["JOIN"],
            sums=count["SUM"],
            columns=str([v["args"] for v in c if v.get("op") == "COL"]),
            required=str([v.get("name") for v in c if v.get("policy") == "REQUIRED"]),
            has_fee_expr=int(any(v["id"] == "n562" for v in c)),
            has_credit=int(any(v["id"] == "n357" for v in c)),
        )
    )
dump("dab_roots.csv", rootrows)
print(
    "Joined roots",
    len(rootrows),
    Counter(row["joins"] for row in rootrows),
    "credit,fee-containing roots",
    [row["id"] for row in rootrows if row["has_credit"]],
    [row["id"] for row in rootrows if row["has_fee_expr"]],
)
print("Auto vs L0 attr unchanged", sum(bv(w, i, "attr_f1") == bv(l, i, "attr_f1") for i in IDS))
attrs = []
for i in U:
    s = bb[w][i]["score"]
    attrs.append(
        dict(
            unit=bb[w][i]["unit"],
            scenario=i,
            ref=s["gt_counts"]["attributes"],
            pred=s["pred_counts"]["attributes"],
            precision=bv(w, i, "attr_precision"),
            recall=bv(w, i, "attr_recall"),
            f1=bv(w, i, "attr_f1"),
            O_f1=bv("O", i, "attr_f1"),
        )
    )
dump("burr_micro_attrs.csv", attrs)
print(
    "Micro attrs ref,pred,recall=1 (ref>0),overpred",
    sum(x["ref"] for x in attrs),
    sum(x["pred"] for x in attrs),
    sum(x["ref"] > 0 and x["recall"] == 1 for x in attrs),
    sum(x["pred"] > x["ref"] for x in attrs),
)
print(
    "Burr L0 micro diagnostic if matched O attr, ceiling if perfect",
    bmean(l, U) + (bmean("O", U, "attr_f1") - bmean(l, U, "attr_f1")) / 3,
    bmean(l, U) + (1 - bmean(l, U, "attr_f1")) / 3,
)
print(
    "Burr Auto micro diagnostic if matched O attr, ceiling if perfect",
    bmean(w, U) + (bmean("O", U, "attr_f1") - bmean(w, U, "attr_f1")) / 3,
    bmean(w, U) + (1 - bmean(w, U, "attr_f1")) / 3,
)
print(
    "Micro relation 13+",
    bmean(l, P, "rel_f1"),
    bmean(w, P, "rel_f1"),
    bmean("C", P, "rel_f1"),
    "need for .58 on 37",
    (37 * 0.58 - 13 * bmean(l, P, "rel_f1")) / 24,
)
print(
    "OB top 3 share",
    sum(
        x["delta_w_vs_l0"]
        for x in metrics
        if x["metric"] in ["constraints", "grain_lenient", "concept_match"]
    )
    / (meanob(w) - meanob(l)),
)
print("B2", drow("batch2", b2))
for n in ("static41", "transaction57", "complex41"):
    print("DAB split upper bound if perfect alone", n, succ(keys) + len(slices[n]) - succ(slices[n]))
print(
    "Only current non-resolved static incorrect",
    sum(not pred[i]["resolve_chars"] and not valid(i) for i in fee),
)
print("Aggregate technical checks complete")
