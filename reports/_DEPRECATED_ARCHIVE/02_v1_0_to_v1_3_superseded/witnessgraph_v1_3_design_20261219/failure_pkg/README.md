# WitnessGraph v1.2 失败案例明细

先阅读同包的《失败案例分析.md》。分析以 12 月 18 日 v1.2 版本为准。

## 查阅顺序

- OB_units.csv 包含 99 条记录。gold 为官方读取器展开并排除不计分项后的参考连接数。probed、generated、domain8、domain32、tp 是各阶段匹配到的参考边数。D8_total 和 D32_total 是按文件列等式去重的候选总量，原生候选数另见 replay_check.txt。diff_tests 和 diff_domains 是对称差大小，diff_selected 表示 L0 选择是否不同。review 只记录第二轮结构复核。cuts 是回放中求解器学习的冲突数。cond_gold 和 cond_emitted 是条件映射条数。
- OB_edges.csv 按 unit 和 edge 定位。每行代表一条参考连接或 astronomy 下的一组同类文件对。统计数量请加总 multiplicity。astronomy 的 19 组按两端恢复出的物理关系、列对、基数、来源、关系名和是否同文件合并，表中只展示代表文件。一个列等式可有多个候选方向。link、actual_choice、ambiguity 以竖线分隔，具体映射需在对应湖内对照。best_inclusion 是已测量方向的最大行覆盖率。
- OB_metrics.csv 按官方指标签名匹配。other 表示待判。fields 列过长时摘录前 500 个字符。OB_proposals.csv 是 BI 和 FDA 的两种离线补提名试算，key_side 是 same_name 的子集。两组不能相加。probed 为 0 才是首次送测的潜在新增对，reference 表示是否命中列等式。
- Burr.csv 保留原始汇总，并附原生 guard 选项、最终启用数、常量和目标类引用数。DABstep.csv 只包含 Open-200 的执行特征和判定。
- year.log 是单湖角色别名干预的输出，最后一列为 L0 是否选中。replay_check.txt 存放两次回放的交叉检查结论。

## 逐边 stage 取值

| 取值 | 解释 |
|---|---|
| endpoint_absent | 在恢复的物理关系上无法按参考文件与原始列绑定至少一端 |
| no_matching_key | 未送测，物理端点存在，但未发现两端任一侧有对应的非空唯一键 |
| key_exists_no_probe | 未送测，至少一侧有对应的非空唯一键 |
| filtered | 调用 measure 后未进入生成集 |
| outside_domain | 生成后未入域 |
| all_unverified | 入域但所有对应候选都为 UNVERIFIED，未选中 |
| competing_or_off | 入域且有候选通过初步验证，最后关闭或选了别的关系 |
| projection | 原生关系选中，发布结果未精确对上 |
| published | 发布结果命中参考列等式 |

## 复核脚本

在已有 v1.2 工程和公开评测环境中运行。将脚本放在独立目录，从远端项目根目录调用 bash /绝对路径/scripts/replay.sh /绝对路径/wg_v12_logs_and_io_20261218.zip 。需要原有的兄弟项目目录、公开物理数据与参考、当前版本的已冻结 Auto 快照。脚本将结果放在新的临时目录。参考对齐与候选回放分进程执行，未接入模型或下游问答服务。脚本附带已运行的分析程序与便于重新执行的外层封装。大文件的读取需要足够的内存。若归档或代码已变更，先确认回放一致性再使用结果。

各计算阶段对应 probe.py、reference.py、aux.py、astro.py、analyse.py、check.py 和 year.py。输入文件、完整参考标注、模型权重及原始日志不随包重复分发。
