# Step 2 Fail-Closed Evaluation Report (N=48 questions)

| Arm | Sessions | Deliv/Fail (%) | RawAudit | AdjAudit | Unpen ALL | Adj ALL (BI/FDA/Krama) | StrictRaw ALL | Clean45 Adj |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| `claude-qwen__none` | 32 | 43/5 (10.4%) **KILL>10%** | 28/32 | 28/32 | 0.5417 | **0.5208** (0.562/0.500/0.500) | 0.5208 | 0.4889 |
| `claude-qwen__pred_dual_ogda-deepseek` | 32 | 32/16 (33.3%) **KILL>10%** | 29/32 | 29/32 | 0.3958 | **0.3542** (0.438/0.562/0.062) | 0.3542 | 0.3778 |
| `claude-qwen__pred_hard_ogda-deepseek` | 32 | 38/10 (20.8%) **KILL>10%** | 29/32 | 29/32 | 0.4583 | **0.4375** (0.312/0.625/0.375) | 0.4375 | 0.4667 |
| `claude-qwen__pred_ogda-deepseek` | 32 | 39/9 (18.8%) **KILL>10%** | 26/32 | 26/32 | 0.5000 | **0.3750** (0.375/0.500/0.250) | 0.3750 | 0.4000 |
| `claude-qwen__pred_rand_ogda-deepseek` | 32 | 35/13 (27.1%) **KILL>10%** | 26/32 | 26/32 | 0.4375 | **0.3958** (0.375/0.625/0.188) | 0.3958 | 0.4222 |

## Paired Cluster Permutation Comparisons (10,000 draws, Adjudicated)

| Comparison | Mean A | Mean B | Delta | Unit W/T/L | p (2-sided) | Q Wins / Losses |
|---|---:|---:|---:|---:|---:|---|
| `orig_vs_none` | 0.5208 | 0.3750 | -0.1458 | 3/22/7 | 0.2047 | +3 / -10 |
| `hard_vs_orig` | 0.3750 | 0.4375 | +0.0625 | 5/24/3 | 0.7170 | +8 / -5 |
| `dual_vs_orig` | 0.3750 | 0.3542 | -0.0208 | 5/23/4 | 1.0000 | +5 / -6 |
| `dual_vs_none` | 0.5208 | 0.3542 | -0.1667 | 2/24/6 | 0.1371 | +2 / -10 |
| `hard_vs_rand` | 0.3958 | 0.4375 | +0.0417 | 4/24/4 | 0.8387 | +6 / -4 |
| `dual_vs_rand` | 0.3958 | 0.3542 | -0.0417 | 2/28/2 | 0.8786 | +2 / -4 |
| `dual_vs_hard` | 0.4375 | 0.3542 | -0.0833 | 4/23/5 | 0.5297 | +4 / -8 |
