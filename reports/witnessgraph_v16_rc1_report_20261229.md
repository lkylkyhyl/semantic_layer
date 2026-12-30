# WitnessGraph v1.6 RC1 · 27B 全量验收报告 / Full acceptance report

2026-12-29 · Asia/Shanghai · `feat/v16-wave3` · `9b3f75b10961e0878933c3d570c30abd9ccd2060`

## 结论 / Decision

**五步验收已完成。建议保留 RC1，暂缓全面替换。** RC1 在 OB-109 和严格非开发集 OB-91 上均领先三个对照。与归档 v1.5 相比，OB-91 主分提高 0.014011，Burr-38 映射宏 F1 降低 0.013218，DABstep 少答对 5 题。T2-149 预测组答对 102 题，较 v1.5 多 8 题，然而同轮无本体组已答对 99 题。预测本体净多答对 3 题，计入相关构建后比同轮无本体多用 2,526,419 个词元。现有证据不足以支持在所有任务上切换版本。

**All five steps are verified. Keep RC1 as a candidate and defer a general rollout.** RC1 led all three controls on both OB-109 and the strict OB-91 split. Against archived v1.5 it gained 0.014011 on OB-91, lost 0.013218 in Burr-38 Mapping macro F1 and answered five fewer DABstep tasks correctly. T2-149 had 102 correct predictions, eight more than v1.5. The same-run no-ontology control already answered 99 correctly. The net gain of three answers cost 2,526,419 additional tokens including the relevant builds. The evidence supports a narrower claim about OB construction quality.

最终评分集中，未解决的基础设施错误为零。T2 首轮遇到 13 次请求中断，全部在评分前按原协议恢复。下文单列中断成本和对结论的影响。没有使用验收结果重新调参。

The scored set has zero unresolved infrastructure errors. The first T2 attempt had 13 interrupted jobs. All were resumed under the original protocol before scoring. Their costs and sensitivity are reported separately. Acceptance results were never used for further tuning.

## 如何读表 / Reading the results

同一划分的各版本使用相同评测对象。OB 的两列为组等权 Objective 和逐库均分，Burr 为映射和名称宏 F1，DABstep 为官方准确率和答对题数，T2 为预测本体得分及其相对同轮无本体的增益（百分点）。DABstep 包括一次上下文构建。T2 只计预测组答题，复用已计入 OB 的本体。秒数是逐项累计，含并发重叠。词元为输入加输出。差值在舍入前计算。

Each comparison uses matched units. The two result columns give group and lake means for OB, Mapping and Name macro F1 for Burr, official accuracy and correct count for DABstep, and predicted score and gain over the same run’s no-ontology arm in percentage points for T2. DABstep includes one context build. T2 charges predicted answering only, reusing ontologies counted in OB. Task seconds overlap under concurrency. Tokens include input and output. Differences use unrounded values.

v1.4 启用了神经网络和决策阶段，调用量沿用原构建计数，额外单列的决策调用不重复计入。B0 是归档的 `skip_det` 构建对照，没有匹配的 DABstep 或 T2 结果。另一项 M2 评测使用了不同的上游输入。v1.4 的部分 T2 临时文件在评分后有变动，全量仅采用归档汇总中的调用和整数秒数。破折号代表无可核验数据。

v1.4 used neural and decision stages. Build calls follow the archived counter, excluding separately reported decision calls. B0 is the archived `skip_det` build control. There is no matched DABstep or T2 run. A separate M2 experiment used different upstream inputs. Some v1.4 T2 files changed after grading. Only the archived full-set calls and whole seconds are usable for its T2 costs. A dash marks missing evidence.

| Split | Run | Score | Second | Task s | Calls | Tokens |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| OB-109 | v1.4 | 0.371118 | 0.414394 | 3489.218 | 4296 | 2750016 |
| OB-109 | v1.5 | 0.371863 | 0.414092 | 2745.302 | 1468 | 823618 |
| OB-109 | B0 | 0.370127 | 0.415239 | 3489.006 | 2568 | 1298412 |
| OB-109 | RC1 | 0.393402 | 0.424440 | 2983.114 | 1271 | 692561 |
| OB-91 | v1.4 | 0.462100 | 0.440066 | 2348.926 | 3235 | 2030974 |
| OB-91 | v1.5 | 0.460396 | 0.439341 | 1685.307 | 1086 | 571888 |
| OB-91 | B0 | 0.460520 | 0.441275 | 2304.377 | 1884 | 915908 |
| OB-91 | RC1 | 0.474407 | 0.444571 | 1967.823 | 964 | 496042 |
| Burr-58 | v1.4 | 0.762167 | 0.573129 | 761.060 | 1131 | 976294 |
| Burr-58 | v1.5 | 0.766766 | 0.586971 | 496.116 | 268 | 233619 |
| Burr-58 | B0 | 0.768421 | 0.584622 | 579.657 | 593 | 462643 |
| Burr-58 | RC1 | 0.763481 | 0.602128 | 324.582 | 160 | 125652 |
| Burr-38 | v1.4 | 0.779274 | 0.620474 | 143.180 | 192 | 119002 |
| Burr-38 | v1.5 | 0.783361 | 0.639729 | 99.335 | 39 | 28739 |
| Burr-38 | B0 | 0.789758 | 0.638016 | 121.413 | 123 | 60977 |
| Burr-38 | RC1 | 0.770142 | 0.637034 | 75.973 | 37 | 26786 |
| DABstep-200 | v1.4 | 0.425000 | 85 | 7338.595 | 1948 | 19824724 |
| DABstep-200 | v1.5 | 0.430000 | 86 | 13297.643 | 1977 | 20176334 |
| DABstep-200 | B0 | — | — | — | — | — |
| DABstep-200 | RC1 | 0.405000 | 81 | 19521.547 | 2000 | 20911882 |
| T2-311 | v1.4 | 0.631150 | +9.179 | 9468.000 | 1926 | — |
| T2-311 | v1.5 | 0.608878 | +6.274 | 13115.150 | 1929 | 9505264 |
| T2-311 | B0 | — | — | — | — | — |
| T2-311 | RC1 | 0.620579 | +1.346 | 23914.790 | 2045 | 12630957 |
| T2-149 | v1.4 | 0.637584 | +8.054 | — | — | — |
| T2-149 | v1.5 | 0.630872 | +7.383 | 5724.570 | 860 | 3303750 |
| T2-149 | B0 | — | — | — | — | — |
| T2-149 | RC1 | 0.684564 | +2.013 | 8480.550 | 971 | 5290814 |

## 构建评测 / Ontology construction

**OntologyBench T1**　OB-99 与 RelBench-10 的独立官方得分为 0.359 和 0.497。合并按三位小数的逐库 CSV 计算。四组分别有 83、10、6、10 库。剔除 18 个开发库后，三个非空组为 75、6、10 库。全量与非开发集的权重不同，应在同一划分内比较版本。

合并主分较 v1.5 提高 0.021539，其中开发库占增幅的 54.45%。OB-91 主分提高 0.014011，逐库均分只提高 0.005231，逐库为 39 胜、10 平、42 负。RelBench 占非开发组等权增幅的 81.13%。去掉 RelBench 的 OB-81 主分从 0.458893 升至 0.462860。关系和语义连接得分改善，约束得分从 0.234180 降至 0.212269。

OB-99 and RelBench-10 scored 0.359 and 0.497 in their official standalone reports. The merge uses three-decimal per-lake CSV scores. There are four equally weighted groups of 83, 10, 6 and 10 lakes. Removing 18 development lakes leaves three populated groups of 75, 6 and 10. Compare versions within each split because the weights change.

The merged primary score rose by 0.021539 over v1.5. Development lakes accounted for 54.45% of that increase. On OB-91, the group mean rose by 0.014011 and the lake mean by 0.005231, with 39 wins, 10 ties and 42 losses. RelBench supplied 81.13% of the non-development group gain. Excluding it, OB-81 rose from 0.458893 to 0.462860. Relations and semantic joins improved on OB-91 while constraints fell from 0.234180 to 0.212269.

**Burr**　相对 v1.5，全量映射分下降 0.003284，名称分提高 0.015157。剔除 20 个开发场景后，名称分下降 0.002695。四个真实场景的映射分由 0.483275 升至 0.510475，全部属于开发集。Burr-38 映射分低于三个对照，较 v1.5 下降 0.013218。35 个场景持平，另三个分别变化 +0.0667、−0.4000、−0.1690。两处下降都伴随额外的类别和关系预测。关系 F1 从 0.777339 降至 0.745761，类别 F1 从 0.808232 降至 0.800150，属性 F1 持平。

Full-set Mapping fell by 0.003284 and Name rose by 0.015157 against v1.5. Name fell by 0.002695 after removing 20 development scenarios. Mapping on the four real-world scenarios rose from 0.483275 to 0.510475. All four belong to development. Burr-38 Mapping trailed all three controls and lost 0.013218 against v1.5. Of 38 scenarios, 35 tied and three changed by +0.0667, −0.4000 and −0.1690. Both losses coincided with extra predicted classes and relations. Relation F1 fell from 0.777339 to 0.745761 and class F1 from 0.808232 to 0.800150. Attribute F1 held steady.

[构建分项、逐库配对和延迟分位数 / Components, paired builds and latency percentiles](BUILD_COMPARISONS.md) · [官方合并 / Official merge](ob109/summary.json)

## DABstep 公开题 / DABstep public tasks

同一批公开题中，RC1 较 v1.5 为 23 胜、149 平、28 负，净少答对 5 题。简单题持平，困难题从 60 题降至 55 题。相对 v1.4 净少 4 题。与 v1.5 的双侧精确配对检验 p = 0.576，单次评测不足以确认差距会稳定复现。官方评分和提取后复核各有 81 题正确，其中 80 题一致。全部 200 题都计入分母。

On the same public tasks RC1 won 23, tied 149 and lost 28 against v1.5. All five net losses came from hard questions, which fell from 60 to 55 correct. Easy accuracy was unchanged. RC1 also lost four correct answers against v1.4. The two-sided exact paired test against v1.5 gave p = 0.576, leaving uncertainty about replication. The official grader and the extracted-answer check each counted 81 correct, agreeing on 80 of those. All 200 tasks remain in the denominator.

| Run | Easy / 34 | Hard / 166 | Forced final | Solver errors | Tool-affected tasks | Solver P50 s | Solver P95 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v1.4 | 28 | 57 | 112 | 1 | 47 | 31.600 | 78.970 |
| v1.5 | 26 | 60 | 116 | 0 | 59 | 55.295 | 146.530 |
| RC1 | 26 | 55 | 121 | 0 | 56 | 78.215 | 224.980 |

RC1 有 56 题出现共 88 次工具异常，求解器失败为零。上下文查询重放匹配 190 次，收到 846 个请求项中的 845 个。与 v1.5 相比，求解器依赖中的 `runtime/catalog.py` 有变化。v1.4 有一次收尾调用失败，按答错保留。v1.4 的另一快照中有 18 条记录不属于评分样本。

RC1 recorded 88 tool errors across 56 tasks and zero solver failures. Context replay matched all 190 events and confirmed delivery of 845 of 846 requested roots. The solver dependency `runtime/catalog.py` changed since v1.5. One v1.4 final-call failure counts as incorrect. Another 18 records under a different v1.4 snapshot were outside the scored run.

[同题胜负与收尾轮 / Matched outcomes and final turns](DAB_PAIRS.md) · [问答成本与各分组 / QA costs and subgroups](QA_COMPARISONS.md)

## OntologyBench T2 · 预测分与本体增益 / Scores and ontology gain

每题都运行无本体（none）、预测本体（pred）和金标本体（gold）三种条件，分数包含部分得分。311 题来自 94 库，移除开发库的 162 题后剩下 77 库的 149 题。N 表示题数，pp 表示百分点。下表给出 RC1 的得分及其相对归档 v1.5 的变化。增益为同轮 pred 减 none。开发与非开发按库划分，分组只用于解释结果。

Each question ran with no ontology, the predicted ontology and the gold ontology. Scores include partial credit. The 311 questions span 94 lakes. Removing 162 questions on development lakes leaves 149 questions on 77 lakes. N counts questions. Gain is pred minus none in the same run. The following table shows RC1 scores and changes from archived v1.5 in percentage points (pp). Subgroups are descriptive and assigned by lake.

| Lakes | Source | N | None | Pred | Gold | Gain pp | Δ pred pp | Δ gain pp |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Non-dev | bi-bench | 87 | 0.6897 | 0.6782 | 0.7471 | -1.149 | +4.598 | -2.299 |
| Non-dev | fdabench | 62 | 0.6290 | 0.6935 | 0.6935 | +6.452 | +6.452 | -9.677 |
| Non-dev | Total | 149 | 0.6644 | 0.6846 | 0.7248 | +2.013 | +5.369 | -5.369 |
| Dev | bi-bench | 7 | 0.7143 | 0.7143 | 0.8571 | +0.000 | +14.286 | +0.000 |
| Dev | fdabench | 56 | 0.6607 | 0.7321 | 0.8036 | +7.143 | +3.571 | -1.786 |
| Dev | kramabench | 99 | 0.4830 | 0.4545 | 0.6680 | -2.843 | -7.435 | -6.392 |
| Dev | Total | 162 | 0.5544 | 0.5617 | 0.7230 | +0.732 | -2.692 | -4.523 |
| All | Total | 311 | 0.6071 | 0.6206 | 0.7239 | +1.346 | +1.170 | -4.928 |

**非开发集。** 相对无本体，预测组在 87 道 BI 题上净少答对 1 题，在 62 道 FDA 题上净多答对 4 题。逐题比较共 19 胜、114 平、16 负。两组均作答的 128 题上总分相同。仅预测组作答的 10 题贡献 7 分，仅无本体组作答的 7 题贡献 4 分。另有 4 题均未作答。净多答对的 3 题全部来自作答覆盖差异。

**Non-development questions.** Against none, pred lost one net correct answer on 87 BI questions and gained four on 62 FDA questions. There were 19 wins, 114 ties and 16 losses. Total scores tied on the 128 questions answered in both arms. The ten pred-only answers earned seven points and the seven none-only answers earned four. Both missed four questions. Coverage accounts for the entire three-point difference.

**全量。** 预测组相对无本体为 37 胜、241 平、33 负。两组均作答的 245 题贡献 −0.632 个百分点，只在一组作答的题合计贡献 +1.977 个百分点。金标本体为 0.723894。全量预测分高于 v1.5，仍低于 v1.4。无本体、金标两组均比两个归档版本得分高。

**Full set.** Pred won 37, tied 241 and lost 33 against none. The 245 questions answered in both arms contributed −0.632 pp. Questions answered in only one arm contributed +1.977 pp. Gold scored 0.723894. Pred finished above v1.5 and below v1.4. Both none and gold outscored their counterparts in both archives.

### 跨版本分解 / Changes across versions

预测分变化等于无本体分变化加上增益变化。全量预测分较 v1.5 提高 1.170 个百分点，无本体提高 6.099 个百分点，同轮增益缩小 4.928 个百分点。控制器在 v1.5 归档之后、v1.6 开发之前已改变。三组同时变化，跨版本分差不能单独归因于构建算法。

The change in pred equals the change in none plus the change in gain, before rounding. Against v1.5 on all questions, pred rose 1.170 pp and none rose 6.099 pp, leaving a 4.928 pp decline in gain. The controller changed after the v1.5 archive and before v1.6 development. All three arms moved, limiting attribution to the construction algorithm.

| N | Pair | Δ none pp | Δ gain pp | Δ pred pp | Δ gold pp |
| --- | --- | ---: | ---: | ---: | ---: |
| 311 | RC1 − v1.4 | +6.776 | -7.833 | -1.057 | +4.303 |
| 311 | RC1 − v1.5 | +6.099 | -4.928 | +1.170 | +4.331 |
| 149 | RC1 − v1.4 | +10.738 | -6.040 | +4.698 | +7.383 |
| 149 | RC1 − v1.5 | +10.738 | -5.369 | +5.369 | +6.040 |
| 162 | RC1 − v1.4 | +3.132 | -9.483 | -6.350 | +1.471 |
| 162 | RC1 − v1.5 | +1.831 | -4.523 | -2.692 | +2.759 |

官方全量配对置换检验使用 10,000 次随机交换，预测组对无本体的 p = 0.6054。非开发集的探索性检验 p = 0.7367。若按库整体交换，两者分别为 0.6770 和 0.8386。逐次去掉一个库时，非开发集增益介于 −2.308 和 +3.401 个百分点。预测组跨版本对 v1.5 的逐题检验分别为 0.6773 和 0.2940。一次运行尚不能确认预测本体带来稳定增益。

The official paired permutation test used 10,000 random swaps and gave p = 0.6054 for pred versus none. The exploratory non-development test gave p = 0.7367. Swapping whole lakes yielded 0.6770 and 0.8386 respectively. Dropping one lake at a time gave a non-development gain from −2.308 to +3.401 pp. Exploratory question-level tests for pred versus v1.5 pred gave 0.6773 and 0.2940. A single run provides little evidence of a reliable gain from the predicted ontology.

[官方配对结果 / Official paired report](ob_t2_311/official_paired_report.txt) · [配对检验 / Paired tests](cycle12-t2-complete.json) · [交付与覆盖 / Delivery and coverage](T2_DELIVERY.md)

## 耗时与成本 / Time and cost

从首项启动到最后一项退出共 4 小时 33 分 19 秒，包含评分、复核间隔和 T2 恢复。表中列出各步实际经过秒数。v1.5 的 OB-99 使用缓存重评分，RelBench 首轮子进程曾中止。“Last s”为 v1.5 最后一次尝试。服务器负载、并发和中断均会影响耗时。

Elapsed time from first start through final exit was 4 h 33 min 19 s, including scoring, gaps between stages and T2 recovery. The table gives wall time in seconds. The v1.5 OB-99 rescore reused builds and the original RelBench worker was interrupted. Last s covers the last v1.5 attempt. Load, concurrency and interruptions affect these comparisons.

| Stage | v1.5 starts | v1.5 s | Last s | RC1 s | Readback s | Δ s |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Burr-58 | 1 | 571 | 571 | 403 | 0 | -168 |
| OB-99 | 2 | 3694 | 382 | 2928 | 2 | -766 |
| RelBench-10 | 2 | 1644 | 356 | 951 | 1 | -693 |
| DABstep-200 | 1 | 3495 | 3495 | 5031 | 0 | +1536 |
| T2-311 × 3 | 1 | 3883 | 3883 | 7083 | 0 | +3200 |

- **构建。** 与 v1.5 相比，OB-109 调用减少 13.42%，词元减少 15.91%，累计耗时增加 8.66%。82 个库更快，但一个 RelBench 库增加了 472.193 秒。Burr-58 调用从 268 减至 160 次，词元减少 46.21%。其中非开发集仅节省 2 次调用。
- **问答。** 预测本体每个出题库只构建一次。T2-311 的构建加答题从 10,245,648 增至 13,251,055 词元（+29.33%），调用从 3,226 减至 3,166。T2-149 从 3,797,400 增至 5,718,689 词元（+50.59%），调用从 1,784 增至 1,793。单看非开发集答题，138 题用量增加，新增 1,987,064 个词元中有 1,981,600 个为输入。DABstep 含上下文的累计耗时增加 46.80%。
- **总计。** 将 Burr、OB、DABstep 与 T2 预测组合计，本体只计一次，调用从 5,642 降至 5,476，词元从 30,738,835 增至 34,361,052。若计入 T2 全部三组，评分工作共 9,756 次调用、52,719,633 个词元。再计入中断，共 9,800 次调用、52,923,213 个已记录词元、90,975.194 累计任务秒。

- **Construction.** Versus v1.5, OB-109 used 13.42% fewer calls and 15.91% fewer tokens while cumulative build time increased 8.66%. Although 82 lakes built faster, one RelBench lake added 472.193 s. Burr-58 calls fell from 268 to 160 and tokens fell 46.21%. Only two calls were saved outside development.
- **Question answering.** Counting each represented lake once, predicted construction plus QA rose from 10,245,648 to 13,251,055 tokens on T2-311 (+29.33%), while calls fell from 3,226 to 3,166. T2-149 rose from 3,797,400 to 5,718,689 tokens (+50.59%) and from 1,784 to 1,793 calls. For answering alone, 138 non-development questions used more tokens. Input accounted for 1,981,600 of the 1,987,064 extra tokens. DABstep cumulative time including context rose 46.80%.
- **Total.** Counting Burr, OB, DABstep and predicted T2 with no duplicate builds, calls fell from 5,642 to 5,476 and tokens rose from 30,738,835 to 34,361,052. With all three T2 arms, graded work used 9,756 calls and 52,719,633 tokens. Including interruptions brings the totals to 9,800 calls, 52,923,213 recorded tokens and 90,975.194 cumulative task seconds.

[总账与时间线 / Cost and time ledger](ACCEPTANCE_COSTS.md) · [构建加问答 / T2 end-to-end costs](T2_COSTS.md) · [非开发集用量分解 / Non-development usage](T2_NONDEV_USAGE.md)

## 请求中断与评分完整性 / Interruptions and grading integrity

首轮的 11 次 HTTP 502 和 2 次请求超时全部发生在开发库的 KramaBench 题中，分别涉及无本体 6 条、预测 5 条、金标 2 条。程序在评分前退出，保存失败记录后用相同命令恢复。920 条已完成记录逐字节不变。恢复的 13 条中，5 条成功交付，6 条预算耗尽，2 条末轮工具失败。中断额外使用 44 次客户端调用，记录输入 194,025、输出 9,555 个词元，累计 2,890.76 任务秒。客户端内部重试次数以及没有返回用量的请求实际消耗未知。

The first attempt saw 11 HTTP 502 errors and two request timeouts, all on KramaBench questions from development lakes. Six jobs used none, five pred and two gold. The runner stopped before grading. The recovery process saved the interrupted records and resumed with the same command. All 920 completed records were byte-identical. Of 13 resumed jobs, five delivered, six exhausted their budget and two ended with a tool failure. Interrupted work added 44 client calls, 194,025 reported input tokens, 9,555 output tokens and 2,890.76 task seconds. Internal HTTP attempts and any unreported usage remain unknown.

| Attempt | PID | Start | End | Elapsed s | Interrupted jobs |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | 3040487 | 2026-12-29T10:47:37+08:00 | 2026-12-29T12:39:29+08:00 | 6712 | 13 |
| 2 | 4112149 | 2026-12-29T12:39:43+08:00 | 2026-12-29T12:45:40+08:00 | 357 | 0 |

固定其他题得分，让补跑任务得分在 0 到 1 间任取，全量 pred − none 的极端范围为 −0.2733 至 +3.2637 个百分点，可能变号。该范围反映补跑敏感性，没有概率含义。非开发集 447 条记录全部匹配评分前的哈希，增益固定为 +2.0134 个百分点。

Allowing every resumed job to score anywhere from zero to one, with all other scores fixed, gives a full-set pred minus none range of −0.2733 to +3.2637 pp. The sign can change. This is a sensitivity range with no probability interpretation. All 447 non-development records matched their pre-grading hashes, leaving their gain fixed at +2.0134 pp.

最终 933 条记录全部通过输入摘要、调用轨迹、交付检查和官方评分核对。814 条交付，81 条预算耗尽，5 条格式无效，33 条末轮工具失败。119 条未交付均按零分保留。5,669 次隔离执行中，492 次退出码为 1，12 次触及 45 秒工具上限。另有 47 次参数解析失败而未执行。模型请求失败、隔离失败和资源异常复核标记均为零。控制器使用 Landlock 并禁用网络，未做事后命令行审计，原样保留 `audit_clean=null`、`post_hoc_audit=not_run`。

All 933 final records passed checks of input digests, call traces, delivery and official grades. Of these, 814 delivered, 81 exhausted the budget, five had invalid formats and 33 ended with tool failures. All 119 non-deliveries retained zero scores. Across 5,669 isolated executions, 492 exited with code 1 and 12 hit the 45-second tool limit. Another 47 calls failed argument parsing before execution. The final traces had zero failed model requests, isolation failures or resource review flags. The controller enforced Landlock with network access denied. It ran no post-hoc CLI audit, preserving `audit_clean=null` and `post_hoc_audit=not_run`.

[中断敏感性 / Sensitivity](T2_INTERRUPTION_AUDIT.md) · [首轮记录 / First attempt](cycle18-attempt-1.json) · [恢复核验 / Recovery checks](cycle20-confirm-recovery.log) · [本地评分记录与模型交付文件 / Local traces and model answers](T2_CHECKPOINTS.zip)

## 冻结与复核 / Freeze and verification

北京时间 2026-12-29 08:12:16 冻结本地标签 `v1.6-rc1`。开发只使用 OB 的 18 库和 Burr 的 20 个场景。Wave 2 的 OB 为 0.331，低于 0.335，因此继续 M-E。Wave 3 首轮未通过 Burr 门槛。第二轮在采样分区不完整时保留源属性，OB 提高到 0.336，Burr 两项与 Wave 2 相同。冻结后保持代码、评测器和配置不变。

The local tag `v1.6-rc1` was frozen on 29 December 2026 at 08:12:16 CST. Development used only 18 OB lakes and 20 Burr scenarios. Wave 2 scored 0.331 on OB, below 0.335, so development continued with M-E. Wave 3 first missed the Burr gate. The second run preserved source attributes for incomplete sampled partitions, raised OB to 0.336 and matched both Wave 2 Burr scores. Code, evaluators and settings stayed fixed during acceptance.

| Paired development run | OB Objective | Burr Mapping | Burr Name | OB calls | Burr calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| v1.5+ `054ab8f` | 0.299 | 0.735235 | 0.486730 | 347 | 229 |
| M-A | 0.326 | 0.745655 | 0.495265 | 331 | 139 |
| M-A + M-B | 0.327 | 0.745655 | 0.495265 | 329 | 137 |
| M-A + M-B + M-C | 0.331 | 0.750825 | 0.535805 | 316 | 121 |
| RC1 with M-E | 0.336 | 0.750825 | 0.535805 | 317 | 125 |

开发基线 `054ab8f` 已含控制器和编译器修复。上表的调用和成绩来自独立开发轮次。全量比较采用原始 v1.4 归档、v1.5 算法 `bc51abb` 与 B0 `d7372c8`。候选版启用发布检查、实体身份和关系重建、带证据的值域约束、条件子类型以及经验证的单源聚合。未启用 M-D。

The v1.5+ development baseline `054ab8f` already included controller and compiler fixes. The table uses separate development runs. Acceptance uses the original v1.4 archive, v1.5 algorithm `bc51abb` and B0 `d7372c8`. RC1 includes publication checks, entity and relationship reconstruction, grounded domain constraints, guarded subtypes and verified single-source aggregates. M-D was disabled.

- `WG_V16_MODULES=ma,mb,mc,me` · `WG_NEURAL=0` · `WG_DECISION=0` · `WG_TRANSIENT_RETRY=1`
- `WG_M2=1` · `WG_M2_PROFILE=/data/workspace/yanmy/wg_v15_algo/m2_profile_v3.json` · `WG_M2_POLICY=m2` · `WG_M2_BUDGET_RATIO=0.5` · `WG_M2_SEED=42` · `WG_M2_MIXED=0`
- `qwen3.8-27b-fp8` · `http://127.0.0.1:18188/v1` · `wg_27b_auto` · 4 / 4 / 2 / 4 / 10 workers · DABstep `open200` / `readable_indexed`

167 个评测单元构建通过，未出现构建、降级、传输或评分错误。109 个库均通过 DuckDB 校验。运行环境跳过了可选 SQL 解析，随后用 SQLGlot 30.12.0 单独复核 10,894 个字段表达式与 750 个指标表达式，诊断数为零。807 条值域要求包含 658 条成员检查和 149 条类型谓词，共检查 807 个正例和 965 个反例。44 个受条件限制的子类型均未发布无条件的子类核心映射。这些检查只能证明相应的程序性质，语义质量仍由基准衡量。

All 167 Burr and T1 builds passed with no build, degradation, transport or scoring errors. DuckDB checks passed on 109 lakes. The runner skipped an optional SQL parser. A separate SQLGlot 30.12.0 pass found no diagnostics across 10,894 field and 750 metric expressions. The 807 domain requirements included 658 membership checks and 149 typed predicates, with 807 positive and 965 negative probes. None of 44 guarded populations published an unconditional child core mapping. These checks verify implementation properties. The benchmarks measure semantic quality.

[五项命令 / Commands](commands.txt) · [配置与脚本校验和 / Protocol hashes](protocol.sha256) · [冻结提交 / Frozen revision](RC.sha) · [值域与条件子类 / Domain and subtype evidence](cycle12-proofs-ob109.json) · [SQL](ob109/sql-supplement.json) · [配对汇总 / Paired summaries](paired-splits.json)

本轮复跑通过默认测试 1,947 项、关闭 v1.6 的兼容测试 1,526 项、独立的 `054ab8f` 摘要测试 1 项，以及验收辅助测试 261 项。独立复算覆盖四个版本的 668 个构建、三个版本的 600 条 DABstep 评分和 2,799 条 T2 评分。归档只读，未改动冻结提交。

This cycle passed 1,947 default tests, 1,526 legacy tests with v1.6 disabled, one separate exact digest check against `054ab8f` and 261 acceptance checks. Independent calculations covered 668 builds across four versions, 600 DABstep grades and 2,799 T2 grades across three versions. Historical archives were read-only and the frozen revision stayed unchanged.

[测试和复算 / Tests and recalculation](cycle20-validated.log) · [辅助测试 / Supplementary tests](cycle20-review.log) · [最终表格复算 / Recomputed tables](cycle20-complete.log)
