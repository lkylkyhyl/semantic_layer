## P0

1. **69.7% 的“完整触达证据”缺乏统一的测量口径。** `249/357` 的算术成立，分子由 71 例金页命中、15 例数字字面命中和 163 例 `manual.md` 加代码调用组成。DABstep 一项贡献了分子的 65.5%，但脚本只检查文件名和调用次数，无法确认题目所需的规则、数据行及计算结果均已进入上下文。`R4` 的 `41/78` 也只是关键词目录的文件名覆盖，该目录没有 `fees.json`。现有数据支持分别报告三种观测量，汇总后的 69.7% 无法支撑“多数题证据充分”。[归因脚本](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:621) · [DABstep 规则目录](/data/workspace/yanmy/decision_eval_20261208/dabstep_eval/decision_hooks.py:143)

2. **终轮协议和 10 轮预算足以动摇“原理级硬边界”的结论。** 工具预算耗尽后，代码保留工具调用历史并以 `tools=None` 请求答案。DABstep `2556` 的 `R0` 终轮仍在请求查商户账户类型，输出被抽取为 `</tool_call>`。同题 `R3` 同样标记 `hit_turn_limit`，却给出了正确的两家商户。这证明该题在同一轮次上限下可解。现有轨迹无法估计修终轮、加预算、补证据各自能救回多少题。`269/271` 的纯工具文本也只描述输出形态，无法识别模型认为哪一步未完成。[终轮代码](/data/workspace/yanmy/decision_eval_20261208/dabstep_eval/decision_hooks.py:1843) · [2556 的 R0 终轮](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/dabstep_b2_search/R0.jsonl:82) · [2556 的 R3 终轮](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/dabstep_b2_search/R3.jsonl:82)

3. **§4 和 §5 有明确的计数错误。** §5 的正常停机应为 **130/410（31.7%）**。表中的 139 是 `410−271`，多算了 9 例撞限但未泄漏的题。`dabstep_b2_search`、`finmmdocr_construct`、`finmmdocr_search` 三行该列应分别由 **20、31、19** 改为 **19、26、16**。FinMMDocR 的 63 例全金页组中，38 例撞限，其中 35 例泄漏。剩余 25 例未撞限，报告所列细分却合计 28。§5 的 `169+107` 只覆盖 276 例，还把无程序的 24 例撞限题归入证据未找齐。按现有代理标签，280 例应列为 **169 代理全覆盖、83 代理部分或零覆盖、28 无法判定**。[报告 §4.1](/data/workspace/yanmy/decision_eval_20261208/reports/tier2_class_c_offline_attribution_20261210.md:98) · [报告 §5](/data/workspace/yanmy/decision_eval_20261208/reports/tier2_class_c_offline_attribution_20261210.md:148)

4. **G2 的 `+5.6 pp` 无法解释为语义卡收益。** `25/60=41.7%` 与 `174/411=42.3%` 的算术成立。两组按建图后的卡片命中状态划分，存在金页数、文档长度和题型混杂。`35.2%` 则来自另一阶段的 `R0` 样本。同题 `G2` 对 `G0` 的自动判分配对结果是 **194/476 对 187/476，+1.47 pp，救回 24、退化 17**，精确 McNemar 检验 `p=0.349`。而且 `G0` 下游也接收建图卡片。这组对照无法单独估计“有卡”的收益，更无法区分全局口径、检索提示和重复暴露三种解释。[建图阶段汇总](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/finmmdocr_construct/summary.json:2411) · [下游卡片注入](/data/workspace/yanmy/decision_eval_20261208/dabstep_eval/run_decision_eval.py:1476)

## P1

1. **`trace` 只能恢复部分证据暴露。** 运行器只保存工具名和参数的前 60 字符，归因器却把能提取页号的调用直接计入覆盖。`test-336` 请求的区域 `chart` 不存在，原页实际区域为 `p14_c0`，该请求仍被计入区域覆盖。同题默认读页只返回前 4,000 字符，图表块在约 10,246 字符处，后续调用的窗口参数又被截断。脚本还把读过任一区域、窗口跨过图表块起点等情形判为图表可见。`test-12` 的图表缓存确实可见，但净利润读数只列了 2023 年，题目还需要 2019 年。因此报告的“0 例截断”和“100% 精确可观测”都超出了日志能证明的范围。[轨迹保存](/data/workspace/yanmy/decision_eval_20261208/dabstep_eval/decision_hooks.py:1604) · [视觉判定](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:871)

2. **漏记对不同臂不对称。** `source_refs_read` 记录成功返回且累计覆盖到 EOF 的整页，部分正文、区域读取和 DM 预取可能已经暴露内容。FinanceBench 的 15 例中，`R2`、`R4` 各有 15 例记录到预取，两臂各有 8 例的 `source_refs_read` 为空。决策事件也缺少选中页和返回区间。`G0 test-961` 还有直接加载文档 JSON 的调用，当时台账标为部分命中。Python 通道可能改变“部分”与“全部”的划分，影响范围并不限于报告讨论的一个零命中案例。[覆盖跟踪](/data/workspace/yanmy/decision_eval_20261208/dabstep_eval/decision_hooks.py:843) · [预取实现](/data/workspace/yanmy/decision_eval_20261208/dabstep_eval/decision_hooks.py:1093)

3. **DocFinQA 的数字代理有碰撞、漏配和选择偏差。** `00138` 的操作数 `26` 出现在 **23/99 页**。`00442` 的 `664` 在第 25 页属于另一项财务数据，仍会被计为该操作数命中。55 例“可定位”里还有 **10 例仅匹配到部分程序数字**。答对组的高命中率能说明这个代理与答对相关，无法验证定位精度。原始 108 例中，无程序组与有程序组的平均文档长度分别为 **179.9 和 148.5 页**，Python 调用率为 **50.0% 和 15.0%**，撞限率为 **50.0% 和 75.0%**。按搜索优先去重后，Python 调用差异仍是 **13/26 对 7/39**。`40/55=72.7%` 只能描述可定位子集。[操作数匹配实现](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:1085)

4. **TF-IDF 回放命中被写成了模型实际收到候选页。** 我对源文档可完整读取的 29 例零命中样本复算，按脚本扩展到 Top-15 得到 **23/29**。其中 `C0 docfinqa_test_00384` 的目标页在回放中排第 **15**，原调用明确只请求 **Top-10**，其他可完整解析的查询也没有返回目标页。报告的 `24/30` 可以描述扩展候选池潜力，无法据此把失败全归到下游选页。[原始查询](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/docfinqa_prune/C0.jsonl:170) · [实际检索的 Top-K 实现](/data/workspace/yanmy/decision_eval_20261208/dabstep_eval/benchmark_io.py:1207)

5. **FinanceBench 的 3 例基线 FN 成立，修正范围还涉及对比臂和数值金标。** `00407` 问债券类别，`Corporate bonds` 正确。`01865` 问拖累有机增长的分部，`Consumer` 正确。`00382` 问 EBITDAR 贡献最高的地区，`Las Vegas Strip Resorts` 与金标及第 13 页分部表一致。另有 `00299`，`R0` 给出 `Commercial Banking`，`R1/R2/R3/R4` 均给出金标所指的 `Corporate`。仅修正这四道实体题的判分，原 15 例中就有 **4 例**失去 Class-C 资格。数值题也须分开审：`05718` 的现金流量表第 86 页确实列 **389 百万美元**，模型的 `0.389` 十亿美元与原表一致。`10420` 的 `−1.42%` 转成比例并舍入两位为 `−0.01`，与金标 `−0.02` 的差异仍需核查。[FinanceBench 金标](/data/workspace/yanmy/decision_eval_20261208/data/decision_benchmarks/tier2/financebench/golds.jsonl) · [数值判分分支](/data/workspace/yanmy/decision_eval_20261208/dabstep_eval/benchmark_io.py:2045)

6. **“408 例全臂皆败”超过了排除臂的有效覆盖。** `test-968` 缺 `G3` 下游记录。DABstep `2746` 的 `C1` 与 FinanceBench `02119` 的 `R3` 待盲审，DocFinQA `00839` 的 `R3` 是 DM 全失败。`408` 表示主口径中未记录额外自动救回的例数。另有一处复现风险：归因入口会写产物，调用的 `_recover_and_load_jsonl` 在文件尾缺换行或有坏行时还会重写原始 JSONL。[救回统计](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:1262) · [JSONL 恢复实现](/data/workspace/yanmy/decision_eval_20261208/dabstep_eval/run_decision_eval.py:510)

## P2

- FinanceBench 答对题的 `3.8%` 是严格**全页**命中率，`73.1%` 是轨迹**至少一页**命中率。同口径比较应为全页 **2/52 → 29/52**，或至少一页 **7/52 → 38/52**。14 例未观察到金页命中的答对题中，10 例调用过 Python，“14 题靠摘要答对”应保留为未验证解释。
- “最优对比臂”列来自逐题、含基线的最大值，`260/357` 是事后得到的覆盖汇总。去重后的证据分布也取同题跨阶段的最高等级。两处表头应写清聚合单位。DocFinQA 的 `139.9` 页是全 350 题均值，108 例 Class-C 按实例平均为 **162.5 页**。

## 独立抽查核验记录

只读 Python 在启动前被 `bwrap` 的 loopback 初始化错误拦截。我使用默认权限读取指定资产，在内存中实跑了 JSONL 筛选、文档窗口核查、TF-IDF 回放和配对统计。两个 FinMMDocR 阶段的大文件回传有截断，以下区分原始日志的独立复算与上游汇总核对。

| 阶段 | 上游共同有效 / 基线错 / Class-C | 从各主臂原始日志独立重建的 Class-C |
|---|---:|---:|
| DABstep Prune | 95 / 88 / 86 | 86 |
| DABstep Search | 93 / 87 / 78 | 78 |
| DocFinQA Prune | 112 / 68 / 61 | 61 |
| DocFinQA Search | 96 / 56 / 47 | 47 |
| FinanceBench Search | 47 / 15 / 15 | 15 |
| FinMMDocR Construct | 131 / 81 / 71 | 65 |
| FinMMDocR Search | 87 / 58 / 52 | 25 |
| **合计** | **661 / 453 / 410** | **377** |

- **分母与救回。** 按 manifest 或 active execution ID 限定运行，再排除基础设施失败、规定的 DM 全失败和待盲审。结合可读台账，确认 **406 个阶段实例、270 个唯一题**。汇总的唯一题数 `89+65+15+103=272` 与其分项一致，仍有 4 个 Construct 实例的身份未独立核定。原始日志确认 `R3` 救回 DABstep `623`、`2556`，其余可核记录中没有新增救回。FinMMDocR Search 的台账 52 题均核到 `R3` 零救回。Construct 已识别的 67 题中，66 题有 `G3` 记录，零救回。报告 §2 校准表和 §3.1 主表的计数及百分比分项复算一致，§5 的差错如上。[归因汇总](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/class_c_attribution_20261210/class_c_attribution_summary.json)
- **DABstep 手册与数据。** `R0` 的 **77/78**、`C0` 的 **86/86** 有成功读文件记录，且请求范围覆盖 `manual.md` 第 72–98 行。按当前原文和 26,000 字符输出限制复算，这段在返回窗口内。直接读文件记录中，`fees.json` **4/164**、`acquirer_countries.csv` **0/164**、`merchant_data.json` **23/164**。加上可见 SQL/Python 前缀的文件或表名线索后分别为 **150、9、100**。这些线索能定位后续审查对象，无法确认具体查询成功或返回了所需行。[手册费率规则](/data/workspace/yanmy/decision_eval_20261208/data/dabstep/context/manual.md:72) · [读文件实现](/data/workspace/yanmy/decision_eval_20261208/dabstep_eval/benchmark_io.py:757)
- **终轮与 G2 分层。** 可见的 **393** 条 Class-C 基线原始记录里，有 **268** 条撞限，**259** 条抽取为 `</tool_call>`，其中 **257** 条原始响应只有工具 XML。G2 按构建 execution ID 和下游 artifact SHA 对齐后，可直接联结 **194** 题。至少 3 张金页的比例在命中组是 **16/28（57.1%）**，在未命中组是 **40/166（24.1%）**。这个抽查已经显示页数构成不同，覆盖范围不足以重估全 471 题的调整后效应。

## 战略结论评估

**方向二值得优先立项验证，“坚定收口”证据不足。** DABstep 的费率规则已经实际返回，仍有大量轨迹在反复试写约束。另有 40 例在撞限前结束，支持继续研究规则应用和确定性计算。导师拍板前，决策性对照应在同题上交叉比较 **10 轮与更宽预算、现行与修复后的终轮协议**，再加入题目所需的证据包和可执行规则工具，分别测量增量救回与退化。当前结果也支持保留长文档检索研究，尤其是 DocFinQA 的候选排序和 FinMMDocR 的跨页补全。

**`C5` 可作为省 token 的工程候选。** DocFinQA 配对样本上救回 11 题、退化 6 题。DABstep 平均 prompt tokens 从 88,336 降至 78,274，平均耗时却从 67.6 秒升至 73.7 秒。“无损提速”需要独立的准确率与延迟证据。[能力地图](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/capability_map.md:9)

VERDICT: FAIL