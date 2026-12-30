## 残留 P0（阻断级）

1. **FinMMDocR 的 HF 缓存例外仍可越出资产根。** `_hf_snapshot_blobs_dir()` 只检查父目录名 `snapshots`，并把 `blobs.resolve()` 当作受信根。如果 `blobs` 本身是指向外部目录的链接，外部文件就会通过后续检查。现有测试只覆盖文件链接直接指向外部的情况。应拒绝指向仓库外的 `blobs`，并将例外限定在已验证的 HF 快照。 [prepare_benchmarks.py:823](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:823) · [prepare_benchmarks.py:859](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:859) · [test_decision_suite.py:3186](/tmp/decision_suite_review_20261207/tests/test_decision_suite.py:3186) · [HF 缓存布局](https://huggingface.co/docs/huggingface_hub/guides/manage-cache#snapshots)

2. **Stage 3B 仍未逐条绑定卡片引用的来源。** `source_ref_shas` 缺少次源条目时会直接跳过该源的摘要校验。有条目但摘要不符时，又可用第一引用的 `source_pages_sha256` 放行。有效页集合为空时，页界检查也会跳过。应要求每个引用都匹配该源独立核验的摘要和页集合，再将卡片交给提示词或工具工作区。 [decision_hooks.py:1189](/tmp/decision_suite_review_20261207/dabstep_eval/decision_hooks.py:1189) · [decision_hooks.py:1208](/tmp/decision_suite_review_20261207/dabstep_eval/decision_hooks.py:1208) · [decision_hooks.py:2087](/tmp/decision_suite_review_20261207/dabstep_eval/decision_hooks.py:2087)

## 残留 P1（重要缺陷）

1. **Stage 3B 认可的合法别名会在卡片入口被拒。** 运行器允许题目源 ID 经 `doc_id_aliases` 匹配 DocJob 源。卡片仍携带 DocJob 的 ID，而提示词校验只查题目的原始 ID。即使两份文件字节完全相同，带已验证卡片的题目也会落成 `worker_error`。应将已验证的源映射传给卡片校验和工作区。 [run_decision_eval.py:1373](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1373) · [decision_hooks.py:1161](/tmp/decision_suite_review_20261207/dabstep_eval/decision_hooks.py:1161) · [decision_hooks.py:1202](/tmp/decision_suite_review_20261207/dabstep_eval/decision_hooks.py:1202)

2. **Stage 3B 续跑可跳过题目侧文件实算摘要。** 当题目和 DocJob 使用原本同内容的不同文件时，只要两条声明 SHA 相等，运行器就跳过题目侧读取。此后若题目副本被修改或删除，已有 QA 结果仍可直接复用。应在决定复用前校验题目侧文件的实际字节。 [run_decision_eval.py:1341](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1341) · [run_decision_eval.py:1376](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1376) · [run_decision_eval.py:1403](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:1403)

3. **单位等价答案仍可能得到不同分数。** 要求以十亿美元作答且 gold 为 `0` 时，裸 `0.005` 会在默认容差下判对，等价的 `0.005 billion USD` 会判错。容差在两条路径上使用了不同量纲。反向归一也缺失，官方 MMLongBench-Doc 有明确要求以百万美元给整数、金标却写 `300 million` 的样本，裸 `300` 会被判错。应在同一输出量纲下比较两侧数值和容差。 [benchmark_io.py:1819](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1819) · [benchmark_io.py:1849](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1849) · [MMLongBench-Doc 官方样本](https://huggingface.co/datasets/yubo2333/MMLongBench-Doc)

4. **畸形 HTTP usage 会让已收到错误响应的请求丢失结算。** 共用解析器直接调用 `int()`。错误体里有非数字计数时，转换异常可从控制或视觉异常处理分支再次抛出，留下仅有 `preparing` 的账本记录。视觉构建还会把内部 `TypeError` 当作参数兼容问题，再调用一次客户端。应保留已发送状态，将无效 usage 标为未知，并在发送前判断客户端签名。 [gemini_decision.py:333](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:333) · [gemini_decision.py:369](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:369) · [gemini_decision.py:1545](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:1545) · [prepare_benchmarks.py:2287](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2287)

5. **MMLongBench-Doc 混合模态在缺证据页时仍可验收通过。** `mixed_unmapped` 的证据页列表为空时，验收跳过至少命中一个证据页的要求，只检查该文档任意位置是否有缓存图。应拒绝缺少有效证据页的混合视觉样本，或明确标记为无法验收。 [prepare_benchmarks.py:1618](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1618) · [prepare_benchmarks.py:2183](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2183) · [prepare_benchmarks.py:2199](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2199)

## 残留 P2（轻微建议）

- **发送前中止仍计入 `http_attempts_total`。** 汇总只过滤 `queued_deadline_expired`。一个 `sent=False` 的 `aborted_before_send` 仍会同时增加中止数和 HTTP 尝试数。 [gemini_decision.py:493](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:493) · [gemini_decision.py:550](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:550)
- **无效视觉 manifest 遇到损坏缓存仍会抛异常。** 空快照结构已补齐，但验收收到 `ok=False` 后还会解析 `vision_cache.json`。若缓存也损坏，会抛 `JSONDecodeError`，丢失已有的 manifest 诊断。 [prepare_benchmarks.py:2072](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2072) · [prepare_benchmarks.py:2081](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2081)

两套 DABstep 产物的六个 JSONL 摘要均与各自 manifest 一致。每套均为 100 cases、100 golds、1 doc_job，批准 ID 完全匹配，八项源摘要声明与源码固定值一致。审查目录缺少官方原始源及旧回归测试，本环境的回环沙箱阻止了 pytest 启动，放行请求也未成功。 [Tier 1 manifest](/tmp/decision_suite_review_20261207/data/decision_benchmarks/tier1/dabstep_b2/manifest.json) · [Tier 2 manifest](/tmp/decision_suite_review_20261207/data/decision_benchmarks/tier2/dabstep_b2/manifest.json)

VERDICT: FAIL