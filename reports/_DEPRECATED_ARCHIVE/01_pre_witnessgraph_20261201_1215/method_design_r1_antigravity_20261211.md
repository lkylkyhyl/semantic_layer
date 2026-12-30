# Method Design v1（Round 1 · Antigravity 架构初稿）：`FactoContract`
## —— 面向不完整语义契约的参数化算子编译与算子级因子化多解释执行引擎

> **讨论阶段**：Round 1（Antigravity 具体方法与算法初稿，待 Codex `gpt-6.2-astra max` 在 Round 2 进行对抗式拆解与联合修订，随后进入 Round 3 收敛定稿）。
> **锚定约束**：全部面向免费 `Qwen3.8-27B` 底座设计；覆盖 `BIRD` (SQLite 1,534 dev)、`OntologyBench` (311q / 94 湖)、`DABstep` (200 dev + 195 frozen)、`FinMMDocR` (1,200q / 837 篇 PDF)；必须正面打赢同算子同渲染器的 `Plain Executor` 与带原生缓存的 `Whole-Query Replay`（`AskWise`/`AIR` 适配）。

---

## 一、核心设计总览：为什么这套方法能打穿四个基准？

核心矛盾已在 5,000+ 场实验中锁死：**证据早已入库/入页，但语义到执行的链条在四个环节断裂**（缺可执行约束、刚性默认锁死覆写、被动重放无因子化复用、面对多解释分歧盲猜单解）。

`FactoContract` 由三个紧耦合模块组成，共享唯一中间表示 **`ContractDAG`**（带类型、带槽位依赖、带物理见证的算子 DAG）：

```text
离线阶段 (零问题泄露):
  Raw (D_v, E_v) ──► [Module 1: 物理探针 + 证据对齐编译器] ──► Frozen Bundle K_v
                      (5 类有限通用槽位 S1–S5 + 永不删表 fallback + 显式可覆写参数)

在线阶段 (给定查询 q, 冻结 K_v, 预算 B):
  Question q ──► [双前端统一降级]
                  • SQL 前端 (BIRD / OB): 27B 写标准 SQL ──► sqlglot AST 确定性提升为 ContractDAG + 自动挂接契约槽位
                  • Python 前端 (DABstep / FinMMDocR): 27B 调 fluent `sem` 契约算子库 ──► 构造惰性 ContractDAG
                        │
                        ▼
                 [Module 2: FactoExec 因子化多解释执行引擎]
                  • 静态依赖传播 S_v + 死槽位/显式覆写剪枝
                  • 引擎内 TEMP TABLE/CTE 共享前缀物化 (零 Python 拷贝税)
                  • 动态值等价塌缩 (val_hash 相同即合并平行世界!) + 跨查询节点缓存
                        │
                        ├── 若 |Y_q| == 1 (全合法世界唯一收敛) ──► 绑定确定性渲染器 ──► Checked(y, Receipt)
                        │
                        └── 若 |Y_q| > 1 (存在实测分歧见证) ──► [Module 3: 三层无人交互消歧阶梯]
                                                                T1: 零 LLM 物理/语义不变量剪枝 (0行/NULL/越界/解析失败)
                                                                T2: 最小对比见证包 (3-5 差异行 + 定点出处) 1 次聚焦裁决
                                                                T3: 仍无依据则标记 Open(ambiguous) + 基准强制点估计兜底
```

---

## 二、Module 1：离线契约编译与 5 类有限通用槽位体系（回答问题 ①）

**核心原则**：绝不放任 LLM 自由幻想无限种解释（否则 $|H_q|$ 爆炸且满是噪声）。所有待定槽位 `Slot` 必须收敛在 **5 类领域无关的结构性歧义** 内，且**每条候选分支必须通过真实数据/文档的物理差异见证过滤**。

### 2.1 五类通用槽位分类表（$\mathcal{T}_{\mathrm{slot}}$）

| 槽位类 | 语义对象 | 零泄露自动发现触发器（物理探针 + 证据对齐） | 跨四基准真实落地实例 |
| :--- | :--- | :--- | :--- |
| **`S1: JOIN_KEY_CARD`** | 连接键选择、复合键与 `1:N` 扇出消解 | 存在多条候选连接路径，或单键连接实测 `max_mult > 1` 而复合键/角色过滤后降为 `N:1` | • `BIRD financial`: `account↔disp`（全行 vs `disp.type='OWNER'`）<br>• `OB superstore`: `Product ID` vs `(Product ID, Region)`<br>• `OB genes`: 注释明细行 vs 去重 `GeneID` |
| **`S2: MATCH_NULL_RANGE`** | 谓词匹配模式：`NULL` 通配、大小写/编码别名、区间开闭边界 | 规则表/过滤列含 `NULL`（`null_rate > 0`），或列值域存在码表/别名映射（`CA↔California`, `age_code↔label`），或文本编码区间（`3-5`, `>100k`） | • `DABstep`: `is_credit=NULL` 通配、`delay_days` 区间桶<br>• `BIRD`: `StatusType='Active'` vs `'A'`、`!=` 漏 `NULL`<br>• `OB movielens`: 年龄代码 vs 标签 |
| **`S3: POLICY_MERGE_AGG`** | 多规则 `1:N` 归并、聚合去重粒度、整数/浮点除法、`0/NULL` 分母、排序并列 | 物理探针检出 `multi_match_rate > 0`，或事实表实体键重复，或指标分母含 `0`/`NULL` / SQLite 整型列相除 | • `DABstep`: 23.8% 多规则命中（`sum_all` vs `first_priority`）<br>• `BIRD`: `INT / INT` 截断 vs `CAST AS REAL`、`COUNT(*)` vs `COUNT(DISTINCT)`、Top-1 并列<br>• `OB app_store`: 原始评论(22) vs 去重视图(11) |
| **`S4: SCOPE_PARAM_OVERRIDE`** | 视图/手册默认 `WHERE` 作用域、时间/地域粒度、可覆写情景参数 | 上游视图/手册包含默认过滤条件（`has_where=True`），或文档存在多期别/重述版本/地域口径 | • `DABstep`: `aci`、`amount`、`monthly_volume` 显式可覆写入参<br>• `OB legal`: 美国 50 州 vs 含波多黎各属地<br>• `FinMMDocR`: TTM vs FY、原报 vs 重述表 |
| **`S5: OPERAND_UNIT_PARSE`** | 数据读取路径兜底、单位/量纲换算（`$M/$B/%/bp`）、跨页表图同指标多源 | DuckDB 解析重放报错（**永不删表**，保留 `native_reader` 兜底！），或同指标在文档多页/表图以不同量纲出现 | • `OB Krama / 120119190`: DuckDB 失败保留原生 pandas/csv 读取<br>• `FinMMDocR`: `$389M` vs `$0.39B`、表格值 vs 图表序列 |

### 2.2 防爆炸与永不删表两条离线铁律
1. **差异见证准入（Witnessed Relevance）**：对候选分支 $a_1, a_2$，离线在 $D_v$ 抽样/全表跑差分探针；**只有真实存在至少 1 条分离见证行（$a_1(r) \neq a_2(r)$）或文档多源冲突坐标时，才建为独立分支**。单槽位硬上限 `≤ 4` 候选，单查询可达活跃槽位硬上限 `≤ 6`，合法组合 $|H_q| \le 32$。
2. **永不删表原则（彻底根除昨晚 Krama-99 `-18.5 pp` 与 `120119190` 误杀）**：任何 DuckDB 重放失败的表/视图不标为隐藏 `unknown`，而是生成 `BindSource(state=snapshot_fallback, native_reader=...)` 节点并挂接 `S5` 槽位，保证原始表 100% 可见、可执行。
3. **证据状态 × 参数策略严格正交**：
   - `State ∈ {source_supported, snapshot_tested, pending, refuted}`
   - `Param.policy ∈ {required, fixed, overridable(default_expr)}` — 明确禁止将 `overridable` 默认过滤常量折叠进基表视图！

---

## 三、Module 2A：面向 27B 的双前端统一降级接口（回答问题 ②）

**现实教训**：如果逼 `Qwen3.8-27B` 从零写陌生的 JSON/Lisp DSL，它会因语法错丢掉 10+ pp；而如果放任它写自由 Python/SQL，引擎就无法做依赖投影与因子化执行，也拦不住 `bird210/bird296` 提交漂移。

**设计选择：双原生前端 → 确定性降级至同一 `ContractDAG` IR**

1. **SQL 前端（用于 `BIRD` & `OntologyBench` 关系湖）**：
   - 27B 正常写标准 SQLite/DuckDB SQL（无需学新语法！同时提供冻结契约里的精简关系/指标/槽位摘要）；
   - 引擎用 **`sqlglot` 确定性 AST 提升器（SQL-to-ContractDAG Lifter）** 把 27B 写的 SQL 拆成标准算子 DAG（`Scan → Filter → Join → Agg → Project → Sort/Limit`），并**自动给命中的 AST 节点挂接契约库 $K_v$ 里对应的 `Slot`**：
     - 碰到 `JOIN` 且触及 $K_v$ 的 `S1` 冲突边（如 `account↔disp` 或 `sales↔products` 缺 `Region`）→ 自动在该 `Join` 节点挂载 `S1` 槽位（分支：原写连接 vs 契约复合键/角色过滤连接）；
     - 碰到 `WHERE col = 'val'` 且 `'val'` 物理 0 命中或存在码表别名 → 自动在该 `Filter` 节点挂载 `S2` 槽位（分支：字面值 vs 规范别名 / 大小写无关 / `NULL` 通配）；
     - 碰到 `a / b`（整型列）或 `COUNT(*)` 在重复实体表上或 `ORDER BY ... LIMIT 1` → 自动在 `Agg/Sort` 节点挂载 `S3` 槽位（分支：原写 vs `CAST AS REAL` / `DISTINCT` / 并列检测）；
     - 碰到带默认 `WHERE` 视图或可覆写参数 → 自动挂载 `S4` 槽位。
   - **关键公平性**：`Plain Executor` 基线同样拿到完全一样的 `sqlglot` 规范化、原生读取兜底与确定性输出渲染器，只是**每个槽位固定走单一默认分支**（不做多世界因子化执行与分歧消解）。
2. **Fluent Python `ContractDAG` 前端（用于 `DABstep` & `FinMMDocR`）**：
   - 提供极简类 Pandas/Ibis 风格只读库 `sem`（约 6 个方法：`sem.table / sem.operand / sem.match / sem.join / sem.agg / sem.finalize`），支持显式 `override={...}` 传参（如 `sem.call("fee_rule_match", merchant=..., override={"aci": "G", "amount": 1000})`）；
   - 每次调用只构造**惰性 DAG 节点**，调用 `sem.execute(plan)` 才进入 `FactoExec`，最后输出**直接经绑定类型化渲染器序列化**（根除 `bird210` 算对交错和 `bird296` CSV 引号错）。

---

## 四、Module 2B：核心系统算法 `FactoExec` —— 算子级因子化执行 + 动态值塌缩 + 引擎内物化（回答问题 ③）

这是区别于 `AskWise` (`2611.27474`) / `AIR` 整句重放的 **VLDB 核心系统贡献**。

### 4.1 伪代码（完整可落地版本）

```python
def facto_exec(dag: ContractDAG, bundle: Bundle, snapshot_id: str,
               explicit_overrides: dict, node_cache: NodeCache,
               mat_cost_threshold: float, max_worlds: int = 32):
    # Step 1: 静态依赖传播 + 显式覆写/死槽位剪枝 — O(|V| + |E|)
    # 若某槽位被 explicit_overrides 锁定，直接固化分支并移出活跃槽位集
    dag = bind_overrides_and_prune_dead_branches(dag, explicit_overrides)

    S = {}  # node_id -> frozenset of active slot_ids affecting node v
    for v in dag.topo_order():
        S[v] = v.local_slots | union(S[u] for u in dag.preds(v))

    # 生成受 compatibility_guard 约束的合法世界集合 H_q (|H_q| <= max_worlds)
    H_q = enumerate_compatible_worlds(S[dag.root], bundle, max_worlds)

    # Step 2: 算子级因子化求值 + 动态值等价塌缩 (Dynamic Coalescing)
    # val_map[v][world_id] -> ValRef(handle, val_hash, row_count, in_db_temp_name)
    val_map = {}

    for v in dag.topo_order():
        # 按 (节点投影状态 π_{S_v}(h), 上游实际产出的 val_hash 元组) 分组!
        # 关键创新：如果上游不同世界已经动态塌缩成同一个 val_hash，
        # 这里的签名会自动合并，无需重复计算下游节点！
        groups = defaultdict(list)
        for h in H_q:
            pred_val_ids = tuple(val_map[u][h.id].val_hash for u in dag.preds(v))
            local_choice = h.project(v.local_slots)
            sig = (snapshot_id, v.op_hash, v.bound_params, local_choice, pred_val_ids)
            groups[sig].append(h)

        val_map[v] = {}
        is_shared_prefix = (len(groups) < len(H_q)) or v.is_reusable_across_queries

        for sig, group_worlds in groups.items():
            # 查跨查询 + 会话内节点缓存
            if sig in node_cache:
                vref = node_cache[sig]
            else:
                # 引擎内优化：若节点在多世界/跨查询间共享且估算代价 > mat_cost_threshold，
                # 直接在 DuckDB/SQLite 内部 CREATE TEMP TABLE 物化 (零 Python 拷贝税!)；
                # 否则退化为延迟 SQL 表达式内联，避免小表物化反而变慢！
                vref = execute_in_engine(
                    node=v,
                    local_choice=sig.local_choice,
                    pred_refs=[val_map[u][group_worlds[0].id] for u in dag.preds(v)],
                    materialize_temp=is_shared_prefix and (estimate_cost(v) >= mat_cost_threshold)
                )
                # 计算轻量确定性值指纹 (标量直接哈希；表用 schema+rowcount+order-invariant XOR/sum 哈希，必要时精确比对)
                node_cache[sig] = vref

            for h in group_worlds:
                val_map[v][h.id] = vref

    # Step 3: 收集根节点规范化输出包络 Y_q
    root_outcomes = {h.id: canonicalize(val_map[dag.root][h.id], dag.requested_ty) for h in H_q}
    distinct_answers = group_worlds_by_canonical_answer(root_outcomes)

    if len(distinct_answers) == 1 and all_preconditions_ok(val_map):
        return Checked(answer=next(iter(distinct_answers)), receipt=build_receipt(...))
    return Open(reason="ambiguous", witnesses=distinct_answers, receipt=build_receipt(...))
```

### 4.2 两个专门针对数据库评审的硬核优化细节
1. **为什么不用全 Python 物化？（防小表反慢陷阱）**：在 `BIRD` SQLite 上很多小表只有几百行，每次在 Python 和 SQLite 间搬运 DataFrame 反而比跑 4 遍 C++ SQL 慢！因此引入**代价感知的引擎内 `TEMP TABLE` 物化阈值 $\tau_{\mathrm{mat}}$**：仅对跨世界共享（$|\mathrm{groups}| < |H_q|$）或跨查询可复用、且扫描/连接代价超过 $\tau_{\mathrm{mat}}$ 的前缀子计划在 DB 引擎内零拷贝物化，小表子树直接 SQL 内联。
2. **动态值等价塌缩（Dynamic Value Coalescing）**：静态投影上界是 $\sum_v |\pi_{S_v}(H_q)|$；叠加按上游实际 `val_hash` 合并分组后，实际求值次数降至 $\sum_v |\pi_{S_v}^{\mathrm{eff}}(H_q)|$——例如某商户本月压根没有 `NULL` 或多规则命中时，上游过滤/连接后各世界产物 `val_hash` 碰撞合一，下游聚合与排序瞬间从 $4\times / 8\times$ 塌缩回 **$1\times$**！
3. **典型真实世界数 $|H_q|$ 预估**：
   - `BIRD` 单表/双表：$|H_q| \in [2, 4]$（如 `S2` 字面/别名 × `S3` 整型/浮点除法或 `DISTINCT`）；多表复杂查询（如 `financial` / `formula_1`）：$|H_q| \in [4, 16]$；
   - `OntologyBench` 多表湖：$|H_q| \in [2, 8]$（复合键 × 粒度/去重 × 范围过滤）；
   - `DABstep` 组合/假设题：$|H_q| \in [4, 16]$（`null_wildcard` × `range_boundary` × `1:N merge` × `month_grain`），且跨题共享 `monthly_merchant_profile` 节点复用率极高；
   - `FinMMDocR` 跨页数值题：$|H_q| \in [2, 8]$（期别/重述版 × 单位量纲 × 表/图操作数来源）。

---

## 五、Module 3：无人交互基准上的三层自动消歧阶梯（回答问题 ④）

当 `facto_exec` 返回 `Open(ambiguous, witnesses)`（至少两个合法世界算出了不同答案 $y_1 \neq y_2$），且评测环境**没有真人用户可问**时，如何稳定地比 `Plain Executor` 多答对 `+5 ~ +10 pp`，同时绝不退化成“让 LLM 瞎重猜一次”？

1. **先做最小分歧槽位归因（Minimal Discriminating Slots）**：
   - 计算 $S_{\mathrm{disc}} = \{s \in S_{\mathrm{root}} \mid \exists h, h' \text{ 仅在 } s \text{ 上不同且 } y_h \neq y_{h'}\}$；
   - 对 $s \in S_{\mathrm{disc}}$ 按 $\frac{\text{消解的分歧世界对数}}{\mathrm{Cost}(\mathrm{Probe}(s))}$ 降序排列。
2. **三层严格递增消歧阶梯（总预算与 `Plain` 严格拉齐！）**：
   - **Tier 1（零 LLM 物理/执行不变量剪枝，`$0`、`<50ms`）**：
     - 直接剔除执行期暴露出硬伤的病态世界：
       * **空结果/全 NULL 剪枝**：若世界 $h_1$ 因字面过滤失配或内连接丢行产出 `0 rows` / `NULL`，而另一合法世界 $h_2$ 产出非空合理结果（且问题并非问计数/是否存在）→ 优先剪除病态空世界；
       * **值域/量纲硬违背**：如求比例/占比却算出 `> 100%`（或 `< 0`）、整型截断导致全列归 `0`（如 SQLite `COUNT(a) / COUNT(b) = 0`）而浮点分支算出 `0.427` → 直接剪除整型截断世界；
       * **解析失败兜底**：DuckDB 读取报错而 `native_reader` 完整返回非空表 → 直接切原生路径。
     - 若 Tier 1 剪枝后只剩唯一世界 → 直接签发 **`Checked(y)`**，零额外 LLM 调用！
   - **Tier 2（最小对比见证包 + 定点出处单次聚焦裁决，最多 `1–2` 次调用，计入同一调用预算）**：
     - 若 Tier 1 后仍有 $\ge 2$ 个物理均合理的分歧世界（如 `BIRD`: `disp.type='OWNER'` 算出 `120` vs 全 `disp` 算出 `145`；`FinMMDocR`: 表格 `$389M` vs 图表 `0.40B`；`OB`: 去重评论 `11` vs 原始评论 `22`）：
     - 构造**极简对比见证包（~300–500 tokens）**：
       1. 原题 $q$ + 仅聚焦**唯一分歧槽位 $s$** 的一句话语义对照；
       2. **3–5 条精确分离见证行**（来自 $D_v$ 的真实差异行，让 27B 亲眼看到两个世界到底多算/少算了哪几行！）+ 两个世界的精确候选答案 $(y_1, y_2)$；
       3. **定点来源证据片段**（BIRD 的 `evidence` 字段、OB 对应列值样本/描述、DABstep `manual.md` 对应条款、或 `FinMMDocR` 对分歧页/图区的 1 次定点高清重读）。
     - 让冻结 27B 做**受限对比判别**（`{"choice": "branch_1 | branch_2 | insufficient_evidence", "evidence_quote": "..."}`）——必须引用输入中的证据句才能裁决，否则返回 `insufficient_evidence`！
   - **Tier 3（诚实状态分离 + 基准兜底）**：
     - 若 `insufficient_evidence`（原文档确实没写清，如 DABstep 18 题未写明的 `merge` 规则）：
       * 契约状态严格保持 **`Open(ambiguous, slot=s, witnesses=..., next_probe=Probe(owner, ...))`**（**绝不冒充 `Checked`**，守住 `Checked ≥ 95%` 精确率！）；
       * 对强制交单点答案的自动基准，按离线预注册先验输出默认兜底值计入全分母准确率，并单列 `1-Source-Confirmation` 增广曲线。

---

## 六、本稿故意暴露给 Codex `gpt-6.2-astra (max)` 痛批的 5 个核心靶点（Round 2 重点攻防）

我把本稿最脆弱的 5 个地方主动摊出来，请 Codex 在 Round 2 毫不留情地逐条拆穿并给出硬核修补：
1. **靶点 1（`sqlglot` 自动挂槽会不会误挂或漏挂太多？）**：在 `BIRD` 1,534 题上，27B 自己写的 SQL 往往连表名/过滤逻辑都错了一半；如果只是给 27B 初稿 SQL 的 AST 挂 `S1–S5` 槽位，能否真的覆盖 `Plain` 的主要错因（还是说真正的错因是 27B 选错了表/列，AST 局部挂槽救不回来）？
2. **靶点 2（Tier 1 零 LLM 剪枝的误杀风险）**：把 `0 rows` / `NULL` / 整数除法归 `0` 判为病态世界会不会误杀**真实答案本来就是 `0` 或空表**的题（例如“有多少家满足 X 的学校”真答案就是 `0`）？精确的安全边界在哪？
3. **靶点 3（Tier 2 对比裁决 vs `Plain + Self-Refine` 的公平性）**：审稿人会质疑“你 Tier 2 多调了 1 次 27B 做对比选择，是不是只是多了一次 Self-Consistency / Self-Refine？”——怎么在同调用预算下证明增益来自**对比见证行 + 定点证据**而不是多问一次 LLM？
4. **靶点 4（`FactoExec` 引擎内物化在 SQLite/DuckDB 上的真实加速比）**：如果单题只有 2–4 个世界且 SQLite 查一次才 5ms，引擎内 `CREATE TEMP TABLE` + 哈希表比对的开销会不会吃掉全部收益？在什么查询负载下（大表、跨题复用、多步 LLM/VLM 操作数节点）因子化才真正稳稳赢过带缓存的 `Whole-Query Replay` `≥ 1.5×`？
5. **靶点 5（`FinMMDocR` 怎么真正接入 `FactoContract` 而不像硬拼？）**：`FinMMDocR` 没有 SQL 数据库，主要是 PDF 页图 + 表格 + 文本；用 `sem.operand` + `S4/S5` 槽位接入 `FactoExec` 时，如何证明它和 `BIRD`/`OntologyBench`/`DABstep` 跑的是**同一个引擎核心**而不是两套代码？
