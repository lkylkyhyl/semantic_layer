
## 2026-12-14T02:23:59+08:00 · Cycle 1

- Review passed. [Audit and fixes](CODEX_REVIEW_AND_FIXES.md) and readiness flag saved. Both pytest runs passed 30/30. Burr passed 58/58 export and score checks. OB inventoried 99/99 units. All nine historical smoke replays passed.
- Detached `wg_baselines_queue` launched at 02:18:46 +08 and is active. Open-200 is building fresh artifacts. Evo saved 12 distinct synthetic questions and passed validation on all five parts in 228.55 s. The coding agent and OGDA are still building. Burr and OB are queued. No stage is marked complete yet.
- Free 27B LB at 18188 shows +53 successes, +0 errors and 1 in flight (61005 +10, 61006 +27, 61007 +0, 61008 +16). Disk available is 254.6 GiB. Hourly health logging started at 02:18:51 +08. `wg_codex_supervisor` is active with the 65% guard.

## 2026-12-14T03:28:02+08:00 · Cycle 2

**DABstep Open-200 advanced from 245 to 262/800 (32.750%).** The queue and hourly supervisor are active. OGDA went from 45 to 62. Its scores cover completed tasks only. No stage has finished. I found no stall or crash and left the queue and code unchanged.

| Open-200 baseline | Progress | Official | audited_ext | Turn limit | Tool errors/calls | Mean / p95 seconds per task | Prompt / completion tokens |
|---|---|---|---|---|---|---|---|
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38.00%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 62/200 (31%) | 22/62 (35.48%) | 22/62 (35.48%) | 28 | 25/612 | 31.16 / 71.65 | 3,900,232 / 68,743 |
| `evo_coldstart_27b` | 0/200 (0%) | — | — | — | — | — | — |
| `direct_py` | 0/200 (0%) | — | — | — | — | — | — |

- [Regrading](cycle2_audit.json) matched all 262 saved results from the two Open splits. No duplicate IDs per baseline, empty answers, truncated calls, task failures or terminal timeouts. The solver produced a final answer at each turn limit. A sign mismatch explains the coding agent’s one extra [official match](../full_runs/dabstep_open200/eval_open200/dabstep_eval_summary.json).
- All three artifact hashes matched. Build time and tokens were recorded separately for coding 1,810.90 s (2,006,443 tokens), OGDA 622.10 s (1,232,466 tokens), Evo 228.55 s (209,150 tokens).
- Each of the three semantic baselines is queued at 0/58 (0%) on Burr and 0/99 (0%) on OB. Neither stage has logs yet. Pending scores include Burr real-world and micro MappingBased and NameBased C/R/A F1 and OB 11-metric S/M/O/Objective from `score_report_11metrics.py`.
- [Shared LB](hourly_health.jsonl) at 18188 reported four backends, 4 requests in flight and none cooling. Since 03:24:18, 61005/61006 recorded 167 successes and zero errors. Counters for 61007/61008 were unchanged. Across all four since launch, the LB recorded 2,418 successes and two errors (0.083%), both errors on 61008. `/data/workspace` has 254.58 GiB free (94% used), versus 254.71 GiB at launch.
- Codex pre-call at 2026-12-14T03:24:18+08:00 was `{"used_pct": 31, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

## 2026-12-14T04:33:47+08:00 · Cycle 3

**DABstep Open-200 advanced from 585 to 610/800 (76.250%).** All three semantic baselines finished. The [queue started `direct_py`](stage1_dabstep200.log) at 04:33:24. Its provisional scores cover 10 easy and 0 hard tasks.

| Open-200 baseline | Progress | Official | audited_ext | Turn limit | Tool errors/calls | Mean / p95 s per task | Solver prompt / completion tokens |
|---|---|---|---|---|---|---|---|
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38.00%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28.00%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41.00%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 10/200 (5%) | 9/10 (90.00%) | 9/10 (90.00%) | 0 | 4/25 | 4.83 / 7.95 | 63,447 / 1,235 |

- [Regrading](cycle3_audit.json) matched all 610 saved results and the three [completed summaries](../full_runs/dabstep_open200/eval_open200/dabstep_eval_summary.json). All three artifact hashes matched. No duplicate IDs within a baseline, blank answers, task failures or terminal timeouts.
- All 310 tasks that reached the turn limit returned answers. OGDA task 2769 and Evo task 1892 each had one truncated call. Both graders marked those answers incorrect.
- Each semantic baseline is queued at 0/58 (0%) on Burr and 0/99 (0%) on OB. Neither stage has started. Burr real-world and micro MappingBased and NameBased C/R/A F1 and OB S/M/O/Objective from `score_report_11metrics.py` remain pending.
- The [queue](queue.log) and hourly supervisor are active. No stall detected, no code change or restart. The shared LB at 18188 recorded 2,975 successes and 0 errors since Cycle 2. All 184 new successes since 04:28:26 were on 61005/61006. Four backends reported, 4 requests in flight, none cooling. Since launch the LB recorded 2 errors in 5,395 requests (0.037%).
- `/data/workspace` has 254.58 GiB free (94% used), versus 254.58 GiB at 04:18:51. Codex pre-call at 2026-12-14T04:28:26+08:00 was `{"used_pct": 31, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

## 2026-12-14T05:40:47+08:00 · Cycle 4

**[DABstep](stage1_dabstep200.log) finished 800/800 (100%) at 05:01:52. [Burr](stage2_burr58.log) advanced from 58 to 64/174 (36.78%).** Four OGDA workers are active. The [queue](queue.log) and hourly supervisor are running. No stall, code change or restart this cycle.

| Open-200 | Progress | Official | audited_ext | Turn limit | Tool errors/calls | Mean / p95 s | Solver input / output tokens |
|---|---|---|---|---|---|---|---|
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38.00%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28.00%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41.00%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 200/200 (100%) | 55/200 (27.50%) | 57/200 (28.50%) | 116 | 84/2,410 | 34.03 / 76.62 | 16,177,772 / 238,541 |

[Audit](cycle4_audit.json) matched all 800 grades, all four [summaries](../full_runs/dabstep_open200/eval_open200/dabstep_eval_summary.json) and three artifact hashes. No duplicate IDs, blank answers, task failures or timeouts. All 426 turn-limit tasks returned answers. Two calls were truncated.

| Burr baseline | Progress | Valid | Mean / p95 s | Input / output tokens |
|---|---|---|---|---|
| `coding_agent_27b` | 58/58 (100%) | 43/58 | 94.23 / 242.44 | 12,185,222 / 156,205 |
| `ogda_27b` | 6/58 (10.34%) | 5/6 | 556.51 / 849.30 | 4,049,948 / 159,137 |
| `evo_coldstart_27b` | 0/58 (0%) | — | — | — |

| Burr split | Completed | MappingBased F1 C/R/A | NameBased F1 C/R/A |
|---|---|---|---|
| Coding agent · real-world | 4/4 | 0.1818 / 0.1000 / 0.1296 | 0.1364 / 0.0000 / 0.0769 |
| Coding agent · micro | 54/54 | 0.6844 / 0.5137 / 0.6060 | 0.7112 / 0.3954 / 0.5208 |
| OGDA · real-world | 4/4 | 0.2024 / 0.1472 / 0.1500 | 0.2944 / 0.0000 / 0.0842 |
| OGDA · micro | 2/54 | 0.1250 / 0.0000 / 0.2159 | 0.6667 / 0.0000 / 0.2159 |

- Burr split means include zeroes for invalid and missing predictions. All 61 official replays matched and three cases lacked usable mappings. OGDA micro scores are provisional. Latency and tokens cover finished jobs. Zero Burr timeouts or worker exceptions.
- The [coding agent](../full_runs/burr_full58/coding_agent_27b/burr_summary.json) had 15 unscorable results despite the summary showing zero worker errors. The parser rejected 13 predictions (11 datatype errors, two Boolean literals used as join targets). Stadium produced no file after the sandbox denied writes outside its work folder.
- On NPD, the coding agent exceeded the 131,072-token context limit, retried HTTP 500 ten times and exited 1 with a malformed mapping. OGDA exhausted its budget on NPD, ISWC and Mondial. Only NPD lacked output and scored zero.
- OB-99 remains queued at 0/297 overall, 0/99 (0%) for each semantic baseline. No stage log yet. S/M/O/Objective from `score_report_11metrics.py` are pending.
- The [shared LB](hourly_health.jsonl) recorded 34 errors from 05:18:51 to 05:34:09, then 117 successes and 0 errors across all four backends. Since launch, 38/7,893 requests had errors (0.481%). No backend is cooling. `/data/workspace` has 254.54 GiB free (94% used), down from 254.56 GiB at 05:18:51.
- Codex pre-call at 2026-12-14T05:34:09+08:00 was `{"used_pct": 31, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

## 2026-12-14T06:52:37+08:00 · Cycle 5

**947/1,271 (74.51%) evaluations complete.** [Burr](stage2_burr58.log) advanced from 131 to 147/174 (84.48%). The [queue](queue.log) and hourly supervisor are active. No stall, restart or live code change.

| DABstep Open-200 | Progress | Official | audited_ext | Turn limit | Tool errors/calls | Mean / p95 s | Solver input / output tokens |
|---|---|---|---|---|---|---|---|
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38.00%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28.00%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41.00%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 200/200 (100%) | 55/200 (27.50%) | 57/200 (28.50%) | 116 | 84/2,410 | 34.03 / 76.62 | 16,177,772 / 238,541 |

[DABstep](stage1_dabstep200.log) finished 800/800 (100%) at 05:01:52. All 800 regrades, four [summaries](../full_runs/dabstep_open200/eval_open200/dabstep_eval_summary.json) and three artifact hashes matched. All 426 turn-limit cases returned answers. Two calls were truncated. No task failures or terminal timeouts.

| Burr-58 | Progress | Valid | Unscorable | Mean / p95 s | Input / output tokens |
|---|---|---|---|---|---|
| `coding_agent_27b` | 58/58 (100%) | 43/58 | 15 | 94.23 / 242.44 | 12,185,222 / 156,205 |
| `ogda_27b` | 58/58 (100%) | 57/58 | 1 | 241.49 / 718.04 | 17,201,138 / 688,211 |
| `evo_coldstart_27b` | 31/58 (53.45%) | 22/31 | 9 | 198.37 / 467.54 | 4,086,150 / 312,519 |

| Burr split | Finished | MappingBased F1 C/R/A | NameBased F1 C/R/A |
|---|---|---|---|
| Coding agent · real-world | 4/4 | 0.1818 / 0.1000 / 0.1296 | 0.1364 / 0.0000 / 0.0769 |
| Coding agent · micro | 54/54 | 0.6844 / 0.5137 / 0.6060 | 0.7112 / 0.3954 / 0.5208 |
| OGDA · real-world | 4/4 | 0.2024 / 0.1472 / 0.1500 | 0.2944 / 0.0000 / 0.0842 |
| OGDA · micro | 54/54 | 0.7753 / 0.5617 / 0.8207 | 0.8848 / 0.3819 / 0.7135 |
| Evo · real-world | 4/4 | 0.1681 / 0.0516 / 0.0847 | 0.1909 / 0.0000 / 0.0395 |
| Evo · micro | 27/54 | 0.5176 / 0.5944 / 0.5921 | 0.7003 / 0.3333 / 0.5296 |

- The [audit](cycle5_audit.json) matched all 142 official Burr replays, 5 zeroes without usable mappings and both [finished summaries](../full_runs/burr_full58/burr_suite_summary.json). Split means include all 25 unscorable cases as zeroes. Evo micro is provisional. Time and token totals cover finished jobs. The p95 uses nearest rank. Burr had zero worker exceptions and zero timeouts.
- The coding agent had 13 parser rejections, no Stadium output and a malformed NPD mapping after exceeding the context limit. OGDA reached its budget on three databases. Only NPD lacked output.
- Evo saved no mappings for NPD or Mondial. Burr rejected 7 other outputs. Across 29 published mappings, an [offline patch](cycle5_burr_filters.patch) made 5 scorable by qualifying column names and excluding prose from SQL filters. Two subqueries still failed parsing. [Pytest](pytest_cycle5.log) passed 30/30 on the live code and 39/39 with the patch. The live converter and scores are unchanged to keep all cases comparable.
- OB-99 is queued at 0/297 (0%), 0/99 (0%) for each semantic baseline. No stage log yet. S/M/O/Objective from `score_report_11metrics.py` are pending.
- The shared Qwen LB at 18188 recorded 226 successes and 0 errors since 06:41:33, 1,599 successes and 0 errors since Cycle 4. All four backends reported, with 4 requests in flight and none cooling. Since launch, 38/9,492 requests had errors (0.400%). `/data/workspace` has 254.50 GiB free (94% used), versus 254.51 GiB at the [06:18:51 check](hourly_health.jsonl).
- Codex pre-call at 2026-12-14T06:41:33+08:00 was `{"used_pct": 31, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

## 2026-12-14T08:06:30+08:00 · Cycle 6

**988/1,271 (77.73%) evaluations recorded.** [DABstep](stage1_dabstep200.log) finished 800/800 (100%) at 05:01:52 and [Burr](stage2_burr58.log) finished 174/174 (100%) at 07:10:15. [OB](stage3_ob_t1.log) advanced from 11 to 14/297 (4.71%). The [queue](queue.log) and hourly supervisor are active. No restart.

| DABstep Open-200 | Progress | Official | audited_ext | Turn limit | Tool errors/calls | Mean / p95 s | Solver input / output tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38.00%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28.00%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41.00%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 200/200 (100%) | 55/200 (27.50%) | 57/200 (28.50%) | 116 | 84/2,410 | 34.03 / 76.62 | 16,177,772 / 238,541 |

All 800 regrades matched the [saved scores](../full_runs/dabstep_open200/eval_open200/dabstep_eval_summary.json). All three artifact hashes matched. No task failures, blank answers or timeouts. All 426 turn-limit cases returned answers. Two calls were truncated.

| Burr-58 | Progress | Scorable | Unscorable | Mean / p95 s | Input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 58/58 (100%) | 43/58 | 15 | 94.23 / 242.44 | 12,185,222 / 156,205 |
| `ogda_27b` | 58/58 (100%) | 57/58 | 1 | 241.49 / 718.04 | 17,201,138 / 688,211 |
| `evo_coldstart_27b` | 58/58 (100%) | 43/58 | 15 | 176.71 / 352.65 | 6,763,985 / 542,229 |

| Burr split | Scorable / finished | MappingBased F1 C/R/A | NameBased F1 C/R/A |
| --- | --- | --- | --- |
| Coding agent · real-world | 1/4 | 0.1818 / 0.1000 / 0.1296 | 0.1364 / 0.0000 / 0.0769 |
| Coding agent · micro | 42/54 | 0.6844 / 0.5137 / 0.6060 | 0.7112 / 0.3954 / 0.5208 |
| OGDA · real-world | 3/4 | 0.2024 / 0.1472 / 0.1500 | 0.2944 / 0.0000 / 0.0842 |
| OGDA · micro | 54/54 | 0.7753 / 0.5617 / 0.8207 | 0.8848 / 0.3819 / 0.7135 |
| Evo · real-world | 2/4 | 0.1681 / 0.0516 / 0.0847 | 0.1909 / 0.0000 / 0.0395 |
| Evo · micro | 41/54 | 0.5233 / 0.3843 / 0.6566 | 0.6420 / 0.1852 / 0.5276 |

All 169 Burr replays and five cases without usable mappings matched the [final scores](../full_runs/burr_full58/burr_suite_summary.json). The split means count 26 rejected predictions and five missing or unusable mappings as zero. Zero worker exceptions and timeouts.

| OB-99 · provisional | Progress | OK | S / M / O / Objective | Mean / p95 s | Reported input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 14/99 (14.14%) | 11 | 0.397 / 0.473 / 0.265 / 0.378 | 776.33 / 1751.60 | 24,522,092 / 278,395 |
| `ogda_27b` | 0/99 (0%) | — | Pending | — | — |
| `evo_coldstart_27b` | 0/99 (0%) | — | Pending | — | — |

- [Official 11-metric report](cycle6_ob_11metrics.csv) from `score_report_11metrics.py` covers 14 completed BI-Bench units. We recorded 2 audit rejections, 1 format error and 0 timeouts. Failed units score zero. Times cover finished tasks and use nearest-rank p95.
- Audit flags stand for a blocked path outside the work folder on 103098579 and URL literals in YAML on 103904845. Units 103904845 and 111676720 exceeded the 131,072-token context limit, with 20 HTTP 500 retries across finished units. Both agent processes exited with code 1 while their launchers returned 0.
- No queue stall. Unit 113826403 returned 9,642 output tokens at 08:05:28 after 796 seconds without a transcript update. All four current workers showed activity.
- [Two resume fixes](cycle6_ob_resume.patch) keep audit failures at zero and separate confirmed prediction YAML errors from scorer failures. The active OB process still uses the previous code. The queue will load both changes on its automatic retry. [32 tests passed](pytest_cycle6.log). An isolated retry kept all 13 tested records, called no builder and reproduced the official tables byte for byte.
- [Audit](cycle6_audit.json) of the shared Qwen LB at 18188 found 99 successes and 35 errors since 07:53:03 (26.12% errors). From 08:02:15 onward, 29 succeeded and none failed. Since launch, 108/10,463 requests had errors (1.032%). Four backends, 4 requests in flight, 0 backends cooling. `/data/workspace` has 253.48 GiB free (94% used).
- Codex pre-call at 2026-12-14T07:53:03+08:00 was `{"used_pct": 32, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

## 2026-12-14T09:14:44+08:00 · Cycle 7

**1,001/1,271 (78.76%) evaluations recorded.** [DABstep](stage1_dabstep200.log) and [Burr](stage2_burr58.log) finished 800/800 and 174/174. [OB](stage3_ob_t1.log) advanced from 24 to 27/297 (9.09%) since 09:07:06. The [queue](queue.log) and hourly supervisor remain active. No stall or restart.

| OB-99 · provisional | Progress | OK | S / M / O / Objective | Mean / p95 s | Reported input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 27/99 (27.27%) | 15 | 0.320 / 0.363 / 0.220 / 0.301 | 1048.75 / 1800.10 | 42,876,038 / 522,570 |
| `ogda_27b` | 0/99 (0%) | — | Pending | — | — |
| `evo_coldstart_27b` | 0/99 (0%) | — | Pending | — | — |

- [Official 11-metric scores](cycle7_ob_11metrics.csv) from `score_report_11metrics.py` cover 27 finished BI-Bench units. The 6 audit rejections, 2 format errors and 4 timeouts at 1,800 s score zero. Token totals cover 23/27. Timed-out runs lack final usage and show at least 11,222,305 additional input tokens.
- The harness caught all 8 agent failures masked by launcher exit code 0. Alongside the timeouts, 4 runs hit the 131,072-token limit (≥99,073 input + 32,000 requested output). These are included in audit and format failures. Finished units logged 49 HTTP 500 retries.
- Five units triggered path checks. All 8 flagged tool actions returned errors. A sixth triggered four URL matches in YAML values. All audit rejections stand.
- [Harness fix](cycle7_ob_timeout.patch) takes effect on the next automatic retry. Three timeouts left malformed YAML that blocked the offline retry. The harness now separates those errors from scorer failures when it reproduces the exact diagnostic. [35 tests passed](pytest_cycle7.log). Replaying 26 units removed all three blockers with zero builder calls and byte-identical official tables.
- [Shared Qwen LB](cycle7_audit.json) at 18188 logged 103/622 errors (16.56%) since 08:06:30, including 3/66 since 09:07:06. From 09:07:46, 59 succeeded and 0 failed. All four workers advanced. Four backends, 4 requests in flight, 0 cooling. Workspace free space is 252.79 GiB (94% used).
- Codex pre-call at 2026-12-14T09:07:06+08:00 was `{"used_pct": 32, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

| DABstep Open-200 | Progress | Official | audited_ext | Turn limit | Tool errors/calls | Mean / p95 s | Solver input / output tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38.00%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28.00%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41.00%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 200/200 (100%) | 55/200 (27.50%) | 57/200 (28.50%) | 116 | 84/2,410 | 34.03 / 76.62 | 16,177,772 / 238,541 |

All 800 regrades matched the [saved scores](../full_runs/dabstep_open200/eval_open200/dabstep_eval_summary.json). Zero task failures, blanks or timeouts. All 426 turn-limit cases returned answers. Two calls were truncated. All tables use nearest-rank p95.

| Burr-58 | Progress | Scorable | Unscorable | Mean / p95 s | Input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 58/58 (100%) | 43/58 | 15 | 94.23 / 242.44 | 12,185,222 / 156,205 |
| `ogda_27b` | 58/58 (100%) | 57/58 | 1 | 241.49 / 718.04 | 17,201,138 / 688,211 |
| `evo_coldstart_27b` | 58/58 (100%) | 43/58 | 15 | 176.71 / 352.65 | 6,763,985 / 542,229 |

| Burr split | Scorable / finished | MappingBased F1 C/R/A | NameBased F1 C/R/A |
| --- | --- | --- | --- |
| Coding agent · real-world | 1/4 | 0.1818 / 0.1000 / 0.1296 | 0.1364 / 0.0000 / 0.0769 |
| Coding agent · micro | 42/54 | 0.6844 / 0.5137 / 0.6060 | 0.7112 / 0.3954 / 0.5208 |
| OGDA · real-world | 3/4 | 0.2024 / 0.1472 / 0.1500 | 0.2944 / 0.0000 / 0.0842 |
| OGDA · micro | 54/54 | 0.7753 / 0.5617 / 0.8207 | 0.8848 / 0.3819 / 0.7135 |
| Evo · real-world | 2/4 | 0.1681 / 0.0516 / 0.0847 | 0.1909 / 0.0000 / 0.0395 |
| Evo · micro | 41/54 | 0.5233 / 0.3843 / 0.6566 | 0.6420 / 0.1852 / 0.5276 |

All 169 Burr replays and five cases without usable mappings matched the [final scores](../full_runs/burr_full58/burr_suite_summary.json). All 31 unscorable cases count as zero, including one coding-agent context error on NPD. Zero worker exceptions or timeouts.

## 2026-12-14T10:20:39+08:00 · Cycle 8

**1,013/1,271 (79.70%) evaluations recorded.** [DABstep](stage1_dabstep200.log) finished 800/800 and [Burr](stage2_burr58.log) 174/174. [OB](stage3_ob_t1.log) reached 39/297 (13.13%), up 12 since Cycle 7. All four OB workers advanced. The [queue](queue.log) and hourly supervisor are active. No stall, harness change or restart.

| OB-99 · provisional | Progress | OK | S / M / O / Objective | Mean / p95 s | Reported input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 39/99 (39.39%) | 21 | 0.317 / 0.350 / 0.215 / 0.294 | 1083.56 / 1800.50 | 66,532,251 / 770,749 |
| `ogda_27b` | 0/99 (0%) | — | Pending | — | — |
| `evo_coldstart_27b` | 0/99 (0%) | — | Pending | — | — |

- [Official 11-metric report](cycle8_ob_11metrics.csv) from `score_report_11metrics.py` covers 39 completed BI-Bench units. The 11 audit rejections, 2 format errors and 5 timeouts at 1,800 s score zero. Usage covers 34/39. Timeout traces add at least 14,217,554 input and 9,642 output tokens.
- The harness caught all 11 nonzero agent exits despite launcher exit code 0. The 6 context overflows are included in audit and format failures. The other 5 exits were timeouts. Finished units logged 69 HTTP 500 retries, 20 since Cycle 7.
- Audit review found 11 failed tool actions across 8 units. The other 3 rejected units triggered 32 URL matches in data and one unused import. All rejections stand.
- [35 tests passed](pytest_cycle8.log). An isolated resume kept 39 records and reproduced the official tables byte for byte with zero model calls. The live harness predates the Cycle 6–7 fixes. They take effect on retry.
- [Shared Qwen LB](cycle8_audit.json) on 18188 had 70/561 errors (12.48%) from 09:18:51 to 10:18:51, down from 13.83%. Since 10:15:04, 33 succeeded and 0 failed. Four backends, 4 in flight, 0 cooling. Workspace free space is 252.25 GiB (94% used), down 0.51 GiB over the last full hour.
- Codex pre-call at 2026-12-14T10:15:04+08:00 was `{"used_pct": 32, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

| DABstep Open-200 | Progress | Official | audited_ext | Turn limit | Tool errors/calls | Mean / p95 s | Solver input / output tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38.00%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28.00%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41.00%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 200/200 (100%) | 55/200 (27.50%) | 57/200 (28.50%) | 116 | 84/2,410 | 34.03 / 76.62 | 16,177,772 / 238,541 |

All 800 regrades matched the [saved scores](../full_runs/dabstep_open200/eval_open200/dabstep_eval_summary.json). No task failures, blanks or timeouts. All 426 turn-limit cases returned answers. Two calls were truncated. All tables use nearest-rank p95.

| Burr-58 | Progress | Scorable | Unscorable | Mean / p95 s | Input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 58/58 (100%) | 43/58 | 15 | 94.23 / 242.44 | 12,185,222 / 156,205 |
| `ogda_27b` | 58/58 (100%) | 57/58 | 1 | 241.49 / 718.04 | 17,201,138 / 688,211 |
| `evo_coldstart_27b` | 58/58 (100%) | 43/58 | 15 | 176.71 / 352.65 | 6,763,985 / 542,229 |

| Burr split | Scorable / finished | MappingBased F1 C/R/A | NameBased F1 C/R/A |
| --- | --- | --- | --- |
| Coding agent · real-world | 1/4 | 0.1818 / 0.1000 / 0.1296 | 0.1364 / 0.0000 / 0.0769 |
| Coding agent · micro | 42/54 | 0.6844 / 0.5137 / 0.6060 | 0.7112 / 0.3954 / 0.5208 |
| OGDA · real-world | 3/4 | 0.2024 / 0.1472 / 0.1500 | 0.2944 / 0.0000 / 0.0842 |
| OGDA · micro | 54/54 | 0.7753 / 0.5617 / 0.8207 | 0.8848 / 0.3819 / 0.7135 |
| Evo · real-world | 2/4 | 0.1681 / 0.0516 / 0.0847 | 0.1909 / 0.0000 / 0.0395 |
| Evo · micro | 41/54 | 0.5233 / 0.3843 / 0.6566 | 0.6420 / 0.1852 / 0.5276 |

All 169 replays and five missing or unusable mappings matched the [final scores](../full_runs/burr_full58/burr_suite_summary.json). All 31 unscorable cases count as zero, including one context error on NPD. No worker exceptions or timeouts.

## 2026-12-14T11:26:10+08:00 · Cycle 9

**1,025/1,271 (80.65%) evaluations recorded.** [DABstep](stage1_dabstep200.log) and [Burr](stage2_burr58.log) finished. [OB](stage3_ob_t1.log) reached 51/297 (17.17%), up 12 since Cycle 8. All four workers advanced. The [queue](queue.log) and hourly supervisor are live. No stall or unreported failure found. No fix or restart needed.

| OB-99 · provisional | Progress | OK | S / M / O / Objective | Mean / p95 s | Reported input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 51/99 (51.52%) | 28 | 0.336 / 0.375 / 0.227 / 0.313 | 1140.82 / 1800.50 | 82,722,475 / 958,755 |
| `ogda_27b` | 0/99 (0%) | — | Pending | — | — |
| `evo_coldstart_27b` | 0/99 (0%) | — | Pending | — | — |

- [Official 11 metrics](cycle9_ob_11metrics.csv) from `score_report_11metrics.py` cover 51 finished BI-Bench units. The 23 zero scores comprise 13 audit rejections, 2 format errors and 8 timeout statuses. **9 units hit 1,800 s** including `159612708`, counted once under audit for two URL literals in a local pandas comparison. 42/51 reported usage. Timeout traces add at least 23,378,973 input and 10,236 output tokens.
- The harness caught all 15 nonzero agent exits despite launcher code 0, including 6 context overflows. Finished units logged 69 HTTP 500 retries and one retry without a status. Only the latter was new. [35 tests passed](pytest_cycle9.log). An offline resume retained 51 rows and reproduced the score tables byte for byte with no generation. Prior harness fixes take effect on retry.
- [Shared Qwen LB and audit](cycle9_audit.json) · Port 18188 recorded 16/454 errors (3.52%) during 10:18:51–11:18:51, down from 12.48%. Since 11:21:03, 35 succeeded and 1 failed. Four backends, 4 in flight, 0 cooling. Workspace has 252.00 GiB free (94% used), down 0.08 GiB in the full hour.
- Codex pre-call at 2026-12-14T11:21:03+08:00 was `{"used_pct": 33, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

| DABstep Open-200 | Progress | Official | audited_ext | Turn limit | Tool errors/calls | Mean / p95 s | Solver input / output tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38.00%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28.00%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41.00%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 200/200 (100%) | 55/200 (27.50%) | 57/200 (28.50%) | 116 | 84/2,410 | 34.03 / 76.62 | 16,177,772 / 238,541 |

All 800 regrades matched the [saved scores](../full_runs/dabstep_open200/eval_open200/dabstep_eval_summary.json). No task errors, blanks or timeouts. All 426 turn-limit cases returned answers. Two calls were truncated. Builds used another 3,395,246 input and 52,813 output tokens. All tables use nearest-rank p95.

| Burr-58 | Progress | Scorable | Unscorable | Mean / p95 s | Input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 58/58 (100%) | 43/58 | 15 | 94.23 / 242.44 | 12,185,222 / 156,205 |
| `ogda_27b` | 58/58 (100%) | 57/58 | 1 | 241.49 / 718.04 | 17,201,138 / 688,211 |
| `evo_coldstart_27b` | 58/58 (100%) | 43/58 | 15 | 176.71 / 352.65 | 6,763,985 / 542,229 |

| Burr split | Scorable / finished | MappingBased F1 C/R/A | NameBased F1 C/R/A |
| --- | --- | --- | --- |
| Coding agent · real-world | 1/4 | 0.1818 / 0.1000 / 0.1296 | 0.1364 / 0.0000 / 0.0769 |
| Coding agent · micro | 42/54 | 0.6844 / 0.5137 / 0.6060 | 0.7112 / 0.3954 / 0.5208 |
| OGDA · real-world | 3/4 | 0.2024 / 0.1472 / 0.1500 | 0.2944 / 0.0000 / 0.0842 |
| OGDA · micro | 54/54 | 0.7753 / 0.5617 / 0.8207 | 0.8848 / 0.3819 / 0.7135 |
| Evo · real-world | 2/4 | 0.1681 / 0.0516 / 0.0847 | 0.1909 / 0.0000 / 0.0395 |
| Evo · micro | 41/54 | 0.5233 / 0.3843 / 0.6566 | 0.6420 / 0.1852 / 0.5276 |

All 174 rows matched the [final scores](../full_runs/burr_full58/burr_suite_summary.json) across 169 replays and five cases without usable mappings. The 31 unscorable rows count as zero, including one NPD context overflow. No worker exceptions or timeouts.

## 2026-12-14T12:40:46+08:00 · Cycle 10

**1,040/1,271 (81.83%) evaluations recorded.** [DABstep](stage1_dabstep200.log) and [Burr](stage2_burr58.log) finished. [OB](stage3_ob_t1.log) reached 66/297 (22.22%), up 15 since Cycle 9. The [queue](queue.log) and hourly supervisor remain active. No queue stall or restart.

| OB-99 · provisional | Progress | OK | S / M / O / Objective | Mean / p95 s | Reported input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 66/99 (66.67%) | 33 | 0.305 / 0.322 / 0.198 / 0.275 | 1177.12 / 1800.50 | 108,677,292 / 1,192,568 |
| `ogda_27b` | 0/99 (0%) | — | Pending | — | — |
| `evo_coldstart_27b` | 0/99 (0%) | — | Pending | — | — |

- [Official 11 metrics](cycle10_ob_11metrics.csv) from `score_report_11metrics.py` cover 66 BI-Bench units. The 33 zeroes comprise 17 audit rejections, 3 format errors, 11 timeout statuses and 2 failed runs without output. Of 14 runs that hit 1,800 s, 3 count under audit. Usage covers 52/66. Timeout traces add at least 38,608,010 input and 10,622 output tokens.
- The launcher returned 0 on 25 nonzero agent exits, including 11 context overflows. All 33 accepted bundles passed independent revalidation, including `194321012` (Objective 0.563) after a late agent error. Completed units logged 126 HTTP 500 retries (+57), 110 on context overflows, plus 2 retries without a status.
- [Resume fix](cycle10_ob_context.patch) takes effect on the next harness start. It records agent exits and keeps `229334275` and `254342705` at official `no_output` zeroes after verified context overflow. Transient faults still retry. [36 tests passed](pytest_cycle10.log). An offline resume retained all 66 units with no generation calls. Every metric matched.
- Units `254957695` and `255513606` timed out with path audit flags. Their processes exited and both slots started new units.
- [Shared LB audit](cycle10_audit.json) · Port 18188 recorded 191/699 errors (27.32%) during 11:18:51–12:18:51, up from 3.52%. Since 12:26:26, 153 succeeded and 5 failed (3.16%). Four backends, 0 cooling, 6 requests in flight across the LB and 4 queue connections. Workspace has 251.56 GiB free (94% used), down 0.50 GiB in the full hour.
- Codex pre-call at 2026-12-14T12:26:26+08:00 was `{"used_pct": 33, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

| DABstep Open-200 | Progress | Official | audited_ext | Turn limit | Tool errors/calls | Mean / p95 s | Solver input / output tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38.00%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28.00%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41.00%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 200/200 (100%) | 55/200 (27.50%) | 57/200 (28.50%) | 116 | 84/2,410 | 34.03 / 76.62 | 16,177,772 / 238,541 |

All 800 regrades matched the [saved scores](../full_runs/dabstep_open200/eval_open200/dabstep_eval_summary.json). No task failures, blanks or timeouts. All 426 turn-limit cases returned answers. Two calls were truncated. Builds added 3,395,246 input and 52,813 output tokens. All p95 values use nearest rank.

| Burr-58 | Progress | Scorable | Unscorable | Mean / p95 s | Input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 58/58 (100%) | 43/58 | 15 | 94.23 / 242.44 | 12,185,222 / 156,205 |
| `ogda_27b` | 58/58 (100%) | 57/58 | 1 | 241.49 / 718.04 | 17,201,138 / 688,211 |
| `evo_coldstart_27b` | 58/58 (100%) | 43/58 | 15 | 176.71 / 352.65 | 6,763,985 / 542,229 |

| Burr split | Scorable / finished | MappingBased F1 C/R/A | NameBased F1 C/R/A |
| --- | --- | --- | --- |
| Coding agent · real-world | 1/4 | 0.1818 / 0.1000 / 0.1296 | 0.1364 / 0.0000 / 0.0769 |
| Coding agent · micro | 42/54 | 0.6844 / 0.5137 / 0.6060 | 0.7112 / 0.3954 / 0.5208 |
| OGDA · real-world | 3/4 | 0.2024 / 0.1472 / 0.1500 | 0.2944 / 0.0000 / 0.0842 |
| OGDA · micro | 54/54 | 0.7753 / 0.5617 / 0.8207 | 0.8848 / 0.3819 / 0.7135 |
| Evo · real-world | 2/4 | 0.1681 / 0.0516 / 0.0847 | 0.1909 / 0.0000 / 0.0395 |
| Evo · micro | 41/54 | 0.5233 / 0.3843 / 0.6566 | 0.6420 / 0.1852 / 0.5276 |

All 169 replays and five checks of missing or unusable mappings matched the [final scores](../full_runs/burr_full58/burr_suite_summary.json). All 31 unscorable rows counted as zero, including one NPD context overflow. No worker exceptions or timeouts.

## 2026-12-14T13:51:52+08:00 · Cycle 11

**1,052/1,271 (82.77%) evaluations recorded.** [DABstep](stage1_dabstep200.log) and [Burr](stage2_burr58.log) finished. [OB](stage3_ob_t1.log) reached 78/297 (26.26%), up 12 since Cycle 10. The [queue](queue.log) and hourly supervisor remain active with four OB workers. No queue stall, code change or restart.

| OB-99 · provisional | Progress | OK | S / M / O / Objective | Mean / p95 s | Reported input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 78/99 (78.79%) | 37 | 0.287 / 0.301 / 0.188 / 0.259 | 1208.62 / 1800.60 | 134,020,206 / 1,398,255 |
| `ogda_27b` | 0/99 (0%) | — | Pending | — | — |
| `evo_coldstart_27b` | 0/99 (0%) | — | Pending | — | — |

- [Official 11 metrics](cycle11_ob_11metrics.csv) from `score_report_11metrics.py` cover 78 BI-Bench units. The 41 zeroes comprise 21 audit rejections, 4 format errors, 13 timeout statuses and 3 failed runs without output. Independent recalculation confirmed that 20 rejected runs with positive raw scores contributed zero. Of 17 timeouts at 1,800 s, 4 count under audit. Usage covers 61/78. Timeout traces add at least 48,934,303 input and 10,622 output tokens.
- The launcher returned 0 for 31 nonzero agent exits (17 timeouts, 14 context overflows). All 37 accepted bundles passed revalidation, including `194321012` after a late agent error. Completed runs logged 156 HTTP 500 retries (140 on overflow units) and 2 without a status.
- Unit `329063214` timed out. Units `365351831` and `481604864` each exhausted ten retries after exceeding the 131,072-token limit. All three slots took new work. An offline resume with the [Cycle 10 fix](cycle10_ob_context.patch) retained 78/78 without generation, including 3 failed rows at official `no_output` zeroes. All metrics matched. The queue will likely retry after all three arms because the live harness predates the fix. [36 tests passed](pytest_cycle11.log).
- [Shared LB](cycle11_audit.json) on port 18188 recorded 47/553 backend errors (8.50%) during 12:18:51–13:18:51, down from 27.32%. Since 13:41:11, the LB recorded 62 errors in 135 attempts (45.93%) across two retry bursts. After 13:49:30, 18 succeeded and 1 failed. 0/4 backends cooling, 4 requests in flight. `/data/workspace` has 249.99 GiB free (94% used), down 0.92 GiB in the last full hour.
- Unit `554151827` reconnected to port 18188 after about 300 s. At sampling, its transcript had resumed growing.
- Codex pre-call at 2026-12-14T13:41:11+08:00 was `{"used_pct": 34, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

| DABstep Open-200 | Progress | Official | audited_ext | Turn limit | Tool errors/calls | Mean / p95 s | Solver input / output tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38.00%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28.00%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41.00%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 200/200 (100%) | 55/200 (27.50%) | 57/200 (28.50%) | 116 | 84/2,410 | 34.03 / 76.62 | 16,177,772 / 238,541 |

All 800 regrades matched the [saved scores](../full_runs/dabstep_open200/eval_open200/dabstep_eval_summary.json). Zero failures, blanks or timeouts, including 426 turn-limit cases. Two truncated calls. Builds added 3,395,246 input and 52,813 output tokens. All p95 values use nearest rank.

| Burr-58 | Progress | Scorable | Unscorable | Mean / p95 s | Input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 58/58 (100%) | 43/58 | 15 | 94.23 / 242.44 | 12,185,222 / 156,205 |
| `ogda_27b` | 58/58 (100%) | 57/58 | 1 | 241.49 / 718.04 | 17,201,138 / 688,211 |
| `evo_coldstart_27b` | 58/58 (100%) | 43/58 | 15 | 176.71 / 352.65 | 6,763,985 / 542,229 |

| Burr split | Scorable / finished | MappingBased F1 C/R/A | NameBased F1 C/R/A |
| --- | --- | --- | --- |
| Coding agent · real-world | 1/4 | 0.1818 / 0.1000 / 0.1296 | 0.1364 / 0.0000 / 0.0769 |
| Coding agent · micro | 42/54 | 0.6844 / 0.5137 / 0.6060 | 0.7112 / 0.3954 / 0.5208 |
| OGDA · real-world | 3/4 | 0.2024 / 0.1472 / 0.1500 | 0.2944 / 0.0000 / 0.0842 |
| OGDA · micro | 54/54 | 0.7753 / 0.5617 / 0.8207 | 0.8848 / 0.3819 / 0.7135 |
| Evo · real-world | 2/4 | 0.1681 / 0.0516 / 0.0847 | 0.1909 / 0.0000 / 0.0395 |
| Evo · micro | 41/54 | 0.5233 / 0.3843 / 0.6566 | 0.6420 / 0.1852 / 0.5276 |

169 replays and five unusable or missing mappings matched the [final scores](../full_runs/burr_full58/burr_suite_summary.json). All 31 unscorable rows counted as zero, including one NPD context overflow. No worker exceptions or timeouts.

## 2026-12-14T14:58:51+08:00 · Cycle 12

**1,067/1,271 (83.95%) evaluations recorded.** [DABstep](stage1_dabstep200.log) and [Burr](stage2_burr58.log) are complete. [OB](stage3_ob_t1.log) reached 93/297 (31.31%), up 15 since Cycle 11. The [queue](queue.log) and hourly supervisor are active. No stall or missing records detected. No code change or restart.

| OB-99 · provisional | Progress | OK | S / M / O / Objective | Mean / p95 s | Reported input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 93/99 (93.94%) | 45 | 0.334 / 0.358 / 0.251 / 0.314 | 1197.91 / 1800.60 | 155,788,920 / 1,628,200 |
| `ogda_27b` | 0/99 (0%) | — | Pending | — | — |
| `evo_coldstart_27b` | 0/99 (0%) | — | Pending | — | — |

- [Official 11 metrics](cycle12_ob_11metrics.csv) from `score_report_11metrics.py` weight each represented dataset equally. Coverage and Objective by dataset were BI-Bench 83/83 (0.251), FDABench 10/10 (0.378). All 11 metrics matched independent calculations. All 45 accepted bundles passed validation, including `194321012` after a late agent error. 26 rejected bundles with positive raw scores received zero.
- 48 zeroes include 25 audit rejections, 4 format errors, 16 timeout statuses and 3 failed runs with no output. The launcher returned 0 on 34 nonzero agent exits (14 context overflows and 20 timeouts, including 4 classified under audit). Final token counts cover 73/93. Timeout traces add at least 55,713,892 input and 10,666 output tokens.
- `professional_basketball` timed out at 1,800 s. Its slot started `astronomy` immediately. Completed units logged 164 HTTP 500 retries, 140 on overflow units. The live harness predates the [resume fix](cycle10_ob_context.patch), so the queue may retry OB after all three baselines finish. Offline resume retained 93/93 with identical scores and zero model calls. [36 tests passed](pytest_cycle12.log).

| DABstep Open-200 | Progress | Official | audited_ext | Turn limit | Tool errors/calls | Mean / p95 s | Solver input / output tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38.00%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28.00%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41.00%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 200/200 (100%) | 55/200 (27.50%) | 57/200 (28.50%) | 116 | 84/2,410 | 34.03 / 76.62 | 16,177,772 / 238,541 |

All 800 regrades matched the [final results](../full_runs/dabstep_open200/eval_open200/dabstep_eval_summary.json). No failures, timeouts or blanks. Two truncated calls. Builds added 3,395,246 input and 52,813 output tokens. All p95 values use nearest rank.

| Burr-58 | Progress | Unscorable | Mean / p95 s | Input / output tokens |
| --- | --- | --- | --- | --- |
| `coding_agent_27b` | 58/58 (100%) | 15 | 94.23 / 242.44 | 12,185,222 / 156,205 |
| `ogda_27b` | 58/58 (100%) | 1 | 241.49 / 718.04 | 17,201,138 / 688,211 |
| `evo_coldstart_27b` | 58/58 (100%) | 15 | 176.71 / 352.65 | 6,763,985 / 542,229 |

| Burr split | Scorable / finished | MappingBased F1 C/R/A | NameBased F1 C/R/A |
| --- | --- | --- | --- |
| Coding agent · real-world | 1/4 | 0.1818 / 0.1000 / 0.1296 | 0.1364 / 0.0000 / 0.0769 |
| Coding agent · micro | 42/54 | 0.6844 / 0.5137 / 0.6060 | 0.7112 / 0.3954 / 0.5208 |
| OGDA · real-world | 3/4 | 0.2024 / 0.1472 / 0.1500 | 0.2944 / 0.0000 / 0.0842 |
| OGDA · micro | 54/54 | 0.7753 / 0.5617 / 0.8207 | 0.8848 / 0.3819 / 0.7135 |
| Evo · real-world | 2/4 | 0.1681 / 0.0516 / 0.0847 | 0.1909 / 0.0000 / 0.0395 |
| Evo · micro | 41/54 | 0.5233 / 0.3843 / 0.6566 | 0.6420 / 0.1852 / 0.5276 |

All 169 replays and five missing or unusable mappings matched the [final results](../full_runs/burr_full58/burr_suite_summary.json). All 31 unscorable cases counted as zero. The coding agent exceeded the context limit on NPD. No worker exceptions or timeouts.

- The [shared LB on 18188](cycle12_audit.json) logged 99/580 backend errors (17.07%) during 13:18:51–14:18:51, then 3/369 (0.81%). Since the pre-call sample, 75 succeeded and 1 failed. 0/4 backends cooling, 4 requests in flight. 4 workers active. `/data/workspace` has 248.60 GiB free (94% used), down 0.77 GiB in the last full hour. No disk errors.
- Codex pre-call at 2026-12-14T14:52:06+08:00 was `{"used_pct": 35, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

## 2026-12-14T16:07:29+08:00 · Cycle 13

**1,073/1,271 (84.42%) recorded, up 6 since Cycle 12.** [DABstep](stage1_dabstep200.log) and [Burr](stage2_burr58.log) are complete. [OB](stage3_ob_t1.log) is at 99/297 (33.33%). The [queue](queue.log) and hourly supervisor are running. No stall or missing records detected. No harness changes or restart. [36 tests passed](pytest_cycle13.log).

| OB-99 | Recorded | OK | S / M / O / Objective | Mean / p95 s | Reported input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 99/99 (100%) | 46 | 0.230 / 0.239 / 0.167 / 0.212 | 1231.05 / 1800.60 | 163,828,945 / 1,694,097 |
| `ogda_27b` | 0/99 (0%) | — | In progress | — | — |
| `evo_coldstart_27b` | 0/99 (0%) | — | Pending | — | — |

- The coding agent’s [official 11 metrics](cycle13_ob_11metrics.csv) matched a fresh run of `score_report_11metrics.py` on all 99 units. Adding KramaBench to the equally weighted average lowered Objective from 0.314 to 0.212. Scores by dataset were BI-Bench 83/83 (0.251), FDABench 10/10 (0.378), KramaBench 6/6 (0.007). All 46 accepted bundles passed validation, including `194321012` after a late context error.
- The 53 zeroes comprise 26 audit rejections, 18 timeout statuses, 5 context overflows with no output and 4 format errors. The launcher returned 0 on 39 nonzero agent exits, including 16 context overflows and 23 timeouts. Five timeouts also failed audit. Final token counts cover 76/99. Timeout traces add at least 60,750,787 input and 10,666 output tokens.
- The running harness predates the [resume fix](cycle10_ob_context.patch). Its 31 flagged errors include the 26 audit rejections and 5 no-output cases. The queue should retry OB automatically after Evo. Offline resume retained 99/99 with identical metrics and no model calls. All 11 YAML errors reproduced on rejected outputs.
- All 4 OGDA workers advanced via the local Qwen LB on 18188. Their 85 logged calls used 2,137,879 input and 88,821 output tokens, with mean / p95 of 31.72 / 98.18 s per call. No worker failures or timeouts observed in these active runs.

| DABstep Open-200 | Progress | Official | audited_ext | Turn limit | Tool errors/calls | Mean / p95 s | Solver input / output tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38.00%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28.00%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41.00%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 200/200 (100%) | 55/200 (27.50%) | 57/200 (28.50%) | 116 | 84/2,410 | 34.03 / 76.62 | 16,177,772 / 238,541 |

All 800 regrades matched the [final results](../full_runs/dabstep_open200/eval_open200/dabstep_eval_summary.json). No failures, timeouts or blanks. Two truncated calls. Builds added 3,395,246 input and 52,813 output tokens. All p95 values use nearest rank.

| Burr-58 | Progress | Unscorable | Mean / p95 s | Input / output tokens |
| --- | --- | --- | --- | --- |
| `coding_agent_27b` | 58/58 (100%) | 15 | 94.23 / 242.44 | 12,185,222 / 156,205 |
| `ogda_27b` | 58/58 (100%) | 1 | 241.49 / 718.04 | 17,201,138 / 688,211 |
| `evo_coldstart_27b` | 58/58 (100%) | 15 | 176.71 / 352.65 | 6,763,985 / 542,229 |

| Burr split | Scorable / finished | MappingBased F1 C/R/A | NameBased F1 C/R/A |
| --- | --- | --- | --- |
| Coding agent · real-world | 1/4 | 0.1818 / 0.1000 / 0.1296 | 0.1364 / 0.0000 / 0.0769 |
| Coding agent · micro | 42/54 | 0.6844 / 0.5137 / 0.6060 | 0.7112 / 0.3954 / 0.5208 |
| OGDA · real-world | 3/4 | 0.2024 / 0.1472 / 0.1500 | 0.2944 / 0.0000 / 0.0842 |
| OGDA · micro | 54/54 | 0.7753 / 0.5617 / 0.8207 | 0.8848 / 0.3819 / 0.7135 |
| Evo · real-world | 2/4 | 0.1681 / 0.0516 / 0.0847 | 0.1909 / 0.0000 / 0.0395 |
| Evo · micro | 41/54 | 0.5233 / 0.3843 / 0.6566 | 0.6420 / 0.1852 / 0.5276 |

169 replays and five missing or unusable mappings matched the [final results](../full_runs/burr_full58/burr_suite_summary.json). All 31 unscorable cases counted as zero. One agent exit was nonzero when NPD exceeded the context limit. No worker exceptions or timeouts.

- [Shared LB errors](cycle13_audit.json) were 6/482 (1.24%) during 14:18:51–15:18:51, spiked to 76/169 (44.97%) through 15:59:23, then eased to 3/68 (4.41%). The coding agent logged 184 HTTP 500 retries, 160 on context-overflow units, including 20 on `astronomy` and `legal` since Cycle 12. The LB counters do not isolate this queue. 0/4 backends cooling, 3 requests in flight.
- `/data/workspace` has 247.44 GiB free (94% used), down 1.39 GiB between hourly samples. No disk errors. Codex pre-call at 2026-12-14T15:59:23+08:00 was `{"used_pct": 35, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

## 2026-12-14T17:13:18+08:00 · Cycle 14

**1,090/1,271 (85.76%) recorded, up 17 since Cycle 13.** [OB](stage3_ob_t1.log) is at 116/297 (39.06%). [DABstep](stage1_dabstep200.log) and [Burr](stage2_burr58.log) are complete. The [queue](queue.log) and hourly supervisor are running. All OB log entries matched saved records. No stall detected. No harness changes or restart. [36 tests passed](pytest_cycle14.log).

| OB-99 | Progress | OK | S / M / O / Objective | Mean / p95 s | Reported input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 99/99 (100%) | 46 | 0.230 / 0.239 / 0.167 / 0.212 | 1231.05 / 1800.60 | 163,828,945 / 1,694,097 |
| `ogda_27b` | 17/99 (17.17%) | 12 | 0.227 / 0.317 / 0.038 / 0.194 | 904.71 / 1569.00 | 14,281,630 / 490,972 |
| `evo_coldstart_27b` | 0/99 (0%) | — | Pending | — | — |

- [Official 11 metrics](cycle14_ob_11metrics.csv) from `score_report_11metrics.py` matched independent calculations. OGDA’s provisional score covers only 17 BI-Bench units. Of 12 units that reached the 1M-token limit, 5 lacked the semantic model and mapping and scored zero. Four of those five saved only the ontology file. All 12 accepted bundles validated. 0 timeouts and 0 launcher errors.
- Coding agent had 26 audit rejections, 18 timeout statuses, 5 context failures without output and 4 format errors. The launcher returned success on 39 nonzero agent exits (16 context errors and 23 timeouts, including 5 audit rejections). All 46 accepted bundles validated. Final usage covers 76/99. Timeout traces add at least 60,750,787 / 10,666 tokens.
- The running harness counts 26 rejections and 5 context failures as 31 errors. The queue is configured to retry OB after Evo. An offline resume with the [existing fix](cycle10_ob_context.patch) retained 99/99 with zero generation calls.

| DABstep Open-200 | Progress | Official | audited_ext | Turn limits | Tool errors/calls | Mean / p95 s | Solver input / output tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 200/200 (100%) | 55/200 (27.50%) | 57/200 (28.50%) | 116 | 84/2,410 | 34.03 / 76.62 | 16,177,772 / 238,541 |

All 800 regrades matched. Zero failed tasks, blanks or timeouts. Two truncated calls. Builds added 3,395,246 / 52,813 tokens. All p95 values use nearest rank.

| Burr-58 | Progress | Unscorable | Mean / p95 s | Input / output tokens |
| --- | --- | --- | --- | --- |
| `coding_agent_27b` | 58/58 (100%) | 15 | 94.23 / 242.44 | 12,185,222 / 156,205 |
| `ogda_27b` | 58/58 (100%) | 1 | 241.49 / 718.04 | 17,201,138 / 688,211 |
| `evo_coldstart_27b` | 58/58 (100%) | 15 | 176.71 / 352.65 | 6,763,985 / 542,229 |

| Burr split | Scorable | MappingBased F1 C/R/A | NameBased F1 C/R/A |
| --- | --- | --- | --- |
| Coding agent · real-world | 1/4 | 0.1818 / 0.1000 / 0.1296 | 0.1364 / 0.0000 / 0.0769 |
| Coding agent · micro | 42/54 | 0.6844 / 0.5137 / 0.6060 | 0.7112 / 0.3954 / 0.5208 |
| OGDA · real-world | 3/4 | 0.2024 / 0.1472 / 0.1500 | 0.2944 / 0.0000 / 0.0842 |
| OGDA · micro | 54/54 | 0.7753 / 0.5617 / 0.8207 | 0.8848 / 0.3819 / 0.7135 |
| Evo · real-world | 2/4 | 0.1681 / 0.0516 / 0.0847 | 0.1909 / 0.0000 / 0.0395 |
| Evo · micro | 41/54 | 0.5233 / 0.3843 / 0.6566 | 0.6420 / 0.1852 / 0.5276 |

All 169 replays and 5 checks of missing or unusable mappings matched the saved scores. All 31 unscorable cases counted as zero. One nonzero agent exit on NPD (context limit). Zero worker exceptions or timeouts.

- [Shared LB](cycle14_audit.json) errors since 16:07:29 were 1/667 (0.15%), including 0/23 (0.00%) during this check. 4 in flight, 0/4 cooling. All four original workers advanced or finished through local Qwen on 18188. The oldest active log update was 281 s ago (480 s call limit). 61 calls on active units used 1,610,286 / 84,983 tokens, mean / p95 43.53 / 153.37 s.
- Workspace free space is 246.02 GiB (94% used, -1.42 GiB since Cycle 13). No disk errors in the four logs. Codex pre-call at 2026-12-14T17:07:42+08:00 was `{"used_pct": 35, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

## 2026-12-14T18:19:27+08:00 · Cycle 15

**1,117/1,271 (87.88%) recorded, up 27 since Cycle 14.** [OB](stage3_ob_t1.log) has 143/297 (48.15%). [DABstep](stage1_dabstep200.log) and [Burr](stage2_burr58.log) are complete. The [queue](queue.log) resumed at 17:49 with 12 workers and retained 99 coding agent and 25 OGDA results. The hourly supervisor is live. No stall, restart or harness edit this cycle. [36 tests passed](pytest_cycle15.log).

| OB-99 | Progress | OK | S / M / O / Objective | Mean / p95 s | Reported input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 99/99 (100%) | 46 | 0.230 / 0.239 / 0.167 / 0.212 | 1231.05 / 1800.60 | 163,828,945 / 1,694,097 |
| `ogda_27b` | 44/99 (44.44%) | 31 | 0.275 / 0.414 / 0.077 / 0.256 | 914.95 / 1467.70 | 35,815,835 / 1,198,433 |
| `evo_coldstart_27b` | 0/99 (0%) | — | Pending | — | — |

- [Official 11 metrics](cycle15_ob_11metrics.csv) from `score_report_11metrics.py` matched independent calculations. All 77 accepted bundles validated. OGDA is provisional on 44 BI-Bench units, including zeros for 10 incomplete outputs at the 1M-token budget, one 1,800 s timeout and two failures.
- Both failures were `BrokenPipeError` during OGDA sandbox cleanup. An offline resume selected only 147354242 and 148631860 for the queue’s retry after Evo. The three runs missing final usage logged another 1,082,933 / 90,870 tokens. The totals exclude four interrupted attempts archived at restart (95 logged calls).
- Coding agent had 26 audit rejections, 18 timeout statuses, 5 context failures without output and 4 format errors. The launcher returned success on 39 nonzero agent exits (16 context errors and 23 timeouts, including 5 audit rejections). Timeout traces add at least 60,750,787 / 10,666 tokens to the 76 final usage reports. Resume confirmed zero pending coding agent errors.

| DABstep Open-200 | Progress | Official | audited_ext | Turn limits | Tool errors/calls | Mean / p95 s | Solver input / output tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 200/200 (100%) | 55/200 (27.50%) | 57/200 (28.50%) | 116 | 84/2,410 | 34.03 / 76.62 | 16,177,772 / 238,541 |

All 800 regrades matched. Zero failed tasks, blanks or timeouts. Two truncated calls. Builds added 3,395,246 / 52,813 tokens. All p95 values use nearest rank.

| Burr-58 | Progress | Unscorable | Mean / p95 s | Input / output tokens |
| --- | --- | --- | --- | --- |
| `coding_agent_27b` | 58/58 (100%) | 15 | 94.23 / 242.44 | 12,185,222 / 156,205 |
| `ogda_27b` | 58/58 (100%) | 1 | 241.49 / 718.04 | 17,201,138 / 688,211 |
| `evo_coldstart_27b` | 58/58 (100%) | 15 | 176.71 / 352.65 | 6,763,985 / 542,229 |

| Burr split | Scorable | MappingBased F1 C/R/A | NameBased F1 C/R/A |
| --- | --- | --- | --- |
| Coding agent · real-world | 1/4 | 0.1818 / 0.1000 / 0.1296 | 0.1364 / 0.0000 / 0.0769 |
| Coding agent · micro | 42/54 | 0.6844 / 0.5137 / 0.6060 | 0.7112 / 0.3954 / 0.5208 |
| OGDA · real-world | 3/4 | 0.2024 / 0.1472 / 0.1500 | 0.2944 / 0.0000 / 0.0842 |
| OGDA · micro | 54/54 | 0.7753 / 0.5617 / 0.8207 | 0.8848 / 0.3819 / 0.7135 |
| Evo · real-world | 2/4 | 0.1681 / 0.0516 / 0.0847 | 0.1909 / 0.0000 / 0.0395 |
| Evo · micro | 41/54 | 0.5233 / 0.3843 / 0.6566 | 0.6420 / 0.1852 / 0.5276 |

All 169 replays and 5 checks of missing or unusable mappings matched the saved scores. All 31 unscorable cases counted as zero. One nonzero agent exit on NPD (context limit). Zero worker exceptions or timeouts.

- [Audit](cycle15_audit.json) matched every OB log entry to a saved result. All 12 initial workers advanced or finished. The shared Qwen load balancer on 18188 logged 15/1365 (1.10%) errors since 17:13:18 and 0/170 (0.00%) since the pre-call check. 11 in flight, 0/4 cooling. Active units logged 218 calls, 4,542,433 / 181,620 tokens and mean / p95 latency of 22.37 / 74.77 s.
- Workspace has 244.26 GiB free (94% used, -1.76 GiB since Cycle 14). No disk errors in the four logs. Codex pre-call at 2026-12-14T18:13:49+08:00 was `{"used_pct": 36, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

## 2026-12-14T19:26:05+08:00 · Cycle 16

**1,153/1,271 (90.72%) recorded, up 36 since Cycle 15.** [OB](stage3_ob_t1.log) has 179/297 (60.27%). [DABstep](stage1_dabstep200.log) and [Burr](stage2_burr58.log) are complete. The [queue](queue.log) and hourly supervisor are live. No stall, restart or harness change this cycle. [36 tests passed](pytest_cycle16.log).

| OB-99 | Progress | OK | S / M / O / Objective | Mean / p95 s | Reported input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 99/99 (100%) | 46 | 0.230 / 0.239 / 0.167 / 0.212 | 1231.05 / 1800.60 | 163,828,945 / 1,694,097 |
| `ogda_27b` | 80/99 (80.81%) | 55 | 0.243 / 0.368 / 0.065 / 0.225 | 1089.17 / 1683.80 | 67,565,316 / 2,274,893 |
| `evo_coldstart_27b` | 0/99 (0%) | — | Pending | — | — |

- [Official 11 metrics](cycle16_ob_11metrics.csv) from `score_report_11metrics.py` matched independent calculations. All 101 accepted bundles validated. OGDA is provisional (80 BI-Bench units). Non-OK results count as zero. Dataset means have equal weight.
- OGDA had 19 missing bundles at the 1M-token limit, 3 timeouts at 1,800 s and 3 failures. Each failure raised `BrokenPipeError` closing sandbox stdin after 20 calls. An offline resume check selected only 147354242, 148631860, 195439535-1 for retry after Evo. The 6 runs missing usage logged another 2,952,435 / 209,913 tokens. Four interrupted attempts are excluded.
- Coding agent had 26 audit rejections, 18 timeout statuses, 5 context failures without output and 4 format errors. The launcher returned success on 39 nonzero agent exits (16 context errors and 23 timeouts, 5 of them audit rejections). Timeout traces add at least 60,750,787 / 10,666 tokens to 76 final usage reports. No coding agent retries pending.

| DABstep Open-200 | Progress | Official | audited_ext | Turn limits | Tool errors/calls | Mean / p95 s | Solver input / output tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 200/200 (100%) | 55/200 (27.50%) | 57/200 (28.50%) | 116 | 84/2,410 | 34.03 / 76.62 | 16,177,772 / 238,541 |

All 800 regrades and 40 progress checkpoints matched. Zero failed tasks, blanks or timeouts. Two truncated calls. Builds added 3,395,246 / 52,813 tokens. All p95 values use nearest rank.

| Burr-58 | Progress | Unscorable | Mean / p95 s | Input / output tokens |
| --- | --- | --- | --- | --- |
| `coding_agent_27b` | 58/58 (100%) | 15 | 94.23 / 242.44 | 12,185,222 / 156,205 |
| `ogda_27b` | 58/58 (100%) | 1 | 241.49 / 718.04 | 17,201,138 / 688,211 |
| `evo_coldstart_27b` | 58/58 (100%) | 15 | 176.71 / 352.65 | 6,763,985 / 542,229 |

| Burr split | Scorable | MappingBased F1 C/R/A | NameBased F1 C/R/A |
| --- | --- | --- | --- |
| Coding agent · real-world | 1/4 | 0.1818 / 0.1000 / 0.1296 | 0.1364 / 0.0000 / 0.0769 |
| Coding agent · micro | 42/54 | 0.6844 / 0.5137 / 0.6060 | 0.7112 / 0.3954 / 0.5208 |
| OGDA · real-world | 3/4 | 0.2024 / 0.1472 / 0.1500 | 0.2944 / 0.0000 / 0.0842 |
| OGDA · micro | 54/54 | 0.7753 / 0.5617 / 0.8207 | 0.8848 / 0.3819 / 0.7135 |
| Evo · real-world | 2/4 | 0.1681 / 0.0516 / 0.0847 | 0.1909 / 0.0000 / 0.0395 |
| Evo · micro | 41/54 | 0.5233 / 0.3843 / 0.6566 | 0.6420 / 0.1852 / 0.5276 |

All 174 log statuses matched. Replaying 169 mappings and checking 5 missing or unusable ones reproduced the scores. All 31 unscorable cases counted as zero. One nonzero agent exit on NPD (context limit). Zero worker exceptions or timeouts.

- [Audit](cycle16_audit.json) matched all 179 OB log entries. All 12 initial workers advanced or finished. All four Qwen backends served requests. The shared load balancer on 18188 recorded 3/1555 (0.19%) errors since 18:19:27 and 0/168 (0.00%) since pre-call. 11 in flight, 0/4 cooling. Active units logged 218 calls, 3,672,485 / 161,739 tokens and mean / p95 latency of 28.02 / 108.19 s.
- Workspace has 242.61 GiB free (94% used, -1.65 GiB since Cycle 15). No disk errors in the four logs. Codex pre-call at 2026-12-14T19:19:42+08:00 was `{"used_pct": 36, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap.

## 2026-12-14T20:46:49+08:00 · Cycle 17

**1,203/1,271 (94.65%) recorded, up 50 since Cycle 16.** [OB](stage3_ob_t1.log) has 229/297 (77.10%). [DABstep](stage1_dabstep200.log) and [Burr](stage2_burr58.log) are complete. The [queue](queue.log) is running OB attempt 1. No stall, restart or code fix this cycle. [36 tests passed](pytest_cycle17.log).

| OB-99 | Progress | OK | S / M / O / Objective | Mean / p95 s | Reported input / output tokens |
| --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 99/99 (100%) | 46 | 0.230 / 0.239 / 0.167 / 0.212 | 1231.05 / 1800.60 | 163,828,945 / 1,694,097 |
| `ogda_27b` | 99/99 (100%) | 72 | 0.218 / 0.332 / 0.061 / 0.204 | 1126.44 / 1709.20 | 84,806,561 / 2,877,202 |
| `evo_coldstart_27b` | 31/99 (31.31%) | 31 | 0.446 / 0.339 / 0.056 / 0.280 | 534.28 / 862.51 | 5,322,450 / 378,952 |

- [Official 11 metrics](cycle17_ob_11metrics.csv) from `score_report_11metrics.py` matched independent calculations. All 198 coding-agent and OGDA unit scores matched. Dataset means have equal weight. All 149 accepted bundles validated. **Evo is provisional** on 31 BI-Bench units, with 433 call attempts, 0 call errors, 0 unit timeouts and 0 other failures.
- **OGDA is provisional** pending three retries. There were 21 missing bundles at the 1M-token budget, 3 timeouts at 1,800 s and 3 `BrokenPipeError` failures during sandbox cleanup. An offline resume retained 96 and selected only 147354242, 148631860, 195439535-1 for retry after Evo. Six runs without final usage logged 2,952,435 / 209,913 tokens in traces.
- Coding agent had 26 audit rejections, 18 timeout statuses, 5 context-limit runs without output and 4 format errors. The launcher returned success for 39 nonzero agent exits, including 16 context errors and 23 timeouts (5 also rejected by audit). Unit 194321012 had a valid bundle despite a context error. Timeout traces add at least 60,750,787 / 10,666 tokens to the 76 final usage reports.

| DABstep Open-200 | Progress | Official | audited_ext | Turn limits | Tool errors/calls | Mean / p95 s | Solver input / output tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `coding_agent_27b` | 200/200 (100%) | 76/200 (38%) | 75/200 (37.50%) | 107 | 64/2,252 | 35.88 / 75.09 | 14,058,636 / 259,798 |
| `ogda_27b` | 200/200 (100%) | 56/200 (28%) | 55/200 (27.50%) | 110 | 87/2,321 | 36.34 / 82.22 | 14,665,082 / 263,246 |
| `evo_coldstart_27b` | 200/200 (100%) | 82/200 (41%) | 83/200 (41.50%) | 93 | 38/1,972 | 51.45 / 123.12 | 20,315,362 / 374,344 |
| `direct_py` | 200/200 (100%) | 55/200 (27.50%) | 57/200 (28.50%) | 116 | 84/2,410 | 34.03 / 76.62 | 16,177,772 / 238,541 |

All 800 regrades and 40 progress checkpoints matched. Zero failed tasks, blanks or timeouts. Two truncated calls. Builds added 3,395,246 / 52,813 tokens. All p95 values use nearest rank.

| Burr-58 | Progress | Unscorable | Mean / p95 s | Input / output tokens |
| --- | --- | --- | --- | --- |
| `coding_agent_27b` | 58/58 (100%) | 15 | 94.23 / 242.44 | 12,185,222 / 156,205 |
| `ogda_27b` | 58/58 (100%) | 1 | 241.49 / 718.04 | 17,201,138 / 688,211 |
| `evo_coldstart_27b` | 58/58 (100%) | 15 | 176.71 / 352.65 | 6,763,985 / 542,229 |

| Burr split | Scorable | MappingBased F1 C/R/A | NameBased F1 C/R/A |
| --- | --- | --- | --- |
| Coding agent · real-world | 1/4 | 0.1818 / 0.1000 / 0.1296 | 0.1364 / 0.0000 / 0.0769 |
| Coding agent · micro | 42/54 | 0.6844 / 0.5137 / 0.6060 | 0.7112 / 0.3954 / 0.5208 |
| OGDA · real-world | 3/4 | 0.2024 / 0.1472 / 0.1500 | 0.2944 / 0.0000 / 0.0842 |
| OGDA · micro | 54/54 | 0.7753 / 0.5617 / 0.8207 | 0.8848 / 0.3819 / 0.7135 |
| Evo · real-world | 2/4 | 0.1681 / 0.0516 / 0.0847 | 0.1909 / 0.0000 / 0.0395 |
| Evo · micro | 41/54 | 0.5233 / 0.3843 / 0.6566 | 0.6420 / 0.1852 / 0.5276 |

All 174 log statuses matched. Replaying 169 mappings and checking 5 missing or unusable ones reproduced the scores. All 31 unscorable cases counted as zero. One nonzero agent exit on NPD (context limit). Zero worker exceptions or timeouts.

- The [audit](cycle17_audit.json) reconciled all 229 OB statuses. All 12 initial Evo jobs advanced or finished. Active jobs logged 89 call attempts (0 errors) and 732,424 / 59,875 tokens. The Qwen load balancer on 18188 recorded 1/1233 (0.08%) errors since 19:26:05 and 1/383 (0.26%) since pre-call. 12 requests in flight across four backends, 0/4 cooling. Backend 61005 resumed serving after a brief cooldown at 20:34:56.
- Workspace free space was 240.61 GiB (94% used, -2.00 GiB since Cycle 16). No disk errors in the four logs. The 12 largest OB lakes total 3.49 GiB.
- Codex pre-call at 2026-12-14T20:26:20+08:00 was `{"used_pct": 36, "credits": "25568.2104415000", "plan": "prolite"}` with a 65% cap. Hourly polling remains active.
