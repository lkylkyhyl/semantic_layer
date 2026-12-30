# DABstep Batch 2（100 题多样性增补集）新窗口执行交接文档（2026-12-03）

> **用途**：本交接文档用于在新对话窗口中直接接手运行 **DABstep 第二批 100 题多样性评测（Batch 2）**。  
> **当前状态**：并发沙盒 Bug 已修复并通过 `aizoo` Codex 正式 **`VERDICT: PASS`**，第二批 100 题已按最大多样性完成抽样与零重叠校验，**尚未启动任何评测任务**。新窗口读完本文档后即可直接做环境检查并开跑。

---

## 1. 前置已完成事项（新窗口无需重做）

### 1.1 并发 DuckDB 锁冲突 Bug 修复与安全加固（`r4` / `sandbox.py` r7）
- **原问题（v2 `r3` 遗留缺陷）**：6 线程并发调用 `run_sql()` 时，每次都在连接建立后执行 `SET lock_configuration = true`，因 DuckDB 1.5.4 在进程内共享同一个只读 `DatabaseInstance`，触发 `InvalidInputException: Cannot change configuration option "lock_configuration"`（此前导致 `evo_sql` 51 次、`direct_py` 29 次、`evo_py` 26 次、`rigor_py` 10 次、`autoschemakg_py` 9 次调用失败）。
- **核心修复**：
  1. [dabstep_eval/sandbox.py](file:///d:/semantic_layer/dabstep_eval/sandbox.py)：`run_sql()` 改为通过 `duckdb.connect(..., read_only=True, config={"threads": 2, "enable_external_access": False, "lock_configuration": True})` 在建连时原子注入只读安全配置（置于 `try:` 内，`finally:` 安全关闭），彻底消除跨线程配置锁竞争。
  2. [dabstep_eval/sandbox.py](file:///d:/semantic_layer/dabstep_eval/sandbox.py)：同步加固 `run_python()` 隔离沙盒——全部策略状态、内建函数与路径规范化均封装在闭包内并改用纯 C 原语（`os.fspath`、`nt._getfullpathname`、`nt._getfinalpathname` / POSIX `getcwd`+`lstat`+`readlink`），`0 LOAD_GLOBAL`、运行期闭包 `0` 外部 stdlib Python 函数依赖，补充拦截 `os.link`/`os.symlink`/`os.exec*`/`os.fork*`/`os.startfile`/`os.chdir` 与 DuckDB 嵌套多线程首次初始化竞态。
  3. [dabstep_eval/agents.py](file:///d:/semantic_layer/dabstep_eval/agents.py#L103)：`HARNESS_VERSION` 已升级为 **`v2_clean_delivery_20261203_r4`**，天然与旧 `v2_clean_delivery_20261202_r3` 隔离，防混跑。
  4. [tests/test_dabstep_eval_p0.py](file:///d:/semantic_layer/tests/test_dabstep_eval_p0.py#L469-L727)：新增覆盖并发锁竞争、隔离防绕过与 Windows 临时目录回收的完整回归测试。
- **本地实测 + Codex 独立审查签字**：
  - 单元测试：`python -W default -u -m unittest tests/test_dabstep_eval_p0.py -v` -> **19/19 OK（0 警告）**；
  - 并发压测：12 线程 × 600 次 `run_sql()` -> **0 错配、0 锁冲突（0.41s）**；
  - 字节码与闭包审计：16 个策略代码对象 **`0 LOAD_GLOBAL`**，运行期闭包 **`0` 外部 Python stdlib 依赖**；
  - **Codex 审查结果**：远端 `aizoo` Codex（`gpt-6-astra`, `high`, session `01a23bdc-83dc-7492-af92-e9f75df05f5c`）于第 4 轮给出明确 **`VERDICT: PASS`**（确认无剩余 P0/P1 阻断项，放行 Batch 2 抽样）。

---

## 2. 第二批 100 题数据集规格与多样性审计

### 2.1 DABstep 401 题总池精确划分（严格零重叠）
| 切分文件 | 题数 | 用途与定位 | SHA-256（前 16 位） | 状态 |
| :--- | :---: | :--- | :---: | :--- |
| [stratified_100.jsonl](file:///d:/semantic_layer/data/dabstep/tasks/stratified_100.jsonl) | 100 | Batch 1（发现集，已跑完 v2 `r3` 6 组基线） | — | 已归档 |
| **[stratified_100_batch2_diverse.jsonl](file:///d:/semantic_layer/data/dabstep/tasks/stratified_100_batch2_diverse.jsonl)** | **100** | **Batch 2（本次待跑，最大多样性增补集，16 Easy / 84 Hard）** | **`f5d61f2ea00f9443`** | **待执行** |
| [heldout_195_frozen.jsonl](file:///d:/semantic_layer/data/dabstep/tasks/heldout_195_frozen.jsonl) | 195 | **最终盲测封存集（严禁在当前阶段触碰/调参）** | `e72758ee312bb537` | **永久冻结** |
| [dev_noans.jsonl](file:///d:/semantic_layer/data/dabstep/tasks/dev_noans.jsonl) ∩ `golded_401` | 6 | 官方 dev 题（共 10 题，其中 6 题位于 401 池） | — | 排除 |
| **合计（`golded_401.jsonl`）** | **401** | `100 + 100 + 195 + 6 = 401`，两两交集严格为 `0` | — | 校验通过 |

完整抽样审计清单见：[stratified_100_batch2_diverse.manifest.json](file:///d:/semantic_layer/data/dabstep/tasks/stratified_100_batch2_diverse.manifest.json)（固定随机种子 `SEED = 20261203`，`run_eval` 规范化 `tasks_sha256` = `06d71100b83d45028033be6f4cb297cc9eff9236937749beb6fca89453bb5092`）。

### 2.2 Batch 2 多样性覆盖核验
- **任务族与子模板覆盖**（注：`easy::not_applicable` 全库仅 2 题且均在 Batch 1，剩余 295 池包含 8 个任务族）：

| 任务族 | 剩余 295 池 | Batch 2 抽中 | 留存封存 195 | 子模板覆盖 |
| :--- | :---: | :---: | :---: | :---: |
| `easy::fraud_analytics` | 12 | **4** | 8 | 4/12（4 题全不同模板） |
| `easy::general_analytics` | 36 | **12** | 24 | 12/36（12 题全不同模板） |
| `hard::average_fee` | 43 | **15** | 28 | **3/3（100%）** |
| `hard::counterfactual_aci` | 19 | **6** | 13 | **2/2（100%）** |
| `hard::fee_delta` | 36 | **12** | 24 | **3/3（100%）** |
| `hard::fee_ids` | 47 | **16** | 31 | **4/4（100%）** |
| `hard::general_analytics` | 68 | **23** | 45 | **12/12（100%）** |
| `hard::total_fees` | 34 | **12** | 22 | **3/3（100%）** |
| **合计** | **295** | **100** | **195** | **43/75（全部 6 个 Hard 族 27/27 子模板 100% 覆盖）** |

- **实体、时间与答案形态覆盖**：
  - **商户覆盖 5/5（高度均衡）**：`Belles_cookbook_store` (10)、`Crossfit_Hanna` (11)、`Golfclub_Baron_Friso` (10)、`Martinis_Fine_Steakhouse` (9)、`Rafa_AI` (10)；
  - **卡组织覆盖 4/4（严格均分）**：`GlobalCard` (6)、`NexPay` (6)、`SwiftCharge` (6)、`TransactPlus` (6)；
  - **月份覆盖 12/12**：全年 12 个自然月全部覆盖；
  - **答案形态覆盖 5/5**：`numeric_scalar` (45)、`list` (27)、`categorical` (14)、`kv_pair` (10)、`grouped_kv_list` (4)。

---

## 3. 必须遵守的纪律与红线

1. **严禁触碰封存集**：不要查看 `heldout_195_frozen.jsonl` 的金标或用其做任何规则/提示词调优。
2. **严禁覆盖历史日志**：`runs/v2_clean_delivery_20261202_r3/` 与早期 v1 `runs/dabstep_*_stratified_100.jsonl` 保持只读归档；本次全部写入新目录 `d:\semantic_layer\runs\v2_clean_delivery_20261203_r4_batch2`。
3. **严禁改动 `external/`**：保持 `external/` 下所有上游仓库（`EvoOntology`、`RIGOR`、`AutoSchemaKG`、`agentic-data-contracts` 等）干净，避免 `upstream_git` 指纹漂移。
4. **复用既有冻结语义层产物（无需重新建层）**：
   - `EvoOntology`: `d:\semantic_layer\runs\dabstep_evo_store`
   - `RIGOR`: `d:\semantic_layer\runs\dabstep_rigor_store\dabstep_rigor.owl`
   - `AutoSchemaKG`: `d:\semantic_layer\runs\dabstep_autoschemakg_store\kg_graphml\dabstep_docs_graph.graphml`
   - `DS-STAR` 分析缓存：`d:\semantic_layer\runs\ds_star_analytics`
5. **Codex 额度汇报习惯**：若新窗口有调用远端 `aizoo` Codex，保持其默认配置（`gpt-6-astra`, `high`）并在回复末尾附带实时额度。

---

## 4. 开跑前 3 步检查（Windows PowerShell）

工作目录固定为：`d:\semantic_layer`

### Step 1：确认本地网络代理与常驻 SSH 隧道
- ⚠️ 若本地开启了 `Mihomo` 代理，务必处于 **Rule（规则）模式**（切勿 Global + TUN，否则连接校内 `10.102.37.115:22` 会报 `kex_exchange_identification: Connection closed`）。
- 建议先在一个独立终端（或后台守护进程）建立**单条常驻 SSH 隧道**（`dabstep_eval/llm.py` 的 `SSHTunnel` 会自动检测并复用已监听的 `127.0.0.1:18180`，避免每跑完一组就重建连接）：
```powershell
ssh -N -o BatchMode=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 18180:127.0.0.1:18080 aizoo@10.102.37.115
```

### Step 2：确认远端 LLM 路由（`qwen3.8-27b-fp8`）在线
```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:18180/status" | ConvertTo-Json -Depth 4
```
（如 `/status` 路由未暴露，可改查 `Invoke-RestMethod -Uri "http://127.0.0.1:18180/v1/models" | ConvertTo-Json -Depth 4`，确认返回 `qwen3.8-27b-fp8`。）

### Step 3：1 题冒烟测试（确认 `r4` 沙盒 + 隧道 + 落盘全链路 0 报错）
```powershell
cd d:\semantic_layer
python -u -m dabstep_eval.run_eval `
  --arm evo_py `
  --tasks d:\semantic_layer\data\dabstep\tasks\stratified_100_batch2_diverse.jsonl `
  --run-dir d:\semantic_layer\runs\_smoke_r4_batch2 `
  --model qwen3.8-27b-fp8 `
  --model-revision external27b-61005-v2_unverified_remote_endpoint `
  --adapter-mode catalog_only `
  --max-turns 10 `
  --workers 1 `
  --limit 1 `
  --local-port 18180
```
看到正常输出 `1/1 done` 且无 `SQL_ERROR` / `worker_error` 后，删除临时目录 `runs\_smoke_r4_batch2` 即可正式开跑。

---

## 5. 正式评测执行命令（与 Batch 1 同模型、同超参）

所有臂均输出到统一干净目录：`d:\semantic_layer\runs\v2_clean_delivery_20261203_r4_batch2`（内置断点续跑与 `config_fingerprint` 防串档保护，如中途网络抖动重跑同一命令会自动续接未完成题目）。

### 方案 A（推荐优先跑）：核心 4 组 Python 对比（`400` 次评测，约 35–45 分钟）
> 顺序逐组执行最稳，避免多个客户端并发争抢远端 27B 队列。

```powershell
cd d:\semantic_layer
$TASKS = "d:\semantic_layer\data\dabstep\tasks\stratified_100_batch2_diverse.jsonl"
$RUNDIR = "d:\semantic_layer\runs\v2_clean_delivery_20261203_r4_batch2"
$REV = "external27b-61005-v2_unverified_remote_endpoint"

foreach ($ARM in @("direct_py", "rigor_py", "autoschemakg_py", "evo_py")) {
    Write-Host "`n==================== RUNNING $ARM (Batch 2, n=100) ===================="
    python -u -m dabstep_eval.run_eval `
        --arm $ARM `
        --tasks $TASKS `
        --run-dir $RUNDIR `
        --model qwen3.8-27b-fp8 `
        --model-revision $REV `
        --adapter-mode catalog_only `
        --max-turns 10 `
        --workers 6 `
        --local-port 18180
    if ($LASTEXITCODE -ne 0) { throw "Arm $ARM failed with exit code $LASTEXITCODE" }
}
```

### 方案 B（按需补齐 6 组完整对比）：追加 `evo_sql` 与 `ds_star`（额外 `200` 次评测）
```powershell
cd d:\semantic_layer
$TASKS = "d:\semantic_layer\data\dabstep\tasks\stratified_100_batch2_diverse.jsonl"
$RUNDIR = "d:\semantic_layer\runs\v2_clean_delivery_20261203_r4_batch2"
$REV = "external27b-61005-v2_unverified_remote_endpoint"

foreach ($ARM in @("evo_sql", "ds_star")) {
    Write-Host "`n==================== RUNNING $ARM (Batch 2, n=100) ===================="
    python -u -m dabstep_eval.run_eval `
        --arm $ARM `
        --tasks $TASKS `
        --run-dir $RUNDIR `
        --model qwen3.8-27b-fp8 `
        --model-revision $REV `
        --adapter-mode catalog_only `
        --max-turns 10 `
        --workers 6 `
        --local-port 18180
    if ($LASTEXITCODE -ne 0) { throw "Arm $ARM failed with exit code $LASTEXITCODE" }
}
```

---

## 6. 跑完后的严格验收与统计口径提醒

### 6.1 一键严格汇总校验
```powershell
cd d:\semantic_layer
python -u -m dabstep_eval.analyze_results `
  --runs-dir d:\semantic_layer\runs\v2_clean_delivery_20261203_r4_batch2 `
  --tasks d:\semantic_layer\data\dabstep\tasks\stratified_100_batch2_diverse.jsonl
```
验收通过标准：
1. 严格模式退出码为 `0`（自动核验每组 `.meta.json`、`tasks_sha256`、逐行 `config_fingerprint`、`harness_version = v2_clean_delivery_20261203_r4`、`mixed_legacy_resume = False`）；
2. 每组均无缺失题（`missing = 0`）；
3. 每组 `statuses` 中 `llm_error` 与 `worker_error` 均为 `0`。

### 6.2 跑完必查的 3 个数据质量细节
1. **零锁冲突复验**：扫描 `runs\v2_clean_delivery_20261203_r4_batch2\*.jsonl` 中所有工具输出，确认 `lock_configuration` 异常出现次数严格为 **`0`**。
2. **特别核查 `task_id = 2521`**：该题遵循 DABstep 官方提示词 *“If the answer is an empty list, reply with an empty string”*，金标为合法空字符串 `""`。验收时请确认各组在 `2521` 上均为 `status == "ok"`（不能出现 `llm_error`/`worker_error` 导致空输出被误判为答对）。
3. **关于合并 200 题与敏感度汇报**：
   - **不要把 Batch 1 (`r3`) 与 Batch 2 (`r4`) 直接硬拼成 200 题**：因为 Batch 1 (`r3`) 存在 DuckDB 并发锁冲突，而 Batch 2 (`r4`) 已彻底修复；请先**独立汇报 Batch 2 (`r4`, n=100)** 的完整分层结果与配对检验（McNemar + Bonett-Price 95% CI + Holm-Bonferroni）。
   - 同时披露 **全量 100 题** 与 **剔除 `hard::counterfactual_aci`（6 题，上游已知金标为单字母而提示词要求 `{card_scheme}:{fee}` 的基准瑕疵）后的 94 题** 敏感度对比。
   - 若后续需要**严格同版本 200 题（`n=200`）汇总**，可用同样的 `r4` 命令把 `stratified_100.jsonl` 重跑进独立目录 `runs\v2_clean_delivery_20261203_r4_batch1`，再将 `r4_batch1 + r4_batch2` 合并分析。

---

## 7. 给新窗口的直接开场白（复制粘贴即可启动）

```text
请先阅读交接文档 d:\semantic_layer\HANDOFF_DABSTEP_BATCH2_20261203.md。
按文档第 4–6 节执行：
1. 检查本地到 aizoo:18080 的 SSH 隧道（18180 端口）与 qwen3.8-27b-fp8 路由健康；
2. 先跑 1 题 evo_py 冒烟测试确认 r4 沙盒和链路正常；
3. 正式运行方案 A（direct_py、rigor_py、autoschemakg_py、evo_py 共 4 组，如需要我再决定是否补跑方案 B 的 evo_sql 和 ds_star）在 stratified_100_batch2_diverse.jsonl（100 题）上的评测，结果写入 runs\v2_clean_delivery_20261203_r4_batch2；
4. 全部完成后跑严格模式 analyze_results、核查 0 锁冲突与 task_id=2521 状态，并用通俗简洁的中文汇报分层对比结果与配对统计显著性。
注意：绝对不要触碰 heldout_195_frozen.jsonl 和外部 external/ 仓库。
```
