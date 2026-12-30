# 冻结版核心方法规范（Method Specification v2 · `FactoContract`）
## Antigravity × Codex (`gpt-6.2-astra max`) 三轮对抗式联合定稿 · 2026-12-11

> **三轮联合演进原始记录**：
> - Round 1（Antigravity 方法初稿与 5 大靶点）：[method_design_r1_antigravity_20261211.md](file:///d:/semantic_layer/reports/method_design_r1_antigravity_20261211.md)
> - Round 2（Codex `gpt-6.2-astra max` 19 KB 系统级拆解与反提案）：[method_design_r2_codex_reply_20261211.md](file:///d:/semantic_layer/reports/method_design_r2_codex_reply_20261211.md)
> - Round 3（Antigravity 拍板与补丁送审 → Codex 终审签字）：[method_design_r3_prompt_20261211.md](file:///d:/semantic_layer/reports/method_design_r3_prompt_20261211.md) · [method_design_r3_codex_reply_20261211.md](file:///d:/semantic_layer/reports/method_design_r3_codex_reply_20261211.md)

---

## 一、论文核心定位与两大可证主张（目标：VLDB / SIGMOD Research Track）

- **题名方向**：*Executing Analytical Queries over Incomplete Semantic Contracts*（在不完整语义契约上执行分析查询）
- **核心问题**：给定冻结数据快照 $D_v$ 与伴随不完整证据 $E_v$（手册、模式、页图/表格、或上游不完美本体），如何在固定预算下把部分确定的业务口径编译为**带显式可覆写参数与待定槽位的可执行算子契约**，并在查询期以**算子级因子化多解释执行**算出可审计的规范答案、精准暴露能改变答案的分歧、同时显著降低多解释与跨查询执行成本。
- **两大硬核主张（均有严格数学边界与实测口径）**：
  1. **语义正确性与完备覆盖**：在明确声明的解释域 $H_C$ 内，`FactoExec` 因子化执行与原生逐世界重放产生 **100% 相同的类型化答案**，同时为每个世界保留独立证据来源；只要预算外或未证伪的剩余域里仍存在可能改变答案的解释，系统绝不偷签 `Checked_C`，而是明确输出缺口与最小分歧见证。
  2. **系统级因子化复用与可控消歧**：通过对共享子计划做结构共享、保语义切点物化、成本门控精确值合并与跨查询缓存，相对同等候选与缓存的整句重放（`Whole-Query Replay`，`AskWise`/`AIR` 适配）显著削减算子求值数与重负载执行耗时；并通过最小击中集 + 预编证据 ID 的聚焦消歧正面超越同算子、同渲染器的强基线 `Plain Executor`。

---

## 二、总体架构与 4 大核心模块（统一内核，覆盖四大基准）

```text
═══════════════════════════════════════════════════════════════════════════════
 离线阶段 (零问题泄露 · 永不删表):
   (D_v, E_v) ──► [M1: 离线契约编译器 A(D_v, E_v)]
                   • 提取关系/列/元数据 (SQLite table_xinfo+collation / DuckDB schema / PDF 锚点)
                   • 5 类有限通用槽位 S1–S5 (证据状态 State × 参数策略 Param.policy 严格正交)
                   • 解析失败绝不删表，保留原生读取路径与 Unknown/fallback 状态
                   ──► Frozen Contract Bundle K_v
═══════════════════════════════════════════════════════════════════════════════
 在线阶段 (给定查询 q, 冻结 K_v, 预算 B):
   q ──► [M2: 两阶段混合多根计划生成器 (≤3 根, Choice(plan_id, roots))]
          • SQL 前端 (BIRD / OB): 27B 写标准 SQL + 意图头 ──► sqlglot 有作用域降级 (未支持片段保 OpaqueNative)
          • Python 前端 (DABstep / FinMMDocR): 27B 调可静态降级的 `sem` 契约算子库 (显式 override={...})
          • Stage 1: 主根 + ≤1 个确定性结构模板根 (如反连接/1:N预聚合/分母分离)
          • Stage 2 (条件触发): 报错/空结果伴未用高分表/已验公式冲突时，第 3 位留给避开可疑绑定的独立骨架
          • 模态隔离原则: 所有数据源差异完全锁死在 `Bind` 适配器内，后续算子/引擎/收据 100% 共享同一内核！
                │
                ▼
         [M3: FactoExec 算子级因子化多解释执行引擎]
          • 布尔守卫覆盖域 A = domain_guard & ~verified_refutations (预算截断保留残域 guard!)
          • 确定性子计划结构共享 + 仅在已证方言保语义切点做物化 (防 SQLite 亲和性/Collation 翻车!)
          • 哈希仅分桶 + 类型化精确比较赋 ValueID (小结果 ≤2,000 行默认开，大关系成本门控)
          • 值缓存与每个世界的来源推导图严格解耦存储
                │
                ├── 条件 satisfied: has_witness(A ∧ G_y) ∧ prove_unsat(A ∧ ¬G_y)
                │     ──► 绑定确定性渲染器 ──► Checked_C(y, scope, assumed_premises, receipt)
                │
                └── 否则 ──► [M4: 无人交互消歧与收口模块]
                              • Tier 1 (零 LLM): 绝不误杀 0/NULL/EmptyBag；仅凭可重放 Refuted 证明与确定性公式解析(如 BIRD 精确公式)剪枝
                              • Tier 2 (最小击中集 + 预编 evidence_ids):
                                坐标只含证据可回答的事实(禁裸 plan_id 假单解)；27B 仅返回 {choice_id, evidence_ids}|insufficient；
                                规则可验证事实可重跑全域证明升级 Checked_C；纯 NL 判断保持 Open 并附 point_estimate
                              • 终态输出: Open(reason, unresolved_guards, witnesses, next_probe, point_estimate, receipt)
═══════════════════════════════════════════════════════════════════════════════
```

---

## 三、核心形式化规范与算法细则

### 3.1 统一类型化协议（Typed Wire Contract）
```text
Prim   = int | decimal | bool | text | date
Ty     = (shape: scalar|set|bag|ordered, cols: [(name, Prim, unit)], grain: [name])
Data   = (type: Ty, rows: [[string|bool|null]])
Source = (id, kind: csv|json|sqlite|sheet|md|pdf|page_read|ossie|cards, uri, revision)
Loc    = (source_id, selector)             # 行键 / 章节 / 单元格 / doc_hash+page+bbox+crop_hash
State  = source_supported | snapshot_tested | pending | refuted
Param  = (name, Ty, policy: required|fixed|overridable, initializer: Expr|null)
Slot   = (id, class: S1|S2|S3|S4|S5, scope: [Loc], open: bool, alternatives: [(id, State, [Loc])])
Expr   = Lit(Data) | Arg(name) | Read(source_id) | Selected(slot_id)
       | Op(opcode, [Expr]) | Call(rule_id, {name: Expr})
       | Case(slot_id, {alt_id: Expr}) | Choice(plan_id, {root_id: Expr}) | OpaqueNative(sql_or_op, deps)
```

- **五类有限通用槽位**：
  - `S1`（连接键/复合键/1:N 角色过滤与扇出）
  - `S2`（NULL 通配/编码别名/文本区间边界）
  - `S3`（多规则 1:N 归并/去重粒度/整数与浮点除法/除零/排序并列）
  - `S4`（默认 `WHERE` 作用域/期别与重述版/显式可覆写情景参数）
  - `S5`（原生读取器兜底/单位量纲与舍入区间/跨页表图同指标多源）

### 3.2 四大基准统一接入契约（模态差异严格锁死在 `Bind` 层）

| 基准 | `Bind` 适配器特有职责 | 交给共同内核的统一接口 |
| :--- | :--- | :--- |
| **`BIRD` (SQLite)** | `table_xinfo` 枚举含生成列 + `sqlite_master` 提基列默认 collation；保留运行时存储类与亲和语义；题级 `evidence` 仅在线进入 | 带粒度的关系、键与重数见证；冻结精确公式文法可确定性消解对应分子/分母槽位 |
| **`OntologyBench` (多格式湖)** | 读 Parquet/CSV/Excel/SQLite；DuckDB 失败时保留原生读取路径并输出显式 `Unknown` 状态（绝不与空表混淆） | 同一关系接口 + 复合键/非极小粒度槽位 + `Unknown` 义务传播 |
| **`DABstep` (表 + 规则手册)** | 读交易与费率表，绑定 `manual.md` 来源公式、可覆写情景参数与未决 `merge` 槽位 | 带 guard 的规则关系，后续复用共享 `PredicateMatch`/`GuardedJoin`/`GrainAggregate` |
| **`FinMMDocR` (PDF 图文表)** | 定位页/表头/脚注/图例，提取操作数及读取不确定性/舍入区间（如 `$0.39B` 区间覆盖 `$389M`） | 标准化元组 `(主体, 指标, 期间, 口径, 版本, 数值或区间, 单位)` + `doc_hash+page+bbox+crop_hash` 锚点 |

> **跨模态真统一验收判据**：同一条“收入同比增长 `(cur - prev) / prev`”算例，把 PDF 适配器冻结的输入元组换成关系表读取器重放，必须产生**完全相同的世界集合、中间值、未决原因与算术收据**，仅叶节点定位锚点随来源变化。

### 3.3 `Checked_C` 完备关闭判定与可靠性定理

令声明域为 $H_C$（在预算裁剪前冻结，明确标注 `scope.plan_ids` 或契约域范围），$A$ 为尚未被可重放硬证明驳回的布尔守卫，$G_y$ 为已通过原生等价执行或可靠等价证明成功算出唯一规范答案 $y$ 的世界守卫：

```python
A = contract.domain_guard
for proof in verified_refutations:  # 须重放 rule_id, premises, guard
    A = A & ~proof.guard

if prove_unsat(A):
    return Open("inconsistent_contract", conflicts=verified_refutations)

for y, G_y in proven_answer_guards.items():
    if has_witness(A & G_y) and prove_unsat(A & ~G_y):
        return Checked_C(
            answer=y,
            scope=contract.scope_descriptor,
            assumed_premises=collect_premises(nl_intent, perception_reads),
            receipt=build_proof_receipt(y, A, G_y)
        )

return Open(
    reason=classify_unresolved(A, proven_answer_guards),
    unresolved_guards=remaining_guards(A, proven_answer_guards),
    witnesses=distinct_executed_answers,
    next_probe=min_hitting_set_probe(A, executed_worlds),
    point_estimate=tier2_or_prior_fallback,
    receipt=build_open_receipt(...)
)
```

- **核心定理（Scoped Soundness）**：若每个已展开算子保持原生方言语义、每条硬驳回与等价合并可靠、且 `prove_unsat(A & ~G_y)` 成立，则 `Checked_C(y)` 必保证 $H_C$ 非空且其中**每一个合法世界**在冻结快照 $(D_v, E_v)$ 上的规范化答案均等于 $y$。该定理与真实题目上的经验准确率分开计量：后者还取决于 `assumed_premises`（NL 意图绑定与感知读数）是否命中真实意图 $h^\star \in H_C$。

---

## 四、双方签字锁定的 9 条冻结实现契约（Frozen Method v2 Invariants）

> 以下 9 条为 Antigravity 与 Codex (`gpt-6.2-astra max`) 经过三轮对抗审校后共同签字锁定的硬性实现红线，代码实现与评测脚本必须逐条单测覆盖：

1. **两阶段三根预算分配**：首轮执行主根 + 至多 1 个确定性结构模板根；第 3 根预留给条件触发的独立 SQL 骨架（报错 / 空结果伴未用高分表 / 已验证公式与当前绑定冲突时触发），未触发时方可用作第 2 个模板根。`(读表集, 指标列, 连接形态, 聚合粒度)` 仅用于分桶，真正去重必须依赖保谓词/常量/连接条件的规范 AST 相同或等价证明。
2. **`Checked_C` 域完备与合法空值保护**：`Checked_C` 必须同时证明 `has_witness(A ∧ G_y)` 与 `prove_unsat(A ∧ ¬G_y)`，预算截断留下的残域必报 `Open`；`0`、`NULL`、`EmptyBag` 均合法保留，严禁凭另一分支非空而删世界；`nl_intent_binding` 与 `perception_read` 逐项记入 `assumed_premises`，Tier 2 自然语言选票不得事后改列为前提。
3. **可替换性驱动的结构共享与值合并**：结构共享限于相同快照、参数、引擎与确定性函数环境（隔离 `random()` 等易变函数）；合并 `ValueID` 前必须精确核对类型、值、重数、影响下游的亲和性与 collation 及可观察行序；哈希仅作初筛分桶，各世界独立保存来源推导；默认小结果门控 `≤2,000` 行（另看字节量与下游可省计算量）。
4. **SQLite 严格保语义物化切点**：用 `table_xinfo` 枚举含生成列在内的列，以 DDL / `sqlite3_table_column_metadata` 取得基列默认 collation；区分运行时存储类、表达式亲和性（含无亲和性）及显式/继承 collation 优先级（严防 `sum(n)='4'` 落入 `NUMERIC` 亲和列翻转结果，以及显式 `COLLATE BINARY` 触发“最左显式优先”覆盖 `COLLATE NOCASE`）；**凡无法证明等价之处一律保留原生整句内联，不做风险物化**。
5. **SQLite 算子级精确语义处理**：`DISTINCT` 无亲和转换（双 `NULL` 相等、同值 INTEGER/REAL 可去重、文本按适用 collation）；`IN` 列表与 `IN (SELECT ...)` 分别降级；排序保留方向与 `NULLS FIRST/LAST`；无 `ORDER BY` 的 `LIMIT`、跨截断线的并列排序键、裸聚合列或无序 `group_concat` 除非证明全部允许选择产出同一 $y$，否则禁止签发 `Checked_C`；`__ord` 仅用于保存已有显式顺序。
6. **Tier 2 证据可回答坐标最小击中集 + 预编 `evidence_ids`**：对满足 $A$ 且异答的所有世界对构造差异坐标 $\Delta_{ij}$ 并位掩码精确求最小击中集；禁止把裸 `plan_id` 当单元素假解，须映射为可核验的分母列、关联边或粒度事实；27B 仅返回 `{choice_id, evidence_ids}` 或 `insufficient`，内核校验归属/版本/位置/支持性；仅靠自然语言判断排除异答时保持 `Open` 并附 `point_estimate`。
7. **`BIRD` 确定性公式解析**：冻结文法完整解析精确定义子句并将标识符唯一绑定至版本化目录（如 `Free Meal Count (K-12) / Enrollment (K-12)` 确定分子、分母与方向），**仅消去公式实际决定的槽位**（汇总粒度、除零与意图引用仍各自需契约/证据支撑），收据记入原文 ID、规则版本、公式 AST 与绑定后重跑全域证明。
8. **执行收益（`T_exec`）与端到端收益（`T_e2e`）严格分报**：`Plain Executor` 获得相同契约菜单、同题配对二次调用机会与 token 预算；`FactoExec` vs 原生缓存 `Whole-Query Replay` 的执行层对比纳入编译、物化、精确比较与证明成本；端到端对比计入意图头额外 token 与全部 LLM/VLM 调用，并按 $S_{\mathrm{e2e}} = (T_0 + B) / (T_0 + B/s)$ 诚实界定小表 SQLite 不退化 vs 重执行/跨世界复用负载的端到端提速边界。
9. **分层透明报告与错因归账**：每个基准独立发布「签发率 `Checked_C / N`」「签发经验准确率 `Correct_Checked / Checked_C`」「重放冲突率（目标 `0`）」「算子求值削减（目标 `≥50%`）」「重负载执行中位提速（目标 `≥1.5×`）」；所有错例分桶归账为：`意图误绑`、`感知误读`、`正确根缺失`、`规则遗漏`、`内核重放冲突`。
