# 交接文档 3：OntologyBench T2（311 题 / 非开发 149 题）进一步优化提准

- **交接日期**：2026-12-30
- **基准定位**：`OB T2-311`（覆盖 94 个异构数据湖的 311 道端到端 Python 数据分析问答；排除 17 个开发湖 162 题后得到严格非开发集 **`T2-149`** 跨 77 湖；三臂严格配对：`none` 无本体对照 / `pred:wg_27b_auto-qwen27b` 预测本体 / `gold` 金标准本体）
- **起点代码**：远端 `/data/workspace/yanmy/wg_v15_algo`，分支 `feat/v16-post-rc2`，标签 **`v1.6-mcp` (`588f35e`)**（含当前最优 T2 物理字段绑定预览提交 **`d888a11`**）
- **建议新开分支**：`git checkout -b feat/opt-ob-t2 v1.6-mcp`
- **优化目标**：在严格不改 `none` 对照臂、不降 OB T1 建图质量、不向非开发湖过拟合的前提下，把 **`T2-311` 预测分从 `0.6305` 拉破 `0.66–0.68+`（相对 `none` 净增益从 `+2.58pp` 拉升到 `+5–8pp`，争取 `p < 0.05` 统计显著！）**，把严格非开发 **`T2-149` 稳定站上 `0.71–0.73+`**。

---

## 一、当前全量基线成绩单（含分数据集惊人差距！）

### 1.1 总览演进（`v1.5` → `RC1` → `RC2` → `d888a11` 优选预览 → `MCP`）

| 划分 | 版本 | `none` 对照 | **`pred` 预测本体** | `gold` 金标准 | `pred - none` | W / T / L | `pred` 交付 / 通过 | `pred` 答题总词元 | 累计耗时 |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **T2-311 全量** | `v1.5` | 0.5461 | 0.6089 | 0.6806 | +6.27pp | 46 / 237 / 28 | 287 / 188 | 9.51M | 13,115s |
| **T2-311 全量** | `v1.6-rc1` | 0.6071 | 0.6206 | 0.7239 | +1.35pp | 37 / 241 / 33 | 273 / 193 | 12.63M | 23,915s |
| **T2-311 全量** | `v1.6-rc2` (`70843b5`) | 0.5983 | 0.5821 | 0.7236 | -1.62pp | 33 / 239 / 39 | 263 / 179 | 10.56M | 11,727s |
| **T2-311 全量** | **`d888a11` 静态预览（当前最优）** | **0.6047** | **0.6305** | **0.7192** | **+2.58pp** *(p=0.31)* | 37 / 245 / 29 | 267 / 194 | **8.95M** *(-29% vs RC1)* | **11,257s** |
| **T2-311 全量** | `v1.6-mcp` (`--mcp`) | 0.5935 | 0.6076 | 0.6989 | +1.41pp *(p=0.57)* | 28 / 259 / 24 | 270 / 188 | 11.32M | 14,816s |
| **T2-149 严格非开发** | **`d888a11` 静态预览（当前最优）** | **0.6577** | **0.6980** | **0.7248** | **+4.03pp** | 17 / 121 / 11 | 137 / 104 | **3.80M** *(-28% vs RC1)* | **5,163s** |
| **T2-149 严格非开发** | `v1.6-mcp` (`--mcp`) | 0.6242 | 0.6510 | 0.6913 | +2.69pp | 16 / 121 / 12 | 142 / 97 | 5.09M | — |

### 1.2 三大子集逐项拆解（**最大提准金矿就在这张表里！**）

| 子集 | 题数 | `none`（Preview 轮 / MCP 轮） | `RC2 pred` | **`d888a11` 静态预览** | **`MCP pred`** | `gold` 金标准 | **与 Gold 差距 (`Gold - Preview`)** |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`FDABench`** | 118 | 65.3% / 64.4% | 68.6% | **75.4%** ✅ *(+10.1pp vs none!)* | 66.1% *(5W/16L vs Preview)* | **75.4%** | **0.0pp（已追平金标准!!）** |
| **`BI-Bench`** | 94 | 68.1% / 63.8% | 59.6% | **68.1%** *(+0.0pp vs none)* | 66.0% *(+2.1pp vs none)* | **75.5%** | **-7.4pp** |
| **`KramaBench`** | 99 | **47.5%** / **49.1%** | 44.5% | **43.5% ⚠️ (-4.0pp 低于 none!!)** | **49.5%** *(12W/6L 胜 Preview!)* | **64.3%** | **-20.8pp（全表最大黑洞!!）** |

---

## 二、深度根因取证（一眼看穿 `0.6305 → 0.7192` 这 `8.9pp` 差距在哪！）

远端诊断证据目录：`/data/workspace/yanmy/wg_v15_algo/wg_experiments/results/v16_post_rc2/ob_t2_opt/iter1/` 与 `v16_mcp_eval/ob_t2_311/`（核心文件：`DECISION.md`、`metrics.json`、`contrasts_ob_t2_311.json`、`stdio_replay.json`）。

1. **铁证 #1：`FDABench` 已追平 `Gold`（75.4% = 75.4%），全表近 70% 的失分黑洞集中在 `KramaBench`（仅 43.5%，反倒比无本体 `none` 低 4.0pp）！**
   - 对比 `OB-109` 的 T1 建图分一眼就明白：
     - `FDABench` T1 = `0.4916` → T2 `Pred` = **`75.4%`**（平 Gold！）；
     - `BI-Bench` T1 = `0.4306` → T2 `Pred` = **`68.1%`**（距 Gold 差 `7.4pp`）；
     - **`KramaBench` T1 = `0.1650` → T2 `Pred` 静态预览 = `43.5%`（比不给本体的 `none 47.5%` 还低 4pp！），而 `MCP` 不把低质量静态预览强塞进首屏，立刻涨回 `49.5%`（12 胜 6 负赢了静态预览）！**
   - **根因双重叠加**：
     - **建图层（T1 质量短板）**：`KramaBench` 湖包含大量复杂异构多文件（深层目录、无规范表头 CSV、非结构化/半结构化文本与文档、跨文件隐式口径指标），当前 T1 建图（`0.165`）漏掉了关键文件与口径说明，且自动推断出的部分弱置信关系/约束反而误导了 T2 解题模型！
     - **消费层（静态预览“负迁移”问题）**：当某个湖的 T1 建图置信度很低或覆盖率不全时，静态预览仍然以“权威本体”的口吻把不完整/有噪的关系与列硬塞进首屏，误导 27B 忽略了 `./lake/` 里真正有用的其余文件（而 `none` 和 `MCP` 促使模型主动去扫 `./lake/`，反而多答对了不少题！）。
2. **铁证 #2：`BI-Bench` 上 `Preview (68.1%)` 与 `Gold (75.5%)` 的 `7.4pp` 差距**：
   - `d888a11` 把开发集 162/162 题的物理列名都显式亮出来了（从 8/162 → 162/162，一举带来 `+4.84pp` 暴涨和 `-15.2%` 省词元），但在 `BI-Bench` 上 `Gold` 仍比 `Pred` 高 `+7.4pp`。
   - 差距核心在 **高价值商业口径信息**：`Gold` 本体里自带清晰的**指标计算公式、去重/过滤口径、空值/异常值处理、多表维度与事实表角色区分**；而 `Pred` 在 `3,800` 字符预算下，要么 T1 还没把这些语义完整抽出来（`S.attr_semantics = 0.036`、`M.conditional_mapping = 0.098`），要么预览里仍混进了噪音推断指标挤占了真正有用的业务定义。
3. **铁证 #3：为什么 `MCP` 在 `KramaBench` 赢了 `Preview`（`12W/6L`），却在 `FDABench` 惨败（`5W/16L`）？**
   - `stdio_replay.json` 显示：T2 MCP 臂发起了 `242` 次 `wg_resolve_semantics`，有 **`93` 次空返回**（`391/718` 词未命中！）；在结构清晰的 `FDABench` 上，静态预览首屏直接给全了物理路径+列名+约束（0 额外轮次），而 MCP 让 27B 白白花 1–2 轮调 `overview`/`resolve` 甚至查空，反倒消耗了 8 轮解题预算（总词元 `+26.5%`、耗时 `+31.6%`）！
   - 而在复杂混乱的 `KramaBench` 上，静态预览强塞噪声拖后腿，按需查询的 MCP 反而避开了噪声（`49.5%` vs `43.5%`）！

---

## 三、下一轮精准提准方案（按 ROI 优先级排序）

> **写法与纪律红线**：代码干净直接，**不要堆砌防御性样板**；**严禁在非开发集 `T2-149`（77 湖）上做逐题调参**——一切诊断与开发迭代只看开发集 **`T2-162 dev`**（17 个开发湖，清单在 `wg_experiments/manifests/ob_dev18.json`），定型后再上 `T2-311` 全量一次验收！严禁修改 `none` 臂提示词/工具/预算；预览改进需保持对 `pred` 与 `gold` 对称。

### 方向 1（最高 ROI，立竿见影）：解决“低覆盖/低置信湖的静态预览负迁移”（主攻 `KramaBench` `43.5% → 52%+`！）
- **涉及代码**：`wg_experiments/runners/eval_27b_ob_t2.py`（`_ontology_preview` 与 `_solve_batch`）
- **通用机制（100% 与具体数据集无关）**：
  1. **覆盖率与置信度自感知提示（Coverage-Aware Abstention / Qualification）**：
     - 渲染 `_ontology_preview` 时，顺手核对本体里 `datasets` 覆盖到的物理文件集合 vs `./lake/` 实际文件列表：
       - 若本体只覆盖了 `./lake/` 中的**部分文件**（例如覆盖率 < 80% 或存在未入图的大文件/文档），在预览顶部显式列出 **`Uncovered lake files in ./lake/: [...] — inspect directly via Python`**，明确告诉模型本体只是局部视图，不要被它锁死视野！
     - 区分本体里的**确定性物理事实**（物理文件路径、真实列名、`[iloc N]`、解析参数、已验证主键/等值连接）与**低置信度推断项**（弱推断指标、未验证关系）：在噪声湖里优先保留 100% 确定的物理定位与解析提示，降权或折叠弱置信推断，杜绝“错引导”！
  2. **先在 `T2-162 dev` 上查清 `KramaBench` 开发湖里 `Pred < None` 的具体题型**（看 `ob_t2_opt/iter1` 下开发湖的 trace）：确认是解析路径/表头错、还是错误推断连接/指标带偏了脚本、还是 `3,800` 字符预算砍掉了关键文件！

### 方向 2（高 ROI）：从 T1 源头拉高 `KramaBench`（`0.165`）与 `BI-Bench` 业务语义供给
- **核心思路**：OB T2 的上限归根结底受制于 T1 本体里有没有真正有用的知识！
- **通用建图突破口**（同时拉高 `OB-109` 与 `OB T2`！）：
  1. **`KramaBench` 多模态/半结构化湖入图覆盖**：检查 `witnessgraph/ingest/` 与 `induction/documents.py` 在面对混合 CSV + JSON + Markdown/TXT 文档湖时，为什么 T1 仅 `0.165`（是否大量数据文件未被正确解析入表、或文档中的业务指标/字段定义没被抽取绑定到表字段 `S.attr_semantics = 0.036`）？
  2. **高价值业务语义（码表解码 `value_labels` / 缺失标记 `na_values` / 单位 `unit` / 条件过滤口径）**：目前 `OB-109` 上 `S.attr_semantics` 仅 `0.0359`、`M.conditional_mapping` 仅 `0.0978`，补齐这部分通用抽取能力，对 `BI-Bench`（追平 `Gold 75.5%`）和 `KramaBench`（逼近 `Gold 64.3%`）是双赢！

### 方向 3（中 ROI）：探索“首屏极简物理索引 + 容错按需 MCP”混合消费模式
- 既然 `Preview` 统治 `FDABench (75.4%)`、而 `MCP` 反杀 `KramaBench (49.5% vs 43.5%)`，二者天然互补！
- 改进 `--mcp` 模式：
  1. 首轮不再让模型两眼一抹黑，而是附带一个超短（~800–1,200 字符）的**纯确定性物理目录**（仅文件路径 + 匹配列名 + 本体可用条目 ID 列表）；
  2. 升级 `wg_resolve_semantics` 支持自然语言/子串模糊检索并直接返回最相关条目（把 `93/242` 次空返回降到接近 0）；
  3. 这样在简单清晰湖上 0 次额外 MCP 调用就能直接写代码（保住 `FDABench 75%`），在复杂多文件湖上又能按需精准调 MCP 查局部口径且不被噪音刷屏（保住/放大 `KramaBench` 优势）！

---

## 四、环境、复现命令与验收门禁

```bash
# 远端主仓库：/data/workspace/yanmy/wg_v15_algo (ssh aizoo@10.102.37.115)
PY=/data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/python
export WG_NEURAL=0 WG_DECISION=0 WG_TRANSIENT_RETRY=1
export WG_M2=1 WG_M2_PROFILE=/data/workspace/yanmy/wg_v15_algo/m2_profile_v3.json
export WG_M2_POLICY=m2 WG_M2_BUDGET_RATIO=0.5 WG_M2_SEED=42 WG_M2_MIXED=0

# 1. 全量单测（提交前必须 100% 绿灯）
"$PY" -m pytest -q

# 2. OB T2 全量严格三臂配对评测（复用已冻结的 v1.6-rc2 T1 导出；若改动了 T1 建图则先重跑 ob99！）
"$PY" -B -u -m wg_experiments.runners.eval_27b_ob_t2 \
  --ontologies none pred:wg_27b_auto-qwen27b gold \
  --t1-dir wg_experiments/results/v16_rc2_acceptance/ob99/wg_27b_auto \
  --runs-dir wg_experiments/results/v16_opt_t2/_runs_iter2 \
  --workers 6 --base-url http://127.0.0.1:18188/v1 \
  --out-dir wg_experiments/results/v16_opt_t2/iter2

# 3. OB T2 混合/升级 MCP 模式评测（加 --mcp 参数，仅作用于 pred 臂，none/gold 不变）
"$PY" -B -u -m wg_experiments.runners.eval_27b_ob_t2 \
  --ontologies none pred:wg_27b_auto-qwen27b gold --mcp \
  --t1-dir wg_experiments/results/v16_rc2_acceptance/ob99/wg_27b_auto \
  --runs-dir wg_experiments/results/v16_opt_t2/_runs_mcp_v2 \
  --workers 6 --base-url http://127.0.0.1:18188/v1 \
  --out-dir wg_experiments/results/v16_opt_t2/mcp_v2
```

- **验收门槛**：
  1. `pytest -q` 100% 通过，311 题 `none` 臂提示词摘要与 `v1.6-rc2` 字节一致；
  2. `T2-311` 预测分 **> 0.650** 且相对同轮 `none` 净增 **≥ +4.5pp**（重点看 `KramaBench` 扭负为正、`FDABench` 不跌、`BI-Bench` 上行）；
  3. 严格非开发 **`T2-149`** 同步上行（**≥ 0.705+** 且相对 `none ≥ +4.5pp`），且单题总词元不反弹膨胀；
  4. 若改动了 `witnessgraph/` T1 建图核心，必须同步通过 `OB-dev18`、`Burr-dev20` 及 `OB-99 / OB-109` 验收确认 T1 无回退。
- **只读参照档案（严禁修改）**：
  - 冻结 T1 导出：`wg_experiments/results/v16_rc2_acceptance/ob99/wg_27b_auto/`
  - 当前最优 T2 预览基线：`wg_experiments/results/v16_post_rc2/ob_t2_opt/iter1/`（`DECISION.md`、`metrics.json`、`summary.json`）
  - T2 MCP 评测与复放审计：`wg_experiments/results/v16_mcp_eval/ob_t2_311/` 与 `contrasts_ob_t2_311.json`
  - 本地总报告：[witnessgraph_v16_post_rc2_and_mcp_report_20261230.md](witnessgraph_v16_post_rc2_and_mcp_report_20261230.md)
- **环境提醒**：端口 `18188` 目前仅 `61006` 存活（跑前先健康检查）；严禁触碰共享端口 `18045` 和 `8003` 及冻结仓库/历史结果目录。
