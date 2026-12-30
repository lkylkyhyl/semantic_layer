# WitnessGraph v1.3-Core 代码实现审查与全量 L0 验收报告

> **日期**：2026-12-20 · **执行模型**：远端 Codex `gpt-6.3-astra`（`model_reasoning_effort="max"`）
> **最终裁决**：**GO（通过全部代码审计、1,233 项单测、0 违规防泄露门控与 Burr-58 / OB-99 全量零 LLM 基准验收，可进入 27B Auto 全量评测）**
> **远端路径**：`aizoo@10.102.37.115:/data/workspace/yanmy/witnessgraph_v1`（快照备份：`.snapshots/v12_frozen`、`.snapshots/v13_pass1`）
> **完整审查档案**：
> - 共识方案：[v13_consensus_plan.md](file:///d:/semantic_layer/reports/witnessgraph_v1_3_design_20261219/v13_consensus_plan.md)
> - Pass 1 完整 Diff：[v13_witnessgraph.diff](file:///d:/semantic_layer/reports/witnessgraph_v1_3_design_20261219/audit_r1/v13_witnessgraph.diff) / [v13_tests.diff](file:///d:/semantic_layer/reports/witnessgraph_v1_3_design_20261219/audit_r1/v13_tests.diff) / [V1_3_CORE_IMPL_REPORT.md](file:///d:/semantic_layer/reports/witnessgraph_v1_3_design_20261219/audit_r1/V1_3_CORE_IMPL_REPORT.md)
> - Pass 2 修复指令与 Diff：[v13_repair_pass2_prompt.md](file:///d:/semantic_layer/reports/witnessgraph_v1_3_design_20261219/v13_repair_pass2_prompt.md) / [v13_r2_wg.diff](file:///d:/semantic_layer/reports/witnessgraph_v1_3_design_20261219/audit_r2/v13_r2_wg.diff) / [v13_r2_tests.diff](file:///d:/semantic_layer/reports/witnessgraph_v1_3_design_20261219/audit_r2/v13_r2_tests.diff) / [V1_3_CORE_REPAIR2_REPORT.md](file:///d:/semantic_layer/reports/witnessgraph_v1_3_design_20261219/audit_r2/V1_3_CORE_REPAIR2_REPORT.md)

---

## 一、预算、合规与门控总账

| 门控维度 | 约束 / 基准 | 实际结果 | 状态 |
|---|---|---|---|
| **Codex 模型与思考等级** | `gpt-6.3-astra` / `max` | Pass 1 + Pass 2 全程严格锁定 | **通过** |
| **Codex 额度上限** | 基线 `7%`，消耗 `≤ 5%`（终值 `≤ 12%`） | Pass 1：`7% → 9%`（`+2%`，53m04s）<br>Pass 2：`9% → 10%`（`+1%`，11m56s）<br>**总消耗仅 `3%`，剩余 `2%` 安全裕度** | **通过** |
| **核心不变量与预算** | `JOIN_CANDIDATES=8`，`MAX_UCC_WIDTH=MAX_JOIN_WIDTH=3`，禁止 `ignore_errors`，不升级 LLM | 全部保持原值，I1–I5 零破坏 | **通过** |
| **单元测试（pytest）** | 全绿 | **1,233 passed, 0 failed, 0 errors**（新增 125 项 v1.3-Core 专项测试） | **通过** |
| **防泄露/零硬编码门控** | `python -m wg_experiments.validation.leakage` 0 违规 | **0 violations**（74 核心模块、1,233 隔离测试、16 物理单元：`external_writes=0, forbidden_reads=0, tcp_connects=0, network_sockets=0`，耗时 14m32s） | **通过** |
| **全量交付率** | OB-99 99/99 & Burr-58 58/58 | **OB 99/99（0 错误/0 降级）& Burr 58/58（0 错误/0 降级）** | **通过** |

---

## 二、审查检出的 10 项真实 Bug 与过度防御问题（Pass 1 → Pass 2 闭环）

Pass 1 虽通过了 Codex 自测的 1,206 条单测与 23 湖抽检，但我们的**逐行源码审计 + 全量 OB-99 / Burr-58 L0 实测**抓出了 **6 个真实 Bug 与 4 处过度防御导致的严重性能/召回退化**（其中 `fdabench` 在 Pass 1 出现 `join_semantic_f1 -0.1068` 的暴跌），全部在 Pass 2（仅耗 1% 额度）精准修复并经全量 L0 实测闭环验证：

### A. 6 项真实工程与逻辑 Bug（全部已修复）
| # | 文件 | 审查检出的 Bug 根因 | Pass 2 修复方式与实测验证 |
|---|---|---|---|
| **1** | `candidates/joins.py` | **`ENTITY_NAMESPACE` 绕过 `range_collision` 与 `role_conflict`**：表名共词（如 `teams`/`players_teams`、`product`/`associated_product`）触发 `anchor` 后直接跳过冲突与密集区间拒收，导致 `professional_basketball` 涌入 9 条 `teams.{rank,year,won,lost...} → players_teams.id` 垃圾边、`138368400/194321012` 误连 `segmentid → productid`。 | 弱提名路径上 `range_collision` 与 `role_conflict` 改为无条件硬拒收，`_namespace` 仅用于裁决 `local_namespace`。`professional_basketball` 垃圾边清零，`join_semantic_f1` 飙升至 **`0.571`**（超 v1.2 `+0.071`）。 |
| **2** | `candidates/topology.py` | **`_stars()` 反转单文件中心表外键方向**：对单成员中心（`Person/Customer/Store/Student`）也强制发 `hub → satellite` 并封杀 `satellite → hub`，导致 `554151827` 6 条子→父外键反向、`280113507` `hierarchy` 从 `0.333` 掉到 `0.000`。 | 按成员数区分拓扑：单成员中心保持规范 **`satellite → hub`**（封杀反向与卫星团）；多成员同构副本中心（如 `Product` 双副本 `NU`）保持 **`hub → satellite`**。`280113507` `hierarchy` 恢复 `0.333`，`554151827` 7 条单中心外键方向全正且 10 条 `Product` 副本边完整保留。 |
| **3** | `induction/enrichment.py`<br>`induction/review.py` | **跨 Epoch 共享状态污染**：`Enrichment.__init__` 未深拷贝 `base.traces` 与 `Choice.values`，Epoch 2 回退后会污染 Epoch 0/1 共享遥测；`deterministic_review()` 原地修改 `choice.values`/`choice.evidence`。 | `Enrichment.__init__` 独立深拷贝 `traces` 与 `choices`；`review.py` 全部改为 `replace()` 不可变替换。新增 `test_discarded_enrichment_cannot_mutate_base_review` 验证通过。 |
| **4** | `compiler/ob_checks.py` | **宽表 `PERIOD` 校验跨多次扫描 `row_number() OVER ()` 非确定性**：`_check_layout` 对每个周期列独立扫表并算 `row_number()` 再 `UNION ALL`，DuckDB 多线程大表扫描时可能与 `semantic.py` 单次编号错位。 | 改为碰撞安全列名 `__wg_rn` + 单次 `WITH numbered AS MATERIALIZED (SELECT *, row_number() OVER () ...)` CTE。新增 `test_period_numbering_is_materialized_once_and_collision_safe` 验证通过。 |
| **5** | `candidates/joins.py` | **`IND` 证据 JSON 的 `alignment` 与 `Join.alignment` 不同步**：`_contained_role()` 在 `measure()` 后补齐 `candidate.alignment`，但 `IND` 证据里的 `claim["alignment"]` 仍停留在 `0`。 | 将 `_contained_role()` 移入 `measure()` 构造 `IND` 证据之前，保证 `Join.alignment` 与证据 JSON 严格一致。 |
| **6** | `candidates/topology.py`<br>`compiler/semantic.py` | **Burr `PK_INHERITANCE` Auto 模式复合主键防崩溃 + 缺 `ddl` 空指针**：`_hierarchy()` 按集合匹配放行 `PK_INHERITANCE`，但 `burr_views()` 用有序 `zip(..., strict=True)` 校验并在顺序不同时抛 `ValueError`；`_inheritance_candidates()` 未判 `not child.ddl or not parent.ddl`。 | 两处统一以 `len(src)==len(dst)==len(pairs) and dict(zip(src,dst))==dict(pairs)` 校验，补全 `ddl` 空值保护并新增 `test_inheritance_checks_pk_positions_independently_of_fk_order`。 |
| **7** | `induction/review.py` | **`T2` 冗余剪枝晚于 `T1/T3` 唯一性判定**：未先移除 `T2` 证明的冗余竞争者，使 `T2` 无法辅助 `T1`/`T3` 解歧。 | 先运行 `T2` 剔除冗余候选，再对剩余候选运行 `T1`（仍硬要求 `≥2` 剩余候选防反例缺失）与 `T3a/b/c`，并坚守“单靠 `T2` 不晋升”红线。新增 3 竞争者回归用例验证通过。 |

### B. 3 项过度防御导致的召回/精确率丢失（全部已修复）
| # | 文件 | 过度防御表现与实测伤害 | Pass 2 精准校准与实测收益 |
|---|---|---|---|
| **8** | `candidates/joins.py` | **通用 `id=id` 一刀切误杀非主键外键**：取消 v1.2 的 `left_is_pk` 区分后，把非 PK 非密集的 `tags.id → torrents.id`（`fdabench/music_tracker` `join_sem 1.000→0.000, pk 0.500→0.000`）和 `253297541` 全部 4 条 `*.id → project_facts.id` 团灭。 | 引入精确三分法 + `_descriptor_contradiction()`：仅当双侧均密集整数、或共享描述列矛盾、或左列本身是 PK / `index` / 密集自增时才强制要求 `_namespace` 锚定；稀疏/非整数非主键外键放行至精确 `measure()`。`music_tracker` 恢复 **`1.000`**，`253297541` 恢复 **`0.379`（`pk=0.500`）**，且全部 99 湖假 `Index`/`EmailBlocked.Id` 仍 100% 拦截。 |
| **9** | `candidates/keys.py`<br>`candidates/joins.py` | **合成列正则 `r"column\d+"` 过宽**：把 `296511271` 真实非空表头 `Column1, Column2, Column3` 误判为合成列，造成 4 条真边与主键丢失（`join_sem 0.600→0.444`）。 | 保留空表头溯源判定，并将正则兜底收窄为 `r"column\d{3,}"`（仅匹配 `column_001` 等三位零填充占位符）。`296511271` 恢复 4 边与 PK，`kramabench/legal` 合成列拦截 100% 保持。 |
| **10** | `candidates/joins.py` | **词形/后缀/非 PK `name` 过度收紧**：① 逐词单数化致 `sales_person_id → salepersonid ≠ salespersonid` 误杀 `160743148`（`-0.111`）；② 删掉后缀匹配误杀 `280113507` `cstaffid/pstaffid → staffid`；③ 无条件把 `name=name` 列入 `_conflict` 误杀 `168584084` `ipl_matches.name → team_key.name`。 | 增加 `_compound()` 复合词原形比对、恢复受非实体/时间过滤保护的 `x.endswith(y)` 后缀通道，且 `_conflict` 仅在左列也是主键（PK-to-PK）时拦截 `name=name`。除恢复上述三湖外，还顺带将 Burr **`unit_030`** 从 `0.4444 → 0.7778`（`rel 0→1.000`）彻底打通！ |

---

## 三、全量零 LLM 基准验收结果（v1.2 → v1.3 Pass 1 → v1.3 Pass 2）

### 1. Burr-58 L0 全量对比（58/58 有效，零退化，速度反超 v1.2）
| 版本 | 有效率 | 总建图耗时 | Overall Macro-F1 | `cls` | `rel` | `attr` | Micro-F1 | Real-4 | Micro-54 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **v1.2 冻结基线** | 58/58 | 121.34s | 0.7458 | 0.7842 | 0.6691 | 0.7840 | 0.5379 | 0.4743 | 0.7659 |
| **v1.3-Core Pass 1** | 58/58 | 114.96s | 0.7596 (`+0.0138`) | 0.7842 | 0.7041 | 0.7905 | 0.5395 | 0.4768 | 0.7805 |
| **v1.3-Core Pass 2** | **58/58** | **117.69s (-3.0%)** | **0.7654 (`+0.0196`)** | **0.7842** | **0.7214 (`+0.0523`)** | **0.7905 (`+0.0065`)** | **0.5399** | **0.4769 (`+0.0026`)** | **0.7867 (`+0.0208`)** |

- **58 个数据库 0 退化**，全部 5 个变动单元均为正向增益：`unit_030` `0.4444 → 0.7778`（`rel 0→1.0`）、`unit_032` `0.2702 → 0.6455`（`rel 0→1.0`）、`unit_033` `0.3611 → 0.7778`（`rel 0→1.0, attr 0.75→1.0`）、`unit_000 (ISWC)` `0.5482 → 0.5579`、`unit_002 (NPD)` `0.5949 → 0.5955`；负控 `unit_057 (marriage)` 与 `unit_004/005` 布尔族均保持零误报。

### 2. OB-99 L0 全量对比（99/99 有效，0 错误，耗时仅 +3.9%）
| 版本 | 有效率 | 总建图耗时 | **Objective** | S | M | O | `parse` | `join_sem_f1` | `join_f1` | `pk` | `metrics` | `relations` | `hierarchy` | `col_map` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **v1.2 冻结基线** | 99/99 | 666.5s | 0.273 | 0.353 | 0.386 | 0.080 | 0.452 | 0.477 | 0.501 | 0.419 | 0.174 | 0.217 | 0.023 | 0.837 |
| **v1.3-Core Pass 1** | 99/99 | 684.9s | 0.273 | 0.351 | 0.385 | 0.082 | 0.473 | 0.453 (`-0.024`) | 0.479 | 0.405 | 0.185 | 0.221 | 0.027 | 0.844 |
| **v1.3-Core Pass 2** | **99/99** | **692.6s (+3.9%)** | **0.276 (`+0.003`)** | **0.362 (`+0.009`)** | **0.385** | **0.082 (`+0.002`)** | **0.473 (`+0.021`)** | **0.494 (`+0.017`)** | **0.520 (`+0.019`)** | **0.422 (`+0.003`)** | **0.184 (`+0.010`)** | **0.221 (`+0.004`)** | **0.027 (`+0.004`)** | **0.844 (`+0.007`)** |

#### 分基准明细（v1.2 → Pass 1 → Pass 2）
| 子基准（湖数） | Objective | `parse` | `join_semantic_f1` | `join_f1` | `pk` | `metrics` |
|---|---|---|---|---|---|---|
| **bi-bench (83)** | `0.3406 → 0.3504 →` **`0.3511 (+0.0105)`** | `0.7386 →` **`0.7823 (+0.0437)`** | `0.5340 → 0.5681 →` **`0.5774 (+0.0434)`** | `0.5842 → 0.6227 →` **`0.6332 (+0.0491)`** | `0.5000 →` **`0.5083 (+0.0083)`** | `0.1724 →` **`0.2042 (+0.0318)`** |
| **fdabench (10)** | `0.3880 → 0.3794 →` **`0.3891 (+0.0011)`** | — | `0.8191 → 0.7123 →` **`0.8262 (+0.0071)`** | `0.8191 → 0.7123 →` **`0.8262 (+0.0071)`** | `0.6650 → 0.6150 →` **`0.6650`** | `0.2500 → 0.2500` |
| **kramabench (6)** | `0.0908 → 0.0890 → 0.0890 (-0.0018)` | `0.1645 → 0.1645` | `0.0767 →` **`0.0780 (+0.0013)`** | `0.1000 →` **`0.1013 (+0.0013)`** | `0.0915 → 0.0915` | `0.1008 → 0.0988` |

#### 99 湖核心机制全量遥测（Pass 2）
- **EOF 有界无损恢复**：4/4 大事实表（5,710,834 行）全部通过双向 `check_multiset` 回读验证，`323781751` Objective `+0.262`、`310643525` `+0.130`、`151159190` `+0.098`。
- **逻辑端点布局发布**：共发布并验证 **22 个** 逻辑布局视图（5 湖 `TRANSPOSE_TABLE` + 17 个 `PERIOD` 展开视图）。
- **B2 `ReviewTrace` 确定性复核**：99 湖全量扫描 **1,761** 个连接槽 → 158 个符合资格 → 136 个执行测试 → 33 个产生新区分证据 → **21 个有效改判且 21/21 全部精确发布**（`T3a: 4`, `T3b: 1`, `T3c: 16`, `T2: 12` 通过并协助剪枝）。

---

## 四、透明披露与留待观察项（非阻塞）

1. **远端并发实验代码提示（`WG_NEURAL=1`）**：审计期间发现远端仓库在 `2026-12-20 18:34–18:35` 存在一组由环境变量 `WG_NEURAL=1` 隔离的并发改动（位于 `induction/client.py`、`candidates/joins.py`、`induction/review.py`）。本次修复完整保留该开关且默认关闭（纯 L0 及 `leakage.py` 均在未开启 `WG_NEURAL` 下通过 0 违规验证）；若准备将远端代码同步回本地 `d:\semantic_layer`，建议先确认是否一并保留该实验分支。
2. **偏保守的低触发项（不影响质量，可在 Extended 期视需要放宽）**：
   - `T1`（描述列对称复核）在 OB-99 原湖 94 次尝试中自然通过 `0` 次（核心原因是 `280113507` 等案例中竞争对手聚合表缺少描述列，未形成反例）；
   - `_independent_lookups()` 要求组内全部候选同时有严格 `1:1` 无空描述列复现，真实星型模型触发率偏低；
   - `bi-bench/254957695` 单湖在 Pass 2 中 `pk (0.875→0.917)`、`join_sem (0.824→0.848)`、`relations (0.750→0.778)` 全部上升，仅 `orders` 抽象继承阈值变化导致该湖 `hierarchy` 下降（但 `bi-bench` 整体 `hierarchy` 仍净增 `+0.0121`）。
3. **大表验证内存与长连接观察**：`323781751`（520 万行）的 EOF 全行 `check_multiset` 单进程峰值 RSS 约 `2,251 MiB`，全量 `--workers 4` 并发跑 OB-99 L0 时顺利完成（99/99 有效、0 OOM），仅在约第 3 分钟并发峰值窗口期间 SSH 出现过短暂断连（远端进程未受影响）；后续跑 27B Auto 时建议使用 `nohup` 后台运行。

---

## 五、下一步建议
v1.3-Core 代码层已经过两轮逐行审计、1,233 项单测、0 违规防泄露验证与全量 Burr-58 / OB-99 L0 实测闭环，建议直接推进：
1. **启动 Tier-3 冻结 27B Auto 全量评测**（`OB-99 Auto` + `Burr-58 Auto` + `DABstep Open-200 D0/D1/D4`，绝不触碰 `heldout_195_frozen.jsonl`），对比 v1.2 基线生成完整的 Proposal 验收与消融表；
2. 确认是否将远端 `/data/workspace/yanmy/witnessgraph_v1`（含或不含 `WG_NEURAL` 开关块）同步回本地 `d:\semantic_layer`。
