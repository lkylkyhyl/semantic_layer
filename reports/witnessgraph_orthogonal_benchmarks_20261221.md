# WitnessGraph 下一轮基准选型

2026-12-21 ｜ 面向 L0 + 27B Auto ｜ 选型与数据审计，未跑模型

建议保留 OB T1、Burr 原验收口径，新增 **VC-SLAM、MaDI-Bench、LakeQuest Bank、SPARTA**。如果只有两个接入名额，先选 VC-SLAM 和 LakeQuest Bank。前者检查一行里有哪些对象、字段归谁，后者验证图能否帮助手上有多种数据源的 Agent 找到对应证据。MaDI 解释跨源整合的中间错误，SPARTA 验证拿到证据后的复杂推理。

本次的“正交”指各基准能独立揭示不同的失败原因。尚无 WitnessGraph 在这些新基准上的配对结果，不能宣称分数统计独立或原始语料完全无交集。

## 为什么优先补这四项

[v1.4 逐项归因](witnessgraph_v1_5_direction_20261221/decision.md)中，OB-99 漏掉的 726 条关系里，621 条至少一端没有对齐。Burr 也有条件失效和类映射问题。端点未对齐既可能来自实体拆合错误，也可能来自参考本体粒度和对齐规则。下游的成功率又会混合找源、读图和执行三个环节。新评测需要把这几种情况拆开。

| 优先级 | 新基准与实验单位 | 新增的观测 | 与现有评测的边界 |
|---|---|---|---|
| 1 建图 | [VC-SLAM](https://github.com/tmdt-buw/vc-slam) 的 101 个数据集 | 字段到概念的映射、人工语义图、嵌套路径。先看字段组合和角色路径，再看有向边 | 补 OB 对齐前的结构诊断。共享目标本体，不能代表 101 个独立本体 |
| 2 异构端到端 | [LakeQuest Bank](https://github.com/michael0402/LakeQuest-starter-kit) 的 566 道验证题和 2,495 道公开测试题 | 银行关系表和政策文本。分开测来源对象、证据位置和答案 | 补 DABstep 的证据归因。银行数据是合成的，只有一个银行湖 |
| 3 跨源整合 | [MaDI-Bench](https://wbsg-uni-mannheim.github.io/MaDI-Bench/) 的 5 个基础任务及其变体，共 20 项 | 模式匹配、值规范化、候选召回、实体匹配、数据融合均有参考结果 | 区分“同一类概念”和“同一个现实对象”。给定目标模式，不能并入冷启动建图分 |
| 4 异构推理 | [SPARTA](https://github.com/pshlego/SPARTA) 的 NBA、电影和医疗三域 | 同一批题可比较自主检索与给定表信息，观察嵌套、聚合、多分支推理 | 补 GrainTraps 和 SQL 任务缺少的表文联合推理。问题由程序生成，不能把题量解释成独立库数 |

### VC-SLAM 如何检验上轮归因

[原始发布](https://zenodo.org/records/5782764)包含 CSV、JSON/GeoJSON 样本、字段映射、忽略字段和人工 RDF 图。冷启动只给源数据，描述是否可见预先固定。目标本体、源字段映射、忽略清单和人工图留在评分端。另设给定目标本体的映射实验，单列结果。

建议增加三项 **WG 派生指标**，与原始任务分开报告。

1. 字段归属。按参考图中可唯一追溯的实体角色分组，对字段对是否属于同一对象计算精确率、召回率、F1。先对每个数据集计分再宏平均。多角色和无法唯一回溯的字段单列数量及覆盖率，防止挑容易样本。相同类名的两个角色不可直接合并。
2. 端点和关系。先按字段锚点对齐实体，冻结匹配，再报端点覆盖率、全量有向关系 F1、两端已对齐条件下的关系召回。用同一批共同对齐的端点比较两版，防止分母变动造成假改善。
3. 格式一致性。同源 CSV 和 JSON 按可核对的相同记录与字段比较，只在两边都可见的部分测一致性，同时报告各自正确率。两种表示各算半份权重，避免重复计数。

如果字段归属明显改善而 OB 对齐仍弱，应查本体粒度、命名和映射器。如果字段归属没有改善，优先回到实体拆分与归并。不能把 621 条都当成可救回的关系。

### LakeQuest 的版本差异会影响结论

[论文](https://arxiv.org/html/2607.12310v1)报告 9,846 题。[公开 HF 快照](https://huggingface.co/datasets/michael0402/lakequest/tree/350c90c595e65b437dc631f683cd373f019009a4/benchmark/v1)的三个清单合计 11,689 题，验证 2,232、测试 9,457。下表为本次对发布文件的复算。不能把公开版本分数等同于论文或 Codabench 闭卷成绩。

| 域 | 验证 / 测试 | 测试标为跨源 | 测试标为跨模态 | 测试参考对象同时含表和文本 | GitHub 与 HF 匹配对象数 / HF 总数 |
|---|---:|---:|---:|---:|---:|
| [Bank](https://huggingface.co/datasets/michael0402/lakequest/blob/350c90c595e65b437dc631f683cd373f019009a4/benchmark/v1/bank/manifest.json) | 566 / 2,495 | 2,495 | 0 | 2,495 | 220 / 220 |
| [AI/ML](https://huggingface.co/datasets/michael0402/lakequest/blob/350c90c595e65b437dc631f683cd373f019009a4/benchmark/v1/aiml/manifest.json) | 1,008 / 4,169 | 2,817 | 0 | 0 | 4,539 / 4,539 |
| [Drug](https://huggingface.co/datasets/michael0402/lakequest/blob/350c90c595e65b437dc631f683cd373f019009a4/benchmark/v1/drug/manifest.json) | 658 / 2,793 | 1,565 | 295 | 295 | 1,242 / 1,448 |

核对方式是按 qa_records 的 gold_object_ids 关联 corpus_objects 的 modality，再与 [GitHub 语料包](https://github.com/michael0402/LakeQuest/blob/main/public_data/public_lake_data.zip)按 object_id 和 modality 求交。语料包 SHA-256 为 `a796ab7b03c83c4c569e2826704862d1207043e2e2e34134a94fbe499fdca4a8`。这一步确认对象索引，尚未逐条确认内容、证据位置和版本等价性。

Bank 索引有 8 张表、212 个政策文档对象。发布包中有 SQLite 和政策 JSONL。首次验收应额外做只给表、只给文本、表文齐全三组，报告双源都提供才答对的比例，检查单源捷径。这个比例依赖当前求解器，不能当作逻辑必需性的证明。AI/ML 可做纯元数据的跨源对照。Drug 有版本缺口和[原始资料使用条件](https://arxiv.org/html/2607.12310v1)，暂缓。

[官方评分说明](https://github.com/michael0402/LakeQuest-starter-kit#prediction-row-format)将答案 F1 作为主成绩，对象 F1、证据位置 F1 和覆盖率另报。HF 公开版含答案，题目、参考对象、证据指针、任务类型均须隔离。建图只读原始湖，问答只开放问题及允许的查询接口。若用官方评分器适配 HF，先校验引用格式和版本，标成内部重放。

### 两个互补实验

**MaDI-Bench** 包含游戏、公司、音乐、商品和论文五域。[官方数据与评测](https://github.com/wbsg-uni-mannheim/MaDI-Bench)可分步打分。先做 WG 能直接导出的匹配与规范化。对候选生成、记录匹配和融合，需固定同一执行器，再分别替换输入为参考映射或参考规范值。前后差值反映该环节在当前流水线里的影响。所有难度变体跟随原始域一起分组，分别报五域结果，避免把变体当独立样本。

**SPARTA** 的[公开快照](https://huggingface.co/datasets/pshlego/SPARTA/tree/d2bb44a73156ccf83af8cf08ece4d6d237b97df9)中，每域有 565 道验证题及 565 道测试题。逐列检查发现验证集共 1,695 题有答案，其中 971 题标为嵌套，875 题标为聚合，二者可重叠。测试集 1,695 题没有公开答案。[规则](https://github.com/pshlego/SPARTA/blob/main/sparta_submission_guideline.md)区分 Retrieval 与 Oracle，后者允许使用给定表信息，不等同于给齐所有证据。先把 Retrieval 作为主结果，Oracle 作为找表诊断。只从源表和原文建图，禁止将[生成问题用的事实库](https://arxiv.org/html/2602.23286v1)、参考 SQL 或答案当成输入。

## 第二批候选与排除理由

| 候选 | 独有价值 | 使用建议 |
|---|---|---|
| [BLINKG](https://github.com/citiususc/blinkg) | 条件连接、转换函数、重复实体、跨格式映射 | 做 Burr 条件专项。将同一条件取真和取假的实例成对校验，执行检查作为自定义分。条件连接与 Burr 条件类映射不能直接等同 |
| [SOTAB V2](https://webdatacommons.org/structureddata/sotab/v2/) | 无表头和标题。列类型测试 609 表，列对属性测试 565 表 | 适合查属性语义对列名的依赖。固定词表分类，无法单独证明图拓扑正确 |
| [TAT-QA](https://github.com/NExTplusplus/TAT-QA) | 公开测试参考文件有 277 个上下文、1,663 题，其中 546 题标为表文联合 | 给定上下文，适合隔离单位、分母、数值推理，不能据此判断全湖检索 |
| [DataSpace](https://github.com/HKUSTDial/DataSpace) | CSV、JSON、SQLite、Markdown、PDF、视频，输出可核验结果表 | 410 个输入，仅 60 份本地公开参考及配置。遵循[项目规则](RESEARCH_EVAL_RULES_LOCKED.md)，仅做多文件案例诊断 |
| [Berkeley DataAgentBench](https://arxiv.org/html/2603.20576v1) | 跨数据库引擎、非规范连接键和非结构化处理 | 论文 54 题、12 套数据。当前[仓库](https://github.com/ucbepic/DataAgentBench/tree/bf0751f801daf90ccf8bcc2b7910313a5e66e4f6)含 query_krama 等目录。先核验榜单清单和 OB 的 Krama 来源，按库去重 |
| [OfficeQA Full](https://github.com/databricks/officeqa) | 697 份真实财政公报、246 题，可测跨期文档定位 | 可补合成企业湖的真实性。固定解析版本，Full 已含 133 道 Pro，不重复汇总 |
| [Doc2DB-Bench](https://arxiv.org/html/2608.08459v1) | 从文档恢复关系结构 | 上游库取自 BIRD 和 Spider。需核对数据库指纹，暂列同源风险，不能仅凭同名断定与 Spider 2.0 重合 |

## 按结果决定下一轮研发

1. 先冻结源数据清单、文件哈希、格式适配器、模型参数、工具权限和预算。不能读取某格式时，先报告覆盖率，将解析失败与建图错误分开。图和索引在看到问题前构建。DABstep 闭卷集继续封存。
2. 建图只切换 v1.4 与候选图。下游固定 27B，分别用旧摘要和只读 MCP 消费两版图，形成四组，再加同等原始数据权限的无图组。先比较同一消费方式下换图的差值，再比较同一图下换接口的差值。记录交互项和由对变错的题数。只有工具选择、无图预算或原始数据权限不同的比较不能归因给图。
3. LakeQuest 同时报答案和实际引用证据，另做给定参考证据的诊断组。若参考证据能救回大量题而图里已存有对应事实，优先查检索和 MCP。若图里事实缺失且 VC-SLAM 或 MaDI 同步暴露错误，优先建图。若给定证据仍错且 SPARTA 聚合题集中退化，优先查执行与计算。
4. 单列每域成绩、配对胜负、建图耗时、单题延时和 token。重复实体、同一文档、同源变体按组统计。只有一两个湖时，置信区间只能描述湖内波动。跨基准不合成一个总分，避免同一个能力被多次计权。

**最小实施顺序**为 VC-SLAM 冷启动全量与 LakeQuest Bank 验证集全量，接着做 MaDI 五域和 SPARTA 三域验证集。对外部盲测先锁定实现与评分协议。本次仅核查公开资料、数据文件和元数据，未提交榜单、修改远端或运行 WitnessGraph。
