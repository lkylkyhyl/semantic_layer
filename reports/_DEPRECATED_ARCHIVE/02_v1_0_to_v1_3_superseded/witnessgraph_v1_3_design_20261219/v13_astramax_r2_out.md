# WitnessGraph v1.3 · Round 2 最终协商意见

**最终裁决：同意两期切分，接受本轮六项修正的主要方向，但有四处必须调整技术结论。**

本轮只读复核了 R1 全文、冻结源码、99 湖发布损失记录、相关原始 CSV、Burr 声明与预测快照，以及官方目标读取器源码。

新增取证均采用只读分析。未修改工程、运行模型或重新执行评测。下文新增验收阈值属于建议预注册配置。

---

# 一、六个碰撞点的逐项裁决表

| 碰撞点 | 裁决 | 最终技术意见 |
|---|---|---|
| 1. EOF 有界发布 | **同意，增加充分条件** | 恢复完整 accepted 前缀，保留 PARTIAL，必须通过目标读取器等价验证 |
| 2. 转置维表 | **完全同意，扩大至五湖** | `323781751` 同样存在转置，并且只有两行原始记录 |
| 3. 复数归一化 | **完全同意** | P0.2 必做，采用保守词形归一化，避免破坏实体词干 |
| 3. 合成列名泄露 | **完全同意，修正收益估计** | 优先依据 Header 来源屏蔽，正则兜底，legal 主要损失另有来源 |
| 3. 异质实体门控 | **同意，限制适用路径** | 对纯值域候选实施门控，保留独立声明、同义角色及上下文证明 |
| 3. 精确密度 | **完全同意** | 512 样本只负责提名，全列频率负责碰撞判决 |
| 4. UU 枢纽卫星团 | **同意，修正实际基数** | `554151827` 存在文件副本折叠，原生中心关系实际为 NU |
| 4. 限定词消歧 | **同意，反驳所举竞争对象** | 实际竞争者是 customer 与 salesterritory，store 目标不唯一 |
| 4. T1–T4 触发机制 | **接受质疑，重写最低门槛** | T3 是当前公开湖最现实的新增证据来源，T4 在相关 24 湖没有输入 |
| 5. PK_INHERITANCE | **同意取消无条件偏好** | `032/033` 应优先处理，`030` 没有声明式 FK，必须另行归因 |
| 5. 常量 IRI | **同意方向，修正 D2RQ 语法** | 标准单例 ClassMap 使用 `constantValue`，当前 Burr JSON 适配链缺少直接支持 |
| 6. 两期切分 | **同意，调整四项边界** | 提前小规模文件族验证，降级宽度四正式发布、完整条件实体化和复杂度量扩展 |

## 1.1 本轮改变优先级的新增实证

| 发现 | 本轮复核结果 | 对规格的影响 |
|---|---|---|
| EOF 文件 | 99/99 个 projection 均已核对，确实仅四个文件命中该错误 | C1 成为确定性修复 |
| EOF 原生关系 | 四个文件各涉及四个已选 relationship，共 16 个 | 验收不能仅检查 11 条参考边 |
| 转置维表 | 五湖 Product 均为 2,412 行、14 个不同 ManufacturerID、零孤儿 | A2 的直接收益高于此前估计 |
| legal 合成列 | 20 条目标关系去重后仅对应 7 个文件列等式 | 单靠屏蔽合成列无法解决 227 条未匹配 |
| legal 文件展开 | 两条逻辑关系分别展开为 52×2 个文件对 | 小规模成员对验证必须提前 |
| 554151827 | 两份 Product 各 10 行，内容完全一致 | 需要区分物理成员键与折叠键 |
| 151159190 | StoreGeographySK 为 63 行、52 个不同值 | 强制选择 store 将产生扇出 |
| 244046227 | Companies 只有四个不同 Source.Name | T1 下限降到五仍然无法触发 |
| Burr 030 | 只有独立 PK，预测中的两条关系来自双向 name 等式 | 不属于 PK-to-PK 继承修复范围 |

**最重要的分期变化是 legal。**

我撤回 R1 将整个 Krama 文件族问题整体放到后续处理的倾向。

完整区间索引可以延期，小规模文件族的精确成员兼容性验证必须进入 Core。

---

# 二、经协商修正后的关键算法规格补丁

## 2.1 C1 · EOF 有界无损发布

### 2.1.1 恢复侧证明

建议使用 `PARTIAL_EOF` 作为恢复原因，保留现有 IR 的 `Completeness.PARTIAL`。

`eof_truncated=True` 表示已证明存在可安全隔离的损坏尾部。

它不承担推断文件损坏成因的职责。

Core 首版采用以下充分条件。

```text
eligible_eof_prefix(r,t) :=
    r.status == OK
    AND len(r.tables) == 1
    AND t.reader is a delimited reader
    AND t.rows > 0
    AND rejected == 1
    AND conversion_errors == 0
    AND every rejected record has verified position
    AND first_rejected_position > last_accepted_position
    AND rejected suffix reaches physical EOF
    AND no unaccounted records exist
    AND no ambiguous block boundary exists
    AND record conservation holds
```

这里刻意将 Core 限定为恰好一条拒收记录。

多条连续尾部拒收可在后续扩展，当前四个案例无需承担额外风险。

必须同时覆盖 `delimited.py` 的两条恢复路径。

- `_strict()` 使用 DuckDB rejects 表中的位置和错误类型。
- `_read_arrow()` 使用 invalid-row 的位置及恢复结果。
- `_restore_suffixes()` 已补齐的合法短记录不计入尾部拒收。
- `stats` 补出的未知位置拒收不能直接获得 EOF 资格。
- `row.number is None` 时不能凭最后一条错误文本认证。
- 多行引号记录需要通过逻辑记录边界和原始字节尾部交叉确认。
- 严禁将物理换行编号直接等同于 CSV 逻辑记录编号。

### 2.1.2 发布侧修改

`ob.py:208` 的判定调整为以下逻辑。

```python
if not usable:
    unsupported()
elif r.counts.rejected and not certified_eof_prefix(r):
    unsupported()
else:
    publish_with_bound_reader()
```

显式设置 `tags["bounded"] = True`。

避免 `_parse()` 进入普通 DuckDB 全文件读取分支。

单表、连续、无内部空记录时使用：

```yaml
header: false
skiprows: b.body
nrows: t.rows
names: original_reader_names
read_as_text: true
keep_default_na: false
encoding: original_encoding
```

有内部空记录时沿用 `ob.py:95–96` 的末条接受记录位置计算读取范围。

此时不能无条件使用 `nrows=t.rows`。

Core 中 EOF 文件强制单文件绑定，避免与其他成员共用读取范围。

禁止 `ignore_errors`、隐式跳行、修改原文件、修补截断字段。

### 2.1.3 完整性与回读

目标扩展至少保留以下字段。

```text
completeness = PARTIAL_EOF
accepted_rows
rejected_rows
last_accepted_position
rejected_suffix_start
reader_spec_hash
accepted_scope_hash
```

现有 `ob_checks.py:314–353` 会检查行数、成员贡献、唯一性和部分引用覆盖。

这些检查仍不足以证明两个输入 multiset 完全相等。

新增严格检查：

- 原生 accepted 数据与目标核心表逐列对齐。
- 保留原始字符串、空字符串、NULL 和重复次数。
- 对四个新开放文件执行双向 `EXCEPT ALL` 或等价精确频率比较。
- 分区摘要可以加速检查，但不能单独充当无损证明。
- `before_load` 会释放原生数据，必须提前保存可复核的比较输入或使用可重放扫描。
- 失败时撤销该有界读取路径，恢复 `UNSUPPORTED`，重新生成依赖投影。
- 不允许通过减少目标行数实现回读成功。

四个文件的验收总量为 **5,710,834 条 accepted 记录**。

| 湖 | accepted | 原生已选关系 | 对应参考漏边 |
|---|---:|---:|---:|
| 151159190 | 220,809 | 4 | 4 |
| 310643525 | 269,958 | 4 | 4 |
| 323781751 | 5,204,561 | 4 | 3 |
| 253297541 | 15,506 | 4 | 0 |
| 合计 | 5,710,834 | 16 | 11 |

其中 `310643525` 的客户引用必须保留 `PARTIAL_REF`。

冻结记录显示该关系有 1,880 条孤儿，匹配 268,078 条。

禁止在修编译器时升级为严格 FK。

`323781751` 还存在 ZipCountry 与 Zip+Country 两种已选地理引用。

必须分别追踪，不能依据参考命中情况选择性发布。

### 2.1.4 ExpectedViews 账本

独立从原生图枚举所有目标相关的已选 View。

```text
ExpectedViews
  = Exact
  ⊎ Renamed
  ⊎ StructuralLoss
  ⊎ SemanticLoss
  ⊎ Unsupported
  ⊎ Rejected
```

每个 View 必须且只能获得一个终态。

每条 relationship 额外保存：

- 原生 View ID 和候选 ID。
- 左右 source、成员、块、列 ordinal。
- 目标 dataset、字段和实际发布关系名。
- 原生匹配数、孤儿数、最大扇出。
- 目标回读结果及损失原因。
- 完整性与适用范围。

取消 `planned = list(coverage)` 对完整性证明的替代作用。

完整绑定且具有可表达读取计划的关系进入 `critical`。

不允许通过事后标记 unsupported 掩盖实现错误。

---

## 2.2 A2 · TRANSPOSE_TABLE 正式进入 Core

### 2.2.1 修正案例数量

本轮实际读取了五个湖的 Manufacturer 与 Product。

| 湖 | 原始 Manufacturer 矩阵 | 恢复后的物理数据行 | 转置后实体数 | Product 匹配 |
|---|---:|---:|---:|---:|
| 108574001 | 3×15 | 2 | 14 | 2,412/2,412 |
| 132725207 | 4×15 | 3 | 14 | 2,412/2,412 |
| 144879316 | 4×15 | 3 | 14 | 2,412/2,412 |
| 148631860 | 4×15 | 3 | 14 | 2,412/2,412 |
| 323781751 | 2×15 | 1 | 14 | 2,412/2,412 |

因此 9 条零匹配中，至少 **5 条已经能够通过转置解释**。

尤其注意 `323781751`。

如果直接在 `Table.rows` 上应用 `rows >= 2`，将再次漏掉该湖。

### 2.2.2 布局提名

定义包含原始表头的矩阵 \(M\in V^{r\times c}\)。

```text
2 <= r <= 16
4 <= c <= 512
attribute_names = M[:, 0]
entity_keys = M[0, 1:]
```

初始提名必须同时满足：

1. 首列非空且规范化后属性名唯一。
2. 首列具有文本属性名结构。
3. 首格具有标识符、编码或明确实体键角色。
4. 首行其余单元格非空、唯一、类型一致。
5. 后续每行的非空值具有一致的语义类型。
6. 至少存在一个可解释的非键属性。
7. 原始单元格能够按坐标无损往返。
8. 不存在明确冲突的 DDL、读取计划或分块证据。

构造逻辑关系：

```text
T.columns[i] = M[i, 0]
T[j-1, i] = M[i, j]
1 <= j < c
```

逻辑行数为 `c-1`。

逻辑属性数为 `r`。

逻辑行来源为 `(member, block, original_column_ordinal)`。

### 2.2.3 防误判的关键负控

几何形状只能触发候选生成。

以下情况禁止仅凭矩阵形状提交转置：

- 首行是连续年份、月份、季度或其他周期标签。
- 首列主要为金额、成本、销量、比率等度量名。
- 首行全部是数值，但首格没有键角色。
- 普通交叉统计表、相关矩阵、混淆矩阵。
- 重复实体编码、合计列、层级混合列头。
- 首列存在重复属性名或不可解释的空白属性。
- 转置后仅借助任意数值区间碰撞获得外部关系。

正式选择要求至少一项独立结构见证。

```text
ExternalAnchor :=
    compatible_external_role
    AND verified_unique_transposed_key
    AND exact_domain_measurement
    AND no_namespace_conflict
```

首版要求至少五个不同匹配键，且通过现有严格覆盖标准。

两行原始矩阵额外要求首格实体词干与外部引用角色精确一致。

若 PERIOD 与 TRANSPOSE 同时成立，由外部角色、属性结构、验证结果联合区分。

不能区分则保留原物理布局。

### 2.2.4 真正进入求解与发布

```text
z_original + z_period + z_transpose = 1
x_join <= z_required_layout
x_physical_conflict + z_transpose <= 1
```

物理数据和原始血缘始终保留。

布局选择约束语义端点的解释。

禁止未选中的转置候选提前抑制其他可行布局。

逻辑字段必须拥有独立的 `FieldRef.owner` 和来源映射。

`Programs.join()` 必须实际引用对应逻辑 View。

**官方 OB 读取器存在一个容易踩坑的细节。**

本地 `eobverify.py:130–188` 中，`layout="transposed"` 只会触发 pandas 读取分支。

该分支没有执行矩阵转置。

因此必须由目标 `source` SQL 实现确定性转换。

推荐读取完整原始矩阵，包含第零行。

采用固定列集合的 `UNION ALL` 与唯一属性选择表达式构造转置。

必须逐一验证属性出现次数，防止聚合吞掉冲突。

G8 分开检查原始记录贡献、逻辑行数和单元格映射。

### 2.2.5 PERIOD 共用实现

`101248502` 已复核：

- 原始数据 193 行。
- 76 个年份表头。
- 目标 Years 恰好有 76 个唯一年份。
- 展开结果应为 **14,668 行**。
- 原始年份区域包含 4,599 个空字符串单元格。

虚拟年份频率直接使用每个年份对应的物理数据行数。

保留空值及 ordinal，不得默认过滤空度量。

转置和周期展开共用布局依赖、频率验证与回读框架。

---

## 2.3 A1 · 三项源码问题全部列入 P0.2

### 2.3.1 复数归一化

同意修复 `_words()`。

应在独立 token 上执行保守归一化，再合成角色签名。

| 规则 | 正例 | 保护要求 |
|---|---|---|
| 辅音 + `ies` → `y` | countries、categories | 保留歧义词及已知不可变词 |
| `sses/xes/ches/shes/zes` 去 `es` | addresses、boxes | 保留原始 token 供回退 |
| `uses` 的受控还原 | statuses、campuses | 不对全部 `uses` 机械裁剪 |
| 普通复数去 `s` | customers、products | 保护 ss、us、is 等词尾 |
| 标识符后缀分离 | CategoriesID | 先分词再还原实体词干 |

额外保护 `series`、`species`、`analysis`、`business` 等。

建议保留原始签名和归一化签名两套表示。

原始完全匹配排序高于词形还原匹配。

本轮已验证 `159612708` 的两条 Status 关系。

- `Issue_Total_In_Labeled_Final` 为 25/25 匹配。
- `Issues_In_Labeled_Final_rpt` 为 38/38 匹配。
- 目标 Statuses 有五个唯一值。
- 第二张源表仅有三个不同状态。

因此名称角色提名不能统一套用 `_DomainProbes` 的五键最低限制。

### 2.3.2 合成列名屏蔽

同意正则修复，但优先使用结构来源。

```python
synthetic = (
    not header.raw.strip()
    and not any(part.strip() for part in header.path)
)
fallback = re.fullmatch(r"column\d+", normalized)
```

`detect.py:136` 已经保存了 raw、path 和生成名称。

可直接利用这些信息。

屏蔽范围必须覆盖：

- `_match()` 的完整同名路径。
- `_proposals()` 的复合键同名兜底。
- 角色包含、限定词和名称别名路径。
- `_DomainProbes` 的无独立语义支持路径。
- 局部复合键细化中的名称奖励。
- B2 的描述字段和限定词证据。

真实原始列名恰好叫 `column_003` 时允许明确声明恢复其语义。

合成列仍然可以参与物理扫描、显式声明和可证明的布局转换。

### 2.3.3 异质实体词干门控

建议将字段语义表示为：

```text
RoleSignature = (
    entity_stem,
    key_marker,
    qualifier,
    semantic_family,
    namespace_anchor,
    confidence
)
```

标识符后缀增加 `SK/BK` 的受约束识别。

现有 `keys.py:24–27` 与 `_MARKERS` 并未完整覆盖 SK。

压缩词如 `storesk`、`colorid` 仅在存在独立词干边界证据时拆分。

将角色关系分为五种。

| 类别 | 示例 | 纯值域路径 |
|---|---|---|
| EXACT | customer_id → customer_id | 允许 |
| ROLE_ALIGNED | billing_customer_id → customer_id | 允许 |
| VERIFIED_ALIAS | author_id → user_id，具有独立同义证据 | 允许 |
| UNKNOWN | ptid、uid、局部缩写 | 进入受控复核 |
| CONFLICT | color_id → store_sk | 禁止直接发布 |

硬冲突规则：

```text
value_only
AND source_role_confident
AND target_role_confident
AND disjoint_entity_or_semantic_family
AND no_independent_namespace_witness
```

针对非实体字段另设语义类型冲突。

```text
postal_code → transaction_identifier
weekday_ordinal → person_identifier
quantity → entity_identifier
measurement → surrogate_identifier
```

这些冲突无需等待数值密度检测。

合法异名键的救援证据按强度排序：

1. DDL 显式 FK。
2. 独立文档中的角色绑定。
3. 已验证的实体对应或代码簿。
4. 独立描述属性一致性。
5. 已确定的共同外键上下文。
6. 目标表名与源实体词干的明确锚定。

最后一项可以保护候选进入验证，不单独证明同义。

`author_id → user_id` 如果只有整数包含，保留为待证候选。

如果存在 Author.email 与 User.email 的唯一对应，可恢复为已验证引用。

`Patient ID → Patient Profiles.PtID` 必须作为正控。

冻结快照中该关系存在多个真实命中，且已有 `alignment=0`。

直接禁止所有异名 ID 会造成确定性召回损失。

### 2.3.4 全列密度判决

完全接受对 512 采样缺陷的判断。

另一个必须修正的位置是 `keys.py:113–139`。

其 `_profile()` 最多使用 8,192 行，因此 `profiles[x]["ndv"]` 同样不能作为精确密度分子。

使用已有 `ColumnarIndex.frequencies()` 获取真实非空不同值。

\[
\rho_X=\frac{|D_X|}{\max D_X-\min D_X+1}
\]

仅对全列可证明无损转换的整数域计算。

保留前导零、非规范数字编码的原始等值语义。

初始碰撞筛查：

```text
dense_target = target is a dense local integer namespace
short_range = span_X < 0.5 * span_Y
dense_source = rho_X >= 0.25
collision = dense_target AND short_range AND dense_source
```

同时保留原 `_dense_range()` 的异常值鲁棒检查。

不能用全域 min/max 替换已有分位数保护。

本轮对 `121963756` 的实际读取结果如下。

| 字段 | NDV | 最小值 | 最大值 | 精确密度 |
|---|---:|---:|---:|---:|
| CustomerAddress.postcode | 873 | 2000 | 4883 | 0.303 |
| Customer10.postcode | 873 | 2000 | 4883 | 0.303 |
| NewCustomerList.postcode | 522 | 2000 | 4879 | 0.181 |
| CustomerDemographic.customer_id | 4000 | 1 | 4000 | 1.000 |
| bike_purchase.customer_id | 44 | 11 | 3992 | 0.011 |

后两类稀疏碰撞说明密度修正不能独立解决问题。

必须联合使用语义冲突、局部代理键保护和全列密度。

### 2.3.5 多因去重

`consider()` 修改为先聚合提名来源，再执行共享测量。

```text
ProposalKey → {
    reasons,
    role_witnesses,
    risk_flags,
    rejection_reasons,
    exact_measurement
}
```

`seen` 仅用于避免重复执行同一精确测量。

纯值域路径被拒绝，不得吞掉后续独立角色路径。

风险标记同样不能被后续弱名称提名覆盖。

强声明、角色对齐、时间角色、纯值域分别设置资格门槛。

---

## 2.4 必须提前的 Krama 最小修复

这是本轮我对你分期提议最明确的一处反对。

### 2.4.1 legal 的真实组成

解析冻结 `model.semantic_model.yaml` 和 132 个登记源文件后，复原得到：

| 组成 | 文件列等式数 |
|---|---:|
| 两组 State MSA → Metropolitan Areas | 208 |
| column_002 至 column_005 | 7 |
| 其余关系 | 15 |
| 合计 | 230 |

与 `OB_units.csv` 中 230 条发布记录一致。

其中合成列的 20 条 YAML 关系在物理锚点去重后仅剩七条。

主要问题发生在以下两组成员展开。

```text
52 Fraud state files
    × 2 metropolitan report files

52 Identity Theft state files
    × 2 metropolitan report files
```

对 106 个原始文件的只读抽查与逐对统计显示：

- 两组源文件各有 452 条有效记录。
- 每个州文件均具有对应类别的正匹配。
- 跨类别文件组合未发现正匹配。
- 四条包含重音字符的记录受读取工具字符解码影响，须用正式 cp1252 路径复验。
- 冻结官方运行记录分别给出 452 次匹配。

因此应优先验证 104 个错误展开方向是否能够安全消除。

### 2.4.2 Core 实现

仅处理规模有界、存在精确相等连接的物理文件族。

```text
pair_count <= 256
J[i,j] = sum_k freq_L[i,k] * freq_R[j,k]
```

对每个成员对保存：

- 共同不同键数量。
- 精确匹配行数。
- 局部唯一性与扇出。
- 原生关系的成员作用域。
- 是否具有独立分区或角色证据。

对推断关系中的零支持成员对，不生成无依据的跨文件连接。

显式声明关系与空表不得因此被否定。

目标表达无法精确表示成员兼容矩阵时，拆分物理绑定。

要求所有发布矩形的并集精确覆盖支持矩阵，且不重复计数。

必须保持原生关系的总匹配次数。

完整时间区间索引、窗口重叠与大规模天文分片仍留在 Extended。

---

## 2.5 B1 · 修复 UU 枢纽卫星的对称死锁

### 2.5.1 先修正 554151827 的实际机制

本轮核对了完整 `patch.json`。

`link10` 的问题比单纯的 UU 竞争多了一层。

```text
Product.csv       10 rows, 10 distinct ProductID
Product (2).csv   10 rows, 10 distinct ProductID
FOLD_FAMILY       20 rows, 10 distinct ProductID
```

两份 Product 原始内容完全一致。

五张卫星表各有十个唯一 ProductID，全部匹配。

因此：

- 单份 Product 与每张卫星为 UU。
- 折叠 Product 作为源时为 NU。
- 折叠 Product 作为目标时存在重复。
- 十条参考等式仅对应五个原生候选 ID。
- 五个原生候选共同进入 `link10`。
- `OrderLine → Product` 也因折叠目标非唯一而无法正常提名。

仅增加 `j.states == ("UU",)` 判断将完全漏掉该实际案例。

### 2.5.2 枢纽资格

引入对成员作用域敏感的中心识别。

```text
HubEligible(H,K) :=
    entity_stem(K) == canonical_table_role(H)
    AND unique_role_anchor(H,K)
    AND member_key_verified(H,K)
    AND no_conflicting_entity_identity
```

`ProductID → Product` 满足词干锚定。

`ProductID → ProductInventory` 不能获得同等级中心资格。

表名允许消除明确的文件副本编号和结构性前缀。

遇到多个同强度中心时继续保留竞争。

重复成员必须经过精确内容等价验证。

禁止仅依据相同 schema 或相同 NDV 判为副本。

### 2.5.3 卫星资格与约束

```text
SatelliteEligible(S,H,K) :=
    verified_unique_key(S,K)
    AND exact_key_inclusion
    AND compatible_namespace
    AND distinct_non_key_payload
    AND no_equivalent_selected_path
```

对具有独立业务主键的卫星，区分其自身身份与 Product 引用角色。

PaymentID、InventoryID 的存在不妨碍 ProductID 成为引用端点。

同时禁止将一次样本中的唯一性宣称为永久垂直拆分。

将通过验证的关系重新组织为：

```text
slot = (canonical_hub, key, satellite_role)
```

不同卫星角色可以共存。

同一卫星的多个竞争性中心仍然互斥。

新增以下保护：

- 不生成卫星之间的完全连接团。
- 不重复发布同一等式的两个方向。
- 同一观察证据只计一次。
- 共享键的多个卫星不能被误判成多个桥表参与者。
- 原始折叠表必须保留全部物理重复。
- 禁止未经证明地对原始事实表执行 DISTINCT。

对 `554151827`，首版可保留已验证的 Product→卫星方向。

分别按成员回读验证 UU，折叠层维持 NU。

这样即可恢复五个关系解释，无需先改变全库折叠规则。

`OrderLine → Product` 的反向唯一目标恢复另设消融。

---

## 2.6 B2 · 从零触发复核改为可验证的主动区分

### 2.6.1 先明确可触发规模

我复核了 24 个包含 BI/FDA 未决槽的冻结 build。

合计 152 个 `OFF+UNDERDETERMINED`。

全部 24 湖的 `document_clauses` 均为零。

由于部分大型 patch 文件的只读返回存在截断，本轮结合最终快照和首轮同域快照，完整取得其中 128 个槽的候选支持信息。

`159612708` 的其余 24 个槽未取得完整候选明细。

| 128 个可核槽的最大不同匹配键数 | 满足槽数 |
|---|---:|
| ≥20 | 37 |
| ≥10 | 63 |
| ≥5 | 74 |
| ≥3 | 96 |
| ≥1 | 128 |

其中 13 个槽直接涉及 `110371958` 的合成列。

这些槽应由 A1 消除。

上述数字只是支持规模上界，不能解释成可以成功改判的数量。

你的担忧成立。

R1 的统一二十键门槛会在验证描述字段之前排除大量候选。

### 2.6.2 ReviewTrace 与触发流程

必须在 `reviews()` 的任何 `continue` 和预算截断之前建立追踪记录。

```text
original_slot
source_role
original_rivals
feasible_rivals
excluded_rivals_with_proof
available_tests
attempted_tests
first_failed_gate
new_evidence
old_assignment
new_assignment
new_backbone
publication_result
```

区分六个计数阶段。

```text
Scanned → Eligible → Tested
        → Discriminated → Changed → Published
```

冻结 152 个基线槽必须全部获得诊断结果。

候选重组后按稳定的 source/column/role 签名追踪。

不能直接按 `link10` 等运行期编号关联版本。

已取得明确违反证明的竞争者可以排除。

域外、预算不足、未知验证状态的竞争者不能静默排除。

删除整个竞争集中存在任意 UNVERIFIED 就禁止所有测试的粗粒度限制。

只有与当前最优证据等价且仍可行的竞争者需要参与最终区分。

### 2.6.3 T1 · 描述属性一致性

接受小维表最低五键。

采用分级门槛：

| 条件 | 小域 | 常规域 |
|---|---:|---:|
| 不同可比较键 | 5–19 | ≥20 |
| 可比较键覆盖率 | 100% | ≥90% |
| 描述值 NDV | ≥3 | ≥3 |
| 胜者冲突数 | 0 | 0 |
| 源描述 FD | 精确 | 精确 |
| 可比较竞争者 | 需要反例 | 需要反例 |

不再要求所有目标具有完全相同的描述列名。

允许受约束的属性角色对应、代码簿和无损类型规范化。

对于缺少可比较字段的竞争者，T1 单独不能宣告其失败。

可以结合独立的 T2/T3 解除歧义。

`280113507` 的真实案例具有直接验证价值。

CourseRegistration 的 547 行均可对齐 CourseOffering 的课程名称、描述和类型。

十个不同课程键全部一致。

NoOfStudentsByCourse 同样拥有完全一致的课程名称。

因此单列名称比较仍然不足。

可进一步比较源表的嵌套字段组与独立课程实体结构。

### 2.6.4 T2 · 独立外键上下文

最低触发条件：

```text
independent_path_length <= 2
matched_distinct_contexts >= 3
comparable_distinct_keys >= 5
winning_context_conflicts == 0
```

至少有一条已经明确验证的独立路径。

路径不能依赖当前争议槽或其反向推导。

两侧比较必须具有相同业务粒度。

有明确声明或确定性路径恒等式时，可以绕过统计样本下限。

实际例子是 `151159190`。

`dimstore.SalesTerritorySK → dimsalesterritory.SalesTerritorySK` 已经成立。

本轮核对发现，沿该路径取得的 `SalesTerritoryGeographySK`：

- 与源 `StoreGeographySK` 在 63/63 行完全一致。
- 覆盖 52 个不同地域键。

因此可以证明该直接候选与已有路径存在确定性冗余。

T2 的合法结果包括消除重复解释。

不能因为消除了一个竞争者就自动选择剩余竞争者。

### 2.6.5 T3 · 确定性功能与限定角色

**这是本轮最应该优先实现的 B2 路径。**

支持三类可独立复核的结构测试。

#### T3a · 日历功能

要求目标日期键精确唯一。

至少两个非等价日历属性在全体适用记录上精确成立。

例如年份与月份、月份与季度、日期与星期。

明确记录日历类型和星期计算约定。

`113826403` 已实际复核：

- Calendar 有 1,461 个唯一日期。
- Year、MonthNumber、YearMonth、Quarter 全部由日期精确推导。
- currency 只有 date 和 rate。
- Calendar.KZT 与 currency.rate 在 1,461 行全部一致。
- 已有 Calendar 与 currency 之间的直接关系。

四个事实日期竞争槽具备可执行的 Calendar 功能测试。

无需依赖描述字段、文档或第二次模型投票。

直接汇率引用仍需独立业务用途及非冗余证明。

#### T3b · 限定词与独立命名空间

定义：

\[
Q(H)=Tokens(H)-GenericTokens-KeyTokens-SharedTokens
\]

比较源表、源列与不同目标的剩余限定词。

禁止使用 substring 相似度直接改判。

精确限定词交集可以触发验证。

独立数据字段、声明或结构函数必须进一步支持该限定关系。

`170685166` 提供了比 geography 更适合的正例。

- GDP.IndexID 同时匹配多个经济指标字典。
- GDP Category 包含十个唯一 IndexID。
- 十个 IndexKey 均满足 GDP 前缀与对应 Index Name 的确定性构造。
- 其他候选字典采用不同的业务命名空间。

这是表名限定词与独立字段结构共同证明。

可获得新的结构证据坐标。

#### T3c · 小型来源维度

`244046227` 的四个 Source.Name 必须允许进入确定性验证。

本轮确认 Companies 中四个来源均有唯一 companyIdent 和 companyName。

另外五张表满足以下精确构造。

| 表 | 验证记录 | 精确构造成功 |
|---|---:|---:|
| GeneralLedger | 440 | 440 |
| CustomerSuppliers | 132 | 132 |
| Journal | 29 | 29 |
| Periods | 39 | 39 |
| Vatcodes | 20 | 20 |

共同形式为 `Link = Source.Name + "-" + local_identifier`。

其中 GeneralLedger 有 60 个局部账户编号跨来源重复。

因此 Source.Name 的命名空间作用可以独立验证。

Core 允许以下确定性小域测试：

- 至少三个不同来源。
- 至少两张独立表证明相同的来源分区功能。
- 至少一个跨分区局部编号冲突见证。
- 目标来源键全域唯一。
- 目标具备稳定实体描述或业务身份。
- 排除仅提供汇总数值、空白占位或重复明细的目标。

满足后可以提名 `SOURCE_SCOPE_LOOKUP`。

该角色仍需和其他可行来源解释比较。

不能将文件名天然等同于公司身份。

`244046227` 的 16 条竞争漏边中，13 条指向 Companies.Source.Name。

这 13 条是重点验证集合，不能预先承诺全部恢复。

### 2.6.6 对 geography 竞争案例的明确反驳

冻结 `151159190` 的实际 `link3` 包含：

```text
StoreGeographySK → CustomerGeographySK
StoreGeographySK → SalesTerritoryGeographySK
OFF
```

`dimgeography_store` 没有进入该槽。

它的 StoreGeographySK 有 63 行、52 个不同值。

直接连接会产生 89 行，最大扇出为 3。

因此 store 限定词只能帮助恢复正确逻辑端点。

不得让限定词越过目标唯一性约束。

如果 52 个地域键各自具有完全一致的描述属性，可生成独立的实体投影视图。

原始多重记录必须继续保留。

这部分同时属于 A3 的实体投影恢复。

### 2.6.7 T4 · 文档与模型

最低触发条件为一条独立、肯定、作用域明确的目标引用条款。

允许模型在有限候选与 abstain 之间绑定条款。

保留引用验证、反例检测及证据去重。

没有条款且没有新数据观测时禁止二次投票增证。

当前 24 湖的 T4 预期触发数为零。

这属于输入条件限制，不能通过放宽模型调用门槛解决。

### 2.6.8 解决再次零触发的工程措施

确定性 T1–T3 测试先于 LLM 仲裁执行。

通过程序产生的独立区分证据直接进入联合求解。

模型只处理需要自然语言解释的剩余槽。

保留每湖最多六个高成本复核任务。

共享维度证书允许复用，但每个源槽仍须独立验证适用性。

新增证据继续接受前四坐标的反向求解证明。

禁止用 utility 改变 Backbone 的证据含义。

`159612708` 单独区分：

- 16 条 competing_or_off。
- 其中八条所有对应选择均为 OFF。
- 七条没有 contested 标志。
- 一条存在混合方向选择。

后八条重点审查角色共存与已选赢家，不全部计入 Epoch-2。

---

## 2.7 A3 · 局部键恢复与非唯一关系

### NULLABLE_LOOKUP

保留在 Core。

同时修改键资格发现与 Join 类型判定。

`keys.py:171` 已将含 NULL 的推断键排除。

仅修改 `joins.py:421` 不足以恢复这些候选。

要求非空部分严格唯一，源非空部分满足既有覆盖条件。

保存目标 NULL 数、源 NULL 数、孤儿数和实际适用范围。

禁止作为全局实体 PK、严格非空 FK 或桥表身份使用。

### 局部宽度四

保留反例驱动的生成和验证，正式自动发布降级为 Extended。

原因来自两个真实反例。

- `169833271` 的四列目标键存在多个已经唯一的三列子集。
- `244046227` 的四列目标虽能唯一定位 722 行，源端仅匹配 92/173 行。

扩大键宽度不能保证恢复语义关系。

Core 保持全局宽度三。

局部宽度四仅由重复见证、对应字段组和有限差异集触发。

必须验证最小性、声明作用域与精确覆盖。

M:N 和低覆盖关系继续 shadow，不进入生产引用槽。

---

## 2.8 C2 · Burr 继承与布尔关系

### 2.8.1 PK_INHERITANCE

同意取消 `LOCAL` 的无条件 utility 优先。

需要精确区分三个案例。

| 场景 | 实际 DDL | 冻结布局 | 修复方向 |
|---|---|---|---|
| unit_030 | aid、rid、pid 为独立 PK，无声明 FK | 无继承槽 | 抑制 name 纯值域双向关系 |
| unit_032 | 三个子表 PK 同时引用 person.pid | 三个 LOCAL，均未决 | 声明式继承 |
| unit_033 | 两个子表 PK 同时引用 person.pid | 两个 LOCAL，均未决 | 声明式继承 |

现有 `LOCAL` 偏置属于软偏好。

`enrichment.py:168` 已允许模型投票提供更高 utility。

真正的问题还包括缺少结构性正证据和继承复核资格过窄。

初始优先继承条件：

```text
declared_PK_to_PK_FK
AND proper_observed_subset
AND child_specific_payload
AND at_least_two_distinct_child_roles
AND no_association_conflict
AND acyclic_hierarchy
```

`032` 的三个子表分别匹配 250、150、100 个父键。

`033` 的两个子表各匹配 300 个父键，父表共有 500 个键。

不强制子类互斥。

继承与角色重叠可以同时成立。

必须加入 `unit_057 marriage` 负控。

该表的 `pers_id` 是 PK-to-PK FK，同时存在 `spouse_id → person.id`。

这是典型双参与者关系，禁止自动推断 marriage 为 person 子类。

继承编译需要同步处理：

- 输出真实 `subClassOf`。
- 验证父子身份 URI 的一致性。
- 退役已由继承表示的 FK bridge。
- 检查子表技术性共享 PK 的重复属性。
- 保留具有独立业务意义的标识符。
- 验证继承无环及父类引用有效。

仅修改 `topology.py:257` 无法消除全部重复 pid 属性。

### 2.8.2 布尔族与常量 IRI

同意先检查官方能力，再决定是否发射。

D2RQ 标准单例 ClassMap 的正式机制是 `d2rq:constantValue`，并非 `constantUri`。[D2RQ Mapping Language §5.1](https://d2rq.org/d2rq-language)

本轮进一步检查了本地 Burr 官方实现。

| 位置 | 实际限制 |
|---|---|
| `JsonMapping.py:67–81` | ClassMap 从 `entry["id"]` 读取 URI 模板 |
| `D2RQMapping.py:65` | ClassMap 属性清单没有 constantValue |
| `utils.py:101–109` | URI 模板仅解析 `@@column@@` 形成的 SQLAttribute |
| `classmap.py:111–139` | 默认比较会使用解析后的列集合、条件和连接 |
| `burr_reader.py:146–149` | 仅在存在列引用时校验 RDF URI 模板 |
| `burr.py:207` | 无列引用的身份会进入 blank-node 字段路径 |

当前不能认证静态 URI 方案。

即使无占位符模板能够生成 TTL，也可能在评测对象比较中退化为相同的空列集合。

Core 增加能力测试：

1. 两个不同的固定目标 IRI。
2. 每个目标具有不同的条件引用。
3. JSON、D2RQ 对象、RDF 三层往返一致。
4. 两个固定身份能够被评测器明确区分。
5. 正、负、NULL 样本的条件关系结果正确。

全部通过才允许启用 `GUARDED_ENTITY`。

否则保留原布尔属性，并记录条件实体表达损失。

`unit_005` 的 `relevant_for_*` 使用重复谓词结构发现。

禁止添加该场景专属关键词分支。

至少三个共享前缀、不同对象词干的布尔字段可触发模板提名。

要求真值域精确、对象词干可分离、主体身份有效。

多标签结构只证明候选资格。

---

# 三、最终收敛的 Core 与 Extended 开发边界

## 3.1 最终分期裁决

| 模块 | Core | Extended |
|---|---|---|
| C1 EOF | 无损有界发布、完整账本 | 多段损坏恢复 |
| A1 | 三项修正、时间角色、自然维度、证据聚合 | 更广泛语义别名 |
| A2 PERIOD | 虚拟频率、逻辑端点、限定布局发布 | 复杂多层周期与重复组 |
| A2 TRANSPOSE | 正式提名、验证、求解和发布 | 复合矩阵、多块转置 |
| Krama | 有界成员对兼容矩阵 | 完整区间、窗口、分片索引 |
| A3 Nullable | 正式受控引用 | 多种 NULL 语义与复杂作用域 |
| A3 Width-4 | 局部生成、精确验证、shadow | 正式发布 |
| A3 M:N | 独立验证与 shadow | 关系语义及安全执行 |
| B1 | 中心卫星、独立维度功能 | 更一般的角色图联合优化 |
| B2 | ReviewTrace、T1–T3、复用现有 T4 | 扩展文档索引与主动预算优化 |
| Burr hierarchy | 正式修复 | 无声明继承与复杂多继承 |
| Burr Boolean | 布尔族发现、属性保留、能力测试 | 条件实体正式表达 |
| C3 | 明确粒度的 COUNT | 复杂度量表达式和组合优化 |
| OB Conditional | 损失可追踪 | 三类条件映射重构 |
| DABstep | D0/D1/D4 | QuantitySpec、逐根契约、算子泛化 |

**Core 的唯一研究主线是有界结构恢复、精确验证和有证据的联合选择。**

编译保真作为必要工程基础。

DABstep 作为冻结下游验证。

## 3.2 文件级开发清单

以下路径相对于 `witnessgraph/`。

| 文件 | Core 修改 | 单步验证 |
|---|---|---|
| `config.py` | 冻结新阈值、版本和局部预算 | 配置摘要与快照版本可区分 |
| `recovery/delimited.py` | EOF 位置证明与恢复原因 | 四个正例、内部坏行负控 |
| `compiler/ob.py` | 有界读取、ExpectedViews、成员拆分 | 16 个原生关系逐项追踪 |
| `compiler/semantic.py` | 精确目标绑定、布局 SQL、继承、COUNT | G8 关系及表达统计 |
| `compiler/ob_checks.py` | 增强输入与逻辑输出双层检查 | 等行数错误内容必须失败 |
| `candidates/joins.py` | A1 门控、多因提名、nullable、局部细化 | 新增测量与净命中 |
| `candidates/topology.py` | 卫星解锁、布局因子、继承、布尔族 | 槽位域和角色竞争变化 |
| `induction/review.py` | T1–T3、失败原因、复核排序 | 152 槽诊断 |
| `induction/engine.py` | 确定性证据接入与复核统计 | 新证据、改判、回读闭环 |
| `recovery/layouts.py` | TRANSPOSE 和 PERIOD 逻辑计划 | 五个转置正例及宽表负控 |
| `build.py` | 在 Join 前建立逻辑端点 | 虚拟键实际参与候选发现 |
| `candidates/contracts.py` | 逻辑 View、字段所有权与 Join 表达 | 原生图可追踪和类型正确 |

这是十二个主要生产文件。

若引入独立的 `TRANSPOSE` 表达式算子，还必须同步修改：

- `runtime/gates.py` 注册算子元数与合法参数。
- `runtime/typecheck.py` 注册关系输出和列所有权。

建议接受这两处必要的小改动，实际按 **12 个主要文件加 2 个运行时注册文件** 估算。

不建议为了文件数目标将转置错误编码成普通 UNPIVOT。

现有 `verify/structural.py`、`verify/indexes.py`、`solver/factors.py` 优先复用。

`compiler/burr.py` 的静态身份扩展留待能力测试通过后再做。

## 3.3 C3 的进一步收缩

Core 只开放三种计数语义。

```text
COUNT_ROWS(scope)
COUNT_NON_NULL(field, scope)
COUNT_DISTINCT(identity, scope)
```

`COUNT_ROWS` 必须存在明确事实或事件粒度。

`COUNT_NON_NULL` 必须绑定明确字段及缺失语义。

`COUNT_DISTINCT` 必须使用具有身份角色的键。

不能将任意唯一列自动解释为业务对象。

当前 `ob_checks.py:165–166` 要求度量具有字段绑定。

因此不能直接增加无来源定位的裸 `COUNT(*)`。

优先使用已证明非空的粒度键表达行计数。

保留四个原有数值度量名额，最多额外开放两个经过验证的计数名额。

不自动增加 AVG、比率及派生算术表达式。

## 3.4 单步消融顺序

| 版本 | 相对前一步增加 | 必须回答的问题 |
|---|---|---|
| V0 | 冻结 v1.2 | 基线能否复现 |
| V1 | C1 账本 | 原生关系与发布损失是否完整对齐 |
| V2 | EOF 发布 | 11 条参考边能否真实恢复 |
| V3 | 复数及合成列修复 | 名称证据的净变化 |
| V4 | 异质门控与全列密度 | 未匹配减少多少，损失多少原 TP |
| V5 | 时间及自然维度角色 | 每新增一次精确测量的召回收益 |
| V6 | 小文件族兼容矩阵 | legal 错误展开降低多少 |
| V7 | TRANSPOSE | 五个零匹配关系能否恢复 |
| V8 | PERIOD | 虚拟年份是否实际进入发布结果 |
| V9 | Nullable + A3 shadow | 非唯一问题的真实可恢复空间 |
| V10 | B1 枢纽卫星 | 恢复中心关系时是否产生卫星团 |
| V11 | B2 独立证据 | 未决槽能否获得可审计改判 |
| V12 | Burr 继承与布尔族 | 关系、类、属性的联合变化 |
| V13 | 受控 COUNT | 度量得分与错误聚合变化 |

不要求每个中间版本重新运行全部 27B 实验。

建议使用三级消融。

**第一级，定向冻结案例。**

每步只运行对应的正例和负控。

**第二级，OB-99 无模型回放。**

运行 V0、V2、V5、V6、V9、V10 和完整结构版本。

**第三级，冻结 27B 正式对照。**

主要比较 V0 与完整 Core。

B2 另做关闭新证据的对照。

Burr 与 DABstep 使用相同模型配置、任务顺序和预算。

## 3.5 工期判断

两至三天可以作为第一轮诊断与主要修复冲刺目标。

我不建议将全部逻辑布局、编译回读和三套正式评测压成确定性的三天承诺。

建议安排：

| 阶段 | 工作 | 退出条件 |
|---|---|---|
| Day 1 | C1 + A1 | EOF 定向回读、关键误报负控 |
| Day 2 | 文件族 + A2 | legal 成员验证、五湖转置、周期频率 |
| Day 3 | B1 + B2 + Burr | 核心结构验证、未决槽证据统计 |
| 后续正式回放 | OB、Burr、Open-200 | 统一版本和完整对照结果 |

若时间受限，首先延期宽度四、M:N 的额外实验及 COUNT 扩展。

不得牺牲 C1 回读、A1 防误杀、B2 追踪和基线对照。

---

# 四、给导师 Proposal 的阶段性验收标准

## 4.1 第一层：机制性硬验收

| 项目 | 最低门槛 |
|---|---|
| EOF 输入 | 四文件 accepted multiset 完全一致 |
| EOF 完整性 | 5,710,834 行完整恢复，四条拒收如实保留 |
| C1 参考恢复 | 11/11 重新发布并通过读取器 |
| C1 原生覆盖 | 16/16 具有可核对终态 |
| 静默发布丢失 | 0 |
| 转置维表 | 五湖全部正确识别，至少四湖正式发布命中 |
| 普通宽表负控 | 不得因矩阵形状自动转置 |
| 周期逻辑端点 | 76 个年份全部匹配，14,668 行守恒 |
| 密集区间负控 | 不同实体连续编号不得自动生成严格 FK |
| 合法异名键 | 既有 Patient ID → PtID 正控不丢失 |
| 554151827 | 至少四个中心卫星关系通过验证 |
| 卫星错误完全团 | 0 |
| B2 诊断 | 152/152 个基线未决槽获得归因 |
| 错误严格 FK | 已证实存在扇出的严格引用为 0 |
| Burr 继承负控 | marriage 不得被推断为 person 子类 |
| 静态实体 | 伪造身份及无等价替代的属性删除为 0 |

## 4.2 第二层：B2 防零触发验收

以下为本轮新增的最低可证伪目标。

| 指标 | Core 最低门槛 |
|---|---:|
| 基线槽追踪覆盖 | 100% |
| 实际执行独立证据测试的槽 | ≥15 |
| 获得新增区分证据的槽 | ≥6 |
| 经联合验证产生有效改判 | ≥4 |
| 有效改判涉及独立湖数 | ≥2 |
| 新增改判参考命中率 | ≥75% |
| 仅凭重复模型投票获得确定性 | 0 |

需要分别报告 T1、T2、T3、T4 的 attempted、passed、changed。

证据移除后必须能够恢复相应的竞争或未决状态。

若全部改判集中在同一个模板族，研究性验收仍然不充分。

## 4.3 第三层：OB 全量指标

建议区分 Proposal 阶段最低门槛和完整版本目标。

| 指标 | v1.2 | Core 最低门槛 | 完整版本目标 |
|---|---:|---:|---:|
| 99 湖 Domain Recall | 65.35% | ≥66.85% | ≥68.35% |
| 99 湖 Published Recall | 56.78% | ≥58.78% | ≥60% |
| 99 湖 Join F1 | 0.57849 | ≥0.5885 | ≥0.600 |
| Join Semantic F1 | 0.53505 | 不回退 | ≥0.550 |
| 93 湖 TP | 571 | ≥591 | ≥610 |
| 93 湖未匹配发布边 | 336 | ≤330 | ≤300 |
| 93 湖 Precision | 62.95% | ≥64% | ≥67% |
| legal 未匹配发布边 | 227 | ≤125 | ≤100 |
| Krama 宏召回 | 8.14% | 不回退 | ≥10% |
| 三组等权 Objective | 0.3367 | ≥0.3417 | ≥0.3467 |

额外要求：

- 93 湖新增发布关系参考命中率至少 65%。
- 原有参考命中关系损失不超过三条，逐条解释。
- legal 原有三个 TP 必须全部保留。
- 报告全部十一项官方指标。
- Individual group 的 Objective 降幅超过 0.5 pp 时单独复核。
- 未收录关系继续称为未匹配发布边，实际 FPR 使用有明确负例的控制实验。

仅从冻结基线计算，若其他关系保持不变：

- EOF 十一条全部恢复可贡献约 **1.56 pp** 宏召回。
- 五条转置全部恢复可贡献约 **1.05 pp**。
- Product 十条物理等式全部恢复可贡献约 **0.31 pp**。
- Calendar 四条竞争关系全部恢复可贡献约 **0.29 pp**。

这些是独立案例的理论增量，不是 v1.3 实测结果。

## 4.4 Burr 与 DABstep

| 指标 | Core 门槛 |
|---|---:|
| Burr-58 Macro F1 | ≥0.74986 |
| Burr Real-4 Macro F1 | ≥0.46698 |
| Burr Micro-54 Macro F1 | ≥0.77081 |
| unit_032/033 | 至少一个显著改善，另一个不回退 |
| 单个 Real 场景 | 回退不超过 2 pp |
| Open-200 Official | ≥82/200 |
| Open-200 Audited-Ext | 按原审计协议核对，不低于 84/200 |
| 单题在线预算 | 不增加 |

DABstep 固定三组实验。

- D0，无图。
- D1，冻结 v1.2 图。
- D4，仅替换为 Core 改进后的结构图。

报告 `原错→新对`、`原对→新错` 和净变化。

D4 没有提升时，继续区分图结构收益、下游检索失败与在线计算错误。

不提前将 QA 提升写入论文贡献。

## 4.5 计算预算与泛化红线

| 项目 | 上限 |
|---|---:|
| 原生精确 Join 测量 | 6,742 → 最多 8,764 |
| 建图总耗时 | 1.25× |
| 单湖 P95 耗时 | 1.40× |
| 峰值内存 | 1.25× |
| LLM 总 token | 1.10× |
| Join K | 8 |
| 每湖高成本复核 | 6 |
| 新增模型轮次 | 0 |

文件成员对验证和逻辑频率验证单独计量，并计入整体计算成本。

禁止使用湖编号、场景编号、参考边、目标答案作为运行时规则。

五个 Manufacturer 案例应在泛化分析中视为同一模板族。

重复结构不能独立贡献五次泛化证据。

公开案例用于开发诊断，最终必须冻结规则后统一运行。

---

## 4.6 最终 Proposal 提交判据

我的建议是满足以下四项后即可向导师提交阶段性 Proposal。

1. 发布阶段的确定性断裂已经闭环修复。
2. 同模型、同预算下实现 OB 召回与精确率联合改善。
3. 至少两类新增结构机制获得正例恢复、负控保护和独立消融支持。
4. Burr Real-4 与 DABstep 保持非退化。

无需等待完整时间窗口索引、复杂条件实体、QuantitySpec 或在线求解器重构完成。

但如果收益几乎全部来自 EOF 修复和合成列过滤，而逻辑端点、角色证据和竞争消歧没有产生可验证增益，则尚不足以形成有说服力的算法 Proposal。

### 一句话核心贡献

**WitnessGraph v1.3 在冻结语言模型与有限计算预算下，通过可验证的逻辑端点恢复、角色约束候选发现和反例驱动的联合消歧，扩大可证明的关系空间，并保证所选关系能够保真交付给下游。**

**最终建议：按 Core 立即推进，保留小规模 Krama 成员验证，将完整非唯一关系发布和执行契约重构移至 Extended，以机制性消融和全量非退化结果决定 Proposal 提交时点。**