两套 DABstep 产物的摘要、100 个批准样本、case 与 gold 的一一对应关系，以及八项源摘要声明均核对通过。本环境的 pytest 因沙箱启动失败而未能执行，重跑审批也未成功。50 项通过是你方 Windows 的验证结果。

## 残留 P0（阻断级）

1. **FinanceBench 和 MMLongBench 仍会给被污染的解析缓存重新签发摘要。** 两个适配器用缓存内部声明的 PDF 摘要、页数和解析器版本决定是否复用。保留这些字段、改写 `pages[].text` 后重跑 prepare，修改后的内容会被写入新 manifest 的信任链。应从可信 PDF 重建，或以独立保存的解析产物摘要验真后再复用。 [prepare_benchmarks.py:488](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:488) · [prepare_benchmarks.py:588](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:588) · [prepare_benchmarks.py:1912](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1912)
2. **FinMMDocR 图片物化可覆盖输出目录之外的文件。** 输入文件的句柄校验已接通，但图片输出仍通过 `save()` 或 `write_bytes()` 直接写目标。如果已有输出图片是指向外部文件的软链，重跑会打开并覆盖链接目标。应在已核验的输出目录内生成临时文件，再原子替换目录项，并从实际写入的字节计算图片摘要。 [prepare_benchmarks.py:1347](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1347) · [prepare_benchmarks.py:1362](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1362) · [Python `Path.write_bytes`](https://docs.python.org/3.12/library/pathlib.html#pathlib.Path.write_bytes)

## 残留 P1（重要缺陷）

1. **历史账本在校验 Token 前就进行合并。** 同一 `attempt_id` 有准备记录和结算记录时，合并逻辑先执行 `int()`。历史计数为 `1e309` 会在边界检查前抛出 `OverflowError`，小数计数则可能被截断后误作有效用量。应逐条验证事件再合并，保留已验真的结算。新增测试只覆盖单条历史记录。 [gemini_decision.py:449](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:449) · [gemini_decision.py:585](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:585) · [test_decision_suite.py:4657](/tmp/decision_suite_review_20261207/tests/test_decision_suite.py:4657)
2. **视觉验收仍允许来源被替换。** 验收直接信任 manifest 的 `doc_id_aliases`，未经内容等价校验即可把未获准的 B 映射到 A。`evidence_pages` 对象中的 `source_id` 也会被忽略，回退到当前题文档。应统一解析全部来源字段，并且只用已验真的别名匹配当前题允许源。 [prepare_benchmarks.py:2493](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2493) · [prepare_benchmarks.py:2591](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2591) · [prepare_benchmarks.py:2632](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2632)
3. **`pp` 在答案和输出要求中的识别不一致。** 指南为 `Answer in pp`、金标为 `17.5` 时，`1750 pp` 会按比率除以 100 后被判对，正确的 `17.5 pp` 反而被判错。答案解析和输出量纲推断应共用百分点单位定义。 [benchmark_io.py:1457](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1457) · [benchmark_io.py:1732](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1732) · [benchmark_io.py:1964](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1964)
4. **同句明确指定的数量单位仍会被计数默认规则吞掉。** `How many shares were outstanding in millions?` 会在检查 `in millions` 前提前返回。金标 `300` 因而拒绝等价的 `300 million`。应先识别提问子句中的明确输出单位，再应用裸计数默认规则。 [benchmark_io.py:1709](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1709)
5. **部分坏视觉缓存已无法自动重建。** 缩窄异常范围后，Python 3.12 解析超长整数引发的 `ValueError` 会直接退出构建。可解码但超出浮点范围的 `interval` 整数也会在条目校验中抛出 `OverflowError`。应将解码失败交给备份分支，将越界条目判为未命中。 [prepare_benchmarks.py:2459](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2459) · [prepare_benchmarks.py:2771](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2771) · [Python JSON 解码文档](https://docs.python.org/3.12/library/json.html#json.loads)

## 残留 P2（轻微建议）

- 新增 POSIX 测试模拟了 `open()` 和 `fstat()`。可补一条 Linux 实际 FIFO 用例，给读取设置测试超时，直接验证无写端时立即返回。 [test_decision_suite.py:4505](/tmp/decision_suite_review_20261207/tests/test_decision_suite.py:4505)

VERDICT: FAIL