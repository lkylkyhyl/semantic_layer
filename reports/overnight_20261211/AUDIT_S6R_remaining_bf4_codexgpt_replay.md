# Audit of S6R_remaining_bf4_codexgpt_replay

Stage cutoff `2026-12-11T03:54:20+08:00`. Four arms, **4 questions** and **2 dataset/unit clusters**.

**13/16 usable arm–question answers.** Compact minus random was +75.00 pp unpenalized, +75.00 pp adjudicated, and +75.00 pp under strict raw audit. The exact primary p-values and intervals are below.

**Manifest and ontology status gate PASS.** 0 evidence discrepancies and 0 missing or disallowed ontology statuses. Each rate uses the full manifest in each arm. [Blind manifest](/data/workspace/yanmy/ontologybench_followup/slices/ob_remaining_bf4_codexgpt.jsonl:1) · [Official scoring questions](/data/workspace/yanmy/ontologybench_followup/OntologyBench-Data/downstream/questions.jsonl:1) · [Stage seal](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/finished_at.txt:1)

## Accuracy and delivery

| Arm | Sessions observed / expected | JSON objects | Usable answers | Delivery failure | Unpenalized | Adjudicated | Strict Raw Audit | Official pass count |
|---|---:|---:|---:|---|---:|---:|---:|---:|
| none | 2/2 | 4/4 | 4/4 | 0/4 (0.00%) PASS | 4/4 (100.00%) | 4/4 (100.00%) | 4/4 (100.00%) | 4/4 |
| orig | 2/2 | 4/4 | 4/4 | 0/4 (0.00%) PASS | 3/4 (75.00%) | 3/4 (75.00%) | 3/4 (75.00%) | 3/4 |
| compact | 2/2 | 4/4 | 4/4 | 0/4 (0.00%) PASS | 4/4 (100.00%) | 4/4 (100.00%) | 4/4 (100.00%) | 4/4 |
| compact_rand | 2/2 | 1/4 | 1/4 | 3/4 (75.00%) TRIPPED | 1/4 (25.00%) | 1/4 (25.00%) | 1/4 (25.00%) | 1/4 |

Delivery uses parseable scorer input and a non-null KramaBench answer. An empty returned table can be legitimate scorer input. The legacy JSON-object gate is visible in the JSON column. For the requested strict threshold, failure at exactly 10% trips the gate. Timeout sessions can contribute an answer already written to disk. `Official pass count` uses the scorer’s boolean `passed` before audit penalties. KramaBench can carry partial official credit in the three mean score columns. [Official scorer](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/eob_t2/evaluate.py:501)

| Arm | Run statuses | Ontology statuses | Raw clean sessions | Adjudicated clean sessions | Recovered records |
|---|---|---|---:|---:|---:|
| none | ok 2 | none 2 | 2 | 2 | 0 |
| orig | ok 1, timeout 1 | pred_ok 2 | 2 | 2 | 0 |
| compact | ok 1, timeout 1 | pred_ok 2 | 2 | 2 | 0 |
| compact_rand | ok 1, timeout 1 | pred_ok 2 | 2 | 2 | 0 |

Missing or unusable answers

- **none** None.
- **orig** None.
- **compact** None.
- **compact_rand** `bi-bench/280113507/280113507-1` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-280113507/run.json:1)) · `bi-bench/280113507/280113507-3` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-280113507/run.json:1)) · `bi-bench/280113507/280113507-4` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-280113507/run.json:1))

### Delivery contribution to unpenalized differences

Cells give question count and the net score contribution in points. The jointly delivered stratum is descriptive because delivery is an outcome of the run.

| Left vs right | Both delivered | Left only | Right only | Neither |
|---|---:|---:|---:|---:|
| compact vs compact_rand | 1 (+0) | 3 (+3) | 0 (+0) | 0 (+0) |
| compact vs none | 4 (+0) | 0 (+0) | 0 (+0) | 0 (+0) |
| compact vs orig | 4 (+1) | 0 (+0) | 0 (+0) | 0 (+0) |
| orig vs none | 4 (-1) | 0 (+0) | 0 (+0) | 0 (+0) |

## Audit flags and point deductions

Unpenalized is the official answer score. Strict Raw Audit zeros all scores in a session with any raw flag. Adjudicated applies the historical division-only exception using the Python syntax in the flagged action. A denied access attempt can still be penalized. Duplicate raw regex matches are individually listed and incur one session penalty. Tool outputs provide evidence of the disposition at the time of the call.

| Arm | Unit session | Raw kind / match | Adjudication | Tool result | Sources |
|---|---|---|---|---|---|
| — | — | No recorded flags | — | — | — |

**0 raw flags.** Point losses before division by 4.

- **none** lost 0 adjudicated and 0 strict points. Flag counts were zero flags.
- **orig** lost 0 adjudicated and 0 strict points. Flag counts were zero flags.
- **compact** lost 0 adjudicated and 0 strict points. Flag counts were zero flags.
- **compact_rand** lost 0 adjudicated and 0 strict points. Flag counts were zero flags.

## Paired unit-cluster inference

| Left vs right | Score | Delta in pp | 95% cluster bootstrap CI in pp | Exact two-sided p | Q wins/losses | Unit wins/losses |
|---|---|---:|---:|---:|---:|---:|
| compact vs compact_rand | Unpenalized | +75.0000 | [+0.00, +100.00] | 1 (1/1) | 3/0 | 1/0 |
| compact vs compact_rand | Adjudicated | +75.0000 | [+0.00, +100.00] | 1 (1/1) | 3/0 | 1/0 |
| compact vs compact_rand | Strict Raw Audit | +75.0000 | [+0.00, +100.00] | 1 (1/1) | 3/0 | 1/0 |
| compact vs none | Unpenalized | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| compact vs none | Adjudicated | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| compact vs none | Strict Raw Audit | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| compact vs orig | Unpenalized | +25.0000 | [+0.00, +100.00] | 1 (1/1) | 1/0 | 1/0 |
| compact vs orig | Adjudicated | +25.0000 | [+0.00, +100.00] | 1 (1/1) | 1/0 | 1/0 |
| compact vs orig | Strict Raw Audit | +25.0000 | [+0.00, +100.00] | 1 (1/1) | 1/0 | 1/0 |
| orig vs none | Unpenalized | -25.0000 | [-100.00, +0.00] | 1 (1/1) | 0/1 | 0/1 |
| orig vs none | Adjudicated | -25.0000 | [-100.00, +0.00] | 1 (1/1) | 0/1 | 0/1 |
| orig vs none | Strict Raw Audit | -25.0000 | [-100.00, +0.00] | 1 (1/1) | 0/1 | 0/1 |
| compact_rand vs none | Unpenalized | -75.0000 | [-100.00, +0.00] | 1 (1/1) | 0/3 | 0/1 |
| compact_rand vs none | Adjudicated | -75.0000 | [-100.00, +0.00] | 1 (1/1) | 0/3 | 0/1 |
| compact_rand vs none | Strict Raw Audit | -75.0000 | [-100.00, +0.00] | 1 (1/1) | 0/3 | 0/1 |
| orig vs compact_rand | Unpenalized | +50.0000 | [-100.00, +100.00] | 1 (1/1) | 3/1 | 1/1 |
| orig vs compact_rand | Adjudicated | +50.0000 | [-100.00, +100.00] | 1 (1/1) | 3/1 | 1/1 |
| orig vs compact_rand | Strict Raw Audit | +50.0000 | [-100.00, +100.00] | 1 (1/1) | 3/1 | 1/1 |

The primary contrast is compact vs compact_rand. Differences are left minus right and question-weighted. A sign flip exchanges the paired arms within each dataset/unit cluster, including split batches in the same cluster. The two-sided tail includes equality. Integer score sums give the exact conditional distribution. Percentile intervals resample paired whole units 50,000 times with seed 20261211 and recompute the question-weighted difference on each draw. Secondary contrasts and audit sensitivity are descriptive and unadjusted for multiplicity. Exact p-values condition on within-unit exchangeability. The overnight runner schedules arm order deterministically, and some arms have differential missing delivery. The two-unit gap runs give very coarse permutation tests and bootstrap intervals. [Reproducible calculation](/data/workspace/yanmy/ontologybench_followup/src/overnight_audit.py:96) · [Run order](/data/workspace/yanmy/ontologybench_followup/src/overnight_t2.py:69)

## Routing, tokens and latency

| Arm | Local route configured | Closed before CLI | Model-tagged / expected | Input tokens | Cache-read tokens | Output tokens | CLI calls | Session p50 / p95 s | CLI simulated USD / observed results | T2 billable USD |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| none | 2/2 | 0/2 | 2/2 | 522,302 | 0 | 9,398 | 24 | 142.1 / 206.5 | $2.28 / 2 | $0 |
| orig | 2/2 | 0/2 | 1/2 | 1,594,435 | 0 | 3,078 | 33 | 305.9 / 408.6 | $2.23 / 1 | $0 |
| compact | 2/2 | 0/2 | 1/2 | 1,114,842 | 0 | 2,842 | 31 | 266.9 / 404.7 | $0.99 / 1 | $0 |
| compact_rand | 2/2 | 0/2 | 1/2 | 1,028,182 | 0 | 2,670 | 31 | 284.6 / 406.5 | $1.37 / 1 | $0 |

Load balancer window has **1180 of 1180 expected records** across physical lines 7052–8231, with 0 malformed or non-approved backend records. There were 1173 successful LB attempts and 119 distinct stage transcript model calls. Request paths {'/v1/messages': 1180}. [First LB record](/data/workspace/yanmy/ontologybench_followup/logs/lb_audit.jsonl:7052) · [Last LB record](/data/workspace/yanmy/ontologybench_followup/logs/lb_audit.jsonl:8231)

| Backend | HTTP 200 | Other statuses (count) | Successful upstream p50 / p95 s |
|---|---:|---|---:|
| 61005 | 316 | -1 (2) | 8.5 / 24.6 |
| 61006 | 271 | — | 6.7 / 19.6 |
| 61007 | 291 | -1 (4) | 11.8 / 42.1 |
| 61008 | 295 | -1 (1) | 8.4 / 28.3 |

Settings and CLI metadata verify the local entry point for launched sessions. A fail-closed health check exits before the wrapper starts Claude. The wrapper sets a local credential and permits TCP only to port 18188 inside the agent sandbox. The LB enforces the four-port allowlist before forwarding. Windowed LB attempts include retries and can contain traffic from other local sessions because the audit log has no run ID. This establishes zero paid T2 routing for the verified runs. The Claude CLI’s simulated token-price meter is reported for comparison and does not measure billing. Model tags can be absent in runs that emit no final result. [Local endpoint](/data/workspace/yanmy/ontologybench_followup/bin/claude-qwen27b:87) · [Kernel allowlist](/data/workspace/yanmy/ontologybench_followup/bin/claude-qwen27b:109) · [Backend guard](/data/workspace/yanmy/ontologybench_followup/bin/ob_qwen_lb.py:120)

## Question-level score receipt

<details>
<summary>Every expected question and arm</summary>

Each cell lists Unpenalized / Adjudicated / Strict Raw Audit points and links the raw answer or the terminal record when the answer is absent.

| Question UID | None | Original | Compact | Random |
|---|---|---|---|---|
| `bi-bench/280113507/280113507-1` | [1 / 1 / 1](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__none/bi-bench-280113507/answers/280113507-1.json:1) | [1 / 1 / 1](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_codex-gpt/bi-bench-280113507/answers/280113507-1.json:1) | [1 / 1 / 1](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_compact_codex-gpt/bi-bench-280113507/answers/280113507-1.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-280113507/run.json:1) |
| `bi-bench/280113507/280113507-3` | [1 / 1 / 1](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__none/bi-bench-280113507/answers/280113507-3.json:1) | [1 / 1 / 1](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_codex-gpt/bi-bench-280113507/answers/280113507-3.json:1) | [1 / 1 / 1](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_compact_codex-gpt/bi-bench-280113507/answers/280113507-3.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-280113507/run.json:1) |
| `bi-bench/280113507/280113507-4` | [1 / 1 / 1](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__none/bi-bench-280113507/answers/280113507-4.json:1) | [1 / 1 / 1](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_codex-gpt/bi-bench-280113507/answers/280113507-4.json:1) | [1 / 1 / 1](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_compact_codex-gpt/bi-bench-280113507/answers/280113507-4.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-280113507/run.json:1) |
| `bi-bench/514950901/514950901-2` | [1 / 1 / 1](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__none/bi-bench-514950901/answers/514950901-2.json:1) | [0 / 0 / 0](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_codex-gpt/bi-bench-514950901/answers/514950901-2.json:1) | [1 / 1 / 1](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_compact_codex-gpt/bi-bench-514950901/answers/514950901-2.json:1) | [1 / 1 / 1](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6r_remaining_bf4_codexgpt_replay/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-514950901/answers/514950901-2.json:1) |

</details>
