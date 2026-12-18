<!-- ppt-master-schema: design-spec/v1 -->
# DABstep 200 题实验数据与语义层瓶颈分析汇报 - Design Spec

## I. Project Information

| Item | Value |
| --- | --- |
| Project Name | DABstep 200 题实验数据与语义层瓶颈分析汇报 |
| Canvas Format | PPT 16:9 (`1280 × 720`) |
| Page Count | 8 |
| Primary Language | zh-CN |
| Target Audience | 课题组导师、师兄及研究团队成员，熟悉语义层与 DABstep/KramaBench 基准背景，需要对齐一手实验数据、差距拆解、跨库泛化瓶颈与下一步建层方向 |
| Communication Intent | 在完整呈现 DABstep 200 题全量一手实测与 KramaBench 10 题 T1 盲审参考的基础上，插入深度数据分析：定量拆解自动语义层与人工标准语义层的差距，定位跨数据集四阶段泛化瓶颈，并收敛离线反证建层主线（附简要介绍 Codex 提出的语义合成验真备选思路） |
| Desired Audience Outcome | 听众在一轮汇报内既能核对一手实测数据，又能清楚看到差距主要爆发在多表规则组合层、核心病根在离线阶段 2（数据反证与不确定性边界）和阶段 1（跨源规则发现），并明确三步先导实验与离线建层路线 |
| Core Message / Ask / Action | 现有自动语义层（25.5%–33.0%）距标准语义层（51.0%–54.0%，并集 69.5%）落差显著；问题主战场在离线数据反证、双轴不确定性标定与跨源规则发现，下一步主攻离线自动建层算法并辅以三步先导量差验证 |
| Delivery Context | 主要为组会现场 15 分钟阶段性数据与诊断汇报；次要为会后课题组查阅数据与研究路线定稿的留档材料 |
| Artifact Afterlife | 作为方向二阶段性实验数据、问题诊断与离线建层算法路线的内部对齐留档 |
| Reading Mode | balanced |
| Content Strategy | 严格忠实于一手实测与双基准审计数据，全程采用清晰规范的中文表述（仅保留公认基准与方法专名），避免生硬或莫名其妙的英文缩写 |
| Design Style | 瑞士极简实验数据简报（`briefing` 客观克制口径 + `swiss-minimal` 栅格体系 + 学术深蓝/朱砂配色） |
| AI Image Acquisition Path | not applicable |
| Generation Mode | continuous |
| Spec Refinement | disabled |
| Speaker Notes | enabled — final Stage-2 proactive policy |
| Custom Animations | disabled — final Stage-2 proactive policy |
| Narration Audio | disabled — final Stage-2 proactive policy |
| Created Date | 2026-12-04 |

## II. Canvas Specification

| Property | Value |
| --- | --- |
| Format | PPT 16:9 |
| Dimensions | 1280 × 720 |
| viewBox | `0 0 1280 720` |
| Margins | 左右 48 px，顶部 36 px，底部 32 px |
| Content Area | `x=48..1232` (1184 px) × `y=36..688` (652 px) |

## III. Visual Theme

### Theme Style

- **Mode**: custom
- **Mode References**: briefing
- **Mode Behavior**: 以 briefing 为唯一目录基底：保持客观严谨、以数据说话的科研汇报口径，按「封面与口径→DABstep 200题一手实测三页→KramaBench 10题参考→自动层与标准层差距拆解→四阶段跨库泛化瓶颈诊断→离线建层主线与语义合成验真备选」递进展开。
- **Visual style**: swiss-minimal
- **Theme**: 瑞士极简实验室数据账本——严格模块栅格、0–2 px 锐利直角平面、单粗细结构分割线与慷慨留白；跨页复用顶部朱砂细标线与左对齐大页码标尺作为统一秩序锚点。
- **Tone**: 客观、克制、清晰中文、零冗余装饰、一眼可核对的科研数据与分析口径。

### Color Scheme

| Role | HEX | Purpose |
| --- | --- | --- |
| Background | #FAFAFA | 主画布浅灰白底面，投影不刺眼且突出网格与表格 |
| Secondary background | #F1F3F6 | 辅助表头底、统计摘要区与次级数据面板底色 |
| Primary | #1B365D | 学术深蓝主色：封面左侧色域、主标题、主序列柱条与核心指标 |
| Accent | #C84B31 | 朱砂强调色：核心落差、首要瓶颈、显著 p 值、零分/救活关键标点 |
| Secondary accent | #2E6F7E | 岩青辅助色：Batch 2 无锁序列、外部参照序列、备选思路与次级分组区分 |
| Body text | #1F2937 | 主正文与表体数字深灰黑（高对比度 > 13:1） |
| Secondary text | #5B6472 | 口径注释、表注、坐标轴标签与页脚来源说明 |
| Divider | #D6DBE2 | 瑞士栅格细分割线、表框与区域边界 |
| Grid | #E5E8EE | 图表背景刻度参考线与隔行细线 |

## IV. Typography System

### Font Plan

| Role | Character (Reference) | Primary | English if non-English | Fallback tail |
| --- | --- | --- | --- | --- |
| Title | 学术衬线，锐利权威 | SimSun | Cambria | serif |
| Body | 清晰无衬线，等高数字利读表 | Microsoft YaHei | Arial | sans-serif |

- **Title stack**: SimSun, Cambria, serif
- **Body stack**: Microsoft YaHei, Arial, sans-serif

### Font Size Hierarchy

| Purpose | Anchor Size (px) |
| --- | ---: |
| Cover title | 54 |
| Hero number | 44 |
| Title | 42 |
| Subtitle | 32 |
| Lead | 26 |
| Body | 24 |
| Annotation | 18 |
| Footnote | 14 |

## V. Layout Principles

### Deck-wide Direction

- **Hierarchy direction**: 严格左对齐瑞士栅格，自上而下「页眉序号与主题标题 → 核心图表/主表/诊断结构区 → 底部统一口径注脚」，主次分明。
- **Composition tendency**: 大平面色域或单线轴分栏替代重复卡片堆砌；数据与分析页均以高密度结构化图表、阶梯条形图或优先级诊断矩阵为视觉脊梁。
- **Cross-page continuity**: 每页保持固定顶部左对齐主题标题区、右上角页码/范围标签（P02/08–P08/08）与底部 1 px 灰色口径说明栏；封面左侧主色几何块与内页顶部 3 px 朱砂强调标尺形成连贯瑞士秩序。
- **Spacing posture**: 封面与末页路线页偏开阔（`anchor` / `breathing`），中间数据与诊断页采用结构化紧凑栅格（`dense`），保证大屏可读且不拥挤。
- **Spacing anchors**: `page_margin=48px`, `block_gap=20px`, `column_gutter=24px`, `corner_radius=2px`, `body_leading=1.35`

## VI. Icon Usage Specification

- **Primary bundled library**: tabler-outline
- **Stroke Width**: 2

| Icon Path | Suitable Scenarios |
| --- | --- |
| tabler-outline/database | 数据集总池、切分、原始数据与反证基准标识 |
| tabler-outline/chart-bar | 总榜、跨批柱状对照与语义规范阶梯图标识 |
| tabler-outline/table | 任务族、复杂度分层与明细数据表标识 |
| tabler-outline/shield-check | 状态守卫、零锁冲突、数据验真与安全边界标识 |
| tabler-outline/clock | 轮数上限、长短预算对照与单题耗时遥测标识 |
| tabler-outline/cpu | 统一推理模型、算子编译与系统开销标识 |
| tabler-outline/file-analytics | 配对统计检验、四阶段诊断与先导实验标识 |
| tabler-outline/layers-subtract | 跨领域参考分层、依赖闭包与备选思路标识 |

## VII. Visualization Reference List

| Page | Family | Template | Usage |
| --- | --- | --- | --- |
| P02 | chart | grouped_bar_chart | 对比 DABstep 200 题本地 6 臂在 Batch 1 r3、Batch 2 r4 与 Pooled 200 上的审计口径得分，并列展示外部标准参照 |
| P03 | table | metric_table | 完整列出 DABstep 200 题 9 大任务族 × 6 个本地臂 + 并集与外部参照的精确正确题数 |
| P04 | table | comparison_matrix | 呈现 DABstep 200 题 6 组核心配对 McNemar 检验、95% CI 与 Holm p 值，并配 6 臂运行遥测对照 |
| P05 | table | record_table | 列出 KramaBench 10 道 T1 黄金核心题的领域、题型、文件数与两臂实测结果（仅作参考） |
| P06 | chart | stacked_bar_chart | 呈现同款 27B 模型下从仅表结构、自动语义层到人工标准语义层的 9 级准确率阶梯，并拆分 10 轮内与超 10 轮增量 |

## VIII. Image Resource List

| Filename | Dimensions | Ratio | Purpose | Type | Image pattern | Crop Policy | Acquire Via | Status | Reference | text_policy | page_role |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |

## IX. Content Outline

### Part 1: 阶段性实验数据与诊断总览

#### Slide 01 - 方向二阶段性实验数据与瓶颈分析（封面与实验口径）

- **Audience move**: 进入组会汇报前 → 一眼明确本次 8 页汇报的完整结构：前 5 页对齐一手实验数据，后 3 页聚焦差距拆解、四阶段瓶颈诊断与建层方向
- **Relationships**: 实测底座（P02–P05）与深度分析（P06–P08）为 `order` 递进关系；统一实验口径参数为 `membership` 并列清单
- **Composition**: 瑞士极简不对称双区构图——左侧深蓝垂直色域承载汇报定位与统一模型/切分/守卫口径，右侧浅灰白大留白区承载主标题、朱砂细分割线、3 组核心样本量数据块与 8 页目录条
- **Title**: 方向二阶段性实验数据与瓶颈分析
- **Core message**: 基于统一 `qwen3.8-27b-fp8` 的 DABstep 200 题全量实测与 KramaBench 盲审参考，拆解自动语义层差距、四阶段泛化瓶颈与下一步离线建层路线
- **Content**:
  - 统一推理底座：`qwen3.8-27b-fp8`（关闭思考模式 · 交互上限 10 轮）
  - DABstep 401 题严格切分：首批 100 题 + 第二批无锁 100 题 + 永久封存盲测 195 题 + 排除官方开发集交集 6 题
  - 实测口径与守卫：双口径并报（审计 / 官方）、第二批并发锁冲突清零（0/600）、2521 号题状态守卫修正
  - 汇报目录（共 8 页）：P02–P05 呈现双基准一手数据；P06–P08 拆解差距、四阶段泛化瓶颈与离线建层路线（附语义合成验真备选思路）

### Part 2: DABstep 200 题核心实测数据（主轴）

#### Slide 02 - DABstep 200 题总榜与跨批次对比（本地 6 臂 + 外部 adc 5 组参照）

- **Audience move**: 仅知 100 题旧成绩 → 完整掌握首批 r3、无锁第二批 r4、合并 200 题及外部 5 组参照的精确得分
- **Relationships**: 本地 6 臂在三口径为 `order` 跨批对照；本地 6 臂与外部 5 组为 `contrast` 同款 27B 参照对照
- **Composition**: 左侧宽区放置原生分组柱状图呈现本地 6 臂得分，右侧结构化窄栏列出外部 5 组参照及本地并集/全败汇总指标
- **Title**: DABstep 200 题：本地 6 臂跨批对照与外部 adc 参照
- **Core message**: 完整列出 `qwen3.8-27b-fp8` 在 DABstep 200 题上的本地 6 臂与外部 5 组实测得分
- **Content**:
  - 本地 6 臂审计口径（B1 r3 → B2 r4 无锁 → 合并 200）：`evo_py` 35%→31%→33.0% · `autoschemakg_py` 26%→31%→28.5% · `evo_sql` 26%→31%→28.5% · `rigor_py` 24%→27%→25.5% · `direct_py` 22%→26%→24.0% · `ds_star` 15%→19%→17.0%（状态守卫后）
  - 汇总边界：本地 6 臂并集 48.5%（97/200）；全败 51.5%（103/200）；外部 5 组覆盖 21.0% 至 54.0%
- **Visualization**: `dabstep-overall-bars`（`chart/grouped_bar_chart`：6 个本地臂 × 3 序列审计准确率%）
- **Native-ready**: `dabstep-overall-bars=yes`

#### Slide 03 - DABstep 200 题九大任务族实测矩阵

- **Audience move**: 看完总分 → 精确掌握 3 个简单任务族与 6 个困难任务族在各评测臂上的原始答对题数分布
- **Relationships**: 9 个任务族为 `parent` 分组矩阵；本地 6 臂、并集与外部参照为 `contrast` 列对照
- **Composition**: 通栏高精度瑞士数据矩阵表居中主导，上方配 3 项汇总数字条
- **Title**: DABstep 200 题：九大任务族实测分布（Audited-Ext）
- **Core message**: 展示 34 道简单题与 166 道困难题在 9 个任务族及各评测臂上的精确得分分布
- **Content**:
  - 简单 3 族 34 题并集 94.1%；困难 6 族 166 题并集 39.2%；`total_fees`（23 题）与 `counterfactual_aci`（12 题）本地全零分
- **Visualization**: `dabstep-family-matrix`（`table/metric_table`：9 任务族 × 题量 × 6 本地臂 × 并集 × 外部参照）
- **Native-ready**: `dabstep-family-matrix=yes`

#### Slide 04 - DABstep 200 题配对显著性检验与运行遥测

- **Audience move**: 了解得分分布 → 明确各组差异的统计显著性区间、轮数触顶率与 r4 零锁修复核验
- **Relationships**: 左区配对检验表与右区运行遥测为 `contrast` 并列实证
- **Composition**: 左右非对称瑞士双栏；左栏为精确配对检验矩阵表，右栏为 6 臂运行遥测条与并发锁核验块
- **Title**: DABstep 200 题：配对显著性检验与运行遥测
- **Core message**: 汇总 6 组核心配对检验及 6 臂轮数、耗时、触顶率与 r4 零锁冲突遥测
- **Content**:
  - 合并 200 题 `evo_py vs direct_py` +9.0 pp（Holm p=0.0237）；无锁第二批三组自动层均 31% 打平；本地 5 组 10 轮触顶率 54%–67%，r4 锁冲突降至 0/600
- **Visualization**: `dabstep-paired-stats`（`table/comparison_matrix`：6 组配对对比 × B1/B2/合并差值 × 95% CI × p 值）
- **Native-ready**: `dabstep-paired-stats=yes`

### Part 3: 跨领域参考数据

#### Slide 05 - 跨领域参考：KramaBench 10 题 T1 黄金核心实测

- **Audience move**: 聚焦 DABstep 200 题之后 → 简要获知 KramaBench 104 题盲审中筛出的 10 题黄金核心实测与 4 题带偏背景
- **Relationships**: 左侧 10 题明细表与右侧盲审分层背景为 `parent` 局部与全库参考关系
- **Composition**: 左右双区，左宽栏 10 题逐题记录表，右窄栏汇总指标与全库嵌套参考
- **Title**: 参考：KramaBench 10 题 T1 黄金核心实测
- **Core message**: 展示盲审筛出的 10 道 KramaBench 黄金核心题实测及全库 104 题欠定义与带偏背景
- **Content**:
  - 10 题黄金核心 60%→80%（+2/-0，p=0.50）；纯净 23 题 56.5%→73.9%（+4/-0）；全量 93 客观题 40.8%→47.0%（+11/-4）
- **Visualization**: `krama-t1-table`（`table/record_table`：10 题明细 × 领域 × 题型 × 变化状态）
- **Native-ready**: `krama-t1-table=yes`

### Part 4: 差距拆解、四阶段诊断与建层方向

#### Slide 06 - 差距有多大：自动语义层距标准语义层差在哪？

- **Audience move**: 看到所有原始得分都很低后 → 量化看清现有自动语义层和人工标准语义层的真实落差、最大断崖所在的任务层以及 103 道全败题的可追回结构
- **Relationships**: 左区 9 级语义规范阶梯（10 轮内 vs 超 10 轮）为 `order` 递进对照；右区 5 层任务复杂度矩阵与 103 题可追回结构条为 `part-to-whole` 拆解
- **Composition**: 左右 55/45 非对称瑞士双栏——左栏以原生横向堆叠条形图直观拆开“语义规范跃升”与“超 10 轮增量”，右栏上置 5 层复杂度断崖表、下置 103 题可追回比例条与互补启示
- **Title**: 差距有多大：自动语义层距标准语义层差在哪？
- **Core message**: 现有自动语义层（25.5%–33.0%）仅与直塞原始手册（31.0%）相当，距标准层（51.0%–54.0%，并集 69.5%）落差集中在多表规则组合层（79 题，16.5% vs 51.9%）
- **Content**:
  - 9 级规范阶梯（同款 27B，拆 10 轮内 + 超 10 轮）：仅表结构 21.0%（20.0+1.0）→ 无语义层 24.0% → RIGOR 25.5% → AutoSchemaKG 28.5% → EvoOntology 33.0%｜直塞原始手册 31.0%（25.0+6.0）→ 人工消歧手册 39.0%（31.5+7.5）→ 标准硬契约 51.0%（41.5+9.5）→ 标准完整文本 54.0%（36.5+17.5）；两标准层互补 68 题，并集 69.5%（139 题）
  - 5 层任务复杂度断崖：简单单表（34 题）79.4% vs 85.3%/88.2%；静态假设匹配（30 题）36.7% vs 53.3%/20.0%（硬契约反跌 -10 题）；**多表+时间粒度+规则组合（79 题）16.5% vs 40.5%/51.9%（并集 64.6%，最大断崖）**；开放多表分析（45 题）33.3% vs 53.3%/46.7%；上游指南冲突（12 题）单列
  - 本地 6 组全败 103 题追回账单：标准层可救活 55 题（去冲突 47 题：原始材料可补回 29 题占 62%，总费用族 18 题共享 1 条待确认归并口径占 38%），双方共同未解 48 题（24%）
- **Visualization**: `gap-semantic-ladder`（`chart/stacked_bar_chart`：9 级语义规范阶梯 × 10 轮内答对与超 10 轮晚答增量%）；`gap-tier-matrix`（`table/metric_table`：5 层复杂度 × 题数 × 最强自动层 × 标准文本/硬契约）
- **Native-ready**: `gap-semantic-ladder=yes; gap-tier-matrix=yes`

#### Slide 07 - 问题出在哪：现有自动建层失败的四阶段泛化诊断

- **Audience move**: 看清差距分布后 → 穿透单个错题，明确问题根源究竟落在离线建层与在线消费四阶段中的哪一环、为什么跨两个基准同时成立
- **Relationships**: 4 个阶段按跨数据集研究优先级（5/5 → 4/5 → 3/5 → 2/5）构成 `order` 排序诊断矩阵，每行左中右呈现“阶段与优先级 → 通用泛化病根 → 双基准一手数据实证”
- **Composition**: 顶部 1 条朱砂强调排序标尺 + 主区 4 行全宽瑞士横向诊断带（按优先级自上而下递减色阶与行高，首行首要主矛盾淡朱砂底突出）
- **Title**: 问题出在哪：现有自动建层失败的四阶段泛化诊断
- **Core message**: 跨 DABstep 200 题与 KramaBench 104 题，核心病根排序明确为：阶段 2 验真与不确定性边界（5/5）> 阶段 1 跨源运算规则发现（4/5）> 阶段 3 依赖闭包与双视图交付（3/5）> 阶段 4 轮数与模型转化（2/5）
- **Content**:
  - 阶段 2（首要主矛盾 5/5｜物理接地、真实数据验真与不确定性边界）：同一缺陷两面——DABstep 不拿真实数据反证天真假设（23.8% 交易命中 2–6 条规则、10% 信用卡字段为空致 10/10 均费错到同一 6 位小数、延迟天数区间 0% 字面匹配）；KramaBench 76/104 题口径欠定义，盲目写死带偏 4 题；硬契约未区分默认口径与可替换情景参数，导致假设题暴跌 -13 题
  - 阶段 1（核心联动 4/5｜跨源运算语义发现不足）：现有方法只抽表头或文档三元组，漏掉表与文档交叉处的运算规则；DABstep 同栈补齐规则净增 +23 个百分点（31%→54%），KramaBench 双败题卡在对数还原、残年截断、患者去重与多行表头清洗
  - 阶段 3（必要交付 3/5｜规则散装组织与交付断层）：规则扁平存放无依赖图，`EvoOntology` 91% 调用工具但单跳检索月粒度仅命中 3.6%、空值通配仅 1.2%；10 轮短预算下结构化契约比纯文本多早答 10 题（83 对 73）
  - 阶段 4（对照剥离 2/5｜执行轮数与模型转化边界）：标准文本领先 `EvoOntology` 的 42 题中有 35 题（17.5%）靠超 10 轮晚答，须用同轮数配对实验剥离建层收益与加轮收益

#### Slide 08 - 下一步方向：离线反证建层主线与语义合成验真备选

- **Audience move**: 诊断出核心病根后 → 明确下一步聚焦“数据反证 + 双轴规则依赖图”的离线自动建层算法与三步先导量差实验，同时知悉 Codex 提出的查询期语义合成验真备选思路
- **Relationships**: 左侧主区为离线建层 3 步闭环（`flow`）+ 三步先导量差实验（`order`）；右侧岩青色栏为 Codex 语义合成验真备选思路（`contrast` 补充视角）
- **Composition**: 左右 68/32 不对称瑞士收束构图——左主区上排 3 步箭头闭环与双轴边界条、下排 3 步先导实验分栏；右栏独立承载 Codex 语义合成验真简介与主备衔接关系
- **Title**: 下一步方向：离线反证建层主线与语义合成验真备选
- **Core message**: 主攻纯离线“跨源发现→数据反证双轴标定→依赖闭包双视图编译”建层算法，先用三步先导实验定量锁死四阶段落差；同步保留 Codex 提出的查询期语义合成验真作延展备选
- **Content**:
  - Closing impact: 路线收敛——聚焦离线反证与双轴规则依赖图建层，三步先导实验先行定量验真，195 题封存盲测集零触碰
  - 离线建层主线三步闭环：① 跨源候选规则发现（表结构+值域+文档联合挖掘）→ ② 真实数据反证与双轴标定（留存差异反例行；独立编码“证据确定性”×“约束性质”）→ ③ 传递依赖闭包与双视图编译（同一节点生成闭包文本 + 带显式入参算子，兼容 MCP 协议）
  - 双轴核心防坑规则：证据确定性控制发布门控（分歧无依据即挂起待确认，单次源级确认跨库局部重编）；约束性质编译为显式入参签名（假设参数优先于默认口径，杜绝硬契约伤假设题）
  - 最小三步先导量差实验：① 盲建参考清单量阶段 1 发现漏率；② 固定候选池对比直写与反证标定量阶段 2 精度与 18 题单次确认救回率；③ 同模型 10 轮/长轮数配对拆阶段 3 交付与阶段 4 轮数并算差距追回率
  - 延展备选（Codex 提出的另一条思路——语义合成验真）：偏查询期视角，在限定算子空间内搜索所有合法程序——答案一致签发自动作答证书，答案分叉给出数据反例并触发单次源级确认，缺来源/超时记为系统未完成；按固定错误风险下的安全覆盖率评测（偏 VLDB/SIGMOD 理论方向），可与当前离线建层主线互补衔接

## X. Speaker Notes Requirements

- **Generation**: enabled
- **Filename**: match each SVG filename under `notes/`
- **Content**: 前五页保持一手数据清晰读数，后三页紧扣差距拆解、四阶段跨库瓶颈与离线建层路线（含简要说明 Codex 语义合成验真备选思路），全程采用自然流畅的学术中文，所有数字与页面及一手报告严格一致
- **Total duration**: 12–15 分钟（组会数据与诊断完整汇报节奏）
- **Notes style**: formal, factual, concise analytical read-out
- **Presentation purpose**: 对齐 DABstep 200 题与 KramaBench 参考一手数据，定量拆解现有自动语义层差距与四阶段跨库泛化瓶颈，明确离线反证建层算法主线及三步先导实验，并简要介绍 Codex 提出的语义合成验真备选方向
