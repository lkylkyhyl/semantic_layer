# Audit of S6_remaining_bf4_codexgpt

Stage cutoff `2026-12-11T03:17:19+08:00`. Four arms, **4 questions** and **2 dataset/unit clusters**.

**0/16 usable arm–question answers.** Compact minus random was +0.00 pp unpenalized, +0.00 pp adjudicated, and +0.00 pp under strict raw audit. The exact primary p-values and intervals are below.

**Manifest and ontology status gate PASS.** 0 evidence discrepancies and 0 missing or disallowed ontology statuses. Each rate uses the full manifest in each arm. [Blind manifest](/data/workspace/yanmy/ontologybench_followup/slices/ob_remaining_bf4_codexgpt.jsonl:1) · [Official scoring questions](/data/workspace/yanmy/ontologybench_followup/OntologyBench-Data/downstream/questions.jsonl:1) · [Stage seal](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/finished_at.txt:1)

## Accuracy and delivery

| Arm | Sessions observed / expected | JSON objects | Usable answers | Delivery failure | Unpenalized | Adjudicated | Strict Raw Audit | Official pass count |
|---|---:|---:|---:|---|---:|---:|---:|---:|
| none | 2/2 | 0/4 | 0/4 | 4/4 (100.00%) TRIPPED | 0/4 (0.00%) | 0/4 (0.00%) | 0/4 (0.00%) | 0/4 |
| orig | 2/2 | 0/4 | 0/4 | 4/4 (100.00%) TRIPPED | 0/4 (0.00%) | 0/4 (0.00%) | 0/4 (0.00%) | 0/4 |
| compact | 2/2 | 0/4 | 0/4 | 4/4 (100.00%) TRIPPED | 0/4 (0.00%) | 0/4 (0.00%) | 0/4 (0.00%) | 0/4 |
| compact_rand | 2/2 | 0/4 | 0/4 | 4/4 (100.00%) TRIPPED | 0/4 (0.00%) | 0/4 (0.00%) | 0/4 (0.00%) | 0/4 |

Delivery uses parseable scorer input and a non-null KramaBench answer. An empty returned table can be legitimate scorer input. The legacy JSON-object gate is visible in the JSON column. For the requested strict threshold, failure at exactly 10% trips the gate. Timeout sessions can contribute an answer already written to disk. `Official pass count` uses the scorer’s boolean `passed` before audit penalties. KramaBench can carry partial official credit in the three mean score columns. [Official scorer](/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness/eob_t2/evaluate.py:501)

| Arm | Run statuses | Ontology statuses | Raw clean sessions | Adjudicated clean sessions | Recovered records |
|---|---|---|---:|---:|---:|
| none | no_output 1, timeout 1 | none 2 | 2 | 2 | 0 |
| orig | no_output 1, timeout 1 | pred_ok 2 | 2 | 2 | 0 |
| compact | no_output 2 | pred_ok 2 | 2 | 2 | 0 |
| compact_rand | no_output 2 | pred_ok 2 | 2 | 2 | 0 |

Missing or unusable answers

- **none** `bi-bench/280113507/280113507-1` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__none/bi-bench-280113507/run.json:1)) · `bi-bench/280113507/280113507-3` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__none/bi-bench-280113507/run.json:1)) · `bi-bench/280113507/280113507-4` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__none/bi-bench-280113507/run.json:1)) · `bi-bench/514950901/514950901-2` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__none/bi-bench-514950901/run.json:1))
- **orig** `bi-bench/280113507/280113507-1` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_codex-gpt/bi-bench-280113507/run.json:1)) · `bi-bench/280113507/280113507-3` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_codex-gpt/bi-bench-280113507/run.json:1)) · `bi-bench/280113507/280113507-4` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_codex-gpt/bi-bench-280113507/run.json:1)) · `bi-bench/514950901/514950901-2` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_codex-gpt/bi-bench-514950901/run.json:1))
- **compact** `bi-bench/280113507/280113507-1` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_codex-gpt/bi-bench-280113507/run.json:1)) · `bi-bench/280113507/280113507-3` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_codex-gpt/bi-bench-280113507/run.json:1)) · `bi-bench/280113507/280113507-4` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_codex-gpt/bi-bench-280113507/run.json:1)) · `bi-bench/514950901/514950901-2` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_codex-gpt/bi-bench-514950901/run.json:1))
- **compact_rand** `bi-bench/280113507/280113507-1` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-280113507/run.json:1)) · `bi-bench/280113507/280113507-3` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-280113507/run.json:1)) · `bi-bench/280113507/280113507-4` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-280113507/run.json:1)) · `bi-bench/514950901/514950901-2` (answer file missing, [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-514950901/run.json:1))

### Delivery contribution to unpenalized differences

Cells give question count and the net score contribution in points. The jointly delivered stratum is descriptive because delivery is an outcome of the run.

| Left vs right | Both delivered | Left only | Right only | Neither |
|---|---:|---:|---:|---:|
| compact vs compact_rand | 0 (+0) | 0 (+0) | 0 (+0) | 4 (+0) |
| compact vs none | 0 (+0) | 0 (+0) | 0 (+0) | 4 (+0) |
| compact vs orig | 0 (+0) | 0 (+0) | 0 (+0) | 4 (+0) |
| orig vs none | 0 (+0) | 0 (+0) | 0 (+0) | 4 (+0) |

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
| compact vs compact_rand | Unpenalized | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| compact vs compact_rand | Adjudicated | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| compact vs compact_rand | Strict Raw Audit | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| compact vs none | Unpenalized | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| compact vs none | Adjudicated | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| compact vs none | Strict Raw Audit | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| compact vs orig | Unpenalized | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| compact vs orig | Adjudicated | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| compact vs orig | Strict Raw Audit | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| orig vs none | Unpenalized | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| orig vs none | Adjudicated | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| orig vs none | Strict Raw Audit | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| compact_rand vs none | Unpenalized | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| compact_rand vs none | Adjudicated | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| compact_rand vs none | Strict Raw Audit | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| orig vs compact_rand | Unpenalized | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| orig vs compact_rand | Adjudicated | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |
| orig vs compact_rand | Strict Raw Audit | +0.0000 | [+0.00, +0.00] | 1 (1/1) | 0/0 | 0/0 |

The primary contrast is compact vs compact_rand. Differences are left minus right and question-weighted. A sign flip exchanges the paired arms within each dataset/unit cluster, including split batches in the same cluster. The two-sided tail includes equality. Integer score sums give the exact conditional distribution. Percentile intervals resample paired whole units 50,000 times with seed 20261211 and recompute the question-weighted difference on each draw. Secondary contrasts and audit sensitivity are descriptive and unadjusted for multiplicity. Exact p-values condition on within-unit exchangeability. The overnight runner schedules arm order deterministically, and some arms have differential missing delivery. The two-unit gap runs give very coarse permutation tests and bootstrap intervals. [Reproducible calculation](/data/workspace/yanmy/ontologybench_followup/src/overnight_audit.py:96) · [Run order](/data/workspace/yanmy/ontologybench_followup/src/overnight_t2.py:69)

## Routing, tokens and latency

| Arm | Local route configured | Closed before CLI | Model-tagged / expected | Input tokens | Cache-read tokens | Output tokens | CLI calls | Session p50 / p95 s | CLI simulated USD / observed results | T2 billable USD |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| none | 1/2 | 1/2 | 0/2 | 236,576 | 0 | 0 | 10 | 316.1 / 436.1 | $0.00 / 0 | $0 |
| orig | 1/2 | 1/2 | 0/2 | 714,231 | 0 | 0 | 15 | 310.9 / 434.4 | $0.00 / 0 | $0 |
| compact | 1/2 | 1/2 | 0/2 | 0 | 0 | 0 | 0 | 236.9 / 392.6 | $0.00 / 0 | $0 |
| compact_rand | 1/2 | 1/2 | 0/2 | 0 | 0 | 0 | 0 | 246.8 / 411.4 | $0.00 / 0 | $0 |

Load balancer window has **134 of 134 expected records** across physical lines 6835–6968, with 0 malformed or non-approved backend records. There were 133 successful LB attempts and 25 distinct stage transcript model calls. Request paths {'/v1/messages': 134}. [First LB record](/data/workspace/yanmy/ontologybench_followup/logs/lb_audit.jsonl:6835) · [Last LB record](/data/workspace/yanmy/ontologybench_followup/logs/lb_audit.jsonl:6968)

| Backend | HTTP 200 | Other statuses (count) | Successful upstream p50 / p95 s |
|---|---:|---|---:|
| 61005 | 33 | — | 14.4 / 38.7 |
| 61006 | 13 | -1 (1) | 5.2 / 18.9 |
| 61007 | 40 | — | 7.5 / 26.3 |
| 61008 | 47 | — | 11.4 / 30.1 |

Settings and CLI metadata verify the local entry point for launched sessions. A fail-closed health check exits before the wrapper starts Claude. The wrapper sets a local credential and permits TCP only to port 18188 inside the agent sandbox. The LB enforces the four-port allowlist before forwarding. Windowed LB attempts include retries and can contain traffic from other local sessions because the audit log has no run ID. This establishes zero paid T2 routing for the verified runs. The Claude CLI’s simulated token-price meter is reported for comparison and does not measure billing. Model tags can be absent in runs that emit no final result. [Local endpoint](/data/workspace/yanmy/ontologybench_followup/bin/claude-qwen27b:87) · [Kernel allowlist](/data/workspace/yanmy/ontologybench_followup/bin/claude-qwen27b:109) · [Backend guard](/data/workspace/yanmy/ontologybench_followup/bin/ob_qwen_lb.py:120)

### Telemetry reconciliation

- Stored vs transcript-derived `{'input_total': (207116, 236576), 'model_calls': (9, 10)}`. Transcript mtime was +164.8s relative to metadata. [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__none/bi-bench-280113507/run.json:1) · [transcript](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__none/bi-bench-280113507/transcript.jsonl:1)
- Stored vs transcript-derived `{'input_total': (645481, 714231), 'model_calls': (14, 15)}`. Transcript mtime was +554.9s relative to metadata. [run](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_codex-gpt/bi-bench-280113507/run.json:1) · [transcript](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_codex-gpt/bi-bench-280113507/transcript.jsonl:1)

## Infrastructure incident and delivery

The four-arm attempt failed the delivery gate in every arm. The LB audit last recorded activity at 02:58:50.84 before a gap to 03:19:07.27 (+08:00). All eight first-attempt records remain in the denominator. The fixed-cohort infrastructure replay has its own run directory and score matrix. [Before the gap](/data/workspace/yanmy/ontologybench_followup/logs/lb_audit.jsonl:6968) · [After the gap](/data/workspace/yanmy/ontologybench_followup/logs/lb_audit.jsonl:6969) · [First attempt log](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/run.log:3)

| Arm | Unit | Session outcome | Evidence |
|---|---|---|---|
| none | `bi-bench-280113507` | CLI timeout with model turns | [exit record](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__none/bi-bench-280113507/cli-info.json:5) · [stderr](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__none/bi-bench-280113507/stderr.log:1) |
| none | `bi-bench-514950901` | Local health check failed before Claude CLI launch | [exit record](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__none/bi-bench-514950901/cli-info.json:5) · [stderr](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__none/bi-bench-514950901/stderr.log:1) |
| orig | `bi-bench-280113507` | CLI timeout with model turns | [exit record](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_codex-gpt/bi-bench-280113507/cli-info.json:5) · [stderr](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_codex-gpt/bi-bench-280113507/stderr.log:1) |
| orig | `bi-bench-514950901` | Local health check failed before Claude CLI launch | [exit record](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_codex-gpt/bi-bench-514950901/cli-info.json:5) · [stderr](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_codex-gpt/bi-bench-514950901/stderr.log:1) |
| compact | `bi-bench-280113507` | Local health check failed before Claude CLI launch | [exit record](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_codex-gpt/bi-bench-280113507/cli-info.json:5) · [stderr](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_codex-gpt/bi-bench-280113507/stderr.log:1) |
| compact | `bi-bench-514950901` | Claude CLI Bun startup crash, no model turns in transcript | [exit record](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_codex-gpt/bi-bench-514950901/cli-info.json:5) · [stderr](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_codex-gpt/bi-bench-514950901/stderr.log:1) |
| compact_rand | `bi-bench-280113507` | Local health check failed before Claude CLI launch | [exit record](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-280113507/cli-info.json:5) · [stderr](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-280113507/stderr.log:1) |
| compact_rand | `bi-bench-514950901` | Claude CLI Bun startup crash, no model turns in transcript | [exit record](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-514950901/cli-info.json:5) · [stderr](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-514950901/stderr.log:1) |

## Question-level score receipt

<details>
<summary>Every expected question and arm</summary>

Each cell lists Unpenalized / Adjudicated / Strict Raw Audit points and links the raw answer or the terminal record when the answer is absent.

| Question UID | None | Original | Compact | Random |
|---|---|---|---|---|
| `bi-bench/280113507/280113507-1` | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__none/bi-bench-280113507/run.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_codex-gpt/bi-bench-280113507/run.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_codex-gpt/bi-bench-280113507/run.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-280113507/run.json:1) |
| `bi-bench/280113507/280113507-3` | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__none/bi-bench-280113507/run.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_codex-gpt/bi-bench-280113507/run.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_codex-gpt/bi-bench-280113507/run.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-280113507/run.json:1) |
| `bi-bench/280113507/280113507-4` | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__none/bi-bench-280113507/run.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_codex-gpt/bi-bench-280113507/run.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_codex-gpt/bi-bench-280113507/run.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-280113507/run.json:1) |
| `bi-bench/514950901/514950901-2` | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__none/bi-bench-514950901/run.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_codex-gpt/bi-bench-514950901/run.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_codex-gpt/bi-bench-514950901/run.json:1) | [0 / 0 / 0, missing or invalid answer](/data/workspace/yanmy/ontologybench_followup/runs/overnight_s6_remaining_bf4_codexgpt/claude-qwen__pred_compact_rand_codex-gpt/bi-bench-514950901/run.json:1) |

</details>
