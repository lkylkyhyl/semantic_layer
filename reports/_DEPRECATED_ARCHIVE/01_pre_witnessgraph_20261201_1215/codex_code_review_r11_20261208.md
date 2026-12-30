两套 DABstep 产物均核对通过。每套均为 100 个 case、100 个一一对应的 gold 和 1 个 DocJob。六份 JSONL 的实算摘要、批准样本成员和八项官方源摘要声明均一致。当前环境的沙箱启动失败，pytest 重跑审批也未成功，49 项通过为你方 Windows 运行结果。

## 残留 P0（阻断级）

1. **POSIX 单句柄读取仍可能越出已核验根目录。** 首次打开资产根或 HF 仓库目录时使用完整绝对路径。`O_NOFOLLOW` 只约束该次调用的末级组件，祖先目录在核验后被替换时，后续 `dir_fd` 遍历会从错误目录开始。应从可信目录句柄逐级无跟随打开并固定根句柄。现有回归直接模拟 `os.open()` 抛出 `ELOOP`，未检验这个边界。 [prepare_benchmarks.py:1060](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1060) · [test_decision_suite.py:4349](/tmp/decision_suite_review_20261207/tests/test_decision_suite.py:4349) · [Linux open(2)](https://man7.org/linux/man-pages/man2/open.2.html)
2. **FinMMDocR 可把污染的解析缓存重新签进 manifest。** 缓存只凭自身声明的 `content_sha256` 和页数决定复用。如果 `pages[].text` 被改写而这两个字段保持原值，准备流程会发布改写后文件的新 SHA，后续完整性校验照样通过。应将缓存与本次从已核验资产生成的完整 JSON 比较，并用同一份核验字节计算发布摘要。 [prepare_benchmarks.py:1439](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1439)

## 残留 P1（重要缺陷）

1. **POSIX 读取可在普通文件检查前永久阻塞。** 根内资产若是没有写端的 FIFO，阻塞式 `os.open()` 无法走到后面的 `fstat()`。叶文件应以 `O_NONBLOCK` 打开，再用同一 fd 检查文件类型。 [prepare_benchmarks.py:1062](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:1062) · [Linux fifo(7)](https://man7.org/linux/man-pages/man7/fifo.7.html)
2. **FinMMDocR 证据解析丢弃来源。** 证据项 `{"doc_id":"B","page":1}` 被压成页码 `1`。若题目只允许 A，验收仍可用 A 的第 1 页计入视觉覆盖。应保留来源、页码和模态，并按当前题的允许源及已核验别名逐项校验。 [prepare_benchmarks.py:745](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:745) · [prepare_benchmarks.py:2515](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2515)
3. **固定输出量纲的题仍会误收百分比。** 要求以百万股作答、金标为 `0.175` 时，`17.5%` 会进入比例分支并被判对。百分比转换前应先检查已确定的输出量纲。 [benchmark_io.py:1933](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1933) · [benchmark_io.py:1964](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1964)
4. **百分点题会拒绝带正确单位的答案。** 题目已识别为百分点输出，金标为 `17.5` 时，`17.5 percentage points` 仍因数值解析器缺少该单位而被判错。应将百分点后缀纳入解析并直接按百分点比较。 [benchmark_io.py:180](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:180) · [benchmark_io.py:1871](/tmp/decision_suite_review_20261207/dabstep_eval/benchmark_io.py:1871)
5. **畸形 Token 计数可中断汇总。** 解析器接受任意大小的非负整数。数百位的计数可以被标为已结算并写入账本，随后已知费率分支在浮点换算时抛出 `OverflowError`。应在入账前限制计数范围，并将旧账本中的越界记录标为用量未知。 [gemini_decision.py:324](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:324) · [gemini_decision.py:588](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:588)

## 残留 P2（轻微建议）

1. **损坏缓存备份的异常边界过宽。** 非对象缓存的备份操作位于解析 `try` 内，写盘失败会被捕获并触发第二次备份，第一次还可能留下空文件或半写文件。应单独捕获解码及解析异常，并在备份失败时清理未完成文件。 [prepare_benchmarks.py:2649](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2649) · [prepare_benchmarks.py:2685](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:2685)

VERDICT: FAIL