<!-- ppt-master-schema: design-spec/v1 -->
# witnessgraph_v1_1_eval_report - Design Spec

## I. Project Information

| Item | Value |
| --- | --- |
| Project Name | witnessgraph_v1_1_eval_report |
| Canvas Format | PPT 16:9 (`1280×720`) |
| Page Count | 9 |
| Primary Language | zh-CN |
| Target Audience | 导师及数据库/语义层研究课题组成员，熟悉本体构建、数据湖与大模型评测，关注实验公平性与方法真实优势边界 |
| Communication Intent | 按既定汇报结构依次介绍三大正交评测基准（组成、评测方式、评测内容，各一页）、三种同模型对比基线方法（一页）、基线全量实测数据（C 采用工程修复版），最后完整呈现 WitnessGraph v1.1 的质量、速度与成本实测对比，支撑课题组客观评估当前进展与下一步方向 |
| Desired Audience Outcome | 听众清晰理解三大基准的组成与评分机制、认可工程修复版基线的严格公平性，并准确把握 WitnessGraph v1.1 的核心竞争优势（100% 确定性交付、3–30× 速度与 10–50× Token 成本优势）及下一步清晰提升空间 |
| Core Message / Ask / Action | 在统一 Qwen3.8-27B 与工程修复强基线的公平配对评测下，WitnessGraph v1.1 实现 357/357（100%）零失败交付与数量级速度/成本优势并在三基准均居第一，同时精准暴露出 OB 属性语义/层次与 Burr 真实大库的明确升级靶点 |
| Delivery Context | 主要为有主讲的 10–15 分钟组会阶段汇报；次要为会后课题组查阅的实验对照存档 |
| Artifact Afterlife | 作为阶段进展汇报存档、组会讨论依据及论文实验设计与 v1.2 迭代的数据参照 |
| Reading Mode | balanced |
| Content Strategy | 忠实于已归档实测报告，按用户既定结构完整覆盖三基准、三基线、工程修复版基线成绩及 v1.1 质量/速度/成本三维数据 |
| Design Style | 学术数据纪实（`data-journalism` + `swiss-minimal` 融合，浅纸色底面、海蓝主色与琥珀标注） |
| AI Image Acquisition Path | not applicable |
| Generation Mode | continuous |
| Spec Refinement | disabled |
| Speaker Notes | enabled — final Stage-2 proactive policy |
| Custom Animations | disabled — final Stage-2 proactive policy |
| Narration Audio | disabled — final Stage-2 proactive policy |
| Created Date | 2026-12-18 |

## II. Canvas Specification

| Property | Value |
| --- | --- |
| Format | PPT 16:9 |
| Dimensions | 1280 × 720 |
| viewBox | `0 0 1280 720` |
| Margins | 56px left/right, 44px top, 36px bottom |
| Content Area | x: 56–1224 (width 1168px), y: 44–684 (height 640px) |

## III. Visual Theme

### Theme Style

- **Mode**: custom
- **Mode References**: briefing, pyramid
- **Mode Behavior**: 严格遵循用户指定的顺序结构（三基准各一页→三基线方法一页→基线实测结果→v1.1 质量/速度/成本）：基准与方法介绍页采用 briefing 的平行等权结构便于扫读对照，实测数据与总结页结合 pyramid 的判断句标题与结论前置，每页配有明确数据口径与溯源注脚。
- **Visual style**: custom
- **Visual Style References**: data-journalism, swiss-minimal
- **Visual Style Behavior**: 以 data-journalism 主导多栏数据表、微图表、统计指标条与底栏出处线，以 swiss-minimal 约束严格栅格对齐、直角/极微圆角平面与零装饰留白；色块仅按语义编码（基线冷灰蓝、WitnessGraph 主深蓝/重点琥珀标出差距与加速倍数），无重阴影与花哨渐变。
- **Theme**: 顶级数据库/AI 会议风格的数据纪实型研究汇报，跨页沿用顶部纤细导航标尺与左缘深海蓝结构锚线（在基准三页形成平行节拍，在结果页切换为数据主栏+侧栏洞察）。
- **Tone**: 客观、克制、实事求是、数据可溯源

### Color Scheme

| Role | HEX | Purpose |
| --- | --- | --- |
| Background | #F8FAFC | 浅灰白学术纸面画布底色 |
| Secondary background | #FFFFFF | 纯白内容面板、表格底与图表区 |
| Primary | #0F294A | 学术深海蓝：主标题、WitnessGraph 核心系列与表头强调 |
| Accent | #D97706 | 琥珀橙：关键加速倍数、焦点数据与需关注的短板警示 |
| Secondary accent | #2563EB | 钴蓝：次级强调、C 工程修复版基线系列与结构锚标 |
| Body text | #1E293B | 深岩灰正文与表格主字色（高对比度） |
| Secondary text | #64748B | 副注、坐标轴标签、页脚溯源与弱化说明 |
| Divider | #CBD5E1 | 主分割线、栏间细线与表格边框 |
| Grid | #E2E8F0 | 图表参考网格线与表格行分隔细线 |
| Positive | #059669 | 100% 交付、排名第一与显著正增益标识 |
| Negative | #DC2626 | 失败归零、短板项或反超缺口的诚实标注 |

## IV. Typography System

### Font Plan

| Role | Character (Reference) | Primary | English if non-English | Fallback tail |
| --- | --- | --- | --- | --- |
| Title | 权威学术衬线标题 | SimSun | Cambria | serif |
| Body | 清晰中性无衬线正文 | Microsoft YaHei | Arial | sans-serif |
| Display | 齐线清晰数据无衬线 | Arial | Arial | sans-serif |

- **Role rationale**: `Display` 专用于高对比 KPI 大数字与图表数据标尺，采用齐线无衬线 `Arial` 以保证多列小数对齐精度。
- **Title stack**: SimSun, Cambria, serif
- **Body stack**: Microsoft YaHei, Arial, sans-serif
- **Display stack**: Arial, Microsoft YaHei, sans-serif

### Font Size Hierarchy

| Purpose | Anchor Size (px) |
| --- | ---: |
| Cover title | 54 |
| Kpi hero | 42 |
| Title | 38 |
| Subtitle | 30 |
| Lead | 24 |
| Body | 22 |
| Annotation | 18 |
| Kicker | 16 |
| Footnote | 14 |

## V. Layout Principles

### Deck-wide Direction

- **Hierarchy direction**: 顶栏眉标与主标题先行定调 → 中部主证据区（三栏结构拆解或左表右图）承载核心事实 → 底栏细线注脚给出统一口径与数据来源。
- **Composition tendency**: 三基准页（P02–P04）采用一致的三段式水平阅读结构（组成 / 怎么评测 / 评测什么）建立平行认知地图；基线与实测页（P06–P08）采用非对称双栏（主数据图表/矩阵 + 侧边精炼结论带）突出对比。
- **Cross-page continuity**: 顶部细海蓝标尺 + 页码与章节眉标全篇连贯；色系映射全篇固定（`WG Auto` 深海蓝 `#0F294A`、`WG L0` 翠绿 `#059669`、`C 工程修复版` 钴蓝 `#2563EB`、`E / O` 阶梯冷灰蓝）。
- **Spacing posture**: 随页面节拍在 `anchor`（宽裕留白）、`breathing`（中等舒展）与 `dense`（紧凑有序网格）间切换。
- **Spacing anchors**: page margin 56px, block gap 20px, column gutter 24px, corner radius 4px, body leading 1.38

## VI. Icon Usage Specification

- **Primary bundled library**: tabler-outline
- **Stroke Width**: 2

| Icon Path | Suitable Scenarios |
| --- | --- |
| tabler-outline/database | |
| tabler-outline/table | |
| tabler-outline/chart-bar | |
| tabler-outline/clock | |
| tabler-outline/coins | |
| tabler-outline/cpu | |
| tabler-outline/shield-check | |
| tabler-outline/target | |
| tabler-outline/stack-2 | |
| tabler-outline/code | |
| tabler-outline/bolt | |
| tabler-outline/alert-triangle | |
| tabler-outline/checklist | |
| tabler-outline/arrows-join-2 | |
| tabler-outline/file-analytics | |

## VII. Visualization Reference List

| Page | Family | Template | Usage |
| --- | --- | --- | --- |
| P06 | chart | grouped_bar_chart | 对比工程修复版 C、EvoOntology 与 OGDA 在 OB-99、Burr-58 与 DABstep Open-200 上的全量主分 |
| P07 | table | comparison_matrix | 客观汇总 WitnessGraph v1.2（Auto/L0）与 C 修复版、E、O 三种基线在三大基准及子切片上的全量质量与有效交付数 |
| P07 | chart | grouped_bar_chart | 柱状对比 WitnessGraph v1.2 Auto 与 C 修复版、E、O 三种基线在三大基准上的全量主分 |
| P08 | table | comparison_matrix | 客观列出 WitnessGraph v1.2 与各基准最强基线（OB/Burr 对标 C 修复版，DABstep 建图对标 E）的耗时、速度提升与 Token 降幅 |
| P08 | chart | horizontal_bar_chart | 水平分组柱状对比 WitnessGraph v1.2 相对各基准最强基线的耗时降幅与 Token 用量降幅百分比 |

## VIII. Image Resource List

| Filename | Dimensions | Ratio | Purpose | Type | Image pattern | Crop Policy | Acquire Via | Status | Reference | text_policy | page_role |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |

## IX. Content Outline

### Part 1: 封面与汇报总览

#### Slide 01 - Cover: WitnessGraph 评测体系与 v1.1 全量实测汇报

- **Audience move**: 进入汇报语境 → 迅速抓住本次工作的完整脉络（3 大正交基准 × 3 类公平基线 × v1.1 三维实测）与核心数字锚点。
- **Relationships**: 主标题与副标题构成总领（parent），下方三项核心里程碑数字（357 评测单元、3–30× 速度、10–50× 降本）构成平行证据锚点（membership）。
- **Cover impact**: 锚定核心钩子——“统一 Qwen3.8-27B · 357/357 全量公平实测：三基准均居第一，快 3–30×、省 10–50× Token”；采用左大标题深海蓝结构锚线 + 右侧三大基准与里程碑数字竖向条带的非对称瑞士封面构图。
- **Composition**: 左 62% 主题区（眉标、大标题、副标题与统一实验设定条）+ 右 34% 深海蓝数据纵栏（三组大号 KPI 钩子 + 汇报目录四段脉络）。
- **Title**: 语义层自动构建：三大基准、基线摸底与 WitnessGraph v1.1 实测汇报
- **Core message**: 在统一 Qwen3.8-27B 与工程修复强基线协议下，完成 357 个公开单元全量配对实测，系统检验 v1.1 的质量、速度与成本。
- **Content**:
  - 汇报主题：三大正交基准调研 · 三类同模型基线（含 C 工程修复版）· WitnessGraph v1.1 实测总账
  - 统一底座：免费 4 端口 Qwen3.8-27B（131k 上下文，enable_thinking=False），零盲测泄露、未改官方评测器
  - 右栏钩子数字：357/357（100% 有效交付）· 3–30×（离线建图提速）· 10–50×（输入 Token 降本）
  - 目录导览：01 三大基准（OB / Burr / DABstep）· 02 三种基线方法 · 03 基线全量数据 · 04 v1.1 质量/速度/成本

### Part 2: 三大正交评测基准（各一页）

#### Slide 02 - 基准一：OntologyBench T1（OB-99）

- **Audience move**: 了解异构数据湖建图任务 → 明确 OB-99 的三套件组成、严格审计与零分机制及三层 11 项客观评分维度。
- **Relationships**: 三大模块（数据组成、评测方式、评测内容）呈递进流程关系（order: 组成 → 怎么评测 → 评测什么）；S/M/O 三层为评测内容的平行子集（parent → membership）。
- **Composition**: 顶部主题标题与一句定位；中部三列等高垂直结构栏（01 有什么组成 / 02 怎么评测 / 03 评测什么，以细线分隔与顶部色条区分）；底部一条计算公式与权重说明带。
- **Title**: 基准一：OntologyBench T1（OB-99）——异构数据湖端到端本体构建
- **Core message**: 覆盖 99 个真实异构数据湖，检验沙箱隔离下从原始多格式文件端到端生成三层规范本体的综合质量与交付稳定性。
- **Content**:
  - **01 有什么组成（99 湖）**：BI-Bench 83 湖（商业分析）· FDA-Bench 10 湖（金融业务）· KramaBench 6 湖（超大型异构科研湖，如 astronomy 1,538 文件 / 42,387 列）；含 CSV/XLSX/Parquet/JSON、脏表头与分片族。
  - **02 怎么评测（严格黑盒 + 失败计零）**：Landlock 沙箱隔离，1,800s/湖预算；交付 3 份 Apache Ossie+EOB YAML → 过 3 份 Schema 校验 + check_eob + 事后轨迹审计（eob_t1.audit）→ 官方 score_t1 打分；超时/格式错/审计违规均计 0 分；三套件各占 1/3 等权重。
  - **03 评测什么（S / M / O 三层 11 项客观指标）**：S 语义模型层（parse、grain_lenient、join_semantic_f1、attr_semantics、metrics）· M 映射层（column_binding、concept_match、conditional_mapping）· O 本体层（relations、hierarchy、constraints）。
  - 底部核心公式说明：Objective = (S + M + O) / 3；因三套件等权，KramaBench 1 湖权重约相当于 BI-Bench 14 湖。
- **Mathematical content**: \text{Objective} = \frac{S + M + O}{3}, \quad \text{OB-99} = \frac{\bar{O}_{\text{BI}} + \bar{O}_{\text{FDA}} + \bar{O}_{\text{Krama}}}{3}

#### Slide 03 - 基准二：Burr（SIGMOD 2026，Burr-58）

- **Audience move**: 从异构湖切入关系库本体映射 → 掌握 Burr-58 的微基准/真实库构成、D2RQ 严格解析评测流与 Mapping-Based F1 核心口径。
- **Relationships**: 延续三列结构（order: 组成 → 怎么评测 → 评测什么）；内部对比 Micro-54（8 大模式）与 Real-4（4 大真实库）的分层结构（contrast）。
- **Composition**: 与 P02 严格平行的三栏编辑布局（01 组成 / 02 怎么评测 / 03 评测什么），并在第一栏内置 Micro-54 vs Real-4 双块拆解，底部给出 Map-F1 公式。
- **Title**: 基准二：Burr（SIGMOD 2026，Burr-58）——关系数据库到本体结构映射
- **Core message**: 涵盖 54 个典型 RDB2Onto 模式微场景与 4 个真实大库，通过严格 D2RQ/Turtle 编译检验映射结构的语义等价性。
- **Content**:
  - **01 有什么组成（58 个关系库，含 DDL + CSV 实例行）**：Micro-54 覆盖 8 大经典建模挑战（basic 12、nm_tables 9、normalized 8、attributes 7、complex 7、hierarchy 5、one_to_n 4、one_to_one 2）；Real-4 涵盖 ISWC、Mondial（46 表）、NPD（70+ 表 / 974 列）、RBA（7 表 0 PK/FK 但含 58 隐式类）。
  - **02 怎么评测（D2RQ 严格编译 + 失败计零）**：不透明湖名防标签泄露；微场景 900s、真实库 3,600s 预算；输出 Burr JSON → 官方 JsonMapping.to_D2RQ_Mapping() 编译为 Turtle RDF；任何 XSD IRI 语法错、join 写字面量报错或空输出即计 0 分；报 58 库总均分并分层报 Micro/Real/41 关系正例。
  - **03 评测什么（结构语义 + 命名双口径）**：主指标 Mapping-Based Macro-F1 按底层表/列/连接条件的语义等价计算 Class、Relation、Attribute 三项 F1 均值；辅指标 Name-Based Macro-F1 评估语义命名一致性。
- **Mathematical content**: \text{Map-F1} = \frac{\text{Class F1} + \text{Relation F1} + \text{Attribute F1}}{3}

#### Slide 04 - 基准三：DABstep（Open-200）

- **Audience move**: 从“建得像不像”转向“下游用得好不好” → 理解 DABstep 如何通过真实支付分析任务检验语义层的可执行业务价值。
- **Relationships**: 延续三栏骨架（order: 组成 → 怎么评测 → 评测什么），突出两阶段解耦闭环（离线零泄露建图 → 在线统一 ReAct 求解）与四项业务规则难点（link）。
- **Composition**: 与 P02–P03 一致的三栏节奏，中栏绘出简洁横向“离线建图 → 在线 4 工具 ReAct 求解 → 精确打分”流程节点，底部强调查验零泄露红线（195 题严格封存）。
- **Title**: 基准三：DABstep（Open-200）——真实支付业务下游数据分析闭环
- **Core message**: 以 200 道真实支付分析题与统一求解器端到端检验离线语义层是否真正提升复杂业务规则推理准确率。
- **Content**:
  - **01 有什么组成（200 公开题 + 7 公开数据文件）**：Open-200 含 34 Easy + 166 Hard（另有 195 道 heldout 题全程封存零触碰）；共享支付环境含 138,236 笔交易（payments.csv）、1,000 条阶梯费率（fees.json，含 998 条 null 与 792 条 [] 空数组通配，42,061 笔多规则叠加）、商户表与业务手册（manual.md）。
  - **02 怎么评测（离线建图与在线求解严格解耦）**：离线建图阶段严禁接触评测题；在线采用统一 Qwen3.8-27B (nothink) ReAct 求解器（browse_semantics / resolve_semantics / run_sql / run_python，上限 11 轮）；同时设无语义层对照臂 D (direct_py) 剥离纯模型基线。
  - **03 评测什么（可执行业务契约保真度）**：主指标 Official Acc 与 Audited-Ext Acc（精确匹配率）；核心考题直击自然月欺诈率按金额分档、null/[] 通配符费率匹配、多规则叠加求和（total_fees）及多跳推理稳定性。

### Part 3: 三种同模型对比基线方法与基线全量实测

#### Slide 05 - 三种同模型对比基线方法概览

- **Audience move**: 建立公平对比基准 → 一页看清 C（工程修复版）、O、E 三种代表性范式的核心机理与修复边界。
- **Relationships**: 三种基线方法为平行对比关系（contrast），共同锚定在顶部“统一免费 Qwen3.8-27B + 同预算 + 官方裁判”公平协议之下（parent）。
- **Composition**: `breathing` 呼吸页：顶部一条浅底公平协议横带；主体三大并列垂直卡片（各配单色编号与 tabler-outline 图标），C 卡片带“已做工程修复”高亮标识，底部一行注明 DABstep 的无图对照 D。
- **Title**: 三种同模型对比基线：覆盖通用编程、数据探测与冷启动演化范式
- **Core message**: 全部基线统一运行于本地免费 Qwen3.8-27B（131k 上下文、关闭思考）与相同预算；重点修复 C 的工程缺陷确保最严格公平对照。
- **Content**:
  - **C · Coding Agent（工程修复版 `c_repaired_27b`）**：Landlock 沙箱内的 Claude Code 编程 Agent，代表最强通用交互范式；**不改模型、不扩上下文、不加预算、不改审计器**，仅修复有界本地工具、JSON→YAML 编译器、Burr 等价校验器与 16K 输出预留（OB 0 溢出/0 格式错，Burr 100% 有效）。
  - **O · OGDA（`ogda_27b`）**：HKUST 离线多智能体数据探测系统（`ogda build`），迭代验证主键/外键关系、合并概念并提炼经验（单湖 1–2M token 预算）；Burr 微场景强，OB 易受预算截断与扩展字段原生缺口限制。
  - **E · EvoOntology（冷启动 `evo_coldstart_27b`）**：RUC 工作负载驱动冷启动方案，零题目泄露，从元数据与文档自拟 1–12 个合成问题边查证边构建语义图并冻结 `v0`；OB 交付率高（97/99），DABstep 上下文披露充分。
  - 补充对照：**D · direct_py**（仅 DABstep）——不挂载预构建语义层，直接用统一求解器读原文件写 SQL/Python，用于量化建图净增益。

#### Slide 06 - 三基准基线全量实测结果（C 采用工程修复版）

- **Audience move**: 看到真实硬核的基线天花板 → 认清工程修复后 C 在 OB 与 Burr 跃升为最强基线，E 在 DABstep 领跑。
- **Relationships**: 左图（三基准主分对比）与右表（细分切片与有效率）构成主视觉+精细明细的互补对照（link / contrast）。
- **Composition**: 左 54% 原生分组柱状图展示三基准主分（C 工程修复版 / E / O / D），右 42% 精炼三段明细表（OB 三套件、Burr Micro/Real-4、DABstep Easy/Hard）加一条“C 修复前后增益”标注条。
- **Title**: 工程修复后 C 成为 OB 与 Burr 最强基线，E 领跑 DABstep
- **Core message**: 消除交付缺陷后，C 工程修复版在 OB-99 跃升至 0.2836（+0.0716）、Burr-58 达 0.7305（Real-4 0.5192），形成极具挑战的公平强基线。
- **Visualization**: `baseline-main-chart`: `chart/grouped_bar_chart` 展示三大基准（OB-99 加权主分、Burr-58 Map-F1、DABstep Official Acc，统一 0–1 标尺）下 C 工程修复版、E、O（及 DABstep D）的主分对比；右侧附精简多基准分层数据表。
- **Native-ready**: `baseline-main-chart=yes`
- **Content**:
  - **OB-99（失败计零，三套件等权）**：C 工程修复版 **0.2836**（72/99，BI 0.3543 / FDA 0.4725 / Krama 0.0240；原版仅 0.2120 / 46 湖）> E **0.2258**（97/99）> O **0.2035**（72/99）。
  - **Burr-58（Map-F1）**：C 工程修复版 **0.7305**（58/58，Micro 0.7462 / **Real-4 0.5192**：ISWC 0.614 / Mondial 0.594 / NPD 0.646 / RBA 0.223；原版 0.5693）> O **0.6811**（57/58，Real-4 0.1666）> E **0.4924**（43/58，Real-4 0.1015）。
  - **DABstep Open-200（Official / Audited）**：E **41.0%** / 41.5%（82/200，Hard 33.7%）> C **38.0%** / 37.5%（76/200，Easy 82.4%）> O **28.0%**（56/200）> D **27.5%**（55/200）。
  - 修复验证注记：C 工程修复清零全部溢出（16+1→0）、格式错（4→0）与 /tmp 越界（16→0），消除“弱基线”质疑。

### Part 4: WitnessGraph v1.1 全量实测（质量 · 速度 · 成本）与展望

#### Slide 07 - WitnessGraph v1.2 与三种基线方法全量质量对比

- **Audience move**: 直接对照全量质量数据与柱状图 → 客观掌握 WitnessGraph v1.2 与 C 修复版、E、O 三种基线在三大基准及子切片上的实测数值。
- **Relationships**: 左侧全量分层质量表与右侧三基准主分分组柱状图形成精确数值与直观对比的平行呈现（link / contrast）。
- **Composition**: 极简双栏数据页：左 51% 原生对比表（WG v1.2 Auto / WG v1.2 L0 / C 修复版 / E / O），右 47% 原生分组柱状图（WG v1.2 Auto vs 三种基线），无额外评语卡片。
- **Title**: WitnessGraph v1.2 与三种基线方法全量质量对比
- **Core message**: 在统一 Qwen3.8-27B 下客观呈现 WitnessGraph v1.2 与 C 修复版、E、O 在 OB-99、Burr-58 与 DABstep Open-200 上的全量实测分数。
- **Visualization**: `v11-quality-matrix`: `table/comparison_matrix` 汇总三基准全量及关键子切片分数；`v12-quality-chart`: `chart/grouped_bar_chart` 对比 WG v1.2 Auto 与三种基线在 OB-99、Burr-58、DABstep Official 上的主分。
- **Native-ready**: `v11-quality-matrix=yes; v12-quality-chart=yes`
- **Content**:
  - **OB-99 主分（有效数）**：WG v1.2 Auto `0.3367 (99)` / WG v1.2 L0 `0.2731 (99)` / C 修复版 `0.2836 (72)` / E `0.2258 (97)` / O `0.2035 (72)`；子切片 BI `0.4138 / 0.3406 / 0.3543 / 0.2838 / 0.2279`，FDA `0.4541 / 0.3880 / 0.4725 / 0.3413 / 0.3514`，Krama `0.1423 (6) / 0.0908 (6) / 0.0240 (1) / 0.0523 (5) / 0.0314 (4)`。
  - **Burr-58 Map-F1（有效数）**：WG v1.2 Auto `0.7499 (58)` / WG v1.2 L0 `0.7458 (58)` / C 修复版 `0.7305 (58)` / E `0.4924 (43)` / O `0.6811 (57)`；子切片 Micro-54 `0.7708 / 0.7659 / 0.7462 / 0.5214 / 0.7192`，Real-4 `0.4670 / 0.4743 / 0.5192 / 0.1015 / 0.1666`。
  - **DABstep Open-200**：Official 准确率 WG v1.2 Auto `41.0% (82)` / C 修复版 `38.0% (76)` / E `41.0% (82)` / O `28.0% (56)`；Audited-Ext `42.0% (84)` / `37.5% (75)` / `41.5% (83)` / `28.0% (56)`。

#### Slide 08 - WitnessGraph v1.2 与各基准最强基线耗时及 Token 对比

- **Audience move**: 聚焦每个基准对应的最强基线 → 直观对照 WitnessGraph v1.2 在耗时与 Token 用量两项上的实测数据与降幅柱状图。
- **Relationships**: 左侧五切片实测表（明确对应最强基线）与右侧水平分组柱状图（耗时降幅与 Token 降幅百分比）一一对应（link / contrast）。
- **Composition**: 极简双栏数据页：左 53% 原生实测表（OB/Burr 对标 C 修复版，DABstep 建图对标 E），右 45% 原生水平分组柱状图（0%–100% 标尺），无额外评语卡片。
- **Title**: WitnessGraph v1.2 与各基准最强基线耗时及 Token 对比
- **Core message**: 分别对标各基准最强基线（OB-99 与 Burr-58 对标 C 修复版，DABstep 建图对标 E），客观给出 WitnessGraph v1.2 的累计离线构建耗时、速度提升与 Token 降幅。
- **Visualization**: `v12-speed-cost-table`: `table/comparison_matrix` 列出 OB-99、OB 共享 72 湖、Burr-58、Burr Real-4 与 DABstep 建图的耗时、速度倍比及 Token 降幅；`v11-speed-cost-chart`: `chart/horizontal_bar_chart` 展示上述 5 切片的耗时降低与 Token 降低百分比。
- **Native-ready**: `v12-speed-cost-table=yes; v11-speed-cost-chart=yes`
- **Content**:
  - **OB-99（对标 C 修复版）**：基线耗时 `24.47 小时` vs WG v1.2 `44.92 分钟`，速度提升 `32.69×`（耗时降低 `96.9%`），Token 降低 `≥98.3%`。
  - **OB 共享 72 湖（对标 C 修复版）**：基线耗时 `13.09 小时` vs WG v1.2 `23.17 分钟`，速度提升 `33.91×`（耗时降低 `97.1%`），Token 降低 `98.75%`。
  - **Burr-58（对标 C 修复版）**：基线耗时 `65.54 分钟` vs WG v1.2 `11.54 分钟`，速度提升 `5.68×`（耗时降低 `82.4%`），Token 降低 `92.16%`。
  - **Burr Real-4（对标 C 修复版）**：基线耗时 `26.14 分钟` vs WG v1.2 `8.66 分钟`，速度提升 `3.02×`（耗时降低 `66.9%`），Token 降低 `64.93%`。
  - **DABstep 建图（对标 E）**：基线耗时 `228.55 秒` vs WG v1.2 `83.41 秒`，速度提升 `2.74×`（耗时降低 `63.5%`），Token 降低 `52.26%`。

#### Slide 09 - 总结：v1.1 真实竞争位势与 v1.2 演进靶点

- **Audience move**: 完成全局复盘 → 达成课题组共识：明确当前可主张的硬优势，以及攻克 v1.2 重新拉开绝对主分差距的三大精准动作。
- **Relationships**: 左栏“已验证的三大硬核护城河”与右栏“v1.2 三大高杠杆主分突破口”构成现状与行动的对称结构（contrast → order）。
- **Closing impact**: 锁定核心收束——“先以 100% 确定性与 10–50× 成本优势守住系统帕累托前沿，再通过 v1.2 三项精准补齐将 OB/Burr 主分优势重新拉回 +0.05 以上”；采用左右双栏对照 + 底部单一决策横幅构图。
- **Composition**: 左 46% 浅底海蓝锚线栏（v1.1 三大硬优势总结）+ 右 50% 白色边框琥珀锚线栏（v1.2 三条可量化攻关路线）；底部一条深海蓝行动收束带。
- **Title**: 阶段总结：守住 10–50× 效率护城河，v1.2 聚焦三大缺口重拉主分差距
- **Core message**: 工程修复强基线验证了 v1.1 的真实帕累托优势，也精准定位了 v1.2 将 OB 与 Burr 绝对主分重新拉开 +0.05 以上的最小算法增量。
- **Content**:
  - **已确立的三大硬优势（v1.1 冻结底座）**：① 357/357（100%）零失败确定性交付，超大型异构湖 KramaBench 6/6 稳健领先；② OB/Burr/DAB 建图提速 3–30×、省 Token 10–50×，L0 零成本底座已匹敌 27B 基线；③ 物理实证结构层（parse/grain/join/constraints/metrics）全面占优，验证 WitnessGraph 范式有效。
  - **v1.2 三大高杠杆算法突破口**：
    1. **补齐 OB 语义解释短板**：基于列值分布与文档归纳单位/值域标签/缺失码（`attr_semantics` 0.045→0.25+）与温和 `subClassOf`/条件映射（`hierarchy` 0.000→0.20+），目标拉动 OB-99 至 0.35+。
    2. **修复 Burr Real-4 Auto 过度剪枝**：收紧 L1/L2 大库裁决门控，保住 L0 合法外键与类召回并增强复合/隐式类，目标突破 Real-4 0.55+ 与 Overall 0.77+。
    3. **深化 DABstep 复杂计算收敛**：降低 11 轮触顶率（当前 110/200）并强化多规则叠加校验，进一步拉开对 EvoOntology 的下游优势。
  - **决策收口**：课题组讨论确认下一阶段优先投入 v1.2 精准补齐（冲顶会主分 + 成本双杀），同步封存 DABstep 195 题留作最终独立盲测。

## X. Speaker Notes Requirements

- **Generation**: enabled
- **Filename**: match each SVG filename under `notes/`
- **Content**: 严格依据每页最终 SVG 中的真实数据与对比事实撰写口语化但严谨的组会讲稿；在基准页交代组成、机制与评什么，在数据页先报核心结论再补充关键切片与口径说明，确保不引入任何页面外虚构数值。
- **Total duration**: 10–15 分钟（每页约 1–1.5 分钟，核心数据页 P06–P08 约 1.5–2 分钟）
- **Notes style**: 学术组会口头汇报风格——清晰平实、结论前置、数据口径严谨、坦诚优劣势
- **Presentation purpose**: 按既定汇报结构依次介绍三大正交评测基准（组成、评测方式、评测内容，各一页）、三种同模型对比基线方法（一页）、基线全量实测数据（C 采用工程修复版），最后完整呈现 WitnessGraph v1.1 的质量、速度与成本实测对比，支撑课题组客观评估当前进展与下一步方向
