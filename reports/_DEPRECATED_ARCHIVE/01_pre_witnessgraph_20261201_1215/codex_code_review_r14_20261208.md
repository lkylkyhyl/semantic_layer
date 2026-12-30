只读复核完成，未修改文件。两套 DABstep 产物均为 100 个批准样本、100 条一一对应的 gold 和 1 个 DocJob，六份 JSONL 的实算摘要均与 manifest 一致。Windows 52 项回归和 Linux 冒烟结果采用你提供的记录，本轮未重跑。

## 残留 P0（阻断级）

1. **FinanceBench 的下载来源仍可由未验真的元数据指定。** `doc_link` 从本地缓存读出后直接加入 `allowed_urls`。GitHub 下载失败时，其他来源的可解析 PDF 可以被接收，并以该 URL 写入 provenance。下载器也未校验重定向后的实际来源。单份字节解析已修复，但仍需用可信文档索引约束下载来源与文档身份。 [prepare_benchmarks.py:506](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:506) · [prepare_benchmarks.py:568](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:568) · [prepare_benchmarks.py:611](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:611) · [Python `urllib.request`](https://docs.python.org/3.12/library/urllib.request.html)
2. **目录校验仍与最终写入存在竞态。** POSIX 路径在 `cur.resolve()` 通过包含关系检查后，再次调用 `resolve()` 取得返回值。若目录在两次解析间被替换为外链，`dir_fd` 会固定到根外的真实目录。Windows 分支关闭临时文件句柄后，仍按路径执行 `os.replace()`。应从已固定的可信根逐段打开目标目录，并将创建、替换和清理都绑定到已核验目录。 [prepare_benchmarks.py:105](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:105) · [prepare_benchmarks.py:126](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:126) · [prepare_benchmarks.py:180](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:180)
3. **视觉缓存的旁路日志仍可写到输出根之外。** `vision_cache_errors.jsonl` 和 `vision_usage_events.jsonl` 仍直接按路径追加。已有叶文件软链时，错误记录或用量事件会写入链接目标。应将追加和尾行修复接入同一套目录约束。 [prepare_benchmarks.py:2998](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2998) · [prepare_benchmarks.py:3060](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:3060) · [gemini_decision.py:920](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:920)

## 残留 P1（重要缺陷）

1. **缺失或为 `null` 的必填 Token 仍被算作零用量。** 历史结算中 `provider_settled=true`、`prompt_tokens=null`、`output_tokens=5` 会被计为已结算的 `(0, 5)`。应要求已结算事件显式携带合法的输入和输出计数，仅对可选字段补零。 [gemini_decision.py:449](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:449)
2. **归因清理会吞掉以来源开头的整道题。** `According to the balance sheet, how many shares were outstanding in millions?` 清理后只剩 `?`。金标 `300` 因而拒绝等价答案 `300 million`。应单独处理前置归因，保留后续提问和单位。 [benchmark_io.py:1685](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1685)
3. **未被当前图表引用的坏缓存条目仍能通过预检并阻断 Stage 3A。** `verify_vision_cache()` 只校验当前图表命中的条目。旧子集遗留的 `ok=true` 条目若带 `confidence`，预检可以通过，但构建工作区收到完整缓存后会拒绝它。预检和运行器应校验同一批条目，或共同裁剪到当前引用集合。 [prepare_benchmarks.py:2713](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2713) · [run_decision_eval.py:484](/tmp/decision_suite_review_20261207/dabstep_eval/run_decision_eval.py:484) · [benchmark_io.py:975](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:975)
4. **证据来源字段冲突时仍可误通过。** 同一证据项同时声明 `doc_id=A` 和 `source_id=B` 时，准备与验收都取首个非空值，可能用允许的 A 掩盖未获准的 B。应规范化所有显式来源字段，并要求它们指向同一已核验文档。 [prepare_benchmarks.py:904](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:904) · [prepare_benchmarks.py:2837](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2837)

## 残留 P2（轻微建议）

无。

VERDICT: FAIL