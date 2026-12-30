# DABstep 跨阵营基线评测报告（v2 Clean-Delivery 正式版）

- **实验协议**：[v2_protocol.json](file:///d:/semantic_layer/runs/v2_clean_delivery_20261202_r3/v2_protocol.json)（`dabstep_v2_clean_delivery_20261202_r3`）
- **统计审计产物**：[v2_audit_summary.json](file:///d:/semantic_layer/runs/v2_clean_delivery_20261202_r3/v2_audit_summary.json)
- **评测集**：[stratified_100.jsonl](file:///d:/semantic_layer/data/dabstep/tasks/stratified_100.jsonl)（`n=100`：Easy `18` / Hard `82`，覆盖 9 个任务族；与 `dev_noans.jsonl` 经精确与归一化去重确认 0 重叠）
- **基座模型与冻结配置**：`qwen3.8-27b-fp8`（`enable_thinking=False`，远端路由端点标记 `external27b-61005-v2_unverified_remote_endpoint`），`max_turns=10`，`adapter_mode=catalog_only`，`harness_version=v2_clean_delivery_20261202_r3`，`scorer_version=v3_typed_audited_20261202_r3`
- **兼容性校验**：`python -u -m dabstep_eval.analyze_results --runs-dir d:\semantic_layer\runs\v2_clean_delivery_20261202_r3`（严格默认模式，不加 `--allow-mixed`）**0 报错、0 警告、600/600 题全量齐备**，且 6 组均共享同一份代码指纹（`local_code_sha256=7acaa8fa8434...`）、数据指纹（`data_manifest_sha256=d979e71e641d...`）与隔离只读沙箱。

---

## 1. 核心结论速览

1. **v2 工程修复彻底消除了 v1 的 Harness 格式惩罚与适配器不对称**：
   - 修复强制收尾协议（去除与系统提示冲突的 `FINAL_ANSWER:` 前缀要求，并将 `max_tokens` 由 `512` 恢复至 `2048`）后，**全部 6 组的 Official 得分均较 v1 上升 +2 至 +7 pp**；`Official` 与 `Audited-Ext` 之间的人为格式落差在 5 组 ReAct（500 次运行）中从 v1 的 **34 题压缩至仅 2 题**（均为 `task 62` 的自然语言解释包裹）。
   - 修复适配器对称性（统一 2-step `catalog_only`、`resolve_semantics` 分页、单字母/数字分词、RIGOR 递归 OWL 解码、AutoSchemaKG 短 ID 与段落索引）后，`rigor_py` 与 `autoschemakg_py` 的 `resolve_semantics` 调用率分别提升 **24×**（`0.02 → 0.48` 次/题，46% 题目）与 **41×**（`0.01 → 0.41` 次/题，40% 题目）；`autoschemakg_py` 的 Official 得分从 v1 的 `19%` 跃升至 **`26%`（+7 pp）**，并在 `task 1485` 上首次正确输出全部 `388` 条含通配符的 fee IDs。
2. **预注册主检验（`m=3`，Holm-Bonferroni 校正）**：
   - **`evo_py` vs `direct_py`**：**`35%` vs `22%`（+13 pp，配对胜负 `+17/-4`）**，在两个共同主指标（`Official` 与 `Audited-Ext`）上均**通过多重校正达到统计显著**（双边精确 McNemar `p = 0.0072`，**Holm `p = 0.0216`**，Bonett-Price 95% 边际置信区间 **`[+3.87, +21.62] pp`**）；在 Hard 子集（`n=82`）上领先 **`+14.63 pp`**（`20/82` vs `8/82`，`p = 0.0118`）。
   - **`autoschemakg_py` vs `direct_py`**：**`26%` vs `22%`（+4 pp）**，方向为正（Hard `14/82` vs `8/82` Official / `13/82` vs `8/82` Audited-Ext），但在 `n=100` 下未达统计显著（`Official` Holm `p = 0.9090`，`Audited-Ext` Holm `p = 0.8479`）。
   - **`rigor_py` vs `direct_py`**：**`22%` vs `22%`（Official，0 pp）** / **`24%` vs `22%`（Audited-Ext，+2 pp）**，未达统计显著（`Official` Holm `p = 1.0000`，`Audited-Ext` Holm `p = 0.8479`；不显著不代表等价）。
3. **跨阵营因果边界声明**：
   - 本评测比较的是**各阵营在其原生建层信息条件下的端到端语义层系统**（`EvoOntology` 使用 10 道无答案 dev 题 + 7 份全文件探查；`RIGOR` 使用 Schema + 2 份文档；`AutoSchemaKG` 仅使用 2 份文档；`DS-STAR` 使用 7 份文件的独立 Analyzer 摘要与多智能体工作流），**不是**固定信息条件下的单一变量因果实验。
4. **面向下一步方法设计的四大根因发现**（见第 5 节）：
   - 全 6 组并集上限（Union Oracle）为 **`50/100`（Official） / `49/100`（Audited-Ext）**，仍有 **`51/100` 题全军覆没**（全部集中在 Hard，尤其是 `hard::total_fees` `0/11`、`hard::counterfactual_aci` `0/6`、`hard::fee_delta` 仅 `3/12`）。
   - 失败主要由四大机制主导：**① 文本级语义约束无法被 27B 模型可靠编译为完整代码谓词**（典型实锤：即便 `evo_py` 凭 `c_null_means_all` 在 `hard::average_fee` 独赢 7 题，却仍在全部 5 道 credit 题上遗漏布尔列 `is_credit=None` 通配符，与其余 4 组输出完全相同的错误数字）；**② 10 轮探索预算被多表/多规则反复试错耗尽**（`evo_py` 62 道 Hard 错题中 **82.3%（51/62）** 触发 `hit_turn_limit`，`total_fees` 更是 `11/11` 未算出费用就超时并回退输出 `Not Applicable`）；**③ 被动语义层浏览→解析转化率差距**（`RIGOR`/`AutoSchemaKG` 仅在 40%–46% 题目触发 `resolve_semantics`，而 `EvoOntology` 达 93%–94%）；**④ 上游 DABstep `hard::counterfactual_aci` 存在指南与金标准格式冲突**（6/6 题 `gold` 为单字母 `D`/`E`，但 `guidelines` 要求输出 `{card_scheme}:{fee}`）。

---

## 2. 六组总览与 v1 → v2 对比

| Arm | 指纹（前 8 位） | Official | Audited-Raw | Ext-Vendored | Audited-Ext | Easy (18) Off / AudE | Hard (82) Off / AudE | v1→v2 Off | v1→v2 AudE | Avg Turns | Avg Prompt / Comp Tok | Avg Time | Err / FinTr |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`evo_py`** | `1ec166fe` | **35%** (35) | **34%** (34) | **35%** (35) | **35%** (35) | **15/18** / **15/18** | **20/82** / **20/82** | `28→35` (**+7**) | `37→35` (-2) | 9.34 | 85.1k / 1.04k | 73.3s | 0 / 0 |
| **`evo_sql`** | `206dc62c` | **27%** (27) | 25% (25) | 27% (27) | **26%** (26) | 14/18 / 14/18 | 13/82 / 12/82 | `23→27` (**+4**) | `26→26` (0) | 9.32 | 82.3k / 0.78k | 60.2s | 0 / 0 |
| **`autoschemakg_py`** | `a74a9514` | **26%** (26) | 25% (25) | 27% (27) | **26%** (26) | 12/18 / 13/18 | 14/82 / 13/82 | `19→26` (**+7**) | `25→26` (+1) | 8.69 | 78.5k / 1.28k | 83.5s | 0 / 0 |
| **`rigor_py`** | `4dbe40b7` | 22% (22) | 23% (23) | 23% (23) | 24% (24) | 11/18 / 12/18 | 11/82 / 12/82 | `20→22` (**+2**) | `26→24` (-2) | 8.48 | 86.8k / 1.18k | 79.3s | 0 / 0 |
| **`direct_py`** | `fe5aff75` | 22% (22) | 22% (22) | 22% (22) | 22% (22) | 14/18 / 14/18 | 8/82 / 8/82 | `17→22` (**+5**) | `25→22` (-3) | 8.92 | 79.3k / 1.15k | 82.3s | 0 / 1 |
| **`ds_star`** | `fa36ac7d` | 19% (19) | 15% (15) | 19% (19) | 15% (15) | 13/18 / 9/18 | 6/82 / 6/82 | `17→19` (**+2**) | `14→15` (+1) | 3.55 | 98.3k / 4.08k | 136.2s | 5* / 0 |

> **说明**：
> - `ds_star` 的 5 次 `llm_error`（`1502, 1696, 1756, 1757, 2565`）经逐条核验均**非网络故障**，而是第 4 轮验证失败/空输出后 `Finalyzer` 返回空内容触发严格协议校验（`ValueError: Assistant message contains neither non-empty content nor tool_calls`）；其余 5 组 ReAct（500 题）均为 **0 `worker_error`、0 `llm_error`**。
> - `Official` 与 `Audited-Ext` 的全部差异（600 次运行仅 9 处）均已逐题审计：
>   - `direct_py` 与 `evo_py`：**0 处差异**（`22 == 22`，`35 == 35`）。
>   - `ds_star`（4 处）：`task 2, 32, 7, 40` 均为官方 `abs_tol=0.01` 宽松容差误判（如金标 `91.852` 而预测 `91.850`、金标 `89.999711` 而预测 `90.000000`）。
>   - `autoschemakg_py`（2 处）与 `evo_sql`（1 处）：`task 2481` 金标 `-98.675083` 而预测 `+98.675083`，官方评分器正负号盲视误判为对；另 `autoschemakg_py` 在 `task 62` 因自然语言包裹 `Not Applicable` 被官方判错、审计抽取判对（两处一正一负抵消，`26 == 26`）。
>   - `rigor_py`（2 处）：`task 62` 自然语言包裹 `Not Applicable`；`task 2316` 金标 `0.06` 而预测 `0.058536`（精确舍入至 2 位小数为 `0.06`，审计判对、官方判错）。

---

## 3. 配对统计检验（精确 McNemar + Holm-Bonferroni + Bonett-Price 95% CI）

### 3.1 预注册主比较族（`m=3`，全量 `n=100`）

| 比较（A vs B） | 指标 | A vs B 得分 | 配对胜负 (+A/-B) | 净差 (pp) | Bonett-Price 95% CI (pp) | 精确 McNemar p | Holm-Bonferroni p |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`evo_py` vs `direct_py`** | **Official** | **35 vs 22** | **+17 / -4** | **+13.0** | **[+3.87, +21.62]** | **0.0072** | **0.0216** |
| **`evo_py` vs `direct_py`** | **Audited-Ext** | **35 vs 22** | **+17 / -4** | **+13.0** | **[+3.87, +21.62]** | **0.0072** | **0.0216** |
| `autoschemakg_py` vs `direct_py` | Official | 26 vs 22 | +10 / -6 | +4.0 | [-4.20, +12.04] | 0.4545 | 0.9090 |
| `autoschemakg_py` vs `direct_py` | Audited-Ext | 26 vs 22 | +9 / -5 | +4.0 | [-3.73, +11.57] | 0.4239 | 0.8479 |
| `rigor_py` vs `direct_py` | Official | 22 vs 22 | +5 / -5 | +0.0 | [-6.66, +6.66] | 1.0000 | 1.0000 |
| `rigor_py` vs `direct_py` | Audited-Ext | 24 vs 22 | +6 / -4 | +2.0 | [-4.68, +8.61] | 0.7539 | 0.8479 |

### 3.2 次要探索性比较族（`m=5`，全量 `n=100`）

| 比较（A vs B） | 指标 | A vs B 得分 | 配对胜负 (+A/-B) | 净差 (pp) | Bonett-Price 95% CI (pp) | 精确 McNemar p | Holm-Bonferroni p |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`evo_py` vs `rigor_py`** | Official | 35 vs 22 | +17 / -4 | +13.0 | [+3.87, +21.62] | 0.0072 | **0.0360** |
| `evo_py` vs `rigor_py` | Audited-Ext | 35 vs 24 | +16 / -5 | +11.0 | [+1.81, +19.76] | 0.0266 | 0.1330 |
| `evo_py` vs `autoschemakg_py` | Official | 35 vs 26 | +15 / -6 | +9.0 | [-0.23, +17.88] | 0.0784 | 0.3134 |
| `evo_py` vs `autoschemakg_py` | Audited-Ext | 35 vs 26 | +14 / -5 | +9.0 | [+0.19, +17.46] | 0.0636 | 0.2543 |
| `evo_py` vs `evo_sql` | Official | 35 vs 27 | +14 / -6 | +8.0 | [-1.04, +16.73] | 0.1153 | 0.3460 |
| `evo_py` vs `evo_sql` | Audited-Ext | 35 vs 26 | +14 / -5 | +9.0 | [+0.19, +17.46] | 0.0636 | 0.2543 |
| `rigor_py` vs `autoschemakg_py` | Official | 22 vs 26 | +4 / -8 | -4.0 | [-11.07, +3.23] | 0.3877 | 0.7754 |
| `rigor_py` vs `autoschemakg_py` | Audited-Ext | 24 vs 26 | +5 / -7 | -2.0 | [-9.14, +5.22] | 0.7744 | 0.7744 |
| `ds_star` vs `direct_py` | Official | 19 vs 22 | +3 / -6 | -3.0 | [-9.29, +3.41] | 0.5078 | 0.7754 |
| `ds_star` vs `direct_py` | Audited-Ext | 15 vs 22 | +3 / -10 | -7.0 | [-14.18, +0.46] | 0.0923 | 0.2543 |

### 3.3 Hard 子集（`n=82`）探索性配对对比（`Audited-Ext`）

- `evo_py` vs `direct_py`：**`20/82` (24.4%) vs `8/82` (9.8%)**，`+16/-4`，净差 **`+14.63 pp`**（95% CI `[+3.78, +24.79]`，原始 `p = 0.0118`）。
- `autoschemakg_py` vs `direct_py`：`13/82` vs `8/82`（`+9/-4`，`+6.10 pp`，`p = 0.2668`；Official 为 `14/82` vs `8/82`，`+7.32 pp`）。
- `rigor_py` vs `direct_py`：`12/82` vs `8/82`（`+6/-2`，`+4.88 pp`，`p = 0.2891`）。
- `evo_py` vs `evo_sql`：`20/82` vs `12/82`（`+12/-4`，`+9.76 pp`，`p = 0.0768`），主要差距全部来自 `hard::average_fee`（`7/15` vs `0/15`）。

---

## 4. 九大任务族细分、并集上限与工具行为分析

### 4.1 九大任务族得分（`Audited-Ext` / 括号内为 `Official`）

| 任务族 (N) | `direct_py` | `ds_star` | `rigor_py` | `autoschemakg_py` | `evo_sql` | `evo_py` | 6 组并集 (AudE/Off) | 全败数 (AudE) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `easy::fraud_analytics` (4) | 3 (3) | 3 (3) | 3 (3) | 3 (3) | **4 (4)** | **4 (4)** | 4 / 4 | 0 |
| `easy::general_analytics` (12) | **10 (10)** | 5 (9) | 8 (8) | 9 (9) | 9 (9) | **10 (10)** | 11 / 11 | 1 |
| `easy::not_applicable` (2) | 1 (1) | 1 (1) | 1 (0) | 1 (0) | 1 (1) | 1 (1) | 1 / 1 | 1 |
| `hard::average_fee` (15) | 0 (0) | 0 (0) | 1 (1) | 1 (1) | 0 (0) | **7 (7)** | 9 / 9 | 6 |
| `hard::counterfactual_aci` (6) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | **0 / 0** | **6** |
| `hard::fee_delta` (12) | 1 (1) | **2 (2)** | **2 (1)** | 0 (1) | 1 (2) | **2 (2)** | 3 / 4 | 9 |
| `hard::fee_ids` (16) | 3 (3) | 0 (0) | 2 (2) | 4 (4) | **5 (5)** | 4 (4) | 10 / 10 | 6 |
| `hard::general_analytics` (22) | 4 (4) | 4 (4) | 7 (7) | **8 (8)** | 6 (6) | 7 (7) | 11 / 11 | 11 |
| `hard::total_fees` (11) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | **0 / 0** | **11** |
| **EASY 合计 (18)** | 14 (14) | 9 (13) | 12 (11) | 13 (12) | 14 (14) | **15 (15)** | 16 / 16 | 2 |
| **HARD 合计 (82)** | 8 (8) | 6 (6) | 12 (11) | 13 (14) | 12 (13) | **20 (20)** | 33 / 34 | 49 |
| **ALL 合计 (100)** | 22 (22) | 15 (19) | 24 (22) | 26 (26) | 26 (27) | **35 (35)** | **49 / 50** | **51** |

- **各组独赢题数（`Audited-Ext`）**：`evo_py` **10 题**（含 `hard::average_fee` **7 题**、`hard::fee_ids` 2 题、`hard::general_analytics` 1 题）、`autoschemakg_py` 3 题、`rigor_py` 2 题、`evo_sql` 2 题、`direct_py` 2 题、`ds_star` 1 题。

### 4.2 工具调用与强制收尾行为

| Arm | `browse_semantics` 均值（覆盖题数） | `resolve_semantics` 均值（覆盖题数） | `read_file` 均值 | `run_sql` 均值 | `run_python` 均值 | 触发强制收尾（收尾答对 Off/AudE） |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `direct_py` | — | — | 2.48 (94) | 6.16 (77) | 3.05 (78) | 58 (7 / 7) |
| `rigor_py` | 1.33 (99) | 0.48 (46) | 2.00 (91) | 4.92 (73) | 2.71 (72) | 51 (2 / 3) |
| `autoschemakg_py` | 1.17 (98) | 0.41 (40) | 2.29 (93) | 4.84 (77) | 2.95 (74) | 54 (8 / 8) |
| `evo_sql` | 1.66 (93) | **0.99 (94)** | 1.02 (70) | 8.12 (99) | — | 64 (7 / 6) |
| `evo_py` | 1.35 (99) | **0.95 (93)** | 1.91 (86) | 7.21 (92) | 1.18 (36) | 68 (**14 / 14**) |

---

## 5. 从 v2 数据中发现的四大核心问题（直接指导下一阶段方法设计）

### 问题一：声明式/文本级语义约束无法被 27B 模型忠实编译为完整代码谓词（语义编译断层）
- **实锤证据（`hard::average_fee`，`N=15`）**：
  - 在 `task 1312`（`gold=0.349255`）等 **7 道独赢题**上，`evo_py` 通过 `resolve_semantics` 调出了 `EvoOntology` 的 `c_null_means_all` 与 `c_list_membership` 约束，正确将 `account_type=[]` / `merchant_category_code=[]` 视为通配符，精确命中 6 位小数；而 `direct_py` / `rigor_py` / `autoschemakg_py` 未纳入空列表通配符，全部错算为同一个错误值 `0.326667`。
  - **然而**，在全部 5 道涉及 `is_credit` 的全败题（`1275, 1280, 1294, 1295, 1300`）上，**包括 `evo_py` 在内的 5 组 ReAct 竟然输出了完全一模一样的错误数字**（例如 `task 1275` 金标 `0.120609`，各组全部输出 `0.122408`）。
  - 代码复现直接锁定根因：`fees.json` 中 `card_scheme='SwiftCharge'` 且 `is_credit is True` 共 `125` 条，均值恰为 **`0.122408`**；而将通配符 `is_credit is None` 纳入后（`is_credit in (True, None)`）共 `156` 条，均值精确等于金标 **`0.120609`**！
  - **启发**：即使语义层用自然语言写明了“null/empty means wildcard”，27B 模型在写代码时依然会选择性遗忘布尔列或范围列的通配语义。**被动文本语义层只能改善“知识召回”，无法保证“规则执行正确性”。**

### 问题二：多表复合计算题的 10 轮预算被探索与胶水代码耗尽（82.3% Hard 失败源于 `hit_turn_limit`）
- **实锤证据（`hard::total_fees` `0/11`、`hard::fee_delta` `2/12`、`hard::counterfactual_aci` `0/6`）**：
  - `evo_py` 的 62 道 Hard 错题中，**51 题（82.3%）是 `hit_turn_limit`**；在 `hard::total_fees` 上更是 **`11/11` 全部超时且 `11/11` 回退输出 `Not Applicable`**（`direct_py` 与 `autoschemakg_py` 同样为 `11/11` 超时、`10/11` 输出 `Not Applicable`）。
  - 典型轨迹（`task 1712`，金标 `12.91`）：`evo_py` 第 1–2 轮查询语义层，第 3–10 轮连续发起了 **14 条探索性 SQL**（查 `fees` 样例、`card_scheme` 枚举、`merchant_data`、`acquirer_countries`、`ANY(merchant_category_code)` 语法试错），**直到第 10 轮耗尽都还没开始真正按交易匹配费率并求和**，强制收尾时因无计算结果而被提示词引导输出 `Not Applicable`。
  - **启发**：DABstep Hard 的真正瓶颈不仅是“知不知道费率公式”，而是每道题都要把 4 张表（`payments.csv`、`merchant_data.json`、`acquirer_countries.csv`、`fees.json`）+ 9 个异构匹配维度（`day_of_year→月`、月交易额/欺诈率分桶、`capture_delay` 数值转区间、`intracountry` 推导、列表/布尔/区间通配）从头手写一遍。**如果语义层只存“概念说明”而不提供“可验证、可组合的执行原语/语义视图/规则引擎”，模型在有限轮数内必然卡死在胶水代码上。**

### 问题三：三类现有语义层在“检索可操作性”与“知识覆盖”上的分化
- **v2 适配器修复后的真实分化**：
  - 在完全对称的 `catalog_only` 接口下，`evo_py` / `evo_sql` 的 `resolve_semantics` 覆盖率高达 **93% / 94%**，而 `rigor_py` / `autoschemakg_py` 仅为 **46% / 40%**。原因在于 `EvoOntology` 的 `browse` 目录返回面向分析任务的“术语 + 约束 + 物理映射”卡片，模型一眼能判断值得深入解析；而 OWL 类层级（`RIGOR`）与开放域文档三元组（`AutoSchemaKG`）在目录层缺乏直接面向查询/计算的信号，导致模型更倾向直接退回 `read_file`。
  - 但 `AutoSchemaKG` 在 v2 修复段落索引与短 ID 后进步最明显（Official `19% → 26%`），在 `hard::general_analytics`（`8/22`，6 组最高）与 `task 1485`（正确召回全部 `388` 条 fee IDs，反超 v2 的 `evo_py` `32` 条）上证明：**文档级语义检索（unstructured rule grounding）对非模板化分析题具有独立增益**。
  - 同时 `task 68`（`gold=monthly_fraud_level`）在 v2 全 6 组均失败（各组多输出两个字段如 `monthly_fraud_level, monthly_volume` 或 `monthly_fraud_level, is_credit`），说明概念级文档理解仍存在归因发散问题。

### 问题四：上游基准 `hard::counterfactual_aci` 存在指南与金标准格式冲突
- 经核验，全部 6 道 `hard::counterfactual_aci` 题（`2708, 2713, 2719, 2728, 2770, 2771`）的 `gold` 均为单个 ACI 字母（`D` 或 `E`），但 DABstep 官方 `guidelines` 字段全部写为：
  > `"Answer must be just the selected ACI to incentive and the associated cost rounded to 2 decimals in this format: {card_scheme}:{fee}."`
- 这意味着该任务族同时叠加了“10 轮算不完反事实费率表”与“严格遵循 guidelines 会输出 `F:0.35` / `GlobalCard:0.00` 而无法匹配单字母 `D`/`E`”的双重障碍。后续在构建方法与评测分析时应显式标注该基准瑕疵，避免被误归因于语义层缺陷。

---

## 6. 复现文件索引

- 协议冻结文件：[v2_protocol.json](file:///d:/semantic_layer/runs/v2_clean_delivery_20261202_r3/v2_protocol.json)
- 统计审计汇总：[v2_audit_summary.json](file:///d:/semantic_layer/runs/v2_clean_delivery_20261202_r3/v2_audit_summary.json)
- 6 组原始日志（均为 `100/100` 完整且带同指纹 `.meta.json` 与 `.summary.json`）：
  - [dabstep_evo_py_stratified_100_1ec166fe8365d099.jsonl](file:///d:/semantic_layer/runs/v2_clean_delivery_20261202_r3/dabstep_evo_py_stratified_100_1ec166fe8365d099.jsonl)
  - [dabstep_evo_sql_stratified_100_206dc62c4fbe9e22.jsonl](file:///d:/semantic_layer/runs/v2_clean_delivery_20261202_r3/dabstep_evo_sql_stratified_100_206dc62c4fbe9e22.jsonl)
  - [dabstep_autoschemakg_py_stratified_100_a74a95147c730f9b.jsonl](file:///d:/semantic_layer/runs/v2_clean_delivery_20261202_r3/dabstep_autoschemakg_py_stratified_100_a74a95147c730f9b.jsonl)
  - [dabstep_rigor_py_stratified_100_4dbe40b70e50255e.jsonl](file:///d:/semantic_layer/runs/v2_clean_delivery_20261202_r3/dabstep_rigor_py_stratified_100_4dbe40b70e50255e.jsonl)
  - [dabstep_direct_py_stratified_100_fe5aff75d489b17e.jsonl](file:///d:/semantic_layer/runs/v2_clean_delivery_20261202_r3/dabstep_direct_py_stratified_100_fe5aff75d489b17e.jsonl)
  - [dabstep_ds_star_stratified_100_fa36ac7d313808c2.jsonl](file:///d:/semantic_layer/runs/v2_clean_delivery_20261202_r3/dabstep_ds_star_stratified_100_fa36ac7d313808c2.jsonl)
