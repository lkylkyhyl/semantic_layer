# Antigravity 独立深度调研：面向异构图文表文档的语义层、符号化工具与决策加速 Data Agent 新课题提案（2026-12-06）

> **调研说明**：本报告在尚未读取远端 `aizoo` Codex (`gpt-6.2-sol`, `max`) 输出前独立完成（零互相锚定），基于最新 2025–2026 Web 文献检索与我们的 DABstep 200 题 + KramaBench 104 题一手实证底座，逐一回答 [research_topic_ideation_brief_heterogeneous_decision_agent_20261206.md](file:///d:/semantic_layer/reports/research_topic_ideation_brief_heterogeneous_decision_agent_20261206.md) 第四节的 6 项核心问题。

---

## 一、学术缝隙与防踩坑诊断（先泼冷水再找真金）

### 1.1 2025–2026 实时补检出的“高危撞车雷达”
除了简报中已列出的 `EvoOntology` (`arXiv:2609.15779`)、`OGDA` (`arXiv:2611.12114`)、`Agentic Data Contracts` (`arXiv:2609.22259`)、`VisDoMRAG`、`MegaRAG`、`ACM` (`arXiv:2607.21503`) 之外，本次实时检索还发现两篇 **2026 年 10–11 月刚上线的高相关直接竞品**，必须在立项前正面避坑与差异化：
1. **`RouteDRAG` (2026.10)** — *Learning to Route and Control Agentic Execution for Multimodal Document RAG*：在长多模态文档（文+表+图）上建统一图索引，用序贯策略学习自适应路由，在约 20% 简单查询上跳过完整 Agent 检索循环走直达路径。
   * **警示**：如果只讲“在多模态 PDF 上训一个黑盒路由器决定走 RAG 还是走 Agent”，**已经直接与 `RouteDRAG` 撞车**！
   * **真实缺口**：`RouteDRAG` 只做“检索路由”，底层索引是**描述性文档图**，既不抽取跨模态**数值计算规则/口径**，也不编译**可执行的符号化算子/函数**，其路由信号是**无误差界保证的黑盒分类器**（面对 DABstep `total_fees` 或 FinMMDocR 隐式金融口径仍会静默算错）。
2. **`Living Context Graphs (LCG)` (NeurIPS 2026 Workshop, 2026.11)** — *Continual Semantic Learning for Enterprise Data Reasoning*：将“语义学习”与“服务期上下文路由（Context Routing）”分离，在数据仓库上持续沉淀可复用的概念图来降低延迟和成本。
   * **警示**：纯讲“把语义层存下来供下次查询省 token/提速”也不够新，必须落到**异构图文表跨模态运算语义 + 符号化算子执行 + 理论扎实的决策控制信号**。

### 1.2 “缝合怪（Frankenstein）”三大审稿雷区（必须砍掉的伪创新）
把导师讨论的三个要素——① 异构图文表语义层、② 符号化工具封装、③ Decision Model 跳层加速——简单堆在一起，审稿人会立刻打出以下三张拒稿牌：
1. **雷区 A：硬拼“模型内部层跳过（LLM Transformer Layer Skipping）”与“Agent 语义层”**
   * 如果“跳层”被理解成去改 Transformer 权重内部跳过若干解码层，它会和“异构文档语义层构建”割裂成两篇完全不相关的论文（一篇是 LLM 推理加速，一篇是 Data Agent / DB 系统）。
   * **正确统一口径**：把“跳层（Tier/Hierarchy Skipping）”定义在**异构语义层与认知执行层级**上——即**跳过底层原始 PDF/视觉重解析、跳过多轮探索试错、跳过冗余深度 Thinking（`thinking=off` 直达符号化算子执行）**，只在语义确定性不足或跨模态规则分叉时才逐级“下钻（Escalate）”到慢思考与原始多模态层！这样既完全承接导师“通过 Decision Model 跳层避免冗余思考、提速且稳定”的直觉，又与语义层形成**严丝合缝的因果闭环**。
2. **雷区 B：把“上下文剪枝”当成 27B 丢解的万能药**
   * 我们的实证已经铁板钉钉地证明：`adc` 把 `qwen3.8-27b` 噪声拉到 **32 万–93 万 tokens** 准确率仍为 **96.7%–100%**；27B 真正丢解的原因是**漏建计算规则（第一锅）+ 短轮数手写复杂代码出错（第二锅，结构化模板 10 轮内立涨 +20.5 pp）+ 单跳检索漏召回依赖链（第三锅）**。
   * **正确定位**：给导师做 Breakdown 时要拿实测数据透明说清——“清理上下文”的核心不是靠启发式删文字（那治标不治本，甚至会触发 `Protocol-Preserving Context Trimming` 指出的约束丢失），而是**用“语义层依赖闭包 + 符号化函数封装”把几万字散落图文表压缩成几百 token 的强类型可执行契约**（这才是本质意义上的“上下文更干净”！）。
3. **雷区 C：为了迎合“多模态”而把精力耗在重造 OCR / PDF 解析器上**
   * 数据库/Agent 顶会不会奖励你调一个更好的 OCR；应该把上游文档解析器（如 MinerU / Docling / VLM page parser）作为**标准化、可替换的物理提取层**，把研究核心钉死在**解析之后的“跨模态计算语义编译 + 符号化算子封装 + 风险受控的决策加速”**。

### 1.3 一根真正统一的第一性原理（First Principle）
把“异构图文表语义层 + 符号化工具 + 决策模型跳层”焊成一块铁板的唯一第一性原理是：
> **“编译期沉淀可执行语义确定性，查询期用语义确定性信号驱动风险受控的分级跳层执行（Compile-Time Verifiable Operational Semantics Drives Run-Time Risk-Controlled Tiered Execution）。”**

一句话讲透两者的共生关系：
* **没有可执行语义层，Decision Model 就是瞎猜**（像 `RouteDRAG` 一样只能凭文本表面特征猜难度，面对 `is_credit=null` 或财报脚注单位换算这种“看着简单实则暗藏陷阱”的题必然翻车）；
* **没有 Decision Model，语义层就只能走一刀切的笨重流程**（要么像 `EvoPy` 一样每题都慢吞吞跑 9–10 轮写脆弱代码，要么像 `contract` 一样把多表模板硬套到单表假设题上暴跌 -10 题）。

---

## 二、3 个候选顶会级新 Research Topic 提案

### 提案 1（最贴合我们已有积累 + 导师全部诉求，首选推荐）
* **中文标题**：面向异构图文表文档的可执行语义层编译与风险受控决策跳层 Data Agent
* **英文暂定标题**：*Skip-to-Symbol: Decision-Theoretic Tiered Execution over Executable Semantic Layers for Heterogeneous Multimodal Documents*
* **目标顶会**：**VLDB / SIGMOD**（偏数据系统与执行编译）或 **KDD / ICML**（偏决策控制与 Agent 系统）
* **一句话核心科学问题**：面对混合了文本、复杂表格、图表/PDF 与关系库的异构数据源，如何离线自动编译**跨模态可执行计算语义层（带确定性与可覆写双轴标注的符号化算子）**，并在查询期将其建模为**风险受控的序贯决策问题**，让轻量级模型（如 27B）在确定性信号充分时**跳层直达符号算子执行（免重解析、免深度 Thinking、少轮次）**，仅在信号分叉/缺失时升级慢思考与原始多模态下钻？
* **统一技术框架（三层架构 + 决策控制器）**：
  1. **离线层 · 跨模态可执行语义编译（Heterogeneous Executable Semantic Layer）**：
     * 物理抽取（统一把 PDF 文本/脚注、多级表格、图表提取数据点与关系库表映射到带页码/坐标溯源的统一 IR）；
     * **跨模态计算规则发现 + 数据反证验真**：专挖改变算数的 5 类通用规则（物理清洗/单位与量纲对齐、跨表/跨图文值域映射、空值/通配语义、时间/口径粒度、1:N 合并与公式定义），用真实表格/图表数据执行竞争解释，输出 **8 字段 Rule Node**（正交编码 `certainty` × `modality`）；
     * **符号化工具/函数自动编译（Symbolic Operator Synthesis）**：将 `confirmed` / `scoped_confirmed` 规则及其传递依赖闭包编译为**带显式情景参数、强类型签名与输入校验的 Python/SQL 可执行函数库**（彻底避免 `contract` 多表模板绑死伤假设题）。
  2. **在线层 · 四级跳层执行器（4-Tier Cognitive & Data Hierarchy）**：
     * **Tier 0（符号快路径 / Skip-Thinking & Skip-Raw）**：`thinking=OFF`，不碰原始 PDF/大表，直接调用语义层闭包中已验证的符号化算子函数，1–2 轮确定性出解；
     * **Tier 1（轻量组合路径 / Composed Fast Path）**：`thinking=OFF`，复用多个原子符号算子 + 干净闭包上下文拼装计算，3–4 轮完成；
     * **Tier 2（深度探索与跨模态下钻 / Escalated Slow Path）**：开启 `thinking=ON`（或强模型/VLM 局部重读特定图表页），针对 `pending_competing` 或低覆盖缺口做按需上下文剪枝与多步推演；
     * **Tier 3（有界拒答 / 源级澄清）**：当语义层验出不可消解的真歧义（如 `total_fees` 未明示 1:N 口径或 KramaBench 欠定义口径）时，输出双解释反例与精确澄清信号，避免瞎猜翻车。
  3. **核心纽带 · 决策模型（Calibrated POMDP / Risk-Controlled Decision Model）**：
     * 不做黑盒猜难度的路由器，而是将**语义层结构化充分性特征**（目标指标的规则覆盖率、传递依赖闭包完整度、算子签名与问题参数的匹配度、`certainty` 状态、跨模态单位一致性）与**轻量化查询特征**输入一个经 **Conformal Risk Control / 拉格朗日代价约束校准** 的轻量 Decision Model，在每一步动态计算各动作的 **期望信息增益 − 计算代价（VoI − Cost）**，在严格控住快路径误跳率 $\alpha$ 的前提下最大化加速比与准确率。
* **相对竞品的不可替代增量**：
  * vs `EvoOntology` / `OGDA`：从“纯数据湖描述性本体”跃升为“**覆盖图文表多模态 + 可执行符号算子编译 + 决策跳层加速**”；
  * vs `RouteDRAG`：路由依据不再是黑盒文本分类，而是**可审计的语义确定性与算子完备性信号**，不仅省探索轮次，还直接省去冗余 Thinking 与易错手写代码。
* **核心风险与审稿人尖锐质疑**：
  1. *“离线编译的符号化函数本身错了怎么办？Tier 0 跳层岂不是更快地算错？”* → 必须用**离线数据反证验真 + 单元测试沙盒 + 在线不变量断言（assertion failure 自动退回 Tier 2）**来闭环兜底；
  2. *“Decision Model 需要多少标注数据训练？跨新数据集能不能零样本泛化？”* → 决策状态特征必须设计为**域无关的语义结构信号**（覆盖率、确定性、参数匹配度、执行断言状态），做到跨数据集少样本/零样本校准泛化。

---

### 提案 2（偏 NeurIPS / ICML 理论与决策控制视角）
* **中文标题**：异构数据智能体的信息价值驱动序贯决策：统一上下文剪枝、模态下钻与自适应思考
* **英文暂定标题**：*Value-of-Information Data Agents: Formulating Heterogeneous Multimodal Analysis as Cost-Sensitive Sequential Decision Making*
* **目标顶会**：**ICML / NeurIPS**
* **一句话核心科学问题**：将异构文档 Data Agent 的每一步交互（调用语义层算子、读取图表视觉页、剪枝冗余上下文、开启/关闭 Thinking、提前停止输出）统一建模为**受计算预算约束的部分可观测马尔可夫决策过程（Budgeted POMDP）**，用**可验证信息价值（Expected Value of Information, EVoI）**取代固定轮数 ReAct 循环。
* **统一技术框架**：
  * 维护显式信念状态 $b_t = (\text{已验证事实图}, \text{候选公式/口径集合}, \text{已用成本}, \text{上下文熵})$；
  * 动作空间显式包含 5 类原语：`InvokeSymbolicTool`（跳层快路径）、`DrillDownModality(page, table/chart)`（按需跨模态细读）、`PruneContext`（保协议上下文压缩）、`ToggleThinking(budget)`（按需开关慢思考）、`Stop / Clarify`；
  * 离线通过轻量语义层构建动作空间与转移先验，在线用轻量 Decision Model（基于强化学习 / 离线轨迹蒸馏 + Conformal 校准）做最优停止与路径控制。
* **相对竞品增量**：比 `ACM` / `Focus Agent` 多了跨模态与符号算子动作空间；比 `ARM`（只控 Thinking 长度）与 `RouteDRAG`（只做一次入口路由）实现了**全轨迹联合决策控制**。
* **核心风险与审稿人质疑**：
  1. *“POMDP 形式化是不是只停留在 Section 3 的符号装饰，实际代码只是个简单分类器或启发式？”*（ML 顶会最反感“伪形式化”）；
  2. 如果底层语义层本身漏抽了规则，单靠决策模型无法无中生有，必须保证语义抽取底座足够强。

---

### 提案 3（偏 ACL / KDD 多模态文档与可执行知识层视角）
* **中文标题**：跨图文表可执行语义契约：面向长金融与企业异构文档的自动规则编译与神经符号推理
* **英文暂定标题**：*Cross-Modal Executable Semantic Contracts: Compiling Text, Tables, and Charts into Verifiable Symbolic Tools for Document Data Agents*
* **目标顶会**：**ACL / EMNLP / KDD**
* **一句话核心科学问题**：如何自动打通企业/金融长 PDF 中“**正文/脚注口径定义 + 复杂财务表格数据 + 视觉图表趋势**”的语义断层，离线自动编译为**可审计、可复用的跨模态符号化函数库（Executable Semantic Contracts）**，让中小参数量开源模型（27B）在不依赖超长上下文试错的前提下逼近甚至追平专家手写契约与闭源强模型？
* **统一技术框架**：
  * 专注“异构图文表 → 跨模态公式/口径抽取 → 数据一致性校验（图表值 vs 表格值 vs 正文描述交叉对账）→ 符号化工具自动合成 → 轻量门控调用”；
  * 决策模块作为轻量执行门控（检测契约命中则直接执行符号函数，未命中则回退普通多模态 Agent）。
* **相对竞品增量**：正面填补 `FinanceBench` / `OfficeQA` / `FinMMDocR` / `VisDoM` 领域“只有多模态 RAG 检索、没有自动编译可执行语义契约与符号工具”的空白。
* **核心风险与审稿人质疑**：
  1. 导师重点关心的 **Decision Model / 跳层加速** 在此提案里偏弱（容易沦为附属工程模块）；
  2. 强依赖上游图表数值提取（Chart-to-Table）和复杂 PDF 表格解析精度，解析噪声可能成为主要误差源。

---

## 三、正面论证导师的核心理论追问：Data Agent 能否真正形式化为“决策问题”？

**结论：完全可以，而且这是跳出“工程拼装”并打穿顶会理论深度的绝佳抓手——前提是决策信号必须锚定在“可执行语义层的确定性与信息增益”上，而不是拍脑袋的置信度阈值。**

### 3.1 严格形式化：成本敏感的异构语义决策过程
将一次查询 $q$ 在异构数据湖 $D = (D_{\text{tab}}, D_{\text{doc}}, D_{\text{chart}})$ 与离线编译的语义层 $\mathcal{S}$ 上的求解过程，建模为有限步成本敏感决策问题 $\mathcal{M} = (\mathcal{B}, \mathcal{A}, \mathcal{T}, C, R)$：
* **状态（Belief / Evidence State）$s_t = (q, \mathcal{E}_t, \mathcal{K}_t, \mathcal{U}_t, b_t)$**：
  * $\mathcal{E}_t$：当前已获取并经结构化压缩的证据切片（跨模态溯源）；
  * $\mathcal{K}_t \subseteq \mathcal{S}$：已激活的语义规则闭包及对应符号化算子集合；
  * $\mathcal{U}_t$：当前未决不确定性集合（包含 `pending_competing` 竞争规则组、缺失跨模态实体/单位对齐、执行断言异常）；
  * $b_t$：已消耗计算代价（轮数、延迟、Thinking tokens、VLM 解析次数）。
* **分级动作空间 $\mathcal{A}$（自然统一“跳层、工具封装、上下文剪枝与慢思考”）**：
  * $a_{\text{skip}}$（**跳层快路径**）：不开启 Thinking、不读原始 PDF/表，直接绑定参数调用已编译的符号化算子 $f \in \mathcal{K}_t$ 并运行后置不变量检验；
  * $a_{\text{retrieve}}$（**闭包补检 / 跨模态下钻**）：按依赖图缺口定点读取缺失表/PDF页/图表区域；
  * $a_{\text{prune}}$（**保契约上下文剪枝**）：丢弃已完成的原始试错轨迹，仅保留溯源证据与符号化中间结果；
  * $a_{\text{think}}$（**开启深度思考**）：切换至 `thinking=ON`（或更强推理解码）处理非模板化多步组合推理；
  * $a_{\text{stop/clarify}}$（**终止作答或发源级澄清**）。
* **优化目标（拉格朗日风险-代价最优控制）**：
  $$\max_{\pi}\; \mathbb{E}\big[\text{Acc}(\pi; q)\big] - \lambda \cdot \mathbb{E}\big[\text{Cost}(\pi; q)\big] \quad \text{s.t.} \quad \mathbb{P}\big(\text{Err}(a_{\text{skip}}) \mid \pi(s_t)=a_{\text{skip}}\big) \le \alpha$$

### 3.2 拒绝拍脑袋：“跳层信号（Decision Signal）”应该从哪 4 个客观维度来？
传统路由论文最大软肋是只用 LLM 自己口头说的信心或文本 Embedding 分类（极易幻觉过自信）。结合我们的语义层设计，**Decision Model 的输入信号应该是 4 类可审计、域无关的硬信号**：
1. **语义覆盖与依赖闭包完整信号（Coverage Signal）**：查询解析出的目标指标、过滤维度与时间粒度，是否 100% 落入语义层 $\mathcal{S}$ 的已建节点中，且传递依赖闭包无悬空指针？
2. **规则双轴确定性信号（Certainty & Modality Signal）**：激活闭包中的所有 Rule Node 是否均为 `confirmed` / `scoped_confirmed`（零 `pending_competing` 冲突），且若问题包含假设/反事实条件，对应参数是否显式标记为 `overridable_param`？
3. **跨模态对齐与单位一致性信号（Cross-Modal Alignment Signal）**：对于图文表混合查询，文本口径、表格表头/单位（如 `in millions`、`%`、日历年 vs 财年）、图表坐标轴量纲是否已对齐且交叉核验一致？
4. **轻量执行与运行时断言信号（Execution & Invariant Signal）**：快路径符号算子自带轻量前置/后置不变量检查（例如空匹配率告警 `matched_rows == 0` 立即拦截 `capture_delay` 映射缺失、多规则 1:N 触发计数告警、量级越界检查）——**一旦任何断言触发，Decision Model 立即撤销跳层、无缝退回慢路径！**

> **为什么这样就能做到“快而不翻车”？**  
> 因为可以通过 **Split Conformal Risk Control / Learn-Then-Test** 在开发集上校准决策阈值，严格提供有限样本下的误跳风险上界 $\le \alpha$（例如保证快路径错误率低于 3%–5%）；同时运行时断言充当确定性安全网。审稿人看到这四类硬信号 + 风险控制校准，绝不会再质疑“启发式拍脑袋”！

---

## 四、异构图文表（PDF + 表 + 图 + 文本）大规模高信噪比评测矩阵设计

针对导师“10 题太小、必须引入大规模异构图文表与金融基准”的要求，结合 27B 开源模型算力现实与顶会统计功效（80% power 检出 5 pp 差异约需数百题），建议采用 **“1 个规则密集主阵地 + 2 个异构多模态大基准 + 1 个跨域抗欠定义压力测试”** 的 **4 基准组合（总计 >1,000 题有效评测池）**：

| 定位 | 推荐基准 | 覆盖模态 | 评测规模建议 | 选择理由与核心检验能力 |
| :--- | :--- | :--- | :---: | :--- |
| **主阵地 1（规则组合与跳层极限）** | **DABstep**（已有底座） | 多关系表（CSV/JSON）+ 长业务规则文档 | **200 开发 + 195 永久封存盲测**（总 395 题） | 隐式计算规则（1:N 累加、通配、分桶、假设情景）密度最高；已有 6 臂 + 外部 `adc` 完整对齐底座，最能检验**符号算子编译**与**规则泛化不伤假设题** |
| **主阵地 2（金融图文表长 PDF 核心）** | **FinMMDocR** (AAAI) + **FinanceBench (Open 150)** | **PDF 页面图像 + K 线/专业图表 + 密集财报表格 + 长正文/脚注** | **FinMMDocR 600 英文（或全 1,200 题）+ FinanceBench 150 题** | 直接回应导师点名金融场景 + 图文表三模态全覆盖！FinMMDocR 平均 50.8 页、65% 跨页、平均 11 步数值推理、57.9% 含隐式金融场景，最强 MLLM 仅 58%（无饱和风险）；FinanceBench 150 题开源现成、企业界与审稿人高度认可，可快速做先导汇报 |
| **主阵地 3（超大规模异构企业 PDF）** | **OfficeQA / OfficeQA Pro** (Databricks, `arXiv:2603.08655`) | 历史财政部公报 **扫描 PDF（复杂多页表 + 图表 + 叙事文本 + 历史数据修订）** | **OfficeQA Full 246 题（含 Pro 133 难题）** | 2026 最新标杆（697 份 PDF / 8.9 万页），兼具多文档检索、跨页复杂表、图表与修订口径校验，极契合 VLDB/SIGMOD/KDD 胃口 |
| **辅助压力测试（跨领域防过度承诺）** | **KramaBench**（已有盲审）+ 可选 **DocFinQA 抽样 300 题** | 6 域异构数据湖（CSV/Excel/GPKG/文本） / 超长纯文+表财报 | KramaBench 104 题（纯净 23 题 + 欠定义 76 题压力测） | 不再把 KramaBench 10 题当唯一主表，而是专门用来测**跨领域泛化**及 **Tier 3 欠定义口径防翻车（Broken 率）**；若需补充大样本纯文表统计功效可加 DocFinQA 抽样 |

* **四维统一评测指标（紧扣导师要求的“更准、更快、更稳、更干净”）**：
  1. **准确度**：Exact Match / 数值容差准确率（按简单/中等/复杂/跨模态/假设题分层报 + 配对 McNemar & 95% CI）；
  2. **速度与跳层收益**：平均交互轮数、端到端墙钟延迟（P50 / P90）、平均总 Token（区分 Reasoning/Thinking tokens 与 Context tokens）、**Tier 0/1 跳层覆盖率（Fast-Path Coverage）与跳层精确率**；
  3. **稳定性**：3 次不同随机种子/重跑的标准差（Variance）、以及相对无语义层裸跑的 **`Fixed / Broken` 净救回比**；
  4. **模型边界对照**：主表固定轻量开源模型 **`qwen3.8-27b-fp8`**（对比 `thinking=OFF` vs `thinking=ON` vs 决策模型动态按需 `thinking`），并在精选子集（如每基准 100 题）上补测强闭源/大模型（如 `gpt-6` / 70B+ VLM）证明方法既能**大幅拉高小模型上限**，也能**为强模型降本提速**。

---

## 五、端到端全链路 Breakdown 诊断协议（直接回答导师“链条到底哪出问题”）

为让导师一眼看清全链条损耗并科学判定“什么时候才该换模型”，设计 **6 阶可控归因瀑布实验（Waterfall Diagnostic Protocol）**，在 DABstep 200 题 + FinanceBench 150 题（或 FinMMDocR 200 题抽样）上逐级“注入 Oracle / 剥离变量”：

| 诊断阶梯 | 测清哪一环的锅 | 实验操作（可控对照） | 量化产出指标 |
| :--- | :--- | :--- | :--- |
| **L1 · 物理多模态解析层** | PDF/表格/图表没提取对 | 对比自动解析产物 vs 人工核验/金标表格与图表数值切片 | 解析保真率（表 TEDS / 图数值误差率）导致的不可挽回损失 `Δ_parse` |
| **L2 · 语义层与规则构建层** | 建层漏抽计算规则/口径 | 固定同一下游执行器，对比 `自动建层(Evo/OGDA/Ours)` vs `金标规则清单/契约` | 规则发现召回率、验真精确率、漏建损失 `Δ_build` |
| **L3 · 索引与依赖闭包检索层** | 规则建进去了但没查全 | 对比 `0-hop 单跳检索` vs `传递依赖闭包打包` vs `全量金标规则直塞` | 首次读取交齐率（Recall@1st-turn）、漏检损失 `Δ_retrieve` |
| **L4 · 上下文治理与剪枝层** | 冗余/干扰项把模型带偏 | 固定金标规则已召回，对比 `原始长上下文` vs `保契约剪枝上下文` vs `拼入干扰文档` | 上下文冗余敏感度 `Δ_context`（直接检验并向导师展示“纯噪声 vs 缺结构”的真差） |
| **L5 · 推理预算与 Thinking/决策层** | 没开 Thinking / 轮数触顶 | 同份干净证据下，跑 `27B (thinking=OFF, 10轮)` vs `27B (thinking=ON, 10轮)` vs `27B (30轮)` vs `Decision Model 动态跳层` | 推理深度损失 `Δ_think`、轮数触顶率、Token/延迟加速比 |
| **L6 · 符号化工具封装与模型天花板层** | 懂规则但写错代码 vs 基座真上限 | 对比 `纯文本规则+自写代码` vs `封装好的符号化算子/函数调用` vs `强模型(gpt-6-luna / VLM)` | **符号封装救回率 `Δ_symbol`**；剩余在 `金标证据 + 符号算子 + thinking=ON` 下 27B 仍算错且强模型答对的比例 = **27B 真实能力硬天花板 `Δ_backbone`** |

* **何时升级模型的客观判据**：只有当 **L1–L5 损耗基本抹平**且在 L6（已给齐干净证据 + 符号化算子 + 开 Thinking）下 27B 仍落后强模型 **> 15 pp**（尤其在多模态视觉读图/长跨页推理上），才正式判定 27B 基座为硬瓶颈并升级至带视觉能力的强开源模型（如 Qwen-VL / 72B+）作为主干；反之，如果 L2 + L3 + L6（符号封装）就能把 27B 从 33% 拉到 60%+ 且速度翻倍，这就是极具说服力的“**算法赋能小模型 + 提速**”核心故事！

---

## 六、最终推荐与 14 天最小可行性验证（MVP + Go/No-Go 门禁）

### 6.1 最终推荐主攻方向：**提案 1（Skip-to-Symbol：异构可执行语义层 + 风险受控决策跳层 Data Agent）**
**推荐理由**：
1. **100% 承接既有资产零浪费**：无缝继承我们已经打磨成熟的 `r4` 沙盒、DABstep 200 题对齐账单、8 字段双轴 Rule Node 设计与 KramaBench 盲审底座；
2. **正面回应导师全部 4 个核心诉求**：覆盖异构图文表（引入 FinMMDocR / OfficeQA / FinanceBench）、端到端全链路 Breakdown、自动符号化工具封装超越 `EvoPy`/`OGDA`、并将“Decision Model + 跳层避冗余思考”从理论（成本敏感 POMDP + 风险控制）到工程（4 级跳层执行器）严丝合缝地融合进来；
3. **差异化护城河极深**：避开 `OGDA`（纯数据湖静态本体）与 `RouteDRAG`（无符号层黑盒检索路由）的正面撞车，既可冲 **VLDB/SIGMOD**，也可投 **KDD/ICML**。

### 6.2 14 天最小可行性验证路线图（MVP + 硬止损门禁）
* **Day 1–3（摸清 27B Breakdown 与 FinanceBench 速测）**：
  * 用 `r4` 重跑 DABstep Batch 1 六臂补齐无锁 200 题基线；同时在 DABstep 200 题上补测 **`qwen3.8-27b` `thinking=ON` vs `OFF`** 与 **`10轮 vs 30轮`** 的轻量对照（先抽 50 题高区分度子集验证，半天出结果）；
  * 下载并梳理 **FinanceBench 开源 150 题** 与 **FinMMDocR / OfficeQA** 样本结构，向导师提交一份 1 页纸的金融/异构图文表基准调研简报 + 全链路 Breakdown 初版数据。
* **Day 4–7（验证核心假设 ①：符号化算子封装能否让 27B 跳过 Thinking 且提分提速？）**：
  * 选 DABstep 200 题（表格+文档）+ FinanceBench 150 题（财报 PDF 文+表+图）做离线薄原型编译：抽取核心计算规则并编译为**带显式参数与运行时断言的 Python 符号化函数**；
  * 对比 `EvoPy (thinking=OFF/ON)` vs `直达符号算子 Tier 0/1 (thinking=OFF)` 的准确率、平均轮数、延迟与 token 消耗。
  * **【Go/No-Go 门禁 1】**：在 DABstep 上若符号化算子未能做到 **“准确率 ≥ 50%（超 `EvoPy` +15 pp 以上）且平均轮数/延迟下降 ≥ 40% 且 B 层假设题不翻车”**，立即停手排查算子抽象与编译质量，不盲目写 Decision Model。
* **Day 8–11（验证核心假设 ②：语义确定性驱动的 Decision Model 跳层是否优于黑盒路由？）**：
  * 构建 4 类语义硬信号（规则覆盖率、双轴确定性、跨模态单位对齐、执行断言）驱动的轻量 Decision Model，用 Conformal Risk Control 校准误跳率上限 $\alpha \le 5\%$；
  * 在 **DABstep + FinanceBench + FinMMDocR (200 题开发切片)** 上对比：全量慢思考（Always-Slow）、黑盒文本路由（类 `RouteDRAG` 基线）、与我们的语义驱动跳层决策器。
  * **【Go/No-Go 门禁 2】**：对比 Always-Slow，我们的决策器必须达到 **“准确率持平或更高（差值 ≥ -1 pp）且端到端平均延迟/Thinking token 下降 ≥ 35%”**，且快路径误跳率显著低于黑盒文本路由（至少降低一半）。若达不到，退回纯“离线跨模态可执行语义层编译”路线（提案 3），不强行硬保决策模型。
* **Day 12–14（跨基准扩量与立项定稿）**：
  * 接入 **OfficeQA** 与 **KramaBench** 压力测试，完成全套 6 阶 Breakdown 瀑布图与组会立项方案 PPT，锁定最终目标顶会与论文大纲（`heldout_195_frozen.jsonl` 全程保持零触碰）。
