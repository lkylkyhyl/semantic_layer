你是 WitnessGraph v1.3-Core 的代码实现工程师（运行在 `gpt-6.3-astra` `max` 模式下，拥有工作区读写权限）。
请严格按照已经双方两轮协商冻结的实施方案完成 **WitnessGraph v1.3-Core（WP1–WP5）** 的代码实现与零大模型验证（Tier-1 定向验证 + 全量 `pytest` + 泄露检查），然后停下来交由主审工程师进行逐行代码审查。

## 一、必读依据（请先精读这两份共识文档，勿浪费轮次翻看无关历史日志）
1. 主规格（最终共识版）：`.codex_prompts/v13_failure_ref/v13_consensus_plan.md`
2. 细化补丁与正负控明细：`.codex_prompts/v13_failure_ref/v13_astramax_r2_out.md`

Python 解释器：`/data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/python`
Pytest 命令：`cd /data/workspace/yanmy/witnessgraph_v1 && /data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/pytest -q`

---

## 二、五条工程与学术红线（必须严格遵守）

1. **零硬编码 / 零过拟合 / 零数据泄露**：
   - `witnessgraph/` 中绝不可出现任何湖编号、场景名、具体文件名/列名特判，绝不可读取或引用 `gold-ontology`、`groundtruth.ttl`、`heldout_195_frozen.jsonl`。
   - 保持 `wg_experiments/validation/leakage.py` 100% 通过。
2. **严禁过度防御导致功能“名存实亡”（核心审查项）**：
   - 每一项新增机制（EOF 有界发布、`TRANSPOSE_TABLE`、`PERIOD` 虚拟端点、A1 补提名与防火墙、`legal` 成员对矩阵、`NULLABLE_LOOKUP`、B1 枢纽-卫星、B2 T1–T3、Burr `PK_INHERITANCE` & 布尔列族、受控 `COUNT`）**必须在真实正例上实际触发生效**，同时在负控上精确拦截！
   - 严禁堆砌互锁的过严门槛导致 B1/B2/布局再次出现“零触发”。
   - 严禁放宽 `STRICT_FK` 统计定义，严禁开启 `ignore_errors`，严禁伪造主键或静默删除无等价替代的布尔属性。
3. **性能与内存红线（核心审查项）**：
   - 保持 `JOIN_CANDIDATES = 8`、`MAX_UCC_WIDTH = 3`；原生 `measure` 总量相对 v1.2 不超过 `1.30×`，建图总耗时 `<= 1.25×`，峰值内存 `<= 1.25×`。
   - **特别警告（520 万行 `Sales.csv`）**：C1 EOF 双向 multiset 等价验证**必须在 DuckDB SQL 内完成**（如流式 `EXCEPT ALL LIMIT 1` 或 DuckDB 内逐列/全行分组哈希+精确行数比对，且在 `before_load` 释放前捕获轻量指纹或可重放视图），**绝不允许把 520 万行物化成 Python 列表/字典/元组**导致 OOM 或超时！
   - 全列精确密度计算必须复用已有 `ColumnarIndex.frequencies()`，不要对大表做重复全表扫描。
4. **严格遵守 Core 边界（不越界做 Extended）**：
   - **要做（WP1–WP5，聚焦 12 主文件 + 2 运行时注册文件）**：
     - **WP1（发布零断裂）**：`recovery/delimited.py`、`compiler/ob.py`、`compiler/semantic.py`、`compiler/ob_checks.py`（`certified_eof_prefix` + `tags["bounded"]=True` + `PARTIAL_EOF` 元数据 + 双向 multiset 校验 + `ExpectedViews` 账本 + 8 种细粒度原因码，修复 `planned = list(coverage)`）。
     - **WP2（A1 补提名 + 防火墙 + 有界文件族兼容矩阵）**：`candidates/joins.py`、`candidates/keys.py`、`compiler/ob.py`/`semantic.py`（`_words()` 保守词形还原并保留原签名优先；基于 `Header.raw/path` + `^column\d+$` 屏蔽合成列；时间/自然维角色包含提名；通用键独立命名空间门控；`_DomainProbes` 异质高置信实体词干门控 [保留 `Patient ID→PtID` 正控] + 基于 `frequencies()` 的全列精确密度碰撞；`consider()` 多因聚合去重；`pair_count <= 256` 有界文件族成员对兼容矩阵 `J[i,j]` 消除零支持跨类展开）。
     - **WP3（有界逻辑端点 + `NULLABLE_LOOKUP` + A3 shadow）**：`recovery/layouts.py`、`build.py`、`candidates/contracts.py`、`runtime/gates.py`、`runtime/typecheck.py`、`compiler/semantic.py`、`candidates/joins.py`、`candidates/keys.py`（`UNPIVOT_PERIOD_GROUP` 虚拟周期频率表与逻辑端点接入；`TRANSPOSE_TABLE` 含表头 `2<=r<=16, 4<=c<=512` 布局提名 + 外部锚点 + 普通宽表负控 + 独立 `TRANSPOSE` 算子 + OB 固定列 `UNION ALL` 确定性转置 SQL；`NULLABLE_LOOKUP` 独立键路径与受控引用；宽度 4 反例细化与 `DOMAIN_ASSOCIATION` M:N 仅做 shadow 验证与遥测记录，不进入生产引用槽）。
     - **WP4（B1 枢纽-卫星共存 + B2 `ReviewTrace` & T1–T3 确定性消歧）**：`candidates/topology.py`、`induction/review.py`、`induction/engine.py`、`induction/enrichment.py`（成员作用域敏感 `HubEligible` 解决 `554151827` 折叠后 NU 枢纽-卫星死锁且禁卫星完全团；有独立功能证明且无等价冗余路径的非互斥维度查找；`ReviewTrace` 在 `reviews()` 任何 `continue`/预算截断前全量记录 6 阶段；确定性 T1 [5–19 小域 100% + >=20 常规域 >=90%]、T2 [独立外键上下文/冗余消除]、T3 [T3a 日历推导、T3b 限定词+独立构造、T3c 小域来源命名空间 `Source + sep + local_id`] 优先于 LLM 执行并进入联合求解，严禁二次投票加证）。
     - **WP5（Burr 继承/布尔族 + OB 受控计数）**：`candidates/topology.py`、`compiler/semantic.py`、`compiler/burr.py`（声明式 PK-to-PK FK 取消无条件 `LOCAL` 偏置，满足真子集+子表特有属性+>=2子角色+无关联表冲突 [严格守住 `unit_057 marriage` 负控] 时优先 `PK_INHERITANCE` 并退役对应 FK bridge 与冗余技术共享 PK 属性；>=3 列同前缀布尔列族模板发现；Burr 静态常量 IRI 5 项能力自测，未通过前绝不伪造主键且保留原布尔属性不静默删除；OB 保留原 4 数值度量并额外开放最多 2 个字段绑定的明确粒度 `COUNT` 度量）。
     - 更新 `config.py` 冻结 v1.3 常量与版本号。
   - **明确不做（留给 Extended，本轮不要改动）**：不要重构 `blueprints.py`、`policies.py`、`compiler/dab.py` `QuantitySpec`、`runtime/catalog.py`、OB 三类条件映射重构、大规模 Krama 天文时间区间索引。
5. **本轮不启动任何 27B LLM 全量评测**：不要调用 vLLM/27B 端口，本轮只做代码实现 + 单元测试 + 泄露检查 + 零大模型 Tier-1 定向真湖实测（确保省时省额度）。

---

## 三、完成前必须跑通的四项自检（缺一不可）

1. **全量单元测试**：新增 `tests/test_v13_core.py`（覆盖 WP1–WP5 全部正例、负控、边界条件与不变量），运行完整 `pytest -q`，保证**原有 1,104+ 与全部新增测试 100% PASSED（0 failed, 0 errors）**。
2. **泄露检查门控**：运行 `wg_experiments/validation/leakage.py`（按其现有 CLI 参数），确认 **0 violations**。
3. **Tier-1 定向零大模型（L0）真实数据验证**（仅在临时目录 `/data/workspace/yanmy/witnessgraph_v1/.tmp/v13_tier1_check/` 运行，用只读方式加载本地湖数据，**绝不读取 gold 文件参与任何决策**，仅在验证脚本外检查结构产物）：
   - **EOF 4 湖**（`bi-bench/151159190`, `310643525`, `323781751`, `253297541`）：验证 4 张大事实表全部无损发布并通过官方 OB `validate()` 与双向 multiset 等价检查，共恢复 16 条原生已选关系（含 `310643525` 客户边保持 `PARTIAL_REF`），且 `ExpectedViews` 零静默丢失；记录 520 万行 `323781751` 的单湖耗时与内存。
   - **转置 5 湖**（`108574001`, `132725207`, `144879316`, `148631860`, `323781751`）：验证 `Manufacturer.csv` 全部识别并生成合法转置关系且通过 OB 读取器验证。
   - **宽表周期**（`101248502`）：验证 `wn_bothhouses_c` 虚拟年份端点与 `Years.Year` 76/76 精确匹配并生成规范关系。
   - **A1 召回与防火墙**（`108449512` 年份 4 边、`159612708` Statuses 复数、`121963756` 阻止 `postcode/customer_id → transaction_id` 假边、`111676720` 阻止 `weekday_number → ptid` 且**保留 `Patient ID → PtID`**）。
   - **Krama `legal` 文件族**：验证零匹配跨类成员展开消除、原 3 条合法匹配保留、总发布边数大幅下降。
   - **B1 枢纽-卫星**（`554151827`）：验证 `Product` 中心与卫星关系恢复且零卫星完全团。
   - **B2 `ReviewTrace` + T1–T3**（`113826403`, `170685166`, `244046227`, `151159190`）：验证实际触发数、新证据数、改判数及 `151159190` 绝不误选含扇出的 `dimgeography_store`。
   - **Burr L0**（`unit_032`, `unit_033`, `unit_057`, `unit_004`, `unit_005`）：验证 `032/033` 产出 `subClassOf`、`057 marriage` 不误判为 `Person` 子类、`005` 检出布尔族、`004/005` 无伪造主键且未静默删属性。
4. **交付审查报告**：在仓库根目录写出简洁的 `V1_3_CORE_IMPL_REPORT.md`（同时作为最终回复输出），包含：
   - 修改文件清单与每文件核心改动摘要；
   - 全量 `pytest`、泄露门控及 Tier-1 全部定向实测的真实数值与耗时；
   - 任何你发现的边界风险、潜在性能点或留待主审重点审查的代码段。

请在高效完成全部实现与自检后立即结束，不要拖延轮次。
