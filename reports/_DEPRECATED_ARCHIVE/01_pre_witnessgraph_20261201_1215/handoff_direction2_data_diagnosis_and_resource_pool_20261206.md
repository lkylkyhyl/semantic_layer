# 方向二（自动语义层）阶段性交接文档：实验数据、讨论结论与完整资源池

> **交接日期**：2026-12-06  
> **适用对象**：课题组接手成员、后续实验与论文撰写、或新开对话快速恢复上下文  
> **核心目标**：紧扣**“设计更好的离线自动构建语义层算法 $\mathcal{S}=\mathcal{A}(D,E)$”**，完整沉淀截至当前的所有一手实验数据、深度诊断结论（含 6 位小数逐题取证与纠偏）、主备研究路线及全量本地/远端资产索引。

---

## 一、项目定位与当前进度一页速览

1. **数据集是什么形态（避免概念误解）**
   - 主测 **DABstep** 和辅证 **KramaBench** **既不是选择题，也不是纯 Text-to-SQL**，而是**数据湖实战分析填空题**：输入多份异构文件（CSV / JSON / Excel / GPKG / Markdown 手册）+ 1 道英文自然语言业务问题，模型需自行调用工具写 Python/SQL 算答案，最后只提交一个精确值（2/6 位小数、逗号分隔列表、单值代码等），**只判最终答案是否精确匹配**，算错小数点后几位或漏 1 个 ID 整题 0 分。
2. **截至目前已完成的工作**
   - **工程底座定型（`r4`）**：修复了 DuckDB 并发锁冲突与 Python 沙盒隔离（通过 19/19 单测 + 12 并发 600 次压测 + Codex 4 轮代码审校 `VERDICT: PASS`），`HARNESS_VERSION = "v2_clean_delivery_20261203_r4"`。
   - **DABstep 200 题全量实测**：完成 Batch 1 (`r3`, 100 题) + 多样性无锁 Batch 2 (`r4`, 100 题，0/600 锁冲突，100% 覆盖 27/27 Hard 子模板)，合计本地 6 臂 **1,200 次运行**，并对齐了外部 `agentic-data-contracts`（简称 `adc`）仓库在**同一批 200 题 + 同一款 `qwen3.8-27b`** 上的全部对照臂（以及强模型对照）。
   - **KramaBench 104 题严格盲审**：由 Codex `gpt-6.2-sol (max)` 在不看分数的情况下逐题审完 6 域 104 题，筛出 **T1 黄金核心 10 题 / 题干纯净 23 题**，并与现有 Arm 1（裸考）vs Arm 2（EvoOntology）成绩交叉对齐。
   - **两对 Antigravity × Codex (`gpt-6.2-astra`, `max`) 深度讨论 + 本地 6 位小数逐题取证**：彻底理清了“差距在哪”“4 个锅各自占比”“5 道铁证原题”“离线建层主线 vs 查询期语义合成验真备选”。
   - **组会汇报 PPTX 已生成**：扩展为 8 页可编辑瑞士极简风 PPTX（0 Error / 0 Warning，附 8 页完整演讲备注）。

---

## 二、一手实验数据总账

### 2.1 DABstep 401 题严格切分与口径红线
- **切分（零重叠）**：
  - Batch 1 (`r3`)：`100 题`（18 Easy / 82 Hard，旧沙盒存在 101 题次锁冲突）
  - Batch 2 (`r4`)：`100 题`（16 Easy / 84 Hard，**0/600 锁冲突**，零 `llm_error` / 零 `worker_error`）
  - **永久封存盲测集**：`195 题`（`heldout_195_frozen.jsonl` —— **严禁任何开发、看题、调参触碰！**）
  - 排除官方 `dev` 交集：`6 题`
- **统一本地评测配置**：`qwen3.8-27b-fp8`（`enable_thinking=False`，`max_turns=10`），双口径并报 **审计口径 (`Audited-Ext`) / 官方口径 (`Official`)**。
- **🚨 状态守卫红线（`task_id=2521`）**：该题官方合法金标为空串 `""`，Batch 2 中仅 `ds_star` 因 `status=llm_error` 吐出空串被误计 +1 分（其余 5 臂均为 `False` 且全程 0 `llm_error`）。所有正式统计均取扣回该题后的状态守卫值（`ds_star` B2 `19%` / Pooled `17.0%`）。

### 2.2 DABstep 200 题总榜（同款 `qwen3.8-27b`，本地 6 臂 vs 外部 `adc` 单臂实测）

| 阵营 / 评测臂 | 构建方式 / 论文出处 | B1 `r3` (100) | B2 `r4` 无锁 (100) | **Pooled 200** | 10 轮内答对 | 核心说明 |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| 本地 `ds_star`（守卫后） | Google/KAIST 多步规划反思 (arXiv:2509.21825) | 15.0% | 19.0% | **17.0% (34)** | 17.0% | 4 轮闭环架构；exec21 / llm15 |
| 本地 `direct_py` | 无语义层裸跑（Py+SQL） | 22.0% | 26.0% | **24.0% (48)** | 24.0% | 裸跑基线 |
| 本地 `rigor_py` | RIGOR 表结构+文档自动建 OWL (ISWC 2026) | 24.0% | 27.0% | **25.5% (51)** | 25.5% | 仅比裸跑 +1.5 pp (Holm p=0.678) |
| 本地 `autoschemakg_py` | AutoSchemaKG 纯文档建 KG (arXiv:2505.23628) | 26.0% | 31.0% | **28.5% (57)** | 28.5% | +4.5 pp (Holm p=0.272) |
| 本地 `evo_sql` | EvoOntology 探查建层 + SQL (arXiv:2609.15779) | 26.0% | 31.0% | **28.5% (57)** | 28.5% | 无锁 B2 与 `evo_py` 打平 |
| 本地 `evo_py`（最强自动层） | EvoOntology 探查建层 + Python | 35.0% | 31.0% | **33.0% (66)** | 33.0% | vs `direct_py` +9.0 pp (Holm **0.0237**)；但 B2 独立检验三组 31% 打平 (p=0.905) |
| *本地 6 臂并集 / 6 臂全败* | *事后统计参考* | *49 / 51* | *48 / 52* | ***48.5% (97) / 103 败*** | — | *去指南冲突 188 题上 `evo_py` 35.1%* |
| 外部 `adc::schema_only` | 仅表结构（外部栈，允许最多 42 轮） | 21.0% | 21.0% | **21.0% (42)** | 20.0% | 外部栈裸表基线 |
| 外部 `adc::contract_hollow` | 完整契约壳但挖空语义规则 | — | — | **18.5% (37)** | 18.0% | 验证纯结构壳不提分，微降 2.5% |
| 外部 `adc::manual_prompt` | 原始 `manual.md` 全文贴进 Prompt | 29.0% | 33.0% | **30.0%–31.0% (60–62)** | 25.5% | **现有自动建层（25.5%–33%）几乎只等于直塞原始手册！** |
| 外部 `adc::manual_resolved` | 原手册 + 末尾加 **4 句 `DATA_NOTE`**（`[]`=通配） | 38.0% | 40.0% | **39.0% (78)** | 31.5% | 光加 4 句话净增 **+8 pp** |
| 外部 `adc::contract` | 专家手写 30KB YAML 契约（工具按需查） | 52.0% | 50.0% | **49.5%–51.0% (99–102)** | **41.5%–45.0%** | 多表组合极强，但假设均费暴跌 |
| 外部 `adc::manual_summed` | `manual_resolved` + 末尾加 **3 句 `SUM_NOTE`**（1:N累加） | 50.0% | 58.0% | **54.0% (108)** | 36.5%–40.0% | 仅原始手册 + **7 句话**即净增 **+23 pp**（3 次重跑 52.5%–58.0%） |
| 外部 `adc::contract_noted` | 专家契约 + 补齐上述 7 句说明（工具查） | — | — | **61.0%–62.0% (122–124)** | **60.5%** | **同款 27B 10 轮内最强实测单臂！** |
| 外部 `adc::contract_plain_text` | 契约正文内联上述 7 句说明（全贴上下文） | — | — | **62.0% (124)** | 54.5% | **同款 27B 最高单臂实测**（注：不靠并集） |
| 强模型参照 `gpt-6-sol` / `gpt-6-luna` | `contract` / `contract_text_noted`（同批 200 题） | — | — | **80.0% / 83.5% (160 / 167)** | — | 证明 200 题远未到数据集上限（剔除 12 冲突题，理论可解上限 188/200 = **94.0%**） |

### 2.3 按任务复杂度 5 层断崖与全败 103 题可追回账单

| 通用任务复杂度分层（对应第 3 页任务族） | 题数 | `evo_py` | `manual_summed` | `contract` | 核心规律 |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **A. 简单单表聚合**（3 个 `easy` 族） | 34 | 79.4% (27) | 85.3% (29) | 88.2% (30) | 差距极小（2–3 题），不是主战场 |
| **B. 静态/假设规则匹配**（`hard::average_fee`） | 30 | 36.7% (11) | **53.3% (16)** | **20.0% (6) ↓** | **`contract` 反跌 -10 题**（详见 §3.3 实题纠偏） |
| **C. 多表+时间粒度+规则组合**（`fee_ids 32 + fee_delta 24 + total_fees 23`） | **79** | **16.5% (13)** | 40.5% (32) | **51.9% (41)** | **最大断崖（占总差距一半以上）**；`total_fees` 本地 6 臂全 **0/23** |
| **D. 开放多表复杂分析**（`hard::general_analytics`） | 45 | 33.3% (15) | **53.3% (24)** | 46.7% (21) | 需灵活清晰业务定义 |
| **E. 上游指南冲突**（`hard::counterfactual_aci`） | 12 | 0.0% (0) | 58.3% (7) | 33.3% (4) | 基准指南与金标打架，单独列敏感性 |

- **本地 6 臂全败 103 题可追回分解**：人工标准层可救活 **55 题**（双方共同未解 **48 题 = 24%**）；剔除 8 道指南冲突题后剩余 **47 道非 CF 追赶题**，其中 **`29/47 (61.7%)`** 可由原始表与文档直接补足规则或交付，另 **`18/47 (38.3%)`** 全部属于 `hard::total_fees`，**共享 1 条原始文档未写明的多规则归并口径**（离线检出分歧 + 1 次源级业务确认即可成片释放）。

### 2.4 KramaBench 104 题盲审交叉数据（跨领域辅证）
- **104 题盲审分布**：T1 黄金核心 **10 题** · T2 可审计/微瑕 **46 题**（含 9 题干纯净 + 4 单表对照）· T3 建模 **3 题** · T4 不可严谨审计 **45 题**；**76/104 题带 `underspecified_query_spec`（口径欠定义）**。
- **Arm 1（裸考）→ Arm 2（EvoOntology 零题库建层）**：
  - T1 黄金 10 题：`60.0% → 80.0%`（`+20.0 pp`，`+2 救活 / 0 带偏`，McNemar `p=0.50`）
  - 高价值纯净 19 题：`52.6% → 73.7%`（`+21.1 pp`，`+4 / 0`，`p=0.125`）
  - 全部题干纯净 23 题：`56.5% → 73.9%`（`+17.4 pp`，`+4 / 0`；剩余 6 道双败卡在对数还原 `2**x`、2025 残年截断、多行表头清洗、患者去重）
  - 全量 93 客观题：`40.8% → 47.0%`（`+6.2 pp`，**`+11 救活 / -4 带偏`** —— 带偏集中出现在欠定义题上）。

---

## 三、核心诊断结论与实题取证（含关键纠偏）

### 3.1 “漏建 vs 没检索出来 vs 证据全在但模型丢解 vs 噪声太多”四锅精准拆账
直接回答最核心的归因分叉——**“塞噪声太多”已被实测证伪，真正卡脖子的是前三项连环叠加（1 > 2 > 3）**：

1. **第一大锅：证据压根漏建 / 没进语义层（漏解）**
   - 直接核查 `EvoOntology` 的 [constraints.json](file:///d:/semantic_layer/runs/dabstep_evo_store/versions/ontology_v0/constraints.json)：① 完全没建 `1:N 多规则累加`（致 `total_fees` 0/23）；② `c_null_means_all`（L35）唯独漏列了 `is_credit`（致 10 道信用卡均费题 0/10）；③ `c_capture_delay_cost`（L187）没写商户表数字 `"1"/"2"/"7"` 如何映射到费率表区间 `'<3'/'3-5'/'>5'`。`RIGOR` 的 OWL 中这 4 条全为缺失。
   - 外部 `adc` 对照：原始 `manual.md` **全文贴进上下文（零检索）**仅 `30–31%`，只加 7 句漏写的数据规则（`DATA_NOTE` + `SUM_NOTE`）直跳 **`54.0%`（+23 pp）**。
2. **第二大锅：所有证据都在上下文里，但 27B 自己写错代码 / 10 轮触顶把解丢了**
   - 同份全证据全贴上下文：`gpt-6-luna`（`contract_text_noted`）答对 **`167/200 (83.5%)`**，而 `qwen3.8-27b`（`contract_plain_text`）答对 **`124/200 (62.0%)`** —— 逐题比对有 **`51/200 题（25.5%）`** 证据 100% 在上下文中但 27B 自己丢解。
   - 同样在 `qwen3.8-27b` 上，纯文字手册（`manual_summed`）**10 轮内仅 `40.0%`**（靠放宽到 10 轮以上慢慢调试才到 `54.0%`）；而换成带现成 SQL 模板的 `contract_noted`，**10 轮内就能答对 `60.5%`（121/200）**。说明语义层如果提供结构化算子/模板，能极大缓解 27B 在短轮数下“懂规则但写错多表代码”的损耗。
3. **第三大锅：证据建进了语义层，但检索没查出来（依赖断链）**
   - `EvoOntology` 的 `constraints.json` 里明明建了 `c_monthly_grain` 和 `c_list_membership`（`empty list = all`），但 Batch 2 100 题里模型 97 题调了 228 次语义检索，仅分别召回 **26 次 / 9 次**（因为题面问“第 200 天费率 ID”，字面不含 `monthly` 触发词，单跳关键词检索抓不到）。
   - 反观 `adc` 结构化契约：做好结构组织后，按需工具检索（`contract_noted` `62.0%`，10 轮内 `60.5%`）不输整份全贴（`contract_plain_text` `62.0%`，10 轮内 `54.5%`），10 轮内还更快更省 token（9.5 万 vs 19.4 万）。
4. **第四个怀疑：“是不是塞的噪声太多？”——实测证伪（非主因）**
   - `adc` 专门给 `qwen3.8-27b` 跑过噪声压力测试（`exp5e-scale-qwen` / `exp6-qwen`）：拼入多倍无关数据集手册/契约，把输入从 7 万拉爆到 **32 万～93 万 tokens**，27B 在 60 题测试集上准确率依然保持 **`96.7%–100%`**；空壳契约 `contract_hollow`（18.5%）对比裸表 `schema_only`（21.0%）仅差 2.5%。

### 3.2 跨数据集四阶段泛化瓶颈排序（人话总结）
- **核心病根浓缩成一句话**：**漏规则（没挖到表文交叉计算规则 + 放得太散搜不全）+ 瞎猜乱写死（不拿真实数据对账 + 没依据或单场景模板硬写死）**。
- **攻关优先级**：**阶段 2（拿真实数据反证假设 + 分清证据确定性，5/5）> 阶段 1（把表和文档对着看，专挖改变算数的计算规则，4/5）> 阶段 3（按依赖链打包 + 结构化算子交付，3/5）> 阶段 4（固定轮数剥离执行边界，2/5）**。

### 3.3 五道实题铁证与重要纠偏记录（已核至小数点后第 6 位）

| 论证点 | 具体实题 | 实测铁证（错答 vs 金标） |
| :--- | :--- | :--- |
| **多规则命中（23.8%）需累加** | `DABstep tid=1728`（Golfclub 第 365 天总费） | 当天仅 **35 笔交易**却命中 **65 个 `(交易, 规则)` 对**（17 条规则），累加得 **`49.010996 → 49.01`**；本地 6 组全错，`manual_summed` 精确答出 `49.01`。 |
| **空值 `is_credit=null`（10%）漏检** | `DABstep tid=1292`（信用卡 TransactPlus 1000€ 均费） | 本地 5 组 ReAct **一字不差全算出同一个错数 `5.714397`**（漏了 100 条 `is_credit=null`）；金标 & `manual_summed` = **`5.580200`**（全库 10/10 信用卡均费题复现）。 |
| **`capture_delay` 数字 vs 区间 0% 匹配** | `DABstep tid=1684`（Belles `'1'`）、`tid=2551`（Rafa_AI `'7'`） | `rigor_py` 在 `tid=1684` 打印 `matched fee IDs: []` → 答 `Not Applicable`（金标 `64, 381, 454, 473, 572, 813`）；`autoschemakg_py` 在 `tid=2551` 打印 `No fee rule with capture_delay '7'` → 答 `0.000000`（金标 `15615.997106`）。 |
| **KramaBench 欠定义写死带偏（Broken=4）** | `archeology-hard-7`、`biomedical-hard-3` 等 4 题 | `archeology-hard-7`（`1→0`）：题面未定义 `0.1` 度空间距离算法与边界包含；`biomedical-hard-3`（`1→0`）：母子题入组队列过滤口径分歧。另 2 题为 `astronomy-easy-3`、`wildfire-hard-16`。 |
| **🚨 `adc::contract` 在 `average_fee` 暴跌真因（已纠偏！）** | `DABstep tid=1308 / 1343 / 1615 / 1674` | `tid=1308`：含空列表通配（47 条）= **`0.123468`**（金标），丢通配只剩 3 条 = **`0.118667`**（`contract` 实测精确吻合 6 位小数！）；`tid=1343`（86 条 `0.345407` vs 5 条 `0.294000`）、`tid=1615`（218 条 `23.733459` vs 22 条 `25.613732`）、`tid=1674`（159 条 `6.858070` vs 14 条 `7.642186`）全部精确吻合 6 位小数！ |

> **🚨 关键纠偏说明（后续写论文与修订 PPT 必须同步修正）**：  
> 早期讨论及当前版 PPT（`171358.pptx` 第 7、8 页）中曾把 `adc::contract` 在 `average_fee` 暴跌归因为“把商户默认参数锁死伤假设题”。经 6 位小数实题核验及核对 [semantic.yml](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/contract/semantic.yml) 与 [dabstep.py](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/dce/benchmarks/dabstep.py#L80-L85) 证实：**真实原因是 `contract` 把“空列表/空值 = 通配”绑死在了 `payments JOIN merchant_data JOIN fees` 的真实交易多表联结模板里**；遇到不查交易表、只查 `fees` 表的单表假设均费题时，模型套不进多表模板、自己写单表过滤把全部空列表通配规则都丢了！——这依然指向**规则不能只绑死在单一场景模板里，必须独立抽象并可跨查询复用**，但归因现已完全精准无误。

---

## 四、下一步研究路线与立即可执行动作

### 4.1 两条收敛路线（主线明确 + 备选留档）
1. **主攻路线（纯离线自动建语义层算法 $\mathcal{S}=\mathcal{A}(D,E)$）**
   - 核心升级：告别按数据集手写几个探针补丁，升级为**通用离线三步闭环**：
     1. **表文交叉候选发现**（升级 `SchemaRecovery`）：专挖改变算数的 5 类通用规则（物理读表清洗、两表值域映射、空值/空列表通配、时间/实体聚合粒度、1:N 规则合并）；
     2. **真实数据反例验真 + 双轴标定**（升级 `mvp_scope_boundary`）：对每条候选提出竞争解释并在真实记录上运行、留存分离反例行；独立标定**证据确定性**（`confirmed / scoped_confirmed / pending_competing`，缺依据绝不盲目写死）与**适用/可覆写属性**（规则既独立作用于单表/假设查询，又能编入多表联结）；
     3. **依赖闭包与双视图编译**（升级 `EvoOntology` MCP 交付）：离线展开传递依赖链打包交付，由同一 8 字段规则节点同步产出**闭包说明文本 + 带显式参数结构化算子/SQL 片段**，一次解决“漏召回（③）”与“27B 10 轮写错复杂代码（②）”。
2. **备选延展方向（Codex 提出的查询期“带部分识别的语义合成验真”）**
   - 偏数据库顶会（VLDB/SIGMOD）查询理论视角：面向单条查询在限定算子空间内搜索全部合法程序——答案一致签发可复验 `AUTO` 证书（“程序不唯一但答案可唯一”）、出现分叉则输出双程序+数据反例触发单次源级确认（`PENDING_DECISION`）、缺来源/超时单记 `SYSTEM_INCOMPLETE`，用固定错误风险下的安全覆盖率评测。当前保留作后续在线安全验真延展模块。

### 4.2 最小三步先导实验 & 近期最高优先级待办
1. **待办 0（可选，汇报前精修 PPT）**：基于今天的新核实，将现有 8 页 PPT 的 P02–P08 做一次“去黑话大白话精修 + 修正 `adc::contract` 6 位小数真因 + 可选替换 P02 英文臂名”。
2. **待办 1（统一无锁口径）**：用 `r4` 无锁沙盒重跑 DABstep Batch 1 六臂（600 次，约 2h），彻底消除 Batch 1 的 101 题次旧锁历史干扰，形成全量无锁 200 题主表。
3. **待办 2（最小 3 步先导量差实验，先量准再大开发）**：
   - **Step 1（量阶段 1 发现漏率）**：审者仅凭 $(D,E)$ 盲建参考规则清单并封存，比对 RIGOR / AutoSchemaKG / EvoOntology 原生产物与原型候选；
   - **Step 2（量阶段 2 验真精度）**：固定同一候选池，对比直写 $V_0$ 与反证双轴标定 $V_1$，测已确认精确率、未决误固化率、以及 `total_fees` 经 1 次源级确认的实测救回率（$k/18$）；
   - **Step 3（拆阶段 3 交付与阶段 4 轮数）**：统一 `r4` + `qwen3.8-27b-fp8`，跑 `单跳文本 / 闭包文本 / 闭包双视图 × 10 轮 / 长轮数(30)` 配对对照，测差距追回率与 `Fixed / Broken`。
4. **绝对红线**：`heldout_195_frozen.jsonl` 在最终冻结盲测前**全程零触碰**；`external/` 下游仓库**只读不改**。

---

## 五、完整资源池（Asset & Resource Pool）

### 5.1 数据集与切分池（`d:\semantic_layer\data\dabstep\`）
| 资产 | 路径 | 规模 / 状态 / 用途 |
| :--- | :--- | :--- |
| 原始数据湖 7 文件 | [data/dabstep/context/](file:///d:/semantic_layer/data/dabstep/context) | `payments.csv` (23.6MB), `fees.json` (531KB), `merchant_data.json`, `merchant_category_codes.csv`, `acquirer_countries.csv`, `manual.md`, `payments-readme.md` |
| 全量 401 金标题 | [golded_401.jsonl](file:///d:/semantic_layer/data/dabstep/tasks/golded_401.jsonl) | 401 题总池与 [golds_401.json](file:///d:/semantic_layer/data/dabstep/tasks/golds_401.json) |
| Batch 1 (100 题) | [stratified_100.jsonl](file:///d:/semantic_layer/data/dabstep/tasks/stratified_100.jsonl) | 18 Easy / 82 Hard（旧 `r3` 已跑，待 `r4` 无锁复跑） |
| Batch 2 (100 题) | [stratified_100_batch2_diverse.jsonl](file:///d:/semantic_layer/data/dabstep/tasks/stratified_100_batch2_diverse.jsonl) | 16 Easy / 84 Hard，27/27 Hard 模板全覆盖；抽样清单见 [manifest.json](file:///d:/semantic_layer/data/dabstep/tasks/stratified_100_batch2_diverse.manifest.json) |
| **🔒 永久封存盲测集** | [heldout_195_frozen.jsonl](file:///d:/semantic_layer/data/dabstep/tasks/heldout_195_frozen.jsonl) | **195 题，永久冻结，严禁任何开发期触碰** |
| 官方 Dev 排除集 | [dev.jsonl](file:///d:/semantic_layer/data/dabstep/tasks/dev.jsonl) | 与 401 题交集 6 题已排除 |

### 5.2 本地评测框架与沙盒代码池（`d:\semantic_layer\dabstep_eval\`）
| 文件 | 核心职责 |
| :--- | :--- |
| [sandbox.py](file:///d:/semantic_layer/dabstep_eval/sandbox.py) | `r4` 原子 DuckDB 并发无锁执行 + 纯 C-builtin 隔离 Python 沙盒（Codex PASS） |
| [agents.py](file:///d:/semantic_layer/dabstep_eval/agents.py) | 6 臂统一 ReAct / DS-STAR 执行器（`HARNESS_VERSION = "v2_clean_delivery_20261203_r4"`） |
| [run_eval.py](file:///d:/semantic_layer/dabstep_eval/run_eval.py) | 批量并发评测入口 |
| [scorer.py](file:///d:/semantic_layer/dabstep_eval/scorer.py) / [analyze_results.py](file:///d:/semantic_layer/dabstep_eval/analyze_results.py) / [regrade_audit.py](file:///d:/semantic_layer/dabstep_eval/regrade_audit.py) | 双口径（`Official` / `Audited-Ext`）评分、配对统计检验与离线复核 |
| [baseline_layers.py](file:///d:/semantic_layer/dabstep_eval/baseline_layers.py) | 统一 `browse_semantics` / `resolve_semantics` 接口适配层 |
| [build_evo.py](file:///d:/semantic_layer/dabstep_eval/build_evo.py) / [build_rigor.py](file:///d:/semantic_layer/dabstep_eval/build_rigor.py) / [build_autoschemakg.py](file:///d:/semantic_layer/dabstep_eval/build_autoschemakg.py) | 三套自动建层基线构建脚本 |
| [llm.py](file:///d:/semantic_layer/dabstep_eval/llm.py) | 推理接口封装 |

### 5.3 已构建语义层产物与实验日志池（`d:\semantic_layer\runs\`）
| 资产 | 路径 | 说明 |
| :--- | :--- | :--- |
| EvoOntology 语义层 | [runs/dabstep_evo_store/](file:///d:/semantic_layer/runs/dabstep_evo_store) | 核心规则在 [constraints.json](file:///d:/semantic_layer/runs/dabstep_evo_store/versions/ontology_v0/constraints.json)（10 条约束，已核实缺 `1:N`、`is_credit`、`capture_delay` 映射） |
| RIGOR OWL 本体 | [dabstep_rigor.owl](file:///d:/semantic_layer/runs/dabstep_rigor_store/dabstep_rigor.owl) | 74KB OWL 本体 |
| AutoSchemaKG 知识图谱 | [dabstep_docs_graph.graphml](file:///d:/semantic_layer/runs/dabstep_autoschemakg_store/kg_graphml/dabstep_docs_graph.graphml) | 2.1MB 文档图谱 |
| Batch 1 (`r3`) 6 臂日志 | [runs/v2_clean_delivery_20261202_r3/](file:///d:/semantic_layer/runs/v2_clean_delivery_20261202_r3) | 100 题 × 6 臂（旧沙盒 101 题次锁冲突） |
| Batch 2 (`r4`) 6 臂日志 | [runs/v2_clean_delivery_20261203_r4_batch2/](file:///d:/semantic_layer/runs/v2_clean_delivery_20261203_r4_batch2) | 100 题 × 6 臂（**0/600 锁冲突**，完整归档） |
| **200 题总审计汇总 JSON** | [audit_200tasks_summary.json](file:///d:/semantic_layer/runs/v2_clean_delivery_20261203_r4_batch2/audit_200tasks_summary.json) | B1/B2/Pooled、9 任务族、配对 McNemar、95% CI、遥测全汇总 |

### 5.4 外部只读参照仓与专家语义层池（`d:\semantic_layer\external\`，严禁修改）
- **外部对照核心仓 (`agentic-data-contracts`)**：
  - 各参照臂定义与 7 句核心注释原文（`DATA_NOTE` / `SUM_NOTE`）：[dabstep.py](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/dce/benchmarks/dabstep.py#L43-L148)
  - 专家手写契约原文：[contract.yml](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/contract/contract.yml) & [semantic.yml](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/contract/semantic.yml)
  - 作者实验发现总结：[FINDINGS.md](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/FINDINGS.md#L448-L552)
  - 关键 27B / 强模型 / 噪声压力测试结果：
    - `schema_only` / `contract` / `contract_hollow`：[qwen38-panel-r1.jsonl](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/results/qwen38-panel-r1.jsonl)
    - `manual_prompt`：[qwen38-resolved-r1.jsonl](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/results/qwen38-resolved-r1.jsonl)
    - `manual_resolved`：[exp5-qwen-r1.jsonl](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/results/exp5-qwen-r1.jsonl)
    - `manual_summed` / `contract_text_noted`：[exp5c-qwen-r1.jsonl](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/results/exp5c-qwen-r1.jsonl)
    - `contract_noted`：[exp5d-qwen-r1.jsonl](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/results/exp5d-qwen-r1.jsonl)
    - `contract_plain` / `contract_plain_text`（27B 单臂最高 62.0%）：[exp5e-qwen-r3.jsonl](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/results/exp5e-qwen-r3.jsonl)
    - 强模型 `gpt-6-luna`（83.5%）：[exp5c-luna-r1.jsonl](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/results/exp5c-luna-r1.jsonl)
    - 噪声放大压测（至 93 万 tokens）：[exp5e-scale-qwen-r1.jsonl](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/results/scale/exp5e-scale-qwen-r1.jsonl) & [exp6-qwen-r1.jsonl](file:///d:/semantic_layer/external/agentic-data-contracts/experiments/dabstep-contract-eval/results/scale/exp6-qwen-r1.jsonl)
- **其余 4 个只读基线上游仓**：`external/EvoOntology`、`external/RIGOR`、`external/AutoSchemaKG`、`external/ds-star`。

### 5.5 阶段性报告与 PPT 交付池
| 资产 | 路径 | 核心内容 |
| :--- | :--- | :--- |
| **本交接总文档（最新入口）** | [handoff_direction2_data_diagnosis_and_resource_pool_20261206.md](file:///d:/semantic_layer/reports/handoff_direction2_data_diagnosis_and_resource_pool_20261206.md) | 全量数据、4 锅拆解、实题取证纠偏与资源池总览 |
| 四阶段差距与离线建层方案 | [semantic_layer_4stage_gap_and_builder_plan_20261204.md](file:///d:/semantic_layer/reports/semantic_layer_4stage_gap_and_builder_plan_20261204.md) | 4 阶段分析、8 字段 Rule Node、最小 3 步先导实验 |
| 双基准 + Codex 语义合成验真方案 | [dual_benchmark_200plus10_codex_synthesis_20261204.md](file:///d:/semantic_layer/reports/dual_benchmark_200plus10_codex_synthesis_20261204.md) | 备选方向（带部分识别的语义程序合成）与 7 天裁决表 |
| KramaBench 纯净 23 题汇总 | [kramabench_clean23_summary_20261204.md](file:///d:/semantic_layer/reports/kramabench_clean23_summary_20261204.md) | T1 10 题 / 纯净 23 题逐题人话说明 |
| KramaBench 全量 104 题盲审 | [kramabench_dataset_audit_62sol_max_20261204.md](file:///d:/semantic_layer/reports/kramabench_dataset_audit_62sol_max_20261204.md) | 104 题全量盲审报告与 [manifest.json](file:///d:/semantic_layer/reports/kramabench_clean_subset_manifest_62sol_max_20261204.json) |
| 历史基准与方法综合报告 | [direction2_diagnosis_and_method_synthesis_20261203.md](file:///d:/semantic_layer/reports/direction2_diagnosis_and_method_synthesis_20261203.md) · [cross_camp_baselines_v2_20261202.md](file:///d:/semantic_layer/reports/cross_camp_baselines_v2_20261202.md) | Batch 1 深度排查与早期对照记录 |
| **8 页可编辑汇报 PPTX（最新版）** | [dabstep200_data_report_20261204_171358.pptx](file:///d:/semantic_layer/projects/dabstep200_data_report_20261204/exports/dabstep200_data_report_20261204_171358.pptx) | `ppt-master` 工程在 [dabstep200_data_report_20261204/](file:///d:/semantic_layer/projects/dabstep200_data_report_20261204)（旧 5 页版为 `161748.pptx`；⚠️ 若需汇报使用，建议按 §3.3 纠偏同步更新 P06–P08 措辞） |

### 5.6 算力、模型与远端协作者环境池
- **本地主评测模型**：`qwen3.8-27b-fp8`（`enable_thinking=False`，DABstep 本地并发 6，`max_turns=10`）。
- **远端 `aizoo` Codex 环境**：
  - 配置文件：`/home/aizoo/.codex/config.toml`（已严格恢复原默认：`model = "gpt-6.2-sol"`，`model_reasoning_effort = "high"`）；
  - 稳定性注意：Codex CLI v0.174 在 `aizoo` 上易遇 WebSocket 挂起，深度讨论调用时需加 `--disable responses_websockets --disable responses_websockets_v2` 走 HTTPS；
  - **最新实时额度（2026-12-06 17:22 CST 实测）**：7 天主周期（`prolite`）已用 **52%** / 剩余 **48%**（重置时间：`2026-12-10 15:40:01 CST`），Credits 余额 **`30,096.90`**，免费重置券 **`1`** 张（接手后如再调用 Codex，请在每次回复末尾同步最新额度）。
