# WitnessGraph 相关公开基准系统调研

**调研截至 2026-12-13，覆盖数据库、语义网、知识图谱及数据智能体方向。** 以下优先采用论文原文、会议官网、作者仓库及数据发布页。接入成本与审稿价值属于研究判断，尚未实际部署各基准。

## 一、核心结论

目前检索到的公开基准中，**尚未发现另一套完整复现 OntologyBench 的 T1 固有建图、T2 下游利用、T3 反馈修复，并同时提供多格式企业数据湖与可执行语义真值的独立基准**。但有几项非常值得纳入 WitnessGraph 的正式实验。

- **Burr（SIGMOD 2026）**：最推荐的第二基准，直接评测关系数据库自动本体学习，数据库顶会认可度高。
- **BLINKG（TGDK 2026）**：最推荐的第三基准，覆盖异构数据、复杂映射、跨源连接与转换函数。
- **RODI（ESWC 2015 / Semantic Web 2018）**：最适合验证生成的映射能否真正执行并产生正确结果。
- **arXiv:2609.26985**：在评测设计上极为接近 OntologyBench，兼顾建图质量与下游问题回答，但公开版本完整性及问题泄露风险需要特别注意。
- **ACME Insurance（2023）**：容易被忽略的企业级资源，同时具备业务数据库、OWL、R2RML 和下游问题，值得进行针对性改造。

一个重要发现是，OntologyBench 自身仍留下了 WitnessGraph 可以独立贡献的评测空间。其派生指标主要比较**聚合算子集合与物理列锚点**，条件映射主要比较锚点及判别列，非等值连接主要检查连接类型和列关系。这些评分尚不能充分判断两个复杂 SQL 表达式或业务规则是否执行等价。[OntologyBench 原文，Table 5](https://arxiv.org/html/2612.10226v1)

---

## 二、Tier 1：数据库、数据湖到本体与语义层构建

### 1. Burr — A Benchmark for Ontology Learning from Relational Databases

**SIGMOD 2026，HPI。相似度 ★★★★★**

[HPI 官方录用公告](https://hpi.de/en/article/paper-accepted-at-sigmod-2026/) · [官方代码与数据](https://github.com/HPI-Information-Systems/Burr)

这是本次调研中最直接对标 WitnessGraph 的数据库方向基准。

- 作者 README 报告 **46 个场景**，包含微型测试和真实数据库，后者包括 ISWC、Mondial、NPD FactPages 和 SAP 企业数据。
- 微型测试覆盖属性、复杂结构、继承、规范化、多对多、一对多、一对一等建模模式。
- 提供 SQL 与参考映射，使用 JSON 表达映射并转换为 D2RQ。
- 分别评价 Class、Relation、Attribute 的映射质量及词汇匹配质量。

其关键优势是采用**映射驱动的评测**，降低单纯比较本体名称带来的偏差。局限在于主要处理关系数据库，缺少文件解析、复杂 BI 指标及统一下游 QA。

**接入建议：** 将 WitnessGraph 的实体、关系、属性及物理列绑定导出为 Burr 映射格式，复用其评分器。官方仓库已修订部分 Mondial、NPD 约束，实验应锁定具体提交版本。

### 2. RODI — Relational-to-Ontology Data Integration

**ESWC 2015，Semantic Web 2018 扩展版。相似度 ★★★★☆**

[牛津大学项目主页](https://www.cs.ox.ac.uk/isg/tools/RODI/) · [论文](https://journals.sagepub.com/doi/full/10.3233/SW-170268) · [GitHub](https://github.com/chrpin/rodi)

经典的关系数据库到本体映射生成基准，扩展版包含 **18 个场景、3 个领域**，覆盖学术会议、地理及石油天然气。

其评测流程非常适合 WitnessGraph 借鉴：

1. 输入关系数据库及目标 OWL 2 本体。
2. 系统生成 R2RML 映射，亦可直接提交物化 RDF。
3. 执行 SQL 与 SPARQL 查询对。
4. 使用答案集合的 Precision、Recall、F1 衡量映射有效性。

RODI 的优势是可以检验映射的**执行语义**，容许不同的映射实现产生相同答案。主要区别是目标本体通常已给定，无法单独证明自主概念发现能力。

注意，RODI 和 Burr 共享 Mondial、NPD 数据来源，论文中应单列重叠部分，避免重复计算跨域泛化证据。

### 3. BLINKG — A Benchmark for LLM-Integrated Knowledge Graph Generation

**Transactions on Graph Data and Knowledge，2026。相似度 ★★★★☆**

[正式论文](https://drops.dagstuhl.de/storage/08tgdk/tgdk-vol004/tgdk-vol004-issue002/html/TGDK.4.2.9/TGDK.4.2.9.html) · [GitHub](https://github.com/citiususc/blinkg) · [arXiv:2605.19518](https://arxiv.org/abs/2605.19518) · [Zenodo](https://doi.org/10.5281/zenodo.15971734)

**这是最值得补充到 WitnessGraph 实验中的新基准之一。**

覆盖 CSV、JSON、XML，分为三组难度递增的场景：

| 场景 | 数据 | 主要考察能力 |
|---|---|---|
| Scenario 1 | 8 个 RML 基础案例 | 字段引用、主客体生成、自连接、多源连接 |
| Scenario 2 | 马德里地铁 GTFS | 函数转换、格式归一化、部分模式对应 |
| Scenario 3 | CODICE 公共采购数据 | 异构模式、复杂映射、词汇差异 |

其输出采用标准化表格，表达类、属性、数据引用、连接和函数等映射组件，按子任务计算 P/R/F1。

与 Burr 相比，BLINKG 更适合验证 WitnessGraph 的跨格式映射与转换规则。局限是提供目标本体，且评分不要求完整生成和执行 RML。

### 4. Benchmarking Automated Knowledge Graph Construction from Semi-Structured Data

**2026 年 9 月预印本。相似度 ★★★★★，可用性待核实**

[arXiv:2609.26985](https://arxiv.org/abs/2609.26985) · [全文](https://arxiv.org/html/2609.26985v1)

论文宣称提供 **10 个专家整理的真实数据集、7 个领域**，包括生态、生物多样性、历史等，输入覆盖 CSV、JSON、论文、元数据和本体文档。

设计了六个评测维度：

- 语法有效性、语义准确性；
- 一致性、简洁性、完整性；
- 基于 Competency Questions（CQ）的下游实用性。

支持同时评价预测映射、物化 RDF 图以及 CQ 答案，设计上十分接近 T1+T2。

**但有两个关键问题。** 第一，当前 v1 全文的 Implementation 和 Evaluation 部分仍为空，未核实到完整公开数据与评分仓库。第二，原始任务允许提供 CQ 及参考答案作为输入，与 WitnessGraph 的零问题泄露协议存在冲突。

建议列入重点相关工作及后续跟踪清单，暂不作为必须完成的主实验。

### 5. RDB2OWL-Bench

**CiTIUS 开源项目，正式论文及首次发布年份待核实。相似度 ★★★★☆**

[官方仓库](https://github.com/citiususc/rdb2owl-bench) · [SQL 数据目录](https://github.com/citiususc/rdb2owl-bench/tree/main/resources/rdbSchemas)

已确认存在，提供 SQL Schema 到 OWL/Turtle 的本体生成评测，目前公开目录可见 **4 个 SQL 文件**。

评分包括 Literal F1、Fuzzy F1、Continuous F1、Graph F1 和 Motif Distribution Distance，并提供若干 LLM 的实验结果。

适合快速检验 WitnessGraph 导出的 OWL 本体质量。规模较小，建议作为补充实验或开发期回归测试。

### 6. ACME Insurance — Chat with your Data Benchmark

**Sequeda 等，2023。相似度 ★★★★☆**

[论文 arXiv:2311.07509](https://arxiv.org/abs/2311.07509) · [data.world 官方数据](https://github.com/datadotworld/cwd-benchmark-data)

基于保险业数据模型，论文评测其中 **13 张表、43 道业务问题**，包含基础查询和 KPI 问题。

公开仓库同时提供：

- CSV 原始数据及数据库 DDL；
- OWL 保险业务本体；
- R2RML 映射；
- 自然语言查询及相关调查材料。

原始研究比较 SQL 与 KG 辅助问答。WitnessGraph 可以隐藏 OWL、映射和问题，仅从数据库离线建图，再开展参考映射比较与下游执行评测。

**这是构造独立企业语义层案例研究的优质材料。**

### 7. KGI-Bench

**2026 年预印本，ScaDS Leipzig。相似度 ★★★☆☆**

[论文 arXiv:2605.22304](https://arxiv.org/abs/2605.22304) · [GitHub](https://github.com/ScaDS/KGI-Bench)

评测将 RDF、JSON 和文本增量集成到已有 KG 的过程。电影领域提供 100、1K、10K 三档规模及参考 KG，评价覆盖率、正确性、一致性、实体和三元组 F1。

适合验证跨源实体融合、重复消解与增量建图。已有种子图和固定本体限制了其对从零构建语义层的证明能力。

---

## 三、语义层、指标建模与企业数据智能体专项核查

这一类需要区分**语义层自动生成**与**已有语义层带来的查询收益**。

| 项目 | 已核实的真实评测对象 | WitnessGraph 价值 |
|---|---|---|
| [dbt-labs/dbt-llm-sl-bench，2026](https://github.com/dbt-labs/dbt-llm-sl-bench) | 11 道保险问题，比较 SQL、MetricFlow、MCP；[官方结果](https://dbt-labs.github.io/dbt-llm-sl-bench/) | 适合 T2，问题取自 ACME |
| [Cube semantic-layer-benchmark，2026](https://github.com/cubedevinc/semantic-layer-benchmark) | Contoso 零售库，100 道问题、5 档难度，比较 DDL 与人工语义 Markdown | 可替换为自动生成语义层 |
| [Jmmt-mingrui/semantic-layer-benchmark](https://github.com/Jmmt-mingrui/semantic-layer-benchmark) | TPC-DS、12 题准备流程，拟比较 MetricFlow、Cube、Ossie 等 | 在建项目，完整运行及正式年份待核实 |
| [Snowflake Cortex Analyst Evaluations](https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-analyst-evaluations) | 基于已验证查询和语义视图评测答案 | 评分工具，未发现统一公开建图真值集 |
| [Snowflake data-eng-bench，2026](https://github.com/Snowflake-Labs/data-eng-bench) | 103 个 dbt 工程任务，以物化表逐行对比评分 | 可补充派生指标、维度建模及 SQL 执行 |
| [NVIDIA Auto-Ontology Eval，2026](https://github.com/NVIDIA/auto-ontology-eval) | 自动编译本体，对照有无本体的 Text-to-SQL 正确率 | 很强的端到端基线及 T2 评测框架 |

另外，[OGDA（2026）](https://arxiv.org/abs/2611.12114) 在 KramaBench、DiscoveryBench 上进行假设提出与数据验证式建图；[EvoOntology（2026）](https://arxiv.org/abs/2609.15779) 引入自动建图与反馈演化。

这两项属于**高度相关的竞争方法**。建议在 WitnessGraph 主实验中优先复现，尤其要比较建图成本、错误传播与反馈修复能力。

---

## 四、Tier 2：物理与语义图结构发现

这些基准适合拆分验证 T1 各模块的准确性和规模扩展能力。

| 基准 | 年份/出处 | 真实任务与规模 | 对应 WitnessGraph 能力 |
|---|---|---|---|
| [Pollock](https://github.com/HPI-Information-Systems/Pollock) | PVLDB 2023 | 系统生成受污染的 CSV 方言及加载测试 | 文件解析、异常结构 |
| [CSVStorm](https://arxiv.org/abs/2612.13274) | 2026 预印本，CIDR 2027 已录用 | 68 个污染文件及1个对照文件，人工核验整表还原 | **精确物理解析** |
| [HoPF 实验集](https://hpi.de/fileadmin/user_upload/fachgebiete/naumann/publications/PDFs/2020_jiang_holistic.pdf) | JIIS 2020 | TPC-H、TPC-E、AdventureWorks、SCOP、MusicBrainz | PK/FK 联合发现 |
| [RelBench](https://arxiv.org/abs/2407.20060) / [v2](https://arxiv.org/abs/2602.12606) | NeurIPS 2024 / 2026 | v2 共11个关系数据集，原任务为关系深度学习 | 隐藏键后可改造为键发现 |
| [GitTables](https://gittables.github.io/) | PACMMOD 2023 | 百万级 GitHub 表、语义类型标注 | 列语义、规模扩展 |
| [Valentine](https://github.com/delftdata/valentine) | ICDE 2021 | Joinable、Unionable 等模式匹配场景 | 列对应、跨表语义绑定 |
| [Magneto](https://www.vldb.org/pvldb/vol18/p2681-freire.pdf) / [Data Harmonization Benchmark](https://github.com/VIDA-NYU/data-harmonization-benchmark) | PVLDB 2025 | 含专家参与构建的真实生物医学模式匹配数据 | 异名同义、字段和值映射 |
| [LakeBench](https://github.com/BIT-DataLab/LakeBench) | PVLDB 2024 | 超1600万表、1TB+、万级查询 | 大规模 Join/Union 候选发现 |
| [TabJoinBench](https://arxiv.org/abs/2610.00817) | 2026 预印本 | 773 个查询表，27,744 对相关匹配 | 语义、关系、混合连接发现 |
| [SANTOS](https://zenodo.org/records/14151800) | SIGMOD 2023 | 语义表 Union 搜索 | 同构表归并、跨文件逻辑表 |
| [SemTab](https://sem-tab-challenge.github.io/2025/) | ISWC Challenge 系列，2019 起 | CEA、CTA、CPA | 单元格实体、列类型、列间属性 |
| [TURL](https://www.vldb.org/pvldb/vol14/p307-deng.pdf) | PVLDB 2020 | Wikipedia 表理解六项任务 | 实体链接、类型及关系抽取 |
| [SOTAB](https://webdatacommons.org/structureddata/sotab/) | WDC 2022，v2 2023 | CTA 59,548 表、CPA 48,379 表 | 列类型、属性语义 |
| [Metanome 依赖发现实验集](https://hpi.de/en/database-group/projects/data-integration-projects/repeatability/data-profiling/fds/) | HPI 经典系列 | FD、OD、IND、[Denial Constraints](https://hpi.de/en/database-group/projects/data-integration-projects/repeatability/data-profiling/metanome-dc-algorithms/) | 唯一性、函数依赖、数据约束 |

### 需要特别区分的三个问题

**第一，PK/FK 发现与 Join Discovery 不等价。** LakeBench、TabJoinBench 主要评价候选表或列的检索相关性，不能充分判断方向基数、连接结果重复计数及业务适用条件。

**第二，Semantic Join 与非等值 Join 不等价。** 语义相近、值表示不同的列匹配，不能直接验证时间有效期连接、区间连接、AS-OF Join 或空间连接。

**第三，统计约束与领域规则不等价。** Metanome 可以发现当前数据满足的依赖关系，但无法单独证明业务手册规定的费率、例外条件、分段阈值及跨期约束。

这三处恰好是 WitnessGraph 有机会超越通用数据发现系统的部分。

---

## 五、Tier 3：文本、业务手册与文档驱动的本体及 KG 构建

| 基准/方法 | 年份及来源 | 评测内容与边界 |
|---|---|---|
| [LLMs4OL](https://hamedbabaei.github.io/LLMs4OL/) / [2026 Challenge](https://sites.google.com/view/llms4ol2026/challenge-overview) | ISWC 2023 论文，2024–2026 三届挑战 | 术语类型、分类体系、非分类关系；2026 增加强调原始文本构建完整基础本体 |
| [Text2KGBench](https://github.com/txti/Text2KGBench) | ISWC 2023 | 29 个本体、18,334 个句子，给定本体生成三元组，评价正确性、符合度与幻觉 |
| [OntoAxiom](https://arxiv.org/abs/2512.05594) | 2025 预印本 | 9 个本体、2,771 条公理，评价子类、互斥、子属性、定义域、值域识别 |
| [SCOPE / SCION](https://proceedings.mlr.press/v306/hu26t.html) | ICML 2026 | SCOPE 是基准，SCION 是参考方法；24 个信息抽取来源，文本诱导及融合 Schema Graph |
| [AutoSchemaKG](https://aclanthology.org/2026.acl-long.942/) | ACL 2026 | 自动 Schema 归纳方法，5000 万以上文档构建 ATLAS，含多跳 QA 评测 |
| [KGGen / MINE](https://papers.nips.cc/paper_files/paper/2025/hash/2b368455e832d2b1a60bcad8c4c6481f-Abstract-Conference.html) | NeurIPS 2025 | KGGen 是方法；MINE-1 用100篇文章、每篇15个事实评测信息保留，MINE-2 评测 KG 辅助 RAG |
| [GraphRAG-Bench](https://arxiv.org/abs/2506.02404) | 2025 预印本 | 20 本教材、16 个学科，覆盖建图、检索、回答与推理 |
| [KGC Challenge](https://github.com/kg-construct/kgc-challenge) | 2026 | RML 规范符合性、执行性能、映射方法三个赛道 |
| [FinQA](https://aclanthology.org/2021.emnlp-main.300v1.pdf) | EMNLP 2021 | 8,281 道财报数值推理题及计算程序，可辅助检查派生指标执行 |

**名称消歧：** 可核实的 [GraphBench: Next-generation graph learning benchmarking（2025）](https://arxiv.org/abs/2512.04475) 主要评价图学习与预测。用户所指若为专门的文本 KG 构建同名基准，其独立一手来源仍**待核实**。KGC 也常作为知识图谱构建或补全的通用缩写，不宜直接当作唯一数据集名称。

对于 WitnessGraph，Tier 3 最值得选择的是 **SCOPE + OntoAxiom**。前者验证业务手册概念及关系归纳，后者验证形式化逻辑约束识别。

它们普遍缺少物理列绑定、连接基数及跨表 SQL 执行真值，因此只能证明文档知识抽取或本体学习能力。

---

## 六、核心基准横向对比矩阵

相似度以 OntologyBench 为参照。接入成本假设 WitnessGraph 已具备统一内部图表示、SQL 执行器和基础导出功能。低约 2–4 人日，中约 5–10 人日，高约 2–4 人周，均为工程估算。

| 基准 | 输入 → 输出 | 主要评测 | 规模 | 与 OntologyBench 的关系 | 接入成本 / 审稿价值 |
|---|---|---|---|---|---|
| [OntologyBench，2026](https://github.com/HKUST-KnowComp/OntologyBench) | 多格式湖 → Ossie YAML + EOB | 固有真值、QA、修复 | 109 单元，311 题 | 完整 T1–T3 | 主基准 |
| [Burr，SIGMOD 2026](https://github.com/HPI-Information-Systems/Burr) | RDB → 本体及 D2RQ 映射 | 映射及词汇 F1 | README 报告46场景 | T1 实体、关系、绑定 | **中 / 极高，首选第二** |
| [BLINKG，TGDK 2026](https://github.com/citiususc/blinkg) | CSV/JSON/XML → 结构化映射 | 专家真值、组件 F1 | 3组场景 | T1 异构映射与转换 | **中 / 高，首选第三** |
| [RODI，2015/2018](https://github.com/chrpin/rodi) | RDB+OWL → R2RML/RDF | SQL/SPARQL 执行 | 18场景 | 映射构建及执行 | 高 / 极高 |
| [半结构化 KG 基准，2026](https://arxiv.org/abs/2609.26985) | 半结构化数据+CQ → RDF | 结构、一致性、CQ | 论文报告10集 | 接近 T1+T2 | 待核实 / 潜力高 |
| [ACME，2023](https://github.com/datadotworld/cwd-benchmark-data) | 保险数据库 → OWL/R2RML | 原始任务为 QA | 13表、43题 | 可改造 T1+T2 | 中 / 中高 |
| [RDB2OWL-Bench](https://github.com/citiususc/rdb2owl-bench) | DDL → OWL | Graph F1、Motif | 4个SQL文件 | T1 本体结构 | 低 / 有限 |
| [KGI-Bench，2026](https://github.com/ScaDS/KGI-Bench) | RDF/JSON/文本 → 增量KG | 覆盖、正确、一致性 | 100至10K档 | 增量融合 | 中高 / 中 |
| [LakeBench，VLDB 2024](https://github.com/BIT-DataLab/LakeBench) | 大规模表湖 → 候选关系 | 检索及效率 | 1600万+表 | T1 连接候选 | 高 / 极高 |
| [TabJoinBench，2026](https://arxiv.org/abs/2610.00817) | 数据湖 → 可连接表 | P@K、R@K | 773查询表 | T1 连接鲁棒性 | 中 / 中高 |
| [SCOPE，ICML 2026](https://proceedings.mlr.press/v306/hu26t.html) | 文本 → 类型化模式图 | 固有结构真值 | 24来源 | T1 文档本体 | 中 / 高 |
| [OntoAxiom，2025](https://arxiv.org/abs/2512.05594) | 本体词汇 → 公理 | 公理识别F1 | 2,771公理 | T1 逻辑约束 | 低中 / 中高 |

---

## 七、对 WitnessGraph 的最终实验选型建议

### 7.1 推荐的 VLDB / SIGMOD 实验组合

| 实验 | 使用基准 | 希望回答的研究问题 |
|---|---|---|
| E1 完整建图 | OntologyBench T1 | 能否恢复完整的三层可执行语义图？ |
| E2 独立关系库验证 | **Burr** | 自动本体学习和物理绑定是否优于已有系统？ |
| E3 异构映射验证 | **BLINKG** | 能否恢复跨格式连接及字段转换？ |
| E4 执行正确性 | RODI、ACME | 生成的映射是否真正支持正确查询？ |
| E5 规模与效率 | LakeBench、CSVStorm | 数据规模和格式污染如何影响发现质量？ |
| E6 文档及约束 | SCOPE、OntoAxiom | 能否归纳业务概念、关系和逻辑约束？ |
| E7 下游效用 | OntologyBench T2、[DABstep](https://arxiv.org/abs/2506.23719)、[FinMMDocR](https://arxiv.org/abs/2512.24903) | 离线生成的语义图是否跨任务提升分析正确率？ |

如果资源只允许完成三个主基准，我建议确定为 **OntologyBench + Burr + BLINKG**。如果论文最核心贡献是可执行规则契约及其正确性验证，则将第三基准调整为 **RODI**，BLINKG 保留为子任务实验。

### 7.2 严格维护零问题泄露

建议所有基准统一采用以下实验协议：

- **建图阶段**仅开放原始数据及部署时真实可获得的业务文档。隔离测试问题、参考 SQL、答案、参考映射及其派生描述。
- **冻结阶段**保存图版本、输入清单、文件哈希及工具访问日志。
- **评测阶段**才加载测试问题，固定相同求解器、模型及预算，比较 Raw、WitnessGraph、Gold 三种条件。
- **反馈阶段**单独报告修复实验，仅使用训练反馈，独立保留同域及跨域测试。

Burr、RODI 等基准原生允许的 DDL、目标本体也应明确区分为官方协议与额外的隐藏模式协议，保证结果可比。

### 7.3 最值得自行补建的评测部分

现有公开资源仍缺少一套针对**业务规则执行等价性**的系统评测。建议在现有真实数据库上补充一个独立测试集，集中验证：

1. 时间有效期、区间、AS-OF 等非等值连接。
2. 多态字段及条件分支映射。
3. 去重粒度、连接膨胀、加权平均、跨期累计指标。
4. 财报单位、币种、会计期间及例外条款。
5. 约束违反样本和能够区分错误规则的反例。

对每条生成契约，除结构 F1 外，同时报告**原始数据执行正确率、扰动数据执行正确率、反例检出率、错误规则误接受率**。

这会使 WitnessGraph 的研究贡献更加明确：从发现表之间可能存在的语义关系，进一步推进到**自动构建具有数据证据、可执行、可验证且能够跨问题复用的企业语义契约图**。这也是现有 OntologyBench、Burr、RODI 和文本 KG 构建基准尚未共同解决的关键问题。