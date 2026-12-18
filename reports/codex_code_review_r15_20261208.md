只读复核完成，未修改文件。两套 DABstep 产物均为 100 个批准样本、100 条一一对应的 gold 和 1 个 DocJob，六份 JSONL 的实算摘要均与 manifest 一致。Windows 53 项回归和 Linux 冒烟采用你提供的运行记录，本轮未重跑。

## 残留 P0（阻断级）

1. **FinanceBench 重读 QA 缓存时未校验已记录的摘要。** 首次下载会写入 `qa_sha256` 和 `qa_url`，后续却直接解析本地文件。修改已有缓存中的问题或金标后重跑，只要引用的 PDF 有效，修改后的样本就会进入新 manifest。应在解析前按可信来源校验 QA 字节，失败时重下或拒绝。 [prepare_benchmarks.py:857](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:857) · [prepare_benchmarks.py:877](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:877)
2. **POSIX 根目录在固定句柄前仍可被调换。** 两套目录助手先检查 `confine_root`，随后调用 `resolve()`，最后才打开根。如果根在检查后被换成指向外部的软链，`resolve()` 会返回外部真实路径，后续 `O_NOFOLLOW` 遍历仍可成功。应从可信起点逐段无跟随地打开原始根路径，再在该句柄下创建和写入。 [prepare_benchmarks.py:176](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:176) · [gemini_decision.py:401](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:401)
3. **迟到用量仍有两条路径绕过目录约束。** `late_speculative_usage.jsonl` 仍用普通 `open(..., "a")`，会跟随已有叶软链。Gemini 请求也只绑定日志路径，客户端切换阶段后，旧请求结算时会丢掉原来的 `confine_root`。应让迟到追加使用受约束的写入，并在提交时同时绑定日志路径和根。 [decision_hooks.py:409](/tmp/decision_suite_review_20261207/dabstep_eval/decision_hooks.py:409) · [gemini_decision.py:1445](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:1445) · [gemini_decision.py:1959](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:1959)

## 残留 P1（重要缺陷）

1. **POSIX 日志追加可被无读端 FIFO 卡死。** `vision_cache_errors.jsonl` 或 `.corrupt.bak` 若是 FIFO，写端会在 `fstat()` 检查文件类型前阻塞。应打开时加入 `O_NONBLOCK`，并保留同一 fd 的普通文件检查。 [prepare_benchmarks.py:382](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:382) · [gemini_decision.py:640](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:640) · [Linux fifo(7)](https://man7.org/linux/man-pages/man7/fifo.7.html)
2. **并发尾修复可丢弃已经追加的结算。** 锁仅作用于单个客户端实例。两个进程构建同一视觉缓存时，A 可在读取旧账本后暂停，B 完成修复并追加结算，A 再用旧快照替换主日志，导致 B 的记录丢失。应以跨进程锁覆盖读取、修复和追加。 [gemini_decision.py:615](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:615) · [gemini_decision.py:681](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:681) · [gemini_decision.py:1445](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:1445)
3. **同句归因之后的显式单位仍会被删掉。** `How many shares were outstanding, according to the balance sheet, expressed in millions?` 会被清理成 `How many shares were outstanding?`，导致金标 `300` 拒绝正确的 `300 million`。应限制归因匹配范围，保留其后的作答格式子句。 [benchmark_io.py:1689](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1689)
4. **非布尔结算标志仍能进入已结算统计。** `provider_settled="false"` 经 `bool()` 后为真，只要计数合法就会被计作已结算。应要求 JSON 布尔值 `true`，把其他类型记为未知用量。 [gemini_decision.py:961](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:961) · [gemini_decision.py:981](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:981)
5. **新增回归在 Linux 完整 pytest 中会在软链断言处失败。** 用例只 mock 了叶路径的 Python 软链判断，未创建实际软链。POSIX 分支直接调用 `os.open(..., O_CREAT | O_NOFOLLOW)`，于是成功创建普通文件，`pytest.raises` 失败。POSIX 用例应使用真实临时软链，或在系统调用边界模拟 `ELOOP`。 [test_decision_suite.py:5134](/tmp/decision_suite_review_20261207/tests/test_decision_suite.py:5134) · [prepare_benchmarks.py:378](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:378)

## 残留 P2（轻微建议）

- 证据来源字段显式传入 `null` 时仍会退回默认源，与拒绝非字符串显式值的约定不一致。应仅在字段缺省时使用默认源。 [prepare_benchmarks.py:1204](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1204)

VERDICT: FAIL