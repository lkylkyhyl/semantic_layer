第 16 轮只读复核完成，未修改文件。两套 DABstep 的六份 JSONL 摘要、批准样本及 case 与 gold 的一一对应关系均核对通过。Windows 54 项回归和 Linux 冒烟采用你提供的运行记录。

## 残留 P0（阻断级）

在本地单用户运行范围内未发现 P0。

## 残留 P1（重要缺陷）

1. **R15 的输出单位误判仍未完全闭合。** `How many shares were outstanding, according to the balance sheet, reported in millions?` 清理后保留了单位，但量纲推断仍把 `reported` 和 `stated` 当作背景。金标 `300` 因而拒绝正确的 `300 million`。应让清理阶段保留的显式作答单位优先于背景过滤。 [benchmark_io.py:1689](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1689) · [benchmark_io.py:1774](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1774)
2. **FinanceBench 的官方句式金标会让正确数值答案被计错。** `financebench_id_00540` 的金标用完整句说明库存周转 9.5 次。模型按提示简答 `9.5` 时，数值比较不会启动，字符串比较判错。记录虽标记为待盲审，仍会直接影响准确率和配对统计。应规范化能唯一确定的数值金标，并单独呈现其余待盲审样本。 [官方 FinanceBench QA 数据](https://raw.githubusercontent.com/patronus-ai/financebench/main/data/financebench_open_source.jsonl) · [benchmark_io.py:1955](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1955) · [benchmark_io.py:2111](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:2111) · [run_decision_eval.py:1660](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1660)
3. **FinanceBench 元数据首次下载失败后，普通重跑不会恢复。** 下载异常会留下空文件，后续只检查文件是否存在，网络恢复后也不会重下。需要 `doc_link` 兜底的 PDF 会继续缺失。应把空文件或来源摘要校验失败视为缓存未命中，在线重跑时重新下载。 [prepare_benchmarks.py:878](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:878) · [prepare_benchmarks.py:943](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:943)
4. **Windows 两个本地进程首次共用账本时，锁文件初始化仍有竞态。** 两个进程都可能读到空锁文件。第一个写入并锁住首字节后，第二个仍会按先前结果尝试写入，可能在进入加锁重试前抛出 `OSError`。Windows 支持锁定文件末尾之后的字节，可以直接锁定空文件，无需先写占位字节。 [gemini_decision.py:555](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:555) · [Microsoft 文件字节锁文档](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-lockfile#remarks)

VERDICT: FAIL