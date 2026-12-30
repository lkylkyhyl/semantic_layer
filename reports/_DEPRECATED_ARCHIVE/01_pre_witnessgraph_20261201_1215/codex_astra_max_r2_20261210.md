**拍板选形态 I，主投 VLDB / SIGMOD。今天选“DABstep 现成 27B 沙盒 + OntologyBench 官方 Codex 轻量切片”，先做两小时零模型诊断。** 形态 II 保留为有明确触发条件的后续投入。形态 III 值得独立成篇，今天只借用它定义证书的边界。

建议题目是 **Compiling Scoped Semantic Contracts from Imperfect Ontologies for Data Agents**。论文要回答一个具体问题：给定同一个自动建图器的输出，哪些声明可以作为执行前提，哪些只能作为可覆写的默认值，哪一条必要依赖失效时必须撤销这个用法？**OntologyBench 主测错误知识造成的损害和剩余知识带来的净收益，DABstep 主测同一规则在组合查询与假设查询中能否同时用对。** 这给两个基准安排了不同的证据责任，也给论文留下了被实验推翻的可能。

## 一、三种论文形态的裁决

| 排名 | 最有价值的科学问题 | 决定去留的理由 |
|---|---|---|
| **#1 形态 I，冻结候选、双轴编译** | 对同一批不完美声明，能否减少原来答对的题被带偏，同时解锁 raw 和原本体都做错的题？ | 同一候选池可以分别干预验真、依赖闭包和可覆写性。12 个建图配置提供横向复验，DABstep 已有同模型、相反错误方向的机制压力测试。**这是今天唯一能把“为什么有效”与“涨了几分”一起检验的形态。** |
| **#2 形态 II，完整离线建层** | 自动发现此前缺失的清洗、条件映射、指标或归并规则后，多少能转化为答案收益？ | 当前同时增加发现器、解析器、编译器，会让一次涨分至少有三种解释。T1 的 0.588、Krama 的 0.270 是现有最高观测值。即使超过它们，仍可能只补了容易计分的声明。**当固定池确实缺货时，才给第二阶段增加一种可跨库复用的发现能力，并做“原池/扩池 × 原样/编译”对照。** |
| **#3 形态 III，查询期部分识别** | 在明确的算子语言和证据边界内，所有合法解释是否给出同一答案？ | 找到两条合法程序给出不同答案，可以签发分叉见证。只搜到一条程序，不能签发唯一性证书。要独立成篇，必须解决搜索完备性或可靠外包络、错误排除真实解释、超时与空可行集，并报告风险、覆盖率和成本。数据库已有长期的 certain answers 工作，单写 \(Y(h)\) 不构成贡献。[Certain answers 的理论背景](https://ijcai.org/proceedings/2015/609) |

组内证据支持这个排序，但有一处必须纠正。P07 记载了假设题 **−13 题**，P06 的“静态与假设规则匹配”30 题则是文本 16/30、硬契约 6/30，净差 **10 题**。P03 还显示在单独的 24 道 `fee_delta` 中，`adc contract` 对 **15** 道，`evo_py` 对 **3** 道。**不能把“−13”写成 `fee_delta` 全族损失**，应回到逐题账本，核对任务族、比较臂和单向翻转数。另一端证据很清楚，79 道多表组合题上硬契约比标准文本多对 9 道。这一正一负，正好值得做同内容、同轮数的覆写消融。[12-04 PPT 的 P03、P06–P08](/data/workspace/yanmy/ontologybench_followup/codex_consult/context_ppt_direction2_1204.md)

FinMMDocR 的规则卡把同批题从 35.2% 提到 40.8%，支持离线语义有价值。Tier 2 中，453 道共同错题里，单靠外挂 Decision Model 只多救回 3 道。今天没有理由给主线上路由模型。DABstep 的 18–21 pp 是最强自动层与两个人工标准臂的观测差距，其中还混有知识来源、交付方式和轮数差异。另有 18 道总费用题共享一条待确认归并口径，重复 18 次答错也不能把这条业务口径从数据中证明出来。[12-10 实证底线](/data/workspace/yanmy/ontologybench_followup/codex_consult/context_tier2_and_ob_status_1210.md) · [12-06 双路调研](/data/workspace/yanmy/ontologybench_followup/codex_consult/dual_survey_synthesis_and_topic_decision_20261206.md)

### 撞车雷达给出的硬边界

| 对手 | 对方已经做了什么 | 本文必须多交付什么 |
|---|---|---|
| OGDA、EvoOntology v2 | OGDA 已有对真实数据的 proposer/verifier 和约束执行的任务图。Evo 已有可查询的 MCP 语义层、证据、typed edits 和按 backbone 的配对验收。 | 在**冻结对方产物、编译器看不到下游题、不给 solver 增加工具**的条件下，证明同一声明何时可执行、何时须保留为参数，并测出相对 raw 的逐题损益。[OGDA](https://arxiv.org/abs/2611.12114) · [EvoOntology v2](https://arxiv.org/abs/2609.15779v2) |
| Agentic Data Contracts | 对应论文已经在 DABStep 拆过语义内容、检索脚手架和预计算视图。人工契约的 SQL 编译上限也已测过。 | 用**自动候选**复现收益，增加“相同内容、相同工具、只改变可覆写性”的对照。拿标准手册写更好的费用函数，贡献归到人工知识。[ADC 论文](https://arxiv.org/abs/2609.22259) · [项目](https://github.com/flyersworder/agentic-data-contracts) |
| NVIDIA Auto Ontology、RefSel | NVIDIA 当前架构已经检查名称、聚合扇出和空结果。RefSel 已有竞争目标、不可辨识上界，以及按库校准的外键错误发现比例控制。 | 从单条边推进到**特定作用域、粒度、归并方式和覆写参数组成的计划**。评估对象是 Agent 答案损害。应在适用的等值 FK 子集比较 RefSel 或其可复现规则。[NVIDIA 架构](https://github.com/NVIDIA/auto-ontology/blob/main/docs/architecture.md) · [RefSel 作者稿](https://work.linjm.cc/assets/papers/2026-10/refsel-manuscript.pdf) |
| BABR | 已经处理多阶段路由、选择性风险、最低自动化覆盖率和有限样本认证。 | 若冲 NeurIPS / ICLR，需要另交付独立库上的风险–覆盖–成本结果，以及答案级见证对路由决策的新增价值。当前最强贡献落在数据库语义编译。[BABR](https://arxiv.org/abs/2612.02027) |

**R1 最危险的高估是把 Join 行完整性当成主定理。** 在无扇出的内连接链上，若 \(p_i\) 是第 \(i\) 步对幸存行的丢行率，总丢行率就是 \(1-\prod_i(1-p_i)\)，再由此得到 \(\leq\sum_i p_i\)。这条引理可做测试规范。接错两张键域相同的维表，仍然可以一行不丢、一次不重。反过来，DABstep 有 23.8% 的交易命中 2–6 条规则，合法的 1:N 需要明确归并，直接删边会消灭有用语义。R1 另两项证据也需收紧：94.3% 的 Join 自报 `1.0` 证明置信度**饱和**，校准误差要有真假标签才能算；逻辑名和原名不同只计为别名候选，错误还要查物理绑定和输出字面值。[R1 原案](/data/workspace/yanmy/ontologybench_followup/codex_consult/ontologybench_followup_proposal_20261210.md) · [OntologyBench 原文](https://arxiv.org/abs/2612.10226)

## 二、双轴怎样真正进入官方 T2

每项声明至少记录物理锚点、快照、适用谓词、必要依赖、可执行义务、证据状态、约束性质及参数。**证据状态属于一条精确定义的命题。** “数据中出现某辖区”“该辖区应进入这个报表”“用户能否更改报表范围”是三条不同命题。第一条可以全表验真，其余两条需要各自的依据。

| 编译结果 | 准入条件 | 官方 solver 实际看到的内容 |
|---|---|---|
| **Verified × Hard** | 相关快照和作用域内有充分见证。例如原始列可精确绑定、复合键满足声明方向的基数、指定解析规则保持行与值的对应。 | 在 S/M 的 `fields.expression`、`relationships`、`grain`、受支持的 `parse` 等位置发出正式声明。范围随声明保留。 |
| **Verified × Overridable** | 来源明确规定了默认值，并允许调用方改变。默认值的来源和某次调用的实参分别记录。 | 在允许的原生 `description` 或 `ai_context.instructions` 中说明适用条件与覆写优先级。有真实判别列时可用规范已有的 EOB `conditional_mappings.when`。默认值不得同时藏在 `dataset.source` 的无条件过滤中。 |
| **Unknown** | 只有样本支持、读取器不支持、业务作用域缺证，或有多个同样符合物理数据的目标。 | 从强执行路径撤下该用法。可独立证实的观察仍可见，例如“该列同时含州和属地代码，汇总范围取决于请求”。一整条 Map 或指标若还有另一条已验证依赖路径，可以保留。 |
| **Refuted** | 在声明自身的作用域内得到可重放反例，例如绑定列不存在，或声称每笔交易恰好匹配一行却实际匹配多行。 | 隔离该声明和失去全部合法支撑的派生用法，同时清理根描述、指标表达式及映射中重复的错误口径。保留可用的原表和无关字段。 |

`agent_view.py` 会递归剥掉 EOB 里的 `confidence`、`note`、`evidence`、`origin`，连 `annotations` 整块也会消失。实现上应**先取官方 clean view，再用 masked lake 和许可附带文档生成两轴结果**。反例与审计证据留在 solver 工作区外，面向 solver 的条件语义写入原生字段。两臂都经 Ossie validator、`check_eob.py`、`export_agent_view`，最后比较实际发给 solver 的三份 YAML。这样也能发现“把 caveat 写进 `nl_only` 注释，自己看得到，solver 看不到”的实现错误。[官方视图](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/eob_t2/agent_view.py:98) · [Ossie/EOB 字段规范](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/guide/README.md:192)

两个实例应这样处理：

- **BI 的 `Sesason`**。保留原始列锚点和原始类别值，逻辑同义名只能有显式、可逆的绑定。查找时可以接受同义词，复现源标签时保持原字面值。修正英文拼写和修正数据值是两种操作。
- **Krama legal 的 Puerto Rico**。数据里存在该代码，只支持“它出现在源中”。若合法来源没有规定统一统计范围，公开视图就保留辖区类别和条件提示，让当前查询绑定范围。把“排除 Puerto Rico”作为所有查询的补丁，会把论文示例泄入系统，还会带偏真正要求包含属地的查询。[论文 §6 的失败案例](/data/workspace/yanmy/ontologybench_followup/paper_extracted.txt:1036)

**双轴和双视图也要拆开验。** 两轴决定声明的地位。双视图是同一 IR 的两种交付物，即依赖闭包文本和带显式入参的可执行算子。标准 OntologyBench 臂只交付三份 YAML，能表达的执行逻辑放在标准表达式或已支持的 EOB 字段里。真正的参数化调用先在 DABstep 沙盒测。给 OntologyBench 额外开 MCP、预建视图或 Python 函数，应单列工具增强臂。

**建议主命题是带作用域的编译正确性与覆写保持性。** 对冻结快照 \(D\)、有类型的规则图 \(G\)、固定计划 \(P\) 及合法覆写 \(\theta\)，如果所选分支的 `deps(P,θ)` 均由有效见证支撑，每个算子满足其粒度、空值和归并前置条件，则编译器应满足

\[
\operatorname{Exec}\!\left(\operatorname{bind}(C(G,P),\theta),D\right)
=
\operatorname{Interpret}\!\left(G[\theta],P,D\right).
\]

证明按所选依赖图归纳。覆写会改变分支时，重新计算受影响闭包。这个命题直接抓住一个可测 bug：编译时提前把默认费率或地域范围常量折叠，调用时传入新值却继续算旧答案。保证只覆盖被准入的算子及明确的 IR 语义。若进一步签发答案唯一证书，须证明非空的合法解释集被完整覆盖，或其可靠外包络在输出精度下只允许同一答案。任意 solver 阅读 YAML 后的准确率，仍由 T2 实验回答。

**我对第二轴的预判偏保守。** 在 OntologyBench 全 311 题上，双轴相对纯硬剪枝的工作先验是 **−1 至 +2 pp，中心接近零**。业务范围、条件映射、原始标签是可能获益的题，简单事实聚合也可能被多余提示拖慢。在 DABstep 的 12 道预注册可覆写压力题上，我会把**净救回 2 道**当作值得扩测的信号。两者都是押注，不是观测结果。为了归因，除自然的“硬剪枝 vs 双轴”外，要加一个**相同声明、相同长度、仅切换默认值绑定方式**的对照。否则双轴胜出也可能只因它多给了内容。

## 三、两小时零 LLM 探针已经能把问题缩小到什么程度

我从本地 `summary.csv`、官方拆分和预测 S 文件复算了下列数。**109 是 T1 单元数，311 道 T2 来自 94 个单元。** 今日现有湖是另一处分母。

| 本轮只读复核 | 结果 | 对决策的含义 |
|---|---:|---|
| 全部 12 配置 × 109 单元 | 1,308 条记录，1,224 `ok`、62 `invalid`、18 `no_output`、3 `timeout`、1 `failed` | 1,308 不能当作 1,308 套合格本体。官方 T2 还会使用部分 `invalid` 产物，须保留实际状态。 |
| 9 FDA + 6 Krama + 已建 BI `280113507` | 16 单元，192 条记录，176 `ok`、9 `invalid`、4 `no_output`、3 `timeout` | 这些库覆盖 **92 FDA + 99 Krama + 4 BI = 195 道 OB 题**。R1 的 40 道 BI 不能从当前一个 BI 库抽出。 |
| 主建图器 `codex-gpt` 在这 16 个单元 | 16/16 有原生 `relationships`，仅 **4/16** 有列名的原生 `metrics`，其中 FDA 3/9、Krama 0/6、BI 1/1 | 采用 R1 的“至少留下一条 Join”门槛太容易。4 个有指标的库合计只覆盖 **17/195 题**。即使这 17 题每题都因原生指标多得满分，这一种渠道的乐观上界也只有 **8.7 pp**。清洗、条件或文本里的知识另计。 |
| `superstore` 的 12 份 S 文件 | **5/12** 有原生指标，合计 26 个具名指标，其中没有以 customer cost 命名的指标。`claude-claude` 却明确给出 `Customer ID + Region` 复合键。 | 同一库中已经能分别检验“现成知识可否纠正扇出”和“目标公式是否缺失”。指标名清点不能排除同义表达或藏在描述里的公式。 |

来源可直接复查。[T1 注册表](/data/workspace/yanmy/ontologybench_followup/OntologyBench-Data/predicted-ontologies/t1/summary.csv) · [官方拆分](/data/workspace/yanmy/ontologybench_followup/OntologyBench-Data/splits/splits.json) · [superstore 复合键和指标](/data/workspace/yanmy/ontologybench_followup/OntologyBench-Data/predicted-ontologies/t1/runs/claude-claude/fdabench-superstore/eob/superstore.semantic_model.yaml:268)

**两小时内可以估计“有多少可利用机会”，不能离线认定“能拿回 Gold 的多少 pp”。** 论文的约三分之二是 **185 次 `gold > self` 的尝试**中的错误构成，横跨多个 solver；它不是 311 个独立问题的可回收比例。Gold 在制作时还用过被屏蔽的源元数据、下游问题和人工复核。发布包没有原始 solver 轨迹。把末端 Gold 增益乘以 \(2/3\) 当作剪枝目标，分母和信息条件都错了。[论文 §3.4、§6](/data/workspace/yanmy/ontologybench_followup/paper_extracted.txt:204) · [数据包发布边界](/data/workspace/yanmy/ontologybench_followup/OntologyBench-Data/README.md:38)

**两小时探针应交付一张按建图器分开的账表。** 从候选总数依次计到可执行、已反证、缺证、依赖闭合、具有潜在增量。最后一栏要求同时满足三项：有许可来源或可重放的物理见证；固定的廉价 raw profiler 不会直接给出同一规则；与一个合理替代方案相比，规则确实改变行归属、扇出、单位或聚合值。只验证字段存在、单列唯一或 `SUM(sales)` 不计入这一栏。相同声明跨 12 套重复出现，只记入各自建图器，不能取 oracle 并集冒充单一系统。

先对 192 条记录全做静态扫描，再按快照、文件和解析表达式缓存 DuckDB 检查。复合键用全表，空键和合法 M:N 单列。Krama 的长尾格式设时间上限，样本可提供反例，样本无反例记 `Unknown`。官方 `parsecheck` 需要 Gold，且比较行数与逐列值多重集；交换两列之间的行配对也可能保住各列多重集。要声称“无损解析”，还须验证原始行标识或行级元组对应。[官方 parse scorer](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/eob_t1/score/parsecheck.py:149)

我建议预注册以下**投入门槛**：

- **先验**：主建图器 16 库中，我押 **3–6 库**能留下至少一项上述非平凡、可重放、依赖闭合的候选。对全量强 solver，形态 I 相对 raw 的首轮押注是 **0 至 +3 pp**。拿到 +8 pp 会显著改变我对路线的判断。
- **进小测**：主建图器至少 **4/16 库**有这种候选，跨至少两种来源、两类操作，且至少一类超出普通等值 Join。第二个预先锁定的异构建图器至少在 **2 库**复现。第二建图器指定 `ogda-deepseek`，不事后挑最高者。
- **转向补发现**：主建图器至多 **1/16 库**保有候选，另一建图器也稀少，而且至少 **12/16 库**真正完成了预定检查。若主要损失来自读取器未实现或超时，先补读取器。若已有候选很多、solver 却不采用，先修阶段 3 交付。两种失败需要不同投资。
- **处于中间区间**：只做小切片。冻结编译器后，由独立评估端核对开发题与候选的关联。有配对 raw 分数后，计算 \(B=\sum_q I_q(1-S_{\rm raw,q})/n\)，其中 \(I_q\) 表示该题有相关的已保留候选。**在收益只能来自已识别候选的假设下**，\(B<0.08\) 就足以放弃该切片的“+8 pp”目标。未知关联单列，并按可能相关再给乐观界。

## 四、今天 0–24 小时的打法

**在三种排兵布阵里，我选第二种。** 27B 四端口全部留给已有 DABstep 沙盒，OB 用官方 `run_t2.py` 跑少量 FDA/BI 配对。纯官方 Codex 高危切片排第二，能确认 OB 机制，却无法单独识别覆写收益。新写 27B 工具循环跑 96×4 排第三。R1 的 384 次加 24 次重跑，四端口要在 6 小时完成，理想条件下每次最多约 **212 秒**，还没计适配、排队和失败重试。即使跑完，在配对不一致率约 20% 时，96 题也不足以有把握识别 8 pp，按库聚类后更弱。[R1 预算](/data/workspace/yanmy/ontologybench_followup/codex_consult/ontologybench_followup_proposal_20261210.md) · [官方 runner 支持的入口](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/scripts/run_t2.py:57)

选择 FDA 做解锁主切片还有直接依据。论文中 GPT‑6.1‑sol 在 FDA 上是 **raw 79.7、self 82.2、gold 94.9**；在 Krama 上是 **94.4、90.0、98.0**。前者有较大的正向空间，后者更适合观察错误本体如何带偏强模型。已跑的 12 题 smoke 能验证交付和审计，三臂都已通过，继续重跑它的准确率信息很少。[论文表 8](/data/workspace/yanmy/ontologybench_followup/paper_extracted.txt:731)

### 0–2h　先写一个能让候选规则失败的检查

第一段代码从 `superstore` 的订单到客户表开始。下面命令在已有 smoke 的 Python 环境运行，只读 Parquet。每行结果依次是事实行数、内连接会丢的事实行数、会被复制的事实行数。

```bash
export OB_ROOT=/data/workspace/yanmy/ontologybench_followup
export EOB_DATA_DIR="$OB_ROOT/OntologyBench-Data"
export EOB_LAKE_DIR="$OB_ROOT/eob-lake"

(
  cd "$EOB_LAKE_DIR/fdabench/superstore" || exit 1
  python - <<'PY'
import duckdb

for keys in ['"Customer ID"', '"Customer ID", "Region"']:
    result = duckdb.sql(f"""
        WITH dim AS (
            SELECT {keys}, count(*) AS m
            FROM read_parquet('people.parquet')
            GROUP BY {keys}
        )
        SELECT count(*),
               count(*) FILTER (WHERE m IS NULL),
               count(*) FILTER (WHERE m > 1)
        FROM read_parquet('*_superstore.parquet')
        LEFT JOIN dim USING ({keys})
    """).fetchone()
    print(keys, result)
PY
)
```

预期是单键出现扇出，复合键的后两项均为零。若相反，先保留反例，再检查快照和作用域。随后将同一逻辑推广到从 YAML 提取的边，并记录失败键、行标识、规则依赖和采用不同规则后的数值差。**本轮已实测的是上面的注册表和 YAML 清点。只读 DuckDB 核算被本机 `bwrap` 启动错误阻止，审批请求未成功，故这里没有把预期扇出冒充实测值。**

### 2–8h　冻结候选，先让两条线回答各自的问题

**DABstep** 从开发 200 题按任务定义锁 **24 题**，其中 12 道显式覆写、8 道多表组合、4 道普通聚合。沿用现有 r4 启动配置、`enable_thinking=False`、10 轮、相同工具与输入预算，只换规则产物。用四个免费端口跑 raw、原自动层、硬剪枝、双轴、匹配长度的闭包对照，共 **120 题次**。在覆写子集再做同声明硬绑定/显式参数对照。只在人工 `adc` 规则上成功的结果归为上限。原始材料没有给 r4 的可执行路径，应复用归档命令；`heldout_195_frozen.jsonl` 全程封存，`aizoo:18045` 不进入调度。

**OntologyBench** 我按官方 `train_feedback` 的 UID 和湖文件规模选了一个 **8 FDA + 4 BI、跨 8 库**的开发切片，避开原 smoke。4 个新 BI 库在发布 manifest 中的目标文件共约 1.6 MiB。下面给出建湖和生成盲题单的实际命令。切片只用于决定是否扩测。[官方拆分](/data/workspace/yanmy/ontologybench_followup/OntologyBench-Data/splits/splits.json) · [湖 manifest](/data/workspace/yanmy/ontologybench_followup/OntologyBench/lake_build/manifest.jsonl)

```bash
export D1="$OB_ROOT/runs/contracts-day1"
mkdir -p "$D1"

python "$OB_ROOT/OntologyBench/lake_build/build_lake.py" \
  --out "$EOB_LAKE_DIR" --datasets bi-bench \
  --units 169833271 514950901 162319649 554151827

python - <<'PY'
import json
import os
from pathlib import Path

ids = set("""
fdabench_bird296 fdabench_bird309 fdabench_bird193 fdabench_bird196
fdabench_bird241 fdabench_bird239 fdabench_bird388 fdabench_bird359
169833271 514950901-1 162319649-2 554151827
""".split())
src = Path(os.environ["EOB_DATA_DIR"]) / "downstream/questions_blind.jsonl"
rows = [json.loads(line) for line in src.read_text().splitlines() if line.strip()]
pilot = [q for q in rows if q["qid"] in ids]
assert len(pilot) == len(ids) == 12
out = Path(os.environ["D1"]) / "pilot_blind.jsonl"
out.write_text("".join(json.dumps(q, ensure_ascii=False) + "\n" for q in pilot))
PY
```

把原 `codex-gpt` 和新产物 `day1-hard`、`day1-dual` 注册到独立的 `$D1/registry/summary.csv` 与 `runs/<config>/<dataset>-<unit>/<eob_dir>/`。三个别名要逐库解析，核查预期文件和实际 clean view，再冻结哈希。**这里有个会烧掉整批配额的细节**：`pred:` 注册失败时官方可能静默退回 `none`，`path:` 则指向一个固定目录，不能给多库自动分发。合法回退应预先登记，意外回退要在调用 solver 前截住。[官方解析逻辑](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/eob_t2/agent_view.py:62)

### 8–24h　官方小测按库分批，按题结账

注册完成后先加 `--units fdabench/regional_sales` 跑一个库，读取四臂实际 token、耗时及周额度变化，再去掉该过滤器补齐同一清单。**建议今天实验最多用 5 个周额度百分点**，以当前 95% 算到约 90% 停。所谓“只耗 5–8%”没有可核实的固定兑换率。先保住完整配对；预算不足时停止开启新库。

```bash
cd "$OB_ROOT/OntologyBench/harness"
export EOB_T1_DIR="$D1/registry"

python scripts/run_t2.py --methods codex --model gpt --effort high \
  --questions "$D1/pilot_blind.jsonl" \
  --ontologies none pred:codex-gpt pred:day1-hard pred:day1-dual \
  --granularity unit --max-batch-size 2 --jobs 2 --eval-every 0 \
  --units fdabench/regional_sales --out-dir "$D1/t2"
```

固定实际模型 ID。若用 GPT‑6.2‑sol，结果标为“官方 harness 上的新 solver”，与本次重跑的 raw 配对。全部输出冻结后，独立评分进程运行：

```bash
python -m eob_t2.evaluate --runs-dir "$D1/t2" \
  --questions "$EOB_DATA_DIR/downstream/questions.jsonl"
python scripts/score_t2_official.py \
  --eval-jsonl "$D1/t2/eval.jsonl" --baseline none
```

评分前另对冻结的 `UID × 臂` 清单做左连接。官方评估器从已有 `run.json` 起算，配对脚本取共同 UID，整场未产出记录的失败可从分母消失。实验须按预先统一的重试规则处理，最终缺答记零，Krama 使用连续分。官方原臂会使用的 `invalid` 产物保留状态，并另报共同有效集敏感性。[评估器](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/eob_t2/evaluate.py:528) · [配对评分脚本](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/scripts/score_t2_official.py:42)

**今晚的 Go 是批准扩测。** 我要求看到两条不同的轨迹：一条能重放“raw 对、原本体错、编译后恢复”；另一条在不同库能重放“raw 和原本体都错、编译后因采用某项有效规则而提高”。DABstep 同时要在 12 道覆写题上相对硬臂净救回至少 2 道，另外 12 道组合及普通题合计新增损失至多 1 道。轨迹里要能定位实际 SQL、过滤、参数或归并的变化。12 道 OB 题中一题就是 8.3 pp，今晚不以显著性或百分比决定论文生死。

## 五、两周主实验与最终止损线

| 主表 | 固定设计 | 核心读数 |
|---|---|---|
| **A．OntologyBench，下游主结果** | 补齐 94 个有题单元、311 题。至少两种异构建图器、两种 solver。列出 raw、原本体、等 token/同声明类型/依赖闭合的随机剪枝、单轴、双轴、Gold。开发和未调参库分列。 | 官方加权口径，即逐题等权，另报逐库均值。对 \(D=S_{\rm arm}-S_{\rm raw}\) 分报 \(E[D_+]\) 与 \(E[(-D)_+]\)，另列超过 raw 和原本体两者的真正解锁、实际采用率、时延和 token。按库配对重采样，逐库留一。 |
| **B．DABstep，机制主结果** | 开发 200 题、同 27B、同 10 轮。固定 Evo/RIGOR/AutoSchemaKG 候选，分开干预依赖闭包、呈现方式和可覆写性。人工标准层只作参照。 | 假设题、多表组合、普通聚合分别给 `+救活/−带偏`、超轮晚答、1:N 归并、默认参数残留。单一业务湖的 200 道题不能充作 200 个独立数据库。 |
| **C．编译器诊断** | 12 个建图配置逐一报告机会覆盖、误固化、反例及合法路径保留。Gold 与官方 11 项评分只在产物冻结后使用。 | 能明确区分哪些规则压根没发现、哪些有声明但无法验证、哪些验证后因交付失败没被采用。FinMMDocR 的 +5.6 pp 可作为动机，若要主张跨模态泛化，再做独立文档复验。 |

第 2–5 天冻结算子、作用域、匹配长度对照及盲评规则。第 6–10 天补库、第二建图器和第二 solver。第 11–14 天看未调参库的配对区间、损害及跨库稳定性。已公开并反复分析的 `superstore` 等案例作为开发案例披露。原 KramaBench 的 104 题盲审与 OB 的 99 题有来源重叠，也应披露。

**最可能翻车的两个暗坑决定最终去留。**

1. **验证器擅长证明结构正确，剩下的知识仍然算不出目标业务量。** 若胜原本体、主要靠止损，且独立核查表明缺的是清洗或指标定义，转形态 II 的最小版本，只补两类可跨库复用的规则。若 DABstep 一接人工规则才涨，也按发现缺口处理。不要用更多 Join 掩盖公式缺失。
2. **看似双轴获胜，实际收益来自少读 YAML、模型换了或挑中了历史翻转题。** 只有在冻结测试上胜过 raw 和匹配剪枝、下行损害减少，并在同内容覆写对照中保住 DABstep 的组合题收益，才把形态 I 写成主论文。若知识充分、采用率高，而充分扩样后匹配对照仍追平它，就停止把双轴编译作为独立主贡献。

**今天最值得花配额买的证据，是一次可复验的真正解锁。** 组内已经充分证明错误语义会伤人。接下来决定这篇论文高度的，是能否指出一项自动建图器原本就拥有、raw solver 没用好、经编译后确实改变了正确答案的知识。