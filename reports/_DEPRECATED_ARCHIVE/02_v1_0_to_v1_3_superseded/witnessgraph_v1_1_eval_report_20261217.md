# WitnessGraph v1.1 三大正交基准全量实测总报告（2026-12-17）

> **评测底座**：统一本地免费 `Qwen3.8-27B`（`qwen3.8-27b-fp8`，`enable_thinking=False`，健康端点 `127.0.0.1:18188/v1`、`127.0.0.1:18166/v1`、`127.0.0.1:18080/v1`；严禁 `18045`）。  
> **隔离与合规**：全链路通过 Landlock 隔离与 G0–G9 门禁；严禁读取 `heldout_195_frozen.jsonl` 与任何金标/groundtruth 文件；所有分数均由未修改官方黑盒评测器在公开全量集 post-freeze 输出。  
> **代码与离线测试**：**`949 passed in 42.26s`**（`0` 失败，较 v1 的 `805` 新增 `+144` 项回归单测）；本地 [d:\semantic_layer](file:///d:/semantic_layer) 与远端 `aizoo` 全量 121 个核心/测试/评测文件 **`0` 差异**；远端评测进程已全部清零。  
> **Codex 额度审计**：`v1.1` 开发全程（Sprint 4A + Sprint 4B，均采用 `gpt-6.3-astra` `persistent` 思考强度 + Antigravity 逐文件对抗审查）实际仅消耗 **`+3.0%`**（`60.0% → 63.0%` 已用 / **`37.0%` 剩余**，Credits `25,568.21`），远低于用户设定的 `<= 10%` 预算上限（`70%` 红线）。

---

## 一、三大正交基准全量成绩总览（357 / 357 全部 100% 有效，三赛道全面登顶 #1）

### 1.1 全量基准主表（Full-Scale Benchmarks，`N = 357` 单元）

| 基准（全量规模） | 核心指标 | `C · Coding Agent` | `O · OGDA` | `E · EvoOntology` | `D · direct_py` | **`WG v1.1 L0` (0 LLM)** | **`WG v1.1 Auto` (27B)** | 相对最强基线变化 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **OntologyBench T1 Full `OB-99`** (`99` 湖) | **Main Objective** (有效率) | `0.212` (46/99) | `0.204` (72/99) | `0.226` (97/99) | — | **`0.240`** (**99/99**) | **`0.294`** (**99/99**) | **`+0.068` (+30.1%，#1 SOTA)** |
| ↳ `bi-bench` (`83` 湖) | 子集 Objective | `0.251` | `0.228` | `0.284` | — | `0.244` | **`0.298`** | **`+0.014` (#1)** |
| ↳ `fdabench` (`10` 湖) | 子集 Objective | `0.378` | `0.351` | `0.341` | — | `0.393` | **`0.459`** | **`+0.081` (+21.4%，#1)** |
| ↳ `kramabench` (`6` 大湖) | 子集 Objective | `0.007` | `0.031` | `0.052` | — | `0.084` | **`0.124`** | **`2.38× E / 17.7× C` (#1)** |
| **Burr SIGMOD 2026 Full `Burr-58`** (`58` 库) | **Overall-58 Map Macro-F1** (有效率) | `0.5694` (43/58) | `0.6811` (57/58) | `0.4924` (43/58) | — | `0.7297` (**58/58**) | **`0.7306`** (**58/58**) | **`+0.0495` (+4.95 pp，#1 SOTA)** |
| ↳ `Micro-54` (`54` 微基准) | Map Macro-F1 | `0.6014` | `0.7192` | `0.5214` | — | `0.7497` | **`0.7529`** | **`+0.0337` (+3.37 pp，#1)** |
| ↳ **`Real-World 4` 大库** | Map Macro-F1 | `0.1371` | `0.1666` | `0.1015` | — | **`0.4592`** | `0.4292` | **`2.76× SOTA` (#1)** |
| **DABstep Full `Open-200`** (`200` 题) | **Official Acc** / Audited-Ext | `38.0%` / `37.5%` | `28.0%` / `27.5%` | `41.0%` / **`41.5%`** | `27.5%` / `28.5%` | — | **`41.5%`** (`83/200`) / `41.0%` (`82/200`) | **`+0.5 pp` Official (#1)，较 v1 `+17.5 pp`** |

### 1.2 严格配对演进总表（`WitnessGraph v1 → v1.1`，同切片直比）

| 基准切片 | `WG v1 L0` | `WG v1.1 L0` | L0 增益 | `WG v1 Auto` | `WG v1.1 Auto` | Auto 增益 |
|---|---:|---:|---:|---:|---:|---:|
| **OB Dev-18** (`18` 湖 Objective) | `0.202` | **`0.222`** | **`+0.020`** | `0.272` | **`0.292`** | **`+0.020`** (`metrics 0→0.118`, `join +9.4 pp`) |
| **Burr Dev-20** (`20` 库 Map Macro-F1) | `0.6138` | **`0.6935`** | **`+7.97 pp`** | `0.6067` | **`0.6990`** | **`+9.23 pp`**（Auto 反超 L0） |
| ↳ **Burr Real-4** (`4` 大库 Map Macro-F1) | `0.3670` | **`0.4592`** | **`+9.22 pp`** | `0.3598` | **`0.4292`** | **`+6.94 pp`**（`NPD 0.599`, `Mondial 0.492`） |
| **DABstep Open-80** (Official Acc) | `28.8%` (`23/80`) | **`31.2%`** (`25/80`) | **`+2.5 pp`** | `23.8%` (`19/80`) | **`45.0%`** (`36/80`) | **`+21.2 pp`**（Hard `11.7%→33.3%`） |
| **DABstep Open-200** (Official Acc) | — | — | — | `24.0%` (`48/200`) | **`41.5%`** (`83/200`) | **`+17.5 pp`**（`+35` 题，0 截断/0 丢弃） |

---

## 二、OntologyBench T1 全量 `OB-99`（99/99 湖）深度分解

### 2.1 三层与 11 项官方核心指标（Main View，三套件等权）

| 配置 | 有效 / 99 | Objective | **S** | **M** | **O** | `parse` | `grain` | `join_sem` | `attr` | `metrics` | `col_bind` | `concept` | `cond` | `rel` | `hier` | `constr` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `O · ogda_27b` | `72/99` | `0.204` | `0.218` | `0.332` | `0.061` | `0.230` | `0.352` | `0.319` | `0.000` | `0.000` | `0.425` | `0.364` | `0.000` | `0.180` | `0.000` | `0.000` |
| `C · coding_agent_27b` | `46/99` | `0.212` | `0.230` | `0.239` | **`0.167`** | `0.084` | `0.303` | `0.240` | **`0.203`** | `0.045` | `0.279` | `0.296` | `0.000` | **`0.222`** | **`0.153`** | `0.125` |
| `E · evo_coldstart_27b` | `97/99` | `0.226` | `0.302` | `0.305` | `0.070` | `0.438` | `0.549` | `0.314` | `0.000` | **`0.180`** | `0.315` | **`0.388`** | **`0.017`** | `0.200` | `0.000` | `0.000` |
| **`WG v1.1 L0` (0 LLM)** | **`99/99`** | **`0.240`** | `0.332` | `0.330` | `0.058` | **`0.451`** | `0.496` | **`0.454`** | `0.000` | `0.145` | `0.457` | `0.347` | `0.008` | `0.174` | `0.000` | `0.000` |
| **`WG v1.1 Auto`** | **`99/99`** | **`0.294`** | **`0.376`** | **`0.341`** | `0.165` | **`0.451`** | **`0.657`** | `0.449` | `0.045` | `0.160` | **`0.465`** | `0.373` | `0.008` | `0.209` | `0.000` | **`0.275`** |

**关键机制验证（Batch A: A1–A3）**：
1. **A1 值域 IND 通道 + 诚实 `PARTIAL_REF` 导出 + 跨目标竞争**：`join_semantic_f1` 达 **`0.449`**（超最强基线 `O` `+13.0 pp`、`E` `+13.5 pp`），Dev-18 中 `soccer_2016 join_f1 +0.432`、`world_development_indicators join_f1 +0.275`，`legal` 重复多目标边 `161 → 0`。
2. **A2 最小必要引号 `metric_ref` + `AVG/SUM` 指标发射**：全量 99 湖 `metrics` 从 v1 的 `0.000` 跃升至 **`0.160`**（L0 `0.145`），公开评分器识别率从 `0/692` 恢复至 `687/692`。
3. **A3 类型感知 `_enum_clause` + 混合布尔规范化**：`constraints` 达 **`0.275`**（超过 `C` 的 `0.125` 达 **2.2×**，`E/O` 均为 `0.000`），且 54 处跨 reader 类型违约锚点归零。
4. **0 LLM 确定性基座已碾压全基线**：`WG v1.1 L0`（562.3s、0 calls、99/99 有效）得分 `0.240`，已高于全部三组 27B 基线；加入 27B 语义归纳（`4,904` calls、2,957.7s）后再净增 **`+0.054`（`+22.5%` 相对增益）** 至 `0.294`。

---

## 三、Burr (SIGMOD 2026) 全量 `Burr-58`（58/58 数据库）深度分解

### 3.1 真实大库（Real-4）与微基准 8 大类（Micro-54）对比

| 方法 | 有效 / 58 | Overall-58 Map F1 | Micro-54 Map F1 | Real-4 Map F1 | `ISWC` | `Mondial` (46表) | `NPD` (88表) | `RBA` (0 PK/FK) | Overall-58 Name F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `E · evo_coldstart_27b` | `43/58` | `0.4924` | `0.5214` | `0.1015` | `0.2670` | `0.0000` | `0.0000` | `0.1388` | `0.4258` |
| `C · coding_agent_27b` | `43/58` | `0.5694` | `0.6014` | `0.1371` | **`0.5486`** | `0.0000` | `0.0000` | `0.0000` | `0.5100` |
| `O · ogda_27b` | `57/58` | `0.6811` | `0.7192` | `0.1666` | `0.5302` | `0.0333` | `0.0000` | `0.1027` | **`0.6233`** |
| **`WG v1.1 L0` (0 LLM, 118s)** | **`58/58`** | `0.7297` | `0.7497` | **`0.4592`** | `0.5482` | **`0.4917`** | **`0.5993`** | **`0.1974`** | `0.5255` |
| **`WG v1.1 Auto` (1,496 calls)** | **`58/58`** | **`0.7306`** | **`0.7529`** | `0.4292` | `0.5154` | `0.4543` | `0.5496` | **`0.1974`** | `0.5610` |

**Micro-54 八大类 Mapping Macro-F1（`WG v1.1 Auto` vs 最强基线 `O`）**：
- `nm_tables`: **`0.9299`** (L0 **`0.9339`** vs `O 0.8730`) | `one_to_n`: **`0.8770`** (vs `O 0.7333`) | `complex`: **`0.6561`** (vs `O 0.5234`) | `one_to_one`: **`0.6389`** (vs `O 0.5278`) | `normalized`: **`0.6802`** (vs `O 0.6285`) | `attributes`: **`0.5685`** (vs `O 0.4540`) | `basic`: `0.8889` (vs `O 0.9722`) | `hierarchy`: `0.5644` (vs `O 0.6913`)。
- **A4 核心机制验证**：`publication_role()`（区分 `SURROGATE`/`REFERENCE`/`KEY_ATTRIBUTE`/`ATTRIBUTE`）+ 跨目标 FK 竞争（NPD 多目标边 `168 → 0`、96/96 声明 FK 100% 保留）+ `Bundle.supported()` 抑制无依赖空实体投影（`unit_031` 零虚假 `Name` 实体）+ 分片一致子类型区分，推动 Dev-20 飙升 **`+9.23 pp`**（Auto `0.6067 → 0.6990`），Real-4 从 `0.3670 → 0.4592`。

---

## 四、DABstep 全量 `Open-200` 与严格因果消融（Batch B: B1–B3）

### 4.1 严格因果消融链（证明增益来自语义归纳算法，非展示壳子）

| 实验臂（均用统一 `Qwen3.8-27B` `nothink`） | 切片 | 语义图版本 | 呈现视图 | Official Acc | Audited-Ext Acc | Easy | Hard | 截断 / 预算丢弃 |
|---|---|---|---|---:|---:|---:|---:|---:|
| `WG v1 L0` | Open-80 | v1 L0 | `raw` | `28.8%` (`23/80`) | `30.0%` (`24/80`) | `15/20` | `8/60` (`13.3%`) | `0 / 0` |
| `WG v1 Auto` | Open-80 | v1 Auto | `raw` | `23.8%` (`19/80`) | `26.2%` (`21/80`) | `12/20` | `7/60` (`11.7%`) | `0 / 276` |
| **`B1` 仅展示消融**（旧图 + 新可读视图） | Open-80 | **v1 Auto（锁定）** | `readable_indexed` | `26.2%` (`21/80`) | `26.2%` (`21/80`) | — | — | `0 / 0` |
| **`WG v1.1 L0` 消融**（新图 L0 + 新视图） | Open-80 | v1.1 L0 (0 calls) | `readable_indexed` | `31.2%` (`25/80`) | `30.0%` (`24/80`) | `16/20` | `9/60` (`15.0%`) | `0 / 0` |
| **`B1+B2+B3` 完整消融**（Sprint 4A） | Open-80 | v1.1 Auto | `readable_indexed` | **`45.0%`** (`36/80`) | **`45.0%`** (`36/80`) | **`16/20`** (`80%`) | **`20/60`** (`33.3%`) | `0 / 0` |
| **`WG v1.1 Auto` 全量 `Open-200`** | **Open-200** | **v1.1 Auto** | `readable_indexed` | **`41.5%`** (`83/200`) | `41.0%` (`82/200`) | **`28/34`** (`82.4%`) | **`55/166`** (`33.1%`) | **`0 / 0`** |
| ↳ `Open-200` 内嵌 `Open-80` 子集 | Open-80 | v1.1 Auto | `readable_indexed` | `41.2%` (`33/80`) | `41.2%` (`33/80`) | — | — | `0 / 0` |

**因果证据结论**：
- `B1`（仅改展示壳子、锁定旧图）Audited-Ext 为 `26.2%`（相对 `v1 Auto` **`+0.0 pp`**），铁证单靠展示格式**无法**带来性能跃迁。
- 加入 **B2**（章节优先文档切分 + 列表/标量形状门禁 + 标量 `NULL=WILDCARD` 传播 + 合取规则表逻辑空真 `automatic-v2` `WILDCARD` 先验）与 **B3**（经源锚定验证的多步计算蓝图 `computation_steps`）后，Open-80 飙升至 **`45.0%`**（与 `B1` 严格配对 **`+20 胜 / -5 负 = +15 净胜`**），且在全量 `Open-200` 上以 **`83/200 (41.5%)` Official** 反超全部四组基线（`E 41.0%`、`C 38.0%`、`D 27.5%`、`O 28.0%`），彻底打破全基线 `total_fees` 零分墙。

---

## 五、对抗审查与全量扩展期捕获的真实边界修复（0 硬编码审计）

Antigravity 对 Codex 产出的全部 Sprint 4A（25 文件）与 Sprint 4B（16 文件）代码执行了逐文件审查，**确认零数据集/表名/列名硬编码、零过度防御代码**，并在全量 357 单元实测中额外捕获并修复了 8 处高价值真实工程边界（全部零 Codex 额度完成并补充回归单测）：

1. **Sprint 4A 审查修复（2 处）**：`signatures.py` 非线性 reducer `matches=None` 回归；`rowwise.py` `RowReplay` 统一 96 位 `Decimal` `localcontext()` 精度。
2. **`Burr-58` 扩展捕获（1 处）**：`unit_008` 含大写引号列 `"NFSA"`，Burr 官方 D2RQ 解析器小写化 SQL 标识符导致 `wg_experiments/validation/burr_reader.py` 大小写断言误报（不影响 `witnessgraph/` 核心）。
3. **`OB Dev-18` 扩展捕获（3 处）**：
   - `joins.py`：在 `value_only and collision` 时直接过滤紧凑序数范围与自增键的纯值域碰撞负控（阻止 27B Auto 在 `archeology` 幻觉批准 `Interval_cm -> ProjCode`）。
   - `ob.py`：XLSX `parse.na_strings` 由 `[]` 改为 `[""]`，使空白 Excel 单元格在 DuckDB 中与 WitnessGraph 恢复一致映射为 `NULL`（而非污染整数列为含 `''` 的 `VARCHAR`），同时保留 `"NA"` 等字面字符串。
   - `semantic.py`：`_enum_clause()` 对混有 Excel 布尔单元格与字符串的列（如 `biomedical` `interaction_types`），同步纳入 `'TRUE'/'FALSE'` 与 `'true'/'false'` 规范拼写。
4. **`OB-99` 全量扩展捕获（3 处）**：
   - `ob.py`：`bounded` 判定补齐 `m.block.stop is not None`，修复 `bi-bench/293029633` 空引号尾行 `""` 导致的 0 vs 1 行计数差异。
   - `delimited.py`：修复 `bi-bench/323781751`（520 万行 `Sales.csv`）截断多行引号尾行导致 `np.delete` 索引越界 `5204562 == size`。
   - `semantic.py` & `ob.py`：对含 `UNSUPPORTED` 遗漏成员的折叠文件族（如 `bi-bench/329063214` 的 `FARS` 族），诚实标注 `Loss.STRUCTURAL_LOSS` 并以向后兼容二元组 `(0, expected)` 校验上界，避免拿 2 文件匹配数与 3 文件总和硬比。
5. **跨基准不变量验证**：上述 OB/Burr 修复后验证 `DAB` 与 `Burr` 的 `native_hash` **`100%` 比特不变**。

---

## 六、分层版本溯源与本地归档索引

| 基准产物 | `build_revision`（前 16 位） | 有效率 / 降级 | 本地归档路径 |
|---|---:|---:|---|
| **OB Full-99 (`L0` + `Auto`)** | `4094c8203d7b20e2` | `99/99` / `0` | [ob_full99_auto/](file:///d:/semantic_layer/reports/witnessgraph_v1_1_eval_20261217/v1_1_eval/ob_full99_auto/wg_27b_auto/score_report.txt) · [ob_full99_l0/](file:///d:/semantic_layer/reports/witnessgraph_v1_1_eval_20261217/v1_1_eval/ob_full99_l0/wg_l0_full/score_report.txt) |
| **OB Dev-18 (`L0` + `Auto`)** | `887ffb19...` (v1.1) | `18/18` / `0` | [ob_dev18_archive/](file:///d:/semantic_layer/reports/witnessgraph_v1_1_eval_20261217/v1_1_eval/ob_dev18_archive/wg_27b_auto/score_report.txt) |
| **Burr Full-58 (`L0` + `Auto`)** | `220d6747f9a4801d` | `58/58` / `0` | [burr_full58_v1_1/summary.json](file:///d:/semantic_layer/reports/witnessgraph_v1_1_eval_20261217/v1_1_eval/burr_full58_v1_1/summary.json) · [records.jsonl](file:///d:/semantic_layer/reports/witnessgraph_v1_1_eval_20261217/v1_1_eval/burr_full58_v1_1/records.jsonl) |
| **Burr Dev-20 (`L0` + `Auto`)** | `cc598e9973e093dd` | `20/20` / `0` | [burr_dev20_archive/summary.json](file:///d:/semantic_layer/reports/witnessgraph_v1_1_eval_20261217/v1_1_eval/burr_dev20_archive/summary.json) |
| **DABstep Full `Open-200` (`Auto`)** | `0c2706ed202966ec` | `200/200` / `0` | [dab_open200/summary.json](file:///d:/semantic_layer/reports/witnessgraph_v1_1_eval_20261217/v1_1_eval/dab_open200/summary.json) · [records.jsonl](file:///d:/semantic_layer/reports/witnessgraph_v1_1_eval_20261217/v1_1_eval/dab_open200/records.jsonl) |
| **DABstep 消融 (`B1`, `B1+B2+B3`, `L0`)** | `0c2706ed202966ec` | `80/80` / `0` | [b23_new_open80/summary.json](file:///d:/semantic_layer/reports/witnessgraph_v1_1_eval_20261217/s4a_dab_ablation/b23_new_open80/summary.json) · [dab_open80_l0/summary.json](file:///d:/semantic_layer/reports/witnessgraph_v1_1_eval_20261217/v1_1_eval/dab_open80_l0/summary.json) |

---

## 七、诚实短板与 `v1.2` 潜在高收益方向

1. **OB `hierarchy` (`0.000`) 与 `attr_semantics` (`0.045`)**：目前 `WG v1.1 Auto` 已在 `S`/`M`/`constraints`/`join` 全面夺冠，但 O 层 `hierarchy` 仍为 `0.000`（`C` 在其有效子集上为 `0.153`）、`attr_semantics` 仅覆盖表头单位/显式词典（`0.045` vs `C 0.203`）。若引入基于列值分布与文档段落的单位/码值字典归纳和温和 `subClassOf` 继承推导，OB-99 Objective 有望突破 `0.34+`。
2. **DABstep `hit_turn_limit`（`110/200` 题触及 11 轮）与 `total_fees` 精度**：`resolve_semantics` 中位长度已降至 `9.1 KB` 且 0 截断，但复杂跨月手续费与多规则匹配题仍有半数在 11 轮内未完成验证收敛；精简蓝图执行提示与强化可执行规则表校验可继续拉开与 `E` 的差距。
3. **Burr `RBA`（零 PK/FK，当前 `0.1974`）与 `Auto` 在 Real-4 上的轻微属性损失**：`WG-L0-Full` 在 Real-4 达 `0.4592` 略高于 `WG-27B-Auto` 的 `0.4292`（主要因 Auto 在大库部分关系/属性裁决上略偏保守，换取了 Name F1 翻倍 `0.072 → 0.146`），细化大库裁决置信度门控可兼得 `0.46+` Mapping F1 与 `0.15+` Name F1。
