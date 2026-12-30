# 项目交接文档：`WitnessGraph` 全量基线摸底完成、深度误差归因与算法设计衔接总账（2026-12-15）

> **交接日期**：2026-12-15 00:35 CST  
> **接替前序交接**：[handoff_witnessgraph_pivot_and_resource_pool_20261213.md](file:///d:/semantic_layer/reports/handoff_witnessgraph_pivot_and_resource_pool_20261213.md)（12/13） · [handoff_decision_3proc_tier2_complete_20261210.md](file:///d:/semantic_layer/reports/handoff_decision_3proc_tier2_complete_20261210.md)（12/10） · [handoff_direction2_data_diagnosis_and_resource_pool_20261206.md](file:///d:/semantic_layer/reports/handoff_direction2_data_diagnosis_and_resource_pool_20261206.md)（12/06）  
> **核心定位**：完整沉淀截至 **2026-12-15** 的三大正交基准 × 三大 SOTA 建图基线全量实测总账（**1,271 / 1,271 项**，统一免费 `Qwen3.8-27B`）、**`gpt-6.3-astra (max, --search)`** 105 KB 法医级误差归因结论、现有两代算法设计资产（`FactoContract v2` → `WitnessGraph M1–M6`）与最新补丁缺口、本地/远端全部代码报告论文资产清单、实时资源池与六条绝对红线。**新对话读完本文档即可无缝启动 `WitnessGraph v1` 规格定稿与代码实现。**

---

## 一、一页速览（当前进度与直接下一步）

1. **研究目标与优先级（已锁定）**：
   $$\text{建图建得好（第一优先级）} > \text{建得快（第二优先级）} > \text{建得便宜（第三优先级）}$$
   主攻 **VLDB / SIGMOD Research Track**，聚焦于**异构数据湖、多表关系库与业务文档的可执行语义图自动构建**。
2. **截至 2026-12-15 已完成的三大里程碑**：
   - **里程碑 1（12/13）**：完成重心转向，从偏在线执行的 `FactoContract v2` 转向离线/增量高质量建图方案 **`WitnessGraph`（`M1–M6`）**。
   - **里程碑 2（12/13–12/14）**：搭完三大正交基准统一评测底座（`baselines_eval/`，通过 Codex 严格审查与 36/36 回归测试），在统一免费 `Qwen3.8-27B` 上 **100% 跑完 `1,271 / 1,271` 项基线实测**（DABstep Open-200 `800` + Burr-58 `174` + OntologyBench T1 99 湖 `297`），全部成绩与离线产物已同步回本地并**彻底关停远端轮询与队列（`0` 残留进程）**。
   - **里程碑 3（12/14 晚）**：由 `gpt-6.3-astra (max, --search)` 产出 105 KB 全量误差归因与失败分类报告（[codex_63astramax_error_attribution_20261214.md](file:///d:/semantic_layer/reports/codex_63astramax_error_attribution_20261214.md)），严格用反事实重放剥离了 **Layer A（工程/格式损耗）** 与 **Layer B（算法本质缺陷）**，锁定了 8 类错误（`A0–A1, B1–B6`）、4 项底座卫生（`S1–S4`）与 3 大顶会级核心算法创新。
3. **当前所处关键节点（坦诚边界）**：
   - 纸面理论方案（12/13 `WitnessGraph M1–M6`）和量化诊断靶点（12/14 归因）都已齐备，但 **`d:\semantic_layer\witnessgraph\` 目录尚未创建，核心建图代码尚未开始编写，暂无真实数据湖实测成绩**。
   - **直接下一步**：将 12/13 `WitnessGraph` 架构与 12/14 归因新增需求（Burr 关系/隐式类、OB 物理分片合并/复合键、DABstep 可执行 `MetricContract` 与依赖闭环计划）合并收口为可落地的 **`WitnessGraph v1` 工程规格**，然后按 **`E0（强类型编译器基线）→ E1–E5`** 迭代实现并在三大基准上实测拉升。

---

## 二、三大正交基准 × 三大 27B 基线全量实测总账（1,271 / 1,271 定稿）

### 2.1 评测对象与公平协议

- **统一底座模型**：免费 4 端口 `Qwen3.8-27B`（`qwen3.8-27b-fp8`，`131k` 上下文，经 `nothink_proxy` 强制关闭思考 `enable_thinking=False`，经本地 LB `127.0.0.1:18188/v1` 分发）。
- **四组评测臂简称**：
  - **C (`coding_agent_27b`)**：Claude Code 风格编程 Agent 建图；
  - **O (`ogda_27b`)**：OGDA 数据探测与结构归纳；
  - **E (`evo_coldstart_27b`)**：合成 workload（1–12 个公开零泄露合成问题）驱动的 EvoOntology 冷启动；
  - **D (`direct_py`)**：仅 DABstep 使用的无预构建语义层直接分析对照。
- **反泄露与隔离保证**：DABstep 严守 `Open-200`（`stratified_100` + `stratified_100_batch2_diverse`，`heldout_195_frozen.jsonl` 全程零触碰），仅挂载 7 个公开白名单文件；Burr 使用不透明湖名隔离模式标签；OB 使用官方脱敏湖与官方 `score_t1.py` / `score_report_11metrics.py`。

### 2.2 三大基准定稿总榜

| 基准 | 评测口径 | `C · Coding Agent` | `O · OGDA` | `E · EvoOntology` | `D · direct_py` |
|---|---|---:|---:|---:|---:|
| **DABstep Open-200** | Official / Audited-Ext (`200/200`) | `38.00%` (76) / `37.50%` (75) | `28.00%` (56) / `27.50%` (55) | **`41.00%`** (82) / **`41.50%`** (83) | `27.50%` (55) / `28.50%` (57) |
| **Burr (SIGMOD 2026)** | Micro-54 Mapping Macro F1 (`C / R / A`) | `0.6014` (`68.4 / 51.4 / 60.6`) | **`0.7192`** (`77.5 / 56.2 / 82.1`) | `0.5214` (`52.3 / 38.4 / 65.7`) | — |
| **Burr (SIGMOD 2026)** | Real-World 4 库 Mapping Macro F1 (`C / R / A`) | `0.1371` (`18.2 / 10.0 / 13.0`) | **`0.1666`** (`20.2 / 14.7 / 15.0`) | `0.1015` (`16.8 / 5.2 / 8.5`) | — |
| **Burr Real 4 库明细** | `ISWC / RBA / Mondial / NPD` Macro F1 | `.549 / .000 / .000 / .000` | `.530 / .103 / .033 / .000` | `.267 / .139 / .000 / .000` | — |
| **OntologyBench T1 (99 湖)** | **Main Objective** (`S / M / O`，子集等权) | `0.212` (`0.230 / 0.239 / 0.167`) | `0.204` (`0.218 / 0.332 / 0.061`) | **`0.226`** (`0.302 / 0.305 / 0.070`) | — |
| **OntologyBench T1 (99 湖)** | Ok-Only Objective（有效完成数） | **`0.377`** (`46 / 99`) | `0.242` (`72 / 99`) | `0.230` (**`97 / 99`**) | — |
| **OntologyBench T1 (99 湖)** | BI-Bench (83) / FDA (10) / Krama (6) | `0.251 / 0.378 / 0.007` | `0.228 / 0.351 / 0.031` | **`0.284`** / `0.341` / **`0.052`** | — |

#### OB-99 官方 11 项核心指标明细（Main View，非 `ok` 计 `0`，三子集等权）

| 基线 | `parse` | `grain_lenient` | `join_sem_f1` | `attr_sem` | `metrics` | `col_binding` | `concept_match` | `cond_map` | `relations` | `hierarchy` | `constraints` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `C · coding_agent_27b` | `0.084` | `0.303` | `0.240` | **`0.203`** | `0.045` | `0.279` | `0.296` | `0.000` | **`0.222`** | **`0.153`** | **`0.125`** |
| `O · ogda_27b` | `0.230` | `0.352` | **`0.319`** | `0.000` | `0.000` | **`0.425`** | `0.364` | `0.000` | `0.180` | `0.000` | `0.000` |
| `E · evo_coldstart_27b` | **`0.438`** | **`0.549`** | `0.314` | `0.000` | **`0.180`** | `0.315` | **`0.388`** | **`0.017`** | `0.200` | `0.000` | `0.000` |

### 2.3 精确失分账：Layer A（工程交付损耗）vs Layer B（有效图算法残差）

恒等式（100 分制）：$$100 = \text{主分} + L_A + L_B$$（其中 $\Delta_{\mathrm{ok}}$ 为用同来源成功均值填补失败样本的工程折损估计，避免把 $L_A$ 误读为可净增分数）。

| 基准 | 方法 | 有效数 | 主分 | 有效分 | $\Delta_{\mathrm{ok}}$ | **Layer A（工程/格式）** | **Layer B（算法残差）** |
|---|---|---:|---:|---:|---:|---:|---:|
| OB-99 | C | 46/99 | 21.20 | 37.74 | 16.54 | **55.85** | 22.95 |
| OB-99 | O | 72/99 | 20.35 | 24.15 | 3.80 | 21.15 | **58.49** |
| OB-99 | E | 97/99 | 22.58 | 23.04 | 0.46 | 5.96 | **71.46** |
| Burr micro | C | 42/54 | 60.14 | 77.32 | 17.18 | 22.22 | 17.64 |
| Burr micro | O | 54/54 | 71.92 | 71.92 | 0.00 | 0.00 | 28.08 |
| Burr micro | E | 41/54 | 52.14 | 68.67 | 16.53 | 24.07 | 23.79 |
| Burr real | C | 1/4 | 13.72 | 54.86 | 41.15 | 75.00 | 11.29 |
| Burr real | O | 3/4 | 16.66 | 22.21 | 5.55 | 25.00 | 58.35 |
| Burr real | E | 2/4 | 10.15 | 20.29 | 10.15 | 50.00 | 39.86 |

---

## 三、12/14 深度误差归因核心结论（算法设计直接靶点）

完整分析见 [codex_63astramax_error_attribution_20261214.md](file:///d:/semantic_layer/reports/codex_63astramax_error_attribution_20261214.md) 与热图 [burr_pr.png](file:///d:/semantic_layer/reports/witnessgraph_baselines_20261214/error_attribution/burr_pr.png)。

### 3.1 四大颠覆性实证发现

1. **OB-99：有效图质量 C 碾压 O/E `+20 分`，但 C 随列数增长交付崩盘；O/E 死在算法结构与形式化断层**
   - 在三家共同成功的 **42 个湖**（BI 35 + FDA 7）上：**C = `0.5366` ≫ O = `0.3374` ≈ E = `0.3406`**（95% Bootstrap CI `[+0.15, +0.25]`）。
   - **C 的交付崩盘**：`≤ 36` 列成功率 `73.1%`（19/26），`> 133` 列骤降至 **`8.7%`（2/23）**（26 次审计拒收含 16 次 `/tmp`、18 次超时、5 次无输出、4 次 YAML 格式错；37 个失败运行其实有价值 `+10.19 pp` 的半成品分）。
   - **O 的核心死因**：① **预算掐断丢成果**——72/99 湖撞 1M token 上限，23 湖产出 `datasets=0` 白丢 **1,097 条已接受结论**；② **假边泛滥**——42 共同湖 Join Precision 仅 **`43.21%`**（E `93.08%`，C `84.40%`），如 `101248502` 吐 79 条边含 **77 条假边**；③ 5 项原生零分丢 `31.40` 加权分。*(附带发现 OB 官方评分脚本抽样 bug：在 `astronomy` 抽样 3,000 列时给 O 虚增 37,755 条 E03 计数。)*
   - **E 的形式化断层**：`1,293` 条原生约束含 **`0` 条显式 SQL**，导出 `223/223` 约束锚点全语法无效；`150` 条层级命中 `0/44`；哪怕修掉转换器对“表名带空格”的正则 bug，也仅涨 `+0.92 pp`。
   - **三家共死的 4 个前沿共性难点**：复合键全灭（`superstore` `(Customer ID, Region)` 三家 `0/8`）、非等值连接全 `0`、条件映射极低（C/O `0`，E `0.017`，连前沿模型 Opus 5.5/GPT-6.1-sol 也仅 `0.107/0.130`）、海量分片湖未做物理→逻辑表归并（`astronomy` **1,538 文件 / 42,387 列 → 22 逻辑表**）。
2. **Burr-58：OGDA 领先 C `+11.8 pp` 几乎全是 XML 数据类型格式假象 + 空集满分陷阱**
   - **反事实重放 #1（零语义修改，仅规范 C 的 XSD datatype IRI）**：C micro 从 **`0.6014 → 0.7180`（`+11.66 pp`）**，与 O（`0.7192`）统计打平（差 `-0.0012`）；C real-world 从 **`0.1372 → 0.2996`（`+16.24 pp`）**，直接救活 `Mondial`（`0 → 0.5018`）与 `RBA`（`0 → 0.1479`）！
   - **反事实重放 #2（给 E 的裸 SQL 谓词补表名前缀）**：救活 4/13 无效预测（`+3.56 pp`，如 `scenario_e/paper` `0 → 0.9020`）。
   - **空集满分陷阱**：17/54 微场景无标准关系（空预测即 `1.0`）；在**真正有关系的 37 个场景**上，**C（`0.4524` / 有效内 `0.5772`）反超 O（`0.3874`，20/37 零分）与 E（`0.2905`）**；三家有效输出头号丢分项全是 **Relation**（N:M 桥表 vs 实体化、单表多类 `library` 误加 Join、布尔列变关系 `beverages`、自连接 `boss_employee`、垂直分表继承主键错配）。
   - **Real-World 4 库分属 4 种死因**：`ISWC`（角色/关系精度）；`RBA`（仅 7 表 168 列 0 PK/FK 却含 **58 隐式业务类 + 33 条件映射**，纯算法绝杀，三家召回 `6.9–8.6%`，同文献 Hamilton/GPT-5）；`Mondial`（C 修格式后 `0.5018`，O 预算截断，E 提交饥饿）；`NPD`（70 表 974 列纯规模墙，但文献 Hamilton 靠分治达 `.82/.76/.47`）。
3. **DABstep Open-200：E 的 `+13–14 pp` 优势 100% 在 Hard 手续费题，但三家均缺“可执行业务契约”**
   - Easy 题 E 甚至微落后 D（`-4`）与 O（`-2`）；Hard 题 E 净胜 O/D 各 **`+30` 题**（任务级 McNemar `p=0.00013 / 0.00022`，按 9 任务族聚类 `p=0.125 / 0.250`）。
   - 胜因在于**目录可见度与执行稳定性**：E 返回中位数 **`24,615` 字符**密集上下文（C/O 仅 ~`3,060`），在 `41/41` 静态通配题与 `57/57` 交易联结题 100% 透出 `[]` 空数组通配规则（O `0/41` & `0/57`，C `13/41` & `2/57`），且更多使用 Python（`843` vs SQL `254`）、工具错最少（`38` vs `64/87/84`），代价为 prompt token `+44.5%`。
   - **最大算法空间——57 题可执行契约消融**：真实数据 1,000 条费率含 **998 条 `null` 通配、792 条 `[]` 空数组通配**，138,236 笔交易含 **42,061 笔多规则匹配（最多 9 条）**。依据公开手册与数据的 4 步严谨可执行契约复现 **`57 / 57`**（原始 C/O/E/D 仅 **`10 / 8 / 19 / 11`**，`total_fees` 23 题全军覆没 **`0 / 23`**！）。单规则消融：丢 `[]` 通配 → `1/57`；用 E 字面关系 → `1/57`；漏 ACI → `2/57`；欺诈率分母错用笔数代替金额 → 60 商户月错 45 个分档（`37/57`，即 E 在 `Task 17/18` 错因）；多规则取均值代替求和 → `0/23`。
   - **离线图硬伤 & 96 题三图共错**：C 标 `nl_only=true` 且断言单规则；O 把数组当标量 Join；E 内部自相矛盾且纯散文导致同文不同解（`Task 1275` ✓ vs `1280/1531` ✗）。96 共错题中 63 题撞轮数上限（41 最难多跳题 164/164 全撞上限），**25 题零报错正常结束仍算错**；另含聚合算子歧义（10 题 `MAX` vs `SUM`）与 12 题 ACI 协议歧义。

### 3.2 统一 8 类错误分类学与定位分界

| 类别 | 名称 | 归属 | 核心代表问题 |
|---|---|---|---|
| **A0** | Execution / Commit | 工程底座 | 审计拒收(`/tmp`)、1800s 超时、131K 上下文爆表、1M 预算归零提交饥饿 |
| **A1** | Representation / Compilation | 工程底座 | YAML 转义、XSD datatype IRI、裸 SQL 谓词、表名空格转换器漏匹配 |
| **B1** | Physical Grounding & Grain | 核心算法 | 无表头/脏数据解析、海量分片文件归并为逻辑表(`astronomy`)、唯一键 vs 业务键 |
| **B2** | Relational Topology | 核心算法 | 复合键(`superstore`)、N:M 桥表 vs 实体类、假边/基数错误、0% 非等值连接 |
| **B3** | Entity Identity & Column Binding | 核心算法 | 单表多类(`library`)、多表同实体、列角色绑定 |
| **B4** | Conditional & Hierarchy Modeling | 核心算法 | 条件映射(`RBA` 58 类 / `scenario_e`)、垂直分表继承主键共享 |
| **B5** | Executable Semantic Contracts | 核心算法 | 指标公式/分母、单位/代码表、`null`/`[]` 通配、区间分档、多规则基数与约束一致性 |
| **B6** | Analytical Composition & Execution | 核心+系统 | 多跳聚合、自然月窗口、聚合算子消歧、依赖闭环执行稳定性 |

---

## 四、现有算法设计资产全盘点（已有蓝图 vs 待融合收口）

### 4.1 已有两代设计文档

1. **第一代（12/11，已裁剪降级）：`FactoContract v2`**
   - 文档：[method_spec_final_v2_20261211.md](file:///d:/semantic_layer/reports/method_spec_final_v2_20261211.md) · 通俗版 [method_v2_plain_chinese_audited_20261211.md](file:///d:/semantic_layer/reports/method_v2_plain_chinese_audited_20261211.md)
   - **保留资产**：类型化规则与粒度、参数可覆写解耦（`EvidenceState × ParamPolicy × ExposurePolicy`）、来源锚点与可重放见证、合法空值/0/空表保护。
   - **已暂停（剥离出本论文）**：重型在线多世界执行引擎 `FactoExec`、SQLite 复杂切点物化、静态压缩主叙事（OB 311 题已证 `compact vs compact_rand` 为负）、复杂在线 DM。
2. **第二代（12/13，当前主推理论骨架）：`WitnessGraph` 6 模块方案**
   - 完整 100 KB 设计书：[codex_63astra_max_review_20261213.md](file:///d:/semantic_layer/reports/codex_63astra_max_review_20261213.md)（速览见 [handoff_witnessgraph_pivot_and_resource_pool_20261213.md](file:///d:/semantic_layer/reports/handoff_witnessgraph_pivot_and_resource_pool_20261213.md#L127-L168)）
   - 含形式化问题定义、分级字典序目标 $\operatorname{lexmax}(Q_{\text{graph}}, -Q_{\text{risk}}, -T_{\text{build}}, -C_{\text{build}})$、类型化属性超图 Contract IR、**`M1–M6` 六模块**（多候选物理恢复 `M1` → 高召回候选发现与判别列条件映射 `M2` → **正负见证最小条件联合合成 `M3`** → **位掩码直方图/Zeta Transform 共享批量验证与无作废 DAG 并行 `M4`** → 双重发布 `M5` → 跨库通用探针归纳 `M6`）及四级成本分层（`L0` 代码 → `L1/L2` 免费 27B 承担 ≥90% → `L3` 按需升级）。
   - **已知提前预警风险**：离线无题建图时，自动抽取“正见证（Positive Witness）”的覆盖率风险（例如 DABstep 44.3% 交易合法 0 命中），早期实现需在真实湖实测覆盖率，必要时降级为“相对宽松连接的覆盖率下界 + 文档全覆盖条款”软约束。

### 4.2 融合 12/13 蓝图 + 12/14 归因 → `WitnessGraph v1` 落地架构

下一步收口为工程规格时，严格区分**底座卫生**与**三大顶会核心创新**：

- **底座卫生 `S1–S4`（彻底清零 Layer A，不冒充核心算法创新）**：
  - `S1` 强类型中间表示（Typed IR）+ 确定性编译导出器（同步输出合规 Ossie/EOB YAML、带完整 XSD IRI 的 Burr RDF/Turtle、带表前缀的 SQL 谓词与可执行 JSON）；
  - `S2` 增量合法提交（每步维护可验证快照，绝不允许耗尽预算归零）；
  - `S3` 分片归并与预算/分区感知调度（先识别同构文件族归并为逻辑表，大 schema 分治建模以打通 `NPD` / `Mondial` / `astronomy`）；
  - `S4` 全链路可观测审计（严格项目内沙箱路径，完整记录 token/耗时/验证日志）。
- **三大可发 VLDB/SIGMOD 的核心算法创新（直击 Layer B 与前沿痛点）**：
  1. **核心创新 1 · Witness-Guided Joint Structural Induction（攻克 `B1–B4`）**：用 5 类数据见证（**Uniqueness / Inclusion / Multiplicity / Role / Counterexample**）联合求解竞争结构假设——统一解决复合主键/外键、桥表折叠 vs 实体化、单表多类、条件映射（如 `RBA` 隐式类）、继承共享键与高精确率 Join 拓扑（将 12/13 `M1–M4` 升级覆盖 Burr 与 OB 全结构模式）。
  2. **核心创新 2 · Executable Semantic Contracts（攻克 `B5`）**：将指标定义、单位、代码表、通配符（`ANY_NULL` / `ANY_EMPTY_COLLECTION`）、成员/区间谓词（`MEMBER_OF` / `RANGE_CONTAINS`）、时间窗口（`NATURAL_MONTH`）、多规则叠加语义（`ALL_MATCHES` / `SUM_OVER_MATCHES`）与业务约束编译为**有类型、共享同一定义、可在真实数据上自动反证与一致性校验的可执行契约**（`MetricContract` / `RelationContract`）。
  3. **核心创新 3 · Dependency-Closed Analytical Execution（攻克 `B6`）**：下游分析检索不再塞回 24 KB 散文碎片，而是按问题返回**依赖闭合的计算计划与阶段可验证契约包**（含输入列、可执行算子、预期粒度 grain、中间校验与纠错分支），根治“同文不同解”与 164/164 多跳触顶。

### 4.3 面向顶会的 `E0–E6` 递进实验矩阵与评测硬规范

| 实验组 | 保持不变 | 唯一核心变量 | 验证问题 |
|---|---|---|---|
| **E0** Compilation control | 基线图对象 | Typed 确定性编译器 (`S1–S4`) | 隔离并剥离全部工程/格式噪声 |
| **E1** Structural witness | 模型、预算、编译器 | 复合键/包含/基数联合见证 | Join Precision/Recall 与 Burr Relation 提升 |
| **E2** Identity induction | 物理候选集 | 跨表/单表实体身份联合选择 | 攻克 `RBA` 类召回与 `normalized` / `library` |
| **E3** Conditional induction | 实体与连接 | 判别列条件映射与继承覆盖验证 | 恢复非平凡条件映射（OB + Burr `scenario_e` / `RBA`） |
| **E4** Executable contracts | 文档与物理字段 | 可执行 `MetricContract` 归纳与一致性校验 | OB 约束/指标 + DABstep 静态通配与 57 题突破 |
| **E5** Dependency closure | 同一语义图 | 依赖闭环检索与阶段可验执行计划 | 降低 DABstep 96 共错与多跳触顶率 |
| **E6** Frontier control | 同协议、同预算 | 模型骨干对照 | 分离模型容量与算法机制各自贡献 |

**必守评测规范**：① 全分母与 Valid-Only 同报；② 报告共同有效 Paired Subset；③ 报告原生模型、导出模型及字段保留率；④ Burr 同报含空集与 37 题 Gold-Positive 关系分；⑤ DABstep 同报任务级与 9 任务族级配对检验；⑥ 保持下游 solver token、轮数与检索体积可比；⑦ 已查看公开题仅用于诊断与开发回归，独立泛化必须用新湖或封存盲测（最终定稿前严禁触碰 `heldout_195_frozen.jsonl`）。

---

## 五、完整现有资产清单（本地 + 远端 `aizoo`）

### 5.1 核心文档与报告（`d:\semantic_layer\reports\`）

- **🔥 必读三件套**：
  1. 本交接总账：[handoff_witnessgraph_baselines_and_design_20261215.md](file:///d:/semantic_layer/reports/handoff_witnessgraph_baselines_and_design_20261215.md)
  2. 12/14 105 KB 全量误差归因（`gpt-6.3-astra max`）：[codex_63astramax_error_attribution_20261214.md](file:///d:/semantic_layer/reports/codex_63astramax_error_attribution_20261214.md)
  3. 12/13 100 KB `WitnessGraph` 完整架构设计书（`gpt-6.3-astra max`）：[codex_63astra_max_review_20261213.md](file:///d:/semantic_layer/reports/codex_63astra_max_review_20261213.md)
- **12/14 全量基线结果与复算包（[witnessgraph_baselines_20261214/](file:///d:/semantic_layer/reports/witnessgraph_baselines_20261214)）**：
  - 汇总 JSON 与官方报告：[dabstep_eval_summary.json](file:///d:/semantic_layer/reports/witnessgraph_baselines_20261214/dabstep_eval_summary.json) · [burr_suite_summary.json](file:///d:/semantic_layer/reports/witnessgraph_baselines_20261214/burr_suite_summary.json) · [ob_suite_summary.json](file:///d:/semantic_layer/reports/witnessgraph_baselines_20261214/ob_suite_summary.json) · [ob_coding_agent_27b_score_report.txt](file:///d:/semantic_layer/reports/witnessgraph_baselines_20261214/ob_coding_agent_27b_score_report.txt) · [ob_ogda_27b_score_report.txt](file:///d:/semantic_layer/reports/witnessgraph_baselines_20261214/ob_ogda_27b_score_report.txt) · [ob_evo_coldstart_27b_score_report.txt](file:///d:/semantic_layer/reports/witnessgraph_baselines_20261214/ob_evo_coldstart_27b_score_report.txt)
  - Codex 评测底座审查与逐轮监控日志：[CODEX_REVIEW_AND_FIXES.md](file:///d:/semantic_layer/reports/witnessgraph_baselines_20261214/CODEX_REVIEW_AND_FIXES.md) · [MORNING_SUMMARY.md](file:///d:/semantic_layer/reports/witnessgraph_baselines_20261214/MORNING_SUMMARY.md)
  - 误差归因全套 18 份复算脚本、CSV/JSON 与热图：[error_attribution/](file:///d:/semantic_layer/reports/witnessgraph_baselines_20261214/error_attribution) · [burr_pr.png](file:///d:/semantic_layer/reports/witnessgraph_baselines_20261214/error_attribution/burr_pr.png)
- **12/13 基准/SOTA/基线选型调研报告**：
  - [codex_63astra_high_benchmark_survey_20261213.md](file:///d:/semantic_layer/reports/codex_63astra_high_benchmark_survey_20261213.md)（建图基准调研）
  - [codex_63astra_high_sota_and_scale_20261213.md](file:///d:/semantic_layer/reports/codex_63astra_high_sota_and_scale_20261213.md)（现有建图 SOTA 水平与规模调研）
  - [codex_63astra_high_baseline_verdict_20261213.md](file:///d:/semantic_layer/reports/codex_63astra_high_baseline_verdict_20261213.md)（三大最契合基线选型论证）
  - [handoff_witnessgraph_pivot_and_resource_pool_20261213.md](file:///d:/semantic_layer/reports/handoff_witnessgraph_pivot_and_resource_pool_20261213.md)（12/13 转向与历史全量数据总账）
- **历史方案与基线归档（参考）**：
  - [method_spec_final_v2_20261211.md](file:///d:/semantic_layer/reports/method_spec_final_v2_20261211.md) · [method_v2_plain_chinese_audited_20261211.md](file:///d:/semantic_layer/reports/method_v2_plain_chinese_audited_20261211.md) · [codex_audit_5_causal_claims_20261211.md](file:///d:/semantic_layer/reports/codex_audit_5_causal_claims_20261211.md) · [RESEARCH_EVAL_RULES_LOCKED.md](file:///d:/semantic_layer/reports/RESEARCH_EVAL_RULES_LOCKED.md)

### 5.2 已下载核心论文库（`d:\semantic_layer\papers\`，7/8 齐备）

- [01_OntologyBench_2612.10226.pdf](file:///d:/semantic_layer/papers/01_OntologyBench_2612.10226.pdf)（OntologyBench）
- *(缺失 02)* **Burr (SIGMOD 2026)**：ACM DL DOI `10.1145/3769770` 受付费墙/404 限制未自动下到 PDF，需校园网或手动下载后放入 `papers/02_Burr_SIGMOD2026.pdf`
- [03_OGDA_2611.12114.pdf](file:///d:/semantic_layer/papers/03_OGDA_2611.12114.pdf)（OGDA）
- [04_EvoOntology_2609.15779.pdf](file:///d:/semantic_layer/papers/04_EvoOntology_2609.15779.pdf)（EvoOntology）
- [05_Hamilton_PVLDB19_p5203_laskowski.pdf](file:///d:/semantic_layer/papers/05_Hamilton_PVLDB19_p5203_laskowski.pdf)（Hamilton / PVLDB 2026）
- [06_DABstep_2506.23719.pdf](file:///d:/semantic_layer/papers/06_DABstep_2506.23719.pdf)（DABstep）
- [07_RIGOR_2506.01232.pdf](file:///d:/semantic_layer/papers/07_RIGOR_2506.01232.pdf)（RIGOR）
- [08_AutoSchemaKG_2505.23628.pdf](file:///d:/semantic_layer/papers/08_AutoSchemaKG_2505.23628.pdf)（AutoSchemaKG）

### 5.3 本地与远端代码资产

- **三大基准统一评测底座（可复用于 `WitnessGraph` 评测！）**——`d:\semantic_layer\baselines_eval\`（通过 Codex 审计 & 36 回归单测）：
  - [common.py](file:///d:/semantic_layer/baselines_eval/common.py) · [converters.py](file:///d:/semantic_layer/baselines_eval/converters.py) · [nothink_proxy.py](file:///d:/semantic_layer/baselines_eval/nothink_proxy.py) · [ossie_layer.py](file:///d:/semantic_layer/baselines_eval/ossie_layer.py)
  - [dabstep_harness.py](file:///d:/semantic_layer/baselines_eval/dabstep_harness.py) · [burr_harness.py](file:///d:/semantic_layer/baselines_eval/burr_harness.py) · [ob_harness.py](file:///d:/semantic_layer/baselines_eval/ob_harness.py) · [evo_coldstart_builder.py](file:///d:/semantic_layer/baselines_eval/evo_coldstart_builder.py)
  - 对应单测：[test_baselines_eval.py](file:///d:/semantic_layer/tests/test_baselines_eval.py)
- **历史 DABstep & 契约编译脚本（只读参考，勿改遗留底座）**：
  - `d:\semantic_layer\dabstep_eval\`（`agents.py`, `sandbox.py`, `scorer.py`, `llm.py`, `baseline_layers.py`, `decision_hooks.py` 等）
  - `d:\semantic_layer\scripts\`（`ob_contract_compiler.py`, `ob_contract_audit.py`, `dabstep_contract_compiler.py` 等）
- **远端 `aizoo` 核心工作目录（`ssh aizoo@10.102.37.115`）**：
  - 本轮全量基线工程、全部 1,271 项原始轨迹/产物与误差归因脚本：`aizoo:/data/workspace/yanmy/witnessgraph_baselines_20261213/`
  - `OntologyBench` 官方仓库、脱敏盲湖与隔离 `codex_0177`：`aizoo:/data/workspace/yanmy/ontologybench_followup/`
  - Tier 2 轨迹与 25,530 页免费读图缓存：`aizoo:/data/workspace/yanmy/decision_eval_20261208/`

---

## 六、实时算力/模型/Codex 资源池与六条绝对红线

### 6.1 实时资源池状态（截至 2026-12-15 00:35 CST）

| 资源项 | 地址 / 路径 | 当前状态 | 关键使用说明 |
|---|---|---|---|
| **远端服务器 `aizoo`** | `ssh aizoo@10.102.37.115` | `/data/workspace` 约剩余 **240 GiB**（94% 已用）；`wg_codex_supervisor` 与 `wg_baselines_queue` **已彻底关停（`0` 残留进程）** | 所有缓存/临时文件/venv/包一律放 `/data/workspace/yanmy/` 下，严禁写 `/` 或 `/home` |
| **免费 4 端口 27B 集群（主力）** | `http://39.91.171.48:61005..61008/v1`；本地 LB `http://127.0.0.1:18188/v1` | `ob_qwen_lb` 保持在线正常服务，**`$0`** | 模型 `/data/Qwen3.8-27B`（`131k`），评测须走 `nothink_proxy` 关思考；绕过 Clash 直连；Bearer Key 存远端 `.llm_backends.json`（`chmod 600`） |
| **隔离 Codex CLI（6.3-astra）** | `/data/workspace/yanmy/ontologybench_followup/codex_0177/node_modules/.bin/codex` | **`codex-cli 0.177.4`**；**实时周额度已用 `42%`（剩余 `58%`）**，Credits **`25,568.21`**（`prolite`），另有 1 张免费 Full reset 券（有效至 12/26） | 调用必带 `--disable responses_websockets --disable responses_websockets_v2` + `HTTP_PROXY=http://127.0.0.1:17890`；**每次调用前后须向用户汇报 Codex 额度** |
| **代理与 HF 镜像** | Clash `http://127.0.0.1:17890`；HF `https://hf-mirror.com` | 稳定可用（勿用 `17895`） | 拉 `hf-mirror.com` 时 `unset HTTP_PROXY HTTPS_PROXY` + `HF_HUB_DISABLE_XET=1` |
| **⛔ `aizoo` 本机双 4090** | `aizoo:18045` (`schemarecovery-qwen4-vllm`) | 组内他人使用 | **绝对红线：严禁调用、重启或占用** |

### 6.2 六条绝对红线（新对话必须无条件遵守）

1. 🔒 **严禁触碰封存盲测集**：`d:\semantic_layer\data\dabstep\tasks\heldout_195_frozen.jsonl` 全程零读取、零挂载、零开发查看。
2. ⛔ **严禁占用本机双 4090**：绝不调用、重启或修改 `aizoo:18045`（`schemarecovery-qwen4-vllm`）。
3. 💾 **严禁写 `/` 或 `/home` 爆盘**：所有缓存、临时目录、虚拟环境、npm/pip 包一律放在 `/data/workspace/yanmy/` 下（注意 `/data/workspace` 剩余 ~240 GiB，及时清理大型中间产物）。
4. 🛡️ **只读保护**：不改遗留底座（`dabstep_eval/{llm,sandbox,agents,scorer}.py`）、不改 `external/`、不改 `aizoo` 共享路由 `18080`、不写 `/home/aizoo/.codex/AGENTS.md`。
5. 🔑 **密钥安全**：绝不在日志、报告、Git 中泄露 `.env` 或 `.llm_backends.json` 的任何明文密钥。
6. 💰 **Codex 额度汇报与守卫**：主力大批量实验使用免费 4 端口 27B；每次调用 Codex 前后主动向用户汇报实时周额度与 Credits 余额。

---

## 七、给新对话的“首轮接棒建议”

新对话读完本文档后，直接围绕 **“把 `WitnessGraph` 从蓝图落地成代码并在三基准上大幅超越基线”** 推进：

1. **Step 1 · 规格收口**：以 12/13 [codex_63astra_max_review_20261213.md](file:///d:/semantic_layer/reports/codex_63astra_max_review_20261213.md) 的 `M1–M6` 为骨架，融合 12/14 归因的 `S1–S4` + 3 大核心创新，定稿一份紧凑的 **`WitnessGraph v1` 技术与接口规格**（可与 `gpt-6.3-astra` 联合评审，避免过度工程化，重点把“正见证自动覆盖率风险”的回退方案写死）。
2. **Step 2 · 底座先立（`E0`）**：新建隔离包 `d:\semantic_layer\witnessgraph\`，先完成强类型 Contract IR、确定性三端编译器（OB Ossie/EOB + Burr RDF/Turtle + DABstep 可执行契约 JSON）、物理分片归并与增量合法提交，并直接接入现有 `baselines_eval/` 评测通道跑通零格式失分基线 `E0`。
3. **Step 3 · 三大创新逐项打穿（`E1–E5`）**：先在代表性开发子集（如 Burr 含 `RBA/Mondial/NPD` + 关键关系微场景、OB 16 湖含 KramaBench `astronomy` & FDA `superstore`、DABstep Open-200 57 题核心子集）跑通 `E1 → E5` 快速验证每项核心创新的净增益，确认过线后再放量全跑 1,271 项与三基线正面同台对照。
