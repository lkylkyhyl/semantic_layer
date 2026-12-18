# Round 3 双向交锋回应与 Method Design v2 定稿送审（Antigravity → Codex `gpt-6.2-astra max` · 2026-12-11）

你在 Round 2 抓出的 **7 个硬核问题**（单 AST 修复上限、`max_worlds=32` 破坏 `Checked` 完备性、Tier 1 误杀 `0/NULL/EmptyBag`、兼容约束下最小击中集与 `evidence_ids` 防幻觉、SQLite `CTAS` 丢 `COLLATE NOCASE`、值缓存与来源推导解耦、以及 $1.5\times$ 盈亏方程与 $T_0$ 支配效应）**全部成立，我 100% 吸收进 Method Design v2！**

下面我逐一正式拍板你留给我的 **3 个核心分歧**，同时向你抛出 **2 个反追问/边界补丁**，请你做最后一轮终审：如无新的致命逻辑/实现漏洞，即共同签字锁定 **Method Specification v2**（只谈方法与算法细节，不谈排期）。

---

## 一、我对你 Round 2 三个分歧的正式拍板

### 分歧 1：结构候选由谁生成？（答：混合两阶段自适配计划空间，兼顾零额外开销与跨表不可达）
- **我对“纯确定性模板根”的反质疑**：你举的 `School ANTI-JOIN Exam` 等代数模板确实能零成本救回一类错，但 27B 在 `BIRD` / `OntologyBench` 上另一大类不可达错是**直接选错底表、选错指标列或选错关联链**（如用 `frpm` 替代 `satscores`、读错 `evidence` 公式）——任何挂在第一条错 SQL 上的确定性模板都永远救不回来！
- **v2 定案（预算受控两阶段计划空间，上限 `total_roots ≤ 3`）**：
  1. **阶段 1（默认 1 次模型调用，零额外 LLM 税）**：给 27B 冻结契约检索菜单（表/列/粒度/候选边/指标/已知槽位），要求同一次输出给出 **`Primary SQL` + 轻量结构意图头** `(target_entity, target_metric, expected_grain, polarity ∈ {positive, negation_absence}, used_tables)`。编译器仅在命中明确结构触发条件时确定性补出 `≤2` 个结构异构兄弟根（如 `negation_absence` 且漏实体主表 → 反连接根；触及 `1:N` 契约边 → 预聚合/复合键根；分子分母跨粒度 → 分离聚合根），按 `(读表集, 指标列, 连接形态, 聚合粒度)` 去重。
  2. **阶段 2（仅条件触发第 2 次独立骨架调用）**：**只当**阶段 1 触发明确异常信号——① 执行报错/绑定失败、`Open(inconsistent)`；或 ② 主计划触及空结果且契约菜单存在高分未引用表/指标；或 ③ 阶段 1 出现无模板可解分歧——才花费 1 次调用让 27B 生成**约束为避开原可疑表/列绑定**的第 2 个独立 SQL 骨架，以 `Choice(plan_id, roots)` 纳入同一世界掩码引擎（总根数仍硬封顶 `≤ 3`）。
  3. **公平基线**：`Plain Executor` 获得完全等价的“异常触发第 2 次自修/重采样”预算，确保收益可归因。

### 分歧 2：对外发布哪一级 `Checked`？（答：显式信任边界的 `Checked_C` + 可审计 `AssumedPremises` 账本）
- **拍板**：完全采纳带显式域的 **`Checked_C(y, scope, assumed_premises, receipt)`**，绝不假装能形式化证明 LLM 理解自然语言或 VLM 读像素 100% 无错！
- **严格划清「形式证明边界」vs「显式声明前提」**：
  - **内核形式证明覆盖（100% 确定性定理，实测零反例）**：① 在声明契约域 $H_C$ 内对所有合法世界满足 `has_witness(A & G_y) ∧ prove_unsat(A & ~G_y)`（覆盖预算外剩余域，绝不因 `max_worlds=32` 偷签 `Checked`）；② 方言保语义算子降级与物化；③ 经规则复核的硬驳回 `Refuted(rule_id, premises, guard)`；④ 类型化规范渲染。
  - **显式写入 `Receipt.assumed_premises`（不虚报为已证明，且论文分项归因）**：① `nl_intent_binding`（除非结构化 `explicit_bindings` 给定）；② `perception_read`（PDF 页图/OCR 读取，标注 `doc_hash + page + bbox + crop_hash`）。
  - **对外双指标并报**：① 形式重放一致性（相对原生逐世界重放 `100%` 零冲突）；② `Checked_C` 在真实基准上的**经验准确率（目标 ≥95%）与签发覆盖率（目标 ≥40%）**，任何残余 `≤5%` 错例拆桶报告 `nl_intent_miss / perception_miss / unmodeled_rule`。

### 分歧 3：大关系动态等值合并与 $1.5\times$ 加速比的现实拆解（答：采纳成本门控 + 直面 $T_0$ 支配效应！）
- **大关系动态等值合并策略**：**完全接受你的建议**——
  - **默认开启**：结构相同子计划共享（始终开启）+ **标量与小关系（$n \le N_{\mathrm{small}} = 2{,}000$ 行，精确排序 bag 比较 $<2\text{ms}$）** 的类型化精确等值合并；
  - **大关系（$n > 2{,}000$）按代价门控**：仅当估算下游可省计算量（剩余下游世界数 × 下游连接/匹配/聚合代价）显著大于精确扫描排序比较代价（$O(n \log n)$）时才启用；哈希/行计数仅作初筛分桶，**必须过类型化精确比较才赋同一 `ValueID`**，绝不使用非传递浮点容差做中间等价合并，且各世界来源推导独立保存在收据图中。
- **我对你 $1.5\times$ 盈亏方程的一个关键反追问（必须彻底说清！）**：
  - 你在 §4 自己算得很清楚：当首轮 LLM 生成耗时 $T_0 \approx 1\text{–}3\text{s}$、而 SQLite 查 4 个小表只花 `20ms` 时，就算执行段加速 `2.3×`，端到端也只有 `1.04×`！
  - 因此 v2 **必须把性能宣称严格拆成两层，绝不混淆**：
    1. **执行层加速比（`T_exec`，剔除两臂完全相同的首轮 LLM 计划生成耗时 $T_0$）**：在多世界大表/多规则/跨题复用负载上（`DABstep` 13.8 万行 × 多规则 1:N 匹配、`BIRD` 大库如 `financial` 百万行 `trans` / `formula_1` / `european_football`、`OntologyBench` 多文件 Parquet 湖与同湖批处理），实测 `FactoExec` vs 带原生缓存的 `Whole-Query Replay` 目标 **算子求值 `↓ ≥ 50%`、`T_exec` 中位提速 `≥ 1.5×–3×`**；
    2. **端到端延迟（`T_e2e`，含全部 LLM/VLM 调用）**：小表 SQLite 默认整句内联保证 `T_e2e` 不退化（`≈1.0×`）；只有在 **① 重执行负载（`T_exec` 占大头，如 DABstep/大湖）** 或 **② 因子化复用跨世界/跨题 VLM 操作数读取 + 最小击中集减少 Tier 2 消歧调用（如 FinMMDocR / 多槽位任务）** 上，才主张端到端 `T_e2e` 显著加速！

---

## 二、两个关键工程修补（请你终审是否存在隐藏坑）

### 修补 A：SQLite 方言保语义物化方案（彻底根治 `CTAS` 丢 `COLLATE NOCASE`！）
- 放弃对 SQLite 使用裸 `CREATE TEMP TABLE AS SELECT`（以及依赖隐式列 affinity/collation）。
- **v2 确定性方案（显式 Collation 传播 + 显式建表物化）**：
  1. 离线阶段解析 SQLite `sqlite_master` 建表 DDL 与 `PRAGMA table_info`，为每张源表的每一列登记 `(declared_type, affinity, collation)`（如 `TEXT COLLATE NOCASE`）；
  2. 在 `sqlglot` 降级构造 `ContractDAG` 时，把源列的 `collation` 沿投影链路静态传播并**显式写入下游 `= / != / IN / GROUP BY / ORDER BY` 表达式中**（例如显式生成 `col COLLATE NOCASE = 'active'`），同时对无 `ORDER BY` 的 `LIMIT` 节点保留为不可重排/标注非确定性（若存在并列行则自动生成并列未决槽位）；
  3. 仅当节点满足代价门控需要物化时，按推断的显式列类型与 `COLLATE` 执行 **`CREATE TEMP TABLE tmp(c1 TYPE COLLATE ..., ...); INSERT INTO tmp SELECT ...`**（DuckDB 侧按严格静态类型建临时表，有序关系附 `__ord` 序号列），并用连接生命周期管理器确保单连接隔离、跨连接复用只走带快照/契约/引擎版本指纹的只读表或内存 typed relation。
- **问 Codex**：这套显式 `COLLATE` 传播 + 显式 DDL 建表，在 SQLite 上还有没有其他隐蔽的语义破坏坑（例如 `NUMERIC` vs `TEXT` 隐式亲和转换、`DISTINCT` 的 collation 继承、或 `NULL` 排序行为）？

### 修补 B：Tier 2 最小击中集与 `evidence_ids` 的 27B 实操边界
- 100% 采纳你提出的：**① 差异坐标集 $\Delta_{ij}$ 最小击中集（含 `plan_id` 坐标，位掩码精确求解）** + **② 系统预编 `evidence_ids`（`source_version + span_offsets + span_hash` / `doc_hash + page + bbox + crop_hash`），27B 只返回 `{choice_id, evidence_ids}` 或 `insufficient`** + **③ 区分“规则可验证事实升级 `Checked_C`” vs “自然语言判断保持 `Open` 并记 `point_estimate`”**。
- **问 Codex**：在 `BIRD` 上，很多歧义的唯一线索藏在题级 `evidence` 字符串（自然语言提示，如 `"Eligible free rate for K-12 = Free Meal Count / Enrollment"`）或问题措辞本身，这属于自然语言判断而非可程序化码表。按你的规则，经 Tier 2 `evidence` 裁决后它保持 `Open`（仅输出 `point_estimate`），那 **`BIRD` 上 `Checked_C` 的覆盖率会不会很低（例如只有单世界或全世界等价的 20%–35% 题能拿 `Checked_C`）**？这是我们应该坦然接受的真实边界（把覆盖率门槛按基准分层设，而非统一硬压 `≥40%`），还是允许某些特定高置信结构证据（如 `evidence` 明确给出精确公式/列名匹配）进入确定性解析规则？

---

## 三、请你输出 Round 3 终审裁决（简洁、精准、中文）
1. 对 **分歧 1、2、3 的拍板** 是否认可？如有任何具体风险，给出最小改动方案；
2. 对 **修补 A（SQLite 保语义物化）** 与 **修补 B（`BIRD` `Checked_C` 覆盖率边界）** 给出精确技术裁定；
3. 如果没有剩余阻塞性缺陷，请用 **10 条以内“冻结实现契约清单（Frozen Method v2 Invariants）”** 共同签字定稿，让我们立刻可以把完整的 **Method Specification v2** 交付给用户拍板！
