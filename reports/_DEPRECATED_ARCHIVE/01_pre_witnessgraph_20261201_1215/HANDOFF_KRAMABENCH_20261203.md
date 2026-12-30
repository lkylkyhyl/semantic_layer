# KramaBench 评测与方向二跨基准验证交接文档（2026-12-03）

> **用途**：本交接文档用于在新对话或远端 `aizoo` 上直接拉起 **KramaBench** 官方数据集与评测管线，承接 **方向二（异构数据语义层自动构建与可信治理）** 在 `DABstep` 6 组 v2 基线完成后的**跨领域盲测与方法验证**。新会话读取本文档后，无需翻查旧对话即可立刻拉数、验环境、跑基线并避免全部已知工程坑。

---

## 1. 研究背景与 KramaBench 在本项目中的定位

### 1.1 前序已完成进展（DABstep 发现集）
- 已在 `d:\semantic_layer` 完成 `DABstep` `stratified_100.jsonl`（18 Easy / 82 Hard）6 组跨阵营基线 v2 Clean-Delivery 评测（同一 `qwen3.8-27b-fp8`, `enable_thinking=False`）：
  - **Audited-Ext / Official**：`evo_py` **35% / 35%** > `evo_sql` **26% / 27%** ≈ `autoschemakg_py` **26% / 26%** > `rigor_py` **24% / 22%** > `direct_py` **22% / 22%** > `ds_star` **15% / 19%**。
  - `evo_py` vs `direct_py` 净胜 **+13 pp**（`+17/-4`，Holm `p=0.0216`），但全 6 组并集上限仅 `49/100`，51 题全败。
- 已完成 Antigravity × Codex（`gpt-6.2-astra`, `max`）两轮独立诊断与交锋，结论沉淀于：
  - v2 正式基线报告：[cross_camp_baselines_v2_20261202.md](file:///d:/semantic_layer/reports/cross_camp_baselines_v2_20261202.md)
  - 双模型讨论与方法综合方案：[direction2_diagnosis_and_method_synthesis_20261203.md](file:///d:/semantic_layer/reports/direction2_diagnosis_and_method_synthesis_20261203.md)
  - 总体课题交接：[HANDOFF_20261201.md](file:///d:/semantic_layer/HANDOFF_20261201.md) · [DATA_AGENT_SEMANTIC_LAYER_HANDOFF_20261130.md](file:///d:/SchemaRecovery/handoffs/DATA_AGENT_SEMANTIC_LAYER_HANDOFF_20261130.md)

### 1.2 为什么现在跑 KramaBench？（必须遵守盲测纪律）
- **定位**：`DABstep`（支付交易表 + 规则文档）`stratified_100` 已被彻底解剖，作为**发现集（Discovery Split）**；`KramaBench`（6 领域脏乱数据湖：CSV/JSON/PDF/多行表头/空值编码/跨文件联查）作为**脱离支付领域的跨源前瞻盲测靶子**，用于检验现有语义层基线与后续自研方法（零题库语义编译器 `G + B′`）在真实脏数据湖上的泛化能力（核心目标：证明 **`Fixed > 0, Broken = 0`**，走出早期 BIRD-History `+0/-1` 陷阱）。
- **⚠️ 严格防泄露纪律**：
  1. 如果要拿 KramaBench 做“零题库建层 / 盲测泛化”，**切忌在构建器设计阶段阅读测试题标准答案或针对具体题号写硬编码规则**；
  2. 建议先抽固定随机切片（或按领域拆分：例如先拿 1–2 个轻量领域如 `archeology` + `environment` 或 `legal` 跑通基线与排障，其余领域严格封存作一次开盲测试）。

---

## 2. KramaBench 官方数据集规格与获取方式

- **官方仓库**：`https://github.com/mitdbg/KramaBench`（MIT 数据系统组）
- **官方 Hugging Face**：`https://huggingface.co/datasets/eugenie-y/kramabench`
- **总体规模**：**约 `1.7 GB`**｜**6 个领域**｜**24 个异构数据源**｜**约 1,700+ 文件**｜**104 道主任务（633 道子任务）**

| 领域 | 主任务数 | 子任务数 | 文件数 | 原始数据大小 | 特点与已知典型错因 |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Wildfire** | 21 | 120 | ~23–120 | **~1 GB** | 体积最大，多源环境/火灾统计 |
| **Astronomy** | 12 | 68 | 1,556 | **~486 MB** | 文件数量最多（碎片检索压力大） |
| **Biomedical** | 9 | 38 | 7 | **~175 MB** | 大表 + 复杂科学计算（曾出现多 `print` 污染 stdout） |
| **Environment** | 20 | 148 | 37 | **~31 MB** | 轻量化首选；含字符串大小写/空值筛选边界（如 `Violation == 'yes'`） |
| **Archaeology** | 12 | 71 | 5 | **~7.5 MB** | 最轻量热身首选；含口径筛选/缺失值处理差异（如 `capital == 'primary'`、`dropna`） |
| **Legal** | 30 | 188 | 136 | **~1.3 MB** | 题量最多且体积极小；含多行脏表头/页脚 CSV 解析错位 |
| **合计** | **104** | **633** | **~1,700+** | **~1.7 GB** | — |

---

## 3. 远端 `aizoo` 现有资产、环境与算力资源池

- **远端服务器**：`ssh aizoo@10.102.37.115`（`128GB RAM`，`2 × RTX 4090`，`/data/workspace` 约 `2.6TB` 可用）。
  - ⚠️ **本地 Windows 连 `aizoo` 网络避坑**：本地若开启 `Mihomo` 代理，**务必切回规则模式（Rule）**，切勿开全局模式（Global）+ TUN，否则校内 IP `10.102.37.115:22` 会被代理截走并报 `kex_exchange_identification: Connection closed by remote host`。
- **统一推理 LLM 路由（已验证长期在线，不占本地 4090 显存）**：
  - 地址：`http://127.0.0.1:18080/v1`（远端本机 `dynagraph-vllm-router.service`，后端 `external27b-61005-v2`，`max_model_len=131072`）
  - 模型名：**`qwen3.8-27b-fp8`**（务必设 **`enable_thinking=False`**，与 DABstep 全部 6 组基线保持同款模型！）
  - 存活检查：`curl -s http://127.0.0.1:18080/status`
- **Codex CLI（已核验恢复默认）**：
  - `/home/aizoo/.local/bin/codex`（v0.169.0，`prolite`，当前配置已确认回切为 `model = "gpt-6-astra"`, `model_reasoning_effort = "high"`）；
  - 每次无头调用务必加 `--ephemeral --skip-git-repo-check -s read-only -C /tmp`（远端容器不支持 `bwrap` 创建 user namespace，禁止在沙盒内调写工具）。

### 远端已有的 KramaBench 对接资产（重要！别重复造轮子）

| 远端路径 | 大小 | 说明与直接用途 |
| :--- | :---: | :--- |
| `/data/workspace/yanmy/LakeOrch/kramabench_integration/` | `13M` | 团队前期（与志年侧）编写的 KramaBench 本地适配脚本集，含：<br>• `local_qwen.py`：本地 OpenAI-compatible SUT（`BaselineLLMSystemLocalQwenFewShot`，支持多进程 pickle、`enable_thinking=false`、环境变量指定 URL/Model）；<br>• `install_sut.sh`：将 `local_qwen.py` 注册进克隆好的 `KramaBench` 仓库；<br>• `discovery_{archeology,astronomy,biomedical,environment,legal,wildfire}.json`：6 领域预计算文件发现列表（可用来分离“文件发现”与“语义层/代码求解”）；<br>• `aggregate_scores.py`：汇总脚本；<br>• `CODEX_REVIEW_FINDINGS.md`：历史 Codex 代码审计记录（必看避坑清单！） |
| `/data/workspace/yanmy/handoffs/KramaBench_Discovery_Reproduction_20261111/KramaBench_Discovery_Reproduction_20261111.zip` | `274M` | 历史 104 题 / 416 目录复现档案（可用于对照历史分数与复查已知评分噪音） |
| Conda 环境 `kramabench`（若在远端已建） | — | `README.md` 记录为 Python 3.11 + `pandas numpy duckdb rouge-score openai==1.72.0 untruncate_json PyPDF2 beautifulsoup4 jinja2 pyyaml typeguard rich python-dotenv pillow`；开跑前先 `conda env list` 确认是否仍在，不在则新建或复用 `.venv` |

> **现状缺口**：`/data/workspace/yanmy/datasets/` 下**目前尚未存放 `1.7 GB` 的 KramaBench 官方原始数据**。启动前需从官方 GitHub / Hugging Face 拉取到 `/data/workspace/yanmy/datasets/KramaBench`（或先向**志年**确认团队服务器是否已有现成原始数据目录与剔除评测噪音后的干净题单）。

---

## 4. 启动步骤（可直接照抄执行）

### Step 1：拉取官方仓库与 1.7 GB 数据集（在 `aizoo` 上操作）
```bash
mkdir -p /data/workspace/yanmy/datasets
cd /data/workspace/yanmy/datasets

# 1. 克隆官方代码库
git clone https://github.com/mitdbg/KramaBench.git
cd KramaBench

# 2. 按官方 README / Hugging Face 拉取 6 领域数据（约 1.7 GB）
# 注意：如遇代理问题先检查 env | grep -i proxy；ModelScope/内网直连须 unset 代理，HF 需视网络切镜像或走代理
# 官方数据集：https://huggingface.co/datasets/eugenie-y/kramabench
```

### Step 2：检查环境 & 接入统一 `qwen3.8-27b-fp8`（`:18080`）
```bash
# 检查现成 conda 环境
conda env list | grep -i krama || true

# 查看 KramaBench 集成脚本与对接方式
ls -la /data/workspace/yanmy/LakeOrch/kramabench_integration/

# 挂接 local_qwen SUT 并指向统一 18080 路由（对齐 DABstep 同款 27B！）
bash /data/workspace/yanmy/LakeOrch/kramabench_integration/install_sut.sh /data/workspace/yanmy/datasets/KramaBench

export LOCAL_QWEN_BASE_URL="http://127.0.0.1:18080/v1"
export LOCAL_QWEN_API_KEY="dummy"
export LOCAL_QWEN_MODEL="qwen3.8-27b-fp8"
```

### Step 3：先拿最轻量的 `archaeology`（5 文件 / 7.5 MB / 12 题）做 1–3 题冒烟，再跑全量/切片基线
1. **先跑通 1 题冒烟**，检查：
   - 请求确实命中 `127.0.0.1:18080` 且 `enable_thinking=False`；
   - 生成脚本的 stdout 只有**唯一一个**合法 JSON 对象（严禁 `print(df.head())` 混入）；
   - 官方评分器正常吐分且记录了 `finish_reason`、token、耗时和 `config_fingerprint`。
2. **明确对比实验矩阵（与 DABstep 保持同源对比逻辑）**：
   - **Arm 1（裸跑 / DS-Guru Direct）**：固定文件发现结果（`discovery_*.json` 或全目录）+ `qwen3.8-27b-fp8` 直接写 Python；
   - **Arm 2（现有语义层基线）**：选代表性基线（如 `EvoOntology` / `AutoSchemaKG` / `RIGOR`）在**零题库 / 严格隔离测试答案**前提下建层，经统一 `browse_semantics` / `resolve_semantics` 接入；
   - **Arm 3（后续自研方法 `G + B′`）**：将 `DABstep` 总结出的“零题库物理探针 + 文档条款双路提名 + 真实数据差分见证 + 可组合原语 / `PENDING` 挂起”冻结后迁移到 KramaBench 盲测切片，验证跨领域 `Fixed > 0, Broken = 0`。

---

## 5. 必看避坑清单（来自历史 KramaBench 审计 + DABstep v2 实战教训）

1. **KramaBench `CODEX_REVIEW_FINDINGS.md` 遗留坑（开跑前逐条核验 `local_qwen.py` 与 `aggregate_scores.py`）**：
   - **Stdout 多重打印污染**：历史上 `legal-easy-10` 出现预测值完全等于金标 `[2010..2019]` 却判 `0.0`，主因是代码里多打了一句 `print(df.head(10))` 弄坏 JSON 解析。当前 `local_qwen.py` 的 `FORMAT_RULES` 已强调 `EXACTLY ONE print(json.dumps(result))`，但建议仍检查执行器是否提取最后一行合法 JSON 并区分“代码算错”与“stdout 解析错”。
   - **长度截断静默丢失**：`max_tokens=8192` 下若 `finish_reason == "length"` 会丢失闭合代码块；务必记录每题 `finish_reason` 与 `truncated` 标志。
   - **Discovery Key 缺失静默回退**：核查 `serve_query` 缺失 `query_id` 时是否明确打印告警而非静默退化。
   - **评分跳题隐形偏差**：`aggregate_scores.py` 跳过 `string_approximate` 题型时，**必须同时打印 `scored_n`、`skipped_n` 与总题数 `total_n`**，并明确标注哪些题依赖 LLM Judge、哪些是纯客观数值/集合/F1/MRAE 指标（与 DABstep 保持同样严谨口径）。
2. **DABstep v2 踩过的 4 个评测工程坑（在 KramaBench 脚手架里直接预防）**：
   - **严禁强制收尾协议与系统提示格式冲突**：强制收尾不能要求额外前缀（如 `FINAL_ANSWER:`），也不要砍半 `max_tokens`；
   - **多线程并发 DuckDB 锁冲突**：如果用到 DuckDB，严禁在多线程里对同一库路径反复执行 `SET lock_configuration = true`（否则抛出 `InvalidInputException`），应在初始化连接 `config={...}` 中一次性配置；
   - **JSONL 断点续跑必须带配置指纹（`config_fingerprint`）**：防止改完代码/模型后误混入旧运行日志；
   - **隔离只读沙箱防泄露**：执行 Agent 生成的 Python 时，禁止访问存放测试题金标与评分脚本的目录。
3. **与志年对齐建议**：
   - 若希望与团队历史 KramaBench 结果直接对齐（如 `full-lake 0.036` → `discovery-e2e 0.2765` vs `gold oracle 0.314`），建议开跑前先找志年确认两件事：① 原始 1.7 GB 数据集是否已有内网现成副本；② 104 题中是否有需排除或单列的已知评分/题面噪音子集。

---

## 6. 关键文件速查索引

- **本地工作区（`d:\semantic_layer`）**：
  - [HANDOFF_20261201.md](file:///d:/semantic_layer/HANDOFF_20261201.md)（DABstep 资产与前期 KramaBench 档案核验摘要）
  - [cross_camp_baselines_v2_20261202.md](file:///d:/semantic_layer/reports/cross_camp_baselines_v2_20261202.md)（DABstep v2 6 组完整基线报告）
  - [direction2_diagnosis_and_method_synthesis_20261203.md](file:///d:/semantic_layer/reports/direction2_diagnosis_and_method_synthesis_20261203.md)（Antigravity × Codex `6.2Astra-max` 两轮讨论与 7 天 Go/Pivot/No-Go 计划）
  - `dabstep_eval/`（已过 5 轮 Codex 审计的隔离沙箱、对称语义层适配器与类型化审计评分器参考实现）
- **远端工作区（`aizoo@10.102.37.115`）**：
  - `/data/workspace/yanmy/LakeOrch/kramabench_integration/`（`local_qwen.py`、`install_sut.sh`、`discovery_*.json`、`CODEX_REVIEW_FINDINGS.md`）
  - `/data/workspace/yanmy/handoffs/KramaBench_Discovery_Reproduction_20261111/`（历史复现归档）
