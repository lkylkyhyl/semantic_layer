# WitnessGraph RC2 后续工程与 MCP 评测 / Post-RC2 engineering and MCP evaluation

2026-12-30 · Asia/Shanghai · `feat/v16-post-rc2` · `v1.6-mcp` · `588f35e`

**保留现有默认路径，MCP 通过 `--mcp` 按需启用。** T2 的物理字段预览通过了优化门槛。两轮 SQL 卡片实验各比基线少答对 1 题，已撤回。MCP 在 T2 上超过 RC2 预测组和当轮对照，仍落后优化后的静态预览。BIRD 追平对照，BEAVER 落后 2 题。DABstep 从 48.0% 降到 34.5%，净损失全部来自困难题。

**Keep MCP opt-in.** The strongest retained change is the T2 preview. It improved the full score by 4.841 percentage points over RC2 and cut solver tokens by 15.2%. MCP delivered three more T2 answers, passed six fewer and used 26.5% more tokens. BIRD tied its control. BEAVER lost two answers. All 27 net losses on DABstep came from hard questions. For DABstep, make catalog IDs easier to reuse before considering a switch. For SQL, prioritize coverage of the joins that queries actually need.

| 基准 / Suite | Same-run control | Reference WG | Reference result | MCP result | Δ pp | Δ tokens | Δ time |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| DABstep-200 | — | RC2 compact | 96/200 (48.00%) | 69/200 (34.50%) | -13.500 | -0.7% | -11.6% |
| BIRD-102 | 66/102 (64.71%) | Static card | 65/102 (63.73%) | 66/102 (64.71%) | +0.980 | +37.0% | +19.6% |
| BEAVER-92 | 14/92 (15.22%) | Static card | 14/92 (15.22%) | 12/92 (13.04%) | -2.174 | +3.1% | -1.4% |
| OB T2-311 | 0.593543 | Preview | 0.630520 | 0.607602 | -2.292 | +26.5% | +31.6% |
| OB T2-149 | 0.624161 | Preview | 0.697987 | 0.651007 | -4.698 | +33.9% | +40.5% |

表中变化均相对同题的非 MCP 参照组，得分差用百分点，时间为答题累计耗时的相对变化。DABstep 用 RC2 已封存的紧凑视图作参照。SQL 的同轮对照为 `no_graph`，T2 为 `none`。T2 汇报官方逐题得分均值，含部分分。各严格子集已包含在全量中。

All deltas above compare MCP with the prior WG result on the same IDs. The control column shows fresh `no_graph` or `none` results for the MCP round. DABstep uses the archived RC2 compact arm. SQL uses multiset execution accuracy. T2 uses mean official scores with partial credit. Subsets overlap their parent sets. No scores are pooled across benchmarks.

[机器可读对照 / Machine-readable results](benchmark_comparison.json) · [逐次运行记录 / Run records](invocations.json)

## 1. 版本和对照 / Releases and comparisons

| 版本 / Release | Git | 用途 / Role |
| --- | --- | --- |
| `v1.6-rc1` | `9b3f75b` | 历史参照 / archived comparison |
| `v1.6-rc2` | `70843b5` | 官方验收、冻结的 T1 与 DAB 语义契约 / acceptance and fixed inputs |
| T2 preview | `d888a11` | 唯一保留的预览优化 / selected preview |
| `v1.6-post-fanout` | `f6265ea` | 已审计的静态卡片基线 / selected static SQL runner |
| `v1.6-mcp` | `588f35e` | 只读服务、客户端、三个评测入口 / server, client and benchmark modes |

The [release audit](verification/releases.json) checks the commit chain, all 17 files in the MCP commit, six full test logs and earlier checksum manifests. All 2,244 tests passed [before the commit](verification/pytest_mcp_full.log) and [again on the tagged code](verification/pytest_final_tag.log). Evaluation artifacts and supervisor files remain outside Git.

采用 Qwen3.8-27B FP8、L0 + Auto，所有新增推理通过 `http://127.0.0.1:18188/v1`。严格配对配置为 `WG_M2=1`、`m2_profile_v3.json`、策略 `m2`、预算比 0.5、种子 42、`mixed=0`、`neural=0`、`decision=0`、瞬时错误重试 1。各轮串行启动，按题统计用量。对照组没有新增语义工具。

The [invocation audit](invocations.json) verifies all 12 scored launches, source hashes, M2 settings, workers, timestamps and serial execution. For downstream solving, temperature was zero, thinking was disabled, and the cap was 2,048 generated tokens per call. DABstep used ten regular turns plus one final answer opportunity. SQL and T2 used eight plus one. MCP requests use the same turn budget and require no second model. Distinct runs may still produce different answers, including in the unchanged control arms.

| MCP batch | Workers | Start CST | End CST | Elapsed min |
| --- | ---: | ---: | ---: | ---: |
| [DABstep](dab_open200/run.log) | 4 | 2026-12-30 08:51:31 | 2026-12-30 09:38:48 | 47.28 |
| [BIRD](bird_fanout/run.log) | 6 | 2026-12-30 09:38:54 | 2026-12-30 09:46:28 | 7.57 |
| [BEAVER](beaver_dw_real/run.log) | 6 | 2026-12-30 09:46:35 | 2026-12-30 10:19:42 | 33.12 |
| [OB T2](ob_t2_311/run.log) | 6 | 2026-12-30 10:19:50 | 2026-12-30 12:14:06 | 114.27 |

[RC2 验收 / Acceptance](../v16_rc2_acceptance/FINAL_V16_RC2_27B_REPORT.md) · [T2 取舍 / Preview](../v16_post_rc2/ob_t2_opt/iter1/DECISION.md) · [SQL 取舍 / Fanout](../v16_post_rc2/fanout_opt/DECISION.md) · [MCP 使用说明 / Guide](../../../witnessgraph/mcp/README.md)

## 2. RC2 验收与选择 / Acceptance and release choices

| Split | Metric | v1.5 | RC1 | RC2 | RC2 matched objective |
| --- | --- | ---: | ---: | ---: | ---: |
| OB-99 | objective / constraints | 0.341351 / 0.282401 | 0.358702 / 0.245496 | 0.362405 / 0.278757 | — |
| RelBench-10 | objective | 0.463400 | 0.497500 | 0.491100 | 0.497400 |
| OB-109 | objective / micro | 0.371863 / 0.414092 | 0.393402 / 0.424440 | 0.394579 / 0.427138 | 0.396154 |
| OB-91 | objective / micro | 0.460396 / 0.439341 | 0.474407 / 0.444571 | 0.474031 / 0.447330 | 0.476131 |
| Burr-58 | mapping / name | 0.766766 / 0.586971 | 0.763481 / 0.602128 | 0.773291 / 0.603893 | — |
| Burr-38 | mapping / name | 0.783361 / 0.639729 | 0.770142 / 0.637034 | 0.785116 / 0.639729 | — |
| Real-4 | mapping / name | 0.483275 / 0.161575 | 0.510475 / 0.161675 | 0.510475 / 0.161675 | — |
| DAB-200 | official | 86/200 | 81/200 | 96/200 | — |
| DAB-120 | official | 53/120 | 49/120 | 61/120 | — |
| T2-311 | pred / gain pp | 0.608878 / +6.274 | 0.620579 / +1.346 | 0.582113 / -1.623 | — |
| T2-149 | pred / gain pp | 0.630872 / +7.383 | 0.684564 / +2.013 | 0.617450 / -3.356 | — |

五阶段均完成，核验 168 个构建和 933 份 T2 作业。OB Objective 在数据集内求平均，再对有数据的组等权。OB-91 和 Burr-38 排除了开发集。Real-4 属于开发集。OB 合并文件把约束列读成空值，验收报告另从官方 CSV 重算并保留原文件。

The official [RelBench repair](../v16_rc2_acceptance/relbench_v2_fix.log) finished at 01:53:18 CST, ahead of the 02:53:38 run. All 73 files and ten live manifests matched RC2. Eight manifests matched both historical versions. The two different lakes were rel-arxiv and rel-ratebeer. A separate [two-lake replay](../v16_post_rc2/relbench_parity/paired_results.json) reproduces their historical inputs exactly and reuses the other eight matching RC2 units. The matched column reports Objective only. All other RC2 entries use the official files. The full report includes token and latency comparisons for each split.

官方输入下 OB-91 比 RC1 低 0.000376。改用完全相同的十库输入后，比 RC1 高 0.001724。两种口径分列保留。DABstep 相对 RC1 多答对 15 题，输入词元减少 14.4%。

### 2.1 T2 预览 / Static T2 preview

RC2 的全量和非开发集预测组都落后当轮无本体组。开发集检查发现，5,659 行字段中有 4,376 行仅重复标识符。原预览只有 8/162 题显示列名。新预览合并重复标签，优先显示物理列名和已声明的无表头列位置，开发集 162/162 题都能看到实际列名。预测与金标准视图共用 3,800 字符预算。

One iteration passed the operational gate. Full pred rose from 0.582113 to 0.630520, above 0.625, with a +2.579 pp margin over none. Strict pred reached 0.697987, +4.027 pp. The solver used 15.2% fewer tokens than RC2 pred. Dropping any single lake leaves the full improvement over RC2 between +4.225 and +6.018 pp. The official paired permutation p for pred vs none was 0.3118. The paired result is uncertain. The decision followed the two thresholds set for this experiment.

### 2.2 SQL 两轮优化 / Two SQL trials

审计移除了相互遮蔽的构建和卡片函数，并修复扁平用量字段的计数。12 个库经现行 M2 构建。BIRD 有 11 库、75 表，含一张采样表。BEAVER 有 97 表、1,530 列，没有声明外键。原始 BEAVER 卡片 92/92 都用尽 6,200 字符，丢失末段提示。实测验证覆盖全部 [384 条物理连接](../v16_post_rc2/fanout_opt/physical_join_replay.json)。216 条需要显式声明普通 SQL 等值、全匹配、保留重复行等参数。

Trial 1 kept complete keys and highlighted join paths and repeated measures. One BIRD correlated scan took 2,300.189 solver seconds and hit the independent scorer's 60 s limit. The result stayed in the denominator. Trial 2 used distinct-key membership guidance, row multiplicities and qualified overlap hints. The [selection rule](../v16_post_rc2/fanout_opt/selection.json) required more than 79 correct WG answers on the 194 shared IDs. Each candidate got 78. Both changes were withdrawn. The second reduced solver tokens by 21.4% on BIRD and 14.1% on BEAVER, gained one BEAVER answer and lost two on BIRD. The control also moved from 77 to 76 to 80 correct. In the MCP round the two SQL suites totaled 78/194 for WG and 80/194 for the control.

两轮都未超过预先采用的 79 题基线。保留 `f6265ea` 的运行器和原静态卡片，进入 MCP。每轮都重跑对照组。六批共 1,164 条 SQL 预测按原评分器复核。

## 3. MCP 实现与验证边界 / MCP implementation and evidence

MCP 臂的每个问题单独启动一个只读 stdio 进程。客户端完成 `initialize`、`notifications/initialized` 和 `tools/list`，把发现的函数签名交给模型。只有模型选中的请求才通过 `tools/call` 执行。输出同时提供结构化 JSON 和文本。服务读取已编译契约，不执行模型代码，也不打开契约指向的数据文件。计算留在各基准原有的 SQL 或 Python 工具中。

The server uses the Python standard library and Pydantic. It supports JSON-RPC 2.0 over UTF-8 stdio, `ping`, resource listing and reading, plus the four tools below. Each process exposes only `witnessgraph://catalog/overview` and `witnessgraph://catalog/index` as resources. The evaluation client uses the [2025-11-25 lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle). The server also supports [2026-07-28 discovery](https://modelcontextprotocol.io/specification/2026-07-28/server/discover) with [per-request metadata](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning). The [protocol check](verification/installed_protocol_audit.log) validated 25 replies against the two schemas.

| Tool | 主要用途 | Result and scope |
| --- | --- | --- |
| `wg_catalog_overview` | 搜索指标、表、列、键和连接 | Names, catalog IDs, topology and paged schemas |
| `wg_resolve_semantics` | 按词或 ID 查公式、约束、码表 | Per-item compact state, binding, dependencies and next action |
| `wg_inspect_joins` | 查询多跳连接、重复侧和预聚合键 | Equijoins, cardinality, coverage scope and explicit policy requirements |
| `wg_check_query_plan` | 核对结构化计划 | Key completeness, connectedness, aggregation risks and literal domains |

`EXECUTABLE` 表示可按给定假设使用，`NEEDS_PARAMS` 要求明确参数，`NEEDS_CHECK` 要求在数据上复核，`AMBIGUOUS` 要求消歧，`BLOCKED` 表示当前无法交付。检查结果只覆盖契约内已知的键和规则，仍需验证空值、未匹配行、样本范围和业务口径。

- DABstep uses the original [147-entry compact catalog](verification/installed_protocol_audit.log) from a byte-checked private copy. SQL uses the same 12 releases as Phase 2, with packaged source names translated back to database identifiers. All [172 tables and 384 join roots](verification/installed_mcp_fanout_verify.log) were inspected. Conditional join roots remain conditional in the release.
- T2 的 MCP 只接收预测臂面向智能体的三个 YAML 文件，已去除私有注释。`published_model` 表示发布模型可见的信息，度量与剩余条件需要在数据上验证。对全部 [99 个视图的核验](verification/verified_agent_views.json) 覆盖 1,011 张表、10,177 个字段、988 条等值连接、668 个推断指标、76 个条件映射和 7 个其他连接谓词。一个 299 列映射在整表请求时超过紧凑预算，返回 `BLOCKED`。分页完整取回各列，单字段解析也全部通过。
- Across the 12 SQL contracts and 99 published T1 views, the [plan check](verification/plan_crosscheck.json) exercised 32,520 aggregate cases in both join directions, 400 omitted-key cases and 1,190 literal-domain cases. Aggregate tests exclude self-joins because a table name alone does not distinguish its two roles. Static evidence on T2 covers the published model. The solver still has to check the underlying lake.
- 独立进程的 [428 次工具复放](verification/installed_mcp_stability.log) 覆盖 107 个下游契约。另有 [94 个湖的隔离交付检查](verification/installed_t2_offline_bridge.log)。这些本地验证不进入模型计分或工具调用量。
- Offline control checks matched [800 DAB paths](verification/installed_check_dab_static.log), [388 SQL controls](verification/installed_fanout_control.log), [388 static SQL traces](verification/installed_fanout_static.log), [933 non-MCP T2 prompts](verification/installed_arms.log) and [311 RC2 none prompts](verification/installed_none.log). These compare inputs and deterministic fixtures. Model outputs can vary.

## 4. DABstep-200

**DABstep 建议显式选用 RC2 的 `--view readable_compact`。** 切换到 MCP 后，正确数由 96 题降至 69 题，简单题净变化为零，困难题净少 27 题。非开发集从 61/120 降至 40/120。输入仅多 698 个词元，输出减少 31.2%，总词元减少 0.7%。平均答题时间从 63.19 秒降到 55.84 秒。进入末轮的任务从 116 增至 128。

**Use RC2 compact explicitly for DABstep.** The non-MCP CLI still defaults to `readable_indexed`. Supplying `--view readable_compact` reproduces the reference configuration. The prior solver received at least one requested item on 181 tasks. MCP attempted a resolution on 197 tasks and received a requested item on 164. Of 986 requested roots, 518 were unresolved. These were 447 blocked terms and 71 ambiguous terms, all supplied through `mentions`. All 77 references that reused a catalog ID previously shown on the same task resolved. Only 25 tasks reused a shown ID. No root was dropped for size.

[离线诊断](dab_resolution_diagnostic.json) 把未命中的 89 个不同名称逐个送入目录搜索，72 个返回多个候选，16 个没有候选，仅 1 个有单一候选。候选是否正确还需另行核验。建议后续明确区分自由文本搜索和按 ID 解析，并让模型对多个候选消歧。39 个失分题中有 31 题至少拿到过一个请求条目，解析缺失只能解释部分现象。

The [diagnostic](dab_resolution_diagnostic.json) also shows a change in computation strategy on the 39 losses. SQL calls rose from 95 to 272, Python calls fell from 181 to 116, and the forced answer was used on 32 instead of 26. Both arms had tool issues on 15 of those tasks. These are descriptive associations. No score or model input was replaced during the offline search probe.

| DABstep | RC2 | MCP | Δ pp | W / T / L | Sign p | Δ tokens | Δ time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| All | 96/200 (48.00%) | 69/200 (34.50%) | -13.500 | 12 / 149 / 39 | 0.0002 | -0.7% | -11.6% |
| Non-dev | 61/120 (50.83%) | 40/120 (33.33%) | -17.500 | 9 / 81 / 30 | 0.0011 | -1.8% | -11.1% |
| Dev | 35/80 (43.75%) | 29/80 (36.25%) | -7.500 | 3 / 68 / 9 | 0.1460 | +1.2% | -12.6% |
| Easy | 28/34 (82.35%) | 28/34 (82.35%) | +0.000 | 1 / 32 / 1 | 1.0000 | +31.5% | +41.5% |
| Hard | 68/166 (40.96%) | 41/166 (24.70%) | -16.265 | 11 / 117 / 38 | 0.0001 | -2.5% | -14.5% |

| DABstep | Resolves | Mean bytes | P95 bytes | No resolve | Dropped | Trunc. | Tool issue tasks | Tool errors | Run failures |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| RC2 | 195 | 6,044 | 8,010 | 19 | 0 | 0 | 62 | 84 | 0 |
| MCP | 352 | 2,027 | 5,390 | 3 | 0 | 0 | 58 | 91 | 0 |

每题沿用相同问题、格式要求、数据库文件、求解上限和 RC2 发布契约。两轮共 400 份预测均用原评分函数重算。`scorer_revision` 包括整个运行器文件，添加 `--mcp` 后其摘要变化。官方评分依赖、读取问题和评分函数本身一致。开发集 80 题，严格非开发集 120 题。难度和开发划分相互交叉。

Both arms bind to the same two public batches, DuckDB digest and snapshot. The compact reference comes from the sealed RC2 run, so the comparison includes inference and runtime variation. Resolve sizes measure the returned UTF-8 text. A tool issue can involve ordinary SQL or Python as well as semantic lookup. A forced answer can still be correct. Only the official answer score is used above.

[RC2 summary](../v16_rc2_acceptance/dab_open200/summary.json) · [MCP summary](dab_open200/summary.json) · [Grading and hashes](dab_open200/metrics.json) · [Matched details](contrasts_dab_open200.json) · [Call replay](dab_open200/stdio_replay.json)

## 5. BIRD-fanout 与 BEAVER / SQL results

**BIRD 持平，BEAVER 少 2 题。** BIRD 的 66/102 与同期对照相同，两者都较第一轮多答对 1 题。相比入选静态卡片，MCP 的答题词元增加 37.0%，累计时间增加 19.6%。与同期对照相比，词元增加 105.2%。11 个库中有 2 个库的净得分高于同期对照，1 个更低，其余 8 个持平。

**Keep the audited static SQL path as the default graph mode.** On BEAVER the new control reached 14/92 and MCP reached 12/92. The earlier static WG arm was 14/92 with a 12/92 control. Only six questions differed in outcome between MCP and its own control. Tokens rose 14.5% against that control and 3.1% against the selected static card. The final model call was used on 76 MCP tasks and 69 control tasks.

BEAVER 生成 SQL 的 116 组可解析等值连接中，15 组包含已发布的完整键，11 组与本题工具明确返回的连接键匹配。51 次连接查询中，20 次有路径，46 次至少有一段未获证实，两类可重叠。全部 20 次有路径的响应都涉及条件参数，8 次含多跳连接。后续应优先检查业务连接的证据覆盖，并保留缺失路径的明确提示。

The graph covers a minority of the explicit BEAVER equality groups. This limits how often it can check or correct a candidate key. BIRD had broader coverage, with 65 of 85 groups present in the graph, though only 20 appeared in the MCP evidence returned on those questions. Neither SQL suite showed an accuracy benefit over its current control.

| Suite | Run | Control | WG | Δ correct | Δ pp | W / T / L | Perm. p | Sign p |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BIRD | v1.6 baseline | 65/102 (63.73%) | 65/102 (63.73%) | +0 | +0.00 | 9 / 84 / 9 | 1.0000 | 1.0000 |
| BIRD | Iteration 1 | 66/102 (64.71%) | 65/102 (63.73%) | -1 | -0.98 | 7 / 87 / 8 | 1.0000 | 1.0000 |
| BIRD | Iteration 2 | 67/102 (65.69%) | 63/102 (61.76%) | -4 | -3.92 | 5 / 88 / 9 | 0.4225 | 0.4240 |
| BIRD | MCP | 66/102 (64.71%) | 66/102 (64.71%) | +0 | +0.00 | 6 / 90 / 6 | 1.0000 | 1.0000 |
| BEAVER | v1.6 baseline | 12/92 (13.04%) | 14/92 (15.22%) | +2 | +2.17 | 5 / 84 / 3 | 0.7234 | 0.7266 |
| BEAVER | Iteration 1 | 10/92 (10.87%) | 13/92 (14.13%) | +3 | +3.26 | 6 / 83 / 3 | 0.5225 | 0.5078 |
| BEAVER | Iteration 2 | 13/92 (14.13%) | 15/92 (16.30%) | +2 | +2.17 | 6 / 82 / 4 | 0.7605 | 0.7539 |
| BEAVER | MCP | 14/92 (15.22%) | 12/92 (13.04%) | -2 | -2.17 | 2 / 86 / 4 | 0.6887 | 0.6875 |

每一行都以该轮 `no_graph` 为对照。W / T / L 逐题比较图谱组与对照。主指标按官方多重集执行结果评分，保留重复行。每个 SQL 批次内先运行对照，再运行图谱组。四轮对照的得分变化可用于判断跨轮波动。

The same 102 and 92 IDs and the same 12 contract hashes are present in all rounds. Each SQL run used six workers and the original query and submission tools. The MCP arm received discovered functions in place of the semantic card. The following deltas use the audited static baseline. Advantage is WG minus control, in correct answers.

| Suite | Run | Control Δ | WG Δ | WG W / T / L | Δ advantage | WG tokens | WG time |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BIRD | Iteration 1 | +1 | +0 | 4 / 94 / 4 | -1 | -24.9% | +176.8% |
| BIRD | Iteration 2 | +2 | -2 | 3 / 94 / 5 | -4 | -21.4% | -0.8% |
| BIRD | MCP | +1 | +1 | 8 / 87 / 7 | +0 | +37.0% | +19.6% |
| BEAVER | Iteration 1 | -2 | -1 | 3 / 85 / 4 | +1 | -8.1% | -9.9% |
| BEAVER | Iteration 2 | +1 | +1 | 3 / 87 / 2 | +0 | -14.1% | -12.3% |
| BEAVER | MCP | +2 | -2 | 2 / 86 / 4 | -4 | +3.1% | -1.4% |

| Suite | Arm | Multiset-EX | Set-EX | Trap matches | SELECT 1 | Slowest s |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| BIRD | Static | 65 | 65 | 6/66 | 0 | 52.62 |
| BIRD | Control | 66 | 66 | 4/66 | 0 | 38.83 |
| BIRD | MCP | 66 | 66 | 6/66 | 0 | 41.77 |
| BEAVER | Static | 14 | 14 | — | 0 | 126.14 |
| BEAVER | Control | 14 | 14 | — | 0 | 93.48 |
| BEAVER | MCP | 12 | 12 | — | 0 | 112.62 |

Set-EX ignores duplicate counts. Trap matches use only questions with a defined trap result. SELECT 1 counts exact fallback-shaped submissions. The maximum is the slowest solver task in each arm. The [BIRD](plan_bird_fanout.json) and [BEAVER](plan_beaver_dw_real.json) plan checks summarize the generated SQL.

### 生成的连接与可见证据 / Submitted joins and visible keys

| Suite | Arm | N | Unparsed | Equalities | Listed keys | Shown matches | Tasks shown keys | Tasks matching |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BIRD | Control | 102 | 0 | 86 | 64 | — | — | — |
| BIRD | Static | 102 | 0 | 85 | 68 | — | — | — |
| BIRD | MCP | 102 | 0 | 85 | 65 | 20 | 26 | 20 |
| BEAVER | Control | 92 | 0 | 119 | 17 | — | — | — |
| BEAVER | Static | 92 | 0 | 107 | 16 | — | — | — |
| BEAVER | MCP | 92 | 0 | 116 | 15 | 11 | 20 | 9 |

同一查询块中两个表别名之间的显式等值比较按表对成组。Listed keys 表示包含完整发布键，Shown matches 表示该键还出现在本题的 MCP 返回中。同一题可涉及多组连接。此分析不推断子查询血缘，不覆盖未限定的列或 USING。

[The BIRD audit](join_visibility_bird_fanout.json) and [the BEAVER audit](join_visibility_beaver_dw_real.json) compare qualified column equalities in submitted SQL against the contract and the exact join roots returned to the model. A match cannot establish that the solver relied on the tool, and an unlisted key can still be a valid business join.

### BIRD 逐库 / BIRD by database

| BIRD DB | N | Static | Control | MCP | vs control W/T/L | vs static W/T/L |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| california_schools | 2 | 1 | 0 | 0 | 0 / 2 / 0 | 0 / 1 / 1 |
| card_games | 8 | 4 | 5 | 6 | 1 / 7 / 0 | 2 / 6 / 0 |
| codebase_community | 14 | 11 | 11 | 11 | 0 / 14 / 0 | 0 / 14 / 0 |
| debit_card_specializing | 5 | 2 | 3 | 3 | 0 / 5 / 0 | 1 / 4 / 0 |
| european_football_2 | 6 | 1 | 3 | 3 | 0 / 6 / 0 | 2 / 4 / 0 |
| financial | 4 | 3 | 3 | 3 | 0 / 4 / 0 | 0 / 4 / 0 |
| formula_1 | 8 | 4 | 7 | 5 | 0 / 6 / 2 | 2 / 5 / 1 |
| student_club | 10 | 8 | 8 | 8 | 0 / 10 / 0 | 0 / 10 / 0 |
| superhero | 3 | 2 | 1 | 2 | 1 / 2 / 0 | 0 / 3 / 0 |
| thrombosis_prediction | 32 | 26 | 22 | 22 | 2 / 28 / 2 | 0 / 28 / 4 |
| toxicology | 10 | 3 | 3 | 3 | 2 / 6 / 2 | 1 / 8 / 1 |

[BIRD summary](bird_fanout/summary.json) · [BIRD score replay](bird_fanout/audit.json) · [BIRD contrasts](contrasts_bird_fanout.json) · [BEAVER summary](beaver_dw_real/summary.json) · [BEAVER score replay](beaver_dw_real/audit.json) · [BEAVER contrasts](contrasts_beaver_dw_real.json)

## 6. OntologyBench T2

**T2 保留静态预览。** MCP 比 RC2 预测组高 2.549 个百分点，比这一轮的 `none` 高 1.406 个百分点，低于入选预览 2.292 个百分点。相对预览，多交付 3 题，少通过 6 题，求解词元增加 26.5%。严格非开发集多交付 5 题，少通过 7 题，得分低 4.698 个百分点。两轮的无本体对照也有变化，严格集上的相对优势缩小了 1.342 个百分点。

**Keep the selected preview for T2.** The clearest contrast with the preview was on FDABench, where MCP won 5 questions and lost 16. KramaBench moved the other way with 12 wins and 6 losses. Compared with its own control, MCP had a positive mean difference in all three datasets. The largest observed advantage over none was on the strict split, +2.685 pp. The full paired comparison remains uncertain.

| T2 | Version | None | Pred | Gold | Pred − none pp | W / T / L | Pred A/P | Pred tokens |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 311 all | RC2 | 0.598343 | 0.582113 | 0.723639 | -1.623 | 33 / 239 / 39 | 263 / 179 | 10,557,109 |
| 311 all | Preview | 0.604729 | 0.630520 | 0.719223 | +2.579 | 37 / 245 / 29 | 267 / 194 | 8,947,675 |
| 311 all | MCP | 0.593543 | 0.607602 | 0.698901 | +1.406 | 28 / 259 / 24 | 270 / 188 | 11,318,693 |
| 149 strict | RC2 | 0.651007 | 0.617450 | 0.704698 | -3.356 | 14 / 116 / 19 | 136 / 92 | 4,376,778 |
| 149 strict | Preview | 0.657718 | 0.697987 | 0.724832 | +4.027 | 17 / 121 / 11 | 137 / 104 | 3,804,842 |
| 149 strict | MCP | 0.624161 | 0.651007 | 0.691275 | +2.685 | 16 / 121 / 12 | 142 / 97 | 5,094,654 |
| 162 dev | RC2 | 0.549906 | 0.549612 | 0.741059 | -0.029 | 19 / 123 / 20 | 127 / 87 | 6,180,331 |
| 162 dev | Preview | 0.555991 | 0.568468 | 0.714063 | +1.248 | 20 / 124 / 18 | 130 / 90 | 5,142,833 |
| 162 dev | MCP | 0.565381 | 0.567681 | 0.705915 | +0.230 | 12 / 138 / 12 | 128 / 91 | 6,224,039 |

三个版本的 311 个问题和本体摘要逐一匹配。每轮均有 933 份独立检查点。严格集排除来自 17 个开发湖的 162 道问题，剩余 77 个湖的 149 题。A/P 为已交付 / 通过数。官方分数包含部分分，未交付结果仍计入分母。MCP 仅用于预测本体，保留相同的 Python 隔离、作答预算和交付检查。

The MCP run used the selected static renderer for gold. All 311 gold prompt digests match the preview run. All 311 none prompts match RC2. The official full-set paired permutation p for pred vs none was 0.5460 at RC2, 0.3118 with the preview and 0.5701 in the MCP run. Regrading all 2,799 submissions independently reproduced all three sets of scores, summaries and paired reports byte for byte.

| T2 | MCP vs | Pred Δ pp | Pred W / T / L | None Δ pp | Δ advantage pp | Sign p | Δ tokens | Δ time |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 311 all | RC2 | +2.549 | 39 / 243 / 29 | -0.480 | +3.029 | 0.2750 | +7.2% | +26.3% |
| 311 all | Preview | -2.292 | 28 / 248 / 35 | -1.119 | -1.173 | 0.4500 | +26.5% | +31.6% |
| 149 strict | RC2 | +3.356 | 17 / 120 / 12 | -2.685 | +6.040 | 0.4583 | +16.4% | +37.1% |
| 149 strict | Preview | -4.698 | 12 / 118 / 19 | -3.356 | -1.342 | 0.2810 | +33.9% | +40.5% |
| 162 dev | RC2 | +1.807 | 22 / 123 / 17 | +1.548 | +0.259 | 0.5224 | +0.7% | +17.5% |
| 162 dev | Preview | -0.079 | 16 / 130 / 16 | +0.939 | -1.018 | 1.0000 | +21.0% | +24.1% |

这里的预测组胜平负按题与已封存的预测组配对。对照差值来自相同两轮。相对优势变化等于预测组变化减去对照组变化。列出的双侧符号检验只使用逐题差值的方向。

| T2 dataset | N | RC2 pred | Preview | None | MCP | Gold | MCP − none pp | vs preview W/T/L |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| bi-bench | 94 | 0.595745 | 0.680851 | 0.638298 | 0.659574 | 0.712766 | +2.128 | 11 / 70 / 13 |
| fdabench | 118 | 0.686441 | 0.754237 | 0.644068 | 0.661017 | 0.728814 | +1.695 | 5 / 97 / 16 |
| kramabench | 99 | 0.444819 | 0.435271 | 0.490826 | 0.494589 | 0.650083 | +0.376 | 12 / 81 / 6 |

| T2 | Arm | Answered | Passed | Exhausted | Tool failure | Invalid delivery |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 311 all | Static pred | 267 | 194 | 32 | 9 | 3 |
| 311 all | None | 255 | 183 | 35 | 19 | 2 |
| 311 all | MCP pred | 270 | 188 | 31 | 9 | 1 |
| 311 all | Gold | 280 | 217 | 21 | 9 | 1 |
| 149 strict | Static pred | 137 | 104 | 7 | 2 | 3 |
| 149 strict | None | 129 | 93 | 13 | 6 | 1 |
| 149 strict | MCP pred | 142 | 97 | 5 | 2 | 0 |
| 149 strict | Gold | 141 | 103 | 5 | 3 | 0 |

[Official report](ob_t2_311/official_paired_report.txt) · [Split metrics](ob_t2_311/metrics.json) · [Contrasts](contrasts_ob_t2_311.json) · [RC2 regrade](verification/t2_rc2_regrade.json) · [Preview regrade](verification/t2_static_regrade.json) · [MCP regrade](t2_mcp_regrade.json)

## 7. 模型实际调用 / Model-issued requests

**语义解析成功响应中，41.5% 没有返回请求的条目。** 705 个会话中有 624 个使用工具，合计 1,388 次调用。771 次返回非错误结果的解析请求中，320 次没有返回任何根条目。模型请求了 2,297 个根条目，收到其中 941 个，1,352 个未解析，另有 4 个受预算限制。服务还返回了 20 个关联条目。13 次工具错误均发生在语义解析，复放结果与记录一致。

**Of 771 successful resolve calls, 320 returned no root.** The model reused IDs previously shown by the catalog on 27 tasks. All 82 such references resolved. It called the join tool 81 times. It never called the plan checker, so the plan checker's offline validation cannot establish a downstream accuracy effect. The 1,388 recorded tool round trips took 1.57 s in total, excluding discovery and launch. Solver cost also includes tool definitions, extra turns and returned text.

| Suite | Contracts | Sessions | Used | ≥1 OK | Overview | Resolve | Joins | Plan | Calls | Errors |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [DABstep](dab_open200/stdio_replay.json) | 1 | 200 | 198 | 198 | 242 | 357 | 0 | 0 | 599 | 5 |
| [BIRD](bird_fanout/stdio_replay.json) | 11 | 102 | 73 | 73 | 7 | 77 | 28 | 0 | 112 | 0 |
| [BEAVER](beaver_dw_real/stdio_replay.json) | 1 | 92 | 90 | 90 | 63 | 108 | 51 | 0 | 222 | 7 |
| [OB T2](ob_t2_311/stdio_replay.json) | 94 | 311 | 263 | 263 | 211 | 242 | 2 | 0 | 455 | 1 |
| All | 107 | 705 | 624 | 624 | 523 | 784 | 81 | 0 | 1,388 | 13 |

每个 MCP 会话都完成了工具发现。Used 表示至少发起一次语义调用，≥1 OK 表示至少有一次成功响应。四个工具列依次为目录、语义解析、连接检查和计划核对，调用数包含工具错误。模型未主动调用计划检查，因此离线验证无法说明它对下游得分的影响。对 107 个契约上 705 个会话中的全部 1,388 次实际语义调用，重新启动本地 stdio 服务并核对参数、工具名、错误位、返回字节数和 SHA-256。所有调用都与原记录一致。

All sessions discovered the same four schemas. The fresh replay grouped calls by contract and checked the returned text byte for byte via digest and length, including tool errors. Local validation, handshakes and replay calls are excluded from model-use totals. Tool latency is measured on the original run, excluding server startup and model generation. Payload bytes measure the tool text sent to the solver.

| Suite | UTF-8 bytes | Calls / task | P50 bytes | P95 bytes | P50 ms | P95 ms | Dropped | Trunc. |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| DABstep | 1,050,146 | 3.00 | 1,391 | 5,357 | 0.67 | 1.90 | 0 | 0 |
| BIRD | 103,914 | 1.10 | 934 | 1,332 | 0.72 | 1.18 | 0 | 0 |
| BEAVER | 305,975 | 2.41 | 1,384 | 2,467 | 2.01 | 4.16 | 4 | 0 |
| OB T2 | 597,484 | 1.46 | 1,182 | 2,249 | 0.79 | 2.01 | 0 | 0 |

| Suite | Mentions | Query | Roots | Received | Unresolved | Empty calls | Tasks served | Reused ID tasks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| DABstep | 306 | 46 | 986 | 468 | 518 | 117 | 164 | 25 |
| BIRD | 77 | 0 | 208 | 48 | 160 | 45 | 30 | 0 |
| BEAVER | 91 | 10 | 385 | 98 | 283 | 65 | 32 | 0 |
| OB T2 | 238 | 3 | 718 | 327 | 391 | 93 | 142 | 2 |

Mentions and Query count successful resolve calls by input mode. Received counts requested roots in the response, excluding additional related items. Unresolved counts requested references that could not be bound unambiguously. Empty calls returned no root. Tasks served received at least one requested root. The last column counts sessions that passed a previously listed item or metric ID back in `mentions`.

| Suite | EXECUTABLE | NEEDS_PARAMS | NEEDS_CHECK | AMBIGUOUS | BLOCKED |
| --- | ---: | ---: | ---: | ---: | ---: |
| DABstep | 324 | 79 | 85 | 71 | 447 |
| BIRD | 48 | 0 | 0 | 6 | 154 |
| BEAVER | 97 | 1 | 0 | 12 | 275 |
| OB T2 | 308 | 0 | 19 | 45 | 346 |

解析状态按每次成功请求返回的条目累计，同一条目可能重复出现。Dropped 为预算未能交付的根条目数，Trunc. 为外层截断请求数。检查连接时，单次请求可同时有已验证的路径和缺失的路径。

| Suite | Join OK | Path | Gap | Multi-hop | Needs policy | May repeat | Plan OK |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| DABstep | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| BIRD | 28 | 26 | 8 | 0 | 0 | 26 | 0 |
| BEAVER | 51 | 20 | 46 | 8 | 20 | 20 | 0 |
| OB T2 | 2 | 1 | 1 | 1 | 0 | 1 | 0 |

| Suite | Tasks with error | Tool error category | Plan result | Plan issues |
| --- | --- | --- | --- | --- |
| DABstep | 5 | Invalid tool arguments (2), No matching catalog entry (2), Supply either mentions or query (1) | — | — |
| BIRD | 0 | — | — | — |
| BEAVER | 7 | Invalid tool arguments (7) | — | — |
| OB T2 | 1 | Invalid tool arguments (1) | — | — |

An `isError` response records a failed tool request. A plan flagged for review is a successful check with issues to inspect. Several issues may belong to the same plan. These counts do not measure independent treatment effects, since the model chooses when to ask for help.

## 8. 成本、波动与解释 / Costs and uncertainty

| Suite | Arm | LLM calls | Final turn | Input | Output | Total | Mean s | P50 s | P95 s |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| DABstep | RC2 | 1,865 | 116 | 17,472,286 | 380,858 | 17,853,144 | 63.19 | 51.16 | 146.76 |
| DABstep | MCP | 1,892 | 128 | 17,472,984 | 262,033 | 17,735,017 | 55.84 | 49.82 | 123.57 |
| BIRD | Static WG | 316 | 5 | 1,229,821 | 24,094 | 1,253,915 | 11.94 | 9.62 | 26.25 |
| BIRD | No graph | 314 | 4 | 812,527 | 24,637 | 837,164 | 10.72 | 8.13 | 30.94 |
| BIRD | MCP | 413 | 6 | 1,686,837 | 30,874 | 1,717,711 | 14.27 | 12.89 | 31.75 |
| BEAVER | Static WG | 738 | 69 | 12,555,074 | 94,533 | 12,649,607 | 68.14 | 64.93 | 113.42 |
| BEAVER | No graph | 754 | 69 | 11,293,745 | 94,440 | 11,388,185 | 60.08 | 60.73 | 87.75 |
| BEAVER | MCP | 789 | 76 | 12,940,858 | 102,424 | 13,043,282 | 67.20 | 66.01 | 99.31 |
| OB T2 | RC2 pred | 2,150 | 77 | 10,256,140 | 300,969 | 10,557,109 | 37.71 | 34.71 | 70.63 |
| OB T2 | Preview | 2,068 | 69 | 8,656,791 | 290,884 | 8,947,675 | 36.20 | 32.32 | 69.28 |
| OB T2 | None | 2,298 | 87 | 7,107,155 | 311,548 | 7,418,703 | 43.78 | 40.59 | 73.98 |
| OB T2 | MCP pred | 2,283 | 84 | 10,989,465 | 329,228 | 11,318,693 | 47.64 | 42.66 | 89.23 |
| OB T2 | Gold | 1,958 | 47 | 7,573,387 | 281,874 | 7,855,261 | 40.21 | 34.93 | 86.52 |

输入和输出来自模型计量。Final turn 是进入最后答题机会的任务数，SQL 按达到第九次调用统计。耗时按单题求均值、中位数和最近秩 P95。并发任务的耗时有重叠，整批墙钟时间见第 1 节。答题统计包含本轮 MCP 连接准备，模型生成、执行查询与本地传输都会影响耗时。

Solver tokens include input and output. Elapsed times are observed per task and can overlap. The following table counts each shared build once using its archived usage. The evaluations reused these snapshots. No duplicate induction costs enter the solver tables. T2-149 is a subset of T2-311.

| WG build | Units | LLM calls | Total tokens | Build s |
| --- | ---: | ---: | ---: | ---: |
| DABstep | 1 | 132 | 133,944 | 115.59 |
| BIRD | 11 | 190 | 88,683 | 138.66 |
| BEAVER | 1 | 249 | 149,599 | 214.89 |
| T2-311 | 94 | 1130 | 622,126 | 2,068.09 |
| T2-149 | 77 | 829 | 426,396 | 1,083.42 |

| Suite | Arm | Correct or pass | Tokens / question | Total task s | Tokens / success |
| --- | --- | ---: | ---: | ---: | ---: |
| DABstep | Reference | 96 | 89,266 | 12,637.99 | 185,970 |
| DABstep | MCP | 69 | 88,675 | 11,168.40 | 257,029 |
| BIRD | Reference | 65 | 12,293 | 1,217.59 | 19,291 |
| BIRD | Control | 66 | 8,207 | 1,093.64 | 12,684 |
| BIRD | MCP | 66 | 16,840 | 1,456.02 | 26,026 |
| BEAVER | Reference | 14 | 137,496 | 6,268.80 | 903,543 |
| BEAVER | Control | 14 | 123,785 | 5,527.72 | 813,442 |
| BEAVER | MCP | 12 | 141,775 | 6,182.51 | 1,086,940 |
| OB T2 | Reference | 194 | 28,771 | 11,256.78 | 46,122 |
| OB T2 | Control | 183 | 23,854 | 13,615.76 | 40,539 |
| OB T2 | MCP | 188 | 36,395 | 14,816.01 | 60,206 |

Tokens per success divides all solver tokens by the number correct for DABstep and SQL, or the number passing for T2. Use the mean score for the official T2 ranking.

### 单库敏感性 / Leaving out one unit

| Suite | MCP vs | Units | Units + / = / − | Δ pp | Min after drop | Max after drop |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| BIRD | Control | 11 | 2 / 8 / 1 | +0.000 | -1.064 | +2.128 |
| BIRD | Static | 11 | 4 / 5 / 2 | +0.980 | -1.064 | +7.143 |
| T2-311 | Control | 94 | 18 / 61 / 15 | +1.406 | +0.812 | +2.124 |
| T2-311 | Static | 94 | 17 / 56 / 21 | -2.292 | -3.468 | -1.071 |
| T2-149 | Control | 77 | 13 / 54 / 10 | +2.685 | +1.538 | +3.497 |
| T2-149 | Static | 77 | 11 / 51 / 15 | -4.698 | -5.479 | -3.571 |

每次剔除一个 BIRD 数据库或 T2 数据湖，按剩余题目等权重新计算 MCP 相对指定参照的差值。列出最小值和最大值。库级胜平负按各库的净得分差计算。DABstep 和 BEAVER 各只有一个上下文，不能做同样的剔除检验。

The range is a sensitivity check. Questions can share a database, and the SQL variants used the same evaluation sets for selection. Sign p is the exact two-sided binomial tail on non-tied pairs. Permutation p follows each official scorer. These tests are unadjusted for multiple comparisons. Repeated control runs also changed. Treat small differences as observations from this run.

## 9. 复核与使用 / Reproduction and use

启动服务后，客户端通过标准输入输出交换逐行 JSON-RPC。以下命令从仓库根目录运行。服务器会等待客户端请求。具体 Python 客户端用法见 [README](../../../witnessgraph/mcp/README.md)。

```sh
source wg_experiments/autonomous_v16_rc2_post/env.sh
(cd "$C" && sha256sum --quiet -c SHA256SUMS.txt)
(cd "$F" && sha256sum --quiet -c SHA256SUMS.txt)
(cd "$M" && sha256sum --quiet -c SHA256SUMS.txt)
"$PY" -B -m witnessgraph.mcp --contract "$M/dab_open200/wg_27b_auto/builds/context/snapshots/Snapshot:18d48aba488a86ccf461b1625e756b9f16f612702c0de2ccbdeafd549ca16e03/dab/contract.json"
```

The [DAB preflight](dab_open200/preflight/run.log) exited before any task started. The router tried the three inactive backends. A single detached relaunch succeeded through 61006. The preflight contributes no scored jobs or solver costs. [Recorded invocations](invocations.json) include the source digests and times for each completed launch.

每份评测日志首行保留原始命令。如需另行复现，请另设空的输出和运行目录，复用相同的 T1 导出、契约和环境。已有验收、选择结果和本次评测都带有校验清单。[状态与提交记录](../../autonomous_v16_rc2_post/STATE.md) 包含完整的工程经过。
