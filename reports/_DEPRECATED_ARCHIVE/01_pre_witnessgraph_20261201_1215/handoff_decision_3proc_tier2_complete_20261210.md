# Decision Model 三过程大样本评测（Tier 2）完整交接文档

> **交接日期**：2026-12-10  
> **接替前序文档**：[handoff_direction2_data_diagnosis_and_resource_pool_20261206.md](file:///d:/semantic_layer/reports/handoff_direction2_data_diagnosis_and_resource_pool_20261206.md)（2026-12-06，覆盖 DABstep 200 题 6 臂与 KramaBench 104 题盲审）  
> **核心定位**：完整沉淀 **2026-12-06 至 2026-12-10** 期间围绕导师核心问题——**“Data Agent 长程推理（检索、上下文剪枝、语义层/本体建图）中，到底哪些问题是 Decision Model 可解的、哪些是不可解的”**——所完成的全部 Codex 讨论脉络、Tier 2 大样本实测数据、耗时与费用总账、坦诚复盘结论，以及完整的本地/远端算力与代码资产池。

---

## 一、一页速览（当前状态）

1. **Tier 2 大样本评测已全量收官（7 / 7 阶段 `[ALL DONE]`）**：
   - 运行时段：2026-12-08 晚 ～ 2026-12-10 03:32 CST（`aizoo` 后台 `tmux` 全自动运行，零依赖本地笔记本开机，零占用服务器本机 4090）。
   - 覆盖范围：**4 个权威公开基准**（`DABstep Batch 2` 100 题、`DocFinQA` 350 题、`FinanceBench` 150 题 / 84 份 PDF、`FinMMDocR` 600 题 / 440 份文档 / 400 份建图）× **3 个长程过程**（检索 `Search`、上下文剪枝 `Prune`、离线语义建图 `Construct`）。
   - 运行质量与成本：
     - 主模型 **`Qwen3.8-27B`**（4 端口并行集群）+ 离线多模态读图缓存（`FinanceBench` 5,407 页 + `FinMMDocR` 20,123 页 = **25,530 张页图**，100.0% 校验通过）：**¥0.00**；
     - 决策模型 **`gemini-decision-1`**（Google 原生 `/v1beta/decisions` 接口，0 输出 token）：总发送 **7,293 次**，成功 **7,185 次（98.5%）**，累计 555.3 万输入 token，**实际总费用仅 \$0.5553（约 ¥3.72）**。
2. **核心实证底线（大白话直说，不粉饰）**：
   - **直接外挂零样本 `gemini-decision-1` 的提分幅度并不亮眼**：多数场景端到端净增仅 **+1% ~ +4%**（`FinanceBench` 为 0 增益），且其中 **70%–90%** 的收益来自**显式结构化状态 + 轻量规则（`R2/C3/G2`）**；共同样本 453 道基线错题中，纯靠 `gemini-decision-1` 在结构化状态上额外多救回的（B2 类）仅有 **3 题（0.7%）**，**90.5%（410 题）仍属 C 类未解**。
   - **真正跑出来的 3 个硬核发现**：
     1. **离线语义建图本身真有用**：同一批 `FinMMDocR` 题目，先离线建规则卡（`G2`）将配对准确率从纯检索基线 `R0` 的 **35.2%** 拉升至 **40.8%（+5.6 pp）**，同时在线 QA 单题还提速 3–5 秒；
     2. **无结构化状态直接喂日志给 DM 是死路**：纯日志 DM（`R1/C2/G1`）全面弱于结构化状态，建图臂 `G1` 甚至几乎不触发核验（均验卡 0.09 张 vs `G2` 2.74 张）；
     3. **同步 vs 异步按过程清晰分化**：强状态依赖过程（检索、建图）上异步抢跑（`R4/G4`）因版本漂移与作废重算全线落后同步（`R3/G3`），既掉分又更慢更费 token；延迟容忍过程（超长上下文剪枝 `C5`）天然适合异步，350 题大样本拿到最高准确率 **38.9%（净 +5）**、省 **13.8%** token 且比不剪枝更快。

---

## 二、此前与 Codex 的多轮讨论演进与研究方向沉淀

自 2026-12-06 起，与远端 `aizoo` 上的 Codex（主力 `gpt-6.2-sol`，高/最大推理强度，叠加多轮独立在线文献核验与 19 轮代码审校）完成了四大阶段收敛：

### 阶段 1：顶会立项调研与撞车排雷（2026-12-06）
- **相关文档**：
  - [dual_survey_synthesis_and_topic_decision_20261206.md](file:///d:/semantic_layer/reports/dual_survey_synthesis_and_topic_decision_20261206.md)（Antigravity × Codex 零互相锚定双路调研总汇）
  - [codex_62sol_max_topic_survey_20261206.md](file:///d:/semantic_layer/reports/codex_62sol_max_topic_survey_20261206.md)（Codex 59 轮文献核验）
  - [antigravity_topic_survey_heterogeneous_decision_agent_20261206.md](file:///d:/semantic_layer/reports/antigravity_topic_survey_heterogeneous_decision_agent_20261206.md)
  - [codex_debate_r1_20261206.md](file:///d:/semantic_layer/reports/codex_debate_r1_20261206.md) / [codex_debate_r2_20261206.md](file:///d:/semantic_layer/reports/codex_debate_r2_20261206.md)
- **核心共识**：
  1. **反对“缝合怪”**：绝对不能把“视觉 RAG + 本体查规则 + Python 计算 + 黑盒快慢路由”生拼成一篇论文；必须用统一第一性原理焊死——**“以答案对证据的依赖驱动可执行规则编译与风险受控决策执行”**（Provenance-Aware Operational Semantics Drives Risk-Controlled Fast Execution）。
  2. **完整撞车雷达（截至 2026-12）**：
     - 语义层/本体：`EvoOntology v2` (`2609.15779`)、`OGDA` (`2611.12114`)、`Agentic Data Contracts` (`2609.22259`)、`Ontology-to-Tools` (`2602.03439`)；
     - 多模态文档 Agent：`DataCross` (EMNLP 2026F)、`DoubleTake` (`2611.17853`)、`PILAR` (EMNLP 2026F)、`VisDoMRAG` (NAACL 2025)、`MMGraph-Agent` (`2611.10657`)；
     - 异步验证/推测控制/路由：`interwhen v4` (`2602.11202v4`)、`ETA` (`2611.23239`)、`AOSpec` (`2608.0881`)、`TomasuLLM` (`2609.38201`)、`PASTE` (`2603.18897`)、`RouteDRAG` (`2610.36444`)、`BABR` (`2612.02027`)、`RACER` (ICML 2026)、`ARM`/`ARM2`；
     - 外挂上下文压缩：`AdaCoM` (`2605.30785`)、`SmoothAgent` (`2607.00151`)、`APEC/CompactionBench`、`SpecCompact` (`2611.06876`)。
  3. **数学建模路线**：将控制建模为有限视野、风险与覆盖率双受限的成本敏感 POMDP，以 **必要依赖闭合度 `deps(plan)` + 运行时断言 + 口径冲突/区间传播 + 同状态分叉 VoI** 作为可验证决策信号，而不是黑盒打分。

### 阶段 2：导师方向校准、合写 vs 拆分与三层能力边界（2026-12-07）
- **相关文档**：
  - [codex_async_dm_alignment_20261207.md](file:///d:/semantic_layer/reports/codex_async_dm_alignment_20261207.md)（异步 DM 对齐与一页纸问题定义）
  - [codex_merge_vs_split_20261207.md](file:///d:/semantic_layer/reports/codex_merge_vs_split_20261207.md)（方向一 SQL 加速 vs 方向二异构建层合写/拆分评估）
  - [next_week_problem_definition_and_alignment_20261206.md](file:///d:/semantic_layer/reports/next_week_problem_definition_and_alignment_20261206.md)
- **核心共识**：
  1. **方向一（SQL 异步加速，已有 BIRD/Spider 635 题 1.49×–1.71×）与方向二（异构图文表语义层与决策控制）建议拆分推进**：避免把已有成型的 635 题系统稿拖死在尚未证实的跨模态自动建层上。
  2. **精准回应导师意图**：不急于造复杂新算法，先系统性摸底——**在检索、上下文剪枝、本体/规则卡构建三个长程过程上，实测哪些错题属于**：
     - **A 类**：只读原始轨迹日志，轻量 DM 即可救活；
     - **B1 类**：需要显式结构化状态，但确定性规则就能救活；
     - **B2 类**：显式结构化状态之上，必须靠 DM 模型做高歧义取舍才能额外救活；
     - **C 类**：当前观测/执行器/主模型能力下，外部控制型 DM 不可解。
  3. **必须设置五级严格对照阶梯**（`基线` / `纯日志 DM` / `Struct+规则` / `同步 Struct+DM` / `异步 Struct+DM`），防审稿人质疑“把结构状态的功劳误算给 DM”或“把死规则的功劳误算给模型”。

### 阶段 3：权威基准扩量、原生 `gemini-decision-1` 切换与 19 轮代码审校（2026-12-07 ～ 12-08）
- **相关文档**：
  - [codex_benchmarks_and_budget_20261207.md](file:///d:/semantic_layer/reports/codex_benchmarks_and_budget_20261207.md)（8 大权威基准梳理、三档矩阵与费用预算）
  - [decision_model_3process_implementation_plan_20261207.md](file:///d:/semantic_layer/reports/decision_model_3process_implementation_plan_20261207.md) & [codex_impl_plan_20261207.md](file:///d:/semantic_layer/reports/codex_impl_plan_20261207.md)
  - 19 轮 Codex 安全与统计代码审校：[codex_code_review_r1_20261207.md](file:///d:/semantic_layer/reports/codex_code_review_r1_20261207.md) ～ [codex_code_review_r19_decision1_20261208.md](file:///d:/semantic_layer/reports/codex_code_review_r19_decision1_20261208.md)
- **关键工程决策**：
  1. **弃用 `d3`，切换原生 `gemini-decision-1` Decisions API**：改走 `POST https://generativelanguage.googleapis.com/v1beta/decisions`，单次前向直接输出校准概率（`$0.10 / 1M` 输入 token，`$0.00` 输出 token），单次耗时 ~0.68s，彻底消除 CoT 生成延迟与输出计费；
  2. **离线多模态读图改用免费 `qwen3.8-27b-fp8` VLM**（`VISION_BACKEND=main_llm`）：经实测 `61005–61008` 的 `Qwen3.8-27B` 原生支持图文输入，精度不逊于 Flash-Lite 且 **\$0.00**，所有对照臂严格共享同一份 SHA-256 绑定的 `vision_cache.json`；
  3. **19 轮 Codex 审校清零 P0/P1/P2**：涵盖防 `heldout_195_frozen.jsonl` 触碰硬守卫、Stage 3A/3B 零 QA 泄露隔离、路径穿越/符号链接 TOCTOU 防护、固定分母端到端评分、预锁定全臂交集 A/B/C 归因、`run_manifest.json` 不可变指纹校验等，本地 `pytest` **59 / 59 全绿**。

### 阶段 4：Tier 2 实跑中的 6 次在线巡检拦坑与修复记录（2026-12-08 ～ 12-10）
为确保大样本数据干净无污染，运行期间通过 20 分钟自动巡检 + 远端 watchdog 及时拦截并修复了 6 个真实工程坑：
1. **代理稳定化**：`17895` 代理偶发 5s 超时 → 统一切至 `17890` 主 Clash 代理，`NO_PROXY=127.0.0.1,localhost,::1` 直连本地模型路由。
2. **`DocFinQA` PyArrow `int32_t` 溢出**：`datasets.load_dataset` 加载 3.4 GB `train.json` 触发 PyArrow 32 位字符串缓冲溢出 → 改为 `hf_hub_download` 直拉官方 `test.json` + 标准库 `json.loads`（10 秒完成）。
3. **`FinanceBench` 页数截断与子串误判**：`CVSHEALTH_2018_10K` 证据在 302/304 页超过默认 250 页上限 → 放宽 `--max-pdf-pages 400` 保住 150/150 全题；同时修复 `"geographies"` 误命中 `"graph"` 关键字被错标 `chart_required` 的 bug（改用整词正则 `\b...\b`）。
4. **`FinMMDocR` 爆盘风险与直连加速**：原全量拉取 43,437 文件会占 ~58 GB 且代理限速 → 改为两阶段零泄露按需拉取（先秒拉文本，严格随机独立选 400 建图文档 + 87 图表文档共 440 份 / 20,123 页，直连 `https://hf-mirror.com`，写完自动清理临时目录，总占用压至 **5.2 GB**）。
5. **4 端口 `Qwen3.8-27B` 负载均衡 + 读图优化**：新增用户提供的 `61005–61008` 四个同款端口，部署本地延迟加权 LB（`127.0.0.1:18188`）；同时将 27B 离线读图改为 `1024px` JPEG + 1024 输出上限 + 极细长条图（如 `1920×4`）最小 32px 补白 + 紧凑重试，吞吐从 `0.29 img/s` 提至 **`5 img/s`（~300 张/分）**，25,530 张页图 **100.0% 通过校验**；并将主评测并发调回 `10`（低于 Gemini 12 路池上限），把 `financebench_search` 的 Gemini 超时率从 24 并发时的 54% 压回 **0.9%**（归档旧污染目录并干净重跑）。
6. **`FinMMDocR Construct` 抽卡提示词修复**：首跑发现原提示词字面示例 `'doc:p3'` 导致 27B 照抄引用报错、且 `"kind": "definition"` 紧接 `"definition":` 触发相邻词口吃（建图成功率仅 0.7%）→ 明示 `Allowed source_refs`、调换键序、加长至 2048 token 并加入安全对象挽救，实测建图成功率跃升至 **96.7%–100.0%**，归档旧目录后完整干净重跑。

---

## 三、本次 Tier 2 大样本实验全量数据总账

> **数据来源**：本地已全量拉回 `d:\semantic_layer\runs\decision_3proc_v3_20261207_tier2\`，总表见 [capability_map.md](file:///d:/semantic_layer/runs/decision_3proc_v3_20261207_tier2/capability_map.md)，7 份 `summary.json` / `dm_usage.json` 均已本地归档。

### 3.1 实验配置与评测臂对照说明
- **统一设置**：主模型 `qwen3.8-27b-fp8`（`enable_thinking=False`，`max_turns=10`），决策模型 `gemini-decision-1`（`api_mode=decisions`，`deadline_s=1.8`），Tier 2 子集策略（核心 3 臂跑全量，额外消融臂在锁定前 100/120 子集配对）。
- **三过程五级对照映射**：

| 层级 | 检索 (`Search`) | 剪枝 (`Prune`) | 建图 (`Construct`) | 核心机制说明 |
| :--- | :---: | :---: | :---: | :--- |
| **基线** | `R0` | `C0` | `G0` | 无 DM、无结构化控制（固定流程 / 不剪枝） |
| **纯启发式** | — | `C1` | — | 简单滑动窗口丢弃最早原子工具块 |
| **纯日志 DM** | `R1` | `C2` | `G1` | 仅喂原始执行日志给 `gemini-decision-1`（`state={}`） |
| **Struct + 规则** | `R2` | `C3` | `G2` | 显式结构化状态看板 + 确定性 `if-else` 规则（不调 DM） |
| **同步 Struct + DM** | `R3` | `C4` | `G3` | 显式结构化状态 + `gemini-decision-1` 同步等待执行 |
| **异步 Struct + DM** | `R4` | `C5` | `G4` | 显式结构化状态 + `gemini-decision-1` 异步抢跑（带版本号校验与作废丢弃） |

---

### 3.2 过程一：检索与证据收集（Search，4 基准 × 1,200 题）

| 基准 | 评测臂 | 完成 N (待盲审) | 端到端准确率 | 自动判分配对 (臂 vs 基线, n) | 配对 vs 基线 (+救/-偏) | 均值 / P50 / P90 耗时 | DM 阻塞 / 抢跑弃等 | 均 Prompt Tok |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`dabstep_b2`** | `R0` | 100 (2) | 10.0% (10/100) | 8.2% vs 8.2% (n=98) | +0 / -0 (+0) | 75.9s / 68.0s / 123.5s | 0 / 0 | 91,149 |
| | `R1` | 100 (3) | 12.0% (12/100) | 10.4% vs 8.3% (n=96) | +3 / -1 (+2) | **72.2s** / 67.0s / 116.8s | 0.00s / 0.04s | 103,476 |
| | `R2` | 100 (4) | **14.0%** (14/100) | 9.5% vs 6.3% (n=95) | +4 / -1 (+3) | 77.3s / 69.3s / 132.8s | 0 / 0 | **88,434** |
| | `R3` | 100 (2) | **14.0%** (14/100) | **11.3%** vs 7.2% (n=97) | **+5 / -1 (+4)** | 80.7s / 73.1s / 134.3s | 1.41s / 0.00s | 96,366 |
| | `R4` | 100 (3) | 13.0% (13/100) | 10.4% vs 7.3% (n=96) | +4 / -1 (+3) | 76.2s / 70.2s / 118.5s | 0.00s / 0.04s | 108,922 |
| **`docfinqa`** | `R0` | 350 (9) | 38.9% (136/350) | 39.9% vs 39.9% (n=341) | +0 / -0 (+0) | 51.0s / 43.5s / 92.7s | 0 / 0 | 77,711 |
| | `R1` | 100 (1) | 42.0% (42/100) | 42.4% vs 42.4% (n=99) | +7 / -7 (+0) | 54.9s / 47.8s / 93.0s | 0.00s / 0.03s | 88,560 |
| | `R2` | 350 (10) | **41.4%** (145/350) | **42.8%** vs 39.8% (n=339) | **+28 / -18 (+10)** | 51.1s / **37.7s** / 98.9s | 0 / 0 | **67,094** |
| | `R3` | 100 (1) | **43.0%** (43/100) | **43.4%** vs 42.4% (n=99) | +7 / -6 (+1) | 51.4s / 43.0s / 92.5s | 1.47s / 0.00s | 75,197 |
| | `R4` | 350 (10) | 37.7% (132/350) | 38.9% vs 39.8% (n=339) | +15 / -18 (-3) | 53.9s / 45.4s / 98.6s | 0.00s / 0.04s | 84,289 |
| **`financebench`** | `R0` | 150 (73) | **34.7%** (52/150) | 67.5% vs 67.5% (n=77) | +0 / -0 (+0) | **25.0s** / 19.8s / 49.2s | 0 / 0 | **70,021** |
| | `R1` | 100 (52) | 33.0% (33/100) | 68.1% vs 68.1% (n=47) | +0 / -0 (+0) | 28.8s / 22.0s / 58.5s | 0.03s / 0.15s | 87,500 |
| | `R2` | 150 (74) | **34.7%** (52/150) | 68.9% vs 70.3% (n=74) | +0 / -1 (-1) | 30.8s / 23.8s / 60.2s | 0 / 0 | 75,348 |
| | `R3` | 100 (54) | 31.0% (31/100) | 67.4% vs 69.6% (n=46) | +0 / -1 (-1) | 28.2s / 21.0s / 50.4s | 1.85s / 0.00s | 70,313 |
| | `R4` | 150 (74) | 32.7% (49/150) | 65.3% vs 69.3% (n=75) | +0 / -3 (-3) | 28.9s / 20.7s / 49.2s | 0.03s / 0.17s | 94,262 |
| **`finmmdocr`** | `R0` | 600 (38) | 33.0% (198/600) | 35.2% vs 35.2% (n=562) | +0 / -0 (+0) | 36.3s / 30.3s / 60.8s | 0 / 0 | 76,155 |
| | `R1` | 100 (10) | 29.0% (29/100) | 32.6% vs 32.6% (n=89) | +3 / -3 (+0) | **31.7s** / 28.0s / 59.1s | 0.01s / 0.00s | 75,946 |
| | `R2` | 600 (41) | **33.8%** (203/600) | **36.5%** vs 35.4% (n=550) | **+37 / -31 (+6)** | 37.2s / 30.0s / 63.9s | 0 / 0 | 76,514 |
| | `R3` | 100 (11) | 31.0% (31/100) | **35.2%** vs 33.0% (n=88) | **+4 / -2 (+2)** | 33.5s / 28.3s / 62.7s | 1.59s / 0.00s | **72,094** |
| | `R4` | 600 (39) | 32.0% (192/600) | 35.0% vs 35.3% (n=549) | +30 / -32 (-2) | 39.3s / 32.5s / 66.2s | 0.00s / 0.06s | 85,403 |

*(注：`dabstep`/`docfinqa` 在单端口 `61005` 8 并发跑完，`financebench`/`finmmdocr` 在 4 端口 LB 10 并发跑完，耗时对比请严格在**同一基准内部**横向比较。)*

---

### 3.3 过程二：长程上下文剪枝（Prune，2 基准 × 450 题）

| 基准 | 评测臂 | 完成 N (触发/盲审) | 端到端准确率 | 自动判分配对 (臂 vs 基线, n) | 配对 vs 基线 (+救/-偏) | 均值 / P50 / P90 耗时 | DM 阻塞 | 均 Prompt Tok (省比) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`dabstep_b2`** | `C0` | 100 (0/2) | 9.0% (9/100) | 7.1% vs 7.1% (n=98) | +0 / -0 (+0) | 67.6s / 64.8s / 108.4s | 0.00s | 88,336 |
| | `C1` | 100 (94/3) | 9.0% (9/100) | 7.2% vs 7.2% (n=97) | +1 / -1 (+0) | **53.4s** / **52.2s** / **75.4s** | 0.00s | **62,579 (-29.2%)** |
| | `C2` | 100 (95/3) | 10.0% (10/100) | 7.2% vs 7.2% (n=97) | +1 / -1 (+0) | 68.7s / 65.9s / 103.0s | 1.20s | 86,166 (-2.5%) |
| | `C3` | 100 (95/2) | **12.0%** (12/100) | **10.2%** vs 7.1% (n=98) | **+3 / -0 (+3)** | 71.5s / 67.5s / 112.5s | 0.00s | 79,069 (-10.5%) |
| | `C4` | 100 (93/2) | 10.0% (10/100) | 8.2% vs 7.1% (n=98) | +1 / -0 (+1) | 74.7s / 67.2s / 134.2s | 1.31s | 78,152 (-11.5%) |
| | `C5` | 100 (94/3) | 10.0% (10/100) | 8.2% vs 7.2% (n=97) | +1 / -0 (+1) | 73.7s / 72.5s / 131.8s | 1.17s | 78,274 (-11.4%) |
| **`docfinqa`** | `C0` | 350 (0/9) | 37.7% (132/350) | 38.7% vs 38.7% (n=341) | +0 / -0 (+0) | 50.5s / 43.7s / 90.9s | 0.00s | 77,492 |
| | `C1` | 350 (266/9) | 38.0% (133/350) | 39.1% vs 38.8% (n=340) | +11 / -10 (+1) | 50.3s / 42.4s / 90.3s | 0.00s | 52,146 (-32.7%) |
| | `C2` | 120 (96/2) | 40.0% (48/120) | 40.7% vs 39.8% (n=118) | +6 / -5 (+1) | 50.7s / 41.6s / 92.4s | 1.37s | 81,154 (+4.7%) |
| | `C3` | 120 (96/2) | 40.0% (48/120) | 40.7% vs 39.8% (n=118) | +6 / -5 (+1) | **47.1s** / **39.6s** / **88.2s** | 0.00s | **51,857 (-33.1%)** |
| | `C4` | 120 (97/2) | **40.8%** (49/120) | **41.5%** vs 39.8% (n=118) | +4 / -2 (+2) | 50.1s / 45.1s / 93.3s | 1.42s | 72,678 (-6.2%) |
| | `C5` | 350 (272/9) | **38.9%** (136/350) | **40.1%** vs 38.6% (n=339) | **+11 / -6 (+5)** | **49.6s** / 44.4s / 90.2s | 1.29s | **66,769 (-13.8%)** |

---

### 3.4 过程三：语义层 / 规则卡离线建图（Construct，`FinMMDocR` 400 篇文档 / 516 题下游 QA）

#### Stage 3A：离线文档建图质量与耗时（零 QA 泄露）
| 评测臂 | 建图成功 / 预期 | 均抽卡数 | 均验卡数 (验卡率) | 均冲突保留 | 单篇建图耗时 | DM 阻塞 / 抢跑弃等 | 均 Prompt Tok (丢弃总 Tok) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`G0` 基线** | 394/400 (98.5%) | 7.41 | 1.83 (24.7%) | 0.05 | 24.49s | 0 / 0 | 5,852 (0) |
| **`G1` 纯日志 DM** | 120/120 (100%) | 10.69 | **0.09 (0.8%)** | 0.01 | 32.55s (+32.9%) | 0.00s / **6.18s** | 4,754 (137,880) |
| **`G2` Struct+规则** | 391/400 (97.8%) | **3.72** | **2.74 (73.7%)** | 0.07 | **19.12s (-21.9%)** | 0 / 0 | 5,457 (0) |
| **`G3` 同步 Struct+DM** | 116/120 (96.7%) | 3.94 | 2.61 (66.2%) | **0.12** | **22.08s (-9.8%)** | 2.09s / 0.00s | 5,489 (0) |
| **`G4` 异步 Struct+DM** | 389/400 (97.2%) | 3.88 | 2.63 (67.8%) | **0.11** | 23.94s (-2.2%) | 0.002s / **3.03s** | 7,741 (**1,326,891**) |

#### Stage 3B：冻结建图产物后的下游 QA（固定 516 题分母，0 DM 调用）
| 评测臂 | 完成 / 预期 (盲审) | 端到端准确率 | 自动判分配对 (臂 vs `G0`, n) | 配对 vs `G0` (+救/-偏) | 下游 QA 均值 / P50 / P90 耗时 | 对比纯检索 `R0` (33.0%, 36.3s) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`G0`** | 509/516 (33) | 36.6% (189/516) | 39.1% vs 39.1% (n=483) | +0 / -0 (+0) | 32.6s / 28.1s / 55.6s | +3.6 pp，快 3.7s |
| **`G1`** | 154/154 (12) | 33.1% (51/154) | 36.4% vs 36.4% (n=140) | +8 / -8 (+0) | 34.7s / 30.3s / 54.8s | 持平 `G0` |
| **`G2`** | 505/516 (33) | **38.6%** (199/516) | **40.8%** vs 39.3% (n=476) | **+24 / -17 (+7)** | 33.2s / 27.7s / 59.7s | **+5.6 pp (端到端)，快 3.1s** |
| **`G3`** | 149/154 (11) | 35.7% (55/154) | **37.9%** vs 37.1% (n=140) | **+7 / -6 (+1)** | **31.4s** / 28.3s / **52.3s** | 快 **4.9s (-13.5%)** |
| **`G4`** | 502/516 (26) | 36.8% (190/516) | 38.2% vs 39.2% (n=479) | +16 / -21 (-5) | 34.5s / 27.7s / 61.3s | 异步抢跑反而弱于 `G0`/`G2` |

---

### 3.5 A / B1 / B2 / C 可解性能力地图（预锁定全臂共同覆盖样本）

| 基准 × 过程 | 共同有效 N（剔除明细） | 基线失败数 | **A：纯日志 DM 救活** | **B1：Struct+规则救活** | **B2：Struct+Gemini 额外救活** | **C：仍未解** |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `dabstep_b2_prune` | 95/100 (故障 1, 盲审 4) | 88 | 1 | 1 | 0 | 86 |
| `dabstep_b2_search` | 93/100 (故障 1, 盲审 6) | 87 | 3 | 4 | **2** | 78 |
| `docfinqa_prune` | 112/120 (故障 6, 盲审 2) | 68 | 6 | 1 | 0 | 61 |
| `docfinqa_search` | 96/100 (故障 2, 盲审 2) | 56 | 7 | 2 | 0 | 47 |
| `financebench_search` | 47/100 (故障 0, 盲审 53) | 15 | 0 | 0 | 0 | 15 |
| `finmmdocr_construct` | 131/154 (缺臂 5, 故障 2, 盲审 16) | 81 | 6 | 3 | **1** | 71 |
| `finmmdocr_search` | 87/100 (故障 1, 盲审 12) | 58 | 3 | 3 | 0 | 52 |
| **全 7 阶段合计** | **661** | **453** | **26 (5.7%)** | **14 (3.1%)** | **3 (0.7%)** | **410 (90.5%)** |

---

### 3.6 `gemini-decision-1` 真实调用与费用总账

| 运行项 | 发送次数 (成功 / 超时) | 输入 / 计费输出 Token | 估算费用 (USD / RMB) |
| :--- | :---: | :---: | :---: |
| `dabstep_b2_prune` | 556 (554 / 6) | 370,637 / 0 | \$0.0371 / ¥0.25 |
| `dabstep_b2_search` | 596 (596 / 0) | 429,483 / 0 | \$0.0429 / ¥0.29 |
| `docfinqa_prune` | 848 (806 / 44) | 648,338 / 0 | \$0.0648 / ¥0.43 |
| `docfinqa_search` | 1,066 (1,061 / 6) | 941,992 / 0 | \$0.0942 / ¥0.63 |
| `financebench_search` | 680 (674 / 9) | 572,738 / 0 | \$0.0573 / ¥0.38 |
| `finmmdocr_construct` | 1,906 (1,903 / 8) | 1,379,437 / 0 | \$0.1379 / ¥0.93 |
| `finmmdocr_search` | 1,596 (1,591 / 5) | 1,210,708 / 0 | \$0.1211 / ¥0.81 |
| **全套 7 阶段总计** | **7,293 (7,185 = 98.5% / 78)** | **5,553,333 / 0** | **\$0.5553 / ¥3.72** |

---

## 四、坦诚复盘与下一步高价值动作建议

### 4.1 为什么整组数据“看起来不亮眼”？
1. **零样本通用 DM + 浅控制菜单，很难打赢结构化状态上的死规则**：本次测的 `gemini-decision-1` 是零微调、零推理链（0 output tokens）单步打分头，动作空间也仅限 4–6 选 1 的浅层调度；一旦把状态结构化（`Struct`），手写规则（`R2/C3/G2`）就能拿到 70%–90% 的收益。
2. **DM 本身延迟太小，异步抢跑反被“作废重算”反噬**：`gemini-decision-1` 单次仅 0.7s，整题同步阻塞仅 1.2–2.1s（占总耗时 2%–5%）；真正决定耗时的是主模型多走还是少走 1 轮 27B 生成。在检索与建图上，`R4/G4` 异步抢跑一旦被推翻（如 `G4` 丢弃 132.7 万 token），耗时和准确率反而双输同步 `R3/G3`。
3. **90.5% 的 C 类错题尚未区分“没翻到证据” vs “翻到了依然算错”**：这是当前最缺的一块关键拼图。

### 4.2 建议接手后立刻执行的 3 步动作
1. **最高优先级（0 费用，5 分钟可完成）：C 类 410 道错题“证据页命中 vs 执行上限”离线归因**
   - 利用服务器上已落盘的全部轨迹（`source_refs_read`）与标准答案 `evidence_pages` 交叉比对：
     - **没翻到证据页的比例** → 证明不是 DM 不可解，而是现有零样本小模型/浅动作空间太弱，值得训练专用 DM 或引入更深的规划/检索动作；
     - **已翻到精确证据页却仍算错的比例** → 证明这是检索/剪枝类 DM 的**原理级不可解硬边界**，必须转向“可执行规则编译 + 代码/算术自检”或“慢路径切强模型”。
2. **路线收敛抉择（带数据找导师拍板）**：
   - 若“已翻到证据仍算错”占绝对大头 → 坚定收口到 **方向二主线（离线可执行语义层规则编译 `G2` 已实证比纯检索 +5.6 pp，再往 `DABstep` 5 类计算规则与反例验真深化）**；
   - 若“没翻到证据页”占比很高 → 在结构化状态上针对 **高歧义选路/冲突裁决/剪枝** 做专门训练或更强推理型控制（而非零样本 0-token 打分），并保留 `C5` 异步剪枝作为工程提速模块。
3. **可选补跑**：
   - 方向一/剪枝正控可补 `Spider 2.0-Lite SQLite 135 题`（自然长轮次 15 轮）；
   - 如需原始多模态 PDF 拒答压力测试，可在下载原始 PDF 后一键接入 `MMLongBench-Doc`（适配器 `prepare_mmlongbench_doc` 已写完并通过单测）。

---

## 五、完整资源池（Asset & Resource Pool）

> **安全声明**：本文档**不包含任何明文 API Key 或密码**；所有密钥均已按最小权限隔离保存在本地 `.env` 与远端 `chmod 600` 文件中。

### 5.1 算力、模型与网络资源池

| 资源项 | 地址 / 标识 | 型号 / 配置 | 用途与状态 | 访问与注意事项 |
| :--- | :--- | :--- | :--- | :--- |
| **外部 27B 集群（4 端口主力）** | `http://39.91.171.48:61005/v1`<br>`http://39.91.171.48:61006/v1`<br>`http://39.91.171.48:61007/v1`<br>`http://39.91.171.48:61008/v1` | 4 端口均为同款 **`/data/Qwen3.8-27B`**（`max_model_len=131072`，原生支持多模态图片输入） | 主 Agent LLM + 免费离线读图 VLM（\$0.00）；`61007`/`61008` 最空闲（~3s） | 需直连（绕过 Clash 代理）；4 组 Bearer Key 已加密权限存于远端 `aizoo:/data/workspace/yanmy/decision_eval_20261208/.llm_backends.json`（`chmod 600`） |
| **自建 4 端口本地负载均衡器** | `aizoo` 本地 `http://127.0.0.1:18188/v1` | `local_llm_lb.py`（预测延迟加权调度 + 故障转移 + 模型名映射 `qwen3.8-27b-fp8 → /data/Qwen3.8-27B`） | 本次 Tier 2 后半段提速主力（读图 48 并发可达 ~300 张/分）；实验完已停 | 需复用时在 `aizoo` 启动 `tmux new-session -d -s decision_tier2_lb`；查看状态 `curl --noproxy '*' http://127.0.0.1:18188/health` |
| **`aizoo` 原有共享 27B 路由** | `aizoo` 本地 `http://127.0.0.1:18080/v1` | `external27b-61005-v2`（转发至 `61005`） | 历史单端口入口（只读复用，**严禁修改其服务配置**） | 本地开发可通过 SSH 隧道 `18180 -> 18080` 访问 |
| **⛔ `aizoo` 本机双 RTX 4090（严禁触碰）** | `aizoo` 本地 `18045` (`schemarecovery-qwen4-vllm`) | `qwen4-35b-a3b-fp8` | 组内其他任务使用 | **绝对红线：严禁调用、重启或占用本机 2×4090** |
| **Google Gemini Decision Model** | `https://generativelanguage.googleapis.com/v1beta/decisions` | **`gemini-decision-1`**（原生 Decisions API，单价 `$0.10/1M` 输入、`$0.00` 输出） | 外挂决策模型（单次 ~0.7s，控制并发 ≤10 避免 1.8s 池排队） | Key 存于本地 `d:\semantic_layer\.env` 与远端 `.env`（`chmod 600`）；在 `aizoo` 必须走 `17890` Clash 代理 |
| **远端开发服务器 `aizoo`** | `ssh aizoo@10.102.37.115` | 工作区 `/data/workspace/yanmy/decision_eval_20261208/`（仅占 7.4 GB）；隔离 venv `.venv`（基于 `coreset` Py3.11 + `pymupdf` / `duckdb 1.5.4` / `datasets 5.0` / `PIL`） | Tier 2 全量数据、读图缓存与原始轨迹所在地 | **`/data/workspace` 挂载于独立 4.0 TB 盘 `/dev/sdb`（剩余 351 GB）**；根分区 `/`（`/dev/sda2`，294 GB）仅剩 ~19 GB，新任务务必将 `TMPDIR` / `HF_HOME` / `PIP_CACHE_DIR` / venv 全设在 `/data/workspace/yanmy/` 下，勿写 `/` 或 `/home` |
| **代理与 HF 镜像** | Clash 主代理 `http://127.0.0.1:17890`<br>HF 镜像 `https://hf-mirror.com` | `17890` 稳连 Google Gemini；`hf-mirror.com` 直连国内高速拉取 HF 数据集（5–10 文件/秒） | 切勿使用不稳定端口 `17895` | 拉 `hf-mirror.com` 时必须 `unset HTTP_PROXY HTTPS_PROXY` 并设 `HF_HUB_DISABLE_XET=1` |
| **远端 Codex 协作者** | `aizoo` 上 `/home/aizoo/.local/bin/codex` v0.174 | 配置 `/home/aizoo/.codex/config.toml`（默认 `gpt-6.2-sol` + `max`/`high`） | 深度讨论、文献核验、代码审校 | 调用需加 `--disable responses_websockets --disable responses_websockets_v2`；2026-12-10 15:47 实测 **7 天主周期已满血重置（used 0%，下次重置 `2026-12-17 15:47:45 CST`）**，Credits 余额 **`25,568.21`**，另有 1 张免费 Full reset 券（有效至 `2026-12-26`）；零消耗查额可用 `codex app-server --stdio` 调 `account/rateLimits/read` |

---

### 5.2 本地代码、测试与一键运行脚本池（`d:\semantic_layer\`）

| 路径 | 职责与最新状态 |
| :--- | :--- |
| [dabstep_eval/benchmark_io.py](file:///d:/semantic_layer/dabstep_eval/benchmark_io.py) | 统一数据加载（DABstep/FinanceBench/FinMMDocR/DocFinQA/MMLongBench/Custom）、`heldout_195_frozen` 硬拦截、双口径自动判分、SHA-256 文档与视觉缓存校验 |
| [dabstep_eval/gemini_decision.py](file:///d:/semantic_layer/dabstep_eval/gemini_decision.py) | `gemini-decision-1` 原生 Decisions API + OpenAI 兼容回退、异步提交/轮询、1.8s 超时保护、append-only `dm_usage_events.jsonl` 持久化账本 |
| [dabstep_eval/decision_hooks.py](file:///d:/semantic_layer/dabstep_eval/decision_hooks.py) | 三过程钩子核心：`run_qa_case_with_hooks`（Search `R0–R4` + 原子块 Prune `C0–C5`）与 `run_construct_doc_job`（Stage 3A 建图 `G0–G4`，已修复 `source_refs` 提示词与键序） |
| [dabstep_eval/prepare_benchmarks.py](file:///d:/semantic_layer/dabstep_eval/prepare_benchmarks.py) | 基准准备、PyMuPDF 解析、FinMMDocR 两阶段零泄露按需拉取、`MainLLMVisionClient`（免费 27B 多并发读图 + 1024px JPEG + 32px 补白）与 `verify_vision_cache` |
| [dabstep_eval/run_decision_eval.py](file:///d:/semantic_layer/dabstep_eval/run_decision_eval.py) | 并发主评测入口、`run_manifest.json` 不可变指纹校验、断点续跑、自动生成 `capability_map.md` |
| [run_decision_suite.ps1](file:///d:/semantic_layer/run_decision_suite.ps1) | Windows 一键启动脚本（支持 `smoke` / `prepare` / `vision_cache` / `tier1` / `tier2` / `-SkipMMLong`）与 [.env.example](file:///d:/semantic_layer/.env.example) |
| [tests/test_decision_suite.py](file:///d:/semantic_layer/tests/test_decision_suite.py) & [tests/test_dabstep_eval_p0.py](file:///d:/semantic_layer/tests/test_dabstep_eval_p0.py) | 完整单元测试套件（**59 / 59 通过**，覆盖所有 R1–R19 审校防线与 27B 读图客户端） |
| **只读遗留模块（严禁修改）** | `dabstep_eval/{llm.py, sandbox.py, agents.py, scorer.py}` 及整个 `external/` 目录（`agentic-data-contracts`、`EvoOntology`、`RIGOR`、`AutoSchemaKG`、`ds-star`） |

---

### 5.3 本地与远端数据及实验产物池

#### 本地已同步结果（`d:\semantic_layer\runs\decision_3proc_v3_20261207_tier2\`）
- 总能力地图：[capability_map.md](file:///d:/semantic_layer/runs/decision_3proc_v3_20261207_tier2/capability_map.md)
- 全部 7 阶段 `summary.json`、`dm_usage.json`、`run_manifest.json`：
  - [dabstep_b2_search](file:///d:/semantic_layer/runs/decision_3proc_v3_20261207_tier2/dabstep_b2_search) / [dabstep_b2_prune](file:///d:/semantic_layer/runs/decision_3proc_v3_20261207_tier2/dabstep_b2_prune)
  - [docfinqa_search](file:///d:/semantic_layer/runs/decision_3proc_v3_20261207_tier2/docfinqa_search) / [docfinqa_prune](file:///d:/semantic_layer/runs/decision_3proc_v3_20261207_tier2/docfinqa_prune)
  - [financebench_search](file:///d:/semantic_layer/runs/decision_3proc_v3_20261207_tier2/financebench_search)
  - [finmmdocr_search](file:///d:/semantic_layer/runs/decision_3proc_v3_20261207_tier2/finmmdocr_search) / [finmmdocr_construct](file:///d:/semantic_layer/runs/decision_3proc_v3_20261207_tier2/finmmdocr_construct)
- 历史 Batch 1/2 6 臂总账：[audit_200tasks_summary.json](file:///d:/semantic_layer/runs/v2_clean_delivery_20261203_r4_batch2/audit_200tasks_summary.json)

#### 远端 `aizoo` 完整数据与逐题轨迹资产（`/data/workspace/yanmy/decision_eval_20261208/`）
- **已准备好的 Tier 2 基准与 25,530 张免费 27B 读图缓存**（`data/decision_benchmarks/tier2/`，可直接复用做后续实验，无需重跑读图！）：
  - `dabstep_b2/`（100 题，376 KB）
  - `docfinqa/`（350 题，98 MB）
  - `financebench/`（150 题 / 84 PDF + 5,407 张页图 + 100% 校验 `vision_cache.json`）
  - `finmmdocr/`（600 题 / 440 文档 / 400 建图任务 + 20,123 张页图 + 100% 校验 `vision_cache.json`，5.2 GB）
- **完整逐题执行轨迹（可直接用于 0 成本 C 类错题死因分析）**：
  - `runs/decision_3proc_v3_20261207_tier2/*/{R0..R4, C0..C5, G0..G4, G0_artifacts..G4_artifacts}.jsonl` 及 `finmmdocr_downstream_qa/`
  - 历史排错备份（在 `runs/` 下、主目录之外）：`archive_financebench_search_24c_timeout_bak_*`、`archive_finmmdocr_construct_badref_*`
- **远端运维脚本**：`run_tier2_bg.sh`、`watchdog_tier2.py`、`local_llm_lb.py`、`tier2_run.log`、`watchdog_tier2.log`、`lb.log`。

---

### 5.4 关键报告与文档索引（`d:\semantic_layer\reports\`）
- **最新总交接（本文档）**：[handoff_decision_3proc_tier2_complete_20261210.md](file:///d:/semantic_layer/reports/handoff_decision_3proc_tier2_complete_20261210.md)
- **前序交接（DABstep 200 题 + KramaBench 104 题）**：[handoff_direction2_data_diagnosis_and_resource_pool_20261206.md](file:///d:/semantic_layer/reports/handoff_direction2_data_diagnosis_and_resource_pool_20261206.md)
- **双路顶会立项调研**：[dual_survey_synthesis_and_topic_decision_20261206.md](file:///d:/semantic_layer/reports/dual_survey_synthesis_and_topic_decision_20261206.md)
- **异步 DM 对齐与合写/拆分辩论**：[codex_async_dm_alignment_20261207.md](file:///d:/semantic_layer/reports/codex_async_dm_alignment_20261207.md) · [codex_merge_vs_split_20261207.md](file:///d:/semantic_layer/reports/codex_merge_vs_split_20261207.md)
- **权威基准与预算**：[codex_benchmarks_and_budget_20261207.md](file:///d:/semantic_layer/reports/codex_benchmarks_and_budget_20261207.md) · [decision_model_3process_implementation_plan_20261207.md](file:///d:/semantic_layer/reports/decision_model_3process_implementation_plan_20261207.md)
- **Codex 最终一轮审校（`gemini-decision-1`）**：[codex_code_review_r19_decision1_20261208.md](file:///d:/semantic_layer/reports/codex_code_review_r19_decision1_20261208.md)

---

### 5.5 接手绝对红线清单
1. **🔒 严禁触碰冻结测试集**：`d:\semantic_layer\data\dabstep\tasks\heldout_195_frozen.jsonl`（195 题）在最终盲测前严禁读取、拷贝、挂载或查看。
2. **⛔ 严禁占用服务器本机双 4090**：绝不调用或重启 `aizoo:18045`（`schemarecovery-qwen4-vllm`）。
3. **🔒 只读保护**：不修改遗留评测底座（`llm.py` / `sandbox.py` / `agents.py` / `scorer.py`）和 `external/` 目录，不改动 `aizoo` 共享路由 `18080`。
4. **🔑 密钥安全**：绝不在终端日志、Git 提交或文档中输出 `.env` 与 `.llm_backends.json` 中的任何 API Key。

---

## 六、最新拟跟进工作：OntologyBench（arXiv `2612.10226`）快速 Follow-up 备忘

> **更新于 2026-12-10 17:35 CST**（已精读 arXiv HTML 全文与 GitHub/HF 仓库，论文全文 HTML 临时缓存在 `aizoo:/tmp/ontologybench_2612_10226.html`）

- **来源**：HKUST-KnowComp（宋阳秋组），代码 `https://github.com/HKUST-KnowComp/OntologyBench`，数据 `https://huggingface.co/datasets/Eason-nuo/OntologyBench`（开源了 109 单元黄金三层 Apache Ossie+EOB 本体、311 题评估集，**且直接开源了全部 12 套 T1 自动建图产物 `predicted-ontologies/` 与 9 套 T3 修复产物**）。
- **基准结构**：`BI-Bench` (83 单元/94 题) + `FDABench` (10 单元/118 题) + `RelBench` (10 单元/仅 T1) + `KramaBench` (6 单元/99 题) = **109 单元 / 2,748 裸文件 / 311 题**；盲湖全量构建峰值 ~40 GB、最终 13.4 GB（`--lite` 最终 6.3 GB），`aizoo:/data/workspace/yanmy/`（351 GB 空闲）可轻松容纳。
- **论文暴露的 4 大硬伤与我们的 3 个 Follow-up 切入点**：
  1. 黄金本体稳定提分 **+8.2 ～ +13.2 pp**（连 Claude Opus 5.5 86.5→96.5、GPT-6.1-sol 86.9→95.2），几乎零额外计算开销；
  2. 自动建图客观上限仅 **0.588**（`KramaBench` 仅 **0.25–0.27**），下游 T2 **零显著增益**（GPT-6.1-sol 自建本体反降 **-2.4 pp**）；差距中 **>1/3（GPT 上近一半）为纯负迁移**，硬门槛：**总分 `< 0.50` 必倒扣、Join 精度 `< 0.80` 必倒扣**，且 **S/M 物理落地决定生死，O 层空谈反而误导**；
  3. 通用 Coding Agent 全面胜过 OGDA / Auto-Ontology，但在 `CondM`（0.01–0.13）、`Derived Metrics`（0.20–0.45）、异构 `Parse`（0.26）丢分严重；
  4. T3 反馈修复只涨训练集（+6.5 pp），Held-out **9 配置 0/9 显著**（都在 `±4.4 pp` 噪声带内），Cross-unit 略跌。
- **建议新对话启动节奏（并行）**：
  - **工程线**：在 `aizoo:/data/workspace/yanmy/ontologybench_followup/` 克隆代码 + 拉取 HF 黄金/12 套开源 T1 本体 + 构建盲湖（严格设 `TMPDIR`/`HF_HOME` 到 `/data/workspace/yanmy/` 下），跑通 11 项评分器与 `--smoke`（12 题）；
  - **算法线**：拉满血 Codex 对齐三大切入点优先级：
    - **切入点 A（最快 1–2 天）**：直接针对 12 套开源 T1 本体做 **S/M 可执行物理验真 + 置信度标定/门控层**（剪枝低精度 Join、保留原列名拼写护栏、T2 风险门控防负迁移），冲刺首个显著正收益；
    - **切入点 B（3–5 天）**：**S/M-First 闭环验真建图 Agent**，打破 T1 `0.59` / KramaBench `0.27` 天花板；
    - **切入点 C（进阶）**：从局部补丁升级为**跨库通用探针/规则归纳**的 T3 泛化修复。
