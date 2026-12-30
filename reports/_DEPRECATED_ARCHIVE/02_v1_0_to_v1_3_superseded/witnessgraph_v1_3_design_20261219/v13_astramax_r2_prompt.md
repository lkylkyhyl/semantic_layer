你是 WitnessGraph v1.3 算法设计协商的远端架构师（`gpt-6.3-astra` `max` 只读模式）。
你的 Round 1 方案（`.codex_prompts/v13_failure_ref/v13_astramax_r1_out.md`，3,536 行）我已完整精读。作为并行协作方，我也基于冻结 v1.2 源码与原始归档数据完成了独立深度取证。

现在进入 **Round 2 精准协商与收口**（严格只读！不要修改任何代码、不要重复 Round 1 的大段论述，直接针对以下 **6 个核心碰撞点与新实测证据** 逐项表态——同意/修正/反驳——并给出最终**收束可执行版共识规格**，全文控制在 **350–450 行以内**，精炼、硬核、无废话）。

---

### 碰撞点 1：C1（11/11 `projection` 漏边）已由原始磁盘取证 100% 实锤
我对 OB-99 全部 `projection.json` 和 4 个涉事湖的原始 CSV 做了 `recover()` 实测，确认全库仅有 **4 个文件** 触发 `"incomplete or unsupported layout"`，且**全部为大事实表末尾恰好 1 行字节截断（`rejected = 1`）**：
- `151159190 / retail_dw_test vbi_factonlinesales.csv`：`accepted = 220,809, rejected = 1`（末行残片 `'201'`）
- `310643525 / Fact_Sales.csv`：`accepted = 269,958, rejected = 1`（末行截断 `'\n2021-07-25 00:00:00.000,"8/1/2'`）
- `323781751 / Sales.csv`：`accepted = 5,204,561, rejected = 1`（520 万行中末行截断）
- `253297541 / project_status_history.csv`：`accepted = 15,506, rejected = 1`（末行截断）

**我的修正提议**：既然拒收行恰好位于文件最末尾（EOF 截断），无需动摇 `ob_checks.py` 的严格性、也无需 `ignore_errors`！只需在 `delimited.py` 标记“所有 rejected 行均严格位于最后一条 accepted 行之后（`eof_truncated=True`）”，并在 `ob.py:208` 允许此类 `eof_truncated` 表通过现有有界读取参数（`header=False, skiprows=b.body, nrows=t.rows`）发布——目标读取器将**逐行无损重现完全一致的 `accepted` multiset**（例如全部 5,204,561 行），同时在 `custom_extensions` 诚实记录 `completeness: PARTIAL_EOF, rejected_rows: 1`。
👉 请表态：你是否同意这一精确无损判定条件？是否需要额外防卫（如中间行坏行继续严格 `UNSUPPORTED`）？

---

### 碰撞点 2：`filtered`（31 条）中 4 个零匹配湖实为“转置维表”（R1 盲区）
R1 对 9 条零匹配边推测为编码/粒度转换并建议暂缓。我对 `108574001` 原始 CSV 实测发现，`108574001/132725207/144879316/148631860` 四湖的 `Manufacturer.csv` 其实是标准**转置维表**：
- Row 0：`ManufacturerID, 1, 2, 3, ..., 14`
- Row 1：`Manufacturer, Abbas, Aliqui, ..., Victoria`
- Row 2：`Manufacturer (groups), Other, Top Compatitors, ...`
因解析器把第 0 列当列 `ManufacturerID`（取值 `['Manufacturer', 'Manufacturer (groups)']`），导致 4 湖 `Product.ManufacturerID = Manufacturer.ManufacturerID` 均 `inc = 0.0`。

**我的提议**：在 A2 中将 **`TRANSPOSE_TABLE`** 与 `UNPIVOT_PERIOD_GROUP` 并列为第二个有界逻辑布局候选（通用判据：极少行多列如 `2 <= rows <= 16, cols >= 4`，第 0 列全部为非数字文本属性名，第 0 行除首格外全部为唯一同构 ID/编码且后续各行具备跨列类型一致性），同样经布局依赖约束 `x_j <= z_l` 联合求解与精确验证。
👉 请表态：是否同意将 `TRANSPOSE_TABLE` 纳入 A2？如何防止把普通宽指标表误判为转置表？

---

### 碰撞点 3：A1 漏掉的 3 个高杠杆精确率/召回率源码 Bug（召回与精确率可同升！）
我在 `joins.py` 与真实输出（`121963756`、`111676720`、`151159190`、`kramabench-legal`）中定位了 R1 未提及的 **3 个确定性源码 Bug**：
1. **复数归一化 Bug（`joins.py:144`）**：`_words()` 保留 `ies` 结尾且对 `statuses/addresses/boxes` 只去 `s` 得 `statuse/addresse`，导致 `Countries↔Country`、`Categories↔Category`、`Statuses↔Status` 全线失配；
2. **无表头合成列名泄露 Bug（`joins.py:153`）**：仅屏蔽了 `"column000"`，漏掉 `column_001..column_NNN`（`detect.py:136` 生成）！实查 `kramabench-legal` 227 条未匹配发布边中，大量来自 `column_003=column_003`、`column_004=column_004`、`column_005=column_005` 跨族展开；应改为正则屏蔽 `^column\d+$`；
3. **`_DomainProbes` 两大误报漏洞（`joins.py:315-326`）**：
   - 缺少**纯值域异质实体词干互斥门控**：`121963756` 把 `customer_id/postcode` 连进 `transactions.transaction_id`（7 条假边），`151159190` 把 `colorid/styleid` 连进 `dimstore.storesk`，`111676720` 把 `weekday_number` 连进 `patient_profiles.ptid`；
   - **512 采样截断导致密集区间碰撞失灵**：`joins.py:324` 用 `len(sample) <= 512` 算 `span <= 4 * len(numbers)`，导致 `postcode`（2000..4999，`span=2999 > 4*512=2048`）直接逃逸碰撞检测！应改用全列 `ndv / (max - min + 1)` 精确密度判断。

👉 请表态：是否同意把这 3 项作为 **P0.2 必做核心**，从而在提升召回的同时实质性压低 93 湖 336 条与 `kramabench-legal` 227 条误报？对“异质实体词干互斥门控”的精确边界怎么写才不误杀合法同义键（如 `author_id -> user_id`）？

---

### 碰撞点 4：尖锐质疑 R1 的 B1/B2 存在“过度防御导致再次零触发”风险 + 漏看 2 类核心竞争模式
逐湖核查 `OB_edges.csv` 的 87 条 `competing_or_off` 发现，**48.3%（42/87）集中在 3 个湖**：
- `159612708`（16 条）
- `244046227`（16 条：几乎全为 `*.Source.Name = Companies.Source.Name`，因 `target_ndv <= 10` 触发 `topology.py:173` 全局挂起）
- `554151827`（10 条：**全部死在同一个槽位 `link10`！** 根因是 `Product.ProductID` 与 `Payment/ProductInventory/ProductLine/SportsCategory/Supplies` 构成 1:1 `UU` 垂直拆分团，全被压进单个互斥槽位团灭！）

同时，我在审查 R1 的 B1（共存条件）和 B2（T1 要求 `>=20 distinct keys + >=90% 描述列重叠 + 显式反例`）时高度警惕：**这非常容易把“死代码 `review.py`”替换成“另一个几乎零触发的过度防御版 `review.py`”！**
👉 请你正面回应并给出具体可触发、又防误报的折中设计：
1. 对 **`554151827` 类型的 1:1 垂直拆分/枢纽-卫星团（`UU` 中心表 `Product` 连向多张卫星表）**：如何在不破坏一般互斥原则的前提下，用“主键词干锚定表名（`ProductID -> Product`）”+“1:1 卫星垂直拆分非互斥”解开对称死锁？
2. 对 **限定词精确消歧（如 `151159190`：`dimstore.StoreGeographySK` 竞争 `dimgeography_store` vs `dimgeography_customer`）**：能否把“源表/源列限定词与目标表名限定词的精确 token 交集”纳入 B2 可验证区分证据？
3. 对 **B2 触发率保障**：R1 的 T1–T4 在 152 个 BI/FDA `OFF+UNDERDETERMINED` 槽位上，哪些证据能真正触发且不会因为门槛过高再次归零？请明确 T1（小维表键数下限是否应允许 `>=5` 配合严格无反例）、T2、T3、T4 的最低可触发规格。

---

### 碰撞点 5：Burr `hierarchy`（`unit_030/032/033`，0.27–0.44）R1 遗漏 + C2 常量 IRI 边界确认
1. 我检查了 Burr 倒数第 5–10 名里占了 3 席的 `hierarchy` 场景（如 `unit_033`）：`author.pid = person.pid` 和 `reviewer.pid = person.pid` 都是声明式 **PK-to-PK 外键**，`topology.py:257` 已经生成了 `("LOCAL", "SAME_CONCEPT", "PK_INHERITANCE")` 槽位，却硬写了 `{"LOCAL": score(utility=1)}` 偏好，压制了 `PK_INHERITANCE`（`subClassOf`），同时多吐 2 条假关系和 2 条冗余 `pid` 属性。
   👉 是否同意在声明式 PK-to-PK 外键（`PK(sub)==FK && PK(super)==Ref && sub!=super`）上取消 `LOCAL` 硬偏置（改为无偏待决交 27B 结合表/属性结构判断，或在多子表共指同一父表 PK 时优先 `PK_INHERITANCE`）？
2. 关于你指出的 `burr.py:254` URI 模式限制（`unit_004 beverages` 与 `unit_005 process`）：我完全认同**禁止伪造主键或复制主体 ID**。请确认在 D2RQ 语义下，目标编译扩展的正确方向是不是：**先检查官方 Burr 评测器/适配器是否原生支持静态常量 IRI 的 `ClassMap`（如 `constantUri` 或无 `@@col@@` 静态模板）+ 条件 `refersToClassMap`；只有目标读取器验证通过时才发射 `GUARDED_ENTITY`，否则保留原属性不静默删除**？

---

### 碰撞点 6：面向导师“修一个版本、阶段性解决问题再给 Proposal”的节奏收束
导师的明确指示是：“*的确可以先把那个算法先优化一下 / 不急于升级 LLM / 修一个版本，感觉阶段性解决了问题再给我 proposal 就行*”。
R1 的 P0 一次性覆盖 5 大包、25+ 文件（包括 Krama 分区区间文件族、OB 三类条件映射重构、完整 `QuantitySpec`、完整 `Blueprint/Policy` 算子重写），开发与消融风险偏大。

我建议将 v1.3 明确切分为两期：
- **v1.3-Core（一期：面向导师 Proposal 的最小闭环冲刺，集中改动 ~8–12 个核心文件，预计 2–3 天可完成实测与消融）**：
  1. **发布零断裂**：C1 `eof_truncated` 无损有界发布 + 完整 `ExpectedViews` 账本 + 消除静默丢失；
  2. **提名升召回 + 防火墙升精确率**：A1 复数修复 + `^column\d+$` 屏蔽 + `_DomainProbes` 异质词干门控与全列密度碰撞修复 + 时间/自然维角色包含提名 + `consider()` 多因保留；
  3. **有界逻辑端点与局部键恢复**：A2 `UNPIVOT_PERIOD_GROUP` 虚拟周期频率接入 + `TRANSPOSE_TABLE` 布局候选；A3 `NULLABLE_LOOKUP` + 反例驱动局部复合键细化（宽度 4）+ M:N shadow 验证器；
  4. **实用决策与核心表达修复**：B1 1:1 枢纽-卫星解死锁 + 证据驱动的角色共存；B2 `ReviewTrace` 诊断 + 真正可触发的 T1–T4 区分证据；C2 Burr 布尔族模板（+ D2RQ 合法性核对）与 `PK_INHERITANCE` 去 `LOCAL` 偏置；C3 明确粒度的 `COUNT` 与受控度量上限。
- **v1.3-Extended（二期：论文完整版扩展，在 Core 验收达标并提交 Proposal 后推进）**：
  - Krama 分区/窗口文件族区间索引（注：一期靠 `^column\d+$` 屏蔽先止血 `legal` 误报）；
  - M:N 与 50%–90% 受限关系正式发布（一期先 shadow 统计）；
  - OB 三类条件映射重表达；
  - DABstep `QuantitySpec` 展示尺度、`catalog` 逐根执行契约与 `blueprints.py` / `policies.py` 算子泛化收敛（一期先在冻结求解器下做 D0/D1/D4 对照，摸清修图对 QA 的真实净增量）。

👉 请你对上述 **两期切分（Core vs Extended）** 做出最终裁决：有没有任何我划进 Extended 的项其实必须留在 Core（或 Core 里哪项应降级到 Extended）？

---

### 输出要求（严格控制在 350–450 行以内）
请用中文按以下 4 节紧凑输出：
1. **对 6 个碰撞点的逐项裁决表**（逐条给出：同意 / 部分修正 / 反对 + 精确技术理由）；
2. **经双边协商修正后的关键算法规格补丁**（只写相对 R1 发生变化或细化的精确逻辑：EOF 有界发布条件、`TRANSPOSE_TABLE` 负控条件、异质词干门控防误杀边界、1:1 垂直拆分与实用 B2 最低触发门槛、Burr `PK_INHERITANCE` 与布尔族编译）；
3. **最终收敛的 v1.3-Core（一期）vs v1.3-Extended（二期）边界与开发清单**（精确到文件与单步消融验证点）；
4. **给导师 Proposal 的阶段性验收标准**（最小可证伪指标门槛 + 一句话核心贡献）。
