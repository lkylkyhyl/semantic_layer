# Deep Synthesis & Top-Venue Proposal Design Request (`gpt-6.2-astra`, `max` reasoning)

**Role**: Act as a ruthless, world-class **VLDB / SIGMOD / ICML Area Chair & Principal Systems/AI Scientist**.
**Goal**: Synthesize **ALL empirical evidence we have collected from 2026-12-01 to 2026-12-11** (>5,000 experimental runs across 6 benchmarks) — including our **painful falsifications** — and converge on **ONE concrete, bulletproof, top-venue-ready research proposal** with:
1. **Formal Problem Definition** (precise mathematical objects, objective, constraints, non-goals)
2. **Explicit Input / Output Specification** (exact schemas/types at offline & online stages + 1 concrete worked end-to-end example)
3. **Core Method & Unified First Principle** (explicitly resolving the failure modes our experiments exposed — ZERO "Frankenstein stitching")
4. **Concrete Data / Benchmark / Baseline / Ablation / Metric Matrix** (grounded ONLY in real datasets & compute we already possess)
5. **Brutal Competitive Positioning** (against 2025–2026 papers including `OntologyBench 2612.10226`, `OGDA`, `EvoOntology v2`, `Agentic Data Contracts`, `DataCross`, `DoubleTake`, `BABR`, `LOTUS/DocETL/Abacus/Nirvana`)
6. **7-Day Fast Falsification & Kill-Switch Roadmap** + immediate verdict on whether to halt our currently queued OntologyBench S7/S8 runs.

---

## Complete Empirical Dossier (100% Real Measurements, Zero Hand-Waving)

### Evidence Block A — DABstep 200q + KramaBench 104q Diagnostic (2026-12-04 PPT & `semantic_layer_4stage_gap_and_builder_plan_20261204.md`)
- **Unified solver**: `qwen3.8-27b-fp8` (`enable_thinking=False`, local `max_turns=10`), strict split: 200 dev tasks (34 Easy / 166 Hard; 188 non-CF) + **`heldout_195_frozen.jsonl` (195 tasks permanently frozen, NEVER touched)**.
- **Full DABstep 200q ladder (same 27B model)**:
  - `adc::schema_only` (13.1 turns): `21.0% (42/200)` (`≤10t: 40`)
  - `direct_py` (10 turns): `24.0% (48/200)`
  - Auto semantic layers (10 turns): `rigor_py 25.5% (51)`, `autoschemakg_py 28.5% (57)`, `evo_sql 28.5% (57)`, `evo_py 33.0% (66)`
  - `adc::manual_prompt` (raw manual stuffed, 13.0 turns): `31.0% (62)` (`≤10t: 50`)
  - `adc::manual_resolved` (disambiguated manual, 13.0 turns): `39.0% (78)` (`≤10t: 63`)
  - Expert text `adc::manual_summed` (10.3 turns): **`54.0% (108)`** (`≤10t: 73`, `>10t: +35`)
  - Expert YAML contract `adc::contract` (8.2 turns): **`51.0% (102)`** (`≤10t: 83`, `>10t: +19`)
  - Union `manual_summed ∪ contract`: **`69.5% (139/200)`** (complementarity = 68 tasks: `+37` text-only vs `+31` contract-only!)
- **Crucial failure breakdown on DABstep**:
  - **Multi-table + Time-grain + 1:N Rule Composition (79 tasks = 40% of benchmark)**: `evo_py 16.5% (13/79)` vs `manual_summed 40.5% (32/79)` vs `contract 51.9% (41/79)` (contract beats text by **+9 tasks / +11.4 pp** and saves turns: `83` vs `73` within ≤10 turns!).
  - **Static & What-If Hypothetical Queries (`average_fee`, 30 tasks)**: `manual_summed 53.3% (16/30)` vs `contract 20.0% (6/30)` — **hardcoded contract COLLAPSES by `-10` tasks** (`-13` text-only wins) because it baked default parameters into rigid multi-table views!
  - **Root causes in raw data**: `23.8%` of transactions match 2–6 rules simultaneously (1:N); `10%` have `is_credit=NULL` wildcard (`10/10` average_fee errors matched to 6 decimal places); delay-day ranges have `0%` literal match; `18/23` `total_fees` tasks share ONE underspecified 1:N merge rule (`pending_competing` — cannot be proven from raw data without 1 source-level business confirmation).
  - **0-hop retrieval failure**: `evo_py` called MCP tools on `91%` of tasks, yet hit `monthly_grain` on only `3.6%` and `null_wildcard` on only `1.2%`!
  - **4-Stage Bottleneck Priority**: Stage 2 (physical grounding, falsification, & certainty×modality dual-axis) > Stage 1 (cross-source operational semantics discovery) > Stage 3 (transitive dependency closure & dual-view delivery) > Stage 4 (turn budget & model execution).
- **KramaBench 104q blind audit (same 27B)**: `T1 gold-clean 10q: 60% -> 80% (+2/-0, p=0.50)`; `clean 23q: 56.5% -> 73.9%`; `93 objective q: 40.8% -> 47.0% (+11/-4)`, where `76/104` questions were underspecified and hardcoded assumptions broke `4` previously correct questions.

### Evidence Block B — Dual Independent Literature Survey & Topic Synthesis (2026-12-06)
- **Unified first principle identified**: *"Provenance-Aware Operational Semantics Drives Execution & Evidence Acquisition"* (same typed rule/operator IR answers: how to compute, what dependencies remain unsatisfied, and what missing evidence can actually change the answer).
- **Competitive Radar (up to Dec 2026)**:
  - Semantic layers/ontologies: `EvoOntology v2` (`2609.15779`), `OGDA` (`2611.12114`), `Agentic Data Contracts` (`2609.22259`), `Ontology-to-Tools` (`2602.03439`), `TGEO` (`2606.16010`), `NVIDIA Auto-Ontology`, `RefSel`, **`OntologyBench` (`2612.10226`)**.
  - Multimodal doc agents: `DataCross` (EMNLP 2026F), `DoubleTake` (`2611.17853`), `PILAR` (EMNLP 2026F), `VisDoMRAG`, `MegaRAG`, `MMGraph-Agent`.
  - Routing / Stopping / Context: `BABR` (`2612.02027`), `RACER` (ICML 2026), `ARM/ARM2`, `RACE`, `RouteDRAG`, `AdaCoM`, `SpecCompact`.
  - DB Semantic Optimizers: `LOTUS` (PVLDB 18), `DocETL` (PVLDB 18), `Abacus` (PVLDB 19), `Nirvana` (`2511.19830`).

### Evidence Block C — Tier 2 Decision Model 3-Process Large-Scale Eval & 410 Class-C Attribution (2026-12-08 to 2026-12-10)
- **Scale**: 4 benchmarks (`DABstep B2 100q`, `DocFinQA 350q`, `FinanceBench 150q / 84 PDF`, `FinMMDocR 600q / 440 docs / 400 constructed graphs`, **25,530 free VLM page reads cached on `aizoo`**) × 3 processes (`Search R0–R4`, `Prune C0–C5`, `Construct G0–G4`), using `Qwen3.8-27B` + native `gemini-decision-1` (`7,293` calls, `$0.56` total).
- **Hard Empirical Results**:
  1. **Zero-shot external DM on shallow 4–6 action menus FAILS to move the needle**: end-to-end delta only `+1% ~ +4%` (`FinanceBench 0%`); 70–90% came from **structured state + deterministic rules (`R2/C3/G2`)**. Across 453 common baseline failures, pure `gemini-decision-1` (`B2`) rescued only **3/453 (0.7%)** beyond structured rules; **410/453 (90.5%) stayed Class-C!**
  2. **Async vs Sync splits sharply by state coupling**: On state-coupled Search/Construct, async (`R4/G4`) lost to sync (`R3/G3`) due to stale speculation (`G4` discarded `1.33M` tokens). On latency-tolerant Context Pruning (`DocFinQA 350q`), async `C5` scored highest (`38.9%`, `+11/-6`, `-13.8%` tokens, slightly faster).
  3. **Offline semantic rule-card construction (`G2` on `FinMMDocR` 400 docs / 474 paired QA)** gave the **ONLY statistically significant accuracy + latency win in Tier 2**:
     - `G2` vs `R0` (cross-stage paired, fixed denom): **`41.4% (196/474)` vs `36.1% (171/474)` = `+5.27 pp` (`+45/-20`, McNemar `p = 0.0026`)**; on valid graphs: **`+6.72 pp` (`p = 6.5e-5`)**, AND online QA latency dropped by **3.1–4.9s**!
     - Caveat (honest): same-stage `G2 vs G0` was `+1.47 pp` (`p = 0.349`), and `G2 vs R0` needs an empty/shuffled-card ablation to isolate pure rule-card value from prompt/sampling variance.
  4. **410 Class-C Offline Attribution (v4, audited across 4 rounds)**:
     - **68.3% (280/410)** hit `max_turns=10` (`271` leaked `</tool_call>`!).
     - **Stratum I (`FinMMDocR` + `FinanceBench`, exact `evidence_pages`, `n=138`)**: **`87.0% (120/138)`** ALREADY opened ≥1 gold page (**`51.4% = 71/138` opened ALL gold pages!**) and STILL answered wrong! Among the 25 non-timeout `FinMMDocR` all-gold-page failures: 12 had >25% error, 7 had 5–25% error, 5 had ≤5% error, 1 false refusal. (Also found upstream VLM chart read omission on `test-12`.)
     - **Stratum II (`DocFinQA`, 162-page reports, strict locatable `n=39`)**: `66.7% (26/39)` failed to reach all operand pages (`61.5%` zero hit), even though `60–70%` of zero-hit queries WERE already in the TF-IDF retrieval window!
     - **Stratum III (`DABstep B2`, `n=164`)**: **`99.4% (163/164)`** ALREADY read `manual.md` L72–98 AND ran SQL/Python! Among the 40 non-timeout failures: `13` partial `fee_ids`, `13` ≤5% boundary/precision errors, `6` 5–25% calculation/rule errors.

### Evidence Block D — OntologyBench (`arXiv:2612.10226`) Full-Scale Overnight Falsification (2026-12-10 to 2026-12-11)
- **What we tested ("Form I: Freeze upstream T1 ontology → DuckDB physical verification → Compact 3.5× Ossie YAML contract vs byte-matched `compact_rand` vs `orig` vs `none`")**:
  - **99-unit × 12-builder static/physical audit** completed (`codex-gpt` has 188 verified metrics, 933 SQL cleanups, 642 NT-joins, 194 fake grains, 0 fanout joins; `codex-deepseek` has 265 verified metrics, 110 fake grains, 13 refuted joins; `ogda-deepseek` has 0 metrics, 0 SQL cleanups).
  - **Batch 1 — OGDA 48q (uncompressed 3-file Ossie YAML)**: Severe **Context Bloat Tax** (`none 52.1% (13.0M tok)` > `hard 43.8%` > `rand 39.6%` > `orig 37.5%` > `dual 35.4% (24.2M tok)`).
  - **Batch 2 — Compact Distillation Pilot 32q (`codex-gpt`, 3.5× smaller)**: Looked promising (`none 53.1%`, `compact_rand 56.2% U / 37.5% A`, `orig 68.8% U / 56.2% A`, `compact 65.6% U / 65.6% A`).
  - **FULL-SCALE OVERNIGHT REPLICATION (1,568 sealed question-arm assignments, 802 independently audited discordant trajectories, 0 fallbacks, `$0.00` cash, 4-port `Qwen3.8-27B`) — FALSIFIED THE ACCURACY CLAIM**:
    - **`codex-gpt` full BI+FDA (212/212 = 94 BI + 118 FDA)**:
      - **Unpenalized**: `none 133 (62.7%)`, `orig 139 (65.6%)`, **`compact 137 (64.6%)`**, **`compact_rand 137 (64.6%)`** → **`compact vs compact_rand = +0.00 pp (p = 1.0)`**!
      - **Adjudicated**: `none 130 (61.3%)`, `compact 124 (58.5%)`, `orig 109 (51.4%)`, `compact_rand 104 (49.1%)` (`compact vs rand = +9.43 pp, p = 0.1381`, driven almost entirely by `/tmp` audit flags!).
    - **`codex-deepseek` BI+FDA (176/212 = 74 BI + 102 FDA)**:
      - **Unpenalized**: `none 104 (59.1%)`, **`orig 120 (68.2%)`**, **`compact_rand 119 (67.6%)`**, **`compact 108 (61.4%)`** → **`compact` LOST `-6.25 pp` (`p=0.206`) to `compact_rand` and `-6.82 pp` to `orig`!**
      - **Adjudicated**: `orig 109`, `compact 99`, `none 95`, `compact_rand 87` (`compact vs rand = +6.82 pp, p = 0.2409`).
    - **KramaBench 99q (`codex-gpt`, running 171/208)**: All 4 arms tripped `>10%` delivery gate (Astronomy accounts for 30/34 early misses due to heavy parsing/compute timeouts on 27B).
    - **What DID hold up robustly**: `compact` cut input tokens **`-18.8% to -28.7%`** vs `orig` across all 4 prospective stages and lowered median latency (`221.7s -> 171.5s` on S1, `190.3s -> 141.3s` on S4).
    - **802-Trajectory Root-Cause Attribution (WHY Form I static YAML pruning failed!)**:
      1. **Too few truly toxic declarations in `codex-gpt` / `codex-deepseek`**, while conservative DuckDB CSV replay errors **falsely withheld valid views** (`120119190-2` inventory `Units Movement`, `254342705` revenue view), causing `compact` to lose to `compact_rand`!
      2. **Passive YAML is an unenforced suggestion**: even when `compact` retained the exact verified grain/metric, 27B ignored it (e.g., `bird210` computed `184` distinct genes then submitted `954` rows; `bird188` computed order ratio then submitted line ratio; `bird198` saw `6/32` then hardcoded `2/7`; `bird219` inverted `Non-Essential` to `Essential`; `bird296` broke CSV quoting).
      3. **Audit-Only Flips (295/802 pairs)** and **Format/Naming/Execution Noise (148/802)** swamped the tiny number of verified join/formula unlocks (`~1–2` net wins per 74–102q stage).
- **DABstep dev-24 5-arm rough pilot (10 turns)**: `direct_py 2/24`, `orig_evo 3/24`, `hard_evo 3/24`, `rand_evo 5/24`, `dual_evo 6/24` (`fee_ids 0/4 -> 4/4`, `p=1.0` vs `rand`, 13–16 tasks/arm hit `max_turns=10`).

### Available Assets & Constraints (Ground Truth)
- **Compute**: Free 4-port `Qwen3.8-27B` VLM/LLM cluster (`$0.00`, ~300 req/min); Codex `gpt-6.2-sol`/`gpt-6.2-astra` (`88%` weekly quota left, reserve wisely); `gemini-decision-1` (`$0.10/1M` input).
- **Pre-staged Data on `aizoo`**:
  - `OntologyBench` (109 T1 units, 99 T2 lakes, 311 T2 questions, 12 predicted T1 ontologies, 1,568 audited runs)
  - `DABstep` (200 dev tasks + `heldout_195_frozen.jsonl` strictly untouched!)
  - `FinMMDocR` (600 tasks, 440 docs, **20,123 free VLM page reads cached**, 400 `G0–G4` graphs)
  - `DocFinQA` (350 tasks) & `FinanceBench` (150 tasks, **5,407 free VLM page reads cached**)
  - `DataSpace` (60 public tasks) & `MMLongBench-Doc` (adapter ready)
- **Redlines**: NEVER touch `heldout_195_frozen.jsonl`, NEVER touch `aizoo:18045`, keep extra cash near `$0`.

---

## What We Need From You (Be Ruthlessly Concrete!)

We now have **definitive proof of what DOES NOT work**:
- ❌ Pure zero-shot external DM on shallow 4–6 action menus (`+0.7%` extra rescue, 90.5% Class-C).
- ❌ Passive static YAML pruning of frozen upstream ontologies (`+0.00 pp` on GPT-212, `-6.25 pp` on DeepSeek-176).

And **clear empirical clues of what ACTUALLY matters**:
- Evidence is ALREADY reached on `87%` of `FinMMDocR` errors and `99.4%` of `DABstep` errors, yet **execution / rule composition / grain-scope enforcement / answer verification** collapses.
- Hardcoded contract views give huge gains on composition (`+35 pp` vs `evo_py`, `+11.4 pp` vs text, faster in ≤10 turns) but **collapse `-10` tasks on hypothetical/overridable queries**; while **OntologyBench Gold** gives `+8.2 ~ +13.2 pp` even for frontier models via missing **operational semantics (parse/grain/conditional mapping/derived metrics)**.
- Offline rule-card construction on heterogeneous multimodal docs (`FinMMDocR G2`) already gave `+5.27 pp (p=0.0026)` AND faster QA, before even adding executable verification!

Please give us your **deepest, most decisive synthesis**:

1. **Verdict on the Failed Lines & Core Diagnosis (1 concise table)**: What exactly did our 5,000+ runs permanently rule out, and what single structural root cause explains BOTH the DABstep gap, the FinMMDocR 87% "gold-opened-yet-wrong" gap, AND the OntologyBench static-YAML failure?
2. **Candidate Selection (Compare 2–3 serious top-venue directions, then COMMIT to ONE #1 Flagship Blueprint)**:
   - Think broadly across ALL viable angles grounded in our exact assets — e.g.:
     * **Option 1 (Active / Runtime Executable Semantic Contracts & Guarded Execution — turning passive semantic layers into executable, query-time-enforced, parameterizable operators + execution-time verification/self-repair)**;
     * **Option 2 (Counterexample-Driven Active Semantic Discovery & Executable Compilation $\mathcal{S}=\mathcal{A}(D,E)$ — solving Stage 1+2 discovery + dual-axis executable operator synthesis across DABstep + OntologyBench T1/T2 + FinMMDocR)**;
     * **Option 3 (Heterogeneous Multimodal Executable Rule Compilation + Provenance-Driven Execution Verification on FinMMDocR + DABstep + DataSpace / OfficeQA)**;
     * Or **an even sharper synthesis** you identify that dominates all three!
   - Pick **ONE #1 winner** (target venue: VLDB / SIGMOD / NeurIPS / ICML / ACL), explain why it beats the runner-up on novelty, empirical leverage, anti-scooping moat, and falsifiability.
3. **Complete Formal Blueprint for the #1 Winner**:
   - **Title & One-Sentence Thesis**
   - **Formal Problem Definition** (precise mathematical objects, inputs, outputs, objective, validity/soundness properties, explicit non-goals)
   - **Explicit Input / Output Contract** (exact JSON/typed schemas for BOTH offline & online stages, PLUS **one concrete end-to-end worked example** tracing exact Input → IR → Output!)
   - **Core Technical Architecture** (3 tightly welded components under ONE first principle; explicitly show WHY it escapes passive-YAML irrelevance, static over-pruning, and hardcoded-view rigidity!)
   - **Benchmark, Baseline, Ablation & Metric Matrix** (ONLY real datasets/compute we have; explicit statistical power & honest upper-bound check; strict `heldout_195_frozen` hygiene)
   - **7-Day Fast Falsification Protocol with Exact Kill-Switches** (Day-by-day plan with exact Go / Pivot / Stop thresholds)
4. **Immediate Operational Decision**: Should we STOP the queued OntologyBench `S7/S8` runs right now (after letting S5 finish or killing immediately) so we reallocate our free 4-port 27B cluster to the new #1 blueprint immediately?

Be brutally honest, mathematically precise, and zero fluff.
