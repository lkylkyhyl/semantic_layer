第 18 轮只读复核完成，未修改文件。两套 DABstep 的六份 JSONL 摘要、批准样本及 case 与 gold 的一一对应关系均核对通过。Windows 56 项通过采用你提供的记录，本轮未重跑。

未发现 P0。上一轮的四个原始复现路径已修复，以下 P1 仍会影响评分、归因或重跑。

## 残留 P1（重要缺陷）

1. **括号内的背景单位仍会放宽计数判分。** `How many stores did the company open while revenue (in millions of dollars) rose?` 会把收入单位当成门店数的输出单位，使金标 `100` 接受 `101`。括号单位也应绑定到被问数量或明确的作答指令。 [benchmark_io.py:1773](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1773) · [benchmark_io.py:2173](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:2173)
2. **`below` 表达的下降仍会被规范化为正值。** 对要求带符号变化量的题，`Net margin was 4.5 percentage points below its FY2022 level.` 会让 `+4.5 pp` 判对、`-4.5 pp` 判错。应保留比较方向，或将这类句式留给盲审。 [benchmark_io.py:1891](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1891) · [benchmark_io.py:1925](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1925) · [benchmark_io.py:2093](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:2093)
3. **`--summarize-only` 会把旧归因沿用到新版能力地图。** 对第 17 轮的 `summary.json` 重出报告时，旧的 A/B/C 救活数照常展示，缺失的盲审剔除字段则显示为 `0`。应按已保存的评测记录和原样本范围重算，或明确标记旧口径。 [run_decision_eval.py:1922](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1922) · [run_decision_eval.py:1987](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1987) · [run_decision_eval.py:2083](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:2083)
4. **FinanceBench 仍可把缺失答案的 QA 行发布为有效缓存。** 一行只要有 `question` 就能通过预检。若它引用有效 PDF 却缺少 `answer`，准备流程会生成空金标，成功状态下的空答随即被判对。应在缓存读取和发布前校验题目、文档标识及答案的类型和必填性。 [prepare_benchmarks.py:853](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:853) · [prepare_benchmarks.py:1170](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1170) · [benchmark_io.py:1992](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1992)

VERDICT: FAIL