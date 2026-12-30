# WitnessGraph v1.6 RC2 全量验收 / 27B acceptance

2026-12-30 · Asia/Shanghai · `70843b5e393dc90f4c96094af841dae7fabcc0ae` · `v1.6-rc2`

**五阶段验收完成。保留 RC2，进入 T2 优化。** 相对 RC1，Burr-38 映射宏 F1 提高 0.014974，DABstep 多答对 15 题且输入词元减少 14.4%。官方输入下 OB-109 升 0.001177，OB-91 降 0.000376。两版有两个 RelBench 库的文件不同，下面单列同输入复核。T2 预测组全量和非开发集均落后同轮无本体组。

**All five stages completed. Retain the RC2 snapshot and proceed to the T2 experiment.** Burr improved on the strict split. DABstep reached 96/200, up 15 answers over RC1 with lower token use. The official OB-91 group mean was nearly flat. Predicted T2 lost 1.623 points on 311 questions and 3.356 on 149 against the same-run control. The token savings do not clear the accuracy gate.

## 1. 版本与完整性 / Versions and coverage

The archived v1.5 build is `bc51abb` and RC1 is `9b3f75b`. RC2 used Qwen3.8-27B FP8 at `127.0.0.1:18188/v1`, L0 + Auto, M2 policy `m2`, ratio 0.5, seed 42, mixed 0, transient retry 1, neural and decision 0. The four v1.6 modules were enabled. HEAD matched the frozen RC2 tag with no index or tracked changes. Existing untracked supervisor directories stay outside the release.

| Stage | Verified | Evidence |
| --- | ---: | --- |
| 1 · Burr | 58/58 | [Summary](burr58/summary.json) · 171 calls |
| 2 · OB T1 | 99/99 | [Summary](ob99/summary.json) · 1,182 calls |
| 3 · DABstep | 200/200 | [Summary](dab_open200/summary.json) · zero solver failures |
| 4 · OB T2 | 933/933 | [Summary](ob_t2_311/summary.json) · identical 311 IDs across three arms |
| 5 · RelBench and merge | 10/10 · 109/109 | [RelBench](relbench10/summary.json) · [merge](ob109/summary.json) |

逐项验证了 168 个发布构建的签名、快照链和用量，校验了 T1 导出、Burr/OB/DAB 记录摘要及全部 T2 检查点。T2 交付 810 次，预算耗尽 85 次，工具失败 35 次，非法交付 3 次。以上均保留在分母内，模型和隔离故障为零。[流水线日志](pipeline.log) 记录结束时间为 03:03:02 CST。

All 168 builds passed release, signature and usage checks. T1 exports, row digests and T2 traces were checked against their artifacts. All 933 scored jobs remain in the denominator, including 85 exhausted budgets, 35 tool failures and three invalid deliveries. There were no unresolved model or isolation failures.

## 2. 本体构建 / Ontology construction

| 指标 / Metric | v1.5 | RC1 | RC2 | Δ RC2 vs RC1 | Δ RC2 vs v1.5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| OB-109 objective | 0.371863 | 0.393402 | 0.394579 | +0.001177 | +0.022716 |
| OB-109 micro | 0.414092 | 0.424440 | 0.427138 | +0.002697 | +0.013046 |
| OB-109 constraints | 0.223226 | 0.198622 | 0.223318 | +0.024696 | +0.000092 |
| OB-91 objective | 0.460396 | 0.474407 | 0.474031 | -0.000376 | +0.013636 |
| OB-91 micro | 0.439341 | 0.444571 | 0.447330 | +0.002758 | +0.007989 |
| OB-91 constraints | 0.234180 | 0.212269 | 0.227716 | +0.015447 | -0.006464 |
| OB-99 objective | 0.341351 | 0.358702 | 0.362405 | +0.003703 | +0.021054 |
| OB-99 constraints | 0.282401 | 0.245496 | 0.278757 | +0.033262 | -0.003644 |
| RelBench-10 objective | 0.463400 | 0.497500 | 0.491100 | -0.006400 | +0.027700 |
| RelBench-10 constraints | 0.045700 | 0.058000 | 0.057000 | -0.001000 | +0.011300 |

Objective averages within each dataset, then weights populated datasets equally. Micro averages individual lakes. OB-109 groups contain 83, 10, 6 and 10 lakes. The fixed [development list](../../manifests/ob_dev18.json) leaves 75, 6 and 10 on OB-91. All values are computed from official per-lake CSVs at their stored precision. OB-99’s standalone official Objective rounds to 0.362. The merge script looked for `O.constraints` while the CSV column is `constraints`. The merged JSON therefore contains null for this component. The table independently averages applicable CSV values, skipping blanks. The archived JSON remains intact.

OB-109 和 OB-91 的组权重不同，应在相同划分内比较。OB-91 相对 RC1 逐库目标值为 30 胜、57 平、4 负。约束列按各组有值的库求均值，再对组等权。合并脚本使用了错误列名，原汇总的空值未作修改。

### RelBench 输入核对 / Input parity

[官方修复日志](relbench_v2_fix.log) 在 01:53:18 CST 完成 73/73 SHA-256 校验。评测在 02:53:38 才启动。独立重读 73 份文件均与官方清单一致，10/10 个实时清单均匹配 RC2 构建。与 v1.5 和 RC1 逐库对比为 **8/10**。用缓存的备用来源按官方去元数据方法复原两库，均精确匹配历史哈希。补充评测仅重建这两库，合并另外八个相同输入的 RC2 结果，获得 **10/10 历史输入配对**。官方结果保持独立。

The official zip repair preceded the run by one hour. Rehashing the physical lake confirmed 73/73 official files and all ten RC2 manifests. The two historical inputs reproduced exactly from the cached alternative distribution. A separate two-lake RC2 replay restores full input parity with RC1 and v1.5. Repeating the official zip build would retain the two differences. The replay costs are excluded from acceptance. Hashes below are prefixes. [Full manifests and matched results](../v16_post_rc2/relbench_parity/paired_results.json) · [Replay](../v16_post_rc2/relbench_parity/two_units/summary.json).

| Lake | v1.5 / RC1 source | RC2 official source | v1.5 | RC1 | RC2 official | RC2 replay |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| rel-arxiv | 7098197cd489d11e | 455f75355a3eaf35 | 0.588 | 0.556 | 0.556 | 0.556 |
| rel-ratebeer | 16119744a30ee3e8 | 84d5c1b6f6e4d6f9 | 0.580 | 0.585 | 0.521 | 0.584 |

| Objective | v1.5 | RC1 | RC2 official | RC2 matched | Matched Δ vs RC1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| RelBench-10 | 0.463400 | 0.497500 | 0.491100 | 0.497400 | -0.000100 |
| OB-109 | 0.371863 | 0.393402 | 0.394579 | 0.396154 | +0.002752 |
| OB-91 | 0.460396 | 0.474407 | 0.474031 | 0.476131 | +0.001724 |

| 指标 / Metric | v1.5 | RC1 | RC2 | Δ RC2 vs RC1 | Δ RC2 vs v1.5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| OB-107 objective | 0.364326 | 0.388839 | 0.391616 | +0.002777 | +0.027291 |
| OB-89 objective | 0.450346 | 0.468323 | 0.470081 | +0.001758 | +0.019736 |

OB-107 / OB-89 exclude both affected lakes across every version. They give a second sensitivity check independent of replay. Full and strict reporting above uses only official RC2 data.

## 3. Burr

| 指标 / Metric | v1.5 | RC1 | RC2 | Δ RC2 vs RC1 | Δ RC2 vs v1.5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Burr-58 mapping | 0.766766 | 0.763481 | 0.773291 | +0.009810 | +0.006526 |
| Burr-58 name | 0.586971 | 0.602128 | 0.603893 | +0.001766 | +0.016922 |
| Burr-38 mapping | 0.783361 | 0.770142 | 0.785116 | +0.014974 | +0.001755 |
| Burr-38 name | 0.639729 | 0.637034 | 0.639729 | +0.002695 | +0.000000 |
| Real-4 mapping | 0.483275 | 0.510475 | 0.510475 | +0.000000 | +0.027200 |
| Real-4 name | 0.161575 | 0.161675 | 0.161675 | +0.000000 | +0.000100 |

按场景取映射和名称宏 F1 的均值。[开发清单](../../manifests/burr_dev20.json) 中包含四个真实场景。Burr-38 的 38 个非开发场景相对 RC1 有 2 个映射分提升、36 个不变，全部提升都集中在这两个场景。

Mapping and Name are scenario means. Real-4 belongs to development. The two Mapping gains on Burr-38 account for the entire full-set change versus RC1. No scenario regressed on Mapping versus RC1.

## 4. DABstep

| 指标 / Metric | v1.5 | RC1 | RC2 | Δ RC2 vs RC1 | Δ RC2 vs v1.5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| correct | 86/200 (43.00%) | 81/200 (40.50%) | 96/200 (48.00%) | +7.50 pp | +5.00 pp |
| easy | 26/34 (76.47%) | 26/34 (76.47%) | 28/34 (82.35%) | +5.88 pp | +5.88 pp |
| hard | 60/166 (36.14%) | 55/166 (33.13%) | 68/166 (40.96%) | +7.83 pp | +4.82 pp |
| nondev | 53/120 (44.17%) | 49/120 (40.83%) | 61/120 (50.83%) | +10.00 pp | +6.67 pp |

| Run | View | Input | Output | Mean s | P50 s | P95 s | Forced | Tool issues |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v1.5 | readable_indexed | 19,707,965 | 336,103 | 65.72 | 55.30 | 146.53 | 116 | 59 |
| RC1 | readable_indexed | 20,402,579 | 382,007 | 96.99 | 78.22 | 224.98 | 121 | 56 |
| RC2 | readable_compact | 17,472,286 | 380,858 | 63.19 | 51.16 | 146.76 | 116 | 62 |

公开题清单和分批摘要一致。非开发行剔除 [80 个开发题](../../manifests/dab_dev80.json)。RC2 对 RC1 逐题为 37 / 141 / 22（胜 / 平 / 负），相对 v1.5 为 34 / 142 / 24。与 RC1 的双侧精确配对检验 p = 0.0674。这是单次评测，增益有不确定性。

The solver used four workers, ten turns plus the final answer guard, 2,048 tokens per call, temperature zero and thinking disabled. Solver-only input fell 14.4% and mean time fell 34.8% versus RC1. Across 195 resolutions, mean payload was 6,044 UTF-8 bytes with zero truncations. Tool issues count tasks with at least one error. RC2 logged 84 such events on 62 tasks. The forced final answer was used on 116 tasks.

## 5. OntologyBench T2

| 指标 / Metric | v1.5 | RC1 | RC2 | Δ RC2 vs RC1 | Δ RC2 vs v1.5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| T2-311 none | 0.546134 | 0.607120 | 0.598343 | -0.878 pp | +5.221 pp |
| T2-311 pred | 0.608878 | 0.620579 | 0.582113 | -3.847 pp | -2.676 pp |
| T2-311 gold | 0.680582 | 0.723894 | 0.723639 | -0.026 pp | +4.306 pp |
| T2-311 pred − none (pp) | 6.274 | 1.346 | -1.623 | -2.969 pp | -7.897 pp |
| T2-149 none | 0.557047 | 0.664430 | 0.651007 | -1.342 pp | +9.396 pp |
| T2-149 pred | 0.630872 | 0.684564 | 0.617450 | -6.711 pp | -1.342 pp |
| T2-149 gold | 0.664430 | 0.724832 | 0.704698 | -2.013 pp | +4.027 pp |
| T2-149 pred − none (pp) | 7.383 | 2.013 | -3.356 | -5.369 pp | -10.738 pp |

| Split | Run | None A/P | Pred A/P | Gold A/P | Pred vs none W/T/L | Pred + build tokens | Δ vs none |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| T2-311 | v1.5 | 278 / 169 | 287 / 188 | 293 / 210 | 46 / 237 / 28 | 10,245,648 | +3,445,712 |
| T2-311 | RC1 | 260 / 187 | 273 / 193 | 281 / 224 | 37 / 241 / 33 | 13,251,055 | +5,795,521 |
| T2-311 | RC2 | 266 / 184 | 263 / 179 | 281 / 224 | 33 / 239 / 39 | 11,179,235 | +3,596,508 |
| T2-149 | v1.5 | 142 / 83 | 144 / 94 | 145 / 99 | 24 / 112 / 13 | 3,797,400 | +1,024,918 |
| T2-149 | RC1 | 135 / 99 | 138 / 102 | 142 / 108 | 19 / 114 / 16 | 5,718,689 | +2,526,419 |
| T2-149 | RC2 | 136 / 97 | 136 / 92 | 139 / 105 | 14 / 116 / 19 | 4,803,174 | +1,604,636 |

A/P is answered / passed. Scores include partial credit. W/T/L compares per-question scores. The 311 questions cover 94 lakes. Excluding all 162 questions on development lakes leaves 149 across 77. Each relevant T1 build is counted once in the last two columns. [Official paired permutation test](ob_t2_311/official_paired_report.txt) gives p = 0.5460 for RC2 pred versus none. The observed shortfall triggers the engineering gate. It does not establish a stable effect.

全量预测组较 RC1 节省 16.4% 答题词元，得分下降 3.847 个百分点。非开发集两组均交付 136 题，预测组少通过 5 题。后续只在开发集诊断预览呈现，保持无本体基线、T1 输出、解题预算和评分协议不变。

## 6. 成本 / Tokens and latency

| Split | v1.5 | RC1 | RC2 | Δ vs RC1 | Δ vs v1.5 | RC2 calls |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| OB-109 | 823,618 / 2,745.3 | 692,561 / 2,983.1 | 696,249 / 2,675.0 | +0.5% / -10.3% | -15.5% / -2.6% | 1,281 |
| OB-91 | 571,888 / 1,685.3 | 496,042 / 1,967.8 | 496,223 / 1,669.1 | +0.0% / -15.2% | -13.2% / -1.0% | 972 |
| Burr-58 | 233,619 / 496.1 | 125,652 / 324.6 | 131,480 / 380.7 | +4.6% / +17.3% | -43.7% / -23.3% | 171 |
| Burr-38 | 28,739 / 99.3 | 26,786 / 76.0 | 28,168 / 95.4 | +5.2% / +25.5% | -2.0% / -4.0% | 41 |
| Real-4 | 193,326 / 347.9 | 87,312 / 213.7 | 91,758 / 244.0 | +5.1% / +14.2% | -52.5% / -29.8% | 110 |
| DAB-200 | 20,176,334 / 13,297.6 | 20,911,882 / 19,521.5 | 17,987,088 / 12,753.6 | -14.0% / -34.7% | -10.9% / -4.1% | 1,997 |
| T2-311 none | 6,799,936 / 13,014.8 | 7,455,534 / 20,717.5 | 7,582,727 / 12,088.8 | +1.7% / -41.6% | +11.5% / -7.1% | 2,303 |
| T2-311 pred | 9,505,264 / 13,115.1 | 12,630,957 / 23,914.8 | 10,557,109 / 11,727.2 | -16.4% / -51.0% | +11.1% / -10.6% | 2,150 |
| T2-311 gold | 9,688,995 / 12,130.1 | 10,903,047 / 20,622.9 | 8,992,308 / 11,588.3 | -17.5% / -43.8% | -7.2% / -4.5% | 2,041 |
| T2-149 none | 2,772,482 / 6,116.1 | 3,192,270 / 9,034.3 | 3,198,538 / 5,647.3 | +0.2% / -37.5% | +15.4% / -7.7% | 1,082 |
| T2-149 pred | 3,303,750 / 5,724.6 | 5,290,814 / 8,480.5 | 4,376,778 / 5,293.5 | -17.3% / -37.6% | +32.5% / -7.5% | 997 |
| T2-149 gold | 3,742,063 / 5,613.7 | 4,994,568 / 8,713.3 | 3,899,297 / 5,523.6 | -21.9% / -36.6% | +4.2% / -1.6% | 982 |

Each cell reports total tokens / summed task seconds. Delta cells use the same order. Build rows include induction, DAB includes one shared build, T2 rows isolate answering. Calls include the same stages as tokens. Times overlap under concurrency. They do not measure end-to-end wall time. The archived RC1 T2 run used ten workers and resumed 13 interrupted jobs. RC2 used six workers. This table includes scored jobs only. Cross-run changes in load, controller and inputs limit causal comparisons.

成本表为输入加输出词元 / 逐任务累计秒数。差值在舍入前计算。分组互有包含，不能相加。历史 T2 成本取自 [已归档的逐组核算](../v16_full_acceptance/paired-splits.json)，得分及交付数量均以各版本逐题记录复算。

## 7. 复核 / Reproduction

From this directory run `sha256sum -c SHA256SUMS.txt`. The seal covers summaries, reports, scored records, source checks and the official pipeline log. See [audit data](RC2_AUDIT.json) for unrounded metrics and input manifests. Supplemental replay files are under the separate [parity directory](../v16_post_rc2/relbench_parity/). No archived comparison was rewritten.
