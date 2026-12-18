# 面向 `gpt-6.3-astra (max)` 的深度技术探讨：Decision Model（DM）在三过程上的失败归因、可解性边界与在“高质量/快/便宜建图”中的真实定位（2026-12-13）

## 一、背景与用户的核心问题

我们刚刚完成了 Tier 2 三过程（检索 `Search` / 上下文剪枝 `Prune` / 离线语义建图 `Construct`）的大样本评测（主模型 `Qwen3.8-27B`，决策模型 Google 原生 `gemini-decision-1` 共 7,293 次调用、`$0.5553`），但结果令人警醒：在 661 例全臂共同覆盖样本的 453 例基线错题中，按互斥顺位结构化 DM（B2）仅额外救回 **3 例（0.7%）**，**410 例（90.5%）仍未解**；且强状态依赖过程的异步抢跑（`R4 / G4`）反输同步（`G4` 丢弃 **135.8 万** token）。

同时，我们的研究目标已明确锚定为：

$$\text{建图质量好（第一优先级）} > \text{建得快（第二优先级）} > \text{建得便宜（第三优先级）}$$

用户现明确提出需要与你（`gpt-6.3-astra (max)`）做一次**不留情面、直击第一性原理的深度探讨**：

> **“深度探讨一下上次（DM 三过程）失败的真实原因，到底有没有能改进的地方，还是说这个问题本质上是不可解的？我们的目标是建图质量好、建得快、建得便宜——DM 只要能对其中某一个模块真正起作用也行；但如果真没用或性价比不如纯代码/规则+27B，也请直接说透，绝不强行硬塞。”**

---

## 二、请务必亲自只读核查的一手代码、轨迹与报告（严禁凭印象猜测）

你的工作根目录是 `/data/workspace/yanmy/`，以下全部一手资料均可直接只读访问与跑只读 Python 统计脚本：

1. **本次交接与战略文档**（位于 `/data/workspace/yanmy/ontologybench_followup/dm_deep_review_20261213/`）：
   - `handoff_dm_3proc_search_prune_construct_20261213.md`（DM 三过程专项交接）
   - `handoff_witnessgraph_pivot_and_resource_pool_20261213.md`（`WitnessGraph` 建图主线与全资源池）
   - `RESEARCH_EVAL_RULES_LOCKED.md`（大样本评测铁律：禁止 24–60 题小样本拍板）
   - 以及你此前产出的建图主方案：`/data/workspace/yanmy/ontologybench_followup/review_63astra_20261213/codex_63astra_max_review.md`、`/data/workspace/yanmy/ontologybench_followup/review_63astra_20261213/tier2_class_c_offline_attribution_20261210.md`、`/data/workspace/yanmy/ontologybench_followup/review_63astra_20261213/codex_audit_5_causal_claims_20261211.md`
2. **Tier 2 DM 完整实现源码**（位于 `/data/workspace/yanmy/decision_eval_20261208/dabstep_eval/`）：
   - `decision_hooks.py`（三过程状态快照、候选菜单、确定性基线 `R2/C3/G2`、同步/异步钩子、终轮收口）
   - `gemini_decision.py`（`gemini-decision-1` 原生 `/v1beta/decisions` 封装：单次前向 0 输出 token、支持 **2–255 选项**与**同请求多问题**、返回校准概率 `confidence` & `probabilities`）
   - `run_decision_eval.py`（主控参数：`max_turns=10`、`max_dm_calls=2/3`、能力地图口径）
   - `benchmark_io.py`（含 `FinanceBench` 长句含数字金标判分逻辑）
3. **Tier 2 原始逐题/逐文档轨迹与日志**（位于 `/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/`）：
   - 7 个子目录：`dabstep_b2_search`、`dabstep_b2_prune`、`docfinqa_search`、`docfinqa_prune`、`financebench_search`、`finmmdocr_search`、`finmmdocr_construct`
   - 每个目录含各臂 `.jsonl`（内含每步 `decision_events`：`candidate_ids`、`chosen`、`reason`、`applied`、`reject_reason`、`speculative_discarded` 等）以及 `summary.json`、`dm_usage.json`。

**绝对红线（务必遵守）**：
- 严禁读取或触碰任何包含 `heldout_195_frozen` 的文件；
- 仅执行只读分析（不修改任何现有文件），不要虚构任何未实测的数字。

---

## 三、我方（Antigravity）初步代码审计发现的 4 条关键假设（请你用真实轨迹数据交叉验证、补充或推翻）

在阅读源码后，我方初步怀疑 Tier 2 的“DM 几乎无效”**并非单一原因**，而是以下四层因素叠加：

1. **假设 H1（严重“信息饥渴”——把 DM 蒙上眼睛让它做决策）**：
   - `Prune`：`block_state_for_dm()`（`decision_hooks.py` L730–745）只给 DM 传 `id / tokens / closed / pinned / offloaded / deps[:4]`，**连 `b.summary`（块里到底读了什么内容）和 `b.turn` 都没传**！动作描述只写 `op=OFFLOAD; ref=b2`。DM 根本看不见内容语义，几乎退化成按 token/deps 盲猜。
   - `Construct`：`_build_construct_state_and_menu()`（L2245–2281）只传卡片的 `id / kind / status / refs[:2] / probe`，**完全没传 `definition / unit / period / applicability` 文本内容**，也没传剩余候选页的摘要！且 `_select_candidate_pages()` 先用 3 条写死关键词锁死最多 6 页候选池。
   - `Search`：`SearchTracker` 的 `trace` 只给 `op + ref[:48] + ok/err/repeat`，无搜索命中摘要与分数，`dm_prefetch` 截断在 1,400–1,500 字符。
2. **假设 H2（预算卡死 + 严重错用 `/v1beta/decisions` 原生能力）**：
   - `run_decision_eval.py` 把 `max_dm_calls` 默认锁死为 `2`（Search/Prune）与 `3`（Construct），Search 往往在 `turn == 1` 就烧掉第 1 次（甚至在主模型尚未搜出有效命中前先推 `p1`），后半程完全失控。
   - `/v1beta/decisions` 原生优势是**单次 prefill 做 2–255 选 1 排序/分类 + 同请求批量评估多个独立 `questions` + 输出校准概率**（`$0.10/1M` 输入、`$0` 输出、~0.7s）；但现行代码硬把它压成 ≤6 个粗粒度宏动作（`CONTINUE/READ/VERIFY/SEAL`），这恰恰是确定性 `if-else` 规则（`R2/C3/G2`）最容易拿走 80%–90% 收益的区间。
3. **假设 H3（工程与评测混杂掩盖真实上限）**：
   - 68.3%（280/410）撞 `max_turns=10` 上限，其中 271 例因终轮 `tools=None` 吐裸 `</tool_call>` 判错；`source_refs_read` 漏记截断页；`FinanceBench` 存在 5/15 实体题假阴性。
4. **假设 H4（不可忽视的原理级天花板）**：
   - 即使修完 H1–H3，`gemini-decision-1` 依然是**零输出 token、零 CoT、零代码执行能力、零样本**的预填充判别器：它修不好 27B 写错的 SQL/Python 逻辑、算不对复杂多约束费率、也无法凭空合成缺失规则；在 `WitnessGraph`（CPU 物理画像 + 位图/Zeta 批量验证 + 免费 4 端口 27B）框架下，很多控制流用确定性算法或统计探针就能做得又快又准。

---

## 四、请围绕以下 5 个核心问题给出锋利、实证、可落地的深度分析

### 问题 1：基于真实 `.jsonl` 轨迹日志的失败解剖——“假失败” vs “错配失败” vs “原理不可解”
请你直接用只读 Python 脚本抽查/全量统计 Tier 2 原始 `.jsonl` 中的 `decision_events`（重点看 `finmmdocr_construct` `G1/G3/G4`、`docfinqa_search` `R1/R3/R4`、`docfinqa_prune` `C2/C4/C5`、`dabstep_b2_search` `R1/R3/R4`）：
- DM 实际各动作的选择分布是什么？它和确定性规则 `R2/C3/G2` 的一致率有多高？**当 DM 背离规则时，究竟是救对了还是带偏了？**
- 为什么 `G1` 均验卡只有 `0.09`？为什么 `G3/G4` 相比 `G2` 下游掉分（`G2` 199 vs `G4` 190，`G3` 配对仅 `+1`）？是“没看见卡片文本内容导致瞎选 `VERIFY/DEFER/SEAL/KEEP_BOTH`”，还是“卡本身抽得差，选谁都一样”？
- 把上次三过程的失败严格切分成三类并给出占比/定性判断：
  1. **实现/喂料/协议造成的假失败**（修完即变样）；
  2. **任务形态与 DM 能力错配**（换用 255-way 排序 / 批量打分 / 校准阈值 / 富语义特征后可能显著有效）；
  3. **原理级不可解或性价比必然输给确定性规则/代码的部分**（必须果断止损）。

### 问题 2：锚定“建图质量好 > 建得快 > 建得便宜”，DM 在哪些具体建图模块上可能真正有用？
请逐一硬核审视以下 5 个潜在落点（结合 `WitnessGraph` M1–M6、多模态财报建图 `FinMMDocR`、数据湖建图 `OntologyBench` 与 `DABstep`），**明确打分（质量增益 / 速度增益 / 成本增益 / 相对纯代码+27B 的不可替代性），并枪毙伪需求**：
1. **模块 A · 长文档 / 大数据湖的“百页/百表高召回选页与候选初筛重排”（利用 2–255 选 1 或同请求多问打分）**：
   - 场景：100–300 页财报（`FinMMDocR` / `DocFinQA`）或含几十上百文件的异构数据湖（`OntologyBench` KramaBench / BI-Bench），如何快速定位哪些页/表包含定义、单位、口径例外、条件映射或关键指标，而不是用 3 条固定关键词锁死 6 页，也不让 27B 逐页全扫？
   - 关键追问：用 `gemini-decision-1` 读候选摘要做批量相关性/价值打分，对比 BM25/TF-IDF、轻量 Embedding、或直接用免费 4 端口 27B 做快速分类，真实优势在哪里（速度、并发、校准概率、多模态成本还是幻觉率）？
2. **模块 B · 多候选物理解析器 / 语义连接 / 实体角色 / 条件映射判别列的快速消歧（`WitnessGraph` M1/M2）**：
   - 场景：CPU 画像先枚举出 3–30 个合法候选（例如 CSV 无表头 vs 有表头、候选语义 Join 边、哪个低基数列是 Conditional Mapping 判别列、某列的角色标签），用 `gemini-decision-1` 单次前向给出校准概率分布，筛选高置信直通、中置信交 27B/数据反证、低置信直接剪枝。
   - 关键追问：这种“CPU 候选生成 → DM 校准概率门控 → 27B/数据反证”是否真的比“CPU → 免费 27B”或“CPU 位图/统计指标”更好、更快、更便宜？
3. **模块 C · 建图期的冲突分诊、核验优先级与 L1/L2 → L3 升级门控（VoI Calibrated Escalation，对应 `WitnessGraph` §13.2）**：
   - 场景：面对几十条候选规则卡/冲突边，决定哪些可直接发布、哪些必须补证重读、哪些值得花贵预算升级到强模型（L3）或标记 `underdetermined`。
   - 关键追问：把卡片完整内容 + 冲突双方的物理见证差异喂给 `gemini-decision-1`，其校准概率 $p$ 能否实质性优于确定性 VoI 启发式公式 $V_i = P_i \times I_i \times R_i$？
4. **模块 D · 长程 Agentic 建图过程（如 20–50 轮 Coding/Exploration Agent 建图）的异步上下文剪枝（`Prune v2`）**：
   - 场景：把 `summary / turn / err / output_kind` 补进快照后，在长程建图会话中后台异步卸载无效探索块。
   - 关键追问：对于“建得快/便宜/不因上下文爆掉丢细节”，它对比确定性依赖图剪枝（只保留当前图状态 + 活跃 schema 摘要）有多大真实净收益？
5. **模块 E · 其他我们没想到的建图内生 DM 落点**（例如：离线文档页图 VLM 读图选择性跳过/按需触发——`FinMMDocR` 20,123 页里是否多数纯文页无需 VLM、哪些图表页值得重读？或 T3 跨库探针模板迁移前的适用性门控？）。

### 问题 3：模型与范式维度——零样本 `gemini-decision-1` 的上限在哪里？需要微调/蒸馏专属 DM 吗？
- **零样本 `gemini-decision-1` 换正确用法**（富语义特征 + 批量多问/255-way 排序 + **用连续校准概率做阈值/Top-K/双阈值分流**，而非 argmax 离散宏动作 + 彻底抛弃强状态耦合的推测抢跑，改做 DAG 批处理门控）：其理论与工程天花板在哪里？
- **如果零样本不够**：是否值得用 `OntologyBench` / `FinMMDocR` / `DABstep` 的离线反证轨迹训练/微调一个小规模专属 DM（例如 1B–7B 分类/排序头，或基于 CPU 结构特征 + 文本向量的轻量 GBDT/Ranker + LLM 混合判别器）？在 **T3 跨库泛化**、开发周期、和论文创新性（VLDB/SIGMOD 审稿视角）上，**`gemini-decision-1` 零样本校准门控** vs **轻量特征+统计模型** vs **微调神经 DM** 哪个最能打？

### 问题 4：毫不含糊的战略裁决（Go / Narrow-Pivot / Drop）
请你像顶级论文共同一作 / 严厉审稿人一样给出清晰拍板，不和稀泥：
- **核心判断**：在“建图质量好 > 建得快 > 建得便宜”的目标下，DM 的命运应该是以下哪一种？
  - **选项 1（Narrow-Pivot · 单模块深扎）**：砍掉泛化的“三过程通用外挂 DM”叙事，把 DM 精准收敛到 **1–2 个高杠杆建图子模块**，作为 `WitnessGraph`（或统一建图架构）里可量化证明提质/提速/降本的核心部件；
  - **选项 2（Independent Track · 独立方法）**：修复工程瓶颈并重构为“高维候选校准排序/分流 DM”后，本身足以支撑独立研究线；
  - **选项 3（Drop / Demote · 果断降级或放弃）**：从第一性原理看，在有免费 4 端口 27B + CPU 确定性反证的前提下，外挂 DM 在建图核心环节上几乎无不可替代优势（或仅作极薄工程插件），继续深挖 DM 是机会成本陷阱，应把精力 100% 投入 `WitnessGraph` 建图本体算法，只在论文讨论/消融中交代为何不用在线 DM。
- 请给出支持你裁决的最硬理由，以及如果选选项 1/2，**精确到数据结构、输入输出、概率分流规则与延迟/成本公式的可落地方案**。

### 问题 5：零浪费、符合 `RESEARCH_EVAL_RULES_LOCKED.md` 的验证路线（先离线零成本证伪，再大样本端到端）
严格遵守 `RESEARCH_EVAL_RULES_LOCKED.md`（**禁止 24–60 题小样本拍板**）：
- **第一关（极低成本离线判别/排序测试，半天内出结果）**：直接基于已有大样本数据（如 `FinMMDocR` 400 篇文档 / 600 题、`DocFinQA` 350 题、`OntologyBench` 已有湖），设计一个**离线重放/离线校准精度实验**（测 AUC / Recall@K / 校准误差 ECE / 相对规则与 BM25 的提升），如果离线判别力都打不过简单规则或免费 27B，直接当场止损，不浪费端到端跑算力；
- **第二关（大样本端到端建图与下游闭环验证）**：通过第一关后，给出完整对照臂（含同阶段 `空卡/打乱卡` 消融、纯规则基线、免费 27B 基线、DM 门控臂）与硬性 **Go / Stop 数值门槛**。

请用结构清晰、干货极高、直奔本质的中文 Markdown 输出，所有引用数据必须标明来源路径或脚本统计口径。
