# 交接文档 2：BEAVER（92 题，97 表企业数仓）进一步优化提准

- **交接日期**：2026-12-30
- **基准定位**：`beaver_dw_real`（MIT 真实企业数据仓库 `dw.sqlite`，共 **97 张表、1,530 列、0 条声明外键（FK）**，92 道真实多表业务查询，主指标为多重集执行准确率 `Multiset-EX`）
- **起点代码**：远端 `/data/workspace/yanmy/wg_v15_algo`，分支 `feat/v16-post-rc2`，标签 **`v1.6-mcp` (`588f35e`)**（SQL 里程碑标签 `v1.6-post-fanout` @ `f6265ea`）
- **建议新开分支**：`git checkout -b feat/opt-beaver v1.6-mcp`
- **优化目标**：在保持 WitnessGraph `L0 + Qwen3.8-27B Auto` 通用大方法不变、不改动 `no_graph` 对照臂、零数仓表名/列名硬编码的前提下，突破当前 **14–15 / 92（15.2%–16.3%）** 瓶颈，冲击 **≥ 19–24 / 92（20%–26%+，相对同轮 `no_graph` 净胜 ≥ +5 至 +10 题）**。

---

## 一、当前全量基线成绩单（含历次配对对照）

| 轮次 / 模式 | 同轮 `no_graph` | **`wg_27b_auto`** | 相对同轮对照 | W / T / L | 达末轮强交数 (`forced/92`) | 答题总词元 | 单题均时 | 卡片均长 / 上限 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 历史 `v1.4` (`v1` / `v2`) | 12/92 (13.04%) | 13/92 (14.13%) / 11/92 (11.96%) | +1 / -1 题 | — | — | 未计量 | 49.8s / 53.7s | — |
| **`v1.6` 静态卡片基线（默认保留）** | **12/92 (13.04%)** | **14/92 (15.22%)** | **+2 题 (+2.17pp)** | 5 / 84 / 3 | 69 / 92 | 12.65M | 68.14s | **6,200 / 6,200** *(100%截断!)* |
| `v1.6` 卡片 Iter 1（已撤回） | 10/92 (10.87%) | 13/92 (14.13%) | +3 题 (+3.26pp) | 6 / 83 / 3 | 69 / 92 | 11.62M (-8.1%) | 61.42s | 1,527 / 2,928 |
| **`v1.6` 卡片 Iter 2（已撤回，BEAVER 历史最高）** | **13/92 (14.13%)** | **15/92 (16.30%)** | **+2 题 (+2.17pp)** | 6 / 82 / 4 | **59 / 92** *(直降 10 题!)* | **10.86M (-14.1%)** | **59.74s (-12.3%)** | **1,627 / 2,908** |
| **`v1.6` MCP 模式 (`--mcp`)** | **14/92 (15.22%)** | **12/92 (13.04%)** | -2 题 (-2.17pp) | 2 / 86 / 4 | 76 / 92 | 13.04M (+3.1%) | 67.20s | 按需调用 |

> **关键观察**：
> - 静态卡片在全部 3 轮（基线 / Iter 1 / Iter 2）上**连续 3 次稳定跑赢同轮无图对照（+2、+3、+2 题）**，其中 `dw_real_5`、`dw_real_54`、`dw_real_63`、`dw_real_113` 反复稳定净胜！
> - **Iter 2 本身在 BEAVER 上全面创纪录**（**15/92 = 16.30%**，总词元比基线省 **14.1%**、耗时降 **12.3%**、强交数从 **69 降到 59**），当初撤回仅仅是因为跟 BIRD 绑在同一个 `> 79/194` 合并门槛上被 BIRD 的 `-2` 拖累！Iter 2 的补丁完整保留在远端 `wg_experiments/results/v16_post_rc2/fanout_opt/iter2/`，可直接复用其有效设计！

---

## 二、深度根因取证（为什么 97 表数仓准确率还卡在 ~15–16%？）

远端诊断证据目录：`/data/workspace/yanmy/wg_v15_algo/wg_experiments/results/v16_post_rc2/fanout_opt/` 与 `v16_mcp_eval/`（核心文件：`DECISION.md`、`physical_join_replay.json`、`iter2/observation_replay.json`、`join_visibility_beaver_dw_real.json`、`beaver_dw_real_diagnose_iter2.log`）。

1. **第一大天花板：WitnessGraph 对真实业务连接的覆盖率只有 ~13–15%！**
   - `join_visibility_beaver_dw_real.json` 揭示了触目惊心的真相：在 92 题提交 SQL 的 **`116–119` 组** 显式表间等值连接中，WitnessGraph 发布的图谱里只有 **`15–17` 组（约 14%）** 有完整连接键，高达 **`95–108` 组 (`unlisted_pair`)** 根本不在图谱里！
   - MCP 模式实测的 `51` 次 `wg_inspect_joins` 查询中，**`46/51`（90.2%）** 至少有一段路径未获证实！
   - **为什么建图漏了这么多边？**
     - BEAVER 是 **97 张表、1,530 列、0 条声明外键** 的大型真实数仓，且大量业务连接键存在：
       - **非主键对非主键的公共角色键连接**（如两张业务表都通过 `mit_id` / `term_code` / `building_key` / `course_number` 关联，两侧都不唯一，属于多对多或共享维键）；
       - **部分覆盖 / 含 NULL / 历史脏数据导致包含率略低于严格 FK 阈值**（所以现有已发布的 216 条 BEAVER 连接根**全部 216/216 都是 `conditional=True` / `NEEDS_PARAMS`**）；
       - **L0 候选召回截断**：97 表 × 1,530 列规模下，`candidates/joins.py` 的列对候选上限（top-k / M2 预算）可能大量截断了高价值同名/角色键候选。
2. **第二大瓶颈：宽库找表极难，52–63% 的题目在首屏压根看不到目标表！**
   - `beaver_dw_real_diagnose_iter2.log` 显示：
     - `missing_table_task = 48–58 / 92`（超过一半的题，模型实际查询用到的表没出现在初始 schema/卡片里！）；
     - `hidden_used_tables = 70–94` 张表；
     - 高达 **59–71 / 92 题（64%–77%）** 耗光全部 8 轮工具调用被迫触发第 9 轮强制提交（`forced`）！大量轮次浪费在盲目 `sqlite_master` / `PRAGMA table_info` / `SELECT * LIMIT 5` 摸黑找表与探值上。
3. **第三大瓶颈：旧静态卡片 100% 截断 + 值域/码值映射缺失**：
   - 默认基线卡片在 **92/92 题** 上全部顶满 `6,200` 字符上限，末尾全部截断；且 BEAVER 的企业数仓查询充满缩写代码（如院系码、学期码、状态码、角色码、楼宇/科目代码），模型光靠列名很难猜中物理过滤值（如 `'Y'`/`'N'` vs `1`/`0`、`'2023FA'` vs `'Fall 2023'`），每试错一次枚举值就烧掉 1 轮。
4. **MCP 失败教训（勿重复）**：
   - BEAVER MCP 中 `108` 次 `wg_resolve_semantics` 调用有 **65 次空返回**（`283/385` 词未命中），`7` 次参数报错，反而把 `forced` 强交数推高到 **76/92**。核心原因同上：97 表数仓下模型不知道图谱里的确切 ID，盲猜词全部返回 `BLOCKED`。

---

## 三、下一轮精准提准方案（按 ROI 优先级排序）

> **写法与纪律红线**：代码干净直接，**不要堆砌过度防御性代码**；坚守通用算法（面向任意“无外键大型宽库 / 企业数仓”），**严禁硬编码 BEAVER 的任何表名、列名或值**；严禁改动 `no_graph` 对照臂。

### 方向 1（最高 ROI）：宽库零外键场景下的“连接图谱召回扩容”（把 14% 覆盖率拉到 50%+！）
- **涉及代码**：`witnessgraph/candidates/joins.py`、`witnessgraph/verify/`、`witnessgraph/runtime/joins.py`、`wg_experiments/runners/eval_27b_fanout.py`
- **通用算法思路**：
  1. **系统排查 BEAVER 建图漏边原因**（用离线脚本对比 `beaver_dw_real` 建图候选集 vs 实际高重合列对，但**严禁偷看金标 SQL 做硬编码**——完全从数据库自身的表/列分布出发！）：
     - 检查 `candidates/joins.py` 在 `n_tables >= 30` 的宽库上是否因全局候选数上限截断了大量高重合等值键；
     - 放开或新增一类显式分级的 **`SHARED_ROLE_KEY`（共享角色键 / 公共维键）** 结构关系（类似 Iter 2 已验证有效的 **78 条高覆盖角色重合观察**：要求非空唯一键数 ≥ 5 且至少一侧行覆盖率 ≥ 90%、值类型/前缀一致，同时显式保留 `observed_multiplicity` 标注，不冒充严格 PK-FK 约束！）。
  2. 在 `witnessgraph/runtime/joins.py` 中，允许无声明外键的大型数仓在主 FK 图不连通时，以明确标注 `[observed key overlap, verify nulls/duplicates]` 的二等边参与**1–2 跳可达连接路径检索**——直接把 `46/51` 的断路率打下来！

### 方向 2（高 ROI）：先保留 Iter 2 的 BEAVER 精简卡片优势，叠加“问题导向宽库导航 + 枚举/样本值锚定”
- **核心思路**：
  1. 直接吸收 Iter 2 在 BEAVER 上已经验证的收益（卡片从 `6,200` 截断降到 `1,627` 字符，`forced` 从 `69 → 59`，准确率 `14 → 15`，词元 `-14.1%`），并把卡片生成与 BIRD 解耦成通用自适应规则（按库表数 `n_tables` 和是否有声明 FK 自动适配，而非写死基准名）。
  2. **解决 `missing_table_task = 49/92`（缺表）痛点**：
     - 现在的卡片排序只靠粗糙词重叠（`_toks`），在缩写满天飞的企业数仓（如 `FCLT_BUILDING`、`SUBJECT_OFFERED`、`KRB_PERSON`）里极易漏掉关键表；
     - 用 WitnessGraph 已建好的**实体语义名 / 概念别名 / 字段描述 + 列值倒排索引（低基数枚举值、代表性文本值）** 做联合检索（完全基于建图产物，通用方法！），把问题中提到的业务术语（包括值字面量！）直接锚定到**具体表名 + 物理列名 + 典型码值格式**（例如标注 `col (sample values: '2023FA', '2024SP')`），帮模型在前 1–2 轮直接锁定正确表和过滤条件，省下 3–4 轮盲探！

### 方向 3（中 ROI）：把轻量语义索引 + 容错模糊查找带入 MCP / 工具层
- 在 97 表宽库上，把 `wg_catalog_overview` 和 `wg_resolve_semantics` 合并/升级为支持**按自然语言/缩写/表名/码值模糊检索并返回 Top-K 表子图（含表、关键列、码值样例、可达连接路径）** 的单步工具，彻底消灭 `65/108` 次空返回，让 27B 调 1 次工具就能拿到整张子图开写 SQL！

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

# 2. BEAVER 严格配对全量评测（静态图谱 vs no_graph，~30-35 分钟）
"$PY" -B -u -m wg_experiments.runners.eval_27b_fanout \
  --bench beaver_dw_real --arms no_graph wg_27b_auto \
  --workers 6 --base-url http://127.0.0.1:18188/v1 \
  --out-dir wg_experiments/results/v16_opt_beaver/run1

# 3. BEAVER MCP 模式评测（可选）
"$PY" -B -u -m wg_experiments.runners.eval_27b_fanout \
  --bench beaver_dw_real --arms no_graph wg_27b_auto --mcp \
  --workers 6 --base-url http://127.0.0.1:18188/v1 \
  --out-dir wg_experiments/results/v16_opt_beaver/run1_mcp
```

- **验收门槛**：
  1. `pytest -q` 100% 通过（且若改动了 `witnessgraph/` 建图核心，需在 `OB-dev18` + `Burr-dev20` 确认零回退！）；
  2. `beaver_dw_real` 严格配对评测中，`wg_27b_auto` 达 **≥ 18–20 / 92 (≥ 19.5%)** 且跑赢同轮 `no_graph` **≥ +4 题**，同时 `forced` 强交数继续下降、`unlisted_pair` 比例显著下降；
  3. 同步回测 `bird_fanout` 确认无负迁移。
- **只读参照档案（严禁修改）**：
  - 静态基线：`wg_experiments/results/v16_post_rc2/fanout_baseline/beaver_dw_real/`
  - Iter 2 最佳参考补丁与复放：`wg_experiments/results/v16_post_rc2/fanout_opt/iter2/`（`DECISION.md`、`observation_replay.json`）
  - MCP 评测与连接覆盖审计：`wg_experiments/results/v16_mcp_eval/{beaver_dw_real,join_visibility_beaver_dw_real.json,plan_beaver_dw_real.json}`
  - 本地总报告：[witnessgraph_v16_post_rc2_and_mcp_report_20261230.md](witnessgraph_v16_post_rc2_and_mcp_report_20261230.md)
- **环境提醒**：端口 `18188` 目前仅 `61006` 存活（跑前先健康检查）；严禁触碰共享端口 `18045` 和 `8003` 及冻结仓库/历史结果目录。
