# WitnessGraph 架构反转审计

**范围**　以下记录来自独立研究副本中的远端 Codex（`gpt-6.3-astra`，`persistent` 思考强度）。审计任务只读归档，路径相对 `witnessgraph/`，行号从 1 起。只讨论模型先提结构、算法独立约束的可行性。研究问题和结论见[架构判断](architecture.md)。

**复核记录**　审计结束后，另核对独立分支 `codex/model-first` 的提交与标签 `v1.6-rc1` 一致，均为 `9b3f75b10961e0878933c3d570c30abd9ccd2060`。归档与独立工作区 170 个受版本管理的文件逐个比较，差异为零。七组手工编排的图摘要及关系数与运行记录相符。未调用建图模型。

**术语速查**　DM 为物理直接映射，full 为完整算法建图。P1 核查键，P2 核查关联。UCC 为唯一列组合，IND 为包含依赖，NDV 为不同值个数。DDL 为表结构声明，PK、FK 分别指主键、外键。IR 是图的内部表示。JOIN 为表间连接，INNER JOIN 为仅保留匹配行的内连接。DAB 指面向 DABstep 数据分析任务的导出，OB 指 OntologyBench 本体基准。G0–G8 是原生图和投影回读的检查项。OFF 表示不启用，DETERMINED 表示在当前选项与证据下已确定。

## 结论

**可以把单条物理等值引用的提名权前移。现有实现还不能独立裁定业务关系为真。** 在 `l0_dm` 之后、索引仍开放时，给定一组有序列对即可测量。单独测量这类已支持的关联无需 `_full()`、键候选列表、`discover_joins()` 或提前按名次截断。原版联合求解和图合成也能接纳这条边，但要自行编排准备步骤，且会重新经过有限域竞争。现有公开的模型模式均先做 `_full()`。

最有判别力的是**同一份输入，只改变提交集合**。单交真边或同号错边，两者都得到 `STRICT_FK`、`DETERMINED`、可解析且标为可执行的 DAB 关系，并通过 G0–G8。两边同交则 `OFF`。因此提名者只要省略竞争者，就能改变系统眼中的“确定性”。反转若只替换提名器，会同时打开漏边和误连两条通道。

## 1　可复核的合成实验

### 1.1 固定语义和完全原版对照

设窑烧记录的印记来自窑炉，储物柜有自己的独立编号。记 K 为 `firings.imprint → kilns.glyph`，L 为 `firings.imprint → lockers.dial`。K 真、L 假是生成场景的约定，不写进主实验的输入或证据。三个 UTF-8 CSV 均以换行结尾，首行为字段名，无空值、DDL 或文档，注册为 `COMPLETE`。

| 文件和表头 | 数据生成顺序 |
|---|---|
| `firings.csv(slip_id,imprint)` | `S1` 至 `S8`，印记序列 `A7,B3,C8,D2` 连续两轮 |
| `kilns.csv(glyph,clay)` | 同一序列一轮，第二列 `blue,red,blue,red` |
| `lockers.csv(dial,aisle)` | 同一序列一轮，第二列 `east,west,east,west` |

`SourceRegistry` 的 manifest 摘要前 16 位为 `cfb9223c8fe1c035`。完全不变的 `build(reg, mode="l0_full", con=con)` 找到 `slip_id`、`glyph`、`dial` 三个单列键，`pool.joins`、`pool.links` 均空。`structural()` 只产生两个目标身份任务。实查对 K、L 的 `_proposals` 都返回空元组，`_DomainProbes.sources` 都为空。源列的不同值个数为 4，低于 5，目标各 4 行，低于 6，列名也没有匹配信号。**缺失发生在提名阶段，尚未比较解的优劣。**

| 路径 | 入口候选数¹ | 关系选择 / 骨干 | 原生关系 / DAB JOIN | 原生图摘要前 16 位 |
|---|---:|---|---:|---|
| 原版 `l0_dm` | 无池 | 无链接槽 | 0 / 0 | `4f4dd869df7c59ed` |
| 原版 `l0_full` | 0 | 无链接槽 | 0 / 0 | `c758e6cefe2ec8e9` |
| 手工编排、原样发现、零注入 | 0 | 无链接槽 | 0 / 0 | `c758e6cefe2ec8e9` |
| 只交 K | 1 | K / `DETERMINED` | 1 / 1 | `7b9e037d81587a72` |
| 只交 L | 1 | L / `DETERMINED` | 1 / 1 | `e329c938fb400680` |
| K、L 同交，顺序正反各一次 | 2 | `OFF / UNDERDETERMINED` | 0 / 0 | `bceeb648a5b6db9c` |

¹ 指交给 `generate` 的 Join 数。摘要取 `canonical.digest(graph)`。表中有求解的路径均为 `OPTIMAL_VERIFIED`。单交时两边的对齐分皆为 0，P1 目标唯一，P2 的行、键覆盖均为 1，直方图 `{1: 8}`，8 对、0 空配、0 多配。基数 `NU` 表示左侧有重复、右侧唯一。选中目标的身份从 `UNRESOLVED` 变为对应键，另一侧仍未定。两边同交时复核记录 `NO_DISTINCTION`，没有禁止子句。它们均可行，系统选择弃权。

### 1.2 人工介入的准确位置

1. 每轮从同样的合成文件重新构建。原版对照直接调用 `build`，没有拦截、替换或改写函数。另一路取 `build(..., mode="l0_dm")`，手工调用 `list(_relations(dm, con))`。先在三张表的 `keys/attributes/profiles` 全空时直接调用 `measure` 和 `adaptive_witness_verify("UCC"/"IND", …)`，K、L 均可测，P2 与 `measure.stats` 相等。
2. **完整对照路径**按 `build.py:101–125` 调用 `_keys`、清字典缓存、`discover_bundles`、`observe_attributes`、`discover_guards`、转置诊断、`ground_numeric_attributes`、`certify`。主实验没有 DDL。对照保留 `discover_joins` 的原结果。人工步骤仅指定表和有序列对，例如 `measure(firings, kilns, (("imprint","glyph"),))`，把原返回值追加到发现结果。没有构造 Join、证据、标签、分数、证明或守卫，没有指定 `declared`、`reference` 或 `fallback_alignment`，没有固定主解。
3. **跳过提名路径**保留上述准备，省略 `discover_joins`，只传人工指定端点的原测量结果。两条路径都执行 `discover_logical → generate → 关闭并置空索引 → WitnessCEGIS(pool.domains, pool.factors, pool.verifier()).solve() → deterministic_review → 有变化则重解 → finish_review → synthesize(dm.graph, pool, solution)`。只对最优已验证解合图。主表 K、L、双交和下表四个变体，共 7 组，逐组断言零注入图等于原版图、追加图等于跳过提名图。用只记录函数进入的 `sys.setprofile` 确认后一路未调用 `_full` 和 `discover_joins`。相等性限于这七组原发现为空的输入。
4. 每组用 `Gates.native()` 和 `DABCompiler().project`，断言内存文档等于 `native_contract(graph)`、关系视图数对应。上述七组另在自动清理的临时目录执行 `Gates.projected`，只用内置 DAB 默认包装，G7/G8 均通过。未提交快照。单交 K、L 的目录各 16 根，16 个完整、15 个可执行，关系根自身均 `complete=true, executable=true`。这是闭包和策略状态，没有执行真实业务查询。

### 1.3 原校验能拒绝什么

只改指定行，每组均单交 K。记 `zero` 为零匹配左行数，`multi` 为匹配到多行的左行数，`pairs` 为实际内连接对数。以下无 NULL。

| 变体 | 行覆盖 / 键覆盖 | pairs / zero / multi | 原测量和求解结果 |
|---|---|---|---|
| 窑炉末尾追加 `A7,blue` | 1 / 1 | 10 / 0 / 2 | `UNVERIFIED`，`OFF`，见证 `one target per occurrence`，观察值 2 |
| 末尾追加未被引用的 `Z9,blue`、`Z9,red` | 1 / 1 | 8 / 0 / 0 | `UNVERIFIED`，`OFF`，见证 `unique target`，观察值 5 是目标 NDV |
| 只给源追加 `S9,Z9` | 8/9 / 4/5 | 8 / 1 / 0 | `IND=CONTRADICTED`，`OFF`，见证 `verified key and row coverage`，观察值 1 |
| 窑炉加 `E5`，源为五码两轮再加 `Z9` | 10/11 / 5/6 | 10 / 1 / 0 | `PARTIAL_REF`，选 K，导出 INNER JOIN，丢失孤行 |

前三组各有 1 个原生 ConflictWitness、1 个 ConflictClause，禁止对应的 `link0=K`，无关系导出。第一组直方图 `{1: 6, 2: 2}`，6 + 2×2 = 10。此时 `UCC` 返回 `PASS, result=False`，`IND` 仍有 `VERIFIED_INSTANCE` 和支持数 8/8。**执行检查成功、值被包含、每次只匹配一行是三个命题。** 第二组证明即使本次没有行放大，右键全域重复仍会被拒绝。第四组 `IND` 证据为 `VERIFIED_INSTANCE`、支持 10/11，证明的是阈值内的部分引用，不能读成无孤行。

另把基础三表全部按 `SAMPLE` 注册，K 的 `kind` 仍为 `STRICT_FK`，两个测量证据降为 `SUPPORTED`，基数域为 `NU, NN`，实际选 `NN`。`solver/factors.py:70–98` 对完整快照与抽样区分处理，后者未见重复不能确证长期唯一。`Join.id` 在基本、重复、孤行、样本各轮同为 `j4122fead1aaf79fd`，只由端点、列对、匹配方式及可选布局和守卫生成（`candidates/joins.py:62–69`）。跨版本缓存还须绑定来源和作用域。

## 2　最小可复用边界与压力测试

| 要回答的问题 | 已实测的最小调用 | 能力边界 |
|---|---|---|
| 任意给定列对能否直接量 | `build(l0_dm) → _relations → measure`，或直接用同连接的两个 `ColumnarIndex` 做 `ucc / equality_join` | 无预排名。前者要已绑定、索引开放的 Relation，仍受列宽、布局抑制和类型约束。后者只给物理事实，不自动形成 Join 或证明 |
| 单条引用是否满足原 P2 义务 | 新建 `Pool(tuple(rr),(j,))`，调用 `_link(p,left,*_competition([j]))`，再用原求解器与 `p.verifier()` | 私有局部试验，仅有链接和基数槽。基础 K 可行，重复 A7 时自由解选 OFF。另用全新求解器仅为诊断固定 `pins=((slot,j.id),)`，前者最优已验证、后者 `INFEASIBLE_PROVED`。不将局部解或固定解送去合图 |
| 跳过键发现能否合图 | 基础表只给每个 Relation 填入原 `observe_attributes(r,{})`，传原测量 K，再走 `generate`、解、复核、合图、G0–G6 和内存 DAB | 可导出 1 条引用，但三个身份槽全为 `UNRESOLVED`。完全裸的 `generate` 在 `topology.py:705–708 → metrics.py:28–31` 读 `rel.attributes["slip_id"]` 抛 KeyError。局部池也缺 `contracts.py:162–170` 必读的身份槽 |
| 如何保留现有全图语义 | 复用 `build.py:101–145` 的准备和尾部，在 `123–125` 之间合并规范化后的提案 | 对普通无守卫单成员等值边已跑通。生产入口还需保留声明、排斥关系、竞争者、成员支持与布局依赖。现有 `build` 没有外部结构参数 |

以下文件简写 `topology.py`、`joins.py`、`keys.py`、`contracts.py`、`metrics.py` 均在 `candidates/`。

**键候选预算外。** 目标有 12 行，`glyph=K11…K22`，另有 24 个各自唯一的 `attra_id…attrx_id`，源重复引用两轮。原版 `PRUNED_WIDTH=1, PRUNED_BUDGET=1, IDENTITY_LIMIT=12`，16 个发现键不含 glyph，零边。手指定后 P1 真、P2 为 24/24，原生图与 DAB 都有 K。`ProgramIndex` 读得窑炉实体键仍为 `attrg_id`，连接列却为 `glyph`。可测的备用键不会自动成为主体身份，两者可以不同，目标映射仍需单独核对。

**四列硬边界。** 目标为 `area_id,bay_id,deck_id,unit_id` 各取 `lo/hi` 的全积 16 行，源加独立 slip_id 并重复两轮。原版找到四列键，未产生引用。`minimal_ucc=True`，底层 P2 为 32 对、零孤行、零多配，未声明的 `measure` 直接返回 `None`。原版 shadow 只有四个单列 `DOMAIN_ASSOCIATION` 记录，各 256 对、最大扇出 8。不能拿 `declared=True` 越过限制。物理层可验、候选语法不可表达是独立结果。

**九个对手。** 基础源对应 9 张各含同四码的异名小表，每表另有一列交替取值。原版零边。手工测得 9 条 `STRICT_FK`、对齐均 0。`pool.joins` 和 `contested` 各保留 9 条，`link0` 的可选边只有 8 条，另加 OFF。`trayf.flax` 对应的 `jf740141cf755838f` 在域外。复核记录 `RIVAL_OUTSIDE_BUDGET`，可行对手 8，最终 OFF。`RelationTopologyChoice` 虽有 12 个选项容量，实得 8 边加 OFF，补不回缺项。

**可独立区分的正对照。** 扩展到 5 码两轮，源加 `stamp_label`，五个不同文本依次为 juno、iris、mars、luna、hera。两目标第二列改为 `stamp_name` 和 `stamp_title`。各轮原版均零边。提交 K、L 后，让 K 的描述逐行相等、L 循环错位一格，原 T1 生成 `JOIN_ATTRIBUTE_AGREEMENT`（10/10 对 0/10），重解选 K。反过来则选 L，两边全相等则 OFF。若表头用 `clay_name` 和 `aisle_title`，同样的值对比没有触发区分，仍 OFF。`induction/review.py:36–90,93–142,498–522,551–603` 要求描述角色匹配、充分支持、覆盖对手和唯一胜者。这个独立检查有明确作用域，描述同步错配也会误导它。

## 3　从物理清单到导出的源码证据

### 3.1 结构从哪里进入

- **物理入口。** `registry.py:77–105,133–172` 注册、定位、校验来源。`direct.py:51–118,146–194,195–253` 对声明做 P1/P2 检查，用唯一的 `mode=ON` 求解，保留声明、矛盾证据与物理视图，未生成通用关系视图。另起原版正对照，把三张表主键和 K 外键写入合成 `schema.sql` 随包注册。DM 的 `firings.fk0=OBSERVED` 仍为零关系，full 产生 1 条带 `DDL_FK` 的 K，链接槽 `DECLARED/DIRECT`。未在人工路径冒充声明。
- **编排与生命周期。** `build.py:148–184` 只有 `l0_dm` 跳过 `_full`。两种 `wg_27b_*` 先建 full 再 `induce`。`build.py:54–93` 把物理 View、FieldRef、成员、作用域和索引还原为 Relation，并附布局候选。`96–130` 在建池后关闭索引并置 None，故不能直接对已返回的 full.pool 调 `measure`。必要时在 `direct.py:133–143` 丢弃数据之前从 DM 重建索引。`build.py:131–145` 解、复核、合成，单独 `build` 不等于已过提交门禁。
- **有限提名。** `config.py:34–53` 和 `keys.py:160–247` 区分声明与推断。常规非空 UCC 搜索截 24 列、宽至 3、预算 16，另有可空与 `identity.py:23–64` 的有界宽键分支。`bundles.py:173–188` 产生布局、同行角色、投影，截 6。`topology.py:555–603` 建守卫。`joins.py:605–646` 先处理真实声明，分支只限定范围。`350–386,402–465,556–582,662–692` 按有效目标键、局部补键、角色与值样本提名，复合列按锚点限额。`722–812` 再按样本、命名空间风险、支持、覆盖和成员证据筛选，`815–887` 另有布局路径，`934–981` 的 shadow 只作诊断。`1102–1137` 对无键表另建逻辑主体和同行端点。
- **进入有限域。** `topology.py:950–1002` 先做星型处理，声明独立分组并保护同源角色，普通推断按左表和源列集合竞争，独立查找另分。`106–154` 参考入边给身份评分，推断身份通常只留 4 个。`157–225` 排序、判并列、保留竞争记录后截 8，再建链接和基数联合因子。`247–267,315–371,761–814,1003–1024` 另有限定的桥表、声明继承、横向对齐和布局依赖。单边入口不会自动提供任意新拓扑。

### 3.2 硬条件、求解和真实性分层

1. **物理事实。** `verify/indexes.py:224–242` 按键及可选守卫缓存非空频次。`verify/structural.py:20–35,121–175` 校验唯一性、类型和频率连接，按左行匹配数求直方图。行覆盖分母排除左空值，`left_join=pairs+zero`。`verify/dispatch.py:202–214` 把 IND 和 EQUALITY 都派到 `equality_join`，调用者仍要判读结果。`verify/replay.py:73–131` 提供袋差异、上下界和 FULL 的部分空值规则，普通链接不会自动执行全部这些义务。
2. **引用规则。** `joins.py:87–164` 对相同自指、缺字段、未声明宽度超过 3 或被布局抑制的列作限制。非空全覆盖且目标非空值唯一可判严格引用。部分引用阈值为行 ≥ 9/10、键 ≥ 4/5、匹配键 ≥ 5（`28–30`），目标含空值还会改类。`keys.py:47–63` 按完整性定证据状态。`topology.py:227–244` 的硬检查依次看 FULL 部分空值、引用扇出、未声明引用的目标唯一及未验证状态、矛盾证据。它读取已冻结的 Join 统计。`measure` 本身不执行整个提名防线，例如 `joins.py:338–347` 的 DDL 类型族预筛和 `663–667,730–751` 的角色保护与冲突筛选。
3. **联合一致性。** `topology.py:74–103` 将观察函数包装为 Check 和可重放反例。`solver/factors.py:1–38` 缺表项禁止组合，六维分数依次为声明、实例、支持、负损失、效用和描述长度项。`solver/search.py:50–106,157–181,315–341` 只在给定域内传播、分解和搜索。`verify/dispatch.py:227–292` 按检查依赖、批和赋值缓存。`solver/cegis.py:49–118,129–149` 联合验证、学习禁配并重求，`verify/conflicts.py:34–68,85–116` 处理条件和反例缩减。UNKNOWN 可使主解未验证，UNOBSERVABLE 可被保留。`solver/backbone.py:17–31` 排除当前值、保持前四维证据下界反求，无替代才标确定，超时可为 UNKNOWN。该结论只覆盖已编码域、因子与义务，不涵盖被省略的对手。
4. **原生图与门禁。** `contracts.py:80–126` 将解、骨干、冲突和检查写入 IR，普通推断链接是 `SUPPORTED/CONDITIONAL`，OFF 为候选。`287–326,385–398` 只将选中的 Join 编成 EQ/AND、INNER JOIN 和带端点、粒度、槽及证据的 relationship。`runtime/gates.py:101–175,177–194,222–321` 依次检查对象与引用、来源、类型、视图绑定、作用域、决策和冲突。另见 `runtime/typecheck.py:73–114`、`evidence/scopes.py:36–68`。这些检查没有重扫全部替代列对。合法 IR、有效见证与角色命名正确要分别判断。

### 3.3 模型能否带入从未提名的结构

- **常规结构选择受原域限制。** `induction/engine.py:112–145,163–179,199–227` 从 full 的 epoch 0 开始，后续选项、程序再求解、合图、过门禁，失败可回退。`induction/tasks.py:187–232,243–287` 遍历现有 choices，`induction/schemas.py:5–12,29–40,132–155` 和 `induction/symbols.py:43–74,116–132` 绑定本地选项与引用。`induction/enrichment.py:21–29,154–204` 拒绝域外值，普通投票只加偏好。`induction/review.py:179–246,308–333` 的复审也依赖现有竞争域。遥测 `new_candidates` 还含选项、标注、程序，不能用来统计新关系。
- **可选向量检索有一个提前提名的入口。** `joins.py:694–720,752–795` 的 `WG_NEURAL` 路径能在测量前提出强规则未列出的单列对。`induction/client.py:492–536,555–576,621–646` 有已绑定 FK 时返回空，目标限已发现的有效单列键，源列预算 1600，每目标最多 6 个进入初筛、总计最多 220，再每源角色至多 2 个、全局 18 或 28 个。`induction/review.py:605–666` 则只重评已有对手。均只读源码，未运行。它们与 `build` 的模式选择是不同开关。
- **文档能带来新算子。** 单独给基础表和重复 A7 表各加一份合成 `rule.txt`，内容为 “For each firing, match firings.imprint to kilns.glyph using an inner join and keep all matching rows.” 两次原版 full 仍零链接。原 `Documents.tasks()` 提供两源两列及 `e0` 文档证据。远端审计手填六节点响应，按顺序为两次 SCAN、两次 COL、EQ、INNER JOIN，根 n5，每节点引用 e0，键、粒度、策略为空，守卫为空。未伪造模型调用或证据。走 `lower_doc → docs.reconcile → replay → Enrichment.solve("strict") → synthesize → Gates.native → DAB.project`。两次均 ON、`OBSERVED`、`rowwise_verified=True`，分别 8 和 10 行。两次都只有 1 个文档 JOIN、0 个结构链接、0 个 relationship。保留所有匹配的袋语义允许 10 行，与单值引用被拒绝相容。
- `induction/documents.py:377–440` 只放排名前 14 的相关字段，`induction/lowering.py:272–295,325–355,414–458` 要求文档、可达节点和跨端谓词，输出 `document_contract`。`induction/replay.py:312–374` 核对完整匹配袋，不支持的策略可返回 `UNOBSERVABLE`。`induction/enrichment.py:71–104,247–259,369–400` 新增程序槽和 P8，另有 `277–330` 的规则视图 JOIN。这些路径不会为该算子自动创建 join_key、基数竞争或业务身份。

### 3.4 编译器边界

- `compiler/dab.py:102–120,146–217,249–261,290–337` 投影节点、假设与检查，`runtime/catalog.py:343–391` 判依赖完整和执行前提。实查部分引用的内存文档没有 `PARTIAL_REF`、`orphans`、`coverage`、`ind_key`、`max_fanout` 字段或标识，关系根仍可执行。`runtime/gates.py:323–334`、`compiler/readback.py:6–32` 的 G7/G8 检查覆盖与往返一致。`runtime/snapshot.py:140–159` 的 G9 属于快照提交，本次未做。
- 另加只声明三张表 PK 的合成 SQL，原版零边，分别补 K 或 L。`BurrCompiler(None,schema=…,semantic=True).project` 各导出 1 条对应等式，均 `STRUCTURAL_LOSS / SNAPSHOT_OBSERVED`，连带 K 外键声明的原版对照也保留连接、损失基数策略。见 `compiler/burr.py:220–238,376–416,424–432`、`compiler/semantic.py:1569–1607,1763–1769`。只做内存投影，未调用适配器。
- OB 仅静读。`compiler/semantic.py:1078–1103,1117–1174` 分别记录覆盖、孤行、空值范围及映射缺口，`compiler/ob.py:342–355,456–485` 有发布标注及外部读回计数校验。`compiler/publication.py:24–54,78–82` 对关系认证还要求声明 FK、严格引用、可表示、确定性与完整观察等。DAB 目录 EXACT 或原生 DETERMINED 均不能代替该认证。

## 4　最低改造范围与否证条件

1. **只先开放有序等值列对。** 在 DM 后拆出可复用的索引与观察准备阶段。模型仅可引用已注册的源、字段、方向、角色及出处。算法核对作用域、类型、声明冲突、布局、空值与守卫，自行计算统计。禁收模型提供的证据状态、唯一性、置信奖励或声明位。显式记录不支持、不可观测、物理反例与通过的具体命题。
2. **分开测量、竞争与发布。** 在索引关闭前逐提案测量，保留原声明、同角色对手及 OFF，重新生成池和所有依赖。若要所有外部边都可参与求解，还须处理 `_link` 的 8 项截断及复审预算，记录域外对手，必要时弃权。模型只给一条时应主动查同号反例或要求独立的角色证据。未获区分依据时保留条件假设，避免升级为确定业务事实。导出层保留部分覆盖、行放大、作用域和主体映射缺口。现有求解器、反例学习和普通等值 IR 可复用。新型关系或任意图还需另定义语法、义务、合图和目标读回。
3. **什么会推翻价值。** 在相同可见来源、相同测量次数与资源预算下，将模型提案同原版及简单放宽提名的算法对照。逐层统计原域外有效提案、独立语义确认、错误同号接受、弃权、扇出或孤行损失、最终可用关系及成本。若新边都能被低成本算法补齐，或优势只在隐藏对手、降低验证要求时出现，或通过测量的新增边在严谨发布后没有净增益，反转就缺少价值依据。若模型能稳定提供算法未列且有独立依据的正确端点，同时不增加误连和粒度损坏，才支持继续。此次未运行模型，不能推断模型召回、成本或分数。

**执行边界**　仅用指定虚拟环境 `python -B` 的 shell heredoc、当前副本和 `.tmp` 自动清理目录。Python 3.12.13、DuckDB 2.0.1、PyArrow 26.0.1，实验进程固定一个逻辑 CPU，连接与 Arrow 各限单线程。使用默认模块集，未启用神经或决策开关。合成验证进程未联网、调用服务或使用外部适配器，未访问真实数据、基准和历史结果。未改源码、测试或 Git。

## 5　独立测试复核

在同一研究目录的冻结代码上，另用项目自带的 Linux 隔离机制禁用网络连接，独立复跑以下原有合成单元测试。共 **7 项通过**，其中冲突与无冲突分别计一次。它们与前文七组端点输入是两批证据。文档测试用固定响应函数，无模型推理。

| 文件 | 测试函数 | 核查内容 |
|---|---|---|
| `tests/test_induction_27b.py` | `test_offsets_literals_and_trust` | 文档位置与常量的来源约束 |
| 同上 | `test_units_and_typed_ast` | 计算表达式中单位一致性、符号类型和策略 |
| 同上 | `test_document_definitions_and_l2_triggers`（两例） | 一致定义可执行，冲突定义保持未决，导出回读后仍需显式选择 |
| `tests/test_v16_wave1a.py` | `test_proposition_ignores_utility_and_mdl_but_obeys_evidence_and_budget` | 偏好不能使证据相同的解释变成确定事实，超预算留未知 |
| 同上 | `test_proposition_replays_cegis_instead_of_trusting_static_alternatives` | 反求时重新做反例检查 |
| 同上 | `test_no_unobservable_certification` | 不可观测或抽样不能越级认证 |

远端研究目录为 `/data/workspace/yanmy/wg_model_first_lab_20261229`。审计原件位于 `.tmp/boundary/src/.tmp/model_first_audit.md`，运行记录为 `.tmp/boundary/events.log`。本地版补入术语、版本复核及本节。没有改动冻结仓库。
