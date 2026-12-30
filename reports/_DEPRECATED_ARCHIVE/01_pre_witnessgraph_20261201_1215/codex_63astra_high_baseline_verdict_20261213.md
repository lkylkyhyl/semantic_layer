# WitnessGraph 基线选型与实验路线独立审稿裁决

**我的总裁决是：保留 Antigravity 推荐的三个候选，但否决“三个系统全部适配三个基准”的执行方案。继续封存 DABstep 195 题。用 3–5 天完成第一轮算法生死验证，再决定是否投入完整基线工程。**

最值得警惕的是，OntologyBench 已经证明通用 Coding Agent 可以压过专门的本体构建系统，但构建质量的提高未必转化为下游收益。WitnessGraph 必须同时证明**图构建得更准、确实帮助回答问题、提升来自自身算法**，否则即使 T1 漂亮，也很难说服顶会审稿人。

以下结论基于联网检索和指定目录的本地源码只读核查。没有启动实验或读取本地封存题。涉及 Qwen3.8-27B 的性能、工期均为我的预测与决策目标，尚未经实际运行验证。

---

## 一、基线选型：采用核心统一基线 + 基准专属强基线

### 1. 最终推荐的实验矩阵

| 建图系统 | OB T1/T2 | Burr | DABstep | 定位 |
|---|---|---|---|---|
| **27B Coding Agent** | 必跑 | 必跑 | 必跑 | 最强通用范式对照 |
| **OGDA** | 必跑 | 暂缓 | 必跑 | 数据验证型直接竞争者 |
| **EvoOntology-Builder** | 第二阶段 | 暂缓 | 必跑 | 语义层与工作负载驱动对照 |
| **Hamilton** | — | 必须对标 | — | 关系数据库建图 SOTA |
| Ontop / RDB2Onto | — | 必须对标 | — | 经典规则基线 |
| NVIDIA Auto Ontology | 官方产物优先 | — | 可选 | 工业语义层参照 |
| RIGOR | — | 可选 | — | FK 驱动 OWL 对照 |
| 无图 / Gold | T2 必跑 | — | 无图必跑 | 下游增益归因 |

这张表比机械填满九个单元格更经得起审稿。三个数据集要求的最终产物并不相同，强行统一反而容易让结果成为格式转换能力的比较。

### 2. OGDA：必须保留，但必须讲清楚五项零分

我核查了本地 `eob_t1/methods/ogda.py` 第 26–88 行。官方使用的是 **`ogda-ossie-adapted`**，调用真正的 `ogda build`，默认构建预算 200 万 token、20 passes、每个 agent 20 steps，随后读取三份 Ossie YAML，转换并校验。它确实是离线、不接触下游题目的建图系统。

[OGDA 官方实现](https://github.com/HKUST-KnowComp/OGDA/tree/main/ogda-ossie-adapted)还包括独立验证、标识符检查、关系检查、概念合并及经验提炼，和 WitnessGraph 的研究问题高度重合。

本地 `paper_extracted.txt` 表14证实，OGDA 在三个模型上均有以下五项为零。

| 零分指标 | 源码核查后的判断 |
|---|---|
| Attribute semantics | 上游字段模型缺少 OB 所要求的结构化单位、哨兵值等专门表达 |
| Derived metrics | 上游 SemanticModel 缺少独立聚合指标声明 |
| Conditional mapping | 转换器支持部分多元关系转换，但没有生成有效的条件判别表达 |
| Hierarchy | **上游明确支持 EntityType 的 `extends`，不能说算法不支持继承** |
| Executable constraints | 上游 Concept 模型没有 OB 所需的 `requires` 字段 |

关键证据见[上游 ossie.py](https://github.com/HKUST-KnowComp/OGDA/blob/main/ogda-ossie-adapted/ogda/ossie.py)及本地 `convert/ossie_to_eob.py` 第 112–148、270–299、349–481、513–534 行。

转换器甚至主动推导 join、创建派生字段。但派生字段不等于聚合指标，多元关系也不等于带判别条件的映射。另外，[上游 ontology.py](https://github.com/HKUST-KnowComp/OGDA/blob/main/ogda-ossie-adapted/ogda/ontology.py)明确把部分 Claims、Bindings、Experience 保存在 `state.json`，官方 OB 适配器只消费三份 YAML。

**裁决：五项零分主要反映原生表达能力与 OB 评分协议的落差，叠加实际生成和转换覆盖不足。** 未逐份检查原始预测前，无法将每项零分唯一归因。论文必须额外报告共同支持指标上的成绩，防止被质疑 WitnessGraph 仅靠格式覆盖取胜。

迁移到 DABstep，保留原始 CSV、JSON 和文档，使用原生离线构建，再接统一 solver，预计 **0.5–1.5 人日**。迁移到 Burr 则必须保留 DDL、PK/FK、复合键，并把 Ossie 编译为 D2RQ 映射，预计 **3–5 人日**，且存在语义损失。后者暂缓。

### 3. EvoOntology：允许冷启动，但绝不能把空工作负载硬塞进去

这是本次联网核查最重要的发现之一。

[RUC 官方 Builder](https://github.com/ruc-datalab/EvoOntology/blob/master/plugins/evoontology-codex/skills/build-ontology/SKILL.md)的核心流程是围绕工作负载发现概念、验证数据证据并发布 `ontology_v0`。其[工作负载准备协议](https://github.com/ruc-datalab/EvoOntology/blob/master/plugins/evoontology-codex/skills/build-ontology/references/workload-experience.md)明确允许冷启动时读取元数据、代表性记录和文档，自拟具有证据支撑的问题，默认 workload limit 为 12。

但 `fixed_split` 模式明确禁用自动生成和历史发现。

因此推荐两个独立设置：

- **EvoOntology-Builder (synthetic workload)**：隔离新工作区，禁止历史复用，使用 rolling 模式的冷启动机制，从原始数据自主生成最多 12 个问题，执行验证后冻结 v0。禁止任何真实评测题进入构建阶段，生成和执行成本全部计入。
- **EvoOntology-Full**：仅在额外的工作负载适应实验中，使用合法训练轨迹完成演化，所有参赛方法取得相同反馈权限。

前者是官方支持的初始化能力，可以公平比较。若删除其工作负载发现、证据验证和演化后仍声称击败完整 EvoOntology，审稿人完全有理由拒绝这个结论。

另外，12/04 的 33.0% 是你提供的历史结果，不能直接当作新冷启动协议的基线成绩。

### 4. Coding Agent：首选官方 Codex harness

本地 `methods/agent_cli.py` 第 76–93、164–184、219–265 行已经实现官方 prompt、格式指南、Ossie validator、Python/DuckDB 环境、轨迹记录和结果审计。

我的优先级是 **官方 Codex CLI → OpenHands SDK → 自写工具循环**。

需要特别注意两个实际障碍：

- `agent_cli.py:40–48,168–171` 写死了支持的模型家族，需要增加 Qwen 配置和模型映射。
- [Codex 官方配置](https://developers.openai.com/codex/config-reference/)目前要求 Responses API。四个端口若只支持 Chat Completions，单纯修改 `base_url` 无法解决工具调用兼容问题。

给 Codex 兼容性验证最多半天。若失败，直接采用支持[本地兼容端点的 OpenHands](https://github.com/OpenHands/docs/blob/main/openhands/usage/agent-canvas/llm-profiles.mdx)，保留 OB prompt、工具、校验与预算。自写 ReAct 循环只能作为补充消融。

### 5. Burr：Hamilton 的优先级远高于 RIGOR

[Hamilton，PVLDB Vol.19](https://www.vldb.org/pvldb/vol19/p5203-laskowski.pdf)正面解决关系数据库到本体映射问题，而且直接在 Burr 四个真实库上评测。其表2给出的 Mapping F1 如下。

| 系统 | Concept | Relation | Attribute |
|---|---:|---:|---:|
| Ontop | .48 | .31 | .47 |
| RDB2Onto | .48 | .44 | .53 |
| **Hamilton** | **.54** | **.47** | **.56** |

[Hamilton 开源仓库](https://github.com/HPI-Information-Systems/Hamilton)明确包含 Qwen3-32B 微调和结构推理流程。它属于异模型 SOTA 参照，不能随意换成裸 27B 后宣称复现了原系统。本次未确认可直接加载的完整权重。

[RIGOR](https://github.com/NadeenAhmad/RIGOR)依靠直接映射、FK 引导语义增强及 Judge；输出 OWL 仍须转换为 Burr 映射。你们观察到无外键时零对象属性具有合理解释，但不能推广为所有运行的必然结果。[AutoSchemaKG](https://github.com/HKUST-KnowComp/AutoSchemaKG)面向非结构化文本，排除合理。

[NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology)值得保留官方结果。本地 `methods/auto_ontology.py:35–139` 需要 DuckDB 导入、PostgreSQL、pgvector、Alembic、embedding 和 reranker，且导入阶段没有恢复原始键与查询历史。实际代码已允许 KramaBench，文件头注释已过时。没有必要现在重搭这套服务。

---

## 二、DABstep 195 题：继续封存，禁止提前看总分

**我的明确裁决是继续封存。**

提前黑盒运行并看总分，虽然没有逐题泄漏，仍会改变后续研究决策，包括方法选择、是否继续开发、目标分数和实验预算。它削弱的是独立验证的可信度。

| 方案 | 现在跑195题 | 封版后共同揭盲 |
|---|---|---|
| 当前摸底样本 | 395 | 200 |
| 独立确认集 | 丧失严格独立性 | 保留195题 |
| 应对调参质疑 | 较弱 | 强 |
| 我的选择 | 否决 | **通过** |

导师质疑样本不足，最有力的回答是：**200 题用于开发观察，195 题用于独立确认，最终报告 395 道去重有效题的分组结果及合并描述统计。**

提前冻结建图代码、prompt、模型、solver、预算、随机种子、评分器和失败处理规则，记录哈希。所有方法共同揭盲，禁止根据确认集结果重新调参。

[DABstep 官方发布](https://huggingface.co/blog/dabstep)约有450题。这里的401道有金标题及其划分属于你们的本地评测口径，论文应明确披露。还要注意所有题共享同一支付业务环境，395题依然不能等价为395个独立数据库。

---

## 三、执行节奏：先验证算法，再融资工程成本

**九格全部适配，确实有很大概率吞掉两至三周。**

Burr 尤其容易低估。我核查了本地 `evaluator/experimenter/` 和 `evaluator/metrics/`，发现：

- `config_template.py:43–488` 默认只启用四个真实库和 D2RMapper。微基准被注释，55条 SQL 配置引用仅54个不同路径，存在重复项。56个 SQL 文件不能直接等同于56个有效场景。
- `ExperimentManager.py:67–84` 没有直接注册 Hamilton 或 Ontop。默认 D2RMapper 调用的是 D2RQ 的 `generate-mapping --w3c`，不可直接标为 Ontop。
- `Experiment.py:92–107` 和 `mapping/JsonMapping.py:21–109` 要求可转换为 D2RQ 的类、数据属性、对象属性及条件、连接映射。仅输出漂亮的 OWL 图无法完成官方评测。

这与[Burr 官方仓库](https://github.com/HPI-Information-Systems/burr)的使用说明和更新结果需要分别核对。

### 推荐工期

| 时间 | 工作内容 | 交付 |
|---|---|---|
| 第0–0.5天 | 整理 OB 官方12套预测及 Burr 已发表结果，复核评分口径 | 已有真实成绩参照 |
| 第0.5–1天 | 27B Agent 接口验证，复用 DABstep 既有 solver | 无图与 Coding Agent 小样 |
| 第1–2天 | OGDA 官方 OB 适配器、DABstep 冷启动 | 同模型直接竞争结果 |
| 第2–3天 | EvoOntology 冷启动及 WitnessGraph 最小实现 | DABstep 开发集对照 |
| 第3–5天 | OB 分层小样、Burr 代表场景、核心消融 | Go / No-Go |
| Go 后5–10人日 | OB 全量、Burr 映射与规则复现、完整下游评测 | 论文主表 |

建议首轮抽 **20个 OB 湖、60–100道开放 DABstep 题、Burr 的 Enterprise 与 ISWC 加8个代表性微场景**。固定样本清单，随后补齐200题和99湖，再补RelBench至109湖。

本地论文表23显示，OGDA 在 DeepSeek、GLM 上每湖平均分别耗时31.1和54.8分钟，输出18.95万和42.98万 token。四端口即使完全并行，109湖仍可能需要十几个至二十多个小时。27B 的真实吞吐尚需实测，不能承诺半天完成全量。

---

## 四、“较大提升”的量化裁决

以下是我建议的**预注册研究目标**，不是会议官方录用标准。所有增益均以同协议最强有效基线为比较对象，不能挑最弱基线。

| 基准 | 继续投入的 Go 门槛 | 足以主打论文的目标 |
|---|---|---|
| OB T1 十一项客观总分 | +0.04 | **+0.08～0.12** |
| OB T1 Semantic Join F1 | +0.05 | **+0.10～0.15** |
| OB T2 311题 | +3个百分点 | **+5～8个百分点** |
| Burr 四库 Mapping 三项宏均值 | +0.04 | **+0.07～0.10** |
| Burr Relation F1 | +0.06 | **+0.10～0.15** |
| Burr 微基准场景宏均值 | +0.05 | **+0.10～0.15** |
| DABstep 开发200题 | +5个百分点 | **+10～12个百分点** |
| DABstep 独立195题 | +5个百分点 | **+8～12个百分点且配对显著** |

三个需要特别强调的判断：

**OB：目标必须瞄准 Coding Agent。** 本地论文表6中，Claude Opus 四来源客观分为 .695/.712/.696/.250，来源等权均值约 .588。若27B WitnessGraph 能达到 .55–.60，同时超过同款 Agent 8个点以上，就具备相当强的竞争力。99湖与109湖须分开报告，失败计零。

**Burr：争取突破 Hamilton 的约 .523 三项宏均值，目标 .60–.63。** 特别关注完全没有FK的 Enterprise，Hamilton 的关系 F1 为零。这是展示 WitnessGraph 数据证据推断优势的关键场景。同时要求至少三个真实库取得改善，避免依靠一个库拉高平均值。

**DABstep：如果重测最强基线仍是33%，目标至少43%，理想45%以上。** 200题净增20–24题才有明显说服力。195题上即使净增20题，若双方各自独占答对60题和40题，双侧精确 McNemar 检验仍只有 \(p=0.057\)。需要同时报告配对胜负、置信区间和显著性。OB T2 则沿用官方配对置换检验，增加按湖聚类的稳健性分析。

最后，OB 论文表8–10已经发现，自动构建图对强 solver 的收益有限，最优自动本体仅恢复 Gold 增益的3%–43%，中位数31%。**WitnessGraph 如果能稳定恢复超过60%的 Gold 增益，同时控制构建与推理成本，这是比单纯 T1 涨分更有价值的顶会卖点。**

---

## 最终拍板

1. **立即开跑** 27B Coding Agent、OGDA、EvoOntology 冷启动，优先 DABstep 开放集与 OB 小样。
2. **Burr 必须对标 Hamilton、RDB2Onto、Ontop**，暂不投入 OGDA/EvoOntology 的双重迁移工程。
3. **195题继续封存**，直到 WitnessGraph 和全部对照封版。
4. **第五天做生死决策**。如果 WitnessGraph 在共同支持的核心结构指标上没有约5点优势，下游也没有可重复的正向收益，就优先改算法，停止扩充基线工程。

我的审稿判断很直接：**WitnessGraph 最有希望的贡献，是把可执行的数据证据转化为可靠的语义关系、约束和计算规则，并证明这些信息能改善强 Coding Agent 的分析结果。** 如果最终只能胜过 OGDA 的缺失字段和弱格式覆盖，我不会建议以此作为 VLDB/SIGMOD 主论文投稿。