# OntologyBench and DABstep overnight summary

Updated `2026-12-11T10:47:38+08:00` (+08:00 local time).

## Executive summary

**PIVOT for Step 3.** Keep frontier verification reserved. The current priority is reliable delivery and replication of the compact-versus-random comparison on the free four-port solver.

On 74 prospective BI questions, compact vs random gave -1.35 pp [-11.76, +8.75], p=1 unpenalized and +2.70 pp [-13.89, +19.18], p=0.8792 after adjudication. The delivery gate tripped for orig (8/74), compact_rand (8/74). [Prospective audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S1_prospective_bi74_codexgpt.md:1)

On the same 74 BI questions with the DeepSeek builder, compact vs random gave -5.41 pp [-18.57, +8.33], p=0.5732 before audit and +0.00 pp [-11.25, +11.29], p=1 after adjudication. Compact was -3 raw points on the 66 jointly delivered questions. Audit deductions shifted the comparison +4 points. Every arm passed the delivery gate. [DeepSeek BI audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S3_prospective_bi74_codexdeepseek.md:1) · [DeepSeek BI trajectories](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S3_prospective_bi74_codexdeepseek.md:1)

On 102 unseen FDA questions, compact vs random was -1.96 pp [-15.79, +13.10], p=0.8984 unpenalized and +8.82 pp [-8.79, +28.40], p=0.418 adjudicated. The two arms were +0 raw points apart on 89 jointly delivered questions. Audit deductions shifted the full comparison +11 points. Every arm passed the delivery gate, with at most 8/102 unusable answers. [FDA audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S2_unseen_fda102_codexgpt.md:1) · [FDA trajectories](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S2_unseen_fda102_codexgpt.md:1)

The DeepSeek FDA run delivered 400/408 answers. Compact vs random was -6.86 pp [-14.29, +5.83], p=0.3359 unpenalized and +11.76 pp [-1.71, +25.00], p=0.1914 adjudicated. The audit shifted the contrast by +19 points. [DeepSeek FDA audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S4_unseen_fda102_codexdeepseek.md:1) · [DeepSeek FDA trajectories](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S4_unseen_fda102_codexdeepseek.md:1)
The 32-question pilot gave +9.38 pp [-6.67, +24.24], p=0.4531 before audit and +28.12 pp [+6.90, +47.06], p=0.0332 after adjudication. [Pilot audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_PILOT_bf32_codexgpt.md:1)

The four-question BI gap delivered **0/16 answers** on its first attempt. Launcher failures and timeouts affected all four arms during a local service incident. The fixed-cohort one-worker replay has separate records. [Gap audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S6_remaining_bf4_codexgpt.md:1)

## Queue and coverage

The main queue is **running**. Current LB sample shows 61005 1 in flight, 61006 3 in flight, 61007 1 in flight, 61008 1 in flight. [Queue log](/data/workspace/yanmy/ontologybench_followup/overnight_reports/queue.log:1) · [Utilization checks](/data/workspace/yanmy/ontologybench_followup/overnight_reports/PROGRESS_LOG.md:1)

Supervisor’s last quota reading was 12% at `2026-12-11T10:30:00+08:00` against a 35% cap. [Quota sample](/data/workspace/yanmy/ontologybench_followup/overnight_reports/supervisor.log:124843)

| Stage | Manifest | Terminal records | Status |
|---|---:|---:|---|
| PILOT_bf32_codexgpt | 32 | 104 | Sealed and audited. [Audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_PILOT_bf32_codexgpt.md:1) · [Trajectories](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_PILOT_bf32_codexgpt.md:1) |
| S1_prospective_bi74_codexgpt | 74 | 248 | Delivery gate tripped. [Audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S1_prospective_bi74_codexgpt.md:1) · [Trajectories](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S1_prospective_bi74_codexgpt.md:1) |
| S2_unseen_fda102_codexgpt | 102 | 120 | Sealed and audited. [Audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S2_unseen_fda102_codexgpt.md:1) · [Trajectories](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S2_unseen_fda102_codexgpt.md:1) |
| S3_prospective_bi74_codexdeepseek | 74 | 248 | Sealed and audited. [Audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S3_prospective_bi74_codexdeepseek.md:1) · [Trajectories](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S3_prospective_bi74_codexdeepseek.md:1) |
| S4_unseen_fda102_codexdeepseek | 102 | 120 | Sealed and audited. [Audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S4_unseen_fda102_codexdeepseek.md:1) · [Trajectories](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S4_unseen_fda102_codexdeepseek.md:1) |
| S5_full_krama99_codexgpt | 99 | 157 | Unsealed |
| S6_remaining_bf4_codexgpt | 4 | 8 | Delivery gate tripped. [Audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S6_remaining_bf4_codexgpt.md:1) · [Trajectories](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S6_remaining_bf4_codexgpt.md:1) |
| S6R_remaining_bf4_codexgpt_replay | 4 | 8 | Delivery gate tripped. [Audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S6R_remaining_bf4_codexgpt_replay.md:1) · [Trajectories](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S6R_remaining_bf4_codexgpt_replay.md:1) |
| S7_remaining_bf36_codexdeepseek | 36 | 0 | Queued |
| S8_full_krama99_codexdeepseek | 99 | 0 | Queued |

Stage 1 resumed with 96 metadata records reconstructed from completed raw artifacts. Six interrupted working directories were archived during the handoff. The queue retains the original LB window. The first minute of post-restart sampling had six active requests throughout, with port 61007 idle in 11 of 12 samples. S6 used two spare workers before the observed service incident. S6R used one. [Stage 1 recovery](/data/workspace/yanmy/ontologybench_followup/overnight_reports/s1_uid_incident_handoff.log:1) · [Utilization samples](/data/workspace/yanmy/ontologybench_followup/overnight_reports/lb_health_samples.jsonl:1) · [Traffic resumes](/data/workspace/yanmy/ontologybench_followup/logs/lb_audit.jsonl:6969)

The BI/FDA manifest has 212 questions, split into 94 BI and 118 FDA. The GPT builder’s pilot 32, prospective BI 74, and unseen FDA 102 total 208. The four missing cases come from two pilot BI units. The DeepSeek builder needs the 36-question gap after the 176 matched prospective question IDs. The FDA extension uses new questions from the same FDA units as the pilot. BI-74 is the separate-unit prospective test. [Full manifest](/data/workspace/yanmy/ontologybench_followup/slices/ob_full_bf212.jsonl:1) · [GPT gap](/data/workspace/yanmy/ontologybench_followup/slices/ob_remaining_bf4_codexgpt.jsonl:1) · [DeepSeek gap](/data/workspace/yanmy/ontologybench_followup/slices/ob_remaining_bf36_codexdeepseek.jsonl:1)

## Paired results by stage

| Stage | N | Compact U / A / S | Random U / A / S | Unpenalized compact vs random | Adjudicated compact vs random |
|---|---:|---|---|---|---|
| PILOT_bf32_codexgpt | 32 | 21 / 21 / 21 | 18 / 12 / 12 | +9.38 pp [-6.67, +24.24], p=0.4531 | +28.12 pp [+6.90, +47.06], p=0.0332. [Audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_PILOT_bf32_codexgpt.md:1) |
| S1_prospective_bi74_codexgpt | 74 | 52 / 43 / 43 | 53 / 41 / 41 | -1.35 pp [-11.76, +8.75], p=1 | +2.70 pp [-13.89, +19.18], p=0.8792. [Audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S1_prospective_bi74_codexgpt.md:1) |
| S2_unseen_fda102_codexgpt | 102 | 64 / 60 / 60 | 66 / 51 / 51 | -1.96 pp [-15.79, +13.10], p=0.8984 | +8.82 pp [-8.79, +28.40], p=0.418. [Audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S2_unseen_fda102_codexgpt.md:1) |
| S3_prospective_bi74_codexdeepseek | 74 | 48 / 43 / 43 | 52 / 43 / 43 | -5.41 pp [-18.57, +8.33], p=0.5732 | +0.00 pp [-11.25, +11.29], p=1. [Audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S3_prospective_bi74_codexdeepseek.md:1) |
| S4_unseen_fda102_codexdeepseek | 102 | 60 / 56 / 56 | 67 / 44 / 44 | -6.86 pp [-14.29, +5.83], p=0.3359 | +11.76 pp [-1.71, +25.00], p=0.1914. [Audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S4_unseen_fda102_codexdeepseek.md:1) |
| S6_remaining_bf4_codexgpt | 4 | 0 / 0 / 0 | 0 / 0 / 0 | +0.00 pp [+0.00, +0.00], p=1 | +0.00 pp [+0.00, +0.00], p=1. [Audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S6_remaining_bf4_codexgpt.md:1) |
| S6R_remaining_bf4_codexgpt_replay | 4 | 4 / 4 / 4 | 1 / 1 / 1 | +75.00 pp [+0.00, +100.00], p=1 | +75.00 pp [+0.00, +100.00], p=1. [Audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S6R_remaining_bf4_codexgpt_replay.md:1) |

Score columns above contain summed official points. The per-stage audits give all four arms, exact p-value fractions, and clustered bootstrap intervals for every paired contrast.

## Pooled BI/FDA and cross-builder readout

| Builder | BI / FDA coverage | Fully delivered in all arms | None U/A/S | Original U/A/S | Compact U/A/S | Random U/A/S |
|---|---:|---:|---:|---:|---:|---:|
| codex-gpt | 94/94 BI · 118/118 FDA (212/212) | 170/212 | 133 / 130 / 130 | 139 / 109 / 109 | 137 / 124 / 124 | 137 / 104 / 104 |
| codex-deepseek | 74/94 BI · 102/118 FDA (176/212) | 159/176 | 104 / 95 / 95 | 120 / 109 / 109 | 108 / 99 / 99 | 119 / 87 / 87 |

Each U/A/S cell gives unpenalized, adjudicated, and strict raw official points over the sealed denominator. The first-attempt pool preserves one record per UID and zero points for missing deliveries. Sessions from repeated units share one bootstrap and permutation cluster. The pilot and prospective blocks mix different question batches.

| Builder | N | Unpenalized compact vs random | Adjudicated compact vs random | Strict raw compact vs random |
|---|---:|---|---|---|
| codex-gpt | 212 | +0.00 pp [-8.21, +8.47], p=1 | +9.43 pp [-1.99, +20.73], p=0.1381 | +9.43 pp [-1.99, +20.73], p=0.1381 |
| codex-deepseek | 176 | -6.25 pp [-13.86, +3.03], p=0.206 | +6.82 pp [-3.03, +15.67], p=0.2409 | +6.82 pp [-3.03, +15.67], p=0.2409 |

Replacing the four first-attempt incident questions with the fixed-cohort replay gives +1.42 pp [-7.22, +10.48], p=0.8398 unpenalized on 212 questions. Replay random missed three deliveries, so this sensitivity has its own delivery caveat. [Replay audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S6R_remaining_bf4_codexgpt_replay.md:1)

Matched cross-builder comparisons use 176 common questions in 72 units. Positive differences favor sessions assigned to the GPT builder. The separate none runs provide a diagnostic for solver variability and stage timing.

| Arm | Unpenalized GPT minus DeepSeek | Adjudicated GPT minus DeepSeek | Strict raw GPT minus DeepSeek |
|---|---|---|---|
| none | +6.82 pp [+0.00, +13.10], p=0.09482 | +10.23 pp [+3.66, +16.67], p=0.01322 | +10.23 pp [+3.66, +16.67], p=0.01322 |
| orig | -1.70 pp [-8.47, +4.12], p=0.7142 | -10.23 pp [-21.21, -0.93], p=0.04486 | -10.23 pp [-21.21, -0.93], p=0.04486 |
| compact | +4.55 pp [-3.33, +13.67], p=0.3383 | +2.27 pp [-10.00, +14.08], p=0.7953 | +2.27 pp [-10.00, +14.08], p=0.7953 |
| compact_rand | +0.00 pp [-6.91, +8.16], p=1 | +2.84 pp [-9.16, +15.15], p=0.7283 | +2.84 pp [-9.16, +15.15], p=0.7283 |

The matched GPT minus DeepSeek difference in compact-versus-random effects is +4.55 pp [-5.42, +14.94], p=0.4428 unpenalized, -0.57 pp [-16.03, +16.06], p=1 adjudicated, -0.57 pp [-16.03, +16.06], p=1 strict raw audit.
The matched 176-question comparison and the GPT 212-question pool were independently recomputed. [Recomputation receipt](/data/workspace/yanmy/ontologybench_followup/overnight_reports/S4_independent_verification.txt:1)

### KramaBench

codex-gpt has 157/208 recorded terminal sessions. Unfinished sessions are excluded from the checkpoint.

| Arm | Terminal sessions | Usable / terminal assignments | Misses / full manifest | Delivery gate |
|---|---:|---:|---:|---|
| none | 43 | 74/86 | 12/99 | Tripped |
| orig | 38 | 53/76 | 23/99 | Tripped |
| compact | 38 | 58/76 | 18/99 | Tripped |
| compact_rand | 38 | 64/76 | 12/99 | Tripped |

Misses already observed are a lower bound on the final failure count. [Blind manifest](/data/workspace/yanmy/ontologybench_followup/slices/ob_full_krama99.jsonl:1) · [Terminal records](/data/workspace/yanmy/ontologybench_followup/overnight_reports/queue.log:1)

codex-deepseek is queued on the 99-question manifest.

The cycle 8 checkpoint traced astronomy delivery failures across all four arms. [KramaBench trajectory and verification evidence](/data/workspace/yanmy/ontologybench_followup/overnight_reports/CYCLE_08_independent_verification.txt:1)

## Tokens, cost and latency

| Stage | Arm | Input tokens | Output tokens | Model calls | Session p50 / p95 s | CLI simulated USD / metered results | Paid T2 USD |
|---|---|---:|---:|---:|---:|---:|---:|
| PILOT_bf32_codexgpt | none | 7,725,073 | 61,930 | 331 | 105.8 / 376.6 | $25.18 / 24/26 | $0 |
| PILOT_bf32_codexgpt | orig | 14,348,149 | 85,516 | 427 | 167.1 / 414.0 | $49.40 / 24/26 | $0 |
| PILOT_bf32_codexgpt | compact | 12,361,160 | 104,728 | 404 | 179.8 / 379.9 | $42.52 / 24/26 | $0 |
| PILOT_bf32_codexgpt | compact_rand | 12,313,400 | 85,265 | 414 | 147.2 / 420.0 | $38.51 / 23/26 | $0 |
| S1_prospective_bi74_codexgpt | none | 21,490,612 | 217,526 | 927 | 115.3 / 332.7 | $87.64 / 58/62 | $0 |
| S1_prospective_bi74_codexgpt | orig | 38,491,239 | 201,132 | 1,034 | 221.7 / 420.1 | $104.87 / 46/62 | $0 |
| S1_prospective_bi74_codexgpt | compact | 27,446,822 | 251,008 | 944 | 171.5 / 419.4 | $104.44 / 55/62 | $0 |
| S1_prospective_bi74_codexgpt | compact_rand | 29,747,163 | 256,607 | 971 | 152.9 / 418.4 | $109.52 / 55/62 | $0 |
| S2_unseen_fda102_codexgpt | none | 10,854,299 | 133,810 | 470 | 147.9 / 341.0 | $43.74 / 29/30 | $0 |
| S2_unseen_fda102_codexgpt | orig | 17,072,065 | 137,066 | 524 | 205.5 / 448.9 | $60.65 / 28/30 | $0 |
| S2_unseen_fda102_codexgpt | compact | 13,854,874 | 118,504 | 485 | 196.6 / 450.0 | $43.63 / 26/30 | $0 |
| S2_unseen_fda102_codexgpt | compact_rand | 14,644,325 | 146,178 | 508 | 166.3 / 426.1 | $55.52 / 28/30 | $0 |
| S3_prospective_bi74_codexdeepseek | none | 23,081,702 | 244,309 | 993 | 113.8 / 408.7 | $85.59 / 59/62 | $0 |
| S3_prospective_bi74_codexdeepseek | orig | 34,330,605 | 258,440 | 1,015 | 162.2 / 419.3 | $126.89 / 58/62 | $0 |
| S3_prospective_bi74_codexdeepseek | compact | 25,931,697 | 250,294 | 943 | 136.9 / 416.6 | $97.69 / 58/62 | $0 |
| S3_prospective_bi74_codexdeepseek | compact_rand | 26,291,515 | 224,646 | 945 | 132.1 / 420.0 | $90.97 / 57/62 | $0 |
| S4_unseen_fda102_codexdeepseek | none | 10,787,289 | 119,187 | 466 | 126.0 / 434.9 | $38.83 / 28/30 | $0 |
| S4_unseen_fda102_codexdeepseek | orig | 17,626,961 | 166,608 | 548 | 190.3 / 444.4 | $67.60 / 28/30 | $0 |
| S4_unseen_fda102_codexdeepseek | compact | 13,550,276 | 138,696 | 493 | 141.3 / 415.3 | $49.43 / 28/30 | $0 |
| S4_unseen_fda102_codexdeepseek | compact_rand | 15,059,911 | 166,631 | 537 | 155.1 / 349.5 | $63.57 / 30/30 | $0 |
| S6_remaining_bf4_codexgpt | none | 236,576 | 0 | 10 | 316.1 / 436.1 | $0.00 / 0/2 | $0 |
| S6_remaining_bf4_codexgpt | orig | 714,231 | 0 | 15 | 310.9 / 434.4 | $0.00 / 0/2 | $0 |
| S6_remaining_bf4_codexgpt | compact | 0 | 0 | 0 | 236.9 / 392.6 | $0.00 / 0/2 | $0 |
| S6_remaining_bf4_codexgpt | compact_rand | 0 | 0 | 0 | 246.8 / 411.4 | $0.00 / 0/2 | $0 |
| S6R_remaining_bf4_codexgpt_replay | none | 522,302 | 9,398 | 24 | 142.1 / 206.5 | $2.28 / 2/2 | $0 |
| S6R_remaining_bf4_codexgpt_replay | orig | 1,594,435 | 3,078 | 33 | 305.9 / 408.6 | $2.23 / 1/2 | $0 |
| S6R_remaining_bf4_codexgpt_replay | compact | 1,114,842 | 2,842 | 31 | 266.9 / 404.7 | $0.99 / 1/2 | $0 |
| S6R_remaining_bf4_codexgpt_replay | compact_rand | 1,028,182 | 2,670 | 31 | 284.6 / 406.5 | $1.37 / 1/2 | $0 |

Compact’s input-token change relative to original was PILOT_bf32_codexgpt -13.85%, S1_prospective_bi74_codexgpt -28.69%, S2_unseen_fda102_codexgpt -18.84%, S3_prospective_bi74_codexdeepseek -24.46%, S4_unseen_fda102_codexdeepseek -23.13%. Token and latency summaries include delivered and undelivered sessions. CLI USD values use the local simulation meter. Client settings and LB telemetry verify the free route. The shared LB windows can include overlapping traffic.

## Trajectory attribution

- **PILOT_bf32_codexgpt** has 63 question–contrast pairs on 18 questions. 25 Audit-Only Flip, 22 Formatting / Precision / Naming / Instruction-Following Noise, 9 Join / Grain / Scope Difference, 6 Formula / Metric Selection, 1 Verified Formula / Metric Unlock. [Full ledger](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_PILOT_bf32_codexgpt.md:1)
- **S1_prospective_bi74_codexgpt** has 152 question–contrast pairs on 43 questions. 81 Audit-Only Flip, 27 Join / Grain / Scope Difference, 18 Delivery / Execution Failure, 14 Formatting / Precision / Naming / Instruction-Following Noise, 10 Formula / Metric Selection, 2 Verified Join / Grain / Scope Protection. [Full ledger](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S1_prospective_bi74_codexgpt.md:1)
- **S2_unseen_fda102_codexgpt** has 213 question–contrast pairs on 62 questions. 72 Audit-Only Flip, 43 Join / Grain / Scope Difference, 43 Formatting / Precision / Naming / Instruction-Following Noise, 36 Delivery / Execution Failure, 18 Verified Join / Grain / Scope Protection, 1 Formula / Metric Selection. [Full ledger](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S2_unseen_fda102_codexgpt.md:1)
- **S3_prospective_bi74_codexdeepseek** has 143 question–contrast pairs on 40 questions. 42 Audit-Only Flip, 42 Join / Grain / Scope Difference, 21 Delivery / Execution Failure, 19 Formatting / Precision / Naming / Instruction-Following Noise, 8 Verified Join / Grain / Scope Protection, 7 Formula / Metric Selection, 2 Contract Over-Pruning / Distillation Loss, 2 Verified Formula / Metric Unlock. [Full ledger](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S3_prospective_bi74_codexdeepseek.md:1)
- **S4_unseen_fda102_codexdeepseek** has 219 question–contrast pairs on 58 questions. 75 Audit-Only Flip, 55 Join / Grain / Scope Difference, 47 Formatting / Precision / Naming / Instruction-Following Noise, 15 Verified Join / Grain / Scope Protection, 14 Delivery / Execution Failure, 6 Formula / Metric Selection, 6 Calculation Error, 1 Source Discovery Failure. [Full ledger](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S4_unseen_fda102_codexdeepseek.md:1)
- **S6_remaining_bf4_codexgpt** has 0 question–contrast pairs on 0 questions. zero discordant pairs. [Full ledger](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S6_remaining_bf4_codexgpt.md:1)
- **S6R_remaining_bf4_codexgpt_replay** has 12 question–contrast pairs on 4 questions. 9 Delivery / Execution Failure, 3 Formatting / Precision / Naming / Instruction-Following Noise. [Full ledger](/data/workspace/yanmy/ontologybench_followup/overnight_reports/ATTRIBUTION_S6R_remaining_bf4_codexgpt_replay.md:1)

## DABstep and Step 3

The prior dev-24 summaries report 2/24 direct, 3/24 original, 5/24 random, and 6/24 dual official passes. The dual arm’s one-task edge over random had exact paired p=1.0, and its hard-task wins were concentrated in `fee_ids`. These are prior aggregate records. The underlying dev-24 trajectories and forced-final outcomes remain unverified in this workspace. [Direct dev-24](/data/workspace/yanmy/ontologybench_followup/codex_consult/dabstep_direct_py_dev24.summary.json:5) · [Original dev-24](/data/workspace/yanmy/ontologybench_followup/codex_consult/dabstep_orig_evo_dev24.summary.json:5) · [Random dev-24](/data/workspace/yanmy/ontologybench_followup/codex_consult/dabstep_rand_evo_dev24.summary.json:5) · [Dual dev-24](/data/workspace/yanmy/ontologybench_followup/codex_consult/dabstep_dual_evo_dev24.summary.json:5) · [DABstep pilot review](/data/workspace/yanmy/ontologybench_followup/codex_consult/review_step2_combined.md:20)

**Step 3 gate.** The prior plan calls for a positive compact-versus-random effect and exact p<0.05 on both unpenalized and adjudicated accuracy. Require delivery loss below 10% in each arm, paired intervals on the prospective cohorts, and reproducible trajectory mechanisms across builders. Keep the narrower compression claim tied to measured token and latency differences. [Prospective gate](/data/workspace/yanmy/ontologybench_followup/codex_consult/review_step2_combined.md:25)
