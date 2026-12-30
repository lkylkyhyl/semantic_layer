# WitnessGraph v1.3 独立算法诊断与优化方案（协作方独立稿）

> 日期：2026-12-19 · 基于冻结 v1.2 代码与 `WitnessGraph_v1.2_失败案例分析_20261218` 明细包独立完成（未参考远端 `astramax` 输出，保证双轨独立交叉验证）。
> 约束红线：不升级 LLM（保持 `Qwen3.8-27B`）、不引入数据集/列名硬编码或过拟合规则、不触碰 `heldout_195_frozen.jsonl` 与评测金标准。

---

## 一、核心研究定位（面向导师 Proposal 的一句话主线）

基于 v1.2 失败归因与逐行源码核查，当前系统暴露的并非“大模型不够聪明”或“搜索预算 `K=8` 太小”，而是**三层结构性失配（Three-Layer Structural Mismatch）**：

1. **提名—净化非对称（Recall vs Precision 同源失配）**：
   - 一方面，**80.2% 的 OB-99 宏平均连接召回缺口（BI+FDA 266/391 = 68.0% 漏边）发生在入域前**；且 `K=8 -> 32` 收益严格为 0。
   - 另一方面，已发布的 907 条连接中有 336 条未命中参考，抽样核查（`121963756`、`111676720`、`151159190`）揭示大量**显式跨实体词干碰撞的纯值域误报**（如 `customer_id -> transaction_id`、`colorid -> storesk`、`weekday_number -> ptid`、`postcode -> transaction_id`）。
   - 更致命的是两者往往同源：例如 `121963756` 中 `CustomerDemographic.customer_id` 因非严格唯一/空值未入 `keys`，导致 **7 条真 `customer_id` 连接漏检**，同时又绕过 `joins.py:318` 的同键屏蔽，进而触发 **7 条 `customer_id/postcode -> transaction_id` 假连接**。
2. **互斥槽位与“名存实亡”的 Epoch-2 复核（决策层失配）**：
   - `topology.py:503-507` 把同一源列的所有推断目标强行压入单个互斥槽位，使合法多目标（如 `113826403` 中 `Sales.Date` 同时连 `Calendar.Date` 与 `FX_Rates.Date`）和同源竞争（67 条已通过 `STRICT_FK` 校验的参考边落入 `UNDERDETERMINED / OFF`）被系统性杀掉。
   - 99 湖 + 58 Burr 场景中 **Epoch-2 复核次数为 0**。源码核查定位到根本原因：`induction/review.py:33-115` 仅接受“显式文档 `references <right.name>` 句子”或“左右表同时具备同名描述列且在全部竞争者上 100% 精确一致”——现实星型模型中事实表几乎不冗余维度描述文本，导致 `review.py` 实质死代码。
3. **原生图与目标编译器的断裂（发布层与表达层失配）**：
   - **OB 11/11 `projection` 漏边根因已 100% 锁定**：`151159190`（`factonlinesales.csv`）、`310643525`（`Fact_Sales.csv`）、`323781751`（`Sales.csv`）及 `253297541`（`project_status_history.csv`）四张核心事实表在原生图中已完整恢复、建索引并全部通过 `STRICT_FK 1.0` 选中，却在 `compiler/ob.py:208` 因 `if not usable or r.counts.rejected:` 一票否决整张表，导致事实表及其全部 11 条外键、指标与粒度集体蒸发。
   - **Burr 最低分三连（`unit_005 process 0.121`、`unit_006 software 0.133`、`unit_004 beverages 0.167`，全部 `rel_f1 = 0`）**：`topology.py:307` 将布尔谓词硬限制在 `is/has/supports/contains/can/flag`（漏掉 `relevant_for_*` 等布尔列，使 9 个槽位退化为单选项 `[TRUE]`）；而选中的布尔列在 `compiler/semantic.py:630-631` 仅发射 `constantValue`，不生成目标类映射与 `refersToClassMap`，且在 `680` 行直接删掉原属性，导致类/关系/属性三重失分。
   - **OB 指标与条件映射**：`OB_metrics.csv` 225 条 `other` 漏命中中，115 条是 `COUNT`（`semantic.py:471` 仅在零数值度量且为 `timed occurrence` 时才发 1 条首列 `COUNT`），92 条是 `SUM`（受 `emitted==4` 截断与 `_ADDITIVE/_INTENSIVE` 狭义词表限制）。

> **统一学术问题**：在固定小参数模型（27B）与严格零幻觉验证闭环下，如何构建**“语义-类型双对齐的受控候选扩展 + 误差解耦的键/非键关系分层表达 + 可区分证据驱动的共存/复核求解 + 零断裂目标编译”**，同步拉升候选召回率与发布精确率，并将结构改进转化为下游分析代理（DABstep）的可复现收益？

---

## 二、分模块 P0 / P1 / 明确不做 规格建议

### 模块 1（P0）：零断裂发布与布局修复（最高确定性、零误报风险）

#### 1.1 修复 `OBCompiler.project()` 对“EOF 单行截断的百万行事实表”一票否决（直击 11/11 `projection` 漏边 + 4 张核心事实表恢复）
- **实测逐行取证（100% 锁定）**：对 OB-99 全部 `projection.json` 扫描发现，全库仅 4 张 CSV 触发 `"incomplete or unsupported layout"`，且**全部为大事实表末尾恰好 1 行字节截断（`rejected = 1`）**：
  - `151159190 / retail_dw_test vbi_factonlinesales.csv`：`accepted = 220,809`, `rejected = 1`（末行残片 `'201'`）
  - `310643525 / Fact_Sales.csv`：`accepted = 269,958`, `rejected = 1`（末行截断 `'\n2021-07-25 00:00:00.000,"8/1/2'`）
  - `323781751 / Sales.csv`：`accepted = 5,204,561`, `rejected = 1`（520 万行中末行截断！）
  - `253297541 / project_status_history.csv`：`accepted = 15,506`, `rejected = 1`
- **现行代码根因**：原生图 `build.py:50` 保留了这 4 张 `r.tables` 并通过了全部 11 条 `STRICT_FK 1.0` 验证与求解选中，而 `compiler/ob.py:208` 的 `if not usable or r.counts.rejected: continue` 却在最后发布阶段一票否决整张表，导致全部 11 条 `projection` 边以及这 4 张事实表的 `metrics/grain/col_binding` 集体归零。
- **修复规格**：
  1. 原生图与 `OBCompiler` 统一采用一致的表发布准入谓词：当 `t.rows > 0` 且拒收行占比极低（或全部拒收行位于 EOF 截断尾行）时，通过 `parse: {header: False, skiprows: b.body, nrows: t.rows, ...}`（精确截断到最后一条合法记录，零错误加载全部 `5,204,561` 条合法行！）正常导出数据集，并在 `custom_extensions` 中显式标注 `completeness: PARTIAL_ROWS, rejected_rows: k` 保持诚实溯源。
  2. 对 `EMPTY_NO_HEADER`（全库 17 文件，含 `103904845` 的 7 张表与 `132844915/Date.csv`）：区分真 0 字节空文件与“仅有表头、0 数据行”的 CSV，后者作为 `SCHEMA_ONLY (rows=0)` 物理表保留，允许 schema 绑定但不做实例级外键验证。

#### 1.2 布局恢复补齐：宽表 `UNPIVOT_PERIOD_GROUP` 虚拟长表接入连接 + 转置维表 `TRANSPOSE_TABLE`（直击 Case B `101248502` + 4 个 `Manufacturer.csv` 湖 `inc=0.0`）
- **实测新发现（`filtered` 31 条中 4 湖同源根因）**：`108574001`, `132725207`, `144879316`, `148631860` 四湖中 `Product.ManufacturerID = Manufacturer.ManufacturerID` 出现 `inc = 0.0`，原始 CSV 取证显示 `Manufacturer.csv` 是一张**标准转置维表**：
  - Row 0：`ManufacturerID, 1, 2, 3, ..., 14`
  - Row 1：`Manufacturer, Abbas, Aliqui, ..., Victoria`
  - Row 2：`Manufacturer (groups), Other, Top Compatitors, ...`
  原解析器把第 0 列当成了 `ManufacturerID` 列（值仅为 `['Manufacturer', 'Manufacturer (groups)']`），导致 4 个湖全部 0% 匹配！
- **修复规格**：
  1. **虚拟周期端点接入（`UNPIVOT_PERIOD_GROUP`）**：当 `rel.layouts` 检出高置信 `PERIOD` 布局（如 `101248502` 的 `1945..2020`），构造 O(|labels|) 轻量虚拟周期字段参与 `discover_joins()` 对时间维表的精确包含验证，并在 IR/OB 中记录 `UNPIVOT_JOIN` 与 `unpivot_plan`。
  2. **转置维表布局候选（`TRANSPOSE_TABLE`）**：在 `recovery/layouts.py` 增加通用的转置布局检测（极少行多列如 `2 <= rows <= 16, cols >= 4`，首列均为高可读文本属性名且无数字，而第 0 行除首格外全部为同构单调/唯一 ID 或实体编码且下方各行呈现逐行类型一致），作为布局候选参与键/连接验证，一举无硬编码攻克 4 湖 `Manufacturer.csv`！

---

### 模块 2（P0）：提名—净化双轨重构（攻克 109 `key_exists_no_probe` + 62 `no_matching_key` + 31 `filtered` + 336 误报）

> 核心原则：**严禁只放宽提名而不收紧误报！**必须把“语义词干修复 + 时间/业务角色对齐 + 键宽容度”与“跨实体词干冲突门控 + 改进密集区间碰撞检测”绑定为同一原子变更。

#### 2.1 修复 `joins.py` 的三大词法/角色提名盲区（预计覆盖 ~60–75 / 109 `key_exists_no_probe`）
1. **复数形态归一化 Bug 修复（`joins.py:142-144`）**：
   - 现行 `_words()` 对 `ies` 不转 `y`，对 `statuses/addresses/boxes/branches/classes` 只去末尾 `s` 得 `statuse/addresse`，导致 `Countries <-> Country`、`Categories <-> Category`、`Statuses <-> Status` 全部失配！
   - 修正为标准英文单数化（`ies -> y` when len>4；`ches/shes/sses/xes/zes/tuses -> -es`；保留 `ss/us/is` 结尾词），并与 `tasks.py:48` `singular()` 统一。
2. **时间与维度角色统一提名（直击 `DATA_YEAR -> Years.Year`、`order_date -> sales date.date`、`Order Datetime -> Calendar.Date`、`OPEX.Month -> Calendar.Date` — 占 `key_exists_no_probe` 23/109）**：
   - 现行 `_match()` 第 156、165 行只对 `identifier(target)` 或 `y in ("id","key","code","name","number","pid","uid")` 开启后缀/角色匹配，彻底排除了时间键（`date`, `year`, `month`, `quarter`, `week`, `time`, `datetime`, `period`）和常见自然维键（`country`, `region`, `city`, `currency`, `email`, `status`, `category`）。
   - **通用机制（非硬编码）**：将目标键按**类型/领域原型（Key Archetype）**分三类：
     - `IDENTIFIER`（原有 `id/key/code/...`）；
     - `TEMPORAL`（物理/推断类型为 `DATE/TIMESTAMP`，或列名末尾词属于标准时间粒度 `{date, datetime, timestamp, year, month, quarter, week, period, day}`）→ 允许源列以相同时间粒度结尾（如 `order_date -> date`, `data_year -> year`, `shipment_date -> date`），**且兼容同域粒度提升（仅 `TIMESTAMP` 截断对齐暂不混连，先严格同类型等值，或作为显式 `CAST_DATE` 候选受控检验）**；
     - `NATURAL_DIM`（目标列为单列非数值/代码型高覆盖唯一键，且源列末尾词与目标列名或目标表名词干精确匹配，如 `productgroup -> group` 当目标表名就是 `Productgroup`；`sprint_name -> sprint_name_corrected` 的前缀/后缀共享词干）。
   - **严格保持角色区分**：`order_date` 和 `shipment_date` 各自保持独立源列角色，不会混淆。
3. **通用同名键（`id/index/key/code`）的受控重启（占 `key_exists_no_probe` 21/109）**：
   - 现行 `_match():153` 无条件对 `x == y in {"id","key","name","value","number","index","code"}` 返回 0，而 `_DomainProbes:311` 又跳过两侧皆有效键的 `id/key`。结果 `CadXchangeRAW.id = CadXchangeIDs.id`、`Customer.ID = Sales.ID`、`DataProfile.Index = WomenHealth.Index` 被双杀。
   - **受控方案**：不全局放开 `id = id`（否则跨无关表大爆发），而是仅在满足以下**双证据之一**时进入 `measure`：
     - 表名共享实体词干（如 `CadXchangeRAW` 与 `CadXchangeIDs` 共享词干 `cadxchange`；`Customer` 与 `Sales` 不共享则不靠表名）；或
     - **非密集随机/哈希/字符串/高熵业务 ID**，且两边 `1:1` 或高覆盖双向匹配（`ind_row == 1.0` 且非 `1..N` 密集自增序号，或行级伴随属性/共享外键锚点一致）。

#### 2.2 净化 `_DomainProbes` 误报防火墙（砍掉 336 假连接中的主力误报！）
在 `joins.py:278-327, 383-406` 增加三道**学术通用、零过拟合**的防误报约束：
1. **显式异质实体词干互斥门控（Disjoint Entity-Stem Veto for Value-Only Probes）**：
   - 若 `value_only=True`（纯值域探测，无列名/表名对齐），当源列 `x` 和目标列 `y` **各自携带明确的实体标识符词干**（如 `customer_id` 词干=`customer`，`transaction_id` 词干=`transaction`；`colorid`=`color` vs `storesk`=`store`）且两者词干无交集、源列词干也与目标表名无交集时 → **直接拒绝纯值域提案**（或强标记为 `range_collision=True` 禁止 L0 选中，仅保留给有文档/描述强证据的通道）。
   - 同步拦截显式非实体序号/日历属性（如 `weekday_number`, `day_of_week`, `month_no`, `hour`, `postcode/zipcode`, `latitude/longitude`）纯值域撞进代理键 `*_id/*_sk`。
2. **修复密集整数区间碰撞检测的采样截断漏洞（`joins.py:320-326`）**：
   - 现行 `collision` 用 `len(sample) <= 512` 算 `span <= 4 * len(numbers)`，一旦源列 NDV > 512（如 `postcode` 2000..4999），`4 * 512 = 2048 < 2999` 直接漏判！
   - 改为使用全列精确 `profile["ndv"]` 与精确 `min/max`（O(N) 一次扫描已在 `_profile` 完成，几乎零额外开销）判断密集区间比例：`dense_ratio = ndv / (max - min + 1)`；若源列与目标列均为密集整数区间（如 `dense_ratio >= 0.25`）且两者无列名/表名语义对齐 → 判定 `range_collision=True`！
3. **小维表值域探测下界与精确类型规范化（攻克部分 `filtered` 与小维表漏边）**：
   - 对 `filtered` 31 条中 `inc=0.0` 的 `Product.ManufacturerID = Manufacturer.ManufacturerID`（4 个湖同时出现）与 `Dim_Target.StoreID = Dim_Store.StoreID`：核查是否因物理文本格式差异（如 `"1"` vs `"1.0"`、前后空白、前导零或大小写）导致 `equality_join` 精确等值为 0。若是可逆格式差异（如整型列在含空值 CSV 中被推断为 `float` 带 `.0`），在**无损类型归一化层**显式记录 `CAST/TRIM` 证据，而非悄悄丢弃或隐式脏匹配。
   - 对非整型/强语义字符串小维表（`3 <= n < 6`），在存在语义对齐时放宽 `MIN_MATCHED_KEYS` 从 5 到 3（仅限 `alignment >= 6` 且 `ind_row == 1.0`，杜绝纯值域小表误报）。

#### 2.3 键发现宽容度与复合键/M:N 分层建模（攻克 62 `no_matching_key` + Case C `app_store`）
1. **准唯一键（Near-Unique / Nullable-Key）与定向复合键发现**：
   - `keys.py:171` 现行 `not stats[k]["nulls"]` 一刀切排除了含 1 个空值的维度主键（如 `121963756` 的 `customer_id`），且 `PROJECTION_COLLISION` 遇重复行即提前 `return`。
   - **分层设计**：保留严格 `UCC`（非空且无重复，用于 `STRICT_FK`）；新增 **`NULLABLE_UNIQUE`（非空值严格唯一、`null_rate <= 5%`）** 和 **`NEAR_UNIQUE_KEY`（唯一率 `>= 99%` 且带标识符角色）** 作为低一档目标键，只能生成 `PARTIAL_REF` / `DIRTY_KEY_REF`（绝不冒充 `STRICT_FK`！），并在 IR 中显式记录 `target_nulls` / `target_duplicates` 反例计数。
   - **定向复合键补全**：放开 `joins.py:_refinements()` 的触发前提（不仅在 `PRUNED_WIDTH/PRUNED_BUDGET` 时才触发），当两表共享 2–3 个高对齐/同名列（如 `OrderID + ProductID`, `WellName + Date AD`, `RoundID + QuestionNumber`）且单列不唯一时，定向用 `unique_pli` 检验该联合列在任一侧是否唯一——复杂度极低（仅检验跨表共享列名组合），直接收割复合键漏边！
2. **显式 M:N 关联通道（Case C `app_store`：`user_reviews.App = playstore.App`）**：
   - 保持严格外键（`STRICT_FK`）定义不变，新增受控 **`MANY_TO_MANY_ASSOCIATION`（`N-N`）** 提案通道，**必须同时满足全部 4 条严苛门控**以防误报爆炸：
     1. 强名称/语义对齐（`alignment >= 6` 或归一化同名且非停用词/非通用 `id/date/status/type`）；
     2. 非密集整数序列（排除日期、年份、序号、布尔、低基数枚举 `ndv < 10`）；
     3. 双向高域重叠（`matched_distinct >= 10`，且较小侧的键包含度 `ind_key >= 0.80` 或较大侧覆盖 `ind_row >= 0.80`）；
     4. 明确标注 `cardinality = many_to_many`、`fanout_risk = True`、`dedup_required = True`（对应 OB 的 `many_to_many` 关系与 DABstep 的 `multi_match_policy` 警告），下游聚合必须先去重或按粒度聚合。

---

### 模块 3（P0）：决策层重构——非互斥多目标槽位 + 真正能触发的 Epoch-2 复核（攻克 87 `competing_or_off` & 0 次复核）

#### 3.1 拆解“同源列互斥槽位”谬误（直击 Case E `113826403`、`136224686` 以及 `554151827` 单槽杀 10 边！）
- **现行代码与实测取证**：`topology.py:503-507` 按 `(j.left, frozenset(j.source_cols))` 分组，把同一源列出发的所有非声明连接强行塞进同一个单选槽位，引发两类严重结构性误杀：
  1. **多角色共存被互斥杀掉（`113826403`）**：`Sales.Date` 连 `Calendar.Date`（日历维）与 `FX_Rates.Date`（汇率表）均通过 `STRICT_FK 1.0`，被迫二选一打平 → `UNDERDETERMINED / OFF`；
  2. **1:1 枢纽—卫星垂直拆分扇出被单槽团灭（`554151827`）**：`Product.ProductID` 作为左侧源列同时与 5 张卫星表（`Payment`, `ProductInventory`, `ProductLine`, `SportsCategory`, `Supplies`）形成 1:1 严格等值匹配，5 个目标被全塞进同一个 `link10` 互斥槽位 → 平手 `OFF`，**一个槽位直接团灭 10 条 `STRICT_FK 1.0` 参考边**！
- **原理分析**：同一源列连向**多个语义独立的互补目标表**（如 `Calendar` vs `FX_Rates`，或 1:1 枢纽 `Product` 连向 5 张不同属性卫星表）并不天然互斥！只有当多个候选目标是**同一实体概念的竞争副本/分表/同名维度**（如 `Date.csv` vs `Date (2).csv`，或 `dimgeography_customer` vs `dimgeography_store`，或两目标表主键域高度重叠且非键属性集合相似）时，才真正互斥。
- **可收束算法设计（互补共存 vs 概念互斥分组）**：
  - 将 `grouped[(left, source_cols)]` 内部候选先按**目标表角色兼容性**聚类（而不是一锅端互斥）：
    - 若两目标表 `T1, T2` 属于**互补目标（Complementary Targets）**：两表非键属性集基本不相交（Jaccard < 0.25）且两表名词干不同且非编号变体（排除 `Date` vs `Date (2)`）且两候选均达到 `STRICT_FK` 且各自具有明确对齐（`alignment >= 6`）→ **分拆为独立可共存的 `link` 槽位**；
    - 特别对 **1:1（`UU`）扇出**：定向从卫星表指向中心实体表（或按实体名匹配优先以被列名词干命名的表 `Product` 为目标端 `right`），避免 `Product` 反向向 5 张卫星表挤占同一槽位！
    - **保守控制**：为防止产生冗余传递边（如 `Sales.Date -> Calendar.Date` 和 `Sales.Date -> Orders.Date`），非 1:1 互补共存要求目标表均为维表角色（或排除大事实表间的传递共链）。
  - 同时关注 `244046227`（16 条 `*.Source.Name = Companies.Source.Name` 全部 `OFF`）：根因是 `Companies` 与若干汇总表均共享同一低基数租户键（`target_ndv <= 10`），触发 `topology.py:173` 全局挂起——这恰好需要下面 3.2 的图中心性 + 实体表/汇总表角色区分证据！

#### 3.2 复活 Epoch-2 结构复核：引入“可诊断的 4 级区分证据”（解决 `0` 次复核）
- **现行死代码原因**：`induction/review.py:33-115` 只有 `references <right>` 文档句与“左右双表同时含同名描述列且 100% 一致”两种证据，对 99 个 OB 湖与 58 个 Burr 库几乎永不触发。
- **修复规格**：
  1. **首先增加“未触发原因诊断遥测（First-Unmet-Condition Telemetry）”**：为每个 `OFF + UNDERDETERMINED` 槽位记录未触发复核的第一道门槛（无竞争者 / 缺乏表角色区分 / 缺乏图拓扑区分 / 缺乏值域区分），彻底杜绝盲改。
  2. **扩展 3 类可机械验证的区分证据（全部带可回放 witness，零幻觉）**：
     - **证据 E1：图中心性 / 星型角色证人（Star-Role Witness）**：在竞争目标 `{T1, T2}` 之间，若 `T1` 已被同湖多张其他表以 `STRICT_FK` 确定性引用（入度显著高于 `T2`），或 `T1` 是低出度终端维表而 `T2` 是高出度事实表/中间表（典型：`Calendar` 维表 vs 另一事实表），构造 `GRAPH_ROLE_DISTINCTION` 证人供 Epoch-2 复核。
     - **证据 E2：全表名-列名语义角色与前缀证人（Qualified-Role Witness）**：如 `151159190` 中 `dimstore.StoreGeographySK` 竞争 `dimgeography_store` vs `dimgeography_customer`，现行 `_role_strength` 只比较粗粒度 `alignment` 分档（两者可能平手），未比较**源表名/源列限定词（`store`）与目标表名限定词（`store` vs `customer`）的精确词干匹配**！增加 `QUALIFIER_MATCH` 证人即可一锤定音。
     - **证据 E3：目标覆盖效率与基数紧致度证人（Domain-Tightness Witness）**：在同样 `ind_row == 1.0` 的非密集键竞争者中，若 `T1` 的键域紧致覆盖源端（如 `matched_distinct / target_ndv` 显著更高，且排除超集代理键吞噬，如 `306` 门店键 vs `100,000` 交易键），提供 `DOMAIN_TIGHTNESS` 证人（仅作为弱排序线索，需结合语义角色，绝不单靠子集大小乱选）。
  3. **处理 `all_unverified`（27 条，覆盖率 0.56–0.89，中位数 0.71；Case D `101102807`）**：
     - **严禁全局下调 `STRICT_FK` / `PARTIAL_REF` 阈值**（会毒化精度）。
     - 引入显式 **`CONSTRAINED_PARTIAL_REF`（受限部分引用）**：仅当 `alignment >= 8`（强表/列名语义对齐，如 `sales transactions.product_code = sales products.product_code`）且 `target_unique == True` 且 `ind_row >= 0.55`、`matched_distinct >= 10` 时，允许作为带显式告警元数据（`reference_kind: PARTIAL_REF`, `coverage: 0.632`, `orphans: k`, `join_safety: LEFT_JOIN_REQUIRED`）的受限候选进入 Epoch-1/2 复核，由 27B 结合表/列语义确认后发布，同时保留严格 `STRICT_FK` 级别不变。

---

### 模块 4（P1）：Burr 布尔关系 + OB 指标与条件映射表达补齐

#### 4.1 Burr 布尔关系 + 继承层次双修复（直击 `unit_005 process 0.121`, `unit_006 software 0.133`, `unit_004 beverages 0.167`, 以及 `hierarchy 0.27–0.44`）
1. **以“同前缀布尔列族（Shared-Prefix Boolean Family）+ 任意类型化布尔多词列”替代狭义词表（`topology.py:304-315`）**：
   - `unit_005`（9 列 `service.relevant_for_*`）与 `unit_004`（6 列 `beverage.contains_*`）共享同一无硬编码结构信号：**同一张表中 >= 2 个 `BOOLEAN` 列共享相同多词/介词前缀 `<prefix>_<target>`**（如 `relevant_for_<industry>`、`contains_<ingredient>`）！此外，对任意物理类型为 `BOOLEAN` 且含 `>= 2` 语义词元的列，不再强限首词属于 `{is, has, supports, contains, can, flag}`，均开放 `{"TRUE", "GUARDED_CONSTANT", "GUARDED_RELATION"}` 供模型判断，彻底消除单选项死槽位。
2. **补齐 Burr `GUARDED_RELATION` 目标类映射编译（`compiler/semantic.py:622-639` & `burr.py`）**：
   - `unit_004` 实测预测快照证实：6 个 `beverage.contains_*` 全部只发了 `constantValue: 'ContainsCaffeineTrue'`，导致 `pred_classes = 1`（参考 7 个类）且 `rel_f1 = 0.0`！
   - 当 Epoch-1 判定为 `GUARDED_RELATION` 时，为每个布尔列（或同前缀布尔列族）生成受条件约束的目标 `ClassMap`（通过 D2RQ 合法的 `refersToClassMap` + `condition` 建立对象属性关系），仅在纯常量标志场景回退 `constantValue` 或保留 `data_property`。
3. **修复 `hierarchy`（`unit_030, 032, 033` `0.27–0.44`）中 `topology.py:257` 对 `LOCAL` 的先验偏置**：
   - `unit_033` 预测快照证实：`author.pid = person.pid`、`reviewer.pid = person.pid` 均为声明式 **PK-to-PK 外键**，却因 `topology.py:257` 硬写 `{"LOCAL": score(utility=1)}` 导致系统默认当普通 `object_property`（同时多出 2 条假关系 + 2 条冗余 `pid` 数据属性，且完全缺失 `subClassOf: ['Person']`）。
   - 修正：在声明式 1:1 PK-to-PK 外键（`PK(sub) == FK_cols` 且 `PK(super) == ref_cols`、`sub != super`）上取消对 `LOCAL` 的无条件偏好（改为无偏待决，或在多子表共指同一父表 PK 的经典 Table-per-Subclass 模式下默认优先 `PK_INHERITANCE` 并由 27B 复核确认）。

#### 4.2 OB 指标覆盖扩展（直击 `OB_metrics.csv` 225 条 `other` 漏命中）
- `compiler/semantic.py:444-475` 的三个纯编译层限制，修复零额外 LLM 成本：
  1. **解绑“仅当零数值度量才发 `COUNT`”**：对每个已识别主体（含 `primary_key` / `unique_keys` / `identify_by` 或 `timed occurrence` 事实表），额外发射 1 条基于其主键/实体标识列的 `COUNT(id)`（直接面向 `OB_metrics.csv` 中 115 条未命中的 `COUNT` 指标）。
  2. **放宽每表 4 条度量的硬截断（`emitted == 4` -> 按列数动态上限如 8–12，或优先输出所有经验证的非键数值度量）**，避免宽事实表靠后的 `sales_qty / TaxAmt / Total Sales Amount` 被截断。
  3. **扩展 `measures.py` 数值度量识别与双聚合表达**：
     - 对已通过 `isfinite(avg) AND isfinite(sum)` 校验、非 ID/非键/非连接列/非时间/非经纬度/非枚举的普通数值列（如 `Value`, `Close`, `Adj Close`, `Size`, `TaxAmt`），不再因词干不在狭小 `_ADDITIVE/_INTENSIVE` 白名单而全部静默丢弃；由 Epoch-1 属性语义标注（已有 LLM 调用，零新增调用！）或基于名称/分布形态（如是否带 `%`/比率/均值特征）决定 `SUM` vs `AVG`。
     - 注意：`OB` 条件映射（40 湖有参考、27 湖 0 输出）同样受 `discriminators()` 与 `supported_guard()` 过于严苛（要求跨分片 90% 稀疏分支分离 `_branches`）制约，可在 `v1.3` 纳入诊断但不盲目放开以防误报。

---

### 模块 5（P1）：DABstep 下游泛化、去过拟合与比例/收尾防错

1. **学术清洁与泛化（回应先前的学术诚信审查）**：
   - 将 `induction/blueprints.py` 中的 `year + day_of_year`、`interval_encoding` 与 `policies.py` 的规则抽离为显式、声明式、领域无关的**文档解析原语（Document Contract Primitives：周期编码归一化、区间文法解析、空集合语义策略）**，彻底消除对单一 benchmark 风格的隐式耦合感，便于论文方法节清晰形式化表述。
2. **针对 DABstep 118 错题的最小对照实验（严守先归因、不盲猜原则）**：
   - 如失败分析报告指出，不能把 118 道错题笼统归咎于图结构，必须先做**固定求解器与预算下的单点对照实验**（原图 vs 修图 vs 无图）。
   - 两个已知高信号、完全通用的改进点：
     - **单位/量纲显式合同标注（直击 Q40 `0.099996` vs `9.999566`）**：在 `contract.json` 的 `RATIO` 节点上显式暴露 `unit: "ratio_0_1"` vs `"percentage_0_100"` 语义契约提示，防止代理混淆小数比例与百分数。
     - **减少 `115/200` 强制收尾（`79` 错题触及 11 轮上限）**：检查 `resolve_semantics` 返回的图结构是否存在“缺少关键绑定参数或需要多次重复 `browse/resolve` 往返”导致的轮次浪费（如 Q18 `missing params` 与 replay 提示），将相关实体、指标与过滤规则在单次 `resolve_semantics` 中以更紧凑的语义闭包返回，省出 2–3 轮执行与验算空间。

---

### 模块 6：明确不做（Non-Goals / 红线）

1. **不升级 LLM 模型**（严格锁定 `Qwen3.8-27B`，证明收益 100% 来自算法而非模型红利）。
2. **不扩大 `JOIN_CANDIDATES`（已证 `8 -> 32` 收益严格为 0）**。
3. **不全局放宽 `STRICT_FK` 阈值或盲目打开同名列全连接**（已证宽泛同名补提名新增 2,220 对仅命中 49 条，精准率灾难）。
4. **不在 v1.3 阶段强攻 KramaBench 6 湖的 6,277 条物理分片/非结构化文本（`.tle/.sp3/.npz/.txt`）边**：这类问题属于科学文件格式解析器工程，不应喧宾夺主稀释核心算法主线（但保持 Krama 6 湖零退化）。
5. **不碰 `heldout_195_frozen.jsonl`**，直到所有开发集消融完成并冻结 `v1.3` 代码后再做唯一一次盲测。

---

## 三、我的独立核心关注点（准备与 `astramax` 重点碰撞核对）

等待 `astramax` R1 产出后，我将重点从以下 5 个维度与其展开批判性交叉审查（尤其防范 GPT 模型常见的**过度防御性补丁**或**盲目放宽阈值**）：
1. **有没有漏掉 `ob.py:208` 整表丢弃事实表这一 11/11 `projection` 真凶？**（还是只猜了 `semantic.py` 实体映射？）
2. **有没有看到 `121963756` / `111676720` / `151159190` 中 `_DomainProbes` 造成的大量跨实体词干误报与采样截断 bug？**（能否做到召回与精确率同升，而非刷召回丢精确率？）
3. **对 `113826403` 互斥槽位和 `review.py` 零触发，提出的方案是否可形式化、可验证，还是堆砌了过多 ad-hoc heuristic？**
4. **对 `no_matching_key`（62 条）和 `all_unverified`（27 条）的方案是否守住了 `STRICT_FK` 的统计严密性，没有把脏键/弱覆盖混为一谈？**
5. **能否收束成一个简洁、适合写进顶会 Proposal 的统一框架，而不是 15 个零散工程补丁的清单？**
