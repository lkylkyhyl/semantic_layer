# KramaBench 104 题数据集独立审计报告（Codex `gpt-6.2-sol max`）

> **审计模型**：`gpt-6.2-sol` (`reasoning_effort=max`)｜**审计范围**：全 6 域 104 题 + 官方 `metrics.py` + 物理数据湖画像（**严格盲审，未向 Codex 暴露 Arm 1/Arm 2 分数**）
> **审计开销**：6 域逐题审计 + 跨领域总评，总计 `427,973` tokens

## 一、Codex (`gpt-6.2-sol max`) 总审意见

## 总评

盲审判定 **14/104 题（13.5%）可纳入语义层审计**。其中 **10 题（9.6%）是 T1 黄金候选**，可作为深度消融的主样本，另 4 题只适合作为窄范围或低杠杆对照。这个结果印证了师哥的判断。54 题有较高的语义杠杆，跨表联接、脏数据清洗和单位对齐都值得测。要把分差归因于语义层，数据来源和业务口径得锁定，金标得能独立复算，评分器得能判对错。能同时满足这些条件的题很少。

## 最致命的五个缺陷

1. **`metrics.py` 能给明显错答打满分。** 49 题有评分或容差风险。三个约为 `1e-13` 的天文金标，答 `0` 都能满分。百分号的换算随评分分支而变，有序列表交换位置也可能满分，部分列表指标还会除零。
2. **来源清单难以复现输入。** 37 题存在来源引用错误或遗漏。法律域 43 条引用中，40 条按原路径未命中，不少可从实际目录找回。环境域还有应纳入的年份被漏列，单查已列文件是否存在发现不了这类问题。
3. **题面、子题和金标会用不同口径。** 76 题规格不充分，争议涉及筛选条件、分母和统计粒度。一道法律题用全部报告作分母约得 `0.0097`，用身份盗窃报告作分母则复现金标 `0.0555`。模型按题面算也可能失分。
4. **建模与语义层能力混在同一个分数里。** 6 题带建模或统计标记，3 题归入 T3。预测、统计检验和科学计算的结果受模型选择和统计假设影响，汇总得分很难说明增益来自数据对齐还是建模方法。
5. **近一成题依赖 LLM 裁判。** 10 题（9.6%）带此标记。部分地名和真假题也交给 `gpt-5-mini` 裁决，裁判还可能返回 `None`，给复评引入额外变数。

## 论文怎么报

- **用拟定的 93 道客观题报总榜。** 沿用官方评分规则，公布入榜题单、排除理由、各域分数及分母。发榜前按实际评分路径核实 93 这个分母，并核对开放题与 LLM 裁判题是否重叠。
- **用 T1 做配对消融。** 先用全量原始数据独立复算 10 道候选题的金标，再冻结题单、数据版本、口径和容差。固定模型、数据、工具和预算，只切换语义层。建层阶段隔离题目、子任务和金标。报告逐题分差和胜平负，注明 10 题中有 5 题来自法律域。
- **把其余层级单列。** T2 的 46 题作为补充结果，写明成立条件，另列其中 4 道对照题。T3 的 3 题单报建模或科学计算表现。T4 的 45 题用于展示失效类型和代表案例。依赖 LLM 裁判的题另报得分及无效返回率。

## 二、全 6 域分档统计表（104 题全覆盖）

| Domain | 总题数 | T1 黄金语义核心 | T2 可审计(简/微瑕) | T3 ML/科研非语义 | T4 不可严谨审计 | 判定可审计 (`auditable=True`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **archeology** | 12 | **0** | 7 | 0 | 5 | **1** |
| **biomedical** | 9 | **0** | 6 | 0 | 3 | **2** |
| **environment** | 20 | **2** | 9 | 0 | 9 | **2** |
| **legal** | 30 | **5** | 14 | 0 | 11 | **5** |
| **wildfire** | 21 | **2** | 8 | 1 | 10 | **3** |
| **astronomy** | 12 | **1** | 2 | 2 | 7 | **1** |
| **TOTAL** | **104** | **10** | **46** | **3** | **45** | **14** |

## 三、独立交叉验证：现有 Arm 1 vs Arm 2 成绩按 Codex 盲审分档拆解

> 注：Codex 分配 T1–T4 标签时**完全看不到** Arm 1/Arm 2 成绩；以下交叉表由脚本事后独立投影计算，用于检验语义层增益是否精准落在 T1 核心子集。

| Codex 盲审分档 | 总题数 | 客观计分题 (n) | Arm 1 (裸考) | Arm 2 (Evo) | Net Δ (pp) | Fixed | Broken |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **T1 黄金可审计语义核心** | 10 | 10 | 60.0 | **80.0** | **+20.0** | +2 | -0 |
| **T2 可审计但偏简/有小瑕疵** | 46 | 46 | 46.8 | **55.7** | **+8.9** | +7 | -2 |
| **T3 机器学习/科学建模(非语义瓶颈)** | 3 | 3 | 16.7 | **0.0** | **-16.7** | +0 | -1 |
| **T4 不可严谨审计(主观裁判/严重歧义)** | 45 | 34 | 29.2 | **29.6** | **+0.4** | +2 | -1 |
| **合计：所有 `auditable=True` 题** | 14 | 14 | 64.3 | **78.6** | **+14.3** | +2 | -0 |

### Arm 2 救活题（Fixed）与带偏题（Broken）在 Codex 盲审里的真实归属
- **Fixed (11 题)**：
  - `environment-hard-11` (`0.000→1.000`) → **T2_AUDITABLE_CAVEAT_OR_SIMPLE** | `dirty_lake_aggregation` | flags=['underspecified_query_spec', 'gt_format_or_unit_hazard', 'high_semantic_layer_signal']
  - `environment-hard-12` (`0.000→1.000`) → **T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE** | `dirty_lake_aggregation` | flags=['underspecified_query_spec', 'evaluator_or_tolerance_hazard', 'gt_format_or_unit_hazard', 'data_sources_typo_or_missing', 'high_semantic_layer_signal']
  - `environment-hard-9` (`0.000→0.800`) → **T2_AUDITABLE_CAVEAT_OR_SIMPLE** | `dirty_lake_aggregation` | flags=['underspecified_query_spec', 'evaluator_or_tolerance_hazard', 'data_sources_typo_or_missing', 'high_semantic_layer_signal']
  - `legal-hard-14` (`0.000→1.000`) → **T2_AUDITABLE_CAVEAT_OR_SIMPLE** | `cross_file_join_cleaning` | flags=['data_sources_typo_or_missing', 'evaluator_or_tolerance_hazard', 'high_semantic_layer_signal']
  - `legal-hard-28` (`0.000→1.000`) → **T1_GOLD_SEMANTIC_CORE** | `cross_file_join_cleaning` | flags=['data_sources_typo_or_missing', 'high_semantic_layer_signal']
  - `wildfire-easy-1` (`0.000→1.000`) → **T2_AUDITABLE_CAVEAT_OR_SIMPLE** | `dirty_lake_aggregation` | flags=['evaluator_or_tolerance_hazard', 'high_semantic_layer_signal']
  - `wildfire-easy-2` (`0.000→1.000`) → **T1_GOLD_SEMANTIC_CORE** | `cross_file_join_cleaning` | flags=['high_semantic_layer_signal']
  - `wildfire-easy-3` (`0.000→0.308`) → **T2_AUDITABLE_CAVEAT_OR_SIMPLE** | `cross_file_join_cleaning` | flags=['underspecified_query_spec', 'evaluator_or_tolerance_hazard', 'high_semantic_layer_signal']
  - `wildfire-easy-9` (`0.776→0.908`) → **T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE** | `single_file_simple_query` | flags=['underspecified_query_spec', 'evaluator_or_tolerance_hazard']
  - `wildfire-hard-4` (`0.000→1.000`) → **T2_AUDITABLE_CAVEAT_OR_SIMPLE** | `cross_file_join_cleaning` | flags=['underspecified_query_spec', 'evaluator_or_tolerance_hazard', 'high_semantic_layer_signal']
  - `wildfire-hard-6` (`0.000→1.000`) → **T2_AUDITABLE_CAVEAT_OR_SIMPLE** | `cross_file_join_cleaning` | flags=['underspecified_query_spec', 'high_semantic_layer_signal']
- **Broken (4 题)**：
  - `archeology-hard-7` (`1.000→0.000`) → **T2_AUDITABLE_CAVEAT_OR_SIMPLE** | `cross_file_join_cleaning` | flags=['underspecified_query_spec', 'evaluator_or_tolerance_hazard', 'high_semantic_layer_signal'] — 需要把 `lat`、`lng` 对齐到 `Latitude (Y)`、`Longitude (X)`，对 `population > 100000` 且至少命中一个古城的现代城市按 `id` 计数一次。半径算法与边界包含规则缺失，标量 `274` 无法说明金标采用了哪套空间规则。
  - `astronomy-easy-3` (`1.000→0.000`) → **T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE** | `cross_file_join_cleaning` | flags=['evaluator_or_tolerance_hazard', 'high_semantic_layer_signal'] — 需通过 `File ID` 和 `Timestamp` 对齐初始状态表与 123 个密度切片，筛选 2015 年可用午夜记录和 `Altitude (km)`，并清除空值及 `9.99E32`。`Success` 对 `7.95e-13` 接受 `0`，无需完成连接和清洗也能得满分。
  - `biomedical-hard-3` (`1.000→0.000`) → **T2_AUDITABLE_CAVEAT_OR_SIMPLE** | `cross_file_join_cleaning` | flags=['underspecified_query_spec', 'high_semantic_layer_signal'] — 在 `B-APM subtypes` 对 `APP_Z_score` 取极小值，再以 `idx` 联接临床年龄。分题加入入组且组织型为 `Endometrioid` 或 `Serous` 的限制，并直接给出 `S019`，摘录不足以确认筛选前后是否取到同一病例。
  - `wildfire-hard-16` (`0.500→0.000`) → **T3_ML_OR_SCIENTIFIC_NON_SEMANTIC** | `domain_scientific_calc` | flags=['ml_or_stats_modeling', 'underspecified_query_spec', 'evaluator_or_tolerance_hazard'] — 筛除未知 `cause` 并按 `region` 建列联表后，核心输出是卡方独立性检验统计量和 p 值。父题只要求两个数字，子题才要求三位小数，而 `f1` 对金标 `[6.326, 0.787]` 使用 `1e-6` 相对阈值，可能拒绝合理的未舍入结果。

## 四、常见缺陷标签频次（104 题）

| 缺陷 / 特征标签 | 命中题数 |
| :--- | :---: |
| `high_semantic_layer_signal` | 83 |
| `underspecified_query_spec` | 76 |
| `evaluator_or_tolerance_hazard` | 49 |
| `data_sources_typo_or_missing` | 37 |
| `gt_format_or_unit_hazard` | 24 |
| `hidden_domain_convention` | 11 |
| `llm_judge_dependent` | 10 |
| `trivial_single_table` | 6 |
| `ml_or_stats_modeling` | 6 |

## 五、分领域系统性隐患与逐题审计明细

### archeology（12 题）
- **域级结论**：12 道主任务均由 `Success` 评分，按现有题面和评分契约，T1 为 0，T2 为 7，T3 为 0，T4 为 5。`archeology-easy-10` 可纳入严格消融作为低杠杆的分组对照，`archeology-easy-4` 最接近 Gold，其工作簿清洗有明确的语义价值，官方评分却能接受偏离题面精度的数值。主要噪声来自历法和空间匹配口径、主问题与子任务的规则分歧，以及缺少可核验的历史归属映射。内联剖面和答案预览支持规则审计，整表金标仍待独立复算。
- **系统性隐患**：
  - `[P0 / query_design]` 跨表题需要把气候表的 `Age_ky` 与放射性碳表的 `date` 或校正区间对齐，题面缺少共同历元和区间取年规则。增长比例题另有分母问题，`Age_ky` 样例已出现不等间隔，按观测转移与按逐年时点计数是不同口径。（涉及 `3` 题：archeology-hard-1, archeology-hard-2, archeology-hard-5）
  - `[P0 / gt_quality]` `archeology-hard-1-6` 的插值网格是 `-7580` 至 `-4050`，`archeology-hard-1-7` 在其子区间 `-4462` 至 `-4055` 求均值，两步之间缺少由马耳他首末记录确定平均区间的依据。`archeology-hard-9` 指定取文件末条匹配记录，`archeology-hard-9-6` 指定取最高数字排名，两条规则可能选中不同记录。（涉及 `2` 题：archeology-hard-1, archeology-hard-9）
  - `[P0 / query_design]` `worldcities.csv` 提供现代国家名称，历史交战主体缺少可核验的归属映射。同年起止记录如何判定满一年、冲突如何计入 800 至 1400 年窗口、同主体的重叠记录如何合并，均会影响计数。单一整数金标 `422` 无法检验题目同时要求的国家归属。（涉及 `1` 题：archeology-hard-12）
  - `[P1 / query_design]` `0.1` 度半径可按平面经纬度距离或球面角距离计算，两种规则可能产生不同的匹配集合。`archeology-hard-7` 还将恰好位于阈值上的记录留给实现决定，`archeology-hard-9` 已明确使用严格小于。（涉及 `2` 题：archeology-hard-7, archeology-hard-9）
  - `[P1 / evaluator]` 比较非零数值且至少一端是浮点数时，`Success` 接受绝对差小于 `1e-6` 或小于两端最大绝对值的 `1e-4`。因此 `0.015649` 对六位小数金标 `0.015648` 得满分，浮点预测 `274.01` 对整数金标 `274` 也得满分。两端均为整数时要求数值相等。（涉及 `10` 题：archeology-hard-1, archeology-hard-2, archeology-easy-3, archeology-easy-4, archeology-hard-5, archeology-hard-7, archeology-easy-8, archeology-hard-9）
  - `[P1 / evaluator]` 各题的 `list_exact` 子任务有独立评分风险。列表分支中，空预测使 `Precision` 和 `Recall` 返回二元组，常规路径返回四元组。数值比较遇到零目标会除零，`Recall` 遇到非空预测和空目标列表也会除零。`F1` 在列表分支忽略顺序且允许复用预测项，因此增长标记 `[1, 0]` 对 `[0, 1]` 可得满分。（涉及 `12` 题：archeology-hard-1, archeology-hard-2, archeology-easy-3, archeology-easy-4, archeology-hard-5, archeology-easy-6, archeology-hard-7, archeology-easy-8）
  - `[P1 / evaluator]` `archeology-hard-12-6` 使用 `list_approximate`。`F1Approximate` 对字符串目标调用 `gpt-5-mini` 判定释义，发生异常时可直接返回零分。该风险作用于重叠冲突列表子任务，主任务仍由 `Success` 比较计数。（涉及 `1` 题：archeology-hard-12）
  - `[P1 / schema]` `climateMeasurements.xlsx` 的 `Sheet1` 在 `R4` 标单位、`R5` 才列字段名。`radiocarbon_database_regional.xlsx` 中 `Cal. BC 1 sigma` 和 `Cal. BC 2 sigma` 各有重名列，同一记录可含多个校正区间。西西里样例的 `Latitude=12.78651`、`Longitude=38.1101` 提示坐标轴序需核验。（涉及 `4` 题：archeology-hard-1, archeology-hard-2, archeology-easy-4, archeology-hard-5）
  - `[P2 / evaluator]` `try_convert_to_number` 在调用 `str_to_float` 前剥去 `%`，所以 `Success` 接受 `38.42%` 对当前金标 `38.42`，并拒绝 `0.3842`。直接调用 `str_to_float` 的指标会把 `38.42%` 解析成 `0.3842`，百分号的含义随指标而变。（涉及 `1` 题：archeology-hard-2）
  - `[P2 / evaluator]` `Success` 对非数值文本去首尾空白并转小写，保留重音、标点和 Unicode 编码差异。`Sao Paulo` 与金标 `São Paulo` 会判为不同，题面允许读者在 `city` 与 `city_ascii` 两种命名字段间作选择。（涉及 `1` 题：archeology-easy-6）
  - `[P2 / metadata]` 全部已列 `data_sources` 均命中磁盘。`archeology-hard-2` 登记了 `radiocarbon_database_regional.xlsx`，题面未指定它如何限定统计范围。`archeology-easy-4-4` 也索要该表年份，主任务只登记了 `climateMeasurements.xlsx`，极值查询可在气候表内完成。（涉及 `2` 题：archeology-hard-2, archeology-easy-4）

| Task ID | Tier | Archetype | Auditable | Leverage | Flags | Audit Note |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| `archeology-hard-1` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `hidden_domain_convention`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 用 `Region` 定位马耳他记录，再把放射性碳日期与气候表 `Age_ky` 对齐，才能确定 `K` 的取值范围。线性插值已指定，首末日期的取法以及逐年均值或连续时间加权均值的选择仍会改变结果。 |
| `archeology-hard-2` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `dirty_lake_aggregation` | ❌ | `medium` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | `ODP 967 wet-dry index` 的相邻观测差分可以直接计算，题面要求的却是年份占比。时间方向、逐年化规则、统计窗口及首条、持平和缺测值的分母处理均未定义。 |
| `archeology-easy-3` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `medium` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | `Barrington Atlas Rank` 的 `4 or 5` 有明确换算规则，原列还出现了 `-`。`-` 是否落在 `Country=Greece` 的子集及其均值分母处理仍待核实，`Success` 也会接受 `3.133` 对金标 `3.1333`。 |
| `archeology-easy-4` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `high` | `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 工作簿清洗后，题面可直接落实为先最小化 `ODP 967 Dust proxy`，再最小化 `ODP 967 wet-dry index`，读取同一行的 `Ca`（ppm）。`Success` 会把 `207879` 对金标 `207878.8774` 判为正确，四位小数要求因此无法由官方得分验收。 |
| `archeology-hard-5` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `hidden_domain_convention`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 按 `Culture`、`Species` 选择人类样本后，最北并列取较晚年份、最近年并列取最大 `Al` 的规则已给定。`Latitude` 的轴序仍需核验，`date` 或多段校正区间如何转换为与 `Age_ky` 可比较的单一年份也未确定。 |
| `archeology-easy-6` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `single_file_simple_query` | ❌ | `low` | `trivial_single_table`, `evaluator_or_tolerance_hazard`, `gt_format_or_unit_hazard` | 在 `worldcities.csv` 筛 `lat < 0` 和 `lng < 0` 后取最大 `population`，语义层增益很小。金标采用 `São Paulo` 的带重音形式，题面未指定输出应取 `city` 还是 `city_ascii`。 |
| `archeology-hard-7` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 需要把 `lat`、`lng` 对齐到 `Latitude (Y)`、`Longitude (X)`，对 `population > 100000` 且至少命中一个古城的现代城市按 `id` 计数一次。半径算法与边界包含规则缺失，标量 `274` 无法说明金标采用了哪套空间规则。 |
| `archeology-easy-8` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `medium` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | `Select Bibliography` 需要按分号拆分，样例同时出现 `Hansen and Nielsen 2004` 与 `Hansen and Nielsen 2004.`，按字面去重会把它们算成两项。题面未定义标点和引文别名的归一规则，因而无法单凭题面确认金标 `55` 的计数口径。 |
| `archeology-hard-9` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 文件末条与最高数字 `Barrington Atlas Rank` 是两套匹配规则，且 `-` 在择行前还是择行后剔除会影响配对。空间规则、缺失处理和 `Pearson` 或 `Spearman` 的选择共同决定这个描述性相关系数。 |
| `archeology-easy-10` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `single_file_simple_query` | ✅ | `low` | `trivial_single_table` | 按 `country` 求 `AVG(population)` 再取最大组即可形成可复核的单表基线。常规 `AVG` 跳过解析为 `NULL` 的空字段，保留 `Nordvik` 样例中的数值 `0`。 |
| `archeology-easy-11` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `medium` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | `capital` 有 `primary`、`admin`、`minor` 和空值，只有子任务明确把候选限定为 `primary`。按 `country` 取最大 `population` 所在行再平均 `lat` 时，并列最大值的择行规则仍待定义。 |
| `archeology-hard-12` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `open_ended_subjective` | ❌ | `low` | `llm_judge_dependent`, `underspecified_query_spec`, `hidden_domain_convention`, `evaluator_or_tolerance_hazard`, `gt_format_or_unit_hazard` | 把 `Conflict` 中的历史主体归入现代 `country` 需要题目未提供的映射，同年记录与重叠冲突的处理还会改变计数。主任务金标只有整数 `422`，无法验收归属结果，重叠冲突列表子任务另用含 LLM 判定的 `f1_approximate`。 |

### biomedical（9 题）
- **域级结论**：按母题和官方计分合同，9 题中 T1 为 0 道、T2 为 6 道、T3 为 0 道、T4 为 3 道。九题均绑定确定性指标，样本键联接、宽表对齐和对数单位转换具有真实的语义层价值，但现行合同下仅 `biomedical-easy-2` 和 `biomedical-hard-7` 适合作为窄范围消融对照。主要噪声来自母题与分题口径冲突、位点级提问配基因级金标，以及评分器的类型分流和浮点容差。15 条声明来源均唯一命中磁盘文件，内联样行和答案预览支持合同审计，完整金标仍未经独立复算。
- **系统性隐患**：
  - `[P0 / gt_quality]` `hyperactivated.csv` 的 `protein` 和 `G-FDA approved drugs` 的 `gene_name` 支持基因层联接，金标 `CDK12`、`SMARCA4` 也处于该粒度。题目要求具体蛋白位点，所示联接缺少样本级位点键和位点靶向证据，药表列也未提供逐药审批状态。（涉及 `1` 题：biomedical-hard-8）
  - `[P1 / evaluator]` `list_exact` 同时绑定 `f1`、`precision` 和 `recall`。预测为原生空列表时，`Precision` 和 `Recall` 返回二元组，常规路径返回四元组。双方均为字符串时，两者使用 ROUGE-1，`F1` 则比较归一化后的整串。数值列表分支遇到零金标还可能除零，该分支与这两题的字符串金标无关。实际触发路径取决于调用方传入的类型。（涉及 `2` 题：biomedical-hard-4, biomedical-hard-8）
  - `[P1 / evaluator]` `Success` 的浮点分支允许绝对差小于两数最大绝对值的 `1e-4`，因此四位小数金标 `2.6563` 会接受 `2.6564`。`try_convert_to_number` 将 `-0.8003975%` 解析成 `-0.8003975`，导致它无法匹配等值的小数金标 `-0.008003975`。（涉及 `2` 题：biomedical-hard-5, biomedical-easy-9）
  - `[P1 / query_design]` 相关题固定了样本筛选和舍入位数，相关系数定义仍可取 Pearson 或 Spearman。APP-Z 母题可直接按全表取极小值，分题额外引入入组及组织型限制，两种范围是否得到同一病例未经核验。（涉及 `2` 题：biomedical-hard-1, biomedical-hard-3）
  - `[P1 / query_design]` FIGO 题混用组织学等级与分期，且年龄边界在 `>70` 和 `>=70` 间漂移。FDR 题同时开放了指标列与聚合粒度，`FDR.phos` 和 `FDR.prot` 在同一行就可取不同值，按位点行平均与按基因等权也对应不同估计量。（涉及 `2` 题：biomedical-easy-6, biomedical-easy-9）
  - `[P2 / evaluator]` `string_exact` 使用 `Success`，对分期代码只做首尾去空白和小写化。金标 `IA` 接受 `ia`，等义的 `FIGO IA` 会得零分。（涉及 `1` 题：biomedical-easy-6）
  - `[P1 / schema]` 临床表和 `B-APM subtypes` 的 `idx` 是样本键，蛋白组矩阵的 `idx` 是蛋白或位点键，样本 ID 位于列头。`Samples_With_Peptide` 需要先拆分，`hyperactivated.csv` 则使用 `sample_id`。矩阵同时含 `NA` 和数值零，必须保留二者的区别。（涉及 `5` 题：biomedical-hard-1, biomedical-hard-3, biomedical-hard-4, biomedical-hard-5, biomedical-hard-8）
  - `[P1 / metadata]` `biomedical-hard-3-4` 直接给出病例 `S019`。将分题文字纳入零题库语义层会泄漏极小值对应的候选病例。（涉及 `1` 题：biomedical-hard-3）
  - `[P2 / schema]` `D-SE-acetyl` 的首行 `BRD8` 是数据，分题的表头措辞容易导致多扣一行。全域发现还会遇到 `1-s2.0-S0092867420301070-mmc2.xlsx` 的 `README` 所列、实际工作簿中缺席的 `C-acetyl-proteomics`。（涉及 `1` 题：biomedical-hard-7）

| Task ID | Tier | Archetype | Auditable | Leverage | Flags | Audit Note |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| `biomedical-hard-1` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `high_semantic_layer_signal` | 以 `Case_excluded` 和 `Proteomics_Tumor_Normal` 确定入组肿瘤样本，按样本列名对齐 `A-global-proteomics` 的 `PLK1` 与 `B-phospho-proteomics` 的 `CHEK2-S163`，成对剔除 `NA`。四位小数已明确，Pearson 与 Spearman 的选择仍缺少约定。 |
| `biomedical-easy-2` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `single_file_simple_query` | ✅ | `low` | `trivial_single_table` | 在 `UCEC_CPTAC3_meta_table_V2.1` 通过 `Case_excluded`、`Proteomics_Tumor_Normal` 和 `Histologic_type` 筛选，以 `Proteomics_Participant_ID` 为患者粒度求年龄均值。可作单表队列筛选对照，摘录未覆盖年龄列，`68.5` 尚未独立复算。 |
| `biomedical-hard-3` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `medium` | `underspecified_query_spec`, `high_semantic_layer_signal` | 在 `B-APM subtypes` 对 `APP_Z_score` 取极小值，再以 `idx` 联接临床年龄。分题加入入组且组织型为 `Endometrioid` 或 `Serous` 的限制，并直接给出 `S019`，摘录不足以确认筛选前后是否取到同一病例。 |
| `biomedical-hard-4` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | `C-Alternate Splice Junctions` 明示目标肽的 `Samples_With_Peptide` 为 `S028,S034,S040`，拆分后按临床 `idx` 联接并取不同的 `Histologic_Grade_FIGO`。三例等级未出现在摘录中，且 `list_exact` 的空列表返回形状和字符串分流会影响官方计分。 |
| `biomedical-hard-5` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 按 `idx` 联接入组的 `Serous` 肿瘤与 `B-APM subtypes`，对 `Log2_variant_per_Mbp` 逐值计算 `2**x` 后取中位数，偶数样本时交换运算顺序可能改变结果。`Success` 会接受与金标不同的四位小数答案，削弱了题面指定精度的判别力。 |
| `biomedical-easy-6` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `dirty_lake_aggregation` | ❌ | `medium` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `gt_format_or_unit_hazard` | 题面把组织学等级称作 `FIGO_stage`，样表中的 `Histologic_Grade_FIGO` 与 `Path_Stage_Primary_Tumor-pT` 分别记录等级与分期相关信息，金标 `IA` 采用分期口径。母题的 `>70` 与分题的 `>=70` 冲突，`Success` 还会将 `FIGO IA` 判错。 |
| `biomedical-hard-7` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `single_file_simple_query` | ✅ | `medium` | `high_semantic_layer_signal` | `README` 将 `D-SE-acetyl` 标为已筛出的显著基因，首行 `BRD8` 是数据，按 `header=0` 读取会漏计它。`max_row=16` 已与金标相同，因此母题适合作为工作表定位与无表头摄取的窄对照。 |
| `biomedical-hard-8` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `gt_format_or_unit_hazard`, `high_semantic_layer_signal` | `hyperactivated.csv` 可用 `sample_id` 对齐临床 `idx`，再用 `protein` 对齐 `G-FDA approved drugs` 的 `gene_name`，得到基因层交集。金标 `CDK12`、`SMARCA4` 缺少位点标识，药物申报关联也不足以证实具体位点被 FDA 批准药物直接靶向。 |
| `biomedical-easy-9` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `dirty_lake_aggregation` | ❌ | `medium` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `gt_format_or_unit_hazard` | `F-SS-phospho` 同时提供 `FDR.phos` 和 `FDR.prot`，母题也未固定按 `Feature` 行平均还是先按 `Gene` 聚合再等权平均。分题提示先按基因聚合，但仍未锁定 FDR 列，百分比表达还会触发 `Success` 的尺度错误。 |

### environment（20 题）
- **域级结论**：20 题中，`environment-easy-3` 和 `environment-easy-5` 可按题面与评分合同入金核，9 题属于 T2，9 题属于 T4。T3 为 0，本域的 Pearson 题主要依赖观测配对和聚合粒度，相关系数本身是描述性计算。年度分区、站点级脏表头和 EJ 联接提供了真实的语义层信号，但主子题口径冲突、源清单错误和评分器输入分支显著压缩了可用题集。分级依据内联数据剖面与 `answer_preview`，金核用于论文前仍需全量复算，重点核验跨年海滩匹配键和四地降雨最大值。
- **系统性隐患**：
  - `[P0 / evaluator]` 唯一的近似型主问要求 `True` 或 `False`，却由 `llm_paraphrase` 调用 `gpt-5-mini` 评分，评分依赖外部模型判断，并可能返回 `None`。（涉及 `1` 题：environment-hard-18）
  - `[P0 / gt_quality]` 声明的答案类型与金标对象冲突。`environment-hard-12` 声明 `numeric_exact`，海滩名仍可走 `Success` 的字符串分支。`environment-hard-20` 声明 `string_exact`，原生列表走按序相等比较，序列化字符串与原生列表比较会失分。外层是否强制类型，内联材料未交代。（涉及 `2` 题：environment-hard-12, environment-hard-20）
  - `[P0 / gt_quality]` 可见子题与主问使用了不同的筛选集合。`environment-hard-12-7` 计有雨时的超标样本，主问筛无雨。`environment-hard-13-7` 的少于三次超标会纳入全合格日。现有预览无法确认参考值实际使用的谓词。（涉及 `2` 题：environment-hard-12, environment-hard-13）
  - `[P0 / query_design]` 三个主问的目标量存在实质冲突。Wollaston 的离散采样记录缺少计算合格时长所需的状态区间。降雨相关题的夏季月配对与子题的年度配对分别最多有 9 和 3 个观测。年际差值题用 `True` 或 `False` 回答相同还是不同，缺少明确的命题极性。（涉及 `3` 题：environment-easy-4, environment-hard-14, environment-hard-19）
  - `[P0 / metadata]` `environment-easy-6` 题面覆盖到 2023，清单只列 2002–2022，盘上有 2023 文件。`environment-hard-17` 清单列 2016，两个子题指定 2006。两题的 `missing_data_sources` 均为空，因为存在性检查只检验已列路径，参考值实际使用的年份仍待复核。（涉及 `2` 题：environment-easy-6, environment-hard-17）
  - `[P1 / metadata]` `carson-beach-datasheet.csv` 与 `m-street-beach-datasheet.csv` 在清单中匹配不到文件，物理文件为 `carson_beach_datasheet.csv` 和 `m_street_beach_datasheet.csv`。按清单字面读取会漏掉两个海滩的数据。（涉及 `3` 题：environment-hard-8, environment-hard-9, environment-hard-12）
  - `[P1 / evaluator]` `list_exact` 的三个指标对序列化预测的处理不一致。目标为原生列表时，`F1` 可解析列表字符串，`Precision` 和 `Recall` 会走不支持的类型分支。空列表预测可使后二者返回二元组，常规路径返回四元组。数值目标含零时相对误差可除零，`Recall` 遇空目标和非空预测也可除零。两题的已知金标均为非空年份或地名列表，零除属于边界风险。（涉及 `2` 题：environment-easy-2, environment-hard-9）
  - `[P1 / evaluator]` `Success` 经 `try_convert_to_number` 先剥掉 `%`，会把 `5.14%` 读成 `5.14`。直接调用 `str_to_float` 则得到 `0.0514`。百分值、比例小数和百分点的等价表示因评分路径而异，带 `pp` 的百分点答案也无法走数值解析。（涉及 `6` 题：environment-easy-1, environment-easy-4, environment-easy-6, environment-hard-7, environment-hard-8, environment-hard-17）
  - `[P2 / evaluator]` `Success` 的非零浮点比较允许 `abs_diff < max(abs(predicted), abs(target)) * 1e-4` 等条件，容差随数值量级变化。未舍入的 `0.2062` 会输给参考值 `0.206`，而超出整数答案域的 `255.01` 可以命中 `255`。评分结果依赖输出舍入和类型。（涉及 `11` 题：environment-easy-1, environment-easy-3, environment-easy-4, environment-easy-6, environment-hard-7, environment-hard-8, environment-hard-10, environment-hard-11）
  - `[P2 / evaluator]` 可见子题把可精确核对的文件名、列名或数列交给近似指标。`f1_approximate` 对字符串金标调用 LLM，对数字项使用 1% 相对容差，按年返回的数列可在错位时保留分数。此项的影响范围是子题评分。（涉及 `13` 题：environment-easy-1, environment-easy-2, environment-easy-3, environment-easy-4, environment-easy-5, environment-easy-6, environment-hard-7, environment-hard-8）
  - `[P1 / schema]` 港湾表的标题行、站点行与重复的 `Tag`、`Enterococcus` 列须联合解析。雨量在日期行粒度，菌数在站点观测粒度，共用雨量会随展开重复。空 `Tag` 可与有效测量共存，空测量和带 `<` 或 `>` 的检测限记录须区分。（涉及 `6` 题：environment-hard-8, environment-hard-9, environment-hard-10, environment-hard-11, environment-hard-12, environment-hard-13）
  - `[P1 / schema]` EJ 表同时有 `Percent of population in EJ BGs` 和 `Percent of EJ block groups`，两列对应不同分母。联接 `Community` 与 `Municipality` 后须核对样本覆盖，未匹配项的处理会改变入组样本。（涉及 `2` 题：environment-hard-7, environment-hard-10）
  - `[P1 / schema]` `monthly_precipitations_*.csv` 的 `Year` 混有 `Mean`、`Max`、`Min`，月份列混有数值和带年份的极值文本。应先识别真实年份和可解析月值，再计算季节总量或逐月中位数。各地区的缺测码与填补年份范围仍需核验。（涉及 `6` 题：environment-easy-5, environment-hard-14, environment-hard-17, environment-hard-18, environment-hard-19, environment-hard-20）
  - `[P1 / query_design]` 主子题的边界定义不一致。EJ 分组的 `>50`、`<25` 在子题中变成 `>=50`、`<=25`。港湾标准的失败条件由主问推出为 `>=104`，相关子题写 `>104`。分数是否受影响取决于有效样本中是否命中边界。（涉及 `3` 题：environment-hard-7, environment-hard-8, environment-hard-9）

| Task ID | Tier | Archetype | Auditable | Leverage | Flags | Audit Note |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| `environment-easy-1` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `single_file_simple_query` | ❌ | `low` | `trivial_single_table`, `underspecified_query_spec` | 对子题而言，`water-body-testing-2013.csv` 中 `Violation='yes'` 的行数除以样本行数即可求得超标比例，`4.796` 采用百分值。实际临时闭滩需要另有状态记录，此表只提供超标标记。 |
| `environment-easy-2` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `medium` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard` | 合并 22 个年度分区后用 `Beach Type Description='Fresh'` 计算 `Violation` 样本率。子题支持按全期样本汇总构造基准，主问未明确年均与样本加权的区别及比较时的舍入顺序，年份列表的评分还依赖输入类型。 |
| `environment-easy-3` | `T1_GOLD_SEMANTIC_CORE` | `cross_file_join_cleaning` | ✅ | `medium` | `high_semantic_layer_signal` | 按记录的 `Beach Name` 对齐 2012 与 2013 两表，仅在两年都有样本的集合内比较 `Violation` 样本率，`255` 的整数类型与计数题一致。复算时可用 `Community Code` 检查跨市同名是否会改变匹配。 |
| `environment-easy-4` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `dirty_lake_aggregation` | ❌ | `medium` | `underspecified_query_spec`, `gt_format_or_unit_hazard` | `Sample Date` 与 `Violation` 支持估算 Wollaston 的采样合格率，题面中的合格时长比例需要采样间隔里的状态信息。子题以年度记录数与超标率推导 `86`，时间分母与跨年加权口径仍无可复算定义。 |
| `environment-easy-5` | `T1_GOLD_SEMANTIC_CORE` | `dirty_lake_aggregation` | ✅ | `medium` | `high_semantic_layer_signal` | 从四份 `monthly_precipitations_*.csv` 识别地区和 2020 年观测行，将混合类型的 `Jun`、`Jul`、`Aug` 转为数值并比较累计雨量。参考值 `Ashburnham` 属于题面给出的规范地名集合。 |
| `environment-easy-6` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `dirty_lake_aggregation` | ❌ | `medium` | `underspecified_query_spec`, `gt_format_or_unit_hazard` | `data_sources` 只覆盖 2002–2022，盘上有 `water-body-testing-2023.csv`。复核 `5.14` 需要确认是否纳入 2023，以及对 `Marine` 年率等权平均还是汇总样本，百分值口径只在子题写明。 |
| `environment-hard-7` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `gt_format_or_unit_hazard`, `high_semantic_layer_signal` | 用 `Community` 和 `Municipality` 对齐 `Marine` 样本与 `Percent of population in EJ BGs`，需要核验未匹配样本。主问的 `>50`、`<25` 与子题的 `>=50`、`<=25` 在边界处分组不同，`10.87` 的百分点口径见子题。 |
| `environment-hard-8` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `high` | `underspecified_query_spec`, `data_sources_typo_or_missing`, `high_semantic_layer_signal` | 展开各站点的 `Tag` 和 `Enterococcus` 后，在可判定的失败样本中计算 `1-Day Rain > 0` 的比例。主问的失败阈值为 `>=104`，子题用 `>104`，两条文件名还需按盘上路径修正。 |
| `environment-hard-9` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `high` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `data_sources_typo_or_missing`, `high_semantic_layer_signal` | 须将 `Pleasure Bay @ Broadway`、`Pleasure Bay @ Flagpole` 和 `Castle Island Playground` 映射到对应海滩，再对 2020–2024 年有有效观测的海滩判定样本是否全合格。子题用 `>104`，主问失败条件为 `>=104`，缺测和检测限记录也需要明确判定规则。 |
| `environment-hard-10` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 按 EJ 人口比例筛选后，将 `3-Day Rain` 与 `Enterococcus` 配对，题面明确 `<x` 取 `x/2`、`>x` 取 `x`。清单只列 `wollaston_beach_datasheet.csv` 一份雨量数据表，合格海滩覆盖、完整观测对及同日多站点的权重仍需核验。 |
| `environment-hard-11` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `high` | `underspecified_query_spec`, `gt_format_or_unit_hazard`, `high_semantic_layer_signal` | 应从 `Pleasure Bay @ Broadway` 和 `Pleasure Bay @ Flagpole` 取失败观测，`Castle Island Playground` 属于另一海滩。两个站点共享同日的 `1-Day Rain`，按失败样本或按失败日求均值会赋予同日不同权重，参考值 `0.37` 的雨量单位也未明示。 |
| `environment-hard-12` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `dirty_lake_aggregation` | ❌ | `high` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `gt_format_or_unit_hazard`, `data_sources_typo_or_missing`, `high_semantic_layer_signal` | 主问筛 `3-Day Rain=0`，`environment-hard-12-7` 要求的是有三日降雨时的超标数，参考排名的筛选路径由此存疑。`Wollaston Beach` 是字符串金标，虽然声明为 `numeric_exact`，`Success` 收到两个字符串时仍可比较。 |
| `environment-hard-13` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `dirty_lake_aggregation` | ❌ | `high` | `underspecified_query_spec`, `high_semantic_layer_signal` | 主问要求同一 `Date` 至少有一个有效站点 `<104`，且另一个 `>=104`。`2024-09-01` 的 `North`、`Middle`、`South` 均为 `<10`，子题的少于三次超标会纳入这类全合格日，因此该子题口径无法验证 `11`。 |
| `environment-hard-14` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `high_semantic_layer_signal` | 题面的夏季月度对齐最多产生 9 个年–月配对，`environment-hard-14-7` 的 Pearson 计算使用年度率和年度雨量，最多 3 个配对。参考标签 `Marine` 需要在明确定义的聚合粒度上复算。 |
| `environment-hard-15` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `medium` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 题面要求四年均有样本，子题提示先求各年超标率再平均，主问未锁定权重、`Beach Name` 规范化及并列处理。`Success` 忽略大小写和外侧空白，但省略 `Damon Pond Beach (DCR)` 的括号后缀会失分。 |
| `environment-hard-16` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `medium` | `underspecified_query_spec`, `high_semantic_layer_signal` | 可从 22 年内曾观测到的 `Marine` 海滩集合减去曾有 `Violation='yes'` 的集合，题面明确缺年视为安全。子题要求标准化 `Beach Name`，跨年别名和跨市同名的归并规则关系到计数 `60` 的复现。 |
| `environment-hard-17` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `high_semantic_layer_signal` | 须由 `monthly_precipitations_chatham.csv` 选出夏季雨量最大年，清单指向 `water-body-testing-2016.csv`，两个子题却指定 2006。参考值 `47.37` 对应的年份及 `Sample Date` 夏季过滤范围需要重新验证。 |
| `environment-hard-18` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `llm_judge_dependent`, `underspecified_query_spec`, `high_semantic_layer_signal` | 主问只收 `True` 或 `False`，`string_approximate` 将评分交给 `llm_paraphrase`。复核 `True` 需要明确跨城雨量与 `Fresh` 超标率的聚合方式、三个相邻年度的方向匹配，以及零变化的处理。 |
| `environment-hard-19` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `gt_format_or_unit_hazard`, `high_semantic_layer_signal` | 主问要求用 `True` 或 `False` 回答两年相同还是不同，两种命题极性都能解释参考标签 `False`。主问的最大年际变化还可读作最大有符号增长，子题则明确取绝对值并报告后一年。 |
| `environment-hard-20` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `gt_format_or_unit_hazard`, `high_semantic_layer_signal` | 通过 `Community` 对齐最少雨城市后，主问仍缺污染指标和并列排名规则，子题给出了按 `@` 清洗 `Beach Name` 并计算超标率的线索。`string_exact` 配的是列表金标，`Success` 对原生列表按序比较，常见的序列化字符串提交会与原生列表失配。 |

### legal（30 题）
- **域级结论**：以可从物理目录恢复的来源路径为准，并按主任务的官方评分契约分级，30 题中有 5 项 T1、14 项 T2、0 项 T3、11 项 T4。Gold 核心检验分段 CSV 解析、单位转换、实体键匹配和跨表口径对齐，内联剖面仅支持部分金标复算。30 题均至少有一条来源引用未命中，实质噪声还来自报告类别替换、分母错置、都会区重复计数和评分器对答案表示的依赖。线性插值和比例重加权均为算术步骤，多题复用同一 FTC 表族，零题库消融应将题目、子任务规则和金标留在构建语义层的输入之外。
- **系统性隐患**：
  - `[P1 / metadata]` 43 条来源引用中 40 条未命中，每道题至少有一条。物理剖面中的同名表位于 `csn-data-book-2024-csv/CSVs/` 下，MSA 引用还存在 `Data` 与 `data` 的大小写差异、未补全的通配路径和自然语言路径。按原字符串定位会失败，剖面支持修复大量引用，未命中本身不足以证明文件缺失。（涉及 `30` 题：legal-hard-1, legal-hard-2, legal-easy-3, legal-easy-4, legal-easy-5, legal-hard-6, legal-hard-7, legal-hard-8）
  - `[P1 / schema]` 标题、空行、脚注和多个子表与数据行混排，默认读表会产生 `Unnamed` 列并混入非数据行。`2024_CSN_Top_Three_Identity_Theft_Reports_by_Year.csv` 的 `Theft Type,Year` 与实值顺序相反，其他表还混用千分位、`$M`、百分号和汇总行。（涉及 `8` 题：legal-easy-4, legal-easy-5, legal-hard-6, legal-hard-7, legal-easy-19, legal-hard-22, legal-easy-25, legal-hard-28）
  - `[P0 / query_design]` `metropolitan_statistics.html` 的剖面为 `tables_found=0`，插值所需人口表和匹配集合均缺少可核验记录。主问允许任选两个已知年份，子任务固定 2020 年普查与 2024 年估计，`legal-hard-1-8` 又将平均报告数改为每十万人平均率。（涉及 `2` 题：legal-hard-1, legal-hard-2）
  - `[P1 / schema]` 州文件名表示州与 MSA 的归属关系，`Metropolitan Area` 表示都会区实体，名称可带多州代码。全国汇总、州内比较和跨表连接各自需要正确的粒度，直接拼接求和可能重复计数，按 MSA 名称连接前也需检查键的唯一性。（涉及 `8` 题：legal-hard-1, legal-hard-2, legal-hard-14, legal-hard-15, legal-hard-16, legal-hard-24, legal-hard-29, legal-hard-30）
  - `[P0 / query_design]` 若干题用 `Fraud` 指称 `Fraud & Other` 或 `Identity Theft` 表中的指标。来源区分这些口径，MSA 合并值缺少拆分 `Fraud` 所需的信息，2024 年前三类身份盗窃的历史序列也无法确立全体欺诈类别的增幅排序。（涉及 `5` 题：legal-easy-4, legal-hard-6, legal-hard-7, legal-hard-29, legal-hard-30）
  - `[P0 / gt_quality]` `legal-easy-19` 的 0.523 超过以全部欺诈报告为分母时约 0.380 的上界。`legal-easy-21` 累加可重叠的盗窃分型，无法得到去重人数。`legal-hard-22` 的 0.0555 可用全部身份盗窃报告作分母复现，以全部报告为分母则约为 0.0097。（涉及 `3` 题：legal-easy-19, legal-easy-21, legal-hard-22）
  - `[P1 / schema]` 2024 年 `Fraud`、`Identity Theft`、`Other` 三项计数之和为 6,495,932，类别表脚注给出的 Sentinel 总量为 6,471,708。两个分母不可直接互换，现有证据也不足以确定差额成因。（涉及 `4` 题：legal-easy-10, legal-easy-11, legal-easy-20, legal-hard-22）
  - `[P1 / query_design]` 阈值和比例的操作口径没有统一。部分子任务把 `≥` 改成 `>`，累计类别占比缺少报告间重叠信息，反事实重加权对已舍入的 `Percentage` 和年龄缺失分母敏感。（涉及 `6` 题：legal-easy-10, legal-easy-12, legal-hard-17, legal-hard-18, legal-easy-19, legal-easy-20）
  - `[P0 / evaluator]` 三道主任务的 `string_approximate` 均调用 `GPTInterface(model="gpt-5-mini")` 做 `llm_paraphrase`，缺少可从代码重放的实体等价判据。子任务的 `f1_approximate` 对字符串也调用模型，数值元素则按 1% 相对误差匹配，主任务分级不能由子任务的指标替代。（涉及 `3` 题：legal-hard-2, legal-hard-23, legal-easy-25）
  - `[P1 / evaluator]` `list_exact` 的 `precision` 和 `recall` 对空预测返回二元组，非空列表分支返回四元组。两者在匹配数值零时可能除零，`recall` 对空目标和非空预测也可能除零，所列主任务的金标均非空且不含数值零。双方以字符串传入时，`f1` 比较整串，`precision` 和 `recall` 改用 ROUGE-1，容器类型可改变分数。（涉及 `3` 题：legal-easy-10, legal-hard-14, legal-easy-26）
  - `[P1 / evaluator]` `success` 对浮点数启用约 `1e-4` 的相对容差，`1097.40` 可通过金标 `1097.47`，浮点形式的 `32545.0` 可通过整数金标 `32542`。`try_convert_to_number` 先剥除 `%`，使 `40%` 按 40 比较，直接调用 `str_to_float` 的近似指标则按 0.4 比较。字符串分支只去除首尾空白并忽略大小写，内部逗号仍影响得分。（涉及 `7` 题：legal-hard-1, legal-hard-6, legal-easy-13, legal-hard-17, legal-hard-18, legal-easy-20, legal-hard-24）
  - `[P2 / evaluator]` `numeric_approximate` 的 MAE、MSE 和 `rae_score` 是确定性标量分数，无法判定是否严格输出指定小数位。`legal-hard-23-6` 要求逐州密度却声明此标量类型，实际答值的容器类型在预览中不可核验。（涉及 `2` 题：legal-easy-3, legal-hard-23）
  - `[P2 / metadata]` `legal-hard-22` 末个子任务的 ID 为 `legal-easy-21-7`。按 ID 前缀归属证据或评分会把该步骤误挂到另一主任务。（涉及 `2` 题：legal-hard-22, legal-easy-21）

| Task ID | Tier | Archetype | Auditable | Leverage | Flags | Audit Note |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| `legal-hard-1` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `gt_format_or_unit_hazard`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | `metropolitan_statistics.html` 的剖面未检出表格，主问未固定插值端点或 MSA 去重规则，`legal-hard-1-8` 又把平均报告数改成每十万人平均率。金标 `13427.5676` 缺少可复算的匹配集合，`success` 在该量级允许约 1.34 的差值，远宽于四位小数。 |
| `legal-hard-2` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `data_sources_typo_or_missing`, `llm_judge_dependent`, `underspecified_query_spec`, `high_semantic_layer_signal` | 最大率对应的 MSA 原可按实体键评分，主任务却使用 `llm_paraphrase`，且插值所需人口表未获剖面证实。全国表可见 Miami 为 903、Atlanta 为 690，金标 Atlanta 仍需用题设的插值和匹配集合独立复核。 |
| `legal-easy-3` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `single_file_simple_query` | ❌ | `low` | `data_sources_typo_or_missing`, `evaluator_or_tolerance_hazard` | 从 `2024_CSN_Number_of_Reports_by_Type.csv` 取两年 `Identity Theft ` 值，`1135291 / 86250` 四舍五入为 `13.1628`，可用内联数据复算。主任务的 `numeric_approximate` 给连续误差分数，语义层的实际贡献主要限于表头和数值解析。 |
| `legal-easy-4` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `dirty_lake_aggregation` | ❌ | `medium` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `high_semantic_layer_signal` | `2024_CSN_Data_Contributors.csv` 的 `FTC` 分段确有 `FTC - Web Reports (Fraud & Other)`，子任务还把标签误写为 `Faaud & Others`。金标对应的筛选口径包含 `Other`，该来源无法拆出题面所问的纯 `Fraud` 数。 |
| `legal-easy-5` | `T1_GOLD_SEMANTIC_CORE` | `dirty_lake_aggregation` | ✅ | `high` | `data_sources_typo_or_missing`, `high_semantic_layer_signal` | `2024_CSN_Fraud_Reports_by_Payment_Method.csv` 要恢复方法表表头，解析 ` Total $ Loss ` 中的 `$2,089M` 等金额，并排除 `# of Reports with Payment Method` 汇总行。题面明确要求按方法加总并以整数百万美元输出。 |
| `legal-hard-6` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `single_file_simple_query` | ❌ | `medium` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | `2024_CSN_Top_Three_Identity_Theft_Reports_by_Year.csv` 的 `Theft Type,Year` 表头顺序与实值相反，限定到身份盗窃的 `Credit Card` 行后即可计算明确的两年比值。主问使用范围更宽的 `credit card frauds`，且 `success` 对 `1.1413` 会接受相邻的四位小数值。 |
| `legal-hard-7` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `dirty_lake_aggregation` | ❌ | `medium` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `high_semantic_layer_signal` | 来源只追踪 2024 年前三类身份盗窃的五年序列，`Bank Account` 即使在该子集领先，也无法回答全体欺诈类别的相对增幅排名。`legal-hard-7-7` 还把比较年份写成了 2024 对 2024。 |
| `legal-hard-8` | `T1_GOLD_SEMANTIC_CORE` | `cross_file_join_cleaning` | ✅ | `high` | `data_sources_typo_or_missing`, `high_semantic_layer_signal` | 将州目录中的 `Florida.csv` 与全国 `2024_CSN_Metropolitan_Areas_Fraud_and_Other_Reports.csv` 按同一 Miami MSA 对齐，比较 `# of Reports`，全国表另列的 `Reports per 100K Population` 无须参与。内联剖面可核实全国值 171462，佛州对应行需用全表复核。 |
| `legal-easy-9` | `T1_GOLD_SEMANTIC_CORE` | `dirty_lake_aggregation` | ✅ | `medium` | `data_sources_typo_or_missing`, `high_semantic_layer_signal` | 从 `2024_CSN_Report_Count.csv` 识别实际表头、去除尾注并解析 `# of Reports`，按 `Year` 排序后在指定窗口计算同比。可见的 2001 年到 2002 年增幅约为 69.46%，全序列最大值仍需用未展示年份复核。 |
| `legal-easy-10` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `medium` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 主问的 `at least 50%` 对应 `≥ 0.5`，`legal-easy-10-6` 改为 `> 0.5`，剖面不足以核实是否有边界年。按三列计数推导的年合计也应与官方总量口径区分，返回年份列表还触发 `list_exact` 的类型和空预测分支。 |
| `legal-easy-11` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `medium` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `high_semantic_layer_signal` | 严格大于一半及 `Yes`/`No` 的输出契约清楚，`total reports` 仍需指定为三类列值之和或官方年总量。两种 2024 年分母均使 `Other ` 低于一半，无法据此验证其余年份的 `No`。 |
| `legal-easy-12` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `medium` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `gt_format_or_unit_hazard`, `high_semantic_layer_signal` | `2024_CSN_Report_Categories.csv` 的前两项 `Percentage` 累计为 38.45%，前三项为 51.52%，因此按公布占比累加可复现 `3`。配套表脚注允许多类别申报，剖面没有报告级交集，无法验证前三类对去重报告的覆盖率。 |
| `legal-easy-13` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `medium` | `data_sources_typo_or_missing`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 清洗 ` # of Reports ` 后取类别计数的最大值和最小值，题面明确要求保留两位小数。金标 `1097.47` 的 `success` 容差约为 0.11，足以让不同的两位小数结果得满分。 |
| `legal-hard-14` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `data_sources_typo_or_missing`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | `new_england_states.csv` 确定六州文件范围，`distinct` 明确要求合并后按 MSA 去重，这是真正的多文件语义任务。三个官方 `list_exact` 指标对空预测和字符串容器的处理不一致，纳入严格消融前需验证评分调用方的处理。 |
| `legal-hard-15` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `high` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `high_semantic_layer_signal` | 应从 `Metropolitan Area` 解析多州代码，并按唯一 MSA 汇总 `# of Reports`。子任务预览未展示跨州文件重复行的处理规则，无法确认 `593524` 是否按唯一 MSA 复算得到。 |
| `legal-hard-16` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `high` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `high_semantic_layer_signal` | 主问明确多州 MSA 在各所属州分别计入，并限定至少两个 MSA。`Delaware` 的可复算定义还须明确分母为州文件内各 MSA 的 `# of Reports` 合计，该值与包含非都会区的州全量或按州拆分的 MSA 报告数口径不同。 |
| `legal-hard-17` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 将 `2024_CSN_Report_Count.csv` 的 2007 年总量乘以 `Auto Related` 的 2024 年占比即可，直接读已舍入的 `Percentage` 和以精确计数重算占比可能得到不同整数。浮点预测还会让 `success` 接受与 `32542` 相差数份报告的结果。 |
| `legal-hard-18` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 三表重加权需要区分全体身份盗窃报告与年龄已知子集，`2024_CSN_Identity_Theft_Reports_by_Age.csv` 说明后者只占 86%，选择不同分母足以改变取整结果。主问的 40 岁及以上应纳入 `40 - 49` 整档，子任务却使用了 `greater than 40`。 |
| `legal-easy-19` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `dirty_lake_aggregation` | ❌ | `high` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `gt_format_or_unit_hazard`, `high_semantic_layer_signal` | 按全部 2600678 份欺诈报告作分母，即使分子纳入全部 987520 份有损失报告，占比也只有约 0.380，金标 `0.523` 因而要求另一分母。子任务还把区间改写为低于 500 美元，并把小数位数从三位改成四位。 |
| `legal-easy-20` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `single_file_simple_query` | ❌ | `low` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `gt_format_or_unit_hazard`, `evaluator_or_tolerance_hazard` | 按三类计数之和计算，2024 年 `Fraud ` 占约 40.04%，`2024_CSN_Report_Type.csv` 刊载 40.2%，金标 `40` 隐含整数百分比舍入。末个子任务却要求四位小数的比例，`success` 接受 `40%` 对 `40`，会拒绝 `0.4004` 对 `40`。 |
| `legal-easy-21` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `dirty_lake_aggregation` | ❌ | `medium` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `gt_format_or_unit_hazard`, `high_semantic_layer_signal` | `2024_CSN_State_Identity_Theft_Reports.csv` 明示可申报多个 `Theft Type`，子任务对 Alabama 的 `# of Reports` 求和只能得到分型计次数，无法推出独立报案人数。州类别表另列 13596 份 `Identity Theft` 报告并排除州特定贡献者，不能为 `15387` 的人数口径背书。 |
| `legal-hard-22` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `gt_format_or_unit_hazard`, `high_semantic_layer_signal` | `Back Account` 对应实表的 `Bank Account`，`New Accounts` 的 `# of Reports` 为 62982。除以全部身份盗窃报告 1135291 可复现金标 `0.0555`，按题面和末个子任务的全部报告口径计算则为 `0.0097`。 |
| `legal-hard-23` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `data_sources_typo_or_missing`, `llm_judge_dependent`, `high_semantic_layer_signal` | 按 `State` 合并两张排名表并合计 `Reports per 100K Population` 时，必须保留未列入名次的 DC 和 PR。主任务对可按辖区键判定的 `District of Columbia` 使用 `llm_paraphrase`，引入了与连接和口径准确性无关的判分变量。 |
| `legal-hard-24` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `data_sources_typo_or_missing`, `evaluator_or_tolerance_hazard`, `gt_format_or_unit_hazard`, `high_semantic_layer_signal` | 先按辖区合计两张州表的 `# of Reports`，再到胜出辖区的身份盗窃 MSA 文件取最大值。金标的 `Anaheim CA` 省略了剖面所示 MSA 名称格式中的州代码前逗号，如果原行写作 `Anaheim, CA`，`success` 会拒绝按源表返回的同一实体。 |
| `legal-easy-25` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `dirty_lake_aggregation` | ❌ | `medium` | `data_sources_typo_or_missing`, `llm_judge_dependent`, `high_semantic_layer_signal` | 从 `Military Branch` 分段解析 `Median Fraud Loss` 的货币格式后取最大值，任务本身是客观排序。官方 `llm_paraphrase` 仍将 `U.S. Space Force` 的实体匹配交给模型。 |
| `legal-easy-26` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `medium` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | `2024_CSN_State_Top_Ten_Report_Categories.csv` 没有正式 `Rank` 列，应按州比较清洗后的 `# of Reports`，题面未规定最高计数并列时的处理。六州金标需要全表复算，`list_exact` 的空预测和字符串容器分支也需核验。 |
| `legal-easy-27` | `T1_GOLD_SEMANTIC_CORE` | `dirty_lake_aggregation` | ✅ | `medium` | `data_sources_typo_or_missing`, `high_semantic_layer_signal` | 在 `2024_CSN_State_Top_Ten_Report_Categories.csv` 中按 CSV 引号规则解析含逗号的 `Prizes, Sweepstakes and Lotteries`，匹配 `Category` 后对州去重计数。前 500 行剖面不足以独立复核金标 `27`，计算边界和整数输出均明确。 |
| `legal-hard-28` | `T1_GOLD_SEMANTIC_CORE` | `cross_file_join_cleaning` | ✅ | `high` | `data_sources_typo_or_missing`, `high_semantic_layer_signal` | 从军人表的欺诈类别分段取 `Imposter Scams` 分子，以军人三类报告合计 213831 作分母，对照全国类别表的 13.07%。这里可按各自全部报告对齐分母，主任务用 `string_exact` 判定 `Yes` 或 `No`。 |
| `legal-hard-29` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `dirty_lake_aggregation` | ❌ | `high` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `high_semantic_layer_signal` | `State MSA Fraud and Other data` 只给出 `Fraud and Other` 合并报告数，无法计算纯欺诈占比。金标 Washington MSA 又跨 DC、VA、MD、WV，`its own state` 未指定如何归属或如何取得州内分母。 |
| `legal-hard-30` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `data_sources_typo_or_missing`, `underspecified_query_spec`, `high_semantic_layer_signal` | 两组州文件可按 MSA 键对齐，但其比较量是 `Identity Theft` 与 `Fraud and Other`。即使所有 MSA 的身份盗窃报告都不超过合并数，仍可能超过纯 `Fraud` 数，因此金标 `No` 缺少题面所需的证据。 |

### wildfire（21 题）
- **域级结论**：按父题题干和官方评分契约，21 题中有 2 道 Gold、8 道带保留或简单题、1 道统计检验题、10 道不适合确定性语义审计的题。Gold 信号来自跨图层空间对齐和 NOAA/NIFC 年度对账，`wildfire-hard-11` 可作为低杠杆的单表对照。41 条 `data_sources` 引用均唯一命中文件，主要噪声来自评分器的类型与百分比处理、题干遗漏的统计粒度，以及用受威胁结构数替代实际损失。内联剖面足以核查字段、部分算术和评分路径，完整金标仍需全量记录和几何复算。
- **系统性隐患**：
  - `[P0 / evaluator]` 四道 `string_approximate` 父题由 `llm_paraphrase` 调用 `gpt-5-mini` 裁决，裁决结果还可能为 `None`。即使题目只有一个地名或二元答案，官方得分也依赖模型裁决。（涉及 `4` 题：wildfire-hard-7, wildfire-hard-12, wildfire-easy-13, wildfire-hard-18）
  - `[P0 / evaluator]` `Success` 的 `try_convert_to_number` 先移除 `%`，所以 `4.65%` 被读成 `4.65`，与比例金标 `0.0465` 比较失败。`numeric_approximate` 的三个指标直接使用 `str_to_float`，因此 `32.76%` 被读成 `0.3276`，与百分点金标 `32.76` 比较时产生大误差。（涉及 `2` 题：wildfire-hard-19, wildfire-hard-20）
  - `[P1 / evaluator]` `Success` 对两个整数执行精确比较，但数字字符串会转换为浮点数，随后可通过 `abs_diff < max(abs(p), abs(t)) * 1e-4`。因此数值字符串 `7805000` 可匹配整数金标 `7805421`，`2064.90` 也可匹配要求精确到分的 `2065.10`。（涉及 `2` 题：wildfire-easy-1, wildfire-hard-4）
  - `[P1 / evaluator]` `list_exact` 下 `Precision` 和 `Recall` 的空预测分支返回二元组，其余常见分支返回四元组，按四元组解包的调用会失败。两者收到两个字符串时改用 ROUGE-1，数值匹配遇到零目标值会除零，`Recall` 还可能因空目标集合除零。`F1` 按元素匹配且忽略顺序，对数值使用 `1e-6` 相对误差阈值，因而无法验证排名顺序，也可能拒绝比舍入金标更精确的数值。（涉及 `3` 题：wildfire-easy-3, wildfire-hard-16, wildfire-hard-21）
  - `[P2 / evaluator]` `numeric_approximate` 的 MAE、MSE 和 `RAEScore` 都连续计分，题面的小数位要求没有对应的验收规则。`RAEScore` 用目标绝对值作分母，小量级金标对绝对误差更敏感，零目标会走异常分支并返回 0。本域这五道父题的金标均为非零。（涉及 `5` 题：wildfire-hard-6, wildfire-easy-9, wildfire-hard-14, wildfire-hard-17, wildfire-hard-19）
  - `[P1 / schema]` `noaa_wildfires_monthly_stats.csv` 的表头前有 `Title` 和 `Missing:-999`。多份 NIFC `.csv` 实际以制表符分隔，数值内部含千位逗号，部分字段另有 `$`、`N/A` 或列名星号。默认逗号解析在剖面中已产生单列伪表。（涉及 `5` 题：wildfire-easy-1, wildfire-hard-4, wildfire-hard-5, wildfire-hard-6, wildfire-hard-7）
  - `[P0 / gt_quality]` 所示 NOAA 事件表提供 `prim_threatened_aggregate` 等受威胁结构计数，实际受损住宅数和实际财产损失金额缺乏对应观测。按州和月份连接 `ZHVI.csv` 可以构造价值代理量，仍需要独立的受损或毁损数据才能核验实际损失。（涉及 `2` 题：wildfire-hard-20, wildfire-hard-21）
  - `[P1 / gt_quality]` 2020 年两张 NIFC 分火因面积表的 `Total` 相加为 `12,447,086` 英亩，`nifc_wildfires.csv` 的 `Acres` 为 `10,122,336`，相差 `2,324,750`。该差额涉及异常值金标所在年份，需要核查分因表和年度总表的统计范围。（涉及 `1` 题：wildfire-hard-7）
  - `[P0 / query_design]` 题面遗漏了会改变结果的观测粒度或分母。低湿日死亡问题只有事件级死亡数，州级不安全 AQI 比例依赖阈值和县级监测覆盖的汇总方式，降雨与控火的匹配缺少公里级火场边界及未匹配事件的分母规则。（涉及 `3` 题：wildfire-easy-9, wildfire-hard-14, wildfire-hard-19）
  - `[P0 / query_design]` 火季迁移和强相关的二元结论缺少预先定义的判据。压制策略题要求因果归因，列出的事件级天气控制项只支持估计条件关联，因果解释还需要识别假设。（涉及 `3` 题：wildfire-hard-12, wildfire-easy-15, wildfire-hard-18）
  - `[P1 / metadata]` `wildfire-hard-4-6` 将最高单位成本改成最高总成本，`wildfire-hard-5-1` 将跳过行数的问题标为 `list_exact`，州级火灾计数题还列入面积表。`wildfire-hard-20-6` 的题面直接给出 `Expected answer: 5`，暴露了被评估的中间值。（涉及 `4` 题：wildfire-hard-4, wildfire-hard-5, wildfire-hard-10, wildfire-hard-20）
  - `[P2 / metadata]` 多道可以客观评分的父题把文件定位子题标为 `string_approximate` 或 `list_approximate`。后者的 `f1_approximate` 对字符串目标调用 LLM，对数值目标使用 1% 相对误差，所以把分解轨迹纳入评分会引入父题评分没有的模型依赖。（涉及 `8` 题：wildfire-hard-11, wildfire-hard-14, wildfire-easy-15, wildfire-hard-16, wildfire-hard-17, wildfire-hard-19, wildfire-hard-20, wildfire-hard-21）

| Task ID | Tier | Archetype | Auditable | Leverage | Flags | Audit Note |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| `wildfire-easy-1` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `high` | `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 需跳过 `noaa_wildfires_monthly_stats.csv` 的前置信息，按 `YYYYMM` 识别连续三个自然月，并依据 `Missing:-999` 处理缺测。题目有很强的解析与日历语义信号，但 `Success` 的浮点分支能给相差 421 英亩的数字字符串满分。 |
| `wildfire-easy-2` | `T1_GOLD_SEMANTIC_CORE` | `cross_file_join_cleaning` | ✅ | `high` | `high_semantic_layer_signal` | 统一 `usa.gpkg` 和 `nifc_geographic_areas.gpkg` 的 CRS，将 `usa_adm2` 按 `adm1_id` 聚合到州级，再用 `intersects` 计数各 `GACCAbbreviation` 对应的去重州。题面明确了空间谓词及缩写输出，`EACC` 有清晰的 `string_exact` 验收口径。 |
| `wildfire-easy-3` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 州内按 `GACCAbbreviation` 去重才能正确计数，父题的 `fall into` 到子题才明确为 `intersects`，仅接触边界是否计入会影响口径。`f1` 的无序匹配适合并列州名集合，但官方 `precision` 和 `recall` 对空预测返回不同长度的元组。 |
| `wildfire-hard-4` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 按 `Year` 对齐两表后，2023 年的总压制开支 `3,166,300,000` 除以人为火灾面积 `1,533,245` 可得 `2065.10`，其中分子覆盖所有火因，题干遗漏了这一范围。`2065.1` 与 `2065.10` 数值等价，但 `Success` 容许约 0.20 美元的偏差，无法落实精确到分的要求。 |
| `wildfire-hard-5` | `T1_GOLD_SEMANTIC_CORE` | `cross_file_join_cleaning` | ✅ | `high` | `high_semantic_layer_signal` | 将 NOAA 月度 `Number of Fires` 汇总到年，清洗 NIFC `Fires` 的千分位，再按共同完整年份求 `NOAA − NIFC` 的均值。NOAA 的 2025 年部分月份没有 NIFC 年值可配，整数金标 `-1039` 表示 NOAA 平均少报 1,039 起，`Success` 在该量级无法接受相邻整数。 |
| `wildfire-hard-6` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `high_semantic_layer_signal` | 主要工作是把 NOAA 月表对齐到 NIFC 的 `Year`，在共同年度计算火灾次数和面积的两列有符号差。题干未指定 Pearson 或 Spearman，也未说明缺月年的处理，`numeric_approximate` 给出连续误差而无三位小数验收规则。 |
| `wildfire-hard-7` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `llm_judge_dependent`, `underspecified_query_spec`, `high_semantic_layer_signal` | 两张分火因面积表需对齐 `Year`、区域列名和 `N/A`，父题还遗漏了绝对 Z-score、标准差口径和缺测年份规则。金标 `Northwest, 2020` 由 `llm_paraphrase` 判分，其所在年份的分因面积合计与 NIFC 年度表也存在显著差额。 |
| `wildfire-easy-8` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `medium` | `hidden_domain_convention`, `high_semantic_layer_signal` | 应以原始 `cause` 比较 `L` 与 `H`，字典中的 `cause_ind=0` 同时包含自然、未知及雷击火因。超过 100 英亩可用面积单位换算或已核实阈值含义的 `gt_100` 判定，所给剖面仅展示 `gt_100=1` 的样本，未明示该标志的单位定义。 |
| `wildfire-easy-9` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `single_file_simple_query` | ❌ | `medium` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard` | 父题问低湿日的死亡数，`avrh_mean` 和 `fatalities_last` 的记录粒度却是火灾事件。子题将金标 `-0.0059` 的口径指定为低湿事件均值减总体事件均值，日级量缺少对应观测，且该小量级目标对 `RAEScore` 的绝对偏差尤为敏感。 |
| `wildfire-hard-10` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `medium` | `underspecified_query_spec`, `high_semantic_layer_signal` | 应将 `wildfire_total_fires_p45_54.csv` 的 `Total Fires` 与 `democratic_vs_republican_votes_by_usa_state_2020.csv` 按州对齐，`Wildfire_Acres_by_State.csv` 提供的是面积口径。父题省略了 2020 年党派划分、计数覆盖范围和缺失州规则，子题才要求用 0 处理空计数。 |
| `wildfire-hard-11` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `single_file_simple_query` | ✅ | `low` | `trivial_single_table` | `Wildfire_Acres_by_State.csv` 每个 `State` 一行，`Total Acres Burned / Population` 可直接排序，两个空面积值在排除或按零处理时均无法超过正值最大项。可用作人均口径的低杠杆对照。 |
| `wildfire-hard-12` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `domain_scientific_calc` | ❌ | `low` | `llm_judge_dependent`, `ml_or_stats_modeling`, `underspecified_query_spec` | `start_date` 支持分析火季变化，但父题未规定比较期、如何处理跨年季节、何种分布变化算迁移，或作出 `Yes` 的统计判据。子题估计年度均值和标准差，最终 `No` 由 `llm_paraphrase` 判分。 |
| `wildfire-easy-13` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `single_file_simple_query` | ❌ | `none` | `llm_judge_dependent`, `trivial_single_table` | `cleaned_helicopter_requests_by_region.csv` 已按区域汇总，`Great Basin Area` 的 `Total Helicopter Requests` 为表内唯一最大值 232，三个额外汇总类别均为 0。父题仍用 `llm_paraphrase` 裁决这个可直接核验的唯一名称。 |
| `wildfire-hard-14` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `hidden_domain_convention`, `high_semantic_layer_signal` | `generally unsafe` 未说明是否纳入 `Unhealthy for Sensitive Groups Days`，也未定义州级比例是县级比例等权平均、按 `Days with AQI` 加权，还是按州日历日计算。州级连接和缺失面积清理可以复现，相关系数 `0.65` 对应的统计量仍缺少唯一口径。 |
| `wildfire-easy-15` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `domain_scientific_calc` | ❌ | `medium` | `underspecified_query_spec`, `hidden_domain_convention` | 以 `start_date` 选取 7 月起火事件后，可计算 `hec` 与 `wind_med` 的相关系数。`strongly correlated` 缺少系数选择和强度阈值，`string_exact` 只能匹配 `No`，无法核验作出该判定的规则。 |
| `wildfire-hard-16` | `T3_ML_OR_SCIENTIFIC_NON_SEMANTIC` | `domain_scientific_calc` | ❌ | `medium` | `ml_or_stats_modeling`, `underspecified_query_spec`, `evaluator_or_tolerance_hazard` | 筛除未知 `cause` 并按 `region` 建列联表后，核心输出是卡方独立性检验统计量和 p 值。父题只要求两个数字，子题才要求三位小数，而 `f1` 对金标 `[6.326, 0.787]` 使用 `1e-6` 相对阈值，可能拒绝合理的未舍入结果。 |
| `wildfire-hard-17` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `gt_format_or_unit_hazard`, `high_semantic_layer_signal` | `station_verified_in_psa` 是整数，`NWS ID` 有 `041018` 这类带前导零的值，`Station ID` 和 `WX ID` 又各属不同键空间，需核实键后按匹配的唯一站点平均。现有剖面未验证历史站点覆盖或 `Elevation` 的英尺单位，`4830.9` 可按子题意图复算，仍需明确缺失站点处理。 |
| `wildfire-hard-18` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `ml_forecasting_modeling` | ❌ | `low` | `llm_judge_dependent`, `ml_or_stats_modeling`, `underspecified_query_spec` | `dominant_strategy_25_s`、`dominant_strategy_50_s` 和 `dominant_strategy_75_s` 提供多个策略口径，`duration` 和建筑威胁量还需分别定义模型与结局。控制天气的观察性回归只能估计条件关联，父题要求因果判断并交给 `llm_paraphrase` 裁决。 |
| `wildfire-hard-19` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `hidden_domain_convention`, `evaluator_or_tolerance_hazard`, `gt_format_or_unit_hazard`, `high_semantic_layer_signal` | NOAA 样例的 `latitude` 和 `longitude` 仅有整数度，1 km 最窄直径无法给出火场边界，`StartTime(UTC)` 与控火日的对齐及未匹配火灾的分母也未定义。按题面提交 `32.76%` 会被 `str_to_float` 转为 `0.3276`，而金标使用 `32.76` 个百分点。 |
| `wildfire-hard-20` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `dirty_lake_aggregation` | ❌ | `medium` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `gt_format_or_unit_hazard`, `high_semantic_layer_signal` | 子题转向 `prim_threatened_aggregate` 所代表的受威胁结构计数，所示源表缺少题干要求的实际受损住宅数。金标 `0.0465` 是比例，题面要求的形式是 `4.65%`，`Success` 去掉百分号后会判该答案错误。 |
| `wildfire-hard-21` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `hidden_domain_convention`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | `state_abbreviation_to_state.json` 和 `ZHVI.csv` 的 `Unnamed: 0` 支持按州和月份连接，但住宅价值指数和 `prim_threatened_aggregate` 只能构造代理量，实际损失和缺失键处理缺乏定义。`list_exact` 的 `f1` 只核验前三名的成员，无法区分名次顺序。 |

### astronomy（12 题）
- **域级结论**：12 道主任务中，T1、T2、T3、T4 分别为 1、2、2、7 题。严格语义层消融可直接纳入 `astronomy-easy-1`，四份 NOAA 原文足以核对跨文件日期对齐及 MAE 金标 `15`。`astronomy-easy-3` 和 `astronomy-hard-10` 都有较强的清洗与关联信号，前者的零答案可得满分，后者的小时聚合和样本口径仍未锁定。全域得分混合了数据对齐、科学建模与判分缺陷，无法据此归因语义层增益，金标复核也限于内联证据可重算的部分。
- **系统性隐患**：
  - `[P0 / evaluator]` `Success` 对非零浮点金标允许 `abs_diff < 1e-6`。三个约 `1e-13` 的金标提交 `0` 均得到 `(1, 0, 0, 0)`，使评分无法区分零答案与正确密度或 RMSE。（涉及 `3` 题：astronomy-easy-3, astronomy-hard-7, astronomy-hard-11）
  - `[P0 / evaluator]` `F1Approximate` 对数值金标按 `≤1%` 相对误差做无序匹配，两题交换列表位置仍得 `1.0`。代码会实例化 `GPTInterface`，释义判定调用限于字符串金标元素。（涉及 `2` 题：astronomy-easy-6, astronomy-hard-8）
  - `[P0 / metadata]` `astronomy-hard-7` 声明的六条路径全部零匹配，剖面中的 `goes-wu334-20160824_to_20161023.csv` 和 `goes-wu335-20160827_to_20161026.csv` 使用不同的文件日期范围。`astronomy-hard-12` 的 `T????` 通配符匹配四位时分字符，实际示例使用 `T235942` 这样的六位时间串。（涉及 `2` 题：astronomy-hard-7, astronomy-hard-12）
  - `[P0 / gt_quality]` `mock_tiegcm_grid_sept2019.npz` 的剖面仅列出 `lat_grid`、`lon_grid` 和 `alt_grid`。三线性插值还需要网格节点的势能值或明确的生成公式及参考零点，现有材料无法推出 `66822738.84 J/kg`。（涉及 `1` 题：astronomy-hard-12）
  - `[P1 / evaluator]` `llm_paraphrase` 由 `gpt-5-mini` 对整段参考文本做一次释义判断，周期数值、五个峰值年份和五个谷值年份缺少独立的确定性校验。（涉及 `1` 题：astronomy-easy-4）
  - `[P1 / evaluator]` `try_convert_to_number` 先剥掉 `%`，使 `7.52%` 与金标 `7.52` 判为相等，数值口径相差百倍。`Success` 的 `1e-4` 量级相对容差在势能金标附近可放过约 `6.68e3 J/kg` 的误差，远大于题面要求的 `0.01 J/kg` 报告精度。（涉及 `2` 题：astronomy-easy-2, astronomy-hard-12）
  - `[P1 / evaluator]` `list_exact` 的 `F1` 可解析文本形式的预测列表，`Precision` 和 `Recall` 在目标为原生列表时会给此类文本预测零分。后两者对空预测返回二元组，数值匹配遇到零目标可除零，本题的 `-0.193` 金标具体暴露的是解析差异和严格元素匹配。（涉及 `1` 题：astronomy-hard-10）
  - `[P1 / schema]` `Sat_Density` 的 433 行样本同时出现 288 个空值和 `9.99e+32` 哨兵。低分辨率 OMNI2 的 `omni2.text` 记录了按字段位宽编码的全 9 填充值，暖身 CSV 的字段映射和填充值继承情况需按产品核实。（涉及 `6` 题：astronomy-easy-2, astronomy-easy-3, astronomy-hard-7, astronomy-hard-9, astronomy-hard-10, astronomy-hard-11）
  - `[P1 / gt_quality]` 月峰值比题只列出两个三天切片，现有证据无法确认它们包含各自整月的峰值。金标 `7.52` 的接受窗约为 `7.52e-4`，题面又未规定舍入位数，正确计算的全精度比值可能被拒绝。（涉及 `1` 题：astronomy-easy-2）
  - `[P1 / query_design]` 回归对比的 `70/30` 仅见子题且未固定时序切分，滞后题的主子题终点不同，Pearson 排名题未锁定小时差分和共同样本口径。NRLMSISE-00 主任务要求全年 RMSE，午夜抽样和缺失 `F10.7A` 的剔除规则只见于子题。（涉及 `4` 题：astronomy-hard-8, astronomy-hard-9, astronomy-hard-10, astronomy-hard-11）
  - `[P2 / metadata]` `data_sources` 把格式文档写成 `omni2_low_res/omni2.txt`，题面与物理剖面均指向 `omni2_low_res/omni2.text`。这是可定位的文档路径错误，相关 `.dat` 数据文件均有命中。（涉及 `2` 题：astronomy-hard-9, astronomy-hard-11）
  - `[P2 / metadata]` `astronomy-easy-4-3` 同时标识峰值和谷值子题，按 ID 汇总时可能发生覆盖。询问文件名的 `astronomy-easy-4-1` 被标为 `numeric_exact`，与题目所请求的答案类型不一致。（涉及 `1` 题：astronomy-easy-4）

| Task ID | Tier | Archetype | Auditable | Leverage | Flags | Audit Note |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| `astronomy-easy-1` | `T1_GOLD_SEMANTIC_CORE` | `cross_file_join_cleaning` | ✅ | `high` | `high_semantic_layer_signal` | `0309geomag_forecast.txt` 的 `Predicted Ap` 为 `[25, 20, 12]`，按有效日期对齐 `0311geomag_forecast.txt`、`0312geomag_forecast.txt`、`0313geomag_forecast.txt` 的 `Observed Ap` `[10, 10, 32]`。逐日绝对误差为 `[15, 10, 20]`，MAE `15` 可直接复算。 |
| `astronomy-easy-2` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `dirty_lake_aggregation` | ❌ | `medium` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `gt_format_or_unit_hazard`, `high_semantic_layer_signal` | 题面要求整月峰值，已列切片仅覆盖 2014 年 3 月 14–17 日和 2018 年 7 月 18–21 日，`7.52` 是否基于整月峰值仍待验证。题面也未规定如何剔除 `Orbit Mean Density (kg/m^3)` 中的哨兵值及如何舍入比值。 |
| `astronomy-easy-3` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `cross_file_join_cleaning` | ❌ | `high` | `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 需通过 `File ID` 和 `Timestamp` 对齐初始状态表与 123 个密度切片，筛选 2015 年可用午夜记录和 `Altitude (km)`，并清除空值及 `9.99E32`。`Success` 对 `7.95e-13` 接受 `0`，无需完成连接和清洗也能得满分。 |
| `astronomy-easy-4` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `domain_scientific_calc` | ❌ | `medium` | `llm_judge_dependent`, `underspecified_query_spec`, `high_semantic_layer_signal` | `SILSO/SN_y_tot_V2.0.csv` 无表头且以分号分列，主子题的 `prominence` 和 `distance` 边界写法不同，五个极值的排序标准也未指定。最终由 `llm_paraphrase` 整体判定周期与年份列表。 |
| `astronomy-easy-5` | `T3_ML_OR_SCIENTIFIC_NON_SEMANTIC` | `domain_scientific_calc` | ❌ | `low` | `underspecified_query_spec`, `hidden_domain_convention` | 对 `TLE/48445.tle` 使用 `itrf_xyz` 得到地固坐标后，仍需选定高度定义和地球参考面，题面 `skifield` 疑指 `Skyfield`。`12 h` 内超过 `1000 m` 的事件数还取决于只取相邻历元还是枚举窗口内配对，以及如何合并重叠事件。 |
| `astronomy-easy-6` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `domain_scientific_calc` | ❌ | `low` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard` | 从 `MEAN_MOTION` 按开普勒定律推半长轴后，平均变化率仍取决于是用端点斜率还是对逐段斜率取均值。`F1Approximate` 给反序答案 `[-0.002, 0.0193]` 满分，丢失了安静期和风暴期的对应关系。 |
| `astronomy-hard-7` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `ml_forecasting_modeling` | ❌ | `high` | `ml_or_stats_modeling`, `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `data_sources_typo_or_missing`, `high_semantic_layer_signal` | 六条 `data_sources` 均零匹配，`wu335` 的驱动终点 10 月 26 日和题面所列密度日期 10 月 29 日也无法形成所称的单点重叠。`VAR(1)` 加线性回归的 RMSE 金标为 `1.211e-13`，`Success` 接受 `0`。 |
| `astronomy-hard-8` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `ml_forecasting_modeling` | ❌ | `high` | `ml_or_stats_modeling`, `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | 两项回归依赖 OMNI `.lst` 与 Swarm `.cdf` 的小时对齐及 `-3 h` 目标位移，子题给出 `70/30`，切分顺序和随机化规则仍未固定。交换 `Kp` 与 `Pdyn` 的 RMSE 后，`F1Approximate` 仍给满分。 |
| `astronomy-hard-9` | `T3_ML_OR_SCIENTIFIC_NON_SEMANTIC` | `domain_scientific_calc` | ❌ | `medium` | `ml_or_stats_modeling`, `underspecified_query_spec`, `data_sources_typo_or_missing`, `high_semantic_layer_signal` | 核心估计是从 `TLE/43180.tle` 求半长轴变化，再与小时 `Ap` 序列做 `0–48 h` 的 `r²` 滞后搜索。主任务止于 5 月 30 日，差分子题写到 6 月 1 日，滞后方向和稀疏历元的差分口径同样影响金标 `24` 的复现。 |
| `astronomy-hard-10` | `T2_AUDITABLE_CAVEAT_OR_SIMPLE` | `cross_file_join_cleaning` | ❌ | `high` | `underspecified_query_spec`, `evaluator_or_tolerance_hazard`, `high_semantic_layer_signal` | `OMNI2`、`Sat_Density` 和 SP3 的小时对齐是核心，`["Proton_flux_>30_Mev", -0.193]` 的复现依赖 `change_altitude` 的差分口径、候选字段、填充值处理和有效配对样本。九个 `.sp3` 文件有匹配记录，十天的逐小时覆盖仍未证实。 |
| `astronomy-hard-11` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `domain_scientific_calc` | ❌ | `high` | `underspecified_query_spec`, `hidden_domain_convention`, `evaluator_or_tolerance_hazard`, `data_sources_typo_or_missing`, `high_semantic_layer_signal` | `NRLMSISE-00` 的全年 RMSE 依赖 `F10.7A` 平滑窗边界、Ap 驱动的构造及 Swarm-B 样本口径，`00:00:00` 抽样只见于子题。即使修正 `omni2.txt` 路径并固定模型口径，`Success` 对 `4.638e-13` 的金标仍会给零答案满分。 |
| `astronomy-hard-12` | `T4_UNAUDITABLE_NOISY_OR_SUBJECTIVE` | `domain_scientific_calc` | ❌ | `medium` | `underspecified_query_spec`, `hidden_domain_convention`, `evaluator_or_tolerance_hazard`, `gt_format_or_unit_hazard`, `data_sources_typo_or_missing`, `high_semantic_layer_signal` | SP3 通配符零命中，修复后仍需补足 `mock_tiegcm_grid_sept2019.npz` 的节点势能值或生成规则及参考零点，才能重算三线性插值结果。`Success` 在该金标量级的容差也无法检验题面要求的两位小数。 |
