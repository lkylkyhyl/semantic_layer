## 残留 P0（阻断级）

1. **视觉构建仍可发送清单未声明的文档。** `num_doc_jobs=0` 时，只要目录里残留非空 `doc_jobs.jsonl`，快照加载器仍会注册其中的文档。这个分支允许缺少摘要，也跳过行数比对。启动脚本的前置校验同样跳过 DocJob 文件。应在零文档时拒收非空文件，并在注册任何文档前核对摘要和行数。 [prepare_benchmarks.py:1908](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1908) · [prepare_benchmarks.py:1934](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1934) · [run_decision_suite.ps1:214](/tmp/decision_suite_review_20261207/run_decision_suite.ps1:214)

2. **FinMMDocR 默认下载和新增的路径守卫互相冲突。** `snapshot_download()` 在支持软链的环境中，将快照内文件链接到快照外的 `blobs`。OCR 和图像解析对链接调用 `resolve()` 后，直接拒绝这类合法资产。默认 PowerShell 准备流程也走这条路径。应先把下载资产物化到专用目录，再做根目录限制，并增加官方缓存布局的回归测试。 [prepare_benchmarks.py:849](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:849) · [prepare_benchmarks.py:1022](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1022) · [run_decision_suite.ps1:186](/tmp/decision_suite_review_20261207/run_decision_suite.ps1:186) · [Hugging Face 缓存布局](https://huggingface.co/docs/huggingface_hub/guides/manage-cache#snapshots)

3. **Stage 3B 仍能凭自报元数据放行跨源卡片。** DocJob 和卡片校验都把源 ID、文件摘要及 `meta.content_sha256` 分别放入集合。两个同 ID、实际文件摘要不同的源，只要题目侧元数据声明了构建源的摘要，便能同时通过两道检查。卡片校验也允许缺少 `source_sha256`。应将源 ID、实际核验摘要和引用页绑定校验，别名等价性须从已验内容得出。 [run_decision_eval.py:1325](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1325) · [decision_hooks.py:1145](/tmp/decision_suite_review_20261207/dabstep_eval/decision_hooks.py:1145) · [decision_hooks.py:1177](/tmp/decision_suite_review_20261207/dabstep_eval/decision_hooks.py:1177)

## 残留 P1（重要缺陷）

1. **真实截断仍会误记长行为完整覆盖。** `_truncate()` 在截断标记前插入换行。新逻辑只删掉该换行产生的空段，半截长行及其行号仍会被登记。新测试用的是无前置换行的手写标记，避开了真实路径。应使用实际 `_truncate()` 输出做回归，并显式记录被切断的边界行。 [sandbox.py:519](/tmp/decision_suite_review_20261207/dabstep_eval/sandbox.py:519) · [decision_hooks.py:811](/tmp/decision_suite_review_20261207/dabstep_eval/decision_hooks.py:811) · [test_decision_suite.py:2844](/tmp/decision_suite_review_20261207/tests/test_decision_suite.py:2844)

2. **显式单位会改变同一答案的评分容差。** 题目要求以十亿美元作答、gold 为 `100` 时，`101` 按小整数精确比较判错，`101 billion USD` 因缩放后的金标超过小整数阈值，改用 1% 容差判对。应先从金标和题目确定精度规则，再归一化比较。 [benchmark_io.py:1814](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1814) · [benchmark_io.py:1834](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1834)

3. **重跑抛异常时，旧抢跑账仍会串到当前执行。** QA 和构建的异常记录都缺 `execution_id`。汇总遇到空 ID 时保留 `is_active=True`，把同一单元旧执行的迟到 token 算进当前错误记录。应在 worker 入口生成 ID，异常结果沿用它，并要求结算严格匹配。 [run_decision_eval.py:163](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:163) · [run_decision_eval.py:945](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:945) · [run_decision_eval.py:1224](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1224)

4. **冻结清单整份缺失时仍回退到工件自证。** 已有 Stage 3B 结果的目录如果丢失 `frozen_artifacts_manifest.json`，续跑会走首次冻结分支，按工件自报摘要复用并重写清单。已有下游结果时，应拒绝缺失清单或作废工件后重建。 [run_decision_eval.py:1139](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1139) · [run_decision_eval.py:1174](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1174) · [run_decision_eval.py:1194](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1194)

5. **视觉 HTTP 错误仍丢弃供应商已返回的 usage。** OpenAI 路径解析并缓存了错误体用量，`read_chart_image()` 的异常分支却忽略它，也没有解析 Google 错误体，统一写成未结算。应让视觉与控制请求共用 HTTP 错误结算逻辑。 [gemini_decision.py:1038](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:1038) · [gemini_decision.py:1518](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:1518)

6. **带 UTF-8 BOM 的 OCR 文件绕过 QA 键检查。** `.txt`、`.md`、`.ocr` 使用 `utf-8` 解码，开头的 BOM 会保留，`lstrip()` 后也不会消失。以 BOM 开头的 JSON 或 JSONL 因此跳过结构检查，原文直接进入构建输入。应先处理 BOM，再验结构。 [prepare_benchmarks.py:939](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:939)

7. **MMLongBench-Doc 仍把混合证据的所有页当作视觉页。** 官方数据包含同题多页、多模态，但只提供页集合和模态集合。适配器保留这两个集合，验收却要求每个证据页都有缓存图，导致混合证据中的纯文本页也必须有图。应明确处理缺少逐页模态标注的情况。 [prepare_benchmarks.py:1567](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1567) · [prepare_benchmarks.py:2087](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2087) · [MMLongBench-Doc 官方样本](https://huggingface.co/datasets/yubo2333/MMLongBench-Doc)

8. **DABstep 的八源要求仍未覆盖直接工作区入口。** 正式加载器已强制 DuckDB，但 `open_workspace()` 走的官方固定摘要校验只检查七个上下文文件。程序化调用仍可打开缺库工作区，直至调用 SQL 才报错。应在工作区入口同步验证完整八源集合。 [benchmark_io.py:733](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:733) · [benchmark_io.py:774](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:774) · [benchmark_io.py:1331](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1331)

## 残留 P2（轻微建议）

- **未发送事件仍混入 HTTP 统计。** 排队过期也生成 `attempt_id`，因此会增加 `http_attempts_total` 和 `http_attempt_timeouts`。发送前中止同时进入 `aborted_before_send` 和 `skipped_queued_expired`。应分别统计排队过期、发送前中止和实际传输超时。 [gemini_decision.py:469](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:469) · [gemini_decision.py:1102](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:1102)
- **空、缺失或损坏的视觉 manifest 会令验收抛 `KeyError`。** 快照的早退结果缺少 `missing_doc_files` 等字段，验收随后直接索引。应统一失败返回结构，保留原始校验诊断。 [prepare_benchmarks.py:1809](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1809) · [prepare_benchmarks.py:2013](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2013)

两套 DABstep 产物的六个 JSONL 摘要均匹配 manifest。每套均为 100 cases、100 golds、1 doc_job，批准 ID 完全一致，八项源摘要声明与源码固定值一致。审查目录缺少官方原始文件和旧回归测试，本环境的回环沙箱阻止了 pytest 启动，放行请求也未成功。 [Tier 1 manifest](/tmp/decision_suite_review_20261207/data/decision_benchmarks/tier1/dabstep_b2/manifest.json) · [Tier 2 manifest](/tmp/decision_suite_review_20261207/data/decision_benchmarks/tier2/dabstep_b2/manifest.json)

VERDICT: FAIL