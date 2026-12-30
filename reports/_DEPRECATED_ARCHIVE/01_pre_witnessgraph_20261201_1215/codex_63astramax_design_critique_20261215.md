# WitnessGraph v1 深度架构批判与基础设计加固报告

**设计评审日期：2026-12-15**  
**评审范围：12/13 M1–M6 蓝图、12/14 全量错误归因、12/15 交接方案、官方评分与验证协议、公开物理数据**  
**当前阶段：Pre-implementation Architecture Review**

---

# 0. Executive Verdict｜先给出最终判断

**我的结论是有条件 GO。允许进入基础设施与确定性算法的实现阶段，暂缓冻结当前三项核心创新的论文叙事。**

12/13 方案最有价值的思想仍然成立。12/14 的 1,271 项实验也确实给出了一个值得研究的数据库系统问题。但目前的设计存在三个足以导致顶会拒稿的根本缺陷。

| 根本缺陷 | 严重程度 | 可能的审稿意见 |
|---|---|---|
| 将可验证的数据性质与不可辨识的业务意图混为一谈 | **致命** | 数据能证明这个映射是正确的吗？还是仅仅没有发现反例？ |
| 将 Hitting Set、Zeta Transform、schema clustering、确定性编译等已有技术分别包装为创新 | **致命** | 这些组件的组合究竟产生了什么新的算法能力？ |
| 将建图质量、额外领域知识、检索信息量、代码生成辅助及求解器能力共同归因于 WitnessGraph | **致命** | 你究竟改善了语义层，还是给下游模型提供了更多解决问题的程序？ |

我建议将 WitnessGraph v1 的中心研究问题改写成：

> **在没有下游问题、答案和目标本体的条件下，如何从异构物理数据与原始文档中，联合合成具备可执行语义、可反证结构和明确适用范围的分析视图，并以可控的信息预算向下游分析系统交付这些视图？**

其核心科学原则是：

> **将语义建模转化为带证据约束的关系视图程序合成问题。通过共享数据验证排除错误候选，通过全局一致性选择竞争结构，同时显式保留现有证据无法决定的语义。**

这条原则可以自然覆盖 Burr、OntologyBench、DABstep。

我最终建议保留 **两个主要算法贡献，加一个有条件成立的系统贡献**。

| 层次 | 推荐贡献 | 论文定位 |
|---|---|---|
| **Pillar 1** | Witness-Constrained Relational View Synthesis，基于见证约束的关系视图联合合成 | 核心算法 |
| **Pillar 2** | Shared Verification and Ambiguity-Preserving Contracts，共享验证与保留歧义的可执行契约 | 核心算法与数据库系统 |
| **Pillar 3** | Dependency-Closed Semantic Delivery，依赖闭合的语义交付 | 有独立消融收益才升级为主要贡献 |
| S1–S4 | Typed IR、确定性编译、合法快照、分区调度、可观测性 | 必需的系统基础 |
| M6 | 跨库反馈驱动的通用探针归纳 | **v1.5，移出 v1 主论文** |

另外，我在本次只读核查中发现了几个比原蓝图更加重要的事实。

1. **RBA 在当前评测输入协议下实际上是一个 schema-only 问题。** 没有可用于发现 FD、值包含率或条件取值的实例数据。
2. **`library` 的作者姓名并不满足严格的作者属性 FD。** 简单的精确 FD 分解会漏掉该案例最需要发现的实体。
3. **`astronomy` 的同构 CSV 存在大规模重叠窗口。** 直接 `UNION ALL` 可以保留物理数据，却可能严重重复计算真实观测事件。
4. **DABstep 的 138,236 笔交易可以压缩成 1,173 种规则匹配特征组合。** 在考虑 Zeta Transform 之前，已经可以通过关系代数中的等价类压缩将候选匹配比较次数降低约 115.6 倍。
5. **OB 的 `raw.paths` 能在列锚定层命中多个文件，但普通 CSV 执行读取器可能仅加载第一个文件。** 我已通过官方读取函数进行了内存实测。
6. **Burr 的复合 SQL condition 存在静默语义丢失。** 一个字符串中写入两个 `AND` 条件，实际解析可能只保留第一个。

这些发现需要直接改变 v1 的算法与编译器设计。

---

## 0.1 本次审查的证据边界与引用索引

本次工作没有编写 `witnessgraph/` 代码，没有修改已有仓库、运行记录或配置，没有访问封存任务，没有调用任何模型推理服务。

物理数据检查使用只读文件访问、内存中的 Python 统计、PyArrow 读取和 DuckDB 内存数据库。没有运行需要读取目标映射或答案的官方评测流程。

为控制报告篇幅，下文采用以下路径缩写。所有缩写均对应当前机器上的确切路径。

| 缩写 | 完整路径 |
|---|---|
| `H` | `/data/workspace/yanmy/witnessgraph_design_review_20261215/handoff_witnessgraph_baselines_and_design_20261215.md` |
| `P` | `/data/workspace/yanmy/ontologybench_followup/review_63astra_20261213/codex_63astra_max_review.md` |
| `A` | `/data/workspace/yanmy/witnessgraph_baselines_20261213/reports/error_attribution_20261214/codex_63astramax_error_attribution_20261214.md` |
| `B/` | `/data/workspace/yanmy/witnessgraph_baselines_20261213/baselines_eval/` |
| `O/` | `/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/` |
| `S/` | `O/eob_t1/score/` |
| `G/` | `O/guide/ossie/` |
| `V` | `/data/workspace/yanmy/ontologybench_followup/OntologyBench/gold_tools/verify/eobverify.py` |
| `U/` | `/data/workspace/yanmy/ontologybench_followup/benchmarks_inspect/Burr/` |
| `M/` | `U/evaluator/mapping_parser/` |
| `Q/` | `U/micro_benchmark/` |
| `Lake/` | `/data/workspace/yanmy/ontologybench_followup/eob-lake/` |
| `L/` | `/data/workspace/yanmy/decision_eval_20261208/data/dabstep/context/` |
| `D` | `/data/workspace/yanmy/decision_eval_20261208/dabstep_eval/agents.py` |

`V` 是公开评分程序 `S/parsecheck.py:22–35` 直接调用的物理读取器代码。本次仅核对其公开读取逻辑，没有访问任何目标数据或映射。

下文严格区分三种证据。

- **已有实测**，来自 12/14 已完成归因报告。
- **本次核验**，来自本次对公开物理输入或评分代码的只读检查。
- **设计建议与目标**，尚未实现，也没有 WitnessGraph 实测分数。

---

# 1. 重新理解 1,271 项实验究竟告诉了我们什么

在讨论算法之前，必须先纠正几个容易导致研究路线偏移的判断。

## 1.1 最主要的瓶颈已经发生变化

根据 `A:90–126`，整理原始结果如下。

| 基准 | C | O | E |
|---|---:|---:|---:|
| OB-99 主分 | .21198 | .20354 | .22580 |
| OB-99 有效数 | 46 | 72 | 97 |
| OB 有效输出质量 | .37741 | .24151 | .23044 |
| Burr Micro-54 | .60136 | .71924 | .52140 |
| Burr Real-4 | .13715 | .16655 | .10145 |
| DABstep Open-200 Audited | .375 | .275 | .415 |

上述 1,271 项对应：

\[
99\times3+58\times3+200\times4=1271.
\]

这是三套基准上多个实验臂的运行数量。它们并不构成 1,271 个相互独立的建图样本。

尤其对于 DABstep，200 道题共享同一个物理数据湖。将其当作 200 个独立的领域泛化证据会受到合理质疑。

### OB 的两个互相矛盾的事实

在三臂共同成功的 42 个湖上：

| 方法 | Objective | Join TP / Pred / Gold | Join Precision | Join Recall |
|---|---:|---:|---:|---:|
| C | .5366 | 238 / 282 / 314 | 84.40% | 75.80% |
| O | .3374 | 124 / 287 / 314 | 43.21% | 39.49% |
| E | .3406 | 148 / 159 / 314 | 93.08% | 47.13% |

来源：`A:209–248,630–647`。

但这些共同湖只有 35 个 BI 和 7 个 FDA，**没有 Krama**。

对于超过 133 列的湖：

| 方法 | 有效完成率 | 有效均分 |
|---|---:|---:|
| C | 2/23 | .1609 |
| O | 12/23 | .1757 |
| E | 22/23 | .1371 |

来源：`A:284–315`。

这意味着：

- C 的优势集中在可完成的、中小规模的建模任务。
- E 的高可交付性没有自动转化为复杂湖的高质量。
- O 的结构性探测需要更严格的假边控制。
- 大规模 schema 的问题同时具有物理组织、计算预算、结构歧义和语义压缩四个维度。

如果 WitnessGraph v1 只是复现 C 的局部推理方式，再用增量提交避免失败，它仍可能在 Krama 上停留在低质量区间。

---

## 1.2 12/13 的 M3/M4 最多能直接覆盖多少损失？

这是本次评审中最需要诚实回答的问题。

根据 `A:498–519`，以当前有效率最高的 E 为参考：

| 指标 | E 有效输出失分贡献 | M3/M4 直接相关性 |
|---|---:|---|
| Parse | 2.154 pp | 低 |
| Grain | 3.015 pp | 高 |
| Semantic Join | 4.885 pp | 高 |
| Attribute semantics | 7.064 pp | 低 |
| Metrics | 4.159 pp | 中 |
| Column binding | 7.819 pp | 中低 |
| Concept match | 6.895 pp | 中低 |
| Conditional mapping | 6.451 pp | 高 |
| Relations | 8.509 pp | 中 |
| Hierarchy | 9.677 pp | 低 |
| Constraints | 10.835 pp | 中 |
| **总计** | **71.463 pp** | |

假设原始 M3/M4 可以完美修复 grain、semantic join、conditional mapping 三项的全部失分，则对应的直接失分空间为：

\[
3.015+4.885+6.451=14.351\text{ pp}.
\]

仅占 E 全部有效输出损失的约：

\[
14.351/71.463=20.08\%.
\]

这个数字甚至仍然过于乐观。因为相关指标中还有大量语义角色错误、候选遗漏、物理重构失败和表达格式错误，无法通过谓词子集选择解决。

**结论：12/13 的 M3/M4 适合作为 WitnessGraph 的验证内核，但不足以单独承担全部语义建图创新。**

同样值得注意的是：

- E 的 1,293 个原生约束对象没有任何显式 SQL。
- 导出的 223 个约束锚点全部语法无效。
- 即使这 223 个锚点全部被正确编译，并在现有数量下达到最优 TP，理论上也只恢复约 2.341 pp。
- 实际 constraints 损失为 10.835 pp。

来源：`A:746–775`。

这证明 **约束候选发现能力** 与 **约束编译能力** 必须分开研究。

---

## 1.3 Burr 的研究重点应放在哪里？

12/14 最有价值的发现之一，是原先的排名严重受到格式问题影响。

仅修复 C 的 datatype 表达：

\[
.60136\rightarrow.71801.
\]

O 的分数为 .71924。

两者修复后的差值约为 -.00123，配对 Bootstrap 区间为：

\[
[-.06517,.05887].
\]

来源：`A:982–1006`。

因此，任何宣称 WitnessGraph 在 Burr Micro 上优于现有系统的结论，都应首先超过修复后的 C 和 O。

另外，`A:1063–1096` 给出了更重要的关系建模证据。

| 指标 | C | O | E |
|---|---:|---:|---:|
| 全部 Micro Relation F1 | .5137 | .5617 | .3843 |
| 37 个关系非空场景 | .4524 | .3874 | .2905 |
| 关系非空且各自有效 | .5772 | .3874 | .3981 |

54 个场景中有 17 个关系空集。Burr 对双方空集给满分。

而缺少 PK 的三个场景中，C/O 已经达到 .8889。缺少 FK 的两个场景中达到 .9762/1.0000。

来源：`A:1104–1114`。

**因此，把 Burr 的主要算法预算投入更复杂的 UCC 发现器，收益很可能低于投入角色识别、桥表结构和身份映射选择。**

这将影响后续整个优先级。

---

# 2. Q1｜如何让三个基准成为同一个科学问题？

## 2.1 对当前 ContractIR + CI-1/2/3 方案的批判

目前的设计存在真实的共享部分：

- 有限候选结构。
- 物理列与来源锚点。
- 可以执行的关系条件。
- 键、粒度、基数与聚合约束。
- 证据和反例。
- 从语义对象到目标格式的确定性编译。

但三套创新之间的接口仍然过于松散。

| 当前设计 | 可能暴露的接缝 |
|---|---|
| CI-1 联合结构归纳 | 实际实现可能成为一个自动数据库逆向工程器 |
| CI-2 可执行语义契约 | 实际实现可能成为针对业务规则和收费表的 DSL |
| CI-3 依赖闭合执行 | 实际实现可能成为一个 DABstep 专用检索器 |
| M4 Zeta | 可能只在人工构造的布尔谓词实验上有意义 |
| M6 Probe induction | 引入额外训练反馈、泛化协议和算法主张 |

如果代码最终形成三个互相调用很少的模块：

```text
burr_induction/
ob_induction/
dabstep_contracts/
```

即使它们共享某些 Python dataclass，论文仍然很难建立统一性。

真正应当共享的是：

1. 候选对象的形式语义。
2. 竞争假设的表示方式。
3. 证据验证与反例传播机制。
4. 选择与提交规则。
5. 已确定和未确定语义的输出协议。

---

## 2.2 推荐统一数据模型：带条件与粒度的关系视图

建议将所有主要语义对象统一表示为一个关系视图程序。

给定物理输入：

\[
\mathcal D=\{R_1,\ldots,R_n\},
\]

以及原始文档、DDL、字段说明等证据：

\[
\mathcal E.
\]

每个物理关系遵循 bag semantics。允许重复行、缺失值、嵌套集合、来源标识及派生字段。

定义一个逻辑视图：

\[
v=
\langle
Q,\ K,\ G,\ \phi,\ \mu,\ \tau,\ \pi
\rangle.
\]

其中：

| 分量 | 语义 |
|---|---|
| \(Q\) | 类型化关系代数程序 |
| \(K\) | 业务对象身份表达式 |
| \(G\) | 输出粒度与行标识 |
| \(\phi\) | 成员资格、连接条件或适用范围 |
| \(\mu\) | 参与性、基数以及重复项处理约束 |
| \(\tau\) | 类型、单位、时间和空值语义 |
| \(\pi\) | 来源、依赖与证据状态 |

其中最重要的是：

\[
\boxed{K\neq G}
\]

业务身份与行粒度必须分开。

例如，一张交易表中的商户身份可能为 `merchant_id`，而记录粒度为 `transaction_id`。同一商户可以出现数百万次。

同样，一张宽表中的 Author 身份可能由作者字段表示，物理行粒度仍然是 ISBN。

如果把业务实体身份直接等同于当前物理表的 UCC，将系统性地漏掉隐式实体。

### 三个基准的统一实例

| 逻辑视图 | \(Q\) | \(K/G\) | \(\phi\) | \(\mu\) |
|---|---|---|---|---|
| Burr ClassMap | 投影、连接、筛选 | Class URI 身份 | 成员条件 | 实体出现次数 |
| Burr ObjectProperty | 关系投影 | 两端身份 | FK 或同一行映射 | 关系多重性 |
| OB Dataset | 读取、组合、重构 | 记录 grain | 来源条件 | 重复和分区处理 |
| OB EntityType | 逻辑投影 | 业务身份 | 概念成员条件 | 身份一致性 |
| OB Relationship | 关系连接 | 两端 grain | 等值、区间、时间等 | Cardinality |
| OB Metric | 聚合视图 | Grouping keys | Filter | 聚合以及去重 |
| DABstep Rule | 适用性连接 | 事实与规则身份 | Typed predicates | 匹配数量 |
| DABstep Metric | 分组、条件与归约 | 指标粒度 | Scope | SUM、AVG 等 |

由此，实体发现、关系发现、指标构建和规则合成都成为：

> **寻找符合证据与契约约束的视图程序，并建立这些程序之间的依赖图。**

---

## 2.3 核心形式化：有限候选语法上的联合推断

令候选视图集合为：

\[
\mathcal H=\{h_1,\ldots,h_m\}.
\]

每个候选 \(h_i\) 有一个选择变量：

\[
x_i\in\{0,1\}.
\]

另外引入有限域变量，例如：

\[
z_{\mathrm{bridge}}\in
\{\mathrm{collapse},\mathrm{reify},\mathrm{unresolved}\},
\]

\[
z_{\mathrm{empty}}\in
\{\mathrm{wildcard},\mathrm{emptyset},\mathrm{unknown}\}.
\]

定义一个证据对象：

\[
w=
\langle
scope,\ predicate,\ polarity,\ strength,\ provenance,\ coverage
\rangle.
\]

其检查结果具有明确范围：

\[
\operatorname{check}(w,h,\mathcal D)
\in
\{\mathrm{PASS},\mathrm{FAIL},\mathrm{UNKNOWN}\}.
\]

例如：

- 一个重复键是一条可以反驳唯一性的反例。
- 一个未命中的目的键可以反驳完整关系上的严格包含依赖。
- 一个数据类型错误可以反驳某种计算表达式。
- 一个原始手册条款可以确定 NULL 的业务含义。
- 一次采样没有发现重复值，只能形成采样范围内的支持。

选择问题可以写为：

\[
\begin{aligned}
\min_{x,z}\quad
&\sum_{w\in W_s}\lambda_w
\ell_w(x,z)\\
&+\lambda_c L_{\mathrm{complexity}}(x,z)\\
&+\lambda_u L_{\mathrm{uncovered}}(x,z)\\
&+\lambda_r L_{\mathrm{risk}}(x,z)\\
\text{s.t.}\quad
& C_{\mathrm{type}}(x,z),\\
& C_{\mathrm{dependency}}(x,z),\\
& C_{\mathrm{identity}}(x,z),\\
& C_{\mathrm{integrity}}(x,z),\\
& C_{\mathrm{hard\ evidence}}(x,z).
\end{aligned}
\]

这里需要两个关键设计限制。

### 限制一，硬约束必须具有明确的前提

例如：

\[
x_{\mathrm{strictFK}}
\Rightarrow
\operatorname{IND}(R.X,S.Y).
\]

假如目标表只有一个未声明完整性的前 5,000 行样本，不能直接使用样本中的孤立值否决整个真实数据库的 FK。

需要表达：

\[
\operatorname{Complete}(S)
\land x_{\mathrm{strictFK}}
\Rightarrow
\operatorname{IND}(R.X,S.Y).
\]

数据是否完整成为约束的组成部分。

### 限制二，缺少候选时不得假装找到了最优结构

假如正确的复合 FK 根本不在 \(\mathcal H\) 中，再完美的求解器也无法恢复它。

因此必须独立报告：

- Candidate recall。
- Conditional selection accuracy。
- Compilation fidelity。
- Final task accuracy。

这四个阶段的损失不能混为一谈。

---

## 2.4 真正值得研究的新机制：反例驱动的联合合成

建议采用 Counterexample-Guided Inductive Synthesis 的基本组织方式。

```text
物理来源与文档
        │
        ▼
有限类型候选生成
        │
        ▼
局部证据与结构约束
        │
        ▼
全局选择候选视图集合
        │
        ▼
共享执行验证
        │
        ├── 发现反例 → 增加约束或扩展必要候选
        │                    │
        │                    └── 返回全局选择
        │
        ▼
可验证结果与未决歧义
        │
        ▼
合法提交与目标编译
```

最值得研究的部分是 **联合反例传播**。

例如：

- 选择某个业务实体身份。
- 选择一个指向该实体的关系。
- 选择某种 `many_to_one` 基数。
- 组合执行之后出现扇出。

这条反例可能无法单独否定上述任何一个对象。它只能否定三者的联合选择。

设当前组合为：

\[
x_a=x_b=x_c=1.
\]

则加入：

\[
\neg x_a\lor\neg x_b\lor\neg x_c.
\]

这一约束保留了其他可能的修复方式。

例如换目标实体、换身份键、补充连接列、修改基数声明。

这比贪心地删除当前边更有价值，也比直接让 27B 重新生成整个 schema 更可靠。

### 可以严谨证明的性质

在以下条件成立时：

1. 候选空间有限。
2. 验证器对声明的语义范围是精确的。
3. 每条新加入的硬约束仅排除确实违反语义要求的候选组合。
4. 求解器能够完整搜索相应候选空间。

则：

- 每次失败至少排除一个当前解。
- 算法在有限轮次内停止。
- 找到的解满足所有已验证硬约束。
- 若完整求解至最优，则在给定候选空间和目标函数内最优。

上述证明不涉及恢复真实世界唯一正确的本体。

这一区别应该写进论文的 formal guarantees。

---

## 2.5 增加一个比普通 confidence 更重要的概念：可辨识性

定义满足现有硬证据的可行解集合：

\[
\mathcal F=
\{h\in\mathcal H\mid h\models W_{\mathrm{hard}}\}.
\]

某项语义 \(s\) 如果满足：

\[
\forall h\in\mathcal F,\quad h\models s,
\]

则称其在当前证据和候选语言下被确定。

实际实现不需要枚举所有世界，可以利用反向可满足性检查：

\[
\mathcal F\land\neg s
\]

如果不可满足，则 \(s\) 在当前模型中被强制成立。

建议采用以下状态。

| 状态 | 精确定义 |
|---|---|
| `DECLARED` | DDL 或原始规范明确声明 |
| `VERIFIED_INSTANCE` | 在指定完整数据快照上精确验证 |
| `SUPPORTED` | 有统计或语义支持，但仍存在竞争解释 |
| `UNDERDETERMINED` | 至少两个可行解释在当前证据下不可消除 |
| `CONTRADICTED` | 存在明确冲突或反例 |
| `UNOBSERVABLE` | 缺少执行此项验证所需的物理数据 |

必须保留以下独立维度：

\[
EvidenceState
\times ParamPolicy
\times ExposurePolicy.
\]

这一点继承 12/13 方案 `P:879–971`。

但建议额外记录：

\[
ObservationScope
\times Completeness.
\]

RBA 的无实例数据直接说明了这两个维度的必要性。

---

## 2.6 与最接近工作的真实差异

通过外部文献核查，当前已有工作对我们的新颖性构成了实质性压力。

| 工作 | 已经证明或提供的能力 | WitnessGraph 不能重复声明的贡献 |
|---|---|---|
| [HPIValid](https://hpi.de/fileadmin/user_upload/fachgebiete/naumann/publications/PDFs/2020_birnick_hitting.pdf) | 基于部分差异集信息和 Hitting Set 的 UCC 发现 | 将唯一列组合转换为 Hitting Set |
| [FDHits](https://publikationen.bibliothek.kit.edu/1000169608/152526450) | FD 枚举、混合验证、共享候选验证与并行化 | 将 FD 发现转化为最小击中集 |
| [Schuyler](https://www.vldb.org/pvldb/vol19/p657-laskowski.pdf) | 自监督关系表聚类 | 使用语义和结构信息进行表分组 |
| [Hamilton](https://www.vldb.org/pvldb/vol19/p5203-laskowski.pdf) | 分区建模、全局属性及关系发现 | 使用 LLM 做分治本体归纳 |
| [Lin & Sun 公开手稿](https://www.linjm.cc/assets/papers/2026-10/ontology-manuscript.pdf) | 零模型 DET-V2、实例数据验证、完整性补救、实例级 extent 评价 | 确定性建图、数据 profiling、遗漏表修复本身 |

最后一篇尤其需要重视。它已经明确指出 Burr 的 schema completeness、计分惯例和实例数据使用的重要性，还提出了零调用规则引擎。

因此，WitnessGraph 最有希望形成科研差异的主张是：

> **同一组类型化关系视图，在身份、条件、基数、聚合和依赖选择之间共享反例，并显式区分由数据确定的结论与仍需业务解释的结论。**

这是值得通过系统实验检验的研究假设。目前尚不能宣称这一组合已经达到 SOTA。

---

# 3. Q2｜重新审判 M3/M4

## 3.1 对原始 M3 的评价

12/13 的 M3 定义见 `P:1199–1365`。

给定宽松候选连接：

\[
J_0,
\]

原子谓词：

\[
\mathcal P=\{p_1,\ldots,p_d\},
\]

对于候选匹配记录 \(u\)，定义失败集合：

\[
F(u)=\{i\mid p_i(u)\neq\mathrm{TRUE}\}.
\]

选择谓词子集 \(S\subseteq\mathcal P\) 后：

\[
u\in J_S
\iff
S\cap F(u)=\varnothing.
\]

负见证组 \(N\) 要求至少排除其中一条记录：

\[
S\cap\bigcup_{u\in N}F(u)\neq\varnothing.
\]

正见证组 \(P\) 要求至少保留一条：

\[
\exists u\in P,\quad S\cap F(u)=\varnothing.
\]

这个形式化本身成立。

问题出在它依赖四个强前提：

1. 宽松连接 \(J_0\) 已经包含真实匹配。
2. 真实谓词可以表示成某个有限候选集合上的合取。
3. 正负见证可以从原始输入中独立获得。
4. 最小谓词集合与最符合业务含义的谓词集合具有较强对应关系。

真实数据中，这四个条件经常同时失败。

### 一个直接击穿原目标函数的例子

假设当前数据里的所有记录恰好来自同一个 Region。

正确业务连接为：

\[
CustomerID=CustomerID'
\land Region=Region'.
\]

当前数据上，仅使用 `CustomerID` 就满足所有唯一性和覆盖要求。

原始最小谓词方案必然倾向于删除 Region。

但在新加入其他地区数据后，该连接就会失效。

因此：

\[
\text{Minimal on current instance}
\not\Rightarrow
\text{Semantically complete}.
\]

同理，一个收费档位条件可能当前没有筛除任何交易，仍然是规范明确要求的业务条件。

### 设计修正

将最小性降级为满足证据之后的复杂度准则。

\[
\begin{aligned}
\min_S\quad&
\lambda_c |S|
+
\lambda_e L_{\mathrm{evidence}}(S)
+
\lambda_r L_{\mathrm{risk}}(S)\\
\text{s.t.}\quad&
\mathcal P_{\mathrm{required}}\subseteq S,\\
& W_{\mathrm{hard}}(S)=\mathrm{PASS}.
\end{aligned}
\]

规范要求、识别角色所必需的条件、未来分区可能变化的维度，应允许在当前快照上冗余。

---

## 3.2 同一个 Hitting Set 引擎能否解决四类任务？

我的判断是：

**可以统一反例表示与验证基础设施。不能把四类任务全部归约为普通最小 Hitting Set。**

必须明确区分其逻辑结构。

| 任务 | 数学结构 | 普通 Hitting Set 是否充分 |
|---|---|---|
| UCC / 唯一键 | 区分所有行对 | 是 |
| FD，固定 RHS | 区分 RHS 不相等的行对 | 是 |
| 排除冲突匹配 | 至少消除某个冲突成员 | 是，合取谓词条件下 |
| FK / IND | 每个来源值至少存在一个对应目标 | 否，包含存在量词 |
| 复合连接 | 对齐、选择、存在性与基数联合约束 | 否 |
| Conditional mapping | 分区、覆盖、身份和语义角色联合选择 | 否 |
| Wildcard / Range | 算子解释与各谓词条件的选择 | 部分 |
| SUM / AVG / PRIORITY | 非单调数值程序与业务归约 | 否 |

建议统一为一个共享的 **Witness-Constrained Verification Engine**。

其内部提供若干专用执行路径。

不必强迫每一项验证通过相同的数学变换。

---

## 3.3 第一类，Minimal Unique Key 与 FD 发现

对关系 \(R\) 的任意两个不同记录出现位置 \(r_i,r_j\)，定义：

\[
\Delta_{ij}
=
\{a\in Attr(R)\mid r_i[a]\neq r_j[a]\}.
\]

对于非空数据、已确定的相等语义和非空键列：

\[
K\text{ is unique}
\iff
\forall i<j,\quad K\cap\Delta_{ij}\neq\varnothing.
\]

因此最小 UCC 对应最小击中集。

对于固定右侧属性 \(Y\) 的 FD：

\[
X\rightarrow Y,
\]

只需考虑：

\[
r_i[Y]\neq r_j[Y]
\]

的行对。

此时：

\[
X\rightarrow Y
\iff
\forall i,j:r_i[Y]\neq r_j[Y],\quad
X\cap\Delta_{ij}\neq\varnothing.
\]

这使 UCC 和 FD 可以共享：

- 字典编码列。
- 相等类分区。
- 差异掩码。
- 反例索引。
- 最小击中集枚举。
- 候选精确验证。

### 不允许使用全量行对枚举

对于 \(n\) 行数据，显式枚举行对需要：

\[
O(n^2).
\]

即使在 DABstep 的 138,236 行规模上，也会出现约 95.5 亿个行对。

推荐以下流程：

1. DDL 中的 PK、UNIQUE、FK 建立初始候选。
2. 单列统计识别常量、全空列、近唯一列和重复程度。
3. 使用分区索引发现重复组。
4. 只从当前候选的重复组中抽取未区分行对。
5. 从差异集合中删除冗余超集。
6. 枚举候选最小击中集。
7. 对候选执行完整分组验证。
8. 将失败重复组重新加入反例集合。

这属于已有 UCC/FD 技术，应将其作为成熟内核复用并进行扩展。

### 键发现必须额外区分四种概念

| 对象 | 定义 |
|---|---|
| `DeclaredKey` | DDL 明确声明的键 |
| `InstanceUCC` | 当前数据快照上的最小唯一列组合 |
| `BusinessIdentity` | 业务对象身份 |
| `RowGrain` | 当前视图的一行代表什么 |

典型伪键包括：

- 唯一时间戳。
- 随机哈希。
- 数值连续的测量值。
- 导出时增加的行号。
- 小样本偶然唯一的属性组合。

这些字段可以是 UCC，同时缺少作为实体身份的合理性。

### NULL 和空表规则

推荐正式规定：

- 全空表或零数据行的 UCC 检查结果记为 `UNOBSERVABLE`。
- 一行表的唯一性可以记录为平凡实例性质，证据权重为零或极低。
- `BusinessIdentity` 的默认策略要求组成列均非 NULL。
- 可空 UNIQUE 和普通业务 PK 必须分别处理。
- SQL 的 UNKNOWN、物理缺失值、尚未确定的业务含义分别记录。

本次使用 DuckDB 内存数据库验证：

对于两行 `(NULL,1)`、`(2,2)`，

| 表达式 | 结果 |
|---|---:|
| `count(*)` | 2 |
| `count(distinct a)` | 1 |
| `count(distinct (a,b))` | 2 |

因此，复合 DISTINCT 的唯一性结果不能代替显式的非空验证。

---

## 3.4 第二类，复合连接、包含依赖与精确基数

### 连接候选应该从目标键反向生成

不建议在所有表的所有列组合之间进行全面搜索。

首先发现目标候选键：

\[
K_T=(k_1,\ldots,k_d).
\]

再为每个 \(k_i\) 构造来源列候选：

\[
C_i=\{s\in Attr(S)\mid compatible(s,k_i)\}.
\]

兼容条件包括：

- 数据类型与可逆转换。
- 单位、时间粒度。
- 列名与别名。
- DDL 角色。
- 值域包含情况。
- 业务上下文。
- 数据生成过程。

利用有界的二部匹配或 beam search 获得复合列对齐假设。

保留声明 FK 的完整列顺序和映射方向。

**不应先找大量单列边，再希望模型把它们重新拼成复合边。**

---

### 无需物化连接的基数计算

设连接键值 \(k\) 在左右关系中的频数分别为：

\[
f_L(k),\qquad f_R(k).
\]

如果采用 SQL 普通等值连接，则含 NULL 的连接元组按相应 SQL 规则单独处理。

对于非空键：

\[
|L\bowtie R|
=
\sum_k f_L(k)f_R(k).
\]

左侧无匹配记录数：

\[
N_0=
\sum_{k:f_R(k)=0}f_L(k).
\]

左侧多匹配记录数：

\[
N_{>1}
=
\sum_{k:f_R(k)>1}f_L(k).
\]

左侧输出最大扇出：

\[
F_{\max}
=
\max_{k:f_L(k)>0}f_R(k).
\]

左连接的精确输出行数：

\[
|L\mathbin{\text{ LEFT JOIN }}R|
=
\sum_k f_L(k)\max(1,f_R(k)).
\]

在存在可复用的键频率索引后，大量包含率和基数检查可以通过哈希查找与分组完成，无需为每一个候选执行完整连接。

但需要明确：

- 频率统计本身仍有成本。
- 不同键组合的数量可能是指数级。
- 精确 IND 必须检查元组级包含，不能由各个单列包含率相乘替代。
- 当连接条件包含区间、时间或集合时，需要其他索引与执行机制。

---

### 本次物理核验一：`superstore`

公开文件：

```text
Lake/fdabench/superstore/east_superstore.parquet
Lake/fdabench/superstore/people.parquet
Lake/fdabench/superstore/product.parquet
```

使用 PyArrow 读取，基于 Counter 计算来源行在目标表中的匹配次数。

| 来源 5,696 行 | 候选连接 | 总匹配对数 | 多匹配来源行 | 零匹配来源行 |
|---|---|---:|---:|---:|
| East | Customer ID | 18,992 | 5,606 | 0 |
| East | Customer ID + Region | 5,696 | 0 | 0 |
| East | Product ID | 17,848 | 5,518 | 0 |
| East | Product ID + Region | 5,696 | 0 | 0 |

其他三个地区表也具有相同的复合连接修复模式。

这提供了非常强的联合见证。

- 单列连接具有完整覆盖。
- 单列连接违反目标维度身份的预期唯一性。
- 添加 Region 后恢复一对一的来源行匹配。
- 相同结构在多个独立物理分区中重复出现。

这种情况非常适合 M3。

但是，真正使算法成功的是：

\[
\text{目标身份候选}+
\text{连接列扩展}+
\text{基数见证}+
\text{跨分区复现}.
\]

单独优化相对覆盖率无法区分上述两个连接。

---

### 本次物理核验二：`genes`

公开文件：

```text
Lake/fdabench/genes/Genes.parquet
Lake/fdabench/genes/Classification.parquet
Lake/fdabench/genes/Interactions.parquet
```

| 文件 | 行数 | 不同 GeneID 数 |
|---|---:|---:|
| Genes | 4,346 | 862 |
| Classification | 862 | 862 |
| Interactions | 910 | — |

使用两个 GeneID 角色分别检查：

| 来源角色 | 目标 | 匹配对数 | 多匹配行 | 最大扇出 |
|---|---|---:|---:|---:|
| GeneID1 | Genes | 5,335 | 892 | 50 |
| GeneID1 | Classification | 910 | 0 | 1 |
| GeneID2 | Genes | 5,578 | 889 | 60 |
| GeneID2 | Classification | 910 | 0 | 1 |

两张候选目标表在 GeneID 值域上都具有完整覆盖。

**这个例子比 12/14 的解释更有希望被确定性算法解决。**

对于当前物理输入，`Classification` 在 GeneID 粒度上具有唯一性，而 `Genes` 在相同字段上具有明显的记录扩张。

因此，只要能够识别当前关系需要指向 Gene 身份粒度，就可以利用确定性的基数见证进行强力筛选。

角色语义仍然重要，但此例无需把主要希望寄托在 27B 的语义判断上。

---

### 本次物理核验三：`wildfire`

公开文件：

```text
Lake/kramabench/wildfire/Wildfire_Acres_by_State.csv
Lake/kramabench/wildfire/Wildfire_Fires_by_State.csv
Lake/kramabench/wildfire/annual_aqi_by_county_2024.csv
Lake/kramabench/wildfire/NST-EST2024-POP.xlsx
```

直接读取 CSV 表头和 XLSX 工作表 XML 得到：

| 对象 | 物理结构 |
|---|---|
| Acres | 52 行，52 个不同 State，没有 Year |
| Fires | 37 行，37 个不同 State，没有 Year |
| AQI | 986 行，54 个不同 State，Year 为 2024 |
| Population | 第 3 行为 Geographic Area 与人口指标，第 4 行 C–G 对应 2020–2024 |

人口文件还同时包含全国、地区与州等不同地理层级。

这暴露了一个更基础的问题。

要发现 `(State, Year)` 对 `(Geographic Area, Year)` 的复合连接，必须首先将人口表进行：

1. 多行表头识别。
2. 年度列提取。
3. 受控 UNPIVOT。
4. 地理层级区分。
5. 时间与名称标准化。

然后才能进行键与包含率验证。

没有 Year 的来源不能为了匹配人口表而被任意补上 2024。

**复合连接发现依赖物理关系恢复。M1 必须先于、并允许与 M3 迭代。**

---

## 3.5 第三类，Discriminator 与 Conditional Mapping

令宽表 \(R\) 中有潜在判别列 \(Z\)，候选身份列 \(K\)，属性集合 \(B\)。

需要比较至少以下三类假设：

\[
H_0=\mathrm{SingleEntity}(K,B),
\]

\[
H_1=\mathrm{SameIdentityWithRoles}(K,Z,B),
\]

\[
H_2=\mathrm{GuardedEntities}
\left\{(\phi_i,K_i,B_i)\right\}_{i=1}^{m}.
\]

其中：

\[
\phi_i(r)=[r.Z=z_i].
\]

判别列的低基数只用于候选生成，不足以确定存在子类。

建议使用四类结构证据。

### 证据 A：属性可用性随判别值变化

设 \(M_a(r)\) 为属性 \(a\) 是否缺失的指示变量。

计算：

\[
I(Z;M_a).
\]

如果一组相关字段在特定类型下系统性出现，而在其他类型下系统性缺失，支持条件实体或条件属性集合。

### 证据 B：条件身份约束

例如：

\[
R[Z=z_i].K_i
\]

在该分区内能够识别合理的身份或稳定属性束。

### 证据 C：外部关系的角色纯度

将其他表指向当前实体的不同角色分别统计。

对于角色 \(r\)：

\[
P(Z=z\mid r).
\]

不同引用角色若稳定地区分不同判别值，这比字段名为 `type` 更有信息量。

### 证据 D：条件映射的描述长度收益

比较条件分解前后的解释代价：

\[
\begin{aligned}
\Delta_{\mathrm{split}}={}&
L(\text{未分解模型及残差})\\
&-L(\text{分解模型及残差})\\
&-\lambda\cdot\mathrm{ComplexityPenalty}.
\end{aligned}
\]

这里的 \(L\) 可以基于实际的编码长度，例如条件属性缺失模式的对数似然、FD 冲突残差、关系冲突及描述复杂度。

必须保证：

- 不允许无限切分。
- 不因小样本纯度直接确认子类。
- 不强制条件分区互斥。
- 数据中存在复合身份时，允许同一个实体具有多个角色。

### 本次物理核验：`scenario_e/paper`

文件：

```text
Q/complex/scenario_e/paper/schema.sql:11–34
Q/complex/scenario_e/paper/person.csv
Q/complex/scenario_e/paper/paper.csv
```

内存统计结果：

| 指标 | 结果 |
|---|---:|
| Person 总数 | 500 |
| `type=author` | 250 |
| `type=reviewer` | 250 |
| Paper 总数 | 500 |
| author_id 引用 author | 500/500 |
| reviewer_id 引用 reviewer | 500/500 |

这几乎是一个教科书式的角色见证。

即使隐藏 `author` 和 `reviewer` 的自然语言含义，两个物理引用角色也形成高度一致的目标分区。

此类见证适合进入统一的约束求解器。

但是，只有单张表出现字符串 `type=A/B`，没有任何属性差异、角色证据或规范支持时，不应自动产生两个实体类。

---

## 3.6 第四类，业务条件与规则验证

这里必须引入原 M3 没有充分表达的一类变量。

**算子解释本身也是候选。**

对于一个数组字段 \(a\) 和标量字段 \(x\)，候选可能包含：

\[
p_1=[x\in a],
\]

\[
p_2=[a=\varnothing\lor x\in a],
\]

\[
p_3=[a=\mathrm{NULL}\lor x\in a],
\]

\[
p_4=[a=\mathrm{NULL}\lor a=\varnothing\lor x\in a].
\]

这些候选之间应建立：

\[
\operatorname{ExactlyOne}(p_1,p_2,p_3,p_4),
\]

或者允许显式的 `UNRESOLVED`。

否则普通 Hitting Set 可能通过完全删除该字段谓词获得覆盖率更高的结果。

类似地：

- 区间边界属于有限域候选。
- 时间窗口定义属于有限域候选。
- 计数率与金额率属于公式候选。
- 去重和归约属于不同执行程序。

**推荐约束求解器处理解释变量，位掩码验证器处理大量候选的实际执行。**

---

# 4. Positive Witness Fallback｜整个算法成立与否的关键

## 4.1 必须废弃“没有正见证就提高覆盖率”的直接降级策略

当前设计最大的潜在逻辑漏洞是：

> 选择能够解释更多数据的关系，因此该关系更正确。

这个推理一般不成立。

一个少了限制条件的连接，覆盖率通常会更高。

一个完全没有筛选的收费规则，覆盖率可能恰好达到 100%。

因此：

\[
\operatorname{Coverage}(h_1)>
\operatorname{Coverage}(h_2)
\]

无法推出：

\[
h_1\text{ 更正确}.
\]

相对覆盖率只能在明确的业务前提下作为软约束使用。

---

## 4.2 建议采用分层正负见证语义

设 \(x\) 是来源对象，\(M_h(x)\) 是候选程序 \(h\) 的匹配多重集合。

定义：

\[
m_h(x)=|M_h(x)|.
\]

这里保留重复出现次数，且在需要时保留右侧记录身份。

### Tier A：明确的全参与约束

当存在独立证据证明某种关系是强制参与时，使用：

\[
\forall x\in D_{\mathrm{required}},
\quad
m_h(x)\ge1.
\]

如果同时要求唯一匹配：

\[
\forall x\in D_{\mathrm{required}},
\quad
m_h(x)=1.
\]

适用前提包括：

- 声明的 NOT NULL FK，目标在检查范围内完整。
- 原始业务文档规定每个对象必须存在有效对应项。
- 带有明确引用身份的来源记录。

这是可以作为硬约束的正见证。

---

### Tier B：可选参与与条件参与

对普通可空 FK：

\[
m_h(x)\in\{0,1\}.
\]

对于完整的引用关系，可进一步写为：

\[
\operatorname{NonNull}(x.K)
\Rightarrow m_h(x)=1.
\]

对于复合 FK，还须区分数据库声明的 MATCH SIMPLE、MATCH FULL 和实际缺失策略。

OB 常见的业务可选关系可以使用：

\[
0\le m_h(x)\le1.
\]

此时未匹配不自动构成错误。

如果采用 LEFT JOIN，真正需要保障的是：

\[
\forall x,\quad
\operatorname{outputMultiplicity}_h(x)\ge1.
\]

这与：

\[
m_h(x)\ge1
\]

是两个不同要求。

---

### Tier C：独立证据支持的相对覆盖率

如果存在独立的候选适用范围 \(D_j\)，但缺少逐行真实匹配标签，可以定义分层覆盖率。

\[
C_j(h)=
\frac{
\sum_{x\in D_j}w_x\mathbf1[m_h(x)>0]
}{
\sum_{x\in D_j}w_x
}.
\]

使用独立参考 \(h_{\mathrm{ref}}\) 和可解释的允许下降量 \(\epsilon_j\)：

\[
C_j(h)\ge
C_j(h_{\mathrm{ref}})-\epsilon_j.
\]

作为软损失：

\[
L_{\mathrm{coverage}}
=
\sum_j\lambda_j
\max\bigl(
0,
C_j(h_{\mathrm{ref}})
-\epsilon_j-C_j(h)
\bigr).
\]

严格要求：

1. \(D_j\) 的选择不能依赖当前候选产生的匹配结果。
2. 参考关系必须有独立来源。
3. 不允许把任意宽松连接的覆盖率直接定为目标。
4. 缺少参考时，覆盖率只作为观测统计。
5. 分母为空的层级记录为不可观测。

例如，按非空协议号、特定业务类别、有效月份、可用引用属性进行分层，通常比整个关系上的单个覆盖百分比更合理。

---

### Tier D：多匹配保持

对明确允许多重匹配的关系：

\[
m_h(x)\in[0,\infty).
\]

该条件没有要求全覆盖。

如果已经有独立的适用性定义 \(\phi\)，则需要保持完整的适用记录集合：

\[
M_h(x)=
\{y\mid\phi(x,y)=\mathrm{TRUE}\}_{bag}.
\]

这意味着：

- 不允许任意 `LIMIT 1`。
- 不允许无证据地 `DISTINCT`。
- 不允许先按来源身份合并后丢失规则身份。
- 不允许仅验证匹配数量相同。

最后一点非常重要。

两个程序可能对于每笔交易都匹配两条规则，但匹配到的具体规则完全不同。

因此，必须同时比较：

\[
\operatorname{count}(M_h(x))
\]

以及：

\[
\operatorname{multisetOfTargetIDs}(M_h(x)).
\]

---

### Tier E：无正见证

如果不存在独立来源支持任何参与性下界，则：

\[
l(x)=0,
\qquad
u(x)=+\infty.
\]

候选选择只能依据其他可用证据：

- 业务文档。
- 类型一致性。
- 独立结构约束。
- 角色语义。
- 反例。
- 复杂度。
- 可辨识性。

不存在正见证时，系统必须允许拒绝做出确定性判断。

**保留未决语义是合法输出。**

---

## 4.3 DABstep 提供了最直接的反例

12/13 的 44.3% 来自单日探针：

\[
175/395=44.30\%.
\]

来源：`P:130–141`。

12/14 的全集重构为：

\[
56464/138236=40.846\%.
\]

来源：`A:1803–1876`。

不能将两个比例混用。

### 本次独立物理复算

只读访问：

```text
L/payments.csv
L/fees.json
L/merchant_data.json
L/manual.md:78–97,225
L/payments-readme.md:6–26
```

按照归因报告中明确记录的自然月、金额欺诈率、档位和匹配解释进行内存复算。

没有读取任何任务或答案。

| 每笔交易的匹配规则数 | 本次复算 |
|---:|---:|
| 0 | 56,464 |
| 1 | 39,711 |
| 2 | 31,186 |
| 3 | 9,002 |
| 4 | 1,455 |
| 5 | 171 |
| 6 | 101 |
| 7 | 122 |
| 8 | 7 |
| 9 | 17 |
| **合计** | **138,236** |

由此得到：

- 多匹配交易 42,061 笔。
- 总匹配对数 137,433。
- 最大匹配数 9。
- 覆盖到至少一笔交易的不同规则 ID 为 118。

进一步保持其他解释不变，仅修改空数组语义：

| 空数组解释 | 零匹配笔数 | 单匹配笔数 | 多匹配笔数 | 实际被命中的规则数 |
|---|---:|---:|---:|---:|
| Empty = wildcard | 56,464 | 39,711 | 42,061 | 118 |
| Empty = empty set | 137,955 | 281 | 0 | 5 |

差异极大。

但是，第二组覆盖率极低这一事实，依然不能独立证明第一组必然是业务规范。

因为某张规则表完全可能只覆盖特定商家、特定产品、特定地区或特定服务。

### 一个更危险的陷阱

上述正确重构下：

\[
|J|=137433,
\qquad |Payments|=138236.
\]

所以：

\[
|J|/|Payments|\approx0.9942.
\]

如果只看全局连接前后的行数，可能误以为这是一个接近完美的 1:1 连接。

实际却有：

- 40.85% 的记录零匹配。
- 30.43% 的记录多匹配。

零匹配与多匹配在总行数中几乎抵消。

**全局 expansion ratio 不足以证明连接基数。**

WitnessGraph 必须记录逐来源身份的匹配次数分布。

---

# 5. M4 应该如何重构？

## 5.1 Zeta Transform 应当保留，但降级为可选执行优化

原方案 `P:1854–1953` 已经验证：

- 32,768 个候选组合。
- 65,536 个分组计数比较。
- 计数不一致为零。

这证明了特定布尔合取语义下的计算正确性。

尚未证明：

- 实际数据上的最优执行方式。
- 全链路加速。
- NULL 和 UNKNOWN 的处理正确性。
- 多匹配身份保持。
- 复杂契约上的适用性。
- 大规模分组后的内存可行性。

### 正确的公式

令失败集合掩码为 \(F(u)\)。

定义：

\[
H_g(m)=
\sum_{u\in J_0:g(u)=g}
w(u)\mathbf1[F(u)=m].
\]

选择谓词集合 \(S\) 后：

\[
C_g(S)=
\sum_{m\subseteq\overline S}H_g(m).
\]

对所有掩码执行 Subset Zeta Transform：

\[
Z_g(A)=\sum_{m\subseteq A}H_g(m).
\]

则：

\[
C_g(S)=Z_g(\overline S).
\]

对于 \(G\) 个分组和 \(d\) 个原子谓词：

\[
T=O(|J_0|d+Gd2^d),
\]

\[
M=O(G2^d).
\]

真正的问题往往是 \(G2^d\)。

例如：

| 分组数 | 谓词数 | 仅一份 int64 稠密直方图 |
|---:|---:|---:|
| 1,000 | 8 | 1.95 MiB |
| 100,000 | 12 | 3.05 GiB |
| 138,236 | 15 | 33.75 GiB |
| 138,236 | 20 | 约 1.05 TiB |

这还没有包括目标身份、其他聚合值、解释变量及临时内存。

无法把 Zeta 当作所有任务默认使用的通用算子。

---

## 5.2 本次最有价值的新发现：先做谓词相关的等价类压缩

在 DABstep 的公开物理数据上，一个事实记录是否适用于某条规则，在当前重构下仅依赖以下匹配属性：

```text
card_scheme
account_type
merchant_category_code
aci
is_credit
intracountry
capture_delay_bucket
monthly_volume_bucket
monthly_fraud_level_bucket
```

金额仍然进入最终计算，但在档位确定之后，不必逐笔参与上述适用性比较。

我使用上述字段形成签名：

\[
\sigma(x)=
\langle
a_1(x),\ldots,a_d(x)
\rangle.
\]

得到：

| 统计量 | 本次只读复算 |
|---|---:|
| 原始事实记录 | 138,236 |
| 商户自然月组合 | 60 |
| 不同匹配签名 | **1,173** |
| 规则数量 | 1,000 |
| 仅按 card_scheme 阻塞的逐交易候选比较 | 33,821,217 |
| 相同阻塞后的签名级候选比较 | **292,549** |
| 匹配成功的签名与规则组合 | 1,984 |
| 按原记录多重性恢复的匹配对 | 137,433 |

比较次数压缩：

\[
33821217/292549
\approx115.61.
\]

这不是实际墙钟加速比。签名计算、分组、重新关联与结果聚合仍需消耗时间。

但它说明了非常重要的一点：

> **对大量分析规则，首先应该消除语义等价的重复比较，然后再考虑在剩余候选上进行位掩码共享验证。**

### 形式化正确性条件

如果对所有候选谓词 \(p\in\mathcal P\) 均有：

\[
\sigma(x_1)=\sigma(x_2)
\Rightarrow
\forall y,\quad
p(x_1,y)=p(x_2,y),
\]

则：

\[
M_h(x_1)=M_h(x_2)
\]

对于由这些谓词组成的任意合取候选成立。

这允许缓存签名级匹配集合。

对于可分解的加总费用：

\[
f(x,y)=a_y+b_y\cdot amount_x,
\]

可以进一步使用：

\[
\sum_{x\in g}f(x,y)
=
n_g a_y+
b_y\sum_{x\in g}amount_x.
\]

但以下情况不能直接使用该代数化简：

- 每笔费用先独立舍入。
- 按交易的上下限截断。
- 非线性阶梯费用。
- 需要每笔身份的结果。
- 逐笔选择优先级。
- 参数变更导致原来的分档签名失效。

此时应重新关联到事实行，或者扩展签名与充分统计量。

---

## 5.3 推荐自适应共享验证执行器

建议将 M4 重新设计为以下结构。

| 执行路径 | 适用场景 | 数据结构 |
|---|---|---|
| PLI / Difference Sets | UCC、FD、重复冲突 | 字典编码、等价类、差异掩码 |
| Key Frequency Index | 等值连接、IND、Cardinality | 键频率哈希表 |
| Signature Grouping | 多行共享相同谓词特征 | 签名到记录集合 |
| Bitmap Intersection | 少量候选、稀疏谓词 | 位图与记录身份 |
| Sparse Histogram | 实际出现掩码非常少 | 稀疏计数映射 |
| Dense Zeta | 谓词数小，需要大量子集 | 稠密数组 |
| Sorted / Interval Index | 范围连接、ASOF | 有序索引 |
| Exact Replay | 非单调聚合、窗口、归约 | DuckDB SQL / 受控解释器 |

执行器应根据：

\[
d,\quad |J_0|,\quad G,\quad
\#\mathrm{candidate\ subsets},\quad
\#\mathrm{observed\ masks}
\]

估计成本。

建议的初始策略：

- 当候选子集很少时，优先位图交集。
- 当失败掩码稀疏时，优先稀疏直方图。
- 当目标组合密集、谓词维度较低、内存充足时，使用 Zeta。
- 遇到业务算子解释改变时，切换到独立语义分支。
- 所有最终入选结构均进行一次精确执行或等价验证。

### M4 进入主论文的必要门槛

至少满足以下条件之一：

1. 相对经过优化的 DuckDB 分组与位图基线，验证阶段获得显著加速。
2. 在相同时间预算内，可以验证显著更多候选并提升建图质量。
3. 在大规模真实湖上，原本不可完成的验证现在可以完成。

如果只比逐候选循环执行 SQL 快，论文说服力有限。

---

# 6. Q3-A｜RBA 与宽表隐式实体发现

## 6.1 RBA 是一个必须重新分类的问题

### 本次核验结果

当前 Burr 打包来源由 `B/burr_harness.py:85–90` 确定。

RBA 使用：

```text
U/real-world/rba/create.sql
```

公开 DDL 的主要范围为：

```text
U/real-world/rba/create.sql:37–267
```

通过只读检查发现：

- 7 张声明表。
- 没有 PK。
- 没有 FK。
- 没有 INSERT 数据。
- 没有 COPY 数据。
- 打包器使用的同目录没有 CSV 实例输入。

`B/converters.py:246–351` 的打包过程先输出 CSV 表头，再读取同目录 CSV 或 SQL 数据。

所以，在当前协议下，RBA 的实体表只能获得表头，无法获得实例证据。

对打包器的 DDL 解析逻辑做内存核验：

| 表 | 解析列数 |
|---|---:|
| bar | 6 |
| bc_to_sc | 15 |
| bcm | 24 |
| bpm | 43 |
| ind | 2 |
| scm | 32 |
| spm | 46 |
| 合计 | 168 |

还发现一个解析细节。

`create.sql:210` 存在带特殊字符的 `scm."unnamed:_32"` 字段。原始 DDL 列定义计数比打包解析器记录多一列。现有解析逻辑 `B/converters.py:30–188` 没有完整保留该特殊列。

这意味着未来必须分别记录：

- 原始 DDL 列。
- 打包后 CSV 表头列。
- 实际可引用列。
- 两者不一致的字段。

不能在建图时任意使用仅存在于其中一侧的字段。

外部独立手稿也明确将 SAP Enterprise 描述为仅含 schema 的七张宽表，和本次检查相符。[Lin & Sun，§III](https://www.linjm.cc/assets/papers/2026-10/ontology-manuscript.pdf)

---

## 6.2 为什么此前提出的 FD + Co-cardinality 方案无法直接攻克 RBA？

因为以下统计根本无法计算：

\[
NDV(K),
\]

\[
K\rightarrow B,
\]

\[
\operatorname{Inclusion}(K_1,K_2),
\]

\[
\operatorname{NullCooccurrence}(B_1,B_2),
\]

\[
P(Z=z\mid role).
\]

在零行关系上，经典逻辑中的许多约束都可以平凡成立。

这种平凡成立不具有发现意义。

另外，归因报告 `A:1392–1410` 的 58 表示 **58 个 class mappings**。它不等价于 58 个彼此不同的现实业务类。

33 表示带条件的映射对象。也不意味着存在 33 个独立的低基数判别列。

如果将“生成 58 个类、33 个条件”写入优化目标，就已经把目标结构的信息注入了构建器。

这是必须禁止的。

### 外部对照

Hamilton 的 Table 2 中：

| 方法 | Enterprise C | R | A |
|---|---:|---:|---:|
| Ontop | .00 | .00 | .51 |
| GPT-5 | .10 | .10 | .51 |
| Hamilton | .09 | .00 | .51 |

来源：[Hamilton，Table 2](https://www.vldb.org/pvldb/vol19/p5203-laskowski.pdf)。

这确实是一个困难场景。

但无法据此要求 WitnessGraph 自动恢复大量没有实例或原始规范支撑的条件常量。

**RBA 可以用于评估证据贫乏情况下的结构候选生成与保守建模。不能成为数据见证发现器正确性的主要证据。**

---

## 6.3 推荐通用算法：三种证据模式下的宽表分解

依照物理输入条件，分成三种模式。

| 模式 | 可用输入 | 主要算法 |
|---|---|---|
| Schema-only | DDL、字段名、声明类型 | 字段结构分词、重复属性束、跨表模式归纳 |
| Instance-supported | DDL 与有代表性的数据 | FD、近似 FD、NDV、缺失模式、角色验证 |
| Document-grounded | 包含原始规范或字段说明 | 属性归属、概念身份、适用范围与条件解释 |

三者使用共同的候选视图表示。

差异在于可使用的证据因子。

---

## 6.4 Schema-only 模式如何发现宽表实体？

### Step 1：字段名分解与结构模板发现

RBA 的 `bcm` 具有以下实际字段结构。

来源：`U/real-world/rba/create.sql:78–103`。

```text
hierarchy_id

enterprise_domain
enterprise_domain_seq_id
master_id_domain

business_domain
object_type
business_domain_seq_id
master_id_bd

business_area
object_type_2
barea_seq_id
master_id_barea

business_capability
object_type_3
master_id_bc
business_capability_description

bc_relevant_for_...
```

可以观察到重复出现的字段角色：

```text
名称
序列号
主标识
对象类型
说明
适用性标记
```

其他表存在相似字段束：

- `bc_to_sc`，`create.sql:53–69`。
- `bpm`，`create.sql:112–156`。
- `scm`，`create.sql:177–211`。
- `spm`，`create.sql:220–267`。

建议从规范化分词后的字段序列中发现：

\[
T=
\langle
name,\ identifier,\ type,\ sequence,\ description,\ flags
\rangle
\]

类型的重复结构。

具体采用：

1. snake_case、camelCase、数字后缀和缩写拆分。
2. 识别 ID、code、name、description、sequence 等字段角色。
3. 在同表内搜索相似字段束。
4. 在不同表之间搜索重复字段束。
5. 为缩写与长名称建立候选对应。
6. 利用相邻位置作为弱证据。
7. 生成候选实体及其可能的共享业务概念。

位置不能单独决定字段归属。宽表的字段顺序可能被导出程序改变。

### Step 2：实体候选必须具备独立身份解释

对于一个属性块 \(B\)，至少需要某种身份支撑：

- 独立标识字段。
- 原始规范声明的业务对象。
- 在多个物理表重复出现的身份结构。
- 作为其他关系的引用目标。
- 明确的角色与可复用属性集合。

对于宽表中的各行业布尔标志：

```text
bc_relevant_for_retail_industry
bc_relevant_for_cross_industry
...
```

应同时保留：

- 普通 Boolean 属性。
- 一个 Industry 值域上的适用关系。
- 条件化的多值关系。

只有重复模式和语义证据足够时，才倾向后两种解释。

没有行值时，未知的真值编码必须保留为未决参数。不能自动假定具体字符串 `True`、`X`、`1` 或 `Y`。

### Step 3：构建候选的层次路径

若多个属性块重复构成：

\[
B_1,B_2,\ldots,B_k,
\]

可以提出：

\[
Entity_1
\rightarrow Entity_2
\rightarrow\cdots
\rightarrow Entity_k
\]

的层次路径候选。

但需要区分：

- `part_of`。
- `belongs_to`。
- `is_a`。
- 同一个概念在不同层级的出现。
- 不同实体在同一宽表中的共同描述。

RBA 的 Business Area、Business Domain、Business Capability 等名称，本身不能证明这些对象之间属于继承关系。

27B 在这里最有价值的工作是做有限候选之间的语义判断。

### Step 4：对于不可辨识的条件，禁止生成虚构常量

如果判别值没有出现在：

- 原始数据。
- CHECK 约束。
- ENUM 声明。
- 原始文档。
- 合法的编码表。

则无法从 schema-only 数据构造被证据验证的具体条件表达式。

可以在 IR 中保留：

```text
guard.column = object_type
guard.operator = EQ
guard.literal = UNRESOLVED
```

但不能把不完整条件直接编译成正式映射。

这可能限制 RBA 的最高可达分数，却保护了论文的零泄漏可信度。

---

## 6.5 有实例数据时，应该怎样发现隐式实体？

### 近似 FD 而非仅使用精确 FD

定义键候选 \(K\) 对属性 \(a\) 的最少删除误差：

\[
\epsilon(K\rightarrow a)
=
\frac{
\sum_k
\left(
n_k-\max_v n_{k,v}
\right)
}{
\sum_k n_k
}.
\]

其中：

- \(n_k\) 是键值 \(k\) 的记录数。
- \(n_{k,v}\) 是记录同时具有键值 \(k\) 与属性值 \(v\) 的次数。

这一度量能够容忍同名、脏数据与历史记录变化。

但还要额外计算：

\[
s_{\mathrm{repeat}}(K)=
\frac{
\sum_k n_k\mathbf1[n_k\ge2]
}{
|R|
}.
\]

否则一个接近唯一的随机键可能对所有属性形成几乎平凡的 FD。

建议同时记录：

- 非空支持量。
- 重复组数量。
- FD 冲突组比例。
- 最少删除误差。
- 条件熵。
- 跨分区稳定性。
- 需要区分单值属性和多值属性。

---

### 本次物理核验：`library`

文件：

```text
Q/normalized/multiple_concepts_same_table/library/schema.sql:12–23
Q/normalized/multiple_concepts_same_table/library/book.csv
```

物理字段为：

```text
isbn
name
publication_year
copies_available
author
birth_year
nationality
address
```

本次只读统计：

| 指标 | 结果 |
|---|---:|
| Book 行数 | 500 |
| 不同 author 字符串 | 176 |
| 出现至少两次的 author 组 | 135 |

按作者姓名分组：

| 属性 | 发生冲突的作者组 | 恢复 FD 所需最少删除记录 |
|---|---:|---:|
| birth_year | 6 | 13 |
| nationality | 6 | 13 |
| address | 6 | 13 |
| publication_year | 133 | 309 |
| name | 135 | 322 |

因此：

\[
\epsilon(author\rightarrow birth\_year)
=
13/500=2.6\%.
\]

而：

\[
\epsilon(author\rightarrow publication\_year)
=
309/500=61.8\%.
\]

两者差异极为明显。

**严格 FD 条件会拒绝 Author 实体，而近似 FD 与属性束证据可以识别非常强的潜在作者结构。**

这还揭示了一个更深层次的风险。

`author` 有可能存在同名不同人。

候选方案应包含：

\[
K_1=(author),
\]

\[
K_2=(author,birth\_year),
\]

以及基于原始语义和数据证据支持的其他身份。

系统不能直接断言 176 个姓名就等于 176 个真实作者。

建议将：

- `Author` 实体存在性。
- `author` 作为当前映射身份。
- `author` 具有全局唯一身份的可信度。

分别建模。

---

## 6.6 防止普通属性被过度拆分

一个典型错误是：

```text
Customer
    ├── Gender Entity
    ├── City Entity
    ├── PostalCode Entity
    ├── Status Entity
    └── Balance Entity
```

所有低基数字段都可以形成某种稳定值域。

但稳定值域不必然意味着独立实体。

建议使用一个带拒绝选项的候选评分模型。

\[
\begin{aligned}
Score(K,B)=&
\alpha I_{\mathrm{independent\ identity}}\\
&+\beta G_{\mathrm{functional\ bundle}}\\
&+\gamma R_{\mathrm{reuse}}\\
&+\delta C_{\mathrm{semantic}}\\
&+\eta Q_{\mathrm{role}}\\
&-\lambda_1 P_{\mathrm{scalar}}\\
&-\lambda_2 P_{\mathrm{fragmentation}}\\
&-\lambda_3 P_{\mathrm{identity\ conflict}}.
\end{aligned}
\]

具体建议：

| 证据 | 支持实体化 | 支持保留属性 |
|---|---|---|
| 独立身份 | 多表共享 ID 或可解释标识 | 仅有单个测量值 |
| 属性束 | 多个可复用的稳定属性 | 没有独立描述属性 |
| 引用结构 | 其他表或角色引用 | 无引用 |
| 数据复用 | 多个外层记录共享同一描述 | 与外层行完全同粒度 |
| 语义 | 独立业务对象 | 度量、状态、自由文本 |
| 关系需求 | 有独立关系或生命周期 | 仅作为属性取值 |
| 反例 | 独立实体可解释大量重复 | 拆分导致大量碰撞 |

初始工程门槛可以设置为：

- 对有实例支撑的弱身份候选，优先要求至少两个独立证据来源。
- 近似 FD 的初始候选阈值可从 5% 开始，结合充分重复组和其他证据。
- 单一属性没有引用或业务身份支持时，默认保留为 ValueType。
- 具有明确 DDL 身份或外部引用时，允许仅拥有一个字段的独立实体。

这些数值是待校准的候选生成参数，不具备普适数学正确性。

尤其不能将 5% 拟合为只解决某个已观察场景的固定规则。

---

# 7. Q3-B｜物理分片折叠与超大 Schema 分治

## 7.1 `astronomy` 的本质比文件过多更加复杂

12/14 报告给出的规模：

- 1,538 个物理文件。
- 1,438 个可识别表。
- 42,387 个物理列。
- 22 个目标逻辑 dataset。
- 357 个目标逻辑字段。
- 1,310,617 个物理连接锚点。

来源：`A:900–916`。

本次对公开文件结构进行独立只读统计。

根目录：

```text
Lake/kramabench/astronomy/
```

其中具有：

- 1,438 个 CSV 文件。
- 37 个 HDR 文件。
- 37 个 SP3 文件。
- 其他物理类型文件。

最重要的重复文件族位于：

```text
STORM-AI/warmup/v2/
```

| 子目录 | CSV 文件数 | 字节级表头种类 |
|---|---:|---:|
| OMNI2 | 715 | 1 |
| Sat_Density | 715 | 1 |
| GOES | 2 | 1 |

初步看似可直接折叠。

但是，对每个目录排序后前两个文件的非表头记录进行集合交集计算，得到：

| 文件族 | 第一文件行数 | 第二文件行数 | 完全相同的数据行 |
|---|---:|---:|---:|
| OMNI2 | 1,441 | 1,441 | **1,369** |
| Sat_Density | 433 | 433 | 1 |
| GOES | 86,401 | 86,401 | **82,081** |

例如：

```text
OMNI2/omni2-wu001-20131129_to_20140128.csv
OMNI2/omni2-wu002-20131202_to_20140131.csv
```

前两个 OMNI2 文件约 95% 的数据行完全相同。

这说明很多文件可能表示相互重叠的观测窗口。

**同构 schema 并不意味着互斥的水平分区。**

---

## 7.2 必须区分三个独立对象

```text
Physical File Family
        │
        ▼
Logical Source View
        │
        ▼
Canonical Event View
```

### Physical File Family

文件属于同一个可共享读取与解释模式的集合。

### Logical Source View

保留所有原始记录出现位置。

\[
V_{\mathrm{raw}}=
\biguplus_{f\in F}
R_f\times
\{source\_file=f\}.
\]

这是保持物理读取信息的 bag union。

推荐保留：

```text
_source_file
_source_row
_partition_tokens
_observation_window
_reader_variant
```

### Canonical Event View

当且仅当存在合理的事件身份和重复处理证据时，才能生成：

\[
V_{\mathrm{event}}
=
\operatorname{ResolveDuplicates}
(V_{\mathrm{raw}},K_{\mathrm{event}},policy).
\]

例如：

- 重复的同一观测时点。
- 多个窗口中的同一传感器读数。
- 同一个事件的版本更新。
- 相同记录在不同业务批次重复出现。

不能因为行内容相同就盲目 `DISTINCT`。

两条不同业务事件也可能具有完全相同的字段值。

---

## 7.3 推荐 Partition-Family Folding 算法

### Stage 1：建立文件签名

每个文件得到：

\[
sig(f)=
\langle
format,\ reader,\ pathTemplate,\ header,\ type,\ shape,\ partition
\rangle.
\]

至少包括：

- 文件扩展名与实际格式。
- 分隔符、编码、表头偏移。
- 标准化字段名序列。
- 类型向量。
- Sheet 与数据块信息。
- 文件路径结构。
- 可能的日期、设备、地区、编号及版本标识。
- 单位与时间分辨率。

### Stage 2：候选阻塞

先按：

```text
格式
读取器
兼容表头
相近目录模板
```

进行阻塞。

避免全文件两两比较。

### Stage 3：兼容关系验证

两个文件可进入同一逻辑读取族，需要满足：

1. 存在无歧义的字段映射。
2. 具有共同的可执行读取参数，或明确的读取变体。
3. 类型存在可接受的统一形式。
4. 单位兼容或具有已知转换。
5. 行语义和字段角色没有明显冲突。

仅仅表头相同的不同业务对象，应允许保留为相同 schema template 下的不同逻辑 dataset。

### Stage 4：路径变量提取

从文件名中的重复变化部分归纳候选分区键。

例如：

```text
prefix-{instrument}-{date_from}_to_{date_to}.csv
```

可以发现：

```text
instrument
date_from
date_to
```

但这些字段必须带有来源标记。

需要额外验证：

- 日期范围是否与记录时间一致。
- 分区键是否已经存在于物理表字段中。
- 文件编号和真实业务身份是否相关。
- 同一日期是否存在多个不同仪器。
- 文件对应互斥分区还是滑动窗口。

### Stage 5：区分关系类型

| 类型 | 典型证据 | 默认处理 |
|---|---|---|
| Disjoint partition | 业务键互斥，范围基本不重叠 | 保留来源的 UNION ALL |
| Overlapping window | 时间范围与事件身份重叠 | 物理保留，事件层另建 |
| Repeated snapshot | 相同身份在不同版本中重复 | 建立有效时间或版本候选 |
| Replicated export | 大量完整记录完全相同 | 建立副本候选，保留来源 |
| Schema drift | 新增、缺失或改变列 | 分成兼容变体，记录转换 |
| Similar schema, different role | 相同字段但业务对象不同 | 共享模板，保留不同 dataset |

### Stage 6：以精确文件清单验证折叠结果

最终每个逻辑 dataset 都要支持：

\[
\operatorname{ResolvedFiles}
=
\operatorname{DeclaredManifest}.
\]

任何漏文件、多文件、重复读取或错误目录匹配均应阻止提交这一折叠候选。

---

## 7.4 OB 在多文件上的真实评分机制

这一点是本次核验中最值得尽早固化为测试的工程发现之一。

### 第一层，物理锚点

`S/core.py:180–219` 的 `build_model` 中：

- 优先使用 `raw.paths` 或 `raw.files`。
- 对列表中的路径分别 resolve。
- 合并所有成功命中的文件集合。
- 列表没有形成有效集合，才进一步尝试 `raw.path`、字符串 raw、路径或 glob 等。

字段会扩展到每个物理文件。

\[
Anchor=(physicalFile,sourceColumn).
\]

连接则扩展到两侧的所有文件对。

`S/core.py:261–282`。

因此，两个各含 715 个文件的逻辑表之间，仅一个逻辑关系就可能产生：

\[
715\times715=511225
\]

个物理关系实例。

这解释了 astronomy 连接评分规模异常大的原因。

### 第二层，Parse Check

`S/parsecheck.py:149–227` 要求：

- 预测 dataset 与目标 dataset 的物理文件集合准确一致。
- 可以真实加载。
- 行数完全相同。
- 对标准化后的列值多重集合进行哈希比较。
- 列恢复率至少 0.90。

具体表画像由 `S/parsecheck.py:41–91` 实现。

全表计算记录数，列哈希最多读取前 300,000 行，执行日期、数值等标准化。

因此：

- 拆成多个小 dataset 可能在字段和连接锚定上有一定效果。
- 但物理文件集合不一致会导致对应 Parse 项无法匹配。
- 仅验证列哈希并不能保证行内字段对应关系正确。

WitnessGraph 自己还应执行行级一致性检查。

### 第三层，真实文件读取

`S/parsecheck.py:282–333` 在预测副本上进行 raw 规范化。

其行为包括：

- `raw.glob` 转为 `raw.path`。
- 仅给出 `raw.paths` 或 `raw.files` 时，取第一个路径作为 `raw.path`。
- 在适当情况下额外保留 `raw.files`。
- 自动推断部分 `source_kind`。

然而，普通 CSV 的实际读取逻辑 `V:293–344` 对路径集合的展开依赖：

- `raw.path` 是否包含 glob 通配符。
- `raw.path` 是否是目录。

普通 CSV 路径不会因为存在 `raw.files` 数组就自动读取该数组中的所有文件。

### 本次真实只读验证

使用官方 `load_raw` 和 `read_csv_any` 的公开函数定义，在 DuckDB 内存数据库中检查以下两个文件：

```text
Sat_Density/swarma-wu001-20140128_to_20140131.csv
Sat_Density/swarma-wu002-20140131_to_20140203.csv
```

| 输入形式 | 实际读取行数 |
|---|---:|
| `raw.path=第一个文件`，同时给出两个 `files/paths` | **433** |
| `raw.path=匹配两个文件的 glob` | **866** |
| 同时声明相同 `path` 与 `glob` | **866** |

这是真正的编译器陷阱。

### 推荐的编译规则

对于普通多文件 CSV：

```json
{
  "source_kind": "csv",
  "raw": {
    "table": "observation_raw",
    "path": "observations/series-*.csv"
  },
  "parse": {
    "header": true,
    "delimiter": ","
  }
}
```

上述结构仅为通用格式示例。

编译之前必须检查：

\[
Files_{\mathrm{manifest}}
=
Files_{\mathrm{LakeIndex}}
=
Files_{\mathrm{reader}}.
\]

尤其 `S/core.py:111–134` 使用的是 `fnmatch`，读取器 `V:323–331` 使用的是 `glob.glob`，两者对目录分隔符和通配符的处理存在差异。

不能只通过字符串形式校验 glob。

如果一个文件集合没有准确表达它的单个 glob，需要采用经过执行核验的多个来源、读取变体或显式组合方案，并记录潜在的目标格式表达损失。

不允许为了让文件集合得分正确而声明多文件，实际只加载一个文件。

---

## 7.5 NPD 与 Mondial 的分治

当前 NPD 的公开 schema 为：

```text
U/real-world/npd_factpages/schema_real_world__npd__original.sql
```

主要定义范围在 `:7–1208`，后续存在大量 ALTER TABLE 键和外键声明，见 `:1223–1580`。

本次只读核验：

| 项目 | 数量 |
|---|---:|
| Tables | 70 |
| Columns | 974 |
| Primary keys | 70 |
| Composite PK | 46 |
| Foreign keys | 96 |

主键宽度如下：

| PK 列数 | 表数 |
|---:|---:|
| 1 | 24 |
| 2 | 23 |
| 3 | 3 |
| 4 | 16 |
| 5 | 4 |

部分高频引用目标：

| 目标表 | FK 引用次数 |
|---|---:|
| company | 25 |
| wellbore_npdid_overview | 19 |
| licence | 15 |
| field | 13 |

`schema_real_world__npd__original.sql:1562–1570` 还表明同一目标可以承担不同引用角色。

Mondial 则包含 46 张表、182 列、69 个 FK、30 个复合 PK。

来源：`A:1355–1363`。

### 核心判断

NPD 的首要问题是已有结构知识没有被可靠交付。

70 张表均有主键，且存在 96 个声明 FK。完全可以在零模型调用时建立一个很强的物理骨架。

12/14 的失败机制：

- C 输入至少 99,073 tokens，预留 32,000 输出，超过 131,072 的上下文。
- O 使用超过 105 万 tokens，最终没有已验证 dataset。
- E 出现提交饥饿。

来源：`A:1516–1554`。

这些失败都不能直接解释为需要更强的语义推理模型。

---

## 7.6 对 Hamilton / Schuyler 的具体改进

Hamilton 使用 Schuyler 进行表聚类，在局部 cluster 中进行概念建模，然后结合整个 schema 进行属性和关系建模，以减少跨簇关系遗漏。

来源：[Hamilton §3](https://www.vldb.org/pvldb/vol19/p5203-laskowski.pdf)、[Schuyler](https://www.vldb.org/pvldb/vol19/p657-laskowski.pdf)。

该设计很合理，但其后续全局建模阶段对于小模型和极宽表仍然可能过载。

建议采用：

> **全局确定性结构索引 + 有界局部语义任务 + 显式跨区接口 + 全局约束拼接。**

### Step 1：建立物理超图

令：

\[
\mathcal G=(V,E).
\]

其中：

- 节点代表已折叠的逻辑来源、表或宽表属性块。
- 普通边代表 FK、IND、语义相似和实体复用候选。
- 超边代表复合 FK、桥表、共享业务身份及多元关系。

为每个节点估计实际 prompt token 成本：

\[
c(v)=\operatorname{tokens}(profile(v)).
\]

为边估计跨区代价：

\[
w(e)=
w_{\mathrm{declared}}
+w_{\mathrm{verified}}
+w_{\mathrm{role}}
+w_{\mathrm{semantic}}.
\]

### Step 2：预算约束分区

目标：

\[
\min \sum_e w(e)\mathbf1[e\text{ 被切分}]
\]

满足：

\[
\sum_{v\in B_i}c(v)
+c(\operatorname{boundary}(B_i))
+c_{\mathrm{task}}
\le B_{\mathrm{prompt}}.
\]

建议实际工作区：

- 常规调用 4K–10K 输入。
- 大型局部判断 12K–20K 输入。
- 包含系统提示、证据、schema 和输出预留的硬上限 30K tokens。
- 永不将 131K 当作默认可用工作量。

可先使用已有社区发现算法生成初始簇，再按预算切割和调整。

### Step 3：共享 hub 的接口复制

例如大量表引用 `company` 时，不能简单把所有表聚到同一 cluster。

应将 hub 的紧凑接口复制到多个簇：

```text
EntityID
候选身份键
可用角色
属性摘要
已经确认的关系
可接受的身份别名
```

完整属性和定义仍由单一 owner 管理。

### Step 4：跨簇协议

每一个被切分的 FK 和桥表候选必须出现在独立的边界任务清单中。

每一条边具有：

```text
edge_id
owner
source_interface_id
target_interface_id
role
key_alignment
verification_status
```

建立不可违反的检查：

\[
E_{\mathrm{declared}}
\subseteq
E_{\mathrm{internal}}
\cup
E_{\mathrm{boundary}}.
\]

任何声明关系都不能由于聚类而消失。

### Step 5：全局拼接

确定性执行：

- 相同来源标识合并。
- Same-concept mapping 聚合。
- URI 或实体身份冲突检测。
- 角色重复检测。
- 复合 FK 完整性。
- 关系闭包与断链检查。
- 继承环路检测。
- 高风险候选的全局再验证。

只有真正存在歧义的局部冲突才交给 L2。

### Step 6：支持超宽单表

如果单张表的 profile 已超过预算，则沿：

- 共享身份。
- 字段命名结构。
- 属性束。
- FD。
- 缺失模式。
- 外部角色。

分割成列块。

每个列块共享主键和必要的跨块上下文。

这比仅以表为节点的分治更加适合 RBA 和宽表 BI 数据。

---

# 8. Q4｜关系拓扑的精确决策规则

## 8.1 桥表折叠与实体化

### 先承认一个理论边界

仅依据关系 schema，无法普遍唯一确定一张关联表在业务本体中应该成为一个关系还是一个独立实体。

同一个 schema：

```text
Membership(user_id, group_id, registered_at)
```

可以表示：

- 用户属于某个组。
- 一次有独立时间和状态的 Membership 事件。
- 具有生效区间的资格。
- 用于查询的物理中间表。

因此，可以给出确定的结构可行性规则和风险决策规则，但不存在对所有业务场景都正确的纯结构语义分类器。

### 统一内部对象：Association View

建议在 IR 中首先表示：

\[
A=
\langle
R,\ G,\ \{role_i\},\ Payload,\ Inbound,\ Guard
\rangle.
\]

即使最终选择折叠，也永久保留原始 association view。

这个设计让 OB 与 Burr 使用相同结构来源。

---

### 桥表结构候选

设物理关系 \(R\) 有：

- 最小键 \(K\)。
- FK 属性集合 \(F_1,\ldots,F_m\)。
- 非 FK 属性集合 \(P\)。

定义：

\[
F=\bigcup_{i=1}^{m}F_i.
\]

二元折叠的强支持条件包括：

1. 存在两个不同业务角色。
2. 每个角色可独立确定其目标身份。
3. 角色键组合能够唯一标识关联。
4. 没有必须保留的独立生命周期。
5. 没有依赖该关联身份的外部引用。
6. 关联可以被无损投影为端点关系，或明确声明允许的语义损失。

其中：

\[
K=F
\]

是很强的结构证据。

也允许存在单独的 surrogate key，只要端点组合已被声明或验证为唯一。

### 决策矩阵

| 结构证据 | 推荐倾向 |
|---|---|
| 两个 FK 覆盖全部复合 PK，无 payload | 强折叠 |
| 两个 FK + 无业务含义的技术行号 | 验证端点组合唯一后倾向折叠 |
| 两个 FK + 单一附属日期 | 保留两个竞争解释 |
| 两个 FK + 状态、权限、有效期等完整属性束 | 倾向实体化 |
| 具有独立入站 FK 引用 | 强实体化 |
| 相同端点可重复发生 | 保留事件或关联身份 |
| 三元及以上关联 | 默认多元关系或实体化 |
| FK 端点属于不同角色但引用同一表 | 显式保留角色名称及方向 |
| 有孤立 FK、NULL 或不完整引用 | 不自动否决关联，检查可选性 |

### `employee_skill`

公开 schema：

```text
Q/nm_tables/general/employee_skill/schema.sql:18–36
```

应该产生一个关联候选，并在倾向折叠时编译为：

- Burr 的一个 object property。
- 内部拥有两个完整的连接等式。
- OB 的原始 dataset 及两条物理关系。
- OB 的业务本体层可以额外表达员工与技能之间的语义关系。

不应同时无条件发布：

- EmployeeSkill 类。
- EmployeeSkill → Employee。
- EmployeeSkill → Skill。
- Employee → Skill。

`A:1135–1165` 已经展示了这种全面输出导致 Relation Precision 降至 1/3 的情况。

### `group_1`

公开 schema：

```text
Q/nm_tables/additional_attributes/group_1/schema.sql:19–35
```

非键 payload 包含：

```text
registration_date
expiration_duration
access_rights
```

该属性束具有明显业务生命周期含义。

应倾向于生成独立关联实体，并保留其两个端点关系。

### `extra_attribute`

公开 schema：

```text
Q/one_to_n/binary_n1_with_extra_table/extra_attribute/schema.sql:23–34
```

`A:1322–1337` 表明只要出现 payload 就实体化会失败。

该例需要组合两跳物理连接。

因此不能采用：

```text
有 payload → 一律 reify
```

应使用对 payload 语义独立性的判断。

### 三元关系

```text
Q/nm_tables/ternary_relation/textbook_course_instructor/schema.sql:28–53
```

对于：

\[
R(A,B,C),
\]

进行二元投影后再重构：

\[
\pi_{AB}R
\bowtie
\pi_{BC}R
\bowtie
\pi_{AC}R
\]

可能产生原关系中不存在的三元组合。

除非存在可验证的无损分解依赖，否则禁止把真正的三元关系任意改成三个二元关系。

这可以作为一个明确的结构安全性质。

---

## 8.2 纵向继承、横向分表和单表继承

必须分清三种关系。

### 类型 A：纵向 PK-to-PK

公开案例：

```text
Q/hierarchy/normalized/reviewer_1/schema.sql:12–41
```

对于子表 \(C\)、父表 \(P\)：

\[
C.K_C\subseteq P.K_P,
\]

\[
Unique(C.K_C),
\]

\[
Unique(P.K_P).
\]

这些证据支持共享身份。

但仍然存在竞争解释：

1. 子类型继承。
2. 纵向属性扩展表。
3. 1:1 业务关联。
4. 经过筛选的实体子集。

`PK-to-PK` 只是候选，不直接确定 `is_a`。

额外需要：

- 同一身份域。
- 语义上的可替代性。
- 子表具有角色或特化属性。
- 共享身份不会造成属性冲突。
- 文档或结构支持成员资格解释。

若最终选择继承：

\[
Identity(C)=Identity(P),
\]

\[
Membership_C=
P\bowtie C.
\]

Burr 中应使用共享身份模板和子表加入条件。

OB 中：

- 保留物理 PK 关系。
- 建立实体 `extends`。
- 让两个类型共享同一个身份语义。

`A:1242–1250` 已证明仅声明 `subClassOf` 且使用各自独立映射身份可能导致严重丢分。

---

### 类型 B：水平分表

公开案例：

```text
Q/normalized/same_concept_multiple_tables/library/schema.sql:11–26
```

两张表具有同构结构时，候选解释包括：

- 同一概念的水平分区。
- 不同时间快照。
- 两个共享 schema 的业务角色。
- 两个同名但独立的实体命名空间。

需要验证：

- 字段角色对应。
- 业务键类型一致。
- 身份重叠时属性是否相容。
- 数据来源是否具有共有实体域。
- 版本信息与业务范围。

如果确定为同一概念：

\[
Concept(Book)=
Mapping(R_1)\cup Mapping(R_2).
\]

Burr 中可以出现多个不同 `name` 的 ClassMap，映射到相同业务 `class`。

不应强迫只有一个 ClassMap，也不应自动生成两类不同的 Book。

---

### 类型 C：单表判别式继承

\[
C_i=\sigma_{Z=z_i}(R).
\]

需要确保：

- 判别列和条件常量可定位。
- 适用范围可执行。
- 子类身份共享父类身份。
- 互斥与完整覆盖有独立证据支持。

存在不同角色不必然意味着继承。

例如同一个人可以同时是 Reviewer 和 Author。

若数据只支持角色成员资格，应允许非互斥角色视图。

---

## 8.3 Same-row relation 与 Self-join 必须彻底分开

建议在 IR 中加入关系的来源绑定形式，而不要让编译器根据表名猜。

| 类型 | 形式语义 |
|---|---|
| `SAME_ROW` | 两个端点身份均可从同一记录出现位置得到 |
| `SELF_REFERENCE` | 两个端点需要同一物理关系的不同记录绑定 |
| `DIRECT_JOIN` | 不同关系的连接 |
| `VIA_ASSOCIATION` | 经一个或多个物理关联原子得到 |
| `GUARDED_CONSTANT` | 某个条件成立时指向受支持的常量对象 |

### `library`

对于：

\[
BookID=book.isbn,
\]

\[
AuthorID=book.author,
\]

关系可以从同一行投影：

\[
\pi_{isbn,author}(book).
\]

不需要连接。

以下两种表达均应由 L0 阻止：

```text
book.author = author.author
book.author = book.author
```

第一种引用不存在的物理表。

第二种没有提供必要的连接语义。

### `marriage` 与 `boss_employee`

公开 schema：

```text
Q/one_to_one/binary_one_to_one_single_relation/marriage/schema.sql:11–21
Q/one_to_n/binary_reflexive_n1/boss_employee/schema.sql:11–20
```

两者都声明了自外键。

单看 DDL 并不能直接分辨需要哪一种映射形状。

本次直接读取：

```text
Q/one_to_one/binary_one_to_one_single_relation/marriage/person_marriage.csv
Q/one_to_n/binary_reflexive_n1/boss_employee/employee.csv
```

得到：

| 指标 | Marriage | Boss |
|---|---:|---:|
| 总行数 | 500 | 500 |
| 引用字段空值 | 0 | 1 |
| 不同非空目标 ID | 500 | 254 |
| 最大被引用次数 | 1 | 9 |
| 互反引用记录数 | 500 | 0 |
| 自身引用 | 0 | 0 |

这些是很强的角色结构证据。

建议同时生成：

1. 同一行中两个可直接构造的角色身份。
2. 显式解析到目标记录的自连接。

选择时：

- 如果右侧对象只需要当前行即可构造身份，则保留 `SAME_ROW` 的候选。
- 如果需要目标表记录中的其他字段，或目标身份来自另一条记录上的 ClassMap，则使用 `SELF_REFERENCE`。
- 引用互反性、单值性、层级方向及业务语义参与排序。

这不能从数学上保证所有情况下恰好命中某个目标本体选择的规范表达。

可以保证的性质是：

\[
\forall ref,\quad
ref.table\in PhysicalSourceRegistry,
\]

并且：

\[
\forall join,\quad
join\text{ 具有明确且可解释的绑定作用}.
\]

### 禁止虚构 alias

SQL 执行器内部可以生成：

```sql
FROM employee AS e
JOIN employee AS b
  ON e.boss_id = b.id
```

但是 Burr 的物理 join 表达必须降回合法物理来源字段，例如：

```text
employee.boss_id = employee.id
```

`boss` 与 `subordinate` 是业务角色，不能作为不存在的物理表名称输出。

---

## 8.4 OB 的基数风险决策

根据 `S/core.py:573–635`：

\[
w_c=
\begin{cases}
1,& exact,\\
0.75,& too\ loose,\\
0,& too\ tight\ \mathrm{or}\ missing.
\end{cases}
\]

对于目标非标准等值连接，若 `join_type` 不匹配：

\[
w_t=0.5.
\]

否则：

\[
w_t=1.
\]

实际 Semantic Join F1：

\[
F1_{\mathrm{sem}}
=
\frac{
2\sum_{e\in TP}w_c(e)w_t(e)
}{
|P|+|G|
}.
\]

### 单侧风险阈值

假设另一侧基数已知。

令：

\[
p=P(\text{该侧应为 Unique}\mid E).
\]

预测 Unique 的期望得分：

\[
U(U)=p.
\]

预测 Many 的期望得分：

\[
U(N)=0.75p+(1-p)=1-0.25p.
\]

因此预测 Unique 应满足：

\[
p>1-0.25p,
\]

即：

\[
\boxed{p>0.8}.
\]

这是由当前评分函数推导出的阈值。

但它建立在概率已经经过校准且另一侧确定的前提下。

若两侧均不确定，需要直接比较四种联合状态：

\[
\hat c^*
=
\arg\max_{c\in\{UU,UN,NU,NN\}}
\sum_{g}P(g\mid E)w(c,g).
\]

不能在缺乏独立性时简单地将两侧概率相乘。

### 绝对不能做的事情

- 将 27B 的口头 confidence 直接解释为校准概率。
- 根据 OB 评分偏好声明与真实数据明显矛盾的基数。
- 对所有关系无条件输出 `many_to_many`。
- 利用默认 `many_to_one` 规避明确的基数判断。

### Join F1 的选择是全局问题

假设待选预测边数量为 \(k\)。

针对候选边 \(e\)，其边际期望贡献为：

\[
u_e(k)=
\mathbb E
\left[
\frac{
2\mathbf1[e\in G]w_e
}{
k+|G|
}
\right].
\]

固定 \(k\) 时，在没有其他耦合约束的情况下，可以选择贡献最高的 \(k\) 条边。

若存在互斥结构、桥表、角色和共同来源展开，则应联合选择。

这意味着加入一条低概率边的代价会影响整个关系集合。

对于折叠文件族，选择变量最好对应逻辑关系，评分贡献按展开后的物理边数计算。

同时报告逻辑级关系质量，以防一个超大文件族完全主导误差分析。

---

## 8.5 如何防止 `101248502` 的 77 条假边？

已有归因 `A:810–837` 表明，O 输出 79 条预测，仅命中两条。

物理文件包括：

```text
Lake/bi-bench/101248502/wn_bothhouses_c.csv
Lake/bi-bench/101248502/Years.csv
Lake/bi-bench/101248502/hapiscore_whr.csv
Lake/bi-bench/101248502/Coutnries.csv
```

原始宽表具有大量数值年份表头。

建议加入一个通用的 **派生字段来源约束**。

区分：

- 数据值字段。
- 表头中编码的维度。
- UNPIVOT 产生的共享维度。
- 技术临时列。
- 业务聚合字段。
- 物理 identity 字段。

对于来自同一宽表的年度表头：

\[
1945,\ 1946,\ldots
\]

其正确结构候选通常接近：

\[
(year,value)=\operatorname{Unpivot}(\text{annual columns}).
\]

应形成一个可复用的 `year` 角色，而不能让每个生成的技术列各自与年份维表建立关系。

进一步建立以下限制：

- 同一派生来源上的竞争列默认属于同一角色候选组。
- 技术字段不得自动成为实体键。
- 同粒度事实表直接相连需要独立证据。
- 如果已有共享维表，应比较事实到维表与事实互联的解释。
- 跨事实表连接必须验证多对多扩张风险。

这类错误需要修复 M1/M2 的字段来源建模和全局关系选择。

单独改进 M3 的最小谓词合成无法解决。

---

# 9. Q5-A｜真正跨基准的 Executable Semantic Contracts

## 9.1 首先禁止三个新的设计陷阱

### 陷阱一，定义大量 DABstep 名称专属算子

如果 DSL 中出现类似：

```text
MATCH_DABSTEP_FEES
COMPUTE_MERCHANT_FRAUD_LEVEL
APPLY_ACI_CHANGE
```

这会直接暴露研究框架的 benchmark specialization。

应采用小型组合式关系算子及类型系统。

### 陷阱二，让约束、关系和指标各自保存一份公式

例如：

```text
Constraint A     → NULL means wildcard
Relation B       → field = value
Metric C         → field IS NULL OR field = value
```

这种设计天然允许矛盾发生。

### 陷阱三，通过隐藏专家知识填补 underdetermined semantics

原始手册并未必规定每个所有可能的边界、空数组含义与归约策略。

不能因为已经知道某套计算可以复现开放题答案，就将其升级为数据自动发现的规范。

---

## 9.2 推荐最小操作符集合

### 第一层，关系操作

```text
SCAN
PROJECT
FILTER
UNION_ALL
UNPIVOT
UNNEST
JOIN
SEMI_JOIN
ANTI_JOIN
GROUP_BY
WINDOW
```

### 第二层，类型化表达式

```text
EQ / NE / LT / LE / GT / GE
IS_NULL
IS_EMPTY
AND / OR / NOT
MEMBER_OF
RANGE_CONTAINS
DATE_PART
PERIOD_OF
ARITHMETIC
CASE
CAST
```

### 第三层，聚合

```text
COUNT
COUNT_DISTINCT
SUM
MIN
MAX
AVG
RATIO
ARG_MIN
ARG_MAX
```

### 第四层，契约属性

```text
grain
unit
null_policy
empty_collection_policy
interval_boundary
time_scope
participation
multiplicity
reduction
deduplication
rounding
parameter_policy
```

例如 `ANY_NULL` 可以由：

\[
isNull(rule.x)\lor Eq(rule.x,fact.x)
\]

构造。

`ANY_EMPTY_COLLECTION` 可以由：

\[
isEmpty(rule.A)\lor MemberOf(fact.a,rule.A)
\]

构造。

`NATURAL_MONTH` 可以作为：

\[
PeriodOf(t,\mathrm{MONTH},calendar)
\]

的参数化实例。

`ALL_MATCHES` 是匹配多重性的约束。

`SUM_OVER_MATCHES` 则是上层聚合操作。

**必须分别保留匹配语义和归约语义。**

---

## 9.3 如何在没有下游问题时自动触发契约发现？

### 通用结构触发表

| 物理或文档信号 | 提出的候选 | 主要验证 |
|---|---|---|
| 标量与标量具有相同编码域 | EQ 或编码转换 | 值域、角色、包含率 |
| 标量与数组元素类型兼容 | MEMBER_OF | 元素类型与匹配分布 |
| 规则字段中高比例 NULL | NULL 作为缺失或通配 | 文档、独立见证 |
| 集合列中高比例空集合 | 空集或 ANY_EMPTY | 文档、规则覆盖对照 |
| 文本符合数值区间语法 | RANGE_CONTAINS | 单位、边界、重叠 |
| 日期、年度及周期属性 | Calendar period | 日期构造、自然月一致性 |
| 文档出现 rate、ratio、percentage | RATIO | 分子分母单位与范围 |
| 条件表具有金额和比例字段 | 加性或乘性公式 | 量纲、原始公式 |
| 原始字段具有短编码与字典 | Value labels | 编码匹配、歧义检查 |
| 特殊缺失标记 | NA values | 跨列分布、原始文档 |
| 数值字段具有规范上下界 | Domain Constraint | SQL 执行与反例 |
| 多个适用规则可同时匹配 | Bag-preserving relation | 匹配身份与扇出 |
| 相同业务键下多个版本 | Temporal join / ASOF | 时间排序、有效期与唯一性 |

每一项都是通用触发条件。

触发意味着生成候选，不等于批准候选。

---

## 9.4 OB Attribute Semantics 与可执行 Constraints

### 单位发现

来源建议按优先顺序考虑：

1. 原始文档、表头和字段规范。
2. 明确的单位列。
3. 同一来源中的单位变换关系。
4. 量纲一致性。
5. 名称与统计分布。

单位表达式应支持：

\[
Unit=\langle dimension,unit,scale,currency\rangle.
\]

例如：

```text
distance  → length, km, 1000
revenue   → currency, EUR, 1
ratio     → dimensionless, %, 0.01
```

禁止通过数据分布单独确认货币、量纲或规模。

### 编码值发现

构建字典候选：

\[
Code\rightarrow Label.
\]

检查：

- 字典列是否唯一。
- 编码和文本标签是否稳定对应。
- 是否有跨语言或多个有效版本。
- 是否存在同一编码对应多个领域含义。
- 字典覆盖率与缺失项。

`A:1641–1666` 表明 DABstep 的 MCC 参考字典缺失部分实际规则使用的编码。

因此字典不完整不能作为无效业务编码的充分证据。

### NA sentinel 发现

候选来源：

- 文档明确声明。
- 物理导出规范。
- 多个文件中的重复缺失标识。
- 与已知 NULL 记录的结构对应。
- 与数值业务域明显冲突的特殊编码。

对于 `0`、`-1`、`999` 等值必须保守。

即使极端，也可能是真实业务值。

### 可执行 `requires`

推荐通过通用规则模板产生候选：

- 值域集合。
- 明确的数值上下界。
- 比率有效域。
- 时间有效范围。
- 字符串结构。
- 规范编码格式。

例如：

```sql
value BETWEEN 0 AND 1
```

```sql
value IN ('A', 'B', 'C')
```

```sql
value >= 0
```

但不能仅仅因为观察到所有数值非负，就断言该业务量永远非负。

历史数据中的退款金额可能恰好全部为正，也可能以相反符号存储。

区分：

```text
ObservedRange
DeclaredDomain
InferredConstraint
VerifiedConstraint
```

非常必要。

---

## 9.5 DABstep 的哪些语义可以直接从原始规范确定？

原始规范位置：

```text
L/manual.md:78–97
L/manual.md:225
L/payments-readme.md:6–26
```

| 语义 | 原始证据 | 推荐状态 |
|---|---|---|
| 规则 ID | 手册第 78 行 | DECLARED |
| 规则业务类别 | 第 79–86 行 | DECLARED |
| capture delay 档位 | 第 81 行 | DECLARED，边界逐项核对 |
| 月度金额 | 第 83 行 | DECLARED |
| 金额费率除以 10000 | 第 88、92 行 | DECLARED |
| 交易国内与跨国判断 | 第 89 行 | DECLARED |
| 自然月 | 第 93 行 | DECLARED |
| NULL 通配 | 第 95 行 | DECLARED |
| 欺诈金额占总金额比例 | 第 225 行 | DECLARED，需结合第 82 行解释 |
| `[]` 等同通配 | 没有同等明确的原始条款 | SUPPORTED 或 UNDERDETERMINED |
| 多规则全部 SUM | 手册未明确给出一般性归约规定 | UNDERDETERMINED |
| 0 匹配费用处理 | 需要具体业务定义 | UNDERDETERMINED |
| 所有共享区间断点的包含侧 | 个别未明确 | UNDERDETERMINED |

还应注意手册第 82 行对比率的自然语言表达与第 225 行存在方向表述上的潜在歧义。

建议保存两个来源，并通过明确的定义句、量纲、数据范围和一般业务语义解决候选冲突。不能抹除来源之间的差异。

---

## 9.6 比率与自然月契约必须保留输入范围

对于一般的金额率：

\[
Rate(G)=
\frac{
\sum_{r\in G}Amount(r)\mathbf1[Condition(r)]
}{
\sum_{r\in G}Amount(r)
}.
\]

其中 \(G\) 包含：

- 实体粒度。
- 时间周期。
- 有效交易范围。
- 币种。
- 版本与过滤策略。

分母为零时必须显式声明：

```text
NULL
UNDEFINED
ZERO
ERROR
```

中的适用策略。

禁止一律使用 `COALESCE(...,0)`。

### 最容易出现的执行错误

设问题最终需要某一天的金额，但规则选择依赖完整自然月。

正确结构为：

\[
M=GroupBy_{merchant,month}(Payments),
\]

\[
P_d=Filter_{day=d}(Payments),
\]

\[
J=P_d\bowtie M.
\]

错误结构为：

\[
M'=GroupBy_{merchant,month}
(Filter_{day=d}(Payments)).
\]

两者在 SQL 中都可能合法执行，也都能返回非常真实的数值。

因此，`MetricContract` 必须记录：

```text
population_scope
grouping_grain
time_period
filter_scope
parameter_binding_stage
```

`filter_scope` 需要明确某个筛选作用于：

- 生成基础指标之前。
- 一次匹配之前。
- 产生最终结果之前。

这是跨业务分析领域的普适问题。

---

## 9.7 内部一致性如何做到真正可靠？

### 唯一规范来源原则

每一项正式可执行的语义在 IR 中只有一个权威定义。

例如：

```text
Predicate p17
    op = OR
    args = [
        IS_NULL(rule.attribute),
        EQ(rule.attribute, fact.attribute)
    ]
```

所有后续对象引用该 `p17`：

```text
RelationContract → p17
MetricContract   → RelationContract
Constraint       → p17
Documentation    → Render(p17)
SQL              → Compile(p17)
```

禁止让多个模块独立维护相同公式的文本副本。

### 一致性检查分层

| 层级 | 检查内容 |
|---|---|
| 类型 | 数据类型、标量与集合、时间、数值 |
| 单位 | 加减量纲一致，费率缩放明确 |
| 身份 | 业务身份、行粒度及连接方向 |
| 关系 | 匹配条件、扇出、参与性 |
| 指标 | 分子分母粒度、去重、窗口范围 |
| 文档 | 正式描述由 AST 生成 |
| 执行 | SQL 和参考解释器在验证输入上一致 |
| 版本 | 依赖对象 hash 和版本完整 |

### 可以做到什么程度的“永不矛盾”？

可以保证：

1. 所有正式表达由同一个类型化定义生成。
2. 同一语义槽位不会同时保留两个互斥的已批准解释。
3. 依赖对象变化后，相关派生结果必须失效。
4. 受支持的有限 DSL 内，可以使用类型检查、逻辑检查和反例验证排除明确冲突。

但是，对于任意自然语言描述和任意 Python 程序，不存在普遍可行的自动等价性保证。

因此建议：

- 原始 NL 证据永远保留为引用。
- 正式业务描述由结构化定义生成。
- 27B 的解释文字不作为独立的规范执行依据。
- 普通用户说明与正式计算定义分离。

`A:1686–1799` 中 E 的 NULL 通配约束与严格等值关系、金额率与计数率冲突，都可以借助以上机制显著减少。

---

## 9.8 如何处理真正的 Underdetermined Semantics？

定义候选归约函数：

\[
\mathcal R=
\{\mathrm{SUM},\mathrm{AVG},
\mathrm{MAX},\mathrm{FIRST},\mathrm{PRIORITY}\}.
\]

若多个候选：

- 均通过类型检查。
- 均符合当前已知业务规范。
- 在数据上可执行。
- 能够产生不同输出。
- 缺少独立依据决定哪个正确。

则该归约槽位应为：

```text
UNDERDETERMINED
```

并保留：

```text
allowed_reducers
evidence_for_each
counterexamples
default_policy
override_policy
sensitivity
```

此时可以有三种正式实验模式：

| 模式 | 行为 |
|---|---|
| Strict | 缺少必要依据时拒绝确定该语义 |
| Automatic | 采用预先规定、跨数据集通用的排序先验，并标记假设 |
| Expert-augmented | 显式加入额外业务规范或人工确认 |

论文必须分别报告。

不能根据公开题哪一种答案更多地正确，再把对应归约函数称为自动归纳结果。

### 关于 57/57 的公平解释

12/14 使用事后重构在 57 个交易关联问题上复现全部结果。不同规则消融下：

| 变更 | 仍一致 |
|---|---:|
| 原始完整重构 | 57/57 |
| 欺诈率改为计数比 | 37/57 |
| 去掉月度条件 | 13/57 |
| 去掉 ACI | 2/57 |
| 数组必须非空且包含 | 1/57 |
| 仅按 E 原始关系字面条件 | 1/57 |
| 多匹配先平均再求总额 | Total fee 0/23 |

来源：`A:1896–1934`。

这组证据证明了正确语义具有很大的潜在收益。

它还没有证明一个零问题构建器能够自主确定全部语义。

两者必须在论文中严格区分。

---

# 10. Q5-B｜Dependency-Closed Retrieval 与公平协议

## 10.1 首先校正 24 KB 和 164/164 的含义

`A:2063–2104` 明确说明，原始 800 条运行记录没有保留逐次：

- SQL。
- Python 代码。
- 检索关键词。
- 完整工具返回体。

24,615 字符是事后的确定性 catalog probe 中位数：

```text
question → browse(kind=all,6) → resolve(first 5)
```

E 的 200 条 probe 中有 63 条触发预览截断。

它不能作为原始 200 次求解中实际 resolve 返回量的统计中位数。

同时：

- 1275 和 1280 在事后统一检索探测中返回相同内容。
- 两次实际求解结果不同。
- 不能据此证明两次原始 ReAct 轨迹读取了完全相同的内容。

这是一个合理的执行不稳定假设，需要新实验验证。

### 关于 164/164

根据 `A:2314–2344`：

- 三图共同错误 96 题。
- 其中 63 题三图都触顶。
- 25 题三图都正常结束且没有工具错误。
- Total fees、traffic steering 和 ACI counterfactual 共 41 题。
- 四臂共 164 次运行全部触顶、全部错误。

因此，降低执行复杂性确实重要。

但是，不能预先承诺依赖闭合检索可以消灭所有失败。

至少有三种失败需要分开：

1. 检索所需语义不完整。
2. 语义完整但求解器没有正确执行。
3. 基础语义本身不正确或未确定。

---

## 10.2 严格复核现有公平接口

### CatalogLayer

`B/dabstep_harness.py:125–161`。

| 行为 | 官方包装器实际约束 |
|---|---|
| Browse 默认 kind | `term` |
| Browse limit | 1–6 |
| Browse 返回字段 | `id`、`name`、`kind` |
| Resolve mentions | 最多前 5 个 |
| Resolve context | 原样传入字符串 |
| Serialize | `json.dumps(...,ensure_ascii=False,default=str)` |
| 超过 26,000 字符 | 返回截断状态与前 25,500 字符预览 |
| `.store` 存在 | 可能触发父 term 重映射 |

因此：

- browse 中塞入大段 detail 不会被传给 solver。
- 不应该把业务程序塞入 `name`。
- `WitnessGraphLayer` 若暴露 `.store`，必须与现有父项重映射逻辑兼容，否则应使用其他内部字段名。
- resolve 的预算必须对最终 JSON 序列化结果计算。

### Solver

`D:222–265,295–306,322–388`。

- `rigor_py` 与 `evo_py` 使用相同的 Python + SQL + read_file + browse + resolve 工具组。
- 默认 `max_turns=10`。
- 每次模型调用最多 2,048 completion tokens。
- `temperature=0`。
- 每轮允许多个 tool calls。
- 用尽工具轮次后还存在一次无工具强制最终回答。
- 正常轨迹记录中的工具输出仅展示前 1,500 字符。
- 模型实际接收完整的工具 observation。

`B/dabstep_harness.py:394–444` 还执行：

- 每线程独立 DuckDB 工作副本。
- `enable_thinking=False`。
- 向 solver 提供 `task_id/question/guidelines`。
- 对错误状态进行评分保护。
- 保存汇总统计。

### 公平性结论

主实验应使用：

```text
run_react_task
arm = rigor_py
max_turns = 10
CatalogLayer(WitnessGraphLayer)
```

保持系统提示、工具集合、模型、终轮协议、工作空间和评分逻辑一致。

---

## 10.3 WitnessGraphLayer 的推荐索引结构

离线建图完成后生成只读索引。

### 索引 A：术语与字段

```text
term_id
canonical_name
aliases
source_columns
data_types
unit
```

使用分词、BM25 或小型倒排索引。

### 索引 B：计算对象

```text
contract_id
output_type
output_grain
operator_signature
parameter_types
```

### 索引 C：依赖关系

```text
contract → required parents
contract → optional parents
contract → assumptions
contract → implementation references
```

### 索引 D：验证摘要

```text
contract → validation profile
contract → known failure conditions
contract → source references
```

建议 browse 排序采用：

\[
Score(q,v)=
\alpha BM25(q,v)
+\beta Alias(q,v)
+\gamma TypeMatch(q,v)
+\delta DependencyUtility(v).
\]

初版可以完全使用确定性索引。

避免在 solver 每次检索时额外调用一个没有纳入预算的语言模型。

现有 `B/ossie_layer.py:318–387` 提供了词项重叠和 ID/name 解析基础，可以作为对照。

---

## 10.4 依赖闭合必须具有精确定义

给定请求的根契约集合 \(R\)，以及强制依赖边 \(E_m\)。

定义：

\[
Closure(R)=
R\cup\bigcup_{v\in R}Parents_m(v)
\]

递归直至固定点。

对返回集合 \(C\)，要求：

\[
\forall v\in C,\quad
Parents_m(v)\subseteq C
\]

或者某个依赖已被具体、保真的内联表达式替代。

对于预算 \(B\)，可以求解：

\[
\max_{C}
\sum_{v\in C}Utility(v)
\]

满足：

\[
\sum_{v\in C}cost(v)\le B,
\]

\[
v\in C\Rightarrow Parents_m(v)\subseteq C.
\]

这属于带先决条件的预算选择问题。

对于小规模 DAG，可以直接枚举根集合与预生成闭包，合并共享依赖并精确计算最终 JSON 长度。

### 预算不足时的正确行为

1. 合并重复父节点。
2. 将长字段名转换为有定义的短引用。
3. 删除非必需的来源摘录。
4. 删除可选的解释性样例。
5. 删除非必要的检验说明。
6. 降低根对象数量。
7. 返回明确的未覆盖依赖与可进一步查询的合法 ID。

禁止在关键计算节点中间截断，然后仍然标记 `complete=true`。

---

## 10.5 推荐 Payload

主实验我建议使用：

> **类型化声明式契约 + 小型可执行表达式 + 依赖有序的计算 DAG + 阶段检查条件。**

示意格式如下。

```json
{
  "schema": "wg-contract-1",
  "roots": ["m4"],
  "complete": true,
  "params": {
    "target_date": "DATE",
    "reducer": ["SUM", "AVG", "UNRESOLVED"]
  },
  "nodes": [
    {
      "id": "v1",
      "op": "GROUP_BY",
      "input": "facts",
      "keys": ["entity_id", "natural_month"],
      "scope": "complete_calendar_period",
      "outputs": ["volume", "weighted_rate"],
      "check": "unique(entity_id,natural_month)"
    },
    {
      "id": "v2",
      "op": "FILTER",
      "input": "facts",
      "filter": "event_date = $target_date"
    },
    {
      "id": "v3",
      "op": "MATCH",
      "inputs": ["v2", "v1", "rules"],
      "predicates": ["p1", "p2", "p3"],
      "multiplicity": "ALL_MATCHES",
      "check": "retain source_id and rule_id"
    },
    {
      "id": "m4",
      "op": "REDUCE",
      "input": "v3",
      "reducer": "$reducer",
      "unit": "currency"
    }
  ],
  "unresolved": ["reducer"]
}
```

正式返回时，所有 `p1/p2/p3` 的定义及必要列映射都必须被包含，示例为节省篇幅省略。

推荐检索体积：

| 内容 | 初始目标 |
|---|---:|
| 根契约及参数 | 400–900 字符 |
| 字段、映射与单位 | 800–1,500 |
| DAG | 1,000–3,000 |
| 核心谓词 | 1,000–3,000 |
| 阶段检查与歧义 | 500–1,500 |
| 合计 | **约 4K–10K 字符** |

建议针对依赖特别复杂的情况设置内部上限 12K–16K 字符，始终低于 26K 的包装器限制。

同时按实际 Qwen tokenizer 记录 token 数。字符长度与 token 成本并不等价。

---

## 10.6 能否直接提供 SQL/Python 模板？

我的建议很明确。

### 主论文协议采用声明式契约

适用于：

- 类型化 AST。
- 字段绑定。
- 公式。
- 区间表达式。
- 自然周期定义。
- 关系适用条件。
- 粒度检查。
- 参数化操作顺序。

这些都是语义层本来就需要表达的业务定义。

### SQL 模板设置独立实验臂

允许提供由同一 AST 确定性编译生成的、离线存在的参数化视图模板。

需要满足：

1. 模板在看到问题之前已经构建。
2. 模板对任务 ID 和问题内容不可见。
3. 模板参数只包含通用类型化槽位。
4. 没有预同时计算问题答案。
5. 不在 resolve 时调用额外模型。
6. 不执行 SQL 或 Python。
7. 不修改现有 solver 工具集合。
8. 最终执行仍由 solver 使用原工具完成。
9. 模板字符和 token 全部计入公平预算。

### Python 模板需要更严格地单独报告

若返回接近完整分析程序的 Python 脚本，即使没有填入问题参数，也已经提供了更强的执行辅助。

可以作为独立的可执行语义交付模式研究。

不建议将其与普通语义层公平主分直接混合。

### 明确禁止的行为

- 按任务文本识别已知题型并选用专用求解函数。
- 给检索器增加额外的答案计算通道。
- 在后台先跑 SQL，再把数字伪装成语义证据。
- 返回与某道题直接对应的预计算答案或答案表。
- 使用额外 solver 调用而不计入协议。
- 将专家补充知识伪装成无监督构建结果。

---

## 10.7 如何证明 CI-3 的收益来自依赖闭合？

至少需要以下六组实验。

| 实验臂 | 图 | 检索与交付 |
|---|---|---|
| R0 | 固定 | 普通词项命中，独立对象 |
| R1 | 固定 | 相同预算的非闭合相关对象 |
| R2 | 固定 | 依赖闭合的声明式对象 |
| R3 | 固定 | R2 + 阶段验证条件 |
| R4 | 固定 | R3 + 离线参数化 SQL 模板 |
| R5 | 固定 | R3 + 离线 Python 模板 |

再加入随机依赖或等长度干扰对照，用于检查上下文体积本身是否解释收益。

至少记录：

- 正确率。
- 实际总 prompt tokens。
- Completion tokens。
- Resolve 返回字符数和 token 数。
- Resolve 调用次数。
- 完整依赖覆盖率。
- 关键算子遗漏。
- 首次执行成功率。
- 工具报错。
- 触顶率。
- 正常结束但错误的比例。
- 重复运行方差。

如果 R4 有效而 R2/R3 无效，应诚实将成果描述为可执行视图模板交付的价值。

不能继续声称依赖闭合本身已经得到独立证明。

---

# 11. Q6｜L0、L1、L2 的最优职责划分

## 11.1 总体原则

当前 27B 的最优角色应该是：

> **对有限候选进行语义提案、分类与困难歧义判断。**

应当最大限度消除其承担文本格式、计算、全局状态、重复操作和工具规划的责任。

`P:2060–2081` 的分层方向是正确的。本次建议进一步收紧为有限的微任务调用协议。

---

## 11.2 L0 必须能够完全独立工作

### WG-L0 的范围

| 模块 | L0 确定性功能 |
|---|---|
| Source Registry | 来源白名单、物理清单、hash、行定位 |
| DDL | PK、FK、UNIQUE、类型、CHECK 解析 |
| Reader | CSV、Parquet、Excel、JSON、其他已支持格式 |
| Recovery | 多行表头、分隔符、日期列、宽转长候选 |
| Folding | 路径与 schema 分组、文件匹配验证 |
| Profiling | NDV、NULL、频率、范围、值域与分区 |
| Key Mining | UCC、FD、近似 FD、反例 |
| Join Mining | 复合 FK、包含率、扇出及可选性 |
| Topology | 基础 bridge、自引用、同一行及共享身份候选 |
| Contracts | 规范化表达式、数值区间、单位、显式规则模板 |
| Verification | SQL 执行、类型、粒度、范围和一致性 |
| Selection | 规则排序、约束选择、冲突检查 |
| Compilation | OB、Burr、分析目录三套目标 |
| Runtime | 依赖闭合、索引、序列化、缓存 |
| Delivery | 快照、审计、版本、回滚 |

### L0 不得做什么

- 为了增加类型数量而虚构业务对象。
- 把第一列自动设定为主键。
- 把所有单列唯一性当业务身份。
- 将高覆盖率当无限强证据。
- 把未声明的业务公式编造成确定规则。
- 默认为所有指标填入 SUM。
- 为获得合法输出而构造虚假的来源数据。

### 关于“100% valid delivery”

可以设为明确验收目标。

但需要区分：

\[
FormatValidity,
\]

\[
SourceCoverage,
\]

\[
SemanticQuality.
\]

空映射或者只覆盖一小部分物理列的合法模型，可能在第一项上通过，同时在后两项上极差。

正确的承诺应为：

> 对具有可访问物理来源、受支持基础格式及足够运行资源的输入，优先创建经过目标验证的最小真实快照，后续失败不能破坏该快照。

无法访问、输入损坏、资源被强制终止等情况必须保留显式失败统计。

不能预先宣称在任意外部异常下实现了数学上的 100% 成功。

---

## 11.3 L1 只负责有限语义任务

推荐设计以下微任务。

| 微任务 | 输入 tokens 上限 | 输出 tokens 上限 | 输入规模 |
|---|---:|---:|---|
| 字段业务角色分类 | 4,000 | 600 | 20–32 列 |
| 实体与属性束判断 | 6,000 | 900 | 2–6 个候选束 |
| 同一概念与不同角色判断 | 5,000 | 700 | 2–5 个实体接口 |
| 关系候选选择 | 5,000 | 800 | 4–12 个结构候选 |
| 桥表折叠/实体化 | 4,000 | 600 | 一个局部关联结构 |
| 判别列语义归纳 | 6,000 | 800 | 1–3 个字段及其支持证据 |
| 局部文档抽取 | 6,000 | 1,200 | 一个可定位文档片段 |
| 公式与单位候选 | 7,000 | 1,200 | 一组相关字段及原始条款 |
| 跨簇角色拼接 | 8,000 | 1,000 | 两个局部接口 |
| 属性编码与 NA 判断 | 5,000 | 800 | 一组值域与说明 |

模型只允许输出：

```json
{
  "decision": "select",
  "candidate_ids": ["h17"],
  "evidence_ids": ["d12", "w8"],
  "alternative_ids": ["h21"],
  "status": "supported"
}
```

或者：

```json
{
  "decision": "abstain",
  "missing_evidence": ["identity_scope"]
}
```

对于业务公式，允许输出限定 grammar 的 AST。

模型不能直接输出完整：

- YAML。
- Turtle。
- 大型 JSON mapping。
- Bash 脚本。
- 无限制 SQL。
- 任意文件路径。

若当前模型服务支持 JSON Schema 约束解码，再使用服务端约束。没有得到实际支持验证前，应使用客户端 schema 验证、一次定点修复和确定性回退。

---

## 11.4 L2 只在高价值冲突上调用

L2 与 L1 使用同一台 27B 骨干。

L2 的额外能力来自更好的证据组织和针对性任务。

触发条件包括：

- 两个候选的支持强度接近。
- 某个选择将在大量关系和指标上产生连锁影响。
- 有独立证据之间的冲突。
- 物理验证支持多个业务解释。
- 原始文档存在歧义。
- 跨分区共享身份无法确定。
- 高风险条件无法由 L0 唯一决定。

建议局部预算：

```text
Input       8K–16K 通常
Input       24K 极限
Output      1K–2K
Re-review   最多两次独立、有新增证据的复核
```

不要形成：

```text
L1 猜测 → L2 重复猜测 → L1 再次自我确认
```

相同模型对相同信息的多次复述不构成独立证据。

只有当存在新增原始文档、冲突记录或其他实质性可用信息时，复核才具有较高价值。

---

## 11.5 模型提案的确定性提交门

所有提案依次经过：

| Gate | 强制条件 |
|---|---|
| G0 | JSON Schema 与 grammar 合法 |
| G1 | 所有 object ID、列和证据 ID 均存在 |
| G2 | 证据引用可定位，常量来源合法 |
| G3 | 类型、单位和粒度匹配 |
| G4 | 属性与身份归属无明显冲突 |
| G5 | 合法来源上的精确或作用域明确的见证验证 |
| G6 | 与当前全局状态一致 |
| G7 | 能够安全编译到目标支持的表达子集 |
| G8 | 目标 validator 与解析回读通过 |
| G9 | 相关依赖与旧证据失效状态正确 |

不满足硬门槛的提案不进入正式快照。

支持不足但值得保留的对象进入候选区。

---

## 11.6 建图成本与墙钟时间估计

### 估算依据与限制

本次没有调用模型服务，因此没有重新测量实际吞吐。

历史参考来自：

- `H:26–34` 的四端口 Qwen3.8-27B、131K、no-think 设置。
- `A:1572–1596` 的 DABstep 建图时间。
- `A:389–412,1516–1554` 的模型预算耗尽情况。
- `A:2040–2059` 的下游 token 记录。

DABstep 历史建图耗时：

| 方法 | 实测 |
|---|---:|
| C | 1,810.90 秒 |
| O | 622.10 秒 |
| E | 228.55 秒 |

以下是建议的容量规划值，不能作为实测性能结果。

### 建图 token 预算

| 输入规模 | L1/L2 调用数 | 输入 tokens | 输出 tokens |
|---|---:|---:|---:|
| Burr 小型 Micro | 2–6 | 6K–24K | 0.8K–3K |
| Burr 复杂 Micro | 5–15 | 20K–75K | 3K–9K |
| Burr ISWC | 8–18 | 30K–90K | 4K–12K |
| Burr RBA | 18–45 | 90K–240K | 10K–28K |
| Burr Mondial | 25–65 | 140K–380K | 16K–48K |
| Burr NPD | 50–120 | 250K–750K | 30K–85K |
| OB 小型湖 | 4–12 | 15K–60K | 2K–8K |
| OB 中型湖 | 10–30 | 45K–160K | 6K–22K |
| OB 大型湖 | 25–80 | 140K–450K | 15K–55K |
| OB 极端分片湖 | 40–120 | 200K–750K | 25K–85K |
| DABstep 单湖 | 20–50 | 100K–300K | 12K–35K |

这些预算在不同湖之间独立设置。

数据库 schema 的复杂程度和未解决歧义比原始文件数量更适合用于分配 LLM 预算。

### 墙钟估计

可以采用：

\[
T_{\mathrm{build}}
\approx
T_{\mathrm{L0}}+
\frac{I/r_p+O/r_d}{c_{\mathrm{eff}}}
+
T_{\mathrm{dependency}}
+
T_{\mathrm{retry}}.
\]

其中：

- \(I,O\) 分别为输入和输出 token 数。
- \(r_p,r_d\) 为实际单端口 prefill 与 decode 吞吐。
- \(c_{\mathrm{eff}}\le4\) 为有效并发能力。

以每端口约 800–2,500 input tokens/s、25–60 output tokens/s、有效并发约 2–3.5 为初期容量假设。

此处没有对实际服务进行测速。

| 输入规模 | WG-L0 规划耗时 | WG-27B 规划墙钟 |
|---|---:|---:|
| Burr 小型 Micro | 1–5 秒 | 15–90 秒 |
| Burr 复杂 Micro | 2–15 秒 | 45–180 秒 |
| ISWC | 5–40 秒 | 1–4 分钟 |
| RBA | 3–20 秒 | 2–8 分钟 |
| Mondial | 10–90 秒 | 4–15 分钟 |
| NPD | 30–240 秒 | 8–30 分钟 |
| OB 小型湖 | 3–20 秒 | 30–150 秒 |
| OB 中型湖 | 10–90 秒 | 1.5–6 分钟 |
| OB 大型湖 | 30–300 秒 | 4–18 分钟 |
| Astronomy 等极端案例 | 2–12 分钟 | 8–35 分钟 |
| DABstep | 10–90 秒 | 3–12 分钟 |

### 首轮全量规划

在四个模型端口持续可用、多个湖交错调度、没有严重队列干扰的假设下：

| 任务 | 预计构建时间 |
|---|---:|
| OB-99 | 3–9 小时 |
| Burr-58 | 0.6–2.5 小时 |
| DABstep 语义层 | 3–12 分钟 |
| 整体单轮构建 | 约 4–12 小时 |

下游 DABstep 200 题求解、OB 官方评分、Burr 评分、重复实验和消融另计。

例如历史 E 的 200 题已经消耗：

\[
20.315\mathrm{M}\text{ prompt tokens}
\]

以及：

\[
374344\text{ completion tokens}.
\]

不能把一次离线建图的成本与完整下游实验混在一起。

### 建议执行原则

首轮 Dev Slice 后必须报告：

- 实际每端口 prefill/decode 吞吐。
- 平均与 P95 请求耗时。
- 4 端口实际并发利用率。
- 排队时间。
- L0 派生和验证 CPU 时间。
- 峰值内存。
- 冷缓存和热缓存。
- 有效提交次数。
- 每个成功语义对象的 token 成本。

再依据实测更新全量计划。

---

# 12. Q7｜OB 官方 Scorer、Validator 与 Sanitizer 的工程地雷

这是建议在编写任何高层算法之前冻结的验收规范。

## 12.1 文件结构和基础 Schema

官方 harness 要求实际存在三个文件。

`B/ob_harness.py:92–95,141–166`。

```text
<unit>.semantic_model.yaml
<unit>.ontology.yaml
<unit>.mapping.yaml
```

分别通过 Ossie validator 和 `check_eob.py`。

### Semantic Model

依据：

```text
G/core-spec/ossie-schema.json:7–40
G/core-spec/ossie-schema.json:80–139
G/core-spec/ossie-schema.json:152–326
```

必须注意：

| 对象 | 规则 |
|---|---|
| version | `0.2.0.dev0` |
| name | 非空字符串 |
| datasets | 至少一个 dataset |
| dataset | 至少有 `name` 和 `source` |
| fields | 每个字段需要 `name` 和 `expression` |
| expression | 具有非空 `dialects` 数组的对象 |
| dialect entry | 同时具有 `dialect` 与 `expression` |
| primary_key | 字符串数组 |
| unique_keys | 字符串数组的数组 |
| relationship | `name/from/to/from_columns/to_columns` |
| metric | `name` 和 expression 对象 |
| custom_extensions | `vendor_name` 与字符串类型 `data` |

合法数据类型包括：

```text
String
Integer
Decimal
Float
Boolean
Date
Time
DateTime
DateTimeTz
Opaque
```

不应输出：

```text
VARCHAR
DOUBLE
BIGINT
Timestamp
Datetime
```

作为 Ossie 的 datatype。

这些数据库类型可以存在于内部 IR，并由编译器映射为目标枚举。

---

## 12.2 EOB 扩展必须使用 JSON 字符串

正确形式：

```yaml
custom_extensions:
  - vendor_name: EOB
    data: '{"grain":["customer_id","region"]}'
```

必须注意：

- `data` 为 JSON 字符串。
- 不能把 Python dict 直接写成 YAML mapping。
- `S/core.py:25–35` 返回遇到的第一个 EOB 扩展。
- 因此同一个作用域应合并成一个 EOB 扩展。
- 不要依赖后续同名扩展覆盖前面的字段。

`O/guide/check_eob.py:60–69` 直接执行 `json.loads`。

这一点应由独立的 extension serializer 负责。

---

## 12.3 Dataset、Raw 与 Parse

### 锚定优先级

`S/core.py:195–219`。

推荐每个 dataset 都显式提供：

```text
source_kind
raw.table
raw.path
parse
```

在需要时额外保存：

```text
raw.files
raw.paths
raw.glob
```

但必须采用前文的执行一致性核验。

### 多种解析路径

`V:126–239,293–423,451–476`。

普通 CSV 的常见参数：

| 参数 | 主要作用 |
|---|---|
| delimiter | 单字符分隔符 |
| header | Boolean 表头声明 |
| quote | 引号 |
| escape | 转义 |
| column_types | 列类型策略 |
| all_varchar | 全文本读取 |
| dateformat/date_format | 日期格式 |
| null_padding | 缺列填充 |
| ignore_errors | 容错读取 |
| na_values | 空值标记 |
| skiprows | 跳过头部行 |
| nrows | 限制行数 |
| usecols | 选择物理列 |
| names | 覆盖列名 |
| encoding | 字符编码 |
| thousands | 千位分隔 |

部分参数会切换到 Pandas 读取路径。

`column_types` 和 `all_varchar` 可能影响读取器分派。

不能假设任意 parse 参数组合在 Pandas 与 DuckDB 上语义相同。

### 需要特别验证的行为

- 空 `na_values=[]` 可能导致底层读取异常，`S/parsecheck.py:274–280` 会移除它。
- DuckDB 普通多 CSV 读取使用 `union_by_name`，并增加 `source_file`。
- Parquet 普通读取路径使用解析后的单个 `full`，不能照搬 CSV glob 的多文件行为。
- 特殊格式是否支持多个文件取决于其专用 reader。
- 普通 `raw.files` 并非万能多文件读取语法。
- `source` 可以包含 SQL 视图声明，但真实加载有最多四轮处理依赖的逻辑，见 `V:561–596`。
- 部分投影表达失败后，底层实现可能忽略无法投影的字段，因此还必须检查最终实际产生的列集合。

### Parse 指标不适用于全部数据

`S/parsecheck.py:22–35,149–227` 排除若干已有结构化格式：

```text
parquet
table
sqlite
duckdb
None
```

无法加载的目标 dataset 也从对应有效评分集合中移除。

因此在 FDA 上 Parse 可能不存在。汇总时不能将 N/A 自动填为零。

---

## 12.4 字段名与物理列绑定

`S/core.py:55–78` 通过字段表达式识别其原始列。

如果是裸列、限定列或适当引用的标识符，可以恢复原始物理列。

如果是复杂计算表达式，则通常回退到字段名称。

推荐：

```yaml
name: customer_id
expression:
  dialects:
    - dialect: ANSI_SQL
      expression: '"Customer ID"'
datatype: String
```

必须建立：

\[
LogicalFieldID
\leftrightarrow
PhysicalColumn
\leftrightarrow
RenderedIdentifier.
\]

避免以下问题：

- 原始列有空格。
- 表名含特殊符号。
- 年份作为列名。
- 名称中包含点。
- 不同列标准化后重名。
- SQL 保留字。
- 大小写折叠冲突。

`A:783–808,713–723` 已经证明，含空格表名的等式转换缺陷能直接损失真实可用关系。

---

## 12.5 Primary key 与 Grain

`S/core.py:239–259` 的真实逻辑：

1. 优先读取显式 `primary_key`。
2. 如果缺失但恰好有一个 `unique_keys` 元素，可能回退使用该唯一键。
3. `grain` 默认回退至 PK。
4. `grain_unique` 显式为 false 时，不加入 grain 集。
5. 多个逻辑 dataset 可以对同一物理文件形成多个候选 grain。

推荐：

```yaml
primary_key:
  - customer_id
  - region
unique_keys:
  - [customer_id, region]
custom_extensions:
  - vendor_name: EOB
    data: '{"grain":["customer_id","region"],"grain_unique":true}'
```

如果没有足够证据确认唯一性，则不应声明 `grain_unique=true`。

### `grain_lenient` 实际检查

`S/layers.py:489–569,707–744`。

- 先比较不区分大小写的精确列集合。
- 未精确命中时，允许其他最小唯一列组合。
- 通过 DuckDB 检查非空数据和 distinct 数量。
- 复合候选通过逐一删除列检查最小性。
- 只检查排序后最多前 15 个删除位置。
- 超过 500 MiB 的非 Parquet 文件以及部分不支持的格式可能返回未检查。
- 未检查的候选可能使该项从有效分母移除。
- 未声明候选本身会被视为遗漏。
- 读取源文件时没有完整复现复杂 dataset 的全部 parse 和转换过程。

建议 WitnessGraph 自己的最小性检查覆盖所有键列。

对原始物理 grain、恢复后的逻辑 grain 和跨分区联合 grain 分开验证。

---

## 12.6 Physical Relationships

官方 Ossie relationship schema：

```text
G/core-spec/ossie-schema.json:248–294
```

推荐：

```yaml
relationships:
  - name: fact_customer
    from: fact
    to: customer
    from_columns: [customer_id, region]
    to_columns: [customer_id, region]
    custom_extensions:
      - vendor_name: EOB
        data: '{"cardinality":"many_to_one","join_type":"equi"}'
```

以下字段应当放在 EOB 扩展中：

```text
cardinality
join_type
condition
description
```

不要直接放在 Ossie relationship 根对象中破坏 additionalProperties 校验。

### 真正的 join 匹配方式

`S/core.py:261–282,347–348,573–635`。

- `from_columns` 和 `to_columns` 按位置 zip。
- 每个列对会转换为无向的物理锚点对。
- 所有列对组成一个 frozenset。
- 列名转为小写。
- 必须匹配完整复合列对集合。
- 同一物理文件上相同列序列的退化自连接被跳过。
- 相同 edge key 的重复边可能在后续字典构造中互相覆盖。
- 方向反转时按文件端点对基数进行对齐。
- 自连接的端点方向容易产生歧义。

推荐固定生成：

```text
many_to_one
one_to_many
one_to_one
many_to_many
```

`S/core.py:22,38–45,269–270`。

缺失或者无法识别时会回退到 `many_to_one`，所以历史 Missing 为零不代表模型真正判断了全部基数。

### 非等值连接

`S/core.py:608–635` 中：

- 只对目标 `join_type` 不属于 `None/equi/inner/left` 的情况施加额外类型惩罚。
- 类型不匹配乘以 0.5。
- 关系计分没有完整检查 `condition` SQL 的逻辑等价。

实际执行读取器 `V:680–709` 在两个不同 dataset 具有显式 `condition` 时，会将其作为完整 ON 条件。

因此，带公共等值键的区间连接必须在 `condition` 中包含必要的全部等值条件与区间条件。

不能只写区间部分，假设执行器会自动补齐 `from_columns/to_columns`。

这也说明：

**官方 join 评分正确不等于真实连接程序执行正确。**

建议独立进行行为测试，包括区间边界、ASOF 方向、重叠区间和 NULL。

---

## 12.7 Attribute Semantics

`S/core.py:144–158,223–237,457–531,695–722`。

### Unit

支持：

```json
{"unit":{"fixed":"EUR","scale":1}}
```

或：

```json
{"unit":{"from_column":"sales.currency","scale":1}}
```

也支持部分直接字符串形式。

评分器进行单位 token、列引用和 scale 的规范化。

### Value labels

要求为字典：

```json
{
  "value_labels": {
    "0": "Inactive",
    "1": "Active"
  }
}
```

评分规则包含：

\[
\frac{|Keys_g\cap Keys_p|}{|Keys_p|}
\ge0.5.
\]

并要求：

\[
GoodDecodedKeys
\ge0.8|Keys_g|.
\]

源码会拒绝：

- 空标签。
- 若干 placeholder。
- 将实际被解码的代码原样作为标签。

但它并没有严格比较全部标签文本的语义等价。

`_norm_label_text` 使用以 ASCII 字母和数字为主的正则，纯非拉丁文字标签还可能遇到额外问题。

不要利用这个漏洞生成无依据的解码。

### NA values

字段层与 parse 层的 `na_values` 会合并。

要求覆盖全部目标 NA token：

\[
NA_g\subseteq NA_p,
\]

并限制预测集合膨胀：

\[
|NA_p|\le\max(2|NA_g|,|NA_g|+4).
\]

字符串大小写以及部分数值写法会被规范化。

### Attribute semantics 的统计边界

属性分数主要依赖共同物理锚点。

因此，一个遗漏大量物理列的图，有可能在剩下共同列上得到较高属性分数。

必须同时报告：

- 字段覆盖率。
- 有语义的字段数。
- 全体可用字段上的语义召回。
- 官方 attr_sem 指标。

---

## 12.8 Ontology、Concept Mapping 与 Binding

相关代码：

```text
G/ontology/ontology.json:59–121,123–204,206–293
G/ontology/mapping.json:7–60
G/validation/validate.py:249–355,361–477,529–615
O/guide/check_eob.py:50–131
```

### Ontology

基本对象：

```yaml
concept: Customer
type: EntityType
```

或：

```yaml
concept: DiscountRate
type: ValueType
requires:
  - value BETWEEN 0 AND 1
```

需要特别注意：

- `ontology` 根数组非空。
- `type` 仅有 `EntityType` 与 `ValueType`。
- `extends` 为字符串数组。
- `identify_by` 是关系名称数组，不能直接填物理列名。
- `requires` 是表达式字符串数组。
- 关系需要 `name` 和 `verbalizes`。
- `roles` 中每个角色引用 concept。
- 业务本体层 multiplicity 可选值只有 `ManyToOne` 和 `OneToOne`。

缺省 multiplicity 在本体层评分逻辑中按两侧 Many 处理，见 `S/layers.py:449–473`。

这与物理关系的四种 EOB cardinality 是两套独立语义。

### Mapping

文档根对象必须包含：

```text
version
name
ontology_ref
semantic_model_ref
concept_mappings
```

引用使用：

```yaml
ontology_ref:
  name: business_ontology
semantic_model_ref:
  name: semantic_model
```

每个 concept mapping 需要 `concept`，并至少使用：

- `object_mappings`。
- `link_mappings`。

其中之一。

`object_mapping` 中的 expression 是字符串，与 semantic model 的 dialect 对象不同。

### 最大的表达陷阱

`O/guide/check_eob.py:71–106` 要求 mapping 内 expression 是实际存在的 `dataset.field`。

即使评分器能够抽取复杂 SQL 表达式中的锚点，validator 仍可能直接拒绝。

因此：

```yaml
expression: sales.customer_id
```

是合理形式。

以下写法存在风险：

```yaml
expression: 'CONCAT(sales.id, sales.region)'
```

```yaml
expression: '"sales"."customer_id"'
```

复合身份优先采用合法的多个 referent mappings 和对应业务识别关系，或者在目标真实支持的情况下建立派生字段，再验证其锚定损失。

### Concept matching

`S/core.py:316–344,534–562`。

- 从 concept mapping 内递归收集 expression 锚点。
- 排除自定义扩展中的内容。
- EntityType 的锚点集合进入 Jaccard 比较。
- ValueType 不参与主要实体概念匹配。
- 阈值为 0.5。
- 使用 Hungarian 全局匹配。
- 匹配时物理列名的大小写保留会影响结果。

这意味着仅仅在 ontology 中声明一个实体并不足以使其获得概念匹配。

必须建立准确的身份与属性绑定。

另外，过度向一个 concept mapping 塞入所有可达属性，会造成锚点集合膨胀，损害概念对齐。

---

## 12.9 Metrics

`S/layers.py:29,41–48,148–158,680–687`。

评分器：

- 优先取 ANSI_SQL。
- 无 ANSI_SQL 时取第一个表达式。
- 从表达式中寻找列引用。
- 识别 SUM、AVG、AVERAGE、COUNT、MIN、MAX、MEDIAN 等聚合。
- 对聚合集合和物理列锚点集合进行比较。

当列锚点相同，且双方都有聚合时，允许聚合集合存在交集。

重要陷阱：

1. `COUNT(*)` 没有可识别的字段引用，可能完全不进入指标集合。
2. 列引用检查中存在直接子串匹配，可能出现前缀问题。
3. `ds.field` 和 `ds."field"` 比某些完整限定引用更容易被识别。
4. 指标对齐不进行完整公式等价证明。
5. 匹配方式没有对所有指标执行严格的一一对应。

因此必须独立保存真实的指标 AST、输入粒度、过滤条件和聚合语义。

不能为了获得列锚点匹配而改变正确的 `COUNT(*)` 语义。例如只有已确认非空的标识列才可能替换为 `COUNT(id)`。

---

## 12.10 Conditional Mapping

`S/layers.py:159–183,758–775`。

需要放置在：

```text
mapping document 根部的 EOB 扩展
```

对应 `conditional_mappings` 数组。

推荐形式：

```json
{
  "conditional_mappings": [
    {
      "target": "Person.hasRole",
      "when": "person.type = 'author'",
      "roles": {
        "Person": "person.pid",
        "Role": "person.type"
      }
    }
  ]
}
```

示例中的角色必须确实与声明的关系角色一致。

`O/guide/check_eob.py:108–120` 要求：

- target 必须是合法 concept 或 `Concept.relationship`。
- 对关系 target，roles 字典键集合必须等于 owner concept 加上全部角色名。
- 缺省角色名使用角色 concept。
- roles 的值必须是有效的 `dataset.field`。
- `when` 没有得到对应的完整 SQL 行为验证。

官方指标会：

- 排除空条件、`true`、`1=1`、`always` 等平凡形式。
- 提取条件字段锚点。
- 合并角色字段锚点。
- 对锚点集合做 Jaccard 和 Hungarian 匹配。
- 当双方都有条件锚点时要求存在交集。

它不完整比较条件中的运算符和常量。

因此：

```text
type='author'
type='reviewer'
```

可能具有几乎相同的评分锚点。

WitnessGraph 必须自行检查实际条件行为。

不能将 `conditional_mapping` 的官方 F1 直接解释为谓词逻辑正确率。

---

## 12.11 Hierarchy 与业务关系

`S/layers.py:449–473,595–663,777–822`。

### Relations

- 关系以 owner entity 与各个非 ValueType 角色构成实体边。
- 对应评分按无向概念对去重。
- 自反实体关系可以进入评分。
- 两个预测概念经过映射折叠成同一概念而形成的部分伪自环会被排除。
- Multiplicity 独立诊断，不直接决定主要 relation F1。

### Hierarchy

- `extends` 建立有向子类到父类关系。
- 主要层次指标比较传递闭包。
- 另外存在直接边 F1。
- 无列锚点的抽象概念可通过已对齐后代集合进行匹配。
- 通常需要至少两个共同后代，或者一个共同后代且名称相符。
- 存在仅针对无列锚定目标概念的名称匹配回退。

这意味着：

- 抽象父类不一定需要虚构物理字段才能参与评分。
- 继承质量不能靠无依据地添加大量上层概念获得。
- 一条错误父边可能在传递闭包上产生多条错误关系。

建议对继承图进行：

- 无环检查。
- 类型一致性检查。
- 共享身份检查。
- 后代集合与领域语义冲突检查。
- 直接边与闭包边分别评价。

---

## 12.12 `requires` SQL 的精确执行与计分

这是 v1 Day 1 必须验证的模块。

### 锚定方式

`S/layers.py:94–147,209–219,309–333`。

评分器沿着：

```text
ValueType
    → object_mapping / referent_mapping
    → physical column anchor
```

建立字段与 ValueType 的对应。

同时收集该 ValueType 和其祖先的 `requires`。

单独在 ontology 里写 SQL、没有可识别的物理字段绑定，无法形成有效约束锚点。

### 表达式语法

`S/layers.py:234–279`。

支持识别：

- `value`。
- `self`。
- 所属概念名。
- 相应祖先概念名。

替换使用单词边界正则，区分大小写。

示例：

```yaml
requires:
  - "value BETWEEN 0 AND 1"
```

```yaml
requires:
  - "value IN ('active', 'inactive')"
```

```yaml
requires:
  - "value >= 0 AND value <= 100"
```

建议统一使用小写 `value`。

`==` 被转换为 `=`。

该字段应为布尔谓词，不能输出完整的：

```sql
SELECT ...
WHERE ...
```

### 平凡约束拒绝

官方逻辑明确过滤若干形式：

```sql
TRUE
1=1
value IS NOT NULL
value <> ''
length(value) > 0
```

以及 `self` 和概念名的部分对应形式。

### 数据执行

`S/layers.py:284–305,369–424`。

- 支持 CSV、TSV、TXT、Parquet、XLSX 的有限读取。
- 每个文件最多读取 200,000 条。
- 非 Parquet 文件超过 200 MiB 时可能不进行真实数据读取。
- CSV 通过 `read_csv_auto`，并启用 `ignore_errors=true`。
- XLSX 使用默认读取路径。
- 直接读取物理文件，不能假定复现已恢复的全部逻辑视图。

跳过：

```text
NULL
空字符串
nan
none
null
n/a
na
声明的 NA 标记
```

依次尝试：

1. 原列类型。
2. `TRY_CAST(... AS DOUBLE)`。
3. `CAST(... AS VARCHAR)`。

违反数量：

\[
bad=
\#\{r\mid eligible(r)\land\neg predicate(r)\}.
\]

当：

\[
bad>\lfloor0.01n_{\mathrm{eval}}\rfloor
\]

时，判定为违反。

SQL UNKNOWN 在该写法下不会自动被统计成违反。

当字段不可加载、全空或没有可检查数据时，还存在基于 DuckDB `EXPLAIN` 的语法回退，检查 DOUBLE、VARCHAR、TIMESTAMP。

### 必须防范的三个虚高风险

1. 约束在原始数据快照前 200,000 条通过，但在后续数据中大量违反。
2. `TRY_CAST` 将关键异常转换成 NULL 后从检查范围排除。
3. 同一个锚点包含多个子句时，官方部分执行路径允许至少一条可解析且没有被记录为违反，就使该锚点通过。

WitnessGraph 的内部验证应更严格。

- 每条正式子句必须语法通过。
- 每条子句分别记录真实执行覆盖率。
- 类型转换失败不得静默消失。
- SQL UNKNOWN 单独记录。
- 对声称是严格业务 invariant 的规则要求明确解释全部反例。
- 不利用 scorer 的语法回退或容忍比例生成无依据条件。

### F1 的精确分母

`S/layers.py:837–856`。

\[
Precision=
\frac{|ValidPred\cap ValidGold|}
{|RawPred|},
\]

\[
Recall=
\frac{|ValidPred\cap ValidGold|}
{|ValidGold|}.
\]

所有声明的预测约束锚点进入 precision 分母，包括平凡、无效或违反约束的锚点。

因此向每列盲目添加 `requires` 会产生明确惩罚。

---

## 12.13 T1 评分汇总、缓存与实验口径

`O/scripts/score_t1.py:90–127,135–205`。

需要注意：

- 已有 `runs.jsonl` 可以导致结果复用。
- `--rescore` 并不必然重新执行 parse。
- `--fresh-parse` 用于禁用之前的 parse 复用。
- 存在独立的 grain、constraint 和 parse cache。
- 某些 cache key 基于文件路径及列名，未包含完整输入内容 hash。

因此每次正式编译器或输入变更都应使用独立版本目录，或明确重建对应缓存。

`O/scripts/score_report_11metrics.py:22–32,47–115` 的聚合规则：

1. 每层按适用指标求均值。
2. S/M/O 按适用层求均值。
3. 每个数据来源分别求均值。
4. 再对可用来源等权平均。

因此：

\[
w_{\mathrm{BI}}=1/(3\times83),
\]

\[
w_{\mathrm{FDA}}=1/(3\times10),
\]

\[
w_{\mathrm{Krama}}=1/(3\times6).
\]

一个 Krama 单元在完整主分中的权重大约相当于 13.83 个 BI 单元。

### 一个需要纠正的协议描述

官方汇总代码在非 strict 模式下，具有可用评分对象的 `invalid` 记录也可能被纳入。

`okonly` 代码路径同样允许某些 `invalid` 对象。

`A:90–126` 对当前这批数据的实际交付损失有明确核算，但未来不能只依据 “非 ok 一律计零” 的摘要复现官方算法。

建议同时报告：

- 官方 Main。
- 官方 Strict。
- 官方 Ok-only。
- 独立计算的真实 `status=ok` only。
- 无效原因与有产物失败数量。

### 额外诊断风险

`S/core.py:21` 使用 3,000 个字段的固定采样阈值，一些成对结构指标在大湖上存在采样近似。

`A:465–494` 已记录 astronomy 在 E03 诊断上的异常。

因此 E03 可用于辅助分析，不能成为本论文的唯一拓扑正确性证据。

---

## 12.14 OB T2 Sanitization

`O/eob_t2/agent_view.py:29–43,62–86,90–144`。

在 EOB JSON 内递归删除以下字段：

```text
provenance
human_review
llm_confidence
confidence
note
notes
evidence
origin
gt_id
gt_relationship_id
pbi_relationship_id
annotations
```

其他注意事项：

- YAML 注释会因重新序列化而丢失。
- 无法解析的 EOB JSON 会被清空。
- 清理后空的 EOB 扩展会被移除。
- 普通语义字段仍保留。
- 同一 suffix 多文件时会选择排序后的首个文件。
- 部分 `invalid` T1 产物仍可作为 `pred_invalid_used` 输入。
- 没有有效语义文件时存在 missing fallback。

### 对 CI-3 的直接影响

如果 WitnessGraph 把关键执行语义仅写在：

```text
notes
evidence
annotations
```

中，OB T2 将可能看不到这些内容。

因此正式的业务含义必须位于正确、允许且可执行的：

- field 表达。
- concept。
- relationships。
- metrics。
- mapping。
- requires。
- 合规的 EOB 语义扩展。

证据和审计信息保存在独立内部视图中。

绝对不建议通过重命名元数据来绕过 sanitizer。

---

# 13. Burr 官方 JsonMapping → D2RQ 解析与计分地雷

## 13.1 顶层结构

根据：

```text
M/mapping/JsonMapping.py:21–41,64–109
B/burr_harness.py:203–246
```

预测对象至少要包含：

```json
{
  "classes": [],
  "object_properties": [],
  "data_properties": [],
  "translation_tables": []
}
```

其中 `translation_tables` 可以为空或省略。

构建器实际输出应具有真实的映射内容。

已有 harness 评分时会清理输入，只保留上述几个正式字段。

不要依赖预测 JSON 中额外的私有字段被 evaluator 使用。

---

## 13.2 ClassMap 的确切要求

示例：

```json
{
  "name": "BookMap",
  "class": "Book",
  "id": "/@@book.isbn@@"
}
```

- `class` 为目标业务类名。
- `name` 为映射标识，缺失时默认使用 `class`。
- `id` 在解析时会被转换为小写。
- URI 模板通过 `@@table.column@@` 标记物理字段。
- 复合身份应使用一个字符串中的多个标记。
- `join` 可以使用字符串或数组，建议统一使用字符串数组。
- `condition` 同理。
- `subClassOf` 建议使用数组。
- `translateWith` 引用转换表。

相关源码：

```text
M/mapping/JsonMapping.py:67–81
M/classmap.py:14–90
M/utils.py:101–109
```

URI 字段解析还会去除 `|urlify`、`|encode`、`|urlencode` 等后缀。

对于传入列表的 pattern，存在仅使用首个元素的处理。

因此不能使用：

```json
"id": ["@@t.a@@", "@@t.b@@"]
```

表示复合身份。

应将所有组成字段放在同一个受支持的模板内。

### 同一个业务类的多个 mapping

例如水平分表：

```json
[
  {
    "name": "BookMap1",
    "class": "Book",
    "id": "/@@book.isbn@@"
  },
  {
    "name": "BookMap2",
    "class": "Book",
    "id": "/@@book_2.isbn@@"
  }
]
```

同样，一张物理表可以对应多个 ClassMap。

绝不应采用：

```text
table_name → UniqueClass
```

的单值字典作为核心表示。

---

## 13.3 `join` 语法非常有限

`M/classmap.py:54–59` 与 `M/relation.py:61–66` 的 join 解析主要通过字符串切分实现。

推荐只输出：

```json
"join": [
  "enrollment.student_id = student.id",
  "enrollment.course_id = course.id"
]
```

要求：

- 两边都是实际存在的 `table.column`。
- 每一个字符串表达一个列对。
- 复合 FK 的全部列对完整保留。
- 不使用 SQL alias。
- 不使用真实 SQL 查询作为 join 字符串。
- 不把 Boolean 条件、字面值或子查询放入 join。
- 不依赖比较符以外的复杂 SQL 字符串含义。

解析器会移除 `<` 与 `>`，再按 `=` 分割。

因此不要把普通 SQL 区间比较传给这个接口。

对于表达能力不足的目标，保留 IR 及显式损失报告，不能静默降级成错误的等值条件。

---

## 13.4 `condition` 的真实解析行为

这是另一个关键发现。

`M/utils.py:9–99` 使用 SQLParse 处理输入，再返回首个得到的 Condition。

本次直接对官方公开 `parse_condition` 函数做只读小型测试：

| 输入 | 本次实际返回或异常 |
|---|---|
| `t.x = 1` | `t.x = 1` |
| `x = 1` | `TypeError`，缺少 table |
| `t.kind = 'A' AND t.x = 1` | **`t.kind = 'a'`** |
| `t.x IS NOT NULL` | `t.x IS NOT NULL None` |
| `t.x IN (1,2)` | 首次构造后渲染为 Python 列表形式，再解析时 AssertionError |

### 核心教训

以下表达虽然符合常见 SQL 习惯，但会静默丢失第二个条件：

```json
"condition": [
  "person.type = 'author' AND person.active = 1"
]
```

应在受支持范围内拆成：

```json
"condition": [
  "person.type = 'author'",
  "person.active = 1"
]
```

同时：

- 每个谓词必须显式限定物理表。
- 文本字面值需要单引号。
- 原始解析器对字符串右值会小写化。
- 字符串字面值大小写有实际业务意义时，必须标记潜在语义损失。
- `IN`、`BETWEEN`、`IS NULL` 等不能仅凭首次解析成功就认为支持。
- OR、复杂函数、子查询需要目标能力检查。

**验收条件必须包含完整的 JsonMapping → Turtle → D2RQMapping 往返。**

仅执行 `parse_condition` 成功远远不够。

---

## 13.5 Properties 的字段以及引用关系

根据 `M/mapping/JsonMapping.py:83–109`：

```json
{
  "mapping_id": "BookWrittenByAuthor",
  "property": "writtenBy",
  "belongsToClassMap": "BookMap",
  "refersToClassMap": "AuthorMap"
}
```

重要规则：

- `belongsToClass` 和 `refersToClass` 存在时可能优先于相应 `*ClassMap` 字段。
- 统一只输出一套正式字段。
- `mapping_id` 必须唯一且稳定。
- 默认生成名称会依据重复次数增加后缀。
- `column` 会转换为小写。
- `inverseOf` 的 JSON 读取路径在当前代码中未实际启用。

`M/mapping/BaseMapping.py:26–30` 对无法解析的 class mapping 引用返回 `None`。

这可能使一个本来应为 object property 的对象失去目标身份，从而被当作 attribute。

必须在编译前和往返解析后均检查：

\[
AllPropertyEndpoints
\subseteq
DeclaredClassMapIDs.
\]

---

## 13.6 Same-row 输出

对于从同一行构造 Book 与 Author 的情况：

```json
{
  "mapping_id": "WrittenByProperty",
  "property": "writtenBy",
  "belongsToClassMap": "BookMap",
  "refersToClassMap": "AuthorMap"
}
```

没有必要加入 join。

但若需要目标记录的其他属性，或者本体身份只能从另一个行绑定得到，则要保留真实的物理连接。

避免把“同表关系默认没有 join”写成统一规则。

---

## 13.7 DataType、ConstantValue 与 Translation Tables

### DataType

`M/d2rq_mapping/templates/propertybridge.j2:30–32` 直接将 datatype 插入 Turtle。

首选格式：

```json
"datatype": "<http://www.w3.org/2001/XMLSchema#string>"
```

例如：

```text
<http://www.w3.org/2001/XMLSchema#integer>
<http://www.w3.org/2001/XMLSchema#decimal>
<http://www.w3.org/2001/XMLSchema#boolean>
<http://www.w3.org/2001/XMLSchema#date>
```

不要无条件输出裸 `string`、未定义 prefix 的 `xsd:string` 或没有 IRI 界定符的 URL。

`A:982–999` 已证明这一点本身可以恢复 11 个失败预测。

### ConstantValue

同一模板 `:6–8` 实际生成：

```text
d2rq:constantValue <prefix>:<constantValue>
```

而且利用模板 truthiness 决定是否输出。

因此：

- `0`、`false` 等值可能触发意外省略。
- 任意 RDF literal 字符串不能被随意传入。
- 本体常量与普通数据库字面量需要分开。
- prefix 与 local name 必须构成合法的 Turtle 表达。

### Translation Table

`M/mapping/JsonMapping.py:64–65` 与：

```text
M/d2rq_mapping/templates/translationtable.j2:1–5
```

对应结构为：

```json
{
  "name": "StatusTranslation",
  "translations": [
    {
      "databaseValue": "1",
      "targetValue": "Active"
    }
  ]
}
```

在对应 ClassMap 或 PropertyBridge 中使用 `translateWith` 引用。

模板的直接字符串插值需要特别处理双引号、反斜杠和换行。

建议对每个值进行受支持的 Turtle 字符串转义，并以真实回读结果检查语义保持。

---

## 13.8 `subClassOf` 的隐藏问题

`M/classmap.py:61–90` 会根据父类产生额外 property。

模板：

```text
M/d2rq_mapping/templates/subclass.j2:1–4
```

使用：

```text
rdfs:SubClassOf
```

当前 `M/mapping/D2RQMapping.py:16–31` 中，将 subclass 转换为普通关系的逻辑处于禁用状态。

`M/classmap.py:111–146` 的主要 mapping 等价函数比较：

- URI pattern 所涉及字段。
- join 条件。
- SQL condition。

没有直接把 parent class 名称作为主要相等条件。

这意味着：

- 正确的继承名称不能弥补错误的共享身份映射。
- 即使没有正确建立本体继承，部分映射分也可能很高。
- 空对象关系场景的高关系 F1 不等价于继承推断成功。

应额外提供 Structural Hierarchy Accuracy 或查询行为验证。

---

## 13.9 Burr 评分真正比较了什么？

`U/evaluator/metrics/mapping_based.py:9–56` 使用 Counter 多重集合匹配。

`M/classmap.py:111–146`：

ClassMap 主要比较 URI 字段集合、join 和 condition。

`M/relation.py:103–115,161–244`：

Property 的 mapping equality 主要比较：

- SQL join 集合。
- 条件集合。
- SQL column。
- SQL expression 引用字段。
- Constant value。
- Pattern 等表示。

当上述查询结构全部不存在时，回退到两端 ClassMap 的相等检查。

其余情况下，属性名与端点业务身份未必是主要 equality 条件。

另外，当前实现的 condition-only 属性在 equality 与 hash 上存在需要特别测试的不一致风险。`hash_by_edge_query` 没有直接把 condition 放进其主要哈希部分。

### 影响

一个物理查询表达正确但业务角色名称错误的属性，可能依然获得较高 mapping 分数。

相反，一个执行等价但 mapping 表达形式不同的对象，也可能得不到完整分数。

因此建议同时报告：

1. 官方 Mapping-based C/R/A F1。
2. 官方 Name-based C/R/A F1。
3. 有数据时的关系输出 multiset 或 extent 一致性。
4. 身份、角色及守卫条件的行为测试。
5. 不能在无实例数据上执行的测试范围。

`B/burr_harness.py:203–246` 的宏平均为：

\[
MacroF1=\frac{F1_C+F1_R+F1_A}{3}.
\]

论文至少要同时报告 Micro-54、37 个关系非空场景，以及 Real-4 单库结果。

---

# 14. 如何加入新的 WitnessGraph 实验臂，同时不修改已有基线？

## 14.1 直接在原 harness 中添加名字不可行

现有实现具有固定白名单。

| 位置 | 限制 |
|---|---|
| `B/ob_harness.py:408–420` | 固定 C/O/E |
| `B/ob_harness.py:434–453` | 固定 method/model 和目录映射 |
| `B/burr_harness.py:629–653` | 固定 C/O/E，先筛选再生成 opaque unit |
| `B/dabstep_harness.py:47–59` | 固定四个实验臂和七个 context 文件 |
| `B/dabstep_harness.py:299–316` | 固定 artifact type |
| `B/dabstep_harness.py:335–345` | 检查模型、数据路径和输出目录 |
| `B/common.py:38–67` | 输出目录必须属于原项目 |
| `B/common.py:99–120` | `read_records` 采用 `rb+`，可能修复尾部记录 |

因此不要：

- monkey-patch 原来的白名单。
- 修改旧 runner。
- 将新方法伪装成 C、O、E。
- 调用可能修改旧文件的读取辅助函数。
- 让新方法继续写入旧运行目录。

### 推荐方案

创建完全独立的实验 runner 和 adapter。

```text
wg_experiments/
    ob_runner
    burr_runner
    dabstep_runner
    compare
    manifests
```

它们只复现必要的调用协议，并在自己的实验目录中产生结果。

本次仅提出设计，不创建这些文件。

---

## 14.2 OB 接入

按照 `B/ob_harness.py:355–375,434–453` 的规范，生成独立 T1 root。

```text
runs/
  witnessgraph-qwen27b/
    <dataset>-<unit>/
      eob/
  witnessgraph-l0/
    <dataset>-<unit>/
      eob/

summary.csv
```

`summary.csv` 保持：

```text
method
model
dataset
unit
status
audit_clean
eob_dir
check_eob
```

通过相同的：

- Ossie validator。
- `check_eob.py`。
- 官方 T1 scorer。
- 11-metric report。

正式评分需要在未来经授权的、与构建器隔离的评测流程中完成。

---

## 14.3 Burr 接入

当前 `B/burr_harness.py:637–654` 在进行场景筛选之后重新编号 opaque units。

这意味着 Dev Slice 和 Full Run 中的 `unit_000` 不一定代表同一个物理数据库。

建议：

- 使用与基准一致的匿名输入。
- 额外维护与物理内容 hash 绑定的稳定内部 ID。
- 构建器不可见场景目录中的类别名。
- Schema 与 CSV 的输入内容和限制与基线一致。
- 不允许模型访问 GT、原始场景路径和 evaluator metadata。

同时需要注意：

`M/mapping/JsonMapping.py:53–61` 会创建 `output.ttl`。

`M/mapping/D2RQMapping.py:16–24` 会创建 `temp_mapping_file.ttl`，并调用 wandb 接口。

因此回读验证和正式评分都必须在隔离的工作目录中执行，并使用与基线一致的无外发配置。

不能并发地让多个场景共享同一个 cwd。

---

## 14.4 DABstep 接入

独立创建：

```text
witnessgraph_l0
witnessgraph_27b
```

两个原生建图 artifact。

对应 solver 执行：

```text
CatalogLayer(WitnessGraphLayer)
run_react_task(..., arm="rigor_py")
```

保持已验证的协议。

还需维护七个原始 context 文件的精确白名单、Open-200 评测隔离和计算结果状态保护。

新 runner 的 revision hash 应比当前 `B/dabstep_harness.py:355–383` 更完整：

```text
builder_version
compiler_version
IR_schema_version
catalog_version
retriever_version
solver_version
model_config
artifact_hash
data_hash
budget_config
```

防止在检索器或执行策略变化后错误复用旧结果。

---

# 15. Q8-A｜推荐最终 ContractIR 和工程模块 DAG

## 15.1 设计目标

推荐将核心 IR 控制在约 10–12 个主要数据结构。

不要为每一种 benchmark 格式单独构造一套平行本体对象。

更不要将所有东西都实现成一个没有类型约束的通用 `Node(properties: dict)`。

---

## 15.2 推荐核心对象

以下为数据模型规格，并非本次创建的代码。

| 对象 | 主要字段 |
|---|---|
| `SourceRef` | id, kind, path, content_hash, locator, completeness |
| `FieldRef` | id, source, physical_name, logical_name, type, lineage |
| `Expr` | op, args, logical_type, unit, null_policy |
| `View` | id, inputs, relational_expr, fields, grain, source_refs |
| `Identity` | id, concept, key_exprs, namespace, membership_guard |
| `Concept` | id, name, kind, mappings, parents |
| `RelationContract` | id, role_bindings, source_view, join_expr, participation, multiplicity |
| `MetricContract` | id, expr, input_scope, grain, reducer, parameters, rounding |
| `Constraint` | id, scope, predicate, severity, applicability |
| `Evidence` | id, source_location, test, result, coverage, support, counterexamples |
| `Decision` | slot, selected, alternatives, evidence_ids, state, param_policy |
| `Snapshot` | id, graph_version, dependencies, validation_results, target_digests |

### 几个必须独立的字段

#### 身份与粒度

```text
View.grain
Identity.key_exprs
```

#### 匹配与归约

```text
RelationContract.multiplicity
MetricContract.reducer
```

#### 物理来源与业务角色

```text
FieldRef.source
RelationContract.role_bindings
```

#### 规范与推断

```text
Evidence.state
Decision.state
```

#### 原生表达和目标表达

```text
Native IR
Target Projection
Projection Loss
```

任何一个目标表达能力不足，都不应该直接污染原生事实记录。

---

## 15.3 推荐模块边界

```text
witnessgraph/
│
├── ir/
│   ├── types
│   ├── expressions
│   └── graph
│
├── sources/
│   ├── registry
│   ├── readers
│   ├── reconstruction
│   └── families
│
├── discovery/
│   ├── profiles
│   ├── keys
│   ├── joins
│   ├── entities
│   └── contracts
│
├── verification/
│   ├── obligations
│   ├── counterexamples
│   ├── indexes
│   └── execution
│
├── synthesis/
│   ├── candidates
│   ├── selection
│   └── consistency
│
├── semantic/
│   ├── evidence_packets
│   ├── microtasks
│   └── review
│
├── compiler/
│   ├── ossie
│   ├── burr
│   ├── catalog
│   └── validation
│
├── runtime/
│   ├── index
│   ├── closure
│   └── rendering
│
└── build/
    ├── scheduler
    ├── snapshots
    └── telemetry
```

Benchmark 的输入挂载和正式评分放在独立的实验层。

核心 discovery、verification、synthesis 模块不允许依赖具体 benchmark 名称、问题 ID 或评分代码。

---

## 15.4 构建 DAG

```text
                  Source Registry
                         │
                         ▼
               Physical Reconstruction
                         │
                         ▼
                File Family Folding
                         │
                         ▼
               Deterministic Profiles
                         │
             ┌───────────┼────────────┐
             ▼           ▼            ▼
        Key / FD       Join       Document &
        Discovery    Candidates    Type Signals
             │           │            │
             └───────────┼────────────┘
                         ▼
                L0 Candidate Graph
                         │
                         ▼
               L0 Verified Snapshot
                         │
             ┌───────────┼────────────┐
             ▼           ▼            ▼
         Entity L1     Role L1     Contract L1
             │           │            │
             └───────────┼────────────┘
                         ▼
              Joint Candidate Selection
                         │
                         ▼
               Shared Verification
                         │
              ┌──────────┴──────────┐
              ▼                     ▼
        Conflict / Unknown       Verified
              │                     │
        L2 Local Review             │
              │                     │
              └──────► Re-select ───┘
                         │
                         ▼
               Immutable ContractIR
                         │
            ┌────────────┼────────────┐
            ▼            ▼            ▼
         OB Compiler  Burr Compiler  Catalog
```

其中每一次选择状态都允许产生新的合法快照。

模型响应不直接修改当前已发布的图。

---

## 15.5 增量提交的精确语义

设：

\[
S_0,S_1,\ldots,S_t
\]

为当前已经通过验证的快照。

模型或 L0 算法只提出补丁：

\[
\Delta_t.
\]

产生临时候选：

\[
S'=Apply(S_t,\Delta_t).
\]

执行：

\[
Validate(S')
\]

并且检查全部受影响的依赖。

若通过：

\[
S_{t+1}=Commit(S').
\]

否则：

\[
S_{t+1}=S_t.
\]

### 必须支持三种提交粒度

1. 原生 IR 局部验证。
2. 目标投影验证。
3. 完整正式发布。

不需要每一次微小更新都重新运行昂贵的全量 validator。

可采用：

- 每次更新执行内存级引用、类型和局部一致性检查。
- 每批重要结构变更触发目标编译与验证。
- 达到时间窗口阈值之前强制生成完整合法快照。
- 关键实体或身份变更使依赖边、指标与证据失效。
- 发布采用独立 staging 和原子替换。

建议首次合法 L0 快照预留总构建预算的前 10%–20%。

同时保留正式发布所需的尾部资源。

`A:389–412` 中 23 个 `budget → no_output` 单元合计存在 1,097 条已接受 claims，其中 16 个单元实际已有 accepted claims。这正是增量提交必须解决的工程问题。

---

## 15.6 不要过度工程化

以下组件建议从 v1 删除或暂缓：

| 组件 | 处理意见 | 理由 |
|---|---|---|
| 完整在线多世界枚举 | DROP | 成本高，难以与当前协议公平比较 |
| 任意 SQL 程序合成 | SIMPLIFY | 先支持有限、类型安全的 DSL |
| 全局一次性巨大 LLM 调用 | DROP | 已有上下文溢出证据 |
| LLM 自主 Bash/ReAct 建图 | DROP | 与模型弱点直接冲突 |
| 所有关系默认 Zeta | REPLACE | 按查询与候选规模选择执行路径 |
| 所有候选进入全局 ILP | SIMPLIFY | 先分解冲突连通分量，再局部精确求解 |
| 每次修改后全湖重新验证 | REPLACE | 增量依赖失效与局部重放 |
| M6 自动反馈迁移 | v1.5 | 需要额外独立训练及泛化协议 |
| Frontier 自动升级 | v1.5 / 独立对照 | 容易影响算法收益归因 |
| 静态 compact prompt 主叙事 | DROP | 12/13 已有负向或不稳定证据 |

来源基础包括 `P:239–261,1957–2057,2172–2233` 与 `H:116–137`。

---

# 16. Q8-B｜重新设计 E0–E6 实验阶梯

## 16.1 原始实验阶梯的混杂因素

原方案 `H:139–151` 具有良好的方向，但仍存在几个问题。

### E0 引入的不仅是编译器

S1–S4 同时包含：

- 类型化编译。
- 增量提交。
- 文件折叠。
- 预算和分区。

这些机制会改变候选空间和实际建图能力。

如果 E0 一次引入全部机制，最终无法判断收益来自哪里。

### E1–E4 并不独立

例如：

- Entity induction 改变连接端点。
- Conditional induction 改变实体成员资格。
- MetricContract 可能要求新的中间实体。
- 复合键发现改变身份和聚合粒度。

简单的累加消融只能测量某种实现顺序下的边际收益。

### E5 同时改变内容与交付

如果依赖闭合版本额外返回 SQL 模板、阶段提示和更多字段，就不能把全部收益归因于 closure。

### E6 容易把模型能力变化与算法能力混淆

如果同时更换模型、调用预算和工具行为，无法建立有效的容量对照。

---

## 16.2 建议的正式实验矩阵

### Control A：原始基线

保留既有：

```text
C
O
E
D
```

主结果和原始有效率。

### E0：Compilation-Only Control

固定原始模型的语义对象。

允许：

- XSD IRI 规范化。
- 唯一可确定物理表的列限定。
- 原始存在等式的保真解析。
- YAML/JSON/Turtle 转义。
- 合法字段类型映射。
- 明确的引用修复。

禁止：

- 新发现实体。
- 新增原始模型不存在的业务关系。
- 新增原始公式。
- 根据目标答案修复含义。
- 通过 27B 重新发明丢失的业务定义。

对于无原始可恢复对象的情形，记录为不可恢复。

不能把 E0 的新建图结果混入 WG-L0。

### WG-L0：真正的确定性建图基线

独立建图。

```text
LLM calls = 0
LLM tokens = 0
```

包括：

- 完整物理推断。
- 通用结构规则。
- 数据验证。
- 基础契约。
- 相同编译与快照机制。

同时提供至少两个结构控制版本：

| 版本 | 能力 |
|---|---|
| L0-DM | 确定性直接映射、声明键与基本关系 |
| L0-Full | 增加数据 profiling、竞争结构候选、规则验证 |

这样才能判断模型究竟增加了多少结构能力，也能与 DET-V2 类已有工作形成可解释的关系。

### E1：Structural Witness Selection

固定：

- 输入数据。
- 物理恢复结果。
- 候选键与关系集合。
- 语义提案。
- 目标编译器。
- 计算资源上限。

比较：

| 对照 | 处理 |
|---|---|
| E1-off | 局部规则或名称与覆盖率排序 |
| E1-on | 联合唯一性、包含性、基数和冲突验证 |

主要指标：

- Composite key recovery。
- Join semantic F1。
- Join Precision / Recall。
- Cardinality exactness。
- 候选排除数量与错误排除率。

### E2：Entity Identity Induction

保持候选物理来源、基本字段和预生成提案一致。

比较：

- 每表一个实体的基础解释。
- 多身份、多映射和实体属性束联合选择。

重点：

- `normalized` 类案例。
- 宽表隐式实体。
- 跨表同概念。
- schema-only 与有实例数据分层。
- 过度实体化 FP。

### E3：Conditional and Hierarchical Induction

固定候选实体与列、候选 guard 和局部语义提案。

比较：

- 无条件角色解释。
- 基于完整 guard 的成员资格、继承与条件映射。

重点：

- 条件 predicate 的真实精确率。
- 条件映射 F1。
- 层次 closure F1。
- 单表 discriminator。
- 角色身份重复和不合理子类数量。

### E4：Executable Contracts

固定输入文档、物理映射、候选关系与原始证据。

比较：

| 版本 | 交付方式 |
|---|---|
| E4a | 语义文本或普通字段说明 |
| E4b | 类型化 AST，无共享一致性检查 |
| E4c | AST + 唯一规范定义 + 执行与冲突验证 |
| E4d | E4c + 不确定语义保留与可覆写参数 |

主要指标：

- 规则表达正确率。
- 单位与分母正确率。
- OB constraint syntax/validity/coverage。
- 规则适用性集合一致度。
- 边界行为测试。
- 跨表达一致性。
- 下游静态与交易关联问题准确率。

### E5：Dependency-Closed Delivery

固定：

- 完全相同且 hash 一致的 ContractIR。
- 相同底座模型。
- 工具接口。
- 轮数与 token 上限。
- 计费和计时方式。

执行前述 R0–R5 检索实验。

### E6：Backbone Capacity Control

拆成三个独立对照。

| 组 | Builder | Solver |
|---|---|---|
| E6a | 固定 27B | 更强 solver |
| E6b | 更强 builder | 固定 27B |
| E6c | 更强 builder | 更强 solver |

在协议及额度允许时单独执行。

WitnessGraph 主论文的算法结论必须首先由免费 27B 实验支持，不依赖未来一定可以获得额外模型服务。

本次没有调用任何额外服务。

---

## 16.3 加入必要的交互消融

对于 E1–E4，建议先在 Dev Slice 上运行：

\[
2^4=16
\]

种功能组合。

以固定候选池和固定语义提案为基础，分别开启或关闭相应验证与选择机制。

例如：

\[
\Delta_{12}
=
Y_{11}-Y_{10}-Y_{01}+Y_{00}.
\]

其中 \(\Delta_{12}\) 表示结构验证与身份归纳的交互效应。

这一设计可以回答：

- 身份发现是否必须依赖复合键验证。
- 条件映射是否因实体候选质量不足而失效。
- 契约验证是否只在完整关系结构上产生收益。

对于需要新增候选生成方式的版本，另设 `generation-on/off` 对照，避免将候选召回的提升全部归因于选择器。

### 不必一开始就对全部 99+58+200 实施全因子实验

在 Dev Slice 上使用完整或部分因子设计。

确认关键交互后，再将重要配置扩展到全量。

---

## 16.4 M4 的性能实验必须与质量消融分离

固定相同输入、候选集合和最终视图语义。

比较：

| 执行器 | 目的 |
|---|---|
| Naive SQL | 基础复杂度参照 |
| 优化分组 SQL | 强系统基线 |
| PLI / Frequency Index | 结构验证 |
| Signature grouping | 行级等价类压缩 |
| Bitmap | 稀疏候选验证 |
| Zeta | 密集子集验证 |
| Adaptive | 自动执行路径选择 |

必须同时检查：

- 所有支持范围内的计数结果一致。
- 匹配身份 multiset 一致。
- NULL 行为一致。
- 近似统计不会替代最终精确验证。
- 压缩后的业务结果与逐行重放一致。

同时报告：

\[
Speedup_{\mathrm{verification}},
\]

\[
Speedup_{\mathrm{end-to-end}},
\]

\[
PeakMemory,
\]

\[
CandidateThroughput.
\]

如果 M4 只能加速非常小的验证占比，最终贡献应诚实降级为工程实现细节。

---

# 17. Dev Slice 与 Go/No-Go 门槛

## 17.1 不建议直接开始全部 1,271 项重新运行

单个新方法的完整主分评测规模为：

\[
99+58+200=357.
\]

两条新增方法：

```text
witnessgraph_l0
witnessgraph_27b
```

对应：

\[
357\times2=714
\]

项主要评测结果。

这里 DABstep 仍各自只构建一次离线语义层。

原 1,271 项是历史多实验臂运行账本。是否需要重跑取决于协议变化、可复现性要求和新的消融设计。

不要将重新得到 1,271 条记录当成首阶段完成标准。

---

## 17.2 推荐 Dev Slice

### OB

建议 18 个湖。

| 来源 | 数量 | 覆盖重点 |
|---|---:|---|
| BI | 8 | 小、中、大、多 sheet、宽表、派生字段 |
| FDA | 4 | 复合键、角色歧义、结构化列 |
| Krama | 6 | 全部复杂物理格式和文件组织 |

由于 Krama 只有 6 个单元且来源权重很大，早期全部检查有意义。

但必须明确这些单元属于已经观察的开发样本。

### Burr

推荐 20 个开发场景。

- 16 个 Micro，覆盖桥表、复合键、自连接、条件、继承、同表实体和横向分表。
- 全部 4 个 Real-world。

选择由评测清单决定。

构建器拿到的仍然只有匿名化 schema 与规范允许的数据。

### DABstep

建议两个阶段：

1. 固定的公开开发子集，约 60–80 题，覆盖所有已知主要任务族。
2. 完整 Open-200 配对回归。

建图过程始终禁止看到问题与答案。

已被研究团队观察过的 Open-200 只支持开发与回归结论。独立泛化必须使用新的数据湖、独立生成的业务契约测试数据或未来获得授权的独立盲评任务。

### 独立合成验证集

建议额外创建至少 100 个通用的小型关系及规则行为测试。

其价值非常高，因为可以精确知道构造语义，并且不会受到目标 benchmark 表达习惯的限制。

| 测试族 | 最低数量 |
|---|---:|
| UCC / 复合键 / IND | 15 |
| 可空、部分参与与外连接 | 10 |
| Bridge、三元关系、共享身份 | 15 |
| 字段束与近似 FD | 10 |
| Discriminator 与角色 | 10 |
| 分区重叠及版本 | 10 |
| Wildcard、数组、范围边界 | 15 |
| 月度窗口、比率和归约 | 15 |

应包含名称随机化、列顺序打乱、无数据行、技术 ID、大量重复值和故意制造的反例。

---

## 17.3 第一阶段，工程底座的硬门槛

| 指标 | Go | No-Go |
|---|---|---|
| OB 三文件 Schema 验证 | Dev 18/18 | 任一可复现的格式错误 |
| Burr 完整目标回读 | Dev 20/20 | 任一受支持表达出现解析失败 |
| 物理来源清单 | 全部有记录 | 存在静默漏文件 |
| DDL 主外键登记 | 全部声明进入 registry | 复合 FK 丢失组成列 |
| 增量快照 | 模拟超时后保留合法产物 | 后期失败破坏早期快照 |
| 核心引用完整性 | 零悬空引用 | 任一已提交对象指向未知来源 |
| 合成语义测试 | 受支持范围全部通过 | 存在错误但仍标为 verified |
| 任务隔离 | 零违规 | 任何一次构建器读取未授权材料 |

这里的 100% 是验收条件。

没有任何理由在编译器仍然能够静默删除条件或生成不合法的数据类型时，开始大规模模型建图。

---

## 17.4 第二阶段，结构算法门槛

以下数值是建议的预注册目标。

| 能力 | 最低里程碑 |
|---|---|
| 声明主键与复合 FK 保留 | 100% 进入原生 IR |
| Superstore 类型连接 | 自动恢复所有有足够证据的完整复合维度关系 |
| Genes 类型角色选择 | 两个来源角色均选择正确身份粒度 |
| 年份宽表 | 不生成每年度一条虚假关系 |
| Same-row | 无任何不存在的物理来源 |
| Reflexive | 保留真实自引用，零无意义同列自连接 |
| 桥表 | 在独立测试上显著优于全部折叠、全部实体化 |
| Schema-only | 所有缺失实例证据均明确记录 |
| 条件判别 | 支持范围内合成 guard 行为准确率 ≥95% |
| 反例验证 | 声称精确的检查零可复现漏检 |

若这些基础条件达不到，应该暂停 L2 微调，优先修复 IR、候选空间及验证器。

---

## 17.5 第三阶段，CI-2 / CI-3 门槛

| 指标 | 建议 Go 目标 |
|---|---:|
| 所有正式契约的依赖引用完整率 | 100% |
| 正式已承诺语义之间的已知冲突 | 0 |
| 合成规则行为测试 | ≥95%，严格支持的原语要求全通过 |
| 实际 Resolve P50 字符数 | ≤8,000 |
| 实际 Resolve P95 字符数 | ≤16,000 |
| CatalogLayer 超限截断率 | 0 |
| DABstep 复杂 41 题触顶率 | 从历史 100% 降至 ≤70% |
| DABstep 复杂 41 题正确数 | 至少 8 题作为早期价值信号 |
| 23 道 total fee | 至少 5 题自动端到端正确 |
| Easy 任务 | 不出现明显退化 |
| Solver 预算 | 不超过预注册相同上限 |

复杂题在过去全部失败，因此 8/41 已经是值得进一步研究的信号。

但必须由零问题建图自动产生，不能使用事后重构规则替代发现机制。

---

# 18. 全量性能目标与风险评估

## 18.1 OB-99

历史最佳主分是 E 的 .22580。

C 在共同成功的中小规模 42 湖上达到约 .537，但这不是全量合理预测值。

建议分层目标：

| 指标 | 历史参考 | WG-L0 规划 | WG-27B 基础目标 | 强结果目标 |
|---|---:|---:|---:|---:|
| 合法交付 | E 97/99 | 99/99 | 99/99 | 99/99 |
| 主 Objective | .226 | .20–.30 | **.32–.40** | **≥.45** |
| BI | .284 | .25–.35 | .40–.50 | ≥.55 |
| FDA | .378 | .35–.50 | .50–.65 | ≥.65 |
| Krama | .052 | .05–.15 | .12–.25 | ≥.30 |
| Grain | .549 | .55–.70 | .65–.80 | ≥.80 |
| Semantic Join | .319 | .35–.48 | .45–.60 | ≥.60 |
| Attribute semantics | .203 | .08–.20 | .25–.40 | ≥.45 |
| Metrics | .180 | .08–.20 | .25–.40 | ≥.45 |
| Conditional mapping | .017 | .01–.06 | .08–.18 | ≥.20 |
| Relations | .222 | .20–.32 | .30–.45 | ≥.45 |
| Hierarchy | .153 | .08–.18 | .18–.30 | ≥.35 |
| Constraints | .125 | .08–.20 | .20–.35 | ≥.40 |

这些是研究目标和风险范围，未经过 WitnessGraph 实测。

不同分项范围不是一个按比例统一推导的预测模型。

### 我的真实判断

- 突破 .30 有合理的工程和结构依据。
- .35 以上需要属性语义、概念绑定、关系和基础契约同时改善。
- .40 以上需要在 Krama 上取得实际物理恢复和语义建模突破。
- .50 以上将是非常有价值的结果，当前不能将其设为理所当然的实现交付值。

不建议延续 12/13 针对其他数据规模设想的 .60 起步目标。

---

## 18.2 Burr-58

### Micro

| 指标 | 历史参考 | WG-L0 | WG-27B 基础目标 | 强结果 |
|---|---:|---:|---:|---:|
| Micro Macro F1 | O .7192 / 修复 C .7180 | .68–.77 | **.77–.84** | ≥.85 |
| Class F1 | O .775 左右 | .75–.85 | .82–.90 | ≥.90 |
| Attribute F1 | O .821 左右 | .78–.88 | .84–.92 | ≥.92 |
| Relation F1，全 54 | O .5617 | .50–.65 | .65–.76 | ≥.78 |
| Relation F1，37 正样本 | C .4524 | .40–.55 | **.58–.70** | ≥.72 |

实际历史口径参考 `H:38–46`、`A:982–1006,1063–1096`。

最有价值的里程碑是 37 个关系正样本上的提升。

对于这些样本，如果 WG-L0 已经超过现有基线，而 27B 没有明显增加，则应将主要研究贡献定位于数据结构与验证算法。

### Real-world

| 数据库 | 现有重要参考 | WG-27B 基础目标 | 强结果 |
|---|---:|---:|---:|
| ISWC | C .5486 | .55–.67 | ≥.70 |
| RBA | 修复 C .1479 | .17–.26 | ≥.30 |
| Mondial | 修复 C .5018 | .50–.65 | ≥.68 |
| NPD | 本地三臂均 0 | .45–.65 | ≥.70 |
| Real-4 Macro | 修复 C .2996 | **.42–.55** | ≥.58 |

NPD 的外部对照十分重要。

Hamilton Table 2 给出：

- Ontop `.85/.85/.48`。
- Hamilton `.82/.76/.47`。

来源：[Hamilton，Table 2](https://www.vldb.org/pvldb/vol19/p5203-laskowski.pdf)。

不同版本、打包输入、评分环境不能直接等同，但这至少说明 NPD 存在很强的确定性结构基础。

若 WitnessGraph 在 NPD 上仅从零提高到 .20，同时在 ISWC 和 Mondial 上没有明显提升，论文不能宣称已经解决大规模关系结构归纳。

RBA 的目标更应保守。数据缺失使它特别容易出现通过模仿目标约定获得虚假提升的风险。

---

## 18.3 DABstep Open-200

历史结果：

| 方法 | Official | Audited-Ext |
|---|---:|---:|
| C | 38.0% | 37.5% |
| O | 28.0% | 27.5% |
| E | 41.0% | 41.5% |
| D | 27.5% | 28.5% |

来源：`A:1940–1951`。

建议的自动模式目标：

| 配置 | Audited-Ext 规划目标 |
|---|---:|
| WG-L0 + 原求解器 | 30%–40% |
| WG-27B + 普通检索 | 38%–46% |
| WG-27B + 契约与依赖闭合 | **46%–55%** |
| 同图 + SQL 模板增强 | 50%–60% |
| 额外专家知识模式 | 单独报告，不进入自动模式主结论 |

### 为什么没有建议直接瞄准 70%–80%？

因为历史 57/57 的规则重构具有事后诊断属性。

57 道中 E 已答对 19 道。

即便剩下 38 道全部被恢复，其他问题不变：

\[
\frac{83+38}{200}=60.5\%.
\]

这只是一组局部反事实计算。

系统可能同时改善其他问题，也可能使部分原先正确的问题退化。

另外，`A:2455–2532` 已经揭示归约歧义、输出格式和自然周期范围等多个不同问题。

仅解决手续费匹配仍不等于解决全部 200 个问题。

### 统计显著性要求

`A:2014–2031` 中：

| 对照 | 题级 McNemar p | 9 个 family 整组翻转 p |
|---|---:|---:|
| E−O | .000128 | .125 |
| E−D | .000222 | .250 |

任务级显著性在族级比较下明显减弱。

因此 WitnessGraph 的正式评测应同时提供：

- 题级准确率。
- 题级配对差异。
- 9 个 family 的宏平均。
- Family-level permutation 或 sign-flip。
- 复杂任务族的分项改善。
- Leave-one-family-out 敏感性。
- 至少有限次数的重复运行。

如果全部收益集中于一个收费规则模板族，应该准确描述其适用范围。

---

# 19. 风险矩阵

| 风险 | 概率 | 影响 | 检测方法 | 首选缓解措施 |
|---|---|---|---|---|
| RBA 无实例证据 | 确定存在 | 极高 | 数据行与来源完整性检查 | Schema-only 模式、显式 abstain |
| 宽表实体过度拆分 | 高 | 高 | 属性束纯度、实体 FP、角色冲突 | 竞争结构、分解复杂度惩罚 |
| 将实例 UCC 当业务身份 | 高 | 高 | 新分区、重复身份及反例测试 | 身份与 grain 分离 |
| 缺少真正正见证 | 高 | 极高 | 正见证来源与覆盖审计 | 分层参与性、软参考、未决状态 |
| 共享验证的候选爆炸 | 高 | 高 | 候选数、峰值内存、执行时间 | 签名压缩、局部搜索、自适应执行 |
| 文件折叠错误 | 高 | 极高 | 文件清单、读取行数、重叠比例 | 物理视图与事件视图分离 |
| 跨簇关系丢失 | 中高 | 高 | Boundary ledger 完整性 | 接口复制、全局关系任务 |
| 条件在目标编译时静默丢失 | 已证实 | 极高 | AST 往返与行为比较 | 目标能力白名单 |
| 无依据的业务公式 | 高 | 极高 | 原始来源追踪、候选敏感性 | 明确 assumption、严格模式 |
| 完整依赖仍无法执行 | 中高 | 高 | E5 声明式与模板对照 | 阶段契约、参数化视图 |
| 评分器与实际语义不一致 | 已证实 | 高 | 额外行为与 extent 评测 | 双轨指标 |
| 27B 反复自我确认 | 中高 | 中高 | 独立证据数量统计 | 有新增证据才触发 L2 |
| 预算耗尽导致零产物 | 已证实 | 极高 | 故障注入 | 最早合法快照和事务提交 |
| 已观察开放题带来的开发过拟合 | 高 | 极高 | 新湖、新模板、随机改名 | 严格区分诊断与泛化 |

---

# 20. 最终建议的八项架构改造

| 优先级 | 当前方案 | 最终意见 |
|---|---|---|
| P0 | ContractIR 主要表示语义图对象 | **REPLACE** 为具有关系程序、业务身份、粒度、条件与来源的视图 IR |
| P0 | M3 最小正负见证谓词合成 | **GENERALIZE** 为竞争视图联合选择及反例驱动约束生成 |
| P0 | 无正见证时采用相对覆盖率 | **REPLACE** 为条件参与性、独立参考下界、多匹配保持、未决状态 |
| P0 | M4 默认位掩码与 Zeta | **REPLACE** 为频率索引、签名压缩、位图及 Zeta 的自适应执行器 |
| P0 | 通过实体 FD 分解统一处理所有宽表 | **SPLIT** 为 Schema-only、Instance-supported、Document-grounded 三种证据模式 |
| P0 | 将相同 schema 文件直接逻辑归并 | **REPLACE** 为来源族、物理 bag view、事件身份及重复策略分离 |
| P1 | 多个模块各自表达规则与公式 | **REPLACE** 为单一类型化计算定义，其他对象通过引用和编译产生 |
| P1 | CI-3、M6 同时作为主论文创新 | **SIMPLIFY** 为 CI-3 独立验证，M6 移至 v1.5 |

此外，我强烈建议将 **WG-L0 视为必须首先成功的完整产品版本**。

如果零模型版本无法稳定构建真实的物理骨架和合法的目标表示，继续增加语言模型探索深度只会掩盖系统边界的问题。

---

# 21. 哪些结果足以支撑 VLDB / SIGMOD 论文？

## 21.1 一篇约 12 页的论文应该讲什么

建议结构：

| 章节 | 内容 | 规划篇幅 |
|---|---|---:|
| Introduction | 三种基准共享的语义视图合成问题 | 1 页 |
| Problem Definition | 视图、证据、可辨识性、目标 | 1.5 页 |
| Joint Synthesis | 竞争候选、冲突传播、结构与契约选择 | 2.5 页 |
| Shared Verification | 共享索引、签名压缩、自适应执行 | 1.5 页 |
| System | 构建 DAG、编译、依赖闭合 | 1 页 |
| Evaluation | 三基准、强控制、消融、成本与行为 | 3.5 页 |
| Related Work / Limitations | 边界与已有研究 | 1 页 |

M6、复杂反馈迁移、多世界在线执行和 Frontier 自动升级可以放到后续工作。

---

## 21.2 三条值得写进论文并接受证伪的研究假设

### H1：联合见证约束能改善结构选择

> 在相同候选池、语言模型、编译器和预算下，联合验证业务身份、参与性与基数，比独立的局部结构评分具有更高的关系精度和召回率。

需要由 OB 和 Burr 同时支撑。

### H2：共享验证可以扩大可验证结构空间

> 在相同计算预算下，利用候选依赖与谓词等价类共享物理验证，能够减少重复计算，允许系统验证更多具有竞争关系的语义程序。

需要在真实数据上同时展示时间、内存、候选数量和最终质量。

### H3：执行契约的依赖闭合可以降低下游计算错误

> 在相同求解器和信息预算下，完整表达指标依赖、输入范围、匹配策略和阶段约束，可以降低语义遗漏与不一致执行。

需要 DABstep 的固定图检索消融，最好再增加 OB T2 中针对多表、多步骤分析的独立对照。

如果 H3 最终只在提供完整代码模板后得到支持，论文应缩小其主张。

---

## 21.3 最关键的拒稿防御

### Reviewer 质疑 A

**“你只是组合现有算法。”**

最有效的回答应来自：

- 跨身份、关系和聚合的联合冲突。
- 相同反例索引支持多类推断。
- 约束传播比局部贪心产生独立收益。
- 对可辨识与不可辨识语义明确区分。

没有实验支持这些性质时，不能靠命名解决新颖性问题。

### Reviewer 质疑 B

**“你的覆盖率优化只是选择更宽松的关系。”**

需要展示：

- 可选参与和强制参与的区分。
- 零匹配与多匹配同时存在的真实案例。
- 独立正见证来源。
- 反例与匹配身份保持。
- 无证据时拒绝确定解释的能力。

### Reviewer 质疑 C

**“你已经研究过 DABstep 答案，如何保证算法没有硬编码？”**

必须提供：

- 构建器的输入白名单。
- 候选生成器与操作符的通用定义。
- 业务常量的来源定位。
- 不同 benchmark 共享的程序与验证模块。
- 独立改名与数值变异测试。
- 新业务规则湖上的分布外验证。
- 自动和专家增强两种完整实验结果。

### Reviewer 质疑 D

**“你的分数只是利用评分器缺陷。”**

必须提供：

- 官方分数。
- 真实视图行为。
- 映射往返保真度。
- 异常语义反例。
- 无目标答案参与的独立验证。
- 结构与业务语义损失清单。

---

# 22. 最终结论与实施顺序

我建议 WitnessGraph v1 近期严格遵循以下顺序。

## Phase 0｜冻结设计协议

首先冻结：

- `ContractIR` 的业务身份与记录粒度定义。
- 证据状态及完整性范围。
- 支持的关系和业务表达语法。
- 合法快照提交条件。
- 候选生成、选择与验证的模块接口。
- E0–E6 实验协议。
- Dev Slice 与独立行为测试集规格。

## Phase 1｜只实现确定性基础

顺序应为：

1. Source Registry。
2. 物理数据恢复与文件折叠。
3. Typed IR。
4. 三 target 的最小编译与往返验证。
5. WG-L0 合法初始快照。
6. UCC、FD、复合连接与精确基数。
7. 基础关系拓扑与行为测试。

完成后第一次评价 WG-L0。

## Phase 2｜实现真正的核心联合算法

1. 有限视图候选。
2. 竞争身份与关联结构。
3. 正负见证与条件参与性。
4. 反例生成。
5. 冲突传播与局部联合选择。
6. 签名压缩与共享验证。
7. 明确的未决语义对象。

此阶段优先使用合成数据和公开物理输入进行算法行为验证。

## Phase 3｜引入 27B

1. L1 微任务。
2. 原始文档与公式提案。
3. 局部实体语义判断。
4. 条件类型与角色判断。
5. L2 风险复核。
6. 所有提案通过 L0 验证门。

## Phase 4｜依赖闭合交付与正式实验

1. 固定 ContractIR。
2. 比较普通与闭合检索。
3. 验证阶段检查条件。
4. 单独评估 SQL 模板增强。
5. Dev Slice 达标后运行全量。
6. 最后开展独立泛化及可选的模型容量对照。

---

## 最后判断

12/13 的设计没有必要推翻。

它最需要改变的是**算法中心、正确性边界和论文贡献的组织方式**。

目前最值得保留的部分包括：

- 无问题的离线建图。
- 可追踪的来源证据。
- 原始数据上的反例验证。
- 类型化的执行契约。
- 共享计算。
- 可检验的分析依赖。
- 合法的增量发布。

最应该放弃的假设包括：

- 数据可以决定所有本体语义。
- 最小谓词一定是完整业务规则。
- 最大覆盖率代表正确匹配。
- 唯一键等于实体身份。
- 同构文件一定是互斥分区。
- 通过官方 validator 就代表目标程序语义正确。
- 下游模型读到了完整信息就能稳定执行。
- 通过一次全量榜单提升就能证明算法具有普适性。

**我的建议是将 WitnessGraph 定义为一个能够知道自己验证了什么、没有验证什么、哪些解释仍然不可区分的关系语义合成系统。**

如果这个系统能够在相同的免费 27B 骨干下，同时做到：

- 在 OB 上提高复杂湖的交付质量和结构准确率。
- 在 Burr 上超过经过格式修复的强基线，尤其提高 37 个真实关系场景的分数。
- 在 DABstep 上通过离线自动形成的契约和公平交付减少实际执行错误。
- 在独立数据上证明联合验证的价值，并诚实报告不可辨识的边界。

那么它具备一条可信的 VLDB/SIGMOD 研究路线。

**现阶段最优先应冻结的是关系视图语义、见证适用范围、可辨识性、目标编译保真度和严格的因果消融设计。完成这五项，才值得开始第一行 `witnessgraph/` 核心代码。**