# 项目交接文档：`WitnessGraph` 建图重心转向、全量实证数据总账与完整资源池（2026-12-13）

> **交接日期**：2026-12-13 17:15 CST  
> **接替前序交接**：[handoff_decision_3proc_tier2_complete_20261210.md](file:///d:/semantic_layer/reports/handoff_decision_3proc_tier2_complete_20261210.md)（12/10） · [handoff_direction2_data_diagnosis_and_resource_pool_20261206.md](file:///d:/semantic_layer/reports/handoff_direction2_data_diagnosis_and_resource_pool_20261206.md)（12/06）  
> **核心定位**：完整沉淀截至 **2026-12-13** 的全部一手实验数据（经 12/11 Codex 独立事实核查纠偏 + 12/13 最新 `OntologyBench` 全量复跑更新）、12/13 **`gpt-6.3-astra (max)`** 深度方案审查结论、向 **“建图建得好 > 建得快 > 建得便宜”** 转向后的新主推方案 **`WitnessGraph`**、下阶段最小验证计划与完整本地/远端资源池。

---

## 一、一页速览（当前状态与 12/13 战略转向）

1. **最新目标优先级（用户于 2026-12-13 明确）**：
   $$\text{建图建得好（第一优先级）} > \text{建得快（第二优先级）} > \text{建得便宜（第三优先级）}$$
   核心聚焦于**异构数据湖 / 多表关系库 / 业务手册 / 财报文档的语义层与规则契约图自动构建**，主攻 **VLDB / SIGMOD Research Track**。
2. **12/13 `gpt-6.3-astra (max)` 深度审查核心裁决**：
   - 在 `aizoo` 隔离安装 `codex-cli 0.177.4` 成功解锁 **`gpt-6.3-astra (max)`**，通读我方 6 份核心报告并直接核查 `OntologyBench` 官方 T1/T2/T3 源码与 12/13 晨报后，产出 100 KB 深度报告：[codex_63astra_max_review_20261213.md](file:///d:/semantic_layer/reports/codex_63astra_max_review_20261213.md)。
   - **裁决**：**解冻并反转 `FactoContract v2` 重心**——暂停投入重型在线多世界执行引擎（SQLite 保语义切点物化、完整多世界执行、复杂在线 DM），把 **80%+ 研发精力**转回**离线/增量高质量自动建图**，新主推方案命名为 **`WitnessGraph`**（利用正负证据联合恢复可执行语义子图 + 共享位图/子集求和批量验证 + 跨库通用探针归纳）。
   - **重要声明**：`WitnessGraph` 目前为**待验证研究方案**，除 32,768 状态纯合成逻辑一致性检查外，**尚无任何真实数据湖实测提升数据**。
3. **已有实证数据的最严谨底线（已剔除过强归因）**：
   - **DABstep 200 题**：自动建层 `EvoOntology 33%` vs 专家契约 `49.5%–51.0%` vs 补 7 句注释的原手册 `54.0%`（含 10 轮 vs 42 轮差异，不能直接宣称单靠可执行化涨 21 pp）；4 道假设均费题（`1308/1343/1615/1674`）6 位小数复现了“单表过滤未复用多表模板空列表通配谓词”；第 12 天扫描显示 `94/395 = 23.8%` 交易命中 2–6 条规则。
   - **Tier 2 DM 三过程**：453 共同基线错题中 410 例仍未解（90.5%），指定互斥归类下结构化 DM 仅额外救回 3 例（0.7%）；`DocFinQA` 异步剪枝 `C5` 省 13.8% token、净增 `+5`；`FinMMDocR` 离线建图同阶段 `G2 vs G0` 为 `+1.47 pp (p=0.349)` 未显著，跨阶段 `G2 vs R0` 为 `+5.27 pp (p=0.0026)` 有正向线索但存在混杂，需补空卡/打乱卡消融。
   - **`OntologyBench` 截至 12/13（S1–S15）**：`compact` 相对 `orig` 稳省 **~19%–29%**（S13/S14 全量 311 题省 **20.2%–20.4%**）输入 token，但 `compact vs compact_rand` 在全量 311 题上持续为负（`S13 DeepSeek -4.47 pp`、`S14 GPT -3.39 pp`），且同批 212 题重跑波动达 `-9.43 pp` → **纯静态压缩已证不能作为论文质量主贡献**，研究必须前移至**建图本身**。

---

## 二、全链路历史实测数据总账（严格纠偏口径）

### 2.1 `12/04 DABstep 200 题` 全量数据与 12/06 六位小数纠偏

- **数据切分**：Batch 1 (`r3`, 100 题，含旧锁异常) + Batch 2 (`r4`, 100 题，0/600 锁冲突) = 200 题开发回归；**`heldout_195_frozen.jsonl`（195 题）全程零触碰**；排除官方 dev 交集 6 题。主模型统一 `Qwen3.8-27B`（本地 6 臂限 10 轮，外部 `adc` 栈允许最多 42 轮）。

| 评测臂 | 构建方式 / 来源 | 200 题总分 | 10 轮内 | 关键说明与口径边界 |
| :--- | :--- | :---: | :---: | :--- |
| 本地 `ds_star`（守卫后） | 多步规划反思 | 17.0% (34) | 17.0% | 扣回 `tid=2521` 空串状态守卫 |
| 本地 `direct_py` | 无语义层裸跑 | 24.0% (48) | 24.0% | 裸数据基线 |
| 本地 `rigor_py` | 自动构造 OWL | 25.5% (51) | 25.5% | `is_credit=null`、`capture_delay`、1:N 全漏 |
| 本地 `autoschemakg_py` | 纯文档 KG | 28.5% (57) | 28.5% | 同上 |
| 本地 `evo_py`（本地最强自动层） | EvoOntology + Python | **33.0% (66)** | 33.0% | B2 无锁上与 `evo_sql`/`autoschemakg` 均 31% 打平 |
| 外部 `adc::manual_prompt` | 原始手册全文贴入 | 30%–31% | 25.5% | 自动建层几乎只等于直塞原手册 |
| 外部 `adc::manual_resolved` | 原手册 + 4 句 `DATA_NOTE` | 39.0% (78) | 31.5% | 加 4 句数据解释净增 +8 pp |
| 外部 `adc::contract` | 专家 30KB YAML 契约 | 49.5%–51.0% | 41.5%–45.0% | 多表组合强（41/79），但 `average_fee` 仅 6/30 |
| 外部 `adc::manual_summed` | 原手册 + 7 句说明 | 54.0% (108) | 36.5%–40.0% | `average_fee` 16/30；与 `contract` 属不同臂，**必须拆开报** |
| 外部 `adc::contract_noted` / `plain_text` | 专家契约 + 7 句说明 | **61%–62%** | **60.5%** / 54.5% | 同款 27B 实测最高单臂（强模型 `gpt-6-luna` 达 83.5%） |

- **已验证的 4 条核心机制与纠偏**：
  1. **多表+时间+规则组合是最大缺口**：79 题中 `evo_py` 仅 `13/79 (16.5%)`，`manual_summed 32/79`，`contract 41/79`；`total_fees` 本地 6 臂全 `0/23`。
  2. **`average_fee` 暴跌真因（已纠偏，严禁再说“写死商户常量”）**：`contract` 在 `average_fee` 仅 `6/30`（比 `manual_summed 16/30` 少 10 题、比 `evo_py 11/30` 少 5 题）。`1308/1343/1615/1674` 四题 6 位小数精确复现证明：真因是 **`contract` 把“空列表 = 通配”谓词绑死在多表联结模板里**，单表假设查询时未复用通配谓词（如 `1308` 47 条 `0.123468` → 3 条 `0.118667`）。四例不能自动推广为全部 10 题唯一原因。
  3. **多规则命中物理见证**：2023 年第 12 天全量 395 笔交易扫描分布 `{0:175, 1:126, 2:71, 3:19, 4:3, 6:1}`，即 **94/395（23.8%）命中 2–6 条规则、175/395（44.3%）为 0 命中**（须标明单日扫描范围）。
  4. **原始手册 vs 专家补充必须分轨**：公开 `manual.md` 已写自然月口径、费率公式和 `null` 通配，但未写死空列表编码等价及多规则归并约定（`SUM` vs 优先级），不可偷看答案写死，须拆 `D0`（纯原数据+手册）/ `D1`（加少量显式源级确认）/ `D2`（专家注释）三轨。

---

### 2.2 `12/08–12/10 Tier 2` 三过程 DM 评测与 Class-C 410 例归因

- **统一配置**：主模型 `Qwen3.8-27B`（关思考，`max_turns=10`），决策模型 Google 原生 `gemini-decision-1`（`/v1beta/decisions`，0 输出 token，共发 **7,293 次 / 总费用 `$0.5553`**），共享 25,530 页离线读图缓存（`$0`）。

| 过程 × 基准（全集 / 同步 N） | 基线 (`R0/C0/G0`) | `Struct+规则` (`R2/C3/G2`) | 同步 DM (`R3/C4/G3`) | 异步 DM (`R4/C5/G4`) | 配对净变化 vs 基线（同步 / 异步） |
| :--- | :---: | :---: | :---: | :---: | :---: |
| 检索 · `DABstep B2` (100/100) | 10.0% / 75.9s / 91.1k | 14.0% / 77.3s / 88.4k | **14.0%** / 80.7s / 96.4k | 13.0% / 76.2s / 108.9k | **+4** / +3 |
| 检索 · `DocFinQA` (350/100) | 38.9% / 51.0s / 77.7k | 41.4% / 51.1s / 67.1k | **43.0%** / 51.4s / 75.2k | 37.7% / 53.9s / 84.3k | +1 / **-3** |
| 检索 · `FinanceBench` (150/100) | **34.7%** / 25.0s / 70.0k | 34.7% / 30.8s / 75.3k | 31.0% / 28.2s / 70.3k | 32.7% / 28.9s / 94.3k | -1 / **-3** |
| 检索 · `FinMMDocR` (600/100) | 33.0% / 36.3s / 76.2k | 33.8% / 37.2s / 76.5k | 31.0%* / 33.5s / 72.1k | 32.0% / 39.3s / 85.4k | +2 / **-2** |
| 剪枝 · `DABstep B2` (100/100) | 9.0% / 67.6s / 88.3k | 12.0% / 71.5s / 79.1k | 10.0% / 74.7s / 78.2k | 10.0% / 73.7s / 78.3k | +1 / +1 (-11.4% tok) |
| 剪枝 · `DocFinQA` (350/120) | 37.7% / 50.5s / 77.5k | 40.0% / 47.1s / 51.9k | 40.8% / 50.1s / 72.7k | **38.9%** / **49.6s** / **66.8k** | +2 / **+5 (-13.8% tok)** |
| 建图 · `FinMMDocR QA` (516/154) | 36.6% / 32.6s (`G0`) | **38.6%** / 33.2s (`G2`) | 35.7%* / 31.4s (`G3`) | 36.8% / 34.5s (`G4`) | +1 / **-5** |

- **离线建图 Stage 3A（`FinMMDocR` 400 文档，零 QA 泄露）**：
  - `G0` 基线：24.49s/篇，均抽卡 7.41、验卡 1.83（24.7%），0 丢弃；
  - `G2` Struct+规则：**19.12s/篇 (-21.9%)**，均抽卡 3.72、验卡 2.74（73.7%，注意验卡率升高同时受抽卡数减少影响），0 丢弃；
  - `G3` 同步 DM：22.08s/篇 (-9.8%)，验卡 66.2%，0 丢弃；
  - `G4` 异步 DM：23.94s/篇 (-2.2%)，验卡 67.8%，**抢跑作废丢弃 1,326,891 基础 token（补计迟到用量后为 1,358,370 token）**——属离线推测抽取作废，与 SQL 多解释重放分属两件事。
- **下游建图统计口径严格分列**：
  - 同阶段 `G2 vs G0`（476 共同自动判分）：`194 vs 187`，**`+1.47 pp`（+24/-17，精确 McNemar `p=0.349`，未显著）**；
  - 跨阶段 `G2 vs R0`（v4 归因 474 同题配对）：`196 vs 171`，**`+5.27 pp`（+45/-20，`p=0.0026`）**——正向线索但混杂跨阶段提示块与采样方差，待补同阶段空卡/打乱卡消融。
- **可解性能力图与 Class-C 410 例归因（严格带口径）**：
  - 全 7 阶段共同有效 661 例中基线错 453 例：按 `纯日志 DM → Struct+规则 → 异步 Struct+DM` 互斥顺序，仅 **3/453（0.7%）** 归入 B2 结构化 DM 额外救回，**410/453（90.5%，去重 272 唯一题）** 全臂未解。
  - **分层 I（官方 `evidence_pages` 138 例 = FinMMDocR 123 + FinanceBench 15）**：按 v4 轨迹恢复口径（注意非 `source_refs_read` 严格整页口径，存在 60 字符截断边界），**120/138（87.0%）** 至少打开 1 张金页、**71/138（51.4%）** 全开；`FinanceBench` 15 例中有 5 例属长句实体判分假阴性；`FinMMDocR` `test-12` 暴露上游读图漏 2019 年数据。
  - **分层 II（`DocFinQA` 108 例，48 例无参考程序）**：可定位子集（`n=55` / 严格低碰撞 `n=39`）仅 `27.3% / 33.3%` 全命中操作数页，`54.5% / 61.5%` 零触达；零触达组 TF-IDF 回放 `60%–70%` 命中请求窗口但选错页。
  - **分层 III（`DABstep` 164 题次 = Search 78 + Prune 86，89 唯一题）**：**163/164（99.4%）** 读过 `manual.md` 费率段并调过代码，**124/164（75.6%）** 以 `hit_turn_limit` 结束（全体 410 例中撞上限 **280/410 = 68.3%**，其中 271 例吐 `</tool_call>` 泄漏——属重大工程混杂，下阶段首日须修复终轮协议）。

---

### 2.3 `12/10–12/13 OntologyBench` 多轮全量复跑与官方 T1 短板

- **截至 `2026-12-13 17:09 CST` 最新 `MORNING_SUMMARY.md` 核心配对表（全部为 `compact − compact_rand`，免费 4 端口 27B 求解）**：

| 阶段 / 队列 | 规模 | 扣罚前 (`Unpenalized`) | 裁定后 (`Adjudicated`) | 说明 |
| :--- | :---: | :---: | :---: | :--- |
| BI/FDA 首跑 212 · `codex-gpt` | 212 | `+0.00 pp` (p=1.0) | `+9.43 pp` (p=0.1381) | 95% CI 跨零 |
| BI/FDA 首跑 212 · `codex-deepseek` | 212 | `-3.30 pp` (p=0.5154) | `+5.66 pp` (p=0.3166) | 176 题前瞻子集 `-6.25 pp` |
| S5 KramaBench · `codex-gpt` | 99 | `-7.60 pp` (p=0.1875) | **`-18.46 pp` (p=0.03125)** | 交付失败率高；扣罚前不显著 |
| S8 KramaBench · `codex-deepseek` | 99 | `+6.07 pp` (p=0.625) | `+6.07 pp` (p=0.5) | 同上 |
| **S11 BI/FDA 单题重跑 · `deepseek`** | 212 | `+5.66 pp` (p=0.1116) | `+4.72 pp` (p=0.2179) | 817/848 可用 |
| **S13 全量 311 · `codex-deepseek`** | 311 | **`-4.47 pp`** (p=0.1928) | **`-2.86 pp`** (p=0.3674) | 1149/1244 可用；同批 BI/FDA 相对 S11 翻转 `-9.43 pp`；相对 `orig` 省 **20.20%** 输入 tok |
| **S14 全量 311 · `codex-gpt`** | 311 | **`-3.39 pp`** (p=0.08804) | **`-2.25 pp`** (p=0.3217) | 1188/1244 可用；相对 `orig` 省 **20.40%** 输入 tok |
| **S15 BI/FDA 211 · `claude-glm`** | 211 | `+4.27 pp` (p=0.3831) | `+2.84 pp` (p=0.5496) | 836/844 可用 |

- **802 对早期 BI/FDA 题目–臂间分歧轨迹核实（已按 12/11 Codex 审计修正）**：
  - 剔除 295 对 `Audit-Only Flip`（含不可达分支、本地 URL 字面量告警等，**不可统称“已确认路径违规”**），剩余 **507 对臂间分歧**（属分歧对照对数，非单臂全部错题占比）：`252/507` 涉及连表/粒度/作用域/指标、`148/507` 涉及格式/精度/命名/指令遵循（`bird296` 为纯 CSV 引号序列化问题，修引号即 0→1；`bird210` 为实体粒度 184→954 行；`bird219` 为布尔优先级/反选错误）。
  - **真实“扣留视图 / 解析失误”案例**：BI `120119190-2` 库存视图与 `254342705` 货币收入视图因重放出错被扣留；KramaBench `biomedical-hard-7` 无表头基因表将首行误读为列名致 **16 变 15**（原生 `header=None` 可恢复）。
- **官方论文（`arXiv:2612.10226`）T1 基准与速度参照**：
  - 最高 T1 宏平均：`Claude Code + Opus 5.5` **0.588**（Krama 0.250）、`Codex + GPT-6.1-sol` **0.571**（Krama **0.270**）、`Codex + DeepSeek` **0.508**、`OGDA + GPT` **0.303**；
  - KramaBench 薄弱项：`Parse 0.26–0.32`、`Semantic Join F1 0.11–0.15`、`Derived Metrics 0.00–0.18`、`Conditional Mapping 0.00`、`Relations/Hierarchy 0.13–0.14`；
  - 单单元平均建图耗时：`Codex+DeepSeek 4.6 min`、`Claude Code 6.8 min`、`Codex+GPT 11.1 min`、`OGDA+GPT 11.8 min`、`OGDA+DeepSeek 31.1 min`、`OGDA+GLM 54.8 min`。

---

## 三、12/13 `gpt-6.3-astra (max)` 深度审查结论与 `WitnessGraph` 方案全解

### 3.1 对现行 `FactoContract v2` 的体检与裁剪

- **v2 遗留资产保留**：类型化规则与粒度、参数可覆写解耦（`EvidenceState × ParamPolicy × ExposurePolicy`）、来源锚点与可重放见证、合法空值/0/空表保护、透明分层报告。
- **暂停开发（剥离为未来执行系统论文）**：完整在线多世界执行引擎 `FactoExec`、SQLite 复杂保语义切点物化、通用 SQL 等价证明、两阶段三根在线预算与复杂在线 DM。
- **直接影响建图设计的 `OntologyBench` 官方源码 4 项约束**：
  1. `eob_t2/agent_view.py` 会**剥离** `confidence / evidence / provenance / annotations` → 必须在建图发布时完成筛选，且官方三文件（Ossie + EOB）与增强可执行契约分开评测；
  2. `FDABench` / `RelBench` 为剥离外键元数据的 Parquet → 不能依赖 SQLite 系统表主外键；
  3. T1 对 Join 基数声明过严直接权重 `0`（过宽 `0.75`）；对 Derived Metrics / Conditional Mapping 仅按列锚点结构打分 → 需补充真实规则行为重放测试；
  4. `score_t1.py` 会缓存解析结果 → 不同建图版本必须隔离输出目录防缓存污染。

### 3.2 三条候选路线对比

| 路线 | 核心范式 | 好 / 快 / 便宜潜力 | 角色定位 |
| :--- | :--- | :---: | :--- |
| **A. `FactoContract-Build`** | 确定性画像 + 27B 抽语义 + 逐条数据反证 + 编译 | 高 / 高 / 高 | **必实现的强基线**（单做易被批像 OGDA/工程拼接） |
| **B. `LazyGraph`** | L0/L1 全量物理骨架 + L2 按需增量深化 + 反向依赖缓存 | 中高 / 极高 / 极高 | **吸收其增量缓存机制**（懒建图与 T1 无题评测冲突） |
| **C. `WitnessGraph`（唯一主推）** | **正负证据约束下的可执行语义子图合成 + 共享批量验证 + 跨库探针归纳** | **最高 / 高 / 高** | **VLDB / SIGMOD 唯一主推论文方案** |

### 3.3 主推方案 `WitnessGraph` 核心架构（6 模块）

- **问题定义**：给定冻结快照 $D_v$ 与合法伴随证据 $E_v$，在严格零问题泄露 $G_v \perp (Q_{\text{eval}}, Y_{\text{eval}}) \mid (D_v, E_v)$ 下，产出类型化属性超图 $G_v = (S_v, M_v, O_v, R_v, P_v, U_v)$，按**字典序分级目标**依次优化：
  $$\operatorname{lexmax}\bigl(Q_{\text{graph}},\;-Q_{\text{risk}},\;-T_{\text{build}},\;-C_{\text{build}}\bigr)$$
  （效率主指标采用“达到目标质量 $q$ 所需建图时间” $T_{\text{target}}(q) = \inf\{t: Q(G_t) \ge q\}$，天然对齐“好 > 快 > 便宜”。）

- **六大模块分工**：
  1. **`M1` 全量物理目录与多候选解析恢复（CPU，`$0`）**：`SourceRecall = 100%` 不可违反；区分 `VERIFIED_VIEW / PARTIAL_VIEW / AMBIGUOUS_VIEW / RAW_ONLY / UNREADABLE`；多候选读取器（分隔符/引号/多级表头/无表头首行保护/GPKG/CDF/PDF 区域）+ 同型大文件族模板复用。
  2. **`M2` 高召回候选关系与局部语义抽取（CPU + 免费 27B）**：值域倒排/MinHash/类型分桶召回连接候选；按低基数判别列 $Z$ 切分匹配增益 $\Delta(Z)$ 自动发现 **`Conditional Mapping`** 候选；从业务手册与财报提取可复用原子算子（`MatchField / MatchList / MatchInterval / AggregateAt / ApplyFormula / MergeMatches`）及财报 8 元操作数 $(e,m,t,s,v,x,u,a)$。
  3. **`M3` 正负证据约束的联合语义子图合成（第一研究贡献，CPU）**：
     - 不再逐边独立判断，而是对“数据源 → 粒度 → 连接+条件映射 → 业务谓词 → 公式”整段子图求解最小条件集合 $S \subseteq \mathcal{P}$：
       - **负见证 $N$**（冲突/不允许的重复）：至少一个冲突记录须被 $S$ 排除（$S \cap \bigcup_{u \in N} F(u) \ne \varnothing$）；
       - **正见证 $P$**（独立证据支持的合法匹配）：至少一条合法记录须被保留（$\exists u \in P: S \cap F(u) = \varnothing$），彻底防止靠过度加过滤误删合法数据得到“虚假 0 重复”。
     - 反例驱动迭代求解（CEGIS 风格）；对无法由 $(D_v, E_v)$ 唯一确定的业务约定（如无结算表时的多规则归并）如实保留 `underdetermined` 槽位与分歧见证。
  4. **`M4` 共享批量验证与无作废 DAG 并行（第二研究贡献，CPU + 4 端口 27B）**：
     - 将多个谓词对同一批候选记录的失败模式编成位掩码直方图 $H_g(F)$，按场景自适应选用**位图求交 / 子集 Zeta Transform 批量求和（$C_g(S) = \sum_{F \subseteq \overline{S}} H_g(F)$）/ 反例增量求解**，一次扫描验证成百上千种条件组合；
     - 按不可变输入哈希组织任务 DAG，只并行“依赖已定”或“所有候选共用”的任务，消除 `G4` 类推测作废；4 端口 27B 动态负载均衡。
  5. **`M5` 双重发布与依赖闭包编译（CPU）**：同一内部超图同步编译导出：① 官方标准 Ossie + EOB 三文件（`semantic_model / mapping / ontology.yaml`）；② 增强可执行契约（`operators.json` + 依赖闭包菜单 + `evidence_index` + `unresolved.jsonl`）。
  6. **`M6` 跨库通用探针归纳与增量更新（T3 泛化贡献）**：从 `train_feedback` 失败提取最小子图，将表名/列名/常量抽象为带类型变量的通用 `ProbeTemplate`，在其他数据库上用其**自身数据**独立重放验证后才发布修复，并设 `T3-0/1/2/3` 四组严格对照。

- **四级成本分层（建得便宜）**：`L0` 纯代码（`$0`）→ `L1/L2` 免费 4 端口 27B（承担 ≥90%–95% 模型 token，`$0`）→ `L3` 强模型（首周 **0 调用**，后续仅按信息价值 $V_i = P_i \times I_i \times R_i$ 测试 0%/1%/3%/5% 升级预算），严格分报实际现金、统一等价成本和算力耗时三本账。

### 3.4 Antigravity 补充的两项落地预警（开工前必盯）

1. **自动正证据（Positive Witness）覆盖率风险**：无题离线场景中很多表天生允许 0 命中（如 DABstep 44.3% 交易为 0 命中）。须在第一周 Day 3 直接实测真实湖上“不靠人工标注能自动抽到多少可靠正证据”；若覆盖不足，及时降级为“相对宽松连接的覆盖率下界 + 文档全覆盖条款”软约束，绝不强假设所有实体必匹配。
2. **首周范围收缩**：不要第一周同时铺 4 基准 6 模块，先锁死**两个最硬靶点**出关键对比数据：
   - **靶点 1**：`OntologyBench` **16 湖**（4 BI + 3 FDA + 3 Rel + 全部 6 Krama），同模型（免费 27B）对比 `B0 物理骨架` / `27B Coding Agent` / `Route A 逐条反证` / `WitnessGraph 正负联合+共享验证`，测 T1 11 项、Join 精度/召回、墙钟耗时与扫描削减；
   - **靶点 2**：`DABstep Batch 2` **100 题**（统一 10 轮，先修终轮 `</tool_call>` 协议），验证独立原子算子 + 依赖闭包对比 `EvoOntology` 与单跳文本的净增益。
   - 通过后再扩全量 109 湖、T2/T3 与 `FinMMDocR`。

---

## 四、下阶段最小可行性验证计划（12/14–12/20）与 Go / Pivot / Stop 门槛

- **Day 1**：冻结 16 湖 + DABstep B2 清单 `experiment_manifest.json`；用官方已有 12 套 T1 产物跑分项错误矩阵；修复 `decision_hooks.py` 终轮 `</tool_call>` 泄漏并隔离新代码目录 `witnessgraph/`（不动遗留底座与 `external/`）。
- **Day 2**：实现 `M1` 全量不可删源目录 + CSV/Excel/Parquet 多候选解析（含首行防误吞）+ 物理画像 + 最小合法 Ossie 导出（门槛：`SourceRecall = 100%`，0 静默删源）。
- **Day 3**：实现 `M3/M4` 正负见证最小条件求解 + 谓词位图与共享验证，在真实 16 湖实测自动正证据覆盖率，并与逐条验证 `Route A` 对比。
- **Day 4**：实现通用判别列 `Conditional Mapping` + DABstep 独立原子算子与依赖闭包（严禁按数据集名/题号写特判）。
- **Day 5–6**：免费 4 端口 27B 并行跑齐 16 湖 T1 + 冻结 T2 小样本 + DABstep B2 100 题（先冻结图哈希，再交下游求解器）。
- **Day 7**：完成三项核心消融（**逐条 vs 联合、仅负证据 vs 正负证据、独立 vs 共享验证**）并按硬门槛拍板：
  - **Go 信号**：`SourceRecall=100%`、0 静默删源、0 重放冲突；T1 相对同模型 Route-A `≥ +0.03`、KramaBench `≥ 0.30`、语义 Join 精度 `≥ 0.85`（召回降幅 ≤ 5 pp）；DABstep B2 同协议相对 Evo 净增 `≥ 8` 题；相对同资源 27B Coding Agent 建图提速 `≥ 1.5×`（正式目标 `≥ 3×`）、重复扫描削减 `≥ 30%`（正式 `≥ 60%`）、强模型调用 `0`。
  - **Stop 门槛**：同候选同预算下联合验证反复不优于逐条验证；高精度仅靠删难湖/拒答获得；自动正负见证离不开人工标注；或仅涨 T1 结构分而真实规则行为与下游持续无改善 → 立即停止重立项。

---

## 五、完整本地与远端资源池（截至 2026-12-13 17:15 实测）

> **安全声明**：本文档不含任何明文 API Key 或密码；全部密钥隔离存于本地 `.env` 与远端 `chmod 600` 文件中。

### 5.1 算力、模型、Codex 与网络资源池

| 资源项 | 地址 / 路径 | 型号 / 当前状态 | 用途与注意事项 |
| :--- | :--- | :--- | :--- |
| **远端开发服务器 `aizoo`** | `ssh aizoo@10.102.37.115` | `/data/workspace`（`/dev/sdb`, 4.0T）：**剩余 258 GB**（94% 已用）；`/`（294G）：剩余 75 GB | `decision_eval_20261208` 占 `7.4G`、`ontologybench_followup` 占 `25G`；**务必把 `TMPDIR`/`HF_HOME`/`PIP_CACHE_DIR`/`npm_config_cache` 全放 `/data/workspace/yanmy/` 下，勿写 `/` 或 `/home`** |
| **免费 4 端口 27B 集群（主力）** | `http://39.91.171.48:61005..61008/v1` | 4 端口同款 `/data/Qwen3.8-27B`（`131k` 上下文，原生多模态，**`$0`**） | 绕过 Clash 直连；Bearer Key 存于 `aizoo:/data/workspace/yanmy/decision_eval_20261208/.llm_backends.json`（`chmod 600`） |
| **本地 LB & 当前后台 `tmux`** | `aizoo` 上 `tmux ls` | 当前后台运行：`ob_qwen_lb`、`ob_overnight_queue`（正跑 `S17`）、`codex_overnight_supervisor`、`ob_overnight_reports` | **注意**：若下周启动大规模 27B 建图实验，需先确认是否要停掉旧 `ob_overnight_queue` 释放 4 端口吞吐（未经用户指示不擅自 kill） |
| **新版隔离 Codex CLI（解锁 6.3-astra）** | `/data/workspace/yanmy/ontologybench_followup/codex_0177/node_modules/.bin/codex` | **`codex-cli 0.177.4`**；支持 **`gpt-6.3-astra`**（`low/medium/high/xhigh/max/ultra/persistent`）与 `gpt-6.2-sol/astra` | **调用须加 `--disable responses_websockets --disable responses_websockets_v2`** 并配 `HTTP_PROXY=http://127.0.0.1:17890`；当前 7 天周额度仅用 **23%**（剩余 **77%**，Credits `25,568.21`，另有 1 张免费 Full reset 券有效至 12/26）；原装 `/home/aizoo/.local/bin/codex` 保持 `0.174.0` 未动 |
| **Google Gemini Decision Model** | `https://generativelanguage.googleapis.com/v1beta/decisions` | `gemini-decision-1`（`$0.10/1M` 输入，`$0` 输出） | 需经 `aizoo` Clash 代理 `17890`；Key 在 `.env` |
| **代理与 HF 镜像** | Clash `http://127.0.0.1:17890`；HF `https://hf-mirror.com` | 稳定可用（勿用 `17895`） | 拉 `hf-mirror.com` 时 `unset HTTP_PROXY HTTPS_PROXY` + `HF_HUB_DISABLE_XET=1` |
| **⛔ `aizoo` 本机双 4090** | `aizoo:18045` (`schemarecovery-qwen4-vllm`) | 组内其他任务使用 | **绝对红线：严禁调用、重启或占用** |

### 5.2 本地与远端核心文档及代码索引

- **12/13 最新审查与转向文档（本地 `d:\semantic_layer\reports\`）**：
  - `gpt-6.3-astra (max)` 100 KB 完整审查与 `WitnessGraph` 方案：[codex_63astra_max_review_20261213.md](file:///d:/semantic_layer/reports/codex_63astra_max_review_20261213.md)
  - 本文档：[handoff_witnessgraph_pivot_and_resource_pool_20261213.md](file:///d:/semantic_layer/reports/handoff_witnessgraph_pivot_and_resource_pool_20261213.md)
- **12/11 定稿与纠偏文档**：
  - 五条因果链 Codex 独立事实核查：[codex_audit_5_causal_claims_20261211.md](file:///d:/semantic_layer/reports/codex_audit_5_causal_claims_20261211.md)
  - 旧 `FactoContract v2` 规范与组会 PPT：[method_spec_final_v2_20261211.md](file:///d:/semantic_layer/reports/method_spec_final_v2_20261211.md) · [weekly_report_and_factocontract_proposal_20261211.md](file:///d:/semantic_layer/reports/weekly_report_and_factocontract_proposal_20261211.md) · [weekly_report_factocontract_20261211.pptx](file:///d:/semantic_layer/reports/weekly_report_factocontract_20261211.pptx)
- **历史一手实证文档与数据**：
  - 12/06 DABstep 200 题 & KramaBench 诊断：[handoff_direction2_data_diagnosis_and_resource_pool_20261206.md](file:///d:/semantic_layer/reports/handoff_direction2_data_diagnosis_and_resource_pool_20261206.md) · [dual_survey_synthesis_and_topic_decision_20261206.md](file:///d:/semantic_layer/reports/dual_survey_synthesis_and_topic_decision_20261206.md)
  - 12/10 Tier 2 三过程交接 & Class-C 410 例归因 v4：[handoff_decision_3proc_tier2_complete_20261210.md](file:///d:/semantic_layer/reports/handoff_decision_3proc_tier2_complete_20261210.md) · [tier2_class_c_offline_attribution_20261210.md](file:///d:/semantic_layer/reports/tier2_class_c_offline_attribution_20261210.md)
  - 本地 Tier 2 汇总与归因产物：`d:\semantic_layer\runs\decision_3proc_v3_20261207_tier2\`
  - 本地核心评测代码：`d:\semantic_layer\dabstep_eval\{benchmark_io.py, decision_hooks.py, gemini_decision.py, prepare_benchmarks.py, run_decision_eval.py}`（59/59 单测通过）
- **远端 `aizoo` 核心目录**：
  - `OntologyBench` 官方代码、盲湖、12 套预测本体与 12/13 最新晨报：`aizoo:/data/workspace/yanmy/ontologybench_followup/`（含 `OntologyBench/`、`overnight_reports/MORNING_SUMMARY.md`、`codex_0177/`、`review_63astra_20261213/`）
  - Tier 2 原始轨迹与 25,530 页免费读图缓存：`aizoo:/data/workspace/yanmy/decision_eval_20261208/`

### 5.3 六条绝对红线（任何新对话与脚本必须无条件遵守）

1. 🔒 **严禁触碰封存盲测集**：`d:\semantic_layer\data\dabstep\tasks\heldout_195_frozen.jsonl` 全程零读取、零挂载、零开发查看。
2. ⛔ **严禁占用本机双 4090**：绝不调用、重启或修改 `aizoo:18045`（`schemarecovery-qwen4-vllm`）。
3. 💾 **严禁写 `/` 或 `/home` 爆盘**：所有缓存、临时目录、虚拟环境、npm/pip 包一律放在 `/data/workspace/yanmy/` 下（注意 `/data/workspace` 剩余 258 GB，大批量中间文件及时清理）。
4. 🛡️ **只读保护**：不改遗留底座（`llm.py / sandbox.py / agents.py / scorer.py`）、不改 `external/`、不改 `aizoo` 共享路由 `18080`、不写 `/home/aizoo/.codex/AGENTS.md`（用户明确要求不要自定义 agent）。
5. 🔑 **密钥安全**：绝不在日志、报告、Git 中泄露 `.env` 或 `.llm_backends.json` 的任何密钥。
6. 💰 **Codex 额度守卫**：主研发与大样本验证用免费 4 端口 27B，Codex 周额度消耗硬上限 **35%**（当前已用 **23%**，务必留足余量）。
