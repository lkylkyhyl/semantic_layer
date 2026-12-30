# VC-SLAM 101 · CSV 冷启动

适配 4c0baed 的 v1.4 路径。保留仓库内实际版本字符串和算法。构建进程只向 SourceRegistry 注册一个四位编号 CSV，完整性标为 SAMPLE。按目录清点 101 个文件，不假设编号连续。没有跨库候选、题目、文档、人工映射或本体输入。评分是另一个禁用 TCP 的进程。构建的数据边界由文件白名单实现，Landlock 限制写入和 TCP，不限制进程读取整个文件系统。

## 正式命令（由实验负责人运行）

在下列目录执行。默认两组依次调度，库间最多四个进程，每库一个归纳 worker。L0 对应 l0_full，强制关闭神经和 Decision-2 路径。自动组默认开启这两项，使用仓库 QwenClient 的 auto 本地路由。真实服务可用性和计费需由运行方确认。

```bash
cd /data/workspace/yanmy/wg_bench_1222/code
BASE=/data/workspace/yanmy/witnessgraph_baselines_20261213
PY="$BASE/.venv/bin/python"
export PYTHONPATH="$PWD:$BASE" PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 PYTHONNOUSERSITE=1
export WG_NEURAL=1 WG_DECISION=1
"$PY" -B -m wg_experiments.vc_eval.build --jobs 4 --arms wg_l0_full wg_27b_auto --base-url auto
"$PY" -B -m wg_experiments.vc_eval.score
```

原命令续跑。只补一组可用 `--arms wg_27b_auto`，限定库可加 `--units 0001 0002`。两组都已完成时直接单独运行 score。构建与评分均以非零状态提示不完整。不要同时为同一组启动多个调度器。单组或子集评分写入 subset_score，双组全量写入 score。

- 输出根目录为 `../results/vc`。每个 `<arm>/<id>/` 下有 build.json、status.json、attempts.jsonl、worker.log，失败另有 failures/，各次不可变快照在 runs/。last_build.json 只汇总最近一次调度。每库 seconds 含注册、构建、发布及校验，wall_s 另含进程开销。resumed 记录保留上次构建用量，汇总历史消耗时跳过该行。被系统强杀时用量可能缺失。
- 用客户端 calls、prompt_tokens、completion_tokens、elapsed_s 和独立 neural_usage 记录成本。Decision-2 与客户端统计有重叠，不相加，不折算金额。自动组没有触发请求时不虚构调用。回退、传输错误或神经服务错误均标为失败。保留快照与日志，重新调度时重试。
- 原生构建通过内置 DABCompiler 执行发布门禁，不调用外部题目评测。复用 phase3 的全链校验，核对源码、选项、CSV、清单、快照及原生哈希。L0 一轮，auto 三轮。评分仅投影最后一轮 patch.json。变更上游同名模型权重或依赖版本不能由这些哈希检测，正式运行期间应固定环境。
- `score/report.md` 为共同有效库短报告。summary.json 给出各组全部有效库、配对库、缺失和异常、计数、覆盖率、微平均和按库宏平均。per_unit.json 保留输入摘要、各库对齐和用量。多版本设置混杂时拒绝汇总该组。评分不重建图，不访问服务。

## 指标和局限

1. CSV 首行按 UTF-8 BOM 兼容读取，固定尝试逗号、分号、制表符、竖线，取字段数最多的解析，平局按上述顺序。原始 CSV 表头与物理 FieldRef.raw 严格同名且唯一才计入恢复。全列、可评列、分组列、显式投影列分别计数。
2. 参考采用 csv_json_mappings 的显式别名，严格匹配 originalLabel。折叠相同的 (URI, label, path)，拒绝空名、重复头、多对一别名、忽略项、多路径或多 URI 角色、缺标和 TTL 不一致。嵌套叶子只在直接可见且对应唯一路径时进入。父路径不代替叶子。仅保留有 plasma 类型的节点。先严格解析 Turtle，遇语法错误才对 vcslam 和 plasma 前缀局部名中的括号作 Turtle 转义并计数。按 URI 保留角色，绝不按类型合并。
3. 预测取根 entity 的扫描列和已发布 ENTITY_PROJECTION 的 PROJECT 列。投影列单独分组，剩余列按原行实体分组。这是评测约定，可能过度合并。另报仅显式投影的结果。排除派生列、求解备选和未发布关系。字段对在可评域取无序集合，TP 为交集。缺失预测保留在参考分母。
4. same_uri 严格要求两列映射到同一节点。本批格式校验中 1,488 列有 1,086 列可严格定位，分别对应 1,086 个库内节点，因此该指标没有正例，不能用来论证分组能力。另报 same_implicit_neighbour。隐式节点须有类型且没有映射或原标签。可见字段节点若仅邻接一个隐式节点，才以该节点作共同归属代理，忽略方向。多邻居和无邻居不进入该代理的比较域。此约定不能证明业务所有权。
5. 节点按可评字段集 Jaccard 双向唯一最优且至少 1/2 对齐，平局弃权。对齐不使用边、类型或名称。参考边取 plasma 谓词 URI 端点对，保留方向和自环，合并同向多谓词。主 directed 的参考分母是两端均有字段锚点的有类型边，预测分母是所有已发布 src→dst relationship。端点未对齐不命中。另报仅两端均已对齐的条件结果。无方向角色、关联表和常量不猜方向。不给谓词或类型正确率。
6. 隐式可识别性报告至少有两个唯一邻接字段的隐式节点比例。implicit_projection_overlap 仅用显式投影与这些节点做同一互选，且交集至少两列。它衡量结构支持，无法确认隐式概念的名字、类型或角色。不可见、未对齐、未评分和失败分别报告。覆盖率不表示语义正确。
7. P、R、F1 分母分别为预测数、参考数、两者之和，F1 分子为 2TP。分母为零记 null / NA。微平均先合并计数。宏平均跳过未定义值，并另给仅有正例库的宏 F1。

## 仅合成离线单测

沿用上文的 PY 和 PYTHONPATH。在代码目录运行，临时文件和 pytest 缓存同样限制在 VC 输出目录。

```bash
VC="$(realpath -m ../results/vc)"
mkdir -p "$VC/cache"
HOME="$VC/cache" TMPDIR="$VC/cache" XDG_CACHE_HOME="$VC/cache" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
WG_NEURAL=0 WG_DECISION=0 "$PY" -B -m pytest -q -c /dev/null --basetemp="$VC/tests" \
  -o cache_dir="$VC/pytest_cache" tests/test_vc_eval.py
```

## FinMMDocR 下游建议

建议作为独立下游评测，前提是两组使用同一批文档、相同的文档解析与检索预算、回答模型和提示，唯一变量为是否提供 WG。按文档先构建、冻结后再读问题。分别报告全部 1,200 题的效果与成本、837 文档的覆盖、失败率和分文档宏平均。共享文档的问题相关，配对区间按文档聚类，多文档题可按相连文档分组。若图表或页面布局需要额外提取，记录提取覆盖与失败，保留全量分母。该对照检验端到端收益，不能替代 VC-SLAM 的结构评价。
