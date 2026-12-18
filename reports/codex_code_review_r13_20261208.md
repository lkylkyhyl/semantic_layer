两套 DABstep 产物均通过静态核验。每套含 100 个批准样本、100 个一一对应的 gold 和 1 个 DocJob，六份 JSONL 的 SHA-256 与各自 manifest 一致。本环境的 pytest 因沙箱启动失败而未能执行，重跑审批也未成功。51 项通过是你方 Windows 的验证结果。

## 残留 P0（阻断级）

1. **PDF 原件仍可被错误绑定到官方文档 ID。** FinanceBench 会接受同名且可解析的下载缓存 PDF，未核对其是否为目标文档。缓存错放成另一份有效 PDF 时，重建会给错误内容生成新的 manifest 摘要。共用解析器还分别按路径计算 SHA 和打开 PDF，并发替换可使原件摘要与解析内容来自不同版本。应核验缓存的来源摘要，并从同一份已核验字节计算 SHA 和解析。 [prepare_benchmarks.py:150](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:150) · [prepare_benchmarks.py:487](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:487) · [PyMuPDF 文档](https://pymupdf.readthedocs.io/en/latest/document.html)
2. **原子写入仍可经父目录链接覆盖输出根之外的文件。** 新代码保护了末级图片软链，但 `page_images` 等子目录若已经是外部目录的软链或 Windows junction，`mkstemp()` 和 `os.replace()` 都会在外部目录操作。应核验并固定输出目录，再在同一已核验目录内创建临时文件和替换目标。 [prepare_benchmarks.py:74](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:74) · [prepare_benchmarks.py:1317](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1317) · [prepare_benchmarks.py:1371](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1371) · [Microsoft NTFS junction 文档](https://learn.microsoft.com/en-us/windows/win32/fileio/hard-links-and-junctions#junctions)

## 残留 P1（重要缺陷）

1. **坏的同级重复事件仍会清零已验真的结算。** 同一 attempt 先有有效 `settled`、后有计数损坏的 `settled` 时，当前合并会丢掉有效用量并改记未知。未结算事件的范围内计数也能通过逐字段 `max()` 抬高已结算用量。应保留一条完整的有效供应商结算，独立合并状态和超时信息。 [gemini_decision.py:484](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:484)
2. **FinMMDocR 准备与视觉验收对合法别名仍不一致。** A、B 内容相同且规范源为 A 时，A 的题引用 B 可通过准备。输出只挂载 A，却保留原始证据 B。验收无法从允许源重建 B 的摘要，当前题的 `original_doc_id` 又是 A，最终误报证据未覆盖。应在准备时将已验真的证据来源写成规范 ID，原始来源单独保留供审计。 [prepare_benchmarks.py:1568](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1568) · [prepare_benchmarks.py:1645](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1645) · [prepare_benchmarks.py:2536](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2536)
3. **同句背景单位重新放宽了整数计数判分。** `How many stores opened, according to the table showing revenue in millions?` 会把收入的 `in millions` 当成门店数的输出单位。金标 `100` 时，预测 `101` 因而能通过 1% 容差。应把单位匹配绑定到被问数量或明确的作答指令。 [benchmark_io.py:1709](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1709) · [benchmark_io.py:1943](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1943)
4. **视觉缓存能通过预检，却让 Stage 3A 所有构建臂报错。** 缓存条目只要必需字段合法，即使额外带有 `confidence`，构建和验收也会接受。Stage 3A 加载同一缓存时，`DocumentWorkspace` 会因该字段超出白名单而拒绝整个缓存。缓存写入、验收和构建入口应共用同一套条目校验。 [prepare_benchmarks.py:2432](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2432) · [benchmark_io.py:935](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:935) · [run_decision_eval.py:1263](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1263)

## 残留 P2（轻微建议）

无。源码已包含使用真实 `os.mkfifo()` 的限时用例，当前环境未能实跑。 [test_decision_suite.py:4890](/tmp/decision_suite_review_20261207/tests/test_decision_suite.py:4890)

VERDICT: FAIL