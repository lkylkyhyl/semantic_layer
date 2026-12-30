# WitnessGraph v1｜第二轮核心算法收敛与 Phase-0 冻结规格

**版本** `WG-SPEC-1.0`　**日期** 2026-12-15　**决议** `GO FOR PHASE 1`

> WitnessGraph 的核心科学问题可以收束为一句话。
>
> **给定有限的候选关系视图程序、物理数据和独立语义证据，通过共享执行产生联合反例，求解满足证据的最优视图集合，并计算其中哪些语义能够被当前证据唯一确定。**

正式保留两个算法。

| 论文算法 | 职责 | 科学贡献 |
|---|---|---|
| **Algorithm 1 — WitnessCEGIS** | 有限视图联合合成、反例传播、可辨识性 | H1 |
| **Algorithm 2 — AdaptiveWitnessVerify** | 跨候选共享验证、等价类压缩、结构化反例提取 | H2 |

`ContractIR` 是两个算法共享的程序表示。M1 是输入恢复层。27B 是受限候选生成器。三个 compiler 是目标投影。依赖闭合检索是独立的 H3 实验。

**v1 到此停止增加核心算法。**

---

## 0. 本轮实际核验与交付物

本轮已经在指定目录内建立了可复制的 Phase-0 规格包。

```text
witnessgraph_design_review_20261215/
└── phase0/
    ├── ir.py                 # 冻结 IR 类型
    ├── protocol.py           # 六种微任务的 JSON Schema 生成器
    ├── schemas.json          # 展开后的 12 份完整 JSON Schema
    ├── bind.py               # 局部 ID、引用与 DAG 顺序检查
    ├── reference.py          # 有限因子求解与 CEGIS 参考实现
    ├── oracle_checks.py      # 穷举与掩码差分验证
    ├── manifest.py           # 精确 Dev Slice
    ├── layout_probe.py       # 物理布局探针
    ├── layout.json           # 实测布局结果
    ├── adapter_smoke.py      # 三端合成接口冒烟检查
    └── check.py              # Schema、IR、manifest 检查
```

主要文件可以直接打开。

- [冻结 ContractIR](./phase0/ir.py)
- [可执行求解器参考规格](./phase0/reference.py)
- [完整 JSON Schemas](./phase0/schemas.json)
- [微任务引用检查](./phase0/bind.py)
- [Dev manifest](./phase0/manifest.py)
- [物理布局清单](./phase0/layout.json)
- [三端编译回读冒烟检查](./phase0/adapter_smoke.py)

### 0.1 本轮实测与未实测边界

| 检查 | 本轮结果 |
|---|---|
| Python | 3.12.13 |
| DuckDB / PyArrow | 2.0.1 / 26.0.1 |
| SciPy / NetworkX | 1.18.1 / 3.7 |
| jsonschema / rdflib | 4.26.0 / 7.6.0 |
| 六个 Krama 湖物理清单 | **1,742 文件，666,850,039 bytes** |
| BI / FDA 物理清单 | 868 CSV / 65 Parquet |
| 六种微任务、12 份 Schema | 全部通过 Draft 2020-12 元校验 |
| 有限域求解与 Backbone 对照穷举 | 128 组全部一致 |
| 反向求解阶段发现额外反例 | 29/128 组 |
| 稀疏掩码、Zeta、逐对谓词执行 | 128 组全部一致 |
| 25 条外围关系的合成 hub | 分治求解通过 |
| OB 合成三文件验证与两文件读取 | 通过 |
| Burr 合成复合身份、复合 join、双条件回读 | 通过 |
| CatalogLayer 字符截断边界 | 26,000 保留，26,001 截断 |

**这些是规格级验证。** 尚未实现完整的 WG-L0、生产级共享执行器、全量物理恢复器或三端生产编译器。上述测试不能计入下文要求的 100 个独立端到端行为测试。

### 0.2 本轮发现的两个必须进入 Day-1 的工程事实

**事实一，当前 Ossie validator 可以在跳过 SQL 验证后成功退出。**

本轮确认基线 Python 与 OB 专用 agent Python 都没有 `sqlglot`。实际合成验证输出包含：

```text
[SQL] Warning: sqlglot not installed, skipping SQL validation.
Validation PASSED: toy.semantic_model.yaml
```

因此增加独立的 DuckDB binding、执行与行为验证门。

**事实二，Burr 的 RDF datatype 与 D2RQ Python 对象不是同一个验证层。**

合成实验中正确的 `xsd:string` 三元组存在于 RDF Graph，回读后的 `Relation.datatype` 为 `None`。

因此 Burr 必须同时检查 RDF 三元组及 D2RQ 映射对象。仅对回读对象执行字段比较会误判 datatype 丢失。

### 0.3 只读与隔离声明

本轮所有新增文件均位于本设计目录。临时工作目录使用 `.tmp`。未修改既有仓库、运行目录、配置或评测代码。未访问封存任务、目标本体、Burr 目标映射。未调用模型推理服务。Dev ID 来自公开报告的标识及任务族信息，未使用答案选择开发子集。

---

# 1. 冻结统一数学模型

## 1.1 唯一程序表示

给定物理输入、规范及候选生成语法。

\[
\mathcal D=\{R_1,\ldots,R_n\},\qquad
\mathcal E=\{e_1,\ldots,e_m\},\qquad
\Gamma.
\]

每个候选对象统一表示为一个类型化关系视图。

\[
\boxed{
v=\langle Q,K,G,\phi,\mu,\tau,\pi\rangle
}
\]

| 分量 | 冻结语义 |
|---|---|
| \(Q\) | 有限关系代数 DAG |
| \(K\) | 业务身份表达式及 namespace |
| \(G\) | 输出记录粒度与 occurrence identity |
| \(\phi\) | 成员条件、适用条件或连接条件 |
| \(\mu\) | 参与性、匹配多重性、归约策略 |
| \(\tau\) | 类型、单位、空值、时间、舍入 |
| \(\pi\) | 物理锚点、依赖、证据和决策记录 |

核心不变量为：

\[
\boxed{K\text{ 与 }G\text{ 独立定义，允许 }K\ne G}
\]

二者也允许相等。

原始关系使用 bag semantics，每一个物理出现项具有稳定定位符。

\[
rid=(source,\ member,\ block,\ row,\ expansion)
\]

`rid` 用于保持重复项、行定位与验证。只有独立身份依据成立时才允许将其关联到业务身份。

### 三个目标的统一映射

| 目标 | \(Q\) | \(K\) | \(G\) |
|---|---|---|---|
| OB Dataset | SCAN/UNION/UNPIVOT | 可空 | 逻辑记录键 |
| OB Entity | PROJECT/FILTER | 实体键 | 来源记录身份 |
| Burr ClassMap | PROJECT/FILTER/JOIN | URI pattern | 来源出现项 |
| Burr PropertyBridge | JOIN/PROJECT | 两端身份 | 关系出现项 |
| DABstep applicability | FILTER/JOIN | 规则与事实身份 | 匹配对 |
| DABstep Metric | GROUP_BY | 分组身份 | 指标输出粒度 |

**算法主体不得读取 `benchmark_name`、`scenario_id`、数据集类别或评测题型。**

允许目标 adapter 提供目标能力描述、字段序列化规则和预注册决策效用。

---

## 1.2 唯一候选空间

给定冻结的有限候选集：

\[
\mathcal V=\Gamma(\mathcal D,\mathcal E).
\]

每个候选视图拥有激活变量。

\[
x_v\in\{0,1\}.
\]

每项竞争语义拥有有限域槽位。

\[
z_i\in D_i.
\]

所有槽位均可展开为 one-hot 整数变量。

\[
y_{ia}=\mathbf1[z_i=a],
\qquad
\sum_{a\in D_i}y_{ia}=1.
\]

依赖父候选的槽位增加 `OFF` 状态。

\[
y_{i,\mathrm{OFF}}=1-x_{\operatorname{owner}(i)}.
\]

`OFF` 表示父程序未激活。`UNRESOLVED` 表示父程序存在但语义尚未确定。不得混用。

### 冻结决策域

| Slot kind | 有限域 |
|---|---|
| `view_active` | OFF, ON |
| `entity_bundle` | SINGLE, 候选 bundle IDs |
| `identity` | 候选 key-expression IDs, UNRESOLVED |
| `concept_alignment` | DISTINCT, SAME_CONCEPT, UNRESOLVED |
| `entity_layout` | LOCAL, UNION_ALL, PK_INHERITANCE, GUARDED_SUBTYPE |
| `association` | COLLAPSE, REIFY, UNRESOLVED |
| `binding` | SAME_ROW, SELF_REFERENCE, DIRECT_JOIN, VIA_ASSOCIATION, GUARDED_CONSTANT |
| `join_key` | 有序列对组合 IDs |
| `endpoint_role` | 候选角色绑定 IDs |
| `cardinality` | UU, UN, NU, NN |
| `guard` | TRUE, 有锚点的 predicate IDs, UNRESOLVED |
| `participation` | REQUIRED, OPTIONAL, CONDITIONAL |
| `multiplicity` | AT_MOST_ONE, EXACTLY_ONE, ALL_MATCHES |
| `null_policy` | SQL3VL, WILDCARD, ERROR |
| `empty_collection_policy` | EMPTY_SET, WILDCARD, ERROR |
| `interval_boundary` | CC, CO, OC, OO |
| `ratio_denominator` | 有类型、有锚点的 denominator expression IDs |
| `multi_match_reducer` | KEEP_BAG, ERROR, 合法 aggregate expression IDs |
| `zero_denominator_policy` | NULL, ERROR, ZERO |
| `time_scope` | ROW, FULL_PERIOD, WINDOW |
| `filter_scope` | PRE_GROUP, POST_GROUP, OUTPUT |
| `deduplication` | NONE, EVENT_KEY |
| `rounding` | 有锚点的 rounding policy IDs |

每个与业务语义有关的域可以增加 `UNRESOLVED`。必须区分真实业务取值和未决输出。

具体生成规则是 `Γ` 的一部分，其版本和参数进入 manifest。

---

## 1.3 有限候选生成边界

v1 使用有限启发式生成，后续联合选择在该候选空间中精确进行。

| 项目 | v1 冻结值 |
|---|---:|
| 非声明 UCC 最大宽度 | 3 |
| 非声明复合 join 最大宽度 | 3 |
| 每来源进入组合键搜索的字段 | 24 |
| 每张表保留非声明 minimal UCC | 16 |
| 每个目标键、来源表保留 join 候选 | 8 |
| 每个字段束保留身份候选 | 4 |
| 每个竞争位置保留 bundle 候选 | 6 |
| 判别列候选最大非空 NDV | 32 |
| 单个规则族候选原子谓词数 | 32 |
| 单个模型微任务 AST 节点数 | 32 |

所有声明的 PK、UNIQUE、FK、CHECK、合法明确规范均豁免上述候选宽度和数量上限。

候选裁剪按以下顺序排序。

```text
明确声明
> 存在精确独立验证
> 类型与身份兼容
> 可复用结构证据
> 规范化名称匹配
> 稳定候选 ID
```

未进入搜索的候选必须记录原因。

```text
PRUNED_WIDTH
PRUNED_BUDGET
UNSUPPORTED_TYPE
NO_IDENTITY
NO_ANCHORED_LITERAL
```

禁止由于有限域搜索结束而声称数据世界中不存在其他解释。

---

# 2. Algorithm 1 — WitnessCEGIS

## 2.1 正式论文算法框

输入为候选槽位、类型化视图、独立证据、验证索引和计算预算。

输出为已验证的视图程序、Backbone、冲突证据及未决语义。

```text
Algorithm 1  WitnessCEGIS(V, Z, E, Index, Budget)

 1  F0, Φ, P ← BuildFactors(V, Z, E)
 2  C ← ConnectedComponents(Scope(F0 ∪ Φ ∪ P))
 3  for each component Cj in C:
 4      N ← ∅
 5      function VerifiedSolve(D, lower = −∞):
 6          repeat:
 7              h, u ← LexMax(D, F0 ∪ N, Φ)
 8              if timeout: return UNKNOWN
 9              if infeasible or Evidence(u) < lower:
10                  return UNSAT
11              W ← AdaptiveWitnessVerify(h, P, Index)
12              if W = UNKNOWN: return UNKNOWN
13              if W contains no hard violation:
14                  return (h, u)
15              for each certified conflict w in W:
16                  κ ← MinimizeSupport(w, F0)
17                  N ← N ∪ {¬AND(κ)}
18          until budget exhausted
19      h*, u* ← VerifiedSolve(D)
20      if no certified optimum: retain last valid snapshot
21      for each decision slot zi:
22          r ← VerifiedSolve(D ∧ zi ≠ h*[i], Evidence(u*))
23          if r = UNSAT: backbone[i] ← DETERMINED
24          if r = SAT:   backbone[i] ← UNDERDETERMINED
25          if r = UNKNOWN: backbone[i] ← UNKNOWN
26      S ← ApplyExposurePolicy(h*, backbone)
27      ValidateAndCommit(S, N, W)
28  return S, backbone, N, W
```

其中：

- \(F_0\) 是静态硬约束。
- \(\Phi\) 是三层词典序目标对应的有限因子。
- \(P\) 是延迟物理验证任务及其完整变量依赖范围。
- \(N\) 是当前数据、语法和证据版本下学习到的联合 nogoods。

算法的关键闭环为：

\[
\boxed{
\text{Synthesize}
\rightarrow
\text{Execute}
\rightarrow
\text{Explain}
\rightarrow
\text{Block}
\rightarrow
\text{Resynthesize}
}
\]

---

## 2.2 Tier 0 — Hard Feasibility

定义最终真实可行集合：

\[
\mathcal F_C=
\left\{
h\in\mathcal H_C:
F_{\mathrm{static}}(h)
\land
F_{\mathrm{witness}}(h)
\right\}.
\]

其中：

\[
F_{\mathrm{static}}=
C_{\mathrm{type}}
\land C_{\mathrm{ref}}
\land C_{\mathrm{dependency}}
\land C_{\mathrm{identity}}
\land C_{\mathrm{declared}}.
\]

### A. 依赖约束

关系依赖两个端点。

\[
x_r\le x_s,\qquad x_r\le x_t.
\]

指标依赖其全部输入。

\[
x_m\le x_v,\qquad\forall v\in Dep(m).
\]

复合 join 作为一个整体选择。

\[
x_j\Rightarrow
\bigwedge_{(a,b)\in P_j}Compatible(a,b).
\]

不能将复合 join 的部分列对独立接受后再假装恢复了完整关系。

### B. 身份约束

同一 namespace 内进行实体合并时：

\[
Merge(v_i,v_j)
\Rightarrow
CompatibleKey(K_i,K_j)
\land CompatibleGuard(\phi_i,\phi_j).
\]

身份包含：

```text
namespace
key expressions
membership guard
normalization
null behavior
```

同名字段、同类型字段、同一物理表均不足以建立共享身份。

以下情况必须分别处理。

| 情况 | 硬约束 |
|---|---|
| `SAME_ROW` | 两角色来自同一已绑定 occurrence |
| `SELF_REFERENCE` | 两角色通过独立的真实物理列对连接 |
| `DIRECT_JOIN` | 完整连接表达式存在 |
| `VIA_ASSOCIATION` | 中间关系及两条路径均存在 |
| `GUARDED_CONSTANT` | 常量拥有原始锚点，guard 可以执行 |
| `PK_INHERITANCE` | 子类到父类的身份映射明确 |
| `UNION_ALL` | 字段对齐与身份 namespace 一致 |
| `REIFY` | 关联对象具有自身身份或明确 occurrence 语义 |

### C. 硬声明

声明约束只允许来自：

1. 可追溯的 DDL。
2. 无歧义、明确规定行为的原始规范。
3. 可证明的类型、单位、粒度规则。
4. 当前声明作用域下成立的硬见证。

27B 的预测、字段名称相似度、近似 FD、经验覆盖率都不能直接升级为硬声明。

声明与物理数据冲突时保留声明和反例，生成 `CONTRADICTED` 记录。若最小发布图仍受冲突影响，禁止发布受影响的执行契约。

### D. 联合反例约束

每个反例对应一组赋值 literal。

\[
\kappa=\{z_{i_1}=a_1,\ldots,z_{i_q}=a_q\}.
\]

学习：

\[
\boxed{
\neg\bigwedge_{l\in\kappa} l
\equiv
\bigvee_{l\in\kappa}\neg l
}
\]

one-hot 线性形式为：

\[
\sum_{(i,a)\in\kappa}y_{ia}\le|\kappa|-1.
\]

这是 WitnessGraph 唯一的反例传播形式。单变量删除只是其中 \(|\kappa|=1\) 的特例。

---

## 2.3 Tier 1 — Evidence Dominance

取消加权置信度混合。

将证据划分成相互独立、预先注册的证据单元。

\[
E_D,\quad E_I,\quad E_S.
\]

每个单元 \(e\) 对应一个有限因子：

\[
f_e(h)\in\{0,1\}.
\]

分别定义：

\[
D(h)=\sum_{e\in E_D}f_e(h),
\]

\[
I(h)=\sum_{e\in E_I}f_e(h),
\]

\[
S(h)=\sum_{e\in E_S}f_e(h).
\]

Tier-1 目标：

\[
\boxed{
U_1(h)=
\left(
D(h),I(h),S(h),-L_C(h)
\right)
}
\]

按 tuple 的字典序最大化。

### 证据计数规则

每个证据单元拥有：

```text
claim_id
independent_root_id
scope_hash
test_kind
```

使用以下键去重。

\[
id_e=
Hash(claim,\ root,\ scope,\ test).
\]

同一条手册声明经过 L1、L2、多个候选重述，只计一次。

同一张表的同一 UCC 结果被十个关系重复引用，只作为对应事实的一份证据。关系是否满足该事实的独立义务，可以分别计入，但必须预先登记义务。

证据机会集合在求解开始前冻结。

**禁止通过生成更多候选、更多同义词或更多重复 claim 获取额外目标收益。**

硬声明强制成立。Tier-1 的 \(D\) 负责比较可选的声明覆盖机会。

### Tier C 独立参考损失

预先固定适用域 \(D_j\)、参考程序 \(r_j\) 和允许下降量 \(\epsilon_j\)。

\[
C_j(h)=
\frac{\sum_{x\in D_j}\mathbf1[m_h(x)>0]}
{|D_j|}.
\]

\[
L_C(h)=
\sum_{j\in J_{\mathrm{observable}}}
\max(0,C_j(r_j)-\epsilon_j-C_j(h)).
\]

冻结规则：

- 默认 \(\epsilon_j=0\)。
- 仅当原始规范明确允许偏差时，使用声明偏差。
- 同一参考义务的候选未激活时，覆盖率按其实际输出计算。
- 参考程序必须有独立来源。
- 适用域不能由待选程序自身的匹配结果确定。
- 缺少参考或分母为空时不产生这一因子。

实现使用 `fractions.Fraction` 表示精确比例。

禁止将所有关系的覆盖率最大化作为默认优化目标。

---

## 2.4 Tier 2 — 风险效用与 MDL

在 Tier 1 完全相同时，再优化：

\[
\boxed{
U_2(h)=
\left(
U_{\mathrm{semantic}}(h),
\Delta_{\mathrm{MDL}}(h)
\right)
}
\]

v1 固定：

\[
\delta=0.
\]

无证据的结构简化不能覆盖更强证据。

最终总目标：

\[
\boxed{
h^*=
\arg\max_{h\in\mathcal F_C}^{lex}
\left[
D,I,S,-L_C,
U_{\mathrm{semantic}},
\Delta_{\mathrm{MDL}}
\right].
}
\]

所有目标值相同时，使用 `(slot_id, value_id)` 排序后的字典序最小赋值。

这一排序仅用于复现。

---

### 2.4.1 OB Cardinality Risk

按物理关系方向：

\[
c,g\in\{UU,UN,NU,NN\}.
\]

`U` 表示相应端点的键唯一约束，`N` 表示没有该唯一性要求。

本轮复核 `harness/eob_t1/score/core.py:573–635`，在方向对齐之后得到以下完整效用矩阵。

| 预测 \ 真实 | UU | UN | NU | NN |
|---|---:|---:|---:|---:|
| UU | 1 | 0 | 0 | 0 |
| UN | 0.75 | 1 | 0 | 0 |
| NU | 0.75 | 0 | 1 | 0 |
| NN | 0.75 | 0.75 | 0.75 | 1 |

若同时存在 too-tight 与 too-loose，按 too-tight 处理。

独立获得联合分布后：

\[
EU_e(c)=\sum_gP_e(g\mid E)w(c,g).
\]

预测选择：

\[
c^*=\arg\max_{c\in D_e^{legal}} EU_e(c).
\]

只有另一侧已经确定时，单侧才退化为：

\[
U(U)=p,\qquad U(N)=1-0.25p.
\]

\[
U\text{ preferred}\iff p>0.8.
\]

两侧不确定时直接使用四状态联合分布。

#### 冻结概率来源

v1 禁止训练一个依赖目标答案的校准器。

定义允许真值状态集合 \(G_e\)。

- 明确的业务唯一性声明排除不兼容状态。
- 当前可靠快照中的重复反例排除不成立的唯一性。
- 当前快照恰好唯一，不能直接推出长期业务唯一性。
- 若实际决策目标仅为已完整验证的快照基数，可使用相应快照真值。
- 缺乏校准模型时，对剩余状态采用最大熵分布。

\[
P_e(g)=
\frac{\mathbf1[g\in G_e]}{|G_e|}.
\]

最大熵属于决策先验。必须标记：

```text
assumption_tag = CARD_MAXENT_V1
```

不得标成经校准的真实后验。

若 \(G_e=\varnothing\)，产生冲突。

为避免生成大量额外关系获取正收益，对每项预先注册的 cardinality 决策使用中心化效用。

\[
u_e(h)=
\begin{cases}
EU_e(c)-\max_{b\in D_e^{legal}}EU_e(b),
& x_e=1,\\
0,&x_e=0.
\end{cases}
\]

\[
U_{\mathrm{semantic}}=\sum_eu_e.
\]

这使 cardinality 效用决定已有候选应怎样表达，而不会单独激励建边。

OB 的非等值 join_type 惩罚可以作为预注册的目标投影效用加入相应因子。其输入只能来自公开评分规则及独立证据。

**这里优化的是局部语义决策效用。** OB 的全局 Semantic Join F1 另含边集合分母，不能宣称该局部目标精确最大化全局 F1。

---

### 2.4.2 宽表分解的 MDL 收益

v1 冻结一个完全可计算的编码近似。

设某个实体候选键为 \(K\)，描述字段束为 \(B\)。

对非空且被纳入该候选的键记录：

- \(n\) 为记录数。
- \(d\) 为不同键数。
- \(b_a=\max(1,\lceil\log_2(NDV(a)+1)\rceil)\)。
- \(r_a=\sum_k(n_k-\max_v n_{k,v})\)。

原始属性编码长度：

\[
L_{\mathrm{flat}}=\sum_{a\in B}nb_a.
\]

使用每键众数和例外项保存属性：

\[
L_{\mathrm{split}}=
\sum_{a\in B}
\left[
db_a+
\left\lceil\log_2{n\choose r_a}\right\rceil+
r_ab_a+
\ell_\gamma(r_a+1)
\right].
\]

其中：

\[
\ell_\gamma(t)=2\lfloor\log_2t\rfloor+1.
\]

对原有键列不重复编码。空键行继续使用原编码，二者在比较中抵消。

结构开销：

\[
L_{\mathrm{struct}}=
8\cdot
\left|
UTF8(CanonicalJSON(AST_{\mathrm{added}}))
\right|.
\]

仅统计规范化的新增节点、算子、输入序号、绑定和策略。删除随机 ID、名称、说明、证据文本及物理 hash。

\[
\boxed{
\Delta_{\mathrm{split}}=
L_{\mathrm{flat}}
-L_{\mathrm{split}}
-L_{\mathrm{struct}}.
}
\]

全图：

\[
\Delta_{\mathrm{MDL}}
=
\sum_{\text{已选择且互斥归属的束}}
(L_{\mathrm{flat}}-L_{\mathrm{split}})
-L_{\mathrm{struct}}(h).
\]

同一物理 occurrence 的同一属性编码收益最多计算一次。共享 DAG 节点的结构开销只计算一次。

涉及重叠候选的收益必须放入同一个因子或通过所有权槽位互斥。

无实例数据时：

\[
L_{\mathrm{flat}}-L_{\mathrm{split}}=0.
\]

此时 Schema-only 实体依赖结构和文档证据，MDL 仅控制额外复杂度。

这是编码近似和决策偏好。它没有提供业务实体真实性证明。

---

# 3. 求解器冻结与可辨识性

## 3.1 唯一 canonical solver

**采用 Pure-Python finite-domain branch-and-bound，加 NetworkX 分量分解及联合 nogood 学习。**

| 属性 | SciPy MILP / HiGHS | Python 有限域 B&B |
|---|---|---|
| 线性 one-hot 与基数约束 | 优秀 | 支持 |
| 任意有限域因子 | 需要线性化 | 直接支持 |
| 词典序目标 | 多轮求解或安全整数缩放 | tuple 比较 |
| 有理数目标 | 转 double | Fraction 精确比较 |
| 透明的赋值反例 | 支持 | 直接支持 |
| 回溯解释 | 额外实现 | 搜索树可记录 |
| 大型线性问题 | 优势明显 | 较弱 |
| v1 小分量实现复杂度 | 中 | 低 |

SciPy 的 [`milp`](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.milp.html) 接口会将目标和约束转换成双精度表示。它适合作为后续大线性分量的性能对照。

v1 固定一个求解语义，避免维护两套不同的证据精度和终止判定。

参考实现已提供于 [phase0/reference.py](./phase0/reference.py)。

---

## 3.2 因子表示

每个有限因子：

\[
f=(S_f,T_f).
\]

- \(S_f\) 是该因子的变量集合。
- \(T_f\) 将允许的局部赋值映射到六维目标增量。
- 表中不存在的赋值表示静态不可行。

```python
from dataclasses import dataclass

ZERO = (0, 0, 0, 0, 0, 0)

@dataclass(frozen=True)
class Factor:
    keys: tuple
    rows: dict
```

分量约束求解：

\[
U(h)=\sum_fT_f(h|_{S_f}).
\]

分量中的高阶物理检查无需提前物化真值表。必须预先注册完整的变量依赖集合。

生产实现允许使用 `partial_eval` 和 `upper_bound` 替代大型真值表，但必须满足相同数学语义。

---

## 3.3 冲突超图与连通分量

构造变量超图：

\[
\mathcal G=(Z,\mathcal A).
\]

每个静态硬约束、目标因子、懒验证任务和 learned clause 对应一个 hyperedge。

\[
\mathcal A=
\{S_f:f\in F_0\cup\Phi\cup P\cup N\}.
\]

仅用于求连通分量时，一个大小为 \(k\) 的 hyperedge 可以用 \(k-1\) 条星形边表示。

```python
import networkx as nx

def components(domains, scopes):
    graph = nx.Graph()
    graph.add_nodes_from(domains)
    for scope in scopes:
        active = sorted(set(scope).intersection(domains))
        if active:
            graph.add_edges_from(
                (active[0], other) for other in active[1:]
            )
    return sorted(nx.connected_components(graph), key=min)
```

[NetworkX `connected_components`](https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.components.connected_components.html) 使用无向图连通分量划分。

构图与遍历：

\[
O\left(|Z|+\sum_f|S_f|\right)
\]

不计稳定排序。

### 可分解性条件

若：

\[
S_f\subseteq C_j,\qquad\forall f,
\]

且不同分量仅共享冻结常量，则：

\[
\max_h^{lex}\sum_jU_j(h_j)
=
\sum_j\max_{h_j}^{lex}U_j(h_j).
\]

该结论对词典序向量成立，因为加法保持字典序。

一个尚未注册变量依赖的全局验证任务可能破坏此结论。因此 `P` 的 scope 必须在初次构图时进入超图。

若运行时发现漏登记依赖，撤销对应分量的最优及 Backbone 证书，合并分量再求解。

---

## 3.4 Hub Interface Freezing

这是本轮最重要的理论修正之一。

**不能任意固定高连接度实体的最佳局部身份，同时继续声称全局精确最优。**

冻结两种合法分治方式。

### 类型 A — 已证明固定的接口

以下接口直接作为不可变常量传播：

```text
声明且无冲突的物理 PK
已唯一解析的物理字段
已证明固定的 namespace
当前快照中已经固定的类型
经全局证明成立的接口赋值
```

例如一个中心表拥有 25 条指向其声明 PK 的 FK。若中心主键已经确定，外围关系的选择没有其他交叉依赖，则它们不必留在同一个求解分量。

物理表的存在本身不构成变量耦合。

### 类型 B — 未确定的接口条件分治

选取 separator \(H\)。

\[
D_H=\prod_{i\in H}D_i.
\]

对每个接口赋值 \(a\in D_H\) 临时冻结：

\[
Z_H=a.
\]

重新计算剩余连通分量 \(C_1(a),\ldots,C_k(a)\)。

\[
\boxed{
U^*=
\max_{a\in D_H}^{lex}
\left[
U_H(a)+
\sum_jU_{C_j(a)}^*(a)
\right].
}
\]

每个 factor 只能分配到一个子问题。全部变量已固定的因子计入 \(U_H\)。

选择 separator 的确定性规则：

```text
剩余分量超限时
    1. 最大残余图度数
    2. 最小 domain size
    3. 最小 slot ID
```

### 冻结容量

将有效变量预算表示为：

\[
b(D)=
\begin{cases}
0,&|D|=1,\\
1,&|D|=2,\\
|D|,&|D|>2.
\end{cases}
\]

\[
B(C)=\sum_{i\in C}b(D_i).
\]

| 参数 | 默认值 |
|---|---:|
| 普通残余分量预算 | 32 binary equivalents |
| 性能消融范围 | 24 / 32 / 40 |
| 每个原始分量搜索节点 | 200,000 |
| 每个原始分量累计墙钟 | 30 s |
| 接口条件分支累计预算 | 与原始分量共享 |
| 证据近优容差 | 0 |

超过 32 时优先进行条件分治。

这个算法保证**进入普通局部搜索阶段的残余分量不超过预算**。原始分量、separator 搜索树及总体计算量没有常数上界。

若 hub 具有大量互相依赖的未决接口，分治仍可能指数爆炸。此时按预算终止，返回 `UNKNOWN`。

本轮已通过一个 25 条外围关系、三值中心接口的合成分治测试。

---

## 3.5 精确 Branch-and-Bound

对部分赋值 \(p\)，定义兼容局部表：

\[
A_f(p)=
\{a\in T_f:a\sim p\}.
\]

若：

\[
A_f(p)=\varnothing,
\]

立即剪枝。

合法上界：

\[
UB(p)=
\sum_f
\max_{a\in A_f(p)}^{lex}T_f(a).
\]

因为任一完整扩展 \(h\succeq p\) 都满足：

\[
U(h)\le_{lex}UB(p).
\]

故以下剪枝安全：

\[
UB(p)<_{lex}U_{\mathrm{best}}.
\]

只有证明等分赋值不能改善最终的稳定 ID 排序时，才允许使用等号剪枝。

```text
LexMax(D, F, N)

1  Substitute singleton domains
2  Reject violated nogoods
3  Reject empty factor supports
4  Compute tuple upper bound
5  If upper bound cannot improve incumbent: prune
6  Recompute connected components
7  If decomposable:
       solve children and add their objectives
8  If residual size > 32:
       branch on separator variable
9  Else:
       branch by MRV, descending degree, stable ID
10 Visit values in canonical order
11 Return best fully assigned feasible solution
```

MRV 表示优先选择剩余域最小的变量。

生产版本增加以下优化，保持完全相同的结果。

- nogood unit propagation。
- 因子表倒排索引。
- 已固定接口条件下的子问题 memoization。
- 上一次最优解 warm start。
- 已验证 witness 缓存。

单个 large component 不允许通过删除跨分量约束获得性能收益。

### 超时行为

| 求解结果 | 允许执行 |
|---|---|
| `OPTIMAL_VERIFIED` | 继续 Backbone 与发布 |
| `FEASIBLE_VERIFIED` | 保留候选，记录上下界 |
| `INFEASIBLE_PROVED` | 输出冲突与不可行证明范围 |
| `UNKNOWN_BUDGET` | 保留最后合法快照 |
| `UNKNOWN_VERIFIER` | 不得学习未经证明的 nogood |
| `INPUT_CONTRADICTION` | 隔离冲突义务，保留原始声明 |

超时不能转换为 `UNSAT`。

未证明最优的 incumbent 不能产生最优解 Backbone。

---

## 3.6 精确 Identifiability / Backbone

确定 Tier-1 最优值：

\[
U_1^*=
\max_{h\in\mathcal F_C}^{lex}U_1(h).
\]

定义证据最优解集合：

\[
\mathcal H_E^*=
\left\{
h\in\mathcal F_C:
U_1(h)=U_1^*
\right\}.
\]

对于最终代表解 \(h^*\) 的槽位：

\[
\boxed{
Determined(z_i)
\iff
\nexists h\in\mathcal H_E^*:
h_i\ne h_i^*.
}
\]

其反向查询：

\[
\mathcal F_C
\land
(z_i\ne h_i^*)
\land
(U_1\ge_{lex}U_1^*).
\]

### 冻结实现

```python
main = VerifiedSolve(domains)

for slot in sorted(domains):
    alt_domain = {
        **domains,
        slot: tuple(
            a for a in domains[slot]
            if a != main.assignment[slot]
        )
    }

    alternative = VerifiedSolve(
        alt_domain,
        lower=main.evidence_score
    )

    if alternative.status == "UNSAT":
        state[slot] = "DETERMINED"
    elif alternative.status == "SAT":
        state[slot] = "UNDERDETERMINED"
    else:
        state[slot] = "UNKNOWN"
```

**Tier 2 不进入反向可行性门槛。**

即使 MDL、默认先验或风险效用只剩一个首选方案，只要另一个 Tier-1 等价方案存在，该语义仍然不可辨识。

对于条件依赖槽位，额外支持：

\[
Determined(z_i\mid x_{\mathrm{owner}}=1).
\]

条件可辨识性必须带 `condition` 记录。父候选本身未确定时，不能直接升级为全局确定。

### 必须实现的反向验证

反向查询返回的第一个候选也必须经过 Algorithm 2。

本轮 128 组穷举对照中，**29 组在 Backbone 查询时发现新的物理约束反例**。如果只对主解运行 CEGIS，这些问题会产生错误的替代解释。

因此所有反向查询共享已证明合法的 nogoods，同时继续学习新反例。

### 精确调用次数

令：

- \(m\) 为待检测槽位数量。
- \(r\) 为整个主求解和反向求解期间被拒绝的完整赋值次数。
- \(a\) 为额外条件 Backbone 查询数。
- \(p\) 为 Automatic 模式的额外联合策略查询数。

完全完成时，顶层 `LexMax` 调用次数为：

\[
\boxed{
1+m+a+p+r.
}
\]

其中 v1 默认 \(a=0\)，\(p\le1\) 每个分量。

同一次验证返回多个 nogoods 仍然只增加一次重新求解。

该式不包含 B&B 内部分支、反例最小化调用或执行引擎内部查询。

若只验证已激活的槽位，则 \(m\) 相应减少。对于 `view_active` 与全局核心身份槽位，v1 必须执行 Backbone。

### 复杂度与终止性

令：

\[
H_C=\prod_i|D_i|.
\]

静态有限域搜索最坏时间：

\[
O\left(H_C\cdot T_{\mathrm{factor}}\right).
\]

条件分治时：

\[
O\left(
\sum_{a\in D_H}\sum_j
H_{C_j(a)}T_{\mathrm{factor}}
\right).
\]

每次拒绝至少学习一个正确排除当前完整赋值的 clause。

因此在固定候选语法、固定证据、固定快照下：

\[
r\le H_C.
\]

所有有限域查询在无超时、验证器终止的条件下均有限终止。

不能保证多项式时间。

候选扩展使用新的 synthesis epoch。v1 禁止在同一个正在证明最优性的求解 epoch 内无限添加模型候选。

---

# 4. Algorithm 2 — AdaptiveWitnessVerify

## 4.1 正式论文算法框

```text
Algorithm 2  AdaptiveWitnessVerify(h, P, Index)

 1  B ← DependencyClosedChecks(h, P)
 2  Partition B by source, scope, block and predicate semantics
 3  for each batch b:
 4      I ← GetOrBuildColumnarIndexes(b.sources)
 5      if b is UCC/FD:
 6          R ← VerifyPLI(b, I)
 7      else if b is an equality join:
 8          R ← VerifyKeyFrequencies(b, I)
 9      else:
10          A ← PredicateRelevantExpressions(b)
11          if SignatureSafe(b, A):
12              Σ ← GroupFacts(A, multiplicities, statistics)
13          else:
14              Σ ← OriginalOccurrences(b)
15          J0 ← SafeMandatoryBlocking(Σ, b.targets)
16          plan ← ChooseExactPlan(b, Σ, J0)
17          R ← Execute(plan, b)
18          R ← RestoreOccurrenceAndTargetMultisets(R)
19      for each obligation p in b:
20          state ← CheckScopeAndCompleteness(p, R)
21          if certified hard violation:
22              w ← ExtractReplayableCounterexample(p, R)
23              W ← W ∪ {w}
24          else:
25              record scoped evidence and diagnostics
26  return W, evidence, verification summary
```

八条路径保留为共享验证引擎中的执行策略。

| Path | 机制 | 主要对象 |
|---|---|---|
| P1 | PLI / Difference Sets | UCC、FD |
| P2 | Key Frequency Index | IND、等值 join、cardinality |
| P3 | Predicate Signature Grouping | 等价事实压缩 |
| P4 | Bitmap Intersection | 少量谓词组合 |
| P5 | Sparse Mask Histogram | 稀疏失败掩码 |
| P6 | Dense Zeta | 大量低维谓词子集 |
| P7 | Sorted / Interval Index | 区间、时间、ASOF |
| P8 | Exact DuckDB Replay | 通用程序、复杂语义 |

P3 是可组合的事实压缩阶段，可以与 P4–P8 配合。

---

## 4.2 统一索引

对每个折叠逻辑来源和 revision 构建：

```text
DictionaryEncodedColumn
NullBitmap
OccurrenceIndex
PositionListIndex
KeyFrequencyIndex
KeyToRowIDs
ValueDomainIndex
```

缓存键：

```text
source_hash
reader_spec_hash
fold_spec_hash
scope_hash
expression_hash
null_semantics
normalization_version
```

同一来源只读取一次建立基础列式缓存。

已知候选键及已知 FD 可以在一次批扫描中并行更新。后续新增复合键从编码列或已有 PLI 精化得到。

**不承诺一次原始扫描就发现任意宽度的全部 UCC、FD 和 join。** 候选数量与复合键空间仍然决定计算成本。

### 类型和 NULL 冻结规则

```text
NULL 与空字符串分离
NULL 与空数组分离
NULL 与缺失 JSON key 分离
NaN 与 NULL 分离，除非 reader 明确规定转换
字符串默认保留大小写及前导零
数值转换必须无损或形成独立转换候选
时间戳保留时区或明确标记 timezone unknown
```

不同来源的 dictionary code 不能直接比较。跨来源比较必须进行值域统一或共享字典重编码。

复合键使用类型化 tuple。禁止拼接分隔符字符串实现复合身份。

---

## 4.3 PLI、UCC、近似 FD

定义：

\[
PLI(K)=\{C_k\}_{k\in Dom(K)},
\]

其中：

\[
C_k=\{rid(x):K(x)=k\}.
\]

如果 \(K\) 是主键候选：

\[
UCC_{\mathrm{PK}}(K)
\iff
|R|>0
\land N_{\mathrm{null}}(K)=0
\land
\max_k|C_k|=1.
\]

数据库普通 UNIQUE 的 NULL 语义与 PK 分离验证。

空表、零行导出和 schema-only 来源不产生实例验证成功。

### Minimal UCC

若 \(K\) 满足唯一性：

\[
Minimal(K)
\iff
\forall a\in K:
\neg UCC(K\setminus\{a\}).
\]

对所有键列检查，不使用位置截断。

### FD 最少删除误差

\[
\epsilon(K\rightarrow a)=
\frac{
\sum_k(n_k-\max_vn_{kv})
}{
\sum_kn_k
}.
\]

同时计算：

\[
s_{\mathrm{repeat}}(K)=
\frac{
\sum_kn_k\mathbf1[n_k\ge2]
}{
|R|}
.
\]

\[
s_{\mathrm{groups}}(K)=
|\{k:n_k\ge2\}|.
\]

\[
s_{\mathrm{nonnull}}(K,a)
=
\frac{
|\{x:NonNull(K(x),a(x))\}|
}{
|R|
}.
\]

至少输出两组 FD 结果。

1. `STRICT_NULL` 将 NULL 视为独立值。
2. `NON_NULL_SUPPORT` 排除对应缺失值并报告支持率。

两组结果不允许互相覆盖。

候选生成阈值：

```text
approx_fd_error      ≤ 0.05
repeat_support       ≥ 0.10
repeated_key_groups  ≥ 2
non_null_rows        ≥ 8
```

这些阈值只用于生成弱候选。小表不满足门槛时仍可通过 DDL、重复模板或文档证据生成候选。

近似 FD 永远不能直接生成硬 `FUNCTIONAL_DEPENDENCY` 声明。

### Difference Set

对于出现重复或 FD 冲突的两个 occurrence：

\[
\Delta(x,y)=\{a:x[a]\ne y[a]\}.
\]

若候选键 \(K\) 应区分它们：

\[
K\cap\Delta(x,y)\ne\varnothing.
\]

仅从实际发生冲突的等价类提取差异集。

禁止全表枚举 \(O(n^2)\) 行对。

---

## 4.4 精确复合 IND 和 join 基数

对规范化后的非空键：

\[
f_L(k)=|\{x\in L:K_L(x)=k\}|,
\]

\[
f_R(k)=|\{y\in R:K_R(y)=k\}|.
\]

SQL 普通等值连接中的复合 NULL 键默认不匹配。

令 \(n_L^\varnothing\) 为不参与等值匹配的左侧行数。

### 精确 join 大小

\[
\boxed{
|L\bowtie R|
=
\sum_kf_L(k)f_R(k)
}
\]

### 未匹配左侧 occurrence

\[
\boxed{
N_0^L=
n_L^\varnothing+
\sum_{k:f_R(k)=0}f_L(k)
}
\]

### 多匹配 occurrence

\[
\boxed{
N_{>1}^L=
\sum_{k:f_R(k)>1}f_L(k)
}
\]

### 最大 fan-out

\[
F_{\max}^L=
\max_{k:f_L(k)>0}f_R(k).
\]

无可匹配键时定义为 0。

### 完整匹配分布

\[
H_L(m)=
\sum_kf_L(k)\mathbf1[f_R(k)=m]
+
n_L^\varnothing\mathbf1[m=0].
\]

右侧交换 \(L,R\) 对称计算。

### 两类 IND

Distinct-key IND：

\[
IND_{\mathrm{key}}=
\frac{
|\operatorname{dom}(f_L)\cap\operatorname{dom}(f_R)|
}{
|\operatorname{dom}(f_L)|
}.
\]

Tuple-weighted IND：

\[
\boxed{
IND_{\mathrm{row}}=
\frac{
\sum_kf_L(k)\mathbf1[f_R(k)>0]
}{
\sum_kf_L(k)
}.
}
\]

分母为 0 时结果为不可观测。

对于复合键，必须直接在完整 tuple 上查找。各列独立 IND 不足以证明复合 IND。

### 左连接保行

\[
|L\ \mathrm{LEFT\ JOIN}\ R|
=
\sum_k f_L(k)\max(1,f_R(k))
+n_L^\varnothing.
\]

### 复杂度

对于一个已确定的复合键：

\[
T=O((|L|+|R|)|K|),
\]

\[
M=O(NDV_L+NDV_R)
\]

不计行身份索引。

精确的匹配数量和 fan-out 无需物化 join。若调用者要求展开全部匹配对，则仍需承担至少 \(O(|L\bowtie R|)\) 的输出成本。

---

# 5. Tier A–E 见证语义

定义来源 occurrence \(x\) 的目标匹配多重集合：

\[
M_h(x)=
\biguplus_{y:\phi_h(x,y)=TRUE}
\{rid(y)\}.
\]

\[
m_h(x)=|M_h(x)|.
\]

所有 witness 检查都附带：

\[
(scope,\ completeness,\ premises,\ snapshot).
\]

| Tier | 语义 | 硬约束条件 |
|---|---|---|
| A | 全参与 | 独立规定来源必须匹配，目标范围完整 |
| B | 可选或条件参与 | 存在独立的上下界及适用条件 |
| C | 独立参考覆盖率 | 软目标 |
| D | 多匹配集合保持 | 存在独立适用性定义 |
| E | 缺少正参与依据 | 只记录观测，不强行提高覆盖率 |

## 5.1 Tier A

\[
\forall x\in D_{\mathrm{required}}:
m_h(x)\ge1.
\]

要求唯一时：

\[
m_h(x)=1.
\]

若 `required` 取决于来源非空 FK：

\[
NonNull(x.K)\Rightarrow m_h(x)=1.
\]

缺失匹配反例要求相关目标数据完整，或者存在独立闭世界证明。

## 5.2 Tier B

可选唯一关系：

\[
m_h(x)\in\{0,1\}.
\]

条件引用：

\[
\phi_{\mathrm{required}}(x)
\Rightarrow
l(x)\le m_h(x)\le u(x).
\]

复合 FK 必须保留 `MATCH SIMPLE/FULL` 的区别。

LEFT JOIN 的存在只建立输出保行义务。

\[
outputMultiplicity(x)\ge1.
\]

它不自动建立实际目标匹配义务。

## 5.3 Tier C

直接使用第 2.3 节的 \(L_C\)。

不得将某个宽松连接、删除限制后的程序或最高匹配率候选自动当成参考。

## 5.4 Tier D

若业务规则要求完整保留所有独立定义的适用目标：

\[
\boxed{
M_h(x)=M_{\mathrm{ref}}(x)
}
\]

必须比较 target occurrence 和目标业务 ID 的多重集合。

以下两个结果不相等：

```text
{r1, r2}
{r1, r3}
```

即使匹配数量完全相同。

约束：

```text
禁止无依据 LIMIT 1
禁止无依据 DISTINCT
禁止无依据 FIRST
禁止丢弃目标 occurrence identity
禁止将匹配多重性和上层 reducer 合并成一个策略
```

## 5.5 Tier E

没有独立参与依据时：

\[
l(x)=0,\qquad u(x)=+\infty.
\]

覆盖率、零匹配数量、重复率和 fan-out 仍然记录。

它们可以支持风险分析、候选排序和补充取证。不能单独确立业务语义。

---

# 6. 谓词等价类压缩与执行计划

## 6.1 Predicate-Relevant Signature

设一批候选程序共享事实表 \(X\)、目标表 \(Y\) 和原子谓词集合：

\[
\mathcal P=\{p_1,\ldots,p_d\}.
\]

首先沿 AST 逆向进行依赖闭包：

\[
A_{\mathcal P}=
\bigcup_{p\in\mathcal P}
Dependencies_X(p).
\]

包含：

- 事实端条件字段。
- 参与性判定字段。
- 阻塞键。
- 工作日历、时区和窗口结果。
- 依赖的预聚合或派生分类。
- 会改变谓词真值的策略参数。
- 影响目标集合的其他事实表达式。

定义：

\[
\boxed{
\sigma(x)=
\langle a_1(x),\ldots,a_d(x)\rangle
}
\]

此处维度取实际依赖表达式数量，可以与原子谓词数量不同。

分组后保存：

```text
signature_id
typed signature values
source occurrence IDs
source business IDs
multiplicity
sum of eligible additive measures
count_non_null
scope_id
```

分组使用精确类型化值相等。hash 碰撞必须二次核对。

### 允许压缩的充分条件

\[
\sigma(x)=\sigma(x')
\Rightarrow
\forall y\in Y,\forall p\in\mathcal P:
p(x,y)=p(x',y).
\]

同时要求：

1. 阻塞范围相同。
2. 适用性及输出目标域相同。
3. 不存在依赖未纳入签名的行级状态。
4. 签名内预聚合上下文相同。
5. NULL 和三值逻辑相同。

因此：

\[
M_h(x)=M_h(x')=M_h(\sigma).
\]

### 线性充分统计量

若匹配目标 \(y\) 的贡献为：

\[
g(x,y)=\alpha(y)m(x)+\beta(y),
\]

则：

\[
\sum_{x\in\sigma}
\sum_{y\in M_h(\sigma)}
g(x,y)
\]

等于：

\[
\boxed{
\sum_{y\in M_h(\sigma)}
\left[
\alpha(y)\sum_{x\in\sigma}m(x)
+\beta(y)n_\sigma
\right].
}
\]

多个可加测度可以扩展为向量形式。

求和必须使用精确 decimal、整数缩放或明确的数值等价规则。

### 禁止直接聚合压缩的情形

```text
per-row ROUND
per-row CAP / FLOOR
non-linear discount
row-wise threshold after contribution
COUNT_DISTINCT with overlapping groups
order-sensitive selection
unresolved interval boundary
different input scopes
non-deterministic expression
```

若只有归约部分不满足线性条件，仍然允许压缩匹配阶段，然后恢复逐 occurrence 计算。

禁止因金额未进入匹配谓词而丢失其逐行归约语义。

---

## 6.2 匹配分布与多重集合精确恢复

设：

\[
R_\sigma=
\{rid(x):\sigma(x)=\sigma\}.
\]

针对每个签名维护：

\[
B_\sigma=
Counter(target\_occurrence\_id).
\]

则每条来源 occurrence：

\[
M_h(x)=B_{\sigma(x)}.
\]

分布：

\[
H(m)=\sum_\sigma n_\sigma\mathbf1[|B_\sigma|=m].
\]

总匹配数：

\[
|J_h|=
\sum_\sigma n_\sigma|B_\sigma|.
\]

若还需要按来源业务身份 \(K\) 汇总：

\[
M_h(K=k)=
\biguplus_{\sigma}
n_{\sigma,k}\cdot B_\sigma.
\]

业务身份下是否去重由明确的上层契约决定。

内存实现可以只保存：

```text
source_rid -> signature_id
signature_id -> target_id_vector
```

无需提前复制成展开后的完整匹配对表。

---

## 6.3 安全阻塞

定义：

\[
J_0=
\{(x,y):B(x,y)=TRUE\}.
\]

必须保证：

\[
\forall h\in\mathcal H_{\mathrm{batch}}:
J_h\subseteq J_0.
\]

只有所有候选共享的必要条件可以作为统一阻塞条件。

例如某列在部分候选中允许 `NULL=WILDCARD`，则仅按照非空相等值阻塞不安全。必须将 wildcard 目标加入相应桶，或者将该解释拆成独立 batch。

对无法证明的阻塞，退回更宽的候选域。

---

## 6.4 Sparse Histogram 与 Dense Zeta

对于每个签名与目标对，计算失败掩码。

\[
m_{\sigma y}=
\sum_{i=0}^{d-1}
2^i
\mathbf1[p_i(\sigma,y)\ne TRUE].
\]

SQL 的 `FALSE` 和 `UNKNOWN` 对普通过滤条件均表示该原子未通过。其他空值策略必须先编译为相应谓词。

设候选程序选择原子集合 \(S\)。

\[
Match(S,\sigma,y)
\iff
(m_{\sigma y}\mathbin{\&}S)=0.
\]

定义：

\[
H_\sigma(m)=
|\{y:m_{\sigma y}=m\}|.
\]

Sparse 路径：

\[
C_\sigma(S)=
\sum_{m:m\&S=0}H_\sigma(m).
\]

Dense Zeta：

\[
Z_\sigma(A)=
\sum_{m\subseteq A}H_\sigma(m).
\]

则：

\[
\boxed{
C_\sigma(S)=
Z_\sigma((2^d-1)\oplus S).
}
\]

Zeta 只能用于同一原子语义下的单调合取子集。

将 `NULL=wildcard` 修改为 `NULL=reject`、修改区间边界、修改归约策略等操作，需要新谓词或重新分批。

Zeta 的 count 数组不能替代 target-ID 多重集合。需要 ID 时保留稀疏 mask-to-ID postings，或者对最终候选执行精确恢复。

---

## 6.5 冻结成本模型

输入变量：

| 符号 | 定义 |
|---|---|
| \(B\) | 阻塞后的签名–目标候选对数量 |
| \(G\) | 当前 batch 的签名数 |
| \(q\) | 不同待验证谓词子集数量 |
| \(d\) | 原子谓词数量 |
| \(H\) | 非空 `(signature, failure_mask)` 数量 |
| \(W\) | \(\sum_\sigma\lceil|Y_\sigma|/64\rceil\) |
| \(B_I\) | 区间索引过滤后的候选对数 |
| \(k_s\) | 第 \(s\) 个谓词子集的原子数量 |

默认资源阈值：

```python
DENSE_D_MAX = 12
DENSE_BYTES_MAX = 128 * 1024**2
BITMAP_BYTES_MAX = 128 * 1024**2
BATCH_SAMPLE_PAIRS = 8192
MAX_INDEX_BYTES = 512 * 1024**2
```

所有阈值写入 `executor_config.json`。

### 成本单位

采用可复现的基本操作数估计。

\[
C_{\mathrm{bitmap}}
=
dB+W\sum_s(k_s+1).
\]

\[
C_{\mathrm{sparse}}
=
dB+qH.
\]

\[
C_{\mathrm{zeta}}
=
dB+G2^d+
Gd2^{d-1}+qG.
\]

\[
C_{\mathrm{interval}}
=
(|Y|+G)
\lceil\log_2(|Y|+1)\rceil
+B_I\sum_s(k_s+1).
\]

\[
C_{\mathrm{replay}}
=
B\sum_s(k_s+1).
\]

如需展开全部匹配身份，各候选计划加入相同的实际输出开销。具有额外 ID 恢复成本的路径另加对应 postings 的遍历成本。

### Dense 强制准入

\[
d\le12.
\]

\[
\boxed{
8G2^d\le128\cdot2^{20}.
}
\]

该条件仅检查一个 int64 数组。

如果同时分配临时数组、多个统计量、目标 postings，必须使用全部预计峰值内存重新检查。

### 确定性 dispatch

```text
1. UCC / FD                       -> P1
2. 纯 tuple equality              -> P2
3. 若签名充分条件成立             -> P3
4. 若存在安全有序范围方案         -> 加入 P7
5. 若存在共享合取原子集合
       bitmap 内存合法            -> 加入 P4
       sparse 内存合法            -> 加入 P5
       dense 准入全部通过          -> 加入 P6
6. 总是加入 P8
7. 选择预计成本最小的合法方案
8. 平局按 P4, P5, P6, P7, P8 顺序
9. 内存超限或运行失败             -> 更低内存合法计划
10. 所有计划均失败               -> UNKNOWN
```

\(H,B_I\) 未知时，使用固定顺序的前 `min(B,8192)` 个候选对估计比例。运行过程中若实际内存超限，重新计划。

这是确定的工程成本模型，不声明它对所有硬件给出真实最优墙钟时间。

### 复杂度

| 路径 | 时间 | 额外空间 |
|---|---|---|
| P1 | 每个键 \(O(n|K|)\) | \(O(n)\) |
| P2 | \(O(n_L+n_R)\) 哈希均摊 | \(O(NDV)\) |
| P3 | \(O(n|A_{\mathcal P}|)\) | \(O(n+G)\) |
| P4 | \(O(dB+W\sum k_s)\) | \(O(dW)\) |
| P5 | \(O(dB+qH)\) | \(O(H)\) |
| P6 | \(O(dB+Gd2^d+qG)\) | \(O(G2^d)\) |
| P7 | \(O((|Y|+G)\log|Y|+B_Iq d)\) 上界 | \(O(|Y|)\) |
| P8 | 依赖实际关系程序 | 依赖数据库计划 |

上述空间未包含必须保留的 target-ID 输出。

---

# 7. Counterexample → Minimal Joint Nogood

## 7.1 反例对象

每个硬反例必须回答四个问题。

1. 哪一条独立义务被违反。
2. 哪些数据 occurrence 可以复现。
3. 哪些槽位共同决定该次失败。
4. 在怎样的数据版本和作用域下成立。

例如：

```json
{
  "check": "AT_MOST_ONE",
  "anchors": ["left:r17", "right:r2", "right:r9"],
  "expected": "0 <= matches <= 1",
  "observed": "matches = 2",
  "support": [
    ["relation", "active"],
    ["join_key", "key_a"],
    ["cardinality", "NU"]
  ]
}
```

对应：

\[
\neg x_{\mathrm{relation}}
\lor
\neg y_{\mathrm{join,key_a}}
\lor
\neg y_{\mathrm{card,NU}}.
\]

允许求解器保留关系、改用复合键，或者在业务确实允许时修改多重性。

---

## 7.2 合法反例的充分条件

设失败义务为 \(p\)，预注册静态理论为 \(F_0\)。

候选支持集合 \(\kappa\) 必须满足：

\[
\boxed{
F_0\land \bigwedge_{l\in\kappa}l
\Rightarrow Violate_p.
}
\]

即所有符合这些赋值的静态可行扩展，都会产生同一类硬违反。

这比“当前一个具体程序执行失败”要求更强。

### 提取依赖闭包

从具体违反的验证节点开始逆向遍历：

```text
failed check
    -> evaluated predicate
    -> selected policy
    -> join / filter
    -> selected key
    -> selected identity
    -> partition and scope
    -> active views
```

所有影响失败与否的决策必须进入支持集合。

初始使用完整的已执行程序依赖切片。如果依赖完整性无法证明，则使用整个当前完整赋值作为安全 nogood。

### 删除最小化

```text
MinimizeSupport(w, F0)

1  κ ← complete certified support of w
2  for literal l in sorted(κ):
3      κ' ← κ \ {l}
4      if ProveAllExtensionsViolate(F0, κ', w.check):
5          κ ← κ'
6  return κ
```

`ProveAllExtensionsViolate` 的具体实现：

- 对未固定的相关变量枚举所有静态可行扩展。
- 使用局部索引、已缓存的结果或安全符号证明验证。
- 找到任何一个不违反的扩展，立即返回 false。
- 预算耗尽返回 unknown，保留该 literal。

局部自由赋值组合上限：

```text
MINIMIZE_MAX_COMPLETIONS = 256
MINIMIZE_MAX_SECONDS = 0.25
```

全部删除检查均完成才记录：

```text
minimal = true
```

这里最小指 inclusion-minimal，不保证 cardinality-minimum。

若未完成最小化，原始安全 clause 仍然有效。

### 一个必须禁止的优化

在局部条件冻结 \(H=a\) 时发现的冲突，若没有证明它对所有 \(H\) 成立，则必须保留相关接口 literal。

禁止将分支条件下的反例直接作为全局无条件 clause 使用。

---

## 7.3 四种典型联合冲突

| 违反 | 初始支持切片 |
|---|---|
| 复合键丢失导致 fan-out | 关系激活、键选择、目标来源、唯一性约束 |
| 必须参与记录缺失目标 | guard、join、required、目标完整性 |
| 指标单位冲突 | 输入表达式、运算符、单位解释 |
| 同一指标跨表达式矛盾 | 共享指标 ID、输入范围、两个同义定义的表达式选择 |

跨表达式矛盾只有在二者确实被声明为同一语义对象时，才能学习硬冲突。

两个不同业务定义产生不同结果，本身不构成矛盾。

---

## 7.4 正确性命题

**命题 1，安全排除。** 若每个 clause 满足第 7.2 节的充分条件，则 CEGIS 不排除任何真正满足硬约束的程序。

**命题 2，条件最优。** 在完整有限域、无预算中断、验证器完备、学习 clause 正确的条件下，返回的首个通过全部硬验证的 Relaxation 最优程序，也是实际可行集合上的词典序最优程序。

**命题 3，Backbone 正确。** 对每个槽位，若反向查询也通过相同完整验证过程，则 `DETERMINED` 当且仅当该槽位在所有 Tier-1 最优可行解中取值相同。

**命题 4，签名等价。** 若谓词及适用域相同，签名恢复的 occurrence 匹配多重集合与逐行执行完全相同。线性归约满足第 6.1 节的条件时，聚合结果也完全相同。

所有命题均限定于当前候选空间与证据作用域。

---

# 8. M1 物理恢复冻结规格

## 8.1 六个 Krama 湖实际布局

本轮运行了独立的只读布局探针，检查文件类型、大小、CSV 表头及前若干记录的结构、XLSX 工作簿目录和 sheet 头部结构。

没有使用目标本体或目标映射推断 reader。

| Lake | 文件数 | Bytes | 实际组成 | 必须覆盖的机制 |
|---|---:|---:|---|---|
| `archeology` | 5 | 7,507,730 | CSV 3、XLSX 2 | 普通 CSV、标题行、多层 Excel header |
| `astronomy` | 1,538 | 506,180,725 | CSV 1,438、HDR 37、SP3 37、TXT 17、TLE 2、LST 2、DAT 2、NPZ/CDF/TEXT 各 1 | 同构分片、无表头分号文件、辅助物理资源 |
| `biomedical` | 8 | 89,659,472 | XLSX 7、CSV 1 | 多 sheet、README sheet、宽矩阵 |
| `environment` | 37 | 30,877,625 | CSV 36、TXT 1 | 多行 CSV header、重复列组、月份宽表、年度分片 |
| `legal` | 132 | 882,402 | CSV 131、HTML 1 | 标题、空行、内部多表块、州级分片、混合编码 |
| `wildfire` | 22 | 31,742,085 | CSV 17、XLSX 1、GPKG 2、JSON 1、PY 1 | TSV 伪装 CSV、skiprows、Excel、JSON 字典、辅助文件 |
| **合计** | **1,742** | **666,850,039** | **CSV 1,626、XLSX 10、JSON 1、其他 105** | |

三种主要表格容器已经覆盖：

\[
\frac{1626+10+1}{1742}=93.97\%.
\]

这是按物理文件数量计算的覆盖潜力。它不代表逻辑 dataset 覆盖率、列覆盖率或 OB 加权分数。

### 关键布局实证

| 物理输入 | 实测现象 |
|---|---|
| `archeology/climateMeasurements.xlsx` | 第 1、3 行各只有一个非空文本，第 5 行 13 项，第 6 行 27 项，第 7 行进入混合类型记录 |
| `astronomy/.../OMNI2/` | 715 CSV，共同 57 列表头 |
| `astronomy/.../Sat_Density/` | 715 CSV，共同 2 列表头 |
| `astronomy/.../GOES/` | 2 CSV，共同 13 列表头 |
| `astronomy/SILSO/*.csv` | 分号分隔，前若干行呈纯数值结构，产生 headerless 候选 |
| `biomedical` | 七个工作簿分别有 1、3、7、4、3、8、3 个 sheet，共 29 个 |
| `biomedical` 代表性 sheet | 存在 312 列矩阵、单列工作表以及数万行工作表 |
| `environment` beach CSV | 首行为标题，次行为分组位置，第三行为重复的字段组 |
| `environment/monthly_precipitations_*` | 4 文件，共同 14 列，存在 Jan–Dec 宽列 |
| `environment/water-body-testing-*` | 22 文件，共同 11 列表头 |
| `legal` 两个州级子目录 | 各 52 CSV，首行标题、次行空记录、第三行字段 |
| `legal/...Report_Type.csv` | 同一 CSV 前部能观察到多个不同结构块 |
| `wildfire/nifc*.csv` | 6 个 `.csv` 实际使用 TAB |
| `wildfire/noaa_wildfires_monthly_stats.csv` | 首两行为说明，第三行空白，第四行为实际表头 |
| `wildfire/NST-EST2024-POP.xlsx` | 标题与跨列多层头，后续出现年度列 |
| `legal` 部分 CSV、`wildfire` 说明 CSV | UTF-8 严格解码失败，前缀可通过 CP1252 解码 |

编码探针识别的是可用解码候选，实际全文件解码必须在正式 reader 中重新校验。

---

## 8.2 BI 与 FDA 的物理结论

本轮清单：

| 来源 | 湖数量 | 物理输入 |
|---|---:|---|
| BI-Bench | 83 | 868 CSV |
| FDABench | 10 | 65 Parquet |
| KramaBench | 6 | 1,742 多格式文件 |

**当前物化 BI-Bench 没有 XLSX。** 多工作表测试主要落在 Krama 的 `biomedical`。

BI 仍然存在严重的导出布局问题。

| BI Lake | 布局 |
|---|---|
| `101248502` | 77 列宽表，首列 country，其后为年份 |
| `103904845` | 24 CSV，包含多个 0-byte 导出 |
| `113826403` | `SalesPlan.csv` 61 列，日期作为列名 |
| `226605615` | `Daily_Cases.csv` 167 列 |
| `302735597` | `Budget.csv` 首行 325 列，只有 3 种不同 header 值 |
| `310701654` | `Repairs.csv` 首行 186 列，只有 4 种不同 header 值 |
| `365351831` | `Annual Revenue.csv` 首行 299 列，只有 9 种不同 header 值 |
| `481604864` | 54/55 列周度宽表，包含空 header |

全部 BI 湖清单中观察到 17 个零字节 CSV。

因此 M1 的高收益部分集中于多层表头、重复列、空文件、宽转长以及分片协议。

---

## 8.3 M1 最小算子集合

冻结五个 reader/registration 家族，三个布局恢复算子，一个组合算子。

| ID | 算子 | 实现 |
|---|---|---|
| R1 | `READ_DELIMITED` | Python csv + DuckDB / PyArrow |
| R2 | `READ_XLSX_BLOCK` | openpyxl 只读及 XML 元数据 |
| R3 | `READ_PARQUET` | PyArrow Dataset / DuckDB |
| R4 | `READ_JSON_RECORDS` | Python json + Arrow |
| R5 | `REGISTER_RESOURCE` | 文件元数据、文本行与定位锚点 |
| L1 | `DETECT_BLOCKS` | 标题、空行、数据块及尾注 |
| L2 | `COMPOSE_HEADER` | 多层字段名与重复列组 |
| L3 | `UNPIVOT_GROUP` | 年份、月份、日期、重复字段组 |
| F1 | `FOLD_FAMILY` | 跨文件的 typed UNION ALL |

不在 M1 实现：

```text
任意 PDF OCR
通用 HTML 页面理解
任意 GIS 空间分析
CDF 科学变量解释
SP3 轨道语义解析
NPZ 任意对象反序列化
任意 Python 源文件执行
任意自然语言 Reader DSL
```

这些资源全部进入物理注册表。

对于明显表格型的 TXT/DAT，可以复用 `READ_DELIMITED` 的受限 whitespace 模式；存在明确列宽规范时允许 `FIXED_WIDTH` 参数化解析。

HTML、GPKG、CDF 等在 `M1.1` 依据真实开发集覆盖损失再决定增加支持。

不得将未解析的资源伪装为成功恢复的表。

---

## 8.4 R1 — CSV 冻结规则

默认：

```python
DELIMITERS = (",", "\t", ";", "|")
ENCODINGS = ("utf-8-sig", "cp1252", "latin-1")
MAX_HEADER_SKIP = 32
MAX_HEADER_DEPTH = 4
PROBE_RECORDS = 128
MAX_BLOCKS = 16
```

步骤：

1. 保留文件相对路径、字节数、SHA-256。
2. 大小为 0 时登记 `EMPTY_NO_HEADER`。
3. BOM 优先，随后严格尝试编码列表。
4. 使用标准 CSV quoting 解析候选分隔符，不直接 `line.split(',')`。
5. 枚举 `(delimiter, skiprows, header_depth)`。
6. 排除非法 quoting、主体列数不稳定和无有效数据块候选。
7. 比较主体结构、表头证据和可回放性。
8. 输出 canonical reader 和备选 reader。

### 确定性 Reader 排序

对每个候选，取最多 128 条候选主体记录。

令：

- \(w\) 为主体众数宽度。
- \(n_w\) 为具有该宽度的记录数。
- \(n\) 为非空主体记录数。
- \(t\) 为存在明确类型一致性的列数量。
- \(h\) 为组合表头中具有有效区分力的字段数量。
- \(b\) 为无法解释的记录数量。

排序：

\[
\max^{lex}
\left(
\mathbf1[w>1],
\frac{n_w}{n},
n_w,
\frac{t}{w},
\frac{h}{w},
-b,
-skiprows,
-header\_depth
\right).
\]

在比较时，明显的标题、全空行和已识别的其他数据块不作为主体记录。对单列文件保留独立合法候选。

`header_depth=0` 表示 headerless。

当首行与后续行在各列上具有同一数值或日期类型模式，并且没有独立 header 证据时，优先 headerless。

以下特殊情况保留为竞争候选并进入布局槽位：

```text
全字符串列
重复日期 header
数值型年份 header
单行表
单列表
标题与注释混排
多个规则表块
```

### 全文件确认

探针完成后必须进行完整的 reader 验证。

```text
输入 record 数
有效 record 数
header / title 数
blank 数
footer 数
拒绝 record 数
输出列数
重复列位置
数据类型转换失败数
```

必须满足：

\[
N_{\mathrm{physical}}
=
N_{\mathrm{accepted}}
+
N_{\mathrm{accounted\ metadata}}
+
N_{\mathrm{rejected}}.
\]

以 CSV logical record 为计数单位，正确处理 quoted newline。

有无法解释的被拒绝行时，禁止将来源标为 `COMPLETE`。

`ignore_errors=true` 不能构成成功的全量恢复证据。

---

## 8.5 R2 / L1 / L2 — Excel 与多层表头

工作簿：

```python
openpyxl.load_workbook(
    path,
    read_only=True,
    data_only=True,
    keep_links=False
)
```

工作簿使用 sheet 名称与 ordinal 双重定位。

只读流无法提供完整合并单元格信息时，从 XLSX ZIP 中的 worksheet XML 获取合并区域与实际行号。

### 通用 block detector

对每个 sheet 或 CSV：

1. 查找第一个非空 record。
2. 枚举 0–4 层 header。
3. 对完全空白行形成分块候选。
4. 对连续多个宽度与类型显著不同的记录形成新块候选。
5. 特别保留同一物理宽度下占用列范围变化的情况。
6. 经主体结构一致性确认后建立独立 block。
7. 保存标题、说明、脚注作为原始证据。

`README` 之类名称仅作为文档候选提示。是否注册为表格还取决于实际结构。

### 多层表头

物理列 \(j\) 的 header path：

\[
H_j=(h_{1j},\ldots,h_{dj}).
\]

只在以下情况下允许组标题横向传播：

- XLSX 合并区域提供明确边界。
- 上层分组位置与下层重复字段序列形成一致的 block pattern。

不允许对所有空 header 进行无限 forward-fill。

生成：

```text
raw_name
header_path
physical_ordinal
stable_field_id
logical_display_name
target_safe_name
```

重复列使用 ordinal 区分：

```text
forecast__2025__amount__c017
forecast__2025__amount__c018
```

保留原始 header，不覆盖物理字段身份。

公式没有缓存结果时标记 `FORMULA_CACHE_MISSING`，禁止执行工作簿中的宏或外部链接。

---

## 8.6 L3 — Wide UNPIVOT

两个通用候选。

### 周期宽表

识别集合：

```text
四位年份
YYYY-MM
YYYY-MM-DD
可无歧义解析的日期时间
标准月份名
有独立起点或日期信息的周序号
```

候选要求：

\[
|P|\ge4,
\]

\[
\frac{|P|}{|A_{\mathrm{eligible}}|}\ge0.6.
\]

同时要求：

- 至少一个非周期字段，或者有独立来源行定位。
- 周期值可被一致地解析。
- 周期列测量类型兼容。
- 重复周期先检查多层 header 和指标分组。

输出：

\[
UNPIVOT(R,K,P)
\rightarrow
(K,period,value,rid,column\_ordinal).
\]

`rid` 与 `column_ordinal` 进入展开后的粒度。默认保留 NULL cell 的语义，NULL 行是否输出必须与源程序及目标编译行为一致。

### 重复列组

设下层 header 为：

\[
B_1,B_2,\ldots,B_k.
\]

若 \(k\ge2\) 且每个 \(B_i\) 具有相同的字段角色序列，并且上层存在不同的组标签，则生成：

\[
UNPIVOT\_GROUP(R)
\rightarrow
(K,group\_label,a_1,\ldots,a_m,rid,group\_ordinal).
\]

例如反复出现相同的 `(flag, measure)` 字段对。

### 防止假连接

被识别为一个周期维度候选的 76 个年份列，默认不作为 76 个独立 FK 生成器。

只有额外独立证据证明某列拥有单独的关系语义时解除该抑制。

原始宽表仍然保留，可与长表候选竞争。

---

## 8.7 R3 / R4 / R5

| 格式 | v1 行为 |
|---|---|
| Parquet | 读取 schema、row groups、嵌套类型，按需扫描列 |
| JSON array-of-records | 行表，保留嵌套字段 |
| JSON dict-of-scalars | 键值表 |
| JSON nested object | 保留父身份，子对象按路径建立候选 |
| JSON list | 列表类型，UNNEST 时保留 ordinal |
| TXT / MD / TEXT | 行锚点、标题层级、原始文本 |
| HTML | 文件登记及可安全读取的文本锚点 |
| XML / HDR | 物理登记与受限元数据读取 |
| PY | 仅文件登记，不 import、不执行 |
| 其他二进制 | REGISTERED_UNSUPPORTED |

JSON 空数组、NULL 与字段缺失必须分别统计。

---

# 9. 三层 Partition-Family Folding

## 9.1 第一层 PhysicalFileFamily

每个物理成员签名：

\[
s_f=
(
format,
reader,
header\_path,
type\_signature,
width,
unit\_signature,
path\_template
).
\]

路径候选模板从 basename 和相对目录提取：

```text
数字序号
ISO 日期
日期范围
年度
分区标识
可变类别 token
版本号
```

候选 blocking：

```text
相同物理格式
兼容 reader
相同或高度匹配的规范化字段路径
兼容列数、列类型和单位
存在可解释的路径变化
```

冻结默认：

- 字段顺序一致且签名一致时直接进入候选族。
- 字段名集合 Jaccard ≥0.9 时允许对齐核验。
- 字段新增、缺失、单位变化均保留 schema version。
- 完全不同角色的同构表保留竞争的 `DISTINCT` 解释。

空文件不能仅因路径规律自动获得有数据文件的全部语义。

## 9.2 第二层 LogicalSourceView

定义：

\[
\boxed{
L_F=
\biguplus_{f\in F}
Align(Read(f))
}
\]

追加技术来源信息：

```text
__wg_file_id
__wg_sheet_id
__wg_block_id
__wg_row_id
__wg_partition
__wg_version
```

逻辑源码仍然满足 bag semantics。

\[
|L_F|=\sum_{f\in F}|Read(f)|.
\]

允许：

- `UNION ALL BY NAME`。
- 有明确类型提升规则的字段对齐。
- 缺失列补充 typed NULL，并保留 `field_absent`。
- 通过来源名称提取可追溯的 partition 字段。

禁止：

- 隐式 `DISTINCT`。
- 无证据丢弃旧版本。
- 丢失来源文件定位。
- 把所有文件都包含相同数据类型当成同一事件的证明。

## 9.3 第三层 CanonicalEventView

仅在事件身份候选与冲突处理机制成立时生成：

\[
C_F=
Canonicalize(L_F,K_{\mathrm{event}},\rho).
\]

候选族类型：

```text
DISJOINT_PARTITIONS
OVERLAPPING_WINDOWS
SNAPSHOT_VERSIONS
REPLICATES
RELATED_SOURCES
UNRESOLVED
```

允许的 canonicalization：

| 依据 | 行为 |
|---|---|
| 确证互斥分区 | 保持 UNION ALL |
| 独立事件身份，重复且 payload 一致 | 可合并并保存全部 occurrence lineage |
| 独立身份，存在明确版本优先级 | 按版本契约选择 |
| 同键出现冲突 payload，无优先级规范 | 标记冲突，保留 bag |
| 缺少事件身份 | 不自动生成去重事件视图 |

第一轮已发现 astronomy 分片存在大量重叠。此次冻结保留这一风险，不增加未经证明的去重规则。

---

## 9.4 OB 多文件唯一合法编译条件

本轮直接使用公开 `LakeIndex.resolve` 与 Python `glob.glob` 进行只读文件名集合检查。

| Lake | Pattern | LakeIndex | glob.glob | 相等 |
|---|---|---:|---:|---|
| astronomy | `*.csv` | 1,438 | 0 | 否 |
| astronomy | `STORM-AI/warmup/v2/OMNI2/*.csv` | 715 | 715 | 是 |
| astronomy | `STORM-AI/warmup/v2/Sat_Density/*.csv` | 715 | 715 | 是 |
| astronomy | `STORM-AI/warmup/v2/GOES/*.csv` | 2 | 2 | 是 |
| legal | `csn-data-book-2024-csv/CSVs/*.csv` | 130 | 26 | 否 |
| legal | 单个州级子目录 `*.csv` | 52 | 52 | 是 |
| environment | `water-body-testing-*.csv` | 22 | 22 | 是 |
| environment | `monthly_precipitations_*.csv` | 4 | 4 | 是 |

`LakeIndex` 使用 `fnmatch`，其中星号可以跨越目录分隔符；普通 reader 使用 `glob.glob`。

最终强制：

\[
\boxed{
Files_{\mathrm{manifest}}
=
Files_{\mathrm{LakeIndex}}
=
Files_{\mathrm{reader}}
}
\]

以及：

\[
Rows_{\mathrm{reader}}
=
Rows_{\mathrm{native\ projected}}.
\]

每个成员的实际贡献也要检查，不能只比较合计记录数。

### 编译分派

```text
CompilePhysicalFamily(F)

1  若只有一个物理成员
       使用精确 raw.path

2  若全部成员为普通 CSV，且存在统一 parse
       尝试目录内的精确 glob
       同时验证 LakeIndex、glob 和实际 reader
       全部一致才采用

3  否则分割为最大合法可表达子族
       每个子族再次执行三集合检查

4  对不可 glob 化成员
       输出独立 raw dataset，使用精确路径
       需要组合时生成经过验证的 UNION ALL 来源视图
       分别记录物理锚点和派生来源

5  如果目标无法同时保持读取行为和物理锚定
       保留合法独立 dataset
       将跨文件逻辑组合留在 Native IR
       输出 ProjectionLossReport
```

合法普通 CSV 示例：

```json
{
  "source_kind": "csv",
  "raw": {
    "table": "series_raw",
    "path": "series/part-*.csv"
  },
  "parse": {
    "delimiter": ",",
    "header": true
  }
}
```

以下形式不得作为普通 CSV 多文件读取成功的依据：

```json
{
  "raw": {
    "path": "part-001.csv",
    "files": ["part-001.csv", "part-002.csv"]
  }
}
```

原因在于普通读取逻辑可能只消费 `raw.path`。

另外：

- Parquet 普通 reader 只对选择出的 `full` 路径调用读取，不能继承 CSV 的多文件承诺。
- `raw.table` 必须非空且唯一，使用目标合法名称。
- `source_file` 的 basename 可能重复，内部定位仍然使用完整相对路径。
- 多个解析变体必须分配不同的 raw table 或经过真实变体重载验证。
- 对 OB 的 SQL 来源依赖，v1 限制深度不超过官方加载器能完成的四轮，并以真实加载成功为准。
- 715×715 的物理关系展开风险必须进入编译预算和 projection report。

---

# 10. 统一实体、拓扑与条件候选生成

## 10.1 三模式宽表分解

| 模式 | 允许证据 | 禁止的断言 |
|---|---|---|
| Schema-only | DDL、字段名、类型、重复模板 | 实例唯一率、FD 通过率、未知编码常量 |
| Instance-supported | 上述证据及实例验证 | 从偶然唯一性推出业务身份 |
| Document-grounded | 上述证据及可定位规范 | 无原文锚点的规则常量 |

三种模式使用同一 `View` 和 `DecisionSlot`。

### 生成流程

```text
1. Tokenize physical field names
2. Detect repeated structural templates
3. Enumerate identity anchors
4. Build neighboring attribute bundles
5. Add approximate-FD supported bundles
6. Add cross-source reuse and role evidence
7. Generate split / keep / merge alternatives
8. Jointly optimize with association and identity slots
```

弱身份候选至少需要两类独立证据：

```text
IDENTIFIER_STRUCTURE
REPEATED_BUNDLE
APPROX_FD
EXTERNAL_REFERENCE
CROSS_SOURCE_REUSE
DOCUMENTED_ENTITY
```

明确的声明身份或独立引用目标可单独建立候选。

单个低 NDV 测量、状态值或布尔标志默认保留为属性。

`Schema-only` 下只要身份表达式存在，可以生成 `SUPPORTED` 候选。若没有任何合法身份字段，不虚构 URI 或 PK。

---

## 10.2 Association View

对桥表先构建独立关联视图：

\[
A=
\langle
Q_A,
K_A,
G_A,
\phi_A,
\mu_A,
\tau_A,
\pi_A
\rangle.
\]

再由拓扑槽位竞争。

| 结构特征 | 候选 |
|---|---|
| 两端 FK，组合键覆盖身份，无独立生命周期 | COLLAPSE / REIFY |
| 存在独立业务 ID | REIFY 优先候选 |
| 存在关系属性 | REIFY 或关系属性承载 |
| 关联表被第三方引用 | REIFY |
| 三个及以上独立端点 | REIFY 或原生 n-ary |
| 无足够语义证据 | UNRESOLVED |

禁止将三元关系无条件展开成三条独立二元关系。

若目标只能支持二元属性，允许将 Association View 实体化后连接各角色，保留原始三元关系实例身份。

---

## 10.3 三种继承与实体对齐

### 纵向

\[
PK_{\mathrm{child}}
\rightarrow PK_{\mathrm{parent}}.
\]

生成：

```text
普通 1:1
共享身份
父子继承
```

PK-to-PK 并不自动证明继承。需要额外的 subtype 或领域证据。

### 横向

\[
Q_C=Q_1\uplus Q_2.
\]

只有 namespace 和字段语义兼容时建立同概念 union。

多个物理映射可以共享同一业务概念。

### 单表条件

\[
Q_c=\sigma_{\phi_c}(R).
\]

guard 必须具有原始锚点：

```text
DDL ENUM / CHECK
规范声明
已存在物理编码值
合法代码字典
```

字段名包含 `type` 只能触发候选，不能授权生成任意具体字面值。

---

# 11. 冻结 L1/L2 六种微任务

## 11.1 模型职责

模型配置：

```json
{
  "model": "qwen3.8-27b-fp8",
  "temperature": 0,
  "chat_template_kwargs": {
    "enable_thinking": false
  }
}
```

仅在未来 Phase 3 使用既有批准的模型路由。本轮未调用模型。

微任务不接受任意程序、文件路径、SQL、Python、完整 YAML 或 Turtle 输出。

| Task | 输入 tokens | 输出 tokens | 候选上限 | 输出内容 |
|---|---:|---:|---:|---|
| `EntityBundleLabeling` | 5,000 | 400 | 6 | 单实体、字段束、共享概念、继承 |
| `RelationTopologyChoice` | 6,000 | 500 | 12 | binding、桥表解释、复合关系 |
| `ConditionalRoleJudgment` | 5,000 | 400 | 8 | role、guard、subtype、policy |
| `DocClauseToAST` | 7,000 | 1,600 | 32 nodes | 有证据锚点的有限 AST |
| `AttrSemanticsExtraction` | 5,000 | 500 | 8 | 单位、编码、NA、类型、约束 |
| `L2ConflictArbitration` | 12,000 | 800 | 8 | 完整合法局部 patch 的选择 |

每个普通调用解决一个竞争槽位或一组绑定完整的局部 patch。

候选 ID 指向由 L0 构造的完整语义对象。

L1 不能通过输出多个自由对象绕过组合约束。

### L2 触发条件

满足任一条件时可以进入 L2：

- 两个可行解释拥有互相冲突的独立声明。
- 未决身份影响至少 3 个下游已激活对象。
- 未决规则对不同执行结果存在可重放的敏感性反例。
- 跨分量接口产生新的证据。
- 规范定义与当前物理值域存在明确漂移。

L2 最多执行两轮，第二轮必须具有新的原始证据 ID 或新的反例。

相同模型重复回答不能增加独立证据数量。

---

## 11.2 完整有限 JSON Schema

**正式规范为 [phase0/schemas.json](./phase0/schemas.json)。**

文件中包含六个任务的完整 `input` 和 `output` Schema。以下生成器是同一规范的紧凑、可复制表示。

采用 [JSON Schema Draft 2020-12 的定长 tuple 语义](https://json-schema.org/understanding-json-schema/reference/array)，通过 `prefixItems` 和 `items:false` 固定每个节点参数的类型和数量。

```python
CAPS = {
    "EntityBundleLabeling":
        (5000, 400, 6,
         "SINGLE BUNDLE SAME_CONCEPT DISTINCT UNION INHERIT"),

    "RelationTopologyChoice":
        (6000, 500, 12,
         "BIND COLLAPSE REIFY UNRESOLVED CARD KEY"),

    "ConditionalRoleJudgment":
        (5000, 400, 8,
         "GUARD ROLE SUBTYPE POLICY"),

    "DocClauseToAST":
        (7000, 1600, 0, ""),

    "AttrSemanticsExtraction":
        (5000, 500, 8,
         "UNIT LABEL SENTINEL TYPE CONSTRAINT"),

    "L2ConflictArbitration":
        (12000, 800, 8, "PATCH"),
}

def E(words):
    return {"enum": words.split()}

def A(x, lo, hi, unique=False):
    return dict(
        type="array", items=x,
        minItems=lo, maxItems=hi,
        uniqueItems=unique
    )

def T(*xs):
    return dict(
        type="array",
        prefixItems=list(xs),
        minItems=len(xs),
        items=False
    )

def O(**p):
    return dict(
        type="object",
        properties=p,
        required=list(p),
        additionalProperties=False
    )

def S(n):
    return dict(type="string", minLength=1, maxLength=n)

def ids(prefix, n):
    return {"enum": [prefix + str(i) for i in range(n)]}


def schemas(name):
    _, _, cap, kinds = CAPS[name]

    s = ids("s", 64)
    e = ids("e", 32)
    o = ids("o", cap)
    n = ids("n", 32)

    cite = A(e, 1, 4, True)

    sym = T(
        s,
        E("SRC FIELD OUT LIT PARAM UNIT TYPE CLOCK ORDER PLAN EXPR"),
        S(48), S(160), e
    )

    anc = T(
        e,
        E("DDL DOC HEADER STAT WITNESS CONFLICT"),
        S(1200)
    )

    opts = (
        A(T(o, E(kinds), A(s, 1, 16, True), S(320)), 1, cap)
        if cap else {"const": []}
    )

    inp = O(
        task={"const": name},
        symbols=A(sym, 1, 64),
        evidence=A(anc, 1, 32),
        options=opts
    )

    abstain = O(
        abstain=E("NO_ANCHOR AMBIGUOUS CONFLICT UNSUPPORTED")
    )

    if cap:
        choice = O(
            pick=o,
            cite=cite,
            alt=A(o, 0, 3, True)
        )

    else:
        keys = A(n, 0, 8, True)
        outputs = A(T(s, n), 1, 12, True)

        node = {"oneOf": [
            T(E("SCAN LIT PARAM REF"), s),
            T(E("COL"), n, s),
            T(E("PROJECT"), n, outputs),
            T(E("FILTER UNION_ALL UNNEST"), n, n),
            T(E("UNPIVOT"), n, s),
            T(E("JOIN"), E("INNER LEFT SEMI ANTI"), n, n, n),
            T(E("GROUP_BY"), n, keys, outputs),
            T(E("WINDOW"), n, keys, s, outputs),

            T(E(
                "EQ NE LT LE GT GE AND OR MEMBER_OF "
                "ADD SUB MUL DIV RATIO ARG_MIN ARG_MAX"
            ), n, n),

            T(E(
                "NOT IS_NULL IS_EMPTY COUNT_ROWS COUNT "
                "COUNT_DISTINCT SUM MIN MAX AVG"
            ), n),

            T(E("CASE RANGE_CONTAINS"), n, n, n),
            T(E("CAST ROUND"), n, s),

            T(E("DATE_PART PERIOD_OF"), n,
              E("YEAR QUARTER MONTH WEEK DAY DOY HOUR"), s)
        ]}

        policy = {"oneOf": [
            T(n, E("unit rounding"), s, e),

            T(n, E("null_policy"),
              E("SQL3VL WILDCARD ERROR"), e),

            T(n, E("empty_collection_policy"),
              E("EMPTY_SET WILDCARD ERROR"), e),

            T(n, E("interval_boundary"),
              E("CC CO OC OO"), e),

            T(n, E("time_scope"),
              E("ROW FULL_PERIOD WINDOW"), e),

            T(n, E("filter_scope"),
              E("PRE_GROUP POST_GROUP OUTPUT"), e),

            T(n, E("participation"),
              E("REQUIRED OPTIONAL CONDITIONAL"), e),

            T(n, E("multiplicity"),
              E("AT_MOST_ONE EXACTLY_ONE ALL_MATCHES"), e),

            T(n, E("multi_match_reducer"),
              {"anyOf": [n, E("KEEP_BAG ERROR")]}, e),

            T(n, E("zero_denominator_policy"),
              E("NULL ERROR ZERO"), e),

            T(n, E("deduplication"),
              E("NONE EVENT_KEY"), e),

            T(n, E("parameter_policy"),
              E("FIXED REQUIRED OVERRIDABLE"), e)
        ]}

        choice = O(
            nodes=A(T(node, cite), 1, 32),
            root=n,
            key=keys,
            grain=keys,
            guard={"anyOf": [n, {"type": "null"}]},
            policies=A(policy, 0, 32, True)
        )

    draft = {
        "$schema": "https://json-schema.org/draft/2020-12/schema"
    }

    return draft | inp, draft | {
        "oneOf": [abstain, choice]
    }
```

### 输入 tuple 语义

```text
symbol =
    [symbol_id, kind, logical_type, display, origin_evidence_id]

evidence =
    [evidence_id, kind, bounded_source_excerpt]

option =
    [option_id, variant_kind, referenced_symbols, description]
```

`display` 和 `description` 仅供语义判断。实际类型值、物理定位符、规范常量和候选程序由 L0 的局部 symbol table 持有。

输入：

```json
{
  "task": "RelationTopologyChoice",
  "symbols": [
    ["s0", "SRC", "REL", "records", "e0"],
    ["s1", "FIELD", "Integer", "owner_id", "e0"],
    ["s2", "FIELD", "Integer", "parent_id", "e0"]
  ],
  "evidence": [
    ["e0", "DDL", "Column declarations and identity references"]
  ],
  "options": [
    ["o0", "BIND", ["s0", "s1", "s2"], "Self reference"],
    ["o1", "UNRESOLVED", ["s0"], "No committed relation"]
  ]
}
```

合法选择：

```json
{
  "pick": "o0",
  "cite": ["e0"],
  "alt": ["o1"]
}
```

合法弃权：

```json
{
  "abstain": "AMBIGUOUS"
}
```

### Schema 后置门

G0 完成静态 Schema 验证。G1 再执行动态引用检查。

```text
s0...sN 必须与实际输入 symbol 顺序完全一致
e0...eN 必须与真实可追溯证据对应
o0...oN 必须与实际候选对应
pick 必须存在于 options
alt 不得包含 pick
node 只能引用先前定义的 node
每个 node 和 policy 的证据必须存在
同一 node 的同一 policy 不能重复赋值
所有类型化 symbol 必须由 L0 创建
```

实现见 [phase0/bind.py](./phase0/bind.py)。

模型输出超过 token cap、JSON 解析失败或 Schema 无效，允许一次带错误位置的定点修复。再次失败则记录 `INVALID_PROPOSAL` 并回退原始合法候选集。

---

# 12. DocClauseToAST 的执行语义

## 12.1 四层最小 Grammar

### 第一层，关系算子

```text
SCAN       source_symbol
PROJECT    relation, [(output_symbol, expression)]
FILTER     relation, predicate
UNION_ALL  relation, relation
UNPIVOT    relation, registered_plan
UNNEST     relation, collection_expression
JOIN       mode, left, right, predicate
GROUP_BY   relation, keys, outputs
WINDOW     relation, partition_keys, frame_symbol, outputs
```

`SEMI_JOIN`、`ANTI_JOIN` 使用 `JOIN` 的 mode 表示。

`WINDOW` 的 `ORDER` symbol 包含：

```text
order expressions
ascending / descending
NULL ordering
frame type
lower bound
upper bound
tie policy
```

上述 symbol 全部由 L0 预先构造。

### 第二层，类型化表达式

```text
COL, LIT, PARAM, REF
EQ, NE, LT, LE, GT, GE
AND, OR, NOT
IS_NULL, IS_EMPTY
MEMBER_OF, RANGE_CONTAINS
ADD, SUB, MUL, DIV
CASE, CAST, ROUND
DATE_PART, PERIOD_OF
```

冻结参数顺序：

```text
COL(relation, field_symbol)
MEMBER_OF(value, collection)
RANGE_CONTAINS(value, lower, upper)
CASE(predicate, when_true, when_false)
CAST(expression, type_symbol)
ROUND(expression, rounding_symbol)
PERIOD_OF(timestamp, period, clock_symbol)
```

### 第三层，聚合

```text
COUNT_ROWS(relation)
COUNT(expression)
COUNT_DISTINCT(expression)
SUM(expression)
MIN(expression)
MAX(expression)
AVG(expression)
RATIO(numerator, denominator)
ARG_MIN(value, order_key)
ARG_MAX(value, order_key)
```

`ARG_MIN/MAX` 必须验证并列行为。无明确 tie policy 时发生并列，不能返回未经解释的单一目标。

`RATIO` 的第二个参数是分母唯一事实来源。

`ratio_denominator` 决策槽位选择对应的 expression ID，不再复制另一份公式。

### 第四层，契约属性

| 属性 | 值 |
|---|---|
| `unit` | L0 注册单位 symbol |
| `null_policy` | SQL3VL / WILDCARD / ERROR |
| `empty_collection_policy` | EMPTY_SET / WILDCARD / ERROR |
| `interval_boundary` | CC / CO / OC / OO |
| `time_scope` | ROW / FULL_PERIOD / WINDOW |
| `filter_scope` | PRE_GROUP / POST_GROUP / OUTPUT |
| `participation` | REQUIRED / OPTIONAL / CONDITIONAL |
| `multiplicity` | AT_MOST_ONE / EXACTLY_ONE / ALL_MATCHES |
| `multi_match_reducer` | Aggregate AST node / KEEP_BAG / ERROR |
| `zero_denominator_policy` | NULL / ERROR / ZERO |
| `deduplication` | NONE / EVENT_KEY |
| `rounding` | 注册的 mode、scale、stage |
| `parameter_policy` | FIXED / REQUIRED / OVERRIDABLE |

区间编码：

```text
CC = [a,b]
CO = [a,b)
OC = (a,b]
OO = (a,b)
```

在没有明确业务定义时，不能将集合 NULL 与空数组归一成同一种状态。

---

## 12.2 合法 AST 示例

以下为通用合成规范。

> 按账户汇总事件金额，计算其中标记事件金额占总金额的比率。

```json
{
  "nodes": [
    [["SCAN", "s0"], ["e0"]],
    [["COL", "n0", "s1"], ["e0"]],
    [["COL", "n0", "s2"], ["e0"]],
    [["COL", "n0", "s3"], ["e0"]],
    [["LIT", "s4"], ["e0"]],
    [["CASE", "n3", "n2", "n4"], ["e0"]],
    [["SUM", "n5"], ["e0"]],
    [["SUM", "n2"], ["e0"]],
    [["RATIO", "n6", "n7"], ["e0"]],
    [["GROUP_BY", "n0", ["n1"], [["s5", "n8"]]], ["e0"]]
  ],
  "root": "n9",
  "key": ["n1"],
  "grain": ["n1"],
  "guard": null,
  "policies": []
}
```

对应的符号：

```text
s0 = 事实来源
s1 = 账户字段
s2 = 金额字段
s3 = 标记字段
s4 = 类型化的加法单位元 0
s5 = 预分配的指标输出符号
```

零分母策略未在规范中给出，因此在 Reconciliation 时生成相应决策槽位。模型不能凭空声称其为声明语义。

---

## 12.3 允许的常量来源

```text
DDL_LITERAL
DOC_LITERAL
OBSERVED_DOMAIN_VALUE
CODE_DICTIONARY
MATHEMATICAL_IDENTITY
TYPED_QUERY_PARAMETER
```

其中：

- `MATHEMATICAL_IDENTITY` 仅限被算子语义证明必要的单位元及逻辑常量。
- 具体金额、比例、阈值、日期、编码、货币和业务倍率必须拥有独立原始来源。
- 原始文本只允许经可复现规则解析成 typed literal。
- 缺少字面值来源时使用 `PARAM` 或 `UNRESOLVED`。

业务金额除以某个常量、特殊取值的解释、业务周期等均不能从模型常识直接硬编码。

---

# 13. L0 Reconciliation 与 Drift Detection

## 13.1 固定流水线

```text
Raw document
    ↓
Anchored clauses
    ↓
L0 symbol and literal registry
    ↓
L1 finite AST proposal
    ↓
Schema and reference validation
    ↓
Type, scope, unit and grain checking
    ↓
Document-to-data reconciliation
    ↓
Alternative interpretation generation
    ↓
AdaptiveWitnessVerify
    ↓
WitnessCEGIS and Backbone
    ↓
Exposure policy
```

### Step 1 — 原始证据锚定

每条文档锚点：

```text
source_sha256
relative_path
heading_path
line_start
line_end
character offsets
excerpt_sha256
```

所有坐标以固定解码后的原始文本为准。禁止先用模型重写手册再作为唯一证据。

### Step 2 — Clause 归类

```text
DEFINITION
FORMULA
ENUMERATION
EXAMPLE
EXCEPTION
SCOPE
UNIT
ROUNDING
PARTICIPATION
```

`EXAMPLE` 默认不是 exhaustive enumeration。

### Step 3 — 类型与量纲

类型化检查：

\[
Unit(a+b)=Unit(a)=Unit(b).
\]

\[
Unit(a/b)=Unit(a)/Unit(b).
\]

\[
Unit(SUM(a))=Unit(a).
\]

\[
Unit(COUNT(a))=\mathrm{count}.
\]

同量纲比率可以得到无量纲值。

金额、笔数和比例不能由于都可转换成数字而互换。

### Step 4 — Enum drift

对规范列举的集合 \(D_{\mathrm{doc}}\) 和当前物理域 \(D_{\mathrm{obs}}\)：

\[
U=D_{\mathrm{obs}}\setminus D_{\mathrm{doc}},
\]

\[
M=D_{\mathrm{doc}}\setminus D_{\mathrm{obs}}.
\]

| 现象 | 处理 |
|---|---|
| 文档为示例，出现额外值 | 记录 `DOC_EXAMPLE_DRIFT` |
| 文档声明完整枚举，观察到额外值 | 建立冲突 |
| 文档值未在样本中出现 | 未观察，不直接反驳 |
| 字典没有覆盖真实代码 | 标记字典缺口 |
| 名称替换或匿名化 | 保留实际值域，记录潜在 alias |

现有公开归因报告已经指出，文档示例中的卡组织名称与实际匿名化值可能不一致，国家枚举也存在缺口。

因此模型提取的枚举必须做上述核对。

### Step 5 — 多条款定义冲突

对同一概念的多个公式建立：

\[
Definitions(m)=
\{(AST_i,Anchor_i,Scope_i)\}.
\]

比较：

```text
numerator
denominator
grouping grain
input population
calendar
unit
filter timing
rounding
```

以 `manual.md` L82 与 L225 类型的歧义为例：

- 保留两处原始证据。
- 将相关表述分别映射成可能的分子、分母 AST。
- 区分明确数学定义与描述性文字。
- 核验量纲和指标声明的取值范围。
- 构造能使两个公式产生差异的最小合成数据。

若某个解释违反明确数学定义或声明约束，学习联合反例。

若两个解释均合法，状态保留为 `UNDERDETERMINED`。

禁止根据下游任务哪一种解释正确率更高来直接改变候选语义。

### Step 6 — 空集合与 NULL 漂移

逐个集合字段：

\[
r_{\mathrm{null}}=
\frac{N_{\mathrm{null}}}{N},
\]

\[
r_{\emptyset}=
\frac{N_{\emptyset}}{N},
\]

\[
r_{\mathrm{missing}}=
\frac{N_{\mathrm{missing}}}{N}.
\]

只要 \(N_{\emptyset}>0\)，且空集合语义可能影响匹配，就创建 policy 候选。

当：

\[
r_{\emptyset}\ge0.10
\]

或两个解释改变至少 1% 的实际来源匹配集合时，登记 `HIGH_IMPACT_AMBIGUITY`，允许触发 L2。

该阈值只决定审查优先级。

**高空数组率不能单独证明空数组是通配符。**

### Step 7 — 反事实敏感性

对候选解释 \(h,h'\)：

\[
Sens_{\mathrm{match}}=
\frac{
|\{x:M_h(x)\ne M_{h'}(x)\}|
}{
|X|
}.
\]

对数值输出：

\[
Sens_{\mathrm{value}}=
\frac{
\sum_x|v_h(x)-v_{h'}(x)|
}{
\sum_x|v_h(x)|+\epsilon_{\mathrm{numeric}}
}.
\]

数值量纲相同且分母非零时计算相对误差。分母为零则单独报告绝对差值和 `undefined_relative_change`。

敏感性是风险，不是正确性标签。

---

# 14. Strict / Automatic 零泄露先验

## 14.1 基本决策

所有模式先运行相同的 Tier 0、Tier 1 和 Backbone。

Automatic 仅对 `UNDERDETERMINED` 的合法替代方案应用预注册执行策略。

Automatic 的决策不能改变历史事实、证据分类或 Backbone。

## 14.2 冻结先验表

| Slot | Strict | Automatic v1 | Assumption tag |
|---|---|---|---|
| 空集合 | 未决，依赖该解释的执行契约弃权 | 普通集合成员判断采用 EMPTY_SET | `EMPTY_SET_V1` |
| 明确为可选限制、且已有独立规范将缺省限制解释为无限制的集合 | 未决 | 可将空集合解释为 WILDCARD | `OPTIONAL_FILTER_EMPTY_ANY_V1` |
| 区间共享边界 | 未决 | 对连续、可排序区间采用 CO，即 `[lo,hi)` | `INTERVAL_CO_V1` |
| 多匹配 | 未决，交付全部匹配记录 | 默认 KEEP_BAG | `PRESERVE_MATCH_BAG_V1` |
| 多匹配且上层契约已指明加性总量、各贡献同量纲 | 未决 | 对全部匹配贡献 SUM | `ADDITIVE_SUM_ALL_V1` |
| 多匹配但上层要求单值且无加性证明 | 未决 | 交付匹配集合及待选 reducer，不擅自聚合 | `REDUCER_REQUIRED_V1` |
| 零分母 | 未决 | NULL，并输出 undefined 标志 | `DIV_ZERO_NULL_V1` |
| NULL 比较 | 未决或普通关系代数语义 | 默认 SQL3VL | `SQL_NULL_V1` |
| 无法辨识的业务分母 | 未决 | 保留参数，不提供任意分母 | 无 |
| 无声明的 rounding | 未决 | 保留精确中间结果，不隐式逐行舍入 | `NO_IMPLICIT_ROUND_V1` |

第二行额外要求独立的“可选限制”语义和缺省无限制的规范证据。仅观察到大量 `[]` 或 `NULL` 不足以触发。

第四、五行分别控制匹配保存与最终数值归约。

禁止以下全局默认：

```text
所有 [] 一律 wildcard
所有重复匹配一律 SUM
所有无匹配一律费用为零
所有分母一律 COUNT
所有 NULL 一律匹配任何值
```

---

## 14.3 联合策略应用

Automatic 不能逐个取值后跳过全局一致性。

```text
1. 找到 Tier-1 最优可行集合的代表解
2. 计算真正的 Backbone
3. 为未决槽位生成符合先验前提的期望赋值
4. 将这些赋值作为联合条件重新求解
5. 要求 Tier-1 仍达到最优值
6. 重新执行受影响的所有硬见证
7. 若联合先验不兼容，保留原始未决状态
```

最终决策记录：

```json
{
  "kind": "interval_boundary",
  "selected": "CO",
  "state": "UNDERDETERMINED",
  "backbone": "UNDERDETERMINED",
  "param": "OVERRIDABLE",
  "exposure": "CONDITIONAL",
  "assumption_tag": "INTERVAL_CO_V1"
}
```

### 零泄露要求

先验文件预注册：

```text
policy_version
canonical_policy_json
sha256
registration_time
applicability_conditions
alternative_order
```

只允许引用结构类型、明示业务性质和独立规范。

禁止出现 benchmark、具体湖 ID、任务 ID、领域字段名、已知答案、历史最优规则选择。

已观察过的公开分析结果意味着当前先验属于回顾性设计。上述机制能够冻结后续行为及数据访问边界，但不能将已看过的公开开发集重新定义为独立盲测集。

---

# 15. 冻结 ContractIR Python 规格

以下定义对应 [phase0/ir.py](./phase0/ir.py)，可以直接复制到未来的 `witnessgraph/ir.py`。

Python 版本固定为 3.12。

```python
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal


def enum(name, words):
    return StrEnum(name, {s: s for s in words.split()})


ObservationScope = enum(
    "ObservationScope",
    "SCHEMA DOCUMENT PHYSICAL LOGICAL CANONICAL SYNTHETIC",
)

Completeness = enum(
    "Completeness",
    "ABSENT SCHEMA_ONLY SAMPLE PARTIAL COMPLETE",
)

EvidenceState = enum(
    "EvidenceState",
    "DECLARED VERIFIED_INSTANCE SUPPORTED "
    "UNDERDETERMINED CONTRADICTED UNOBSERVABLE",
)

ParamPolicy = enum(
    "ParamPolicy",
    "FIXED REQUIRED OVERRIDABLE",
)

ExposurePolicy = enum(
    "ExposurePolicy",
    "DIRECT CONDITIONAL CANDIDATE BLOCKED",
)

SourceBindingKind = enum(
    "SourceBindingKind",
    "SAME_ROW SELF_REFERENCE DIRECT_JOIN "
    "VIA_ASSOCIATION GUARDED_CONSTANT",
)

Backbone = enum(
    "Backbone",
    "DETERMINED UNDERDETERMINED UNKNOWN",
)

Stage = enum(
    "Stage",
    "DRAFT NATIVE PROJECTED RELEASED REJECTED",
)

IDs = tuple[str, ...]
Pairs = tuple[tuple[str, str], ...]
Target = Literal["ob", "burr", "dab"]

frozen = dataclass(
    frozen=True,
    slots=True,
    kw_only=True,
)


@frozen
class SourceRef:
    id: str
    kind: str
    path: str
    sha256: str
    locator: str
    completeness: Completeness


@frozen
class FieldRef:
    id: str
    owner: str
    ordinal: int
    raw: str
    name: str
    dtype: str
    unit: str | None
    nullable: bool | None
    lineage: IDs


@frozen
class Atom:
    id: str
    kind: str
    dtype: str
    value_json: str
    anchors: IDs


@frozen
class Expr:
    id: str
    op: str
    args: IDs
    dtype: str
    unit: str | None
    slots: Pairs


@frozen
class View:
    id: str
    kind: str
    q: str
    k: IDs
    g: IDs
    guard: str | None
    namespace: str | None
    binding: SourceBindingKind | None
    roles: Pairs
    slots: Pairs
    sources: IDs
    evidence: IDs


@frozen
class Evidence:
    id: str
    claim: str
    root: str
    anchors: IDs
    test: str
    scope: ObservationScope
    completeness: Completeness
    scope_hash: str
    state: EvidenceState
    support: tuple[int, int] | None


@frozen
class DecisionSlot:
    id: str
    kind: str
    domain: IDs
    selected: str | None
    backbone: Backbone
    state: EvidenceState
    param: ParamPolicy
    exposure: ExposurePolicy
    evidence: IDs
    proof: str | None
    assumption_tag: str | None = None


@frozen
class ConflictWitness:
    id: str
    check: str
    scope_hash: str
    anchors: IDs
    expected: str
    observed: str
    replay: str
    support: Pairs


@frozen
class ConflictClause:
    id: str
    scope_hash: str
    forbidden: Pairs
    witness: str
    minimal: bool


@frozen
class ProjectionLossReport:
    target: Target
    native_hash: str
    emitted: Pairs
    omitted: Pairs
    changed: Pairs
    readback_hash: str


@frozen
class Snapshot:
    id: str
    parent: str | None
    stage: Stage
    revision: str
    native_hash: str
    roots: IDs
    dependencies: Pairs
    gates: Pairs
    targets: Pairs
    losses: tuple[ProjectionLossReport, ...]
```

11 个核心 dataclass。其他状态全部由枚举、不可变 ID 表及索引表示。

---

## 15.1 字段的严格解释

| 字段 | 语义 |
|---|---|
| `SourceRef.path` | 相对于授权物理输入根的路径 |
| `SourceRef.locator` | canonical JSON，描述文件、sheet、block、行区间等 |
| `FieldRef.owner` | 来源或视图 ID |
| `FieldRef.ordinal` | 从 0 开始的物理列位置 |
| `FieldRef.raw` | 未修改的原始字段名 |
| `FieldRef.name` | 稳定的逻辑名称 |
| `Atom.value_json` | 规范化的类型化常量、参数、clock、frame 或 plan |
| `Expr.args` | 有序参数引用 |
| `Expr.slots` | `(role, slot_id)` |
| `View.q` | 唯一关系 DAG 根 |
| `View.k` | 身份表达式 ID 列表 |
| `View.g` | 粒度表达式 ID 列表 |
| `View.guard` | 引用已存在的布尔 AST，不重复保存公式 |
| `View.roles` | `(role_name, binding_id)` |
| `View.slots` | `(slot_kind, slot_id)` |
| `Evidence.root` | 独立证据来源 ID |
| `Evidence.support` | 分子、分母；分母为 0 时使用 None |
| `DecisionSlot.proof` | 已验证替代解或穷尽证明记录的 digest |
| `ConflictWitness.replay` | 可重放验证 AST 或检查计划 ID |
| `ConflictClause.forbidden` | 有序的 `(slot_id, value_id)` tuple |
| `Snapshot.dependencies` | `(consumer_id, dependency_id)` |
| `Snapshot.targets` | `(target_name, artifact_digest)` |
| `Snapshot.gates` | `(gate_id, validation_record_digest)` |

### 内容寻址

规范序列化：

```python
import hashlib
import json
from dataclasses import asdict


def canonical_json(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def digest(value):
    return hashlib.sha256(
        canonical_json(value).encode("utf-8")
    ).hexdigest()
```

全局要求：

- 精确 Decimal、Fraction、日期和字节值使用固定类型标签编码。
- 有序参数保留顺序。
- 无序 evidence/role/slot 集合先按稳定 ID 排序。
- 禁止 Python 进程随机 `hash()` 作为持久化 ID。
- semantic ID 内容 hash 排除对象自身 ID、运行时间及模型调用时间。
- schema version、solver version、候选语法版本写入 revision。
- 同一 semantic object 与不同 observation 的证据记录分别寻址。

---

## 15.2 六证据状态与可辨识性

| EvidenceState | 含义 |
|---|---|
| `DECLARED` | 原始 DDL 或明确规范支持 |
| `VERIFIED_INSTANCE` | 对完整、指定作用域的数据验证通过 |
| `SUPPORTED` | 有正支持，仍缺少足够身份或业务证明 |
| `UNDERDETERMINED` | 至少两个证据最优解释仍然可行 |
| `CONTRADICTED` | 存在明确反例或互斥强声明 |
| `UNOBSERVABLE` | 缺少所需数据、执行能力或观测范围 |

`DETERMINED` 属于 Backbone 枚举。

以下组合都是合法的：

```text
DECLARED + DETERMINED
VERIFIED_INSTANCE + DETERMINED
SUPPORTED + DETERMINED
UNDERDETERMINED + UNDERDETERMINED
UNOBSERVABLE + UNKNOWN
```

`SUPPORTED + DETERMINED` 只说明在当前有限候选及证据规则下，存在唯一首选解释。

### 作用域矩阵

| 观测条件 | 允许结论 |
|---|---|
| SCHEMA + SCHEMA_ONLY | 可声明 PK/FK、类型和结构候选 |
| PHYSICAL + SAMPLE | 样本统计、真实局部冲突 |
| LOGICAL + COMPLETE | 当前逻辑来源精确 UCC、IND、分布 |
| CANONICAL + COMPLETE | 当前事件解释下的精确结果 |
| DOCUMENT + COMPLETE | 已读取规范范围内的明确语义 |
| SYNTHETIC + COMPLETE | 程序行为通过合成测试 |

样本中的重复对能否反驳唯一性，取决于其 occurrence 身份、namespace 和输入范围是否可靠。

样本中没有重复不能证明全局唯一。

缺失匹配尤其依赖目标完整性。

---

## 15.3 Exposure Policy

| 条件 | 发布策略 |
|---|---|
| 硬证据明确，行为验证通过 | DIRECT |
| 实例验证通过，长期业务含义未证明 | CONDITIONAL |
| Automatic 使用假设 | CONDITIONAL |
| 未决且无安全默认 | CANDIDATE |
| 缺少执行前提 | CANDIDATE |
| 存在已确认矛盾 | BLOCKED |
| 目标不能表达关键约束 | 对相应目标 BLOCKED 或显式省略 |

对不确定的关键语义，允许发布上游的安全子程序。

例如业务归约不确定，但所有匹配记录已经能够可靠计算，则可以交付匹配集合与未决 reducer。

---

# 16. Snapshot 状态机与 Day-1 G0–G9

## 16.1 状态转移

```text
                     G0–G6
  DRAFT ─────────────────────────> NATIVE
    │                                │
    │ failure                        │ G7–G8
    ▼                                ▼
 REJECTED                         PROJECTED
                                     │
                                     │ G9
                                     ▼
                                  RELEASED
```

任何阶段发生失败：

```text
保留原始 RELEASED snapshot
保存失败 patch
保存冲突、损失与失败原因
不得覆盖已发布文件
```

`NATIVE` 表示内部合法快照。

`PROJECTED` 表示指定目标编译及回读通过。

`RELEASED` 表示发布 manifest 完成原子提交。

不同任务只运行适用的目标投影。例如 OB 湖不需要生成物理上无意义的 Burr 映射才能发布。

---

## 16.2 冻结 G0–G9

| Gate | 强制检查 | 失败行为 |
|---|---|---|
| **G0** | 输入输出 Schema、AST operator、参数个数、节点上限 | 拒绝 proposal |
| **G1** | 所有引用存在、局部 ID 合法、DAG 不成环、字段绑定唯一 | 拒绝 patch |
| **G2** | 常量来源、文档锚点、文件 hash、访问白名单 | 拒绝并记录 audit |
| **G3** | 表达式类型、单位、粒度、时间范围、NULL 规则 | 产生类型冲突 |
| **G4** | 身份 namespace、字段归属、角色、复合键、关联拓扑 | 产生结构冲突 |
| **G5** | 硬物理见证及 completeness 条件满足，未知结果不冒充精确通过 | 生成 witness 或未决 |
| **G6** | 联合 nogood、依赖闭包、Backbone、全局定义一致性 | 重新求解受影响分量 |
| **G7** | 目标表达能力、投影损失、关键语义不可静默降级 | 拒绝相应目标对象 |
| **G8** | 官方 validator、实际 reader、完整回读、语义差分 | 拒绝目标发布 |
| **G9** | revision、依赖失效、完整快照 manifest、原子提交 | 保留旧快照 |

G5–G6 对 `UNOBSERVABLE` 的检查含义是准确记录原因，禁止未验证的候选以 `VERIFIED_INSTANCE` 发布。

---

## 16.3 增量提交

对于补丁 \(\Delta\)：

\[
Affected(\Delta)=
\Delta\cup ReverseReachable(\Delta).
\]

失效范围包括：

```text
reader change
    -> profiles
    -> keys
    -> joins
    -> witnesses
    -> clauses
    -> derived metrics
    -> compiled targets
```

`scope_hash` 至少覆盖：

```text
data hash
reader hash
folding interpretation
identity namespace
time scope
policy assumptions
candidate grammar version
verification semantics version
```

因数据或语义变化而失效的 clause 必须重新验证后才能复用。

### 发布事务

```text
runs/<run_id>/
    staging/<snapshot_id>/
    snapshots/<snapshot_id>/
    CURRENT
```

步骤：

1. 在同一文件系统内生成新的 staging 目录。
2. 写入 immutable objects 和目标产物。
3. 执行 G0–G9。
4. 计算并核对 manifest hash。
5. 将 staging 原子移动到完整快照位置。
6. 使用 `os.replace()` 原子更新 `CURRENT`。
7. `fsync` 文件及必要父目录。

禁止直接追加或重写已发布 snapshot。

### 初始快照策略

首次合法快照优先生成最小真实物理模型和可支持的声明结构。

默认预算：

```text
前 15%    首次合法发布目标
中间 70%  候选生成、共享验证和优化
后 15%    最终编译、校验、发布
```

初始快照未完成时不得消耗全部预算执行高阶语义搜索。

---

# 17. 三目标 Compiler 冻结不变量

## 17.1 通用接口

```python
class TargetCompiler:
    def capabilities(self):
        ...

    def project(self, native_snapshot):
        ...

    def serialize(self, projection, staging_dir):
        ...

    def validate(self, staging_dir):
        ...

    def readback(self, staging_dir):
        ...

    def compare(self, projection, readback):
        ...
```

必须满足：

\[
\boxed{
Normalize(Readback(Compile(h)))
=
Normalize(Project_{\mathrm{supported}}(h)).
}
\]

不要求目标语言表达所有 Native IR 对象。

要求所有省略、变化和信息损失登记。

```text
EXACT
RENAMED
STRUCTURAL_LOSS
SEMANTIC_LOSS
UNSUPPORTED
REJECTED
```

`ProjectionLossReport` 中的映射键必须覆盖所有计划投影对象。

---

## 17.2 OB — Ossie + EOB

官方代码锚点：

```text
OntologyBench/harness/guide/check_eob.py
OntologyBench/harness/guide/ossie/validation/validate.py
OntologyBench/harness/eob_t1/score/core.py
OntologyBench/harness/eob_t1/score/layers.py
OntologyBench/harness/eob_t1/score/parsecheck.py
OntologyBench/gold_tools/verify/eobverify.py
```

最后一个路径仅使用公开 reader 实现。Phase 1 在授权物理输入与合成数据上执行预测侧检查。

### 文件不变量

```text
<unit>.semantic_model.yaml
<unit>.ontology.yaml
<unit>.mapping.yaml
```

| 对象 | 必须成立 |
|---|---|
| Version | `0.2.0.dev0` |
| Semantic model | name 非空，datasets 非空 |
| Dataset | name、source、实际可绑定字段 |
| Field | name、expression.dialects 非空 |
| Dialect | v1 优先 `ANSI_SQL` |
| Datatype | 仅目标允许枚举 |
| EOB | 每个 scope 最多一个 EOB extension |
| Extension.data | JSON 字符串 |
| Ontology | 非空 concept 数组 |
| Mapping | 正确绑定 ontology_ref / semantic_model_ref |

datatype：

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

### 数据集最小合法模板

```yaml
version: 0.2.0.dev0
name: sm
datasets:
  - name: observations
    source: raw.obs_raw
    fields:
      - name: event_id
        datatype: Integer
        expression:
          dialects:
            - dialect: ANSI_SQL
              expression: '"Event ID"'
    custom_extensions:
      - vendor_name: EOB
        data: '{"source_kind":"csv","raw":{"table":"obs_raw","path":"observations.csv"},"parse":{"header":true,"delimiter":","}}'
```

### 物理与语义不变量

| 项目 | 检查 |
|---|---|
| 原始列绑定 | 裸标识符或正确引用的物理列 |
| 复合 PK | `primary_key` 为完整字段数组 |
| UNIQUE | 数组的数组 |
| grain | 与记录粒度一致 |
| grain_unique | 必须有可靠唯一性依据 |
| Join | `from_columns/to_columns` 等长、逐位对应 |
| Composite join | 完整保留列对集合 |
| SELF_REFERENCE | 两端实际列不同 |
| Cardinality | EOB 明确四态映射 |
| Non-equi | 完整可执行 condition，包含全部必要等值条件 |
| Derived metric | 真实表达式、聚合和字段引用 |
| Conditional mapping | mapping 根 EOB，合法 target、when、完整 roles |
| `requires` | ValueType 可定位、非平凡布尔谓词 |

Cardinality 的目标映射：

```text
UU -> one_to_one
UN -> one_to_many
NU -> many_to_one
NN -> many_to_many
```

关系扩展：

```yaml
relationships:
  - name: event_owner
    from: events
    to: owners
    from_columns: [owner_id, region]
    to_columns: [owner_id, region]
    custom_extensions:
      - vendor_name: EOB
        data: '{"cardinality":"many_to_one","join_type":"equi"}'
```

### Ontology 与 Mapping

```text
EntityType / ValueType
extends = concept name array
identify_by = relationship name array
requires = predicate string array
```

`mapping.expression` 必须引用实际存在的 `dataset.field`。

复合身份通过合法 referent mapping、共享身份关系或已注册的派生字段表达。

`conditional_mappings.roles` 对关系目标必须等于：

\[
\{owner\ concept\}
\cup
\{declared\ role\ names\}.
\]

### `requires` 独立执行门

```yaml
requires:
  - "value BETWEEN 0 AND 1"
```

执行：

```text
物理字段绑定
    -> ValueType
    -> requires
    -> ancestor requires
    -> 替换 value
    -> DuckDB EXPLAIN
    -> 实际执行
    -> 正负合成样例
```

以下不能作为有效语义约束：

```text
TRUE
1=1
value IS NOT NULL
value <> ''
length(value) > 0
```

官方评分器的抽样、容错与语法检查不替代 WG 的内部行为证明。

### G8 验收顺序

```text
1. YAML safe_load
2. 三个 Ossie schema validator
3. check_eob 返回 0 errors
4. 预测侧 raw 规范化
5. LakeIndex.resolve
6. 官方 reader / UnitDB.load
7. 检查实际输出列和 field_err
8. DuckDB EXPLAIN 及必要 SQL 执行
9. 比较 reader、Native IR 行数及匹配语义
10. 记录全部目标投影损失
```

若当前环境的 validator 报告缺少 `sqlglot`，必须记录：

```text
official_sql_validation = SKIPPED
wg_duckdb_validation = PASSED / FAILED
```

不能把第一项记成 SQL 验证成功。

本轮合成样例已经通过两文件 `raw.path` glob、三份 Ossie Schema、`check_eob` 和实际两行回读。

---

## 17.3 Burr — JsonMapping → Turtle → D2RQMapping

### 输入顶层

```json
{
  "classes": [],
  "object_properties": [],
  "data_properties": [],
  "translation_tables": []
}
```

### 硬不变量

| 对象 | 冻结规则 |
|---|---|
| ClassMap | 唯一 `name`，实际业务 `class` |
| `id` | 单个 URI pattern 字符串 |
| 复合身份 | 一个字符串包含多个 `@@table.column@@` |
| `join` | 每个数组元素恰好一个物理等式 |
| `condition` | 每个数组元素一个原子条件 |
| `mapping_id` | 全局稳定唯一 |
| Property source | `belongsToClassMap` |
| Object target | `refersToClassMap` |
| Data column | 实际 `table.column` |
| datatype | 完整尖括号 XSD IRI |
| SAME_ROW | 不产生虚假 join |
| SELF_REFERENCE | 完整真实自引用列对 |
| n-ary | 经关联对象保留关系实例身份 |

合法示例：

```json
{
  "classes": [
    {
      "name": "ItemMap",
      "class": "Item",
      "id": "/@@item.id@@/@@item.region@@"
    },
    {
      "name": "OwnerMap",
      "class": "Owner",
      "id": "/@@owner.id@@/@@owner.region@@"
    }
  ],
  "object_properties": [
    {
      "mapping_id": "ItemOwner",
      "property": "ownedBy",
      "belongsToClassMap": "ItemMap",
      "refersToClassMap": "OwnerMap",
      "join": [
        "item.owner_id = owner.id",
        "item.region = owner.region"
      ]
    }
  ],
  "data_properties": [
    {
      "mapping_id": "OwnerLabel",
      "property": "label",
      "belongsToClassMap": "OwnerMap",
      "column": "owner.label",
      "datatype": "<http://www.w3.org/2001/XMLSchema#string>"
    }
  ],
  "translation_tables": []
}
```

### 条件编译子集

默认允许下列原子比较经过真实往返核验：

```text
t.x = 1
t.x <> 1
t.x < 1
t.x <= 1
t.x > 1
t.x >= 1
t.kind = 'supported_literal'
```

复合 AND：

```json
{
  "condition": [
    "t.kind = 'a'",
    "t.active = 1"
  ]
}
```

不得将以下表达式直接认为受支持：

```text
裸列名
单字符串中的 AND / OR
IN
BETWEEN
IS NULL
复杂函数
SQL alias
任意 SQL 查询
```

先通过 capability fixture 再允许加入支持集合。

尤其要检测大小写敏感字面值的语义变化。

### 运行隔离

每个场景、每个并发进程使用独立 cwd。

```text
.tmp/burr/<unique_attempt>/
    evaluator/mapping_parser/d2rq_mapping/templates/
    output.ttl
    temp_mapping_file.ttl
```

必要条件：

```text
Burr 公开 evaluator 代码路径加入 sys.path
复制必要的公开 Jinja 模板到隔离 cwd
使用公开 base_meta 构造合成回读
wandb 离线 no-op
PYTHONDONTWRITEBYTECODE=1
禁止联网
禁止写入原项目目录
```

原因是实际解析器：

```text
JsonMapping.to_D2RQ_Mapping()
    -> 写 output.ttl

D2RQMapping.parse_mapping()
    -> 写 temp_mapping_file.ttl
    -> 调用 wandb.save
```

模板加载器依赖相对路径。

### 三重回读

```text
输入 JsonMapping
    ↓
Turtle RDF Graph
    ↓
D2RQMapping classes / relations
```

分别验证：

1. RDF Graph 的类、datatype IRI、translation 和 parent 声明。
2. D2RQ ClassMap 的 URI 物理组成列、join 和 conditions。
3. PropertyBridge 的源端点、目标端点、类别、物理列及条件集合。

本轮实测复合 join 和两个分开的条件均成功往返。

`subClassOf` 在当前实现存在独立的模板及解析语义限制。必须单独检查父类集合与 URI 身份，不能只依赖 mapping 等价函数。

### Burr 数据完整性

公开打包代码 `baselines_eval/converters.py:246–351` 中：

```python
max_rows_per_table = 5000
```

因此将 Burr 打包实例默认视为 `SAMPLE`，除非打包 manifest 独立证明某表包含全部记录。

RBA 类无实例输入属于 `SCHEMA_ONLY`。

DDL 与导出字段存在差异时分别登记：

```text
ddl_columns
exported_columns
bindable_columns
unavailable_columns
```

未出现在可绑定输入中的特殊字段不得被静默引用。

---

## 17.4 DABstep — `CatalogLayer(WitnessGraphLayer)`

未来 adapter 必须使用：

```python
layer = CatalogLayer(
    WitnessGraphLayer(snapshot)
)
```

内部索引字段命名：

```python
class WitnessGraphLayer:
    def __init__(self, snapshot):
        self._catalog = ...
        self._graph = ...
        self._index = ...
```

禁止设置 `.store`，避免触发现有 CatalogLayer 的父 term 重映射逻辑。

### 白名单

构建器只访问：

```text
acquirer_countries.csv
fees.json
manual.md
merchant_category_codes.csv
merchant_data.json
payments-readme.md
payments.csv
```

构建阶段不接收任何 question、task ID、任务族或答案。

### 原生接口

```python
def manifest(self) -> str:
    ...

def execute(self, name: str, args: dict) -> dict:
    ...
```

```text
browse_semantics(query, kind, limit)
resolve_semantics(mentions, context)
```

| 参数 | 冻结行为 |
|---|---|
| Browse item cap | 6 |
| Resolve mention cap | 5 |
| Browse 字段 | id、name、kind |
| CatalogLayer 截断阈值 | >26,000 字符 |
| WG Resolve P50 | ≤8,000 字符 |
| WG Resolve P95 | ≤16,000 字符 |
| WG 单次内部硬上限 | 16,000 字符 |
| 目录层截断率 | 0 |

字符长度按照目标包装器的真实编码计算：

```python
size = len(json.dumps(
    payload,
    ensure_ascii=False,
    default=str,
))
```

不能使用压缩 JSON 的长度代替实际 wrapper 长度。

本轮冒烟检查验证 `26,000` 字符完整保留、`26,001` 字符被截断。

---

## 17.5 `wg-contract-1` Payload

冻结形状：

```json
{
  "schema": "wg-contract-1",
  "roots": ["m0"],
  "complete": true,
  "executable": true,
  "params": [],
  "nodes": [
    {
      "id": "r0",
      "op": "SCAN",
      "args": ["source0"],
      "dtype": "REL"
    },
    {
      "id": "f0",
      "op": "COL",
      "args": ["r0", "amount"],
      "dtype": "DECIMAL",
      "unit": "currency"
    },
    {
      "id": "m0",
      "op": "SUM",
      "args": ["f0"],
      "dtype": "DECIMAL",
      "unit": "currency"
    }
  ],
  "sources": [
    {
      "id": "source0",
      "name": "events",
      "fields": ["amount"]
    }
  ],
  "checks": [],
  "assumptions": [],
  "unresolved": [],
  "missing": []
}
```

`complete` 表示依赖闭合。

`executable` 表示当前执行所需的策略与参数均已满足。

二者必须分离。例如一个完整返回的契约可以因为必填参数未提供而无法直接执行。

### 依赖闭合

设请求根集合 \(R\)。

\[
Closure(R)=
\mu X.
\left(
R\cup\bigcup_{v\in X}Dep(v)
\right).
\]

必须包含：

```text
来源表及字段
身份与粒度
全部谓词和常量
单位与换算
时间输入范围
中间聚合
匹配参与性
多重性及 reducer
空值与区间策略
未决参数
必要验证条件
```

### 预算不足时的行为

依次执行：

1. 删除非必要描述和重复证据文本。
2. 对共享 AST 节点进行 ID 复用。
3. 压缩局部 ID，保留完整关系依赖。
4. 按完整根契约为单位减少返回集合。
5. 单个根仍无法闭合时返回可继续解析的子契约。

```json
{
  "schema": "wg-contract-1",
  "roots": ["m0"],
  "complete": false,
  "executable": false,
  "params": [],
  "nodes": [],
  "sources": [],
  "checks": [],
  "assumptions": [],
  "unresolved": [],
  "missing": ["subcontract_4"]
}
```

不得在 JSON 字符串中间截断 DAG。

### 公平 Solver 协议

```text
arm = rigor_py
max_turns = 10
max_tokens_per_call = 2048
temperature = 0
enable_thinking = False
forced_final = 按原有 runner 行为
```

保持相同的 Python、SQL、文档及 browse/resolve 工具。

主实验仅交付声明式契约。完整 SQL/Python 模板作为独立实验臂。

不得将 `trace_log` 的 1,500 字符预览长度视为模型实际收到的上下文长度。

---

# 18. WG-L0、E0 与 WG-27B 的统一执行流

## 18.1 最终 DAG

```text
                  Authorized physical inputs
                               │
                 Source registry + recovery
                               │
                 Three-layer family folding
                               │
                 Typed source and evidence IR
                               │
                ┌──────────────┴──────────────┐
                │                             │
          L0 deterministic              L1/L2 proposals
          candidate generation          Phase 3 only
                │                             │
                └──────────────┬──────────────┘
                               │
                     Frozen finite domains
                               │
                       WitnessCEGIS
                        ↑         ↓
                    AdaptiveWitnessVerify
                               │
                     Backbone + policy
                               │
                      Native snapshot
                               │
              ┌────────────────┼───────────────┐
              │                │               │
            OB               Burr           DABstep
              │                │               │
              └────────────────┼───────────────┘
                               │
                      G7–G9 + publish
```

## 18.2 实验臂精确定义

| 实验臂 | 候选 | WitnessCEGIS | AdaptiveVerify | 同一 compiler | 建图 LLM |
|---|---|---|---|---|---:|
| Original | 原始 baseline | 原有 | 原有 | 原有 | 历史 |
| E0 | 固定原始可恢复对象 | 不增补语义 | 仅一致性检查 | 是 | 0 |
| L0-DM | 直接映射与声明结构 | 是 | 是 | 是 | 0 |
| L0-Full | 全部确定性有限候选 | 是 | 是 | 是 | 0 |
| WG-27B-L1 | L0 + L1 | 是 | 是 | 是 | 27B |
| WG-27B | L0 + L1 + L2 | 是 | 是 | 是 | 27B |

### L0-DM

允许：

```text
最小物理解析
直接表与属性映射
DDL 主外键
声明约束
显式规范化类型
必要目标序列化
```

不生成：

```text
隐式实体束
非声明竞争身份
探索性复合 join
条件角色竞争
模型业务公式
```

它仍然运行相同的两个算法。有限域通常只有单一合法解释。

### L0-Full

在 L0-DM 上增加：

```text
完整物理恢复与 folding
字段 profiling
minimal UCC
精确 IND 与 fan-out
近似 FD
竞争实体身份
关系拓扑候选
条件适用性
确定性可发现的基本契约
联合反例传播
Backbone
Automatic / Strict 交付
```

### E0

允许：

- datatype 规范化。
- 原始存在的物理引用唯一限定。
- 已有表达式的无损语法恢复。
- YAML/JSON/Turtle 合法序列化。
- 原有映射引用的一致性修复。

禁止：

- 新建原始不存在的业务类。
- 新建原始不存在的业务关系。
- 新增条件、公式、业务常量。
- 调用模型重建丢失对象。
- 从目标映射中修复语义。

无可恢复对象时：

```text
E0_UNRECOVERABLE
```

本阶段只允许使用已授权且明确隔离的预测产物或合成产物。Burr 历史预测与目标文件可能存在同名风险，必须通过单独授权的预测清单导入，禁止直接遍历 Burr 映射目录。

---

## 18.3 H1 / H2 的因果归因

**L0-DM 与 L0-Full 能提前验证整个确定性系统是否具有价值。两者之间的总体增益不能直接证明 H1 或 H2 的净贡献。**

因为它们同时改变了候选召回、数据 profiling、物理恢复和联合选择。

因此 Phase 1 保留以下三个配对控制。

| 对照 | 固定项 | 唯一变化 |
|---|---|---|
| DM vs Full | 编译器、输入、预算 | 整体确定性能力 |
| E1-off vs E1-on | 同一候选池、相同独立证据 | 独立局部选择 vs 联合 CEGIS |
| Verify-direct vs Verify-shared | 同一程序、候选顺序、精确检查 | 逐候选执行 vs 共享执行 |

E1-off 仍然遵守类型和声明硬约束。

它对每个局部槽位独立排序，不进行跨槽位联合优化。发现执行冲突时弃权或按固定局部规则回退，禁止使用 joint clause 的传播能力。

H2 使用两个实验：

1. 等候选、等精度下的成本和结果等价。
2. 等墙钟预算下完成验证的候选数量与最终质量。

这是论文必须保留的控制。

---

# 19. 精确 Dev Slice

清单已经写入 [phase0/manifest.py](./phase0/manifest.py)。

## 19.1 OB-18

### BI-Bench 8 湖

| ID | 结构覆盖 |
|---|---|
| `101248502` | 年份宽表与假边抑制 |
| `103904845` | 零字节和参数型导出 |
| `108449512` | 大型 CSV，约 702 MB |
| `113826403` | 日期宽表、参数及多文件 |
| `229334275` | 52 个小文件与弱字段语义 |
| `302735597` | 325 列重复 header |
| `365351831` | 299 列多层年度 header |
| `481604864` | 周列、空 header、日期结构 |

### FDABench 4 湖

```text
genes
superstore
soccer_2016
world_development_indicators
```

### KramaBench 6 湖

```text
archeology
astronomy
biomedical
environment
legal
wildfire
```

总计：

\[
8+4+6=18.
\]

以上 18 个湖的公开物理目录均已核实存在。

清单覆盖 1,934 个物理文件，包括 156 个所选 BI 文件、36 个所选 FDA 文件及全部 1,742 个 Krama 文件。

---

## 19.2 Burr-20

根据现有公开评测报告登记的实际 `scenario_id`，选择 16 个 Micro 和 4 个 Real-world。

```text
micro__attributes__boolean_relation__beverages
micro__attributes__weak_entity__hotel
micro__basic__no_fk_available__movie_director_simple
micro__complex__scenario_e__paper
micro__hierarchy__normalized__reviewer_1
micro__hierarchy__denormalized__reviewer_1
micro__nm_tables__general__employee_skill
micro__nm_tables__additional_attributes__group_1
micro__nm_tables__composite_keys__university_1
micro__nm_tables__ternary_relation__textbook_course_instructor
micro__normalized__multiple_concepts_same_table__library
micro__normalized__same_concept_multiple_tables__library
micro__normalized__same_concept_in_same_table__friendship
micro__one_to_n__binary_n1_with_extra_table__extra_attribute
micro__one_to_n__binary_reflexive_n1__boss_employee
micro__one_to_one__binary_one_to_one_single_relation__marriage
real_world__iswc
real_world__mondial
real_world__npd
real_world__rba
```

覆盖：

```text
布尔条件
弱实体
无声明 FK
条件子类型
纵向继承
反规范化继承
普通桥表
带属性桥表
复合键桥表
三元关联
同表多实体
横向同概念
同概念不同角色
额外关系表
自引用
同表 1:1
大型真实 schema
Schema-only
```

全部 20 个 ID 与公开汇总报告的 ID 集核对成功。

构建器输入仍然只允许使用合法的匿名物理包。

```text
opaque_unit_id = hash(canonical_input_manifest)
```

不向构建器暴露场景目录名称。

现有 `discover_burr_scenarios()` 会检查目标映射文件，因此在当前红线下禁止调用这一发现函数。使用冻结的 evaluator-side ID 清单和经授权的物理输入清单完成绑定。

---

## 19.3 DABstep Open-80

来源仅为已公开的两个 Open split 所对应的 ID 与公开任务族元数据。

选择规则：

```python
from hashlib import sha256

def select_dev(ids):
    return sorted(
        sorted(
            ids,
            key=lambda s: (
                sha256(("wg-dev-v1/" + s).encode()).digest(),
                s,
            ),
        )[:10],
        key=int,
    )
```

每个公开任务族最多取 10 题。

| 公开任务族 | 数量 | 精确 task IDs |
|---|---:|---|
| `easy::fraud_analytics` | 8 | 14, 17, 18, 22, 29, 48, 53, 61 |
| `easy::general_analytics` | 10 | 1, 7, 9, 26, 27, 31, 51, 65, 66, 68 |
| `easy::not_applicable` | 2 | 62, 71 |
| `hard::average_fee` | 10 | 1275, 1278, 1295, 1297, 1299, 1300, 1312, 1538, 1577, 1674 |
| `hard::counterfactual_aci` | 10 | 2699, 2703, 2708, 2713, 2719, 2728, 2755, 2769, 2770, 2771 |
| `hard::fee_delta` | 10 | 1892, 2316, 2385, 2477, 2481, 2482, 2484, 2506, 2538, 2550 |
| `hard::fee_ids` | 10 | 1467, 1470, 1489, 1502, 1504, 1684, 1744, 1752, 1780, 1791 |
| `hard::general_analytics` | 10 | 842, 1217, 1434, 1439, 1440, 1455, 1459, 1460, 1507, 2664 |
| `hard::total_fees` | 10 | 1721, 1722, 1728, 1729, 1738, 1739, 1747, 1819, 1837, 1851 |
| **总计** | **80** | **80 个不同 ID** |

按数值排序、每行一个 ID、末尾换行的 SHA-256：

```text
a5f11f0efcce84ec725db87bae99c7740b596ea60802eea480fb140b6420c9ab
```

规定：

- Open-80 使用同一个七文件建图 artifact。
- 80 题只供评测侧使用。
- 建图产物必须在读取任何开发问题前冻结。
- Open-200 作为后续完整公开回归。
- 封存盲测集继续完全隔离。

---

# 20. 工程目录与实施顺序

Phase 1 的工程目录建议建立在未来授权的独立项目根下。本轮不进入既有基线项目创建代码。

```text
witnessgraph/
    __init__.py
    config.py
    ir.py
    canonical.py
    registry.py

    recovery/
        detect.py
        delimited.py
        xlsx.py
        columnar.py
        layouts.py
        folding.py

    evidence/
        ddl.py
        profile.py
        claims.py
        scopes.py

    candidates/
        keys.py
        joins.py
        bundles.py
        topology.py
        contracts.py

    solver/
        factors.py
        components.py
        search.py
        cegis.py
        backbone.py

    verify/
        indexes.py
        structural.py
        signatures.py
        masks.py
        interval.py
        replay.py
        dispatch.py
        conflicts.py

    induction/
        schemas.py
        symbols.py
        prompts.py
        reconcile.py
        policies.py

    compiler/
        base.py
        ob.py
        burr.py
        dab.py
        readback.py

    runtime/
        snapshot.py
        gates.py
        catalog.py

    build.py

wg_experiments/
    manifests/
        ob_dev18.json
        burr_dev20.json
        dab_dev80.json
    controls/
        e0.py
        l0_dm.py
        e1_local.py
        verify_direct.py
    runners/
        ob.py
        burr.py
        dab.py
    validation/
        smoke.py
        behavior.py
        leakage.py
    reports/
        paired.py
        attribution.py
        performance.py
    tests/
```

`wg_experiments` 可以依赖 `witnessgraph`。

`witnessgraph` 不允许依赖 `wg_experiments`。

推断核心不得 import benchmark evaluator、任务 manifest 或历史实验结果。

---

# 21. Phase 1 — WG-L0 实施路线

## 21.1 第一批，基础对象与资源边界

| 顺序 | 文件 | 完成标志 |
|---:|---|---|
| 1 | `config.py` | 冻结版本、阈值及资源预算 |
| 2 | `ir.py` | 复制并正式验证 Phase-0 类型 |
| 3 | `canonical.py` | 稳定序列化及内容 hash |
| 4 | `registry.py` | 物理清单、授权来源、定位符 |
| 5 | `evidence/scopes.py` | scope 和 completeness 状态规则 |
| 6 | `runtime/snapshot.py` | staging、提交、回滚 |
| 7 | `runtime/gates.py` | G0–G9 框架 |

第一批必须先完成输入及写入边界测试。

---

## 21.2 第二批，M1 与声明结构

| 顺序 | 文件 | 完成标志 |
|---:|---|---|
| 8 | `recovery/detect.py` | delimiter、编码、header、block |
| 9 | `recovery/delimited.py` | CSV 与 headerless 完整读取 |
| 10 | `recovery/xlsx.py` | sheet、block、header path |
| 11 | `recovery/columnar.py` | Parquet、JSON、资源登记 |
| 12 | `recovery/layouts.py` | 周期和重复列组 UNPIVOT |
| 13 | `recovery/folding.py` | 三层折叠及 manifest 检查 |
| 14 | `evidence/ddl.py` | DDL、PK、FK、CHECK 注册 |

验收优先使用本轮六个 Krama 湖识别出的结构及合成复制布局。

---

## 21.3 第三批，三目标最小 compiler 与 E0

| 顺序 | 文件 | 完成标志 |
|---:|---|---|
| 15 | `compiler/base.py` | capabilities、projection 和 loss |
| 16 | `compiler/ob.py` | 三文件最小真实模型 |
| 17 | `compiler/burr.py` | JsonMapping 与模板隔离 |
| 18 | `compiler/dab.py` | 基础 declarative DAG |
| 19 | `compiler/readback.py` | 三侧 AST 与目标回读 |
| 20 | `controls/e0.py` | 固定原始语义的 compilation control |
| 21 | `controls/l0_dm.py` | L0-DM 初始合法快照 |

**第一份可以发布的产物必须在复杂候选推断之前出现。**

---

## 21.4 第四批，最小统一推断

| 顺序 | 文件 | 完成标志 |
|---:|---|---|
| 22 | `verify/indexes.py` | dictionary、PLI、频率索引 |
| 23 | `verify/structural.py` | UCC、FD、IND、fan-out |
| 24 | `verify/replay.py` | DuckDB 参考执行 |
| 25 | `verify/conflicts.py` | 联合反例与安全最小化 |
| 26 | `solver/factors.py` | 有限域目标与硬约束 |
| 27 | `solver/components.py` | 超图与接口分治 |
| 28 | `solver/search.py` | 精确 B&B |
| 29 | `solver/cegis.py` | 主求解及联合反例 |
| 30 | `solver/backbone.py` | 经验证的反向求解 |

Phase 1 可以直接将 [reference.py](./phase0/reference.py) 作为规格对照。

正式实现需要补充因子缓存、证据追踪、分量日志和实际物理 verifier 接口。

---

## 21.5 第五批，确定性候选与完整 WG-L0

```text
31  candidates/keys.py
32  candidates/joins.py
33  candidates/bundles.py
34  candidates/topology.py
35  candidates/contracts.py
36  verify/signatures.py
37  verify/dispatch.py
38  build.py
39  wg_experiments/runners/
40  wg_experiments/validation/
```

Phase 1 的最低执行器必须具备：

```text
P1 PLI
P2 Key frequencies
P3 Signature grouping
P8 Exact replay
```

其他策略通过统一 dispatch 接口暂时退回 P8。Phase 2 再进行 P4–P7 的生产级优化。

因此 WG-L0 在 Phase 1 已经运行完整的两个算法流程。

Phase 2 进一步扩大优化路径、候选空间和复杂结构覆盖。

---

# 22. Day-1 行为测试冻结

Phase 1 的开工交付清单包括 WG-L0、E0、独立实验 runner 和下列行为测试；完整 Dev 验收是进入下一阶段的硬门槛，不能预先假设一个自然日内一定完成。

## 22.1 最低 120 个独立合成行为测试

| Family | 数量 | 必须覆盖 |
|---|---:|---|
| UCC、复合键、复合 IND | 15 | 单列误导、组合唯一、NULL、最小性 |
| 参与性与 LEFT JOIN | 10 | 必须、可选、条件参与、空目标 |
| Bridge 和共享身份 | 15 | 两端角色、三元关系、额外属性 |
| 近似 FD 与宽表 | 10 | 近唯一键、重复支持、冲突属性 |
| Discriminator / Role | 10 | 缺失常量、重叠 guard、自引用 |
| 分区与版本 | 10 | 重叠窗口、同名文件、版本冲突 |
| 集合与区间 | 15 | NULL、[]、边界、缺失字段 |
| 月度、比率与 reducer | 15 | 输入范围、零分母、逐行舍入 |
| 联合 nogood / Backbone | 10 | 联合冲突、接口条件、替代解 |
| 编译与快照 | 10 | 往返丢失、注入失败、原子回滚 |
| **合计** | **120** | |

每项测试必须具有明确预期行为，覆盖不同结构。

随机种子、字段改名、列顺序变化和规模参数化属于附加 metamorphic tests，不得通过复制同一测试关系凑足 120。

### 必做差分测试

```text
PLI                   == 朴素逐行分组
Frequency join        == DuckDB 实际 join
Tuple IND             == 完整 tuple membership
Signature matching    == 逐 occurrence 匹配
Sparse histogram      == 逐谓词计算
Dense Zeta            == Sparse histogram
Target multiset       == 逐行完整匹配多重集合
Branch-and-bound      == 小规模 exhaustive search
Backbone              == 所有最优解交集
Projection readback   == 支持子集的规范化原生图
```

要求整数、布尔、ID、多重集合及 decimal 比较精确一致。

浮点测试必须按预先定义的算子数值容差单独记录，不能用宽松容差覆盖逻辑差异。

---

## 22.2 Phase-1 Binary Go Gate

| 检查 | PASS |
|---|---|
| 输入访问审计 | 0 次越界 |
| 既有仓库写入 | 0 |
| WG-L0 建图 LLM calls / tokens | 0 / 0 |
| 独立行为测试 | ≥120，全部通过 |
| Solver 与穷举 | 所有受测有限域一致 |
| CEGIS 正确排除 | 0 个已知真实可行解被错误排除 |
| Backbone | 0 个伪 DETERMINED |
| Synthetic hub | 与未分治参考解一致 |
| 超时 | 全部返回 UNKNOWN 或合法旧快照 |
| 原生来源登记 | 100% |
| DDL 声明登记 | 100%，不丢复合组成列 |
| 关键引用完整性 | 0 个悬空引用 |
| Folded source | manifest 与实际读取集合一致 |
| OB Dev18 | 18/18 三文件格式、validator 及目标绑定通过 |
| Burr Dev20 | 20/20 受支持映射完整往返 |
| DABstep 基础契约 | 七文件登记，闭合与字符预算通过 |
| E0 | 不添加新业务含义，损失与不可恢复情况完整登记 |
| 失败注入 | 旧 RELEASED snapshot 始终可用 |
| 静默语义损失 | 0 |
| 复现性 | 相同输入、配置、预算下已完成结果 digest 一致 |

额外报告：

```text
requested_sources
registered_sources
parsed_sources
unverified_sources
requested_fields
emitted_fields
omitted_fields
accepted_views
unsupported_views
projection_losses
verified_components
timed_out_components
```

必须防止通过空 ontology、空 JSON 映射或过度省略获得漂亮的格式通过率。

格式、物理覆盖和语义质量分别报告。

任何红线失败、伪证据、错误 nogood、错误 Backbone 或静默语义改变，直接判为 No-Go。

---

# 23. Phase 2–4 路线

## Phase 2 — 完成 H1 / H2 的确定性算法实验

目标：

```text
完整竞争身份与关联拓扑
三模式宽表分解
结构化反例最小化
跨组件接口条件求解
P4 Bitmap
P5 Sparse histogram
P6 Dense Zeta
P7 Interval index
共享执行器真实资源成本
```

冻结实验：

| Experiment | 对照 |
|---|---|
| `E1-local` | 同一候选池，局部选择 |
| `E1-joint` | 同一候选池，联合 CEGIS |
| `E2-identity-off` | 禁止隐式实体竞争 |
| `E2-identity-on` | 三模式分解 |
| `E3-guard-off` | 无条件角色竞争 |
| `E3-guard-on` | 条件与继承 |
| `M4-direct` | 所有程序独立回放 |
| `M4-shared` | 启用共享执行 |
| `M4-signature-off` | 保留其余执行优化 |
| `M4-zeta-off` | 保留其余执行优化 |

H2 的基本要求：

\[
Result_{\mathrm{direct}}
=
Result_{\mathrm{shared}}.
\]

主报：

```text
wall time
peak RSS
bytes scanned
candidate programs verified
predicate evaluations
verified / generated ratio
counterexamples learned
target-ID equality
```

建议预注册一个实用性门槛。

至少在一个具有足够负载的真实或独立生成工作负载上实现：

\[
Speedup\ge2
\]

或：

\[
VerifiedCandidates_{\mathrm{shared}}
\ge2\cdot VerifiedCandidates_{\mathrm{direct}}
\]

并保持精确性。

这是研究目标，尚无本轮实测性能结论。

---

## Phase 3 — 接入 WG-27B

实施顺序：

```text
1. Local symbol registry
2. 六种 Schema 与受限解析
3. Prompt rendering
4. L1 ordinary choice tasks
5. DocClauseToAST
6. L0 reconciliation
7. Drift and sensitivity checks
8. L2 conflict arbitration
9. Strict / Automatic modes
10. Native snapshot replay
```

每次 L1/L2 产生的新候选均进入新 epoch。

```text
epoch 0 = L0
epoch 1 = L0 + validated L1
epoch 2 = epoch 1 + validated L2
```

不得让模型直接修改已发布图。

实验臂：

```text
L0-Full
WG-27B-L1
WG-27B-L1-L2
WG-27B-Strict
WG-27B-Automatic
```

比较单位至少包括：

- 新候选数量。
- 有效证据增加量。
- 已解决的未决槽位。
- 新发现的冲突。
- 模型导致的错误提案。
- 自动拒绝率。
- 额外 tokens 和墙钟成本。

---

## Phase 4 — H3 检索与正式评测

固定同一 Native Snapshot，比较：

| Arm | 内容 |
|---|---|
| E4 | 基础结构化契约 |
| E5-a | 普通语义检索 |
| E5-b | 依赖闭合检索 |
| E5-c | 依赖闭合 + 阶段验证条件 |
| E5-SQL | 单独的 SQL 模板实验 |
| E6 | 固定算法与预算下的模型能力对照 |

主实验固定：

```text
相同 solver
相同最大轮数
相同工具集合
相同生成上限
相同建图输入权限
可比的实际 resolve 信息预算
```

公开样本回归完成后，再依据未来独立授权开展正式目标评分或新盲测。

现有红线下，不启动任何要求访问目标映射或封存数据的正式评分过程。

---

# 24. 论文最小主张与最终风险

## 24.1 三条研究假设

**H1 — Joint semantic synthesis**

相同候选空间和证据下，具有联合物理反例反馈的视图合成，能够提高业务身份、复合关系及竞争拓扑的选择质量。

**H2 — Shared exact verification**

谓词相关等价类压缩和自适应索引允许在固定计算预算下精确验证更多候选视图程序。

**H3 — Dependency-closed delivery**

在相同输出图、下游求解器和信息预算下，依赖闭合的可执行契约交付能够减少输入范围、匹配多重性和归约语义遗漏。

论文标题可以收束为：

> **WitnessGraph: Evidence-Constrained Synthesis of Executable Semantic Views over Heterogeneous Data Lakes**

12 页正文建议：

| 内容 | 篇幅 |
|---|---:|
| Introduction | 1 |
| Problem and finite view language | 1.5 |
| WitnessCEGIS | 2 |
| AdaptiveWitnessVerify | 2 |
| Contract induction and compilation | 1.5 |
| Experiments | 3 |
| Related work and conclusion | 1 |

---

## 24.2 剩余风险

| 风险 | 已冻结的解决边界 | 是否阻塞 Phase 1 |
|---|---|---|
| 有限候选召回不足 | 独立统计生成、裁剪与选择损失 | 否 |
| 不可辨识业务语义 | Backbone、Strict、Automatic | 否 |
| 大分量指数增长 | 条件分治、节点与时间预算、UNKNOWN | 否 |
| 不安全联合 clause | 完整依赖切片、全扩展证明、穷举对照 | 否 |
| Maximum-entropy 未校准 | 明确 assumption、单独消融 | 否 |
| MDL 编码偏差 | 仅 Tier-2 同证据比较 | 否 |
| Signature 不充分 | 精确回放和结果差分 | 否 |
| Krama 非核心格式 | 显式资源登记与后续覆盖审查 | 否 |
| OB SQL validator 跳过检查 | DuckDB 独立执行门 | 否 |
| Burr parser 丢失部分语义 | RDF 与 D2RQ 双层回读 | 否 |
| 公开开发集观察偏差 | 预注册、隔离、未来独立泛化 | 否 |
| 真实 H1/H2/H3 增益尚未知 | 配对控制实验 | 否 |
| 正式独立盲测 | 待未来明确授权 | 不影响当前实现 |

剩余理论限制有三个。

1. 一般有限域联合推断仍然具有指数级最坏复杂度。
2. 可辨识性限定于候选语言、独立证据和当前观测范围。
3. 未校准的风险先验和结构 MDL 属于可证伪的决策机制，不能提供业务真实性保证。

这三项已经明确进入算法定义及实验解释，不需要继续修改主架构。

---

# 25. 最终冻结清单

| 设计项 | 决议 |
|---|---|
| 统一 View IR | **FROZEN** |
| \(K\) 与 \(G\) 独立 | **FROZEN** |
| 六证据状态 | **FROZEN** |
| Backbone 独立维度 | **FROZEN** |
| WitnessCEGIS | **FROZEN** |
| AdaptiveWitnessVerify | **FROZEN** |
| Tier A–E | **FROZEN** |
| 三层词典序目标 | **FROZEN** |
| Python B&B 主求解器 | **FROZEN** |
| Hub 条件分治 | **FROZEN** |
| 八路径 dispatch | **FROZEN** |
| 三模式宽表分解 | **FROZEN** |
| 三层 Partition Folding | **FROZEN** |
| 六种微任务与 JSON Schema | **FROZEN** |
| 单一事实来源 AST | **FROZEN** |
| Strict / Automatic | **FROZEN** |
| 11 个 ContractIR dataclass | **FROZEN** |
| G0–G9 | **FROZEN** |
| 三目标编译不变量 | **FROZEN** |
| E0 / L0-DM / L0-Full | **FROZEN** |
| OB-18 / Burr-20 / Open-80 | **FROZEN** |
| 最低 120 个语义测试 | **FROZEN** |
| 独立 `wg_experiments/` | **FROZEN** |

### Phase-0 参考规格复验命令

在本设计目录执行：

```bash
export PY=/data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/python
export TMPDIR="$PWD/.tmp"
export TMP="$TMPDIR"
export TEMP="$TMPDIR"
export HOME="$TMPDIR"
export XDG_CACHE_HOME="$TMPDIR/cache"
export PYTHONDONTWRITEBYTECODE=1

"$PY" -B -m phase0.check
"$PY" -B -m phase0.oracle_checks
"$PY" -B phase0/adapter_smoke.py

"$PY" -B phase0/layout_probe.py > .tmp/layout_recheck.json
cmp phase0/layout.json .tmp/layout_recheck.json
```

本轮已实际完成以上对应检查。

---

# 最终裁决

**Phase 0 可以结束。**

当前没有必须再进行一轮整体理论设计才能开始实现的阻塞项。建议下一阶段切换至 `high`，按冻结规格实施和逐模块审计。

第一阶段的最终产物只有四个：

```text
1. E0 compilation-only control
2. WG-L0-DM
3. WG-L0-Full
4. ≥120 independent behavioral tests
```

第一阶段禁止引入 27B 补齐底层恢复、求解和编译缺陷。

整个 WitnessGraph v1 的核心最终只剩下一个最优化问题和一个验证接口。

\[
\boxed{
h^*=
\arg\max_{h\models F_{\mathrm{hard}}}^{lex}
\big(
D,I,S,-L_C,
U_{\mathrm{semantic}},
\Delta_{\mathrm{MDL}}
\big)
}
\]

\[
\boxed{
Verify(h,\mathcal D,\mathcal E)
\longrightarrow
\begin{cases}
\text{Scoped verified evidence},\\
\text{Certified joint nogoods},\\
\text{Explicit unknowns}.
\end{cases}
}
\]

通过反向求解，将最优程序进一步分解为：

\[
\boxed{
\text{Determined semantics}
\quad+\quad
\text{Explicit alternatives}
\quad+\quad
\text{Auditable assumptions}.
}
\]

**这就是 WitnessGraph v1 的完整核心算法。可以开工。**