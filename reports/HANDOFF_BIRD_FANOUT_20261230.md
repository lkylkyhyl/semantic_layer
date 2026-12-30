# 交接文档 1：BIRD-fanout（102 题）进一步优化提准

- **交接日期**：2026-12-30
- **基准定位**：`bird_fanout`（官方复核 `bird-fanout-20251106` 共 **102 题 / 11 个 BIRD SQLite 数据库**，专门检验多表连接下的扇出膨胀陷阱 `inflated`、已修释放 `fixed_in_release` 与合法非膨胀连接 `intended`）
- **起点代码**：远端 `/data/workspace/yanmy/wg_v15_algo`，分支 `feat/v16-post-rc2`，标签 **`v1.6-mcp` (`588f35e`)**（上一 SQL 里程碑标签 `v1.6-post-fanout` @ `f6265ea`）
- **建议新开分支**：`git checkout -b feat/opt-bird-fanout v1.6-mcp`
- **优化目标**：在保持 WitnessGraph `L0 + Qwen3.8-27B Auto` 通用大方法不变、不改动 `no_graph` 对照臂、零基准硬编码的前提下，把 `wg_27b_auto` 稳定拉到 **≥ 69–72 / 102（67.6%–70.6%，稳定领先同轮 `no_graph` +3 至 +6 题）**，同时把 `trapped_count`（掉进扇出膨胀陷阱的题数）压到 **≤ 2/66**。

---

## 一、当前全量基线成绩单（含历次配对对照）

| 轮次 / 模式 | 同轮 `no_graph` | **`wg_27b_auto`** | 相对对照 | `fixed_in_release` (34) | `inflated` 扇出陷阱 (32) | `intended` 合法连接 (36) | 掉坑数 (`trap/66`) | 答题总词元 | 单题均时 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 历史 `v1.4` (`v2`) | 66/102 (64.71%) | 67/102 (65.69%) | +1 题 | 24/34 (70.6%) | 20/32 (62.5%) | 23/36 (63.9%) | 6/66 (9.1%) | 未计量 | 8.47s |
| **`v1.6` 静态卡片基线（默认保留）** | **65/102 (63.73%)** | **65/102 (63.73%)** | **0 题** (9W/84T/9L) | 24/34 (70.6%) | **20/32 (62.5%)** *(对照 18/32)* | **21/36 (58.3%)** *(对照 23/36)* | **6/66** *(对照 4/66)* | 1.25M | 11.94s |
| `v1.6` 卡片 Iter 1（已撤回） | 66/102 (64.71%) | 65/102 (63.73%) | -1 题 (7W/87T/8L) | — | — | — | 4/66 | 0.94M (-24.9%) | 33.04s *(1题2300s超时)* |
| `v1.6` 卡片 Iter 2（已撤回） | 67/102 (65.69%) | 63/102 (61.76%) | -4 题 (5W/88T/9L) | 23/34 (67.6%) | 19/32 (59.4%) | 21/36 (58.3%) | 6/66 | 0.99M (-21.4%) | 11.84s |
| **`v1.6` MCP 模式 (`--mcp`)** | **66/102 (64.71%)** | **66/102 (64.71%)** | **0 题** (6W/90T/6L) | 23/34 (67.6%) | 18/32 (56.2%) *(对照 20/32)* | **25/36 (69.4%)** *(对照 23/36)* | 6/66 *(对照 4/66)* | 1.72M (+37.0%) | 14.27s |

> **关键子库分布（`v1.6` 静态 vs MCP vs 对照）**：
> - `thrombosis_prediction`（32 题，占近 1/3）：静态 WG **26/32** 领先对照 `22/32`（`+4` 题），但 MCP 跌回 `22/32`；注意 `physical_join_replay.json` 显示该库图谱只发布了 **1 条连接根 (`n305`)**！
> - `formula_1`（8 题）：对照 `7/8`，静态 WG 仅 `4/8`，MCP `5/8`（净拖后腿 `-2` 至 `-3` 题）。
> - `card_games`（8 题）：静态 `4/8` → 对照 `5/8` → MCP **`6/8`**。
> - `european_football_2`（6 题）：静态 `1/6` → 对照 `3/6` → MCP `3/6`。
> - **跨 3 轮反复输给无图对照的顽固题号**：`197`、`310`、`957`（静态、Iter2、MCP 三轮必输！）；`511`、`1028`、`1530`（静态与 Iter2 必输）；`1160`、`1218`（Iter2 与 MCP 必输）。

---

## 二、深度根因取证（为什么现在被锁死在 65–66/102？）

远端诊断证据目录：`/data/workspace/yanmy/wg_v15_algo/wg_experiments/results/v16_post_rc2/fanout_opt/` 与 `v16_mcp_eval/`（核心文件：`DECISION.md`、`join_visibility_bird_fanout.json`、`plan_bird_fanout.json`、`bird_fanout/audit.json`、`stdio_replay.json`）。

1. **核心矛盾：静态卡片“过度尖叫 M:N 告警”，救了 `inflated` (+2) 却误杀了 `intended` (-2)！**
   - 在 `v1.6` 默认静态卡片里，**96 / 102 题** 的提示词里都被塞进了 M:N 扇出警告（平均每题 4,488 字符、8.6 条连接提示）！
   - 后果一目了然：`inflated` 子类确实从 `18/32` 涨到 `20/32`（`+2`），但合法连接 `intended` 子类被吓到过度去重/改写结构，从 `23/36` 掉到 `21/36`（`-2`），净增益正好互相抵消归零！
   - 反过来，MCP 模式不刷屏告警后，`intended` 立刻暴涨到 **`25/36 (+2)`**，但因为模型只在 **28/102** 题上调用了 `wg_inspect_joins`、**0/102** 题调用 `wg_check_query_plan`，`inflated` 又掉回 `18/32 (-2)`！
   - **这就证明了高天花板是真实存在的**：如果能做到 **`inflated` 保住 20–22/32 + `intended` 拿到 25/36 + `fixed_in_release` 保住 24–25/34**，纯靠消除“误杀与漏检”就能站上 **69–72 / 102**！
2. **25.6% 的查询实际连接不在 WitnessGraph 图谱中**：
   - `join_visibility_bird_fanout.json` 显示：提交 SQL 中共有 `86` 组显式等值连接，图谱覆盖了 `64–65` 组（75%），仍有 **`22` 组 (`unlisted_pair`)** 未被发布（如 `thrombosis_prediction` 仅 1 条连接根、部分跨表角色键或非主键等值连接未覆盖）。
3. **掉坑题 `trapped_count` 仍为 `6/66`（高于无图对照的 `4/66`）**：
   - 原因：静态卡片的提示词虽然字多，但**没有在 SQL 执行前后给出精确的“行倍增检测”或“精确的聚合侧 vs 过滤侧区分”**；在 `bird_diagnose` 中，静态 WG 的 8 道失分题里有 **6 道 (`75%`)** 正好落在 `has_to_many / fanout_sensitive` 任务里！
4. **已踩坑记录（请勿重蹈覆辙！）**：
   - **Iter 1 的相关 `EXISTS` 引导坑**：Iter 1 卡片把 `M:N` 压到 `2/102`、把词元省了 `24.9%`、且把 `trapped_count` 压低到了 **`4/66`**，但诱导模型写了 19 条 `EXISTS` 相关子查询，其中 1 条在无索引内表上触发全表扫描耗时 **2,300.19s** 直接爆掉评分器 60s 上限。**教训：引导消扇出时一律优先 `IN (SELECT DISTINCT ...)` 或 CTE 预聚合，严禁诱导相关 `EXISTS`！**
   - **Iter 2 过度压缩丢信息**：把卡片从 4,488 字符压到 788 字符后虽省词元 `21.4%`，但 `BIRD` 从 `65` 掉到 `63`（同时因为和 `BEAVER` 绑在同一个 `79/194` 合并门槛上被整体撤回）。
   - **MCP 的空查与忽略检查器**：BIRD MCP 中 `77` 次 `wg_resolve_semantics` 调用有 **45 次空返回**（`160/208` 词未命中），`wg_check_query_plan` **0 次调用**。

---

## 三、下一轮精准提准方案（按 ROI 优先级排序）

> **写法与纪律红线**：代码写得干净、直接、干脆，**不要堆砌防御性样板和冗余 try/except**；坚守通用算法，**严禁针对 BIRD 11 个库名/题号写特判**；严禁改动 `no_graph` 对照臂逻辑。

### 方向 1（最高 ROI）：区分“真正需要消扇出的聚合”与“合法 `intended` 连接”，实现精准零误杀扇出指导
- **涉及代码**：`wg_experiments/runners/eval_27b_fanout.py`（`_extract_grain_fanout_card` / `_format_semantic_card`）及 `witnessgraph/runtime/joins.py`
- **通用机制**：
  1. 彻底替换掉导致 `96/102` 题刷屏 M:N 警告的旧启发式；保留 Iter 1/2 中**真实 SQLite 匹配键重数（exact matched multiplicity）**检测（确认哪些边是真正的 `1:N` / `M:N` 还是 `1:1` / `N:1`）。
  2. **按语义角色精准分层提示，禁止一刀切警告**：
     - 只有当**被聚合的度量列（`SUM`/`AVG`/`COUNT` 目标）位于 `1` 侧（父表），且连接向 `N` 侧（子表）展开**时，才标注为“父表度量扇出风险”，并给出固定安全模板（**CTE 预聚合或 `IN (SELECT DISTINCT key ...)`，明文禁止相关 `EXISTS`**）；
     - 若只是 `N` 侧事实表向 `1` 侧维表做 lookup（`N:1`），明确标注 **`SAFE N:1 lookup (no row inflation)`**，防止模型对 `intended` 题胡乱加 `DISTINCT` 或拆子查询！
  3. 对静态卡片里缺失但真实存在的多表外键/包含依赖（22 组 `unlisted_pair`），先查 `witnessgraph/candidates/joins.py` 与 `eval_27b_fanout.py` 的建图采样/DDL 读取（`BIRD` 11 库大多自带 SQLite `FOREIGN KEY`！确认是否全部无损进入图谱且未被错误过滤）。

### 方向 2（高 ROI）：执行期轻量语义护栏（把“没人主动调的 `wg_check_query_plan`”变成自动执行的零成本反馈！）
- **核心洞察**：MCP 实测中 27B **0 次**主动调用 `wg_check_query_plan`，但每次它执行 `run_sql` 时我们已经有现成的 SQL AST 和图谱！
- **通用机制**（不改变轮数预算，不碰 `no_graph`）：
  - 在 `wg_27b_auto` 臂的 `run_sql` 返回结果末尾，**用 `witnessgraph/mcp/semantics.py` 现成的纯本地计划检查器（< 1 ms，0 额外 LLM 轮次）** 对刚执行的 SQL 附带 1–2 行**仅在检测到真实隐患时才出现的精准诊断**：
    - 例如：`[WG Check] Warning: SUM(parent.col) aggregated after 1:N join to child (actual row multiplicity 3.4x on key k); pre-aggregate child or separate filter via IN (SELECT DISTINCT ...).`
    - 如果该 SQL 是安全 `N:1` 连接或单表查询：**静默零输出**，绝不干扰 `intended` 题！
  - 这等于把 WitnessGraph 的形式化验证能力从“静态赛前说教”升级为“闭环即时校验”，既不浪费轮次，又专门狙击那 `6/66` 掉坑题和 `197/310/957` 类顽固失误！

### 方向 3（中 ROI）：升级 MCP 模式下的 BIRD 表现（如需顺带拉升 `--mcp`）
- 首轮把极简表+主键+已验证边摘要（< 400 字符）直接附进系统上下文，避免 27B 盲猜 ID；把 `wg_resolve_semantics` 改为支持模糊匹配 + 自动回落目录搜索（消除 45/77 次空返回）。

---

## 四、环境、复现命令与验收门禁

```bash
# 远端主仓库：/data/workspace/yanmy/wg_v15_algo (ssh aizoo@10.102.37.115)
PY=/data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/python
export WG_NEURAL=0 WG_DECISION=0 WG_TRANSIENT_RETRY=1
export WG_M2=1 WG_M2_PROFILE=/data/workspace/yanmy/wg_v15_algo/m2_profile_v3.json
export WG_M2_POLICY=m2 WG_M2_BUDGET_RATIO=0.5 WG_M2_SEED=42 WG_M2_MIXED=0

# 1. 全量单测（提交前必须 100% 绿灯，确保 OB/Burr/DAB 零回退）
"$PY" -m pytest -q

# 2. BIRD-fanout 严格配对全量评测（静态图谱 vs no_graph，~8 分钟）
"$PY" -B -u -m wg_experiments.runners.eval_27b_fanout \
  --bench bird_fanout --arms no_graph wg_27b_auto \
  --workers 6 --base-url http://127.0.0.1:18188/v1 \
  --out-dir wg_experiments/results/v16_opt_bird/run1

# 3. BIRD-fanout MCP 模式评测（可选）
"$PY" -B -u -m wg_experiments.runners.eval_27b_fanout \
  --bench bird_fanout --arms no_graph wg_27b_auto --mcp \
  --workers 6 --base-url http://127.0.0.1:18188/v1 \
  --out-dir wg_experiments/results/v16_opt_bird/run1_mcp
```

- **验收门槛**：
  1. `pytest -q` 100% 通过（不破坏 `v1.6-rc2` 任何核心单测与 `WG_V16_MODULES=none` 兼容）；
  2. `bird_fanout` 严格配对评测中，`wg_27b_auto` 达 **≥ 68–70 / 102** 且严格跑赢同轮 `no_graph`（至少 `+3` 题），`trapped_count <= 3/66`，无 60s 慢查询超时；
  3. 同步回测 `beaver_dw_real` 确认没有对 BEAVER 产生负迁移。
- **只读参照档案（严禁修改）**：
  - 静态基线：`wg_experiments/results/v16_post_rc2/fanout_baseline/bird_fanout/`
  - 两轮试验决策与补丁：`wg_experiments/results/v16_post_rc2/fanout_opt/DECISION.md`
  - MCP 评测与连接可见性审计：`wg_experiments/results/v16_mcp_eval/{bird_fanout,join_visibility_bird_fanout.json,plan_bird_fanout.json}`
  - 本地总报告：[witnessgraph_v16_post_rc2_and_mcp_report_20261230.md](witnessgraph_v16_post_rc2_and_mcp_report_20261230.md)
- **环境提醒**：端口 `18188` 目前仅 `61006` 存活（12 月底可能停服，跑前先 `curl -s http://127.0.0.1:18188/health`）；严禁触碰共享端口 `18045` 和 `8003` 及冻结仓库/历史结果目录。
