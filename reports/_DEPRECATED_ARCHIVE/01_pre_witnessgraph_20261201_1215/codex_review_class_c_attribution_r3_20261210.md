## P0

- **R2 新增阻断项 / P1-6 仍开放。** `main()` 内的产物写入均受 `--write` 控制，所列 JSON/JSONL 的内容读取均经过守卫。默认 CLI 在进入 `main()` 前导入项目模块，Python 冷启动可能创建 `__pycache__`。`vision_cache.json` 也在守卫前执行 `is_file()`，遇符号链接会先检查目标。[导入](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:33) · [缓存读取](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:839) · [写盘分支](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:1818)
- **P0-1 部分关闭。** §5.2 已删除 `169` 跨层加总，`manual_dm_prefetch_only_unverified` 已单列 `R2` 2 例、`R4` 1 例。直接 `read_file` 的 `end_line` 被截断时仍会按 `start_line + 199` 补值，实际只请求 72–90 行也可能被判为覆盖 72–98 行。[§5.2](/data/workspace/yanmy/decision_eval_20261208/reports/tier2_class_c_offline_attribution_20261210.md:169) · [行号判定](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:696)
- **P0-3、P0-4 已关闭。** `abs <= 0.02` 短路已移除，`test-336` 的 **223.05%** 归入 `>25%`，汇总与报告均为 **12 + 7 + 5 + 1 = 25**。§4 与 v3 汇总一致，**472 → 471** 唯一剔除项为 `test-116`（`doc=0044`，`evidence_pages=[]`）。[误差分桶](/data/workspace/yanmy/decision_eval_20261208/reports/tier2_class_c_offline_attribution_20261210.md:85) · [剔除记录](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/class_c_attribution_20261210/class_c_attribution_summary.json:1419)

## P1

- **P1-1 部分关闭。** 表格与图表 ID 已分列，`read_page` 已加入起点和全区间校验。`ch_off is None` 仍会把仅打开表格的视觉页判为 `confirmed_visible`。窗口判定还使用原始 `max_chars`，实际工具上限为 12,000 字符。[可见性判定](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:955) · [实际读取窗口](/data/workspace/yanmy/decision_eval_20261208/dabstep_eval/benchmark_io.py:1269)
- **P1-4 部分关闭。** 三列已分列为 **18/30、21/30、24/30**。`top_k` 的数字前缀仍可被当作完整值。原始日志有以 `'top_k': 1)` 截断的调用，解析器仍标记 `topk_known=True`。[解析逻辑](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:491) · [原始调用](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/docfinqa_prune/C0.jsonl:2)
- **P1-5 部分关闭。** `01290` 已纳入实体判分假阴性，**5 + 6 + 4 = 15**。`05718` 的原表确为 **389 百万美元**，即 `$0.389B`，两位小数为 `$0.39B`。报告的“1 美分”有误，舍入后与金标 `$0.40B` 相差 **1,000 万美元**，原值相差 **1,100 万美元（2.75%）**。[§3.1](/data/workspace/yanmy/decision_eval_20261208/reports/tier2_class_c_offline_attribution_20261210.md:89)
- **P1-2、P1-3 已关闭。** Python 文件访问已表述为调用前缀线索，无法确认成功读入。**94.8%** 已称为“答对组的代理全命中率”。[读取线索](/data/workspace/yanmy/decision_eval_20261208/reports/tier2_class_c_offline_attribution_20261210.md:66) · [代理命中率](/data/workspace/yanmy/decision_eval_20261208/reports/tier2_class_c_offline_attribution_20261210.md:116)

## P2

**P2-2 已关闭。** §3.2 表头注明逐题取含基线的最优单臂，去重行注明跨阶段取最高等级。[§3.2](/data/workspace/yanmy/decision_eval_20261208/reports/tier2_class_c_offline_attribution_20261210.md:108)

## R2 残余整改关闭清单

| 已关闭 | 仍待关闭 |
| --- | --- |
| P0-3、P0-4、P1-2、P1-3、P2-2 | R2 新增阻断项 / P1-6、P0-1、P1-1、P1-4、P1-5 |

本轮采用只读静态检查、汇总对账和原始样本抽查。**18 例图表严格可见**与 **18/30 严格窗口命中**的全量计数仍待复核。

VERDICT: FAIL