# DABstep 跨阵营语义层基线横向摸底与审计诊断报告（v1 实测 · 2026-12-02 二次审计修订版）

> **实验定位与推断边界声明**：本报告汇总 6 组本地基线在**同一推理模型接口**（`qwen3.8-27b-fp8`，`enable_thinking=False`，远程端点权重 revision 未做哈希固定）、**同一分层评测样本**（[stratified_100.jsonl](file:///d:/semantic_layer/data/dabstep/tasks/stratified_100.jsonl)，18 Easy + 82 Hard；经脚本核验与 `dev_noans.jsonl` 10 题 `id_overlap=[]`、`exact_question_overlap=0`、`normalized_question_overlap=0`）上的 **v1 原生信息条件探索性横向摸底**结果。结论仅限于该 100 题分层样本，不直接外推为完整 DABstep 基准总体准确率。
>
> **严禁单变量归因**：以下 v1 实测同时存在 4 项混杂变量，不可解读为“唯一变量仅为语义层产物”的受控因果消融：
> 1. **工作负载先验不同**：`EvoOntology` 建层使用了 10 道无答案 `dev_noans.jsonl` 种子题；`RIGOR` 与 `AutoSchemaKG` 为无题库离线构建；
> 2. **建层底表可见性不同**：`EvoOntology` 建层可执行 DuckDB SQL 并读取全部 7 份上下文文件做真实值域探查；`RIGOR` 仅输入 5 表无外键 Schema JSON + 2 份文档；`AutoSchemaKG` 仅输入 2 份文档；
> 3. **v1 语义工具接口不对称**：v1 适配器中 `RIGOR`/`AutoSchemaKG` 的 `browse_semantics` 内联返回了正文注释或样例三元组、且 `manifest` 未提示两步 `resolve` 协议，而 `EvoOntology` 的 `browse` 仅返回精简目录并明确引导两步 `resolve`；
> 4. **v1 Harness 强制收尾协议污染**：v1 `agents.py` 在 `max_turns=10` 耗尽后强制追加 `FINAL_ANSWER: <answer>` 前缀指令并将 `max_tokens` 压至 `512`，与官方评分器的纯答案格式要求冲突。

---

## 1. 建层信息条件、产物规模与成本账单

| 阵营 / 构建方法 | 上游源码（零修改） | 建层输入（原生条件） | 产物规模 | 建层 LLM 消耗（`qwen3.8-27b-fp8`） |
| :--- | :--- | :--- | :--- | :--- |
| **阵营 1 · `RIGOR`** | `external/RIGOR/app.py` | 5 表无显式外键 DuckDB Schema JSON + `manual.md` / `payments-readme.md` | **722 三元组**（5 类、44 数据属性、**0 对象属性**）；Judge-LLM & 确定性校验 0 告警 | `10` 次调用，`37,758` tok（`29,878` in / `7,880` out），墙钟 `158.21s`（串行累计 LLM `147.05s`），0 错 |
| **阵营 2 · `AutoSchemaKG`** | `external/AutoSchemaKG/atlas_rag` | `manual.md`（14 节）+ `payments-readme.md`（1 节），切分为 20 个段落块 | **2,290 节点**（566 实体 / 450 事件 / 1,254 归纳概念 / 20 段落）、**6,565 条边** | **Stage 1–2**：由 `kg_extraction/*.json` 审计确认 `20 chunks × 3 = 60` 次推算调用（输出 `87,066` 字符），因首轮 `--skip-extraction` 续跑覆盖旧报告，**token/耗时未记录**；<br>**Stage 3–5**（会话运行记录显示命令行参数为 `--skip-extraction --local-port 18186 --max-workers 6`，旧版 `build_report.json` 未落盘 `max_workers`，新版构建脚本已补录）：`1,136` 次调用，`424,150` tok（`412,672` in / `11,478` out），墙钟 `346.59s`（累计请求时长 `1,899.58s`，平均并发度 `5.48 ≤ 6`），0 错 |
| **阵营 4 · `EvoOntology`** | `external/EvoOntology` | `dev_noans.jsonl`（10 题无答案）+ 全部 7 份文件探查（含 DuckDB SQL 值域采样） | 13 evidence / 20 terms / 15 mappings / 12 relations / 10 constraints | `12` 次调用，`146,688` tok（`139,335` in / `7,353` out），墙钟 `1,041.89s`（串行累计 LLM `1,039.99s`），0 错 |

---

## 2. 六组基线三层口径离线审计总表（n = 100，基于 `scorer=v3_typed_audited_20261202_r3`）

### 2.1 显式类型与 `Decimal` 审计规范及上游评分器偏差明细

为避免上游 `dabstep_scorer.py` 的 4 类客观缺陷干扰结论（① `extract_numeric` 正则丢弃负号；② `compare_strings` 对单词真值使用子集匹配；③ `compare_numeric` 经 `str(float(...))` 丢弃末尾零并结合 `rel_tol=1e-4` 放行 3–6 位小数错答；④ `|x| < 1` 分支跳过舍入导致正确 14 位答案被 2 位真值误杀），离线审计（[offline_regrade_audit_20261202.json](file:///d:/semantic_layer/runs/offline_regrade_audit_20261202.json)）采用**显式答案类型（`numeric_scalar` / `list` / `grouped_kv_list` / `kv_pair` / `categorical`）+ `Decimal` 严格精度规范**：
- 非零异号数一律判错；精确整数真值（`gold_dec == 0`）必须精确整数相等（杜绝 `1000001` 匹配 `1000000`）；
- 小数真值（`gold_dec > 0`）在 `pred` 小数位数 ≥ `gold` 时按 `gold` 位数舍入比对（如 `-6.66930400000000` 匹配 `-6.67`，`0.05853600000000` 匹配 `0.06`）；
- 其余小数情况采用 ULP 有界的 IEEE-754 双精度噪声保护（同时满足 `diff < 0.5 × 10^(-min(gold_dec, 10))` 且 `diff ≤ max(1e-12, scale × 1e-12)`），跨任意数量级拒绝 `1000.000001` vs `1000.000000`、`1e9.000001` vs `1e9.000000` 等指定小数位一单位错答；
- 分类字符串保留标点（不把 `A-B` 折叠为 `AB`），列表题由 `guidelines` 决定类型（不把 `"1,234"` 两个 ID 误解析为标量 `1234`）。

以下数字均为**当前 `v3_typed_audited_20261202_r3` 规范下的离线重评结果**：

| 方法 | `Official`（上游原样） | `Audited-Raw`（严格原样） | `v1Uni`（旧并集） | `Extracted-Vendored`（纯抽取·上游） | **`Audited-Extracted`（v3 类型化审计）** | 关键审计差异计数（单因素反事实拆分） |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `ds_star` | `17` | `14` | `17` | `17` | **`14`** | 上游精度假阳性 `3`（`task 7, 32, 40`） |
| `direct_py` | `17` | `14` | `24` | `24` | **`25`** | 纯前缀致扣分 `5`；前缀+正文 `2`；上游 `<1` 假阴性 `1`（`task 2316`） |
| `autoschemakg_py` | `19` | `18` | `25` | `25` | **`25`** | 负号假阳性 `1`（`task 2481`）；上游 `<1` 假阴性 `1`（`task 2316`）；纯前缀 `1`；前缀+正文 `3`；无标记正文 `1` |
| `rigor_py` | `20` | `15` | `26` | `26` | **`26`** | 上游精度假阳性 `1`（`task 40`）；上游 `<1` 假阴性 `1`（`task 2316`）；纯前缀 `3`；前缀+正文 `2`；无标记正文 `1` |
| `evo_sql` | `23` | `20` | `26` | `26` | **`26`** | 纯前缀 `1`；前缀+正文 `2`；官方宽容放行 `3` |
| **`evo_py`** | **`28`** | **`23`** | `40` | `39` | **`37`** | 精度假阳性 `1`（`task 40`）；负号假阳性 `2`（`task 2057, 2481`）；子集假阳性 `1`（`task 1460`）；上游 `<1` 假阴性 `1`（`task 2316`）；纯前缀 `5`；前缀+正文 `2`；无标记正文 `3` |

**全部 13 例上游评分器与 v3 严格审计的实质分歧（9 例假阳性 + 4 例假阴性）**：
- **上游精度降位/宽容假阳性（5 例）**：
  - `ds_star` · `task 7`（要求 6 位小数，真值 `89.999711`，预测 `90.000000`）；
  - `ds_star` · `task 32`（要求 3 位小数，真值 `1.429`，预测 `1.430`）；
  - `ds_star` / `rigor_py` / `evo_py` · `task 40`（要求 6 位小数，真值 `9.999566`，三组均预测 `10.000000`）。均因上游 `str(float(...))` 丢弃末尾零及 `rel_tol=1e-4` 放行。
- **上游负号丢弃假阳性（3 例）**：`autoschemakg_py`（`task 2481`）、`evo_py`（`task 2057`, `task 2481`），数值绝对值正确但正负号相反。
- **上游单词子集假阳性（1 例）**：`evo_py` · `task 1460`（真值 `C`，模型列出 `ACI A..G` 后最终结论回答 **`E`**）。
- **上游 `< 1` 舍入断点假阴性（4 例）**：`direct_py` / `rigor_py` / `autoschemakg_py` / `evo_py` · `task 2316`（`hard::fee_delta`，guidelines 要求 14 位小数，经 DuckDB 核验精确真值为 `32.52 × 18 / 10000 = 0.05853600000000`，四组均算得精确值 `0.05853600000000`，四舍五入至基准存储的 2 位真值 `0.06` 一致，仅因上游 `|x| < 1` 跳过舍入而被判错）。

> **强制收尾协议污染的单因素反事实拆解**：5 组 ReAct 中共 `31` 条“抽取后上游评分器判对但原样判错”（`off=False, ext_vend=True, aud_ext=True`）样本里，`26/31`（`83.9%`）发生在 `hit_turn_limit` 强制收尾轮；进一步做单因素反事实（仅剥离句首 `FINAL_ANSWER:` 前缀后再交由上游评分器）显示：**`15/31`** 仅因句首 `FINAL_ANSWER:` 前缀即导致原样判错，**`11/31`** 同时包含前置推理正文与 `FINAL_ANSWER:` 标记，**`5/31`** 为非前缀的正文/包装导致原样判错。

### 2.2 分题型实测总表（外侧为 `Audited-Extracted`，括号内为 `Official` 原样分）

| 题型分层 (N) | `ds_star` | `direct_py` | `autoschemakg_py` | `rigor_py` | `evo_sql` | **`evo_py`** |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `easy::fraud_analytics` (4) | 3/4 (3) | 3/4 (3) | 3/4 (2) | 3/4 (3) | **4/4 (4)** | **4/4 (4)** |
| `easy::general_analytics` (12) | 6/12 (9) | **11/12 (11)** | 10/12 (9) | 8/12 (9) | 8/12 (8) | 9/12 (10) |
| `easy::not_applicable` (2) | 1/2 (1) | 1/2 (0) | 1/2 (0) | 1/2 (0) | 1/2 (0) | 1/2 (0) |
| `hard::average_fee` (15) | 0/15 (0) | 0/15 (0) | 2/15 (2) | 4/15 (3) | 1/15 (1) | **6/15 (6)** |
| `hard::counterfactual_aci` (6) | 0/6 (0) | 0/6 (0) | 0/6 (0) | 0/6 (0) | 0/6 (0) | 0/6 (0) |
| `hard::fee_delta` (12) | 0/12 (0) | **4/12 (1)** | 3/12 (0) | 3/12 (1) | 1/12 (1) | 3/12 (1) |
| `hard::fee_ids` (16) | 0/16 (0) | 3/16 (0) | 0/16 (0) | 2/16 (0) | 5/16 (5) | **7/16 (3)** |
| `hard::general_analytics` (22) | 4/22 (4) | 3/22 (2) | 6/22 (6) | 5/22 (4) | 6/22 (4) | **7/22 (4)** |
| `hard::total_fees` (11) | 0/11 (0) | 0/11 (0) | 0/11 (0) | 0/11 (0) | 0/11 (0) | 0/11 (0) |
| **Easy (18)** | 10/18 (13) | **15/18 (14)** | 14/18 (11) | 12/18 (12) | 13/18 (12) | 14/18 (14) |
| **Hard (82)** | 4/82 (4) | 10/82 (3) | 11/82 (8) | 14/82 (8) | 13/82 (11) | **23/82 (14)** |
| **总分 (100)** | **`14%` (`17%`)** | **`25%` (`17%`)** | **`25%` (`19%`)** | **`26%` (`20%`)** | **`26%` (`23%`)** | **`37%` (`28%`)** |

---

## 3. 探索性双口径配对检验（McNemar Exact + Holm-Bonferroni 校正 + Bonett–Price 2012 95% CI）

> **统计口径说明**：以下 7 组对比属于**未预注册的探索性多重比较**。表内同时给出双侧精确 McNemar `raw_p`、同口径 7 项比较步降 **Holm–Bonferroni** `holm_p`，以及标准 **Bonett & Price (2012, Eq. 2)** add-1 配对比例差**未作多重校正的边际 95% 区间**（以 `diff_adj = (a_only - b_only)/(n + 2)` 为中心，属近似边际区间而非同时覆盖区间）。

| 对比组（n = 100） | `Official`（左独对 vs 右独对 / BP 95% CI / `raw_p` / `holm_p`） | `Audited-Extracted`（左独对 vs 右独对 / BP 95% CI / `raw_p` / `holm_p`） | 审慎探索性解读 |
| :--- | :---: | :---: | :--- |
| `rigor_py` vs `direct_py` | `6 vs 3`（`[-3.4%, +9.3%]`, `p=0.5078`, `holm=1.0`） | `8 vs 7`（`[-6.9%, +8.9%]`, `p=1.0000`, `holm=1.0`） | 未检测到显著差异 |
| `autoschemakg_py` vs `direct_py` | `6 vs 4`（`[-4.7%, +8.6%]`, `p=0.7539`, `holm=1.0`） | `6 vs 6`（`[-7.2%, +7.2%]`, `p=1.0000`, `holm=1.0`） | 未检测到显著差异 |
| `rigor_py` vs `autoschemakg_py` | `5 vs 4`（`[-5.4%, +7.4%]`, `p=1.0000`, `holm=1.0`） | `6 vs 5`（`[-6.0%, +7.9%]`, `p=1.0000`, `holm=1.0`） | 未检测到显著差异（不等于等价/持平） |
| `evo_py` vs `direct_py` | `13 vs 2`（`[+3.1%, +18.4%]`, `p=0.0074`, `holm=0.0517`） | `16 vs 4`（`[+3.1%, +20.5%]`, `p=0.0118`, `holm=0.0709`） | 未校正 `p<0.05`，Holm 校正后处于边缘（`0.05–0.07`） |
| `evo_py` vs `rigor_py` | `13 vs 5`（`[-0.6%, +16.3%]`, `p=0.0963`, `holm=0.4813`） | `14 vs 3`（`[+2.7%, +18.9%]`, `p=0.0127`, `holm=0.0709`） | 审计抽取未校正 `p<0.05`；两口径 Holm 校正后均 `>0.05` |
| `evo_py` vs `autoschemakg_py` | `13 vs 4`（`[+0.6%, +17.0%]`, `p=0.0490`, `holm=0.2943`） | `15 vs 3`（`[+3.5%, +20.1%]`, `p=0.0075`, `holm=0.0528`） | 双口径未校正 `p<0.05`，审计抽取 Holm 校正后边缘（`0.0528`） |
| `evo_py` vs `evo_sql` | `12 vs 7`（`[-3.9%, +13.7%]`, `p=0.3593`, `holm=1.0`） | `17 vs 6`（`[+1.4%, +20.2%]`, `p=0.0347`, `holm=0.1388`） | 审计抽取未校正 `p<0.05`；两口径 Holm 校正后均 `>0.05` |

> **关键方法学启示**：在 `n=100` 且做 7 组探索性多重比较时，`evo_py` 相对各基线呈现一致的正向点估计（`+11` 至 `+12` pp），但**在严格 Holm 家族校正下无一组低于 `0.05`**（`Official` 与 `Audited-Extracted` 的差异同时受前缀、正文包装与上游假阳性/假阴性共同影响）。因此下一阶段 v2 运行必须**预先指定有限主比较（如预注册主对比组）**。

---

## 4. 工具调用行为与 v1 接口不对称诊断

| 方法 | `ok` / `hit_turn_limit`（或 `exec_error`） | `browse_semantics` | `resolve_semantics` | `read_file` | `run_python` | `run_sql` | 均值 Prompt / Comp Tokens | 均值耗时 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `ds_star` | `88 / 12 (exec_error)` | — | — | — | — (`3.60` rounds) | — | `95,904 / 3,847` | `306.1s` |
| `direct_py` | `46 / 54` | `0.00` | `0.00` | `2.44` | `2.85` | `6.32` | `80,974 / 1,228` | `215.5s` |
| `rigor_py` | `48 / 52` | `1.16` | **`0.02`** | `2.40` | `2.19` | `5.21` | `78,909 / 1,355` | `82.0s` |
| `autoschemakg_py` | `50 / 50` | `1.10` | **`0.01`** | `2.45` | `2.73` | `4.32` | `80,947 / 1,572` | `68.3s` |
| `evo_sql` | `39 / 61` | `1.66` | `0.97` | `1.07` | `0.00` | `7.91` | `85,158 / 870` | `100.7s` |
| `evo_py` | `47 / 53` | `1.34` | **`0.95`** | `2.05` | `1.27` | `5.90` | `81,126 / 1,322` | `199.9s` |

> **修正后的行为观察与待验证假说（撤回“语义层被弃用/无价值”断言）**：
> 在 v1 实测中，`rigor_py` 与 `autoschemakg_py` 极少调用 `resolve_semantics`（`0.02`/`0.01` 次/题），而 `evo_py` 为 `0.95` 次/题。代码审查表明至少存在两重混杂假说，需在 v2 对称接口下单独拆解：
> 1. **v1 接口不对称**：v1 `RIGOR`/`AutoSchemaKG` 适配器的 `browse_semantics` 已将正文注释/样例三元组内联返回，且 `manifest()` 未引导两步调用；同时分词器丢弃单字母编码与单数字，AutoSchemaKG 缺少短 ID 与 passage 索引。
> 2. **信息条件与内容差异**：`RIGOR` 无外键与底表值域采样（0 对象属性），`AutoSchemaKG` 未绑定物理表列，而 `EvoOntology` 在建层期通过 SQL 探查固化了物理映射与约束。

---

## 5. 经复核的典型病例与全军覆没清单（48/100）

### 5.1 典型病例（证据字段已固化在 `offline_regrade_audit_20261202.json` 的 `case_evidence`）

1. **空列表通配漏召回（`task 1485`，`hard::fee_ids`，真值 `388` 条 fee ID）**：
   - `direct_py`、`rigor_py`、`autoschemakg_py` 三组均输出完全相同的 **`32` 条**显式匹配规则 ID（初版误写为 `10` 条，现已纠正并将 `item_count` 与 `first_10` 写入审计 JSON），漏掉了 `account_type=[]` / `aci=[]` 空列表通配规则；
   - `evo_sql` 与 `evo_py` 均完整输出全部 **`388` 条**正确 ID。
2. **金额占比 vs 笔数占比欺诈率口径分歧（`task 18`，`easy::fraud_analytics`，真值 `TransactPlus`）**：
   - `direct_py`、`rigor_py`、`autoschemakg_py` 均未从语义层获得金额公式绑定且未完整读取 `manual.md`，按笔数比例误算为 `SwiftCharge`；`evo_sql` 与 `evo_py` 均正确输出 `TransactPlus`。
3. **跨阵营共有的标量 NULL 通配盲区（`task 1275`，`hard::average_fee`，真值 `0.120609`）**：
   - `direct_py`、`rigor_py`、`autoschemakg_py` 与 `evo_py` 四组均算出同一个错误值 **`0.122408`**，均遗漏 `is_credit IS NULL` 通配规则（`evo_sql` 算得 `0.072001`，亦错）。
4. **纯文档概念题纠偏（`task 68`，`easy::general_analytics`，真值 `monthly_fraud_level`）**：
   - 复核轨迹与完整原文确认：**`evo_py` 同样读取了 `manual.md`**（`read_manual=True`），在 `hit_turn_limit` 轮输出了完整推理长文（正文已明确推出 `monthly_fraud_level`），但末行以 `Let` 结束、未形成 `FINAL_ANSWER:` 行（由于 v1 未记录 `finish_reason`，无法区分是 `max_tokens=512` 截断还是模型自行停止），导致抽取结果为 `Let`。因此撤回初版“全文档覆盖胜过种子题建层”的归因。

### 5.2 全军覆没清单（`v3_typed_audited_20261202` 口径：Union Oracle = `52/100`，`48/100` 题 0/6 全错）

| 题型分层 | 0/6 全错数 / 层总数 | 全错比例 | 完整 `task_id` 清单 |
| :--- | :---: | :---: | :--- |
| `easy::fraud_analytics` | `0 / 4` | `0.0%` | — |
| `easy::general_analytics` | `0 / 12` | `0.0%` | — |
| `easy::not_applicable` | `1 / 2` | `50.0%` | `71` |
| `hard::average_fee` | `6 / 15` | `40.0%` | `1275, 1280, 1294, 1295, 1300, 1615` |
| `hard::counterfactual_aci` | **`6 / 6`** | **`100.0%`** | `2708, 2713, 2719, 2728, 2770, 2771` |
| `hard::fee_delta` | **`7 / 12`** | **`58.3%`** | `2481, 2528, 2537, 2538, 2543, 2549, 2550` |
| `hard::fee_ids` | `5 / 16` | `31.2%` | `1470, 1685, 1704, 1756, 1780` |
| `hard::general_analytics` | `12 / 22` | `54.5%` | `1439, 1440, 1444, 1449, 1454, 1456, 1458, 1460, 2557, 2565, 2664, 2764` |
| `hard::total_fees` | **`11 / 11`** | **`100.0%`** | `1712, 1715, 1722, 1732, 1738, 1749, 1819, 1841, 1851, 1861, 1866` |
| **合计** | **`48 / 100`** | **`48.0%`** | 全部 48 题见 [offline_regrade_audit_20261202.json](file:///d:/semantic_layer/runs/offline_regrade_audit_20261202.json) |

**样本内观察到的 3 类主要失败模式**：
1. **端到端复杂费用核算链易断**（`hard::total_fees` 11/11、`hard::counterfactual_aci` 6/6、`hard::fee_delta` 7/12）：多步月度聚合分桶、空列表/标量 `NULL` 通配与多规则累加叠加 10 轮预算压力（`50%–61%` ReAct 题耗尽预算）。
2. **数值符号方向错误**：`fee_delta` 负值题（如 `task 2481`）在全部 6 组中全错（多组绝对值算对却符号相反）。
3. **建层未覆盖边缘物理规则组合**：在本次运行中，无论是描述性 OWL/KG 还是基于 10 题种子构建的 `EvoOntology`，均未能在本样本上覆盖 `is_credit IS NULL` 等边缘通配组合（作为后续方法设计的待验证问题，而非普遍能力上限断言）。

---

## 6. 经多轮复检加固并获签收的工程与审计修改清单

针对首轮审计及多轮独立复检发现的全部 P0 与阻断级 P1 问题，已在不修改 `external/` 任何上游源码的前提下完成如下加固，并通过本地 `18/18` 回归测试及 `aizoo` Codex（`gpt-6-astra`, `reasoning_effort=high`）终检准入签收（限定于“非对抗性常规 LLM 评测；对抗性原生逃逸需容器”边界）：

- **沙箱隔离与边界声明**（[sandbox.py](file:///d:/semantic_layer/dabstep_eval/sandbox.py)）：`run_sql` 启用 DuckDB 引擎级 `SET enable_external_access = false` + `SET lock_configuration = true` 硬锁外部文件与网络读取；`run_python` 彻底移除活 junction，改用每调用独立只读临时副本、清洗环境变量、锁定 `duckdb.default_connection` 及 `duckdb.connect`/`_duckdb.connect`（`allowed_directories=[tmp_dir]` + `enable_external_access=false` + `lock_configuration=true` + 拒绝宿主 DB 路径），并通过 `sys.addaudithook` 拦截 Python 对宿主工程路径（含 `tasks/stratified_100.jsonl`）、共享目录、`subprocess.Popen`/`os.system`/`socket.connect` 的访问（同时保证 `pandas`/`numpy`/`duckdb` 正常可用；并诚实声明 Windows 原生进程方案属应用层 + DuckDB 引擎级隔离，对抗性原生 C/`ctypes` 逃逸场景仍需 Linux/Docker 容器隔离）。
- **显式类型 + ULP 有界 `Decimal` 评分与离线审计**（[scorer.py](file:///d:/semantic_layer/dabstep_eval/scorer.py)、[regrade_audit.py](file:///d:/semantic_layer/dabstep_eval/regrade_audit.py)）：显式 `infer_answer_type`、`Decimal` 精确整数校验与 ULP 有界 `1e-12` 双精度噪声保护（跨数量级拒绝 `1000.000001` 与 `1e9.000001` 等一单位错答）、保留标点的分类比对、含千分位逗号的 grouped list 解析、修复空尾标与多行 payload 提取、分离 `legacy_union_v1_correct`、单因素反事实前缀标签、重复 `task_id` 报错、标准 Bonett–Price (2012) Eq. 2 边际 95% CI 与 Holm–Bonferroni 多重校正、`dev_noans` vs `stratified_100` 零重叠核验。
- **全依赖内容指纹、DS-STAR 顺序闭环与严格分析校验**（[llm.py](file:///d:/semantic_layer/dabstep_eval/llm.py)、[agents.py](file:///d:/semantic_layer/dabstep_eval/agents.py)、[run_eval.py](file:///d:/semantic_layer/dabstep_eval/run_eval.py)、[analyze_results.py](file:///d:/semantic_layer/dabstep_eval/analyze_results.py)）：DS-STAR 先完成严格 provenance 校验的 Analyzer 缓存构建，再计算最终不可变内容指纹（上游仓使用 `git -c core.quotepath=false ls-files -z` 解析未跟踪文件且对非零退出直接报错）并校验已有 resume 记录；`llm.py` 拒绝空 `message={}` 并先校验后记数；ReAct/DS-STAR 区分 `final_truncation_detected` 与 `any_call_truncated`、改名 `trace_log_truncated`、按任务隔离 `worker_error`；`analyze_results.py` 默认强制校验 `.meta.json` 全部必填字段、当前 `--tasks` 哈希、逐条记录指纹与跨 arm 一致性，并完整保留空结果文件的 `missing` 计数。
- **适配器端到端分页续读与完整 URI 保真**（[agents.py](file:///d:/semantic_layer/dabstep_eval/agents.py)、[baseline_layers.py](file:///d:/semantic_layer/dabstep_eval/baseline_layers.py)）：在模型可见的 `resolve_semantics` 工具 schema 中完整接入全部 9 项分页参数（调用 `EvoOntology` 时自动过滤多余分页键）；RIGOR 对 `restrictions` 以完整 `uri_expr` 结构化去重（杜绝跨命名空间 `p some Item` 合并）、保留 `range_uris` 及关系目标完整 URI、支持属性与限制项双分页；AutoSchemaKG 支持多 passage 列表分页、单 passage 命中居中窗口与字符偏移续读、三元组分页与 `deferred_mentions`。
- **建层缓存全元数据与产物哈希校验**（[build_rigor.py](file:///d:/semantic_layer/dabstep_eval/build_rigor.py)、[build_autoschemakg.py](file:///d:/semantic_layer/dabstep_eval/build_autoschemakg.py)）：`build_autoschemakg.py` 在 `--skip-extraction` 中逐项校验 `corpus_sha256`、`model`、`model_revision`、`max_workers`、`chunk_size`/`chunk_overlap` 与 `stage1_2_artifacts_sha256`，非 skip 构建拒绝静默复用已有 `kg_extraction/`。

**下一步**：当前工程与审计底座已通过 P0 清零准入签收，可随时冻结配置开展预注册的 v2 干净对照重跑，或直接进入新方法研发。
