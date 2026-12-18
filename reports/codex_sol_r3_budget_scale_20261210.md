**拍板：今天补齐 94 个库，给免费 27B 一小时接入预算。验活通过，就让它承担全量 OB 和主要消融，Codex 订阅留给冻结后的强模型复核。** 今天先跑完 **OB 48 题 × 4 臂、DABstep 24 题 × 3 臂**，再按实测吞吐扩到 **OB 60–90 题、DABstep 100 题**。全量路线值得押，今天的扩样目标要服从实际交付速度。

我核对了两份咨询稿和本地 runner。下面把双端点 HTTP 200、账户余额和 36 题次的消耗当作你们的实测。**我没有复跑 18188 上的多轮工具调用，也没有验证这套集群能关闭 thinking。** 本地状态稿中的 95% 以你更新的 **93%** 为准。 [Astra R2](/data/workspace/yanmy/ontologybench_followup/codex_consult/astra_max_r2.md) · [12-10 实证与工程状态](/data/workspace/yanmy/ontologybench_followup/codex_consult/context_tier2_and_ob_status_1210.md)

## 1. 免费 27B 能不能当全量 Solver？

**值得试，HTTP 200 只过了第一关。** 原版 `run_t2.py` 已经能通过 `EOB_CLI_MODEL_CODEX_QWEN`、`EOB_CLI_MODEL_CLAUDE_QWEN` 配合 `--model qwen` 指定真实模型 ID。接通后，确实省掉了最难解释的一块：自写 agent 循环会改变提示、工具、停止条件和失败处理。论文可以准确写成「原版 OntologyBench runner + 官方 CLI + 协议适配网关」。同一个 solver 的各臂固定 CLI、网关、工具、thinking 和预算。跨 solver 要归因到模型，优先用同一个 CLI。 [模型解析源码](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/eob_t1/methods/agent_cli.py:33) · [T2 启动逻辑](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/eob_t2/runner.py:143)

| 最可能翻车的地方 | 实际验什么 |
|---|---|
| **Codex 流式工具调用** | `namespace` 400 修完后，测 shell 参数增量能否拼好、`call_id` 能否与工具结果对应、第二轮是否继续。若该版本声明了 `apply_patch`，专门测一次真正的多行 patch；普通函数调用成功不能替它过关。先用 HTTP/SSE。只有确认 namespace 不含任务需要的工具，才裁掉它。 [Codex 配置]​​(https://developers.openai.com/codex/config-reference/) · [Responses 流式事件](https://developers.openai.com/api/reference/resources/responses/streaming-events) |
| **Claude Code 工具闭环** | 把开头的 `system` 消息按原顺序迁到顶层 `system`，保留内容。再看 `Bash`、`Read`、`Write` 的 `tool_use`、分片 JSON、`tool_use_id` 和下一轮 `tool_result`。如果开着 thinking，也要验相关块在多轮回传时能否被接受。 [Claude Code 网关协议](https://code.claude.com/docs/en/llm-gateway-protocol) · [Messages 流式协议](https://platform.claude.com/docs/en/build-with-claude/streaming) |
| **thinking、LB 和脏数据** | 同一题、同一端口对比默认与关闭设置，看服务端生成量、首个工具调用时间和最终交付。若实际后端版本支持，可分别试 Responses 的 `reasoning.effort=none`、Messages 的 `thinking.type=disabled`，或后端确认支持的预算。隐藏 reasoning 块仍可能照样生成。四端口先验模型与模板一致，多轮优先固定上游。Krama 单独检查编码、分隔符、HTML、输出 JSON 和审计。runner 的 `ok` 主要检查文件是否存在，坏 JSON 也可能有文件。 [vLLM reasoning 文档](https://docs.vllm.ai/en/stable/features/reasoning_outputs/) · [runner 状态判定](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/eob_t2/runner.py:259) |

**先试 Claude，Codex 同时跑一份验活。** 我的工程先验是 Claude 的 `Bash/Read/Write` 更容易先打通，但这不是实测胜率。如果两边同样稳定，**选 Codex 做 OB 主线**，后面 GPT‑6.2‑sol 能走同一个 CLI；如果 Claude 的合法交付率明显更高，就选 Claude，并在论文中按两套 solver 配置解释强模型复核。

**10 分钟验活**从网关改完开始计时。前 4 分钟，两套 CLI 并行跑同一个已知答案的小夹具：读一份输入、执行一次 Python、把结果写进 `out/`、再读回，至少经历一次工具结果回传后的继续调用。后 6 分钟，用原版 runner 跑一题 `superstore` 和一题 `legal`，带一份真实本体视图。过关条件是**网关日志确认全程只走免费端点、工具确实执行、答案 JSON 可解析、审计干净**。夹具必须答对；真实题答错可以进入准确率分析，但卡死、权限打架、写坏文件或本体没送到都算接入问题。这是发小批次的门槛，四端口满载稳定性由下一批测。

## 2. 这套零额外经费配置够不够投 VLDB / SIGMOD？

**够做一套有说服力的 Regular Research 实验，前提是结果能支撑论文的主张。** 免费 GPU 和已付订阅在这里是资源来源。审稿人会追问的是：固定同一批自动建图声明后，契约是否比原本体少带偏、比 raw 多解锁，以及**同等长度和依赖条件下，随机剪枝能否做到一样好**。如果全量只显示「27B 读短 YAML 会涨分」，或者强模型上收益消失且损害增加，我不会把它写成通用方法。 [SIGMOD Research 征稿](https://2027.sigmod.org/calls_papers_sigmod_research.shtml) · [PVLDB 投稿与复现指南](https://www.vldb.org/2027/submission-guidelines.html)

我会这样定最终实验：

- **OB 主表用 27B 跑 311 题。** 主建图器跑 `none / 原本体 / 匹配随机剪枝 / 硬剪枝 / 双轴`。随机剪枝匹配 solver 实际收到的长度、声明类型和依赖闭包，固定多个种子。第二个异构建图器预先锁 `ogda-deepseek`，至少复验原本体、匹配剪枝和双轴，复用同 solver 的 raw。12 种建图配置都做离线诊断，在线预算优先给这两个。Gold 可作参照。 [Astra R2 实验设计](/data/workspace/yanmy/ontologybench_followup/codex_consult/astra_max_r2.md)
- **DABstep 用现成 27B 沙盒跑既有开发集 200 题。** 保持工具、十轮预算、自动候选和内容量一致，直接比「硬绑定」与「可覆写」，分报假设题、多表组合题、普通聚合。共享同一费用规则的题按任务族解释。披露哪些题已用于开发，`heldout_195_frozen.jsonl` 继续封存。 [Astra R2 的 DABstep 方案](/data/workspace/yanmy/ontologybench_followup/codex_consult/astra_max_r2.md) · [DABstep 论文](https://arxiv.org/abs/2506.23719)
- **强模型只跑 `none / 原本体 / 契约`。** 优先全 311。若配额或时间吃紧，预先锁 **150–180 道、跨三来源和多库的分层子集**，保住完整配对。主表报官方逐题分数，同时报逐库均值、按库配对区间、救回与带偏，保留 Krama 连续分。冻结 `UID × 臂` 清单，向清单回填每次结果，最终缺答记零；登记有意回退，开跑前拦截意外 `missing_fallback`。官方评估器从已有 `run.json` 开始读，整场没写记录的失败会漏出分母。 [本体解析](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/eob_t2/agent_view.py:62) · [T2 评估器](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/eob_t2/evaluate.py:528)

**我不会为了凑数跑双 CLI 全量，也不会硬凑第二个开源模型。** 更值得做的是把 27B 的 checkpoint、量化、chat template、serving 版本、CLI、网关和逐题产物固定下来。如果集群只能提供一个会漂移的私有别名，优先补一个**公开可复跑模型的小规模配对复验**。公开逐题产物能让审稿人复算表格，重新生成结果仍需要可复现的模型配置。 [SIGMOD 工件要求](https://2027.sigmod.org/calls_papers_sigmod_research.shtml) · [PVLDB 复现要求](https://www.vldb.org/2027/submission-guidelines.html)

## 3. 今天到底跑多大？

**离线选全 94 库。** 按你给的约 10 分钟补湖估计，先把 manifest、物理绑定、本体状态和实际交付视图全扫一遍。`94 × 12 = 1,128` 是**配置位**，要保留缺失和无效状态。全表 join、扇出、复合键、行级解析先用原来 16 库做限时深查，再扩到其余库；超时或读取器缺失记 `Unknown`。这样当天既有全覆盖清单，也有能重放的反例。优先找能改变行归属、单位或归并结果的候选，仅有列存在或普通等值 Join 的证据价值有限。 [Astra R2 离线探针](/data/workspace/yanmy/ontologybench_followup/codex_consult/astra_max_r2.md)

**在线选 48 起跑，90 封顶。** OB 四臂用 `none / 原本体 / 硬剪枝 / 双轴`，跨 FDA、BI、Krama 多库，按来源和任务族提前排好 48 → 60 → 90 的嵌套题单，少从同一个大库连续加题。DABstep 先做 24 题，保留 12 道覆写、8 道组合、4 道普通聚合，三臂用原自动层、硬绑定、可覆写；有吞吐再扩到 100。**100 题跑三臂就是 300 题次**，加 OB 的 240–360，合计 **540–660 题次**。若留 8 小时，需要两条线合计每小时交付约 **68–83 个题次**。OB 默认按库会话批处理，直接看四端口满载下每小时交付多少**完整配对**，把 Krama 长尾和重试一并算进去。 [T2 批次与并发实现](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/scripts/run_t2.py:57)

这个节奏比一上来花 Codex 跑 12 题更好，**前提是 27B 已能稳定产出可评分结果**。60–90 题能看出失败集中在哪些库和任务族。即使假设二元评分、配对不一致率 20%、题间独立，95% 区间的粗略半宽仍有 **9–11 个百分点**，库内相关会进一步影响精度。今晚用两条可重放轨迹决定是否扩测：一条「原本体带偏、编译后恢复」，一条「raw 和原本体都失败、编译后因采用有效规则而改善」，最好跨库。DABstep 看覆写题能否救回，同时保住组合题。若 27B 在 raw 臂就大量交白卷，先用强模型小切片判断是否是 solver 下限，别把低分底噪当机制结论。

## 4. 立刻执行的三步

1. **现在到第 1 小时｜实验消耗 0 Codex 周额度，额外现金 $0。** 并行补湖、扫全 94 库、做 18188 适配。配置好后跑 10 分钟验活。**一小时止损**：两个 CLI 都无法完成多轮工具闭环，就把免费端口还给现成 DABstep 沙盒，OB 回到 Astra 的 12 题强模型探针，最多用 **5 个周额度百分点**。今天不新写 27B 工具循环。
2. **接下来约 2–8 小时｜免费主线 0 Codex 周额度。** 先跑 48×4 和 24×3，按库把各臂一起排、轮换端口。首批如果有**超过 10% 的题次因协议、超时或交付格式失败**，暂停扩量，定位并统一重试一轮。交付稳定、有机制轨迹、剩余时间够，再扩 OB 60–90 和 DABstep 100；否则把时间用在补齐配对和查失败。若干净轨迹显示候选里缺的是业务公式，就停止给剪枝加题。
3. **方法冻结后｜先用 1–3 小时校准，给全量预留 1–2 个运行日。** 用锁定题单中含 FDA、BI、Krama 的 **24 题 × 3 臂**读实际扣量，按你提供的速率约 **4–5 个周额度百分点**。线性外推 **311×3 约 52–65 个百分点**，**150–180×3 约 25–38 个百分点**。这是预算估计，长会话、重试和短周期限制会改变实际进度。以账户显示的 **93% 和 12‑17 重置**为排程依据；预估跑不完且留不出约 **20 个百分点**缓冲，就先完成预锁子集，再跨自然周期补齐。**Full Reset 券和 25,568 Credits 先留作兜底**，强模型走订阅登录，额外现金支出上限设为 **$0**。 [Codex 额度、Credits 与 API 计费](https://developers.openai.com/codex/pricing/)