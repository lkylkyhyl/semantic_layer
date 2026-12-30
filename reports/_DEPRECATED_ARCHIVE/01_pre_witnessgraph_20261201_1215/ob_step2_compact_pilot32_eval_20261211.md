# Step 2 Fail-Closed Evaluation Report (N=32 questions)

| Arm | Sessions | Deliv/Fail (%) | RawAudit | AdjAudit | Unpen ALL | Adj ALL (BI/FDA/Krama) | StrictRaw ALL | Clean45 Adj |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| `claude-qwen__none` | 26 | 30/2 (6.2%) | 25/26 | 25/26 | 0.5312 | **0.5312** (0.500/0.562/0.000) | 0.5312 | 0.5312 |
| `claude-qwen__pred_codex-gpt` | 26 | 31/1 (3.1%) | 20/26 | 20/26 | 0.6875 | **0.5625** (0.500/0.625/0.000) | 0.5625 | 0.5625 |
| `claude-qwen__pred_compact_codex-gpt` | 26 | 31/1 (3.1%) | 26/26 | 26/26 | 0.6562 | **0.6562** (0.625/0.688/0.000) | 0.6562 | 0.6562 |
| `claude-qwen__pred_compact_rand_codex-gpt` | 26 | 30/2 (6.2%) | 20/26 | 20/26 | 0.5625 | **0.3750** (0.375/0.375/0.000) | 0.3750 | 0.3750 |

## Paired Cluster Permutation Comparisons (10,000 draws, Adjudicated)

| Comparison | Mean A | Mean B | Delta | Unit W/T/L | p (2-sided) | Q Wins / Losses |
|---|---:|---:|---:|---:|---:|---|
| `orig_vs_none` | 0.5312 | 0.5625 | +0.0312 | 5/17/4 | 1.0000 | +6 / -5 |
| `compact_vs_none` | 0.5312 | 0.6562 | +0.1250 | 5/20/1 | 0.2223 | +5 / -1 |
| `compact_vs_orig` | 0.5625 | 0.6562 | +0.0938 | 5/19/2 | 0.4582 | +5 / -2 |
| `compact_vs_rand` | 0.3750 | 0.6562 | +0.2812 | 10/14/2 | 0.0313 | +11 / -2 |
| `compact_rand_vs_none` | 0.5312 | 0.3750 | -0.1562 | 2/18/6 | 0.2309 | +3 / -8 |
