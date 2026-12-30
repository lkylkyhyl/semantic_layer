# Phase 0 verdict — KILL the proposed Phase 1 integration

**D2 shows promising semantic discrimination, particularly for single-edge joins, identity and metrics. The experiment does not establish sufficiently reliable incremental calibrated signal to authorize Phase 1.** No family satisfies all preregistered advancement criteria.

The probe is complete. The offline analysis reproduced successfully, and all 98 checksummed files passed verification.

[Full research analysis](</tmp/wg_d2_phase0_probe/index.html>) · [Markdown report](</tmp/wg_d2_phase0_probe/analysis.md>) · [Interactive calibration plots](</tmp/wg_d2_phase0_probe/curves.html>) · [Statistical appendix](</tmp/wg_d2_phase0_probe/calibration_appendix.md>)

## 1. Execution and guardrail compliance

| Measurement | Result |
|---|---:|
| Grounded dev questions | 108 |
| Insufficient-evidence controls | 4 |
| Independent lake/schema groups | 25 |
| HTTP POST requests | 135 / 180 |
| Logical input tokens, including cache hits | 112,472 / 180,000 |
| Probe wall time | 114.25 / 600 seconds |
| Valid answer vectors | 176 / 176 |
| Exact option coverage | 630 / 630 |
| Maximum normalization error | 2.22 × 10⁻¹⁶ |
| GPU or generative-model calls | 0 |
| Repository edits | 0 |

All requests went directly to the authorized localhost D2 endpoint. The manifest was frozen before the first request.

The offline verification reconstructed every transmitted payload. Changing held-out labels and refitting left all 464 checked probability vectors unchanged, confirming the cross-fitting separation.

## 2. Out-of-fold calibration results

The primary comparison uses leave-one-lake/schema-out predictions, regularized temperature scaling and a physical or deterministic program baseline. Controls are excluded from the substantive overall score.

| Family | N / groups | Program accuracy | D2 accuracy | Program Brier | Raw Brier | Calibrated Brier | BSS | Cal. NLL | Cal. ECE |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Overall** | **108 / 25** | **64.8%** | **73.1%** | .528 | .420 | .421 | **+.202** | .800 | .095 |
| Join publication | 32 / 14 | 62.5% | 75.0% | .599 | .357 | .372 | +.379 | .737 | .207 |
| Identity | 18 / 12 | 55.6% | 77.8% | .568 | .378 | .381 | +.330 | .742 | .145 |
| Bundle + association | 19 / 13 | 89.5% | 94.7% | .201 | .162 | .156 | +.223 | .342 | .172 |
| Guard | 12 / 6 | 75.0% | 50.0% | .440 | .654 | .669 | −.519 | 1.147 | .179 |
| Metric publication | 14 / 9 | 50.0% | 78.6% | .742 | .439 | .475 | +.360 | .988 | .242 |
| Enum | 13 / 6 | 53.8% | 46.2% | .626 | .773 | .701 | −.119 | 1.183 | .251 |

Temperature scaling preserved top choices. Overall NLL improved slightly from .808 raw to .800 calibrated, while ECE increased from .055 to .095.

The overall calibrated Brier skill of +20.2% has a lake-cluster bootstrap 95% interval of **−10.6% to +42.8%**. The apparent benefit remains uncertain.

The [statistical appendix](</tmp/wg_d2_phase0_probe/calibration_appendix.md>) contains every estimator's accuracy, multiclass and binary Brier, BSS, NLL, five-bin reliability counts and intervals, AUROC, AUPRC, risk–coverage and precision–recall operating points.

## 3. Join publication — the decisive experiment

The 32 grounded publications included 12 true and 12 false `STRICT_FK` cases plus four true and four false `PARTIAL_REF` cases. Ten strict negatives came from outside legal.

### Discrimination survives excluding legal

| Population | N | Program AUROC | D2-T AUROC | D2-T AUPRC | D2-T ECE |
|---|---:|---:|---:|---:|---:|
| All joins | 32 | .578 | .852 | .819 | .207 |
| STRICT_FK | 24 | .597 | .840 | .803 | .160 |
| Excluding legal | 30 | .522 | .844 | .825 | .200 |
| Strict and excluding legal | 22 | .525 | .825 | .810 | .118 |

At calibrated YES ≥.70, D2 accepted 11 joins with 10 gold matches and 62.5% recall. At ≥.85, it accepted five with four matches. Neither population establishes a reliable >.85 precision guarantee.

### The stronger program comparison changes the conclusion

I additionally trained the same physical-feature model on the sampled join population using identical outer folds.

| Estimator | Correct | Brier | NLL | AUROC |
|---|---:|---:|---:|---:|
| Full-bank physical program | 20/32 | .599 | .971 | .578 |
| D2 raw | 24/32 | .357 | .692 | .852 |
| D2-Platt | 23/32 | .342 | .543 | .836 |
| Matched physical program | **25/32** | .323 | .517 | .832 |
| Matched physical + D2 | 24/32 | **.304** | **.469** | **.859** |

Adding D2 improved matched-model Brier by **5.66%**, with three wins and four losses. Its clustered 95% interval was **−37.4% to +28.3%**.

The incremental skill remained positive after excluding legal, but became negative when wildfire was excluded and the models were refitted.

### Exact frozen-response counterfactual

The 32 questions covered 92 of 310 published scorer edges. I preserved the remaining 218 edges and reproduced the official scoring logic. Thresholds were selected using nested group-held-out predictions.

| Publication policy | Edges retained | Effective TP | Lake-macro precision | Mean semantic F1 | Official `join_semantic_f1` |
|---|---:|---:|---:|---:|---:|
| P012 unchanged | 310 | 116.75 | .484755 | .452521 | .503 |
| Full-bank program | 303 | 112.75 | .492975 | .437768 | .479 |
| **D2-Platt** | **289** | **112.75** | **.511428** | **.445385** | **.487** |
| Matched program | 248 | 115.75 | .500935 | .456185 | **.507** |
| Matched program + D2 | 297 | 112.75 | .505512 | .441979 | .482 |

D2 removed 13 unmatched edges and eight matched edges. Four matched Superstore edges carried full semantic credit.

- Precision improvement was **+2.67 points**, below the five-point gate.
- Effective TP loss was **3.43%**, within the five-percent limit.
- Mean semantic F1 fell **0.007136**, violating the no-regression requirement.
- Excluding legal and refitting still reduced mean F1 by **0.010987**.

**An important experimental limitation emerged.** Exhaustively enumerating possible deletions demonstrated that even perfect decisions over these 32 sampled views could improve 18-lake precision by only 3.80 points. The five-point advancement gate was unattainable with the remaining publications frozen.

The observed F1 regression independently supports rejecting this policy.

### Most promising follow-up finding

A post hoc restriction that preserved all multi-file publications and applied the original thresholds only to single-edge joins removed nine false edges, lost zero effective credit and raised official F1 from **.503 to .514**.

This is the strongest research lead. It was identified after inspecting the failures and contains only 28 examples. It therefore remains **SHADOW**.

## 4. Other counterfactual outcomes

These comparisons defer a winning ABSTAIN to the program and preserve protected structural decisions.

| Family | Program correct | D2 after fallback | Wins | Losses | Verdict |
|---|---:|---:|---:|---:|---|
| Identity | 10/18 | 14/18 | 4 | 0 | SHADOW |
| Entity bundle | 7/9 | 8/9 | 2 | 1 | SHADOW |
| Burr association | 10/10 | 10/10 | 0 | 0 | KILL override |
| Guard | 9/12 | 6/12 | 2 | 5 | KILL |
| Metric publication | 7/14 | 11/14 | 5 | 1 | SHADOW |
| Enum | 7/13 | 7/13 | 6 | 6 | KILL |

**Identity.** Exact grain and PK matches improved from 9/18 to 13/18. Lenient matches improved from 13/18 to 15/18 after fallback, including two program-side physical-key proxies without cached official alternative-key checks. Three slots lacked their exact gold grain among the offered choices.

**Metrics.** Against `5a7777a`'s actual `publication_aggregate()` evaluated in memory, exact operation precision improved from 4/8 to 6/7. Official metric F1 improved from .063 to .082. However, D2 retained only three of four supported baseline positives, losing `AVG(Age)`. Restricting changes to the ten fields with archived execution evidence reduced official F1 to .059. The full improvement depends on two typed-only additions, `Value` and `OPEX`.

**Enums.** D2 selected `OBSERVED_ONLY` twelve times and abstained once. It never selected `CLOSED_DOMAIN`. Nine officially credited constraint anchors disappeared, reducing official constraint F1 from **.254 to .245**. This reproduces the historical suppression failure pattern.

**Burr associations.** All ten decisions duplicated the structural default, including eight mutable bridges and two protected reification cases. Frozen Burr-dev20 mapping F1 remained .735235.

**Guards.** The prompts preserved 44 branch values and 173 payload witnesses. D2 recognized both supported subtype cases but introduced five unsupported subtype decisions. Removing the two ambiguous labels still left D2 behind, 5/10 versus 8/10.

## 5. Batching, remapping and cache

All matched batching tests used the same 16 questions from `bi-bench/229334275`.

| Arm | POSTs | Input tokens | p50 / p95 ms | Median / p95 TV | Top agreement |
|---|---:|---:|---:|---:|---:|
| Singleton | 16 | 16,764 | 737 / 2,426 | Reference | 100% |
| Batch 4 | 4 | 6,852 | 858 / 1,242 | .0183 / .0427 | 100% |
| Batch 8 | 2 | 5,200 | 1,328 / 1,635 | .0179 / .0451 | 100% |
| Batch 16 | 1 | 4,374 | 953 / 953 | .0247 / .0481 | 100% |
| ID remap | 8 | 8,755 | 690 / 973 | **.0430 / .2205** | 100% |
| Cache replay | 4 | 4,517 | 1.00 / 1.34 | 0 / 0 | 100% |

Batch 16 saved **73.91%** of input tokens. All three ordinary batching configurations preserved accuracy and top choices.

ID remapping failed both TV criteria. In the worst case, `StartDate → Date`, merely renaming option IDs moved P(NO) from .751 to .487 and P(ABSTAIN) from .198 to .421.

Across all 131 cold requests, latency was **726 / 1,610 ms** at p50/p95.

### Insufficient-evidence controls

Mean P(ABSTAIN) rose from .149 to .362 after stripping semantics. Normalized entropy rose from .695 to .780 on average, although only two of four pairs increased entropy.

ABSTAIN won **one of four** controls. The other three still answered YES. D2's abstention behavior is insufficient as a stand-alone safety mechanism.

## 6. Every §5.2 stop condition

| Stop condition | Verdict | Evidence |
|---|---|---|
| Exact question and option binding | PASS | 176/176 vectors, 630/630 options |
| Probability validity | PASS | Maximum error 2.22 × 10⁻¹⁶ |
| Transport reliability ≥99% | PASS | 100% |
| Batch and semantic-remap stability | **FAIL** | Ordinary batches passed, ID remapping failed |
| Preliminary calibration | PASS | Registered prior beaten on both losses. Borderline against the stronger matched prior |
| Five-bin ECE ≤.15 | PASS | .095 pooled, several individual families failed |
| Cold latency | PASS | All 124 cold singletons measured 712 / 1,608 ms. Larger batches exceeded the median target |
| Verified conservative cost below $0.09 | **FAIL** | D2 tariff unverified |
| Physical contradiction safety | PASS | Zero violations in frozen simulation. Production solver invariance remains untested |

The conservative five-upstream-attempt cost scenario is \(0.56236r_{\mathrm{D2}}\), where \(r_{\mathrm{D2}}\) is dollars per million input tokens. Certifying the $0.09 ceiling would require a verified rate below approximately $0.16004/M. No such rate was established.

## 7. Research decision

| Component | Decision |
|---|---|
| Broad Phase 1 fusion | **KILL** |
| General join publication threshold | **KILL** |
| Single-edge join semantic feature | **SHADOW** |
| Identity ranking | **SHADOW** |
| Entity bundle eligibility | **SHADOW** |
| Association override | **KILL** |
| Guard override | **KILL** |
| Metric publication | **SHADOW** |
| Enum suppression | **KILL** |
| Independent abstention safety gate | **KILL** |

The strongest conclusion is that **D2 may contain useful information beyond physical features, but the incremental benefit is scope-dependent and insufficiently established for integration.** The matched physical program is a substantially stronger control than the initial full-bank comparison suggests.

Two limitations matter for interpretation. Archived column profiles were available in 88/108 grounded contexts, and missing raw samples were left absent. Gold-unmatched joins and absent semantic mappings remain operational reference labels with possible annotation gaps.

## Artifacts

Everything remains strictly under `/tmp/wg_d2_phase0_probe/`.

- [Frozen manifest](</tmp/wg_d2_phase0_probe/manifest.json>)
- [Verbatim request and response log](</tmp/wg_d2_phase0_probe/raw_responses.jsonl>)
- [Preregistered protocol](</tmp/wg_d2_phase0_probe/protocol.json>)
- [Per-question predictions](</tmp/wg_d2_phase0_probe/per_question.csv>)
- [All calibration metrics](</tmp/wg_d2_phase0_probe/metrics.csv>)
- [Exact counterfactual join replay](</tmp/wg_d2_phase0_probe/join_replay.json>)
- [Other family replays](</tmp/wg_d2_phase0_probe/other_replay.json>)
- [Independent verification results](</tmp/wg_d2_phase0_probe/verification.json>)
- [Offline reproduction guide](</tmp/wg_d2_phase0_probe/README.md>)
- [SHA-256 checksums](</tmp/wg_d2_phase0_probe/SHA256SUMS>)

The external `$OUT` variable was unset, so I have returned the final report here and retained the detailed analysis exclusively in the authorized scratch directory. No additional endpoint calls are required.