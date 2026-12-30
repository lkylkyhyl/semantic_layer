# WitnessGraph × Decision Model
## A principled architecture for calibrated semantic induction, verification and publication

**Research verdict — proceed with a narrowly controlled offline experiment. Do not enable the existing D2 integration globally.**

The most promising research direction is to make `gemini-decision-2` a **calibrated source of semantic preferences over an explicitly enumerated hypothesis space**, while preserving WitnessGraph’s physical witnesses, constrained optimization, counterexamples and publication contracts.

The distinction matters because the archived evidence reveals several problems with the original integration hypothesis.

| Finding | Architectural consequence |
|---|---|
| Every one of v1.5’s **1,117 active OB-109 join slots is already `DETERMINED`**. The 142 underdetermined join slots are all `OFF`. | Adding a soft preference to the current ambiguous join slots cannot improve the precision of the existing published joins. A separate semantic publication decision is necessary. |
| At least **155 of 180 unmatched predicted joins on OB-dev18** originate exclusively from `STRICT_FK` relationships. | Physical inclusion and semantic correctness need separate representations. Filtering only weak and partial joins cannot reach the proposed precision target. |
| All **652 accepted unit, missing-value and value-label annotations** in v1.5 OB-109 repeat values already present in `FIELD_SEMANTICS`. The remaining 1,172 accepted items are enums. | Eliminate redundant model work programmatically. Concentrate D2 on genuinely competing interpretations and publication decisions. |
| Qwen4’s six largest Burr losses account for **89.0% of its total regression**, despite zero terminal association-generation errors on those six units. | The main problem is an unjustified model preference reversing a reasonable structural default. A stronger generative model alone will not fix this. |
| The reconstructed `m2_mixed` OB regression is **98.1% attributable to the constraints metric**, with both D2-related annotation losses and independent 27B changes. | The historical result is evidence against the previous routing and thresholding implementation. It does not establish that D2 log-potentials improve anything. |
| The Dec-10 Tier 2 experiment actually used **`gemini-decision-1`**. Its incremental structured-state Gemini rescue was 3/453 failures. | Treat it as strong negative evidence against the *online intervention strategy*, and an imperfect proxy for D2 itself. |
| Official OB T2 sanitization removes `confidence`, `llm_confidence`, `provenance`, `evidence` and related metadata. | Confidence must guide publication before official evaluation. Visible calibrated confidence requires a separately identified research protocol. |
| The eight Qwen4 engineering fixes improved five-lake T1, but Stage B2 still produced **65/89 predicted versus 69/89 raw**, \(p=0.4128\). | Better semantic construction remains an unproven route to downstream gains. Require paired downstream evidence before making that claim. |

These conclusions are grounded below in source inspection, archived result reconstruction, cache analysis and mathematical bounds.

**Operational compliance.** This investigation was strictly read-only. I made no repository changes, created no report files, performed no commits, made no live model or proxy requests, used no GPU resources, and did not access the frozen heldout file. All additional numerical analyses below were performed in memory against existing source and archived artifacts. The report itself is delivered here.

---

# Evidence map and version boundaries

To keep the line-level references readable, the following aliases denote exact filesystem roots.

| Alias | Absolute path |
|---|---|
| `V` | `/data/workspace/yanmy/wg_v15_algo` |
| `Q` | `/data/workspace/yanmy/wg_qwen4_eval` |
| `M` | `/data/workspace/yanmy/wg_m2_verify` |
| `W` | `/data/workspace/yanmy/witnessgraph_v1` |
| `R` | `/data/workspace/yanmy/wg_m2_run` |
| `D` | `/data/workspace/yanmy/decision_eval_20261208` |
| `H` | `/data/workspace/yanmy/ontologybench_followup/OntologyBench/harness` |
| `P` | `/tmp/ob_paper/paper.txt` |

Additional directory abbreviations used throughout the report:

- `VR` = `V/wg_experiments/results/v15_full_acceptance`
- `QR` = `Q/wg_experiments/results/qwen4_thinking_ours`
- `QB` = `Q/wg_experiments/results/qwen4_stage_b_fdabench5`
- `VD` = `V/wg_experiments/results/v15_p012_dev`
- `MO` = `M/wg_experiments/results/m2_ob_dev18_clean`
- `MB` = `M/wg_experiments/results/m2_burr_dev20_clean`
- `A` = `V/wg_experiments/autonomous/qwen4_drop_rootcause_codex.md`
- `E` = `V/wg_experiments/autonomous/qwen4_t2_engineering_audit_codex.md`
- `F` = `V/wg_experiments/autonomous/qwen4_t2_engineering_fixes_report.md`

Unless prefixed by a different repository, implementation references are relative to `V/witnessgraph/`. Thus `candidates/keys.py:159–236` means `/data/workspace/yanmy/wg_v15_algo/witnessgraph/candidates/keys.py`, lines 159–236.

For repeated archive citations, these are the exact files used for reconstruction:

| Evidence | Location |
|---|---|
| OB-99 individual results | `{VR,QR}/ob99/{wg_27b_auto,wg_qwen4}/scores-11metrics/runs.jsonl:1–99`, matching the corresponding arm |
| RelBench-10 individual results | `{VR,QR}/relbench10/{arm}/scores-11metrics/runs.jsonl:1–10` |
| Burr results | `{VR,QR}/burr58/records.jsonl:1–58` |
| Full T2 results | `{VR,QR}/ob_t2_311/eval.jsonl:1–933` |
| DABstep results | `VR/dab_open200/records.jsonl:1–200`, `QR/dab_open200/records.jsonl:1–202` |
| Build and routing telemetry | `{VR,QR}/{ob99,burr58,dab_open200}/{arm}/builds/<unit>/build.json`, particularly `snapshots`, `epochs`, `llm_usage`, `validation.expected_views` |
| RelBench build telemetry | `{VR,QR}/_relbench_builds/{arm}/<unit>/build.json` |
| Native graph | Corresponding `build.json:9–13` snapshot references, followed by `snapshots/<snapshot-id>/patch.json:1` |
| Published OB output | Corresponding `snapshots/<snapshot-id>/ob/model.{semantic_model,ontology,mapping}.yaml` |
| Official objective calculation | `H/scripts/score_report_11metrics.py:29–115` |
| Official semantic join scoring | `H/eob_t1/score/core.py:180–282,347–348,573–640` |

## Version provenance matters

| Code or experiment | Actual state |
|---|---|
| Current v1.5 repository | HEAD `97775b64937a1d1b55f16be027d39d67689ee867`. The relevant algorithm lineage includes P0 `23470b0`, P1 `1bfa652`, P2 `bc51abb`. |
| Current Qwen4 repository | HEAD `5a7777a52a8febe0509de9edd8fb987c24f9ee7a`, based on B0 `d7372c8`. It does not already contain the complete v1.5 P0/P1/P2 line. |
| Historical full Qwen4 run | `3e58b00`, confirmed by `QR/revisions.log:1–2`. |
| Qwen4 Stage B five-lake experiment | `5a7777a`, confirmed by `QB/stage_b.log:1–23`. |
| Historical clean mixed experiment | M2 implementation with `R/m2_profile.json`, `WG_M2_POLICY=skip_det`, mixed routing enabled, neural and global Decision paths disabled. |
| v1.5 acceptance | `WG_M2_POLICY=m2`, budget ratio 0.5, `V/m2_profile_v3.json`, protected structural tasks, mixed D2 disabled. |

Sources include `VR/run_all.sh:8–16`, `Q/wg_experiments/bin/qwen4_env.sh:12–14`, `R/run_clean_suite.sh:5,18–21,40–43,57–71`, `R/clean_suite.log:6–24,30–48` and `VR/FINAL_V15_27B_REPORT.md:5–24`.

**There is no archived full benchmark for the exact proposed combination of v1.5, all eight Qwen4 fixes and D2 fusion.** The live benchmark mentioned in the request was left completely undisturbed.

---

# 1. Exact capabilities and structural properties

## 1.1 The native Decisions API

### Verified request contract

The WitnessGraph client implements the following logical request shape.

```json
{
  "model": "gemini-decision-2",
  "input": "Shared schema, candidate descriptions and physical evidence",
  "questions": {
    "q0": {
      "type": "choice",
      "instructions": "Which interpretation is best supported?",
      "criteria": {
        "v0": "First candidate interpretation",
        "v1": "Second candidate interpretation",
        "ABSTAIN": "Evidence is insufficient to distinguish them"
      }
    },
    "q1": {
      "type": "choice",
      "instructions": "Is the separate proposed relationship semantically valid?",
      "criteria": {
        "YES": "Supported semantic reference",
        "NO": "Coincidental overlap"
      }
    }
  }
}
```

The local route is `POST /v1/decisions` on loopback port 8003.

The proxy extracts only `model`, `input`, and `questions` into the upstream payload. The native upstream route in the referenced implementation is `/v1beta/decisions`.

The preserved response structure is:

```json
{
  "answers": {
    "q0": {
      "type": "choice",
      "choice": "v0",
      "confidence": 0.72,
      "probabilities": {
        "v0": 0.72,
        "v1": 0.18,
        "ABSTAIN": 0.10
      }
    }
  },
  "usage": {
    "total_input_tokens": 450,
    "total_output_tokens": 0,
    "total_tokens": 450,
    "input_tokens_by_modality": [
      {"modality": "text", "tokens": 450}
    ]
  }
}
```

The numerical values above illustrate the response schema.

**Sources**

- `W/.tmp/vllm_services/decision2_lb_8003.py:16–27,35–58,61–91,115–158`
- `V/witnessgraph/induction/client.py:707–726,758–790,792–826`
- `/data/workspace/yanmy/DynaGraph-Adaptive/baselines/jev_router_v3.py:72–73`

### What the proxy actually guarantees

| Property | Verified behavior |
|---|---|
| Shared context | One `input` string is shared by keyed questions in the same request. |
| Batching | Supported natively. WitnessGraph currently uses batches of 16 attribute assertions and 12 neural join assertions. |
| Response addressing | An `answers` dictionary keyed by question ID. |
| Choice distribution | A probability dictionary over the named criteria, a selected choice and confidence. |
| Response validation | The wrapper checks that `answers` is a dictionary. It does not comprehensively validate question coverage, distribution normalization or criterion identities. |
| Cache | SQLite, keyed by SHA-256 of canonicalized model/input/questions JSON. |
| Cache hits | Stored response returned with `_cached=true`. |
| Request ordering | JSON dictionary keys are sorted during canonicalization. Reordering dictionary insertion alone will generally produce the same cache key. |
| Retries | Up to five upstream attempts, including backoff for retryable failures. Certain HTTP client/authentication errors fail immediately. |
| Timeout | Local wrapper clamps the supplied timeout to 5–45 seconds. Upstream requests use a separate timeout and retry loop. |
| Response-size limit | The current WitnessGraph HTTP client reads at most \(2^{20}\) bytes. |
| Observability | Cache entries contain response and creation time. They do not establish per-call latency, upstream billing or how often a cached response was reused. |

Sources are `decision2_lb_8003.py:39–58,61–91,115–158` and `induction/client.py:47–55,711–726`.

The proxy is a local access point for a remote service. Future experiments must treat schema names, evidence samples and document excerpts sent through it accordingly.

---

## 1.2 What the actual archived D2 cache establishes

I reconstructed a consistent read-only in-memory view of the SQLite database and its committed WAL frames. The database integrity check returned `ok`. I did not open the database through an ordinary writable SQLite connection.

**Archive:** `W/.tmp/vllm_services/decision2_cache.sqlite`, together with its existing `-wal` file, table `cache`, rows identified below by SQLite `rowid`.

| Observed property | Archived value |
|---|---:|
| Cached responses | **2,766** |
| Model | `gemini-decision-2` throughout |
| Total input tokens | **1,976,243** |
| Total output tokens | **0** |
| Total answered questions | **4,278** |
| `choice` answers | 4,176 |
| Numeric `noul` answers | 102 |
| Single-question requests | 2,309 |
| Single-question request share | **83.5%** |
| Minimum/maximum observed questions per request | 1 / 16 |
| Minimum/maximum observed input tokens | 67 / 5,441 |
| Observed choice cardinalities | 2–15, with some intermediate cardinalities absent |
| Largest observed probability normalization error | \(4.44\times10^{-16}\) |
| Choice confidence equals maximum probability | All observed choice answers |
| Selected choice equals an argmax | All observed choice answers |

Examples suitable for independent inspection:

- `rowid=1498` contains 16 questions with 1,682 input tokens.
- `rowid=2771` contains 5,441 input tokens and four questions.
- `rowid=2674` contains a 15-way choice.
- `rowid=2672` contains numeric `noul` responses with `noul` and `confidence` fields.
- `rowid=1118,1260,1572` contain choice distributions relevant to the historical M2 guard decisions examined later.

This is substantial evidence of native probability availability and zero generated-token accounting.

It establishes **numerical coherence**. It does **not establish semantic calibration**.

For example, a model that consistently assigns probability 0.95 to wrong entity associations can still have perfectly normalized distributions and internally consistent `choice` and `confidence` fields.

### Limits, latency and price

The evidence supports a more conservative specification than the original request assumes.

| Quantity | Defensible conclusion |
|---|---|
| Supported question types | `choice` is verified end-to-end in WitnessGraph. Numeric `noul` responses are verified in the cache. I could not establish a complete D2 numeric-input specification from the inspected sources. |
| Maximum context | Unknown vendor limit. At least 5,441 input tokens were observed successfully. |
| Maximum batch size | Unknown vendor limit. At least 16 questions were observed successfully. |
| Maximum criteria per choice | Unknown vendor limit. At least 15 were observed successfully. |
| D2 latency | `R/seq_decision_design/prompt.md:16` reports approximately 0.3–0.5 seconds. The routing profiles assume roughly 0.45–0.55 seconds. Neither supplies an independently measured cold-request latency distribution. |
| D2 input-token price | **Unverified from the permitted local evidence.** |
| D1 price | The archived D1 implementation explicitly records $0.10 per million input tokens and zero output-token cost. |
| D1 choice cardinality | The archived D1 client documents 2–255 choices. This cannot automatically be transferred to D2. |

Relevant evidence:

- `D/dabstep_eval/gemini_decision.py:3–5,68–71,244–253,275–279`
- `V/m2_profile_v3.json:15–55`
- `R/m2_profile.json:39–63,117–140`
- `R/seq_decision_design/prompt.md:16`

The correct cost expression until the D2 tariff is independently established is

\[
C_{\mathrm{D2}}=
r_{\mathrm{D2}}
\frac{N_{\mathrm{billable\ input}}}{10^6},
\]

where \(r_{\mathrm{D2}}\) is the verified price per million input tokens.

The complete cache represents \(1.976243r_{\mathrm{D2}}\) in hypothetical uncached input-token charges. The D1 rate would imply about $0.198, but that is a **scenario calculation**, not a D2 invoice.

---

## 1.3 Structural comparison with the two generative models

| Dimension | Qwen3.8-27B | Qwen4-35B-A3B | Gemini Decision-2 |
|---|---|---|---|
| Model mechanism | Dense FFN causal language model | MoE causal language model | Native bounded decision interface |
| Core parameter description | 27B, 64 layers | 35B, 3B active, 40 layers, 256 experts with 8 routed and 1 shared | Internal architecture unverified |
| WitnessGraph configuration | Thinking disabled, temperature 0 | Thinking enabled, high effort, temperature 1.0 | Explicit criteria over discrete choices |
| Output representation | Generated JSON/text | Generated reasoning and JSON/text | Keyed probabilities and choices |
| Open AST construction | Yes | Yes | No verified native capability |
| Open semantic description | Yes | Yes | No verified native capability |
| Direct categorical distribution | Not exposed by the current WG client | Not exposed by the current WG client | Yes |
| Shared-context independent decisions | Requires custom prompting and generated output protocol | Same, plus reasoning overhead | Native questions dictionary |
| Output schema errors | Possible | Material observed problem | Removes generative JSON production for ordinary choices, while transport and binding errors remain possible |
| Semantic correctness | Requires verification | Requires verification | Requires verification and calibration |
| Natural role | Propose explanations and novel executable hypotheses | Reason about difficult document programs and conflicts | Score enumerated hypotheses, prioritize verification, estimate selective risk |

Sources:

- `/data/workspace/yanmy/models/Qwen/Qwen3.8-27B-FP8/README.md:41–60`
- `/data/workspace/yanmy/models/Qwen/Qwen4-35B-A3B-FP8/README.md:40–68`
- `V/witnessgraph/induction/client.py:58–60`
- `Q/witnessgraph/induction/qwen4.py:20–33,113–170`
- `A:57–91`

### What actually went wrong with Qwen4

Across the archived Burr-58 and OB-109 graph-building calls:

\[
\frac{1,888,886}{2,040,080}=92.59\%
\]

of completion tokens were reasoning tokens.

There were 3,532 completions. Every recorded completion finished with `stop`. The archived evidence provides essentially no support for length truncation as the principal explanation for the regression.

| Workload | B0 repairs | Qwen4 repairs | B0 schema invalid | Qwen4 schema invalid |
|---|---:|---:|---:|---:|
| Burr-58 | 29 | 184 | 1 | **26** |
| OB-99 | 101 | 439 | 1 | **46** |
| RelBench-10 | 8 | 46 | 0 | 2 |

Of the 72 terminal schema failures on Burr and OB-99, **53 were simple entity naming requests**. Burr had zero terminal association errors.

Sources:

- `A:83–131`
- `QR/burr58.trace.jsonl:1–661`, including `440–441,447–448`
- `QR/ob99.trace.jsonl:1–2643`
- `QR/relbench10.trace.jsonl:1–228`
- `QR/ob109/summary.json:15–31`

The traces support a median Qwen4 build completion latency of approximately 3.27 seconds on Burr and 3.53 seconds across OB-109, with long tails. These are per-completion measurements under that archived service configuration.

The 26× and 46× numbers are **ratios of terminal error counts**, with different numbers of calls and routed tasks. They should not be generalized into universal model error-rate multipliers.

**Implication.** D2 is structurally well suited to eliminating generated JSON for bounded choices. P0 already eliminates much of the highest-volume naming problem without any model expense. That programmatic baseline must remain in the comparison.

---

# 2. Complete end-to-end pipeline disassembly

## 2.1 Execution structure

The current pipeline can be summarized as

```text
SourceRegistry + declarations
        │
        ▼
Recovery → physical tables → compatible folded families
        │
        ▼
Keys / FDs / attributes / bundles / guards / joins
        │
        ├── Optional embeddings, reranker and neural review
        │
        ▼
Finite decision domains + hard compatibility factors
        │
        ▼
MAP search ↔ witness verification ↔ certified conflict clauses
        │
        ▼
Reverse feasibility proofs + deterministic structural review
        │
        ▼
Epoch 0 native graph
        │
        ├── Epoch 1 naming, properties, structure, document programs
        │           ↓ re-solve, replay, verify
        │
        └── Epoch 2 structural review, conflict arbitration, policies
                    ↓ re-solve, verify or roll back
        ▼
Native contract + publication projection + readback
        │
        ├── Burr mapping
        ├── OB three-layer Ossie YAML
        └── DABstep executable catalog
                    │
                    ▼
        Question-conditioned downstream consumption
```

The controlling sequence is `build.py:_relations:53–82`, `_keys:85–92`, `_full:95–135`, `_build:138–156`, `build:159–170`, and `induction/engine.py:induce:112–250`.

One easily missed naming issue is that the existing `l0_dm` build mode means **direct mapping**. It is not the requested new L0 plus Decision Model mode.

---

## 2.2 Measured baseline and cost

### Full archived workloads

| Workload | v1.5 27B | Historical Qwen4 | Interpretation |
|---|---:|---:|---|
| Burr-58 mapping macro F1 | **0.766766** | 0.713552 | Large structural-modeling regression |
| Burr real-four mapping | **0.483275** | 0.4758 | Both outperform the older B0 real-four result of 0.4693 |
| Burr naming macro F1 | 0.58697 | 0.55958 | Programmatic naming is a credible baseline |
| OB-109 equal-dataset objective | **0.371863** | 0.366487 | Small aggregate difference |
| OB-109 equal-unit objective | 0.4141 | 0.407642 | Distinct weighting |
| DABstep official | 86/200 | 86/200 | Equal score, considerably different behavior |
| OB T2 raw | 0.546134 | 0.683269 | Qwen4 is a stronger downstream baseline |
| OB T2 predicted | 0.608878 | 0.694109 | Incremental gain differs greatly |
| OB T2 gold | 0.680582 | 0.737102 | Verified semantics remain useful overall |
| Predicted improvement | **+6.274 pp** | **+1.084 pp** | \(p=.0209\) and \(p=.6191\), respectively |

The historical v1.5 acceptance decision was a rollback to B0 for subsequent 35B testing. Its downstream retention lines were a predicted score of 0.615 or +7.5 percentage points over raw. Neither was achieved.

Moreover, 6 of the 6.9268 question-score points lost against the earlier v1.4 predicted arm were associated with changed answer coverage. The paired version comparison had \(p=.2504\).

Sources:

- `VR/FINAL_V15_27B_REPORT.md:5–24,30–58`
- `VR/ob109/summary.json:3–23`
- `QR/ob109/summary.json:3–31`
- `{VR,QR}/burr58/summary.json:3–50`
- `{VR,QR}/dab_open200/summary.json:3–110`
- `QR/ob_t2_311/official_paired_report.txt:3–5`
- `E:19–64`

### Construction costs

| Workload | 27B calls | Q4 calls | 27B tokens | Q4 tokens | 27B build seconds | Q4 build seconds |
|---|---:|---:|---:|---:|---:|---:|
| Burr-58 | 268 | 661 | 233,619 | 860,420 | 496.1 | 1,472.1 |
| OB-109 | 1,468 | 2,871 | 823,618 | 3,098,898 | 2,745.3 | 7,498.5 |
| DABstep shared context | 135 | 187 | 132,266 | 405,553 | 153.3 | 1,912.7 |

These are recorded build-time totals rather than estimates of GPU-hours or dollars.

Aggregating individual `build.json` epoch timings produces the following further localization.

| Workload | Epoch 0, 27B/Q4 | Epoch 1, 27B/Q4 | Epoch 2, 27B/Q4 |
|---|---:|---:|---:|
| Burr-58 | 44.1 / 43.0 s | 243.1 / 1,212.4 s | 16.4 / 15.6 s |
| OB-109 | 603.6 / 1,301.8 s | 1,271.2 / 4,918.1 s | 23.9 / 23.9 s |
| DABstep | 2.9 / 3.5 s | 147.6 / 1,679.5 s | 2.4 / 229.3 s |

Epoch 0 uses the sum of the internal construction timers. Epoch totals exclude portions of the encompassing build and release process. They must not be interpreted as a full additive decomposition of elapsed job time.

Sources are `induction/engine.py:103–119,128–155,239–246`, the individual archive `build.json` files, and `VR/FINAL_V15_27B_REPORT.md:60–99`.

**The largest accessible cost reduction is in Epoch 1.** The strongest evidence for eliminating model work concerns redundant annotation and naming.

---

## 2.3 Where the objective is actually missing

### OB-109 error inventory

I reconstructed the individual metrics from the 109 archived scoring records per arm.

The last column estimates each metric’s share of the v1.5 missing objective relative to a perfect objective. It applies the official dataset, layer and applicable-metric weighting. The calculation uses the archived rounded component values, giving approximately 0.371936 rather than the more precise official 0.371863.

These are **objective-gap shares**. They are not independent causal fractions of pipeline errors.

| Metric | v1.5 evidence | Qwen4 evidence | v1.5 objective-gap share |
|---|---|---|---:|
| Parsing | 682/1,010 correct | Same | 3.14% |
| Lenient grain | 655 exact + 225 alternative, 3,703 gold | 609 + 180 | 3.40% |
| Semantic joins | 696 effective / 1,221 predicted | 692 / 1,214 | 5.65% |
| Attribute semantics | Units 722/935, labels 3/686, NA 5/39,076 | 721, 10, 5 on same denominators | **11.36%** |
| Metrics | 102 loose gold hits, 607 predicted, 510 gold | 103 / 623 / 510 | 7.56% |
| Column binding | 4,664 / 14,561 / 63,223 | 4,494 / 12,695 / 63,223 | 8.61% |
| Concept matching | 682 / 1,323 / 1,113 | 627 / 1,126 / 1,113 | 9.19% |
| Conditional mappings | 4 / 70 / 107 | 4 / 37 / 107 | 9.23% |
| Relations | 346 / 948 / 1,138 | 340 / 872 / 1,138 | **12.18%** |
| Hierarchy | 31 / 197 / 361 | 31 / 332 / 361 | **15.29%** |
| Executable constraints | 2,329 / 4,192 / 29,250 | 2,311 / 4,235 / 29,250 | **14.39%** |

For ordinary matching rows, the triplet is matched/predicted/gold. The metrics scorer separately computes loose prediction and gold coverage. Its reported `tp` cannot be divided by predictions to recover its precision in general.

Supporting scorer code:

- `H/eob_t1/score/core.py:457–522,565–640,658–721`
- `H/eob_t1/score/layers.py:666–687,707–775,837–855`
- `H/eob_t1/score/parsecheck.py:149–225`
- `H/scripts/score_report_11metrics.py:29–115`

Three scientific observations follow.

1. **Verification precision is only one part of the problem.** Hierarchy, relations, constraints, conditional mappings and column binding collectively represent a very large missing-coverage problem.
2. **A re-ranker cannot recover absent hypotheses.** Only four corresponding conditional mappings matched across the full corpus.
3. **Pooled numbers can be extremely misleading.** For example, the v1.5 astronomy lake alone contributes 1,310,617 gold join edges and receives zero predicted joins. Most of that enormous file-level denominator is irrelevant to the ordinary notion of a human choosing an FK target.

The latter evidence appears in `VR/ob99/wg_27b_auto/scores-11metrics/runs.jsonl:95,98–99`.

### Burr-58 error inventory

For v1.5, the mapping component scores are approximately 0.8042 class, 0.7059 relation and 0.7902 attribute.

Their contributions to the missing macro score are approximately:

| Mapping component | v1.5 missing-score share | Qwen4 missing-score share |
|---|---:|---:|
| Class mapping | 28.0% | 25.0% |
| Relationship mapping | **42.0%** | **47.2%** |
| Attribute mapping | 30.0% | 27.8% |

This supports attention to association publication and logical relationships. It does not justify treating all relationships as equally uncertain.

---

## 2.4 Native decision-slot census

This is the most important structural measurement for deciding where D2 can actually intervene.

I enumerated `DecisionSlot` objects in the initial and final archived native snapshots, using their actual `kind`, `domain`, `selected`, `backbone` and evidence references.

`U` below means `UNDERDETERMINED` under the current reverse-feasibility proof.

| Slot | OB-109 v1.5 | Burr-58 v1.5 | Intervention opportunity |
|---|---:|---:|---|
| `identity` | 1,013 total, **509 U** | 248 total, 5 U | Large OB choice population |
| `entity_bundle` | 288 total, **146 U** | 37 total, 22 U | Genuine structural choice |
| `guard` | 327 total, **121 U** | 43 total, 22 U | Important conditional-semantics population |
| `association` | 87 total, 7 U | 74 total, **30 U** | Especially relevant to Burr |
| `entity_layout` | No active ambiguous population | 24 total, 13 U | Sparse, mostly Burr |
| `join_key` | 1,419 total, **142 U, all OFF** | 502 total, **78 U, all OFF** | Semantic publication needs a new decision |
| Active `join_key` | **1,117, all determined** | **395, all determined** | Current utility cannot change them |
| `cardinality` | 1,419 total, 158 U, 16 active U | 502 total, 180 U, 102 active U | Separate active multiplicities from inactive links |
| `family` | 46 U in 24 lakes | No comparable population | Semantic interpretation of folded scans |
| `zero_denominator_policy` | 863 final U | 212 final U | Usually a policy-default problem |
| `interval_boundary` | 862 final U | 212 final U | Usually no evidence for an automatic change |
| `deduplication` | 1,419 final U | 502 final U | Default `NONE` |
| `multiplicity` | 1,419 final U | 502 final U | Default `ALL_MATCHES` |
| `multi_match_reducer` | 1,419 final U | 502 final U | Default `KEEP_BAG` |
| `null_policy` | 1,420 final U | 502 final U | Default `SQL3VL` |
| Document program `ON/OFF` | 3 final programs | 0 | Tiny OB coverage |

The OB initial and final join-slot multisets, including domains, backbone and selections, were identical. In the historical Qwen4 run, 1,110 active OB joins were similarly determined, with 143 underdetermined links `OFF`.

The telemetry also reports **zero underdetermined-to-determined resolutions** across the enumerated v1.5 and Qwen4 induction epochs. A model-selected alternative and a newly proved structural fact therefore need very different accounting.

Source anchors for the slot census are `candidates/topology.py:71–100,103–144,182–252,296–320,604–678`, `candidates/contracts.py:41–85`, `induction/enrichment.py:19–80,120–139`, `induction/engine.py:231–236`, and the native snapshot archive paths defined above.

### The actual dev populations

| Decision | OB-dev18 P012 | Burr-dev20 P012 |
|---|---:|---:|
| Underdetermined identity | 143 across 18 lakes | 4 across 2 units |
| Identity domain contains a logical candidate, U subset | 3 | 3 |
| Underdetermined association | 1 | 19 across 4 units |
| Underdetermined entity bundle | 27 across 12 lakes | 20 across 4 units |
| Underdetermined guard | 19 across 6 lakes | 12 across 4 units |
| Underdetermined layout | 0 | 13 across 3 units |
| Underdetermined join, currently OFF | 55 across 7 lakes | 77 across 2 units |
| Active underdetermined cardinality | **0** | 94 across 4 units |
| Active physical relationships | 212 | 350 |

Sources are `VD/{ob_dev18_p012,burr_dev20_p012}/wg_27b_auto/builds/<unit>/build.json` and their initial `patch.json:1` files.

The small number of independent units is crucial. Fourteen of the 19 Burr-dev20 ambiguous associations originate in one unit, and 86 of the 94 active underdetermined cardinalities originate in another.

A large apparent slot-level sample can have very low effective statistical power.

---

# 2.5 Master pipeline classification table

The following tables cover the material atomic decision points exposed by the inspected implementation. Deterministic substeps with the same input, invariant and verification contract are grouped together.

**Decision types**

- `Proof` — deterministic computation, validation or certified constraint.
- `K` — bounded categorical choice.
- `Pair` — pairwise semantic or retrieval scoring.
- `Set` — subset or multiple compatible selections.
- `Cal` — calibration, risk or continuous prioritization.
- `Gen` — open generation or synthesis.

**Suitability**

- `NONE-Symbolic` — preserve programmatic ownership.
- `NONE-GenLLM-Only` — an open proposal requires generation if the program lacks a template.
- `LOW` — technically possible, weak expected value.
- `MEDIUM` — plausible experiment with material limitations.
- `HIGH-Native` — naturally expressed as a Decisions API question.
- `HIGH-Hybrid` — requires physical verification or generative proposal and D2 scoring together.

The individual archives do not record counterfactual error attribution for every function. Where a precise atomic share cannot be measured, I give the narrowest supported error population or cost exposure. Assigning finer percentages would fabricate evidence.

---

## Stage 0 — Recovery, folding and layout

| Atomic decision and source | Type and current mechanism | Observed bottleneck | D2 suitability and reason |
|---|---|---|---|
| Source registration and provenance — `registry.py:SourceRegistry:77–176` | Proof. Path validation, registration, file hashing and manifests. | Every build depends on correct identity. No measured model-addressable error share. | **NONE-Symbolic**. Byte identity is objective. |
| DDL binding and direct mapping — `direct.py:_check_tables:51–118`, `build_direct:146–253`, `evidence/ddl.py:187–286` | Proof. Bind schema, columns, declared PK, UNIQUE, FK and expressions. | Burr relies heavily on these declarations. | **NONE-Symbolic**. Preserve declared semantics and contradictions. |
| Reader dispatch — `recovery/__init__.py:recover:9–29` | K. Format-dependent reader or resource registration. | 98 OB files were unmodelled. Exact reader-specific causal share unavailable. | **LOW**. Signature and parser support dominate. |
| Encoding and delimiter — `recovery/detect.py:_rank:296–307`, `_candidates:317–330`, `probe:333–381` | K. BOM or three encodings, four delimiters, bounded probe. | Both models share 682/1,010 successful parse outcomes. | **LOW**. Validate alternative readers first. |
| Preamble and header depth — `recovery/detect.py:compose_header:119–153`, `_depth:156–202` | K. Skip 0–32 records, depth 0–4. | Part of 230 wrong parses. | **MEDIUM**. Score tied, independently replayable header interpretations. |
| Table blocks, continuations and footers — `recovery/detect.py:205–293` | Set. Type changes, gaps, blocks, repeated structure, at most 16 blocks. | Of 230 wrong parses, 123 retained the expected row count and 107 did not. | **MEDIUM**. Semantic title/footer classification may help when physically admissible alternatives exist. |
| Strict CSV, Arrow ingestion and recovery — `recovery/delimited.py:104–243,246–393,396–425` | Proof. Decode, account for rejected records, blank rows, trailing malformed records and EOF certification. | Partial or uncertified recovery constrains later publication. | **NONE-Symbolic**. Never grant completeness based on plausibility. |
| Bulk partition ingestion — `recovery/delimited.py:_bulk:428–465`, `_group:468–477`, `read_many:480–503` | Proof. Batch compatible files and isolate failures. | Potential construction-time burden on large lakes. | **NONE-Symbolic**. Algorithmic batching. |
| XLSX used ranges, merged headers, notes and formulas — `recovery/xlsx.py:_sheet:68–161`, `read_xlsx:164–176` | Set/K. Occupied runs, header inference and cached cell handling. | Biomedical illustrates workbook/worksheet ambiguity. | **MEDIUM** for selecting among complete candidate blocks. **NONE-Symbolic** for cell extraction. |
| Parquet and JSON shape — `recovery/columnar.py:17–109`, `recovery/json_records.py:77–157` | Proof/K. Columnar read, record arrays, dictionaries, nested arrays, decimal and missing-value handling. | The OB compiler later restricts supported JSON layouts. | **LOW**. Improve representational coverage before scoring. |
| Type and decimal inference — `recovery/datatypes.py:13–100` | Proof. Safe conversions, calendar recognition and padded-ID protection. | OB datatype agreement is 50,208/50,565 for both model families. | **NONE-Symbolic** for physical types. Semantic roles belong in later stages. |
| Record accounting and completeness — `recovery/tables.py:Accounting.check:27–33`, `Recovery.completeness:87–96` | Proof. Full, partial, sampled or unavailable scope. | Propagates to all later evidence. | **NONE-Symbolic**. |
| Physical family formation — `recovery/folding.py:path_template:29–38`, `_compatible:41–50`, `fold_families:68–93` | Pair/Set. Compatible paths, readers, typing, units and Jaccard ≥0.9. | 46 family interpretation slots in OB-109. | **MEDIUM** on ambiguous semantic grouping after physical compatibility checks. |
| Logical source scan and bag provenance — `recovery/folding.py:LogicalSourceView.scan:108–139` | Proof. Row-preserving union with physical provenance. | Incorrect abstraction can multiply downstream file-level relationships. | **NONE-Symbolic**. |
| Event overlap and partition interpretation — `recovery/folding.py:canonical_events:155–227`, `candidates/topology.py:633–648` | Proof + K=4. `DISTINCT`, disjoint partitions, overlapping windows, snapshot versions. | v1.5 selected 21 distinct, 12 disjoint, 13 overlapping. All 46 U. | **HIGH-Hybrid** for interpretation. No semantic model may deduplicate the bag without proof. |
| Physical binding and glob exactness — `recovery/folding.py:PhysicalBinding.verify:246–255`, `compile_physical_family:258–299` | Proof. Exact contributor sets and bindings. | Large gap between native and scorer-expanded join counts. | **NONE-Symbolic**. This needs stricter scope accounting. |
| `PERIOD` and repeated group detection — `recovery/layouts.py:_period:33–53`, `unpivot_candidates:56–97` | Set/K. ≥4 distinct periods, ≥60% eligible columns, compatible types, or ≥2 contiguous ordered groups. | 26 period-family views in v1.5 OB, 16 exact and 10 retaining wide representation with structural loss. | **HIGH-Hybrid** for deciding time-series versus generic repeated labels. Require reversible expansion. |
| `TRANSPOSE` eligibility — `recovery/layouts.py:transpose_candidate:111–137` | K. Header-inclusive geometry 2–16 rows, 4–512 columns, identifier first column and homogeneous row types. | Six archived v1.5 transposes were exactly projected. | **MEDIUM**. Small observed opportunity. |
| Unpivot execution and lineage — `recovery/layouts.py:unpivot_group:140–165`, `compiler/ob_checks.py:336–372` | Proof. Preserve IDs, ordinals, cell contribution and physical mapping. | No supported DM-specific gain. | **NONE-Symbolic**. |

The parsing numbers are identical across the historic 27B and Qwen4 builds. For example, `VR/ob99/wg_27b_auto/scores-11metrics/runs.jsonl:95,99` contains major legal and biomedical recovery deficits. Neither the present induction router nor the old D2 adapter operates on these decisions.

**Stage 0 verdict.** Keep recovery deterministic. Introduce semantic scoring only when two or more complete and reversible interpretations survive. The first experiment should defer this work until the higher-volume Stage 1 and Stage 4 decisions have been evaluated.

---

## Stage 1 — Candidate generation and local evidence

### 1A. Identity, keys and entity decomposition

| Atomic decision and source | Type and current mechanism | Observed bottleneck | D2 suitability and reason |
|---|---|---|---|
| Column profiling — `candidates/keys.py:_profile:124–156` | Proof. Dictionary encodings, NDV, nulls and samples. | 3,420 UCC evidence objects in v1.5 OB initial graphs. | **NONE-Symbolic**. |
| Declared key treatment — `candidates/keys.py:discover_keys:159–198` | Proof. Uncapped declared keys, PK and nullable uniqueness semantics. | Burr declarations are central physical evidence. | **NONE-Symbolic**. |
| Composite UCC enumeration — `candidates/keys.py:198–236`, `config.py:34–37` | Set. Up to width 3 over 24 retained columns, 16 inferred UCCs, sample collision pruning and full verification. | Can miss wide or low-ranked composite grains. | **MEDIUM** for proposing which overlooked combinations to test. Verification remains exhaustive over each nominated combination. |
| Identifier lexical role — `candidates/keys.py:identifier:26–29`, `identifier_role:257–271` | K. Name, affix and role heuristics. | Numeric IDs and measures can share domains. | **HIGH-Native** for ambiguous identifier, dimension, code or measure classification. |
| Logical roles and subjects — `candidates/keys.py:logical_roles:296–318`, `logical_subject:321–353` | Set/K. Exact dependencies, descriptive attributes, supported subject and tie rules. | Only nine of 1,013 full OB identity domains contain any `LOGICAL` candidate. | **HIGH-Hybrid**. Better proposal coverage is more important than selecting the current few candidates. |
| Identity selection — `candidates/topology.py:_identity:103–144` | K. Primary first, otherwise declarations, up to four inferred candidates, logical subject and `UNRESOLVED`. Observed OB cardinality 1–6. | 509 U on OB. Q4 left 96 of the matched 487 OB-99 routed identities unresolved versus zero for B0. | **HIGH-Native** among admissible candidates. Physical grain must be separately preserved. |
| Exact and approximate FD detection — `verify/structural.py:fd:67–99`, `candidates/bundles.py:111–152` | Proof. Repeated support ≥10%, ≥2 groups, at least 8 non-null rows, approximate error ≤5%. | 1,528 approximate-FD evidence objects in v1.5 OB. | **NONE-Symbolic**. |
| Projection proposal — `candidates/bundles.py:_roles:65–81`, `_eligible:84–103`, `_projections:111–152` | Set. Candidate subjects, attributes, FD and compression evidence. | Sparse concept and column-binding coverage. | **HIGH-Hybrid** for deciding which supported projection denotes a separate business subject. |
| Joint projection composition — `candidates/bundles.py:joint_projections:42–62` | Set/Proof. Positive, compatible and disjoint projected attributes. | P1 can expose subjects hidden by a single projection. | **NONE-Symbolic** for disjointness, **MEDIUM** for choosing semantically compatible groups. |
| Bundle selection — `candidates/bundles.py:discover_bundles:155–170`, `candidates/topology.py:611–629` | K. `SINGLE`, projected entities, co-located roles and layouts. Observed OB 2–8 alternatives. | 146 U OB, 22 U Burr. 27 OB domains exceed the ordinary six-option model cap. | **HIGH-Native** after complete candidate presentation. Preserve a well-defined `SINGLE` baseline. |
| Logical endpoint co-location — `candidates/joins.py:_shared_role:884–924`, `_acyclic:931–950`, `_endpoints:953–996`, `discover_logical:999–1034` | Pair/Set. Shared ID role, descriptive evidence, acyclic endpoint discovery and same-row relations. | v1.5 published 28 same-row relation views with structural loss in OB. | **HIGH-Hybrid**. D2 can score semantic relatedness. It cannot create an equality join that does not exist. |

### 1B. Attributes, sentinels and measures

| Atomic decision and source | Type and current mechanism | Observed bottleneck | D2 suitability and reason |
|---|---|---|---|
| Unit parsing — `candidates/attributes.py:canonical_unit:67–69`, `header_unit:79–97`, `unit_field:100–104`, `_value_unit:107–127` | K/Proof. Lexical unit recognition and value affixes. | 722/935 unit matches, concentrated across uneven file groups. | **HIGH-Native** for choosing from grounded units. Program confirms spelling, scale and scope. |
| Dynamic unit source — `candidates/attributes.py:observe_attributes:276–319` | Pair. Sibling unit columns and associated measurement fields. | A variable unit can invalidate an otherwise computable aggregation. | **HIGH-Hybrid**. Confirm source ownership and unit diversity. |
| Declared finite domain and bounds — `candidates/attributes.py:_declared:190–199` | Proof. Declared enum or comparison. | Constraints have substantial missing coverage. | **NONE-Symbolic** for explicit declarations. |
| Inferred enum eligibility — `candidates/attributes.py:_small_domain:143–149`, `_observe:202–253` | K/Set. Complete small-domain observations, nonnull and frequency requirements. | 1,172 accepted enum annotations on v1.5 OB. Historical D2 removed 11 accepted enums on dev18. | **HIGH-Hybrid** for distinguishing a semantic closed domain from observed finite support. **High regression risk.** |
| Text NA detection — `candidates/attributes.py:_observe:202–253`, `distinct_items:178–187` | Set. Missing-marker patterns and label conflict exclusion. | 5/39,076 NA matches. Large denominator inflation from repeated file-level anchors. | **MEDIUM**. Score ambiguous evidence, require explicit scope and preserve raw values. |
| Numeric sentinel detection — `candidates/attributes.py:202–253`, `candidates/measures.py:numeric_value:50–61` | K. v1.5 includes negative-nine patterns. | The eight-fix audit identified unsupported numeric sentinel promotion. | **LOW** for direct classification. Use the newer explicit-definition requirement. |
| Numeric sentinel grounding — `Q/witnessgraph/candidates/attributes.py:confirmed_items:58–75`, `_numeric_definitions:280–296`, `ground_numeric_attributes:299–330` | Proof/Set. Field-local definition, single-member scope, non-example text, conflicting-definition veto. | Removes a real class of unsafe numeric exclusions. | **HIGH-Hybrid** only for binding a declaration to the correct field. D2 cannot authorize a sentinel from spelling. |
| Codebook extraction — `candidates/attributes.py:genuine_label:130–140`, `_domain_code:152–165`, `_book:256–273` | Pair/Proof. Exact code-description dependencies and nontrivial labels. | Only three value-label matches in v1.5, ten in Q4. | **HIGH-Hybrid** to score candidate codebooks and meanings. Require exact observed codes. |
| Linked semantic facts — `candidates/attributes.py:linked_facts:322–342` | Proof/Pair. Aligned or declared non-fanout lookup. | Only 17 v1.5 fields have observed value-label facts across OB-109. | **HIGH-Hybrid** for choosing a supported semantic lookup. |
| Numeric computability — `candidates/topology.py:_measure_fields:541–571` | Proof. Full member checks for valid numeric expressions. | Many computable columns lack suitable default aggregation semantics. | **NONE-Symbolic**. |
| Candidate aggregation — `candidates/measures.py:aggregate:31–47` | K=3. Additive SUM, intensive AVG, otherwise none. | OB metrics have 102 loose gold hits against 510 gold. | **HIGH-Native** for semantic suitability among physically legal operations. |
| Metric publication eligibility — `Q/witnessgraph/candidates/measures.py:publication_aggregate:75–93`, `Q/.../topology.py:427–473` | K. Veto categorical variables, prior summaries, dynamic units, unsupported padded/repeated integers. | Stage A removed three unsupported MovieLens averages without changing retained calculations. | **HIGH-Hybrid**. D2 operates only after these safety vetoes. |
| Numeric SQL lowering — `Q/witnessgraph/candidates/measures.py:numeric_value:96–109` | Proof. Bound numeric expressions and confirmed missing values. | Incorrect exclusions propagate directly to computed results. | **NONE-Symbolic**. |
| Boolean families — `candidates/topology.py:boolean_families:574–601` | Set. At least three supported fields with common structure. | Burr `contains_*` demonstrates category-versus-relation ambiguity. | **HIGH-Native** for semantic family interpretation after grouping. |
| Zero denominator — `candidates/topology.py:608–610`, `induction/policies.py:14–29` | K=4. NULL, ERROR, ZERO, UNRESOLVED. | 863 OB final U, all selected NULL under default policy. | **LOW** without explicit contrary evidence. High volume alone is not an opportunity. |

### 1C. Join proposals, validation and topology

| Atomic decision and source | Type and current mechanism | Observed bottleneck | D2 suitability and reason |
|---|---|---|---|
| Source-target lexical correspondence — `candidates/joins.py:_match:224–255`, `_namespace:287–296` | Pair. Identifier stems, entity names, role containment and shared namespaces. | Coincidental integer and generic identifier overlaps. | **HIGH-Native** for schema-conditioned compatibility. |
| Descriptor contradiction — `candidates/joins.py:299–341` | Pair/Proof. Compare associated descriptions, type compatibility and conflicting domains. | Competing identifiers can share the same physical domain. | **HIGH-Hybrid** where lexical roles remain ambiguous after deterministic checks. |
| Aligned composite proposal — `candidates/joins.py:_proposals:344–380` | Set. Width ≤3 and bounded role matching. | v1.5 OB active widths are 971 single, 125 double and 21 triple. | **MEDIUM** for ordering overlooked tuples. Evaluate complete tuples together. |
| Value-only proposal — `candidates/joins.py:_DomainProbes:396–459` | Pair/Set. Broad value overlap nomination using distinct or occurrence coverage. | Major source of accidental semantic matches. | **HIGH-Native** if the physical gate already passes. |
| Dense-range and namespace collision — `candidates/joins.py:_dense_range:383–393`, `_integer_domain:462–482`, `_collision:485–495` | Proof/K. Range and namespace diagnostics. | 391 v1.5 OB review traces recorded range-collision diagnostics. | **NONE-Symbolic** for measured collisions, **MEDIUM** for remaining ambiguity. |
| Composite-key refinement — `candidates/joins.py:_refinements:498–524` | Set/Proof. Repeated identifier plus shared component and full PLI test. | Can recover joins missed by single-column nomination. | **HIGH-Hybrid** for prioritizing candidate extra components. |
| Declared FK protection — `candidates/joins.py:discover_joins:527–580` | Proof. Preserve declarations and prevent duplicate/subset inferred nominations. | Declared relationships are foundational on Burr. | **NONE-Symbolic**. |
| Weak candidate admission — `candidates/joins.py:630–684` | K. Inspect `VALUE`/`GENERIC`, lexical conflicts, local namespaces, inclusion and match counts. | Historical D2 neural verification does not cover the general population. | **HIGH-Hybrid** for semantic evaluation of surviving candidates. |
| FK physical statistics — `candidates/joins.py:measure:85–162`, `verify/structural.py:equality_join:154–175` | Proof. Nulls, coverage, duplicate domains, fanout, matched distinct keys, cardinality. | All v1.5 active OB references have maximum fanout one in the expected-view ledger. | **NONE-Symbolic**. Exact physical facts must remain independently recomputable. |
| Reference class — `candidates/joins.py:112–150` | K. `STRICT_FK`, `PARTIAL_REF`, `NULLABLE_LOOKUP`, `UNVERIFIED`. Partial threshold includes ≥.90 row, ≥.80 key coverage and ≥5 matched keys. | Of 1,117 v1.5 OB active native references, 958 strict, 153 partial and 6 nullable. | **NONE-Symbolic** for physical class. Add a separate semantic confidence. |
| Conditional FK scope — `candidates/joins.py:527–563,652–671` | K/Proof. P2 exclusive branches, strict matches ≥2, alignment and no weak branch nomination. | Conditional mapping matches are only 4/107 gold. | **HIGH-Hybrid** for selecting among proven branches. |
| Shorter counterexamples — `candidates/joins.py:696–709` | Proof. Re-test shorter candidate with fanout. | Important for composite-key disambiguation. | **NONE-Symbolic**. |
| Layout-based reference — `candidates/joins.py:_layout_joins:715–787` | Set/Proof. Weighted period support, external anchors for transpose and competing-layout control. | Layout publication already loses some structural information. | **MEDIUM** for ranking interpretation, never for match certification. |
| Per-member support — `candidates/joins.py:_member_support:790–831` | Proof. Test folded members and reference evidence. | Native-to-file expansion creates major precision concentration. | **NONE-Symbolic** for support. **HIGH-Hybrid** for determining semantic scope of supported member groups. |
| Shadow alternatives — `candidates/joins.py:_shadow:834–881` | Set. Wider combinations up to width four, bounded diagnostic probes. | Useful for detecting proposal truncation. No measured direct task gain. | **MEDIUM** as a probe prioritizer. |
| Rival ranking and tie detection — `candidates/topology.py:_rank:147–152`, `_competition:171–179` | K. Physical dominance and tie grouping. | 142 underdetermined `OFF` OB links. | **HIGH-Native** for semantic comparison after the complete rival set is retained. |
| Join-slot assignment — `candidates/topology.py:_link:182–234` | K≤9. Up to eight candidates plus OFF, hard joint cardinality compatibility. | All 1,117 active OB slots determined. | **MEDIUM** in the existing slot. **HIGH-Hybrid** for a separate downstream semantic-use decision. |
| Strict numeric-statistic exclusion — `Q/witnessgraph/candidates/joins.py:_dense_statistic:494–508`, call at `670` | Proof/K. Reject unsupported dense statistic-to-ID collisions. | Stage A removed nine such joins. | **NONE-Symbolic** for the established exclusion. |
| Equivalent label-path competition — `Q/witnessgraph/candidates/joins.py:equivalent_label_path:511–543`, `Q/.../topology.py:760–779,834` | Pair/Proof. Equivalent hits and mutually exclusive paths. | Stage A removed two redundant label paths. | **MEDIUM** to choose among independently proven semantic labels. |
| Hub-satellite versus clique — `candidates/topology.py:_stars:716–790` | Set/Proof. Verified center, matching roles, no divergent replica evidence. | Suppresses redundant cross-table relationships. | **MEDIUM** for residual semantic roles, symbolic ownership of multiplicities. |
| Independent lookup decomposition — `candidates/topology.py:_independent_lookups:793–815` | Set/Proof. Distinct exact corroborating payloads and nonredundant paths. | Multiple useful references may share one source column. | **HIGH-Hybrid**. A forced single winner would incorrectly suppress legitimate independent functions. |
| Relation grouping and candidate ownership — `candidates/topology.py:generate:818–891` | Set/Proof. Declarations, stars, rival groups, referenced roles, dependencies. | Determines the actual reachable hypothesis space. | **NONE-Symbolic** for ownership constraints. |
| Bridge interpretation — `candidates/topology.py:_bridge:237–252` | K=2–3. `REIFY`, `UNRESOLVED`, and `COLLAPSE` when eligible. | Six Burr losses explain 89% of the B0→Q4 decline. | **HIGH-Native**, subject to a strong program default and target-specific representation. |
| Cardinality — `solver/factors.py:cardinality_states:70–82`, `cardinality_utilities:85–92` | K=1–4 plus OFF. Declared uniqueness, observed duplicates, complete snapshot and maximum-entropy utility. | 28 overly tight and 18 overly loose matched OB joins. Only 16 active U on full OB. | **MEDIUM**. D2 may rank remaining long-term interpretations, never refute observed multiplicity. |
| Inheritance candidate and selection — `candidates/topology.py:_inheritance_candidates:255–293`, `_hierarchy:296–320` | K=1–3. LOCAL, SAME_CONCEPT, PK_INHERITANCE. | Hierarchy is the largest objective gap, but active ambiguous layout coverage is tiny. | **HIGH-Hybrid** for choosing grounded interpretations and expanding supported proposals. |
| Version alignment — `candidates/topology.py:_alignments:651–678`, `_layout_dependencies:681–701` | K=2. DISTINCT versus SAME_CONCEPT, respecting identity dependencies. | Sparse observed opportunity. | **MEDIUM**. Concept sharing does not imply bag deduplication. |

### 1D. Conditional semantics, hierarchy and contracts

| Atomic decision and source | Type and current mechanism | Observed bottleneck | D2 suitability and reason |
|---|---|---|---|
| Discriminator identification — `candidates/topology.py:discriminators:338–362` | Set. Eligible finite domains, generally 2–32 observed values. | 327 guard slots, 121 U on OB. | **HIGH-Native** after physical eligibility. |
| Boolean predicate interpretation — `candidates/topology.py:predicate_values:365–375` | K. Supported positive/negative literals. | Boolean columns can mistakenly become conditional relations. | **HIGH-Hybrid**. |
| Branch separation — `candidates/topology.py:_presence:378–394`, `_branches:397–447` | Proof/Set. Repeated branch evidence, approximately 90/10 separation and ≥90% explanation gates. | 578 `BRANCH_PRESENCE` witnesses in v1.5 OB, versus 45 in the older Q4 lineage. | **NONE-Symbolic** for separation evidence. |
| Exclusivity and discriminator tie handling — `candidates/topology.py:_guard_candidates:450–486` | K/Set. Mask-based distinctions and competing predicates. | Many mathematically equivalent partitions can have different meaning. | **HIGH-Hybrid** for choosing semantic discriminator after exact partition comparison. |
| Guard role — `candidates/topology.py:discover_guards:498–538` | K=1–3. TRUE, GUARDED_SUBTYPE, GUARDED_CONSTANT. | Initial OB subtype selections decrease from 42 to 24, constants increase from 1 to 51 after induction. | **HIGH-Native**. A genuine bounded semantic decision. |
| Entity signature — `candidates/hierarchy.py:signature:33–85` | K. Six named business roles plus no role, each with support requirements. | Hierarchy and relationship matching remain weak. | **HIGH-Native** for discriminating candidate roles. |
| Abstract grouping — `candidates/hierarchy.py:groups:88–99`, `extend:102–115` | Set/Proof. Cross-source role grouping and acyclic extension. | Only 31 matched hierarchy edges out of 361 gold. | **HIGH-Hybrid**. The principal opportunity is better supported group proposal. |
| Native decision exposure — `candidates/contracts.py:Programs._decisions:41–85` | Proof/K. DIRECT, CONDITIONAL, CANDIDATE with proof and assumption tags. | Current exposure is primarily structural. | **HIGH-Hybrid** for an additional semantic-risk layer. Preserve structural proof state. |
| Entity and projection materialization — `candidates/contracts.py:entity:116–164`, `bundle:166–195` | Proof. Key, signature, observed facts and guarded subject views. | 68 v1.5 OB entity publication losses involve missing business identity. | **NONE-Symbolic** for materialization. Score choices earlier. |
| Relationships and association contracts — `candidates/contracts.py:201–248` | Proof. Realize linked views and endpoint conditions. | Publication semantics vary by target. | **NONE-Symbolic**. |
| Analytics templates — `candidates/contracts.py:analytics:250–281` | Set. Numeric, range, counting, ratio and optional grouping/window templates. | Limited formula and aggregation coverage. | **HIGH-Hybrid** to select among executable templates. Novel formulas still require generation. |

**Stage 1 verdict.** The most valuable bounded decisions are semantic identity, supported subject decomposition, guard interpretation, semantic relationship publication, aggregation eligibility, codebook binding and evidence-backed role interpretation.

The largest limitation is the hypothesis space. The current pipeline often has no candidate capable of expressing the correct semantic fact.

---

## Stage 2 — Optional neural retrieval and reranking

### What exists

The current optional neural mechanism is considerably more substantial than a single embedding call.

| Decision and source | Current mechanism | Observed bottleneck | D2 suitability |
|---|---|---|---|
| Embedding input — `induction/client.py:_col_samples:421–438`, `build_column_card:441–457` | Construct column cards from source, field and profile evidence. | Restricted local context can hide cross-table business roles. | **MEDIUM** for structured card interpretation. |
| Bi-encoder retrieval — `induction/client.py:BatchVLLMPoolClient:326–370`, `propose_calibrated_neural_joins:477–556` | Qwen3-Embedding-0.6B, asymmetric retrieval, cap 1,600 source columns, approximate cosine and per-target filtering. | Dense search is needed for large candidate populations. | **LOW** as a direct replacement. |
| Cross-encoder reranking — `induction/client.py:372–418,557–610` | Qwen3-Reranker-4B, bounded candidate pool and negative anchors. | Pairwise relevance may confuse semantic relation with FK identity. | **HIGH-Native** on a manageable shortlist. |
| Contrastive anchor calibration — `induction/client.py:calibrate_logits_cac:460–474` | Negative-anchor logit normalization using median, robust dispersion, shift and sigmoid. | Historical calibration against physical verification was poor. | **MEDIUM**. D2 may provide complementary features, but it needs independent semantic calibration. |
| Neural admission budget — `induction/client.py:611–631`, `candidates/joins.py:602–628` | Score threshold, at most two candidates per source role, bounded lake budget. | Activating global Decision also changes retrieval behavior. | **HIGH-Hybrid** for expected-value prioritization. |
| Physical verification after retrieval — `candidates/joins.py:652–695` | Measure candidate and reject failed physical conditions. | Essential protection against relevance-only false positives. | **NONE-Symbolic**. |
| Existing D2 neural join gate — `induction/client.py:verify_neural_joins_decision2:871–919` | Binary YES/NO in batches of 12, CAC-dependent thresholds. | Only weak `NEURAL_CAC` candidates enter this path. | **HIGH-Native** in form, incomplete in coverage and calibration. |
| Deterministic contested review — `induction/review.py:_scan:270–328`, `_tests:493–543`, `deterministic_review:546–599` | Corroboration, exclusion, calendar, constructed and partition probes. | 33 additional evidence events and 21 assignment changes in the v1.5 OB review telemetry. | **NONE-Symbolic** for witness production. D2 can prioritize tests. |
| Neural contested review — `induction/client.py:score_contested_rivals_cac:634–704`, `induction/review.py:601–661` | Score rivals, strong win at \(p_1\ge .82,\Delta z\ge1.55\), otherwise queue by VOI. | Strong neural preference can enter the structural `S` coordinate. | **HIGH-Hybrid**, with a necessary separation between learned preference and structural witness. |

The primary neural hooks are in `client.py`, `joins.py` and `review.py`. `topology.py` consumes the resulting candidates and evidence. I did not find a separate direct `WG_NEURAL` model invocation in `topology.py`.

### Why was this disabled?

There are two distinct answers.

**First, experimental isolation.** The historical M2 instructions explicitly require `WG_NEURAL=0` and `WG_DECISION=0` to avoid changing candidate recall, neural-review thresholds and review caps while evaluating the router.

Sources:

- `R/m2_design_review.md:46–48`
- `R/m2_impl_prompt.md:4–6`
- `VR/run_all.sh:8–16`

**Second, weak historical evidence for benefit.**

| Archived arm | OB objective | Join metric | Neural evidence |
|---|---:|---:|---|
| v1.3 core dev18 | .220 | .503 | No neural path |
| v1.3 embedding/reranker dev18 | .219 | .491 | 1,926 retrieved, 230 gated, 16 verified, 9 rejected recorded in the verification counters |
| v1.4 full OB99 27B auto | .340 | .501 | 7,767 reranked, 1,957 gated, 120 verified, 1,672 rejected, 43 D2-kept and 77 D2-rejected neural joins |
| Later skip-determined OB99 | .341 | .495 | Neural disabled |

Sources:

- `W/wg_experiments/results/v1_3_step2_ablation/ob_dev18_core/summary.json:9,17,60–75`
- `W/wg_experiments/results/v1_3_step2_ablation/ob_dev18_qwen06b_bgererank/summary.json:9,17,60–75`
- `W/wg_experiments/results/v14_full_ob99/summary.json:1051–1074,1096–1131`
- `M/wg_experiments/results/m2_full_suite/ob99_skip_det_p1/summary.json:9–25,45–79`

The v1.4 archive reports CAC Brier approximately **0.8598** and ECE approximately **0.8893** for 1,792 recorded physical verification outcomes. This is a serious warning about interpreting those values as calibrated semantic confidence. Those are CAC measurements against physical verification, not D2 semantic calibration measurements.

The v1.4 `wg_27b_auto` arm also contains 537 D2 calls and 1,574 questions. Even the archived `wg_l0_full` arm contains 46 D2 calls and 116 questions despite its zero generative-call count (`summary.json:47,60–79`).

**Conclusion.** Earlier nominally programmatic baselines cannot always be treated as zero-model baselines.

### Recommended division

Keep the bi-encoder optional for high-recall candidate retrieval. D2 can compete with or replace the expensive final semantic reranker on shortlists.

A proper experiment separates:

\[
\text{candidate recall}
\rightarrow
\text{semantic ranking}
\rightarrow
\text{physical verification}
\rightarrow
\text{publication quality}.
\]

Initially keep neural retrieval off while evaluating D2 on the existing candidate universe. Test retrieval augmentation only after establishing an incremental D2 effect.

---

## Stage 3 — Factor graph, MAP search and CEGIS

This is the architectural center of WitnessGraph.

### Current optimization semantics

The implementation maximizes a lexicographic six-coordinate objective

\[
F(x)=
\left(
D(x), I(x), S(x),-L(x), U(x), M(x)
\right).
\]

Here the coordinates encode declared, instance and supporting evidence, coverage loss, utility and MDL-related preference.

`solver/factors.py:27–28` returns exactly this tuple.

Missing factor configurations are static prohibitions. The optimization is constrained by the enumerated domains, factor compatibility, witness obligations and learned counterexample clauses.

The reverse proof uses only the first four coordinates.

\[
F_{\mathrm{proof}}(x)=F(x)_{1:4}.
\]

This is explicit in `solver/backbone.py:1–29` and `solver/cegis.py:129–140`.

A slot is determined when excluding its chosen value yields no verified alternative attaining the same evidence prefix.

**This makes the proposed location of a D2 potential decisive.** A potential placed in the fifth coordinate can change semantic choices among proof-equivalent alternatives. It cannot overrule a better physical evidence prefix.

### Atomic solver and verifier decisions

| Atomic decision and source | Current mechanism and cardinality | Observed exposure | D2 suitability and reason |
|---|---|---|---|
| Domain construction — `candidates/topology.py:Pool.add:71–78` | Proof/Set. Explicit finite assignment space. | Thousands of native slots across OB-109. | **NONE-Symbolic** for admissibility. |
| Evidence construction and scope — `evidence/scopes.py:36–68`, `candidates/keys.py:Context.evidence:46–62` | Proof. Declared, verified instance, supported, contradicted or unobservable. | Completeness materially affects the selected prefix. | **NONE-Symbolic**. Learned probability must not impersonate a witness. |
| Factor construction — `solver/factors.py:Factor:16–20`, `tabulate:31–38` | Proof. Sparse permitted assignments. | Existing candidate relationships have hard compatibility constraints. | **NONE-Symbolic** for hard factors. |
| Parent-child activation — `solver/factors.py:dependency:41–46` | K/Proof. OFF compatibility, ownership and dependencies. | Prevents free-standing children. | **NONE-Symbolic**. |
| Evidence deduplication — `solver/factors.py:evidence_factors:49–61` | Proof. Freeze and deduplicate evidence opportunities. | A natural precedent for avoiding model-evidence duplication. | **NONE-Symbolic**. Extend deduplication to semantic score provenance. |
| Coverage loss — `solver/factors.py:coverage_loss:64–67` | Continuous exact loss. | Some statistically inferior joins are dominated before utility. | **NONE-Symbolic**. |
| Cardinality admissibility — `solver/factors.py:70–82` | K over UU, UN, NU, NN, constrained by declarations, duplicate counterexamples and snapshot facts. | Full OB has 16 active U cardinality slots. | **NONE-Symbolic** for admissibility. |
| Cardinality utility — `solver/factors.py:85–101` | Cal/K. Expected reward under uniform possible states. | 28 too-tight and 18 too-loose matched OB joins. | **MEDIUM**. Replace the uniform assumption only with demonstrated calibrated conditional evidence. |
| Coding gain and structure cost — `solver/factors.py:104–143` | Proof/Cal. Integer coding estimates and shared DAG cost accounting. | Supports projection preference and prevents duplicate attribute credit. | **NONE-Symbolic**. |
| Componentization — `solver/components.py:18–40` | Proof. Decompose factor connectivity. | Prevents full-lake exponential search. | **NONE-Symbolic**. |
| Branch heuristics — `solver/components.py:branch_slot:43–48` | K. MRV and degree, hub-first above residual budget. | No benchmark evidence identifying search ordering as the bottleneck. | **LOW**. Offline learned branch order could be explored later. |
| Search budgets — `solver/components.py:52–77`, `config.py:13–18` | Proof. 200,000 nodes and 30 seconds per component by default. | Search failure must remain visible. | **NONE-Symbolic**. |
| Compilation and partition — `solver/search.py:50–106` | Proof. Encode factor rows, six-coordinate objective and partitions. | Architectural invariant. | **NONE-Symbolic**. |
| Constraint propagation and learned cuts — `solver/search.py:108–181` | Proof. Domain restriction, backtracking and propagation. | Structural counterexamples are recoverable constraints. | **NONE-Symbolic**. |
| Lexicographic maximization — `solver/search.py:maximize:192–245`, `_solve:247–289`, `_children:291–313`, `_branch:315–341` | K/Proof. Search, memoization, component decomposition and bounding. | No archived evidence that D2 should replace search. | **NONE-Symbolic** for the solver. **HIGH-Hybrid** for calibrated utility factors supplied before search. |
| UCC and FD verification — `verify/structural.py:20–118` | Proof. Exact and weak dependency checks. | Thousands of physical tests. | **NONE-Symbolic**. |
| Indexed physical evidence — `verify/indexes.py:83–242` | Proof. Dictionary, PLI, domain and frequency indexes. | Central to candidate verification efficiency. | **NONE-Symbolic**. |
| Join execution — `verify/structural.py:122–175` | Proof. Actual pair counts, nulls, zero matches, duplicate matches and fanout. | 1,117 v1.5 active OB native relationships. | **NONE-Symbolic**. |
| Verification-plan selection — `verify/dispatch.py:Costs.plans:35–58`, `choose_plan:61–66` | K. Choose among feasible P1–P8 execution strategies. | Existing cost estimator and plan feasibility. | **LOW**. No need for remote model intervention. |
| Signature compression — `verify/signatures.py:17–43,97–127,163–187` | Proof. Closed deterministic dependencies, group facts and occurrence restoration. | Critical to preserving complete bag semantics. | **NONE-Symbolic**. |
| Bitmap, sparse, dense and ordered range selection — `verify/dispatch.py:131–199`, `verify/masks.py:7–100`, `verify/intervals.py:28–101` | Proof/K. Memory and density-aware exact verification. | Configured limits include 128 MiB dense and bitmap budgets and 8,192 sample pairs. | **NONE-Symbolic**. |
| Adaptive obligation execution — `verify/dispatch.py:202–214,227–292` | Set/Proof. Dependency-aware batching and evaluation. | Large numbers of related physical claims can share execution. | **NONE-Symbolic**. D2 may prioritize optional investigations outside the proof loop. |
| Replay evaluation — `verify/replay.py:evaluate:85–121`, `fk_domain:124–131` | Proof. Bound checks, losses, bag mismatch, absence and completeness. | Distinguishes observation from disproof. | **NONE-Symbolic**. |
| Counterexample construction — `verify/conflicts.py:24–53` | Proof. Bind exact failure support and scope. | 206 OB and 35 Burr archived conflict witnesses. | **NONE-Symbolic**. |
| Minimal conflict support — `verify/conflicts.py:minimize_support:56–124` | Set/Proof. Bounded minimization, 256 completions and 0.25 seconds by default. | 161 OB failures involve verified key/coverage, 32 one-target obligations and 13 overlap-related checks. | **NONE-Symbolic**. |
| CEGIS learning — `solver/cegis.py:_learn:62–84` | Proof. Learn only separating, certified clauses. | Central safety invariant. | **NONE-Symbolic**. No model-generated hard cuts. |
| Verification status — `solver/cegis.py:verified:86–118` | K. PASS, OBSERVED and UNOBSERVABLE are nonviolations under current semantics. UNKNOWN aborts certification. | Unobservable does not mean semantic truth. | **NONE-Symbolic**. |
| Reverse feasibility — `solver/backbone.py:15–29`, `solver/cegis.py:129–149` | Proof. Exclude selected value under evidence-prefix floor. | Explains why active joins cannot be moved by soft utility. | **NONE-Symbolic**. |
| Epoch graph release gates — `runtime/gates.py:G0–G6:99–292` | Proof. Binding, typing, source grounding, guard and grain semantics, exposure and graph integrity. | All released v1.5 builds passed, yet major semantic gaps remain. | **NONE-Symbolic**. |

### Critical interpretation

`OPTIMAL_VERIFIED` means the selected graph is optimal under the implemented objective and has not failed the registered verification obligations.

It cannot certify that:

- a matched integer domain denotes the same real-world entity,
- a physically valid join is appropriate for the intended business relationship,
- a numeric column should be averaged,
- a finite observed domain is exhaustive,
- a chosen key identifies the intended business subject,
- an executable formula matches a domain expert’s intended metric.

These are the missing semantic decisions that calibrated D2 scoring could address.

---

## Stage 4 — Induction, M2 routing and proposal generation

### Existing task grammar

`induction/schemas.py:5–12,29–83,108–173` defines six task schemas.

| Task | Current input budget | Visible output budget | Choice or program limits |
|---|---:|---:|---|
| `EntityBundleLabeling` | 5,000 | 400 | 6 choices |
| `RelationTopologyChoice` | 6,000 | 500 | 12 choices |
| `ConditionalRoleJudgment` | 5,000 | 400 | 8 choices |
| `DocClauseToAST` | 7,000 | 1,600 | Up to 32 AST nodes |
| `AttrSemanticsExtraction` | 5,000 | 500 | 8 standard options, item-specific protocol also available |
| `L2ConflictArbitration` | 12,000 | 800 | 8 PATCH choices |

The grammar permits up to 64 local symbols, 32 evidence entries, 1–4 distinct citations and up to three alternatives for ordinary proposals.

Two corrections to the requested taxonomy are necessary.

1. There is no distinct implemented `SchemaRoleReview` task class in the inspected v1.5, Qwen4 or M2 source. The closest mechanisms are structural reviews, signatures, guard roles and `L2ConflictArbitration`.
2. `entity_layout` is currently encoded as `EntityBundleLabeling`, not `RelationTopologyChoice`. See `induction/tasks.py:207–233`.

I nevertheless include `SchemaRoleReview` as an explicit proposed decision family below.

### Actual model task exposure

Aggregated from the individual `build.json` epoch task counters and router decisions.

| Task or slot | v1.5 Burr | Q4 Burr | v1.5 OB-109 | Q4 OB-109 | v1.5 DAB | Q4 DAB |
|---|---:|---:|---:|---:|---:|---:|
| Entity naming, model-routed | 0 | 248 | 0 | 1,013 | 0 | 5 |
| Attribute batches | 39 | 39 | 542 | 542 | 4 | 4 |
| Guard decisions | 22 | 18 | 121 | 115 | 4 | 4 |
| Structural bundle/layout | 35 | 35 | 146 | 157 | 0 | 0 |
| Identity | 5 | 5 | 509 | 509 | 3 | 3 |
| Association | 30 | 30 | 7 | 7 | 0 | 0 |
| Active cardinality | 102 | 102 | 16 | 16 | 0 | 0 |
| Ordinary active `join_key` choices | **0** | **0** | **0** | **0** | **0** | **0** |
| `DocClauseToAST` | 0 | 0 | 26 | 26 | 77 | 77 |
| L2 arbitration | 0 | 0 | 0 | 1 | 3 | 5 |

These are model-routed task counts. Physical calls can exceed them because of repair and retry behavior.

### Atomic decisions

| Decision and source | Current mechanism | Actual error or cost exposure | D2 suitability |
|---|---|---|---|
| Epoch initialization — `induction/engine.py:112–128` | Proof. Gate Epoch 0 and retain the physical evidence baseline. | Establishes rollback point. | **NONE-Symbolic**. |
| Entity naming — `induction/tasks.py:34–70,87–130`, `induction/router.py:_entity_option:151–165` | K≤6. Header, source name, declared and singularized names. P0 chooses a safe source-anchored option. | Q4 naming generated 53/72 Burr+OB-99 schema failures. v1.5 model-routes none. | **LOW**. Keep programmatic naming. D2 would mostly reintroduce unnecessary expense. |
| Entity display label versus structural choice — `induction/router.py:_task_class:95–108` | K. Names receive a distinct action profile from structure. | Important correction in v1.5. | **NONE-Symbolic** for task separation. |
| Property candidate enumeration — `induction/attributes.py:field_items:43–108`, `induction/tasks.py:132–152` | Set. Source-local groups of 24 fields, candidate facts, codebooks and unit symbols. | v1.5 OB has 2,393 candidate items. | **HIGH-Hybrid** when interpretations compete. Skip redundant facts. |
| Property validation — `induction/attributes.py:accepted:143–160`, `selections:163–200` | Set/Proof. Exact binding and per-item rejection. | v1.5 OB proposed 1,989, accepted 1,824, rejected 165. Q4 proposed 2,170, accepted 2,002, rejected 168. | **HIGH-Native** for semantic selection, **NONE-Symbolic** for grounding. |
| Abbreviated codes and generated label meanings — `induction/attributes.py:_decode:111–140` | Gen + Proof. Require exact code/label coverage and valid forms. | Coded fields are specifically excluded from current explicit D2 routing. | **HIGH-Hybrid**. Propose candidate dictionaries through deterministic sources or G, score with D2. |
| Structural bundle proposal — `induction/tasks.py:_alternative:155–168,267–287` | K≤6 exposed, potentially larger native domain. | Q4 OB-99 recorded 23 bundle rejections and four terminal schema errors. | **HIGH-Native**. Preserve complete option metadata and prevent truncation-created winners. |
| Conditional role — `induction/tasks.py:169–179,216–242` | K=2–3 among nontrivial guards. | All eight historical D2 OB guards ended as ordinary attributes. | **HIGH-Native** with proper probability retention and abstention. |
| Identity presentation — `induction/tasks.py:157–158,225–247` | K. Ordered key descriptions or occurrence-only. Logical and physical candidates are both presented as `KEY`. | The current prompt loses a material distinction. | **HIGH-Native**, after explicitly describing business identity, physical grain and null scope. |
| Join-key presentation — `induction/tasks.py:187–200,248–265` | K. Candidate target, paired columns, optional guards, orphan and distinct counts. | No ordinary active model-routed join-key choices in either full archive. | **HIGH-Hybrid** in a new semantic decision layer. Existing routing misses the population. |
| Association presentation — `induction/tasks.py:201–204` | K=2–3. Choices mostly described by mode names. | Q4 made ten reification switches from initially collapsed associations. | **HIGH-Native** after describing the representation consequences and target. |
| Layout presentation — `induction/tasks.py:180–183,227–228` | K. INHERIT, SAME_CONCEPT, DISTINCT or UNION where legal. | Only 13 U Burr layouts. | **MEDIUM**. Sparse calibration evidence. |
| Cardinality presentation — `induction/tasks.py:184–186,222–225` | K≤4 active. Skip fixed or inactive cases. | 102 active ambiguous Burr choices, 16 across OB. | **MEDIUM**. Preserve declared and observed bounds. |
| Document slicing/classification — `induction/reconcile.py:classify:32–52`, `slice_clauses:89–131` | Set/K. Bounded text slices, role classification and source evidence. | Astronomy alone produced 1,053,754 clause records. | **MEDIUM** after deterministic deduplication. Calling D2 on every slice is unjustified. |
| Metadata, dictionary and scope extraction — `induction/documents.py:31–99,152–242` | Set. Dictionaries, units, definitions, scope and wildcard evidence. | Determines whether later semantic options even exist. | **HIGH-Hybrid** for ambiguous bindings. |
| Section-to-source binding — `induction/sections.py:45–85,99–159` | Pair/Set. Exact names, field mentions, shape, dtype fit, path and neighboring subjects. Ambiguous ties remain unbound. | Candidate-recall bottleneck upstream of AST generation. | **HIGH-Native**. One of the best new D2 applications. |
| Clause-to-field selection — `induction/documents.py:tasks:374–437` | Set. Postings and scores \(12\,named+8\,exact+4\,overlap\), gating and top 14 fields. | Only 26 OB document tasks survive. DAB produces 77. | **HIGH-Hybrid**. Score competing fields and expand support before G sees them. |
| Literal and atom creation — `induction/documents.py:_atoms:439–462` | Proof/Set. Ground literal symbols with bounded atoms. | Missing literal bindings prevent representable programs. | **LOW** for existing atoms. A new literal needs evidence. |
| Executable blueprint enumeration — `induction/blueprints.py:95–271` | Set. Predefined grounded calculation families. | Potential inexpensive alternative to full AST synthesis. | **HIGH-Native** for selecting complete supported blueprints. |
| Novel `DocClauseToAST` construction — `induction/schemas.py:40–68`, `induction/lowering.py:lower_doc:272–475` | Gen. Open composition of typed operators, references, grain, guard and policies. | OB 3/26 accepted in v1.5, 13/26 Q4. DAB 41/77 versus 52/77. | **NONE-GenLLM-Only** for arbitrary new AST generation. **HIGH-Hybrid** for reranking generated alternatives. |
| AST type, unit and lineage validation — `induction/lowering.py:47–90,113–216,272–475`, `runtime/typecheck.py:42+` | Proof. Typed local binding and executable relational lineage. | Q4 DAB includes missing clause citations, detached nodes and relation-as-output failures. | **NONE-Symbolic**. |
| Definition reconciliation — `induction/documents.py:reconcile:244–314`, `induction/reconcile.py:134–198` | K/Proof. Homonyms, definitions, enum conflicts, shared boundaries and equations. | Multiple executable definitions may survive. | **HIGH-Hybrid** when multiple supported alternatives remain. |
| Collection and scope drift — `induction/reconcile.py:201–232`, `induction/documents.py:_drift:324–372` | Proof/K. Null versus empty, wildcard, conjunction and observed mismatch. | DAB fee rules particularly sensitive to these semantics. | **HIGH-Hybrid** for interpretation, exact program for drift. |
| Program replay — `induction/replay.py:173–231,234–374` | Proof. Executable evaluation, observed statuses, aggregate inputs and replay. | V DAB has 40 OBSERVED plus one UNOBSERVABLE. Q4 has 50 plus two. | **NONE-Symbolic**. |
| Replay sensitivity — `induction/reconcile.py:243–283`, `induction/replay.py:377–392` | Continuous. Estimate changes under alternate definitions and boundary policies. | Existing sensitivity threshold .01. | **HIGH-Hybrid** as an impact feature for escalation. |
| M2 action selection — `induction/router.py:216–290` | K. Program, D2, generative model, Stop using impact, uncertainty and profile costs. | Current uncertainty is largely heuristic. | **HIGH-Hybrid**. Replace task-level assumed reliability with calibrated expected decision improvement. |
| Budget allocation — `induction/router.py:206–214,279–290` | Set. Approximate gain/cost ranking under count budget. | Historical M2 50% OB-dev18 .230 versus random .266. | **HIGH-Hybrid**, using measured marginal benefit and batch cost. |
| Request validation and execution — `induction/client.py:174–236` | Proof/Gen. Schema validation, model call, JSON extraction, two attempts or four for documents. | Q4 generation errors and repair costs are material. | **HIGH-Native** for replacing generation in finite choice protocols. |
| Proposal binding — `induction/engine.py:_proposals:46–85`, `_selection:88–100` | Proof. Rebind local IDs, check citations and distinguishing evidence. | Existing alternatives are not used for probabilistic inference. | **NONE-Symbolic** for binding. Retain full distributions separately. |
| New witness credit — `induction/enrichment.py:propose:148–174` | Proof. Independent candidate-specific witness adds structural support. | Learned scores must not receive this credit. | **NONE-Symbolic**. |
| Vote utility — `induction/enrichment.py:141–143,175–191` | Cal/K. Contested non-OFF +1/2, ordinary structural preference +2, attached metadata typically +1. | Direct mechanism behind bridge-default overrides. | **HIGH-Hybrid**. Replace uncalibrated vote strength with a calibrated residual potential. |
| Annotation verification — `induction/enrichment.py:192–213` | Proof. Local ownership, eligible declarations and observed domain check. | Some semantically poor metadata can pass these checks. | **NONE-Symbolic** for physical validation. Add semantic scoring before publication. |
| Program activation and replay controls — `induction/enrichment.py:19–98` | K/Set. Program ON/OFF plus attached policy slots. | 41 v1.5 DAB program slots, all U. | **HIGH-Hybrid** for selecting among grounded alternative programs. |
| Structural second review — `induction/review.py:reviews:174–241` | K/Set. Contested links, hub identity and inheritance, new evidence, up to two extra rivals. Cap 6 or 24 under global Decision. | Almost absent in historical full OB model routing. | **HIGH-Hybrid** for new-witness or ambiguity prioritization. |
| L2 document arbitration — `induction/documents.py:review:464–503` | K. Alternative definitions and policy decisions, bounded PATCH space. | 3 V DAB model tasks, 5 Q4 DAB, 0/1 OB. | **HIGH-Native** in form, **low current sample support**. |
| `SchemaRoleReview` — proposed new family, grounded in `candidates/hierarchy.py:33–85`, `induction/tasks.py:155–287`, `induction/review.py:174–241` | K/Set. Explicit schema roles and semantic-use classifications. | No independent existing schema or archived score. | **HIGH-Hybrid** as a new experiment. No measured gain yet. |
| Automatic policy defaults — `induction/policies.py:14–29,84–136` | K. Empty semantics, ranges, multiplicity, deduplication, reducers, null and rounding. | Thousands of defaults, often with no evidence distinguishing alternatives. | **LOW** by default. **HIGH-Hybrid** for document-supported exceptions. |
| Joint policy application — `induction/policies.py:147–206` | Proof. Joint pins, fresh verification, identical evidence prefix and preservation of existing proofs. | Hard defaults can erase a model preference. | **NONE-Symbolic** for verification. Redesign default application for eligible calibrated choices. |
| Epoch resolution and fallback — `induction/engine.py:183–250`, `induction/enrichment.py:215–227` | Proof. Re-solve, synthesize, validate, record rejected proposals and roll back on failure. | Zero recorded structural proof resolutions across the inspected model epochs. | **NONE-Symbolic**. |

### Explicit policy decision domains

The small policy choices deserve separate treatment because they look suitable for a decision model and can create considerable harm when applied indiscriminately.

| Policy | Admissible forms before fixed-evidence restriction | Proposed D2 role |
|---|---|---|
| `null_policy` | SQL3VL, WILDCARD, ERROR, UNRESOLVED | Choose only among interpretations grounded in a rule definition |
| `empty_collection_policy` | EMPTY_SET, WILDCARD, ERROR, UNRESOLVED | High value on explicit filtering rules |
| `interval_boundary` | CC, CO, OC, OO, UNRESOLVED | Score documented boundary descriptions after counterfactual replay |
| `zero_denominator_policy` | NULL, ERROR, ZERO, UNRESOLVED | Preserve default unless explicitly specified |
| `multiplicity` | AT_MOST_ONE, EXACTLY_ONE, ALL_MATCHES, UNRESOLVED | Never contradict witnessed multiplicities |
| `deduplication` | NONE, EVENT_KEY, UNRESOLVED | Event-key proof required |
| `multi_match_reducer` | KEEP_BAG, ERROR, UNRESOLVED, optionally a proved sum node | Require compatible additive semantics |
| `rounding` | EXACT, UNRESOLVED or explicit grounded form | Never invent financial rounding |
| `time_scope` | ROW, FULL_PERIOD, WINDOW, UNRESOLVED | Potentially valuable document-grounded choice |
| `filter_scope` | PRE_GROUP, POST_GROUP, OUTPUT, UNRESOLVED | Potentially valuable order-of-operations decision |
| `participation` | REQUIRED, OPTIONAL, CONDITIONAL, UNRESOLVED | Score documented scope, verify execution |
| `parameter_policy` | FIXED, REQUIRED, OVERRIDABLE, UNRESOLVED | Preserve unresolved user inputs |
| `definition` | Competing grounded signatures plus UNRESOLVED | Good D2 comparison when multiple independent definitions exist |

Sources are `runtime/typecheck.py:8–17`, `induction/lowering.py:15–31,99–110`, `induction/schemas.py:53–68`, `induction/enrichment.py:37–98,120–139` and `induction/policies.py:14–29,114–136`.

The v1.5 OB final graph contains over **7,400 underdetermined policy slots** in the main null, zero, boundary, multiplicity, deduplication, reducer and empty-policy families. Asking D2 about all of them would spend resources on defaults that are often unobservable and semantically irrelevant.

---

## Stage 5 — Semantic compilation and publication

A key finding here is that a correct or improved native decision need not survive compilation in a useful target representation.

| Atomic decision and source | Current mechanism | Observed bottleneck | D2 suitability |
|---|---|---|---|
| Native fact extraction — `compiler/semantic.py:ProgramIndex.__init__:25–68` | Proof. Collect observed semantics, annotations, roles and realization constraints. | Duplicate model annotations are common. | **NONE-Symbolic**. |
| Exact subject projection — `compiler/semantic.py:exact_projection:74–94`, `_projections:222–244` | Proof. Complete, determined projection, zero-error FD and non-null supported attributes. | 236 entity-projection views in v1.5 OB. | **NONE-Symbolic** for projection eligibility. |
| P1 unresolved FK protection — `compiler/semantic.py:40–44,74–94,222–263` | Proof. Avoid assigning unresolved relationship fields to independently projected subjects, bind strict endpoints. | Affects relationship and subject ownership. | **HIGH-Hybrid** for competing interpretation upstream. Preserve compiler invariants. |
| Physical source recovery and supported readers — `compiler/ob.py:project:203–246` | Proof. Verify native source matches, reject unsupported readers and unverified rejected rows. | JSON support remains narrower than the recovery implementation. | **NONE-Symbolic**. |
| Grouped member partition and binding — `compiler/semantic.py:385–401`, `compiler/ob.py:247–303` | Proof. Bind physical member sets and safe dataset names. | Can expand one native relationship into many scored file pairs. | **NONE-Symbolic**. |
| Physical grain publication — `compiler/semantic.py:581–644`, `Q/witnessgraph/compiler/semantic.py:physical_grain:99–151`, call near `504` | Proof. New Q fix independently recovers a supported UCC while preserving logical subject identity. | 655+225 versus 609+180 OB grain credits. | **NONE-Symbolic** for verified grain. D2 selects business subjects separately. |
| Attribute merge — `compiler/semantic.py:451–489` | Set. Observed fields merged with nonempty accepted model metadata. | All 652 v1.5 OB accepted non-enum semantic annotations duplicate existing observation values. | **LOW** for reaffirmation. **HIGH-Hybrid** for new evidence or conflict resolution. |
| Numeric NA publication — `Q/witnessgraph/compiler/semantic.py:371–380` | Proof. Retain independently confirmed exclusions and prevent conflicting labels. | Addresses unsupported sentinel propagation. | **NONE-Symbolic**. |
| Enum and comparison constraints — `compiler/semantic.py:_enum_clause:297–330`, `ob_views:489–496` | Proof/Set. Generate executable `requires` expressions. | Main historical mixed-D2 regression channel. | **HIGH-Hybrid** before lowering. Require correct semantic meaning and execution. |
| Entity and concept creation — `compiler/semantic.py:498–528,581–656` | Set. Bind identity, attributes and abstract concepts. | 682 concept matches, 1,113 gold, 68 missing-business-identity publication losses. | **HIGH-Hybrid** for grounded subject and grouping choices. |
| Relationship endpoints — `compiler/semantic.py:_Endpoints:247–263`, `ob_views:529–554,709–792` | Proof. Column ownership, ordered exact mappings, guarded and physical relationships. | 1,117 native references expand into 1,160 exported relationship targets and 1,221 scored joins. | **HIGH-Hybrid** for semantic publication eligibility, symbolic for realization. |
| P2 guard payload — `compiler/semantic.py:guard_payload:119–177`, `ob_views:657–700` | Proof/Set. Unary constants, subtype attributes, member correspondence, column role restrictions. | 57 renamed subtype outputs and 15 missing guard-subject cases, among other losses. | **HIGH-Hybrid** for branch selection and binding. |
| Conditional mappings — `compiler/semantic.py:657–700,817–818` | Set. Compile eligible condition and target mappings. | 4/70/107 matched/predicted/gold on v1.5. | **HIGH-Hybrid**. A D2 guard classifier alone cannot recover absent subject or payload grounding. |
| Structural loss handling — `compiler/semantic.py:793–818` | K/Proof. Retain supported representation or record structural loss. | 28 same-row relation and 87 association views carry structural-loss representations. | **NONE-Symbolic** for loss accounting. |
| Metric exclusion and cap — `compiler/semantic.py:819–871` | Set. Across-member consistency, exclude keys and join fields, up to four aggregations and two additional counts. | 607 predictions with limited gold coverage. | **HIGH-Native** to rank supported metrics and avoid unhelpful publication. |
| Executable metric creation — `compiler/semantic.py:835–869`, `compiler/ob_checks.py:375–469` | Proof. Bind exact column references, SQL and expected execution. | An executable AVG can still be semantically meaningless. | **NONE-Symbolic** for execution, D2 for semantic eligibility. |
| Document-program OB mapping — `compiler/semantic.py:404–873`, `compiler/ob.py:319–331` | Target-dependent representability. | The three V and thirteen Q4 accepted OB document-contract views were marked `UNSUPPORTED_VIEW_KIND` in the publication ledger. | **HIGH-Hybrid** only after implementing supported target projection. |
| Burr classes and property roles — `compiler/semantic.py:burr_views:876–1198`, `compiler/burr.py:36–80,104–200` | Set/K. Identity binding, class mappings, relationship and attribute roles. | Q4 bridge reification losses dominate. | **HIGH-Native** for target-aware finite representation decisions. |
| Burr normalization and IRI checks — `compiler/burr.py:239–307,322–383` | Proof. Normalize mappings, avoid collisions and validate static identifiers. | Required for valid releases. | **NONE-Symbolic**. |
| DAB native contract — `compiler/dab.py:native_contract:51–278`, `DABCompiler:290–337` | Proof/Set. Executable public entries, dependencies, unresolved parameters, navigability. | 148/155 complete entries and 118/127 executable roots for V/Q4. | **HIGH-Hybrid** to prioritize supported entries. Preserve execution prerequisites. |
| EOB extension creation — `compiler/ob.py:extension:25–26`, `relationship:39–51`, `_dataset:120–162` | Proof. Serialize target-compatible metadata. | Existing structural confidence is not a calibrated downstream probability. | **HIGH-Hybrid** for carrying calibrated metadata in a permitted build artifact. |
| Critical-view accounting — `compiler/ob.py:319–331` | Proof. Every planned object accounted for and critical objects exact or renamed. | Blind post-hoc deletion of joins would break the compiler contract. | **NONE-Symbolic**. |
| SQL, relationship and document validation — `compiler/ob_checks.py:103–194,283–314,321–333,375–469` | Proof. Valid expressions, anti-invalid constraints, bag equality, match counts. | v1.5 passed all release checks despite low semantic scores. | **NONE-Symbolic**. |
| Readback and expected-view ledger — `compiler/ob.py:393–469`, `compiler/readback.py:6–32`, `runtime/gates.py:294–305` | Proof. Re-read published objects, verify membership, count equality and projection. | 168 v1.5 release chains, 504 snapshots and 327 OB exported files passed validation. | **NONE-Symbolic**. |
| Human-readable rendering — `runtime/readable.py:Renderer:33–139`, `title:142–156`, `keywords:159–203`, `summary:245–292` | Set/Proof. Deterministic presentation and aliases. | DAB reference-resolution defects are visible independently of induction. | **LOW**. Improve programmatic rendering and identifiers first. |

The requested `compiler/readable.py` functionality is implemented under `runtime/readable.py` in this line.

### A particularly important attribute finding

I independently joined active annotation slots to existing `FIELD_SEMANTICS` evidence by field ID and property.

| v1.5 OB-109 property | Active model annotation with identical observed value | Observed-only | Model-only additional value |
|---|---:|---:|---:|
| `na_values` | 502 | 130 | **0** |
| `unit` | 137 | 4 | **0** |
| `value_labels` | 13 | 4 | **0** |
| `enum` | 0 | 0 | 1,172 |

The 1,824 accepted field items are exactly accounted for by these counts.

The corresponding OB-dev18 P012 counts were:

- 419 duplicate missing-value annotations.
- 60 duplicate unit annotations.
- Three duplicate label annotations.
- 235 enum annotations.

The mechanism is visible directly in `candidates/contracts.py:128–135` and `compiler/semantic.py:33–53,451–458`.

These results do not imply that all attribute tasks can be deleted. A task can also contribute a label or proposed declaration. They do mean that **confirming an already-observed unit or sentinel contributes no new semantic value for that property in this implementation**.

This is why a simple D2 replacement experiment can spend many requests without affecting the final YAML.

---

## Stage 6 — Downstream consumption

### OB T2

| Atomic decision and source | Current mechanism | Observed bottleneck | D2 suitability |
|---|---|---|---|
| Blind question loading — `Q/wg_experiments/runners/eval_27b_ob_t2.py:_load_blind_questions:49–60` | Proof. Restrict question-visible fields. | Evaluation boundary. | **NONE-Symbolic**. |
| Ontology selection and delivery — same file `1068–1089` | Proof. Resolve arm, export sanitized ontology and reject unintended fallback. | v1.5 records 311 real predicted-ontology deliveries. | **NONE-Symbolic**. |
| Ontology sanitization — `H/eob_t2/agent_view.py:29–43,90–144` | Proof. Remove private metadata and review notes. | Confidence metadata is removed. | **NONE-Symbolic**. |
| Join preview and grain guidance — `Q/.../eval_27b_ob_t2.py:_join_preview:358–431` | Set. Directional multiplicity, keys, family warnings and restrictive visibility. | Strong solvers can follow plausible yet inappropriate paths. | **HIGH-Hybrid** for offline selection. Keep direction and physical warnings deterministic. |
| Section and entry ordering — `_bounded_sections:434–493` | Set. Query substring/token ranking, per-group interleaving, balanced section allocation and intact entries. | 10,500-character budget. | **MEDIUM** for offline semantic tags, **LOW** for an online D2 call in the first experiment. |
| Concept preview — `_concept_preview:507–583` | Set. Grounded concepts and relationships with bounded presentation. | Too much abstraction can distract from exact operational details. | **MEDIUM**. |
| Ontology preview assembly — `_ontology_preview:586–700` | Set. Source paths, grain, units, layout, metrics, SQL and warnings. | Stage A improved faithfulness but Stage B2 failed to establish accuracy gains. | **HIGH-Hybrid** for offline risk-aware publication. |
| Tool dispatch and execution — `159–231` | Proof. Validate arguments, execution contract and timeout. | Historical unanswered and execution failures. | **NONE-Symbolic**. |
| Answer delivery verification — `722–775,925–1016` | Proof/Gen. Validate delivered files and outputs, track tool outcomes and final turns. | V predicted has 24 unanswered, Q4 predicted 17. | **NONE-Symbolic** for delivery. **NONE-GenLLM-Only** for novel analysis. |
| Resume identity and isolation — `812–911,1090–1094,1196–1225` | Proof. Checkpoint, sanitized view identity and question configuration. | Essential to paired experiments. | **NONE-Symbolic**. |
| Answer scoring — `1287–1295`, `H/scripts/score_t2_official.py:23–34,49–80` | Proof. Official scoring and paired comparison. | Accuracy and partial-credit outcomes differ. | **NONE-Symbolic**. |

### DABstep

| Atomic decision and source | Current mechanism | Observed bottleneck | D2 suitability |
|---|---|---|---|
| Public input gate — `Q/wg_experiments/runners/dab.py:20–59` | Proof. Restricted public files and build verification. | This runner is not the full agent loop. | **NONE-Symbolic**. |
| Shared layer construction — `wg_experiments/runners/eval_27b_dab.py:65–96,114–146` | Proof/Gen. Build layer, monitor behavior and evaluate publicly permitted workload. | DAB construction rose from 153.3 to 1,912.7 seconds in the two historical lines. | **HIGH-Hybrid** for offline structure and document verification. |
| Catalog indexing — `runtime/catalog.py:WitnessGraphLayer.__init__:253–277` | Set. IDs, raw names, aliases and presentation titles. | Q4 has 153 missing semantic reference occurrences. | **NONE-Symbolic** for exact alias coverage. |
| Question-conditioned browse — `runtime/catalog.py:browse:299–319` | Set. Lexical matching, bonuses and cap six. | Relevant executable entries can be buried or omitted. | **MEDIUM** for improved offline metadata. |
| Entry resolution — `runtime/catalog.py:resolve:423–509` | K/Proof. Exact unique identifiers or aliases, parameters and bounded expansion. | Many misses have deterministic explanations. | **NONE-Symbolic** for unambiguous lookup. **MEDIUM** for a future ambiguous-candidate question. |
| Dependency and context expansion — `runtime/catalog.py:423–509`, `config.py:59–60` | Set. Resolve cap five, 8,000 target and 16,000 maximum delivery size. | Excess context and missing prerequisites can both hurt. | **MEDIUM** for calibrated offline ordering. |
| Rule/program execution — `compiler/dab.py:146–169,262–278` | Proof. Require parameters, execute grounded contracts and preserve observation status. | Many errors involve fee-rule execution rather than retrieval. | **NONE-Symbolic** for execution. |
| Agent reasoning and tools — `D/dabstep_eval/agents.py:176–184,226–244,277–301,361–397` | Gen. Multiple SQL/Python/tool turns and final answer. | 90 Q4 Python errors, 82 turn-limit tasks. | **NONE-GenLLM-Only** for arbitrary synthesis. **LOW** for an online decision intervention. |
| Evaluation and monitoring — `wg_experiments/runners/eval_27b_dab.py:149–257` | Proof. Pinned configuration, grading and run integrity. | Both archives score 86/200 officially. | **NONE-Symbolic**. |

### A concrete downstream implementation defect

The Q4 DAB archive contains 202 rows. Two initial connection failures subsequently succeeded, leaving 200 final tasks. See `A:364–382` and `QR/dab_open200/records.jsonl:87,171`.

I reconstructed the alias lookup using the published DAB contracts, display titles and missing-reference telemetry.

| Missing reference category | v1.5 | Qwen4 |
|---|---:|---:|
| Exact match to a unique displayed title absent from the resolver index | 3 | **38** |
| Ambiguous raw alias | 1 | 49 |
| No matching registered alias or unique title found | 1 | 66 |
| Total | 5 | **153** |

The 38 Q4 unique-title cases occur in 13 tasks, seven of which were incorrect. Examples are in `QR/dab_open200/records.jsonl:26,28,29`. Ambiguous examples occur at `15,17,38`.

The relevant contract is `QR/dab_open200/wg_qwen4/builds/context/snapshots/<final>/dab/contract.json:1`. The implementation constructs display names in `runtime/readable.py:142–156`, returns those names in `runtime/catalog.py:299–319`, and resolves references against a more restricted alias set in `runtime/catalog.py:253–277,423–446`.

This is a programmatic correction opportunity. It provides no evidence that 38 missing references, or even the seven incorrect tasks, would become correct after repairing the resolver.

---

# 3. Brutal post-mortem of the existing D2 integration

## 3.1 What was actually tested

The historical `m2_mixed` experiment was a **restricted model substitution experiment**.

It used `R/m2_profile.json`. The current v3 profile is in `V/m2_profile_v3.json`, and I found no equivalent `m2_profile_v3.json` in the inspected M2 verification source tree.

The original experiments used:

```text
WG_NEURAL=0
WG_DECISION=0
WG_M2=1
WG_M2_POLICY=skip_det
WG_M2_MIXED=1
```

This matters because `WG_DECISION=1` has side effects outside the M2 router.

### Historical result comparison

| Metric | OB-dev18 `skip_det` | OB-dev18 mixed | Burr-dev20 `skip_det` | Burr-dev20 mixed |
|---|---:|---:|---:|---:|
| Primary score | .292 | .291 | .727880 | .729665 |
| Displayed change | | **−.001** | | **+.001785** |
| Total calls | 741 | 732 | 476 | 477 |
| D2 calls | 0 | 57 | 0 | 9 |
| D2 questions | 0 | 106 | 0 | 9 |
| Remaining generative calls | 741 | 675 | 476 | 468 |
| Total tokens | 470,183 | 441,308 | 412,339 | 406,252 |
| Build seconds | 1,091.0 | 1,066.5 | 473.9 | 486.4 |
| Constraints | .255 | **.243** | — | — |
| Attribute semantics | .034 | .034 | — | — |
| Naming | — | — | .483175 | .483175 |

Sources:

- `R/clean_suite.log:4,8,12,16,20,22–24,28,32,46–48`
- `MO/{skip_det,m2_mixed}/summary.json:9–25,45–80`
- `MB/{skip_det,m2_mixed}/summary.json:14–33,35–70`

The OB mixed run reduced aggregate construction time by approximately 2.25% while losing score. Burr construction time increased by approximately 2.64%.

This is a poor result for deployment.

---

## 3.2 Why the router chose those particular tasks

The historical router computes

\[
V_s(a)=I_s U_s p_{t,a}
-\lambda t_{t,a}
-\mu c_{t,a},
\]

with

\[
I_s=w_t(1+\log(1+\deg(s))).
\]

Most ordinary uncertain structural tasks receive \(U_s=1\). Attribute uncertainty is \(n/(n+1)\). Contested cases can receive a calculated VOI. Determined cases are frequently programmed or stopped.

The uncertainty variable therefore is not strictly binary, although it is very coarse.

Sources:

- `M/witnessgraph/induction/router.py:161–245`
- `V/witnessgraph/induction/router.py:95–139,167–214,216–290`

For the historical profile, \(\lambda=.08,\ \mu=.05\).

### Attribute extraction

`R/m2_profile.json:39–63` implies

\[
V_{\rm D2}=.72IU-(.08\cdot .55+.05\cdot .30)
=.72IU-.059
\]

and

\[
V_{\rm G}=.82IU-(.08\cdot1.6+.05\cdot1.1)
=.82IU-.183.
\]

D2 wins whenever

\[
IU<1.24.
\]

### Conditional roles

`R/m2_profile.json:117–140` similarly implies

\[
V_{\rm D2}=.58IU-.0485,
\qquad
V_{\rm G}=.62IU-.131.
\]

D2 wins whenever

\[
IU<2.0625.
\]

This explains the selection effect. The router preferentially substitutes D2 into relatively low-impact tasks based on assumed aggregate reliability and time. It does not evaluate D2’s actual distribution, uncertainty or incremental semantic value on the individual example.

The current v3 profile changes the constants and protects structural work. Its `0.75` and `0.80` entries are principally assumed task-success parameters, not universal D2 decision-confidence thresholds.

### Historical coverage

On OB-dev18, the mixed run dispatched:

| Task family | Generative baseline | Mixed |
|---|---:|---:|
| Entity naming | 273 | 273 G |
| Relation topology | 210 | 210 G |
| Structural bundle decisions | 28 | 28 G |
| Document tasks | 26 | 26 G |
| Attribute tasks | 136 | 87 G + **49 D2** |
| Conditional guards | 19 | 11 G + **8 D2** |

On Burr-dev20 it dispatched seven guard decisions and two attribute tasks to D2, covering only three units.

The relevant routing records are `MO/m2_mixed/wg_27b_auto/builds/<unit>/build.json`, including the example `fdabench-genes/build.json:531–625`, and `MB/m2_mixed/wg_27b_auto/builds/unit_004/build.json:132–211`.

**The historical experiment did not test D2 on the important association, identity, structural bundle, lake-wide semantic join-publication or general schema-role decisions.**

---

## 3.3 Reconstruction of all 66 historical D2 calls

This is the strongest additional forensic evidence from this investigation.

The historical build telemetry retains action assignments and native snapshots, but not complete D2 distributions per task. I reconstructed the original request payloads in memory using:

- The historical initial source and field references.
- Registry ordering and task descriptions.
- Attribute evidence and active annotations.
- Guard domains and branch evidence.
- The historical request construction logic.
- Exact canonical cache-key matching.

Relevant source locations are:

- `M/witnessgraph/build.py:53–82`
- `M/witnessgraph/induction/tasks.py:56–70,132–147,161–168,194–266`
- `M/witnessgraph/induction/attributes.py:44–108`
- `M/witnessgraph/induction/symbols.py:43–74,116–133`
- `M/witnessgraph/induction/client.py:729–868`
- `W/.tmp/vllm_services/decision2_lb_8003.py:57–58,123–135`

All 66 requests matched cached response keys. One legal-lake field required recovering the same archived `FieldRef` ending `c915e` from the Qwen4 snapshot of that same dev lake because the historical patch lacked the full candidate value.

That recovery used archived field evidence, not a target label.

This is **request-compatible cache reconstruction**, not a contemporaneous network trace. It cannot establish that all historical calls were cold or received a newly generated upstream response.

| Reconstructed property | OB-dev18 | Burr-dev20 |
|---|---:|---:|
| Calls matched | 57/57 | 9/9 |
| Questions matched | 106/106 | 9/9 |
| Input tokens represented | 17,920 | 2,307 |
| Output tokens | 0 | 0 |
| Attribute calls | 49 | 2 |
| Guard calls | 8 | 7 |
| Single-question calls | 33 | 9 |
| Maximum observed historical batch | 8 | 1 |

The original mixed run used the native batching capability only weakly.

### Reconstructed attribute behavior

On OB-dev18, the 49 attribute requests contained 98 binary questions.

| Item type | Questions | Accepted by D2 adapter |
|---|---:|---:|
| Unit | 36 | 36 |
| Enum | 52 | 40 |
| NA values | 10 | 6 |
| Total | 98 | **82** |

The corresponding original 27B baseline retained 97 of those 98 properties.

The observed differences were:

- **11 lost enum annotations**
- **Four lost NA annotations**
- Zero newly retained property annotations relative to 27B

The final mixed native graph contained exactly the 82 properties predicted by the adapter’s threshold logic.

The model’s raw binary argmax would have accepted 81. The adapter accepted 82.

There is also a useful preliminary uncertainty diagnostic:

| Reconstructed group | N | Mean \(P(\mathrm{YES})\) | Mean binary entropy, bits |
|---|---:|---:|---:|
| Retained by mixed | 82 | .8483 | .5225 |
| Lost relative to 27B | 15 | .2871 | .8331 |
| Rejected by both | 1 | .0386 | .2358 |

This suggests that uncertain property disagreements are potentially detectable. It is **not a calibration result**, because agreement with 27B is not a correctness label.

Interestingly, none of these 98 reconstructed property values exceeded the adapter’s 180-character assertion-value truncation. Truncation remains a real implementation risk, but it does not explain these particular losses.

---

## 3.4 Exact OB-dev18 regression decomposition

I reconstructed the 11-metric objective from `MO/{skip_det,m2_mixed}/wg_27b_auto/scores-11metrics/runs.jsonl:1–18` using `H/scripts/score_report_11metrics.py:29–115`.

| Quantity | Value |
|---|---:|
| Reconstructed baseline | .292448843 |
| Reconstructed mixed | .291143287 |
| Difference | **−.001305556** |
| Constraints contribution | **−.001280864** |
| Concept matching contribution | −.000024691 |
| Constraints share | **98.1%** |

The displayed difference is −.001 because the historical objective is rounded to three decimals.

The aggregate constraints counts changed as follows:

\[
1649/3189/26259
\longrightarrow
1638/3175/26259.
\]

The order is matched valid anchors, predicted raw anchors and gold valid anchors.

The official constraints metric is important here. `H/eob_t1/score/layers.py:837–855` intersects valid predicted and valid gold **column anchors**, with all raw predicted anchors contributing to the precision denominator. A stricter semantic classifier can remove a constraint from an anchor that the scoring protocol credits, even if its exact chosen enumeration deserves scrutiny.

### The six declining lakes

| Lake | Constraint matched/predicted before → after | Objective contribution | Archived explanation |
|---|---|---:|---|
| `bi-bench/229334275` | 13/17 → 9/11 | −.00041667 | Six lost D2-routed enums, no other changed field-property annotation |
| `bi-bench/113826403` | 14/26 → 12/24 | −.00020370 | Two lost **27B-routed** enums, including a malformed property request |
| `bi-bench/481604864` | 5/6 → 4/5 | −.00022222 | Lost D2-routed `DeathCause` enum |
| `bi-bench/302735597` | 14/16 → 12/14 | −.00031481 | D2 lost `Device`, 27B lost `FY` |
| `kramabench/wildfire` | 14/25 → 13/23 | −.00008025 | D2 lost `cause_ind`, with non-D2 drift as well |
| `kramabench/biomedical` | 48/89 → 47/89 | −.00004321 | D2 lost `mutation_classification`, plus non-D2 annotation drift |
| Biomedical concept matching | .262 → .258 | −.00002469 | Additional concept difference |

Independent source anchors for the field-level findings:

- `MO/m2_mixed/wg_27b_auto/builds/bi-bench-229334275/build.json:5657–5666,6155–6164,6787–6796`. Cache rows `1042,1073`. The corresponding ontology exports differ at approximately lines `97–135,431–435`.
- `.../bi-bench-113826403/build.json:3317–3323,3471–3480`. The lost properties were `WorkDayEng` and `Supplier Type`. The D2-routed task was a different relation.
- `.../bi-bench-302735597/build.json:1822,1916–1925`. Cache row `1169`, \(P(\mathrm{YES})\approx.148\).
- `.../bi-bench-481604864/build.json:448–457`. Cache row `1323`, \(P(\mathrm{YES})\approx.269\).
- `.../kramabench-biomedical/build.json:4670–4679`. Cache row `1551`, approximately .234.
- `.../kramabench-wildfire` final snapshot, cache row `1772`, approximately .308.

The per-unit scoring changes occur in lines `3,5,10,11,15,17` of both archived score JSONL files.

The two cleanest D2-related enum-loss lakes, `229334275` and `481604864`, account for approximately **48.9% of the total reconstructed regression**. The remaining cases demonstrate why attributing the entire −.00130556 to D2 would be scientifically unsound.

There were 12 unchanged lakes and six declining lakes. There were no improved OB-dev18 lakes in this comparison.

### Guard decisions show even clearer adapter distortion

| Lake/field | Cache row | Native evidence from D2 | Final mixed selection |
|---|---:|---|---|
| `229334275/Type` | 1118 | SUBTYPE .293, ABSTAIN .268, ordinary .214 | Ordinary |
| `365351831/IsToday` | 1260 | **ABSTAIN .454**, ordinary .337 | Ordinary |
| `biomedical/role` | 1572 | **CONSTANT .576**, ordinary .170 | Ordinary |
| `biomedical/Variant_Type` | 1577 | Ordinary .460, subtype .272 | Ordinary |
| Astronomy four flag decisions | 1488–1491 | Several close distributions | Ordinary in all four |

All eight mixed OB guard decisions ended as `TRUE`, meaning ordinary attribute.

The normalized entropy of these eight requests was approximately **0.873–0.994** on a scale from zero to one.

This is powerful evidence of a mismatch between what the API reported and what the application represented. Several almost maximally uncertain distributions became definitive ordinary-role selections.

---

## 3.5 Why Burr-dev20 improved by only +.001785

The entire aggregate gain came from **one database**.

`MB/skip_det/records.jsonl:5` and `MB/m2_mixed/records.jsonl:3` identify `unit_004` as the changing case.

Six `contains_*` Boolean guard decisions were routed to D2.

| Property | 27B baseline | Mixed |
|---|---:|---:|
| Data properties | 7 | 7 |
| Conditional constant object properties | 6 | 0 |
| Scored attribute predictions | 13 | 7 |
| Attribute precision | .0769 | .1429 |
| Attribute F1 | .1429 | .2500 |
| Unit macro | .1310 | .1667 |

The aggregate change is

\[
\frac{.1667-.1310}{20}\approx .001785.
\]

Sources:

- `MB/m2_mixed/wg_27b_auto/builds/unit_004/build.json:132–211`
- `MB/{skip_det,m2_mixed}/wg_27b_auto/builds/unit_004/snapshots/<final>/burr/prediction.json:1`
- D2 cache rows `28,30,31,32,33,34`

On those six decisions D2 assigned approximately:

- Ordinary-role probabilities .485–.652.
- Abstention probabilities .291–.461.
- Constant-role probabilities .040–.058.

Crucially, **the program’s initial choice was already ordinary in all six cases**.

The 27B proposal introduced the harmful constant relations. D2 mostly preserved the initial state.

The other 19 Burr-dev20 units were unchanged.

The experiment therefore supplies evidence that the default should have been protected more effectively. It provides very weak evidence of incremental D2 value over a carefully implemented program-only policy.

---

## 3.6 Architectural mistakes in `client.py:707–919`

The relevant v1.5 file ends at line 919 for this implementation. The requested range through 950 includes no further D2 mechanism in this checkout.

| # | Implementation issue | Exact location | Consequence and correction |
|---|---|---|---|
| 1 | Distribution discarded immediately | `client.py:784–790,821–868` | Return the full typed probability distribution and provenance. |
| 2 | Fixed binary property thresholds | `784–789` | DDL/DOC .35, otherwise .46. No verified task-specific calibration or asymmetric-error justification. |
| 3 | Missing answer silently becomes NO | `784–787,909–912` | Missing probability becomes zero. Treat incomplete responses as unavailable evidence. |
| 4 | Missing probabilities for ordinary choices | `821–825` | Zero defaults and deterministic sort can create an arbitrary winner. Validate all required options. |
| 5 | Guard override suppresses the model winner | `829–838` | CONSTANT requires .90 without document evidence. SUBTYPE often requires .58. Preserve alternatives and calibrated risk. |
| 6 | Unreachable subtype fallback | `832–835` | A highest-probability CONSTANT and a different SUBTYPE with probability ≥.58 cannot coexist in a normalized distribution. Remove this impossible branch. |
| 7 | Inconsistent ABSTAIN semantics | `839–852` | Multiple margins and exceptions permit confident-looking assignments even when abstention wins. Separate model abstention from graph-native `UNRESOLVED`. |
| 8 | Arbitrary bundle fallback | `839–845` | Bundle .72 and naming .20 rules have no demonstrated semantic calibration. |
| 9 | Generic confidence cutoffs | `846–852` | .34, .10, .18 and .25 are independent hand-tuned conditions with different meanings. Replace with calibrated decision loss. |
| 10 | Artificial citations | `854–866` | Citations are assembled after selection from available evidence, not returned evidence attribution. Maintain explicit candidate-to-witness dependencies. |
| 11 | Alternatives reduced and ignored | `867–868`, `engine.py:88–100` | Alternatives ≥.12, top three, are produced but do not enter joint inference. |
| 12 | Local context truncation | `client.py:752,758–759,792–798` | Property text truncated to 180 characters, first three evidence lines to 220 each, structural context to 40 symbols, 16 evidence entries and 8,000 characters. Add completeness flags and adaptive packing. |
| 13 | Insufficient shared-context batching | `760–776,799–812` | Attribute batching is request-local. Ordinary structural decisions use one `pick` question. Introduce cross-slot batching over a frozen lake evidence manifest. |
| 14 | Coverage restriction | `router.py:198–203`, `m2_profile_v3.json:15–55` | D2 effectively limited to eligible attributes and guards under explicit M2. |
| 15 | Coded-field exclusion | `client.py:748–749`, `router.py:198–203` | The most semantically difficult codebook tasks cannot use the current D2 route. Generate grounded alternatives first. |
| 16 | Zero-assertion silent success | `client.py:756–757` | An empty property response can hide missing proposal coverage. Record no-candidate versus explicit rejection. |
| 17 | Explicit and implicit fallback differ | `client.py:180–191,227–236` | Explicit D2 `None` becomes an invalid proposal, while implicit routing can fall through to generation. Define one explicit failure policy. |
| 18 | Incomplete timing and cost accounting | `client.py:711–726,781–783,817–819` | No per-slot cold/cache identity, decision entropy, upstream attempts or calibrated outcome. |
| 19 | Partial batch failure discards prior work | `client.py:760–790` | A later exception returns `None` after earlier batches may already have been counted. Preserve individual question states. |
| 20 | Neural join gate sees a restricted subset | `candidates/joins.py:681–695`, `client.py:871–919` | Most actual published join decisions are never assessed by D2. |
| 21 | Neural gate uses only first pair | `client.py:879–884` | The design cannot generally describe a composite relationship by examining just its first component. |
| 22 | Neural join thresholds mix unrelated scales | `client.py:905–915` | YES .44, or .32 with CAC ≥.92, fallback CAC ≥.62. No demonstrated joint calibration. |
| 23 | Global feature flag changes multiple interventions | `review.py:239–240,641–658`, `joins.py:602–628` | Confounds D2 effects with candidate budget, review cap and CAC escalation. |
| 24 | Model-selected patch receives fixed solver utility | `enrichment.py:175–191` | Converts uncertain preferences into +2 structural utility and potentially additional annotation utility. |
| 25 | Hard automatic policy application can overwrite statistical preferences | `policies.py:147–186` | Ensure uncertain semantic policies enter the same optimization before default pinning. |
| 26 | No independent semantic-use state | `topology.py:182–234`, `contracts.py:41–67`, `semantic.py:709–792` | A physically supported join can be published as an intended semantic relationship without an independently calibrated selection. |
| 27 | No semantic calibration protocol | `router.py:206–290`, profiles | Assumed aggregate success parameters substitute for empirical reliability on the current slot. |
| 28 | Cache does not preserve research-grade experiment identity beyond payload | `decision2_lb_8003.py:43–48,123–145` | Cannot recover all historical prompt versions, model revisions or cold latencies from the cache alone. |

One additional point deserves emphasis. The generated alternative can influence two utility paths:

1. The accepted structural patch receives `+2`.
2. A compatible metadata annotation, if present, normally receives an additional positive utility.

The exact joint effect depends on the enabled annotations and factor dependencies. A clean fusion implementation must prevent an option from receiving greater semantic influence simply because it creates more annotatable children.

---

## 3.7 What Dec-10 Tier 2 really demonstrated

The source of the frequently quoted 0.7% result is:

`D/runs/decision_3proc_v3_20261207_tier2/capability_map.md:48–70`.

The experiment considered 661 common eligible instances and 453 baseline failures.

| Attribution category | Recovered failures | Share of 453 |
|---|---:|---:|
| A — raw-trajectory decision intervention | 26 | 5.74% |
| B1 — additional structured-state plus rule intervention | 14 | 3.09% |
| B2 — additional structured-state plus Gemini intervention | **3** | **0.662%** |
| C — unresolved | **410** | **90.51%** |

Two B2 rescues came from DABstep search and one from FinMMDocR construction.

The attribution order and eligibility logic are implemented in `D/dabstep_eval/run_decision_eval.py:1786–1792,1812–1867`.

### Important qualification

The API accounting identifies **`gemini-decision-1`** in every Tier 2 process.

The 0.7% figure is an incremental rescue count after earlier attribution categories have been assigned. It is not an overall accuracy delta, a net causal improvement, or a measured D2 success rate.

### What the separate arms show

| Intervention | Evidence |
|---|---|
| DABstep pruning C5 | Average prompt tokens fell from 88,336 to 78,274, approximately 11.4%. Mean latency increased from 67.6 to 73.7 seconds. Paired improvement was only one case. |
| DABstep search R4 | +4 rescues, −1 regressions in its paired population. Structured-rule R2 also had +4/−1, with slightly different eligible samples. |
| DocFinQA pruning C5 | Approximately 13.8% prompt reduction and +11/−6 paired changes. |
| DocFinQA search R4 | +15/−18, net negative. |
| FinMMDocR construction G2 | Same-stage G2 versus G0 +1.47 pp, \(p=.349\). Cross-stage G2 versus R0 +5.27 pp, \(p=.0026\), with substantial confounding. |

Sources are `capability_map.md:10–31,37–46` and `D/reports/tier2_class_c_offline_attribution_20261210.md:35–37`.

### Class C analysis

The detailed report identifies 410 unresolved cases corresponding to 272 unique questions.

- 280/410 hit the turn budget.
- 271/410 hit the turn budget and exhibited a final tool-call terminator leak.
- 130/410 stopped normally and were still wrong.
- In the 164 DABstep Class-C instances, 163 had requested the manual’s central fee-rule section and all 164 attempted code execution.
- Among the 40 normally stopping DABstep failures, 13 had partial `fee_ids` lists, 13 were close numerical misses within 5%, and six had larger numerical or rule errors.

These findings are documented in `D/reports/tier2_class_c_offline_attribution_20261210.md:14–37,122–133,156–167`.

The evidence does not prove that all relevant database rows were retrieved. The logs retained limited tool-argument prefixes and incomplete return-value information.

### Relationship to WitnessGraph

The common architectural weakness is applying a bounded decision mechanism where the actual missing capability is one or more of:

- finding an absent hypothesis,
- correctly grounding a business rule,
- synthesizing an executable program,
- recovering the right evidence,
- executing an analysis reliably,
- delivering an answer within budget.

A discrete decision API can choose among supplied actions. It cannot automatically supply the missing semantic object or execute the required mathematics.

**The prior evidence supports placing D2 earlier, inside semantic construction over explicit alternatives. It does not demonstrate that this earlier placement will succeed.**

---

# 4. First-principles unified fusion architecture

## 4.1 Central research hypothesis

I propose one architecture organized around the following principle:

> Every semantic assertion has an explicit hypothesis space, physical admissibility conditions, independent semantic preferences and a publication decision governed by calibrated risk.

The model is a **witness-constrained conditional factor graph**.

It has three kinds of information:

1. Physical evidence and hard verification.
2. Calibrated semantic preference among admissible hypotheses.
3. The expected benefit and risk of exposing a chosen hypothesis to a downstream consumer.

All three use the same native graph, evidence identifiers and verification infrastructure.

```text
                   Programmatic candidate enumeration
                                  │
                       Physical witness construction
                                  │
                 ┌────────────────┴────────────────┐
                 │                                 │
           Proven facts                    Ambiguous hypotheses
                 │                                 │
                 │                     Shared-context D2 scoring
                 │                                 │
                 │                     Calibrate and estimate risk
                 │                                 │
                 │                 ┌───────────────┴──────────────┐
                 │                 │                              │
                 │           Sufficient evidence          Missing hypothesis
                 │                 │                      or high uncertainty
                 │                 │                              │
                 │                 │                   Selective G proposal
                 │                 │                              │
                 │                 └───────────────┬──────────────┘
                 │                                 │
                 └─────────────────┬───────────────┘
                                   ▼
                 Joint constrained MAP + CEGIS verification
                                   │
                    Structural proof + semantic confidence
                                   │
                       Risk-aware target publication
                                   │
                  Validated OB / Burr / DABstep contracts
```

The architecture deliberately has **no per-turn D2 agent controller**.

---

## 4.2 A mathematical model that preserves WitnessGraph’s guarantees

### Step 1. Preserve the physical feasible set

Let \(x\) denote structural choices, \(a\) semantic assertion choices and \(y\) publication choices.

For each physical or logical obligation \(j\), define

\[
\psi_j^{\mathrm{hard}}(x,a)=
\begin{cases}
0,&\text{obligation admissible},\\
-\infty,&\text{certified contradiction}.
\end{cases}
\]

The established WitnessGraph solver determines the optimum evidence prefix

\[
b^\star =
\max_{\mathrm{lex},\,x,a}
\bigl(D,I,S,-L\bigr),
\]

subject to the registered hard obligations.

The admissible optimum class is

\[
\mathcal F^\star =
\left\{(x,a):
\psi_j^{\mathrm{hard}}(x,a)>-\infty\;\forall j,\;
F_{1:4}(x,a)=b^\star
\right\}.
\]

This retains the meaning of `Backbone.DETERMINED`.

Model uncertainty must never be converted into:

- a new UCC,
- an IND proof,
- a certified FD,
- a declaration,
- a counterexample,
- an observed document execution,
- a hard semantic prohibition.

### Step 2. Obtain a calibrated distribution over each semantic slot

For a slot \(s\), let

\[
\mathcal D_s=\{v_1,\ldots,v_k\}
\]

be its meaningful admissible alternatives.

Let \(c_s\) contain the relevant context, including raw spellings, declared keys, competing interpretations, evidence scope, physical observations and neighboring semantic roles.

D2 returns

\[
q_s(v)=P_{\mathrm{D2}}(v\mid c_s).
\]

Fit a small calibration function using dev-only out-of-fold predictions:

\[
\tilde q_s(v)=
\operatorname{softmax}
\left(
\frac{\log(q_s(v)+\epsilon)}{T_{g(s)}}+
b_{g(s),v}
\right).
\]

Here \(g(s)\) is an appropriate decision family.

For sparse families, use a shared temperature with strong shrinkage. Do not fit individual per-label offsets unless independent evaluation demonstrates that the extra degrees of freedom are justified.

For binary decisions, the equivalent simplest calibration is

\[
\operatorname{logit}\tilde q_s
=
a_g\operatorname{logit}q_s+b_g.
\]

The identity calibration \(a=1,b=0\) must be included as a baseline.

### Step 3. Add incremental semantic information

The user’s proposed potential is directionally correct:

\[
\phi_s(v)=
\beta_s
\log
\frac{P_{\mathrm{D2}}(v\mid c_s)+\epsilon}
     {P_{\mathrm{prior}}(v)}.
\]

I would refine it to

\[
\boxed{
\phi_s(v)=
\beta_g\,r_s\,
\operatorname{clip}
\left[
\log
\frac{\tilde q_s(v)+\epsilon}
     {\pi_s(v)+\epsilon},
-B_g,B_g
\right]
}
\]

where:

- \(\pi_s(v)\) is the semantic baseline probability conditional on the available program evidence and candidate-generation process.
- \(\beta_g\) is the validated contribution for the decision family.
- \(r_s\) measures the reliability of this particular observation, including completeness and model abstention.
- \(B_g\) bounds the influence of one model response.
- \(\epsilon\) prevents infinities.

For two alternatives,

\[
\phi_s(v_1)-\phi_s(v_2)
=
\beta_g r_s
\left[
\operatorname{logit}\tilde q_s(v_1)
-
\operatorname{logit}\pi_s(v_1)
\right]
\]

before clipping.

### Why subtract the prior?

D2 already sees physical evidence that the existing graph uses.

A model scoring `STRICT_FK` after seeing complete inclusion should not receive fresh independent evidence credit for recognizing the same inclusion fact.

The residual construction asks whether D2 adds meaningful semantic discrimination beyond the program’s physical baseline.

This is not automatically an exact Bayesian likelihood ratio. That interpretation requires additional assumptions about the model’s training prior, candidate selection and conditional independence.

I would explicitly present this as a **calibrated discriminative residual potential**, validated against simpler alternatives.

The strongest baseline is a cross-fitted program-only semantic predictor using the same low-dimensional physical features. It can be replaced with the existing program preference when data are insufficient for fitting.

### Step 4. Integrate with the current integer/Fraction solver

Use the existing six-coordinate representation

\[
F_{\mathrm{new}}=
\left(
D,I,S,-L,\;
U_{\mathrm{program}}+\sum_s\phi_s(x_s),\;
M
\right).
\]

No change is required to the evidence-prefix dimensions.

For reproducibility, transform each bounded potential to a deterministic fixed-point rational:

\[
\phi_s^{(Q)}(v)=
\frac{\operatorname{round}(Q\phi_s(v))}{Q}.
\]

A scale such as \(Q=10^4\) is an implementation proposal. The stability of the selected solution under different rounding scales must be checked.

The existing `Fraction` arithmetic in `solver/factors.py:2–28,85–101` and `induction/enrichment.py:1–8,175–181` makes this a natural minimal-diff implementation.

### Step 5. Remove duplicate preference credit

The solver must apply exactly one semantic contribution per distinct decision and evidence package.

For example, when a proposed `REIFY` choice also attaches an entity label:

- The representation preference belongs to the association slot.
- The name is a separate presentation fact.
- Accepting a valid label cannot retrospectively make reification more likely.

Conditional dependent factors should be normalized or centered so that adding optional metadata does not systematically favor the parent that happens to have more attachable child facts.

This is essential for preventing a new version of the current `+2` override problem.

---

## 4.3 Why association is a useful first soft-factor test

The current bridge mechanism:

```text
Eligible two-endpoint bridge
    COLLAPSE      structural support 1, utility 1
    REIFY         structural support 1, utility 0
    UNRESOLVED    structural support 0
```

The precise code is `candidates/topology.py:_bridge:237–252`.

The ordinary generative vote then adds utility 2 through `induction/enrichment.py:175–181`.

When Qwen4 chooses `REIFY`, that model preference can reverse the default.

The archived B0→Q4 comparison establishes:

- All 30 eligible bridges started collapsed.
- B0 retained all 30.
- Qwen4 changed ten to reified.
- Six large losses contributed −.048816 of the −.054869 total macro regression.
- Nine declining databases with the same switch contributed −.058947 before offsetting gains.

`A:175–251` gives the unit-level evidence.

For `unit_040`, the score changed from 1.0000 to 0.2667. For `unit_042`, the wrong structural choice occurred with **zero repairs, zero invalid proposals, zero verification rejections and zero abstentions**.

A calibrated alternative would first preserve the program preference:

\[
\Delta U_{\rm program}
=
U_{\rm COLLAPSE}-U_{\rm REIFY}=1.
\]

Reification wins only when

\[
\phi(\mathrm{REIFY})-\phi(\mathrm{COLLAPSE})>1
\]

after all other compatible factors are considered.

An illustrative binary neutral-prior example gives:

- D2 .55 versus .45, log-odds difference .201.
- D2 .70 versus .30, difference .847.
- D2 .90 versus .10, difference 2.197.

At a hypothetical \(\beta=.5\), the first two preferences cannot reverse the default. The third could.

These values illustrate the mathematical behavior. They are not fitted weights or recommended thresholds.

### A necessary target distinction

Burr strongly rewards collapsing payload-free bridges into endpoint relationships. OB can retain reified association datasets, and its current compiler records structural loss for association views.

Therefore the real semantic question should distinguish:

1. Does the source represent a separately identifiable association occurrence?
2. Does the publication target benefit from an association class or a direct edge?
3. Can bags, foreign keys and payloads still be represented faithfully?

A universal `COLLAPSE` preference would itself be benchmark-specific overfitting.

**Initial verdict:** run the D2 association comparison, but make the program-default-only control mandatory. The archive already provides a strong reason to protect that default.

---

## 4.4 Identity and the biomedical misconception

The identity slot is a high-volume and potentially valuable D2 application.

The relevant evidence is `A:256–310,332–360`.

On the 487 matched ambiguous OB-99 identity requests:

| Outcome | B0 27B | Qwen4 |
|---|---:|---:|
| Selected identity candidate | 487 | 391 |
| UNRESOLVED | 0 | 96 |
| Originally unresolved | 280 | 280 |
| Subsequently supplied identity | 280 | 184 |

Across the 32 declining units, the audit identified 82 removed and 17 changed keys.

The grain metric contributed −.004542 of the approximately −.006327 OB-99 objective change, or **71.8%**.

### Why the biomedical example needs qualification

The v1.5 biomedical initial graph has:

- 26 identity slots.
- 15 underdetermined identity slots.
- **Zero identity domains containing `LOGICAL`.**

The historical B0 versus Qwen4 biomedical score changed from 23/25 to 12/25 grain credits. The particularly important documented case is a folded group of README worksheets:

- B0 chose `Sheet`.
- Qwen4 chose `UNRESOLVED`.

The public scorer accepts alternative minimal UCCs at physical-file scope, which can award credit to a README worksheet’s `Sheet` column for other biological datasets inside that workbook.

The supporting scorer paths are `H/eob_t1/score/core.py:239`, `H/eob_t1/score/layers.py:523,707–744` and `A:332–360`.

A D2 comparison between `LOGICAL` and `UNRESOLVED` could not directly fix that historical case because the logical candidate was absent.

### Correct architecture

Introduce or retain two related but distinct choices:

\[
G_r=\text{physical row grain}
\]

and

\[
S_r=\text{business subject identity}.
\]

For example:

```text
Physical grain
    (patient_id, visit_id, observation_time)

Business subject
    patient_id

Semantic interpretation
    repeated visit observation
```

The first is verified by the program. The second can be scored among supported alternatives.

The Qwen4 P0.3 fix already provides the beginning of this architecture in `Q/witnessgraph/compiler/semantic.py:99–151,504`.

If the model abstains about the business subject, retain the independently certified physical grain. Prevent semantic uncertainty from deleting valid physical information.

Also distinguish:

- physical unique identifier,
- repeated logical subject,
- accidental unique tuple,
- spreadsheet structural identifier,
- record occurrence only.

The present `_alternative` function calls all nonempty identities `KEY`, which discards precisely this distinction.

---

## 4.5 The decisive join finding

### Why a D2 soft factor on `join_key` alone will fail

Consider the current `candidates/topology.py:_link:193–214`.

A verified strict relationship can receive an instance-evidence coordinate of 2. A surviving partial relationship can receive 1. OFF generally lacks corresponding evidence, except where the code deliberately preserves an unresolved rivalry.

For an active relationship with a better evidence prefix,

\[
F_{1:4}(\mathrm{ON}) >
F_{1:4}(\mathrm{OFF}),
\]

no finite fifth-coordinate preference can reverse the decision.

If a D2 scorer thinks the relationship is semantically wrong, setting a negative utility leaves it active.

Moving D2 into the evidence prefix would solve the optimization symptom by corrupting the interpretation of structural proof.

**The solution is a distinct semantic-use variable.**

### Independent reconstruction of published joins

I reconstructed the scorer’s physical edge universe from:

1. The archived final native snapshot’s `SourceRef` paths.
2. `model.semantic_model.yaml` raw path expressions.
3. The compiler ledger’s relationship target identifiers.
4. Exact expansion of physical contributor combinations.
5. The scorer’s case-normalized, direction-independent column-pair keys.

The reconstructed number of scored edges matched every nonzero archived per-lake prediction denominator.

| Population | Native active views | Published relationship targets | Unique scorer edges | Edges supported exclusively by STRICT_FK views | Unmatched edges | Minimum unmatched strict-only |
|---|---:|---:|---:|---:|---:|---:|
| v1.5 OB-dev18 | 212 | 220 | 310 | 275 | 180 | **155** |
| v1.5 OB-109 | 1,117 | 1,160 | 1,221 | 1,069 | 492 | **360** |
| Historical Q4 OB-109 | 1,110 | — | 1,214 | 1,062 | 489 | **357** |

The lower bound is conservative. For lake \(l\), let \(S_l\) denote the count of strict-only edges and \(TP_l\) denote the total matched edges of all kinds. Then

\[
FP_{\mathrm{strict}}\ge
\sum_l\max(0,S_l-TP_l).
\]

No assumption is made about which individual ambiguous edge is a true positive.

For OB-dev18,

\[
\frac{155}{180}=86.1\%.
\]

Even removing every edge supported by any non-strict origin leaves at least 275 predicted edges.

The dev archive contains 116.75 effective semantic join credits. Even the optimistic bound

\[
\frac{116.75}{275}=42.45\%
\]

falls far below 85%.

Using raw exact-edge matches gives a similarly insufficient bound of \(130/275=47.27\%\).

To exceed 85% micro semantic precision while retaining exactly the existing 116.75 credits, the system would have to publish at most 137 edges, dropping at least 173 of the existing 310.

This result is specific to the archived dev edge universe and the assumed unchanged credits.

### Why the legal lake is especially revealing

`VD/ob_dev18_p012/wg_27b_auto/builds/kramabench-legal/build.json:194–512,2288–2606,4483,5260` contains two composite strict references with:

- 452 matched occurrences each.
- Zero non-null orphans.
- Maximum fanout one.

The corresponding relationships appear in the final `ob/model.semantic_model.yaml:1998–2020,2074–2097`.

Each expands to 52 distinct file-level edges.

The entire legal lake has only three matched edges out of 119 predicted and 2.75 effective semantic credits (`VD/ob_dev18_p012/wg_27b_auto/scores-11metrics/runs.jsonl:14`).

At least 101 of the 104 edges from those two physically valid relationships must therefore be unmatched.

This could reflect semantic overgeneralization, scope mismatch, relationship representation, gold coverage or benchmark-specific file expansion. It is not proof that every unmatched edge is ontologically false.

The problem is not confined to this one lake. Removing it from the calculation still leaves at least 41 strict-only unmatched edges among 64 unmatched edges in the remaining dev lakes.

### Proposed two-layer join semantics

For each reference \(j\), introduce:

- \(A_j\): physically admissible relationship.
- \(M_j\): intended semantic relationship.
- \(R_{jg}\): intended applicability to member group \(g\).
- \(Y_{jt}\): permitted publication or use in target \(t\).

The basic implications are

\[
Y_{jt}\le M_j\le A_j,
\]

\[
R_{jg}\le A_{jg}.
\]

Where multiple member groups are published, the declared scope must also be physically verified.

The physical relationship stays available for audit even when its semantic use is withheld.

Candidate D2 questions should explicitly distinguish:

1. Does this source tuple reference the target’s same entity namespace?
2. Is it an intended lookup, an incidental value match or a descriptive coincidence?
3. Is the scope global, partition-specific, conditional or unknown?
4. Is the association redundant with an independently supported alternative?
5. Does the direction support the intended analytic use?

A strict reference receives a verified physical fact and a separate probabilistic semantic interpretation.

The semantic decision should see the full tuple, all competing targets, denominators, null counts, distinct matches, orphan examples, physical member scope, reverse multiplicity and corroborating payload evidence.

### Honest expected ceiling

On OB-dev18, the 310 predicted join edges comprise:

- 116 exactly matched cardinalities.
- One overly loose matched cardinality, with .75 credit.
- Thirteen overly tight matched cardinalities, with zero semantic credit.
- 180 unmatched edges.

Using the actual per-lake weighting, an oracle that removes every zero-credit edge while retaining all positive-credit edges would improve the overall objective by approximately **+.00386**, with all other metrics fixed.

Even an oracle that also fixes every current matched cardinality and removes every unmatched prediction gives approximately **+.00537**.

These calculations use `VD/ob_dev18_p012/wg_27b_auto/scores-11metrics/runs.jsonl:1–18` and the scoring rules in `H/eob_t1/score/core.py:614–635`.

A pure join-deletion mechanism cannot plausibly account for a large T1 objective improvement on this dev set. It may still matter enormously for downstream semantic harm. That is a separate empirical claim.

---

## 4.6 Lake-wide shared-context batched verification

### The correct batching unit

I recommend one **logical evidence manifest per lake**, with several bounded physical requests if needed.

The manifest should contain:

- Stable source and field IDs.
- Raw names and exact physical bindings.
- Schema-level declarations.
- Verified grains and scope.
- Column and tuple statistics.
- Rival candidates.
- Existing contradictions.
- Relevant document excerpts with immutable reference IDs.
- Explicit missing-context indicators.

A small lake may fit into one request. For a large lake, each request receives a compact global schema summary and a relevant connected subgraph.

The observed 5,441-token maximum does not establish sufficient capacity for a large biomedical or astronomy lake. Blindly truncating one giant lake context is an unacceptable design.

### Batching cost model

For \(K\) questions sharing context of size \(C\), with question-specific costs \(u_i\), independent calls require approximately

\[
T_{\mathrm{separate}}=KC+\sum_{i=1}^{K}u_i.
\]

A shared request requires approximately

\[
T_{\mathrm{shared}}=C+\sum_{i=1}^{K}u_i.
\]

The theoretical input-token reduction is

\[
(K-1)C.
\]

This is an input duplication calculation. The actual latency and provider tokenization must be measured.

### Question families

| Family | Proposed decision space | Program supplies | D2 evaluates | Mandatory verification |
|---|---|---|---|---|
| Join semantics | TARGET\(_1\ldots K\), NO_REFERENCE, INSUFFICIENT | All admissible tuple targets and physical evidence | Reference meaning and namespace compatibility | UCC, IND, fanout, guards, member scope |
| Multiple independent lookups | One binary question per compatible function | Proof of distinct source payloads | Intended simultaneous relationships | Nonredundancy and consistency |
| Association | COLLAPSE, REIFY, unresolved | Endpoint count, payload, key and references | Representation semantics | Mapping integrity and occurrence preservation |
| Identity | Supported physical/logical subjects plus occurrence-only | Full candidate type and scope | Business identity | Separate physical grain and FD checks |
| Entity bundle | SINGLE or named supported decompositions | Projection ownership and support | Distinct business participants | FD, attribute ownership and dependencies |
| Metric eligibility | SUM, AVG, NONE, possibly REQUIRE_FORMULA | Numeric validation and legal operator mask | Whether the calculation is semantically meaningful | SQL execution, grain, numeric exclusions and unit consistency |
| Unit | Grounded unit alternatives plus unknown | Header, sibling and document candidates | Intended measurement unit | Field ownership and scale |
| NA values | Independent candidate-token classifications | Observed markers and explicit definitions | Whether the meaning is missingness | Numeric declaration requirement, conflicting-label veto |
| Codebook | Candidate grounded mappings or no supported mapping | Code domain and exact lookup mapping | Correct interpretation or source | Exact coverage and label checks |
| Enum | CLOSED_DOMAIN, OBSERVED_ONLY, UNKNOWN | Full observed distinct values and declarations | Semantic exhaustiveness | No contradictory observed value |
| Section ownership | TABLE\(_1\ldots K\), MULTI, NONE | Text and candidate relationships | Document subject binding | Source, section and field consistency |
| Clause-field binding | Pairwise or bounded field choices | All plausible typed fields | Intended field semantics | Locality, dtype and executable lineage |
| Guard | ORDINARY, SUBTYPE, CONSTANT_ROLE, insufficient | Branch support and payload | Conditional semantic role | Exact guard and subject eligibility |
| L2 definitions | Supported programs plus unresolved | Lowered executable alternatives and replay differences | Intended interpretation | Replay and hard policy restrictions |
| Schema role | Identifier, measure, dimension, code, descriptor, temporal or unknown where compatible | Profile and surrounding graph | Business role | Do not alter physical types or established key evidence |

Use multi-label questions for nonexclusive properties. A forced categorical winner between unrelated compatible facts would introduce a new structural error.

### Preventing cross-question interference

Native batching gives shared context. It does not establish statistical independence.

The calibration audit must compare:

- Singleton and batched answers.
- Stable semantic options under permuted opaque identifiers.
- Related and unrelated neighboring decisions.
- Complete and deliberately incomplete context.
- Different request sizes and source ordering.

The cache canonicalizer sorts dictionary keys, so an insertion-order-only permutation is insufficient to test ordering sensitivity.

---

## 4.7 Document semantics and the recall bottleneck

The archive reveals a fundamental mismatch between the document proposal subsystem and the OB compiler.

| Stage | v1.5 OB-109 | Qwen4 OB-109 | v1.5 DAB | Qwen4 DAB |
|---|---:|---:|---:|---:|
| Recorded document clauses | 1,053,755 | 1,053,755 | 184 | 184 |
| `DocClauseToAST` model tasks | 26 | 26 | 77 | 77 |
| Accepted document programs | 3 | 13 | 41 | 52 |
| Observed replays | 3 | 13 | 40 | 50 |
| Unobservable replays | 0 | 0 | 1 | 2 |

Almost every OB clause is from astronomy. Its 1,053,754 recorded clauses result in 26 document-model tasks. Environment contributes one recorded clause and no task. The remaining OB lakes contribute no document tasks.

Evidence:

- `VR/ob99/wg_27b_auto/builds/kramabench-astronomy/build.json:556,576,1288`
- `QR/ob99/wg_qwen4/builds/kramabench-astronomy/build.json:642–689,1406`
- `VR/dab_open200/wg_27b_auto/builds/context/build.json:195–215,1477–1499`
- `QR/dab_open200/wg_qwen4/builds/context/build.json:227–250,1517–1552`

The raw clause count is not a denominator of useful document business rules. Many slices can be metadata or irrelevant pieces of large resources.

The more consequential observation is that the archived OB `document_contract` views were unsupported in target projection.

Even a hypothetical perfect D2 reranker over the current 26 AST tasks cannot fix an unsupported target mapping.

### Proposed document path

1. **Deduplicate and classify source material programmatically.** Separate genuine definitions, constraints and formulas from examples and large repeated resources.
2. **Construct multiple typed section and field bindings.** Retain uncertain alternatives instead of silently dropping all ties.
3. **Use D2 for bounded binding and semantic classification.** Permit `NO_BINDING` and `MULTI_SUBJECT`.
4. **Enumerate executable templates.** Simple interval, codebook, enum, comparison, relationship and ratio templates should be program-generated where grounded.
5. **Escalate genuine open composition to a generative model.**
6. **Lower, reconcile and replay all candidate programs.**
7. **Use D2 to compare the remaining admissible interpretations when necessary.**
8. **Compile a supported target representation.** Emit an executable metric, typed constraint, conditional mapping or other supported semantic object.
9. **Record unsupported cases separately.** Do not count native acceptance as published knowledge.

Measure the following funnel:

\[
\text{eligible clauses}
\rightarrow
\text{correct binding present}
\rightarrow
\text{correct blueprint present}
\rightarrow
\text{valid AST}
\rightarrow
\text{successful replay}
\rightarrow
\text{representable publication}
\rightarrow
\text{semantic match}.
\]

Without those denominators, changes to `DocClauseToAST` acceptance are difficult to interpret.

---

## 4.8 Calibrated uncertainty and selective generative escalation

### Can entropy replace M2’s current uncertainty?

**It should improve the model-dependent part of the uncertainty calculation. It should not replace physical ambiguity, candidate coverage or impact.**

For a supported alternative set of size \(K_s\),

\[
H_s=
-\frac{\sum_{v\in\mathcal D_s}
\tilde q_s(v)\log\tilde q_s(v)}
{\log K_s}.
\]

Also retain

\[
m_s=\tilde q_s(v_{(1)})-\tilde q_s(v_{(2)}),
\]

and

\[
a_s=q_s(\mathrm{ABSTAIN}).
\]

A model that gives .99 probability to a wrong hypothesis missing its correct rival has low entropy. Entropy alone cannot detect candidate omission.

The triage state must additionally include:

- Physical backbone status.
- Candidate-set completeness.
- Document coverage.
- Presence of contradictory evidence.
- Alternative-solution impact.
- Number of dependent assertions.
- Target publication scope.
- Whether an escalation can actually create a new candidate or evidence.

### ABSTAIN and UNRESOLVED must remain separate

`ABSTAIN` means the statistical oracle cannot distinguish the alternatives.

`UNRESOLVED` is a possible semantic state of the graph.

`OFF` means a particular optional relationship or program is inactive.

`NONE` may be an affirmative semantic conclusion that a measured quantity has no appropriate automatic aggregation.

Conflating these states caused real historical distortions.

One conservative treatment of model abstention is

\[
q_s^\star(v)
=
(1-a_s)\,
\tilde q_s(v\mid v\ne\mathrm{ABSTAIN})
+
a_s\pi_s(v).
\]

When D2 abstains completely, its incremental potential approaches zero.

The graph then returns to the program baseline. It does not automatically force `OFF`, `UNRESOLVED`, or `TRUE`.

### Escalation should optimize expected risk reduction

Let \(R_s(d)\) denote expected loss for the currently chosen decision \(d\).

A generative escalation is justified when

\[
\operatorname{VOI}_s(G)=
R_s^\star-
\mathbb E\bigl[R_s^\star\mid \text{additional G evidence}\bigr]
-\lambda_t t_G-\lambda_c c_G>0.
\]

This quantity must be estimated from held-in interventions, including cases where G misleads the system.

The practical router becomes:

1. Stop when the decision is physically established and has no semantic ambiguity requiring a separate assertion.
2. Program direct declarations, existing observation values and safe names.
3. Batch D2 scores for the remaining bounded hypotheses.
4. Use calibrated expected regret and candidate completeness to decide whether to escalate.
5. Escalate only when G can propose a meaningful new hypothesis, locate evidence or resolve a material conflict.
6. Re-score the expanded, verified candidate set.
7. Withhold or preserve a safe default when expected improvement is insufficient.

This is a coherent **D2-first selective generation** design.

The historical M2 mixed setting selected the engine before observing D2’s actual uncertainty. The proposed router makes that information available for the escalation decision.

---

## 4.9 Calibrated confidence propagation

### MAP scores are not posterior probabilities

The current lexicographic objective has no normalized probabilistic interpretation.

In particular:

\[
\operatorname{softmax}(\text{six-coordinate solver score})
\]

has no defensible meaning.

The proposed model needs a separate conditional distribution within the physically admissible evidence-optimal class:

\[
P_\theta(x,a\mid W,C)=
\frac{
\mathbf 1[(x,a)\in\mathcal F^\star]
\exp\left(
U_\theta^{\mathrm{phys}}(x,a)
+
\sum_s\phi_s(x_s)
+
\sum_g\psi_g(x_g)
\right)}
{Z_\theta(W,C)}.
\]

Here:

- \(W\) represents frozen physical witnesses.
- \(C\) represents semantic context.
- \(U_\theta^{\mathrm{phys}}\) is a finite, empirically calibrated baseline preference.
- \(\psi_g\) represents compatible dependencies with carefully controlled information reuse.
- \(Z_\theta\) normalizes over the verified feasible class.

The existing integer utilities and MDL values should not simply be exponentiated and treated as correct log-likelihoods.

The posterior for a semantic claim \(h\) is

\[
p_{\mathrm{post}}(h)=
\sum_{(x,a):h(x,a)=1}P_\theta(x,a\mid W,C).
\]

For a join, the event of interest should be the semantic assertion being correct **conditional on physical admissibility**, rather than the probability of passing a test that has already passed.

### Computing confidence honestly

| Component type | Recommended inference |
|---|---|
| Small connected finite component | Enumerate verified assignments and calculate exact conditional marginals. |
| Low-treewidth factor graph | Sum-product or appropriate variable elimination with the same admissibility constraints. |
| Moderate component | Enumerate verified top assignments with a valid remaining-mass bound. |
| Large difficult component | Report calibrated local risk or bounded approximate confidence, with a clear inference-status field. |
| Timeout or incomplete candidate set | Do not claim an exact posterior. Preserve uncertainty and abstention. |

For example, if explored assignments have total unnormalized weight \(Z_E\), the discovered assignments satisfying claim \(h\) have weight \(Z_h\), and unexplored admissible mass is bounded by \(B\), then

\[
\frac{Z_h}{Z_E+B}
\le p(h)\le
\frac{Z_h+B}{Z_E+B}.
\]

These bounds remain useful when a point estimate would be falsely precise.

The existing search engine implements maximization and reverse feasibility. It does not currently implement general posterior inference. That work should be separated from the first soft-factor experiment.

### Confidence through dependent assertions

A measurement may depend on:

- a valid parsing rule,
- a physical grain,
- a semantic unit,
- confirmed exclusions,
- a legal aggregation,
- an applicable join.

These are commonly dependent.

Multiplying their marginal confidence values assumes independence and will often misrepresent the real probability. Prefer joint marginalization over their dependency graph.

A conservative lower bound, when only individual failure bounds are available, is

\[
P\left(\bigcap_i h_i\right)
\ge
\max\left(0,1-\sum_i(1-p_i)\right).
\]

This bound can be loose. It is preferable to an unsupported assumption of independence.

### Proposed metadata

The native verification record should distinguish at least:

```json
{
  "claim_id": "stable-semantic-claim-id",
  "physical_status": "VERIFIED_INSTANCE",
  "physical_scope": "COMPLETE",
  "semantic_status": "HYPOTHESIS",
  "semantic_confidence": 0.86,
  "confidence_interval": [0.74, 0.92],
  "inference_method": "verified_component_marginal",
  "calibration_version": "dev-crossfit-v1",
  "candidate_coverage": "COMPLETE_FOR_REGISTERED_FAMILY",
  "publication_action": "REQUIRE_VERIFICATION",
  "evidence_ids": ["evidence-id-1", "evidence-id-2"]
}
```

This is a proposed internal schema. The numerical example is illustrative.

It can reside in the native graph or compiler ledger. Where the installed Ossie extension validator permits confidence/provenance fields, the private build export can carry compatible EOB metadata. Otherwise, retain the full record in a private sidecar bound to the immutable claim ID.

The current extension insertion points are `compiler/ob.py:25–26,39–51,120–162` and `compiler/semantic.py:474–488,709–792`.

### Publication decision

For a candidate assertion with calibrated semantic correctness probability \(p\), let \(B\) be the expected benefit of true publication and \(C\) the expected harm of false publication.

Publication has positive expected utility when

\[
pB-(1-p)C>0,
\]

equivalently,

\[
p>\frac{C}{B+C}.
\]

This allows harmful claims to require stronger evidence than harmless descriptive labels.

A join that can silently multiply financial amounts should have a higher false-publication cost than a nonessential display label.

| Publication status | Meaning | Consumer treatment |
|---|---|---|
| Authoritative verified fact | Declared or independently proved within its stated scope | May be used directly within that scope |
| Calibrated hypothesis | Physically admissible, semantically plausible, uncertainty retained | Verify before consequential use |
| Withheld inference | Insufficient support, high expected harm or unsupported scope | Omit from automatic semantic guidance |
| Unresolved required parameter | Valid alternatives remain but require external intent | Expose as a required choice |

A probability of .99 never upgrades an inference to a physical proof.

---

## 4.10 OB paper Sections 6 and 8 versus our actual downstream data

The paper reports that on its strong solvers:

- T1 quality below .50 was associated with harmful transfer.
- Semantic join precision below .80 was associated with degradation.
- Grounded physical semantics and mappings were more useful than unsupported conceptual elaboration.
- Future systems should pair declarations with calibrated verification confidence.

Sources: `P:1573–1596,1660–1668,1955–1960`.

The paper’s empirical thresholds are important research motivations. I checked whether they reproduce on the local WitnessGraph archives.

### Local threshold analysis

I joined the archived 311 T2 questions to their corresponding OB-99 lake scores, using the published semantic join precision, with no-prediction lakes kept separate.

The numbers below are sums of question-score differences, not percentages.

| T1 quality bin | Number of questions, V | V predicted − raw | Number of questions, Q4 | Q4 predicted − raw |
|---|---:|---:|---:|---:|
| T1 < .50 | 229 | +9.5133 | 223 | **+8.3710** |
| T1 ≥ .50 | 82 | +10.0000 | 88 | **−5.0000** |

| Semantic join precision bin | Questions | V predicted − raw | Q4 predicted − raw |
|---|---:|---:|---:|
| Precision < .80 | 170 | +9.5425 | **+7.3333** |
| Precision ≥ .80 | 99 | +3.0000 | **−2.0000** |
| No predicted joins | 42 | +6.9708 | −1.9623 |

Sources are the raw `VR` and `QR` OB-99 scoring records and `ob_t2_311/eval.jsonl:1–933`, using the official aggregation formula.

The Q4 direction actually reverses the paper’s reported relationship in this local grouping.

The apparent gain below .80 is concentrated in KramaBench. The result is strongly confounded by source, task difficulty, number of questions per lake and the particular downstream solver.

MovieLens is a direct counterexample to using high intrinsic scores as authorization:

- Historical Q4 T1 approximately .6672.
- Six predicted joins with semantic precision 1.0.
- Raw 13/13, predicted 9/13.

See `E:66–84` and the corresponding `QR/ob99/wg_qwen4/scores-11metrics/runs.jsonl` lake record.

**My position:** use .85 as a prespecified precision aspiration on an independently validated semantic relationship population. Never use the paper’s .50 or .80 evaluation metrics as runtime lookup features. Never assume exceeding them guarantees positive downstream transfer.

### Confidence and official sanitization

`P:913–915` explicitly specifies removal of internal annotation metadata before solver exposure.

`H/eob_t2/agent_view.py:29–43,90–144` implements recursive removal of confidence, provenance, notes and evidence metadata.

`Q/wg_experiments/runners/eval_27b_ob_t2.py:1068–1089` calls the sanitizer before `_ontology_preview`.

Therefore two experiments must remain distinct.

**Official-compatible arm**

- Calibrate offline.
- Withhold or qualify unsafe assertions through legitimate construction and publication decisions.
- Preserve allowed factual descriptions, exact physical scope, grain and multiplicity.
- Run the official sanitizer unchanged.
- Keep private confidence metadata inaccessible to the agent.

**Research confidence arm**

- Explicitly modify the research protocol to present confidence levels or hypotheses.
- Keep the same evidence and budget wherever possible.
- Evaluate separately from the official leaderboard protocol.
- Include a matched-information control that presents the same facts without confidence.

There should be no attempt to evade the sanitizer by renaming hidden fields or embedding private confidence numbers in supposedly ordinary prose.

---

## 4.11 Honest verdict on online D2 during T2 and DABstep

**Scope online per-turn D2 out of the first architecture and main experimental claim.**

### Evidence from the historical full Q4 T2 run

| Dataset | Raw | Predicted | Gold | Predicted change |
|---|---:|---:|---:|---:|
| BI-Bench | 66/94 | 67/94 | 69/94 | +1 |
| FDABench | 78/118 | 74/118 | 87/118 | **−4** |
| KramaBench, continuous | 68.4968 | 74.8678 | 73.2388 | +6.371 |
| Overall | .683269 | .694109 | .737102 | +1.084 pp |

Source: `E:19–64`.

FDABench accounts for 13 of the 13.371 score points separating Q4 gold and predicted.

The exploratory FDABench gold-versus-predicted comparison has question-level \(p=.0182\), but a lake-block sign-flip comparison gives \(p=.1875\).

This is exactly why the scientific unit of independent variation matters.

### Stage A and Stage B2 evidence

The engineering work implemented:

| Fix | Relevant implementation |
|---|---|
| P0.1 Fanout and grain guidance | `Q/.../eval_27b_ob_t2.py:358–431` |
| P0.2 Semantic measure eligibility | `Q/witnessgraph/candidates/measures.py:75–93`, `topology.py:427–473` |
| P0.3 Independent physical grain | `Q/witnessgraph/compiler/semantic.py:99–151,504` |
| P0.4 Grounded numeric sentinels | `Q/witnessgraph/candidates/attributes.py:58–75,280–330` |
| P1.1 Join publication precision | `Q/witnessgraph/candidates/joins.py:494–543,670`, `topology.py:760–779,834` |
| P1.2 Faithful bounded rendering | `Q/.../eval_27b_ob_t2.py:434–700` |
| P1.3 Tool and answer-delivery contract | `Q/.../eval_27b_ob_t2.py:159–231,722–775,925–1016` |
| P1.4 Visible-token accounting | `Q/witnessgraph/induction/qwen4.py:113–170`, `client.py:258–292` |

Design references are `E:1093,1126,1161,1194,1222,1257,1284,1321`.

The earlier engineering verification report records 1,470 passing tests, 7,592,837 checked rows, 29 retained relationships, 22 retained calculations, two recovered physical grains, nine removed statistic-to-ID joins, two redundant path removals and three unsupported averages removed.

Source: `F:1,10–45`. These are archived verification results, not tests rerun during this research turn.

The five-lake Stage B1 result improved the mean of the displayed objectives from .3872 to .4048.

| Lake | T1 old → fixed | Join F1 old → fixed |
|---|---:|---:|
| MovieLens | .667 → .672 | 1.000 → 1.000 |
| WDI | .513 → .546 | .875 → 1.000 |
| Professional Basketball | .403 → .437 | .571 → .842 |
| Superstore | .325 → .341 | 1.000 → 1.000 |
| App Store | .028 → .028 | .000 → .000 |

Source: `QB/stage_b.log:13–20`.

Yet Stage B2 yielded:

| Condition | Correct | Accuracy | Paired comparison to raw |
|---|---:|---:|---:|
| Raw | **69/89** | 77.53% | — |
| Predicted | 65/89 | 73.03% | −4.49 pp, \(p=.4128\) |
| Gold | 67/89 | 75.28% | −2.25 pp, \(p=.8237\) |

Source: `QB/t2_eval/official_stats.txt:3–5` and `QB/t2_eval/eval.jsonl:1–267`.

The same question IDs in the older historical Q4 run yielded 60/89 raw, 53/89 predicted and 67/89 gold.

The newer predicted arm improved by 12 answers, but the raw arm improved by nine. Across aligned UID records, 17 raw outcomes, 20 predicted outcomes and ten gold outcomes flipped between the runs.

This comparison includes substantial sampling, execution and delivery variation.

Within the fixed Stage B2 run there were five predicted wins and nine losses relative to raw. Five of the nine losses were correct under gold. The remaining four were also incorrect under gold.

Two further limitations matter:

- The five-lake Stage B builds do not show the same M2 router configuration as the full historical Q4 arm. See `QB/t1/wg_qwen4/builds/fdabench-movielens/build.json:1023–1076` and `/tmp/run_stage_b_fdabench5.py:19–20,93–120,136–148`.
- The archived Stage B evaluation rows have null `audit_clean` fields. `QB/stage_b.log:41–61` also records one gold tool failure and a reporting-wrapper argument error after evaluation. The paired-summary file exists, but these details constrain claims of equal protocol integrity.

### DABstep evidence

V and Q4 both answered 86/200 correctly. The unchanged aggregate masks 39 wins and 39 losses between the two arms.

| Behavior | V | Q4 |
|---|---:|---:|
| Easy correct | 26/34 | 28/34 |
| Hard correct | 60/166 | 58/166 |
| Logical calls | 1,842 | 1,679 |
| Hit turn limit | 116 | 82 |
| Python errors | 33/658 | **90/575** |
| SQL errors | 50/728 | 30/824 |
| Missing semantic references | 5 | **153** |

Sources: `A:364–426`, `{VR,QR}/dab_open200/summary.json:3–110`.

Among Q4’s 114 incorrect final DAB tasks, I found:

- 63 with forced completion.
- 59 with an intermediate tool error.
- 46 with Python errors.
- 29 with missing semantic references.
- 49 with missing-parameter indicators.
- 92 with replay-needed diagnostics.

These are overlapping diagnostic events. They cannot be added together as mutually exclusive failure causes.

The four major fee-related task families generated 83 of Q4’s 90 Python errors. The archive records no malformed `run_python` JSON argument errors. Improving semantic reference resolution and executable rule contracts has a stronger immediate rationale than introducing another per-turn model.

### Decision

Prioritize:

1. Offline higher-precision semantic publication.
2. Verifiable calculations, rules and dependencies.
3. Deterministic alias and answer delivery fixes.
4. Selective confidence-aware preview evaluation.

Reconsider online D2 only when a future factorial experiment isolates a specific, high-frequency, bounded online decision with a measurable expected value and no equally effective deterministic remedy.

---

## 4.12 Exact role split

Let:

- **P** = deterministic program and WitnessGraph solver.
- **D** = Decision-2.
- **G** = generative 27B or Qwen4.
- **—** = no additional model operation.

| Task | Propose | Score / calibrate | Verify | Fallback in L0+D2 | Escalation in hybrid |
|---|---|---|---|---|---|
| File parsing | P | P | P | Unsupported or safe alternative | P, optionally G interpretation after candidate construction |
| Header and block ambiguity | P | D when tied | P | Retain safe reader | G only for new grounded alternative |
| Partition semantics | P | D | P | Preserve bag, ambiguous scope | G for document clues |
| PERIOD / TRANSPOSE | P | D | P | Preserve physical wide view | G for unusual layout explanation |
| UCC and composite key discovery | P | D optional ordering | P | Continue bounded enumeration | G nominates additional tuples |
| Physical grain | P | P | P | Retain verified grain | P |
| Business identity | P | D | P | Unresolved subject, retain grain | G proposes supported alternative |
| FD and projection | P | D for meaning | P | SINGLE | G for new subject proposal |
| Entity naming | P | — | P | Source-derived name | G only for genuinely needed prose |
| Entity bundle structure | P | D | P | SINGLE or program optimum | G if missing decomposition |
| FK nomination | P, optional retrieval | D on shortlist | P | No unsupported link | G for additional candidate or evidence |
| Semantic FK publication | P | D | P | Withhold risky inference | G investigates conflicting evidence |
| Composite reference semantics | P | D over complete tuples | P | Withhold ambiguous scope | G proposes missing discriminator |
| Association | P | D relative to P | P | Preserve safe target convention | G only for material semantic evidence |
| Cardinality | P | D when genuinely uncertain | P | Conservative supported interpretation | G for documented business limits |
| Entity layout and inheritance | P | D | P | LOCAL | G for external semantic grounding |
| Guard discriminator | P | D | P | Ordinary or existing safe selection | G for missing role interpretation |
| Conditional role | P | D | P | No unsupported subtype | G for new evidence |
| Fixed and variable units | P | D | P | Unknown unit | G proposes document interpretation |
| Numeric NA | P | D only for binding | P | Retain raw value | G locates explicit declaration |
| Text missing marker | P | D | P | Preserve ambiguous raw spelling | G for documented meaning |
| Value-label codebook | P | D | P | Publish exact existing mapping only | G proposes candidate dictionary |
| Enum / comparison | P | D relative to baseline | P | Preserve declarations, label observation scope | G for new normative evidence |
| Metric eligibility | P | D | P | NONE | G for meaningful formula |
| Aggregation operation | P | D | P | Unknown or no default | G for units, weighting or scope |
| Novel metric formula | P templates | D ranks alternatives | P | Supported template or no formula | G synthesizes grounded program |
| Section/table binding | P | D | P | Unbound | G for ambiguous semantics |
| Clause/field binding | P | D | P | Unbound | G for missing references |
| DocClauseToAST | P templates | D on generated candidate set | P | Template-only subset | G synthesizes novel AST |
| L2 conflict arbitration | P | D | P | Explicit unresolved conflict | G offers new distinguishing evidence |
| SchemaRoleReview | P | D | P | Conservative role or unknown | G for new contextual evidence |
| Null and empty rule policies | P | D when grounded | P | Existing policy or required parameter | G interprets explicit rule |
| Boundary and reducer | P | D when grounded | P | Existing compatible policy | G generates alternative executable interpretation |
| CEGIS verification | P | — | P | P | P |
| Counterexamples and cuts | P | — | P | P | P |
| MAP and backbone | P | D supplies soft terms | P | P | P |
| Confidence propagation | P | D + dev calibration | P | Unknown if unreliable | G contributes validated evidence only |
| OB/Burr/DAB compiler | P | D-derived prior publication risk | P | Withhold optional unsupported claim | G never directly edits final formal object |
| T2 section selection | P | Offline D-derived priority where allowed | P | Deterministic preview | Same, no online D2 initially |
| DAB exact reference resolution | P | — | P | Ask for precise ID | Same |
| Arbitrary downstream analysis | External downstream solver | — | P execution and grading | Outside zero-generative build claim | G downstream solver |

### Two supported operating modes

#### Mode A — L0 + D2, zero generative construction

- Programmatic entity naming.
- Deterministic physical recovery.
- Programmatic semantic candidates and calculation templates.
- Native D2 distributions over bounded hypotheses.
- Solver and CEGIS own all verification.
- No generative fallback, repair, hidden endpoint discovery or G-generated ASTs.
- Explicit abstention where the correct hypothesis is unavailable.

This is a credible semantic-layer construction mode. It cannot promise full open-ended document-program coverage.

The term **zero generative** applies to semantic construction. A downstream LLM used to assess its utility remains a separate evaluation component.

#### Mode B — L0 + D2 + selective 27B/Qwen4

The same architecture, with generative synthesis enabled only when a high-impact semantic question lacks suitable candidates or requires substantial interpretation.

My first hybrid implementation would use the dense non-thinking 27B for proposal generation and test Qwen4 separately on the subset of difficult document and program tasks.

The historical Q4 data justify that starting order. They do not demonstrate that Qwen4 is inherently inferior for open program synthesis.

---

# 5. Experimental plan, calibration and kill criteria

## 5.1 Scientific discipline and leakage boundaries

### Development populations

Use only:

- `OB-dev18`
- `Burr-dev20`

for prompt design, coefficient fitting, threshold selection, candidate family selection and architecture decisions involving empirical feedback.

The current P012 dev baselines are:

| Metric | OB-dev18 | Burr-dev20 |
|---|---:|---:|
| Objective / mapping | **.297** | **.735235** |
| Join semantic F1 | .503 | — |
| Attribute semantics | .034 | — |
| Metrics | .063 | — |
| Conditional mapping | .056 | — |
| Hierarchy | .000 | — |
| Constraints | .254 | — |
| Build calls | 383 | 233 |
| Total tokens | 253,126 | 211,102 |
| Build seconds | 1,010.1 | 403.4 |

Source: `VD/ob_dev18_p012/summary.json:3–60` and `VD/burr_dev20_p012/summary.json:3–47`.

The earlier P0/P01/P012 measurements were approximately:

| Revision | OB-dev18 | Burr-dev20 |
|---|---:|---:|
| P0 | .292 | .727880 |
| P0 + P1 | .293 | .734180 |
| P0 + P1 + P2 | .297 | .735235 |

Sources are the corresponding `V/wg_experiments/results/v15_{p0,p01,p012}_dev/.../summary.json` files, lines `3–25,35–60`.

P012’s conditional-mapping improvement from zero to .056 comes from one matching conditional mapping on soccer_2016, as observed in `VD/ob_dev18_p012/wg_27b_auto/scores-11metrics/runs.jsonl:8`.

That concentration makes it especially important to avoid designing the entire conditional architecture around this one lake.

### The overlap problem

The existing full suites are not disjoint from these dev populations.

| Population | Known overlap |
|---|---|
| OB-109 | Contains all 18 dev lakes |
| Burr-58 | Contains all 20 dev units, including the real-four subset |
| OB T2-311 | 17 dev lakes account for **162 of 311 questions** |
| Q4 Stage B five-lake T2 | WDI and Superstore account for **45 of 89 questions** and are dev lakes |

The OB-dev18 composition is eight BI-Bench, four FDABench and all six KramaBench lakes.

The overlap was established by joining the archived dev `records.jsonl` unit IDs with full OB scoring records and the T2 UID records.

Consequences:

- The full OB-109 and Burr-58 reports cannot be described as independent post-calibration test results.
- Report non-dev OB-91 and Burr-38 separately after freezing the design.
- For T2, separately report the 149 questions in 77 non-dev lakes.
- There is no independent remaining KramaBench lake after using the existing OB-dev18 definition. KramaBench generalization therefore requires an additional independent development/evaluation arrangement.
- The historical observations in this report are descriptive diagnostics. They must not be encoded as lake-specific rules.

The Q4 predicted gain in the existing 162 overlapping T2 questions is +7.371 score points. The other 149 questions collectively show −4.0 points. The historical v1.5 equivalents are +8.5133 and +11.0.

That is another reason to make source- and lake-specific reporting mandatory.

### Calibration labels

Use distinct label families:

1. **Physical validity** — exact verifier outcomes.
2. **Semantic correctness** — dev gold alignment or blinded expert adjudication, with explicit allowance for equivalent mappings.
3. **Publication suitability** — whether the exact target representation truthfully conveys the assertion and its scope.
4. **Counterfactual usefulness** — improvement over the program policy under frozen downstream assumptions.

Do not train a semantic join classifier using only IND pass/fail labels. Such a classifier would largely reproduce physical verification and would miss the central source of semantic errors.

Do not use prior generative acceptance as ground truth.

---

## 5.2 Phase 0 — Micro-probe and calibration audit

**Proposed budget:** fewer than $0.10, approximately five minutes of model execution after preparing the offline package.

This phase was not executed in this research turn.

### Preparation before making any future request

Build a frozen, source-grounded probe manifest from held-in dev components. Target approximately 96 distinct questions.

| Family | Proposed unique questions |
|---|---:|
| Semantic join and applicability | 24 |
| Business identity | 16 |
| Entity bundle / association | 12 |
| Conditional roles | 12 |
| Metric eligibility and operation | 12 |
| Enum, unit, NA and codebook | 12 |
| Document or section binding | 8 |
| Total | **96** |

The actual allocation must respect available meaningful examples. Underpopulated families should remain unvalidated instead of being padded with near-duplicate slots.

Include genuine negatives, easy positives, competing alternatives and deliberately insufficient-evidence cases.

Keep correlated variants from the same field, family, candidate component or document together when splitting calibration data.

### Batch experiment

Use a subset containing at least 16 meaningful decisions from one source context where available.

Evaluate:

- Singleton.
- Batch of 4.
- Batch of 8.
- Batch of 16.
- Equivalent option descriptions under remapped identifiers.
- A limited amount of irrelevant neighboring context.
- One deliberately incomplete evidence package.
- Same request under a confirmed cache hit.

Record:

\[
\begin{aligned}
&\text{request count},\
\text{question count},\
\text{input tokens},\
\text{cache status},\\
&\text{cold p50/p95},\
\text{cached p50/p95},\
\text{valid answer coverage},\\
&\text{choice accuracy},\
\text{Brier},\
\text{NLL},\
\text{ECE},\
\text{risk versus coverage}.
\end{aligned}
\]

### Cost protection

The exact precondition for claiming the <$0.10 cap is a verified D2 input tariff.

With a conservative maximum of 40,000 logical input tokens and a worst-case five potentially billable upstream attempts:

\[
C_{\max}
=
5\cdot 40{,}000
\cdot\frac{r_{\rm D2}}{10^6}
=
.2r_{\rm D2}.
\]

To reserve a $0.09 spending ceiling, the above configuration requires

\[
r_{\rm D2}\le \$0.45/\text{million input tokens}.
\]

For any other verified price, reduce the input budget according to

\[
N_{\max}=
\left\lfloor
\frac{.09\cdot10^6}{5r_{\rm D2}}
\right\rfloor.
\]

Budget every attempted request, including those with uncertain upstream acknowledgment. Use a five-minute wall-clock cutoff and stop launching requests early enough for the maximum outstanding work to be resolved.

This is a proposed bounded probe. I cannot certify a dollar cost or runtime for a future call from the present archives.

### Calibration metrics

For one-hot labels,

\[
\operatorname{Brier}
=
\frac1N\sum_{i=1}^N
\sum_{k=1}^{K_i}
(q_{ik}-y_{ik})^2.
\]

For binary tasks, report the conventional positive-class Brier separately.

\[
\operatorname{NLL}=
-\frac1N\sum_i\log q_i(y_i).
\]

For top-choice calibration,

\[
\operatorname{ECE}
=
\sum_b\frac{|B_b|}{N}
\left|
\operatorname{accuracy}(B_b)
-
\operatorname{confidence}(B_b)
\right|.
\]

Use a small equal-frequency reliability diagram with counts and confidence intervals. With approximately 96 labels, even five bins can be noisy. ECE by itself is inadequate as an acceptance test.

Also measure:

\[
\operatorname{BSS}
=
1-
\frac{\operatorname{Brier}_{\mathrm{D2}}}
     {\operatorname{Brier}_{\mathrm{program}}}.
\]

And batching sensitivity:

\[
\operatorname{TV}(q,q')
=
\frac12\sum_v|q(v)-q'(v)|.
\]

### Proposed Phase 0 stop conditions

These are preregistration proposals, not measured D2 capabilities.

| Test | Continue if | Otherwise |
|---|---|---|
| Question cardinality and binding | 100% of accepted responses have the exact requested IDs and options | Fix adapter before any semantic experiment |
| Probability validity | All accepted vectors finite, nonnegative and normalized within \(10^{-5}\) | Reject invalid responses |
| Response reliability | ≥99% transport-complete questions within the probe budget | Pause integration |
| Batch stability | Median TV ≤.03, p95 ≤.10, top-choice disagreement ≤5% after semantic remapping | Reduce batch size or reject shared-context configuration |
| Preliminary calibration | Out-of-fold Brier better than a credible program-only prior and NLL no worse | Do not implement broad soft factors yet |
| Preliminary confidence | Five-bin ECE ≤.15 as a warning-level diagnostic | Require recalibration or narrower coverage |
| Cold latency | Median ≤.8 s and p95 ≤2.0 s for accepted operational batch size | Reassess expected economic value |
| Cost | Verified conservative estimate below $0.09 | Reduce probe size or stop |
| Semantic safety | Zero evidence of a D2 path bypassing a physical contradiction | Reject that integration design |

A successful 96-example experiment authorizes further investigation, not a publication claim of calibration.

---

## 5.3 Phase 1 — Minimal-diff implementation

### Phase 1A. Establish an integrated baseline first

Construct one future development branch combining:

- v1.5 P0 programmatic naming.
- P1 projection and unresolved-role protections.
- P2 conditional semantic separation.
- All eight Qwen4 engineering fixes.

The merged baseline must preserve the modified behavior of both lines.

Particular integration conflicts require explicit tests:

| Integration boundary | Why it matters |
|---|---|
| `candidates/attributes.py` | v1.5 observed facts must agree with Q4’s confirmed numeric sentinel logic. |
| `candidates/joins.py` | P1 refinement and P2 branch evidence must survive dense-statistic filtering and equivalent-path competition. |
| `candidates/topology.py` | Keep Q4 measure eligibility and v1.5 guard and projection candidates together. |
| `compiler/semantic.py` | Independent physical grain, projected identities, conditional mappings, confirmed missing markers and measure publication interact. |
| `induction/client.py` | Preserve dual generative transport and Q4 token accounting alongside explicit D2 actions. |
| T2 runner | Preserve all delivery, sanitization, preview and accounting changes consistently across every arm. |

No D2 quality conclusion should use an unmerged historical baseline as the sole comparator.

### Phase 1B. Introduce a reusable decision representation

I would introduce a small typed representation with fields conceptually equivalent to:

```python
DecisionQuery(
    slot_id,
    family,
    options,
    physical_context_id,
    evidence_ids,
    candidate_scope,
    objective_target,
    completeness,
)

DecisionObservation(
    slot_id,
    raw_probabilities,
    abstain_probability,
    calibrated_probabilities,
    model_id,
    calibration_id,
    request_id,
    cache_status,
    input_tokens,
    latency,
    validation_status,
)
```

The representation is used by both pure and hybrid modes.

A `DecisionObservation` is statistical evidence. It is not inserted into the IR as a physically verified `Evidence` object.

### Phase 1C. Exact implementation sites

| File/function | Proposed minimal change |
|---|---|
| `induction/client.py:_call_decision2:711–726` | Validate complete response structure, preserve distribution, usage, cache flag and precise error category. |
| `induction/client.py:_propose_with_decision2:729–868` | Retain the old implementation as a historical hard-pick comparator. Remove it from the new scoring path. |
| `induction/client.py:verify_neural_joins_decision2:871–919` | Move optional semantic scoring onto the shared protocol, including complete tuple metadata. |
| New `induction/decision.py` | Pure query construction, option masks, stable IDs, batching and response rebinding. |
| New `induction/calibration.py` | Frozen temperature or logistic calibration, residual potentials, entropy, margins and missing-context handling. |
| `induction/tasks.py:_alternative:155–204` | Distinguish physical key, logical subject, occurrence identity, business relationship and representation target. |
| `induction/tasks.py:structural:207–287` | Preserve all eligible scoreable alternatives independently of the existing generated-response option cap. |
| `induction/attributes.py:field_items:43–108` | Separate observed facts from new hypothesis proposals and contradictory alternatives. |
| `induction/sections.py:infer_sections:99–159` | Expose competing eligible subject bindings and reason codes. |
| `induction/documents.py:tasks:374–437` | Preserve candidate coverage and distinguish useful document material before AST escalation. |
| `induction/router.py:_can_d2:198–203`, `plan:216–290` | Replace the two-family mask with explicit family capabilities, staged D2-first scoring and selective G escalation. |
| `induction/engine.py:induce:112–250` | Insert a frozen scoring pass before generative proposal execution. Preserve current verification and rollback boundaries. |
| `induction/enrichment.py:_prefer:141–143`, `propose:148–213` | Replace ordinary model vote bonuses with one calibrated factor per semantic decision. Separate label utility. |
| `solver/factors.py:score:27–28`, `tabulate:31–38` | Add a small helper for bounded rational semantic terms in coordinate five. |
| `solver/search.py:50–77,192–245` | Ideally unchanged. Add tests confirming exact score handling, prefix preservation and zero-weight equivalence. |
| `solver/cegis.py:62–149`, `solver/backbone.py:15–29` | Preserve proof semantics unchanged. |
| `induction/policies.py:147–206` | Keep normative rules and physical vetoes. Avoid automatically pinning a competing assumption over a validated semantic decision. |
| `candidates/topology.py:182–234` | Retain physical join slots. Add independent semantic-use decisions for physically admissible references. |
| `candidates/contracts.py:41–85,201–248` | Materialize selected semantic-use and scope decisions as part of the native plan. |
| `compiler/semantic.py:25–68,451–496,709–792,819–871` | Consume deterministic publication decisions, track provenance and capture withheld assertions. |
| `compiler/ob.py:203–331,412–469` | Enforce a consistent expected-view contract with explicit handling of optional withholding. |
| `compiler/ob_checks.py:103–194,375–469` | Preserve complete execution and count validation. |
| `runtime/catalog.py:253–277,423–446` | Add unique displayed aliases and explicit ambiguity reporting as an independent control. |
| `wg_experiments/runners/eval_27b_ob_t2.py:434–700,1068–1094` | Keep official sanitized mode unchanged. Add a separately identified research confidence evaluation if justified. |

### Important implementation constraint

Do not let the compiler invoke D2 dynamically.

Compilation must remain deterministic for a frozen graph and publication plan. Score the relevant assertions before release, store the decision record and compile from it.

The same principle applies to CEGIS. A solver should not obtain new nondeterministic model preferences while exploring branches.

### Recommended implementation order

1. Strict new adapter, audit telemetry and replayable score records.
2. Program-only cleanup and merged baseline.
3. Identity, guard and bundle soft factors.
4. Association default protection, with the program-only control.
5. Explicit semantic join-use decision.
6. Measure publication and grounded attribute alternatives.
7. Document binding, template enumeration and supported target compilation.
8. Conditional marginal estimation.
9. Optional research confidence rendering.

Do not implement every component before seeing which decision families have measurable incremental predictive information.

---

## 5.4 Phase 2 — Controlled ablation ladder

### Primary architecture matrix

| Arm | Program | D2 | Generative | Purpose |
|---|---|---|---|---|
| A0 | Original physical L0 | Off | Off | Historical program reference |
| A1 | Merged program with naming, deduplication and engineering fixes | Off | Off | Strong deterministic baseline |
| A2 | A1 | Existing-equivalent hard pick over eligible bounded slots | Off | Isolate hard D2 behavior |
| A3 | A1 | Calibrated soft factors | Off | **Primary pure L0+D2 test** |
| B0 | A1 | Off | 27B | Full matched 27B baseline |
| B1 | A1 | Hard pick | 27B | Test old-style intervention on matched coverage |
| B2 | A1 | Soft factors | 27B | Incremental calibrated value |
| B3 | A1 | Soft factors and selective escalation | 27B | Expected quality/cost improvement |
| C0 | A1 | Off | Q4 Thinking | Matched strong-model baseline |
| C1 | A1 | Hard pick | Q4 Thinking | Does choice substitution reduce generation waste? |
| C2 | A1 | Soft factors | Q4 Thinking | Test prevention of harmful utility overrides |
| C3 | A1 | Soft factors and selective escalation | Q4 Thinking | Selective expensive reasoning |
| D0 | Selected frozen construction arm | Offline confidence used in publication | Fixed downstream solver | Official-compatible risk-aware publication |
| D1 | Same selected construction arm | Visible calibrated confidence | Fixed downstream solver | Separate protocol, consumer-confidence experiment |

### Component ablations

Use the selected soft-factor arm to evaluate individual additions.

| Ablation | Scientific question |
|---|---|
| Programmatic naming only | How much does P0 already save? |
| Remove duplicate observed annotations | Is model cost reduced without lost semantic content? |
| Protect eligible bridge default, D2 off | Does deterministic policy explain the apparent potential gain? |
| Identity factor only | Can D2 improve subject selection without harming physical grain? |
| Association factor only | Is any benefit left beyond the program default? |
| Guard factor only | Can D2 distinguish subtype from ordinary and literal-relation semantics? |
| Bundle factor only | Can D2 improve subject decomposition? |
| Active cardinality only | Does calibrated multiplicity guidance improve a genuine unresolved population? |
| Semantic join gate only | Does intended-reference scoring improve precision at sufficient retained coverage? |
| Member-scope gate only | Is fixed scope accounting responsible for the apparent gain? |
| Metric gate only | Can D2 improve aggregation eligibility beyond Q4’s new deterministic filters? |
| Attribute verification only | Does scoring grounded alternatives add semantic facts without losing executable constraints? |
| Section binding only | Does candidate binding recall increase? |
| Template plus G document proposals | Does better coverage survive replay and target projection? |
| Neural retrieval only | Does it add physically and semantically useful candidates? |
| Neural retrieval plus D2 | Does D2 reranking improve the retrieved shortlist? |
| Raw D2 probabilities | Is calibration actually necessary? |
| Calibrated D2 probabilities | Does held-out reliability improve? |
| Prior correction removed | Does D2 double-count structural evidence? |
| Independent singleton requests | What quality or stability cost comes from shared context? |
| Shared-context requests | What cost and latency reduction is achieved? |
| Visible confidence versus equivalent factual content | Does confidence itself improve downstream decisions? |

### Freeze the counterfactual

The most important methodological correction to `m2_mixed` is to prevent unrelated model drift.

For each dev unit:

1. Freeze the input files, recovery and candidate set.
2. Freeze all G proposals that are common to compared arms.
3. Freeze D2 responses for both hard and soft conversion.
4. Recompute the solver and publication outputs under one changed mechanism.
5. Compare per-slot assignments, exported assertions and official scores.
6. Separately run the end-to-end live configuration to measure real latency and reliability.

This distinguishes:

- A change in model prediction.
- A change in probability conversion.
- A change in search policy.
- A change in candidate coverage.
- A change in compiler representation.
- Ordinary generative rerun variation.

The previous paired results do not fully isolate these effects.

---

## 5.5 Calibration protocol

### Cross-fitting

Use grouped development folds.

- OB: leave-one-lake-out or grouped folds preserving source diversity.
- Burr: group related schema/scenario families and variants together.
- Never split a document, field family or near-identical candidate competition across training and validation folds.
- Fit calibration exclusively on the training portion of each fold.
- Compute all model-selection statistics on out-of-fold predictions.
- Freeze the final calibration before non-dev evaluation.

The calibration unit should usually be the semantic decision. The uncertainty interval must acknowledge lake and schema-family clustering.

### Minimum data requirements

The available development populations do not support separate high-parameter calibrators for every family.

A practical hierarchy is:

1. Shared identity calibration.
2. Global temperature scaling.
3. A few family-level deviations with shrinkage.
4. Family-specific calibration only after sufficient independent evidence.

The following are proposed minimums for advancing from exploratory status:

- At least 30 meaningful labeled decisions.
- At least five independent development units where feasible.
- At least ten observations in each major binary outcome class.
- No single lake contributing more than 40% of the effective calibration weight unless separately disclosed and stress-tested.

The current 19 Burr-dev associations across four units fail the independence requirement. They should initially use the program default, shared calibration or shadow evaluation.

The single OB-dev ambiguous association and three underdetermined logical identity candidates cannot support standalone calibrators.

### What to report for every decision family

| Measurement | Reason |
|---|---|
| Candidate recall | Establish whether the correct answer is available |
| Physical feasibility rate | Separate candidate-generation issues from scoring issues |
| Semantic top-1 accuracy | Evaluate discrimination |
| Brier and NLL | Evaluate probability quality |
| ECE and reliability intervals | Evaluate calibration |
| Abstention accuracy and coverage | Evaluate selective prediction |
| Risk-coverage curve | Quantify how much must be withheld |
| Program disagreement rate | Identify actual opportunities for intervention |
| Net correction versus program baseline | Distinguish helpful decisions from unnecessary ones |
| Harmful override rate | Measure regression risk |
| Native assignment change rate | Confirm score influence reaches the graph |
| Published assertion change rate | Confirm graph changes reach the compiler |
| Semantic target change | Establish task value |
| Tokens, calls, wall time, cold cost | Establish operational value |

For uncertainty, use lake- or schema-family-block resampling. A slot-level confidence interval that treats 100 correlated proposals from one lake as independent should be rejected.

### Precision gates require uncertainty estimates

Suppose a publication policy accepts \(n\) independent binary semantic claims and all are correct.

The one-sided exact 95% lower confidence bound for precision is approximately

\[
p_{\mathrm{low}}=.05^{1/n}.
\]

Even 15 perfect independent examples give only approximately .819.

At least 19 perfect independent examples are needed for that bound to exceed .85.

Because the actual observations are clustered and the selected claims are not independent, the evidence requirement is more demanding in practice.

A dev point estimate above .85 is therefore insufficient to claim a reliable .85 precision guarantee.

---

## 5.6 Explicit kill criteria

The following are proposed quantitative decision rules for preregistration before future implementation experiments. They are intentionally separate from historical measurements.

All primary comparisons must use the newly integrated deterministic or generative baseline with the same candidate scope. Existing P012 numbers provide historical references, not immutable expected values after merging the Q4 fixes.

### Family-level decision rules

| Component | Minimum advancement criterion | Kill or disable when |
|---|---|---|
| D2 response adapter | Exact accepted question/option coverage, valid distributions, explicit refusal on malformed input | Any silent incomplete-answer-to-negative conversion survives |
| Calibration | At least 5% relative Brier improvement over credible program prior, NLL no worse, no severe fold-level confidence failure | No incremental discrimination or repeated overconfidence after simple calibration |
| Identity | OB-dev18 mean grain improvement ≥.010 or equivalent gain with ≥30% fewer G identity calls, and zero lost independently verified physical grains | Physical-grain regression or improvements confined to scorer-specific alternative-key artifacts |
| Association | No regression against protected default, improvement on independently justified semantic cases, or demonstrated G-cost savings without quality loss | D2 changes a supported default with negative aggregate benefit, or cannot outperform the no-D2 control |
| Entity bundle | OB-dev18 column binding or concept metric +.010 with no material relationship degradation | More structural decomposition but unchanged or worse published matches |
| Guard/P2 | At least two independently supported new correct conditional bindings across distinct units, combined conditional metric +.010, no negative constraints drift beyond .002 | Gain comes entirely from one variant or ordinary-role suppression loses supported branches |
| Cardinality | At least 10% relative reduction in eligible multiplicity errors with zero newly violated physical evidence | Too few independent errors to demonstrate incremental value or any violation of witnessed multiplicity |
| Semantic join publication | ≥.05 absolute improvement in lake-macro semantic precision, ≤5% loss of existing effective TP credit and no negative mean semantic join F1 | Precision improves only through broad deletion or collapse of coverage |
| Strong join precision claim | Target >.85 on the specifically defined accepted population, report confidence and coverage | Unsupported by independent calibration or dominated by one lake |
| Measure publication | At least .10 absolute improvement in independently adjudicated publication precision, retain ≥95% supported positive candidates, no SQL or unit regressions | The Q4 deterministic filters match or outperform D2 |
| Attribute scoring | OB-dev18 attribute semantics +.005 with constraints no worse than −.002, or equivalent semantic score with ≥30% fewer G attribute calls | Repeats the historical enum-loss pattern or only reaffirms existing observed values |
| Document binding | ≥10 pp improved correct candidate-binding recall on adjudicated dev material, at least two independently verified new published facts | Candidate selection improves but no valid target representation survives |
| L2 arbitration | Demonstrable reduction in conflicting erroneous defaults without weakened replay, on an independently adequate labeled population | Sample too small or G/program default equally effective |
| Optional neural retrieval | ≥.002 OB objective improvement or documented new useful candidate coverage at controlled cost | Added retrieval produces mostly duplicate or invalid candidates |
| Shared batching | ≥30% D2 input-token reduction versus matched singleton decisions, with ≤1 pp quality loss and acceptable distribution stability | Meaningful context interference, duplicated evidence or operational tail latency |

Where a family lacks enough independent examples, disable its influence on released assignments and retain shadow diagnostics. Insufficient evidence should not automatically be interpreted as model failure.

### End-to-end dev criteria

There are two legitimate research claims. They should have separate acceptance criteria.

#### Claim A — Improved construction quality

Compare the main calibrated hybrid to the corresponding matched G baseline.

Require all of:

- OB-dev18 objective **at least +.005**.
- Burr-dev20 mapping macro F1 **at least +.003**.
- No more than .002 regression in OB constraints.
- No more than .005 regression in Burr relationship F1.
- No lost verified physical-grain claims.
- No new invalid or degraded graph releases.
- Gains across several independent units, with positive leave-one-unit-out sensitivity where meaningful.
- Cold D2 cost no more than $0.10 for the full 38-unit dev construction, at the independently verified tariff.

The first two thresholds correspond to historical reference values around .302 OB and .738235 Burr if the integrated baseline remains unchanged.

These thresholds are demanding. The join-deletion oracle shows that a precision-only feature cannot plausibly carry the full required OB improvement.

#### Claim B — Lower construction cost at preserved quality

This is a separate, potentially more attainable contribution.

Require all of:

- OB-dev18 objective no worse than −.001.
- Burr-dev20 mapping macro no worse than −.001.
- Generative construction tokens reduced by **at least 40%**.
- Generative construction calls reduced by **at least 30%**.
- End-to-end construction median time reduced by **at least 20%** under the same service and concurrency conditions.
- No significant increase in tail latency, with proposed p95 tolerance of +10%.
- No material deterioration in constraint, relationship or physical-grain safety.
- No unresolved transport failure silently converted into a semantic decision.

For comparison, the old mixed OB arm saved approximately 6.1% aggregate tokens and 2.25% construction time. It would fail this economic criterion.

#### Pure L0+D2 criteria

Compare against the strong enhanced program-only baseline A1.

Require:

- OB-dev18 improvement of at least +.003.
- Burr-dev20 improvement of at least +.002.
- Zero generative build calls, verified independently of the ordinary `llm_usage` counter.
- No degraded releases.
- No harmful override of verified physical declarations.
- Measurable benefit across multiple units.

If the pure arm misses both the quality and cost-competitiveness objectives against the relevant alternatives, stop presenting it as a production substitute.

### Downstream promotion criteria

After dev selection and complete freezing, conduct a separate fixed evaluation.

The frozen candidate should satisfy:

- No significant new negative transfer relative to an otherwise identical deterministic publication baseline.
- Predicted-versus-raw Qwen4 improvement of at least +2 pp as a proposed minimum effect of practical interest.
- Positive evidence under a lake-block paired analysis and exposure-controlled reruns.
- No material increase in unanswered attempts or execution failures.
- Separate reporting of dev-overlapping and non-dev questions.
- No tuning using official test answer feedback.

A +2 pp observed shift in one 311-question run can easily remain uncertain. Treat it as an effect-size target, not a standalone significance guarantee.

The older v1.5 27B acceptance lines of .615 absolute or +7.5 pp over raw remain useful historical references for its own solver configuration.

Do not transfer those absolute thresholds directly to the much stronger raw Qwen4 solver without accounting for the different baseline.

### Statistical discipline

For the main experiment:

- Preregister one primary quality contrast and one primary cost contrast.
- Use paired differences at the lake or database unit.
- Report effect sizes with grouped uncertainty intervals.
- For multiple secondary component tests, correct for multiplicity or identify them as exploratory.
- For stochastic generative arms, use at least three independent execution seeds once a component passes the frozen-response replay stage.
- Keep stopping rules fixed before examining the evaluation outcomes.

If a newly proposed D2 component fails its criterion, disable it and preserve the simpler control.

---

# 6. Recommended research priorities

The following ranking considers **semantic fit, actual addressable population, evidence of failure and the strength of the deterministic alternative**.

| Priority | Research component | Decision fit | Evidence for opportunity | Recommendation |
|---:|---|---|---|---|
| 1 | Semantic relationship use and member-scope publication | Very high | At least 155/180 dev unmatched joins are strict-only | **Implement after probe** |
| 2 | Business identity with independently preserved physical grain | Very high | 509 OB U identities, 96 Q4 unresolved among matched historical OB-99 requests | **Implement after probe** |
| 3 | Guard and conditional-role scoring | Very high | 121 OB U guards, severe conditional undercoverage, historical adapter distortion | **Implement after probe** |
| 4 | Measure semantic eligibility | Very high | Poor metric coverage and documented invalid averages | **Compare against Q4 program filters** |
| 5 | Document-section and field binding | High | Extreme proposal funnel loss, document target projection gap | **Implement jointly with publication support** |
| 6 | Entity bundle and semantic subject separation | High | 146 OB U bundles and persistent binding deficits | **Implement with complete option visibility** |
| 7 | Association preference | Very high | Large Q4 losses, low independent dev sample | **Protect default first, score in shadow** |
| 8 | Attribute candidate interpretation | High in principle | Historical regression and 652 redundant accepted values | **Narrow to new or conflicting facts** |
| 9 | Neural shortlist reranking | High | Weak prior CAC/retrieval evidence | **Defer until base D2 effect is established** |
| 10 | Layout inference | Moderate | Common parse recovery errors, small current alternate-layout population | **Later phase** |
| 11 | L2 arbitration | High in form | Very few model-routed instances | **Shadow only initially** |
| 12 | Online agent-turn decision control | Low | D1 B2 incremental 3/453, substantial tool and execution confounds | **Scope out** |
| 13 | Physical UCC/IND/FD/CEGIS replacement | None | Symbolic proof is the foundation | **Reject** |

---

# 7. Top five risks and open research questions

## Risk 1 — D2 may add almost no independent information

The physical baseline already has exact key evidence, inclusion, field domains, lexical cues, FD structure and deterministic semantic defaults.

Historical Burr improvement came from reverting harmful G choices to an existing program selection. The v1.5 non-enum attribute audit found complete duplication of accepted values.

**Stress test:** does D2 improve out-of-fold correctness conditional on the program’s existing evidence and preference?

If the answer is no, the scientifically correct outcome is a stronger deterministic program with fewer model calls.

---

## Risk 2 — Calibration may fail under selection, correlated context and lake shift

Native probability normalization is not empirical semantic calibration.

The historical guard requests include normalized entropy approaching one. Dev support is exceptionally concentrated for associations, logical identities and cardinality.

**Stress test:** do conditional probabilities remain reliable when changing lakes, source families, alternatives, batch composition and prompt identifiers?

If calibration fails outside one source family, restrict influence to independently supported populations or remove the score.

---

## Risk 3 — Candidate recall and compiler expressiveness may dominate the achievable gain

The major objective gaps involve hierarchy, executable constraints, semantic relations and conditional mappings.

The current OB document path produced only 26 model tasks, and even its accepted programs lacked appropriate OB projection. The biomedical domain contained zero logical identity alternatives.

**Stress test:** measure an oracle that always selects the correct alternative when available, followed by actual compiler representability.

If the oracle itself cannot materially improve the target metric, investment should move to candidate enumeration and representation.

---

## Risk 4 — The semantics of physical proof may be corrupted

A seemingly attractive shortcut is to inject D2 confidence into the structural supporting-evidence coordinate or generate hard exclusion clauses from negative scores.

That would blur:

- Determined structural truth.
- Statistical preference.
- Semantic assumption.
- Publication policy.

Once blurred, the confidence output becomes difficult to interpret, and CEGIS no longer provides the same guarantees.

**Stress test:** for a fixed candidate graph and physical evidence, arbitrary D2 distributions must leave certified impossibilities, physical witness truth and evidence-prefix optimum invariant.

The zero-weight configuration must reproduce the unmodified baseline exactly.

---

## Risk 5 — T1 gains may fail to improve real downstream decisions

The paper motivates high-precision physical grounding, but the local empirical thresholds do not transfer monotonically.

The Stage B five-lake experiment improved construction scores while raw Qwen4 still outscored predicted. Several historical losses involved incorrect output selection after finding relevant evidence. The DAB archive shows substantial execution and resolver failures.

**Stress test:** under matched evidence, equal budgets, multiple seeds, unchanged official sanitization and independent lake-level evaluation, does the intervention reduce harmful semantic dependence?

If the downstream benefit disappears after controlling for execution and delivery, restrict the claim to construction precision, calibration or cost.

---

# Final recommendation

**I would authorize Phase 0 and the design of a frozen-response replay experiment. I would not authorize a broad solver rewrite or a full D2-enabled benchmark yet.**

The strongest proposed paper contribution is:

> **WitnessGraph learns calibrated semantic preferences over physically admissible interpretations, jointly resolves them with certified counterexample constraints, and exposes semantic assertions according to independently estimated publication risk.**

The architecture should preserve four invariants:

1. **Physical proof remains programmatic.**
2. **Decision-2 scores explicit alternatives and retains its complete distribution.**
3. **Generative models create missing hypotheses selectively.**
4. **Publication distinguishes structural validity from semantic reliability.**

The first experiment should attempt to disprove the need for D2 against strong deterministic controls. In particular, protect bridge defaults, preserve physical grain, eliminate redundant field confirmation and fix deterministic catalog aliases.

Only then can a measured D2 gain be attributed to calibrated semantic discrimination.

The existing evidence establishes a compelling reason to investigate that architecture. **It does not yet establish that Decision-2 improves WitnessGraph.**