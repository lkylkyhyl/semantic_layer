# WitnessGraph 算法主线交接文档（`v1.6-rc1` → `v1.6-rc2` 收口优化）

- **交接日期**：2026-12-29
- **当前冻结候选版本**：`v1.6-rc1`（远端仓库 `/data/workspace/yanmy/wg_v15_algo`，分支 `feat/v16-wave3`，提交 `9b3f75b10961e0878933c3d570c30abd9ccd2060`，本地标签 `v1.6-rc1`）
- **上一代基线版本**：`v1.5+`（`feat/v15-clean-merge` @ `054ab8f`）；归档对照 `v1.5`（`bc51abb`）、`v1.4`（`f255344`）、`B0`（`skip_det` @ `d7372c8`）
- **核心目标**：坚持 **`L0 + Qwen3.8-27B Auto` 建图质量优先**（速度与成本作保底约束，零基准过拟合，严格控制变量），针对 `v1.6-rc1` 全量四基准验收暴露出的 **3 个精准短板**完成 **`v1.6-rc2` 手术收口**，实现 OB-109 / Burr-58 / DABstep-200 / OB T2-311 全线无短板超越 `v1.5` 与 `v1.4`。

---

## 一、核心背景与已验证战果

### 1.1 `v1.6-rc1`（`054ab8f..9b3f75b`）10 笔干净提交总览

所有 `v1.6` 功能均挂在动态消融开关 `witnessgraph/v16_flags.py`（环境变量 `WG_V16_MODULES`，支持 `all` / `none` / `ma,mb,mc,me` 任意组合；`none` 精确复现 `054ab8f` 摘要）。`054ab8f..9b3f75b` 在 `witnessgraph/` 内共改 34 个文件（`+3,337 / -123` 行），已做反过拟合 grep 审计确认**零基准/库名/单元字面量**，全套单测 **1,947/1,947 通过**，`none` 兼容测试 **1,526/1,526 通过**。

| 波次 | 提交 SHA | 核心通用算法内容 | 主要涉及模块 |
|---|---|---|---|
| **Wave 1A (`P0 + M-A`)** | `a03b2ae` | 命题级骨干检验（`proposition_backbone`）、三层发布分级（`CERTIFIED`/`SNAPSHOT_OBSERVED`/`UNRESOLVED`）、物理出现键与业务主体键分离（`occurrence_only` + 宽透视矩阵门禁）、分片家族跨成员主体归并（保留成员命名空间）、候选键目标解析 $R.F\to T.U\to T.K$ + 多重集等价校验、DDL 关联参与者投影 + 抽样 DDL 库非主键冗余连接门禁。 | `v16_flags.py`, `solver/backbone.py`, `candidates/{identity,bundles,contracts,joins,keys,topology}.py`, `verify/decomposition.py`, `compiler/{identities,publication,semantic,ob,ob_checks,burr}.py`, `runtime/catalog.py` |
| **工程修复** | `6a8d723` | 保留缓冲文档生成任务的 deadline，消除长文档超时传输错。 | `induction/client.py` |
| **Wave 1B (`M-B`)** | `ed93e4a`, `8f24d7c`, `6890261` | 类型化一元值域谓词代数（可交集、多界限数值/日历序数/格式/时间规则 + 正负分离样例检验）、验证式码表解码器、有据缺失值标记与量纲定律。 | `candidates/{domains,attributes,measures,contracts}.py`, `verify/domains.py`, `induction/{attributes,documents,enrichment,sections}.py`, `compiler/{semantic,ob,ob_checks}.py`, `runtime/typecheck.py` |
| **Wave 2 (`M-C`)** | `9a6a527`, `821ce40`, `d231e01` | 基于形式概念分析（FCA）的多面实体角色类型格（取代互斥 `if/elif`）、通用守卫 AST（`IN`/`IS [NOT] NULL`/不等式/合取）与条件子类过滤总体编译（消除 44 个条件子类的无条件核心映射污染）、共享身份特化竞争。 | `candidates/{types,hierarchy,topology,contracts}.py`, `verify/populations.py`, `runtime/{gates,typecheck}.py`, `compiler/{semantic,burr,ob,ob_checks}.py` |
| **Wave 3 (`M-E`)** | `397e9e5`, `9b3f75b` | 经验证的单源计数（`COUNT`/`COUNT(DISTINCT)`）与可加指标编译；修复抽样守卫分区不完整时保留源属性（避免 Burr 回退）。*(注：`M-D` 未启用。)* | `candidates/{metrics,topology}.py`, `verify/metrics.py`, `compiler/{semantic,ob,ob_checks}.py` |

### 1.2 27B 开发集逐波消融成绩（`OB-dev18` + `Burr-dev20`）

| 阶段 | `OB-dev18` Objective | `Burr-dev20` 映射 F1 | `Burr-dev20` 命名 F1 | OB 调用 / 词元 | Burr 调用 / 词元 |
|---|---:|---:|---:|---:|---:|
| `v1.5+`（`054ab8f`） | `0.299` | `0.7352` | `0.4867` | `347` / `215K` | `229` / `210K` |
| `M-A` | `0.326`（`+0.027`） | `0.7457` | `0.4953` | `331` / `214K` | `139` / `111K` |
| `M-A + M-B` | `0.327`（`+0.028`） | `0.7457` | `0.4953` | `329` / `212K` | `137` / `113K` |
| `M-A + M-B + M-C` | `0.331`（`+0.032`） | `0.7508` | `0.5358` | `316` / `203K` | `121` / `99K` |
| **`v1.6-rc1`（`+ M-E`）** | **`0.336`**（**`+0.037`**） | **`0.7508`**（**`+0.0156`**） | **`0.5358`**（**`+0.0491`**） | **`317` / `209K`** | **`125` / `102K`** |

### 1.3 全量四基准 27B 验收总表（含严格非开发集）

完整官方报告已归档本地：[witnessgraph_v16_rc1_report_20261229.md](file:///d:/semantic_layer/reports/witnessgraph_v16_rc1_report_20261229.md)（远端原件：`/data/workspace/yanmy/wg_v15_algo/wg_experiments/results/v16_full_acceptance/FINAL_V16_27B_REPORT.md`）。

| 基准划分 | `v1.4` | `v1.5` | `B0`（`skip_det`） | **`v1.6-rc1`（`9b3f75b`）** | 相对 `v1.5` 关键变化 |
|---|---:|---:|---:|---:|---|
| **`OB-109`（全量 109 湖）** | `0.3711` | `0.3719` | `0.3701` | **`0.3934`**（历史新高） | **`+0.0215`**｜调用 `-13.4%`（`1468→1271`）｜词元 `-15.9%` |
| **├ 严格非开发 `OB-91`** | `0.4621` | `0.4604` | `0.4605` | **`0.4744`**（全线领先） | **`+0.0140`**（`RelBench-10` `+0.0341`，`OB-81` `+0.0040`）｜调用 `-11.2%` |
| **`Burr-58`（映射 / 命名）** | `0.7622` / `0.5731` | `0.7668` / `0.5870` | `0.7684` / `0.5846` | `0.7635` / **`0.6021`** | 映射 `-0.0033`、命名 **`+0.0152`**（真实 4 库 `+0.0272`）｜调用 **`-40.3%`**｜词元 **`-46.2%`** |
| **├ 严格非开发 `Burr-38`** | `0.7793` | `0.7834` | `0.7898` | `0.7701` | 映射 **`-0.0132`**（35 平、1 胜 `+0.0667`，仅 **2 个微基准** 掉 `-0.400` / `-0.169`） |
| **`DABstep-200`** | `42.5%` (85) | `43.0%` (86) | — | `40.5%` (81) | `-5` 难题（`p=0.576` 不显著），累计耗时 `+46.8%` |
| **`OB T2-311`（预测 / 同轮增益）** | `0.6312` (+9.18pp) | `0.6089` (+6.27pp) | — | `0.6206` (+1.35pp) | 绝对分 `+1.17pp`；因 `054ab8f` 修好控制器后无本体 `none` 也涨 `+6.10pp`，同轮净增益收窄 |
| **├ 严格非开发 `T2-149`** | `0.6376` (+8.05pp) | `0.6309` (+7.38pp) | — | **`0.6846`** (+2.01pp) | 绝对分 **`+5.37pp`**（超 v1.4 `+4.70pp`）；但答题输入词元暴涨 **`+50.6%`（`+1.98M`）** |

### 1.4 `OB-109` 与 `OB-91` 11 项分指标拆解（`v1.5 → v1.6-rc1`）

| 指标 | `OB-109` (`v1.5 → RC1`) | `OB-91` (`v1.5 → RC1`) | 诊断结论 |
|---|---:|---:|---|
| **`S.parse`** | `0.4734 → 0.4740` (`+0.0006`) | `0.7937 → 0.7951` (`+0.0013`) | 稳健无回退 |
| **`S.grain_lenient`** | `0.7419 → 0.7446` (`+0.0027`) | `0.8664 → 0.8643` (`-0.0021`) | 稳健 |
| **`S.join_semantic_f1`** | `0.5493 → 0.5763` (**`+0.0271`**) | `0.6833 → 0.7255` (**`+0.0422`**) | **强泛化大涨** |
| **`S.attr_semantics`** | `0.0359 → 0.0359` (`+0.0000`) | `0.0187 → 0.0187` (`+0.0000`) | 码表/缺失尚未起量 |
| **`S.metrics` (`M-E`)** | `0.1728 → 0.2723` (**`+0.0995`**) | `0.2849 → 0.3078` (**`+0.0229`**) | **强泛化大涨** |
| **`M.column_binding` (`M-A`)** | `0.5778 → 0.6457` (**`+0.0679`**) | `0.6988 → 0.7129` (**`+0.0141`**) | **强泛化大涨** |
| **`M.concept_match` (`M-A`)** | `0.5525 → 0.5831` (**`+0.0306`**) | `0.6399 → 0.6533` (**`+0.0134`**) | **强泛化大涨** |
| **`M.conditional_mapping`** | `0.0978 → 0.0978` (`+0.0000`) | `0.0940 → 0.0940` (`+0.0000`) | 无回退 |
| **`O.relations` (`M-A`)** | `0.3312 → 0.3805` (**`+0.0493`**) | `0.4514 → 0.5006` (**`+0.0492`**) | **非开发集破 0.50！** |
| **`O.hierarchy` (`M-A+M-C`)** | `0.0652 → 0.0742` (**`+0.0090`**) | `0.0901 → 0.0979` (**`+0.0078`**) | **强泛化正增益** |
| **`O.constraints` (`M-B`)** | **`0.2232 → 0.1986` (`-0.0246`)** | **`0.2342 → 0.2123` (`-0.0219`)** | **全表唯一显著回退（`OB-99 -0.0369`）！** |

---

## 二、`v1.6-rc2` 的三大精准收口靶点（优先顺序）

> **纪律要求**：所有修复必须基于通用算法机制与合成/开发集诊断，**严禁针对特定非开发库/单元做特判或硬编码**。

### 靶点 1（最高优先级）：根治 `M-B` 导致的 `O.constraints` 负增益（`OB-109 -0.0246` / `OB-99 -0.0369`）
- **现象**：`M-A`、`M-C`、`M-E` 在未见湖 `OB-91` 上全面正泛化，唯独 `O.constraints` 大幅下降（`0.2342 → 0.2123`），并拖累 `OB-91` 逐湖胜负比变成 39 胜 10 平 42 负；同时 `M-B` 单独在 `OB-dev18` 也仅 `+0.001`（`0.299 → 0.300`）。
- **重点排查代码**：`ed93e4a`、`8f24d7c`、`6890261` 对 `candidates/attributes.py`、`candidates/domains.py`、`verify/domains.py`、`compiler/semantic.py` 的改动：
  1. 是否因为 `8f24d7c`（"reject accidental codebooks and typed enumerations"）过度拦截了原本命中的合法低基数枚举 `requires`？
  2. 或者新增的 149 条类型化数值谓词在大量非金标列上触发了过度产出，拉低了约束精度分母？
  3. 同步检查为什么 `S.attr_semantics`（码表解码 `value_labels` / 缺失值 `NA`）仍为 `+0.0000`。
- **预期收益**：把 `O.constraints` 从 `-0.0246` 扭正为 `+0.005 ~ +0.020`，`OB-109` 直接冲击 **`0.40+`**、`OB-91` 冲 **`0.485+`**。

### 靶点 2（高优先级）：根治 `Burr-38` 仅有的 2 个微基准回退（`-0.4000` 与 `-0.1690`）
- **现象**：`Burr-38` 中 35/38 持平、1 个 `+0.0667`，仅 2 个微基准掉分（均伴随额外预测的类和关系），导致 `Burr-38` `0.7834 → 0.7701`、`Burr-58` `0.7668 → 0.7635`。
- **线索与排查方向**：
  - 在 `v1.6-rc1` 的 `Burr-dev20` 审查中，我们曾观察到 `unit_035`（`nm_tables__additional_attributes`）因 `participant_paths()` 对带载荷多对多表额外多发了一条参与者桥接关系而从 `1.000 → 0.800`；同时 `burr-components.json` 显示 `burr38` 出现了 `guarded: 3` 和额外类/关系（来自 Wave 2 `M-C` 或 `M-A` 参与者投影）。
  - 检查 `witnessgraph/candidates/identity.py:participant_paths()`、`witnessgraph/compiler/burr.py` 与 `witnessgraph/compiler/semantic.py:burr_views()` 中的通用判定条件：哪些情况下不应同时保留 hub spokes 又加 participant bridge、以及哪些受保护子类/类投影在 Burr 目标上存在过度分裂？
- **预期收益**：消除这 2 类通用过预测后，`Burr-38` 回到 **`≥ 0.783+`**，`Burr-58` 站上 **`0.775+`**，同时完整保住 **40% 调用缩减 + 46% 词元缩减**。

### 靶点 3（高优先级）：下游 `OB T2` 与 `DABstep` 的本体上下文瘦身（不降 T1 质量！）
- **现象**：
  - `T2-149`（非开发集）中 `138/149` 题词元大涨，总答题词元暴增 **`+50.6%`（`+1.98M`，其中 `75.3%` 来自每次调用输入词元膨胀，`+1.50M`）**；
  - `DABstep-200` 累计耗时暴涨 **`+46.8%`**，难题从 `60 → 55`（`86 → 81`，`p = 0.576`）。
- **根因假设**：
  1. `v1.6-rc1` 为通过 OB T1 严格校验导出的物理辅助列（`wg_occurrence`、`wg_member`、`wg_lookup_*`）、大量 `requires` / `extends` / 新增 `M-E` 指标以及 `custom_extensions` JSON 元数据，被原封不动序列化塞进了 T2 问答代理的上下文提示词，撑胖了每一轮的 input tokens 并稀释了 27B 模型的注意力！
  2. `DABstep` 侧检查 `witnessgraph/runtime/catalog.py` 与 `compiler/dab.py` 在 `054ab8f..9b3f75b` 间（尤其是 `v1.6` 新增的指标、域契约、过滤子类）是否让 `browse()` / `resolve()` 返回的上下文更臃肿或干扰排序。
- **工程原则**：**建图导出（OB T1 YAML）与下游问答消费视图（T2 prompt loader / DABstep `catalog.py` 展示层）解耦**！在不损失 OB T1 任何分项的前提下，对喂给 T2/DABstep 27B 问答代理的上下文做无损精简（剥离内部 `wg_occurrence`/`wg_member` 辅助实现细节、去重冗长元数据、按相关性紧致呈现），预期大幅降回 T2/DABstep 词元与耗时，并把 `T2` 同轮净增益与 `DABstep` 准确率拉回高位！

---

## 三、环境、资产与铁律速查

### 3.1 远端主机与代码仓库
- **SSH**：`aizoo@10.102.37.115`（Windows PowerShell 5.1 管道务必用 `@' ... '@ | ssh -o BatchMode=yes -o ConnectTimeout=15 aizoo@10.102.37.115 "tr -d '\r' | bash -s"`，避免循环多次短 SSH 卡死）
- **活跃主仓库**：`/data/workspace/yanmy/wg_v15_algo`
  - 当前分支：`feat/v16-wave3` @ `9b3f75b`（标签 `v1.6-rc1`）——**建议基于 `v1.6-rc1` 拉新分支 `feat/v16-rc2` 开发，保持 `v1.6-rc1` 标签不可变！**
  - 参考基线分支：`feat/v15-clean-merge` @ `054ab8f`、`feat/v15-algo-upgrade` @ `97775b6`
- **绝对禁止修改的冻结仓库与归档**：
  - `/data/workspace/yanmy/witnessgraph_v1`（`f255344`）
  - `/data/workspace/yanmy/wg_m2_verify`
  - `/data/workspace/yanmy/wg_qwen4_eval`（`5a7777a`）
  - 所有历史结果目录：`v15_full_acceptance/`、`v15_p012_dev/`、`v15_clean_merge_dev/`、`v16_full_acceptance/`（`v1.6-rc1` 已做 127 文件 SHA256 封签，严禁覆盖！）
- **Python 虚拟环境**：`/data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/python`
- **远端 Codex CLI**：`/data/workspace/yanmy/apps/npm-global/bin/codex`（或 `/home/aizoo/.local/bin/codex`，`0.179.0`）
  - 代理：`HTTP_PROXY=http://127.0.0.1:17890 HTTPS_PROXY=http://127.0.0.1:17890 NO_PROXY=127.0.0.1,localhost,::1`
  - 推荐模型与强度：**`-m gpt-6.3-astra -c 'model_reasoning_effort="xhigh"'`**（用户明确要求用 `xhigh`，不用浪费额度的 `persistent`）
  - 定时任务：`wg-v16-codex-autonomous.timer` 已在交接前停用（`0 timers listed`），如后续需要托管可复用 `/data/workspace/yanmy/wg_v15_algo/wg_experiments/autonomous_v16/wg_v16_supervisor.py` 模板。

### 3.2 共享服务与严格配对 27B 环境变量
- **免费 27B 集群**：`http://127.0.0.1:18188/v1`（`qwen3.8-27b-fp8`，健康检查 `/health` 绿灯）
- **绝对不要杀的共享端口**：`18045`（`serve-qwen4-2x4090`）与 `8003`（`decision2_lb_8003.py`）
- **27B 严格配对环境变量**（所有 dev 门禁与全量验收必须一致）：
  ```bash
  export WG_NEURAL=0 WG_DECISION=0 WG_TRANSIENT_RETRY=1
  export WG_M2=1 WG_M2_PROFILE=/data/workspace/yanmy/wg_v15_algo/m2_profile_v3.json
  export WG_M2_POLICY=m2 WG_M2_BUDGET_RATIO=0.5 WG_M2_SEED=42 WG_M2_MIXED=0
  ```

### 3.3 已证伪/废弃的路线（切勿重复踩坑）
1. **全面融合 `gemini-decision-2`（`8003`）进因子图**：已被 Phase 0 108 题真机校准探针证伪（`guard -51.9% BSS`、`enum -11.9% BSS`、选项重排漂移 `p95 TV=0.22`、`ABSTAIN` 失效），已正式 `KILL`。
2. **`Qwen4-35B-A3B-FP8` 关思考**：3B 激活 MoE 关思考弱于 27B，用户明确否决；开思考 `ob99=0.331` 也弱于 27B 主线，暂缓。
3. **盲目把现有 `document_contract` 导出到 OB**：dev18 仅 3 条且 0 聚合指标，无直接收益。

### 3.4 本地重要文档索引
- `v1.6-rc1` 全量双语验收报告：[witnessgraph_v16_rc1_report_20261229.md](file:///d:/semantic_layer/reports/witnessgraph_v16_rc1_report_20261229.md)
- `v1.6` 原始取证诊断（2,153 行）：[v16_algorithm_diagnosis_codex_20261228.md](file:///d:/semantic_layer/reports/v16_algorithm_diagnosis_codex_20261228.md)
- `v1.6` 中文评审与分波次蓝图：[witnessgraph_v16_blueprint_20261228.md](file:///d:/semantic_layer/reports/witnessgraph_v16_blueprint_20261228.md)
- `Decision2` 探针证伪报告：[d2_phase0_probe_report_20261228.md](file:///d:/semantic_layer/reports/d2_phase0_probe_report_20261228.md)
- OB 原文精读与 8 项工程修复总结：[witnessgraph_ob_paper_and_engineering_fixes_20261228.md](file:///d:/semantic_layer/reports/witnessgraph_ob_paper_and_engineering_fixes_20261228.md)
