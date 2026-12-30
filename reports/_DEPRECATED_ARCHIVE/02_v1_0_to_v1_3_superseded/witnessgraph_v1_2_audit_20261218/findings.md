# WitnessGraph v1.2 冻结版核验与代码审查

2026 年 12 月 18 日　[三项结果与下一步](review.md)

## 1　复验范围

本轮保留 OB 原产物，仅追加 Burr 和 DABstep 公开开发集。没有改算法、评测器或工作区的 v1.1 源码。热修前的 v1.2 结果另列保存。自动组用 Qwen3.8-27B-FP8，关闭思考模式，新任务参数为 4 个工作线程，Burr 验收后再启动 DABstep。L0 是 WG 的确定性建图组，C+ 是修复版 Coding Agent，E 是 Evo Coldstart。

| 项目 | 核验情况 |
|---|---|
| 代码 | OB 两臂的 73 个整文件构建哈希均与本次[源码存档](source_298c67ef.zip)一致。按各自目标重算版本，三套构建哈希因配置不同而异 |
| 测试 | 冻结版重新运行，1,104 项通过，用时 72.54 秒，另有 74 个核心模块通过导入检查。详见存档中 audit/tests.xml、pytest.log 和 imports.txt |
| OB | Auto、L0 各 99 湖，0 错误，0 降级。核实成绩单并复算，未重跑 |
| Burr | 两臂各 58 个唯一场景，均通过官方评测。检查每条记录校验和及构建、求解、评分版本，任务前后版本相同 |
| DABstep | 仅 Open-200 的 Auto、readable_indexed。与 v1.1 全量同口径。未使用冻结留出集 |
| 旧版差异 | 早前两组 v1.2 实验与 OB 构建所用的 attributes.py、documents.py、lowering.py、delimited.py 有差异。旧成绩单只用于配对比较 |

远端项目为 `/data/workspace/yanmy/witnessgraph_v1`。本次新产物目录为 `wg_experiments/results/v1_2_eval/verify_298c67ef_20261218`，运行记录见 events.log。所有新实验独立于先前输出。结果文件中的 build_revision 分别为

- OB　`298c67ef6e856385bc6900316d6222e37da1d685e514b276589552bacbac42bb`
- Burr　`81b888cfeeb5272207dcab3516077ea33a785dfa08f8a64074bf01525bb88850`
- DABstep　`06e162fa5ab9ca6ee3b0971a7688bf175b032f31ca6ceac36f29c458f344d588`

## 2　代码审查

### 高优先级　实体拆分会挤掉主体映射

[candidates/topology.py 第 405–416 行](review_source/witnessgraph/candidates/topology.py.txt#L405)把同表关系和实体投影放进互斥槽，有数据时给 LOGICAL_ENDPOINTS 固定效用 2。[compiler/semantic.py 第 293–324 行](review_source/witnessgraph/compiler/semantic.py.txt#L293)在基础实体无键时仅能借用实体投影键。第 418–426 行单独输出同表关系，不能弥补丢掉的主体。

[astronomy 实际三阶段快照](astronomy.json)显示，两个版本的 omni2_wu 都有 57 个字段，原生 identity 均为 UNRESOLVED。旧版用 Bartels_rotation_number 投影给主体提供映射。新版仍有该候选，却在两臂中都选了两个无描述字段的航天器端点。主体的引用映射随之消失。Auto 正确列绑定从 40,766/40,931 降到 11/2,321，表中分母为预测数。湖分从 0.16829 下降到 0.06909，单湖使全量减少约 0.00551。该数字是观测到的整个湖分变化，不能全部承诺为修复收益。

**建议** 将主体身份与同表关系分开决策。加入回归用例，检查新增角色不吞掉有证据的主体和非角色属性。只允许与行粒度相容的投影，不能把旧字段强行当作唯一主键。修复后应分别验证身份、映射覆盖和误绑数。

### 高优先级　未知单位参数可跨用途获得互相矛盾的单位

[induction/lowering.py 第 262–269 行](review_source/witnessgraph/induction/lowering.py.txt#L262)只需子树包含未定单位的 PARAM 即允许补单位。[第 369–376 行](review_source/witnessgraph/induction/lowering.py.txt#L369)在 ADD、SUB、CASE 的当前使用处用邻项的单位包装一个 REF，缺少同一参数跨用途的一致性检查。

冻结版的[最小复现](probes.py.txt)中，已知欧元加千克会拒绝，但 fee_eur + p/p 得到通过，单个 PROJECT 同时输出 fee_eur + p 和 mass_kg + p 也得到通过。非零参数的 p/p 已经无量纲。应对参数标识统一求解量纲，乘除计算时合并指数，冲突或欠定时保留未验证状态。保留真实手续费算式作为正例。

[本次 DABstep 计算图](dab_graph.json)中只有 transaction_value 所在的费率分量被补为 EUR，另一个带单位 REF 对应固定金额。未发现同参数多单位或同操作数相除。本轮不能将答题错误归因于该漏洞。

### 中优先级　属性标注可覆盖同列其他观测

[candidates/contracts.py 第 116–123 行](review_source/witnessgraph/candidates/contracts.py.txt#L116)把确定性字段属性放入两臂图中。[induction/attributes.py 第 184–201 行](review_source/witnessgraph/induction/attributes.py.txt#L184)先产出字段标签，再逐项验证属性。[compiler/semantic.py 第 184 行](review_source/witnessgraph/compiler/semantic.py.txt#L184)按字段 ID 浅合并。只给出标签，或者某项未被模型选中时，原属性可以随整个字典被覆盖。

在 [99 湖的原生图及 YAML 对照](ob_native.json)里，第一轮有 508 个属性任务，2,303 项候选，1,930 项提案，1,810 项接受。该计数含枚举等类型，不能当作新语义命中数。对单位、值标签、缺失值按数据集和字段逐项比较，Auto 相对 L0 新增 0 项，修改 0 项，移除 3、4、91 项。三项分数逐湖都没有变化。未证明被移除的 98 项都正确。建议显式区分保留、否决和未判断，按字段内的属性种类合并，并单测只更新显示名的场景。

### 中优先级　结构复核没有在两个建图基准上产生增量

[induction/review.py 第 146–186 行](review_source/witnessgraph/induction/review.py.txt#L146)对连接要求仍未决、多对手、当前关闭并有新证据。[第 74–114 行](review_source/witnessgraph/induction/review.py.txt#L74)要求比较对象完整并排除范围碰撞等情况，或取得有区分度的声明。[候选截断](review_source/witnessgraph/candidates/topology.py.txt#L177)也可能使对手不齐，这项限制能避免虚假的唯一胜出。

OB Auto 的 99 湖仍有 190 个未决连接，Burr Auto 的 58 库有 78 个关闭的未决连接，其中 NPD 有 76 个。157 次 Auto 构建的第二轮模型调用、结构复核和决策改变均为零。待决数不能充当应复核数。DABstep 的第二轮另有 6 次仲裁。建议记录逐个筛除条件的数量，先验证能否取到额外的反例，再决定是否增加调用预算。

### 中优先级　Burr 属性抑制链路丢失采样范围

[compiler/semantic.py 第 82–89 行](review_source/witnessgraph/compiler/semantic.py.txt#L82)只返回 IND 的 claim，[第 600 行](review_source/witnessgraph/compiler/semantic.py.txt#L600)传给发布器，未保留证据的 completeness 和 state。[compiler/burr.py 第 36–80 行](review_source/witnessgraph/compiler/burr.py.txt#L36)允许目标唯一且无孤儿的 STRICT_FK 抑制技术键，强对齐时还允许抑制普通整数列。

[逐列核对](burr_native.json)发现 Auto 有 81 个引用列由 DDL 支持，另有 6 个只得到 SAMPLE/SUPPORTED，来自 unit_012、044、047。movie.director 在样本的 500 行上全部匹配且名称高度对齐。三个场景中真实属性分别有 0、9、11 项，命中 0、9、11 项，本轮未观测到召回损失。NPD 中 34 个因引用被省略的属性均来自声明外键。建议保留采样范围，并对未声明的普通数值列单独检验歧义，无需全局恢复所有 ID 属性。

### 中优先级　文档单位抽取与一条回归断言仍需修正

- [induction/documents.py 第 47–56、94–99 行](review_source/witnessgraph/induction/documents.py.txt#L47)在显式单位分支未验证术语，介词分支只读一个词。合成文本 `amount in US dollars` 返回 `us`，`units of measurement are dollars` 返回 `measurement`。建议优先匹配完整单位短语并校验单位词表。热修前实测的错误 `aci → this` 在本轮已消失。
- [tests/test_v12_physical.py 第 220 行](review_source/tests/test_v12_physical.py.txt#L220)用字符串 `"Completeness.COMPLETE"` 比较源文件状态。StrEnum 的实际字符串为 `"COMPLETE"`，故这段子断言对完整输入也成立。真实截断样例得到 rec.completeness=PARTIAL、源文件状态 COMPLETE、拒绝 1 行，表中保留 1 行。应断言恢复结果枚举、拒绝数、有效行和最终导出行为，增加闭合引号的正常对照。现有用例的行数检查依然有效。

## 3　OB-99 复算

分数来自同一套成绩单。直接按湖的三位小数 objective 做套件等权平均为 **0.336735**，与截图 0.3367 相符。以下按导出的 11 项三位指标重建每层适用项均值、层均值及套件均值，得到 **0.336769**。两者的微小差异来自舍入。所有增量用后一种一致口径，失败计零。

| 切片 | v1.1 Auto | v1.2 Auto | C+ | 对 v1.1 的全量贡献 |
|---|---:|---:|---:|---:|
| 99 湖 | 0.29409 | 0.33677 | 0.28356 | +0.04268 |
| BI 83 湖 | 0.29836 | 0.41378 | 0.35423 | +0.03847 |
| FDA 10 湖 | 0.45944 | 0.45411 | 0.47253 | −0.00178 |
| Krama 6 湖 | 0.12448 | 0.14242 | 0.02392 | +0.00598 |
| 双方成功 72 湖 | 0.27645 | 0.31624 | 0.38092 | +0.02844 |

相对 v1.1 在 82 湖改善、8 湖近似持平、9 湖回退，胜负容差 0.00051。全量提升主要来自概念匹配 +0.01936、列绑定 +0.00788、关系 +0.00540。Krama 有五湖改善，legal 0.01033 → 0.05400，biomedical 0.13258 → 0.19613。受 astronomy 影响，整个套件仍然偏低。

对 C+ 的全量优势 +0.05321 中，按固定 99 湖权重，共同成功部分贡献 −0.04678，C+ 失败的 27 湖贡献 +0.09999。共同成功部分重新按套件等权后为 0.31624 对 0.38092，15 胜 57 负。这里 Krama 仅剩 environment，子集统计也有选择偏差。共同湖的主要差距是属性语义和层级，按全量固定权重分别为 −0.02096、−0.02056。Auto 在共同湖的字段类型一致数 4,650/4,871，单位 7/218，值标签 1/425，缺失值 0/81。类型一致率是诊断量，不单独计入十一项。

同版本 L0 为 0.27307，Auto 领先 0.06370，其中约 0.03172 来自约束。语义 Join F1 两臂均为 0.47658，逐湖相同，C+ 为 0.36030。全量主分与 Join 均超过相对门槛，主分仍低于 0.35 研发目标。现有数据支持全量交付优势，尚不足以认定共同样本语义质量领先。

[按组统计](ob_groups.csv) · [逐湖贡献](ob_lakes.csv) · [十一项分解](ob_metrics.csv) · [原始成绩单](../witnessgraph_v1_2_eval_20261218/ob_full99/auto/score_report.txt)

## 4　Burr-58 实测

| 映射口径 | v1.1 Auto | v1.2 L0 | v1.2 Auto | C+ | Auto − C+ |
|---|---:|---:|---:|---:|---:|
| 全部 58 | 0.73058 | 0.74577 | **0.74986** | 0.73054 | +0.01931 |
| Real-4 | 0.42918 | 0.47432 | 0.46698 | 0.51917 | −0.05220 |
| Micro-54 | 0.75291 | 0.76588 | 0.77081 | 0.74620 | +0.02461 |
| 37 个有关系的微场景，关系 F1 | 0.62448 | 0.63424 | 0.63348 | 0.58031 | +0.05318 |
| Real-4 关系 F1 | 0.30215 | 0.33550 | 0.32858 | 0.46868 | −0.14010 |

Auto 与热修前 v1.2 的 58 项评分完全相同，L0 也相同。Auto 的 54/58 个最终快照 ID 与热修前相同，因此只声称评分复现。对 v1.1 Auto 有 9 胜 48 平 1 负，对 C+ 有 14 胜 32 平 12 负。对同版 L0 为 2 胜 52 平 4 负，宏均只提高 0.00408。Auto 累计建图 692 秒，1,114 次调用，L0 累计 119 秒。耗时不含全部外部评分时间。

| Real-4 | Auto 宏 F1 | L0 | C+ | Auto 关系命中/预测 | C+ 关系命中/预测 | 金标关系 |
|---|---:|---:|---:|---:|---:|---:|
| ISWC | 0.5223 | 0.5482 | 0.6141 | 5/12 | 5/7 | 8 |
| Mondial | 0.4917 | 0.4917 | 0.5937 | 26/101 | 27/74 | 66 |
| NPD | 0.5914 | 0.5949 | 0.6460 | 87/241 | 83/108 | 105 |
| RBA | 0.2625 | 0.2625 | 0.2229 | 0/28 | 2/10 | 83 |

命中数用官方召回率乘金标数还原并取最近整数。NPD 相对 v1.1 从 87/331 改善到 87/241，误报减少 90 条，仍有 154 条误报。属性由 349/779 变为 401/939，新增 52 次命中同时多出 108 次误报。Mondial 属性为 69/151，C+ 为 68/86。RBA 的关系命中为零，需和其他三库的精度问题分开处理。

Real-4 只有 RBA 的宏分超过 C+，四库关系 F1 全部落后。相对门槛要求 Real-4 +0.04、Micro +0.05、37 个关系正例 +0.06，三项均未通过。关系正例还差约 0.00682。优先用固定候选和固定图检查关系证据、关联表映射、属性发布与多余边，避免通过简单砍边牺牲 RBA 召回。

[分组对照](burr_groups.csv) · [逐场景对照](burr_cases.csv) · [本次及热修前原始记录](burr_results.zip)
