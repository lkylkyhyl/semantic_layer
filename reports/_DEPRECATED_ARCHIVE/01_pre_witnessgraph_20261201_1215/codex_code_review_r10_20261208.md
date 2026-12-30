## 残留 P0（阻断级）

- **HF 资产读取仍有文件替换竞态。** 上一轮核验一个路径、返回另一个路径的问题已修复。当前核验和读取仍分开进行。如果可写缓存中的 blob 或父目录在核验后被替换成链接，索引和 OCR 的 `read_bytes()` 仍会跟随链接读取根目录外的文件。应通过已核验的目录打开文件，并从同一个已核验的文件句柄读取。 [prepare_benchmarks.py:947](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:947) · [prepare_benchmarks.py:1002](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1002) · [prepare_benchmarks.py:1174](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1174)

## 残留 P1（重要缺陷）

1. **计数识别会吞掉明确的输出单位。** `How many shares were outstanding? Express your answer in millions.` 会先被认作计数题，量纲推断随即提前返回。gold 为 `300` 时，等价的 `300 million` 会被判错。应先处理明确的答案格式，再应用计数题默认规则。 [benchmark_io.py:1649](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1649) · [benchmark_io.py:1675](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1675)

2. **百分点问法仍可误判相差 100 倍的答案。** `How many percentage points did the margin increase?` 会被排除出计数题，却未被识别为百分点输出。gold 为 `17.5` 时，`1750%` 仍会经比率分支得到 `strict_exact=True`。应显式识别 `percentage points`。 [benchmark_io.py:1656](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1656) · [benchmark_io.py:1722](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1722) · [benchmark_io.py:1952](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1952)

3. **FinMMDocR 准备与验收对同一证据的判断不一致。** `{"chart":["1"]}` 能通过准备并生成视觉页 `[1]`，但 `golds.jsonl` 同时保留字符串页码，验收会拒绝套件自己生成的产物。反过来，`{"chart":[1],"plain_text":[{"page":0}]}` 的非法文本页会被丢掉，验收仍可通过。应共用一套包含来源和页界的证据解析，并在写 manifest 前完成校验。 [prepare_benchmarks.py:709](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:709) · [prepare_benchmarks.py:774](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:774) · [prepare_benchmarks.py:1353](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1353) · [prepare_benchmarks.py:2393](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2393)

4. **Gemini 仍把互相矛盾的计量字段标为已结算。** OpenAI 兼容响应给出 `completion_tokens=10`、`reasoning_tokens=11` 时，解析器会保留两项并标记已结算，汇总得到 21 个计费输出 token。推理 token 已包含在完成 token 总量中。应拒绝明细超过总量的记录，并将其计为未知用量。 [gemini_decision.py:374](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:374) · [gemini_decision.py:394](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:394) · [gemini_decision.py:582](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:582) · [OpenAI 用量口径](https://developers.openai.com/api/docs/guides/token-counting#understand-output-token-counts)

## 残留 P2（轻微建议）

- **唯一备份文件名已生效，备份内容仍可能取错版本。** 构建器先读取并判断缓存损坏，备份函数随后重新读取原路径。若并行构建在此间替换缓存，备份会保存替换后的内容。应解析并备份同一份字节。 [prepare_benchmarks.py:2489](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2489) · [prepare_benchmarks.py:2526](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2526)

两套 DABstep 的六个 JSONL 摘要均匹配 manifest。每套均为 100 cases、100 golds、1 doc_job，批准 ID 和八项源摘要声明与源码一致。本环境的回环沙箱阻止了 pytest 启动，放行请求未成功，Windows 的 48 项测试未独立复跑。

VERDICT: FAIL