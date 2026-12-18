第 17 轮只读复核完成，未修改文件。两套 DABstep 的六份 JSONL 摘要、批准样本和 case 与 gold 的一一对应关系均核对通过。Windows 55 项通过采用你提供的记录，本轮未重跑。

未发现 P0。Windows 零字节加锁已修复，FinanceBench `00540` 的官方句式金标也可正确提取为 `9.5 times`。 [gemini_decision.py:555](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:555) · [官方 FinanceBench QA](https://raw.githubusercontent.com/patronus-ai/financebench/main/data/financebench_open_source.jsonl)

## 残留 P1（重要缺陷）

1. **逗号规则会把背景金额单位套给计数题。** `How many stores did the company open while revenue, reported in millions of dollars, rose?` 中，`millions` 修饰收入。评分器却把它当成门店数的输出单位，使金标 `100` 接受 `101`。应将单位绑定到被问数量或明确的作答指令。 [benchmark_io.py:1759](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1759) · [benchmark_io.py:2170](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:2170)
2. **句式金标会丢失下降方向。** 对要求带符号变化量的题，`Net margin declined by 4.5% in FY2023.` 被规范化为正 `4.5%`，导致 `+4.5%` 判对、`-4.5%` 判错。应保留变化方向，或将这种句式留给盲审。 [benchmark_io.py:1885](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1885) · [benchmark_io.py:1922](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1922) · [benchmark_io.py:2090](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:2090)
3. **能力地图仍会把待盲审题计作对照臂救活。** 新自动判分指标已写入 `summary.json`，但 `capability_map.md` 仍展示旧配对指标。A/B/C 归因也未剔除待盲审题，基线待审而对照臂命中时仍会计作救活。应在能力地图中展示自动判分口径，并从确定性归因中剔除任一参与臂待审的题。 [run_decision_eval.py:1807](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1807) · [run_decision_eval.py:1835](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1835) · [run_decision_eval.py:1959](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1959)
4. **非空坏元数据仍会阻断 FinanceBench 在线重跑。** 下载响应只要非空，就会先写入文件和来源摘要，之后才解析 JSONL。若响应内容无效，首次解析失败，后续重跑又会因摘要匹配而复用同一坏文件。应先解析、校验结构，再发布缓存，并把无法解析的已有文件视为缓存未命中。 [prepare_benchmarks.py:881](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:881) · [prepare_benchmarks.py:894](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:894) · [prepare_benchmarks.py:913](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:913)

VERDICT: FAIL