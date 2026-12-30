# WitnessGraph 工作区主线与分支总览（2026-12-30）

> 历史旧稿（`v1.0–v1.3`、旧版 `v1.5` 草稿、早期 pre-WitnessGraph 稿件、已证伪路线）已全部移入 [`_DEPRECATED_ARCHIVE/`](_DEPRECATED_ARCHIVE/README_DEPRECATED.md)，本目录仅保留活跃主线、平行分支与当前优化交接文档。

---

## 一、下一阶段三大专项优化交接文档（直接开工入口）

| 优化目标 | 交接文档 | 当前官方基线（27B Auto） | 核心提准抓手 |
| :--- | :--- | :--- | :--- |
| **BIRD-fanout（102 题）** | [HANDOFF_BIRD_FANOUT_20261230.md](HANDOFF_BIRD_FANOUT_20261230.md) | 静态卡 **63.73% (65/102)** / MCP **64.71% (66/102)** | 消除 96/102 假阳性 M:N 告警对 `intended` 类的误伤、补齐 25.6% 未收录业务连接、用按需验证取代刷屏警告 |
| **BEAVER（92 题，97 表数仓）** | [HANDOFF_BEAVER_20261230.md](HANDOFF_BEAVER_20261230.md) | 静态卡 **15.22% (14/92)**（vs 无图 `+2`）；Iter2 曾达 **16.30% (15/92)** | 突破 14% 物理连接覆盖率天花板、解决 52–63% 任务缺表的宽库导航瓶颈、保留 Iter2 的高覆盖角色重合提示与精简卡片 |
| **OntologyBench T2（311 题 / 非开发 149 题）** | [HANDOFF_OB_T2_20261230.md](HANDOFF_OB_T2_20261230.md) | `d888a11` 静态预览 **0.6305**（`T2-149` **0.6980**，历史新高） | 主攻 `KramaBench`（静态 43.5% vs 无本体 47.5% vs MCP 49.5% vs Gold 64.3%）与 `BI-Bench`（68.1% vs Gold 75.5%）；探索静态首屏索引 + 容错 MCP 融合 |

---

## 二、远端代码主线、标签与分支地图（`aizoo@10.102.37.115`）

活跃主仓库：`/data/workspace/yanmy/wg_v15_algo`

| 分支 / 标签 | Commit | 定位 | 状态 |
| :--- | :--- | :--- | :--- |
| **`v1.6-rc1`**（冻结标签） | `9b3f75b` | v1.6 初版四基准验收基线 | **不可变冻结** |
| **`v1.6-rc2`**（冻结标签） | `70843b5` | v1.6 正式五阶段验收版（`OB-109 0.3946/0.3962`, `Burr-58 0.7733`, `DABstep 48.00%`） | **不可变冻结** |
| **`d888a11`** | `d888a11` | OB T2 物理字段绑定优先紧凑预览（`T2-311 0.6305`, `T2-149 0.6980`） | 已并入 `feat/v16-post-rc2` |
| **`v1.6-post-fanout`**（标签） | `f6265ea` | 清理 `eval_27b_fanout.py` 重复定义 + 词元计量，保留稳定静态 SQL 卡片 | **不可变标签** |
| **`v1.6-mcp`**（标签 / **`feat/v16-post-rc2` HEAD**） | `588f35e` | 标准 stdio MCP Server + 真实客户端 + 4 下游 `--mcp` 可选模式（单测 2,244/2,244） | **当前活跃主线 HEAD** |

> 远端其余旧分支（`feat/v1.3-*`、`feat/v1.4-d3-e2e`、`codex/v15-*`、`feat/v16-wave1..3`）及冻结仓库（`witnessgraph_v1`、`wg_m2_verify`、`wg_qwen4_eval`）均为历史归档，**严禁修改**。新建优化任务请从 **`v1.6-mcp`（`588f35e`）** 或 **`feat/v16-post-rc2`** 拉出新特性分支（如 `feat/opt-bird`、`feat/opt-beaver`、`feat/opt-ob-t2`）。

---

## 三、当前目录保留的活跃核心文档

### 最新正式报告（`v1.6` 主线）
- [witnessgraph_v16_post_rc2_and_mcp_report_20261230.md](witnessgraph_v16_post_rc2_and_mcp_report_20261230.md) — RC2 后续（T2 预览、BEAVER/BIRD 两轮试验）与 MCP 4 基准完整实测报告
- [witnessgraph_v16_rc2_acceptance_report_20261230.md](witnessgraph_v16_rc2_acceptance_report_20261230.md) — `v1.6-rc2` 官方五阶段全量验收报告
- [witnessgraph_v16_rc2_dev_signoff_20261229.md](witnessgraph_v16_rc2_dev_signoff_20261229.md) — `v1.6-rc2` 开发门禁与逐提交审查签字单
- [witnessgraph_v16_rc1_report_20261229.md](witnessgraph_v16_rc1_report_20261229.md) — `v1.6-rc1` 全量对照基线报告

### 核心算法设计、规范与基线参考
- [WitnessGraph_proposal_v1.4_cn.md](WitnessGraph_proposal_v1.4_cn.md) — WitnessGraph 形式化核心提案
- [witnessgraph_v16_blueprint_20261228.md](witnessgraph_v16_blueprint_20261228.md) / [v16_algorithm_diagnosis_codex_20261228.md](v16_algorithm_diagnosis_codex_20261228.md) — `v1.6` 模块蓝图与底层诊断
- [witnessgraph_ob_paper_and_engineering_fixes_20261228.md](witnessgraph_ob_paper_and_engineering_fixes_20261228.md) — OntologyBench 论文规则与工程对齐
- [witnessgraph_m2_verification_20261225.md](witnessgraph_m2_verification_20261225.md) — M2 预算选择器验签说明
- [witnessgraph_ob109_baselines_20261226.md](witnessgraph_ob109_baselines_20261226.md) — OB-109 历史参照基线
- [witnessgraph_orthogonal_benchmarks_20261221.md](witnessgraph_orthogonal_benchmarks_20261221.md) — 正交外部基准选型路线图
- [RESEARCH_EVAL_RULES_LOCKED.md](RESEARCH_EVAL_RULES_LOCKED.md) — 不可动摇的评测纪律铁律

### 活跃平行研究分支
- `witnessgraph_model_first_20261229/` — Model-First 独立探索分支（与 `v1.6` 主线平行保留）
