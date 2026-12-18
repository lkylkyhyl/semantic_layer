## 残留 P0（阻断级）

- **HF 路径校验与实际读取使用了两次不同的解析结果。** `_resolve_asset_candidates()` 先保存解析路径，随后 `_is_direct_hf_blob_symlink()` 另行解析并验证。如果链接在两次解析间改变，后一次验证通过的 blob 会放行前一次保存的越界路径。索引和 OCR 都会读取该旧路径。应让校验函数返回实际验证过的目标，并直接使用该目标。 [prepare_benchmarks.py:921](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:921) · [prepare_benchmarks.py:954](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:954) · [prepare_benchmarks.py:1138](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1138)

## 残留 P1（重要缺陷）

1. **背景量纲仍能放宽计数题的判分。** “报表以百万美元列示收入。新开了多少家门店？”中的 `reported in millions` 仍会被识别为答案单位，使未声明类型的 gold `100` 接受 `101`。应将量纲识别绑定到答案要求所在的子句。 [benchmark_io.py:1634](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1634) · [benchmark_io.py:1914](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1914)

2. **百分比仍可产生相差 100 倍的精确命中。** 明确要求百分比且 gold 为 `17.5` 时，`1750%` 会经除以 100 得到 `strict_exact=True`。未声明类型的计数题 gold 为 `1` 时，`100%` 也能走同一路径判对。应根据输出类型选定一种解释，并拒绝计数与百分比互换。 [benchmark_io.py:1866](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1866) · [benchmark_io.py:1879](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1879)

3. **非法证据页仍能在视觉验收前被悄悄丢弃。** FinMMDocR 的图表证据 `[1, -1]` 会被归一化成 `[1]`，验收优先使用归一化结果，因此第 1 页有缓存即可通过。MMLongBench-Doc 的混合模态分支也会把超界页和有效的纯文本页一并过滤。应先验证每个原始证据页的类型、来源和页界，再筛选视觉页。 [prepare_benchmarks.py:727](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:727) · [prepare_benchmarks.py:2297](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2297) · [prepare_benchmarks.py:2333](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2333)

4. **显式 `null` 的用量仍被当作已知零值结算。** 例如 OpenAI 兼容响应返回 `prompt_tokens: null` 和 `completion_tokens: 17`，解析器会将输入记为 0，并标记 `provider_settled=True`，使未知用量计数和费用偏低。应区分可省略字段和显式无效值。 [gemini_decision.py:324](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:324) · [gemini_decision.py:364](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:364)

## 残留 P2（轻微建议）

- **同一秒内的损坏缓存备份会互相覆盖。** 两条恢复分支都按整数秒命名，再用 `copy2()` 写入。应使用独占创建的唯一备份路径，保留每次故障的原始内容。 [prepare_benchmarks.py:2414](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2414)

两套 DABstep 的六个 JSONL 摘要均匹配 manifest。每套均为 100 cases、100 golds、1 doc_job，批准 ID 和八项源摘要声明与源码一致。本环境的回环沙箱阻止了 pytest 启动，放行请求未成功，Windows 的 47 项测试未独立复跑。

VERDICT: FAIL