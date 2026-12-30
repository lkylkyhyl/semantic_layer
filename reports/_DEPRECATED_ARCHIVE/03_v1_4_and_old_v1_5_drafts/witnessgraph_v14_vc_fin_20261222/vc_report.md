已完成 VC-SLAM 101 适配，基于 `4c0baed`，仅新增 `wg_experiments/vc_eval/` 和 `tests/test_vc_eval.py`，未修改算法、未启动正式评测或在线推理、未推送。

**验证结果**：9 项单测通过，另用四个合成库验证了四并发构建及全部断点续跑。27B 路径使用模拟客户端验证，真实服务尚未验证。

### 正式启动命令

```bash
cd /data/workspace/yanmy/wg_bench_1222/code
BASE=/data/workspace/yanmy/witnessgraph_baselines_20261213
PY="$BASE/.venv/bin/python"
export PYTHONPATH="$PWD:$BASE"
export PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 PYTHONNOUSERSITE=1
export WG_NEURAL=1 WG_DECISION=1

"$PY" -B -m wg_experiments.vc_eval.build \
  --jobs 4 --arms wg_l0_full wg_27b_auto --base-url auto
```

如果 L0 已经启动，只补自动组即可。

```bash
"$PY" -B -m wg_experiments.vc_eval.build \
  --jobs 4 --arms wg_27b_auto --base-url auto
```

构建完成后独立离线评分。

```bash
"$PY" -B -m wg_experiments.vc_eval.score
```

原命令支持断点续跑。L0 强制关闭神经服务，自动组启用 v1.4 神经与 Decision-2 路径。

### 输出与指标

全部输出位于 `../results/vc/`，包括逐库快照、调用成本、时间、失败日志及以下报告。

- `score/report.md` — 简短配对报告
- `score/summary.json` — 汇总、覆盖率、不可评分和失败统计
- `score/per_unit.json` — 逐库指标与对齐记录

**重要局限**：离线格式检查确认，1,488 个 CSV 字段中有 1,086 个能严格对齐，且对应 1,086 个不同节点。直接同 URI 共归属没有正例。因此另外提供唯一共同隐式邻居的字段对 P/R/F1，并明确标记为结构代理。字段覆盖不代表语义正确，端点及有向边评分也不判断谓词语义。

详细定义见 [README.md](wg_experiments/vc_eval/README.md)。

### FinMMDocR 判断

**建议加入全量 1,200 题、837 文档作为独立下游评测。** 它可以补充 VC-SLAM 结构指标无法回答的端到端收益问题。

建议采用相同解析、检索预算和回答模型的 `no_graph` 与 `wg_27b_auto` 配对对照，按文档冻结构建后再读取问题，同时报告全量准确率、文档覆盖率、失败率、成本，以及按文档聚类的配对置信区间。