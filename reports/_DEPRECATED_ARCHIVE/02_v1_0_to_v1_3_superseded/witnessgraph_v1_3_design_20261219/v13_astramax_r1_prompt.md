# WitnessGraph v1.3 算法优化迭代设计讨论（Round 1 · 仅只读分析与方案设计）

> **工作边界（强制）**：
> 1. **严格只读模式**：禁止修改 `/data/workspace/yanmy/witnessgraph_v1` 下任何源码、测试或评测目录。你的任务是通读归因报告、配套明细 CSV 以及当前冻结的 `v1.2` 源码，产出一份高密度、可直接落地且经得起顶会（SIGMOD/VLDB）审稿检验的 **WitnessGraph v1.3 算法优化方案**。
> 2. **严禁升级 LLM 与严禁过拟合**：底层模型固定为现有 `Qwen3.8-27B`（不升级 LLM）；**严禁任何基准名、数据湖名、表名、列名硬编码，严禁针对单个案例打补丁式启发式**。所有新规则/算法必须基于通用关系代数、统计取证、约束求解或可验证语义原语，并自带防误报门控与泛化论证。
> 3. **禁止触碰留出集/真值文件**：只读取 `.codex_prompts/v13_failure_ref/` 下的归因材料与 `witnessgraph/` 源码；绝不访问 `heldout_195_frozen.jsonl` 或任何外部参考真值目录。

---

## 一、输入材料位置

1. **v1.2 失败案例与候选集瓶颈分析主稿**：
   - `/data/workspace/yanmy/witnessgraph_v1/.codex_prompts/v13_failure_ref/WitnessGraph_v1.2_失败案例分析_20261218.md`
2. **配套明细数据与复核脚本**（位于同目录 `.codex_prompts/v13_failure_ref/`）：
   - `README.md`、`OB_units.csv`、`OB_edges.csv`、`OB_metrics.csv`、`OB_proposals.csv`、`Burr.csv`、`DABstep.csv`、`year.log`
3. **当前冻结 v1.2 源码**：
   - 重点核对 `witnessgraph/candidates/{joins.py,keys.py,topology.py,measures.py,hierarchy.py,attributes.py,contracts.py}`、`witnessgraph/recovery/{layouts.py,folding.py}`、`witnessgraph/induction/{review.py,engine.py,documents.py,blueprints.py,policies.py}`、`witnessgraph/compiler/{semantic.py,ob.py,burr.py,dab.py}`、`witnessgraph/solver/cegis.py`。

---

## 二、背景与导师要求

- 我们在 OB-99（`0.3367` vs C+ `0.2836`）、Burr-58（`0.7499` vs C+ `0.7305`）、DABstep Open-200（`41.0% Official / 42.0% Audited-Ext`）均已取得阶段性领先，且速度/Token 优势显著（`3×–33×` / 降本 `52%–98.8%`）。
- 导师最新反馈：**“的确可以先把算法先优化一下，不急于升级 LLM；修一个版本，感觉阶段性解决了问题再给我 proposal 就行。”**
- 失败归因已经把核心研究问题锚定在：
  > **在有限计算预算下，系统如何系统性发现当前候选空间漏掉的可验证结构关系（入域前占 80.2% 宏平均召回缺口），并在多目标竞争或证据不足时以新证据消歧或诚实保留歧义，同时消除编译发布损失？**

---

## 三、请你深入源码与 CSV 后，按以下结构输出完整 v1.3 算法设计

### 1. 失败归因再核验与根因排序（基于源码+CSV，而非复述文档）
- 用源码里的真实条件和 CSV 里的精确统计，核对每一类失分（入域前 `64 + 62 + 109 + 31`、入域后 `27 + 87 + 11`、Krama `6` 湖、Burr `guard / constantValue`、OB `metrics / conditional_mapping`、DABstep 交付/单位口径）中，**哪些是同一机制导致的共性根因**，哪些是不同问题、不能混为一谈。
- 明确指出：如果不加防误报控制，哪些看起来诱人的改动反而会导致精确率崩塌（例如 93 湖宽泛补同名列会暴增 2,746 对、仅 76 命中）。

### 2. 分层可收束的 v1.3 核心算法设计（必须精确到模块、数据结构、不变量、防误报门控与时间复杂度）

请重点攻克以下四个层次，并给出清晰的形式化定义与伪代码/规则边界：

1. **Layer A · 候选空间扩充（攻克入域前 266 条漏边 / 80.2% 宏平均缺口）**
   - **A1（109 条有键未进 `measure`）**：如何把角色修饰/后缀对齐（如 `data_year -> Year`、`order_date -> Date`、带业务前缀的维度列）、类型兼容、列抑制与值域探测统一成一套**通用、可验证、非数据集硬编码的补提名机制**？如何严格区分“同域维度角色”与“噪声数值碰撞”？
   - **A2（64 条物理端点无法绑定）**：针对宽转长（Case B `101248502` 的 `unpivot_candidates`）、逻辑字段参与键/连接发现，以及 Krama 分片/文件族绑定（`astronomy` 等），给出源码级打通路径与边界。
   - **A3（62 条双侧无非空唯一键，如 Case C `app_store` M:N）**：如何在**完全不破坏严格 FK 验证（`STRICT_FK`）**的前提下，形式化引入带基数、扇出/重复风险标记的非唯一/多对多关联（或可空唯一键/复合键）提名与验证？给出精确的防误报门槛。
   - **A4（31 条已测量未保留）**：检查 `OB_proposals.csv` 和 `joins.py`，区分哪些是有意防误报保护、哪些是过度过滤，给出精确边界。

2. **Layer B · 联合求解、共存语义与有效 Epoch-2 复核（攻克入域后 125 条未选边，尤其是 73 条竞争/未决 & 190 个 `OFF+UNDERDETERMINED`）**
   - **B1（互斥槽位 vs 多角色共存，如 Case E `113826403` `Sales.Date → Calendar & FX_Rates`）**：从关系建模角度严谨界定——什么时候同一源列指向多个目标表是**真正互斥的歧义**（如 `reviewer.name → author / person`），什么时候是**合法共存的多重维度/查找引用**（如 `Sales.Date` 同时关联日历表与当日汇率表）？如何改造 `topology.py` 的槽位划分而不引发误报爆炸？
   - **B2（为什么 `induction/review.py` 在 99+58 库上 0 触发？）**：结合源码逐条排查 `review.py` 阻断条件；设计真正能带来**独立新证据**（而非复读旧统计）的 Epoch-2 区分机制（例如描述列值一致性、共现外键上下文、星型/维度角色结构、文档条款、有界 LLM 对比裁决），并坚持“无新证据即停止、保持 `UNDERDETERMINED`”。
   - **B3（受限/部分覆盖关系，如 Case D `101102807` 63.21%）**：给出是否以及如何把 `50%–90%` 强对齐、高键覆盖但存在孤儿行的关系表达为带缺失率/适用范围标注的受限关联（而非全局降低 FK 阈值）。

3. **Layer C · 语义表达与编译发布保真（消除 11 条发布丢失 + Burr `guard/entity` + OB `metrics/cond`）**
   - **C1（Case F `151159190` 等 11 条原生已选但发布未匹配）**：请直接读 `compiler/semantic.py` 与 `compiler/ob.py` 查明 `source or identity unavailable` 的确切代码根因并给出无损修法。
   - **C2（Burr `unit_005 process` 单选项 guard 被跳过 & `unit_004 beverages` `constantValue` vs 目标实体引用）**：直接读 `topology.py`、`burr.py`、`semantic.py`，给出通用、非硬编码的谓词条件实体化与布尔角色建模方案。
   - **C3（OB 条件映射 27/40 空白 & 度量 71/459 命中、4 条/数据集硬上限）**：分析如何以最小复杂度提升可验证度量与条件映射覆盖，同时避免无根据的度量泛滥。

4. **Layer D · DABstep 精准诊断与学术防过拟合审视**
   - 基于 `DABstep.csv` 的真实统计（含 Q40 比例/百分数、Q18 参数缺失与重放提示、79 题触顶），指出哪些是上游契约可通用改进的（不依赖升级 LLM），哪些属于在线求解器瓶颈不应混进图构建；
   - **顺带审视 `blueprints.py` / `policies.py` 的学术通用性**：v1.3 是否应同步做泛化收敛以消除顶会审稿人对过拟合的疑虑？

### 3. 收束与优先级裁决（P0 / P1 / 明确不做）
- 给出一份**收敛、可实施、能讲出清晰顶会论文故事（一句话主线）**的 v1.3 范围清单：
  - **P0（本轮必做，形成完整算法闭环）**：列出 3–5 个核心改动、涉及文件、预期提升指标与风险控制；
  - **P1（条件性可选）**：高成本或需前置验证项；
  - **明确不做（Cut list）**：列出看似有效但会引入过拟合、破坏严谨性或 ROI 过低的想法。
- 给出**严谨的验收与消融协议**（包括防误报红线：Join 召回提升同时，精确率/误报率、Burr Real-4 与 Micro-54、OB 11 项、DABstep Open-200 的联合验收门槛）。

请直接用中文输出结构清晰、论据精确到源码文件名/函数名/行号和 CSV 实数的技术方案。
