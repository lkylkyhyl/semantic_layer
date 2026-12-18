# Antigravity 独立顶会立项方案（零互相锚定 · 2026-12-11）

> **独立性声明**：本方案在尚未读取 `gpt-6.2-astra (max)` 同题回复前完全独立撰写，严格基于 2026-12-01 至 2026-12-11 期间 **5,000+ 次真实实验**（DABstep 200 题、KramaBench 104 题、Tier 2 4 基准 1,200+ 题 + 410 Class-C 归因、OntologyBench 通宵 1,568 题次 + 802 条轨迹归因）的一手硬证据。

---

## 一、全部 5,000+ 实验的冷酷复盘：什么已被永久证伪？共同病根是什么？

| 曾尝试路线 | 一手大样本实证结果 | 裁决 | 暴露的深层机制 |
| :--- | :--- | :---: | :--- |
| **外挂零样本 Decision Model 浅菜单控制**（Tier 2, 1,200+ 题） | 相对结构化状态+规则，纯 `gemini-decision-1` 仅额外救回 **3/453 (0.7%)**，**90.5% (410/453)** 仍为 Class-C | ❌ **永久砍掉** | 浅层调度菜单无法解决“证据已在手仍算错”的语义执行鸿沟 |
| **冻结上游本体的离线静态 YAML 删减压缩**（OntologyBench 通宵 1,568 题次） | `codex-gpt` 212 题：`compact vs compact_rand = +0.00 pp (p=1.0)`；`codex-deepseek` 176 题：**`-6.25 pp`**（且输 `orig` `-6.82 pp`）；仅稳定省 `19%–29%` token | ❌ **不作主方法**<br>（降级为论文 §2 动机诊断） | ① 静态 YAML 是**无约束力的纸面建议**（27B 照样忽略粒度、反写谓词、破 CSV 引号）；② 保守静态剔除因 CSV 重放失败**误杀有效视图**（`120119190-2`, `254342705`）；③ `codex-gpt/deepseek` 原生错边太少、缺的是未发现的运算语义 |
| **专家硬编码刚性契约视图**（DABstep 200 题 `adc::contract`） | 79 题多表组合 **51.9%**（超 `evo_py` **+35.4 pp**、超标准文本 **+11.4 pp**，10 轮内快 10 题）；但在 30 题假设题 `average_fee` 暴跌至 **20.0%（-10 题）** | ⚠️ **保留执行优势，修复刚性缺陷** | 提前把默认业务参数常量折叠进视图，导致假设/覆写查询灾难性崩溃 |
| **离线语义规则卡构建**（FinMMDocR `G2`, 400 篇 / 474 题） | `G2` 41.4% vs `R0` 36.1%（**`+5.27 pp, p=0.0026`**，有效图 `+6.72 pp, p=6.5e-5`），且在线提速 `3.1–4.9s` | ✅ **可复用强信号**（需补空卡/打乱卡消融） | 离线把跨页/跨模态口径抽成结构化节点确实有效，但纯文本卡仍停留在“纸面建议”层 |

### 贯穿三个基准的唯一结构性病根：**「被动语义–执行漂移鸿沟」（The Passive-Semantics Execution Drift Gap）**

我们三个截然不同的基准，实测指向了**完全相同的底层矛盾**：
1. **证据早已进上下文，却在“语义 → 代码执行”环节大规模崩塌**：
   - `FinMMDocR` + `FinanceBench` Class-C 中 **87.0%（120/138）** 已打开金页（**51.4%** 全开）却依然算错；
   - `DABstep` Class-C 中 **99.4%（163/164）** 已读核心费率手册并跑了代码，自动层仍只有 `25.5%–33%`（距标准并集 `69.5%` 差 **36.5 pp**）；
   - `OntologyBench` S3+S4 中，即使 `compact` 把验证过的粒度/公式明写在 YAML 里，27B 依然在执行与序列化期频繁漂移（`bird210` 算对 `184` 却交 `954` 行、`bird188` 换错粒度、`bird219` 反转谓词、`bird296` 破坏 CSV 引号、`Superstore` `none` 缺复合键导致 4× 扇出）。
2. **现有两代语义层陷入二选一死局**：
   - **第一代（被动描述型本体：`RIGOR`/`AutoSchemaKG`/`EvoOntology v2`/`OntologyBench` YAML）**：灵活不锁死假设题，但零跳检索丢依赖（月粒度 `3.6%`、空值通配 `1.2%`），且无执行期约束力；
   - **第二代（硬编码刚性契约：`Agentic Data Contracts` / `Ontology-to-Tools`）**：组合计算强、10 轮内快，但依赖人工手写，且默认参数写死导致假设题暴跌 `-10` 题、欠定义口径静默瞎猜带偏原答对题。

---

## 二、三条候选顶会路线对比与唯一拍板

| 候选方向 | 目标顶会 | 核心思路 | 致命短板 / 风险 | 裁决 |
| :--- | :---: | :--- | :--- | :---: |
| **路线 1（主推 #1）：参数化可执行语义契约的自动编译与运行时强制验证（`SemExec`）** | **VLDB / SIGMOD** | 离线用真实数据反证发现跨源运算规则，编译为**6 原语带类型参数化可执行算子图（含传递依赖闭包 + 双轴 `certainty×modality` 签名）**；在线通过**轻量合约执行运行时**执行算子并实施 **3 类确定性零幻觉断言（扇出/丢行、空值/零命中、粒度/单位/序列化）+ 查询期分叉见证（Bifurcation Witness）** | 必须严格证明“通用 6 原语”不依赖 DABstep 硬编码，并在 OntologyBench 88 独立数据湖与 FinMMDocR 上跨库复现 | **✅ 唯一首选** |
| **路线 2（备选）：纯离线建图算法 $\mathcal{S}=\mathcal{A}(D,E)$ 刷 OntologyBench T1 + T2 纸面 YAML** | VLDB / SIGMOD | 保持官方 T2 只给 3 份 YAML 不改运行时，主攻 T1 缺失规则发现（`CondM` / `Metrics` / `Parse`） | 昨晚 1,568 题次已证明：即便 YAML 对了，27B 读被动 YAML 仍有巨大执行噪声与漂移；且 T1 `0.588` 上靠 27B 很难打过 `codex-gpt`（需要用强模型建图，成本高且容易和 `OGDA` / `NVIDIA Auto-Ontology` 撞车） | ❌ **退居子模块**（作为路线 1 的离线编译前端） |
| **路线 3（备选）：多模态文档可执行证据抽取 + 风险校准停止（FinMMDocR + OfficeQA）** | NeurIPS / ICML / ACL | 主攻图表+表格跨模态抽取与区间传播停止证书 | 撞车最密（`BABR 2612.02027`、`DataCross`、`DoubleTake`、`PILAR`）；且我们 27B 在 `FinMMDocR` 上 `G2` 才 41.4%，如果纯卷 VLM 读图精度，27B 感知上限会拖死核心贡献 | ❌ **不做主轴**（保留 `FinMMDocR` 作为路线 1 的跨模态泛化验证集！） |

**为什么路线 1（`SemExec`）全面胜出？**
1. **直击我们亲手测出的最大差距池**：DABstep 上有 **+36.5 pp** 已确认上限（`33% → 69.5%`）、OntologyBench 上有 **1,568 题次现成静态失败基线**做最狠的 Motivation & Ablation、FinMMDocR 上有 **20,123 页免费缓存 + `G2` 基线**做跨模态外推；
2. **绝不撞车**：区别于被动本体（`EvoOntology`/`OGDA`/`OntologyBench`）、区别于人工刚性 SQL 契约（`ADC`）、区别于无反证/无参数化的静态封装（`Ontology-to-Tools`）、区别于用户手写管线优化器（`LOTUS`/`DocETL`/`Abacus`）；
3. **零黑盒、强形式化、快证伪**：不依赖外部路由模型，每个组件都有确定性可审计数学性质，7 天内即可在免费 4 端口 27B 上跑出能否过线的硬结果。

---

## 三、首选方案完整蓝图（`SemExec`）

### 3.1 题目与一句总主张（目标：VLDB / SIGMOD Research Track）
- **暂定题名**：*Beyond Passive Ontologies: Compiling and Runtime-Enforcing Parameterized Semantic Contracts for Data Agents*（超越被动本体：面向 Data Agent 的参数化可执行语义契约编译与运行时强制验证）
- **一句总主张**：
  > 被动文本/YAML 语义层无法弥合 Data Agent 的准确率鸿沟，因为它们既未以真实数据反证并封装跨源运算语义，也无法在执行期阻止粒度、扇出与参数覆写漂移；我们将异构数据源与文档编译为**带类型参数化可执行算子图（含传递依赖闭包与 `certainty × modality` 双轴签名）**，并在查询期通过**确定性运行时不变量断言与查询级分叉见证**强制执行，从而同时释放多表规则组合收益、保留假设查询可覆写性，并拦截执行期静默错误。

---

### 3.2 严格形式化问题定义（Problem Formulation）

给定一个分析工作区 $\mathcal{W} = (D, E)$，其中：
- $D = \{T_1, \dots, T_m\}$ 为冻结的物理数据资产集合（CSV/Parquet/SQLite/Excel 表或已解析的文档表格/图表序列快照）；
- $E = \{e_1, \dots, e_k\}$ 为伴随非结构化/半结构化证据集合（业务手册 Markdown、PDF 段落/脚注、图表标签、或上游自动建图器产出的不完美本体 $\mathcal{O}_0$）。

我们要设计由**离线编译器 $\mathcal{C}$** 与 **在线合约执行运行时 $\mathcal{R}$** 组成的二元组系统 $(\mathcal{C}, \mathcal{R})$：

1. **离线编译阶段（零下游问题泄露）**：
   $$\mathcal{K} = \mathcal{C}(D, E) = \big(V_{\mathrm{op}},\; A_{\mathrm{dep}},\; \tau,\; \sigma,\; \mu,\; \Pi\big)$$
   产出一个冻结的**参数化可执行语义契约图 $\mathcal{K}$**：
   - $V_{\mathrm{op}}$：由**固定 6 个领域无关语义原语** $\mathcal{L}_{\mathrm{op}}$ 构成的带类型可执行算子集合；
   - $A_{\mathrm{dep}} \subseteq V_{\mathrm{op}} \times V_{\mathrm{op}}$：算子间依赖有向无环图，定义任意算子 $v$ 的传递依赖闭包 $\mathrm{deps}^*(v)$；
   - $\tau(v) = (\mathrm{InSchema}_v, \mathrm{Params}_v, \mathrm{OutSchema}_v, \mathrm{Grain}_v, \mathrm{Unit}_v)$：显式类型、粒度、单位与可覆写参数签名；
   - $\sigma(v) \in \{\texttt{verified},\; \texttt{scoped\_verified},\; \texttt{competing\_witnessed},\; \texttt{raw\_fallback}\}$：**证据确定性轴（Certainty）**；
   - $\mu(v) \in \{\texttt{invariant},\; \texttt{overridable}(\theta_v, \mathrm{Dom}(\theta_v), \theta_v^0)\}$：**约束性质轴（Modality）**；
   - $\Pi(v)$：可重放的数据反证/物理见证账本（含基数分布、空值通配率、值域覆盖、竞争解释的分离行键与输出差异）。
   - **关键不丢源原则（修复昨晚 `compact` 误杀 Bug）**：任何因复杂解析失败未能重放的数据源绝不静默删除，而是降级为 `raw_fallback` 节点并附 `parse_warning`，保证原始数据永不失踪。

2. **在线合约执行与验证阶段（对未知查询 $q$）**：
   $$\big(\hat{y},\; \mathrm{Status},\; \mathcal{J}\big) = \mathcal{R}\big(q,\; \mathcal{K},\; D;\; \mathcal{M}\big)$$
   其中 $\mathcal{M}$ 为底座 Agent 模型（如冻结 `Qwen3.8-27B`），输出：
   - $\hat{y}$：规范化结构化答案；
   - $\mathrm{Status} \in \{\texttt{VERIFIED\_EXEC},\; \texttt{BIFURCATED\_NEEDS\_DISAMBIG},\; \texttt{UNVERIFIED\_FALLBACK}\}$；
   - $\mathcal{J}$：可审计执行证书（调用的算子 DAG、显式绑定的覆写实参 $\theta$、全部运行时断言结果、以及如有竞争分支时的查询级分叉见证）。

3. **三条形式化正确性性质（可证明 + 可单测验证）**：
   - **性质 1（覆写保持性 / Override Preservation）**：对任意由 `verified` 算子组成的计划 $P$ 及合法覆写赋值 $\theta \in \mathrm{Dom}(\Theta_P)$，
     $$\mathrm{Exec}\big(\mathrm{bind}(\mathcal{C}(P), \theta), D\big) = \mathrm{Interpret}\big(P[\theta], D\big)$$
     杜绝将默认过滤或默认参数常量折叠进视图导致假设查询失效。
   - **性质 2（无静默漂移性 / Zero-Silent-Drift Soundness）**：在运行时 $\mathcal{R}$ 中，任何违反已声明 `N:1` 扇出、空键通配丢失、单位/量纲不一致或输出粒度/CSV 引号契约的执行均被确定性拦截并抛出结构化诊断 $(v, \mathrm{violation}, \mathrm{counterexample\_rows})$，不得静默进入最终答案。
   - **性质 3（查询级不变性与分叉见证 / Query-Specific Invariance & Bifurcation Witness）**：若查询 $q$ 触及竞争节点 $v$（含合法解释集 $\{f_1, \dots, f_r\}$），令 $Y_q = \{\mathrm{Exec}(P[v \mapsto f_i], D)\}_{i=1}^r$：
     - 若 $\forall y_a, y_b \in Y_q,\; y_a \equiv_\varepsilon y_b$，则对当前查询 $q$ 签发确定性等价执行（无需打扰用户）；
     - 若 $\exists i,j$ 使 $y_i \not\equiv_\varepsilon y_j$，则签发可复验分叉见证 $(f_i, f_j, y_i, y_j, \mathrm{witness\_rows})$，支持单次源级确认后跨同族所有查询（如 18 道 `total_fees`）一键解锁。

4. **明确非目标（Non-Goals）**：
   - 不训练黑盒路由模型或外挂 Decision Model；
   - 不改底层 OCR / VLM 骨干或 Transformer 内部层；
   - 不为任何单个 benchmark 手写题型专属函数模板（所有算子必须由同一 6 原语代数编译生成）。

---

### 3.3 明确输入输出规范（Exact I/O Schemas）与端到端算例

#### 1. 固定 6 个领域无关语义原语（$\mathcal{L}_{\mathrm{op}}$，覆盖关系库 + 数据湖 + 多模态文档）
1. `BindSource(raw_ref, parse_spec, fallback_mode)`：物理读取 CSV/Parquet/SQLite/Excel/文档表/图序列 + 行数与模式重放见证；
2. `NormalizeField(col, expr, unit, scale, null_policy, label_map)`：类型转换、单位换算（`$M↔$B↔%`）、日期解析、空值/哨兵处理、可逆原值-展示名映射；
3. `PredicateMatch(left, right, mode ∈ {exact, wildcard_null, range_bucket, set_contains}, scope_params)`：统一表达关系连接、通配规则匹配、数值区间分桶与集合包含；
4. `GuardedJoin(left, right, keys, declared_card ∈ {1:1, N:1, 1:N, M:N}, merge_policy)`：执行期校验扇出/丢行并显式处理 `1:N` 归并或竞争分支；
5. `GrainAggregate(input, group_grain, metric_expr, filter_params)`：显式声明输出粒度、指标表达式与可覆写过滤参数；
6. `SerializeAnswer(data, expected_grain, precision_policy, format_spec)`：确定性序列化（合法 CSV 转义、防精度误截断、防 `</tool_call>` 终轮泄漏）。

#### 2. 离线编译器 $\mathcal{C}$ 的标准 I/O
- **Input**：
  ```json
  {
    "workspace_id": "string",
    "data_assets": [{"asset_id": "string", "kind": "csv|parquet|sqlite|xlsx|doc_table|chart_series", "uri": "path", "sha256": "hex"}],
    "evidence_docs": [{"doc_id": "string", "kind": "markdown|pdf_pages|vision_cache|upstream_ontology_yaml", "uri": "path"}],
    "source_confirmations": [{"conflict_id": "string", "chosen_branch": "string", "authority": "string"}]
  }
  ```
- **Output（冻结契约包 `semantic_contract.json` + 自动生成的只读可执行 Python/DuckDB 工具模块 `contract_ops.py`）**：
  ```json
  {
    "contract_version": "semexec/v1",
    "operators": [
      {
        "op_id": "op_match_applicable_rules",
        "primitive": "PredicateMatch + GuardedJoin",
        "certainty": "verified | scoped_verified | competing_witnessed | raw_fallback",
        "modality": "invariant | overridable",
        "signature": {
          "inputs": {"fact_rows": "Table[tx]", "rule_table": "Table[rules]"},
          "overridable_params": {
            "aci": {"type": "Optional[str]", "default": "FROM_ROW", "override_priority": "arg_wins"},
            "monthly_volume": {"type": "Optional[float]", "default": "COMPUTE_FROM_GRAIN(merchant,year,month)"}
          },
          "output_grain": ["tx_id", "rule_id"],
          "unit": "EUR"
        },
        "transitive_deps": ["op_bind_payments", "op_bind_fees", "op_norm_null_wildcard", "op_grain_monthly_profile"],
        "competing_branches": [
          {"branch_id": "sum_all_matching", "expr": "SUM(fee_eur)"},
          {"branch_id": "first_priority_id", "expr": "FIRST(fee_eur ORDER BY rule_id)"}
        ],
        "physical_witness": {
          "rows_tested": 138236,
          "multi_match_rate": 0.238,
          "null_wildcard_rate": 0.100,
          "separating_row_keys": ["tx_104928", "tx_104931"],
          "branch_outputs_on_witness": {"sum_all_matching": 14.82, "first_priority_id": 6.15}
        },
        "provenance": ["manual.md:L72-L98", "payments.parquet", "fees.json"]
      }
    ]
  }
  ```

#### 3. 在线运行时 $\mathcal{R}$ 的标准 I/O
- **Input**：`{"query_id": "string", "question": "string", "contract_uri": "semantic_contract.json", "budget": {"max_turns": 15, "timeout_s": 300}}`
- **Output**：
  ```json
  {
    "query_id": "string",
    "answer": "any (typed scalar / table / list)",
    "status": "VERIFIED_EXEC | BIFURCATED_NEEDS_DISAMBIG | UNVERIFIED_FALLBACK",
    "executed_dag": ["op_grain_monthly_profile", "op_match_applicable_rules(aci='G')", "op_serialize"],
    "runtime_assertions": [
      {"check": "join_fanout", "passed": true, "rows_in": 4812, "rows_out": 4812},
      {"check": "null_wildcard_drop", "passed": true, "null_rows_matched": 481},
      {"check": "output_grain_and_format", "passed": true}
    ],
    "bifurcation_witness": null
  }
  ```

#### 4. 三个真实错例的端到端算例（全部来自我们自己的实测轨迹！）
- **算例 A（DABstep 假设题 `average_fee` vs 组合题 `total_fees`）**：
  - 同一编译算子 `op_match_applicable_rules` 暴露显式入参 `aci="G", amount=1000`。
  - 做假设题时，Agent 一行调用 `op_match_applicable_rules(merchant="Belles_cookbook_store", override={"aci": "G", "amount": 1000})` → 自动带入传递闭包 `monthly_grain + null_wildcard + range_bucket`，**覆写生效而不受硬编码视图拖累**；
  - 做 `total_fees` 时，运行时发现触及 `competing_witnessed` 节点且两分支输出不同（`sum_all != first_priority`）→ 签发分叉见证；一旦注入 1 次源级确认 `source_confirmations={"1n_fee_merge": "sum_all"}`，18 道 `total_fees` 全族自动从 `0/18` 跃升！
- **算例 B（OntologyBench `fdabench_superstore` + `bird210` + `bird296`）**：
  - `GuardedJoin` 在 `none`/自由代码误写 `ON Product ID` 时，实测行数从 `8 → 28` 触发 `join_fanout` 确定性断言错误，自动返回精确冲突键 `(Product ID, Region)`，Agent 当轮即修复为复合键；
  - `SerializeAnswer` 校验声明粒度 `distinct(GeneID)` vs 输出行数 `954` 拦截 `bird210`，并用标准 RFC-4180 CSV 序列化根除 `bird296` 的逗号劈列错。
- **算例 C（FinMMDocR `05718` 单位错 / 跨页表图聚合）**：
  - 离线把 `G2` 的自然语言规则卡升级为 `BindSource(table/chart_series) + NormalizeField(unit="USD_MILLION", scale=1e6)`，执行期自动对跨页数值做量纲对齐并拦截 `$389M` vs `$0.39B` 的量级与舍入漂移。

---

### 3.4 实验矩阵（100% 立足现有免费资源与已就位数据，零幻想）

#### 1. 三基准互补分工（严守 `heldout_195_frozen.jsonl` 盲测红线）
| 基准 | 规模与切分 | 验证的独特科学问题 | 已有基线（可直接复用） |
| :--- | :--- | :--- | :--- |
| **主基准 1：DABstep** | 200 dev（开发/消融）+ **195 永久封存盲测（最终定稿前 0 触碰）** | 跨源规则发现 + 1:N 归并分叉见证 + **组合题(79) vs 假设题(30) 双向可覆写消融** + 同轮数(10t vs 20t)剥离 | 本地 6 臂（`direct 24%`, `evo_py 33%`）+ 外部 5 臂（`manual_summed 54%`, `contract 51%`, 并集 `69.5%`） |
| **主基准 2：OntologyBench** | **BI+FDA 212 题（88 独立数据湖）** × 2 构建器（`codex-gpt`, `codex-deepseek`）+ KramaBench 干净/全量 | **大规模跨库泛化（88 簇统计功效）** + 直接对比“被动静态 YAML 剪枝（已测 0.0 / -6.25 pp）” vs “运行时强制算子与不变量断言” | **1,568 题次已跑完并审计完毕**（`none`, `orig`, `compact`, `compact_rand`） |
| **跨模态泛化基准 3：FinMMDocR**（+ `DataSpace` 60 题可选） | **400 篇文档 / 474–600 题**（20,123 张页图 VLM 缓存已就位，\$0 读图） | 验证同一 6 原语 + 单位/量纲/跨页断言机制从关系数据湖推广到**图+表+长文多模态文档** | `R0 (36.1%)`, `G0 (39.2%)`, `G2 (41.4%)` 全部已落盘 |

#### 2. 必须做的 4 个核心消融（堵死一切审稿人质疑，不再使用无意义的随机删减作为主故事！）
1. **Passive YAML vs Active Runtime Enforcement（同规则内容对照）**：同样一套验证过的规则，**被动塞进 YAML 文档** vs **编译为可执行算子 + 运行时不变量断言**——直接证明增益来自“可执行与运行时强制”，而非“多写了文本”；
2. **Rigid View vs Parameterized Modality（同规则内容、仅改覆写绑定）**：在 DABstep `average_fee` (30q) + 79 组合题上，证明参数化签名同时守住组合题与假设题（消除 `-10` 题暴跌）；
3. **0-Hop Retrieval vs Transitive Dependency Closure**：证明自动打包传递依赖闭包解决 `monthly_grain 3.6% / null_wildcard 1.2%` 的漏检；
4. **FinMMDocR 同阶段空卡/打乱卡 vs 文本规则卡 `G2` vs 可执行单位/表格算子 `SemExec`**：彻底把 `G2 +5.27 pp` 里的混杂因素剥干净！
5. **强模型复核（Step 3 封顶预算）**：等免费 27B 在主表全部通过 `p < 0.01` 门禁后，再用预留的 **88% Codex 额度中的 ≤25%** 在分层盲测子集上复核 `gpt-6.2-sol` 同样有效。

---

### 3.5 7 天快速证伪路线与硬止损门禁（先跑最痛的点，绝不盲目铺工程）

- **Day 1（立即执行，0 现金）**：
  1. **立刻停掉 OntologyBench 队列中尚未跑的 `S7/S8`**（让 `S5` 最后 ~35 runs 跑完封档，省下 4 端口全转新主线）；
  2. **修好 DABstep 本地评测器的 `max_turns=10` 终轮 `</tool_call>` 协议 Bug 并补跑 24–48 题 `10t vs 16t` 基准**，把轮数混杂彻底剥离。
- **Day 2–3（最小运行时原型 `SemExec-Runtime v0`）**：
  - 实现 6 原语的 Python/DuckDB 确定性执行库 + 3 类运行时不变量断言（`join_fanout`、`null_wildcard/zero_match`、`grain/unit/csv_serialize`）+ 分叉执行器。
- **Day 4–5（双线最小配对证伪测试，全部走免费 4 端口 27B）**：
  - **测试 A（OntologyBench 反杀测试）**：在昨晚 `compact` 表现最惨的 **`codex-deepseek` S3+S4 中 60 道高分歧/多表题（含全部 `Superstore`/`Genes`/`MovieLens`/`BI` 失败簇）**上，用同一份不完美 `codex-deepseek` 本体，对比 **Passive `orig` vs Passive `compact` vs Active `SemExec`（同本体编译为可执行算子 + 运行时不变量断言）**！
  - **测试 B（DABstep 双向机制测试）**：在锁定 `48` 道 dev 题（覆盖 `12 average_fee + 12 fee_ids + 12 total_fees + 12 fee_delta/general`）上，同 `15` 轮配对跑 **`direct_py` vs `orig_evo` vs `rigid_contract` vs `SemExec`（自动发现+参数化算子）vs `SemExec + 1次源级确认`**！
- **Day 6–7（硬门禁拍板）**：
  - **GO（全力冲全量 + 盲测 `heldout_195` + `FinMMDocR` 474 题 + Step 3 强模型）**：
    1. OntologyBench 60 题反杀测试上，`SemExec` 相对 Passive `orig` 和 `compact` 在**纯 Unpenalized 准确率**上净增 **`≥ +8 pp`** 且零误杀回退；
    2. DABstep 48 题上，`SemExec` 相对 `orig_evo` 净增 **`≥ +15 pp`**，且在 `average_fee` 上相对 `rigid_contract` 净胜 **`≥ +20 pp`**（且 1 次源级确认解锁 `total_fees ≥ 50%`）。
  - **PIVOT / STOP**：
    - 如果连在已有正确规则下，**运行时不变量断言 + 参数化算子**仍拉不开与被动 YAML/自由代码 `≥ +8 pp` 的差距，说明当前 27B 瓶颈不在语义层形态而在模型自身编程/规划能力，立刻按 12/06 判据切“局部慢路径升强模型”或收口为纯基准诊断+实证分析论文（Empirical Study Track）。

---

## 四、对当前 `aizoo` 队列的立即操作建议

- **建议等 `S5_full_krama99_codexgpt` 收尾（仅剩 ~37/208 runs，约 15–20 分钟）拿到 OntologyBench 311/311 完整实证账本后，立即停止 `S7/S8` 排队**，不要再为已证伪的静态 `compact` v1 消耗算力和 Codex 巡检额度；立刻释放 4 端口 27B 进入新方案的 Day 1–5 证伪验证。
