# 方向二（异构数据语义层）：基线实证诊断、Antigravity × Codex (`gpt-6.2-astra` `max`) 多轮讨论与既有 Pipeline 升级方案

> **文档目的**：响应导师“从真实失败问题出发，先跑通现有代表性方法定位低分卡点，再基于我们既有 Pipeline 版本针对性求解”的科研纪律，汇整 **PPT 方向二（P09–P14）** 目标定位、**既有 `SchemaRecovery` / `mvp_scope_boundary` / `semantic_layer_mvp` Pipeline 资产**、**DABstep 6 组本地基线（v1 + v2 Clean-Delivery 600 题）+ `agentic-data-contracts` 5 组同款 27B 参照的一手实证数据**，以及 **Antigravity 与 Codex（`gpt-6.2-astra`, `reasoning_effort=max`）各自独立分析与多轮深度交锋的全过程**，供研究者最终综合拍板。
>
> **关联资产索引**：
> - v2 正式评测报告：[cross_camp_baselines_v2_20261202.md](file:///d:/semantic_layer/reports/cross_camp_baselines_v2_20261202.md)
> - v2 预注册协议与审计数据：[v2_protocol.json](file:///d:/semantic_layer/runs/v2_clean_delivery_20261202_r3/v2_protocol.json) · [v2_audit_summary.json](file:///d:/semantic_layer/runs/v2_clean_delivery_20261202_r3/v2_audit_summary.json)
> - 课题总体交接与 PPT 方向二（P09–P14）：[DATA_AGENT_SEMANTIC_LAYER_HANDOFF_20261130.md](file:///d:/SchemaRecovery/handoffs/DATA_AGENT_SEMANTIC_LAYER_HANDOFF_20261130.md) · [data_agent_feasibility_20261127_015456.pptx](file:///d:/data_agent_fast/projects/data_agent_feasibility_20261126/exports/data_agent_feasibility_20261127_015456.pptx)
> - 既有 Pipeline 资产：[MVP方案.md](file:///d:/SchemaRecovery/deliverables/semantic_layer_mvp/MVP方案.md) · [V2_QWEN_REPORT_ZH.md](file:///d:/SchemaRecovery/mvp_scope_boundary/v2_neuro_symbolic/outputs/V2_QWEN_REPORT_ZH.md) · [PROJECT_STATUS_HANDOFF_20261109.md](file:///d:/SchemaRecovery/handoffs/PROJECT_STATUS_HANDOFF_20261109.md)

---

## 第 1 章　研究目标对齐：导师指令、PPT 方向二与既有 Pipeline 盘点

### 1.1 导师对话原话与三条立题铁律
> **导师原话**：
> “还是从问题出发，类似于我们先比如说把什么 ontology 或者是前面认为的任意一个有效的方法，就是看起来比较好的方法先给它跑一遍，看一下它们为什么 performance 低，问题卡在什么地方。
> [11:51] 说话人 B：行。
> [11:52] 说话人 A：然后我们基于我们之前的那个 pipeline 版本去针对性地解决这种问题。”

结合课题交接文档中的**三条科研纪律**：
1. **先证真伪与可解性**：用真实脏样本的硬账单拍板 Go / Pivot / No-Go，不凭空堆算法；
2. **只打透不随基座模型升级消失的真科学矛盾**：剥离 OCR 读图精度、Prompt 工程或单模型调参；
3. **绝不做“缝合怪”**：固定相同消费接口（MCP `browse_semantics` / `resolve_semantics`），单点打透构建与客观验证内核。

### 1.2 PPT 方向二（P09–P14）原始定位与四大预判难点
- **总体定位（P09–P10）**：面向关系表/CSV + 制度/规则文档 + 图表/流程图的异构数据资产，自动构建并持续治理不搬运底表明细、沉淀 5 类对象（`Terms` / `Mappings` / `可执行派生口径` / `Constraints & Scope` / `Evidence`）、经 MCP 按需暴露、支持 Python + SQL 跨后端（`All-for-All`）消费的语义层。
- **四大阵营文献空白（P11–P12）**：① 数据库/数据湖派（`RIGOR` / `LEDD`）弱文档、无图文、弱验证；② 纯文本本体派（`AutoSchemaKG` / `OntoEKG`）缺底表物理分布；③ 企业融合微调派（`LOM`）重训练难增量；④ Agent 动态本体派（`EvoOntology` / `OaK`）实质占领消费期 MCP 与单模型离线刷题调 Tool（57% 演化涨幅来自 Tool 层，去标注 Gate 掉 `-11.2`，跨模型掉 `-8.8 ~ -14.5`），前端建层强依赖题库、后端上线即冻结。
- **P13 预判四大科学难点**：① 统一口径 vs 语义保真（防 Over-Merging vs Fragmentation）；② 三类冲突分型（作用域伪冲突 / 时序 `SUPERSEDES` / 事实脱节真冲突）；③ 无标注语义自证（含静默盲区识别）；④ 零题库冷启动粒度与锚点局部增量维护。

### 1.3 “我们之前的那个 Pipeline 版本”完整盘点（含真实成败教训）
| 既有资产模块 | 核心机制 | 历史实测表现 | 对方向二的直接启示 |
| :--- | :--- | :--- | :--- |
| **`SchemaRecovery` P1 + `offline_grounding.py`** | 物理表分布画像、列值域接地诊断、两道通用硬拒检（值域无字面量 / 非空基线被改空）→ 认证语义核 B4 | EvoSchema 295 题 Fresh SR `62.03%` / Hetero `63.39%`（+5/+3 净救回） | 证明物理值域接地可救回绑定错，但跨源分桶场景下“无字面量”不能盲目硬拒，需升级为“值域转换/分桶探测” |
| **`SchemaRecovery` P2/P3 + BEAVER v8 仲裁** | 可溯源轻量本体图物化 + 问题契约仲裁双候选 | BEAVER 500 题 `35.8% → 39.8%`（12 次契约覆盖、0 回退） | 稳定 ID、血缘与依赖图边可直接复用；仲裁层可保留为消费期对照 |
| **`mvp_scope_boundary`（神经符号边界学习）** | 通用 AST + 物理库 $O(N)$ 差分探针挖掘 4 类结构规则 + 物理差分反例驳斥 + 无标签门控（`CONFIRMED / REFUTED / PENDING`）+ 显式适用/排除边界 | 4 库受控 465 题：`Scoped-Ours +16/-0` vs `Unbounded +19/-94`；**但 9 库零硬编码 BIRD-History 104 题：`Scoped-Ours +0/-1`（EX `59.62% → 58.65%`）vs `Unbounded +0/-7`** | **极关键血泪教训**：事后 SQL 边界门控能有效“止血防误伤”，但如果上游候选本身就漏掉了正确口径，事后裁判永远只能 `Fixed = 0`！必须将差分反例探针**前移到建层期生成与裁决候选口径** |
| **`semantic_layer_mvp`（冷启动多模态 MVP）** | 零题库 4 步构建器（① 发现对齐 → ② 可检查形式 → ③ 区分性证据核验 → ④ 发布或挂起）+ 导出 `EvoOntology` 格式经 MCP 暴露 | 已备好 WooCommerce（10.7/10.8 公告+流程图+SQLite）与 Rill（Parquet+Q1 报表小计）24 题 + 反转箭头对照（自检全 PASS，待跑模型） | 是脱离支付领域、验证跨模态与独立报表证据前瞻泛化（`Fixed > 0`）的绝佳第一靶子 |

---

## 第 2 章　DABstep 100 题全量实证与量化错误解剖（共同事实底座）

统一基座模型：`qwen3.8-27b-fp8`（`enable_thinking=False`），评测集 [stratified_100.jsonl](file:///d:/semantic_layer/data/dabstep/tasks/stratified_100.jsonl)（Easy 18 / Hard 82，9 任务族，与 `dev_noans.jsonl` 0 重叠）。所有 6 组本地 v2 运行经严格 `analyze_results` 核验 600/600 题齐备、0 `worker_error`。

### 2.1 六组本地实测（v1 审计 vs v2 Clean-Delivery）+ `adc` 5 组同款 27B 参照

| Arm | 原生建层输入条件 | v1 Off / AudE | **v2 Official** | **v2 Audited-Ext** | v2 Hard (82) AudE (Off) | `resolve_semantics` 覆盖 | Avg Turns / Time / Prompt Tok |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`evo_py`** | 10 无答案 dev 题 + 7 全文件探查 | 28 / 37 | **35%** | **35%** | **20/82** (20) | 93% (0.95/题) | 9.34 / 73.3s / 85.1k |
| **`evo_sql`** | 同上（消费端锁死纯 DuckDB SQL） | 23 / 26 | **27%** | **26%** | 12/82 (13) | 94% (0.99/题) | 9.32 / 60.2s / 82.3k |
| **`autoschemakg_py`** | 仅 2 份文档（`manual` + `readme`） | 19 / 25 | **26%** | **26%** | 13/82 (14) | 40% (0.41/题) | 8.69 / 83.5s / 78.5k |
| **`rigor_py`** | 5 表 Schema JSON + 2 份文档 | 20 / 26 | 22% | 24% | 12/82 (11) | 46% (0.48/题) | 8.48 / 79.3s / 86.8k |
| **`direct_py`** | 无预建语义层（自由读文件+Py+SQL） | 17 / 25 | 22% | 22% | 8/82 (8) | — | 8.92 / 82.3s / 79.3k |
| **`ds_star`** | 7 文件独立 Analyzer 画像 + 4 轮多 Agent | 17 / 14 | 19% | 15% | 6/82 (6) | — | 3.55 / 136.2s / 98.3k |
| *参照 `adc::schema_only`* | *外部同款 27B 仅表结构（精确对齐同 100 题）* | — | *21%* | — | *8/82* | — | *外部开源日志参照* |
| *参照 `adc::manual_prompt`* | *直接将 `manual.md` 塞进 Prompt* | — | *29%* | — | *14/82* | — | *同上* |
| *参照 `adc::manual_resolved`* | *人工消解手册歧义* | — | *38%* | — | *25/82* | — | *同上* |
| *参照 `adc::manual_summed`* | *手册 + `DATA_NOTE`（空列表通配）+ `SUM_NOTE`（多规则累加）* | — | ***50%*** | — | ***36/82*** | — | *同上* |
| *参照 `adc::contract`* | *专家手写 30KB 完整 YAML 数据契约* | — | ***52%*** | — | ***35/82*** | — | *同上* |

- **v2 预注册主检验（`m=3`，精确 McNemar + Holm-Bonferroni + Bonett-Price 95% CI）**：
  - `evo_py` vs `direct_py`：**+13.0 pp（+17/-4）**，95% CI `[+3.87, +21.62] pp`，双边 `p=0.0072`，**Holm `p=0.0216`**（Official 与 Audited-Ext 一致；Hard `+14.63 pp`，`p=0.0118`）；
  - `autoschemakg_py` vs `direct_py`：`+4.0 pp`（Holm `p=0.9090 / 0.8479`）；`rigor_py` vs `direct_py`：`0 / +2.0 pp`（Holm `p=1.0000 / 0.8479`）。
- **6 组并集上限（Union Oracle）**：Official `50/100`（Hard `34/82`），Audited-Ext `49/100`（Hard `33/82`）；**51 题全败**。

### 2.2 九大任务族得分与全量错因分桶（v2 `Audited-Ext`）

| 任务族 (N) | `direct_py` | `ds_star` | `rigor_py` | `askg_py` | `evo_sql` | `evo_py` | v2 并集 | `adc::manual_summed` | `adc::contract` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `easy::fraud_analytics` (4) | 3 | 3 | 3 | 3 | **4** | **4** | 4 | 4 | 4 |
| `easy::general_analytics` (12) | 10 | 5 (Off 9) | 8 | 9 | 9 | 10 | 11 | 9 | 11 |
| `easy::not_applicable` (2) | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 2 |
| `hard::average_fee` (15) | 0 | 0 | 1 | 1 | 0 | **7** | 9 | **9** | 4 |
| `hard::counterfactual_aci` (6) | 0 | 0 | 0 | 0 | 0 | 0 | **0** | **3** | 1 |
| `hard::fee_delta` (12) | 1 | 2 | 2 | 0 | 1 | 2 | 3 | 3 | **6** |
| `hard::fee_ids` (16) | 3 | 0 | 2 | 4 | **5** | 4 | 10 | 5 | **7** |
| `hard::general_analytics` (22) | 4 | 4 | 7 | **8** | 6 | 7 | 11 | **12** | 10 |
| `hard::total_fees` (11) | 0 | 0 | 0 | 0 | 0 | 0 | **0** | 4 | **7** |

**错题终止状态全量拆分（Audited-Ext）**：
- `evo_py`（65 错）：`hit_turn_limit` **54（83.1%）**（含 25 题回退 `Not Applicable`、28 题错数、1 题残缺标签）｜`status=ok` 错 **11**（`average_fee` 6、`fee_ids` 1、其他 4）。
- `direct_py`（78 错）：`hit_turn_limit` **51**（24 题 `NA`）｜`status=ok` 错 **27**（`average_fee` 13、`fee_ids` 4、其他 10）。
- `rigor_py`（76 错）：`hit_turn_limit` **48**（23 题 `NA`）｜`status=ok` 错 **28**（`average_fee` 14）。
- `autoschemakg_py`（74 错）：`hit_turn_limit` **46**（23 题 `NA`）｜`status=ok` 错 **28**（`average_fee` 13）。
- `evo_sql`（74 错）：`hit_turn_limit` **58**（31 题 `NA`）｜`status=ok` 错 **16**（`average_fee` 9）。
- `ds_star`（85 错）：`exec_error` 11、`llm_error` 5（`Finalyzer` 空返回）、`ok` 误拒答 `NA` 15、`ok` 算错 54（`average_fee` 15、`fee_ids` 10、其他 29）；另 4 道 Easy 题由官方 `abs_tol=0.01` 虚高判对。

### 2.3 六项深度根因实锤（含代码审计、零标签探针实测与工程缺陷透明披露）

1. **三套建层产物的 8 大陷阱覆盖缺失**：`multi_rule_sum` 全员 `0 | 0 | 0`；`empty_list_wildcard` 为 `Evo=1 | RIGOR=0 | AutoSchemaKG=0`；`null_wildcard` 为 `Evo=9 | RIGOR=0 | AutoSchemaKG=11`；`EvoOntology` 的 `c_null_means_all` 手写列举**明确遗漏了 `is_credit` 与 `merchant_category_code`**。
2. **全部 5 道 credit `hard::average_fee` 题单因素重放（`5/5` 精确吻合至 6 位小数）**：
   - `1275` (`0.122408 → 0.120609`)、`1280` (`0.350172 → 0.344433`)、`1294` (`28.510737 → 28.299358`)、`1295` (`28.070400 → 27.325705`)、`1300` (`7.035690 → 6.869852`)——仅因遗漏 `is_credit is None` 布尔通配，5 组本地 ReAct 集体在全部 5 题上输出一模一样的错误数字，补齐后 `5/5` 精确等于金标！
3. **上游 `EvoOntology/runtime.py` 0-hop 检索断层实锤**：
   - `evo_py` 在 82 道 Hard 题中 `resolve_semantics` 返回命中：`fee_formula` `59/82`、`c_fraud_def` `51/82`、`capture_delay` `50/82`，但 **`null_wildcard` 仅 `11/82` (13.4%)、`monthly_grain` 仅 `1/82` (1.2%)**；
   - 核查源码 [runtime.py](file:///d:/semantic_layer/external/EvoOntology/evoontology/runtime/runtime.py#L270-L278) 与 [L446-L457](file:///d:/semantic_layer/external/EvoOntology/evoontology/runtime/runtime.py#L446-L457)：L273 `if isinstance(direct, Term)` 直接拒绝解析约束 ID（传入 `c_null_means_all` 返 `unresolved`）；L446–457 只返回指向单个 `term_id` 或其直接映射的 0-hop 约束，完全不沿 `relations` 展开前置依赖！
4. **零标签物理探针实测（仅读 `data/dabstep/context/`，零测试题/金标泄露）**：
   - `fees.json`（1,000 条）通配/类型扫描：`account_type` `[]=720 (72%)`、`mcc` `[]=127 (12.7%)`、`aci` `[]=112 (11.2%)`、`is_credit` `null=100 (10%)`、`intracountry` `null=561 (56.1%)` 且物理类型为 `float (1.0/0.0)` 非布尔；
   - 跨域值域失配扫描：`merchant_data.capture_delay` (`['1','2','7','immediate','manual']`) vs `fees.capture_delay` (`['3-5','<3','>5','immediate','manual']`)，未匹配值 `['1','2','7']`；
   - 真实交易 `1:N` 规则扇出扫描（2023 年第 12 天全量 395 笔交易）：单笔命中规则数分布 `{0: 175, 1: 126, 2: 71, 3: 19, 4: 3, 6: 1}` —— **23.8% 交易同时命中 2–6 条规则，44.3% 为 0 命中**（在 `task 1712` 上，累加得 `12.91` 精确等于金标，只取首条得 `9.48`）；
   - 文表分布核验（`task 68` 衍生）：按规则行无权均费（@100 EUR）`is_credit=True` `0.6108` < `False` `0.6190`；按 2023 days 1–5 真实交易加权均费（`n=2,017`）`True` `0.5384 EUR (0.6225%)` 亦低于 `False` `0.9612 EUR (1.1071%)`；且 `task 68` 原题本身考察的是“减小哪项数值可降低费率”的单调方向（金标 `monthly_fraud_level`）。
5. **上游基准瑕疵实锤**：`hard::counterfactual_aci` 全部 6 题（`2708, 2713, 2719, 2728, 2770, 2771`）金标均为单字母 `D`/`E`，但 DABstep 自身 `guidelines` 要求输出 `{card_scheme}:{fee}`。
6. **v2 并发工程缺陷透明披露**：[sandbox.py](file:///d:/semantic_layer/dabstep_eval/sandbox.py#L247-L252) 在 6 线程并发调用 `run_sql` 时，重复对进程内共享 DuckDB `DatabaseInstance` 执行 `SET lock_configuration = true`，触发 `InvalidInputException`（`evo_sql` 51 次/38 题、`direct_py` 29/22、`evo_py` 26/23、`rigor_py` 10/9、`autoschemakg_py` 9/9）。交叉核验 `evo_py` 65 错题显示：`total_fees` 8/11、`fee_ids` 10/12、`general_analytics` 13/15 均在**零锁异常**下失败（仅 `fee_delta` 6/10 明显受波及），且零锁冲突的 v1 Audited-Ext（`25/26/25/26/37`）呈现完全一致的低分平台期；但任何新实验前必须先行修复该并发锁缺陷并全量配对重跑。

---

## 第 3 章　Round 1：Antigravity 与 Codex (`gpt-6.2-astra` `max`) 各自独立诊断

> **方法纪律**：Antigravity 的 Round 1 立场书在发送给 Codex 之前独立撰写并冻结；Codex（`gpt-6.2-astra`, `reasoning_effort=max`，消耗 `17,938` tokens）仅基于客观数据简报独立生成，双方零互相锚定。

### 3.1 Antigravity 独立立场（Round 1，冻结版摘要）
1. **四层正交低分归因**：① 文档规则 × 物理编码 × `1:N` 组合语义的**文表断层**（最致命，从 `manual_prompt 29% → manual_summed 50%` 可反证 27B 并非算不动）；② `runtime.py` 0-hop 约束挂接导致的**依赖闭包断层**（`null_wildcard` 13.4%、`monthly_grain` 1.2%）；③ 声明式文本→多表胶水代码的**编译与 10 轮执行预算断层**（`evo_py` 83.1% 错题触顶）；④ 需剥离的工程与基准噪音（`lock_configuration` 并发冲突、`counterfactual_aci` 指南冲突）。
2. **对 PPT 方向二的核心校准**：PPT 原先把重点压在概念层 Over-Merging 与三类冲突分型，但在 DABstep 上最大失分头寸是**规则向物理列值域/类型/基数的精确接地与编译**；同时 `SUM_NOTE` 暴露出**物理可侦测（23.8% 交易 `1:N` 扇出）但逻辑不可自证（`SUM` vs `PRIORITY`）的静默边界**，必须走向“可辨识自动裁决 + 不可辨识最小化人工确认（HITL）”。
3. **既有 Pipeline 升级构想**：将 `offline_grounding.py` + `mvp_scope_boundary` 从事后改写 SQL 前移至建层期，构造三块紧致机制——① 跨源物理编码与扇出探针（通配扫面 + 跨域分桶对齐 + `1:N` 扇出挂起）、② 依赖闭包自动展开 + `All-for-All` 轻量可执行断言/原语、③ 无标签反例驳斥与冲突分型门控。

### 3.2 Codex（`gpt-6.2-astra`, `max`）独立立场（Round 1 完整要点还原）
- **核心立项判断**：**“批准一个窄题预研，暂缓给方向二整体 Go。”** 最值得研究的是：零题库建层时，系统能否从异构源中找出**会改变计算结果的业务口径分歧**，并判断现有证据足以裁决哪一部分（`is_credit=None` 可追到 31 条规则与精确均值；`1:N` 多匹配可追到具体交易但需独立业务依据——**两者之间的可辨识性界线，比本体有多少类节点更值得立题**）。
- **对现有方法与数据的犀利拆解**：
  1. **跨阵营不可直接做单变量归因**：`evo_py` vs `direct_py`（+13 pp，Holm `p=0.0216`）支持的是“Evo 建层+取用+执行整套配置”占优，因 `Evo` 看过 10 道无答案开发题（保留任务分布先验），`RIGOR` 仅看 Schema+2 文档，`AutoSchemaKG` 仅看 2 文档；同时 `adc::contract`（52%）与本地 `evo_py`（35%）换了消费栈，**`52−35` 不能直接充当本地语义建层的可挽回缺口**。
  2. **三条瓶颈剥离**：① 跨模型成立的语义瓶颈在于字段级适用条件安静丢失、源间对齐缺少可执行变换、以及多匹配合成策略的**证据可辨识性**（模型再强面对同构输入仍需新增证据）；② `runtime.py` 0-hop 限制把“漏写、取不出、执行错”混在一起；③ `lock_configuration` 并发冲突波及 5 组 ReAct（含 `evo_sql` 38 题），虽 v1 证实低分平台期存在，但修复后精确差值须全量配对重跑；`counterfactual_aci` 须并报 100 题主表与剔除 6 题的 94 题敏感性表。
- **对 PPT 方向二与 Go/Pivot/No-Go 门槛的严格审核**：
  - 指出 PPT 难点①（Over-Merging/Fragmentation）在当前错题中证据较弱，难点②中 `task 68` 不可混淆无权规则均值与真实交易加权统计；**PPT 真正低估的是规则的组合语义与依赖完整交付**。
  - **逐条指出交接文档三大门槛目前均缺关键分母**：① 裸跑语义错 ≥40%（`direct_py` 78 错需证实 ≥32 题，须对触顶错题做中间计算单因素重放）；② 盲建残余缺口 ≥15% 须在同一消费栈上明确定义分母（全体 100 题的 15 pp = 15 题 vs 余错 65 题的 15% = 10 题，8–15 pp 应留为未决区）；③ 抓错 ≥60% / 误杀 <15% 必须通过**独立盲审（覆盖已发布、挂起、未报警规则）**测算，不能拿异常扫描频率充当抓错率。
- **收缩后的单点可证伪方法（继承改造既有 Pipeline）**：
  - 继承 P1 值域接地（但收窄硬拒绝，仅对声明精确字面匹配/非空前提的规则硬拒）、P2/P3 血缘与依赖边、BEAVER 仲裁作对照、`mvp_scope_boundary` 的差分反例与作用域（**撤下事后 SQL 门控作为主方法**，前移至建层期并将 `Fixed` 与 `Broken` 同列主指标）、`semantic_layer_mvp` 四步闭环与 `dabstep_eval` 对称交付。
  - **四步核心机制**：① 零题库输入与有限组可执行竞争解释生成（候选生成器亦须盲审，防漏掉正确解释制造虚假确定性）→ ② 在真实数据上求区分性见证 $W_{ij} = \{g \mid h_i(g) \neq h_j(g)\}$（记录见证、受影响对象数、金额差与零匹配）→ ③ **仅凭独立证据裁决**（明确条款 / 同粒度已发布小计 / 有向流程边）发布 `accepted`，无独立证据只产 `pending` 并按影响面排序做规则级确认 → ④ 同一类型化表达编译至 Python 与 SQL 并在见证上做双后端一致性核验，通过修复后的 `resolve_semantics` 按依赖闭包交付。
  - **最小决定性实验**：① 修锁后先跑 **2×2 因子对照**（`{零题库自动规则 / 专家补全规则} × {原接口 / 完整依赖交付}`）+ `DATA_NOTE`/`SUM_NOTE` 单开与联开干预，拆出内容与交付各自贡献；② 双终点评测（固定中间程序单替换规则 vs 端到端 Agent 同题 `Fixed/Broken`）；③ 将 DABstep 100 题留在发现集，冻结规则后在 KramaBench、WooCommerce、Rill 与跨模型/双后端上做前瞻盲测。
- **Codex 向 Antigravity 抛出的 3 个尖锐问题**：
  1. 遮住 `task 1712` 金标和 `SUM_NOTE`，哪条独立证据能从 94 笔多匹配推出“必须累加”？不能的话，它算抓错、验真还是 HITL 告警？
  2. 修好锁与依赖交付后，专家规则相对零题库自动规则还剩多少净救回？若收益主要来自交付，凭什么押注建层算法？
  3. 冻结候选生成器、拿掉支付字段名后，哪个新源能证明 `Fixed > 0`（走出 BIRD-History `+0/-1`）？

---

## 第 4 章　Round 2：Antigravity 的补充实证、正面回应与三大反诘

针对 Codex Round 1 的犀利审视，Antigravity 先补做了 **3 项一手核验**（第 2.3 节：5/5 credit `average_fee` 精确重放、`task 68` 真实交易加权验证、`evo_py` 锁异常交叉统计），随后正面回应 Codex 的 3 个问题并抛出 3 个关键设计反诘：

### 4.1 对 Codex 三个问题的回应
1. **回应 Q1（`SUM_NOTE` 与 60% 门槛拆解）**：完全同意无独立证据可从底表推出 `SUM`。主张正式将 PPT 的笼统 `≥60%` 门槛拆为两个正交指标——**指标 A：可辨识错误的自动裁决精度**（Auto-Resolution Recall / False-Accept / Fixed & Broken），与 **指标 B：不可辨识分歧的精准挂起与单位确认杠杆**（`PENDING` Precision/Recall + `Fixes-per-Human-Confirmation`，1 次规则级确认撬动整族 11+ 题，而非逐题标答案）。
2. **回应 Q2（内容 vs 交付的 2×2 裁决）**：完全赞同将修锁后的 **2×2 因子实验**作为立项前第 0 号决定性实验（Experiment 0）。同时用数据指出 `EvoOntology` 本身物理缺失 `is_credit=None`（实证 5 题）、`capture_delay` 映射、`day_of_year` 月边界与 `1:N` 扇出告警，且 `RIGOR`/`AutoSchemaKG` 零题库下缺失 `[]` 通配，因此 2×2 实验无论偏向哪格都能给出硬裁决。
3. **回应 Q3（前瞻盲测证明 `Fixed > 0`）**：同意将 DABstep `stratified_100` 冻结为发现集，设计三层前瞻验证——① 48h 立刻可跑的 **`semantic_layer_mvp`（WooCommerce + Rill 24 题 + 4 视觉对照）**（用 Rill Q1 报表小计作独立客观证据自动区分 `65.57%` 加权毛利率 vs `8.70%` 算术平均，验证 `Fixed > 0, Broken = 0`）；② **`KramaBench` 干净切片**；③ **DABstep 剩余 `301` 道完全未见题 + 跨模型测试**。

### 4.2 Antigravity 向 Codex 抛出的三大反诘（核心分歧与设计博弈）
1. **反诘 1（可执行交付边界：轻卡片 vs 参数化原子原语）**：即便拿到清晰的类型化规则文本，27B 模型在 `total_fees`（8/11 无锁异常仍触顶）与 `fee_ids`（10/12 无锁异常仍触顶）上仍会在手写 50–80 行多表胶水代码中耗尽 10 轮预算。究竟应停留在**路线 A（类型化谓词卡片+依赖闭包）**，还是提供**路线 B'（经见证核验的可组合参数化原子原语/视图，如允许反事实覆写参数的 `rule_matches` / 月统计视图）**？如何避免像 `adc::contract` 那样伤害假设性查询（`average_fee 4/15`）或被审稿人批为“工程外挂”？
2. **反诘 2（零题库候选生成的冷启动悖论）**：纯固定物理探针模板会漏掉无物理空洞的文档替代口径（如 `day_of_year → 月`、欺诈金额比 vs 笔数比）；放任 LLM 自由枚举又会撑爆 `PENDING` 队列或漏边缘情况。**物理异常触发器**与**文档条款驱动的竞争假设枚举器**应如何耦合，才能零硬编码兼顾高召回与低误报？
3. **反诘 3（论文主线裁剪）**：面对 PPT 方向二原定的四大摊子（图文多模态 / Over-Merging / 三类冲突 / 无标注验证与增量），请给出顶会 Abstract 级别的**唯一核心科学主张（One-Sentence Thesis）**，写明砍掉/延后什么，并给出未来 7 天（Day 1–Day 7）最紧致的 Go / Pivot / No-Go 执行表。

---

## 第 5 章　Round 2：Codex (`gpt-6.2-astra` `max`) 深度回应与收敛裁决

> **执行记录**：模型 `gpt-6.2-astra`，`reasoning_effort=max`，消耗 **`19,328` tokens**（已于本轮结束后自动恢复至 `gpt-6-astra` + `high` 并经 `diff -u` 逐字节校验一致）。

### 5.1 对三项补充实测的逐条裁决
| 新增实测 | Codex Round 2 裁决 |
| :--- | :--- |
| **5 道 credit `average_fee` 单因素重放** | **全部接受计为已复现的单因素语义漏枚举（`5/5`）**；但强调这 5 题共享同一条规则（其中两组复用了相同规则行数），在规则级证据中只算 **1 个规则族**，端到端 `Fixed=5` 仍须交付给 Agent 后实测确认 |
| **`task 68` 真实交易加权复算** | 确认在 2023 年第 1–5 天 `SUM` 口径下 credit 组均费 `0.5384 EUR` 低于 debit 组 `0.9612 EUR`，但原题问的是保持其余条件固定时的单调方向；**`task 68` 应正式移出“已证实文档错误”证据集** |
| **锁异常与触顶交叉分解** | 接受“只修锁无法消除 `total_fees`（`8/11` 无锁异常仍触顶）与 `fee_ids`（`9/12` 无锁异常且触顶）的失败”；同时指出全部 65 错中 `54/65 (83.1%)` 触顶（其中 `38` 题无锁异常）的分母仅含错题，不能直接把 83% 当作 B′ 能救回的预测比例 |

*(注：本地已同步补齐精确分母核验：`evo_py` 全量 65 错中 54 题触顶 = Hard 51 + Easy 3，其中 **38 题零锁异常**；`hard::fee_ids` 12 错中 `hit_turn_limit ∩ 无锁异常` 精确为 **9 题**。)*

### 5.2 对三大反诘的明确裁决

#### 1. 回应反诘一（交付边界）：**选折中路线 B′，以 A 作同规则对照；交付边界定在“带键、带粒度、可重算的匹配明细”**
- **为什么不能停太早，也不能固化太早**：仅注册 `rule_matches(row, rule)` 仍迫使 Agent 手写 4 表联结与月度聚合（停太早）；直接注册求完和的 `total_fees` 视图又把尚待确认的合成政策和查询粒度写死了（固化太早）。
- **B′ 的精确三段式计算链**：
  1. **派生上下文（Derived Context）**：输入事实表、实体键、时间窗与场景参数，输出带明确粒度的商户月度统计——且必须支持区分“仅改单笔假设交易金额（沿用历史月统计）”与“改动整月总体（重算月统计）”两类反事实干预；
  2. **输出全部匹配明细（Keyed Match Detail）**：返回至少含**交易键、规则键、逐条费用、匹配重数与来源**的明细表——`fee_ids` 直接投影规则键、`average_fee` 对适用规则行取均值、`total_fees` 再显式绑定多规则合成政策后汇总；
  3. **显式绑定合成政策（Explicit Policy Binding）**：对 `12.91` vs `9.48`（须记录 `9.48` 对应的具体优先顺序）这类与现有证据均相容的冲突，系统允许执行条件分支，但正式口径严格保持 `PENDING_DECISION`。
- **A 与 B′ 共享同一份类型化规则与依赖图**：A 返回依赖闭包卡片，B′ 额外暴露同一表示编译出的可执行入口；Python/SQL 双后端对拍必须比对**中间行键、重数、空值与金额舍入**（防总额误差抵消）。
- **Experiment 0 升级为“2×2 + 桥接臂 `E+A`”（共 5 臂同栈配对）**：修锁后冻结纯零题库自动规则 `Z`、专家补全规则 `E` 与新构建器 `G`，同预算下精确剥离 4 个正交效应：
  - `E+A` vs `E+0-hop` → **依赖闭包交付收益**；
  - `E+B′` vs `E+A` → **内容与闭包相同后，可执行原语额外省下的装配成本**；
  - `E+B′` vs `Z+B′` → **现有自动建层距专家内容的真实缺口**；
  - `G+B′` vs `Z+B′` → **新算法（竞争候选 + 独立证据裁决）实际收回的缺口**（只有这一行能证明“自动建层算法有效”）。

#### 2. 回应反诘二（零题库候选生成）：**两路独立并集提名 + 槽位竞争枚举 + 有界预算 + 逻辑边界守恒**
- **两路独立提名取并集**：① 物理端扫类型、值域、空集合 `[]`/`null`、键重数、联结扇出；② 文档端逐条提取带来源定位的条款（实体、粒度、时间窗、分子/分母、合成方式）——两路按实体/派生量/粒度/版本取**并集**，因此即使物理列完全正常，“按月”和“欺诈占比（笔数比 vs 金额比）”同样拥有独立提名权。
- **有界搜索预算（跨域冻结、可测漏报）**：首轮每源最多 **32 个去重规则簇**（其中 **8 个名额专留给纯文档触发簇**，未用归还），每簇最多 **4 个候选、6 对比较**；被预算截断的簇显式登记并保留在覆盖率分母中（严禁靠截断制造虚假高召回）。
- **死守逻辑边界**：**差分见证回答“选错会不会改变结果”，独立依据回答“应当选哪一个”**。仅凭明示条款或同版本同粒度的独立小计（如 Rill 报表小计，且用于选公式的单元格与用于验收的单元格必须物理隔离！）排除竞争解释后才签发 `accepted`；相容但结果不同则挂起 `PENDING`；禁止凭“只剩一个候选”或“样本恰好相同”制造虚假确定性。
- **人工确认队列与严格评测**：按 `(政策, 作用域, 版本)` 去重，首轮每源最多送出 **Top-3** 确认请求；评估严格区分可辨识项与不可辨识项（观察到的越权签发必须为 **0**，确认杠杆用实测 `Fixed/确认数` 与 `(Fixed−Broken)/确认数` 计算，挂起在下游答题中记为未答、不预支修复数）。

#### 3. 回应反诘三（论文唯一主线裁剪与 7 天裁决表）
- **顶会 Abstract 级唯一核心主张（One-Sentence Thesis）**：
  > **面向给定版本的异构数据源，我们提出一种零题库语义编译方法，在声明的候选空间内用独立证据裁决口径分歧，将已验证规则编译为可组合原语，并为证据尚不能裁决且会改变结果的分歧生成可跨查询复用的业务确认请求。**
- **大刀阔斧裁剪（彻底告别“缝合怪”）**：
  - **主攻**：候选覆盖 + 可辨识性裁决 + 可组合原语交付（`G + B′`）；
  - **降维/收束**：流程图只作为带版本/方向的证据输入（保留 4 个视觉对照，**砍掉通用图像理解**）；Over-Merging / 碎片化降为错误归因分析；Scope 与 Temporal 收束为规则适用条件（**撤下单独的三分类任务**）；保留固定版本见证重放（**动态增量维护移出本稿**）。
- **盲测资格校正（关键纠偏！）**：
  - Rill 的 `8.70% / 65.57%` 与 WooCommerce 的 `checkout-draft` 已进入双方设计讨论，现有 24 题适合作为**机制对照**；**真正的前瞻跨源盲测必须落在预先封存、双方未见的 `KramaBench` 切片**；
  - DABstep 留出集精确按集合差计算：本地已实测核验 `golded_401 (401) − stratified_100 (100) − dev_10 (其中 6 题在 golded_401 内)` = **精确 `295` 道完全未见留出题**（检验同源新题泛化）。

---

## 第 6 章　Antigravity × Codex 最终联合综合方案与 7 天执行剧本

> 本章将双方两轮独立分析与交锋结果收敛为**可直接指导编码与实验的统一方案**，并在第 6.4 节明列留给人类研究者最终拍板的 3 个关键判断点。

### 6.1 既有 Pipeline → 新一代架构演进总图

```mermaid
flowchart TD
    subgraph IN["异构原始资产（零题库冷启动，隔离测试集与外部注释）"]
        T1["关系表 / CSV / JSON<br/>(Schema + 真实行分布)"]
        T2["业务制度 / 规则文档<br/>(条款 + 版本公告)"]
        T3["独立辅助证据<br/>(已发布报表小计 / 有向流程图边)"]
    end

    subgraph G["Stage 1-3: 证据可辨识语义编译器 G（继承改造既有 Pipeline）"]
        P1["两路并集提名<br/>物理探针(继承 P1+generic_miner)<br/>∪ 文档条款槽位提取(32簇/8文档配额)"]
        P2["有限竞争候选生成<br/>(每簇 ≤4 候选 / ≤6 对, 绑定作用域与版本)"]
        P3["真实数据差分见证 W_ij<br/>(继承 symbolic_refuter 前移至建层期)"]
        P4{"独立证据裁决门控<br/>(继承 semantic_layer_mvp + Scope Gate)"}
        P1 --> P2 --> P3 --> P4
    end

    subgraph STORE["冻结语义层产物（统一类型化规则 + 依赖 DAG + 溯源证据）"]
        ACC["accepted 规则<br/>(100% 可追溯独立依据)"]
        PEND["PENDING_DECISION 队列<br/>(Top-3 按影响面排序,<br/>支持规则级 1 次业务确认复用)"]
    end

    subgraph DELIV["Stage 4: 双模对称交付（修复 0-hop 限制 + All-for-All）"]
        A["对照交付 A: 依赖闭包类型化卡片<br/>(修复 runtime.py 约束 ID + 传递依赖)"]
        B["主交付 B′: 带键可重算匹配明细原语<br/>(派生上下文 → 全部匹配明细 → 显式政策绑定)<br/>Python/SQL 中间明细对拍校验"]
    end

    T1 & T2 & T3 --> P1
    P4 -- "独立证据唯一排除竞争项" --> ACC
    P4 -- "均相容且 W_ij 非空" --> PEND
    PEND -. "可选最小化规则级确认" .-> ACC
    ACC --> A & B
```

### 6.2 从“之前的 Pipeline 版本”与 PPT 方向二继承 / 升级 / 砍掉清单

| 资产来源 | 模块/主题 | 处置决议 | 原因与证据 |
| :--- | :--- | :---: | :--- |
| **`SchemaRecovery` P1** | `offline_grounding` 物理画像与值域接地 | **继承并升级** | 保留列值域/类型探测，收窄硬拒绝条件（非匹配字面量改为触发分桶/变换候选） |
| **`SchemaRecovery` P2/P3** | 稳定对象 ID、溯源血缘与依赖边 | **直接复用** | 支撑 `resolve_semantics` 的传递依赖闭包展开 |
| **`mvp_scope_boundary`** | 物理差分反例 $W_{ij}$ + 作用域/挂起门控 | **前移重构** | 撤下事后单条 SQL 门控（BIRD-History `Fixed=0`），前移到建层期区分竞争规则候选 |
| **`semantic_layer_mvp`** | 零题库 4 步构建闭环 + 24 题/4 视觉对照 | **直接继承** | 作为机制对照试验场与统一证据接口原型 |
| **`dabstep_eval`** | 隔离沙箱 + 审计评分器 + 对称 MCP | **修 Bug 后继承** | 先 1 行修复 `sandbox.py` 并发 DuckDB `lock_configuration` 冲突，再修复 `runtime.py` 0-hop 限制 |
| **PPT 方向二原设** | 通用图像 VLM 读图 / 单独冲突三分类 / 动态增量维护 | **本稿明确砍掉/延后** | 避免“缝合怪”；流程图收束为带方向证据源，Scope/Temporal 收束进规则作用域，增量维护留后续工作 |

### 6.3 写死在开盲前的 7 天 Go / Pivot / No-Go 执行路线图（双方完全收敛版）

| 日期 | 核心交付任务 | 预先冻结的量化验收门槛 |
| :--- | :--- | :--- |
| **Day 1** | ① 1 行修复 `sandbox.py` 并发 DuckDB `lock_configuration` 冲突（原并发重放 3 次，锁异常 = 0，确定性工具输出与串行一致）；② 封存 DABstep 精确留出集（**295 题** `golded_401 − stratified_100 − dev_10`）、未见 `KramaBench` 切片、规则盲审表与模型配置 | 并发锁异常 `0/3` 次；留出集与发现集 ID 严格 `0` 重叠 |
| **Day 2** | 在冻结的 DABstep `stratified_100` 上运行 **Experiment 0（5 臂配对：`Z+0-hop`, `Z+B′`, `E+0-hop`, `E+A`, `E+B′`）**，精确拆出内容缺口（`E−Z`）、依赖闭包收益（`A−0-hop`）与可执行原语收益（`B′−A`）；并行在 `semantic_layer_mvp`（24+4）跑通基线 | 交出全部 5 臂同题配对表（含 100 题主表与去 `counterfactual_aci` 6 题的 94 题敏感性表）；若收益集中在 `A−0-hop`，立刻下调 B′ 开发权重 |
| **Day 3** | 冻结新构建器 `G` 的槽位语法、两路并集提名预算（32 簇 / 8 纯文档配额 / ≤4 候选 / ≤6 对）、独立证据签发规则与 `B′` Python/SQL 编译器 | 已签发争议规则 **100% 可追溯到独立依据**；所有差分见证上 Python/SQL 中间明细（键/重数/空值/舍入）一致；移除唯一依据后自动退回 `PENDING` |
| **Day 4** | 在 `semantic_layer_mvp`（WooCommerce + Rill）对比 `G+B′` vs `Z+B′`（严格隔离“选公式单元格”与“验收单元格”） | 24 题机制对照满足 **`Fixed ≥ 1, Broken = 0`**；4 个视觉对照 **4/4 命中预期** |
| **Day 5** | 在预先封存、双方完全未见的 **`KramaBench` 干净切片**上一次性开盲测试（含规则级独立盲审） | 规则级：正确候选召回 **≥90%**、可辨识自动裁决召回 **≥60%**、`PENDING` P/R 各 **≥80%**、**越权签发 = 0**（单类不足 10 独立规则实例仅报分子/分母、记证据不足） |
| **Day 6** | 在 DABstep **295 题精确留出集**上运行 `G+B′` vs `Z+B′`（组合查询子集补跑 `G+A`），并做单换建层模型、单换消费模型跨模型测试 | 输出完整配对计数、全题触顶率、反事实子集退化数、以及真实规则级确认前后的 `Fixed / Broken` 与确认杠杆 |
| **Day 7** | 按硬门槛拍板 **Go / Pivot / No-Go** | • **Go（建层主线）**：`G+B′` 相对 `Z+B′` 在 DABstep 295 留出集净增 **≥10 pp**，且在未见非支付源取得 **`Fixed > 0, Broken = 0`** 并通过裁决门槛；<br>• **Pivot（交付主线）**：建层未过线，但同内容 `B′−A` 在组合查询净增 **≥10 pp**（或准确率持平、反事实 `Broken=0` 且全题触顶率降 **≥15 pp**），或仅 `A−0-hop` 过线则收缩为依赖闭包交付；<br>• **No-Go / 暂缓**：盲测覆盖充足下建层与交付均未过线，或仍存在静默越权签发 |

### 6.4 留给人类研究者最终综合拍板的 3 个决策点
虽然 Antigravity 与 Codex 在核心诊断、方法架构与实验纪律上已高度收敛，以下 **3 个战略取舍**需由你结合课题周期与导师期望最终拍板：
1. **Day 2 实验顺序优先级**：是否先花半天修好 `sandbox.py` 并发锁并跑出 **Experiment 0（5 臂配对表）** 作为硬罗盘，再决定投入多少工程力在 `B′` 可执行原语编译上？（双方强烈推荐：**是**，防止白做重编译结果发现主要收益来自 `A` 依赖闭包。）
2. **DABstep 295 留出集 vs `KramaBench` 切片的人力分配**：`KramaBench` 需先与志年核对剔除 stdout/评分器噪音后的干净切片（否则盲测会被工程噪音污染）；建议 Day 1 同步向志年要干净切片清单，避免 Day 5 卡壳。
3. **Go 门槛的尺度微调**：Codex 将 `Go 建层主线` 的 DABstep 295 留出集净增门槛定在 **`≥10 pp`**（且未见非支付源 `Fixed > 0, Broken = 0`），这与原交接文档“15% 残余缺口”高度呼应且更严苛；你可根据目标投递档位（SIGMOD/VLDB/ICLR 主会 vs Workshop）确认是否维持 `10 pp` 或调整至 `8 pp`。

---

## 第 7 章　双模型协作过程与配置恢复审计记录

- **Codex 模型切换与恢复核验**：
  - 讨论前将远端 `/home/aizoo/.codex/config.toml` 从 `gpt-6-astra` (`high`) 临时切换为 **`gpt-6.2-astra` (`max`)**，原配置备份至 `/tmp/codex_config_backup_20261203.toml`；
  - Round 1 独立诊断消耗 **`17,938` tokens**；Round 2 深度交锋消耗 **`19,328` tokens**；
  - Round 2 结束后脚本已自动恢复 `/home/aizoo/.codex/config.toml`，经复查确认：`model = "gpt-6-astra"`、`model_reasoning_effort = "high"`、`DIFF_CLEAN: 0 bytes`、`EXACT_MATCH_BACKUP: True`。
- **讨论后实时 Codex 额度（`2026-12-03 15:32 CST` 实测）**：
  - 7 天周限额：已用 **26%** / 剩余 **74%**（重置时间：`2026-12-09 16:53:42 CST`）
  - Credits 余额：`30,096.90`｜免费重置券：`1` 张


