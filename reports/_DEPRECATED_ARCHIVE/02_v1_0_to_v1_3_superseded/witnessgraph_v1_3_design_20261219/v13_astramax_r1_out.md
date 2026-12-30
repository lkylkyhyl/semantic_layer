# WitnessGraph v1.3 算法优化方案 · Round 1

## 核心结论

建议将 v1.3 定位为一次**证据驱动的候选空间扩充与联合验证机制升级**，保持现有 Qwen3.8-27B、WitnessCEGIS 和严格验证框架，集中解决三个问题：

1. **发现能力**。在固定预算下，把原来无法进入求解域的关系转化为可验证的结构假设。
2. **辨识能力**。区分真正互斥的解释与可以同时成立的关系，通过新的、可复核的证据改变决策；无法区分时保留歧义。
3. **交付能力**。保证已验证关系从原生 IR 到目标表示的语义和数据范围可追踪、可回放。

我认为最值得投入的研究方向是 **A1 角色约束补提名 + A2 逻辑端点恢复 + B1/B2 证据驱动的关系消歧**。A3 非唯一关系具有较高研究价值，但应采用独立的关系类型和安全边界，分阶段开放。

有三个容易被低估的发现：

- 109 条有键未测量的漏边中，按现有分词方式重新分析，107 条单列关系里只有 **17 条属于完整 token 后缀匹配**。简单扩展 `_year` 类规则的覆盖面有限。
- 31 条已测未保留的漏边中，**30 条的最佳行覆盖低于 50%**，其中 9 条完全没有匹配。这里大部分应保留现有保护。
- 40 个存在条件映射的 OB 湖中，13 个已经输出条件映射，但只有 **1 个取得非零得分**。当前瓶颈同时涉及语义表达和目标映射质量。

**分析边界**：本轮严格只读，未修改源码、测试或评测目录，未执行回放脚本、调用模型或访问留出集及外部真值。已读取指定主稿、配套脚本、重点源码并复算明细。工具对大型文件单次读取存在 1 MiB 截断，`OB_edges.csv` 中 Krama 的 environment、legal 部分中间明细未完整取得。93 湖全部 962 条记录、astronomy 全部 19 组以及 99 湖汇总均完整取得。下文不对缺失的 Krama 逐边记录作推断。

文中新增阈值均为**建议预注册的初始实验配置**，尚未经过 v1.3 实验验证。

---

# 一、失败归因再核验与根因排序

## 1.1 先统一评价口径

### OB 的三个不同统计口径

基于 `OB_units.csv` 直接复算：

| 指标 | BI-83 | FDA-10 | Krama-6 | 99 湖等权 |
|---|---:|---:|---:|---:|
| Objective | 0.41377 | 0.45410 | 0.14233 | 0.40139 |
| Join 入域召回 | 66.72% | 87.18% | 10.14% | 65.35% |
| Join 最终召回 | 56.70% | 86.68% | 8.14% | 56.78% |
| Join F1 | 0.58416 | 0.81910 | 0.10000 | 0.57855 |
| Join Semantic F1 | 0.53396 | 0.81910 | 0.07667 | 0.53505 |
| OFF + UNDERDETERMINED | 149 | 3 | 38 | 190 |

用户提供的 OB 主结果 `0.3367` 可以从三个任务组的 Objective 等权平均复现：

\[
\frac{0.413771+0.454100+0.142333}{3}=0.336735
\]

这对 v1.3 的研究设计非常重要。

**Krama 虽然只有 6 湖，却占上述综合评分的三分之一权重。** 如果只优化常规 BI 表上的候选提名，可能在 99 湖等权召回上取得明显提升，最终主指标的增幅仍然有限。

入域前损失在 99 湖等权口径下为：

\[
R_{\rm probe}=0.6896739,\quad
R_{\rm domain}=0.6535433,\quad
R_{\rm pub}=0.5678262
\]

\[
\frac{1-R_{\rm domain}}{1-R_{\rm pub}}
=80.1661\%
\]

若进一步按三个任务组等权计算结构召回，得到：

\[
R_{\rm domain}^{group}=0.546778,\qquad
R_{\rm pub}^{group}=0.505077
\]

对应的入域前损失占比约为 **91.57%**。

这是从 CSV 推导出的另一种诊断口径，不等于官方 Objective 的可提升空间。

### 为什么继续扩大 K 基本没有价值

源码位置：

- `config.py:34–40`
- `candidates/joins.py:197–231,329–356`
- `candidates/topology.py:177–210`
- `scripts/probe.py:8–25`
- `scripts/check.py:9–20`

当前配置为：

```text
MAX_UCC_WIDTH = MAX_JOIN_WIDTH = 3
KEY_FIELDS = 24
MAX_UCC = 16
JOIN_CANDIDATES = 8
IDENTITY_CANDIDATES = 4
BUNDLE_CANDIDATES = 6
```

回放记录确认：

| 项目 | K=8 | K=32 |
|---|---:|---:|
| 原生 measure 调用 | 6,742 | 6,742 |
| 原生 Join 候选 | 2,091 | 2,091 |
| 文件列等式去重后的测量集合 | 9,525 | 9,525 |
| 文件列等式去重后的求解域 | 2,146 | 2,146 |
| 逐湖测量集合差异 | 0 | 0 |
| 逐湖求解域差异 | 0 | 0 |
| L0 选择差异 | 0 | 0 |

1,345 个原生 Join 槽位中：

- 942 个只有一个非 OFF 选项，占 70.04%。
- 只有一个槽位达到 8 个选项。
- 当前候选数量上限导致的参考边损失为 0。

原生调用数与 CSV 展开后的列对数存在差异，原因见 `scripts/analyse.py:15–24`，其中使用物理文件成员的笛卡尔积展开关系。

**结论：冻结 Join K=8。将新增计算预算用在候选发现、局部键细化和新证据采集上。**

---

## 1.2 93 湖的 391 条漏边应重新排序

我将 `OB_edges.csv` 与 `OB_units.csv` 逐湖核对，93 湖的 `gold/probed/generated/domain8/domain32/tp` 全部一致。

进一步计算每个阶段对宏召回缺口的独立贡献：

\[
L_s=\frac1{93}\sum_{u=1}^{93}\frac{|G_{u,s}|}{|G_u|}
\]

| 失败阶段 | 边数 | 涉及湖数 | 93 湖宏召回损失 | 根因类别 |
|---|---:|---:|---:|---|
| endpoint_absent | 64 | 27 | **9.68 pp** | 恢复、端点表示及绑定 |
| no_matching_key | 62 | 26 | **9.05 pp** | 键发现和关系类型限制 |
| key_exists_no_probe | 109 | 35 | **8.51 pp** | 提名机制不完备 |
| filtered | 31 | 18 | 3.85 pp | 低覆盖保护及弱关系缺失 |
| outside_domain | 0 | 0 | 0 | 当前 K 无损失 |
| all_unverified | 27 | 16 | 2.47 pp | 验证约束或关系类型限制 |
| competing_or_off | 87 | 23 | **4.87 pp** | 互斥建模与证据不足 |
| projection | 11 | 3 | 1.66 pp | 编译和发布覆盖 |
| published | 571 | 82 | 已恢复 59.92 pp | 精确列等式命中 |

这里的 pp 为绝对百分点。所有损失加总为 40.08 pp。

### 需要修正的优先级判断

按漏边数量排序：

\[
109>87>64>62>31>27>11
\]

按宏召回潜在影响排序：

\[
64>62>109>87>31>27>11
\]

因此，A1 的开发投入产出比较高，A2、A3 的研究价值也不应低估。

尤其是 `no_matching_key`，它包含多个小湖的主要甚至全部关系，恢复少量边便可能改变整个湖的得分。

---

## 1.3 逐类根因核验

### A. 有键未测量的 109 条

源码关键路径：

```text
discover_keys
    → discover_joins
        → _proposals
        → _DomainProbes.sources
        → consider
            → measure
```

实际阻断条件如下。

| 阻断点 | 源码 | 真实行为 |
|---|---|---|
| 键资格 | `joins.py:421–422` | 仅采用有效、非空、宽度不超过 3 的键及局部细化键 |
| 名称匹配 | `joins.py:148–182` | 完整匹配、标识符词干、限定角色等有限模式 |
| 通用名称保护 | `joins.py:152–155` | 通用标识符或描述列同名时拒绝直接获得匹配分 |
| 列抑制 | `joins.py:197–207` | 参与布局抑制的源列或目标列不参与正常提名 |
| 类型检查 | `joins.py:185–194` | Arrow 物理类型兼容，双侧 DDL 还要满足逻辑类型一致 |
| 样本探测 | `joins.py:253–276` | 最多 512 行，样本及配置 NDV 至少为 5 |
| 目标保护 | `joins.py:278–287` | 小目标、空白值、密集整数非标识符等会被跳过 |
| 覆盖门槛 | `joins.py:299–306` | 样本不同值覆盖或样本行覆盖至少 90% |
| 局部编号保护 | `joins.py:308–326` | 防止局部代理键、整数区间碰撞 |
| 声明保护 | `joins.py:383–396` | 已声明关系及其投影、重复提名被屏蔽 |

#### 为什么年份案例会漏

`_match()` 最后的后缀匹配条件是：

```python
if len(y)>3 and x.endswith(y) and identifier(target):
    return 5
```

`Year` 无法满足 `identifier(target)`。

同时，年份维表一般具有连续整数值域，`_DomainProbes.sources()` 在 `joins.py:285–287` 又会拒绝未声明的密集整数非标识符目标。

两个机制叠加，导致名称路径和值域路径都可能失效。

`year.log:4,7–9` 确认补提名后四条关系均达到：

```text
ind_row = 1.0
kind = STRICT_FK
selected = True
```

但这个成功案例不能直接外推到 109 条全部漏边。

#### 对 109 条重新做名称结构分类

使用 `keys.py:19–21` 对应的大小写、下划线和符号分词规则，对两端原始列名做近似重构：

| 名称结构 | 数量 |
|---|---:|
| 单列，完整 token 相同 | 24 |
| 单列，一端为另一端完整 token 后缀 | 17 |
| 单列，一端为另一端完整 token 前缀 | 6 |
| 单列，其余情况 | 60 |
| 复合列等式 | 2 |
| 合计 | 109 |

该分类仅描述名称形态，无法确认具体执行时命中了哪个内部过滤分支。

**判断：通用补提名必须综合角色、值域、类型、目标键和上下文证据。仅增加后缀规则覆盖不了大部分问题。**

---

### B. 物理端点不存在的 64 条

`build.py:48–87,90–110` 给出了明确的执行顺序：

```python
Relation(..., index, decl, unpivot_candidates(first))
_keys(rel)
rel.bundles = discover_bundles(rel)
rel.attributes = observe_attributes(rel)

joins = discover_joins(relations)
discover_logical(relations, joins)
pool = generate(relations, joins)
```

已有布局能力与 Join 发现之间存在实质性断点。

- `recovery/layouts.py:53–94` 可以发现周期列、重复组布局。
- `layouts.py:97–122` 可以生成展开后的 Arrow 表。
- `keys.py:98–100` 使用布局的 `suppress_join` 屏蔽物理列。
- `bundles.py:128–143` 将展开方案转换为 Bundle。
- `contracts.py:147–155` 最终生成 UNPIVOT 表达式。
- `compiler/semantic.py:427–432` 仅保留 `unpivot_plan`，并报告 `STRUCTURAL_LOSS`。

**当前构建流程没有把 UNPIVOT 产生的逻辑字段重新送入 `_keys()` 和 `discover_joins()`。**

这里还有两个细节：

1. `_period()` 能识别不同时间粒度，但 `Unpivot("PERIOD", ...)` 最终没有保留独立的周期类型字段。
2. `unpivot_group()` 默认产生 `period`，即使表头中的 76 个值均为年份，系统也不会自然得到具有年份语义的 Join 端点。

Case B 的机制因此可以从源码确定。

但 64 条中还包含原始字段缺失、派生字段、文件读取范围以及列定位问题，不能全部归为 UNPIVOT。

---

### C. 双侧没有匹配键的 62 条

源码 `keys.py:142–209` 的实际约束包括：

- 推断 UCC 时排除含 NULL 的列。
- 最多保留 24 个参与键搜索的字段。
- 最大键宽度为 3。
- 最多生成 16 个推断 UCC。
- 如果样本在保留字段的完整投影上已经发生重复，则提前结束当前键搜索。

`joins.py:329–356` 具有局部二列键补救机制，但要求已发生宽度或预算裁剪，并以重复标识符为锚点。

此外：

- `keys.py:212–214` 明确说明逻辑主体不进入物理 Join 键集合。
- `joins.py:548–583` 的 `discover_logical()` 在普通 Join 发现之后执行。
- `topology.py:232–247` 建模的是已经存在多个端点关系后的桥表选择，无法直接生成两张无唯一键表之间的值域关联。

重新统计 62 条：

| 参考基数 | 数量 |
|---|---:|
| N-U | 34 |
| U-U | 16 |
| N-N | **12** |

| 等式宽度 | 数量 |
|---|---:|
| 单列 | 43 |
| 双列 | 12 |
| 三列 | 1 |
| 四列 | **6** |

有两个重要结论：

- 真正标注为 N-N 的只有 12 条。
- 6 条四列等式已经超出目前推断键和 Join 的最大宽度。

因此应优先研究**局部键恢复、可空唯一性及最小复合键细化**，将真正的 M:N 作为独立路径处理。

参考中的 U/N 是参考模型基数，不能当作当前物理数据已经满足唯一性的证明。

---

### D. 已测量未保留的 31 条

这是最不建议直接放松阈值的部分。

根据 `OB_edges.csv` 的 `best_inclusion`：

| 最佳行覆盖率 | 数量 | 对 93 湖宏召回缺口贡献 |
|---|---:|---:|
| 0 | 9 | 2.73 pp |
| (0, 0.5) | 21 | 1.08 pp |
| [0.5, 0.9) | 1 | 0.03 pp |
| ≥0.9 | 0 | 0 |

对应源码 `joins.py:397–406`：

```python
if stats is None or not stats.pairs or stats.ind_row < Fraction(1,2):
    return

if value_only and (
    candidate.kind == "UNVERIFIED"
    or candidate.matched_distinct < MIN_MATCHED_KEYS
    or collision
):
    return
```

31 条中唯一超过 50% 的关系，最佳行覆盖为 `0.57202`，位于 `244046227`。

这条关系值得通过新的受限关联验证器复核。现有明细没有分别保留该方向的 `value_only`、`collision`、`matched_distinct` 和完整调用原因，因此无法确认它究竟在哪个分支被过滤。

### 将 `OB_proposals.csv` 与逐边阶段交叉匹配

| 离线策略 | 新增候选对 | 命中参考 | 命中比例 |
|---|---:|---:|---:|
| 全部规范化同名列 | 2,746 | 76 | 2.77% |
| 其中已经测量 | 526 | 27 | 5.13% |
| 其中从未测量 | 2,220 | 49 | 2.21% |
| 至少一侧有键，全部 | 637 | 49 | 7.69% |
| 至少一侧有键，首次测量 | 111 | 22 | **19.82%** |
| 双侧均无键，首次测量 | 2,109 | 27 | **1.28%** |

其中：

- 27 条已测量的同名参考边全部属于 `filtered`。
- 22 条首次测量且一侧有键的命中，全部属于 `key_exists_no_probe`。
- 27 条首次测量且双侧无键的命中，全部属于 `no_matching_key`。

更值得警惕的是，111 条键侧新增对中的 22 条参考命中，有 13 条来自通用 ID，6 条来自通用 Index。

这些恰好属于 v1.2 有意防御的局部编号碰撞类型。

**不能据此撤销通用列名保护。应允许这些候选进入独立的命名空间验证流程。**

---

### E. 入域后 125 条漏边

进一步拆分：

| 状态 | 数量 | 机制 |
|---|---:|---|
| 全部 UNVERIFIED | 27 | 硬验证未满足或存在重复 |
| 涉及竞争与未决 | 73 | 证据不足、互斥模型过强 |
| 其余非 UNVERIFIED 但未选 | 14 | 更强关系胜出、全局偏好 |
| 原生已选但发布未匹配 | 11 | 发布绑定或表示损失 |

#### 27 条 UNVERIFIED

- 26 条最佳行覆盖位于 `[0.5, 0.9)`。
- 其中 18 条低于 0.8，8 条位于 `[0.8, 0.9)`。
- 另有 1 条达到 100% 行覆盖，仍被标记为 UNVERIFIED。

后者再次说明，行覆盖达到 100% 并不充分。目标唯一性、复合键投影重复和 MATCH FULL 等条件同时起作用。

#### 87 条 competing_or_off

73 条涉及竞争，其中：

- 70 条所有对应选择均为 OFF。
- 3 条包含 OFF 与另一方向已选择关系的混合情况。
- 70 条竞争参考边的最佳行覆盖达到 100%。

其余 14 条没有 `contested` 标记，13 条的候选类型为 `PARTIAL_REF`，另 1 条包含 STRICT_FK 与 UNVERIFIED 两个方向。

**这 14 条很可能涉及覆盖较低的合法引用与更强关系之间的支配问题。** 需要记录实际赢家和角色差异，不能直接归入 Epoch-2 未触发。

---

## 1.4 Krama 六湖须单独处理

根据 `OB_units.csv:95–100`：

| 湖 | 参考边 | 已测命中 | 入域命中 | 最终命中 | 未匹配发布边 |
|---|---:|---:|---:|---:|---:|
| archeology | 8 | 0 | 0 | 0 | 0 |
| astronomy | 1,310,617 | 715 | 0 | 0 | 0 |
| biomedical | 9 | 5 | 5 | 4 | 2 |
| environment | 1,884 | 22 | 22 | 7 | 1 |
| legal | 5,581 | 5 | 5 | 3 | **227** |
| wildfire | 25 | 1 | 1 | 1 | 8 |

Krama 共发布 253 条，其中 15 条命中，238 条未匹配参考。仅 legal 就贡献了 227 条未匹配边。

对于 astronomy，完整读取 `OB_edges.csv:972–990` 的 19 组，并按 multiplicity 加权：

| 阶段 | 组数 | 展开参考边 |
|---|---:|---:|
| endpoint_absent | 16 | 798,671 |
| no_matching_key | 2 | 511,231 |
| filtered | 1 | 715 |
| 合计 | 19 | 1,310,617 |

唯一已经测量的组，最佳行覆盖只有 `0.00458`。

主要结构包括窗口标识、跨分片时间戳、时间起点、文件来源、空间坐标以及当前不支持的文件格式。

当前源码中：

- `recovery/__init__.py:9–26` 只对有限的结构化格式执行表恢复。
- `recovery/columnar.py:87–109` 将其他资源注册为文本或不支持资源。
- `recovery/folding.py:68–93` 依据目录模板、reader、字段和类型兼容性进行分族。
- `direct.py:195–221` 对相同字段集合进行物理扫描合并。
- `build.py:73–76` 直接拼接成员表。
- `semantic.py:359–366` 对左右发布绑定执行 `product(left,right)`。

根因至少包含三层：

1. 文件中需要的逻辑字段尚未恢复。
2. 文件族合并后的全局唯一性与分片局部唯一性不同。
3. 一个逻辑关系被展开到大量物理文件对，发布范围容易失控。

**Krama 优化重点应是带来源和适用范围的文件族关系，而非枚举文件对。**

---

## 1.5 共性根因归纳

| 共性根因 | 主要影响 | 建议解决层 |
|---|---|---|
| 候选必须依附物理字段和已有关系类型 | OB 64+62、Krama、部分 Burr | A2/A3/C2 |
| 提名语义过窄 | OB 109、布尔谓词缺失 | A1/C2 |
| 将语义相关性与全量 FK 绑定 | 31、27、部分 M:N | A3/B3 |
| 将多个目标解释为单一互斥选择 | 73 条竞争边 | B1 |
| 证据不足时缺少有效的新观测 | OFF+UNDERDETERMINED | B2 |
| 原生表达与目标表示不一致 | OB 11、Burr constantValue、逻辑布局 | C1/C2 |
| 单位、聚合粒度、谓词角色缺少完整契约 | OB metrics/cond、DABstep 部分问题 | C3/D |

DABstep 的在线工具失败、预算耗尽、SQL 生成错误应作为独立问题研究。

---

# 二、v1.3 核心算法设计

## 2.0 统一框架：有限预算下的证据驱动结构发现

建议保留 v1.2 的有限候选域、精确验证、CEGIS 和反向可行性证明体系，在其前后增加两种能力：

- 对未覆盖端点进行受约束的结构发现。
- 对未决结构进行定向证据采集。

### 统一关系假设

将每个候选表示为：

\[
h=(V_s,V_t,\theta,\gamma,\kappa,g,\tau)
\]

其中：

- \(V_s,V_t\) 为物理或逻辑关系视图。
- \(\theta\) 为完整的列等式或允许的变换表达式。
- \(\gamma\) 为适用范围谓词。
- \(\kappa\) 为关系类型。
- \(g\) 为输入、输出及事件粒度。
- \(\tau\) 为时间、分区或命名空间范围。

建议增加以下概念数据结构，作为设计草案：

```python
@dataclass(frozen=True)
class RelationHypothesis:
    source_view: ViewID
    target_view: ViewID
    pairs: tuple[ExprPair, ...]
    scope: ScopeID
    kind: RelationKind
    grain: GrainSpec
    proposal_reasons: tuple[Reason, ...]
    evidence: tuple[EvidenceID, ...]
    risk: JoinRisk
```

```python
@dataclass(frozen=True)
class JoinRisk:
    nonnull_rows: int
    matched_rows: int
    matched_distinct: int
    source_ndv: int
    target_ndv: int
    orphan_rows: int
    multi_match_rows: int
    output_pairs: int
    max_fanout: int
    aggregation_safe: bool
```

建议关系类型：

| 类型 | 含义 | 是否允许默认跨表聚合 |
|---|---|---|
| `STRICT_FK` | 原有严格引用 | 满足粒度条件后允许 |
| `PARTIAL_REF` | 原有高覆盖引用 | 必须显式处理孤儿行 |
| `SCOPED_REF` | 带已验证适用范围的引用 | 仅允许范围内执行 |
| `NULLABLE_LOOKUP` | 目标仅在非 NULL 范围内唯一 | 需要显式 NULL 策略 |
| `DOMAIN_ASSOCIATION` | 非唯一共同值域关联 | 默认禁止 |
| `GUARDED_ENTITY` | 条件成立时指向实体 | 依目标身份验证决定 |

### 五条核心不变量

**I1. 提名不构成证明。** 名称、样本、LLM 和向量相似度只能确定测量优先级。

**I2. 弱关系不能升级严格 FK。** `STRICT_FK` 的验证条件保持或加强。

**I3. 证据只计算一次。** 同一来源、同一作用域、同一观测不能因多个提名路径重复加分。

**I4. 关系必须携带粒度和范围。** 任何可能扩大事件数或丢弃事件的关系均有机器可读标记。

**I5. 未决状态不能通过排序消失。** 超预算为 UNKNOWN，存在等价可行解为 UNDERDETERMINED，二者具有不同含义。

### 建议的总体算法

```text
V ← RecoverPhysicalViews(input)
V' ← DiscoverBoundedLogicalViews(V)

K ← ExistingKeyDiscovery(V)
K' ← TargetedKeyRefinement(V ∪ V')

H0 ← ExistingJoinProposals(V, K)

H1 ← RoleAlignedProposals(V ∪ V', K ∪ K')
H2 ← NonUniqueAssociationProposals(V ∪ V')

H ← DeduplicateWithProvenance(H0 ∪ H1 ∪ H2)

for h in BudgetedSchedule(H):
    σ ← ExactFrequencyEvidence(h)
    classify(h, σ)
    retain_only_typed_and_supported(h)

F ← ConstructRoleAwareFactors(H)
S ← WitnessCEGIS(F)

for unresolved component in S:
    e ← AcquireDiscriminatingEvidence(component)
    if newly_verified(e):
        add_nonduplicated_evidence(e)

S' ← ReSolveAffectedComponents()
G ← MaterializeTypedContracts(S')
P ← CompileAndVerifyReadback(G)
```

新增预算建议按每湖基线实际测量调用数 \(M_0\) 分配：

\[
B_{\rm extra}=\min(64,\ 4+\lfloor0.2M_0\rfloor)
\]

保留独立的基础额度，解决原先零测量的数据库无法获得增量预算的问题。

按本次 6,742 次基线测量计算，新增测量总量的理论上界约为 1,744 次，约为原有调用的 25.9%。实际还需要同时限制扫描行数和哈希表内存，大表不能只按调用次数计费。

---

# Layer A · 候选空间扩充

## A1. 角色约束、类型约束和值域探测统一补提名

### A1.1 建立字段语义描述

涉及：

- `candidates/keys.py`
- `candidates/attributes.py`
- `candidates/measures.py`
- `candidates/joins.py`

每个字段生成：

\[
D(c)=(T,H,Q,F,U,S,P)
\]

| 分量 | 含义 |
|---|---|
| \(T\) | 完整分词及可逆规范化结果 |
| \(H\) | 语义中心词或被验证的值域类型 |
| \(Q\) | 角色修饰词、方向、编号 |
| \(F\) | 物理类型与逻辑类型 |
| \(U\) | 单位、时间粒度及编码 |
| \(S\) | NDV、整数密度、重复率、值域草图 |
| \(P\) | 字段来源、布局及抑制原因 |

已有代码可以复用：

- `keys.py:19–27` 的分词与标识符识别。
- `keys.py:220–244` 的 `IdentifierRole`。
- `attributes.py:44–64,202–250` 的 `FieldFacts`。
- `attributes.py:253–270` 的精确代码簿验证。
- `hierarchy.py:21–30` 的时间字段检测。
- `measures.py:30–47` 的度量排除规则。

建议先构建结构化语义类型：

```text
IDENTIFIER(namespace, role)
TEMPORAL(granularity, calendar, timezone)
CATEGORY(codebook)
MEASURE(dimension, unit)
ORDINAL
BOOLEAN
DESCRIPTION
UNKNOWN
```

角色和语义类型分离。

例如，两个带不同业务修饰词的日期列可以同属日期域，同时承担不同业务角色。不能在规范化时永久删掉修饰词。

---

### A1.2 三条补提名路径

#### 路径一：完整 token 的角色包含关系

设源字段与目标字段的 token 序列为 \(T_x,T_y\)。

若存在：

\[
T_x=Q_l \circ T_y \circ Q_r
\]

其中 \(Q_l,Q_r\) 为角色修饰部分，且目标语义中心词与源字段类型一致，则可产生提名。

允许：

- 完整 token 前缀或后缀。
- 同一实体词干的限定角色。
- 有证据支持的方向或编号修饰。
- 相同时间粒度的时间维度引用。

拒绝：

- 任意字符串子串匹配。
- 不可解释的编辑距离匹配。
- 仅共享一个通用标识符标记。
- 月份、日期、年份之间缺少变换表达式的直接等式。

现有 `joins.py:180–181` 的标识符后缀逻辑可以扩展为上述语义类型约束，而不添加任何案例专用列名。

#### 路径二：独立命名空间验证

对通用同名列，采用比普通字段更严格的门控。

允许进入精确测量的必要条件为：

\[
A_{\rm generic}=
CompatibleType
\land TargetKey
\land IndependentNamespaceWitness
\]

其中独立证据至少满足一项：

1. 明确 DDL 或字段级规范文档。
2. 两端共享的描述字段在匹配键上通过精确一致性验证。
3. 存在独立的共同实体路径，能够验证键指向同一身份。
4. 存在明确且可验证的复合命名空间。

仅满足值域包含不够。

特别是两侧均为局部递增整数且各自唯一时，应保持默认拒绝。

#### 路径三：类型化值域探测

保留当前 `_DomainProbes` 的批量向量化设计，同时将目标过滤拆成：

```text
hard_reject
protected_domain
ordinary_domain
```

- `hard_reject` 包括类型不兼容、布局未绑定、不可逆变换等。
- `protected_domain` 包括密集整数、短枚举和通用标识符。
- `ordinary_domain` 沿用现有覆盖探测。

受保护域只有取得独立角色或命名空间证据才允许进入精确测量。

这可以解决时间维度天然属于密集整数域的问题，同时避免使任意连续数字相互连接。

---

### A1.3 类型规范化必须可证明

`verify/structural.py:138–159` 当前已经要求类型兼容。

建议增加有限的无损规范化算子：

\[
f:X\rightarrow D,\qquad g:Y\rightarrow D
\]

对于身份字段，要求全域可逆或已证明保持身份等价：

\[
f(x_1)=f(x_2)\Rightarrow x_1=x_2
\]

候选变换包括：

- 不同位宽整数的精确提升。
- 可无损表示的十进制类型转换。
- 已验证格式的日期解析。
- 可逆的固定宽度编码。
- 显式声明的单位转换。

以下情况不能自动规范化：

- 去掉前导零后直接连接。
- 任意 trim、大小写折叠后直接认为身份一致。
- 将时间戳截断为日期后继续宣称原始键保持唯一。
- 将金额或数量转换成整数标识符。

时间截断属于派生关系，需要独立的逻辑字段和粒度检查。

---

### A1.4 修改 `consider()` 的去重方式

当前 `joins.py:383–405` 中，`seen.add(key)` 发生在部分过滤之前，并且候选来源没有系统性保留。

新增提名路径后，先遇到的弱提名可能遮蔽后续独立证据更强的提名。

建议将流程改为：

```python
def nominate(pair, reason):
    key = canonical_hypothesis_id(pair)
    pending[key].reasons.add(reason)

for item in pending.values():
    admissible = admissible_reasons(item.reasons)

    if not admissible:
        continue

    stats = exact_measure_cached(item)
    result = verify_by_relation_kind(item, stats)
```

同一列等式只执行一次精确测量，但保留所有独立来源。

特别注意 `joins.py:47,314–326,404`。当前值域路径产生的 collision 会直接触发过滤，`Join.range_collision` 默认值则为 False。v1.3 应将碰撞检测结果显式记入证据和拒绝日志，避免该信息在候选删除后消失。

### 复杂度

设字段数为 \(C\)，总 token 数为 \(L\)，倒排索引产生的受限候选数为 \(P\)，精确测量预算为 \(B\)。

- 描述构建为 \(O(L)\)，另加已有列扫描开销。
- 倒排匹配为 \(O(L+P)\)。
- 有界排序为 \(O(P\log B)\)。
- 全量频率表验证的期望复杂度为 \(O(\sum_{h\in B}(d_s+d_t))\)，其中 \(d_s,d_t\) 是缓存后的不同值数量。

需要对高频通用 token 的 posting list 设置上限，并提供按目标键和语义类型分桶的限制。最坏情况下名称组合仍可能退化为 \(O(C^2)\)。

**P0 建议：优先实现角色包含、保护域独立门控和精确测量去重。**

---

## A2. 逻辑端点与分片关系恢复

### A2.1 将布局升级为有类型的逻辑视图

建议在 `build.py:_full()` 中增加独立的逻辑视图构造阶段，安排在物理字段画像完成之后、Join 发现之前。

```text
physical relation
    ├── physical keys and profiles
    ├── layout discovery
    └── logical relation alternatives
          ├── logical fields
          ├── logical keys
          ├── exact frequencies
          └── joins
```

对于宽表：

\[
R(K,c_1,\dots,c_m)
\]

构造：

\[
U(R)=
\biguplus_{i=1}^{m}
\pi_{K,\ell_i\rightarrow p,c_i\rightarrow v,i\rightarrow ord}(R)
\]

其中 \(\ell_i\) 为解析后的表头值。

必须满足：

\[
|U(R)|=m|R|
\]

并且保留：

\[
grain_U=(file,block,row,ordinal)
\]

包括原始值为 NULL 的单元格。

现有 `layouts.py:97–122` 已经保留 NULL 和 ordinal，因此底层实现具有良好基础。

### A2.2 先验证表头域，再决定是否展开

对于周期布局，无需先物化 \(n\times m\) 行。

假设所有源行都具有相同的表头集合，则：

\[
freq_U(p)=
\sum_{i:\ell_i=p}|R|
\]

因此可以直接由表头与行数构造逻辑字段的频率表。

Case B 中：

- 76 个表头年份。
- 76 个均命中目标年份域。
- 保留所有单元格后，逻辑年份字段的行覆盖为 100%。

只要目标年份域唯一，便可以调用与普通 Join 相同的精确验证原语。

复杂度从完整物化的 \(O(nm)\) 降为表头探测的 \(O(m+d_t)\)。

仅在需要读取值列或验证复合键时执行分块展开。

### A2.3 具体源码打通路径

| 文件 | 修改方向 |
|---|---|
| `recovery/layouts.py:17–27,53–94` | 保存周期类型、原始标签、解析标签、来源位置、规范化程序 |
| `build.py:48–110` | 增加逻辑 Relation 构建，参与键和 Join 发现 |
| `keys.py:80–110` | 分离物理列抑制与逻辑视图可用性 |
| `verify/indexes.py:72–80,218–227` | 支持逻辑字段的压缩频率表 |
| `topology.py:399–416` | 增加布局与 Join 的依赖因子 |
| `contracts.py:147–168` | 生成真正引用逻辑视图字段的关系表达式 |
| `compiler/semantic.py:427–432` | 将可执行逻辑变换映射至目标数据集 |
| `compiler/ob_checks.py:314–338` | 分开验证原始输入贡献和逻辑输出行数 |

原生 IR 已经提供部分支持：

- `runtime/gates.py:107–112` 允许 `FieldRef.owner` 为 `SourceRef` 或 `View`。
- `runtime/typecheck.py:45–64` 支持通过视图所有权检查列引用。

因此可将逻辑字段绑定到真实 `View.id`，保留 `lineage`，无需伪造原始物理列。

### A2.4 布局依赖必须进入联合求解

设布局决策为 \(z_l\)，依赖该布局的 Join 为 \(x_j\)。

加入硬约束：

\[
x_j\leq z_l
\]

相互冲突的布局：

\[
z_{l_1}+z_{l_2}\leq1
\]

原始物理视图始终保留。

只有在布局已经被确认、逻辑列能够回放时，依赖该布局的关系才可以发布。

还应禁止重复贡献。相同原始单元格不能同时作为物理度量和逻辑展开度量被重复求和。

---

### A2.5 Krama 文件族关系

建议增加文件族级关系：

\[
H=(F_s,F_t,\theta,\pi_s,\pi_t,\psi)
\]

其中：

- \(F_s,F_t\) 是文件族。
- \(\pi_s,\pi_t\) 是分区键提取表达式。
- \(\psi\) 是文件成员之间允许建立关系的匹配谓词。

可验证的分区来源包括：

1. 文件中的显式分区字段。
2. 文件名或路径中可一致解析的结构化片段。
3. 文件内观察到的时间范围。
4. 具有明确来源的元数据字段。
5. 已验证的窗口标识和时间区间。

路径信息只能产生候选。需要通过成员级数据、文档声明或独立元数据验证。

#### 支持三类范围

| 范围 | 唯一性及关联定义 |
|---|---|
| GLOBAL | 在整个文件族合并后验证 |
| PARTITIONED | 在 `(partition, key)` 上验证 |
| WINDOWED | 在明确窗口与事件键范围内验证 |

当前的 `canonical_events()` 位于 `folding.py:155–227`，已经具备重叠、冲突和副本检测的基础，可以复用。

#### 避免物理文件对爆炸

构造分区倒排索引或区间索引：

```text
for source_member in source_family:
    targets = partition_index.lookup(source_member.scope)

    for target_member in targets:
        verify_scope_compatibility()
        accumulate_frequency_evidence()
```

对 \(F\) 个成员、\(Z\) 个实际相交范围，范围连接可以实现：

\[
O(F\log F+Z)
\]

如果所有成员范围均相交，\(Z\) 仍可达到平方级，必须设置展开预算，并支持符号化文件族关系。

#### 发布边界

`semantic.py:360` 的无条件 `product(left,right)` 应改为基于已验证成员关系的展开。

但必须保留以下约束：

- 不允许从参考展开方式逆推出不可验证的文件关系。
- 不允许将每个文件内唯一升级为全局唯一。
- 不允许把窗口重叠自动解释为重复事件。
- 不支持的特殊文件格式保持不可观测状态。

**P0 做文件族来源、作用域和发布范围约束。复杂时间窗口和额外文件格式的恢复放入 P1。**

---

## A3. 非唯一关系与风险感知验证

### A3.1 从现有精确频率表推导关系统计

设非空键 \(k\) 在两侧的频率为 \(f_L(k),f_R(k)\)。

定义：

\[
I=\{k:f_L(k)>0\land f_R(k)>0\}
\]

\[
C_L^{row}=
\frac{\sum_{k\in I}f_L(k)}
{\sum_k f_L(k)}
\]

\[
C_L^{key}=\frac{|I|}{|D_L|}
\]

\[
J=\sum_{k\in I}f_L(k)f_R(k)
\]

\[
F_L=\frac{J}{\sum_{k\in I}f_L(k)}
\]

\[
M_L=
\frac{\sum_{k\in I}f_L(k)\mathbf1[f_R(k)>1]}
{\sum_{k\in I}f_L(k)}
\]

其中：

- \(J\) 为精确内连接结果行数。
- \(F_L\) 为已匹配源行的平均扇出。
- \(M_L\) 为会匹配多个目标的源行比例。

`verify/structural.py:121–174` 已经计算了 `pairs/zero/multi/max_fanout/ind_key/ind_row`，新增双向覆盖统计不需要物化完整连接结果。

---

### A3.2 优先恢复可空唯一键

如果目标列存在 NULL，但非空部分唯一：

\[
\forall k\neq NULL,\quad f_R(k)\leq1
\]

允许产生：

```text
NULLABLE_LOOKUP
scope = target_key IS NOT NULL
```

对于此类候选，必须保留：

- 目标 NULL 行数。
- 源 NULL 行数。
- 非空目标唯一性。
- 源非空行覆盖率。
- MATCH SIMPLE/FULL 策略。

现有 `verify/structural.py:20–28` 的 `ucc(primary=False)` 可以复用。

关键修改在 `joins.py:421`。将符合资格的可空唯一键送入独立候选路径，不更改原有严格目标键集合。

需要特别注意，`measure()` 在 `joins.py:101–106` 通过非空频率判断目标唯一，单纯把 nullable key 放入原路径可能让它被标记为 `STRICT_FK`。因此关系类型必须在验证阶段显式区分。

---

### A3.3 使用反例驱动的局部复合键细化

当前最大宽度为 3。建议保持全局上限，同时允许有证据支持的局部搜索到宽度 4。

给定一个非唯一候选 \(X\)，对重复组内的冲突行 \(r_i,r_j\) 定义：

\[
\Delta_{ij}
=\{c:r_i[c]\neq r_j[c]\}
\]

任何能够恢复唯一性的扩展字段集合 \(Y\) 均必须满足：

\[
\forall(i,j),\quad Y\cap\Delta_{ij}\neq\varnothing
\]

由此产生一个受限 hitting-set 问题。

可直接复用 `verify/structural.py:102–118` 的 `difference_sets()`。

伪代码：

```text
queue ← repeated_aligned_keys

while queue and budget_remaining:
    X ← pop_minimal_candidate()

    if exact_ucc(X):
        emit_if_minimal(X)
        continue

    Δ ← bounded_difference_sets(X)

    if any empty difference set:
        reject_this_extension_family()
        continue

    for Y in bounded_minimal_hitting_sets(Δ):
        if width(X ∪ Y) <= 4:
            if source_has_compatible_roles(Y):
                queue.push(X ∪ Y)
```

建议初始预算：

- 每个局部锚点最多 8 个兼容扩展字段。
- 每个问题最多 16 次精确 UCC 复核。
- 最大宽度 4。
- 未通过完整唯一性和最小性验证，不得发布。

这里的差异集只用于产生搜索约束。有限反例无法证明候选唯一，最终仍须完整精确验证。

这一设计比直接将全局 `MAX_UCC_WIDTH` 提升至 4 更可控，也与 WitnessGraph 的反例驱动思想一致。

---

### A3.4 真正 M:N 关系的独立验证器

建议新增 `DOMAIN_ASSOCIATION`，不通过 `reference=False` 简单关闭旧验证器。

原因见 `topology.py:212–225`：

```python
if j.reference and j.fanout:
    return ...

if not j.declared and j.reference and not j.target_unique:
    return ...

if not j.declared and j.reference and j.kind=="UNVERIFIED":
    return ...
```

且最后仍会检查 `CONTRADICTED` 的 inclusion evidence。直接改变一个布尔标记既可能绕过安全约束，也无法正确表达新的关系命题。

应建立新的验证命题：

\[
Association(L.X,R.Y,\gamma)
\]

其声明内容是两端存在受支持的共同语义域，并具有已测量的连接基数。

#### 建议初始门槛

对没有显式声明的 M:N 关系，要求同时满足：

| 检查 | 初始要求 |
|---|---|
| 语义角色 | 完整角色一致或独立文档/实体证据 |
| 类型 | 类型兼容，或通过可验证规范化 |
| 相交不同值数 | ≥20 |
| 较小域覆盖 | \(|I|/\min(|D_L|,|D_R|)\geq0.90\) |
| 至少一个方向的行覆盖 | ≥0.90 |
| 双侧重复 | 有明确的重复见证 |
| 数值碰撞 | 排除密集编号、度量、低基数状态枚举 |
| 集中度 | 排除主要由单一高频值造成的重叠 |
| 独立支持 | 至少一项超出名称和值域包含的证据 |

集中度可以采用有效不同值数：

\[
D_{\rm eff}=\frac{1}{\sum_{k\in I}p_k^2}
\]

其中：

\[
p_k=\frac{\min(f_L(k),f_R(k))}
{\sum_{u\in I}\min(f_L(u),f_R(u))}
\]

初始要求 \(D_{\rm eff}\geq10\)。

对于只有 2–19 个业务类别的真实关联，可通过明确声明、完整代码簿或独立条件语义证明进入另一条路径，避免依赖纯统计重叠。

#### Case C 的验证结果

根据主稿 `72–76` 行及 `OB_edges.csv:880`：

\[
\frac{1020}{1074}=94.97\%
\]

\[
\frac{61547}{64286}=95.74\%
\]

\[
F_L=\frac{122653}{61547}=1.9928
\]

匹配评论直接连接后，行数几乎翻倍。且 1,020 个共同名称中有 340 个在两侧均重复。

因此该案例具有明确的 M:N 风险。当前材料尚不足以验证上述全部新门槛，尤其是额外语义证据和集中度。

建议输出形态：

```yaml
relation_kind: DOMAIN_ASSOCIATION
cardinality: NN
matched_distinct: 1020
matched_source_rows: 61547
output_pairs: 122653
mean_matched_fanout: 1.9928
aggregation_safe: false
required_policy:
  - SEMIJOIN
  - PREAGGREGATE
  - EXPLICIT_PAIR_GRAIN
```

### 下游安全规则

如果下游请求基于原始事件粒度求和，且存在 \(M_L>0\)，默认禁止执行普通连接后聚合。

仅允许：

- `EXISTS` / SEMIJOIN。
- 在目标侧按业务键进行已声明的聚合。
- 两侧先聚合到共同粒度，再连接。
- 明确要求配对粒度的分析。

不得使用无证据的 `DISTINCT`、任意选取首行或择一匹配来消除重复。

### 复杂度

已缓存频率表时，统计期望复杂度为：

\[
O(d_L+d_R)
\]

完整结果行数可能达到 \(O(n_Ln_R)\)，验证阶段无需生成这些行。

**建议 P0 完成关系原语、精确统计和原生风险契约，采用 shadow 模式。P1 再开放高置信 M:N 的正式发布。**

---

## A4. 已测量候选的分级处理

不建议修改原有 `MIN_ROW_INCLUSION`、`MIN_KEY_INCLUSION` 和 `MIN_MATCHED_KEYS` 全局阈值。

建议将过滤结果细化为：

```text
NO_MATCH
LOW_ROW_COVERAGE
LOW_KEY_COVERAGE
INSUFFICIENT_SUPPORT
NON_UNIQUE_TARGET
DENSE_RANGE_COLLISION
INVALID_NORMALIZATION
PARTIAL_NULL_VIOLATION
UNSUPPORTED_SCOPE
```

处理规则：

| 观测结果 | 处理 |
|---|---|
| 零匹配 | 拒绝当前等式，可检查独立变换候选 |
| 行覆盖 <50% | 默认拒绝，只有明确范围或声明才能重新提名 |
| 行覆盖 50%–90% | 进入 B3 受限关联验证 |
| 行覆盖 ≥90%，键覆盖不足 | 检查头部偏斜、孤儿键分布及角色证据 |
| 行覆盖 100%，目标重复 | 转入 A3，禁止严格 FK |
| 数值域碰撞 | 必须由独立语义证据解除保护 |

尤其是那 9 条零匹配边，应该检查真实值是否存在可验证的编码或粒度变换；直接发布此类等式没有数据支持。

---

# Layer B · 联合求解、共存语义与有效 Epoch-2

## B1. 将单一源列槽位升级为角色约束的联合选择

### B1.1 当前互斥机制的真实来源

`topology.py:495–508`：

```python
role = j.left, frozenset(j.source_cols)

if j.declared:
    grouped[j.left, j.id].append(j)
elif role not in declared:
    grouped[role].append(j)
```

除显式声明外，所有使用相同源列集合的候选均被放入同一决策槽。

其语义相当于：

\[
\sum_{j:\,source(j)=X}x_j\leq1
\]

但在关系模型中，同一个属性可以同时属于多个包含依赖：

\[
R[X]\subseteq S[Y]
\]

\[
R[X]\subseteq T[Z]
\]

两个命题完全可以同时成立。

问题在于，它们是否具有独立、可解释的语义用途。

### 当前争议判定

`topology.py:142–174` 中：

- `_rank()` 排序使用声明、是否通过验证、覆盖、匹配键数、角色强度等。
- `_tied()` 只比较前 7 项。
- `_competition()` 在同等支持下，依据角色强度相同或目标过小等条件判断未决。

`topology.py:200–205` 将未决候选的 OFF 赋予与第一候选相同的前四个得分坐标，并给予更高 utility。

`solver/cegis.py:129–140`、`solver/backbone.py:15–28` 的反向证明只使用前四个目标坐标：

\[
(D,I,S,-Loss)
\]

这使 OFF 可以成为优选输出，同时竞争者仍作为有相同证据支持的反事实解存在。

这个设计值得保留。

---

### B1.2 区分实体身份引用与维度查找

建议把关系角色划分为：

```text
ENTITY_REFERENCE
DIMENSION_LOOKUP
MEASURE_LOOKUP
SCOPED_REFERENCE
UNKNOWN_ROLE
```

角色的识别依据必须来自结构证据。

#### 实体身份引用

当源列声称标识某个业务对象，且两个目标提供竞争性的实体身份解释时，默认互斥。

例如姓名列可能指向作者或人员实体：

- 两侧均能匹配相同姓名。
- 两个目标均具有内部实体身份。
- 无法证明两者是同一实体，也没有第二个独立用途。

此时保留：

\[
x_{\rm author}+x_{\rm person}\leq1
\]

若两个目标还能通过独立的、完整的一一映射证明身份一致，应优先生成实体对齐候选，避免重复表示同一关系。

#### 独立维度查找

允许共存需同时满足：

1. 各关系独立通过适用的严格验证。
2. 每条关系在其适用范围内具有至多一个目标。
3. 目标提供可区分的、可验证的语义功能。
4. 两者没有矛盾的单位、时间粒度、身份和上下文约束。
5. 不存在已验证的等价路径重复发布同一事实。

可形式化为：

\[
Coexist(j_1,j_2)=
Functional(j_1)\land Functional(j_2)
\land DistinctPurpose(j_1,j_2)
\land CompatibleScope(j_1,j_2)
\land NonRedundant(j_1,j_2)
\]

#### 独立功能如何证明

允许以下证据：

- 目标属性可由键通过已知数学算子精确推导，例如日期到日历属性。
- 目标提供有单位的非键测量，且源表存在独立的适用单位和业务上下文。
- 明确的文档引用条款。
- 已验证的不同描述属性、不同实体维度或不同函数依赖。
- 两条关系具有经过验证的互斥条件范围。

不能仅凭目标表名称不同、两边均达到 100% 匹配或目标附带不同字段就允许共存。

---

### B1.3 将 Case E 转化为可验证问题

`OB_edges.csv:109–122` 中，`113826403` 有：

- 14 条参考关系。
- 11 条进入求解域。
- 7 条最终匹配。
- 4 条竞争未决的日期关系。
- 已存在一条日历表与汇率表之间的命中关系。

因此，不能直接规定同一日期列同时输出两条关系。

应验证：

1. 日历候选能否通过日期与多个确定性日历属性的一致性验证。
2. 汇率候选是否真正以该时间粒度唯一确定汇率。
3. 汇率是否还需要货币、市场、地区或方向等额外条件。
4. 源表是否具有独立证据表明该汇率是其适用的查找值。
5. 通过日历表已有路径是否产生与直接汇率连接完全相同的映射。

可能结果：

| 验证结果 | 决策 |
|---|---|
| 仅日历功能独立可证 | 选择日历关系 |
| 日历与汇率用途均可证且非冗余 | 允许共存 |
| 汇率需额外上下文 | 请求复合键或适用范围 |
| 两侧均只有相同日期覆盖 | OFF + UNDERDETERMINED |
| 两条路径功能完全等价 | 保留规范路径及其推导证明 |

这个案例的参考包含 Sales 到 Calendar，但材料没有证明 Sales 到汇率表也应当计分。必须防止通过无条件共存增加误报。

---

### B1.4 求解器改造

建议将现有单一大槽改为**若干经证据确认的角色槽**。

对每个源列集合 \(X\)：

```text
if verified_distinct_roles_exist:
    partition candidates by certified semantic role
else:
    preserve original competition
```

同一角色内部仍采用原来的互斥槽，不同角色之间使用二元冲突因子。

\[
\sum_{j\in H_{X,r}}x_j\leq1
\]

对于未确认兼容的角色：

\[
x_i+x_j\leq1
\]

对于已证明可共存的角色，解除该对互斥约束。

建议 P0 最多允许一个源属性集合出现两个独立的推断角色。DDL 声明继续保持原有优先和保护机制。

### 一个必须处理的求解器偏差

当前 `_link()` 对每一个选中的严格关系给予独立证据得分。

如果将一个槽拆成两个槽而不改变计分，求解器可能因为拆分后可以获得更多得分而偏向共存。

建议沿用 `solver/factors.py:49–61` 的 evidence opportunity 去重思想，将证据价值绑定至独立观测：

\[
Score_{\rm evidence}(H)=
\sum_{e\in E}
w_e\mathbf1[\exists h\in H:\ supports(e,h)]
\]

同一范围的值域包含证据只能获得一次收益。第二条关系必须带来新的功能证据或解释覆盖。

同时复核 `topology.py:518–535` 的桥表发现，不能把同一源列的多个查找关系误识别成多个独立参与者。

---

## B2. Epoch-2 为什么在 99+58 个场景上零触发

### B2.1 完整触发链

实际入口位于：

- `induction/engine.py:115–134`
- `induction/tasks.py:194–198`
- `induction/review.py:146–187`

`engine.py` 将 Epoch-2 的结构复核任务定义为：

```python
tasks = [] if fallback else [
    *structural(full.pool, solutions, objects,
                high_only=True, docs=docs),
    *docs.review(programs, conflicts, observations)
]

info["structural_reviews"] = sum(
    t.distinction is not None for t in tasks
)
```

这意味着 `structural_reviews=0` 表示没有生成带 `distinction` 的结构复核任务。

它无法说明任意文档复核任务是否存在，也无法证明每个未决槽都被漏掉。

### Join 复核的逐层阻断条件

| 顺序 | 条件 | 源码 |
|---:|---|---|
| 1 | 第一轮未进入 fallback | `engine.py:130,173–186` |
| 2 | 证明状态为 UNDERDETERMINED | `review.py:154–156` |
| 3 | 槽位在 `pool.contested` 中 | `review.py:159` |
| 4 | 完整竞争集数量大于 1 | `review.py:159` |
| 5 | 当前选择为 OFF | `review.py:159` |
| 6 | 所有竞争者均在原候选域中 | `review.py:76–77` |
| 7 | 无 UNVERIFIED 或 range_collision 竞争者 | `review.py:79–81` |
| 8 | 存在字段级文档或可比较描述属性 | `review.py:83–92` |
| 9 | 能证明唯一竞争者胜出 | `review.py:93–114` |
| 10 | 新证据尚未被使用，保护性选项存在 | `review.py:170` |
| 11 | 未超过 6 个复核任务 | `review.py:185–187` |

描述字段验证还要同时通过：

- 单列 Join。
- 目标唯一。
- 至少 3 个不同匹配键。
- 两侧总行数不超过 100,000。
- 指定描述词尾匹配。
- 两侧均为相同 Arrow string 类型。
- 键的 Arrow 类型完全相同。
- 可比较描述值覆盖至少 90% 的匹配行。
- 至少 3 个不同描述值和 3 个不同源键。
- 同一个源描述字段能与所有竞争目标比较。
- 恰好一个候选达到全部相等。

源码为 `review.py:17–19,33–71,93–114`。

文档路径也很窄：

- `documents.py:162–174` 主要将文档条款绑定到已经识别的字段定义。
- `review.py:22–26,85–90` 要求肯定式、非示例，并且包含显式指向目标表的引用措辞。

另有两个复核分支：

- 身份复核要求度数至少为 3，并有对应文档。
- 继承复核要求声明的严格 FK、真子集以及描述属性一致。

### 准确判断

99 湖有 190 个 OFF+UNDERDETERMINED 槽位，分布在 27 湖，其中 BI/FDA 为 152 个，Krama 为 38 个。

它们无法与 73 条竞争参考边直接对应，因为候选方向、槽位和参考列等式之间存在多对多映射。

当前材料能够证明触发逻辑过窄，不能进一步证明 190 个槽分别被哪条条件拦截。尤其不能声称放宽 100,000 行阈值就一定有效。

---

### B2.2 首先增加可复核的触发诊断

建议增加：

```python
@dataclass(frozen=True)
class ReviewTrace:
    slot_id: str
    state: Backbone
    rival_ids: tuple[str, ...]
    eligibility: str
    first_failed_gate: str | None
    attempted_tests: tuple[str, ...]
    evidence_delta: tuple[str, ...]
    outcome: str
```

记录以下状态：

```text
NOT_UNDERDETERMINED
NOT_CONTESTED
NO_FEASIBLE_RIVAL
RIVAL_OUTSIDE_DOMAIN
RIVAL_UNVERIFIED
NO_COMPARABLE_FIELD
NO_DOCUMENT_CLAUSE
INSUFFICIENT_SUPPORT
NO_DISCRIMINATION
CONFLICTING_EVIDENCE
DUPLICATE_EVIDENCE
BUDGET_EXHAUSTED
NEW_EVIDENCE_FOUND
```

每次复核同时记录：

- 原始候选集合。
- 可行竞争者集合。
- 原有证据 ID。
- 新证据使用的列和作用域。
- 验证前后的反向可行性证明。
- 是否改判。
- 改判后是否通过编译回读。

这是 P0 的必要基础设施。

---

### B2.3 从寻找“可再问一次的槽”转向寻找“能够区分候选的新证据”

设某个未决槽的可行解释集合为：

\[
\mathcal H=\{h_1,\dots,h_m,\bot\}
\]

允许的观测测试为：

\[
t:\mathcal H\rightarrow\mathcal O
\]

如果所有解释对同一观测给出等价预测，重复采集该观测不会增加辨识能力。

新证据必须满足：

\[
Novel(e)=
e\notin E_{\rm old}
\land IndependentWitness(e)
\land Discriminates(e,\mathcal H)
\]

独立性在工程上至少要求：

- 不能只重新表达已有行覆盖和 NDV。
- 不能通过改变文本包装得到一个新 evidence ID。
- 不能使用依赖当前争议关系本身的循环证明。
- 至少引入新的受约束数据列、独立声明或独立可行路径。

### 建议的四级证据采集器

#### T1. 描述属性与函数依赖一致性

扩展现有 `_corroboration()`。

对候选 \(L.X=R.Y\)，寻找：

\[
L.X\rightarrow L.A,\qquad R.Y\rightarrow R.B
\]

再验证：

\[
\forall k\in I:\quad L.A(k)=R.B(k)
\]

候选描述字段可由以下来源获得：

- 已验证的 codebook。
- 精确 FD。
- 类型兼容的描述字段。
- 已绑定的文档同义关系。
- 通过允许的无损类型规范化得到的字段。

不再要求所有描述字段必须满足固定英文词尾。

为了防止重复行对置信度的放大，建议以不同业务键作为统计单位。

初始接受条件：

- 至少 20 个独立不同键。
- 可比较键覆盖率至少 90%。
- 描述值至少有 3 个不同取值。
- 胜出候选在共同可比较键集合上无矛盾。
- 竞争目标存在明确不一致见证。

小型维表若达不到统计门槛，需采用声明或确定性函数证明。

若使用统计显著性判定，应预先冻结检验集合，在独立键组上确认，并对同一槽的多重比较进行校正。不能把重复事实行当作独立样本。

#### T2. 共现外键上下文

假设存在不依赖当前争议槽的独立路径：

\[
L.X\rightarrow R_i.Y
\]

以及：

\[
L.A\rightarrow D.K,\qquad R_i.B\rightarrow D.K
\]

比较：

\[
Agreement_i =
\frac{
|\{l:\ d_L(l)=d_{R_i}(l)\}|
}{
|\{l:\ d_L(l),d_{R_i}(l)\ observable\}|
}
\]

例如，候选是否指向同一组织、地区、实体分类或独立业务维度，可以由共同关联对象直接验证。

边界条件：

- 仅使用已经确定且无扇出的独立关系。
- 禁止使用争议槽自身进行证明。
- 路径长度初始限制为 2。
- 存在目标多值时必须先验证粒度。

#### T3. 确定性维度功能与结构证据

对目标表验证：

- 时间键能否精确推导其时间属性。
- 代码键能否确定完整字典。
- 单位和适用范围能否唯一确定某个测量。
- 身份键上是否存在稳定的描述属性依赖。

可以复用 `hierarchy.py:33–85` 的实体签名，但应避免直接用“被更多事实表引用”作为真值。

星型结构、度数和中心性可以用于测试排序，不能独立解除歧义。

#### T4. 文档和有界 LLM 对比

将现有 `Documents.by_field` 扩展为受作用域约束的条款索引：

```text
field → definition
field → reference clause
field → applicable condition
field → unit declaration
field → related formula
```

对于已经存在的多个解释，只向 Qwen3.8-27B 提供：

- 候选 A/B。
- 已验证的新观测。
- 来源明确的文档条款。
- 允许的选择或 abstain。

LLM 的职责为将自然语言条款绑定至有限结构选项。若没有新的数据证据或规范条款，禁止仅通过二次投票提高证据分。

现有 `engine.py:78–90` 和 `enrichment.py:143–168` 已经具备很好的基础：

- 复核必须引用区分性证据。
- 旧证据投票只能改变 utility。
- 独立新证据才有资格增加证据坐标。

建议保留该机制。

---

### B2.4 按预期消歧价值分配复核预算

定义预估测试效用：

\[
U(t)=
\frac{
Impact(\mathcal H)\cdot
SeparationPotential(t,\mathcal H)
}{
Cost(t)+\epsilon
}
\]

其中：

- `Impact` 来自可观测的数据范围、下游依赖数、扇出风险。
- `SeparationPotential` 来自不同解释对测试结果的预期差异。
- `Cost` 来自要读取的列、不同键数量、扫描量和模型 Token。

这些量均不使用参考标签。

建议初始预算：

| 预算 | 建议值 |
|---|---:|
| 每湖低成本数据测试 | 16 |
| 每个争议组件独立测试 | 3 |
| 每湖高成本 Epoch-2 任务 | 6，沿用 v1.2 |
| 每个争议槽 LLM 复核 | 最多 1 次 |
| 新增求解轮数 | 最多 1 轮 |

伪代码：

```text
for component in unresolved_components:
    rivals ← feasible_counterfactuals(component)
    tests ← plan_fresh_tests(rivals)

    for t in sort_by_expected_utility(tests):
        if budget_exhausted:
            break

        e ← execute_and_verify(t)

        if duplicate(e) or circular(e):
            continue

        if discriminates(e, rivals):
            add_evidence(e)

    if no_fresh_discriminating_evidence:
        preserve_underdetermined(component)
    else:
        re_solve(component)
        recompute_backbone(component)
```

`build.py:107–110` 已经关闭关系索引，复核阶段可复用 `documents.py:59–63` 的成员列重读机制，构建有界的按需频率缓存。

复杂度主要由实际选中的测试决定：

\[
O\left(\sum_{t\in T_B}Scan(t)\right)
\]

CEGIS 仍然具有指数级最坏情况。保留 `config.py:13–18` 的节点、时间和残余预算，新增关系不得使超时自动转为确定结论。

---

## B3. 引入受限关系，保留缺失和范围语义

### 原有严格标准保持不变

`joins.py:24–26,103–113`：

\[
STRICT\_FK\Rightarrow
Unique_R\land C_L^{row}=1
\]

以及：

\[
PARTIAL\_REF\Rightarrow
Unique_R
\land C_L^{row}\geq0.9
\land C_L^{key}\geq0.8
\land |I|\geq5
\]

还需遵守 MATCH 和证据完整性约束。

### 新关系的两种层次

#### 第一类：存在可解释适用范围

若存在来源明确的谓词 \(\gamma\)：

\[
\sigma_\gamma(L)[X]\subseteq R[Y]
\]

且：

\[
Unique_R(Y)
\]

则可以发布受范围约束的严格引用：

```text
SCOPED_REF
scope = γ
coverage_inside_scope = 1
coverage_global = c
```

范围只能来自：

- 已声明的业务条件。
- 已验证的有效时间范围。
- 物理分区信息。
- 已确认的类型或子类判别字段。
- 具有独立语义根据的缺失编码。

禁止从孤儿行中任意拟合一个过滤条件，然后宣称在该范围内达到了严格 FK。

#### 第二类：只有部分覆盖，缺乏可解释范围

建议允许进入限制性原生契约的初始条件：

\[
0.5\le C_L^{row}<0.9
\]

\[
C_L^{key}\ge0.8,\quad |I|\ge20
\]

并且同时满足：

- 目标非空范围唯一。
- 无扇出。
- 强角色对齐。
- 至少一项独立语义证据。
- 不存在密集值域碰撞。
- 两侧可观测范围明确。

输出为有缺失风险的关联线索。没有合法 \(\gamma\) 时，不得宣称发现了受限包含依赖。

### Case D

`OB_edges.csv:3` 给出：

```text
best_inclusion = 0.63207
kind = UNVERIFIED
link = link3
actual_choice = OFF
ambiguity = DETERMINED
```

说明该关系在原问题定义下已被约束排除。Epoch-2 纯投票无法解决。

在当前行覆盖下，非空源行孤儿比例约为：

\[
1-0.63207=36.793\%
\]

直接执行 INNER JOIN，可能丢弃超过三分之一的源事件。

建议只有在进一步验证键覆盖与独立语义证据之后，才生成：

```yaml
relation_kind: SCOPED_REF
global_row_coverage: 0.63207
orphan_rate: 0.36793
target_unique: verified_if_observed
default_join: LEFT
orphan_policy: REQUIRED
global_fk: false
```

这里的 `SCOPED_REF` 还必须包含经验证的范围谓词；若无法得到该谓词，则保留为待确认的部分关联。

发布时同时提供匹配统计和反连接统计，禁止静默改变聚合分母。

---

# Layer C · 语义表达与编译发布保真

## C1. 11 条已选关系为什么没有发布

这是本轮源码核验中最明确的工程发现。

### C1.1 先确认 11 条的分布

| 湖 | 丢失关系 | 原生类型 | 共同源 |
|---|---:|---|---|
| 151159190 | 4 | 4 STRICT_FK | factonlinesales |
| 310643525 | 4 | 3 STRICT_FK、1 PARTIAL_REF | Fact_Sales |
| 323781751 | 3 | 3 STRICT_FK | Sales |
| 合计 | 11 | **10 STRICT_FK、1 PARTIAL_REF** | 3 个源 |

全部 11 条的 ambiguity 均为 DETERMINED。

位置：

- `OB_edges.csv:280–288`
- `OB_edges.csv:720–725`
- `OB_edges.csv:766–772`

进一步交叉核对 `OB_metrics.csv:203–208,361–365,376–381`：

| 共同源 | 涉及该源的 missing_field 度量 |
|---|---:|
| 151159190 的事实源 | 6 |
| 310643525 的事实源 | 4 |
| 323781751 的事实源 | 6 |
| 合计 | **16** |

这为源级发布绑定损失提供了额外证据。其中部分指标涉及多个字段，仍需逐字段确认。

---

### C1.2 `source or identity unavailable` 的确切控制流

`compiler/semantic.py:350–366`：

```python
state, reason = (
    Loss.UNSUPPORTED,
    "source or identity unavailable"
)

if v.kind == "relationship":
    pairs = index.pairs(v)
    left = physical(pairs[0][0].owner)
    right = physical(pairs[0][1].owner)

    for a, b in product(left, right):
        cols = [...]
        if a == b and all(x == y for x, y in cols):
            continue

        rels.append(relationship(...))
```

直到 `semantic.py:376–391` 才有：

```python
if a in entities and b in entities:
    ...
    if mapping and ...:
        ...
```

而 `semantic.py:392–393` 会直接记录：

```python
links.append(rels[-1]["name"])
state = Loss.EXACT
```

因此可以确定：

**缺少业务实体身份不会单独阻止物理 relationship 的写入。**

对普通 relationship 而言，保留该默认错误消息的直接代码条件主要是：

1. 左侧 `physical()` 为空。
2. 右侧 `physical()` 为空。
3. 所有物理组合均被视为同数据集、同字段的恒等自连接而跳过。

这个默认提示将多种失败混在一起，导致诊断失真。

### C1.3 更上游的实际风险

`semantic.py:175–179`：

```python
names = {
    t.locator: n
    for n, b in bindings.items()
    for t in b.members
}

def physical(sid):
    return sorted({
        names[p]
        for p in index.files[sid]
        if p in names
    })
```

缺失定位符会被静默跳过。

再看 `compiler/ob.py:203–216`：

```python
usable = [
    t for t in r.tables
    if t.headers and (...)
]

if not usable or r.counts.rejected:
    coverage[path] = Loss.UNSUPPORTED
    ...
    continue
```

这里的关键差异在于：

- `recovery/tables.py:83–92` 允许具有 rejected records 的恢复结果降级为 PARTIAL。
- `build.py:48–76` 仍可能使用已经恢复的表执行建图和验证。
- `OBCompiler.project()` 只要 `r.counts.rejected` 非零，便排除整个物理文件。

这构成一个**原生图可以基于部分可读数据建立关系，而 OB 发布器排除整个文件**的明确失效路径。

结合三组事实源同时丢失连接和度量字段，文件级排除是优先级最高的解释。

但当前输入不包含每个恢复对象的 rejected 记录和逐 View 投影日志，无法严谨断言 11 条全部由这一分支导致。应在下一轮通过定位符与恢复状态逐条确认。

---

### C1.4 无损修法

建议新增统一的 `EndpointBindingIndex`：

```python
@dataclass(frozen=True)
class EndpointBinding:
    source_id: SourceID
    view_id: ViewID
    locator: PhysicalLocator
    field_id: FieldID
    ordinal: int
    raw_header: str
    reader_alias: str
    target_dataset: str
    target_field: str
    row_scope: ScopeID
```

以：

\[
(source,member,block,ordinal)
\]

作为核心绑定标识。

禁止仅靠文本名称、文件 basename 或序号近似进行匹配。

#### 修复顺序

**第一步，消除静默丢失。**

将 `physical()` 改为带诊断的完整解析：

```python
bindings, missing = resolve_all_members(source_id)

if missing:
    record_loss(
        view_id,
        missing_members=missing,
        reason=classify_binding_failure(...)
    )
```

分别报告：

```text
SOURCE_REJECTED
SOURCE_UNSUPPORTED
LOCATOR_NOT_MAPPED
FIELD_NOT_BOUND
FAMILY_MEMBER_MISSING
IDENTITY_JOIN_COLLAPSE
ENTITY_MAPPING_UNAVAILABLE
TARGET_EXPRESSION_UNSUPPORTED
```

**第二步，恢复原生与官方读取器之间可等价的输入。**

有 rejected records 时，不得简单删除保护条件或开启 `ignore_errors`。

`ob_checks.py:121` 已明确拒绝不安全读取配置。

优先采用可重放的解析计划：

- 已证实的读取编码和分隔符。
- 有界的 block、skiprows 和 nrows。
- 可定位的空行、页脚及重复表头。
- 已验证的 ragged-record 修复。
- 明确的原始行号和恢复范围。

只有当目标读取器能够重现原生图使用的输入 multiset 时，才允许发布该源。

若无法精确重现，保持 `UNSUPPORTED`，不得伪造字段或隐去失败行。

**第三步，建立原生关系到目标关系的完整账本。**

目前 `ob.py:292–295` 使用：

```python
planned = list(coverage)
```

同时 `compiler/readback.py:6–13` 只检查 planned 和 coverage 集合相等。

如果某个原生对象从未进入 coverage，现有检查有可能无法感知。

建议在投影之前直接由原生 IR 确定：

\[
ExpectedViews=\{v:v.kind=relationship\land selected(v)\}
\]

发布后必须满足：

\[
ExpectedViews=EmittedViews\ \dot\cup\ ExplainedLosses
\]

对具备完整物理绑定的已验证关系设置 `critical`。

**第四步，加强 G8 验证。**

当前 `ob.py:358–367` 已经验证 Join 匹配数。

建议新增：

- 完整列等式集合一致。
- 左右字段来源一致。
- 每个文件成员的行贡献一致。
- 匹配行数、孤儿行数、多匹配行数、最大扇出一致。
- 受限关系的范围和风险标记一致。
- 目标端读取后的规范化表达式保持一致。

仅验证总匹配数相同仍可能接受错误的关系映射。

### 收益上界

如果 11 条全部可恢复且没有其他变化：

- 93 湖宏召回最多增加 **1.66 pp**。
- 99 湖宏召回最多增加 **1.56 pp**。
- 同时可能恢复部分 `missing_field` 度量。

这是独立于模型和候选质量的收益上界，不能提前作为实测提升。

---

## C2. Burr 布尔角色与条件实体化

### C2.1 两类问题的机制不同

`Burr.csv:2–4`：

| 场景 | guards | optional | active | constants | classrefs | Relation F1 |
|---|---:|---:|---:|---:|---:|---:|
| unit_005 process | 9 | 0 | 0 | 0 | 0 | 0 |
| unit_006 software | 2 | 2 | 2 | 2 | 0 | 0 |
| unit_004 beverages | 6 | 6 | 6 | 6 | 0 | 0 |

58 个场景中共有：

- 39 个 guard 槽位。
- 18 个具备第二选项。
- 18 个实际启用。
- 32 个 `constantValue`。
- 446 个 `refersToClassMap`。

`unit_005` 的问题发生于候选生成，`unit_004` 已经成功选择条件，损失发生于目标语义建模。

---

### C2.2 为什么 process 的条件候选不存在

`topology.py:277–301` 的 `discriminators()` 可以通过布尔类型发现字段。

但 `predicate_values()` 在 `topology.py:304–314` 还有附加限制：

```python
if len(words) < 2 or not words & {
    "is", "has", "supports",
    "contains", "can", "flag"
}:
    return ()
```

因此，即使字段是严格布尔类型，也可能无法进入 predicate 分支。

`topology.py:432–446` 初始只有：

```python
options = {"TRUE": None}
```

没有 predicate、subtype 或显式 role 支持时，候选集保持单元素。

随后 `induction/tasks.py:203–204`：

```python
if kind == "guard" and len(choice.values) == 1:
    continue
```

模型不会见到任何可供选择的替代结构。

简单增加另一个业务谓词关键词会形成补丁式修复，不建议采用。

---

### C2.3 通用布尔角色发现

建议将布尔属性的判断拆成三层。

#### 第一层：真值域验证

\[
D(c)\setminus\{NULL\}\subseteq\{true,false\}
\]

允许具有明确映射的规范布尔编码。

保留三值逻辑：

```text
TRUE
FALSE
UNKNOWN
```

未知值不得自动解释为 FALSE。

#### 第二层：重复谓词结构发现

对多个布尔字段寻找可分解结构：

\[
c_i=PredicateTemplate\circ Argument_i
\]

通过完整 token 序列的公共前缀、后缀和重复模式推断模板。

建议初始候选条件：

- 至少 3 个共享模板的布尔字段。
- 存在至少一个变化的、可区分的参数 token。
- 排除纯编号和技术位图。
- 具有可绑定的主体。
- 数据可见时，各字段存在有效真值支持。

对于仅有 1–2 个字段的情况，要求更强的文档、DDL 或实体语义支持。

可以复用 `bundles.py:38–54` 的模板分组机制，并将其从标识符角色推广到布尔谓词族。

#### 第三层：判断谓词的语义对象

每个 guard 提供有限的结构选择：

```text
ATTRIBUTE
GUARDED_SUBTYPE
GUARDED_CONSTANT
GUARDED_ENTITY
UNRESOLVED
```

新增选项必须具有各自的验证条件。

| 选择 | 必需证据 |
|---|---|
| ATTRIBUTE | 普通布尔属性即可 |
| GUARDED_SUBTYPE | 共享主体身份，且存在子类证据 |
| GUARDED_CONSTANT | 条件能够证明一个固定值断言 |
| GUARDED_ENTITY | 目标实体及其身份具有独立可验证来源 |
| UNRESOLVED | 对象类型或身份无法确定 |

一个由多个布尔列组成的矩阵也可能只是多个独立属性，不能直接推出存在独立目标实体。

还可以利用共现统计区分：

- 大量同时为真，可能支持多标签关系。
- 严格单选，可能支持枚举编码。
- 全不相交但无其他证据，仍不能证明继承关系。

这些统计用于约束候选，不独立决定语义。

---

### C2.4 为什么 beverages 的 constantValue 无法得到关系分

`contracts.py:133–145` 即使生成不同类型的 guard，目前也统一使用：

```python
binding = B.GUARDED_CONSTANT
```

`semantic.py:622–639` 对 `GUARDED_CONSTANT` 的处理为：

```python
rels.append(dict(
    mapping_id=tag,
    property=...,
    belongsToClassMap=parent,
    constantValue=...,
    condition=cond
))
```

`compiler/burr.py:257–262` 进一步规定 `constantValue` 不得同时包含 `refersToClassMap`。

对于 `unit_004`，CSV 中：

- 参考类别 7 个，预测类别 1 个。
- 参考关系 6 个，预测关系 0 个。
- 实际有 6 个 `constantValue`。

说明现有输出形态没有生成评价所需的独立实体引用。

### C2.5 条件实体化算法

建议在 `ir.py:18–19` 增加独立的条件实体绑定类型，并在 `contracts.py` 中表达：

\[
\gamma(r)\Rightarrow
R(SubjectID(r),TargetID(r))
\]

要求：

1. `SubjectID` 有已验证的实体标识。
2. `TargetID` 有独立命名空间与可验证身份表达式。
3. 条件由已绑定字段和受支持的字面量组成。
4. 每个角色目标能够回放。
5. 不同目标之间不会生成身份碰撞。

Burr 投影根据目标来源分别处理：

```text
同一行已有目标身份列
    → class_map(target)
    → bridge(binding=SAME_ROW, conditions=...)

独立关系中已有目标身份
    → class_map(target)
    → bridge(binding=DIRECT_JOIN, conditions=...)

具有明确规范声明的常量实体
    → 在目标语法支持时生成稳定实体身份

目标身份无法表达
    → 保留常量或原始属性，并报告表示损失
```

`burr.py:104–137` 已支持条件类映射和条件 bridge。

但有一个不能忽略的限制：`burr.py:249–254` 对 URI 模式的校验只允许由物理字段构造的身份表达式。纯粹从列头生成独立常量实体，需要先验证官方目标语法能否表达。

**禁止通过给每个布尔列伪造主键、复制主体 ID、或将所有 TRUE 值当作同一个目标身份来规避这一限制。**

只有真实身份表达式与目标读取器都获得验证，才将原来的 `constantValue` 转换为实体关系。

同时修改 `semantic.py:674–687` 的属性移除逻辑。只有确定已完成等价语义投影，才能移除原布尔属性，否则保留原属性并记录无法表达的关系。

---

## C3. OB 度量与条件映射

### C3.1 度量的实际瓶颈

根据 `OB_metrics.csv` 全部 459 个签名：

| 阶段 | 数量 | 进一步分解 |
|---|---:|---|
| hit | 71 | SUM 57、AVG 7、COUNT 7 |
| missing_field | 98 | SUM 58、COUNT 28、AVG 9、MAX 3 |
| outside_ops | 6 | MAX 3、MIN 2、MEDIAN 1 |
| multifield | 59 | SUM 45、COUNT 11、AVG 2、混合 1 |
| other | **225** | COUNT 115、SUM 92、AVG 18 |

225 个待判签名中，有 **224 个仅引用一个字段**。

特别值得优先攻克的是 115 个未命中的 COUNT 类签名。

主稿中的分类来自 `scripts/analyse.py:43–46`，按照字段集合、聚合函数交集和固定顺序确定。它不能直接证明某个签名对应的 SQL 是 `COUNT`、`COUNT DISTINCT` 或其他聚合口径。

---

### C3.2 为什么单纯取消每表 4 条限制收益有限

源码 `topology.py:368–396`：

- 排除 discriminator、identifier、BOOL。
- 排除冲突单位和可变单位。
- 通过 `aggregate()` 判断语义聚合类型。
- 对实际数据执行有限性检查。

`semantic.py:440–474`：

- 排除主键、唯一键和连接列。
- 按物理字段顺序枚举。
- 每个数据集输出 4 条后停止。
- 只有在没有输出其他度量且实体角色为 timed occurrence 时，才生成行计数。

因此每表 4 条是事实存在的限制。

不过我对 `hit + other` 中的单字段 SUM/AVG 重新分组，173 个签名分布于 117 个物理文件组，只有 1 组超过 4 个参考签名。

这不能排除非参考候选抢占名额或多个文件共用一个数据集造成的影响，但说明现有 CSV 无法支持“上限是度量漏失的主要根因”。

### 优先优化顺序

1. 恢复缺失字段。
2. 增加有明确粒度的 COUNT 类。
3. 改进度量资格与排序。
4. 将硬上限替换为有成本控制的选择。
5. 有完整表达式证据后再扩展多字段度量。

---

### C3.3 最小可验证度量表达式库

建立：

```python
@dataclass(frozen=True)
class MetricCandidate:
    expression: ExprID
    grain: GrainSpec
    input_scope: ScopeID
    unit: UnitSpec
    null_policy: PolicyID
    aggregation: AggregateKind
    evidence: tuple[EvidenceID, ...]
```

#### 第一类：计数

| 度量 | 允许条件 |
|---|---|
| COUNT_ROWS | 原始事件或声明记录粒度明确 |
| COUNT(field) | 非空出现次数具有明确语义 |
| COUNT_DISTINCT(key) | 字段属于验证通过的业务身份或实体角色 |
| COUNT_IF(predicate) | 条件、主体和输出粒度均已绑定 |

不能把任意主键计数、任意文本列 DISTINCT 或所有非空列计数全部发出来。

现有 `contracts.py:206–237` 支持 COUNT_ROWS、FILTER、GROUP_BY、RATIO 等分析表达式，可以复用。

#### 第二类：单字段统计

- SUM 要求可加性、相同单位和不重复事件粒度。
- AVG 要求明确算术平均适用性。
- MIN/MAX 要求有序尺度及明确统计意义。
- MEDIAN 需要规范声明或充分的统计角色依据。

当前 `measures.py:31–47` 的 `_INTENSIVE` 默认产生 AVG。这需要增加保护，因为比例、利率、单价和平均值再次平均可能错误。

尤其应显式区分：

\[
\operatorname{AVG}(a_i/b_i)
\]

与：

\[
\frac{\sum_i a_i}{\sum_i b_i}
\]

两者只有在明确条件下等价。

#### 第三类：多字段计算

允许通过有限表达式产生：

```text
SUM(x + y)
SUM(x - y)
SUM(x × y)
SUM(x) / SUM(y)
COUNT_IF(p)
```

但必须来自已验证公式或明确的语义原语，并通过：

- 单位运算。
- 分母及零分母策略。
- 输入粒度一致。
- 无非预期 Join 扩张。
- DuckDB 执行与独立统计复算。

不建议直接枚举所有数值列的两两运算。

### 用带成本的覆盖选择替代固定顺序

设 \(M\) 为完成验证的度量集合，\(A(m)\) 为该度量覆盖的独立分析语义。

目标：

\[
\max_{S\subseteq M}
\sum_{a\in\cup_{m\in S}A(m)}w_a
-\lambda\sum_{m\in S}Cost(m)
\]

初始版本可以简单采用贪心选择：

- 相同表达式、相同粒度、同一语义字段去重。
- 计数、可加度量、强度量分别覆盖。
- 证据强度相同时优先成本低、表达式简单者。
- 建议初始上限每数据集 8 个经过验证的非重复度量。

这个上限用于控制输出成本，无需填满。

---

## C3.4 条件映射的更严重问题

完整复算 `OB_units.csv`：

| 统计项 | 数值 |
|---|---:|
| 有参考条件映射的湖 | 40 |
| 其中完全没有输出 | 27 |
| 有参考且有输出 | 13 |
| 有输出且得分非零 | **1** |
| 没有参考条件映射却产生输出 | 10 |
| 总参考条件映射 | 302 |
| 总输出条件映射 | 154 |
| 条件映射得分为 0 的适用湖 | 39/40 |

154 个输出中，有 40 个位于没有参考条件映射的湖。

因此提高 guard 激活率不能作为本模块的主要验收目标。

### 当前表示的局限

`semantic.py:401–417` 把两类 guard 均转换成 EntityType，再生成：

```python
conditions.append(dict(
    target=label,
    when=...,
    roles={label: name+"."+token}
))
```

这里的角色映射只引用了判别字段本身，未必能表达以下内容：

- 条件下主体实体是谁。
- 条件下关系对象是谁。
- 对象身份由什么字段构成。
- 条件限制的是实体、属性还是关系。

而 `ob_checks.py:154–160` 已支持条件关系目标，并要求完整的角色集合。

### 建议引入三种条件映射

\[
\gamma(r)\Rightarrow Type(S(r))
\]

\[
\gamma(r)\Rightarrow Property(S(r),v(r))
\]

\[
\gamma(r)\Rightarrow Relation(S(r),O(r))
\]

分别对应：

```text
CONDITIONAL_ENTITY
CONDITIONAL_ATTRIBUTE
CONDITIONAL_RELATION
```

候选来源限于：

- 明确声明的枚举和类型约束。
- 验证通过的布尔谓词。
- 跨分片稳定的条件属性存在性。
- 有明确关系角色支持的判别列。
- 可绑定且经过验证的文档条件。

`topology.py:317–365` 已经采用逐分片支持、90% 高低存在率和整体覆盖要求，应保留这些保护。

新增条件必须额外验证：

1. 条件表达式具备可执行布尔类型。
2. 有非平凡正、负样本，或明确的规范声明。
3. 所需参与者身份均可绑定。
4. 正例可产生目标断言。
5. 负例不产生该断言。
6. 条件不会丢失原始属性或错误继承身份。

---

# Layer D · DABstep 精准诊断与泛化审视

## D1. 118 道错误的真实构成

复算 `DABstep.csv` 的全部 200 条记录：

| 执行状态 | 错误 | 正确 | 合计 | 正确率 |
|---|---:|---:|---:|---:|
| 强制收尾，有工具错误 | 33 | 13 | 46 | 28.26% |
| 强制收尾，无工具错误 | 46 | 23 | 69 | 33.33% |
| 正常结束，有工具错误 | 4 | 3 | 7 | 42.86% |
| 正常结束，无工具错误 | 35 | 43 | 78 | 55.13% |
| 合计 | 118 | 82 | 200 | 41.00% |

进一步拆分：

- 115 题触发强制收尾，全部为 11 turns。
- 79 道错题触顶，占全部错误的 66.95%。
- 36 道正确题也触顶。
- 53 题记录过工具错误，其中 37 题答错。
- 46 道错题触顶但没有记录工具错误。
- 183 题调用过 `resolve_semantics`。
- 196 题调用过 `browse_semantics`。
- 200 题的 `resolve_truncation` 均为 0。

按难度：

| 难度 | 正确 | 错误 | 正确率 |
|---|---:|---:|---:|
| Easy | 27 | 7 | 79.41% |
| Hard | 55 | 111 | 33.13% |

79 道触顶错题中，有 76 道为 Hard。

这说明在线求解预算与问题复杂度存在明显关联，但现有 CSV 无法建立因果关系。

---

## D2. Q40：比例与百分数

`DABstep.csv:14`：

```text
turns = 8
forced_final_used = False
run_sql = 5
run_sql errors = 2
browse_semantics = 2
resolve_semantics = 0
```

主稿第 120 行记录：

\[
0.099996\times100=9.9996
\]

参考为 `9.999566`。

这高度提示比例与百分数之间可能存在尺度转换问题。

### 相关源码

- `attributes.py:67–97` 可以识别百分比单位。
- `measures.py:39–40` 对比例类字段默认选择 AVG。
- `induction/lowering.py:47–52` 在相同单位相除时产生无量纲单位 `"1"`。
- `contracts.py:228–231` 的通用 RATIO 没有显式百分数输出尺度。
- `compiler/dab.py:185–187` 仅在 `o.unit` 存在时传递单位。
- `runtime/readable.py:245–292` 的普通契约摘要没有单独的输出尺度字段。

### 建议增加显式量纲与表示尺度

```python
@dataclass(frozen=True)
class QuantitySpec:
    dimension: Dimension
    canonical_unit: Unit
    storage_scale: Rational
    display_scale: Rational
    aggregation_grain: GrainSpec
    rounding_policy: Policy
```

对比例定义：

\[
q=\frac{a}{b}
\]

展示百分数：

\[
p=100q
\]

契约输出：

```yaml
dimension: dimensionless
canonical_representation: fraction
available_representations:
  fraction: 1
  percent: 100
  basis_points: 10000
zero_denominator_policy: REQUIRED_OR_DECLARED
rounding_stage: OUTPUT
```

图构建阶段仅产生可用的通用表示及转换关系。具体任务要求哪一种展示尺度由在线问题解释阶段选择。

不能使用“结果小于 1 就乘 100”的规则。

**Q40 没有调用 resolve。** 因此，如果只修改 resolve 中的返回内容，无法保证改善该题。需要在 browse 的简短摘要中也提供能识别输出维度的信息，或者在在线结果格式化阶段处理单位。

---

## D3. Q18：完整交付与可执行性的区别

`DABstep.csv:5`：

```text
turns = 5
forced_final_used = False
tool_error_counts = {}
browse_semantics = 2
resolve_semantics = 1
read_file = 1
run_sql = 2
resolve_truncation = 0
```

主稿记录四个请求根均已返回，但仍出现参数缺失或重放提示。

`runtime/catalog.py:335–382` 已经区分：

```python
complete = not missing

executable = not (
    missing
    or required
    or invalid
    or payload["unresolved"]
    or blocked
)
```

这说明：

- 根节点全部交付。
- 引用依赖图完整。
- 必填参数已提供。
- 算法可执行。
- 计算口径已正确确定。

这五件事具有不同的判定条件。

另一个问题是 `catalog.py:467–491`，系统会在预算允许时自动追加 related constraints。附加约束可能带入与主查询执行无关的参数或未决条件，必须区分请求根与附带参考信息的依赖。

### 建议改进为逐根执行契约

```yaml
roots:
  - id: ...
    delivery: COMPLETE
    executable: false
    missing_parameters: [...]
    unresolved_policies: [...]
    replay_required: true
    blocked_by: [...]

related_context:
  - ...
```

将参数按作用域分类：

```text
REQUIRED_FOR_REQUESTED_ROOT
REQUIRED_FOR_OPTIONAL_EXTENSION
OVERRIDABLE_DEFAULT
UNRESOLVED_SEMANTIC_CHOICE
```

并对比例度量显式交付：

```text
numerator
denominator
population
grouping_grain
aggregation_order
weighting
zero_policy
unit
```

例如平均欺诈率可能涉及：

\[
\frac{\sum_i fraud_i}{\sum_i total_i}
\]

或者：

\[
\frac1{|G|}\sum_{g\in G}
\frac{fraud_g}{total_g}
\]

如果上游文档不足以确认采用哪种定义，应交付多个可验证的定义及差异，不应自动择一。

现有 CSV 无法确认 Q18 最终 SQL 的错误位置，也无法确认参数提示是否实际导致错误。

---

## D4. 哪些问题属于在线求解器

建议明确划分责任。

| 问题 | 图构建改进 | 在线求解器改进 |
|---|---|---|
| 比例与百分数 | 单位、尺度、转换契约 | 选择正确输出格式 |
| 分母定义 | 结构化定义、来源、粒度 | 根据问题选择定义 |
| 缺失参数 | 精确指出参数及作用域 | 提供参数或选择替代计划 |
| 重复匹配 | 扇出风险与聚合策略 | 编写正确的预聚合 SQL |
| SQL 语法或执行错误 | 提供合法表达式和类型 | 错误定位与有限重试 |
| 11 turns 用尽 | 提高单次契约信息密度 | 规划、预算管理、提前收尾 |
| 推理路径选择失败 | 提供可比较且可验证的语义程序 | 选择、组合、校验计算路径 |

建议 v1.3 只处理左侧通用契约能力，单独记录在线求解器瓶颈。

不能将触顶题统一归因到图，也不应通过针对 Open-200 的任务关键词或固定查询模板解决。

---

## D5. 对 blueprints.py 和 policies.py 的学术泛化审视

### 结论：建议同步做一次有限的泛化收敛

这两个模块没有必要整体删除，但有若干隐含规则需要收紧，否则顶会审稿人容易质疑机制是否针对某类业务文档手工构造。

### 1. `blueprints.py` 的风险

值得保留：

- `interval_encoding():24–34` 的数值区间与字面类别分离。
- `calendar_encoding():37–51` 的闰年和完整物理域检验。
- `blueprints():95–106` 的来源文档约束。
- `enrichment.py:290–322` 将计划标成不可执行并保留重放义务。

风险集中在 `blueprints.py:145–196`：

- 发现年度和日序号后，倾向生成按月计划。
- 唯一数值度量存在时，倾向生成 SUM。
- 唯一相关布尔标记配合比例定义时，可能生成过滤求和除以总和的表达式。
- 文本词干相关性参与了计算操作数的推断。

这些模式在很多业务场景中合理，但一般关系代数无法证明它们总成立。

例如出现年度和日序号，不能推出分析一定基于月粒度；出现唯一数量字段，也不能推出要求按此数量加权。

### 泛化方案

将 Blueprint 拆成独立语义原语：

```text
CalendarDecode
PeriodBucket
IntervalDecode
PredicateFilter
GroupAggregate
RatioDefinition
UnitConversion
JoinReduction
```

每个算子独立携带：

```text
input bindings
output type
grain transformation
applicability predicate
evidence
replay requirement
```

完整计划必须由算子组合产生。

没有明确月粒度证据时：

```text
PeriodBucket(period = REQUIRED)
```

没有明确聚合函数证据时：

```text
GroupAggregate(operator = UNRESOLVED)
```

只有已验证算子组成的计划，才具有可执行资格。

---

### 2. `policies.py` 的风险

重点位置：

- `policies.py:14–35`
- `policies.py:114–136`
- `documents.py:189–242`
- `reconcile.py:214–232`

当前有一条规则：

```text
RULE_TABLE_VACUOUS_EMPTY_WILDCARD_V2
```

当：

- 规则为正向合取。
- 存在空集合导致规则不可满足。
- 同一作用域有 NULL 表示 unrestricted 的文档。
- 未发现反向条件。

系统可能偏好把空集合解释为 wildcard。

这里存在重要的语义边界：

\[
NULL\equiv ANY
\]

并不能逻辑推出：

\[
[]\equiv ANY
\]

空集合可能代表无合法成员、规则禁用、尚未配置，或者刻意匹配不到任何对象。

`policies.py:147–186` 当前已经通过联合 pinning、重新验证和前四坐标保持来限制默认策略，且保留原始 Backbone。这是合理的基础。

但这只能证明默认选择与现有证据相容，无法证明该默认选择具备真实业务语义。

### 建议采用三级策略来源

| 等级 | 依据 | 对外状态 |
|---|---|---|
| DECLARED | 有明确语义声明 | 固定 |
| VERIFIED | 数据或独立可重放条件能够判断 | 带范围的已验证选择 |
| DEFAULT | 多个可行解释中的一般执行偏好 | 可覆盖假设 |

对空集合解释：

- 明确声明空集合代表不限，才允许固定义务。
- 明确声明空集合代表无成员，保留 EMPTY_SET。
- 只有 NULL 的 wildcard 声明时，保留两个候选。
- 若不同解释造成明显结果变化，要求显式参数，提供敏感性统计。

建议保留：

```text
SQL_NULL_V1
NO_IMPLICIT_ROUND_V1
PRESERVE_MATCH_BAG_V1
```

同时明确它们是执行默认策略，不能形成额外语义证据。

### 学术防过拟合要求

v1.3 增加规则注册表，每个新增规则必须记录：

```text
规则的关系代数或统计含义
适用条件
必要见证
反例
输出声明强度
失败时的回退行为
版本和参数版本
```

并执行：

- 表名、文件名、字段名随机重命名测试。
- 单位替换测试。
- 文档同义改写测试。
- 反向语义声明测试。
- 移除关键证据后应恢复未决状态的测试。
- 伪相关、相同连续整数域和随机代码簿负控测试。

这是消除审稿人对特定任务适配疑虑的关键工作。

---

# 三、v1.3 收束与优先级裁决

## 3.1 一句话论文主线

**WitnessGraph 在有限计算预算下，通过受约束的结构候选发现、反例驱动的证据采集与保持粒度的编译验证，从异构数据源中恢复可验证关系，并对不可辨识的结构保留显式歧义。**

英文可以表述为：

> WitnessGraph discovers verifiable relational structures under bounded computation, acquires distinguishing evidence for competing interpretations, and preserves uncertainty and execution semantics through compilation.

与当前 v1.2 相比，v1.3 最重要的研究增量是：

\[
\text{给定有限候选集上的验证}
\quad\longrightarrow\quad
\text{有限预算下的候选发现与证据获取}
\]

这比增加更多语义标签或更多模型轮次更容易形成清晰的 SIGMOD/VLDB 研究问题。

---

## 3.2 P0：本轮必做

建议压缩为五个可独立开发、可独立消融的工作包。

| 优先级 | 工作包 | 核心文件 | 建议验收目标 |
|---|---|---|---|
| P0.1 | 全链路关系追踪与发布修复 | `compiler/semantic.py`、`ob.py`、`ob_checks.py`、`readback.py` | 所有已选关系均可追踪，消除可避免的发布丢失 |
| P0.2 | 角色约束补提名与保护域验证 | `keys.py`、`attributes.py`、`measures.py`、`joins.py` | 99 湖入域宏召回提升至少 2 pp，控制增量误报 |
| P0.3 | 逻辑端点与局部键细化 | `build.py`、`layouts.py`、`folding.py`、`indexes.py`、`contracts.py` | 恢复可证明的宽表、可空键和复合键关系 |
| P0.4 | 有证据的角色共存与 Epoch-2 | `topology.py`、`review.py`、`engine.py`、`enrichment.py`、`factors.py` | 产生可审计的新证据改判，不增加无依据决定 |
| P0.5 | 条件角色、度量及执行契约保真 | `contracts.py`、`semantic.py`、`burr.py`、`dab.py`、`catalog.py` | 提升有效映射覆盖，消除单位和执行范围歧义 |

P0.5 应限制在：

- 布尔模板和条件目标类型。
- 有实际身份的 guarded entity。
- 有明确粒度的 COUNT。
- 单位、尺度和参数作用域。
- 收紧 Blueprint 中无充分依据的推断。

不建议将通用文档推理系统重写纳入本轮。

### 推荐实现顺序

```text
P0.1 追踪与绑定修复
    ↓
P0.2 通用补提名
    ↓
P0.3 逻辑端点、局部键恢复
    ↓
P0.4 共存约束、独立证据复核
    ↓
P0.5 目标语义及交付保真
```

原因是先确保新增关系能够被完整计量和发布，再评估候选和求解改动的真实收益。

---

## 3.3 P1：条件性开放

| 项目 | 前置条件 |
|---|---|
| 完整 M:N 关联正式发布 | 原生风险契约可执行，负控误报达标，扇出验证通过 |
| 50%–90% 部分关系正式发布 | 有独立范围证据，孤儿策略可强制执行 |
| 复杂文件族窗口与跨系统时间对齐 | 有可靠的分区、日历和窗口声明 |
| 更广泛可验证多字段度量 | 有单位推导、表达式验证和聚合粒度回放 |
| 基于多跳路径的结构消歧 | 能够排除循环证明及多路径重复 |
| 新增文件格式恢复 | 对多个独立数据源有明确复用价值 |
| 更高级的主动证据选择算法 | P0 的测试收益和成本日志足够支持建模 |

建议首先以 shadow 模式观测 A3、B3 的新增候选。

只有在统计上确认它们具有显著的独立正确性和下游价值后，再开放正式发布。

---

## 3.4 明确不做

| Cut 项目 | 理由 |
|---|---|
| 升级底层模型 | 本轮研究目标是算法优化，现有证据不支持将主要瓶颈归因于模型能力 |
| Join K 从 8 扩到 32 或更大 | 已有全量干预证明当前无收益 |
| 所有同名字段强制配对 | 2,746 个新增对仅 76 个命中 |
| 所有通用 ID 直接允许连接 | 不同局部编号空间具有大量偶然包含 |
| 将全部 PARTIAL_REF 阈值降至 50% | 混淆部分关联与严格引用 |
| 对 190 个未决槽逐一重复询问模型 | 缺少独立证据，增加成本和错误确定性 |
| 将所有同源列多目标关系允许共存 | 容易产生大量维度、代理键和时间碰撞误报 |
| 所有布尔列强制生成目标实体 | 无法区分普通属性、状态、成员资格和对象关系 |
| 任意枚举 SUM/AVG/COUNT 及跨字段运算 | 度量泛滥和业务口径错误 |
| 通过大量同义词表适配具体业务字段 | 泛化风险和审稿风险高 |
| 为特定 QA 问题增加百分数后处理 | 任务级过拟合，无法确定原值尺度 |
| 针对单个文件格式或单湖路径编写恢复逻辑 | 缺少通用结构依据 |
| 通过忽略坏行或伪造字段修复发布 | 破坏原生与发布数据一致性 |

---

# 四、严谨的验收与消融协议

## 4.1 区分诊断指标、主指标和安全指标

当前 OB-99、Burr-58、Open-200 的案例已经用于算法设计，应视为开发与公开验证材料。

任何阈值和模型策略应先固定，再运行统一的公开实验。

不得基于单个湖的结果增加分支、改变字段规则或寻找只在该湖获益的参数。

---

## 4.2 OB Join 验收

### 冻结基线

| 指标 | v1.2 |
|---|---:|
| 99 湖 Probe Recall | 68.97% |
| 99 湖 Domain Recall | 65.35% |
| 99 湖 Published Recall | 56.78% |
| 99 湖 Join F1，按原始计数复算 | 0.57849 |
| 99 湖 Join Semantic F1，按 CSV 均值 | 0.53505 |
| 93 湖 TP | 571 |
| 93 湖未匹配发布边 | 336 |
| 93 湖边级 Precision | 62.95% |
| 93 湖边级 Recall | 59.36% |
| 93 湖边级 F1 | 0.61102 |
| Krama 六湖宏召回 | 8.14% |
| 99 湖未匹配发布边 | 574 |

### 建议 v1.3 发布门槛

以下为预注册建议，属于验收目标：

| 指标 | 最低门槛 | 期望目标 |
|---|---:|---:|
| Domain Recall，99 湖 | ≥68.35% | ≥70% |
| Published Recall，99 湖 | ≥58.78% | ≥60% |
| Join F1，99 湖 | ≥0.5885 | ≥0.60 |
| Join Semantic F1 | 不低于 0.53505 | ≥0.55 |
| 93 湖边级 Precision | ≥62.95% | ≥65% |
| 93 湖新增发布边的参考命中比例 | ≥65% | ≥75% |
| Krama 宏召回 | 不低于 8.14% | ≥10% |
| 已绑定严格关系的无解释发布丢失 | 0 | 0 |

新增边精确率应单独计算：

\[
P_{\rm add}=
\frac{|(P_{13}\setminus P_{12})\cap G|}
{|P_{13}\setminus P_{12}|}
\]

同时报告：

\[
TP_{\rm lost}=|(P_{12}\setminus P_{13})\cap G|
\]

避免通过删除原本正确的关系来换取新增关系命中。

### 关于误报率的严格定义

公开参考中未被收录的关系不一定是错误的，因此：

\[
\frac{FP}{TP+FP}
\]

更准确地说是相对于参考的未匹配发布比例，不能替代统计意义上的 FPR。

真正的 FPR 应在有明确负例的控制实验中计算：

\[
FPR=\frac{FP}{FP+TN}
\]

建议新增负控集合：

- 互不相关但范围一致的连续整数。
- 相同名称、不同实体命名空间。
- 独立类别代码簿。
- 时间维度与随机时间序号。
- 具有相同边际分布但破坏实体对应的数据。
- 结构相同但条件语义相反的表。

建议严格 FK 的这些负控误报率不超过 1%，并要求 95% 置信区间上界达到预注册要求。

任何经证明存在扇出却被发布为严格 FK 的关系都属于硬失败。

---

## 4.3 OB 11 项联合验收

现有 `OB_units.csv` 只提供 Objective 和五项细分得分，缺少完整的 11 项原始指标明细，因此本轮无法复算其余指标的具体基线。

建议正式评测时固定当前官方读取器、适用样本集合和空值处理方式，完整输出全部 11 项。

| 指标 | 建议验收 |
|---|---|
| OB 主 Objective | ≥0.3467，目标 ≥0.355 |
| Join F1 | 至少提高 1 pp |
| Join Semantic F1 | 不回退 |
| Metrics | 在固定适用集合上提高至少 1 pp |
| Conditional Mapping | 非零得分湖数从 1 个增加至至少 4 个 |
| Hierarchy | 不回退 |
| 其他官方子项 | 逐项报告，任何超过 0.5 pp 的下降均单独审查 |

同时增加三个诊断指标：

1. 参考度量的已绑定字段覆盖。
2. 每种度量表达式的有效新增命中率。
3. 条件映射的主体、对象和谓词同时正确的比例。

不能将新增输出数量作为单独成功标准。

---

## 4.4 Burr-58 联合验收

从 CSV 复算：

| 分组 | Macro F1 | Class F1 | Relation F1 | Attribute F1 |
|---|---:|---:|---:|---:|
| 全部 58 | 0.74986 | 0.81013 | 0.66816 | 0.77126 |
| Real-4 | **0.46698** | 0.56260 | 0.32858 | 0.50973 |
| Micro-54 | **0.77081** | 0.82847 | 0.69331 | 0.79063 |

值得关注的是，L0 的 Real-4 Macro F1 为 `0.47433`，高于 Auto 的 `0.46698`。

这表明总体 Auto 优势不能代表真实复杂场景已全面获益。

建议：

| 验收项 | 门槛 |
|---|---:|
| Burr-58 Macro F1 | ≥0.755 |
| Real-4 Macro F1 | 不低于 0.46698 |
| Micro-54 Macro F1 | 不低于 0.77081 |
| Relation F1 | 至少提高 1 pp |
| Attribute F1 | 回退不超过 0.5 pp |
| 单个 Real 场景 Macro F1 | 回退不超过 2 pp |
| 无法绑定实体身份的错误关系 | 0 |

Real-4 样本量很小，必须逐场景报告差异，不能只给平均值或依赖显著性检验。

此外，建议增加 guarded entity 的专项指标：

```text
guard proposal coverage
verified guard selection
target entity binding success
conditional bridge round-trip
false entity induction
attribute retention
```

---

## 4.5 DABstep Open-200 验收

冻结：

- Qwen3.8-27B。
- 在线求解器版本。
- 最大轮数。
- 工具接口。
- Token 和时间预算。
- 解码配置与随机种子。
- 任务顺序及评判口径。

### 必须进行的对照

| 组别 | 图或契约 | 目的 |
|---|---|---|
| D0 | 无图输入 | 测量图总体贡献 |
| D1 | 冻结 v1.2 | 基线 |
| D2 | 仅单位及展示尺度改进 | 单位契约贡献 |
| D3 | 仅参数作用域及交付改进 | 交付贡献 |
| D4 | 仅结构关系改进 | 上游关系贡献 |
| D5 | 完整 v1.3 | 联合收益 |

建议最低验收：

- Official 不低于 82/200。
- Audited-Ext 不低于用户提供的 84/200 基线。
- 期望 Official 达到 86/200 或以上。
- 新增图构建规则不得增加单题在线预算。
- 根节点交付完整率不下降。
- 不得通过错误默认参数提高 executable 比例。

配套 CSV 只有官方判定字段，因此 Audited-Ext 基线需要在后续正式评测中按原协议核验。

需要同时报告：

\[
N_{01}=\#(\text{原错}\rightarrow\text{新对})
\]

\[
N_{10}=\#(\text{原对}\rightarrow\text{新错})
\]

\[
\Delta Accuracy=\frac{N_{01}-N_{10}}{200}
\]

对同题成对结果使用精确 McNemar 检验或成对重采样。

200 题中提升 2 pp 只代表净增加 4 道正确题。该结果可以作为工程验收收益，不能自动宣称具有统计显著性。

---

## 4.6 核心消融矩阵

建议至少运行以下版本：

| 版本 | 新增机制 | 主要回答的问题 |
|---|---|---|
| V0 | 冻结 v1.2 | 基线 |
| V1 | 仅发布绑定修复 | 发布阶段可恢复多少 |
| V2 | V1 + 角色提名 | 名称角色对齐的贡献 |
| V3 | V2 + 类型和值域保护 | 防误报机制的收益和代价 |
| V4 | V3 + 逻辑端点 | 布局与分片恢复贡献 |
| V5 | V4 + 局部键细化 | 原键搜索遗漏贡献 |
| V6 | V5 + 角色共存 | 互斥模型修正贡献 |
| V7 | V6 + 独立 Epoch-2 证据 | 主动消歧贡献 |
| V8 | V7 + 条件实体和度量 | 表达及目标编译贡献 |
| Full | 全部 P0 | 联合收益 |

还需要三个反向消融：

- Full 去掉角色对齐门控。
- Full 去掉命名空间与数值碰撞保护。
- Full 去掉新证据要求，只保留复核投票。

反向消融仅用于隔离研究机制的价值，不能作为正式发布版本。

针对更重要的机制，应补充相同预算下的独立交叉对照。例如：

\[
\text{Top-K 扩容}
\quad\text{vs}\quad
\text{相同额外成本的角色补提名}
\]

\[
\text{随机复核槽}
\quad\text{vs}\quad
\text{预期区分价值排序}
\]

\[
\text{全局宽度 4 键搜索}
\quad\text{vs}\quad
\text{反例驱动局部键细化}
\]

这些实验能够直接回答审稿人对算法贡献和计算效率的质疑。

---

## 4.7 成本与泛化红线

### 计算成本

建议预注册：

| 指标 | v1.3 限制 |
|---|---:|
| 原生精确 Join 测量调用总量 | ≤v1.2 的 1.30× |
| 建图总耗时 | ≤1.25× |
| 建图 P95 单湖耗时 | ≤1.40× |
| LLM 总 Token | ≤1.10× |
| 峰值内存 | ≤1.25× |
| 最大 Join 槽位 K | 保持 8 |
| 每湖高成本结构复核 | 保持最多 6 |
| 新增模型轮次 | 0 |

并补充候选效率：

\[
Efficiency_{\rm proposal}
=\frac{\Delta TP_{\rm domain}}{\Delta N_{\rm measure}}
\]

\[
Efficiency_{\rm publish}
=\frac{\Delta TP_{\rm published}}{\Delta Time}
\]

\[
ReviewYield
=\frac{\#\text{经验证且正确的改判}}
{\#\text{实际执行的复核测试}}
\]

重复测量、缓存命中、分片展开以及模型调用需要分别统计。

### 泛化验证

建议至少做五组机制测试：

1. **重命名不变性**：改变表名、列名，保留数据及独立声明，已验证的结构能力应能够通过其他证据恢复。
2. **命名空间碰撞**：制造完全一致的局部代理键分布，检测错误 FK。
3. **粒度变化**：将目标表复制、增加重复、引入分区，检查关系类型是否降级。
4. **语义反例**：保持数据不变，提供不同的明确文档解释，检查系统是否尊重声明。
5. **证据删除**：移除唯一能够消歧的属性或条款，检查系统是否恢复 UNDERDETERMINED。

重复或高度相似的数据库应按结构来源分组进行重采样，避免同一结构模板被多次计作独立泛化证据。

---

# 五、最终裁决

我建议 v1.3 的研究投入按以下比例安排：

| 工作方向 | 建议投入 |
|---|---:|
| A1 角色、类型和值域约束补提名 | 25% |
| A2 逻辑端点及文件族作用域 | 20% |
| A3/B3 局部键及弱关系验证 | 15% |
| B1/B2 联合求解与独立证据复核 | 20% |
| C1 发布绑定与回读验证 | 10% |
| C2/C3/D 语义契约与泛化收敛 | 10% |

其中 C1 虽然投入比例较低，开发顺序应排在第一位。

**最重要的三个技术决策如下。**

1. **保持严格 FK 验证边界。** 将可空唯一引用、部分关联和 M:N 关联转化为独立的、有明确适用范围和执行风险的命题。

2. **将候选生成纳入研究核心。** 通过角色约束、逻辑布局和反例驱动的键细化发现新的可验证关系，定量证明每单位计算预算能够恢复多少有效结构。

3. **将独立证据作为解除竞争歧义的必要条件。** 允许不同用途的关系在获得证明后共存，无法辨识时保留歧义，并把这些选择完整交付给下游。

从论文角度看，最值得追求的结果是形成一条能够用实验逐阶段证明的链路：

\[
\boxed{
\text{发现遗漏结构}
\rightarrow
\text{精确验证}
\rightarrow
\text{获取区分证据}
\rightarrow
\text{联合选择或诚实弃权}
\rightarrow
\text{语义保真发布}
}
\]

如果 v1.3 能在冻结模型和接近原有计算预算的条件下，让这条链路取得可重复的召回与精确率联合提升，同时保持 Burr Real-4 和 DABstep 的非退化，就已经具备向导师提交下一版 proposal 的充分技术基础。