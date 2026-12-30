# Phase 0 实证诊断报告：现有论文方法在 DABstep (#1) 与 KramaBench (#3) 上的跑测与卡点解剖

> **实验日期**：2026-11-30 ~ 2026-12-01  
> **统一推理模型与判分**：`qwen3.8-27b-fp8`（远端 `aizoo:18080` 路由，`enable_thinking=false`）+ DABstep 官方 `dabstep_scorer.py`  
> **评测集**：严格与 `dev.jsonl`（10 题，仅作 `EvoOntology` 无答案构建种子）完全不重叠的 **100 题分层抽样集**（[stratified_100.jsonl](file:///d:/semantic_layer/data/dabstep/tasks/stratified_100.jsonl)：18 Easy + 82 Hard，按比例覆盖全部 9 个题型分层）

---

## 1. DABstep 100 题同台总表（实测 4 组 + `agentic-data-contracts` 同款 27B 对照 5 组）

> 注：括号内为原始回复直接进 `dabstep_scorer.py` 的 **Official** 严格格式分，左侧为剥离客套话/前缀后的 **Extracted** 分（区分“算错了”与“算对但格式没收干净”）。

| 题型分层 (N) | `ds_star` (Py) | `direct_py` (Py/SQL) | `evo_sql` (`Evo`+SQL) | `evo_py` (`Evo`+Py/SQL) | `adc::schema_only` (SQL) | `adc::manual_prompt` (SQL) | `adc::manual_resolved` | `adc::manual_summed` | `adc::contract` (手写契约) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `easy::fraud_analytics` (4) | 3/4 (3) | 3/4 (3) | **4/4 (4)** | **4/4 (4)** | 2/4 | 3/4 | 3/4 | **4/4** | **4/4** |
| `easy::general_analytics` (12) | 9/12 (9) | **11/12 (11)** | 8/12 (8) | 10/12 (10) | 10/12 | **11/12** | 9/12 | 9/12 | **11/12** |
| `easy::not_applicable` (2) | 1/2 (1) | 1/2 (0) | 1/2 (0) | 1/2 (0) | 1/2 | 1/2 | 1/2 | 1/2 | **2/2** |
| `hard::average_fee` (15) | 0/15 (0) | 0/15 (0) | 1/15 (1) | **6/15 (6)** | 0/15 | 3/15 | 8/15 | **9/15** | 4/15 |
| `hard::counterfactual_aci` (6) | 0/6 (0) | 0/6 (0) | 0/6 (0) | 0/6 (0) | 0/6 | 0/6 | 0/6 | **3/6** | 1/6 |
| `hard::fee_delta` (12) | 0/12 (0) | 3/12 (1) | 1/12 (1) | 4/12 (1) | 1/12 | 1/12 | 3/12 | 3/12 | **6/12** |
| `hard::fee_ids` (16) | 0/16 (0) | 3/16 (0) | 5/16 (5) | **7/16 (3)** | 0/16 | 3/16 | 6/16 | 5/16 | **7/16** |
| `hard::general_analytics` (22) | 4/22 (4) | 3/22 (2) | 6/22 (4) | 8/22 (4) | 7/22 | 7/22 | 8/22 | **12/22** | 10/22 |
| `hard::total_fees` (11) | 0/11 (0) | 0/11 (0) | 0/11 (0) | 0/11 (0) | 0/11 | 0/11 | 0/11 | 4/11 | **7/11** |
| **Easy 合计 (18)** | 13/18 (13) | 15/18 (14) | 13/18 (12) | 15/18 (14) | 13/18 | 15/18 | 13/18 | 14/18 | **17/18** |
| **Hard 合计 (82)** | 4/82 (4) | 9/82 (3) | 13/82 (11) | 25/82 (14) | 8/82 | 14/82 | 25/82 | **36/82** | 35/82 |
| **总计 (100)** | `17%` (`17%`) | `24%` (`17%`) | `26%` (`23%`) | **`40%`** (`28%`) | `21%` | `29%` | `38%` | **`50%`** | **`52%`** |

### 运行成本与预算耗尽统计（100 题实测）

| 方法 | 平均轮数 | 平均 Prompt Token | 平均 Completion Token | 平均耗时/题 | 异常/超轮终止状态 |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`direct_py`** | `8.60` | `80,974` | `1,228` | `215.5s` | `hit_turn_limit: 54` |
| **`ds_star`** | `3.60` 轮 | `95,904` | `3,847` | `306.1s` | `exec_error: 12`（另有 27 题误拒答 `Not Applicable`） |
| **`evo_sql`** | `9.14` | `85,158` | `870` | `100.7s` | `hit_turn_limit: 61` |
| **`evo_py`** | `8.77` | `81,126` | `1,322` | `199.9s` | `hit_turn_limit: 53` |

---

## 2. 四条实证结论与微观轨迹解剖

### 结论 ①：学术通用代码 Agent（`DS-STAR` & `direct_py`）在无语义层时全面崩溃
- **`DS-STAR` 仅得 `17%`（Hard 4/82 = 4.9%，所有 5 类费率计算题型全部 `0/60`）**：尽管每题烧掉近 **9.6 万 prompt token**（包含 `manual.md` 全文画像与 4 轮 Plan-Code-Debug-Verify 循环），`DS-STAR` 的 Verifier 只检查“代码能不能跑通并打印出貌似相关的数字”，根本无法察觉口径失真——`task 49` / `task 18` 按笔数算欺诈率，所有 `average_fee` 漏掉 `[]` 与 `is_credit IS NULL`，遇到 4 轮跑不通的复杂题有 **27 次直接误报 `Not Applicable`**。
- **`direct_py` 仅得 `24%`（Hard 9/82 = 11.0%）**：即使允许它自由 `read_file` + `run_python` + `run_sql`，在 `task 1312` 中模型已经亲眼读到 `fees[0]` 的 `"account_type": []`，下一轮写过滤代码仍受 `manual.md` 文字（"null applies to all"）误导，只匹配 `3` 条 exact-list 规则算出 `0.326667`（正确为 47 条均值 `0.349255`）。

### 结论 ②：直接回答“DB/SQL 形式是否捆死 Python 任务”——纯 SQL 掉点高达 `14` 分
- 用**完全相同**的 `EvoOntology` 知识库与 MCP 接口，只把下游工具限制为纯 DuckDB SQL：
  - **`evo_py (40%)` vs `evo_sql (26%)`**：配对净胜 **`20 vs 6`**，Hard 正确率直接腰斩（`30.5% → 15.9%`），`average_fee` 从 `6/15` 跌到 `1/15`，`fee_delta` 从 `4/12` 跌到 `1/12`，`61/100` 题超时 10 轮。
  - **原因**：面对嵌套 JSON 数组（`account_type=[]`、`merchant_category_code=[]`）、区间字符串分桶与多步模拟，强行用 DuckDB SQL 编写极易因数组语法与 NULL 语义翻车。**语义层不能把消费形式捆死在 SQL 上。**

### 结论 ③：为什么 `EvoOntology` 已经建出知识库，还是卡死在 `40%`（对比手写规则/契约 `50%–52%`）？
通过逐条审计 [dabstep_evo_store](file:///d:/semantic_layer/runs/dabstep_evo_store/versions/ontology_v0)（20 Terms / 15 Mappings / 12 Relations / 10 Constraints / 13 Evidence）与错题轨迹，定位出 **四类确凿的结构性缺陷**：

1. **建层期漏发现隐式数据/规则约定（导致 `0/11` `total_fees` 与 `9/15` `average_fee` 错）**：
   - `c_null_means_all` 漏枚举了 `is_credit` 且未关联 `t_is_credit`，导致 `task 1275/1280/1294/1295/1300` 全部漏掉 `OR is_credit IS NULL`（DuckDB 实证补上立即精确匹配 `0.120609`）；
   - 完全漏掉 **“多条费率同时命中一笔交易时按累加求和”** 的组合规则（`total_fees` 在 `direct_py` / `evo_sql` / `evo_py` / `manual_prompt` / `manual_resolved` 连续 5 组均为 **`0/11`**，补上 `SUM_NOTE` 即升至 `4/11`，再配可执行契约升至 `7/11`）；
   - 漏掉 `merchant_data.capture_delay` 数值（`"1"`, `"2"`, `"7"`）到 `fees` 桶（`"<3"`, `"3-5"`, `">5"`）的映射，以及 `day_of_year` 到自然月边界的映射（`task 347` 把 6 月末写为 `182` 而非 `181`，DuckDB 实证改回 `121..181` 后 8 国均值全部精确吻合）。
2. **依赖链检索盲区（触发词失灵）**：
   - 知识库里明明建好了 `c_fraud_def`（欺诈金额 / 总金额），但只挂了 `["fraud", "fraud rate", ...]` 关键词。在 `task 1688`（问 *"What are the Fee IDs applicable to Crossfit_Hanna?"*）时，问题里没有 `fraud` 一词，`browse_semantics` 没召回 `c_fraud_def`，模型写出 `fraud_cnt / total_vol`（笔数除以金额），导致欺诈率掉进 `<7.2%` 错档、多匹配出 `Fee 471`。
3. **禁止可执行契约导致轮次耗尽**：
   - `EvoOntology` 的 `SKILL.md` 明确禁止存储可执行谓词/计算绑定，导致下游仍需平均再读 `2.05` 次原文件、`53/100` 题耗尽 10 轮预算。
4. **反过来，死板的 SQL 契约也会伤害弱模型适配能力**：
   - 注意同款 27B 模型在 `adc::manual_summed` 上 `average_fee` 拿 `9/15`、`counterfactual_aci` 拿 `3/6`，反而高于死板 SQL 宏 `adc::contract`（`4/15`、`1/6`）——说明最佳形态不是把业务规则写成一条不可拆解的 SQL 字符串，而是**可验证、语言无关（Python/SQL 皆可直接复用与反证）的轻量契约原语**。

---

## 3. KramaBench (#3) 远端历史档案核验摘要

核查远端 `/data/workspace/yanmy/handoffs/KramaBench_Discovery_Reproduction_20261111/KramaBench_Discovery_Reproduction_20261111.zip`（覆盖 `legal 30 / environment 20 / wildfire 21 / archeology 12 / astronomy 12 / biomedical 9` 共 104 题及 416 个轨迹目录），确认其瓶颈与 DABstep 高度同构，且存在两部分需区分的问题：
- **真语义/物理编码失真**（即使文件检索 `source_recall = 1.0` 且 Python `exec_failed = False` 仍答错）：
  - `archeology-easy-11`（`18.0686` vs `17.4274`）：`worldcities.csv` 中筛选 `capital == 'primary'` 与丢弃 `population` 空值口径偏差；
  - `environment-easy-3`（`267` vs `268`）：`Violation == 'yes'` 大小写/边界筛选差 1；
  - `legal-easy-10`：多行表头/页脚脏 CSV 解析错位。
- **工程/数据基准自身噪声**（需与志年核对的题库与脚手架问题）：
  - `legal-easy-10` 出现 `pred == gold == [2010, 2011, 2012, 2013, 2014, 2019]` 却在官方指标记 `0.0`（对应 `CODEX_REVIEW_FINDINGS.md` 记录的 `print(df.head(10))` 多重 stdout 污染 JSON 解析与评测脚本 `string_approximate` 缺陷）。

---

## 4. 下一步基于现有 Pipeline 的针对性改进靶点（供与老师对齐）

结合上述实测病历本，后续改进不必推倒重来，直接瞄准 `EvoOntology`（① 构建 + ③ 维护）与 `KramaBench` 管线的四个高杠杆切口：
1. **数据驱动的隐式编码 & 组合规则自动探测（解决 `[]`、`is_credit IS NULL`、`capture_delay` 分桶与 `SUM` 冲突）**：在建层阶段自动跑值域探针（检出 `null` vs `[]` vs `0.0/1.0` 编码矛盾、数值与字符串区间分桶映射、多规则一对多扇出告警）。
2. **依赖图传递召回（解决 `task 1688` 盲区）**：`resolve_semantics("Fee Rule")` 必须沿着 `Relation` / 依赖字段自动展开所有传递前置约束（如 `Monthly Fraud Level` → `c_fraud_def`、`Monthly Volume` → `c_monthly_grain` + `day_of_year` 日历映射）。
3. **跨后端（`All-for-All`）可执行契约 + 校验断言**：在不绑定死 SQL 方言的前提下，同时提供 Python 可调用断言与 SQL 谓词片段，消灭 53% 的超轮浪费与 `evo_sql` `-14` 分退化。
4. **KramaBench 联动**：找志年确认 104 题中剔除 stdout/评测脚本 Bug 后的干净评估子集，将同一套“隐式编码探测 + 多表/多文件口径契约”迁移验证。
