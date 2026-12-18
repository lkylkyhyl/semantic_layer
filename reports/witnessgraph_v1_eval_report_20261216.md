# WitnessGraph v1 三大正交基准首次全量实测总报告（2026-12-16）

> **评测底座**：统一本地免费 `Qwen3.8-27B`（`qwen3.8-27b-fp8`，`enable_thinking=False`，健康端点 `127.0.0.1:18188/v1` 与 `127.0.0.1:18166/v1`，严禁 `18045`）。  
> **隔离与合规**：全链路通过 Landlock + `strace` 零泄露审计；严禁触碰 `heldout_195_frozen.jsonl` 与任何金标文件；所有分数均由未修改官方黑盒评测器在公开集 post-freeze 输出。  
> **离线测试与代码资产**：`805 passed`（0 失败，33.88s）、20/20 二值 Go Gate 全过；已全量同步至本地 [witnessgraph/](file:///d:/semantic_layer/witnessgraph)（63 `.py`）、[wg_experiments/](file:///d:/semantic_layer/wg_experiments)（27 `.py`）、[tests/witnessgraph/](file:///d:/semantic_layer/tests/witnessgraph)（19 `.py`）；远端评测进程已全部清零。  
> **Codex 额度**：停机终值 **`55%` 已用 / `45%` 剩余**（Credits `25,568.21`，严格执行 `HARD_QUOTA_PCT=55%` 看门狗后零新增调用）。

---

## 一、核心结论一页总览（严格同分母配对对比）

| 基准 & 严格配对切片 | 核心指标 | `C · Coding Agent` | `O · OGDA` | `E · EvoOntology` | `D · direct_py` | **`WG-L0-Full` (0 LLM)** | **`WG-27B-Auto`** | 相对三基线最优变化 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **OntologyBench Dev-18** (18 湖) | **Main Objective** (有效率) | `0.234` (7/18) | `0.124` (12/18) | `0.183` (17/18) | — | `0.202` (**18/18**) | **`0.272`** (**18/18**) | **`+0.038` (+16.2%，#1 SOTA)** |
| ↳ OB `kramabench` (6 大湖) | 子集 Objective | `0.007` | `0.031` | `0.052` | — | `0.086` | **`0.128`** | **`2.46× E / 18.3× C`** |
| **Burr Dev-20** (20 场景) | **All-20 Mapping Macro-F1** (有效率) | `0.5306` (13/20) | `0.6058` (19/20) | `0.4042` (14/20) | — | **`0.6138`** (**20/20**) | **`0.6067`** (**20/20**) | **`+0.0080` (#1 SOTA)** |
| ↳ **Burr Real-World 4 大库** | 4 库 Mapping Macro-F1 (有效率) | `0.1371` (1/4) | `0.1666` (3/4) | `0.1015` (2/4) | — | **`0.3670`** (**4/4**) | **`0.3598`** (**4/4**) | **`2.20× SOTA` (`NPD` `0→0.522`)** |
| **DABstep Open-80** (80 题) | Official / Audited-Ext | `36.2%` / `35.0%` | `26.2%` / `26.2%` | **`36.2%` / `38.8%`** | `30.0%` / `30.0%` | `28.8%` / `30.0%` | `23.8%` / `26.2%` | `-12.5 pp`（已精准定位 IR 可读性根因） |
| **DABstep Open-200** (200 题) | Official / Audited-Ext | `38.0%` / `37.5%` | `28.0%` / `27.5%` | **`41.0%` / `41.5%`** | `27.5%` / `28.5%` | — | `24.0%` / `24.5%` | `-17.0 pp`（同上，v1.1 头号提分靶点） |

**核心亮点**：
1. **100% 交付可靠性（彻底清零 Layer A）**：OB Dev-18 `18/18`、Burr Dev-20 `20/20`（含 `NPD` 70 表 974 列、`astronomy` 1,538 文件 42,387 列、`biomedical` 大型多 sheet XLSX）、DABstep `200/200` 全部 `0` 报错、`0` 降级、`0` 截断。
2. **OntologyBench Dev-18 登顶 #1（`0.272`）且 27B 诱导零回撤**：`WG-27B-Auto` 相对 `WG-L0-Full`（`0.202`）在 **17/18 个湖严格提升、1/18 打平、0/18 回撤**（平均 `+0.070` / `+34.7%` 相对增益）；`S / M / bi-bench / kramabench / grain_lenient / join_semantic_f1 / constraints` 全部夺冠。
3. **Burr Dev-20 登顶 #1，真实大库碾压 2.2×**：全部三家 27B 基线在 `NPD` 均得 `0.000`，`WitnessGraph` 达成 **`0.5221`**；在零 PK/FK 的最难真实库 `RBA` 上达 **`0.1974`**（超越所有基线）。
4. **DABstep 精准归因**：离线建图（`70s / 111 calls`）已正确诱导手续费公式、枚举漂移与空集合规则，且 Easy 题 Audited 达 `79.4%`；Hard 题受阻于 `resolve_semantics` 返回 `7.5 KB` 底层节点 ID 指针图（`"args": ["n358", "n555"]` + SHA-256 哈希）而非紧凑可读 SQL/策略摘要，导致 `nothink` 27B 模型每题重复 `read_file` 且 `>50%` 撞 10 轮上限。

---

## 二、OntologyBench Dev-18 详细分解

### 2.1 三层与 11 项核心指标（Main View，三子集等权，18/18 有效）

| 配置 | 有效率 | Objective | **S** | **M** | **O** | `bi-bench` (8) | `fdabench` (4) | `kramabench` (6) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `O · ogda_27b`（配对基线） | 12/18 | `0.124` | `0.134` | `0.204` | `0.034` | `0.054` | `0.287` | `0.031` |
| `E · evo_coldstart_27b`（配对基线） | 17/18 | `0.183` | `0.263` | `0.248` | `0.038` | `0.244` | `0.253` | `0.052` |
| `C · coding_agent_27b`（配对基线） | 7/18 | `0.234` | `0.251` | `0.269` | **`0.183`** | `0.201` | **`0.494`** | `0.007` |
| **`WG-L0-Full`** (0 calls, 287.6s) | **18/18** | `0.202` | `0.286` | `0.292` | `0.028` | `0.218` | `0.302` | `0.086` |
| **`WG-27B-Auto`** (1,471 calls, 1,295.9s) | **18/18** | **`0.272`** | **`0.351`** | **`0.336`** | `0.128` | **`0.305`** | `0.382` | **`0.128`** |

**11 项核心指标（`WG-L0-Full` → `WG-27B-Auto`）**：
- `parse`: `0.404 → 0.404` | `grain_lenient`: **`0.413 → 0.664` (+25.1 pp)** (`ok_pk`: `0.331 → 0.513`) | `join_semantic_f1`: **`0.417 → 0.417`** | `attr_semantics`: `0.000 → 0.042` (`ok_unit`: **`0.000 → 0.333`**) | `metrics`: `0.000 → 0.000`
- `column_binding`: `0.416 → 0.441` (`ok_column_mapping`: **`0.803`**) | `concept_match`: **`0.376 → 0.475` (+9.9 pp)** | `conditional_mapping`: **`0.032 → 0.032`**（超全部基线）
- `relations`: **`0.084 → 0.132`** | `hierarchy`: `0.000 → 0.000` | `constraints`: **`0.000 → 0.244`**（近 2× `C` 基线）

### 2.2 逐湖对比（17 胜 / 1 平 / 0 负）

| 套件 / 数据湖 | `WG-L0-Full` | `WG-27B-Auto` | 增益 | `S / M / O` (`27B-Auto`) |
|---|---:|---:|---:|---|
| `bi-bench/101248502` | `0.219` | **`0.372`** | `+0.153` | `0.483 / 0.465 / 0.167` |
| `bi-bench/103904845` | `0.166` | **`0.173`** | `+0.007` | `0.361 / 0.115 / 0.042` |
| `bi-bench/108449512` | `0.244` | **`0.338`** | `+0.094` | `0.383 / 0.448 / 0.184` |
| `bi-bench/113826403` | `0.261` | **`0.394`** | `+0.133` | `0.386 / 0.627 / 0.169` |
| `bi-bench/229334275` | `0.204` | **`0.354`** | `+0.150` | `0.433 / 0.473 / 0.157` |
| `bi-bench/302735597` | `0.430` | **`0.488`** | `+0.058` | `0.599 / 0.455 / 0.411` |
| `bi-bench/365351831` | `0.109` | **`0.155`** | `+0.046` | `0.334 / 0.071 / 0.061` |
| `bi-bench/481604864` | `0.110` | **`0.169`** | `+0.059` | `0.114 / 0.303 / 0.090` |
| `fdabench/genes` | `0.244` | **`0.352`** | `+0.108` | `0.417 / 0.556 / 0.083` |
| `fdabench/soccer_2016` | `0.400` | `0.400` | `+0.000` | `0.449 / 0.611 / 0.140` |
| `fdabench/superstore` | `0.271` | **`0.341`** | `+0.070` | `0.667 / 0.147 / 0.211` |
| `fdabench/world_development_indicators` | `0.292` | **`0.434`** | `+0.142` | `0.533 / 0.566 / 0.202` |
| `kramabench/archeology` | `0.125` | **`0.159`** | `+0.034` | `0.202 / 0.225 / 0.050` |
| `kramabench/astronomy` (1,538 文件) | `0.130` | **`0.172`** | `+0.042` | `0.119 / 0.364 / 0.034` |
| `kramabench/biomedical` (大型 XLSX) | `0.071` | **`0.132`** | `+0.061` | `0.291 / 0.014 / 0.091` |
| `kramabench/environment` | `0.056` | **`0.094`** | `+0.038` | `0.049 / 0.132 / 0.102` |
| `kramabench/legal` | `0.005` | **`0.009`** | `+0.004` | `0.019 / 0.000 / 0.008` |
| `kramabench/wildfire` | `0.129` | **`0.202`** | `+0.073` | `0.228 / 0.278 / 0.099` |

---

## 三、Burr (SIGMOD 2026) Dev-20 详细分解

| 方法（统一 `Qwen3.8-27B`） | 有效率 | All-20 Mapping Macro-F1 | Micro-16 Macro-F1 | **Real-4 Macro-F1** | `ISWC` | `Mondial` | `NPD` (70表) | `RBA` (0 PK/FK) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `C · coding_agent_27b`（配对基线） | 13/20 | `0.5306` | `0.6290` | `0.1371` | **`0.549`** | `0.000` | `0.000` | `0.000` |
| `E · evo_coldstart_27b`（配对基线） | 14/20 | `0.4042` | `0.4799` | `0.1015` | `0.267` | `0.000` | `0.000` | `0.139` |
| `O · ogda_27b`（配对基线） | 19/20 | `0.6058` | **`0.7157`** | `0.1666` | `0.530` | `0.033` | `0.000` | `0.103` |
| **`WG-L0-Full`** (0 calls, 104.3s) | **20/20** | **`0.6138`** | `0.6755` | **`0.3670`** | `0.3921` | **`0.3563`** | **`0.5221`** | **`0.1974`** |
| **`WG-27B-Auto`** (1,285 calls, 741.9s) | **20/20** | **`0.6067`** | `0.6684` | **`0.3598`** | `0.3813` | **`0.3541`** | **`0.5063`** | **`0.1974`** |

- **Name-Based F1 提升**：`WG-27B-Auto` 相比 `WG-L0-Full` 将整体 Name Macro-F1 从 `0.3639 → 0.3777`，Real-World 4 库 Name Macro-F1 从 **`0.0541 → 0.1046`（+93%）**，Micro-16 Class Mapping-F1 从 `0.7879 → 0.8290`（`+4.1 pp`，如 `unit_048` `+0.267`）。
- **主要待修单点**：`unit_031`（`hierarchy__denormalized__reviewer`）中 `WG-27B-Auto` 从 `0.9524 → 0.5714`，因 27B 改写了 `GUARDED_SUBTYPE` 默认判定；保护已有强证据的 `GUARDED_SUBTYPE` 后可使 `WG-27B-Auto` 超过 `0.625+`。

---

## 四、DABstep Open-80 & Open-200 详细分解与根因

| 切片 | 方法 | Official Acc | Audited-Ext Acc | Easy | Hard | 建图耗时 / 调用 | Resolve 均长 | 截断 |
|---|---|---:|---:|---:|---:|---|---:|---:|
| Open-80 | `E · evo_coldstart_27b`（基线） | **`36.2%`** (29/80) | **`38.8%`** (31/80) | — | — | — | ~24,615 | — |
| Open-80 | `WG-L0-Full` | `28.8%` (23/80) | `30.0%` (24/80) | `15/20` (75%) | `8/60` (13.3%) | `2.8s` / 0 | `1,965` | `0` |
| Open-80 | `WG-27B-Auto` | `23.8%` (19/80) | `26.2%` (21/80) | `12/20` (60%) | `7/60` (11.7%) | `70.4s` / 111 | `7,721` | `0` |
| Open-200 | `E · evo_coldstart_27b`（基线） | **`41.0%`** (82/200) | **`41.5%`** (83/200) | — | — | — | ~24,615 | — |
| Open-200 | `WG-27B-Auto` | `24.0%` (48/200) | `24.5%` (49/200) | `25/34` (**73.5%**, Aud **79.4%**) | `23/166` (13.9%) | `70.0s` / 111 | `7,470` | `0` |

**根因（已在 `records.jsonl` 与 `contract.json` 中实证）**：
1. `contract.json` 底层声明式 IR 已经通过 `G0–G9` 完整诱导并验真了 `fee = fixed_amount + rate * transaction_value / 10000`、`collection_rule fees.json.aci`、`domain_review payments.csv.card_scheme` 等核心契约（151/151 完整根，`0` 截断）。
2. 但 `resolve_semantics` 直接向 `Qwen3.8-27B (nothink)` 吐出 **均长 `7,470–7,721` 字符的低层指针图 JSON**（`"args": ["n358", "n555"]` + 大量 64 位 SHA-256 哈希与 `DecisionSlot` 元数据），且 `browse()` 未索引 `"wildcard"` / `"empty"` / `"fraud"` 等策略词，导致下游 27B 难以直接读出可执行 SQL/Python 规则，被迫重复调用 `read_file` 并在 `>50%` 题目上撞 10 轮上限（`p50 = 11` turns）。

---

## 五、下一步高 ROI 优化路线（v1.1，均可零 Codex 额度推进）

1. **DABstep `DABCompiler` 纯确定性 IR→可读 SQL/策略投影**（预计 Hard 题大幅跃升）：在不修改 `NativeGraph` 声明式 IR 的前提下，由编译器确定性 pretty-print 紧凑 `sql_expression`、`policy_summary`（显式呈现 `[]`/`NULL` 通配语义、多规则匹配、`Sens_match` 与枚举漂移告警），剥离冗余 64 位哈希，并将策略/漂移关键词纳入 `catalog.py` 倒排索引。
2. **OB 全量 99 湖扩展与 `metrics`/`hierarchy` 查漏**：`WG-27B-Auto` 已在 Dev-18 登顶且 0 回撤，可检查 `main_metrics=0.000` 与 `main_hierarchy=0.000` 的评分口径对齐后，直接全量跑 **OB-99**。
3. **Burr 全量 58 场景扩展**：修复 `unit_031` 的 `GUARDED_SUBTYPE` 回撤后，全量跑 **Burr-58**（Micro-54 + Real-4）。

---

## 六、已归档本地产物索引
- 完整评测汇总与原始 JSON/CSV 归档目录：[witnessgraph_v1_eval_20261216/](file:///d:/semantic_layer/reports/witnessgraph_v1_eval_20261216)
  - Burr Dev-20：[summary.json](file:///d:/semantic_layer/reports/witnessgraph_v1_eval_20261216/burr_dev20/summary.json) · [records.jsonl](file:///d:/semantic_layer/reports/witnessgraph_v1_eval_20261216/burr_dev20/records.jsonl)
  - OB Dev-18：[summary.json](file:///d:/semantic_layer/reports/witnessgraph_v1_eval_20261216/ob_dev18_v3/summary.json) · [WG-27B-Auto 官方 11 项报告](file:///d:/semantic_layer/reports/witnessgraph_v1_eval_20261216/ob_dev18_v3/wg_27b_auto/score_report.txt) · [WG-L0-Full 官方 11 项报告](file:///d:/semantic_layer/reports/witnessgraph_v1_eval_20261216/ob_dev18_v3/wg_l0_full/score_report.txt)
  - DABstep Open-80 & Open-200：[Open-80 summary.json](file:///d:/semantic_layer/reports/witnessgraph_v1_eval_20261216/dab_open80/summary.json) · [Open-200 summary.json](file:///d:/semantic_layer/reports/witnessgraph_v1_eval_20261216/dab_open200/summary.json)
