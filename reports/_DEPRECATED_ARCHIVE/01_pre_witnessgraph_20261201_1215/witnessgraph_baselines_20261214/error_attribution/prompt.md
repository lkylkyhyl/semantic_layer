You are a VLDB/SIGMOD Principal Research Scientist (`gpt-6.3-astra`, `max` reasoning, web search enabled).
Your mission is to perform a **brutally honest, quantitative, evidence-backed Error Attribution & Failure Taxonomy** of existing automated ontology / semantic-graph construction methods, directly from our completed **1,271 full-scale runs** on `Qwen3.8-27B` across **three orthogonal benchmarks**, plus cross-referencing the original papers (`OntologyBench`, `Burr`, `OGDA`, `EvoOntology`, `Hamilton`, `RIGOR`).

## Available Raw Data on Disk (READ-ONLY ANALYSIS ONLY — DO NOT MODIFY ANY CODE OR RUN FILES!)
All completed artifacts live under `/data/workspace/yanmy/witnessgraph_baselines_20261213/full_runs/`:
1. **OntologyBench T1 (99 materialized lakes × 3 baselines = 297 runs)**:
   - `full_runs/ob_t1_full/{coding_agent_27b,ogda_27b,evo_coldstart_27b}/`:
     * `records.jsonl`, `summary.csv`, `score_report.txt`
     * `scores-11metrics/runs.jsonl` (contains per-unit `errors` `E01..E10`, `joins.missed_examples`, `joins.spurious_examples`, `concepts.unmatched_gold`, `layers.*`, `coverage`, `grain`, `attributes`, `parse`!)
     * Raw predictions & logs in `runs/<cfg>/<ds>-<u>/` (`run.json`, `audit.json`, `eob/*.yaml`, `raw/logs/construction.jsonl`, `evo_store/build_meta.json`, `evo_store/versions/ontology_v0/*.json`)
2. **Burr (SIGMOD 2026) Full 58 Scenarios (4 real-world + 54 micro × 3 baselines = 174 runs)**:
   - `full_runs/burr_full58/{coding_agent_27b,ogda_27b,evo_coldstart_27b}/`:
     * `records.jsonl`, `burr_summary.json`, `runs/<scenario_id>/` (`mapping.json`, `transcript.jsonl`, `ogda_raw/`, `evo_store/`)
   - Burr GT reference repo (for understanding what modeling patterns failed, strictly for post-hoc error attribution): `/data/workspace/yanmy/ontologybench_followup/benchmarks_inspect/Burr/`
3. **DABstep Open-200 (200 open dev tasks × 4 arms = 800 runs + 3 offline built semantic layers)**:
   - `full_runs/dabstep_open200/builds/{coding_agent_27b,ogda_27b,evo_coldstart_27b}/` (actual built semantic layers!)
   - `full_runs/dabstep_open200/eval_open200/dabstep_{coding_agent_27b,ogda_27b,evo_coldstart_27b,direct_py}.jsonl` (all 800 task traces/predictions/grades!)
   - Public context docs (`manual.md`, `payments-readme.md`, `fees.json`, etc.) under `/data/workspace/yanmy/decision_eval_20261208/data/dabstep/context/`.

## STRICT RULES
- **DO NOT** modify any files in `baselines_eval/`, `full_runs/`, `OntologyBench/`, `Burr/`, `dabstep_eval/`, or `external/`.
- **DO NOT** touch `heldout_195_frozen.jsonl` or port `18045` or write outside `/data/workspace/yanmy/witnessgraph_baselines_20261213/reports/error_attribution_20261214/`.
- **MUST write and execute Python analysis scripts** (in `/data/workspace/yanmy/witnessgraph_baselines_20261213/reports/error_attribution_20261214/`) to compute EXACT error counts, distributions, correlations, and concrete case studies from the raw JSONL/YAML files — ZERO hand-waving or guessing!

## REQUIRED RESEARCH DELIVERABLE (Write in Clear Chinese + English Technical Terms)
Produce a publication-grade **Error Attribution Report** structured into 6 crystal-clear sections:

### 1. Executive Taxonomy: Separating "Engineering/Format Failure" vs "Fundamental Algorithmic Failure"
- **Crucial VLDB/SIGMOD rigor**: Explicitly separate:
  - **Layer A — Execution / Format / Harness Attrition** (e.g., YAML escaping errors, Claude `/tmp` audit flags, 1M-token budget cutoff mid-write, JSON syntax errors, converter/schema impedance mismatch such as OGDA's 5 unsupported OB fields). Quantify EXACTLY how many points are lost to Layer A vs Layer B!
  - **Layer B — Core Algorithmic Graph-Construction Failures** (even on **100% valid, `ok` outputs**, WHY do `coding_agent_27b` Ok-Only = `0.377`, `ogda_27b` Ok-Only = `0.242`, `evo_coldstart_27b` Ok-Only = `0.230`, Burr Real-World = `0.10–0.17`, and DABstep = `27.5–41.5%`?!).
- Present a clean unified **6–8 Root-Cause Failure Taxonomy** spanning all 3 paradigms (`Coding Agent`, `OGDA`, `EvoOntology`) and all 3 benchmarks!

### 2. Deep Error Attribution on OntologyBench T1 (99 Lakes × 3 Baselines)
- Run Python aggregation over `scores-11metrics/runs.jsonl` for ALL 3 baselines:
  1. Exact failure-status waterfall (`ok` vs `audit_failed` vs `timeout` vs `no_output` vs `format_error` vs `invalid`) + exact breakdown by dataset (`bi-bench`, `fdabench`, `kramabench`) and by lake size (#files / #tables / #columns / total bytes)!
  2. **On `ok`-only units**: Aggregate the official OB error taxonomy **`E01_missing_concept` .. `E10_values`** and exact 11-metric failure modes (`parse`, `grain_lenient`, `join_semantic_f1` including missed vs spurious join rate & cardinality errors, `attr_semantics`, `metrics`, `column_binding`, `concept_match`, `conditional_mapping`, `relations`, `hierarchy`, `constraints`)!
  3. **Concrete Real Cases** (at least 4–6 specific units from `bi-bench`, `fdabench`, `kramabench` with exact unit IDs, missed/spurious joins, unmatched concepts, failed parses, or constraint failures).

### 3. Deep Error Attribution on Burr (SIGMOD 2026, 58 Scenarios × 3 Baselines)
- Run Python aggregation over `burr_full58/*/records.jsonl` and inspect actual predicted vs GT mappings:
  1. Exact **8-category micro-benchmark heatmap** (`basic`, `attributes`, `complex`, `hierarchy`, `nm_tables`, `normalized`, `one_to_n`, `one_to_one`) showing **C / R / A Precision & Recall** separately (not just Macro F1!) — pinpoint WHICH exact relational-to-ontology patterns break each method (e.g., missing PK/FK, N:M bridge tables vs reified bridge classes, single-table class splitting, horizontal/vertical partitioning, boolean-as-class/relation, self-joins, composite keys, SQL `WHERE` conditions)!
  2. **Why ALL 3 methods collapse on Real-World large DBs (`iswc` 9t → `rba` 7t → `mondial` 46t → `npd` 70t)**: inspect exact failure mechanisms on `rba`, `mondial`, and `npd` (schema scale, cryptic SAP names in `rba`, context overflow, missing recall vs precision collapse, `invalid_prediction` root causes).
  3. Concrete real case examples from Burr micro & real-world!

### 4. Deep Error Attribution on DABstep Open-200 (Why Does Graph Quality Fail to Transfer — or Succeed?)
- Inspect the **3 actual offline-built DABstep artifacts** (`coding_agent_27b`, `ogda_27b`, `evo_coldstart_27b`) side-by-side AND run Python analysis over all **800 task traces**:
  1. **Artifact Content Audit**: Exactly what did each of the 3 baselines capture vs miss from DABstep's 7 files (`payments.csv`, `fees.json`, `merchant_data.json`, `manual.md`, `payments-readme.md`, `acquirer_countries.csv`, `merchant_category_codes.csv`)? Specifically check fee-matching rules, wildcard/null semantics (`null` = wildcard, `[]` = wildcard!), tier volume/fraud ranges, intra-geo / `is_credit` / `aci` / `capture_delay` rules, and join keys!
  2. **Discordant Task-Flip Analysis** across `easy` vs `hard` tasks and task families (`fraud`, `fees`, `merchant`, etc.):
     - Where `evo_coldstart_27b` WON and `ogda_27b`/`direct_py` LOST (exact counts + 3–4 concrete task IDs with causal evidence from tool calls/predictions!).
     - Where `coding_agent_27b` beat or lost to `evo_coldstart_27b`.
     - **Where ALL 3 baselines STILL FAILED** (the ~58.5% headroom on DABstep-200!): what graph/semantic deficits caused those failures (missing executable fee-rule contracts, unverified range/wildcard semantics, multi-hop aggregation traps, vs solver reasoning limits)?

### 5. Cross-Benchmark Synthesis: The Structural–Analytical Chasm & Literature Positioning
- Explain rigorously (referencing our data + original `OntologyBench`, `Burr`, `OGDA`, `EvoOntology`, `Hamilton`, `RIGOR` papers via web search if needed) WHY existing paradigms fall into a **3-way impossible triangle** under 27B:
  - *Free-form Agentic Construction* (`Coding Agent`) → Semantic richness, catastrophic reliability/scale collapse.
  - *Conservative Data-Probing Induction* (`OGDA`) → Strong structural precision/RDB fidelity, semantic starvation & zero analytical utility.
  - *Workload/Glossary-Driven Semantic Layer* (`EvoOntology`) → High completion & strong analytical utility, weak relational/ontology structure & zero formal constraints/hierarchies.
- Compare with what the papers report on frontier models (e.g., `OntologyBench` Table 14 / `Burr` Fig. 5 / `Hamilton` Table 2) to highlight which failure modes are **27B capacity bottlenecks** vs **fundamental paradigm-level flaws that persist even on frontier LLMs**!

### 6. Direct Design Implications for `WitnessGraph` (Problem → Mechanism Mapping Table)
- Map EACH quantified root-cause failure bucket (with its exact current error share/point loss) directly to the concrete architectural mechanism `WitnessGraph` MUST introduce — cleanly separating:
  - Must-have **core algorithmic innovations** (publishable VLDB/SIGMOD contributions), vs
  - Necessary **systems/compilation hygiene** (so engineering noise never masks algorithmic signal).

Write clearly, concisely, rigorously, with exact tables, numbers, and unit/task citations. Save the complete report as your final answer (which is automatically written to the `-o` output path).
