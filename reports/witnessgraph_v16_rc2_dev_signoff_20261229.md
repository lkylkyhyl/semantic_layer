# WitnessGraph v1.6-rc2 开发收口与验收门禁报告

- **日期**：2026-12-29
- **远端仓库**：`/data/workspace/yanmy/wg_v15_algo`（`aizoo@10.102.37.115`）
- **开发分支**：`feat/v16-rc2`（从冻结基线标签 `v1.6-rc1` / `9b3f75b` 拉出）
- **当前 HEAD**：`70843b5`（共 6 个原子提交，待用户签发后打 `v1.6-rc2` 标签）
- **协作分工**：远端 Codex（`gpt-6.3-astra`，`persistent` 推理强度）负责编码与合成/只读核验；Antigravity 负责架构把关、逐行 `git diff` 审查、防过拟合审计、Git 提交与 27B 真机配对门禁。

---

## 一、提交清单（`v1.6-rc1..70843b5`）

| 批次 | Commit | 核心内容 | 涉及文件 |
|---|---|---|---|
| **Wave 0** | `a6d266f` | 消融缓存隔离：将归一化后的 `WG_V16_MODULES` 写入构建签名与 DAB `solve_key`，同时兼容历史预 Wave-0 冻结契约的 `--contract-path` 固定复用 | `revisions.py`, `phase3.py`, `eval_27b_ob_relbench.py`, `eval_27b_dab.py`, `tests/test_v16_rc2_wave0.py` |
| **Wave 1** | `3a8e6c1` | `M-H` Burr 纯二元零载荷桥表原子折叠投影（含采样实证验证 `observed_incidence` 与延后阻塞校验），不改原生 IR（中间表示）与 OB 导出 | `compiler/semantic.py`, `verify/decomposition.py`, `compiler/publication.py`, `tests/test_v16_rc2_wave1_burr.py` |
| **Wave 1.1** | `7922ba8` | 修复 Wave 1 在 `unit_001` 揪出的 `REIFY` / `COLLAPSE` 拦截回落缺漏，完整保留直连路径、原始边顺序、覆盖与账本一致性 | `compiler/semantic.py`, `tests/test_v16_rc2_wave1_burr.py` |
| **Wave 2** | `1aa9d8f` | `M-B` 域约束无损召回恢复（全部关在 `enabled("mb")` 内）：① 多文件完整折叠家族逐成员验证；② 谓词动词前缀/指示词布尔编码与原生整型/Parquet 布尔契约；③ 带前缀限定日历参照与防篡改绑定；④ 混合文本-数字枚举误拦修复；⑤ 独立码表有限值域与物理非负量纲扩展 | `build.py`, `candidates/{attributes,contracts,domains}.py`, `verify/domains.py`, `compiler/semantic.py`, `induction/attributes.py`, `runtime/typecheck.py`, `tests/test_v16_rc2_wave2_domains.py` |
| **Wave 3A** | `ea88f35` | `M-F` `OB T2` 对称本体视图无损瘦身（默认 5,600 字符分层预算、问题感知跨节联动与最短连接路径、结构化修复 `ROW_NUMBER()` 假物理列泄漏），**零触碰 `none` 基线与 OB T1 导出** | `wg_experiments/runners/eval_27b_ob_t2.py`, `tests/test_v16_rc2_wave3a_t2.py` |
| **Wave 3B** | `70843b5` | `M-G` `DABstep` 独立紧凑状态视图 `readable_compact`：先按 `readable_indexed` 锁定根集合与 `related_constraints`，后置无损压缩冗余 AST 样板节点并输出逐项 5 态状态机（`EXECUTABLE` / `NEEDS_PARAMS` / `NEEDS_CHECK` / `AMBIGUOUS` / `BLOCKED`），**零改动 `raw`（G9 门禁）与 `readable_indexed`** | `runtime/{catalog,readable}.py`, `wg_experiments/runners/phase3.py`, `tests/test_v16_rc2_wave3b_dab.py` |

> **关于 MCP 工具封装的架构结论**：三方（Antigravity、远端 Codex、本机 Codex）一致建议将 MCP 服务端封装留作 `v1.6-rc2` 之后的独立工程探索线，不在严格控制变量的配对验收主线中引入额外传输层变量。

---

## 二、全量回归、防过拟合与基线保护门禁

| 检查项 | 结果 |
|---|---|
| `WG_V16_MODULES=all pytest -q`（全量测试） | **2,214 / 2,214 通过**（0 失败、0 跳过） |
| `WG_V16_MODULES=none pytest -q`（含 `test_exact_baseline_054ab8f`） | **2,214 / 2,214 通过**（与 `054ab8f` 摘要完全一致） |
| 原有负面不变量测试改动行数（`test_v16_wave1b.py`、`test_ob_t2_preview.py`、`test_v16_wave1a.py`） | **0 行**（100% 原始断言通过） |
| 全分支 `witnessgraph/` 防过拟合扫描（基准名/湖名/单元名/表列名硬编码） | **0 命中** |
| `OB T2` `none` 基线分支、系统提示词、工具定义、轮次/沙箱/交付校验 | **字节级零改动** |
| 冻结仓库、冻结标签 `v1.6-rc1`、`v16_full_acceptance/`、`v15_full_acceptance/`、端口 `18045`/`8003` | **零触碰** |

---

## 三、开发门禁实测与只读全量核验数据

### 1. 靶点 1（`M-B`）：`OB-dev18` 配对 27B 自动模式实测（`1aa9d8f`，与 `70843b5` OB T1 逻辑完全一致）
- **运行状态**：18 / 18 有效发布，0 报错，0 降级，**0 违规（`viol=0`），0 非法语法（`inv=0`）**。
- **`O.constraints`（本体约束分）全面反超 `RC1` 与 `v1.5`**：
  - 18 湖无权均值：`v1.5` `0.2627` → `RC1` `0.2697` → **`RC2` `0.2963`**（较 `RC1` **`+0.0267`**，较 `v1.5` **`+0.0337`**）；
  - 官方三组等权均值（`bi-bench` / `fdabench` / `kramabench`）：`v1.5` `0.2565` → `RC1` `0.2575` → **`RC2` `0.2868`**（较 `RC1` **`+0.0293`**，较 `v1.5` **`+0.0303`**）；
  - **`Objective`（综合目标分）**：`RC1` `0.336` → **`RC2` `0.339`**；
  - **新增约束边际精确率**：`+767 TP / +771 pred` = **`99.48%`**（代表湖：`kramabench-environment` `0.423 → 0.608` `+0.185`、`fdabench-superstore` `0.632 → 0.762` `+0.130`、`kramabench-astronomy` `0.000 → 0.055` `715/719`、`kramabench-archeology` `0.078 → 0.115` `+0.037`）。

### 2. 靶点 2（`M-H`）：`Burr-dev20` 配对 27B 自动模式实测（`70843b5`）
- **运行状态**：20 / 20 有效发布，0 报错，0 降级。
- **开发集零回退**：`mapping macro F1 = 0.750825`（较 `RC1` `+0.000000`），`name macro F1 = 0.535805`（较 `RC1` `+0.000000`），`calls = 124`（`RC1` 为 `123`）；Wave 1.1 修复后 `unit_001` 全部 102 条对象属性与 `RC1` 字节级一致，同时纯二元零载荷采样桥表折叠机制已覆盖完整合成正反单测，待全量 `Burr-58` 验收拉升 held-out `unit_042` / `unit_051`。

### 3. 靶点 3A（`M-F`）：`OB T2` 对称本体视图瘦身（`ea88f35` / `70843b5`）
- **94 湖 / 311 盲测题只读全量核验（相对 RC1 10,500 字符旧渲染器）**：
  - 311 题平均预览字符数直降 **`-43.1%`（`pred`：`9,528 → 5,428` 湖均值）** 与 **`-46.0%`（`gold`：`10,201 → 5,587` 湖均值）**；
  - 假物理列 SQL 泄漏（含全部 193 处 `ROW_NUMBER()` 泄漏）从 `275`（`pred`）/ `930`（`gold`）降至 **`0`**，同时 100% 保留全部 `7,974` 个真实 `pred` 物理别名与 `18` 个 `gold` 别名；
  - 带可执行语义（`unit`/`na_values`/`value_labels`/`requires`）字段展示量大幅提升：**`pred` `49 → 186`（`+280%`）**、**`gold` `59 → 375`（`+536%`）**；低信噪比原始列清单缩减 `95%+`。
- **真机 27B `--smoke` 端到端验证**：`none` / `pred` / `gold` 三臂 0 报错跑通，`gold` 输入词元 `58.4K` 甚至低于 `none` 的 `58.9K`。

### 4. 靶点 3B（`M-G`）：`DABstep` 紧凑状态视图 `readable_compact`（`70843b5`）
- **RC1 `DABstep-200` 真实 190 次调用 + 11,579 次查询只读全量回放核验**：
  - 旧视图 `raw` / `readable` / `readable_indexed` 850/850 次哈希 100% 一致；11,579/11,579 次后置压缩与 `readable_indexed` 根集合、`related_constraints` 及 `delivery` 完全一致；
  - **190/190 次真实调用全部变小**：均值 **`9,358 → 5,870` 字节（`-37.3%`）**、`p95` **`12,560 → 7,563` 字节（`-39.8%`）**、`max` **`15,287 → 10,044` 字节（`-34.3%`）**，且 0 根退化为截断公式（100% 完整无损公式与区间边界）；
  - **彻底消除批级标志遮蔽**：RC1 被标为批级不可执行/需重放的 170 次调用中，**161 次（94.7%）**混有可直接执行的规则（共 **301 条**），现已逐项清晰标出 `EXECUTABLE` 与其他 4 态及下一步动作。
- **真机 27B `--smoke`（固定 RC1 冻结 `contract.json`）端到端验证**：0 报错、0 工具错误、0 截断，单次 `resolve_bytes` 实测 `6,068` 字节（较 RC1 均值 `9,503` 字节下降 `36.1%`）。

---

## 四、全量验收前运维提示与待您确认事项

> [!WARNING]
> **远端 `18188` 负载均衡健康状态提示**：当前 `http://127.0.0.1:18188/health` 显示 4 个后端中仅 `61006` 在线（`ok: 432, err: 0`），其余 3 个后端（`61005` / `61007` / `61008`）处于报错离线状态。小规模开发门禁已稳定跑通，但正式拉起全量 4 基准验收（`OB-109` + `Burr-58` + `OB T2-311` + `DABstep-200`）前，建议先确认是否需要恢复另外 3 个 27B 后端，可将全量验收耗时缩短约 4 倍。

**请您确认下一步指示：**
1. 是否准许在 `feat/v16-rc2` 当前 `HEAD`（`70843b5`）正式打上冻结标签 **`v1.6-rc2`**？
2. 打标后是先跑中规模配对验证（如 `DABstep open80` 对比 `readable_indexed` vs `readable_compact`），还是直接拉起全量 4 基准配对验收流水线（`OB-109`、`Burr-58`、`OB T2-311`、`DABstep-200 --view readable_compact`）？
