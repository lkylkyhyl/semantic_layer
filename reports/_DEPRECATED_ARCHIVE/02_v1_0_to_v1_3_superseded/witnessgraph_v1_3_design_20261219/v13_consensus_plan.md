# WitnessGraph v1.3 算法优化最终协商方案（共识收敛版）

> **生成时间**：2026-12-19 · **协作模式**：本地独立源码/原始数据取证 × 远端 `gpt-6.3-astra (max)` 两轮只读深度协商
> **严格合规**：全程只读分析，未改动任何仓库源码、测试、冻结产物或留出集（`heldout_195_frozen.jsonl`）；严格不升级 LLM（锁定 `Qwen3.8-27B`）；零数据集/湖编号/列名硬编码。
> **远端 Codex 最终额度状态**：已停止调用，最终实时用量 **`96%`（剩余 `4%`，高于 `>= 1%` 红线）**。
> **完整讨论档案**：
> - 独立源码与磁盘取证稿：[my_independent_v13_analysis.md](file:///d:/semantic_layer/reports/witnessgraph_v1_3_design_20261219/my_independent_v13_analysis.md)
> - 远端 `astramax` Round 1 全量设计稿：[v13_astramax_r1_out.md](file:///d:/semantic_layer/reports/witnessgraph_v1_3_design_20261219/v13_astramax_r1_out.md)
> - 远端 `astramax` Round 2 精准协商稿：[v13_astramax_r2_out.md](file:///d:/semantic_layer/reports/witnessgraph_v1_3_design_20261219/v13_astramax_r2_out.md)

---

## 一、面向导师 Proposal 的核心研究主线

### 一句话核心贡献
> **WitnessGraph v1.3 在冻结语言模型（Qwen3.8-27B）与有限计算预算下，通过可验证的逻辑端点恢复、角色与密度双约束候选发现、以及反例驱动的确定性联合消歧，扩大可证明的关系空间，并在编译发布阶段保证粒度与语义的零静默丢失交付。**

### 为什么不升级 LLM 就能破局（三层实证根因）
1. **80.2% 的 OB-99 宏平均连接召回缺口在进入求解域之前**，且 `K=8 → 32` 收益严格为 **0**（1,345 个原生连接槽中 942 个仅 1 个非 OFF 候选）。问题不在搜索宽度或模型智商，而在**候选空间覆盖不足**（逻辑端点未接入、词干/角色盲区、可空/复合键缺席）与**值域探针误报失守**（跨实体词干碰撞、采样密度失效、跨文件族无验证笛卡尔展开）同源并存。
2. **决策层互斥过强 + Epoch-2 复核实质死代码**：99 湖 + 58 Burr 场景中 Epoch-2 复核数为 **0**（且 24 个含未决槽的 BI/FDA 湖全部无文档条款，`document_clauses=0`）；同时同源列强互斥把独立维度查找与折叠后的枢纽-卫星关系一并打平为 `OFF / UNDERDETERMINED`。
3. **编译与表达断裂造成确定性丢分**：OB 全部 `11/11` `projection` 漏边实锤为 4 张百万行大事实表末尾恰好 **1 行 EOF 截断**被整表丢弃；Burr 低分集中于声明式 PK-to-PK 继承被 `LOCAL` 偏置压制，以及布尔列族缺少合法目标表示。

---

## 二、双边两轮协商碰撞与最终裁决表

本方案由“本地独立取证”与“远端 `astramax` 两轮核验”交叉对拍产生，下表透明记录**采纳、修正与互相反驳**的关键技术决策：

| # | 协商议题 | 双方初始观点与关键碰撞 | 最终共识裁决 |
|---|---|---|---|
| 1 | **C1：11/11 `projection` 漏边** | 本地实测证明 OB-99 仅 4 张大事实表均系 EOF 末行单行截断（`rejected=1`，共 5,710,834 条有效行）；远端补充核查出 4 表共涉 **16 条原生已选关系**（11 条参考边）与 16 条 `missing_field` 度量，并指出有内部空行时不可盲用 `nrows=t.rows` | **采纳有界 EOF 无损发布**：增加 `certified_eof_prefix(r)` 严格充分条件（仅限 `rejected==1`、严格位于末条 accepted 之后且直达 EOF），显式设 `tags["bounded"]=True`，禁用 `ignore_errors`，并以精确双向 `EXCEPT ALL` / 频率一致性回读验证；`310643525` 客户边严格保留 `PARTIAL_REF`（1,880 孤儿），绝不升级 `STRICT_FK` |
| 2 | **A2：`TRANSPOSE_TABLE`（零匹配维表）** | 本地发现 4 湖 `Manufacturer.csv` 为转置维表；远端复核扩大至 **5 湖**（补充 `323781751`，仅 2×15 即 1 行数据），且查出官方 `eobverify.py` 不执行转置读取 | **纳入 Core（与 `PERIOD` 共用布局框架）**：按含表头原始矩阵 `2 <= r <= 16, 4 <= c <= 512` 提名，必须有外部角色 + 唯一键 + 严格覆盖锚定才选中（防普通宽表误判）；OB 编译器输出固定列 `UNION ALL` 确定性 SQL 实现转置 |
| 3 | **A1：三项精确率/召回源码 Bug** | 本地检出 `_words()` 复数 Bug、`column000` 漏屏蔽 `column_001..NNN`、`_DomainProbes` 缺异质词干门控与 512 采样截断；远端补充 `_profile()` 也是 8,192 采样（须改用 `ColumnarIndex.frequencies()`），并指出 `Patient ID → PtID` (`alignment=0`) 必须作为正控防误杀 | **全部纳入 Core（P0.2）**：① 保守词形还原（保留原签名优先）；② 优先基于 `Header.raw/path` 来源屏蔽合成列 + `^column\d+$` 兜底；③ 纯值域异质词干硬门控**仅在双侧均为高置信显式实体词干且不相交时触发**（不杀 `PtID` 等缩写），配合全列精确密度 `ndv/(max-min+1)` 与 `consider()` 多因聚合去重 |
| 4 | **Krama `legal` 227 条未匹配边** | 本地原以为 `column_003..005` 是主因并提议将 Krama 文件族整体后移；远端反驳并实测证明：`column_002..005` 去重仅 7 条，真正元凶是 `52×2` 两组州文件跨类别笛卡尔展开（208 条中约 **104 条零匹配错误展开**！） | **接受远端反驳，提前进入 Core**：保持天文等大规模区间索引在 Extended，但在 Core 中对 `pair_count <= 256` 的小规模文件族加入**精确成员对兼容矩阵验证**（消除零支持跨类展开、保持原 3 条 TP 不丢），直接拉升占总分 1/3 权重的 Krama 精确率 |
| 5 | **B1：`554151827` 枢纽-卫星与角色共存** | 本地指出 `554151827` 单槽 `link10` 团灭 10 条 1:1 边；远端复核 `patch.json` 修正关键细节：`Product.csv` 与 `Product (2).csv` 是完全一致的重复副本，折叠后为 **NU（非 UU）**，仅改 `UU` 会漏掉该湖 | **采纳“成员作用域敏感的中心-卫星槽位”**：中心资格 `HubEligible(H,K)` 检验词干锚定表名 + 成员级唯一键（`member_key_verified`），拆分 `(hub, key, satellite_role)` 共存槽位，并禁止生成卫星完全团、禁止重复计分 |
| 6 | **B2：反驳过度防御，确保 Epoch-2 真正触发** | 本地尖锐质疑 R1 的 T1（`>=20` 键）门槛过严会造出第二个零触发 `review.py`；远端核查 24 湖 152 槽后**承认质疑成立**（全部 24 湖 `document_clauses=0` 致 T4 为零，128 可核槽中仅 37 个满足 `>=20` 键、74 个满足 `>=5` 键），同时反驳我原举 `151159190` `dimgeography_store`（实测 63 行仅 52 唯一值，强选会产生扇出！） | **采纳分级可触发 T1–T3 + `ReviewTrace` 硬追踪**：① 所有 152 基线槽 100% 追踪；② T1 开放 5–19 键小域分级门槛（100% 覆盖无冲突）；③ **优先落地确定性 T3**（T3a 日历确定性推导如 `113826403`、T3b 限定词+独立构造如 `170685166`、T3c 小域来源命名空间如 `244046227` 的 `Source.Name + "-" + local_id`）及 T2 共现外键冗余消除（`151159190`）；④ 设定防零触发硬指标 |
| 7 | **C2：Burr 继承与布尔关系** | 本地检出 `unit_030/032/033` 继承低分与 `LOCAL` 偏置；远端查清 `unit_030` 无声明 FK（系双向 `name` 误连），`unit_032/033` 才是声明式 PK-to-PK 继承，并补充 **`unit_057 marriage` 负控**；同时查实官方 Burr (`JsonMapping.py`/`D2RQMapping.py`) 目前不支持无列引用静态 `ClassMap` | **精准双轨修复**：① 取消声明式 PK-to-PK FK 的无条件 `LOCAL` 偏置，满足真子集 + 子表特有属性 + >=2 子角色 + 无关联表冲突（守住 `marriage` 负控）时优先 `PK_INHERITANCE` 并退役冗余 FK/PK 属性；② `unit_005` 用通用同前缀布尔列族（>=3 列）提名；③ `GUARDED_ENTITY` 发射前必过 5 项官方 D2RQ/Burr 能力测试，未通过则**保留原布尔属性不静默删除** |
| 8 | **节奏收束与范围切分（Core vs Extended）** | 围绕导师“修一个版本、阶段性解决问题再给 Proposal”的指令，双方将 25+ 文件大改造收束为两期 | **达成两期清晰切分**：**v1.3-Core（12 主文件 + 2 运行时注册文件）**聚焦结构发现、精确验证、主动消歧与保真发布，A3 宽度 4 与 M:N 先进 shadow；**v1.3-Extended** 承接大规模 Krama 区间索引、正式 M:N/低覆盖发布、OB 三类条件映射与 DABstep `QuantitySpec`/算子泛化 |

---

## 三、v1.3-Core（一期冲刺）精确算法规格

> **五条不可违背的核心不变量**：
> **I1** 提名不构成证明（所有新增提名必过精确全量频率验证）；**I2** 弱关系绝不升级 `STRICT_FK`；**I3** 同一观测证据只计分一次；**I4** 非唯一/不完整关系必带粒度与范围标记；**I5** `UNKNOWN`（超预算）与 `UNDERDETERMINED`（等价反事实共存）严禁靠排序抹平。

### WP1（P0.1）：发布零断裂与完整账本（`delimited.py`, `ob.py`, `semantic.py`, `ob_checks.py`）
1. **EOF 有界无损发布**：
   - `certified_eof_prefix(r, t)` 要求同时满足：`status==OK`、`len(tables)==1`、delimited reader、`t.rows > 0`、`rejected == 1`、`conversion_errors == 0`、拒收位置经严格验证且 `first_rejected_position > last_accepted_position` 并直达物理 EOF、记录守恒成立。中间行坏行继续严格 `UNSUPPORTED`。
   - `ob.py:208` 放行 `certified_eof_prefix` 文件，强制单文件绑定并显式置 `tags["bounded"]=True`，沿用有界 `skiprows/nrows`（含内部空行时按末条接受记录位置算范围，绝不开启 `ignore_errors`）。
   - `custom_extensions` 如实记录 `completeness="PARTIAL_EOF", accepted_rows, rejected_rows, last_accepted_position, reader_spec_hash`。
   - `ob_checks.py` 对新开放 EOF 表增加**逐列双向 `EXCEPT ALL` / 精确频率一致性校验**，确保目标读取器 100% 复现 4 表全部 `5,710,834` 条 accepted 记录。
2. **`ExpectedViews` 账本**：投影前直接从原生 IR 枚举所有已选 `View`，强制每个 View 落入 `{Exact, Renamed, StructuralLoss, SemanticLoss, Unsupported, Rejected}` 之一，取消 `planned = list(coverage)` 的循环自证，拆分 `source or identity unavailable` 为 8 种细粒度原因码。

### WP2（P0.2）：A1 角色/类型补提名 + 精确率防火墙 + 小文件族成员兼容（`joins.py`, `keys.py`, `ob.py`）
1. **词法与合成列修复**：
   - `_words()` 在独立 token 级做保守英文单数化（辅音+`ies→y`、`sses/xes/ches/shes/zes→-es`、受控 `uses`、保护 `ss/us/is/series/species/analysis/business`），保留原始签名与归一化签名两档（原匹配分 > 还原匹配分）。
   - 合成列屏蔽：优先用 `not header.raw.strip() and not any(p.strip() for p in header.path)` 判定，`^column\d+$` 兜底，全面覆盖 `_match`、`_proposals` 复合兜底、`_DomainProbes` 和 B2。
2. **受控角色补提名 + `consider()` 多因聚合**：
   - 将目标单列键按语义原型（`IDENTIFIER` [含受控 `SK/BK`] / `TEMPORAL` [标准时间粒度] / `NATURAL_DIM` [高覆盖自然维键]）统一支持完整 token 角色包含 `T_x = Q_l ∘ T_y ∘ Q_r`（不截断保留修饰词，杜绝跨粒度直接等值，杜绝子串/编辑距离）。
   - 通用同名键（`id/index/key/code`）不全局放开，仅在有独立命名空间证人（DDL/文档/描述列一致/同源实体词干锚定）且非双侧密集自增序列时进入验证。
   - `consider()` 改为先按规范 `(left, right, pairs)` 聚合所有提名来源、证人与风险标记，再共享一次精确测量，避免先到弱路径或拒收路径遮蔽独立强路径。
3. **`_DomainProbes` 精确率双防火墙**：
   - **异质实体词干硬门控**：对 `value_only=True` 候选，若双侧均具高置信显式实体词干（如 `customer_id` vs `transaction_id`、`color_id` vs `store_sk`）或属非实体数值/序数/邮编撞入代理键（`postcode/weekday_number/quantity → *_id/*_sk`）且无独立命名空间证人 → 禁止直接发布（保留 `Patient ID → PtID` 等低置信缩写正控通道）。
   - **全列精确密度碰撞判定**：512 样本仅作提名，碰撞判定改用 `ColumnarIndex.frequencies()` 精确计算 `rho_X = |D_X| / (max D_X - min D_X + 1)`（保留分位数抗异常值保护），当目标为密集整数命名空间且 `span_X < 0.5 * span_Y` 且 `rho_X >= 0.25` 时标记 `range_collision`。
4. **有界文件族成员对兼容矩阵（提前止血 `kramabench-legal`）**：
   - 对 `pair_count <= 256` 的多成员推断关系，利用已缓存频率计算精确成员对匹配矩阵 `J[i,j] = Σ freq_L[i,k] * freq_R[j,k]`；对零支持成员对不生成无依据跨类连接，必要时拆分物理绑定确保发布矩形并集精确覆盖支持矩阵且守恒总匹配数。

### WP3（P0.3）：有界逻辑端点（`PERIOD` + `TRANSPOSE_TABLE`）与 `NULLABLE_LOOKUP`（`layouts.py`, `build.py`, `contracts.py`, `gates.py`, `typecheck.py`, `joins.py`, `keys.py`）
1. **`UNPIVOT_PERIOD_GROUP` 逻辑端点接入**：`layouts.py` 保留解析后的周期类型与标签；直接用表头标签与物理行数 `O(m + d_t)` 构造虚拟周期频率表，在 `discover_joins()` 中走标准精确验证（如 `101248502` 76/76 精确匹配、14,668 行守恒，保留空单元格与 `ordinal`）。
2. **`TRANSPOSE_TABLE` 布局候选**：
   - 对含表头原始矩阵 `2 <= r <= 16, 4 <= c <= 512`（涵盖 2×15 的 `323781751`），检验首列唯一文本属性名、首格键角色、首行其余单元唯一同构、后续行跨列类型一致；
   - **硬负控**：排除首行为周期标签、首列主要为度量名、普通交叉统计/相关矩阵、仅靠整数碰撞连出的伪锚点；必须有独立 `ExternalAnchor`（外部角色 + 唯一转置键 + 严格覆盖 + 无命名空间冲突，2 行矩阵额外要求首格词干与外部角色精确一致）才允许被求解器选中；
   - 在 `gates.py`/`typecheck.py` 注册独立 `TRANSPOSE` 算子，求解加入布局互斥与依赖约束 `z_orig + z_period + z_transpose = 1, x_join <= z_layout`；OB 编译器输出含第 0 行原始输入的确定性 `UNION ALL` SQL 并由 G8 验证单元格往返守恒。
3. **局部键恢复（Core）与非唯一 shadow**：
   - **`NULLABLE_LOOKUP`（Core 正式发布）**：放宽 `keys.py:171` 生成独立可空唯一键（非空严格唯一、`ucc(primary=False)`），与严格 `STRICT_FK` 隔离，记录 `target_nulls/source_nulls/orphans`，禁止充当全局 PK 或桥表身份。
   - **反例驱动局部宽度 4 细化 & `DOMAIN_ASSOCIATION`（M:N）**：Core 阶段实现精确频率验证与 `difference_sets()` 局部 hitting-set 验证，以 **shadow 模式** 记录收益与风险契约，正式发布留待 Extended。

### WP4（P0.4）：实用联合消歧与非零触发 Epoch-2（`topology.py`, `review.py`, `engine.py`, `enrichment.py`）
1. **B1 枢纽-卫星解死锁 + 角色共存**：
   - 成员作用域敏感的中心识别 `HubEligible(H,K)`（词干锚定表名 + 成员级唯一键，兼容 `554151827` 重复副本折叠后的 `NU` 态），将独立卫星按 `(canonical_hub, key, satellite_role)` 分槽共存；禁止形成卫星完全团、禁止同一观察证据重复计分、禁止误判为桥表多参与者。
   - 对同一源列的多目标非冗余维度查找，仅当证明独立功能（如日历属性推导）且无等价已有路径时拆槽共存，否则保留互斥与未决。
2. **B2 `ReviewTrace` + 确定性优先 T1–T3 证据采集器**：
   - 在 `reviews()` 所有 `continue` 之前建立 `ReviewTrace`，按稳定 `(source, column, role)` 签名全量追踪 `Scanned → Eligible → Tested → Discriminated → Changed → Published`（152/152 基线槽 100% 归因）。
   - **确定性 T1–T3 优先于 LLM 执行**（独立可复核新证据直接入求解，不依赖缺失的文档条款或二次投票）：
     - **T1（分级描述属性一致）**：5–19 键小域（100% 覆盖、0 冲突、描述 NDV≥3、竞争者有反例）与 ≥20 键常规域（≥90% 覆盖），取消同名列硬限制；
     - **T2（独立外键上下文，长度 ≤2）**：用已验证独立路径检验一致性或证明直接候选冗余（如 `151159190` 沿 `SalesTerritorySK` 63/63 精确一致）；
     - **T3（确定性功能与限定角色 — 最高 ROI 主力）**：
       - **T3a 日历功能**：目标唯一日期键精确推导 ≥2 个非等价日历属性（`113826403` 1,461 行全通过）；
       - **T3b 限定词+独立构造**：表/列剩余限定词精确交集 + 目标独立字段构造验证（`170685166` GDP 命名空间，绝不越过唯一性约束）；
       - **T3c 小域来源命名空间**：`>=3` 来源 + `>=2` 独立表证明复合构造 `Link = Source + sep + local_id` + 跨源局部 ID 冲突见证 + 目标具实体描述（定向验证 `244046227` 的 13 条 `Companies.Source.Name`）；
     - **T4（现有文档条款绑定）**：保留不变，无新证据绝不靠二次模型投票加证。

### WP5（P0.5）：Burr 继承/布尔族与 OB 受控计数（`topology.py`, `semantic.py`, `burr.py`）
1. **Burr `PK_INHERITANCE` 修复**：取消声明式 PK-to-PK FK 上 `topology.py:257` 的无条件 `LOCAL` 偏好；当满足 `declared_PK_to_PK_FK ∧ proper_observed_subset ∧ child_specific_payload ∧ >=2 child_roles ∧ no_association_conflict ∧ acyclic`（严格加入 `unit_057 marriage` 负控！）时优先 `PK_INHERITANCE`，编译同步输出 `subClassOf`、退役对应 FK bridge 并清理冗余技术共享 PK 属性。
2. **Burr 布尔列族与能力前置检查**：
   - 推广同前缀布尔列族模板发现（`>=3` 个共享前缀、不同参数词干、真值域精确的布尔列，覆盖 `unit_005` `relevant_for_*` 且零关键词硬编码）；
   - Core 先执行 5 项官方 Burr/D2RQ 静态常量 IRI 能力测试；测试未全部通过前，严禁伪造主键或复制主体 ID，且修改 `semantic.py:674-687`：**无等价目标表示时保留原布尔属性，禁止静默删除**。
3. **OB 受控计数（C3 收缩版）**：保留原 4 个数值度量名额，仅额外开放最多 **2 个** 经过字段绑定与明确粒度验证的计数度量（`COUNT_ROWS` / `COUNT_NON_NULL` / 业务身份 `COUNT_DISTINCT`，遵守 `ob_checks.py` 字段绑定要求，不盲目扩展 AVG/多字段公式）。

---

## 四、Core vs Extended 清晰边界与开发清单

### Core（一期：12 主文件 + 2 运行时注册文件）
| 阶段 | 工作包 | 涉及文件（`witnessgraph/` 下） | 退出与单步验证 |
|---|---|---|---|
| **Day 1** | **WP1 发布零断裂 + WP2 A1 提名与防火墙** | `config.py`, `recovery/delimited.py`, `compiler/ob.py`, `compiler/semantic.py`, `compiler/ob_checks.py`, `candidates/joins.py`, `candidates/keys.py` | 4 表 5,710,834 行双向等价回读 + 16 原生关系账本；复数/合成列/异质词干/全列密度负控与 `Patient ID→PtID` 正控全过 |
| **Day 2** | **WP2 文件族矩阵 + WP3 布局与可空键** | `recovery/layouts.py`, `build.py`, `candidates/contracts.py`, `runtime/gates.py`, `runtime/typecheck.py` | `legal` 零匹配跨类展开消除；5 湖转置 + 宽表负控；`101248502` 76 年份 / 14,668 行守恒；`NULLABLE_LOOKUP` + A3 shadow |
| **Day 3** | **WP4 B1/B2 消歧 + WP5 Burr/COUNT** | `candidates/topology.py`, `induction/review.py`, `induction/engine.py` | `554151827` 枢纽解锁无卫星团；152 槽 `ReviewTrace` 100% 归因与 T1–T3 改判；Burr `032/033` + `marriage` 负控 + 布尔能力测试；受控 COUNT |
| **后续评测** | **冻结 27B 统一全量回放与消融** | OB-99 (L0 + Auto)、Burr-58 (L0 + Auto)、DABstep Open-200 (`D0/D1/D4`) | 完整 11 项 OB 指标、三级消融表、成对 McNemar 统计（**不碰 `heldout_195_frozen.jsonl`**） |

### Extended（二期：Proposal 通过后的论文完整版扩展）
- 大规模 Krama 区间/时间窗口/分片索引与新科学格式恢复；
- `DOMAIN_ASSOCIATION`（M:N）、宽度 4 复合键与 50%–90% `SCOPED_REF` 的正式发布及下游防扇出执行策略；
- Burr 官方静态实体语法完整支持与 OB 三类条件映射（`CONDITIONAL_ENTITY/ATTRIBUTE/RELATION`）重构；
- DABstep `QuantitySpec` 展示尺度、`catalog` 逐根执行契约，以及 `blueprints.py` / `policies.py` 的领域无关原语与三级策略泛化收敛。

---

## 五、给导师 Proposal 的阶段性验收标准（预注册门槛）

> **提交 Proposal 的四大硬前提**：① 发布断裂闭环清零；② 同 27B 模型、同预算下 OB 召回与精确率**联合提升**；③ 至少 **两类核心算法机制**（逻辑端点、角色/密度提名、文件族验证、B1/B2 消歧）在独立消融与负控中获证（绝不靠纯工程修复充数）；④ Burr Real-4 与 DABstep 保持非退化。

| 验收层级 | 核心指标 | v1.2 冻结基线 | v1.3-Core 最低门槛 | 完整版期望目标 |
|---|---|---:|---:|---:|
| **机制硬红线** | 4 张 EOF 表无损恢复 & 11 参考边 / 16 原生关系账本 | 0 / 11 | **11/11（16 终态齐备、静默丢 0）** | 11/11 |
| | 5 湖转置维表 & `101248502` 周期展开（14,668 行） | 0 / 5, 0 | **5 湖识别（≥4 发布）& 76 年匹配** | 5/5 & 完整发布 |
| | 含扇出误报为 `STRICT_FK` / 卫星完全团 / `marriage` 误继承 | — | **全部为 0** | **0** |
| **B2 防零触发** | 152 基线未决槽追踪 / 执行测试 / 新区分证据 / 有效改判 | 0 / 0 / 0 / 0 | **100% / ≥15 / ≥6 / ≥4（≥2 独立湖，命中 ≥75%）** | ≥10 有效改判 |
| **OB 全量** | 99 湖 Domain Recall / Published Recall | 65.35% / 56.78% | **≥66.85% / ≥58.78%** | ≥68.35% / ≥60.0% |
| | 99 湖 Join F1 / Join Semantic F1 | 0.5785 / 0.5351 | **≥0.5885 / 不回退** | ≥0.600 / ≥0.550 |
| | 93 湖 TP / 未匹配发布边 / 边级 Precision | 571 / 336 / 62.95% | **≥591 / ≤330 / ≥64.0%**（新增边命中≥65%，原 TP 损失≤3） | ≥610 / ≤300 / ≥67.0% |
| | `kramabench-legal` 未匹配发布边（保原 3 TP） | 227 | **≤125** | ≤100 |
| | **OB 官方三组等权 Objective** | **0.3367** | **≥0.3417** | **≥0.3467+** |
| **Burr & DAB** | Burr-58 Macro F1 / Real-4 / `unit_032,033` | 0.7499 / 0.4670 | **≥0.7499 / ≥0.4670 / 032或033显著提升** | ≥0.755 / ≥0.48 |
| | DABstep Open-200 Official / Audited-Ext（`D0/D1/D4` 对照） | 82 / 84 | **≥82 / ≥84**（记录 `N01/N10` 净变，不增预算） | ≥86 / ≥88 |
| **成本与泛化** | Join 测量总量 / 建图耗时 / LLM Token / `Join K` | 6,742 / 1× / 1× / 8 | **≤1.30× / ≤1.25× / ≤1.10× / 保持 8** | 零新增模型轮次 |
