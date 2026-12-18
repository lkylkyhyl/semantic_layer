# Trajectory attribution for S6_remaining_bf4_codexgpt

**0 discordant question–contrast pairs on 0 distinct questions.** 0 pairs have an evidenced mechanism or a directly observable audit/delivery disposition. 0 pairs await a mechanism judgment. All six arm contrasts are included. [Stage audit](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S6_remaining_bf4_codexgpt.md:1)

The ledger shows the official-score difference before audit, after adjudication, and under strict raw audit. An audit-only flip has equal unpenalized scores. It can occur even when the submitted values differ. A raw correctness flip can also lose or gain points because of an audit flag on either arm.

## Attribution counts

| Mechanism | Question–contrast pairs | Distinct questions |
|---|---:|---:|
| Verified Formula / Metric Unlock | 0 | 0 |
| Verified Join / Grain / Scope Protection | 0 | 0 |
| Compression / Context-Bloat Relief | 0 | 0 |
| Formatting / Precision / Naming / Instruction-Following Noise | 0 | 0 |
| Contract Over-Pruning / Distillation Loss | 0 | 0 |
| Audit-Only Flip | 0 | 0 |
| Formula / Metric Selection | 0 | 0 |
| Join / Grain / Scope Difference | 0 | 0 |
| Calculation Error | 0 | 0 |
| Source Discovery Failure | 0 | 0 |
| Delivery / Execution Failure | 0 | 0 |
| Unresolved | 0 | 0 |

A verified semantic mechanism requires evidence that the trajectory used the supplied rule in its calculation. Metric selection and grain differences can be observed without demonstrating that verification caused them. A timeout, longer prompt or `/tmp` flag alone provides insufficient evidence for context-bloat relief. Over-pruning requires identifying a needed original rule that the compact contract removed and the original trajectory used.

## Contrast decomposition

| Left vs right | Unpenalized wins/losses | Adjudicated wins/losses | Strict wins/losses | Audit-only pairs | Adjudication contribution to net points |
|---|---:|---:|---:|---:|---:|
| compact vs compact_rand | 0/0 | 0/0 | 0/0 | 0 | +0 |
| compact vs none | 0/0 | 0/0 | 0/0 | 0 | +0 |
| compact vs orig | 0/0 | 0/0 | 0/0 | 0 | +0 |
| orig vs none | 0/0 | 0/0 | 0/0 | 0 | +0 |
| compact_rand vs none | 0/0 | 0/0 | 0/0 | 0 | +0 |
| orig vs compact_rand | 0/0 | 0/0 | 0/0 | 0 | +0 |

### Primary contrast by mechanism

Positive points favor compact. An audit deduction can change a row already classified by its raw answer difference.

| Mechanism | Unpenalized wins / losses | Net U / A / S points |
|---|---:|---:|
| No discordance | 0 / 0 | +0 / +0 / +0 |

## Discordant trajectory ledger

<details>
<summary>All 0 question–contrast pairs</summary>

| Question UID | Left vs right | Score points U / A / S | Mechanism | Trace interpretation and sources |
|---|---|---:|---|---|
| — | — | — | No discordant score pairs | — |

</details>

## Why the arms tied

All eight sessions produced zero answers. Four stopped at the local health check, two hit a Bun startup crash, and two had recorded model calls but reached the CLI timeout. The equal zeros describe a delivery incident. The audit links every exit record and preserves the first-attempt score matrix. [Incident and audit evidence](/data/workspace/yanmy/ontologybench_followup/overnight_reports/AUDIT_S6_remaining_bf4_codexgpt.md:1)
