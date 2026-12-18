## P0

- **新增阻断项：复现入口仍会写盘。** `main()` 创建输出目录，并覆盖汇总 JSON 和逐例 JSONL。阶段清单、阶段汇总和视觉缓存的部分读取也绕过了冻结集路径守卫。`load_jsonl_readonly` 已消除源 JSONL 的修复写盘风险，整个入口仍有写盘路径。[入口](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:793) · [写盘位置](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:1758)
- **P0-1 部分关闭。** `249/357（69.7%）` 已撤下。DABstep 基线复算确认手册第 72–98 行覆盖 **163/164**，`fees`、`merchant`、`acquirer` 的直接读取分别为 **4、23、0**，加入代码前缀线索后为 **150、100、9**。目录确实不含 `fees.json`。§5.2 仍将三层异构标签合计为 `169` 例“代理全覆盖”。脚本还会凭任意文件预取与手册文件名同时出现，就认定覆盖了手册第 72–98 行。[手册覆盖判定](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:709) · [§5.2](/data/workspace/yanmy/decision_eval_20261208/reports/tier2_class_c_offline_attribution_20261210.md:169)
- **P0-2 已关闭。** 原始日志确认 `2556` 的 `R0`、`R3` 同在 10 轮上限结束，`R0` 泄漏工具标签，`R3` 答对。报告已收回硬边界结论，并提出先交叉比较轮次预算与 `tools=None` 终轮协议的 2×2 对照。[R0](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/dabstep_b2_search/R0.jsonl:82) · [R3](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/dabstep_b2_search/R3.jsonl:82)
- **P0-3 加总通过，误差细分未关闭。** §3.1 的 `35+3+25=63`、`11+7+6+1=25`，§5.1 各行及总计 `271+9+130=410`，§5.2 的 `40+47+5+36+28+124=280` 均成立。但 `test-336` 的预测 `0.003350` 对金标 `0.001037`，相对误差 **223.05%**。脚本因绝对差 `≤0.02` 将它计入 `≤5%` 桶，因此 25 例正常停机错题的误差档人数仍需重算。[误差分桶](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:283) · [原始答案](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/finmmdocr_search/R0.jsonl:29)
- **P0-4 已关闭。** 复算同阶段 `G2 vs G0` 为 **+1.47 pp，p=0.349**，跨阶段固定分母 `G2 vs R0` 为 **+5.27 pp，p=0.0026**。三页及以上金页占比 **65.0% vs 30.9%** 与汇总一致。报告保留了同阶段空卡或打乱卡消融的因果边界。§4 仍应交代上游 **472** 条自动判分记录中，哪一条未进入 **471** 条卡片分层样本。[§4](/data/workspace/yanmy/decision_eval_20261208/reports/tier2_class_c_offline_attribution_20261210.md:137) · [上游汇总](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/finmmdocr_construct/summary.json)

## P1

- **P1-1 部分关闭。** `test-336` 的 `'chart'` 已被拒绝，`test-12` 的两次非法区域调用也已记账。已识别的截断窗口被标为不可确认，原来的绝对可观测声明已撤下。仍有误判路径：合法**表格**区域可使整页被判为图表可见，完整窗口只检查末端越过图表起点，连 `start_char` 超出页长的失败请求也可能通过。因此 **18 例确认可见**尚不能成立。[区域校验](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:435) · [可见性判定](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:930)
- **P1-2 部分关闭。** 原始日志确认 FinanceBench `R2`、`R4` 各 **15/15** 触发预取，且各 **8/15** 的 `source_refs_read` 为空。报告也披露了 Python 线索跨 `all/partial/none` 的 **5/2/1** 分布。脚本只检测 `open(`、`glob` 等调用前缀，报告的“经由 Python 直接打开文档 JSON”仍把请求线索写成了成功读取。[Python 线索判定](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:506)
- **P1-3 已关闭。** 严格低碰撞子集 **39 例**的全、部、零为 **13/2/24**。独立复算确认无程序组 **48** 例、有程序组 **60** 例，页数、Python 调用率和撞限率均与表一致。报告将结论限定在可定位子集。**94.8%**宜称为答对组的代理全命中率。[§3.2](/data/workspace/yanmy/decision_eval_20261208/reports/tier2_class_c_offline_attribution_20261210.md:97)
- **P1-4 部分关闭。** 已分列 **21/30** 与 Top-15 的 **24/30**，`00384` 原始请求也确为 `top_k=10`。但脚本仍将未知 `top_k` 按 5 计入 `actual`，并使用截断的查询前缀。**21/30**应标为含缺省假设的回放命中，实际可确认的请求窗口需单列。[回放实现](/data/workspace/yanmy/decision_eval_20261208/scripts/analyze_tier2_class_c_attribution.py:1177) · [00384 原始调用](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/docfinqa_prune/C0.jsonl:170)
- **P1-5 未关闭。** `00299` 已纳入，但 **`01290` 也是实体判分假阴性**。题目只问波音的主要客户，主对比臂 `R4` 已答出商业航空公司和美国政府。按同一口径，至少 **5/15** 例会退出 Class-C。`03473` 与 `10420` 的舍入区分正确。`05718` 的 `0.389` 与原表 389 百万美元一致，保留两位有效数字应为 `0.39`，报告仍需解释金标 `0.40` 的差异。[01290 原题与金标](/data/workspace/yanmy/decision_eval_20261208/data/decision_benchmarks/tier2/financebench/golds.jsonl:64) · [R4 答案](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/financebench_search/R4.jsonl:64)
- **P1-6 统计关闭，只读入口未关闭。** 原自动判分口径下，**2 救回、404 有效全败、4 无法判定**与汇总一致。原始日志核对了两例救回，以及 `test-968` 缺臂、`2746` 和 `02119` 待盲审、`00839` DM 全败。JSONL 加载器已修复，主入口写盘仍是阻断项。[排除臂汇总](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/class_c_attribution_20261210/class_c_attribution_summary.json:5)

## P2

- **P2-1 已关闭。** 从 FinanceBench 基线日志复算，全页 **2/52 → 29/52**，至少一页 **7/52 → 38/52**。14 例未观测到金页命中的答对题中，**11** 例调用了 Python，报告将答对机制保留为假设。[校准表](/data/workspace/yanmy/decision_eval_20261208/reports/tier2_class_c_offline_attribution_20261210.md:51)
- **P2-2 部分关闭。** `C5` 已降为省 token 的工程候选，DABstep 的耗时由 **67.6 秒升至 73.7 秒**也已列明。108 例 DocFinQA 均值独立复算为 **162.5 页**。§3.1 已说明聚合单位，§3.2 仍需在表头注明“逐题取含基线的最优单臂”，并在去重行注明“跨阶段取最高等级”。[§3.2 表头](/data/workspace/yanmy/decision_eval_20261208/reports/tier2_class_c_offline_attribution_20261210.md:108) · [C5 对照](/data/workspace/yanmy/decision_eval_20261208/runs/decision_3proc_v3_20261207_tier2/capability_map.md:9)

## R1 整改关闭清单

| 级别 | 已关闭 | 尚未完全关闭 |
|---|---|---|
| P0 | P0-2、P0-4 | P0-1、P0-3 |
| P1 | P1-3 | P1-1、P1-2、P1-4、P1-5、P1-6 |
| P2 | P2-1 | P2-2 |

复审采用本地静态检查和内存复算。FinMMDocR 原始日志回传有截断，跨阶段全量配对、全文 TF-IDF 回放和图表可见性总数的核验限于可读样本、实现与汇总。

VERDICT: FAIL