# 双路无锚定深度推演总汇与顶会定案蓝图（Antigravity × Codex `gpt-6.2-astra max` · 2026-12-11）

> **双路独立原始文档（零互相锚定）**：
> - **Track A（Antigravity 独立定案）**：[antigravity_independent_proposal_20261211.md](file:///d:/semantic_layer/reports/antigravity_independent_proposal_20261211.md)（在未见 Codex 任何输出前封存）
> - **Track B（Codex `gpt-6.2-astra max` 独立定案，19m13s 联网实证核验，仅耗 1% 额度）**：[codex_astra_max_independent_proposal_20261211.md](file:///d:/semantic_layer/reports/codex_astra_max_independent_proposal_20261211.md)
> - **输入证据底盘**：[astra_max_synthesis_prompt_20261211.md](file:///d:/semantic_layer/reports/astra_max_synthesis_prompt_20261211.md)

---

## 一、双路零锚定对照：五大惊人共识 + 四大关键升级分歧

### 1. 五大高度共识（完全不见面却推出同一结论）
1. **立即叫停 OntologyBench `S7/S8`**：让正在收尾的 `S5`（195/208 runs）最多再跑 10 分钟拿到 311/311 完整收官账本，立刻停掉 `S7/S8`，把免费 4 端口 27B 算力全面释放给新主线。
2. **永久封存两条已证伪路线**：
   - ❌ 外挂零样本 Decision Model 浅菜单控制（Tier 2 仅额外救回 `3/453 = 0.7%`，`90.5%` 仍为 Class-C）；
   - ❌ 冻结上游本体的离线静态 YAML 删减压缩（OntologyBench 通宵 1,568 题次证伪：`codex-gpt 212q` `+0.00 pp`、`codex-deepseek 176q` `-6.25 pp`，仅保留为效率基线与 §2 动机诊断）。
3. **共同病根锁定为同一断裂带**：「**证据到最终提交值之间的语义执行链条断裂**」——Agent 明明已打开金页（`FinMMDocR` 87%）或读完手册（`DABstep` 99.4%），却在操作数绑定、粒度变换、默认参数作用域覆写、以及最终答案渲染提交阶段持续漂移（如 `bird210` 算对 184 却交 954 行）。
4. **一致拍板 #1 顶会方向（主投 VLDB / SIGMOD）**：**从被动 YAML 转向「不完整语义契约上的参数化可执行算子与多解释执行引擎」**；一致把“纯自动本体发现”（撞车 `OGDA`/`EvoOntology v2`/`OntologyBench` 且受业务口径不可辨识上限制约）与“纯多模态视觉重读”（撞车 `DataCross`/`DoubleTake`）降为 #2 / #3。
5. **不丢源 + 双轴解耦原则**：物理检查失败（如 DuckDB CSV 重放报错）**绝不删除原表**，必须保留原生读取路径；**证据状态（`source_supported / snapshot_tested / pending / refuted`）与参数策略（`required / fixed / overridable`）严格解耦**。

### 2. 四大关键分歧与融合升级（Codex 联网核验救了我们 4 个大坑！）

| 分歧点 | Antigravity 原案 | Codex `astra-max` 独立方案 | 融合采纳决策 |
| :--- | :--- | :--- | :--- |
| **1. 头号防撞车警报（最关键！）** | 计划把“参数化算子 + 竞争分支分叉见证（Bifurcation Witness）”作为核心创新 | 联网查出 **`AskWise` (`arXiv:2611.27474v1`)** 与 **`AIR` (`EMNLP 2026`)** 已经实现了“执行多候选解释，答案一致则直接作答、分歧则发问”！**单讲分叉发问已经被抢发！** | ✅ **全面采纳 Codex 升级**：把真正的 VLDB 系统级创新锚定在 **「算子级依赖投影的因子化多解释执行与跨查询/跨覆写复用」**（代价从整句重放 $|P_q|\,|H_q|$ 降至 $\sum_j |\pi_{S_j}(H_q)|$，且正面硬刚带原生缓存的 `Whole-Query Replay` 实测快 `≥25%`）！ |
| **2. 主基线严苛度（防自嗨）** | 重点对比 `SemExec` vs `Passive YAML` | 尖锐指出：**如果只打赢被动 YAML，顶会必拒！** 必须构造强可执行对照 **`Plain Executor`**（共享同一套算子库、显式可覆写参数、原生读取兜底与**完全相同的确定性渲染器**），`Full` 必须正面打赢 `Plain`（证明语义不确定性跟踪的额外收益）并跑赢 `Whole-Query Replay`（证明算子级因子化系统算法收益）！ | ✅ **全面采纳 Codex 三强臂对照**：`Plain Executor` + `Whole-Query Replay` + `Full`（全部共享同一最终渲染器，剥离 `bird210/bird296` 式廉价格式红利） |
| **3. 主统计终点基准选型** | DABstep + OntologyBench 双主轴，FinMMDocR 作外推 | 指出 **DABstep 200 题已有充分开发暴露**（仅作机制与参数覆写回归测试，`heldout_195` 继续永久封存），且 200 题在 +5 pp 效应下检验功效仅 `37%`；**唯一主统计精度终点应锁定 `FinMMDocR`（600 题 / 440 文档，锁整篇未接触文档，功效 `80%–87%`，且 20,123 页缓存免费现成）**，OntologyBench BI+FDA 作跨库迁移与恢复审计！ | ✅ **全面采纳 Codex 分层分工**：`FinMMDocR` 唯一主统计精度终点 + `DABstep 200` 机制/覆写回归 + `OntologyBench BI/FDA` 跨库迁移（排除工程调试用过的湖） |
| **4. 成本账本与 Day 3 预检** | Day 4–5 直接上 60 题 + 48 题跑批 | 要求 **Day 3 先算冻结候选库上的 Oracle 可追回上限 $U/60$**（若 `<6/60` 直接停/转，不烧集群）；且必须报告单文档均摊回本查询次数 $k^* = \Delta C_{\mathrm{build}} / (-\Delta C_{\mathrm{online}})$（因为 `FinMMDocR` 仅 `1.19–1.36` 题/篇！） | ✅ **全面采纳**：加入 Day 3 Oracle 上限硬门禁与 $k^*$ 均摊经济学指标 |

---

## 二、最终融合定案：VLDB / SIGMOD 顶会蓝图

### 1. 题目与一句总主张
- **暂定题名**：*Executing Analytical Queries over Incomplete Semantic Contracts*（在不完整语义契约上执行分析查询）
- **一句总主张**：
  > 我们将原始数据源、文档与不完美上游本体编译为**证据状态与参数策略解耦的可组合算子契约**，在查询期通过**算子级依赖投影（operator-level dependency projection）因子化执行所有合法解释并跨查询复用中间结果**，仅对真正能改变最终提交值的分歧发起单次低成本定点探查，并将最终提交答案强绑定至可重放执行回执，从而在固定预算下同时突破被动本体的执行漂移、刚性视图的覆写崩溃与整句多解释重放的组合爆炸。

---

### 2. 严格形式化问题定义（Problem Formulation）

- **数据与证据环境**：令 $D_v$ 为数据单元的不可变物理快照，$E_v$ 为合法伴随证据集（手册、表模式、版本化文档页观测、来源坐标、或上游不完美本体/规则卡；上游预测条目仅具来源记录，其业务权威取决于原始出处）。
- **离线编译**：编译器 $\mathcal{A}$ 产出类型化算子契约库
  $$K_v = \mathcal{A}(D_v, E_v)$$
  其中每个算子声明输入/输出类型与粒度（`Ty`）、量纲单位（`unit`）、基数多重性、**独立编码的参数策略**（`required | fixed | overridable`）、前置条件（`guard`）、出处坐标（`refs`）以及显式保留的**未决选择槽位**（`Slot`，`open=true` 保守代表尚未穷举的解释）。物理重放失败绝不删表，保留原生读取路径。
- **在线语义求值与保守包络**：给定查询 $q$ 与运行时生成的程序计划 $P_q$（若存在多种合法意图解析，意图本身也作为选择槽位），令 $H_q$ 为 $P_q$ 可达槽位满足作用域、兼容性与显式情景绑定的全部合法联合赋值集。对每个精确赋值 $h \in H_q$，定义规范化输出：
  $$y_h = \mathrm{canon}_q\!\Big(\llbracket P_q \rrbracket(D_v, E_v, h)\Big)$$
  其中 $\mathrm{canon}_q$ 严格保留单位、形状（`scalar | set | bag | ordered`）、多重性、排序与舍入规则（集合 `fee_ids` 与多重集 `matched_rows` 严格区分类型）。运行时计算可能输出的保守包络 $Y_q$：
  - 当 $H_q \neq \varnothing$、全部可达前置条件已消解、且 $Y_q = \{y\}$（所有合法解释给出同一规范化答案）时，签发 **`Checked(y, receipt_id)`**；
  - 否则签发 **`Open(Reason, slots, witnesses, next_probe, receipt_id)`**，精确返回未消解槽位、导致不同答案的见证执行对、以及单位成本下最坏情况消解分歧对数最多的下一步定点探针（若仅业务归属方可裁决则输出精确业务问题并保持 `Open`）。
- **核心系统算法复杂度界（区别于 `AskWise` / `AIR` 整句重放）**：对算子 DAG 中每个节点 $j$，令 $S_j$ 为影响该节点值（含前置条件与行成员关系）的保守选择槽位集合。按节点依赖投影 $\pi_{S_j}(H_q)$ 做因子化记忆化执行，全计划的物理节点求值次数上界为：
  $$\sum_{j \in P_q} \big|\pi_{S_j}(H_q)\big| \quad \text{vs.} \quad |P_q| \cdot |H_q| \text{（整句重放上界）}$$
  且当假设参数 $\theta$ 覆写时，仅使受 $\theta$ 影响的下游节点失效，未受影响的上游算子跨查询直接复用！
- **优化目标与可靠边界（Soundness）**：
  - **主目标**：在固定在线预算下最大化全分母官方准确率（拒答、超时、格式错、缺图均计 0 分）；同等准确率下最小化在线成本 + 按观测查询密度均摊的建层成本（报告回本密度 $k^*$），另报 `Checked` 覆盖率与 `Checked` 内部经验错误率。
  - **可靠性定理**：若真实意图落在表示模型内、消解依据在其作用域内有效、物理算子忠实实现声明语义且校验器接受，则 `Checked(y)` 必等于真实解释下的执行结果；反之，同一证据下导出不同值的两条合法执行构成**构造性见证**，证明不追加证据无法可靠给出单点答案。
- **显式非目标**：不做通用本体归纳、不从数据分布反证业务归属策略、不做任意自由 Python 验证、不做 VLM 感知群体级概率担保、不训练通用黑盒路由模型。

---

### 3. 明确输入输出规范（Typed Wire Contract）与完整端到端算例

#### 离线与在线精确 Schema（JSON 序列化协议）
```text
Prim   = int | decimal | bool | text | date
Ty     = (shape: scalar|set|bag|ordered, cols: [(name, Prim, unit)], grain: [name])
Data   = (type: Ty, rows: [[string|bool|null]])
Source = (id, kind: csv|json|sqlite|sheet|md|pdf|page_read|ossie|cards, uri, revision)
Loc    = (source_id, selector)                 # 行键 / 章节 / 单元格 / 页+区域框 / 查询片段
State  = source_supported | snapshot_tested | pending | refuted

Expr   = Lit(Data) | Arg(name) | Read(source_id) | Selected(slot_id)
       | Op(opcode, [Expr]) | Call(rule_id, {name: Expr})
       | Case(slot_id, {alternative_id: Expr})
       # 核心算子代数 opcode 覆盖 6 类领域无关原语：
       # bind_source / normalize_field / predicate_match / guarded_join / grain_aggregate / serialize

Param  = (name, Ty, policy: required|fixed|overridable, initializer: Expr|null)
Slot   = (id, scope: [Loc], open: bool, alternatives: [(id, State, [Loc])])
Rule   = (id, params: [Param], out: Ty, guard: Expr, body: Expr, State, refs: [Loc])

BuildIn  = (snapshot_id, sources: [Source], offline_model_call_limit: uint)
Bundle   = (contract_id, snapshot_id, ir_version, sources: [Source],
            rules: [Rule], slots: [Slot], compatibility_guard: Expr)

Budget   = (model_calls: uint, extra_source_reads: uint, worlds: uint, wall_seconds: uint)
QueryIn  = (contract_id, question: string, explicit_bindings: {name: Data},
            requested_output: Ty, budget: Budget)
World    = {slot_id: alternative_id}
Probe    = (kind: native_read|page_read|source_lookup|owner, target: [Loc], request: string)
Reason   = ambiguous | missing_operand | conflict | unsupported | budget
Receipt  = (query_id, contract_id, bound_plan: Expr, reads: [Loc],
            node_dependencies: {node_id: [slot_id]},
            executions: [(World, Data|Reason)])
QueryOut = Checked(Data, receipt_id)
         | Open(Reason, slots: [slot_id], witnesses: [(World, Data)],
                next_probe: Probe|null, receipt_id)
```

#### 端到端真实算例（基于 DABstep 官方 `manual.md` §5 公式 $f(a,r,c)=c+a\cdot r/10{,}000$）
- **离线输入**：冻结修订版 `manual.md` + `fees.json`。
- **编译产出（IR）**：记录 `source_supported` 的单条费率公式与 EUR/bp 量纲；保留 `pending` 且 `open=true` 的 `merge` 槽位（候选：`stack` 累加 vs `fixed_priority_one` 取首条优先规则）：
  ```text
  per_rule_delta(a: EUR, b: bp) = a × b / 10000
  total_delta(a: EUR, b: bp, k: count) = Case(merge, {
      stack:              k × per_rule_delta(a, b),
      fixed_priority_one:     per_rule_delta(a, b)
  })
  ```
- **在线查询 1（问总费用变化）**：“某 €200 交易仍命中 2 条费率规则，每条费率上调 1 bp、固定费不变，求**总费用**增量？”
  - 绑定计划 `Call(total_delta, {a: EUR(200), b: bp(1), k: count(2)})` → `per_rule_delta` 节点依赖槽位集为空（只算 1 次并复用），`total_delta` 节点依赖 `["merge"]` 算出分歧 → **返回**：
  ```text
  Open(ambiguous, ["merge"],
       [({"merge": "stack"}, EUR("0.04")), ({"merge": "fixed_priority_one"}, EUR("0.02"))],
       Probe(owner, [], "多条费率同时命中时是累加还是仅按优先级取一条？"), R1)
  ```
- **在线查询 2（问单条应用规则费用变化）**：仅把“总费用”改为“每条规则费用” → 计划依赖投影中 `merge` 槽位彻底消失 → 零额外探查直接返回 **`Checked(EUR("0.02"), R2)`**！
  - 这清晰展示了：**① 刚性视图做不到的情景参数化与非相关槽位免疫**；**② 1 次权威源级确认 `merge=stack` 即可跨 18 道 `total_fees` 题瞬间解锁**；**③ 与 `fee_ids` / `per_rule` 类查询天然解耦零误伤**。

---

### 4. 三臂硬核对照与多基准实验矩阵（全部立足免费 4 端口 27B + 现成资产，现金预算 `\$0`）

#### 三套核心实现（全部共享同一源构建算子库、显式可覆写参数、原生读取路径、与**完全相同的确定性最终渲染器**！）
1. **`Plain Executor`（强可执行基线）**：拿到全部编译算子、参数化覆写、普通静态/类型校验、1 次通用复查与确定性渲染器，自行选一条最优解释执行；
2. **`Whole-Query Replay`（复现 `AskWise`/`AIR` 范式）**：共享完全相同的合法候选解释与观测，按整句多世界重放 + 常规数据库缓存；
3. **`Full`（我们的系统）**：加入 **算子级依赖投影因子化执行 + 跨查询/跨覆写复用 + 按单位成本消解分歧排序的定点探查**。

#### 基准分工与统计功效锁定
| 基准（已就位资产） | 论文定位 | 样本与盲测纪律 | 决定性指标与核心消融 |
| :--- | :--- | :--- | :--- |
| **1. `FinMMDocR`（600 题 / 440 篇，20,123 页缓存免费复用）** | **唯一主统计精度终点（`Full` vs `Plain`）** | 编码前按**整篇文档**锁定未接触切分；先抽 60 篇开发文档（每篇 1 题）做 Day 3–4 先导与 Oracle 上限估算，其余锁定作主检验（`N≈500+` 在 15% 分歧下 +5 pp 功效 `80%–87%`）；含缺失 `G2` 图的文档全分母计入 | 全分母官方数值准确率（文档聚类 95% CI + 精确 McNemar）、`Checked` 覆盖率与内部错率、**同阶段真卡 vs 空卡 vs 等长打乱卡**、**本地 `DoubleTake` 式定点重读对照**、耗时 p50/p95 与回本查询密度 $k^*$ |
| **2. `DABstep`（200 dev；`heldout_195_frozen` 严格零触碰！）** | **机制与参数覆写回归主战场** | 同款 27B + 硬 10 轮上限配对重跑专家文本、专家契约、`Plain`、`Full`；保留 `direct_py`/`evo_py` 作历史锚点；加 30 题同臂重复测采样方差 | 200 总分 / 79 组合 / 30 `average_fee` / `total_fees` 归并族；**同规则固定默认 vs 显式可覆写消融**；`heldout_195_frozen.jsonl` 严禁枚举/哈希/评分直至终审解锁 |
| **3. `OntologyBench`（BI+FDA `codex-gpt 212` + `codex-deepseek 176`）** | **跨库迁移 & 因子化系统评测** | 剔除工程调试触碰过的湖后锁定迁移分母；复用昨晚 1,568 题次 `orig/compact/rand/none` 作历史被动基线 | 全分母内容准确率 + 同政策审计分、原生读取恢复的有效视图数、**`Full` vs `Whole-Query Replay` 实测执行耗时与节点求值数** |
| **4. `DocFinQA 350` / `FinanceBench 150` / `KramaBench 104`** | 失败归因与拒答边界诊断 | 固定 40 题面板（检索不变）做“缺源 vs 有源”归因；复用 Krama 审校与交付台账 | 明确测清“零页未命中层”系统边界与欠定义题拒答表现 |

---

### 5. 七天快速证伪与硬止损门禁（先算上限，不过线绝不浪费一周！）

| 天数 | 核心动作 | 硬性 Go / Pivot / Stop 门禁 |
| :---: | :--- | :--- |
| **Day 1** | **立刻关闭 OntologyBench `S7/S8` 排队**（`S5` 最多再给 10 分钟收尾后释放 4 端口）；冻结数据允许清单、文档暴露台账、版本化评分器与主对比；重评 50 条历史提交验一致 | 50/50 评分 100% 一致且零金标泄漏进编译/求解器，方可通过 |
| **Day 2** | 实现两类源适配器、`Plain`、`Whole-Query Replay`、`Full` 与共享确定性渲染器；跑通 **24 道可手审机制用例**（通配、区间、粒度、1:N、覆写、重名 ID、期别、单位量纲、漏图值、序列化） | **24/24** 全部产出预期值或预期 `Open` 状态；任何一条自相矛盾的 `Checked` 回执即阻断上集群 |
| **Day 3** | **关键预检**：在 60 篇开发文档先导集上跑 `Plain`，在仅评分端计算冻结候选库下的 **Oracle 可追回上限 $U/60$** 并核查最便宜分离证据 | **$U \ge 6/60$ → GO**；$1\text{–}5/60$ → 先转向瓶颈组件（如操作数接地）再扩量；**$0/60$ → 立刻 STOP**（单侧 95% 上界 `<4.87%`，止损！） |
| **Day 4** | 60 题先导配对跑 `Full`、`Plain`、`Whole-Query Replay`、真/空/打乱卡、定点重读对照；跑 DABstep 固定默认 vs 可覆写消融；冻结全部代码与提示词 | `Full - Plain ≥ +3/60` 且至少 **2 例**可溯源语义救活；两重放引擎完备检查处语义 100% 一致；DABstep 可覆写相对固定默认在 `average_fee` **`≥ +5/30`** 且 79 组合损失 **`≤ 2/79`** |
| **Day 5** | 跑锁定 `FinMMDocR` 主对比（按文档分块、4 端口轮换，封存分数只验交付/回执/预算） | 各臂基础设施交付率 **`≥ 95%`** |
| **Day 6** | 跑锁定 BI/FDA 迁移对 + `Full` vs `Whole-Query Replay` 系统耗时压测；盲审分歧归因并测真实 $k^*$ 回本密度 | 完备重放零冲突 `Checked` 值 + **`Full` 相对带缓存整句重放执行耗时降 `≥ 25%`**（否则撤掉因子化系统创新宣称） |
| **Day 7** | 一次性解封计算文档聚类 95% CI、覆盖率、语义归因与总成本账单 | **冲 VLDB（GO）**：`FinMMDocR` **`≥ +5 pp`** 且 95% 下界 `> 0`、`Checked` 覆盖率 `≥ 70%`、p95 延迟 `≤ 1.20× Plain`、过 Day 6 系统门禁、BI/FDA 内容准确率 `≥ +2 pp` 且审计非负。<br>**转效率稿（Pivot）**：精度下界 `> -2 pp` 且在观测复用率下总均摊成本降 `≥ 20%`。<br>**止损（Stop）**：95% 上界 `< +5 pp` 或增益全归因于格式/审计效应。 |
