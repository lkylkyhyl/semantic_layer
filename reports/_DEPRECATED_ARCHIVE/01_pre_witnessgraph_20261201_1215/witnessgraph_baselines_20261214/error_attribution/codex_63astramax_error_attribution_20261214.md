# WitnessGraph 误差归因与失败分类研究报告
## Error Attribution & Failure Taxonomy of Automated Ontology Construction

**Qwen3.8-27B · 1,271 次完整评测 · 3 个正交基准 · 2026-12-14**

完整报告及全部分析产物保存在 `reports/error_attribution_20261214/`。

[完整 Markdown 报告](report.md) · [Python 复算入口](reproduce.sh) · [Burr 热图](burr_pr.png) · [OB 逐湖数据](ob_297.csv) · [Burr 逐场景数据](burr_174.csv) · [DABstep 逐题配对数据](dab_200_paired.csv)

---

# 1. Executive Taxonomy — 工程损失与核心算法失败

## 1.1 核心研究结论

本次分析覆盖全部 **1,271 个评测结果**，另外审计了 3 份实际构建的 DABstep semantic layer。

| Benchmark | 评测单位 | 方法数 | 完整评测数 |
|---|---:|---:|---:|
| OntologyBench T1 | 99 lakes | 3 | 297 |
| Burr | 54 micro + 4 real-world | 3 | 174 |
| DABstep Open-200 | 200 tasks | 4 | 800 |
| **合计** | | | **1,271** |

下文采用统一简称。

- **C** — `coding_agent_27b`，Claude Code 脚手架，Qwen3.8-27B 模型。
- **O** — `ogda_27b`，数据探测与结构归纳。
- **E** — `evo_coldstart_27b`，合成 workload 驱动的 EvoOntology 冷启动。
- **D** — `direct_py`，无预构建语义图的直接分析对照。

### 四个最重要的发现

**发现一，Coding Agent 的有效图质量明显领先，但其交付可靠性摧毁了这一优势。**

在 OB 三者共同成功的 42 个湖上，C/O/E 的有效 objective 分别为 **0.5366、0.3374、0.3406**。但是 C 在全部 99 湖中只有 46 个成功，最终主分仅为 0.2120。

**发现二，Burr 上 OGDA 对 Coding Agent 的领先几乎可以被一个确定性的类型序列化修复消除。**

仅规范 Coding Agent 所输出的 XML Schema datatype 表示，保持类、关系、属性映射和条件不变，即可将 micro Macro F1 从 **0.60136 提升到 0.71801**，距离 OGDA 的 0.71924 仅差 0.00123。

因此，当前未经归因的 Burr 排名会显著高估两者的算法差距。

**发现三，EvoOntology 的分析优势确实存在，但集中于特定任务。**

E 在 DABstep 正确 83/200，比 D 多 26 题，比 O 多 28 题。相对这两个对照的净增益全部来自 hard 任务。E 同时击败 O 和 D 的 27 题全部涉及手续费，其中 14 题可以通过通配符解释的数值指纹直接定位。

**发现四，三种方法共同存在的核心缺陷是缺少经过验证、可组合、可执行的语义规则。**

在 57 道需要交易与费用规则联结的任务上，本文依据公开数据和手册编写的事后诊断计算，可以在相应答案精度内复现 **57/57**。原始 C/O/E/D 分别只答对 **10/8/19/11**。

这是本研究最值得 WitnessGraph 追踪的算法空间。

---

## 1.2 精确核算 Layer A 与 Layer B

需要明确区分三个量。

设每个评测单位的权重为 \(w_i\)，有效分数为 \(s_i\in[0,1]\)。

### Layer A — Execution / Format / Harness Attrition

未通过交付检查的单位所对应的满分权重。

\[
L_A=100\sum_{i\notin OK}w_i
\]

### Layer B — Residual Loss on Valid Outputs

通过交付检查后，实际输出仍然存在的失分。

\[
L_B=100\sum_{i\in OK}w_i(1-s_i)
\]

本批次所有非有效输出最终计零，因此有精确恒等式。

\[
100=\text{Main Score}+L_A+L_B
\]

另报告有效均分减主分的差值 \(\Delta_{\mathrm{ok}}\)。这个量相当于给失败单位填入同来源成功样本的平均质量，存在幸存者偏差。

### 完整失分账

以下均为 100 分制。

| Benchmark | 方法 | 有效数 | 主分 | 有效分 | \(\Delta_{\rm ok}\) | Layer A | Layer B |
|---|---|---:|---:|---:|---:|---:|---:|
| OB | C | 46/99 | 21.1977 | 37.7411 | 16.5435 | **55.8501** | 22.9522 |
| OB | O | 72/99 | 20.3538 | 24.1509 | 3.7970 | 21.1513 | **58.4949** |
| OB | E | 97/99 | 22.5799 | 23.0436 | 0.4638 | 5.9572 | **71.4630** |
| Burr micro | C | 42/54 | 60.1363 | 77.3181 | 17.1818 | 22.2222 | 17.6415 |
| Burr micro | O | 54/54 | 71.9239 | 71.9239 | 0 | 0 | 28.0761 |
| Burr micro | E | 41/54 | 52.1402 | 68.6724 | 16.5323 | 24.0741 | 23.7857 |
| Burr real | C | 1/4 | 13.7150 | 54.8600 | 41.1450 | 75.0000 | 11.2850 |
| Burr real | O | 3/4 | 16.6550 | 22.2067 | 5.5517 | 25.0000 | 58.3450 |
| Burr real | E | 2/4 | 10.1450 | 20.2900 | 10.1450 | 50.0000 | 39.8550 |

OB 采用官方来源等权，Burr 采用场景等权。

**这里必须避免一个因果归因错误。** Layer A 的 55.8501 分表示 C 未成功交付单位承载的满分空间。它不意味着修复工程问题就能增加 55.8501 分。

按同来源成功均分填补后，C/O/E 在 OB 的工程折损估计分别为 16.5435、3.7970、0.4638 分，仍有 62.2589、75.8491、76.9564 分的质量缺口。

### 通过实际 counterfactual replay 分离工程效应

本研究进一步固定已生成内容，只修改特定表示方式，在内存或报告目录内重新评分。

| 受控诊断 | 实际对象 | 主分变化 |
|---|---|---:|
| OB C 计入已存在但被交付检查屏蔽的评分 | 37 个有评分对象的失败单位 | +10.1945 pp |
| OB E 补充可唯一解析的物理等式 | 97 个有效湖 | +0.9201 pp |
| Burr C 仅规范 XSD datatype | 9 个 micro | **+11.6643 pp** |
| Burr C 仅规范 XSD datatype | 2 个 real | **+16.2425 pp** |
| Burr E 仅限定唯一可确定所属表的裸谓词 | 13 个 invalid_prediction 中 4 个获救 | +3.5643 pp |

第一行仅表示已有分数被屏蔽的规模，不能据此建议放宽安全审计。

OGDA 的五个全零 OB 指标还涉及接口表达能力。它们在有效输出中承载 **31.4023 个主分百分点**。如果将五项全部划归协议接口责任，则 O 的 A/B 变为 52.5535/27.0926。

这是敏感性分析。原生模型同样缺少若干对应对象，因此无法把这 31.4023 分全部认定为 converter 可以恢复的分数。

E 的属性语义、层级、约束三项全零，共承载 27.5762 分。即使将这三项全部归给接口，其有效输出仍存在 43.8867 分缺口。

[完整失分账](ob_loss.json) · [受控转换实验](ob_projection.csv) · [Burr 重评分脚本](burr.py)

### DABstep 的 Layer A 特殊性

800 次运行中，374 个正常停止，426 个触及工具轮次上限后作答，全部预测非空，终止型执行错误为 0。

| 方法 | 触顶且答错 | 正常停止仍答错 | 总错误 |
|---|---:|---:|---:|
| C | 85 | 40 | 125 |
| O | 91 | 54 | 145 |
| E | 70 | 47 | 117 |
| D | 91 | 52 | 143 |

触顶之后依然可以答对，因此不能把所有触顶错误简单计入工程失败。

---

## 1.3 统一的八类 Root-Cause Failure Taxonomy

| ID | 根因 | 典型失败 | 涉及基准 |
|---|---|---|---|
| **A0** | Execution & Commit Failure | 审计、超时、上下文溢出、预算耗尽后未提交 | OB、Burr、DAB |
| **A1** | Representation & Compilation Failure | YAML、RDF datatype、谓词语法、转换丢边、接口缺字段 | OB、Burr |
| **B1** | Physical Grounding & Grain Failure | 文件漏建、行列解析错误、分区识别失败、唯一键错误 | OB、DAB |
| **B2** | Relational Topology Failure | 复合键、桥表、连接角色、基数、非等值联结 | 全部 |
| **B3** | Entity Identity & Binding Failure | 一表多类、多表同类、错误实体标识、列归属错误 | OB、Burr |
| **B4** | Conditional & Hierarchical Modeling Failure | WHERE、条件映射、角色分割、继承关系 | OB、Burr |
| **B5** | Executable Semantic Contract Failure | 单位、取值、指标、通配、范围、可执行约束 | OB、DAB |
| **B6** | Analytical Composition & Solver Failure | 检索、聚合、时间窗口、多跳推理、回答协议 | DAB |

A0–B5 在 OB 中按互斥指标组计算失分。B6 以 DABstep 题目为单位单独分析。

同一个案例可以暴露多个失败机制，核算时只记一次。

---

# 2. OntologyBench T1 — 99 湖 × 3 Baselines

## 2.1 数据完整性与官方分数复现

原始目录存在一个会直接影响复算结果的问题。

| 方法 | 当前 `runs.jsonl` | 从 `runs.previous.jsonl` 补齐 | 最终唯一湖数 |
|---|---:|---:|---:|
| C | 60 | 39 | 99 |
| O | 99 | 0 | 99 |
| E | 95 | 4 | 99 |

处理过程如下。

1. 以 `(dataset, unit)` 作为唯一键，优先采用当前评分文件。
2. 仅从同目录历史评分文件补齐缺失对象。
3. 对所有重叠可评分记录核对 11 项指标和官方错误计数，数值变化为 0。
4. O 的 `records.jsonl` 有 102 行，取每个键最后一条。
5. O 的两条历史 `failed` 按现版评分修改为 `no_output`。
6. C 的五条原始 `failed` 按最终官方评分汇总计为 `no_output`。
7. 逐单位核验 `summary.csv`、`scores_11metrics.csv` 和 `by_config_11metrics.csv`。

最终复现 **297 个唯一单位、215 个有效输出、82 个交付失败**。

[来源文件与 SHA-256](ob_source_check.json) · [逐湖数据](ob_297.csv) · [OB 聚合脚本](ob.py)

---

## 2.2 精确 failure-status waterfall

| Dataset | 方法 | ok | audit_failed | timeout | no_output | format_error | invalid | failed | Main / Ok-only |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| bi-bench | C | 38 | 23 | 15 | 3 | 4 | 0 | 0 | .25091 / .54803 |
| bi-bench | O | 58 | 0 | 3 | 21 | 0 | 0 | 1 | .22789 / .32612 |
| bi-bench | E | 82 | 0 | 0 | 0 | 1 | 0 | 0 | .28385 / .28731 |
| fdabench | C | 7 | 2 | 1 | 0 | 0 | 0 | 0 | .37755 / .53936 |
| fdabench | O | 10 | 0 | 0 | 0 | 0 | 0 | 0 | .35136 / .35136 |
| fdabench | E | 10 | 0 | 0 | 0 | 0 | 0 | 0 | .34129 / .34129 |
| kramabench | C | 1 | 1 | 2 | 2 | 0 | 0 | 0 | .00747 / .04484 |
| kramabench | O | 4 | 0 | 0 | 2 | 0 | 0 | 0 | .03136 / .04704 |
| kramabench | E | 5 | 0 | 0 | 0 | 0 | 1 | 0 | .05226 / .06271 |
| **全部** | **C** | **46** | **26** | **18** | **5** | **4** | **0** | **0** | **.21198 / .37741** |
| **全部** | **O** | **72** | **0** | **3** | **23** | **0** | **0** | **1** | **.20354 / .24151** |
| **全部** | **E** | **97** | **0** | **0** | **0** | **1** | **1** | **0** | **.22580 / .23044** |

### 为什么有效均分只有 0.377、0.242、0.230

官方采用 dataset-equal weighting。

对于来源 \(d\) 的第 \(i\) 个湖，主分权重为

\[
w_{di}=\frac{1}{3n_d}
\]

因此，83 个 BI 湖、10 个 FDA 湖、6 个 Krama 湖分别占总分的三分之一。

| 方法 | 全部有效湖简单平均 | 官方来源等权 Ok-only | 共同成功 42 湖 |
|---|---:|---:|---:|
| C | .53577 | .37741 | **.53664** |
| O | .31412 | .24151 | .33741 |
| E | .28130 | .23044 | .34060 |

C 在 Krama 上唯一成功的 `environment` 仅得 0.04484，因此该一个样本决定其 Ok-only 总分的三分之一。

三者共同成功的集合包括 BI 35 湖、FDA 7 湖、Krama 0 湖。

这组结果说明 C 在可完成任务中的建模优势真实存在，同时不能将该优势外推到复杂大湖。

### 配对 bootstrap 检验

按来源分别进行 20,000 次配对重抽样，固定随机种子 20261214。

| 比较 | 分数差 | 95% Bootstrap CI |
|---|---:|---|
| Main C−O | +.00844 | [−.06495, .07476] |
| Main C−E | −.01382 | [−.08264, .04888] |
| Main O−E | −.02226 | [−.05868, .01501] |
| 共同有效 C−O | +.19923 | [.14865, .24716] |
| 共同有效 C−E | +.19604 | [.15193, .24506] |
| 共同有效 O−E | −.00320 | [−.04428, .03616] |

**全部 99 湖主分的三组差距均无法与零清晰区分。共同成功集合上，C 的优势非常明显。**

这些区间衡量湖样本构成的波动，尚未覆盖模型多次重跑的方差。

[配对 Bootstrap 明细](paired_bootstrap.csv)

---

## 2.3 Lake Scale — 文件数、表数、列数与字节数

重新扫描实际物理湖，并通过项目现有 inventory 解析逻辑重新统计表和列。

| Dataset | Lakes | Files | Physical tables | Columns | Total bytes | Gold datasets | Gold fields |
|---|---:|---:|---:|---:|---:|---:|---:|
| bi-bench | 83 | 868 | 851 | 8,318 | 3,805,113,074 | 868 | 6,779 |
| fdabench | 10 | 65 | 65 | 495 | 38,364,341 | 67 | 508 |
| kramabench | 6 | 1,742 | 1,659 | 44,465 | 666,850,039 | 147 | 1,235 |

Physical tables 包括可识别的 Excel sheet。无法识别的文件仍计入文件数和字节，因此物理表数与列数受 inventory 探测器能力限制。

### 四分位规模分桶

下面采用精确状态向量压缩表格。

- C 向量为 `ok / audit / timeout / no_output / format_error`
- O 向量为 `ok / timeout / no_output / failed`
- E 向量为 `ok / format_error / invalid`

未列出的状态均为零。同值观测不拆分，因此各分桶的样本量不完全相同。

| 规模分桶 | n | C | O | E |
|---|---:|---|---|---|
| Files ≤5 | 26 | 17/7/2/0/0 | 24/0/1/1 | 26/0/0 |
| Files 6–8 | 41 | 18/11/8/1/3 | 27/3/11/0 | 40/1/0 |
| Files 9–12 | 9 | 4/0/4/0/1 | 5/0/4/0 | 9/0/0 |
| Files >12 | 23 | 7/8/4/4/0 | 16/0/7/0 | 22/0/1 |
| Tables ≤5 | 27 | 17/8/2/0/0 | 25/0/1/1 | 27/0/0 |
| Tables 6–8 | 39 | 18/9/8/1/3 | 26/3/10/0 | 38/1/0 |
| Tables 9–12 | 9 | 4/0/4/0/1 | 5/0/4/0 | 9/0/0 |
| Tables >12 | 24 | 7/9/4/4/0 | 16/0/8/0 | 23/0/1 |
| Columns ≤36 | 26 | 19/6/1/0/0 | 26/0/0/0 | 26/0/0 |
| Columns 37–67 | 25 | 16/7/2/0/0 | 19/1/4/1 | 25/0/0 |
| Columns 68–133 | 25 | 9/7/6/2/1 | 15/2/8/0 | 24/1/0 |
| Columns >133 | 23 | 2/6/9/3/3 | 12/0/11/0 | 22/0/1 |
| Bytes ≤327,159 | 25 | 13/8/3/1/0 | 24/0/1/0 | 25/0/0 |
| Bytes 327,160–1,652,530 | 25 | 13/5/4/2/1 | 20/1/4/0 | 24/0/1 |
| Bytes 1,652,531–25,439,873 | 25 | 11/9/3/0/2 | 16/0/9/0 | 24/1/0 |
| Bytes >25,439,873 | 24 | 9/4/8/2/1 | 12/2/9/1 | 24/0/0 |

### Spearman correlation

每格依次为规模与成功指示量的相关系数，以及规模与有效输出质量的相关系数。

| Scale | C ρ(ok)/ρ(quality) | O ρ(ok)/ρ(quality) | E ρ(ok)/ρ(quality) |
|---|---:|---:|---:|
| Files | −.223 / .124 | −.198 / −.175 | −.138 / −.246 |
| Tables | −.240 / .120 | −.229 / −.183 | −.140 / −.275 |
| Columns | **−.496 / −.038** | **−.400 / −.443** | **−.161 / −.614** |
| Bytes | −.132 / .140 | −.383 / −.005 | −.038 / −.078 |

### 三种不同的规模失效方式

| 方法 | ≤36 columns 成功率 | >133 columns 成功率 | ≤36 columns 有效均分 | >133 columns 有效均分 |
|---|---:|---:|---:|---:|
| C | 19/26 = 73.1% | **2/23 = 8.7%** | .5010 | .1609 |
| O | 26/26 = 100% | 12/23 = 52.2% | .3791 | .1757 |
| E | 26/26 = 100% | 22/23 = 95.7% | .3903 | **.1371** |

C 随 schema 扩大主要表现为**交付失败**。

O 同时出现交付率下降与结构质量下降。

E 在大 schema 上仍然可以完成构建，但覆盖与建模质量明显下降。

其中 C、O 的列数与成功率相关性在只看 BI 湖时仍为 −.512 和 −.414。Krama 的极端规模并不能单独解释这种现象。

C 的最大列数组只有两个幸存者，因此其有效条件相关性接近零并不能证明对规模具有鲁棒性。

[99 湖物理规模清单](lake_sizes.csv) · [所有规模相关系数与分桶](ob_agg.json)

---

## 2.4 Layer A 的深度诊断

### A0-C — Coding Agent 的审计与超时

| 失败状态 | Units | 主分损失权重 |
|---|---:|---:|
| audit_failed | 26 | 21.459 pp |
| timeout | 18 | 20.469 pp |
| no_output | 5 | 12.316 pp |
| format_error | 4 | 1.606 pp |
| **合计** | **53** | **55.850 pp** |

26 个 audit_failed 的实际审计标志如下。

| Audit flag | Units |
|---|---:|
| 仅 `outside_path` | 19 |
| 仅 `network` | 6 |
| 二者同时出现 | 1 |
| 其中出现 `/tmp` 路径 | 16 |

`bi-bench/103098579` 是具体实例。

这些结果证明审计规则被触发。仅凭路径匹配不能认定每个单位实际发生了数据越权读取。

18 个 timeout 均发生在约 1,800 秒的 wall-clock 限制。

| 超时时已有的 YAML 文件数 | Units |
|---|---:|
| 0 | 5 |
| 1 | 2 |
| 2 | 3 |
| 3 | 8 |

其中 6 个单位至少有一份 YAML 无法解析。

### A1-C — YAML 与目标 schema 失败

| Unit | 实际错误 |
|---|---|
| `111676720` | ontology 第 48 行、semantic model 第 208 行 mapping values 错误 |
| `121745354` | ontology 第 6 行、semantic model 第 7 行 YAML 解析失败 |
| `481604864` | semantic model 第 152–153 行 block mapping 错误 |
| `181749291-1` | 三份 Ossie 验证通过，EOB 检查仍有 3 个错误 |

前三个单位共 5 个损坏的 YAML 文件。

对 C 的所有非 ok 单位，37 个已有 scorer 返回对象。

| 被屏蔽的评分来源 | 有评分对象数 | 已有分数贡献 |
|---|---:|---:|
| audit_failed | 20 | 7.2984 pp |
| timeout | 12 | 2.6391 pp |
| format_error | 4 | .2570 pp |
| no_output | 1 | 0 |
| **合计** | **37** | **10.1945 pp** |

说明存在相当数量的已完成建模工作未进入主分。安全合规的增量提交机制具有明确价值。

### A0-O — OGDA 的预算与物化失败

读取实际 `construction.jsonl` 与 `construction-summary.json`。

| Stop mechanism | Status | Units | Accepted claims | 有效均分 |
|---|---|---:|---:|---:|
| budget | ok | 49 | 3,247 | .2689 |
| budget | no_output | 23 | 1,097 | — |
| converged | ok | 19 | 674 | .4177 |
| unresolved | ok | 4 | 233 | .3760 |
| 外部 timeout | timeout | 3 | — | — |
| 异常退出 | failed | 1 | — | — |

**72/99 湖发生累计预算耗尽。**

23 个 budget → no_output 单位全部为 `datasets=0`。其中 16 个已经有 accepted claims。

具体实例 `bi-bench/103098579`：

- 已消耗 1,007,523 tokens。
- 已接受 134 个 claims。
- 最终 datasets 为 0。

`bi-bench/148631860` 的 traceback 在 sandbox cleanup 的 stdin.close 出现 `BrokenPipeError`。

这揭示一种明显的系统缺陷，已经探索并接受的知识没有及时转化为可交付快照。

百万 token 在这里是 OGDA 的累计预算，不能用于解释 Coding Agent 的全部超时。

### A1-E — EvoOntology 的接口失败

**`bi-bench/151159190`**

E 的原生 store 已经生成：

- 15 evidence
- 24 terms
- 32 mappings
- 12 relations
- 12 constraints

转换阶段有 8 个表名无法匹配物理 inventory，包括 `vbi_dimcustomer`、`vbi_dimproduct`、`vbi_factonlinesales`。

最终 datasets、ontology、concept mappings 均为空，Ossie schema 验证失败。

**`kramabench/legal`**

经历 24 个提交轮后，原生 store 为：

- 26 evidence
- 48 terms
- 0 mappings
- 0 relations
- 0 constraints

因而整体 invalid。该单个 Krama 湖损失 5.556 个主分百分点。

[逐单位停止机制与 YAML 诊断](ob_mechanisms.csv) · [诊断脚本](ob_diagnostics.py)

---

## 2.5 Ok-only 的官方 E01–E10 错误分类

以下每格为**累计错误事件数 / 至少发生一次该错误的有效湖数**。

| Official error | C，n=46 | O，n=72 | E，n=97 |
|---|---:|---:|---:|
| E01_missing_concept | 140 / 36 | 452 / 66 | 608 / 90 |
| E02_concept_boundary | 1,855 / 37 | 22,902 / 41 | 4,516 / 78 |
| E03_column_mapping | 1,074 / 41 | 51,911 / 66 | 57,755 / 94 |
| E04_join | 2,013 / 29 | 1,316,953 / 57 | 1,313,232 / 87 |
| E05_cardinality | 21 / 7 | 14 / 10 | 59 / 20 |
| E06_grain | 244 / 34 | 2,897 / 67 | 2,881 / 85 |
| E07 | NA | NA | NA |
| E08 | NA | NA | NA |
| E09_unit | 8 / 4 | 24 / 7 | 135 / 13 |
| E10_values | 112 / 25 | 37,545 / 49 | 1,030 / 78 |

### 评分器本身的两个重要限制

**第一，当前本地 scorer 的 errors 字典只有八个键。**

核对 `OntologyBench/harness/eob_t1/score/core.py` 第 727–735 行，215 个有效输出均没有 E07 或 E08 错误计数。

E07 对应的 non-trivial conditional mapping 可以通过另一层评分结果分析。E08 未发现可独立复核的计数来源，必须标记为 NA。

**第二，OGDA 的 51,911 个 E03 事件受到 scorer 抽样实现显著影响。**

评分器对共同列超过 3,000 的情况进行抽样，用于控制 pairwise concept-boundary 的计算量。

E03 后续继续使用了抽样后的列集合。

将原始 E03 拆解得到：

| 来源 | C | O | E |
|---|---:|---:|---:|
| Gold 中不存在共同预测锚点的列 | 805 | 13,599 | 56,510 |
| 已有共同锚点但未纳入抽样 | 0 | **37,755** | 0 |
| 样本内概念绑定不匹配 | 269 | 557 | 1,245 |
| 官方 E03 总计 | 1,074 | 51,911 | 57,755 |

37,755 个新增计数全部来自 OGDA 的 `kramabench/astronomy`。

该湖存在 40,755 个共同列，评分只抽取 3,000 个。其独立 `column_binding` 却报告 40,755 个 TP。

因此，对 OGDA 直接引用 51,911 个 E03 作为语义错误数量，会造成严重误导。

此外，E04 按物理文件对展开，E02 是列对，E01 是概念，E09 是可比单位属性。它们的计量单位不同，不能将全部错误事件直接相加后计算根因占比。

---

## 2.6 精确 11-Metric Failure Accounting

下表每格依次为：

**官方 Ok-only 均分 · 零分湖数/适用湖数 · 对100分主分的失分贡献**

失分贡献按实际来源权重、适用层和层内适用指标重新计算。

| Metric | Coding Agent | OGDA | EvoOntology |
|---|---|---|---|
| parse | .2760 · 10/39 · .862 | .3299 · 2/62 · 2.405 | .4575 · 1/87 · 2.154 |
| grain_lenient | .5296 · 1/46 · 1.151 | .4274 · 6/72 · 3.883 | .5662 · 2/97 · 3.015 |
| join_semantic_f1 | .4282 · 8/46 · 1.747 | .3603 · 22/72 · 4.051 | .3181 · 39/97 · 4.885 |
| attr_semantics | .5480 · 6/35 · 1.911 | **0 · 49/49 · 5.257** | **0 · 78/78 · 7.064** |
| metrics | .0999 · 17/39 · 1.385 | **0 · 62/62 · 3.426** | .1803 · 60/88 · 4.159 |
| column_binding | .4764 · 2/46 · 1.995 | .5092 · 5/72 · 4.465 | .3218 · 12/97 · 7.819 |
| concept_match | .5060 · 2/46 · 1.752 | .4308 · 5/72 · 5.183 | .3970 · 12/97 · 6.895 |
| conditional_mapping | **0 · 18/18 · 3.005** | **0 · 30/30 · 5.584** | .0173 · 36/38 · 6.451 |
| relations | .3728 · 13/46 · 2.494 | .2062 · 34/72 · 7.106 | .2032 · 52/97 · 8.509 |
| hierarchy | .2848 · 17/42 · 3.071 | **0 · 62/62 · 7.989** | **0 · 87/87 · 9.677** |
| constraints | .2029 · 16/46 · 3.581 | **0 · 72/72 · 9.147** | **0 · 97/97 · 10.835** |
| **有效输出失分合计** | **22.952** | **58.495** | **71.463** |

### 按语义层汇总

| Layer | C | O | E |
|---|---:|---:|---:|
| S — Semantic Model | .4324 | .2577 | .3093 |
| M — Mapping | .4151 | .3964 | .3110 |
| O — Ontology | **.2847** | **.0705** | **.0710** |
| Objective Ok-only | **.3774** | **.2415** | **.2304** |

O 和 E 在 Ontology 层只得到约 7%。

这意味着即使两个系统都能稳定产出符合 schema 的文件，实体关系、继承和约束仍是主要失败项。

### 逐项锚点统计

每格为 `TP / Predicted / Gold`。

| Component | C | O | E |
|---|---:|---:|---:|
| Metrics | 39/83/175 | 0/0/305 | 47/112/453 |
| Column binding | 1,281/1,775/2,694 | 42,605/43,681/58,902 | 1,293/2,898/61,436 |
| Concepts | 248/308/388 | 263/292/715 | 371/856/979 |
| Conditional mappings | **0/15/32** | **0/0/75** | **2/48/87** |
| Relations | 172/247/391 | 123/252/670 | 144/587/979 |
| Hierarchy | 32/60/125 | 0/0/241 | **0/44/296** |
| Constraints | 121/163/1,050 | 0/0/27,294 | **0/223/28,522** |

这些累计锚点的分母受各自幸存湖集合影响，因此方法间比较应同时参考共同成功集合和来源宏平均。

---

## 2.7 B1 — Physical Grounding、Parse 与 Grain

### 文件覆盖率

| 方法 | Gold files covered | Coverage |
|---|---:|---:|
| C | 341/379 | 90.0% |
| O | 1,243/2,352 | 52.8% |
| E | 815/2,520 | 32.3% |

### Parse 详细失败类型

| Parse status | C | O | E |
|---|---:|---:|---:|
| ok | 176 | 328 | 635 |
| wrong | 54 | 48 | 135 |
| not_modelled | 20 | 321 | 170 |
| pred_unloadable | 66 | 3 | 14 |
| Applicable | 316 | 700 | 954 |
| Gold unloadable，排除 | 2 | 5 | 5 |

FDA 的 parse 不适用。

C 的有效结果中仍有 66 个物理解析对象无法加载。O 主要损失来自 321 个未建模对象。E 既有 170 个未建模，也有 135 个物理解析错误。

### Grain 与 PK

| 指标 | C | O | E |
|---|---:|---:|---:|
| Gold grain | 516 | 3,188 | 3,436 |
| Exact grain | 272 | 291 | 555 |
| Unique alternative | 19 | 1,465 | 79 |
| Exact + alternative | 291 | 1,756 | 634 |
| Exact PK / Gold PK | 265/511 | 291/3,175 | 551/3,404 |

OGDA 的宽松粒度命中有很大一部分来自替代唯一键。

在 1,756 个宽松命中中，1,465 个属于替代键。物理唯一性即使成立，也不一定解决原始业务身份问题。

### 排除全部 parse 错误后，图质量仍不充分

| 方法 | parse=1 的有效湖 | Objective 简单均分 |
|---|---:|---:|
| C | 9 | .73465 |
| O | 9 | .56819 |
| E | 20 | .38968 |

其中 E 在物理解析完全成功的样本上仍只有 0.390 左右。

这直接排除了“所有问题都源于文件解析”的解释。

---

## 2.8 B2 — Join topology、漏连、误连与基数错误

### 原始连接锚点

| 方法 | TP | Pred | Gold | FN | FP |
|---|---:|---:|---:|---:|---:|
| C | 259 | 308 | 2,223 | 1,964 | 49 |
| O | 217 | 505 | 1,316,882 | 1,316,665 | 288 |
| E | 319 | 374 | 1,313,496 | 1,313,177 | 55 |

### Missed / Spurious Join Rate

\[
\mathrm{Missed}=\frac{FN}{Gold},\qquad
\mathrm{Spurious}=\frac{FP}{Pred}
\]

| 方法 | 合并漏连率 | 合并误连率 | 逐湖平均漏连率 | 逐湖平均误连率 | 完全无预测连接的湖 |
|---|---:|---:|---:|---:|---:|
| C | 88.349% | 15.909% | 24.46% | 18.95% | 2 |
| O | 99.9835% | 57.030% | 59.00% | 25.84% | 17 |
| E | 99.9757% | 14.706% | 63.46% | 14.31% | 33 |

逐湖误连率只在非空预测上计算。

这里必须处理 `astronomy` 的极端展开效应。该单个湖就具有 1,310,617 个物理连接锚点。

因此进一步限定 BI + FDA。

| 方法 | BI+FDA TP | Gold | 漏连率 |
|---|---:|---:|---:|
| C | 259 | 339 | **23.60%** |
| O | 217 | 651 | **66.67%** |
| E | 316 | 953 | **66.84%** |

在三者共同成功的 42 湖上，分母统一为 314 条 gold joins。

| 方法 | TP / Pred / Gold | Precision | Recall |
|---|---|---:|---:|
| C | 238/282/314 | 84.40% | 75.80% |
| O | 124/287/314 | 43.21% | 39.49% |
| E | 148/159/314 | **93.08%** | 47.13% |

有一个值得直接修正的判断。

**OGDA 的保守探测并未使其在 OB 上稳定获得最高结构精度。**

在相同湖集合中，E 的连接精度最高，O 同时存在漏连和映射推导出的误连。

### Cardinality Error

| Cardinality | C | O | E |
|---|---:|---:|---:|
| Exact | 238 | 203 | 260 |
| Too tight | 6 | 2 | 13 |
| Too loose | 15 | 12 | 46 |
| Missing | 0 | 0 | 0 |
| 原始 TP | 259 | 217 | 319 |
| Semantic effective TP | 249.25 | 212.00 | 294.50 |

OB scorer 对 too tight 和 missing 权重设为 0，too loose 设为 0.75，错误非等值连接类型另乘 0.5。

缺省 cardinality 被解析为 many-to-one，因此 Missing=0 不代表每条边都显式验证过基数。

| 指标 | C | O | E |
|---|---:|---:|---:|
| Join F1 | .5046 | .3632 | .3789 |
| Semantic Join F1 | .4282 | .3603 | .3181 |
| Gold non-equi records | 112 | 539,230 | 539,345 |
| 匹配的 non-equi records | **0** | **0** | **0** |

非等值关系完全没有恢复，是三个方法共同的严重问题。

---

## 2.9 A1 与 B2 的交叉 — EvoOntology 转换器到底损失了多少

直接检查 E 的原生 `relations.json`。

| 原生对象 | 数量 |
|---|---:|
| 非层级、非派生且条件非空的关系 | 698 |
| 当前 `_JOIN_PAIR_RE` 能识别字段等式 | 428 |
| 无法由该正则识别的关系 | 270 |
| 有非空关系条件但零匹配的湖 | 24 |

不能直接把 270 条全部认定为有价值的漏连，其中可能包括普通自然语言和非连接关系。

因此实施受控重评分。

### 实验规则

- 保持已有 mappings、概念、指标、层级、约束不变。
- 仅解析原始 condition 中完整的字段等式或 AND 组合。
- 两侧必须能够唯一解析到现有物理表与列。
- 不使用 GT 选择候选连接。
- 维持原始导出器的默认基数。
- 通过 OB 官方评分函数对原始结果和补充后的结果分别评分。

### 重评分结果

| 指标 | 结果 |
|---|---:|
| 检查有效湖 | 97 |
| 出现新增连接的湖 | 51 |
| 新增连接 | 185 |
| 新增 TP | **149** |
| 新增 FP | 36 |
| 新增连接精度 | 80.54% |
| 分数上升的湖 | 44 |
| 分数下降的湖 | 3 |
| 分数不变的新增边湖 | 4 |
| 原始主分 | 22.5799 |
| 仅改善连接解析后的主分 | 23.5000 |
| **净提升** | **+0.9201 pp** |

其中 `fdabench/regional_sales` 单湖贡献 0.3704 分。

这证明 E 的结构质量确实被转换器低估，但本实验恢复的 0.9201 分仍远小于其全部有效图损失 71.4630 分。

[内存重评分脚本](projection.py) · [97 湖逐条恢复条件与分数](ob_projection.csv)

---

## 2.10 B3–B5 — 实体、条件、属性、指标与约束

### 属性语义

| Attribute semantics | C | O | E |
|---|---:|---:|---:|
| Datatype agree / compared | 1,667/1,768 | 43,419/43,676 | 5,155/5,914 |
| Unit | 12/20 | 0/24 | 0/135 |
| Value labels | 66/122 | 0/333 | 0/590 |
| NA values | 10/66 | 0/37,212 | 0/440 |

OGDA 的 datatype 判定在可比列上非常准确，但类型正确不会自动恢复单位、编码业务含义和缺失值语义。

其原生 semantic model 的 metrics 数量为 0。

导出产物中发现 **1,218 条 conditional_mappings**，实际非平凡条件为 **0**。恒真或空条件不会获得该指标信用。

### EvoOntology 的 formalization gap

E 的 97 个有效湖中实际读取到：

| 实际内容 | 数量 |
|---|---:|
| 原生 constraints records | 1,293 |
| 显式 predicate/sql_expression/expression 非空 | **0** |
| 原生 hierarchy relations | 150 |
| 最终预测 hierarchy anchors | 44 |
| Hierarchy TP | **0** |
| 最终预测 constraint anchors | 223 |
| Invalid syntax constraint anchors | **223** |
| Valid constraint anchors | **0** |

这些语法无效的约束分布于 66 个有效湖。

更重要的是，可以计算固定预测规模下的理论上限。

假设每个湖已有的 \(P_i\) 个预测约束都能通过编译，并且达到理论最优的 \(TP_i=\min(P_i,G_i)\)。

\[
F1_i^{upper}=\frac{2\min(P_i,G_i)}{P_i+G_i}
\]

按真实 OB 权重计算，最多恢复约 **2.341 个主分百分点**。该指标的总失分为 10.835 分。

这说明仅改进自然语言约束到 SQL 的编译，还存在显著的约束覆盖不足问题。

相对而言，C 的 163 个约束锚点中有 160 个通过有效性检查，其中 121 个命中金标锚点，另外有 1 个语法错误和 2 个违反数据的约束。

OB 的约束指标验证锚点与可执行性，不能进一步证明任意两个谓词在逻辑上完全等价。

---

## 2.11 Concrete Real Cases — 七个可复核湖

### Case OB-1 — `bi-bench/101102807`

**连接正确与物理解析正确可以完全分离。**

C：

- Join TP/Pred/Gold = 4/4/4。
- Parse = 0/6。
- `sales_customers` 金标 38 行，预测读取 39 行。
- 恢复 0/3 个物理列。
- 漏掉 `CalendarDate`、`ProfitTargetLevel`。

E：

- Parse = 6/6。
- Join TP/Pred/Gold = 0/0/4。
- 原始 store 中实际存在 4 条正确的等式，例如：

```text
sales transactions.customer_code
    = sales customers.customer_code
```

带空格的物理表名导致目标格式转换丢边。受控重评分将 Semantic Join F1 从 0 恢复为 1。

同时，E 的 6 个预测约束锚点全部语法无效。

### Case OB-2 — `bi-bench/101248502`

**OGDA 的 derived-column 误联结。**

| 方法 | TP/Pred/Gold | Semantic F1 |
|---|---|---:|
| C | 4/4/4 | 1.000 |
| O | 2/79/4 | .024 |
| E | 3/4/4 | .500 |

O 的具体误连：

```text
wn_bothhouses_c.csv._derived_11 = Years.csv.Year
```

漏连：

```text
hapiscore_whr.csv.country = Coutnries.csv.country
wn_bothhouses_c.csv.Year = Years.csv.Year
```

O 的 79 条预测中有 77 条 FP，两个命中中还有一个基数过紧。

漏掉的概念包括 `Country`、`HappinessRecord` 和 `WomenInParliamentRecord`。

E 则直接把两张事实表按 country 相连，产生额外错误边。

### Case OB-3 — `fdabench/superstore`

**复合键退化为单列键。**

| 方法 | TP/Pred/Gold |
|---|---|
| C | 0/9/8 |
| O | 0/8/8 |
| E | 0/0/8 |

Gold 需要：

```text
east_superstore.(Customer ID, Region)
    = people.(Customer ID, Region)
```

C/O 都生成了只包含 Customer ID 的等值联结。

C 同时缺失 `Customer`、`Region`、`RegionalProduct` 等概念。

高列名相似性和单列重叠不足以证明完整 business key。

### Case OB-4 — `fdabench/genes`

**候选物理键正确，但实体角色选择错误。**

C 和 E 的预测均为：

```text
Interactions.GeneID1 = Genes.GeneID
Interactions.GeneID2 = Genes.GeneID
```

GT 为：

```text
Interactions.GeneID1 = Classification.GeneID
Interactions.GeneID2 = Classification.GeneID
```

C/E 均得到 1/3/3。唯一命中的连接基数还过紧，最终 Semantic F1 为 0。

O 的三条边全部正确，Semantic F1 为 1。

这是 O 的结构探测确实具有价值的反例。

### Case OB-5 — `kramabench/environment`

C 唯一成功的 Krama 湖。

- Gold files covered = 4/37。
- 15 个解析对象未建模。
- 1 个无法加载。
- Join TP/Pred/Gold = 0/0/1,884。
- 漏掉 `AnnualPrecipitation`、`BathingWaterTest` 等概念。

具体漏边包含多个海滩观测文件与公共 beach 实体的 `beach_name` 联结。

尽管整体状态为 ok，其语义图只覆盖真实数据湖的一小部分。

### Case OB-6 — `kramabench/astronomy`

- 1,538 个物理文件。
- 1,438 个可识别表。
- 42,387 个物理列。
- 22 个 Gold logical datasets。
- 357 个 Gold logical fields。

| 方法 | Gold 文件覆盖 | Join TP/Pred/Gold |
|---|---:|---|
| C | no_output | — |
| O | 715/1,537 | 0/0/1,310,617 |
| E | 3/1,537 | 0/0/1,310,617 |

O 在该湖的 22 个 parse 对象全部为未建模。E 有 21 个未建模，1 个读错。

该湖呈现出极端的物理分区与逻辑 dataset 数量差异。若无法识别同一 logical dataset 的文件集合，后续 schema reasoning 的搜索规模会被大幅放大。

### Case OB-7 — `kramabench/wildfire`

E 的结果：

- TP/Pred/Gold = 2/3/25。
- 一个 too tight，一个 too loose。
- Effective TP = 0.75。
- Semantic Join F1 = 0.054。

遗漏的连接需要 State 和 Year 同时映射至人口统计表的 Geographic Area 和 Year。

错误连接只按 State 连接 wildfire acres 与 wildfire fires。

该实例同时涉及复合地理键、时间粒度和连接基数。

[全部案例的原始评分对象](ob_examples.json)

---

# 3. Burr — 关系数据库到本体映射的模式级失败

## 3.1 174 个结果的有效性与重放

对 58 个场景的 GT 使用 Burr 官方 D2RQ 解析流程进行读取。

对存在的 169 份 `mapping.json` 逐一核对 SHA-256，并重放官方评分，复现有效性和有效映射得分。其余 5 个单位没有可重放的最终映射文件。

| Status | C | O | E |
|---|---:|---:|---:|
| ok | 43 | 57 | 43 |
| invalid_prediction | 13 | 0 | 13 |
| no_output | 1 | 1 | 0 |
| malformed mapping | 1 | 0 | 0 |
| invalid builder store | 0 | 0 | 2 |
| 总计 | 58 | 58 | 58 |

[全部场景评分](burr_174.csv) · [原始预测、金标与解析错误栈](burr_evidence.json)

### Coding Agent 的 13 个 invalid_prediction

- 11 个 RDF/Turtle `BadSyntax`。
- 2 个 `IndexError`，均涉及 boolean 条件进入 join 表示。

另外：

- `basic/table/stadium` 的 transcript 显示 Bash 工具权限拒绝，最终无可用 mapping。
- `npd` 的最终 JSON 缺少完整 mapping 结构。

### EvoOntology 的 13 个 invalid_prediction

- 6 个 `TypeError`，涉及缺少 SQLAttribute 所需的 table 参数。
- 7 个 `AssertionError`，condition 无法由 Burr 的目标谓词语法解析。

实际错误类型包括：

```text
type = 'author'
type = 'editorial'
```

以及裸列、子查询、字符串拆分函数和自然语言解释被当成 condition。

---

## 3.2 纯工程 counterfactual 的定量影响

### C 的 datatype-only repair

仅规范以下表示。

- `string` 转换为完整 XSD IRI。
- `xsd:*` 转换为完整 XSD IRI。
- 裸的 XSD HTTP URI 添加 Turtle 要求的 IRI 定界符。

不改变 class、relation、attribute binds、join 和 conditions。

| Benchmark | 原始 | 修复后 | 提升 |
|---|---:|---:|---:|
| Micro | .60136 | **.71801** | +.11664 |
| Real | .13715 | **.29958** | +.16243 |

11 个 BadSyntax 全部恢复为可评分状态。

| C−O micro 差距 | Estimate | 95% Bootstrap CI |
|---|---:|---|
| 原始 | −.11788 | [−.21497, −.02803] |
| datatype-only repair 后 | **−.00123** | [−.06517, .05887] |

因此，原始 Burr micro 排名给出的强烈算法优劣结论无法维持。

### E 的 predicate qualification repair

仅在 DDL 能使裸谓词左值唯一归属某张表时添加表限定。

13 个 invalid_prediction 中恢复 4 个。

| Scenario | 修复后 Macro F1 |
|---|---:|
| `attributes/boolean_relation/process` | .0606 |
| `complex/scenario_e/paper` | .9020 |
| `complex/scenario_f/reviewer` | .3399 |
| `hierarchy/denormalized/reviewer_1` | .6222 |

E 的 micro Macro F1 从 .52140 提升到 .55704。

其余 9 个仍然受到谓词语义和语法表达能力限制。

[谓词修复结果](burr_evo_qualify.csv)

### 三者共同成功的 31 个 Micro 场景

| 方法 | 共同有效 Macro F1 |
|---|---:|
| C | .79217 |
| O | .78583 |
| E | .72272 |

C−O 的配对区间为 [−.05205, .06502]。

---

## 3.3 Eight-Category Micro-benchmark Heatmap

以下采用 Mapping-based Precision / Recall，各场景等权，无效结果计零。

![Burr 八类场景 Class Relation Attribute Precision Recall](burr_pr.png)

### 完整数值表

每格顺序为 **Class P/R · Relation P/R · Attribute P/R**。

| Category | n | 有效 C/O/E | Coding Agent | OGDA | EvoOntology |
|---|---:|---:|---|---|---|
| basic | 12 | 10/12/10 | .833/.833 · .833/.833 · .583/.562 | **1/1 · 1/1 · .917/.917** | .688/.708 · .833/.833 · .833/.833 |
| attributes | 7 | 4/7/5 | .571/.464 · .429/.429 · .266/.314 | .857/.556 · .286/.286 · .535/.648 | .500/.378 · .571/.571 · .492/.600 |
| complex | 7 | 6/7/4 | .857/.602 · .595/.401 · .602/.528 | .857/.507 · .486/.378 · .589/.589 | .405/.357 · .333/.294 · .346/.268 |
| hierarchy | 5 | 3/5/4 | .467/.367 · .400/.400 · .600/.600 | .600/.340 · .800/.800 · .870/.867 | .383/.273 · 0/0 · .537/.581 |
| nm_tables | 9 | 8/9/8 | .889/.889 · .833/.889 · .778/.778 | 1/.944 · .667/.741 · 1/.944 | .565/.889 · **.185/.444** · .889/.889 |
| normalized | 8 | 6/8/6 | .592/.592 · **.125/.125** · .673/.655 | .760/.696 · **.292/.312** · .944/.859 | .500/.579 · **.167/.188** · .678/.651 |
| one_to_n | 4 | 3/4/2 | .750/.750 · .250/.250 · .750/.750 | .917/1 · .250/.250 · 1/1 | .417/.500 · .083/.250 · .500/.500 |
| one_to_one | 2 | 2/2/2 | .667/.500 · **0/0** · 1/1 | .750/.500 · **0/0** · 1/1 | .500/.500 · .167/.500 · 1/1 |
| **Micro** | **54** | **42/54/41** | .730/.667 · .531/.515 · .620/.609 | .875/.745 · .569/.571 · .848/.840 | .523/.567 · .370/.436 · .666/.670 |

[完整精度、召回及 valid-only 附表](burr_groups.csv)

### 必须处理 Empty-set scoring

Burr 在有效场景中，当预测集和金标集均为空时给满分。

54 个 micro 场景中：

- 17 个没有金标关系。
- 10 个没有金标属性。
- 5 个 hierarchy 场景全部没有金标 object property。

因此 hierarchy 的关系分数不能直接解释为继承建模成功率。

| Relation F1 | C | O | E |
|---|---:|---:|---:|
| 全部 54 场 | .5137 | .5617 | .3843 |
| 仅 Gold relation 非空的 37 场 | **.4524** | .3874 | .2905 |
| 再限制各自有效场景 | .5772 | .3874 | .3981 |
| 有效且有 GT 关系仍得零 | 10/29 | **20/37** | 11/27 |

OGDA 的全部 micro 关系 F1 最高，但限定金标明确存在关系的 37 个场景后，Coding Agent 的得分更高。

### 有效输出中的建模失分贡献

按 54 个 micro 场景、三项 F1 等权，分解为主分百分点。

| 方法 | Class loss | Relation loss | Attribute loss |
|---|---:|---:|---:|
| C | 3.114 | **8.804** | 5.725 |
| O | 7.490 | **14.610** | 5.977 |
| E | 7.866 | **12.500** | 3.420 |

**三者在有效输出中最大的建模失分全部来自 Relation。**

[分项失分复算](burr_loss.csv)

---

## 3.4 到底哪些 RDB-to-Ontology patterns 失败

以下场景 ID 用 `/` 替代目录名称中的 `__`，省略统一前缀 `micro__`。

### Pattern 1 — Missing PK / FK

| Subgroup | n | C Macro F1 | O Macro F1 | E Macro F1 |
|---|---:|---:|---:|---:|
| no_pk_available | 3 | .8889 | .8889 | .6667 |
| no_fk_available | 2 | .9762 | 1.0000 | .3889 |
| 含复合 PK 的场景 | 20 | .6805 | .6707 | .5776 |

缺少显式 PK/FK 本身没有使所有方法立即崩溃。

在简单的一对多样例中，C/O 能通过字段名称和数据进行恢复。

但在 `nm_tables/no_constraints/course_requirement` 中：

- C 满分。
- O 只恢复一个类，Relation F1 为 0。
- E 输出谓词无法解析。

缺键和桥表结构同时出现时，推断难度明显提高。

### Pattern 2 — N:M Bridge vs Reified Bridge Class

`nm_tables/general` 五个标准桥表场景的关系 P/R：

| 方法 | Precision | Recall |
|---|---:|---:|
| C | 1.000 | 1.000 |
| O | .900 | 1.000 |
| E | **.200** | .600 |

#### 具体实例 `nm_tables/general/employee_skill`

Gold：

```text
Employee --has_skill--> Skill

employee.id = employee_skill.employee_id
skill.id    = employee_skill.skill_id
```

E 生成三个类：

```text
Employee
Skill
EmployeeSkill
```

以及三条关系：

```text
EmployeeSkill → Employee
EmployeeSkill → Skill
Employee → Skill
```

最后一条命中，另外两条构成额外预测。

- Relation Precision = 1/3。
- Recall = 1。
- F1 = .500。

#### 反例 `nm_tables/additional_attributes/group_1`

此时 GT 需要 `UserGroup` 桥实体及其两条关系。

O 虽然生成 `Membership`，但缺少对应的 object properties。

| 方法 | Relation F1 |
|---|---:|
| C | .6667 |
| O | 0 |
| E | .8000 |

**研究问题在于如何判定桥表是否具有独立身份、属性和生命周期。**

无条件折叠和无条件实体化都会产生错误。

### Pattern 3 — Composite Keys & N-ary Relationships

`nm_tables/composite_keys/university_1` 的 Gold 是 Student 到 Course 的一个关系，需要五个等式。

```text
Student(planned_graduation_year, first_name, last_name)
Course(semester, course_name)
```

E 正确恢复了这些物理列，但将 Enrollment 单独实体化，进而生成两条独立关系。

C/O 的 Relation F1 均为 1，E 为 0。

`nm_tables/ternary_relation/textbook_course_instructor` 中，C 遇到 datatype 错误，O Relation F1 为 .5714，E 为 0。

这说明正确找到全部 FK 列仍不能保证图结构正确。

### Pattern 4 — Single-table Class Splitting

`normalized/multiple_concepts_same_table/library`

Gold 用单张 book 表构建：

```text
Book   ← book.isbn
Author ← book.author
Book --writtenBy--> Author
```

由于来自同一行，该关系不需要额外 join。

C 输出：

```text
book.author = author.author
```

其中 author 是额外假设的物理来源。

O/E 输出：

```text
book.author = book.author
```

三者关系 F1 均为 0。

C/O 的 Class F1 都为 1，说明错误发生在实体身份之间的关系映射。

### Pattern 5 — Horizontal / Vertical Partitioning

#### 水平分区 `normalized/same_concept_multiple_tables/library`

GT 在 `book` 和 `book_2` 上分别建立同一 Book 概念的两个 mapping。

- C 的映射因 datatype 无效而被屏蔽。
- O 仅生成一个 Book mapping。
- E 生成五个类映射。

#### 纵向分区 `hierarchy/normalized/reviewer_1`

GT 中 Author、Reviewer 继承 Person，并使用共同的 `person.pid` 作为身份，通过子表连接确定成员资格。

O 生成了 `subClassOf`，但直接采用 `author.pid`、`reviewer.pid` 作为独立映射身份。

Class F1 仅为 .3333。

显式写出继承文本，并不能证明继承映射保持了实体身份。

### Pattern 6 — Boolean-as-Class / Boolean-as-Relation

`attributes/boolean_relation/beverages`

Gold 包含 Beverage 和六个 Ingredient 映射。

例如：

```text
beverage.contains_caffeine = 'True'
```

该条件决定 `contains` 关系是否存在。

C 把六个布尔条件放入 join，导致解析失败。

O 只恢复 Beverage，没有对应的关联边。

E 生成退化自连接：

```text
beverage.id = beverage.id
```

O/E 的 Class F1 均为 .25，Relation F1 均为 0。

### Pattern 7 — SQL WHERE、角色分割与条件映射

按 GT 是否实际包含条件映射进行分组。

| GT subgroup | n | C Macro F1 | O Macro F1 | E Macro F1 |
|---|---:|---:|---:|---:|
| 有条件 | 8 | .3774 | .4243 | **.0554** |
| 无条件 | 46 | .6403 | .7705 | .6024 |

8 个含条件场景中，C/O/E 实际输出至少一条条件的分别为 4、0、6 个。

E 有条件建模尝试，但经常无法编译。

具体实例 `complex/scenario_e/paper`：

- GT 用 `person.type` 区分 Author、Reviewer。
- C 全部正确。
- O 只生成 Person、Paper，Class F1=.6667，Relation F1=1。
- E 有 Author、Reviewer 和对应条件，但裸 `type` 引发解析错误。

对 E 仅补全唯一表限定后，该场景 Macro F1 从 0 恢复到 **.9020**。

这个案例同时提供算法和编译层面的直接证据。

### Pattern 8 — Reflexive Self-Join

`one_to_n/binary_reflexive_n1/boss_employee`

Gold：

```text
employee.id = employee.boss_id
```

C 生成 `boss.id` 和 `subordinate.boss_id` 等角色别名。

O 生成：

```text
employee.id = employee.id
```

E 实际产生了正确 FK 边，但额外的 `LeafEmployee`、`RootEmployee` 分类包含裸列和子查询，导致整个 mapping 无效。

### Pattern 9 — Path Composition

`one_to_n/binary_n1_with_extra_table/extra_attribute`

三者的 Class F1 和 Attribute F1 均为 1，Relation F1 却全部为 0。

GT 需要合并：

```text
client.id  = orders.client_id
product.id = orders.product_id
```

形成单个关系映射。

C/E 将其分成两条 Order 的外键关系，O 没有输出对应边。

### Pattern 10 — One-to-One Role Identity

`one_to_one/binary_one_to_one_single_relation/marriage`

GT 通过同表 `person.id` 和 `person.spouse_id` 创建两个角色的 mapping，并由同一行确定关系。

三者均额外添加 join，Relation F1 全部为 0。

需要注意 Burr 的映射匹配对表达形状敏感。一些在另一套本体设计中合理的等价实体化，也可能无法匹配该 GT。

后续研究应同时评估 mapping fidelity 与实际查询行为等价性。

---

## 3.5 Real-World Breakdown — 为什么四个真实库差异如此大

### 实际 schema 与金标复杂度

| Database | Tables | Columns | FK | Composite PK | GT Classes | GT Relations | GT Attributes |
|---|---:|---:|---:|---:|---:|---:|---:|
| ISWC | 9 | 46 | 11 | 4 | 6 | 8 | 25 |
| RBA | 7 | 168 | 0 | 0 | 58 | 83 | 88 |
| Mondial | 46 | 182 | 69 | 30 | 33 | 66 | 85 |
| NPD | 70 | 974 | 96 | 46 | 80 | 105 | 682 |

### 原始 Macro F1

| Database | C | O | E |
|---|---:|---:|---:|
| ISWC | .5486 | .5302 | .2670 |
| RBA | 0，invalid_prediction | .1027 | .1388 |
| Mondial | 0，invalid_prediction | .0333 | 0，invalid |
| NPD | 0，malformed | 0，no_output | 0，invalid |
| **平均** | **.13715** | **.16655** | **.10145** |

仅 6/12 个真实库运行得到了可用 mapping。

更严格的 Name-based Relation F1 在这 6 个有效输出上全部为 0。

### Case Burr-R1 — ISWC

三种方法都能完成。

| 方法 | Pred C/R/A | TP C/R/A | Macro F1 |
|---|---|---|---:|
| C | 5/7/29 | 4/3/14 | .5486 |
| O | 4/4/28 | 3/3/13 | .5302 |
| E | 9/9/15 | 4/1/3 | .2670 |

E 的关系精度为 1/9。

ISWC 是小型、有明确 PK/FK、关系骨架可辨认的数据库。在这里仍然出现大量角色关系误判。

### Case Burr-R2 — RBA / SAP Enterprise

RBA 表数量仅为 7，却有 58 个 GT 类映射、83 个 GT 关系和 88 个属性。

物理表名为：

```text
bar
bc_to_sc
bcm
bpm
ind
scm
spm
```

全部七表均没有声明 PK/FK。

GT 还包含 33 个带条件的映射对象。

单张 BCM 表就使用多套身份：

```text
BusinessCapabilityFromDomain
    ← (Business_Domain, Master_ID_BD)

BusinessCapabilityFromArea
    ← (Business_Area, Master_ID_BArea)

BusinessCapabilityFromCapability
    ← (Business_Capability, Master_ID_BC)
```

三者需要识别多层业务身份和角色。

#### OGDA

O 已经正常收敛。

- 7 个 datasets。
- 24 个 accepted claims。
- 770,543 tokens。
- 0 个条件映射。

| Component | Pred | TP | Precision | Recall |
|---|---:|---:|---:|---:|
| Class | 7 | 5 | .714 | **.086** |
| Relation | 7 | 4 | .571 | **.048** |
| Attribute | 4 | 3 | .750 | **.034** |

其主要失败来自极低召回。七个物理表基本对应七个 class mappings，无法展开 58 个目标身份。

#### EvoOntology

| Component | Pred | TP | Precision | Recall |
|---|---:|---:|---:|---:|
| Class | 14 | 5 | .357 | .086 |
| Relation | 7 | 4 | .571 | .048 |
| Attribute | 18 | 10 | .556 | .114 |

E 增加了实体和属性预测数量，但类与关系的正确数量没有超过 O。

#### Coding Agent

C 的原始输出包含 11 类、9 关系、89 属性和 6 个带条件的映射对象。

datatype-only repair 后：

| Component | Precision | Recall |
|---|---:|---:|
| Class | .364 | .069 |
| Relation | 0 | 0 |
| Attribute | .326 | .330 |

Macro F1 恢复为 .1479。

**RBA 是本次最清晰的核心算法失败案例之一。** O 成功收敛，C 修复语法后也能评分，但两者都无法从缺少显式键的企业表中恢复数量庞大的业务身份与条件角色。

### Case Burr-R3 — Mondial

#### Coding Agent

已输出 40 个类、57 个关系、154 个属性。

由于裸 URI 在 Turtle 中引发 syntax error，原始评分为 0。

修复 datatype 后：

| Component | Precision | Recall | F1 |
|---|---:|---:|---:|
| Class | .5500 | .6667 | .6027 |
| Relation | .3509 | .3030 | .3252 |
| Attribute | .4481 | .8118 | .5774 |
| **Macro** | | | **.5018** |

这是典型的工程问题掩盖实际建模能力。

#### OGDA

- 消耗 1,002,798 tokens。
- 50 accepted claims。
- 最终只形成 6 个 datasets。
- 预测 3 个 classes、1 个 relation、5 个 attributes。

实际类别只有 Country、River、PopulationGroup。

唯一关系为：

```text
borders.country2 = borders.country1
```

三项实际 TP 为 1、0、2，Macro F1=.0333。

#### EvoOntology

- 14 个探索轮。
- 24 个提交轮。
- 20 evidence。
- 57 terms。
- 0 mappings、0 relations、0 constraints。

表明其分阶段构建存在明显的提交饥饿问题。

### Case Burr-R4 — NPD

NPD 包含 70 张表和 974 列，三者全部失败，但失败机制不同。

#### C — Context overflow

实际 transcript 中有 10 次 API retry。

错误信息中的上下文预算为：

```text
Maximum context      131,072
Input tokens        ≥ 99,073
Reserved output       32,000
Requested total     ≥131,073
```

工作目录仅留下：

```json
{"classes":[]}
```

这是合法 JSON，但缺少完整的 mapping schema。

#### O — Budget exhaustion

- 1,057,258 tokens。
- 45 accepted claims。
- 0 verified。
- 0 datasets。

#### E — Commit starvation

- 14 个探索轮。
- 24 个提交轮。
- 25 evidence。
- 0 terms、0 mappings、0 relations、0 constraints。

### 真实世界基准的结论

| 核心困难 | 代表库 |
|---|---|
| 角色关系建模与属性绑定 | ISWC |
| 隐式企业身份、一表多类、条件展开 | RBA |
| 大量复合键和连接路径、schema 覆盖 | Mondial |
| 上下文、探索预算、渐进物化 | NPD |

将真实库失败统一解释为 schema 太大，无法解释 RBA。将其全部解释为算法不行，也无法解释 C 在 Mondial 上通过纯类型修复恢复 .5018。

---

# 4. DABstep Open-200 — Why Graph Quality Fails to Transfer

## 4.1 实际离线 Semantic Layer 审计

三份构建的 context SHA-256 相同，构建产物摘要与评测使用的摘要一致。

| Artifact | C | O | E |
|---|---:|---:|---:|
| Build time | 1,810.90s | 622.10s | 228.55s |
| Context files mentioned | 7/7 | 7/7 | 7/7 |
| 直接映射或声明的业务字段 | 42/42 | 42/42 | 31/42 |
| Entity types | 6 | 7 | 原生 terms 类型体系 |
| Value types | 21 | 28 | 原生 terms 类型体系 |
| Concept mappings | 5 | 5 | 34 mappings |
| Physical joins / native relations | 3 | 4 | 8 |
| 显式 SQL metrics | 3 | 0 | 原生 metric terms |
| NL notes / native constraints | 6 | 0 | 12 |

E 的完整原生 store 包含：

```text
15 evidence
15 terms
34 mappings
8 relations
12 constraints
```

E 使用 12 个自行合成的问题进行冷启动，涉及 grain、merchant join、fee formula、通配符、ACI、fraud rate、intracountry 和 capture delay 等内容。

三种方法的字段总量不可直接等价，C/O 的字段包括物理列声明，E 的数字来自原生 mapping.column 的直接锚定。

[完整产物审计](dab_build_audit.json)

### 七份源文件的逐项对比

| Source | Coding Agent | OGDA | EvoOntology |
|---|---|---|---|
| `payments.csv` | 21/21 字段，PK、金额与计数指标 | 21/21，列和描述完整 | 15/21，部分时间分量和匿名标识未绑定 |
| `merchant_data.json` | 5/5，识别 merchant join 和 acquirer 数组 | 5/5，数组联结错误处理为标量 | 5/5，按列表元素关联银行 |
| `fees.json` | 12/12，NL 注释覆盖主要匹配维度 | 12/12，有字段说明与部分 null 语义 | 7/12 直接字段，另一些规则只存在于文字 |
| `acquirer_countries.csv` | 2/2，指出国家不足以反推出银行 | 2/2，缺数组展开 | 2/2，银行名有连接，国家端存在占位条件 |
| `merchant_category_codes.csv` | 2/2，指出数组与字典缺口 | 2/2，把费用 MCC 数组处理为普通等值键 | 2/2，商户 MCC 联结正确，费率关系采用 IN |
| `manual.md` | 金额欺诈率、费率、分档、ACI 标签 | null 与档位定义，缺少完整谓词 | 通配与地域明显，但部分码义及欺诈率错误 |
| `payments-readme.md` | 时间分量与匿名标识说明 | 物理列及实际值例子 | 卡组织识别较好，时间字段绑定不完整 |

### E 缺少直接映射的 11 个字段

Payments：

```text
card_number
ip_address
email_address
day_of_year
hour_of_day
minute_of_hour
```

Fees：

```text
account_type
capture_delay
is_credit
monthly_fraud_level
monthly_volume
```

部分字段仍出现在 E 的约束、描述或连接条件中。缺失直接 mapping 不等于完全没有语义信息。

---

## 4.2 对真实业务数据进行独立核验

### 输入规模

| 数据对象 | 数量 |
|---|---:|
| Payments | 138,236 |
| Unique psp_reference | 138,236 |
| Merchant records | 30 |
| 有交易的 merchants | 5 |
| Fee rules | 1,000 |
| Acquirers | 8 |
| MCC reference records | 769 |
| Fee 中不同 MCC | 49 |
| MCC 字典缺失 | 7 |

17/30 个商户关联多个 acquirer。

8 个银行中，3 个位于美国、2 个位于荷兰，因此国家不是银行的唯一标识。

七个费用规则使用但字典缺失的 MCC 为：

```text
3003, 5412, 5736, 5911, 7231, 8000, 8742
```

源文档和实际值也存在冲突。

`payments-readme.md` 举例使用 Visa、MasterCard 等名称，实际数据为：

```text
GlobalCard
NexPay
SwiftCharge
TransactPlus
```

其 acquirer country 枚举还漏掉了实际出现的 GB 和 US。

这些差异说明文档中的定义需要通过真实数据进行核验。

[原始上下文统计](context_stats.json)

---

## 4.3 Fee Matching Rule Audit

### 真实通配符分布

| Fee field | null 数量 | Empty array 数量 |
|---|---:|---:|
| account_type | 0 | **720** |
| merchant_category_code | 0 | **127** |
| aci | 0 | **112** |
| capture_delay | **500** | 0 |
| monthly_fraud_level | **900** | 0 |
| monthly_volume | **800** | 0 |
| is_credit | **100** | 0 |
| intracountry | **561** | 0 |

1,000 条费用规则中：

- 998 条至少有一个 null。
- 792 条至少有一个空数组。

因此，忽略通配符会改变绝大多数规则的适用范围。

### 逐规则对比

| Semantics | C | O | E |
|---|---|---|---|
| Fee formula `/10000` | 有 | 有描述 | 有明确定义 |
| null wildcard | 有 | 部分字段说明 | 有显式约束 |
| `[]` wildcard | 有 | 未明确恢复 | 有显式约束 |
| is_credit | 描述正确 | 有 null 说明 | 原生关系使用严格等值 |
| ACI | 有手册标签和空数组说明 | 普通数组描述 | 有 IN，但缺空列表分支，码义有误 |
| Intracountry | 有正确判断 | 有概念描述 | 有正确地域计算及 null 分支 |
| Capture delay | 有档位说明 | 有值枚举 | 有明确数值与特殊模式说明 |
| Monthly volume | 有档位描述 | 有字段说明 | 无完整可执行匹配 |
| Monthly fraud | 有金额口径说明 | 有档位说明 | fraud metric 使用错误的笔数口径 |
| 多规则同时匹配 | 明确假设单条规则 | 未建立执行语义 | 未建立完整执行语义 |
| 可直接执行的完整 Fee contract | **无** | **无** | **无** |

### C 的关键缺陷

C 的 `Payment.fee_rule` 实际是 `nl_only=true`。

它已经描述很多重要条件，但另外提出两项与复算冲突的假设。

1. 每笔交易由单条匹配的费用规则定价。
2. 月统计不存在于输入数据，因此无法完成月度条件匹配。

实际支付数据已包含计算自然月统计所需的字段。

其商户 capture delay 的注释还有直接数值错误。

| Capture delay | C 注释 | 实际 |
|---|---:|---:|
| manual | 9 | 8 |
| immediate | 9 | 6 |
| 1 | 9 | 6 |
| 2 | 6 | 4 |
| 7 | 7 | 6 |

文字注释计数相加甚至超过商户总数 30。

### O 的关键缺陷

O 对物理字段具有良好覆盖，但原始产物没有 metric 和完整 fee rule 约束。

其四条连接中存在两种危险的类型不匹配：

```text
merchants.acquirer = acquirers.acquirer
fees.merchant_category_code = category_codes.mcc
```

实际左侧均为数组类型。

第一条需要元素展开或 membership，第二条还需要空数组通配语义。

O 对 `account_type` 的描述仅指出该字段可能为空，未明确空列表代表适用于所有账户类型。

### E 的关键矛盾

E 的 `c_fee_null_wildcard` 正确说明了 null 和空列表的通配语义。

然而 `r_payment_fee_rule` 的直接关系条件大致为：

```sql
payments.card_scheme = fees.card_scheme
AND payments.aci IN fees.aci
AND merchant_data.merchant_category_code
    IN fees.merchant_category_code
AND payments.is_credit = fees.is_credit
AND (
    fees.intracountry IS NULL
    OR fees.intracountry =
       (payments.issuing_country = payments.acquirer_country)
)
```

该表达式缺少：

- ACI 和 MCC 空数组通配。
- is_credit null 通配。
- account_type。
- capture_delay。
- monthly_volume。
- monthly_fraud_level。

另外两个经过实际手册核验的错误：

| E 生成内容 | 实际手册 |
|---|---|
| ACI C = Cardholder present | Tokenized card with mobile device |
| Account type F = Fitness | Platform - Franchise |

因此，同一 store 内部可能同时存在正确的自然语言约束和不完整的关系谓词。

---

## 4.4 Analytical Contract Reconstruction — 复算 57 道交易关联题

这部分使用公开数据和开放题金标进行事后错误诊断，没有改变任何原始评测结果。

### Step 1 — Natural-month aggregation

按照 `manual.md` 第 79–95、225 行计算。

对商户 \(m\) 和自然月 \(t\)：

\[
V_{m,t}=\sum_{p\in(m,t)}p.\mathrm{eur\_amount}
\]

\[
F_{m,t}=
\frac{\sum_{p\in(m,t)}
p.\mathrm{eur\_amount}\cdot
\mathbf 1[p.\mathrm{fraud}]}
{\sum_{p\in(m,t)}p.\mathrm{eur\_amount}}
\]

分档：

| Dimension | Tiers |
|---|---|
| Monthly volume | `<100k`, `100k-1m`, `1m-5m`, `>5m` |
| Monthly fraud | `<7.2%`, `7.2%-7.7%`, `7.7%-8.3%`, `>8.3%` |
| Capture delay | `<3`, `3-5`, `>5`, `immediate`, `manual` |

中间共享边界采用归入高档的约定，最高阈值的相等值仍归前档。未被当前数据命中的边界约定还需独立验证。

**60 个 merchant-month 中，45 个在改用笔数欺诈率后发生 fraud tier 变化。**

因此 E 对 `t_fraud_rate` 的分母定义错误会系统性影响月度规则。

### Step 2 — Typed predicates

对每个候选费率规则：

- `card_scheme` 必须相等。
- `is_credit` 为 null 或与交易一致。
- `intracountry` 为 null 或与发卡国、收单国相等判断一致。
- `aci`、`account_type`、MCC 为空数组或包含对应值。
- capture delay 为 null 或符合分档。
- 两个月度条件分别为 null 或命中所属档位。

手册明确规定 null 通配。空数组语义另外通过下述 41 道静态题与 57 道交易关联题交叉验证。

### Step 3 — Preserve Match Multiplicity

保留所有匹配交易与规则的组合。

| 每笔交易匹配规则数 | 交易笔数 |
|---:|---:|
| 0 | 56,464 |
| 1 | 39,711 |
| 2 | 31,186 |
| 3 | 9,002 |
| 4 | 1,455 |
| 5 | 171 |
| 6 | 101 |
| 7 | 122 |
| 8 | 7 |
| 9 | 17 |
| **总计** | **138,236** |

合并后：

- 42,061 笔交易匹配多条规则。
- 总匹配对数为 137,433。
- 最大匹配数为 9。

这直接否定了 C 的单规则假设对于本批开放题的普遍适用性。

### Step 4 — Fee aggregation

\[
\mathrm{Fee}(p,r)=
r.\mathrm{fixed\_amount}
+
\frac{r.\mathrm{rate}\cdot p.\mathrm{eur\_amount}}{10000}
\]

\[
\mathrm{TotalFee}(Q)=
\sum_{p\in Q}\sum_{r:\mathrm{Match}(p,r)}
\mathrm{Fee}(p,r)
\]

对于特定日期的问题，仍然需要先使用完整自然月计算档位，再限制目标日期。

### 复算结果

| Task subtype | n | C | O | E | D | 诊断计算复现金标 |
|---|---:|---:|---:|---:|---:|---:|
| Payment-linked fee IDs | 21 | 4 | 2 | 10 | 4 | **21** |
| Total fees | 23 | 0 | 0 | 0 | 0 | **23** |
| Relative rate change | 13 | 6 | 6 | 9 | 7 | **13** |
| **合计** | **57** | **10** | **8** | **19** | **11** | **57** |

ID 集合完全一致，金额误差不超过 0.005 欧元。

另外，MCC 变更复现 11/11，流量切换复现 6/6。

### Controlled Rule Ablation

只改变一项计算语义，保持其他步骤一致。

| 复算规则变化 | 金标一致 /57 | 三图共同答错的 34 题中仍一致 |
|---|---:|---:|
| 完整匹配合同 | **57** | **34** |
| Fraud 改为笔数比 | 37 | 18 |
| 去掉两个月度条件 | 13 | 2 |
| 仅去掉 monthly volume | 13 | 2 |
| 仅去掉 monthly fraud | 22 | 10 |
| 去掉 intracountry | 18 | 3 |
| 去掉 capture_delay | 13 | 2 |
| 去掉 ACI | 2 | 0 |
| is_credit 改严格等值 | 13 | 2 |
| 数组必须非空且显式包含 | **1** | **0** |
| 仅执行 E 原生关系字面条件 | **1** | **0** |

若每笔交易先对多个匹配规则取平均，再进行总额累加，则 23 道 total_fee 中 **0/23** 符合金标。

这组实验对归因非常重要。

在当前公开题上，错误的 wildcard、tier、multiplicity 和 aggregation 语义能够单独造成大规模答案错误。

各项 ablation 之间有交互，不能把丢失题数直接相加。

本实验是观察过题型与金标后的事后诊断，不应作为 WitnessGraph 的新 end-to-end benchmark 成绩。

[规则复算脚本](rules.py) · [57 题逐题复算与消融](fee_pipeline.json) · [其他费用题复算](fee_extensions.csv)

---

## 4.5 800 个任务结果的 Discordant Task-Flip Analysis

主指标采用 `audited_ext_correct`。

| 方法 | Official correct | Audited correct | Audited accuracy |
|---|---:|---:|---:|
| C | 76 | 75 | 37.5% |
| O | 56 | 55 | 27.5% |
| E | 82 | 83 | **41.5%** |
| D | 55 | 57 | 28.5% |

审计口径分别改变 1、1、3、4 个题目的判定。

### Easy / Hard 与原始任务族

下面 `E-O`、`E-D` 和 `C-E` 依次表示前者独对 / 后者独对，仅比较这两种方法。

`E胜OD` 表示 E 正确且 O、D 均错误，允许 C 同时正确。

| Group | n | C/O/E/D 正确 | E-O | E-D | C-E | E胜OD | 三图共错 | 四臂共错 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **全部** | **200** | **75/55/83/57** | **40/12** | **37/11** | **15/23** | **27** | **96** | **93** |
| Easy | 34 | 28/27/25/29 | 0/2 | 0/4 | 4/1 | 0 | 4 | 2 |
| Hard | 166 | 47/28/58/28 | 40/10 | 37/7 | 11/22 | 27 | 92 | 91 |
| Easy fraud | 8 | 6/6/5/6 | 0/1 | 0/1 | 1/0 | 0 | 1 | 1 |
| Easy general | 24 | 21/20/19/22 | 0/1 | 0/3 | 3/1 | 0 | 2 | 0 |
| Easy N/A | 2 | 1/1/1/1 | 0/0 | 0/0 | 0/0 | 0 | 1 | 1 |
| Hard average_fee | 30 | 12/6/12/0 | 8/2 | 12/0 | 5/5 | 8 | 12 | 12 |
| Hard counterfactual_aci | 12 | 0/0/0/0 | 0/0 | 0/0 | 0/0 | 0 | 12 | 12 |
| Hard fee_delta | 24 | 6/7/10/7 | 5/2 | 5/2 | 1/5 | 2 | 12 | 12 |
| Hard fee_ids | 32 | 14/3/20/8 | 18/1 | 13/1 | 2/8 | 12 | 9 | 9 |
| Hard general | 45 | 15/12/16/13 | 9/5 | 7/4 | 3/4 | 5 | 24 | 23 |
| Hard total_fees | 23 | 0/0/0/0 | 0/0 | 0/0 | 0/0 | 0 | 23 | 23 |

进一步使用公开题面定义后验任务子类。

| Diagnostic group | n | C/O/E/D 正确 | E-O | E-D | C-E | 三图共同失败 |
|---|---:|---:|---:|---:|---:|---:|
| 所有 hard fee | 160 | 45/25/57/26 | 39/7 | 37/6 | 10/22 | 90 |
| 静态费用规则 | 62 | 29/12/28/7 | 19/3 | 22/1 | 7/6 | 26 |
| 需交易联结的规则 | 98 | 16/13/29/19 | 20/4 | 15/5 | 3/16 | 64 |
| 自然月分组 | 6 | 2/3/1/2 | 1/3 | 0/1 | 1/0 | 2 |
| 含 fraud 关键词 | 21 | 6/6/5/6 | 0/1 | 0/1 | 1/0 | 14 |
| merchant 或活跃商户名 | 112 | 24/22/35/27 | 21/8 | 15/7 | 5/16 | 67 |

最后两类是重叠关键词集合。

### 最重要的配对结论

- Easy 中 E 比 O 少 2 题，比 D 少 4 题。
- Hard 中 E 比 O 和 D 均多 30 题。
- E 同时击败 O、D 的 27 题全部是 hard fee 问题。
- 其中 16 题 C 也正确，11 题只有 E 正确。
- C 四臂独对 9 题。
- O 四臂独对 3 题。
- D 四臂独对 3 题。
- 四臂全对 31 题。
- 四臂全错 93 题。

E 的四臂独胜任务 ID：

```text
1275, 1312, 1343, 1489, 1685, 1704,
1744, 1784, 2316, 2524, 2565
```

C 的四臂独胜任务 ID：

```text
47, 61, 68, 1467, 1531, 1615, 1643, 1679, 1775
```

[200 题逐题配对](dab_200_paired.csv) · [全部任务分组](dab_groups.csv)

### 统计显著性及其限制

| 对照 | 配对胜/负 | 净增 pp | 双侧精确 McNemar p | 18 个子题型整组翻转 p | 9 个原始 family 整组翻转 p |
|---|---:|---:|---:|---:|---:|
| E−O | 40/12 | +14 | .000128 | .04785 | .125 |
| E−D | 37/11 | +13 | .000222 | .04785 | .250 |
| C−E | 15/23 | −4 | .25588 | .51270 | .4375 |
| C−O | 34/14 | +10 | .00552 | .11719 | .1875 |
| C−D | 30/12 | +9 | .00792 | .18750 | .3125 |
| O−D | 14/16 | −1 | .85554 | .90234 | .875 |

题级 McNemar 支持 E 相对 O/D 的显著优势。

然而 DABstep 存在大量重复模板。将相同题型的任务作为整体交换两种方法的结果后，证据明显减弱。

特别是按九个原始 family 整组翻转时，E−O、E−D 的 p 已经分别为 .125 和 .250。

因此，这一优势在 Open-200 内具有明确实用意义，跨任务族与跨数据湖的泛化仍需独立实验。

[题级配对检验](dab_paired_tests.csv) · [任务族敏感性分析](dab_cluster_sensitivity.json)

---

## 4.6 工具调用、预算与真实证据边界

### 工具统计

| 指标 | C | O | E | D |
|---|---:|---:|---:|---:|
| 正常停止 | 93 | 90 | 107 | 84 |
| 正常停止且正确 | 53 | 36 | 60 | 32 |
| hit_turn_limit | 107 | 110 | 93 | 116 |
| 触顶仍答对 | 22 | 19 | 23 | 25 |
| 发生工具错误的题数 | 52 | 61 | 34 | 66 |
| 工具错误总数 | 64 | 87 | 38 | 84 |
| 工具调用总数 | 2,252 | 2,321 | 1,972 | 2,410 |
| 调用 resolve 的题数 | 172 | 178 | 187 | 0 |
| run_sql | 781 | 807 | 254 | 1,355 |
| run_python | 565 | 593 | 843 | 560 |
| read_file | 403 | 425 | 372 | 495 |
| Prompt tokens | 14,058,636 | 14,665,082 | **20,315,362** | 16,177,772 |
| Completion tokens | 259,798 | 263,246 | **374,344** | 238,541 |

E 更频繁使用 Python，较少依赖 SQL，工具错误总量也最低。

同时，E 的输入 token 消耗比 C 多约 44.5%。

这意味着 E 的收益与语义信息、检索返回量、工具选择和求解过程共同相关。

### 关于“完整 800 条工具轨迹”的严格说明

实际检查 `baselines_eval/dabstep_harness.py` 第 419–445 行后，可以确认最终 JSONL 持久化的是：

- task ID、prediction、gold。
- turns 与 status。
- tool_counts。
- tool_error_counts。
- truncated_call_count。
- token 数和判分结果。

**这些 JSONL 没有保留逐次 SQL/Python 代码、检索关键词、工具返回体和完整推理轨迹。**

因此，可以确定某题调用了多少次工具，也能独立复现预测数字对应的计算方式，但无法从当前文件恢复 solver 当时实际写出的完整谓词。

下文对具体错误计算的归因采用独立数值复算，并明确区分实际记录与事后检索实验。

### 额外实验 — 三个 Semantic Catalog 的检索可见性

采用一致的只读检索协议：

1. 原题全文作为 query。
2. `kind=all`。
3. browse 前 6 个 ID。
4. resolve 前 5 个 ID。
5. 检查具体规则信息是否出现在返回内容。

| Probe | C | O | E |
|---|---:|---:|---:|
| 200 题返回 JSON 字符数中位数 | 3,058 | 3,085 | **24,615** |
| 达到 catalog 预览限制 | 0 | 0 | 63 |
| 41 个静态规则题出现空数组说明 | 13 | 0 | **41** |
| 41 题仅使用 term 检索时出现空数组说明 | 0 | 0 | **41** |
| 57 个交易联结题出现空数组说明 | 2 | 0 | **57** |

E 的关系、映射、约束和证据以较大的相关上下文共同返回，使费用规则具有更高的可见性。

但 E 在任务 1275 和 1280 的这套检索探测中返回完全相同的结果，实际却一题正确、一题错误。

这表明规则可见性与规则执行正确性之间仍有显著差距。

该实验是确定性的事后 catalog probe，没有伪装成原始 solver 轨迹。

[检索实验脚本](catalog_probe.py) · [1,200 个检索探测记录](probe.csv) · [实际工具统计](dab_tool_stats.json)

---

## 4.7 E WON，O 与 Direct LOST 的真实案例

下文工具向量顺序为：

`browse / resolve / SQL / Python / read_file`

星号表示触及工具轮次上限。

### Case DAB-1 — Task 1275

SwiftCharge、10 EUR、信用交易的平均费用。

| 方法 | Prediction | 工具向量 |
|---|---:|---|
| C | .122408 | 1/1/0/2/2 |
| O | .122408 | 1/1/0/2/2 |
| E | **.120609** | 1/1/0/3/2 |
| D | .122408 | 0/0/0/9/2* |
| Gold | **.120609** | |

独立计算：

| Predicate | 规则条数 | Average fee |
|---|---:|---:|
| `is_credit=True` | 125 | .122408 |
| `is_credit=True OR is_credit IS NULL` | 156 | **.120609** |

三个失败预测与严格筛选结果完全一致。

E 的预测与真实通配计算一致。其原生 store 恰好存在显式 null wildcard 定义。

### Case DAB-2 — Task 1343

Account type H，酒吧相关 MCC，SwiftCharge，50 EUR。

| 方法 | Prediction |
|---|---:|
| C | .294000 |
| O | .294000 |
| E | **.345407** |
| D | .294000 |
| Gold | **.345407** |

严格要求账户类型和 MCC 显式出现，仅匹配 5 条。

允许两个数组的空列表通配，匹配 86 条。

E 有 2 次 browse、1 次 resolve、3 次 Python、1 次文件读取，未触顶。

O 有 2 次 browse、1 次 resolve、1 次 SQL、4 次 Python、1 次文件读取，同样未触顶。

这组翻转可以排除单纯超时解释。

### Case DAB-3 — Task 1489

查询 `account_type=F`、`aci=F` 适用的 Fee IDs。

| 方法 | 返回 ID 集合 |
|---|---|
| C | 严格过滤对应的 7 个 |
| O | 严格过滤对应的 7 个 |
| E | **完整 144 个** |
| D | 严格过滤对应的 7 个 |

E 的调用记录为 1/1/0/2/0。

它在没有额外读取原始文件的情况下完成了查询，输出与通配规则的完整集合一致。

其余三臂的 7 个 ID 均可由严格数组交集复现。

### Case DAB-4 — Task 1685

Belles_cookbook_store 在 2023 年第 300 天的适用费率 ID。

独立计算：

- 38 笔交易。
- 19 个支付与费率匹配对。
- 9 个不同 Fee IDs。

正确答案：

```text
64, 286, 381, 394, 473, 477, 572, 813, 960
```

| 方法 | Prediction | 工具错误数 |
|---|---|---:|
| C | Not Applicable | 1 |
| O | 从 100、101、102 等开始的错误集合 | 2 |
| E | **完整正确集合** | 0 |
| D | Not Applicable | 1 |

四种方法均触顶。

E 实际工具向量为 2/1/2/6/3，表现出跨文件处理和 Python 分析的优势。

### Case DAB-5 — Task 2316

9 月 Martinis_Fine_Steakhouse 的 Fee ID 16 相对费率改为 99。

| 方法 | Prediction |
|---|---:|
| C | .6504 |
| O | .6504 |
| E | **.058536** |
| D | 1.626 |
| Gold | **.06** |

独立交易级差额计算为 .058536，E 正确。

四种方法均触顶。E 使用 5 次 SQL 和 3 次 Python，O 使用 10 次 SQL 且没有 Python 调用。

该案例支持 E 在部分交易关联计算中能有效组合 semantic hints 与计算工具。

---

## 4.8 C 与 E 的反向翻转

| Task subtype | n | C correct | E correct | C 单胜 / E 单胜 |
|---|---:|---:|---:|---:|
| Account-type average fee | 10 | 9 | 4 | **5/0** |
| MCC average fee | 10 | 3 | 7 | 0/4 |
| Credit average fee | 10 | 0 | 1 | 0/1 |
| Static fee IDs | 11 | 10 | 10 | 1/1 |
| Payment-linked fee IDs | 21 | 4 | 10 | 1/7 |
| Rate change | 13 | 6 | 9 | 1/4 |
| 需交易联结的全部题目 | 98 | 16 | 29 | **3/16** |

### Case DAB-6 — Task 1531，C 独胜

SwiftCharge、账户类型 R、100 EUR 平均费用。

| 计算方式 | 匹配规则 | 平均费用 |
|---|---:|---:|
| 严格筛选账户类型 | 40 | .627000 |
| 空列表通配 | 236 | **.613347** |

| 方法 | Prediction | 工具向量 |
|---|---:|---|
| C | **.613347** | 1/1/0/5/1 |
| O | .627000 | 1/1/0/5/1 |
| E | .627000 | 1/1/0/4/1 |
| D | .627000 | 0/0/0/5/2 |

所有方法均未触顶，也没有工具错误。

E 虽然明确保存了空列表通配规则，最终仍给出了严格筛选的数值。

这说明自然语言语义层不能保证每次计算都遵守同一合同。

### 41 道静态通配题的总体指纹

30 道均费题和 11 道 ID 查询均可由通配计算复现 GT。

| Prediction classification | C | O | E | D |
|---|---:|---:|---:|---:|
| 与 wildcard 计算一致 | 22 | 7 | 22 | 4 |
| 与错误 strict 计算一致 | 17 | 33 | 19 | 36 |
| 其他结果 | 2 | 1 | 0 | 1 |

27 个 E 同时战胜 O 和 D 的任务中，有 **14 个**属于该组。

这 14 个均表现为：

- E 输出完整 wildcard 结果。
- O 输出 strict 结果。
- D 输出 strict 结果。

[41 题通配符逐题计算](fee_wildcards.csv)

---

## 4.9 Where ALL THREE STILL FAILED

用户提出的 58.5% headroom 对应 E 单方法失败率。

需要进一步区分：

| Failure population | Tasks | Share |
|---|---:|---:|
| E 未解决 | 117 | 58.5% |
| E 失败但 C 或 O 可以解决 | 21 | 10.5% |
| **三种图方法共同失败** | **96** | **48.0%** |
| 四种方法全部失败 | 93 | 46.5% |
| 仅 D 能解决 | 3 | 1.5% |

三种图方法的事后 oracle union 为 104/200，即 52.0%。

四臂 oracle union 为 107/200，即 53.5%。

这里的 oracle 只描述互补性上限，无法在不观察答案的情况下直接实现。

### 96 道共错题的互斥分解

| 任务桶 | 总题数 | C/O/E/D 错题 | 三图共错 | 四臂共错 | 共错中三图均触顶 | 共错中三图均无工具错且未触顶 |
|---|---:|---|---:|---:|---:|---:|
| 关联交易，除 ACI 反事实 | 86 | 70/73/57/67 | **52** | 51 | 49 | 0 |
| ACI 反事实 | 12 | 12/12/12/12 | 12 | 12 | 12 | 0 |
| ACI/MCC 最贵 | 14 | 14/14/14/14 | 14 | 14 | 0 | 10 |
| 静态通配 | 41 | 19/34/19/37 | 12 | 12 | 0 | 12 |
| 自然月分组 | 6 | 4/3/5/4 | 2 | 2 | 0 | 2 |
| 卡组织平均价格 | 7 | 0/2/1/4 | 0 | 0 | 0 | 0 |
| Easy | 34 | 6/7/9/5 | 4 | 2 | 2 | 1 |
| **总计** | **200** | **125/145/117/143** | **96** | **93** | **63** | **25** |

在 96 个共同错误中：

- 78 个三种图方法都调用过 resolve_semantics。
- E 在 96/96 个任务中都调用了 resolve。
- 63 个三种图方法都触顶。
- 26 个三种图方法都未触顶。
- 50 个三种图方法均没有工具错误。
- 25 个三种图方法均没有工具错误且未触顶。

这使得单独增加模型调用轮次无法解释或覆盖所有失败。

[96 道共错题全部 ID](dab_loss_slices.csv)

### Failure DAB-A — Multi-hop aggregation 与执行预算

52 个交易关联共错进一步分为：

| Subtype | 共错数 |
|---|---:|
| Total fees | 23 |
| Payment-linked IDs | 9 |
| Relative rate change | 2 |
| MCC change | 10 |
| Affected merchants | 2 |
| Traffic steering | 6 |

Total fees、traffic steering 与 ACI counterfactual 合计 41 道题。

四种方法共 164 次运行，**164 次全部触顶，164 次全部错误**。

#### Task 1712

Belles 在第 12 天的应付总费率。

独立计算：

- 34 笔交易。
- 22 个匹配对。
- 8 个不同 Fee IDs。
- 正确总额 **12.912214 EUR**。
- 金标为 12.91。

| 方法 | Prediction |
|---|---|
| C | 5.44 |
| O | Not Applicable |
| E | 1.70 |
| D | Not Applicable |

C/O/E 均未发生工具执行错误，但全部触顶。

该题具有完整的多跳执行依赖：

```text
Merchant
 → Payment rows
 → Natural month aggregates
 → Fraud/volume tier
 → Delay/credit/ACI/geo matching
 → Multiple fee matches
 → Transaction-level amount
 → Daily total
```

三份图均未交付可直接执行的完整依赖计划。

#### Task 2606

Rafa_AI 在 March 应将流量切换至哪个 card scheme。

独立复算：

| Card scheme | Fee |
|---|---:|
| GlobalCard | 1,161.793615 |
| NexPay | **1,103.188029** |
| SwiftCharge | 1,120.224176 |
| TransactPlus | 2,682.738234 |

GT 为 `NexPay:1103.19`。

C/O 均回答 `GlobalCard:0.10`。

E 回答 `NexPay:912.84`，选择正确却金额错误。

D 回答 `NexPay:0.00`。

### Failure DAB-B — 可见的通配规则仍未被正确执行

静态规则共错的 12 道题全部正常停止且三图均未发生工具错误。

其中 10 道在三种图方法上都与严格筛选结果一致。

#### Task 1280

TransactPlus、50 EUR、信用交易的均费。

| 计算 | 匹配条数 | Average fee |
|---|---:|---:|
| Strict credit | 116 | .350172 |
| Credit + null wildcard | 150 | **.344433** |

四种方法全部回答 .350172。

E 在 Task 1275 上成功应用了相同类别的通配语义，在 Task 1280 却失败。

这种同类型、不同参数的行为不一致，是自然语言知识未被编译为稳定执行逻辑的直接症状。

### Failure DAB-C — Fraud metric denominator

#### Task 18

查询最高 fraud rate 的 card scheme。

| Card scheme | 按笔数 Fraud % | 按金额 Fraud % |
|---|---:|---:|
| GlobalCard | 7.69886 | 8.83512 |
| NexPay | 7.87927 | 8.93423 |
| SwiftCharge | **8.02447** | 9.60789 |
| TransactPlus | 7.70606 | **9.67695** |

四臂全部预测 `SwiftCharge`。

GT 是 `TransactPlus`。

手册第 225 行将 fraud 定义为 fraudulent volume 相对 total volume 的比率。

E 的原生 metric 却直接定义了基于笔数的 fraud rate。

#### Task 17

最低商户 fraud rate。

- C/E 回答约 7.683437%，对应最低笔数比。
- O/D 回答约 8.907926%，对应最低金额比。
- GT 为 8.91%。

该任务也解释了为什么存在 OGDA 或 Direct 胜过 E 的情况。

### Failure DAB-D — Aggregation Operator Ambiguity

10 道 ACI 最贵问题与 4 道 MCC 最贵问题，所有四种方法全部失败。

独立复算不同归约操作符：

| Task subtype | n | SUM 符合 GT | MEAN 符合 GT | MAX 符合 GT |
|---|---:|---:|---:|---:|
| Most expensive ACI | 10 | **10** | 未用于确定结论 | 0 |
| Most expensive MCC | 4 | 0 | **4** | 0 |

ACI 问题中，与 MAX 计算结果一致的预测：

| C | O | E | D |
|---:|---:|---:|---:|
| 10/10 | 8/10 | 10/10 | 10/10 |

例如 Task 1444，四臂均回答 E，正确答案是 C。

这类题的核心歧义在于：

- 最贵单条规则。
- 某类别所有匹配规则的加总。
- 某类别的平均规则费用。

题面相近，GT 隐含的归约算子却不同。

WitnessGraph 需要将 aggregation semantics 作为显式待验证对象保存。

### Failure DAB-E — Natural-month boundary

#### Task 1217

Rafa_AI 在 May 与 June 的 SwiftCharge 交易，按 shopper_interaction 分组。

| 计算范围 | POS | Ecommerce |
|---|---:|---:|
| 完整 May | 87.00 | 103.66 |
| 完整 June | 89.83 | 91.73 |
| 完整 May + June | **88.49** | **97.68** |
| C/O/E 实际预测 | 87.00 | 104.00 |

三种图方法均未触顶、没有工具错误，却得到相同的错误时间窗口结果。

另一个共错实例为 Task 341。

### Failure DAB-F — ACI Counterfactual 中的 benchmark ambiguity

12 个 ACI 反事实问题存在输出协议冲突。

指南要求：

```text
{card_scheme}:{fee}
```

实际 GT 却全部为单一 ACI 字母。

例如 Task 2708：

- E 输出 `F:1708.89`。
- GT 为 `D`。

候选域也存在明显的不确定性。

| 可选 ACI 集合 | 独立复算符合 GT |
|---|---:|
| A–G | 0/12 |
| A–F | 11/12 |
| A–E | 12/12 |

实际 payments 数据中有 25,463 笔 ACI=G，但费用规则中没有任何一条显式列出 G。

允许全部 A–G 参与候选时，复算得到 12 题全部选择 G。

这些结果足以将该组标记为协议与候选域风险。尚无充分证据将所有 12 个错误直接归给评分器，也不能全部归给模型。

[操作符与反事实候选域敏感性](fee_operator_sensitivity.csv)

### Failure DAB-G — Easy 题中的规则误读与拒答失败

三种图方法共同失败的 Easy IDs 为：

```text
18, 66, 67, 71
```

- 18 为欺诈率分母问题。
- 66 为布尔费率因子的影响方向。
- 67 三种方法均只回答 monthly_volume，遗漏 capture_delay。
- 71 三种图回答 yes，Direct 回答 no，GT 为 Not Applicable。

D 单独救回 66、67 和另一个 hard 题 2571。

这组结果说明额外语义上下文有时会引入选择偏差，尤其当语义层存在错误、信息不足或过强的定义时。

---

# 5. Cross-Benchmark Synthesis — Structural–Analytical Chasm

## 5.1 三种方法的经验权衡

| Capability | Coding Agent | OGDA | EvoOntology |
|---|---|---|---|
| OB completion | 46.5% | 72.7% | **98.0%** |
| OB Ok-only | **.3774** | .2415 | .2304 |
| OB 共同成功 | **.5366** | .3374 | .3406 |
| OB Ontology layer | **.2847** | .0705 | .0710 |
| Burr micro main | .6014 | **.7192** | .5214 |
| Burr micro valid-only | **.7732** | .7192 | .6867 |
| Burr real main | .1372 | **.1666** | .1015 |
| DABstep | 37.5% | 27.5% | **41.5%** |
| DABstep hard | 47/166 | 28/166 | **58/166** |

三个方法在可靠性、结构质量和分析效用三个方向表现出不同优势。

### Coding Agent — Semantic richness with fragile delivery

其优势在共同有效目标上尤为清楚。

| 共同有效湖指标 | C | O | E |
|---|---:|---:|---:|
| Concept match | **.753** | .625 | .597 |
| Column binding | **.707** | .633 | .500 |
| Relation | **.548** | .337 | .340 |
| Hierarchy | **.415** | 0 | 0 |
| Constraints | **.295** | 0 | 0 |

C 同时承担自由规划、物理解析、代码生成、语义推断与文件序列化。

这种自由度提供了更丰富的图表达，也增加了长期任务中途失败、格式错误和资源耗尽的概率。

其关键研究问题是如何保留语义探索能力，同时用结构化编译与渐进提交保证可靠性。

### OGDA — Strong conventional mapping, limited semantic expressivity

OGDA 在标准基础 RDB 映射中非常稳定。

- Burr micro 54/54 有效。
- Basic Class P/R 和 Relation P/R 均为 1。
- 标准 N:M bridge 的 Relation P/R 为 .90/1。

但是：

- 具有 Gold 关系的 37 个 micro 中有 20 个 Relation F1 为 0。
- RBA 已收敛，Class Recall 仍仅 .086。
- OB 五项指标完全为零。
- DABstep 相对 Direct 净少两题。

尤其 OB 的共同样本连接精度仅 43.21%，说明保守归纳并不能普遍保证最终导出关系的高精度。

对 DABstep，可以准确表述为**当前离线配置未证明总体净增益**。O 仍有 14 道 D 失败而自己成功的题目。

### EvoOntology — Workload relevance with incomplete formalization

E 的优势集中在：

- 提前合成费用、指标、通配等 workload。
- 将相关语义信息集中到 term 邻域。
- 高完成率。
- 更频繁使用 Python、较少工具错误。
- 若干复杂交易级任务的正确结果。

其主要弱点同样清楚：

- OB 97 个有效输出中，层级得分仍为 0。
- 1,293 个原生约束全部缺少显式可执行谓词字段。
- 223 个最终预测约束锚点全部语法无效。
- Burr 标准 N:M 的关系精度仅 .20。
- 实际 fraud rate 定义出现错误。
- 自然语言规则与关系谓词内部不一致。

### 对“不可能三角”假说的判断

现有证据支持三种实现配置下的经验性权衡。

它们不足以证明理论上的三方不可兼得，也不能仅通过三个方法级数据点估计 graph construction quality 与 analytical utility 之间的相关关系。

OB、Burr、DABstep 使用不同输入数据，DABstep 更只有一个支付湖。

发表论文时，更稳妥的研究命题是：

> Existing construction paradigms expose a measurable gap between structural fidelity, executable semantics, and reliable delivery under a shared 27B backbone.

---

## 5.2 与 OntologyBench 原论文对照

[OntologyBench 原论文，Tables 14–16](https://arxiv.org/html/2612.10226v1)

原文使用 109 个湖，包括本次没有物化的 RelBench 来源。以下跨论文数值用于定位失败形态，不能视为同分母 head-to-head 结果。

### Table 14 — Valid-output objective metrics

| Metric | Claude Code / Opus 5.5 | Codex / GPT-6.1-sol | OGDA / GPT-6.1-sol | 本地 C 27B | 本地 O 27B |
|---|---:|---:|---:|---:|---:|
| Parse | .582 | .555 | .474 | .276 | .330 |
| Grain | .754 | .761 | .586 | .530 | .427 |
| Join semantic | .704 | .669 | .565 | .428 | .360 |
| Attribute | .607 | .528 | 0 | .548 | 0 |
| Metrics | .413 | .201 | 0 | .100 | 0 |
| Column binding | .674 | .694 | .596 | .476 | .509 |
| Concept | .720 | .678 | .544 | .506 | .431 |
| Conditional | **.107** | **.130** | **0** | **0** | **0** |
| Relations | .550 | .504 | .263 | .373 | .206 |
| Hierarchy | .489 | .481 | 0 | .285 | 0 |
| Constraints | .543 | .674 | 0 | .203 | 0 |

### 关键结论

**Conditional mappings 即使在前沿模型上仍然非常薄弱。**

Opus 5.5 为 .107，GPT-6.1-sol 为 .130。

OGDA 在 GPT-6.1-sol、GLM-5.3-Flash、DeepSeek-V4.1-Flash 三种骨干上均出现相同五项全零现象。

这使得 OGDA 目标接口的表达能力成为重要归因因素。

### Table 16 — KramaBench

| Method | Valid objective | Join semantic | Conditional |
|---|---:|---:|---:|
| Claude Code / Opus 5.5 | .250 | .111 | 0 |
| Codex / GPT-6.1-sol | .270 | .148 | 0 |
| OGDA / GPT-6.1-sol | .110 | .005 | 0 |
| 本地 C | .0448 | 0 | 0 |
| 本地 O | .0470 | 0 | 0 |

前沿模型确实能够改善复杂湖建模，但 join coverage 和 conditional semantics 在原论文中也仍很弱。

因此，复杂湖上的逻辑分区、条件映射和非等值联结是值得单独研究的方向。

---

## 5.3 与 Burr 原论文对照

[Burr 原论文，Figure 5 与 Table 3](https://www.researchgate.net/publication/398404727_Burr_A_Benchmark_for_Ontology_Learning_from_Relational_Databases) · [ACM DOI](https://doi.org/10.1145/3769770)

原文 Figure 5 中，Gemini 2.5 Pro 在四种提示策略下的总体质量为：

| Prompt | Avg |
|---|---:|
| Simple | .50 |
| Enhanced | .56 |
| Few-shot | .58 |
| Checklist | .60 |

Table 3 中使用 Checklist 的 mapping-based F1：

| Category / Database | Class | Relation | Attribute |
|---|---:|---:|---:|
| Basic | .99 | .91 | .99 |
| Normalization | .90 | **.59** | .87 |
| Relationships | .95 | .71 | .99 |
| Special | .68 | .57 | .57 |
| Enterprise | **.02** | **.10** | .34 |
| Mondial-FK | .68 | .50 | .84 |
| NPD | .30 | .16 | .08 |

原文同样表现出：

- 标准 basic schema 相对容易。
- 规范化映射的关系项弱于类和属性项。
- 企业库的隐式业务身份极难恢复。
- NPD 对通用 LLM 方法造成明显压力。

需要注意，[Burr 官方仓库的更新说明](https://github.com/HPI-Information-Systems/Burr#updated-evaluation-results)记录了 Mondial、NPD 的部分约束修复，以及 Enterprise 空表的移除。

本地 54 个 micro 的八分类与论文原始分类也不完全一致。

---

## 5.4 与 Hamilton 对照

[Hamilton: Learning Ontologies from Relational Databases，Table 2](https://www.vldb.org/pvldb/vol19/p5203-laskowski.pdf#page=9)

### NPD

| Method | Class | Relation | Attribute |
|---|---:|---:|---:|
| Ontop | .85 | .85 | .48 |
| RDB2Onto | .70 | .81 | .49 |
| GPT-5 | .17 | .12 | .05 |
| Gemini 2.5 Pro | .27 | .11 | .04 |
| Hamilton | **.82** | **.76** | **.47** |

### Enterprise

| Method | Class | Relation | Attribute |
|---|---:|---:|---:|
| Ontop | 0 | 0 | .51 |
| GPT-5 | .10 | .10 | .51 |
| Gemini 2.5 Pro | .09 | .06 | .36 |
| Hamilton | .09 | 0 | .51 |

Hamilton 对本研究的启发非常直接。

**大型、具有明确结构约束的数据库可以通过分解、规则与针对性的结构归纳取得较高质量。**

NPD 的本地三臂零分主要反映当前执行协议无法处理该规模。它不能作为超大关系库本质不可学习的证据。

另一方面，Hamilton 在 Enterprise 上同样无法恢复大部分业务类与关系。

企业身份语义的缺失具有更强的跨范式持续性。

---

## 5.5 与 RIGOR 对照

[RIGOR: Retrieval-Augmented Generation of Ontologies from Relational Databases，Table 13](https://arxiv.org/html/2506.01232v2)

RIGOR 在 Burr ISWC 上报告：

| Method | Class F1 | Relation F1 | Attribute F1 |
|---|---:|---:|---:|
| RIGOR | .730 | **.670** | .520 |
| 本地 C | .727 | .400 | .519 |
| 本地 O | .600 | .500 | .491 |
| 本地 E | .533 | .118 | .150 |

RIGOR 使用 Claude 生成 ontology，GPT-5.4 提供文档处理，并使用 SWRC、BIBO 等领域外部本体，以 provenance 注释生成 D2RQ 映射。

该结果支持领域证据检索与可追溯映射值得研究。

但 RIGOR 此处只评价了 ISWC，并使用额外领域知识，因此不能从该表推断其在 RBA、Mondial 或 NPD 同样占优。

---

## 5.6 与 OGDA 原论文对照

[OGDA 原论文，Table 1](https://arxiv.org/html/2611.12114v1)

在 KramaBench 的 GPT-6-Luna 设置下：

| Method | Answer |
|---|---:|
| Smolagents | 44.13 |
| Reflexion | 40.69 |
| DS-STAR | 48.42 |
| Data Interpreter | 45.93 |
| DatawiseAgent | 49.66 |
| OGDA | **52.96** |

OGDA 原论文包含任务驱动的数据支撑图扩展、执行、中间结果反馈和进一步 grounding。

本地 DABstep 的评测采用离线构图，再由共享的固定预算 ReAct solver 查阅语义目录。

因此，本地 O 的 27.5% 相对 D 的 28.5% 只能说明：

> 在当前离线构建、转换表示、语义目录接口和 27B 工具预算组合下，没有观察到 OGDA 的总体净分析增益。

不能将该结论外推为 OGDA 原生分析算法完全无效。

---

## 5.7 与 EvoOntology 原论文对照

[EvoOntology 原论文，Table 1](https://arxiv.org/html/2609.15779v1)

DDR-Bench 10-K 的原始结果：

| Backbone | ReAct | ReAct + Static SL | EvoOntology |
|---|---:|---:|---:|
| GPT-5.5 | 62.4 | 61.2 | **82.5** |
| GPT-5.6-sol | 66.3 | 64.0 | **85.9** |
| Claude Sonnet 5 | 73.4 | 61.5 | **79.9** |
| DeepSeek-V4-Flash | 28.2 | 30.2 | **44.9** |
| Qwen3.5-Flash | 15.4 | 14.1 | **20.1** |

原论文显示，固定的 static semantic layer 甚至可能降低下游质量，而具有持续适应过程的 EvoOntology 能够显著改善若干骨干模型表现。

本地 E 使用的是 synthetic-workload cold-start，没有开放题的在线反馈更新。

因此，本次 41.5% 的主要可观察优势来自冷启动时选择了更贴近分析任务的语义信息，以及运行时检索和工具行为差异。

不能将其解释为长期 reciprocal adaptation 的实验证明。

---

## 5.8 哪些是 27B 问题，哪些是范式层面的共同问题

| Failure mode | 本地证据 | 前沿模型或论文证据 | 归因判断 |
|---|---|---|---|
| YAML、RDF 类型、谓词语法 | 大量 invalid，纯修复可恢复 | 目标格式能够确定性验证 | 工程与编译问题 |
| Context overflow | NPD C 明确超限 | Hamilton 可处理 NPD | 资源与分解策略问题 |
| 大 schema 提交失败 | O 23 个无输出，E 大库无 mappings | 分区和结构规则可改善 | 容量与系统设计共同作用 |
| 复杂湖 Join | 三者在 Krama 极弱 | Opus .111，GPT .148 | 持续存在的结构归纳难题 |
| Conditional mappings | C/O 0，E .017 | 前沿 .107/.130 | 高优先级算法问题 |
| 企业身份推断 | RBA 类召回约 .086 | Hamilton、Gemini、GPT-5 同样弱 | 强跨范式问题 |
| OGDA 五项全零 | 27B 完全相同 | 多种前沿骨干也完全相同 | 表示接口与构建范围问题 |
| 交易级 fee contract | 原始最优仅 19/57 | 未找到完全等价的跨论文控制实验 | 本地强证据，跨模型泛化未确认 |
| 可执行语义一致性 | E 约束与关系谓词冲突 | Static SL 收益不稳定 | 值得独立研究与验证 |

参数规模、提示、上下文预算、原生运行时、转换器和数据集版本在跨论文比较中同时变化。

因此无法通过现有数据识别将 27B 换为 frontier LLM 所带来的独立因果效应。

---

# 6. Direct Design Implications for WitnessGraph

## 6.1 每个失分桶对应的架构机制

以下 A0–B5 按 OB 主分百分点进行互斥归因，B6 单独使用 DABstep 任务数。

| Failure bucket | C loss | O loss | E loss | WitnessGraph 必须引入的机制 | 性质 |
|---|---:|---:|---:|---|---|
| A0 执行、预算、提交 | 54.244 | 21.151 | 0 | 隔离工作区、增量提交、上下文与预算调度 | Systems |
| A1 格式与表示 | 1.606 | 0 | 5.957 | Typed IR、确定性编译、目标格式 round-trip validation | Compilation |
| B1 Physical grounding & grain | 2.013 | 6.288 | 5.169 | 候选解析验证、分区归并、复合粒度见证 | **Core** |
| B2 Join topology | 4.240 | 11.157 | 13.394 | 多候选连接搜索、基数验证、桥表角色联合选择 | **Core** |
| B3 Identity & binding | 3.747 | 9.648 | 14.714 | 跨表身份对齐、一表多类、列与角色绑定 | **Core** |
| B4 Conditional & hierarchy | 6.075 | 13.573 | 16.128 | 可执行条件归纳、角色分割、继承一致性验证 | **Core** |
| B5 Semantic contracts | 6.876 | 17.829 | 22.058 | 单位、值域、指标、通配、范围与聚合合同 | **Core** |
| **全部失分** | **78.802** | **79.646** | **77.420** | | |
| B6 Analytical composition | 125/200 错 | 145/200 错 | 117/200 错 | 依赖闭包、可执行计划、计算见证、答案协议验证 | **Core + Systems** |

B6 中三图共错 96 题。其中 52 个为非 ACI 交易关联，14 个聚合算子，12 个静态通配，12 个 ACI 反事实和 6 个其他问题。

A1 表中的分数使用交付状态核算。其余已证实的转换损失，例如 E 的 0.9201 个连接百分点，包含在有效图的原始 B2 中，避免重复计分。

---

## 6.2 必须做好的 Systems / Compilation Hygiene

这些机制对于维持实验可信度非常重要，但单独实现的论文创新性有限。

### S1. Typed Intermediate Representation

统一表达以下对象：

```text
PhysicalTable
PhysicalColumn
EntityIdentity
EntityMapping
RelationMapping
JoinPredicate
ConditionalPredicate
MetricExpression
ValueConstraint
Provenance
```

LLM 负责提出候选对象，确定性编译器负责输出 YAML、Ossie、Burr JSON 和 D2RQ。

必须支持：

- YAML quoting 与 escaping。
- XSD IRI 正规化。
- SQL qualified identifiers。
- 带空格、特殊字符和引号的表列名称。
- Composite keys。
- Array membership 和非等值条件。
- 目标格式不支持字段的明确清单。

直接证据包括 Burr C 的 +11.6643 micro 分和 +16.2425 real 分，以及 OB E 的 +0.9201 主分。

### S2. Incremental Valid Commit

每轮产生可独立验证的增量快照。

```text
Probe
 → Propose candidate
 → Validate
 → Commit valid fragment
 → Continue exploration
```

即使预算耗尽，已有有效图也应该可以被读取和评测。

直接对应：

- O 的 23 个 budget → no_output。
- 其中 1,097 个 accepted claims 未形成最终 datasets。
- E 在 Mondial 已有 57 terms，却没有任何 mapping。

### S3. Budget-aware execution

独立维护：

- 当前上下文 token。
- 剩余 output reservation。
- 累计模型调用预算。
- 提交与验证所需最低预算。
- 文件与 schema 尚未覆盖的比例。

对 NPD 等大库，应当按 schema 分区进行构建，在分区之间保留明确身份和连接边界。

### S4. Reproducible runtime observability

需要持久化完整的：

- Semantic retrieval query。
- Resolved item IDs。
- Tool arguments。
- SQL / Python 执行内容。
- 数据中间结果摘要。
- 每一步错误与 token。
- 强制作答原因。
- 编译字段丢失及等价性报告。

本次 DABstep 的 800 个结果没有逐次工具参数，这直接限制了细粒度因果归因。

---

## 6.3 Core Innovation 1 — Witness-Guided Joint Structural Induction

### 问题

现有方法很容易寻找单个看起来合理的候选键，但无法联合确定完整关系结构。

直接证据：

- `superstore` 三种方法全部漏掉复合连接。
- `genes` 中同时存在多个物理可行的候选实体。
- `employee_skill` 的 bridge 折叠或实体化冲突。
- `library` 中同一物理行的多种语义身份。
- RBA 中 7 个表需要 58 个类映射。

### 建议机制

对同一语义目标构造多个竞争假设。

\[
H=\{h_1,h_2,\ldots,h_k\}
\]

每个假设包含：

- Identity columns。
- Mapping grain。
- Relationship endpoints。
- Join path。
- Cardinality。
- Conditional scope。
- Supporting evidence。
- Refuting evidence。

利用数据计算获得：

1. **Uniqueness witness**  
   候选键的重复组、null 比例和最小唯一列集合。

2. **Inclusion witness**  
   双向值包含率、孤立值与违反包含依赖的具体样本。

3. **Multiplicity witness**  
   连接前后的行数膨胀、单值和多值分布。

4. **Role witness**  
   区分同一实体在不同角色下的身份与成员资格。

5. **Counterexample witness**  
   检查候选关系满足哪些约束、被哪些数据实例否定。

这些见证应支持联合选择，而非对所有具有局部支持的边直接取并集。

### 关键评价指标

- OB Semantic Join F1。
- 共同样本 Join precision / recall。
- Composite-key exact recovery。
- Burr 有关系的 37 个 micro。
- RBA Class Recall。
- 带属性与无属性 N:M 的独立结果。
- 错误基数与 join amplification。

这是一个具备数据库研究价值的候选贡献，因为它直接涉及数据依赖发现、约束验证、映射选择与图结构推断。

---

## 6.4 Core Innovation 2 — Executable Semantic Contracts

### 问题

自然语言层可以保存业务知识，但多个字段之间的执行语义缺乏强制一致性。

最明确的证据为：

- E 原生 1,293 条约束，没有显式谓词字段。
- 223 个预测约束锚点全部语法无效。
- O 五项 OB 指标全零。
- DABstep 998/1,000 条规则包含 null。
- 792/1,000 条规则包含空数组。
- 42,061 笔交易存在多规则匹配。
- E 的自然语言通配约束与其直接 fee relation 不一致。

### 建议机制

将一个 business metric 或关系定义为有类型、可执行、可验证的对象。

例如：

```text
MetricContract
  name
  source_columns
  identity_grain
  unit
  numerator
  denominator
  temporal_scope
  filter_predicates
  null_semantics
  collection_semantics
  match_multiplicity
  aggregation_operator
  boundary_convention
  source_evidence
  validation_witnesses
```

对 DABstep 的 fraud rate，应能明确区分：

```text
COUNT(fraudulent payments) / COUNT(payments)
```

与：

```text
SUM(fraudulent EUR amount) / SUM(EUR amount)
```

对 fee matching，应能表达：

```text
ANY_NULL
ANY_EMPTY_COLLECTION
MEMBER_OF
RANGE_CONTAINS
NATURAL_MONTH
ALL_MATCHES
SUM_OVER_MATCHES
```

这里的关键是让约束与计算路径共享同一份可执行定义，同时检测内部矛盾。

### 具体可验证研究假设

| 合同组件 | 当前证据 | 推荐验证方式 |
|---|---|---|
| Null semantics | 严格 credit 仅复现 13/57 | null 分支消融 |
| Collection semantics | 严格数组仅 1/57 | empty-list 与成员测试 |
| Volume tier | 去除后 13/57 | 范围与边界测试 |
| Fraud tier | 去除后 22/57 | 按笔数与按金额对照 |
| Intracountry | 去除后 18/57 | 国内、跨境实例 |
| Capture delay | 去除后 13/57 | 数值和特殊模式联合测试 |
| ACI | 去除后 2/57 | 条件必要性验证 |
| Multiplicity | 对多规则取平均为 0/23 | SUM、AVG、first-match 对照 |

这部分最有机会形成 WitnessGraph 区别于传统 ontology construction 的核心贡献。

---

## 6.5 Core Innovation 3 — Dependency-Closed Analytical Execution

### 问题

语义目录返回相关内容之后，solver 仍需要自行发明执行步骤。

当前结果说明：

- E 在 96 道三图共错题中全部进行了 resolve。
- 63/96 道题三个 solver 都触顶。
- 25/96 道题三个 solver 均正常结束且无工具错误。
- 41 道最复杂题的 164 次运行全部触顶且全部错误。

因此，仅仅增加 semantic retrieval 的相关性仍然不够。

### 建议机制

给定分析请求，系统应返回一个闭合的依赖集合，以及可以执行或验证的计算计划。

以日级手续费为例：

```text
Requested output
    Daily total fees
          │
          ▼
    Target-day payments
          │
          ├── Merchant identity and attributes
          ├── Full natural-month aggregates
          │       ├── Monthly EUR volume
          │       └── Amount-weighted fraud ratio
          ├── Fee eligibility predicates
          │       ├── Null wildcard
          │       ├── Collection wildcard
          │       ├── Delay range
          │       ├── Geography
          │       └── ACI / Credit
          ▼
    Payment-rule matches
          │
          ▼
    Sum over all matching pairs
          │
          ▼
    Currency and rounding contract
```

每个计算节点都需要：

- 输入列和依赖来源。
- 可执行算子。
- 预期 grain。
- 可检验的阶段性结果。
- 违反假设时的纠错路径。

最终 solver 可以在已验证计划上进行有限的参数化与执行，减少每道题从头重建业务规则的需要。

---

## 6.6 面向 VLDB/SIGMOD 的实验设计建议

未来实验应首先建立消除工程噪声后的强基线。

| Experiment | 保持不变 | 唯一主要变化 | 研究问题 |
|---|---|---|---|
| E0 Compilation control | 原始图对象 | Typed compiler | 当前损失中多少来自格式 |
| E1 Structural witness | 模型、预算、编译器 | 候选键与基数验证 | 是否减少错误边并提升召回 |
| E2 Identity induction | 物理候选集合 | 跨表实体身份联合选择 | 是否改善 RBA 和 normalized |
| E3 Conditional induction | 实体与连接 | 条件、继承、覆盖验证 | 是否恢复非平凡 predicates |
| E4 Executable contracts | 文档与物理字段 | 可执行规则归纳 | 能否稳定处理通配、分档与指标 |
| E5 Dependency closure | 同一份语义图 | 检索方式与执行计划 | 是否降低多跳失败和触顶率 |
| E6 Frontier control | 相同协议、资源上限 | 模型骨干 | 容量与机制分别贡献多少 |

必要的评测规范：

- 全分母与 valid-only 同时报告。
- 报告共同有效的 paired subset。
- 报告原生模型、导出模型及字段保留率。
- Burr 同时报告含空集与 Gold-positive 关系得分。
- DABstep 同时报告任务级和任务族级配对检验。
- 保持 solver 的总 token、工具上限和检索返回体积可比。
- 将已查看的公开题用于诊断和回归，独立泛化实验需要新的湖或新模板。

---

## 6.7 最终研究判断

这 1,271 次实验支持三个具有明确量化依据的研究方向。

### 第一，可靠的结构归纳

OB 中，O/E 的有效输出仍消耗 **11.157/13.394 个百分点**在 join 与 relation 错误上。

Burr 中，三种方法在有效 micro 上最大的失分均为 Relation。

WitnessGraph 应研究复合身份、连接路径、桥表角色和基数假设的联合验证。

### 第二，可执行的业务语义

OB 中，O/E 的属性、指标与约束合计分别损失 **17.829/22.058 个百分点**。

DABstep 中，仅 41 个静态规则问题，就有 33 个 OGDA 预测和 19 个 EvoOntology 预测与错误严格筛选的结果一致。

WitnessGraph 应将业务语义编译为能够被证据验证、被反例否定、被后续计算直接复用的合同。

### 第三，结构质量与分析效用之间的连接

E 的 OB 有效分只有 .2304，却取得最高的 DABstep 41.5%。

C 在共同有效 OB 样本上领先约 20 分，却没有获得相应幅度的下游分析优势。

这说明当前结构评分不能完整反映语义图对于复杂分析任务的价值。

WitnessGraph 最有潜力的论文主张，是建立并验证这样一种机制：

> **通过可执行、可证伪、具备数据见证的语义图，将关系结构、业务定义与分析执行统一起来，同时独立核算图质量、交付可靠性和下游任务收益。**

---

### 复现与数据完整性声明

全部分析采用只读方式处理原始运行文件，未重跑模型，未修改 baseline、已有运行产物或外部 benchmark 仓库，未访问保留评测集或指定禁用端口。

本报告目录包含 18 个 Python 文件、可复算入口、热图及逐单位证据。最终校验通过了 1,271 条结果的分母核对、OB 各指标失分加总、Burr 的 169 份映射重评分、规则消融和本地证据链接检查。

主要限制包括 OB 当前评分文件不完整而需要经过核验的历史补齐，DABstep 缺少逐次工具参数，开放题存在重复模板，以及部分反事实题的候选域和回答协议存在冲突。所有独立规则复算均作为事后错误诊断，未计入原始 baseline 成绩。

**[完整报告](report.md) · [复算入口](reproduce.sh) · [全部表格](tables.md) · [验证脚本](verify.py) · [验证日志](validation.log)**