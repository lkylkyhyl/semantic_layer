"""Offline scoring. No model clients, registry scan, build, or network."""
from collections import Counter
import json
from pathlib import Path
import sys
import traceback

from .common import CSV, DATA, OUT, build_revision, configure, digest, parser, save, units, verify
from .metrics import compare, project, summarize
from .reference import load_reference


def score_one(arm, unit, sha, rev, gold):
    base = OUT / arm / unit
    status = json.loads((base / "status.json").read_bytes())
    if status["status"] not in ("ok", "resumed"):
        raise ValueError("build status " + status["status"])
    info = json.loads((base / "build.json").read_bytes())
    if info["attempt"] != status["attempt"]:
        raise ValueError("inconsistent attempt")
    patch = verify(base, info, arm, unit, sha, rev)
    pred = project(json.loads(patch.read_bytes()))
    row = compare(pred, gold)
    row.update({k: info[k] for k in ("attempt", "snapshot_id", "sha256", "options",
                                     "seconds", "llm_usage", "neural_usage")})
    return row


def aggregate(rows):
    summary = summarize(list(rows.values()))
    for key in ("llm_usage", "neural_usage"):
        totals = Counter()
        for row in rows.values():
            totals.update({k: v for k, v in row[key].items() if isinstance(v, (int, float))
                           and k not in ("brier_score", "ece_5bin")})
        summary[key] = dict(totals)
    summary["build_seconds_sum"] = sum(row["seconds"] for row in rows.values())
    c = summary["counts"]
    summary["coverage"] = {}
    for top, bottom in (("physical_exact", "csv_columns"), ("scorable_fields", "csv_columns"),
                        ("visible_mappings", "distinct_mappings"), ("scorable_recovered", "scorable_fields"),
                        ("scorable_grouped", "scorable_fields"), ("scorable_projected", "scorable_fields"),
                        ("anchored_nodes", "typed_nodes"), ("gold_edges_both_visible", "reference_pairs"),
                        ("gold_edges_both_aligned", "gold_edges_both_visible"),
                        ("fields_unique_neighbour", "scorable_fields"),
                        ("implicit_two_fields", "implicit_nodes"),
                        ("implicit_projection_hits", "implicit_nodes")):
        summary["coverage"][top + "/" + bottom] = c[top] / c[bottom] if c.get(bottom) else None
    return summary


def render(report):
    def fmt(x):
        return "NA" if x is None else f"{x:.3f}"

    lines = ["# VC-SLAM · CSV 冷启动结构诊断", "",
             f"请求 {len(report['requested'])} 库，参考可读 {report['reference_units']} 库，"
             f"各组共同有效 {len(report['paired_units'])} 库。"
             f"异常记录 {len(report['failures'])} 条，详见 summary.json。", "",
             "下表限共同有效库。字段可读、字段分组、节点类型和谓词含义是不同问题。"
             "本评测仅诊断可见字段及结构，不判定类别或谓词语义。", ""]
    for arm, result in report["arms"].items():
        data = result["paired"]
        c, usage = data["counts"], data["llm_usage"]
        lines.extend([f"## {arm}", "",
                      f"有效 {result['all_valid']['scored']} 库。共同库的构建用时合计 "
                      f"{data['build_seconds_sum']:.2f} 秒，客户端记录 {usage.get('calls', 0)} 次调用，"
                      f"输入和输出 token 分别为 {usage.get('prompt_tokens', 0)} 和 "
                      f"{usage.get('completion_tokens', 0)}。不含重试历史。", ""])
        if not c:
            continue
        lines.extend([f"CSV {c['csv_columns']} 列，原名恢复 {c['physical_exact']} 列，"
                      f"严格可评 {c['scorable_fields']} 列，显式投影覆盖 {c['scorable_projected']} 列。"
                      f"参考有向端点对 {c['reference_pairs']}，两端可见 {c['gold_edges_both_visible']}，"
                      f"两端对齐 {c['gold_edges_both_aligned']}。"
                      f"隐式节点 {c['implicit_nodes']}，有至少两个唯一邻接字段的节点 {c['implicit_two_fields']}。", "",
                      "|指标|命中|预测|参考|微 P|微 R|微 F1|无正例库|",
                      "|---|---:|---:|---:|---:|---:|---:|---:|"])
        for key, metric in data["metrics"].items():
            m = metric["micro"]
            lines.append(f"|{key}|{m['tp']}|{m['predicted']}|{m['reference']}|"
                         f"{fmt(m['precision'])}|{fmt(m['recall'])}|{fmt(m['f1'])}|{metric['no_reference_units']}|")
        lines.append("")
    lines.extend(["同 URI 若无参考正例，只能诊断过度合并。共同隐式邻居是独立的结构代理。"
                  "整行剩余字段归组可能高估关联，另列仅显式投影的结果。"
                  "未对齐的预测边在主指标中不命中。仅两端均对齐的条件结果有选择偏差。"
                  "NA 表示分母为零。", ""])
    return "\n".join(lines)


def main():
    args = parser().parse_args()
    configure()
    import rdflib
    names = units(CSV, args.units)
    revision = build_revision()
    rows, errors, refs = {a: {} for a in args.arms}, {}, {}
    for unit in names:
        try:
            sha = digest((CSV / (unit + ".csv")).read_bytes())
            gold = load_reference(DATA, unit)
            refs[unit] = dict(sha256=sha, counts=gold["counts"], hashes=gold["hashes"],
                              delimiter=gold["delimiter"], anchors={k: sorted(v) for k, v in gold["anchors"].items()})
        except Exception:
            errors["reference/" + unit] = traceback.format_exc()
            continue
        for arm in rows:
            try:
                rows[arm][unit] = score_one(arm, unit, sha, revision, gold)
            except Exception:
                errors[arm + "/" + unit] = traceback.format_exc()
    shared = sorted(set.intersection(*(set(v) for v in rows.values())))
    results = {}
    for arm, by_id in rows.items():
        configs = Counter(json.dumps(r["options"], sort_keys=True) for r in by_id.values())
        if len(configs) > 1:
            errors[arm] = "mixed build settings, rerun this arm with consistent options"
            continue
        results[arm] = dict(all_valid=aggregate(by_id), paired=aggregate({k: by_id[k] for k in shared}),
                            missing=sorted(set(names) - set(by_id)))
    reference_counts = Counter()
    for ref in refs.values():
        reference_counts.update(ref["counts"])
    report = dict(requested=names, paired_units=shared, arms=results, failures=errors,
                  reference_counts=dict(reference_counts), reference_units=len(refs),
                  revision=revision, rdflib=rdflib.__version__,
                  scorer={p.name: digest(p.read_bytes()) for p in Path(__file__).parent.glob("*.py")})
    dest = OUT / ("subset_score" if args.units or len(rows) < 2 else "score")
    save(dest / "per_unit.json", dict(references=refs, runs=rows))
    save(dest / "summary.json", report)
    (dest / "report.md").write_text(render(report), encoding="utf-8")
    print(dest / "summary.json", len(shared), "common units,", len(errors), "failures")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
