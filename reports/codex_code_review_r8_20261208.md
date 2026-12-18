## 残留 P0（阻断级）

- **FinMMDocR 的索引读取仍绕过资产路径守卫。** OCR 和图片走受限解析，但 `test.json`、`test.jsonl` 直接调用 `read_text()`。索引链接指向资产目录外时仍会被跟随，冻结集路径守卫也未调用。应让索引和其他资产共用同一套路径校验。 [prepare_benchmarks.py:869](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:869) · [prepare_benchmarks.py:1087](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1087)

## 残留 P1（重要缺陷）

1. **Stage 3B 切换源别名会跳读或重复读取页内正文。** `read_page()` 用调用方传入的 ID 生成页眉，`search_text()` 返回实际源 ID。先用规范 ID 读第一页片段，再用搜索返回的 ID 续读时，同一个 `start_char` 会因页眉长度变化而指向不同字符。应让同一页的渲染和偏移使用统一 ID。 [benchmark_io.py:1192](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1192) · [benchmark_io.py:1220](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1220)

2. **评分仍会误判输出量纲。** 题目只在背景提到 `$3 million`、实际问机构数量时，兜底扫描会把 `million` 当作输出单位。未声明类型的 gold `100` 因此能让 `101` 按 1% 容差通过。反过来，百分比分支仍忽略题目文本，官方 MMLongBench-Doc 中询问百分比且 gold 为 `17.5` 的样本，会把 `17.5%` 换算为 `0.175` 后判错。应只从明确的输出要求确定量纲，并让百分比共用该规则。 [benchmark_io.py:1635](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1635) · [benchmark_io.py:1811](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1811) · [benchmark_io.py:1859](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1859) · [MMLongBench-Doc 官方样本](https://huggingface.co/datasets/yubo2333/MMLongBench-Doc)

3. **畸形 usage 仍可中断 HTTP 错误结算。** `isdigit()` 接受 `²`，`int()` 转换它会抛 `ValueError`。异常会从结算函数再次抛出，使已收到的 HTTP 错误留在 `preparing`。应在转换边界捕获异常，把用量记为未知，同时保留已发送状态。 [gemini_decision.py:323](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:323) · [gemini_decision.py:393](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:393) · [gemini_decision.py:1275](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:1275) · [Python 字符串文档](https://docs.python.org/3/library/stdtypes.html#str.isdigit)

4. **MMLongBench-Doc 可把无效标注误当成证据页。** 页码解析失败后会从任意文本提取数字。`unmapped (revision 2)` 会变成证据页 `[2]`，绕过隔离，只要第 2 页有缓存图就能通过验收。视觉样本应只接受能完整解析的正整数页码。 [prepare_benchmarks.py:269](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:269) · [prepare_benchmarks.py:1664](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1664) · [prepare_benchmarks.py:2253](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2253)

## 残留 P2（轻微建议）

- **HF 检查无法识别嵌套链接。** `resolve()` 已折叠整条链接链，随后检查最终对象是否为链接，无法识别中间跳转。应检查叶链接的直接目标。 [prepare_benchmarks.py:897](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:897) · [HF 缓存布局](https://huggingface.co/docs/huggingface_hub/guides/manage-cache#snapshots)
- **视觉缓存验收能报告损坏，构建命令仍无法恢复。** `build_shared_vision_cache()` 直接解析现存缓存。遇到坏 JSON 或非对象根时，按启动脚本提示重跑仍会失败。 [prepare_benchmarks.py:2141](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2141) · [prepare_benchmarks.py:2332](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2332) · [run_decision_suite.ps1:126](/tmp/decision_suite_review_20261207/run_decision_suite.ps1:126)

两套 DABstep 产物的六个 JSONL 摘要均匹配 manifest。每套均为 100 cases、100 golds、1 doc_job，批准 ID 和八项源摘要声明与源码一致。本环境的回环沙箱阻止了 pytest 启动，放行请求未成功，因此未独立复跑 Windows 的 45 项测试。 [Tier 1 manifest](/tmp/decision_suite_review_20261207/data/decision_benchmarks/tier1/dabstep_b2/manifest.json) · [Tier 2 manifest](/tmp/decision_suite_review_20261207/data/decision_benchmarks/tier2/dabstep_b2/manifest.json)

VERDICT: FAIL