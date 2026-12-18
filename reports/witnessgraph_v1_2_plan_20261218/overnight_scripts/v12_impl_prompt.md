# WitnessGraph v1.2 Quality-First Implementation Assignment

You are implementing **WitnessGraph v1.2** inside `/data/workspace/yanmy/witnessgraph_v1` to close the verified quality gaps identified against the repaired Coding Agent (`C+`) while preserving WitnessGraph's 100% deterministic delivery, zero leakage, and 10–50x efficiency advantage.

## Required Reading First (In This Workspace)
1. `.codex_prompts/v12_plan_ref/plan.md` — Primary v1.2 implementation specification (A1, B1, A2, B2, C, D).
2. `.codex_prompts/v12_plan_ref/review.md` — Full forensic quality attribution (OB-99 & Burr-58).
3. Supporting evidence CSVs in `.codex_prompts/v12_plan_ref/` (`krama6.csv`, `epoch157.csv`, `export99.csv`, `ob_decomposition.csv`, `ob_same_graph.csv`, `burr_new_links.csv`, `burr_lost_columns.csv`, `burr_real_changes.csv`).

## Strict Hard Invariants (NEVER VIOLATE)
1. **ZERO LEAKAGE / ZERO HARDCODING**:
   - NEVER read `heldout_195_frozen.jsonl`, gold ontologies, or Burr groundtruth files.
   - NEVER hardcode dataset/lake names (`regional_sales`, `music_tracker`, `soccer_2016`, `legal`, `biomedical`, `mondial`, `npd`, `rba`, etc.), fixed class names (`Event` as a blanket rule), or benchmark-specific regex hacks! Every improvement must be a clean, domain-general, data-grounded algorithmic mechanism.
   - `wg_experiments/validation/leakage.py` (`imports() >= 45`) MUST continue to pass with zero violations.
2. **NO EXCESSIVE DEFENSIVE CODE THAT KILLS RECALL OR PERFORMANCE**:
   - Do NOT add blunt kill-switches that destroy valid precision/recall (e.g., do NOT globally ban conditional constants on Burr Micro where genuine role-conditioned guards win, and do NOT suppress valid declared foreign keys or legitimate numeric metrics!).
   - Keep `witnessgraph/` clean, modular, fast, and deterministic.
3. **DO NOT TOUCH FROZEN ARCHIVES OR EXTERNAL REPOS**:
   - NEVER modify `wg_experiments/results/v1_1_eval/`, `OntologyBench/`, `Burr/`, or `witnessgraph_baselines_20261213/`.
   - NEVER touch port `18045`. Only use `http://127.0.0.1:18188/v1` (or `18166`/`18080`) for any tiny smoke test.
4. **DO NOT RUN FULL 99/58/200 EVALUATIONS IN THIS CODEX SESSION**:
   - Full evaluations will be launched automatically right after you exit by our external 0-Codex-token runner! Keep this session focused on surgical implementation, thorough unit/regression tests, and fast `--smoke` verification.

## Implementation Scope (`plan.md` Sections 1 & 2)

### 1. A1 & A2 — OB Physical Column Anchors, Parse Integrity, and Datatype Separation
- **A1 (Physical column anchors across ALL CSV encodings and XLSX)** (`witnessgraph/compiler/ob.py`, `witnessgraph/recovery/detect.py`, `witnessgraph/recovery/delimited.py`, `witnessgraph/recovery/excel.py` / `folding.py`):
  - Separate `(raw_header, read_name, internal_safe_name)` cleanly with a reversible mapping.
  - Fix `detect_blocks` / `delimited.py` / `ob.py`: reaching natural EOF MUST NOT force `bounded=True` -> `header=False` + canonical lowercased renaming!
  - Fix BOTH the CSV fallback path (`header=False`, non-`utf-8-sig` encodings, skiprows) AND the **XLSX path** (`ob.py:98-101`, which currently forces `raw = canonical` on all 34 XLSX datasets including `biomedical` and `archeology`!) so original column headers are preserved in the physical read expression wherever unambiguous and executable (`check_documents` & `check_execution` MUST pass 100%, row counts and normalized values MUST remain exact, handling duplicate/blank/quoted/multi-row headers cleanly!).
- **A2 (Parse & datatype declaration separation)**:
  - Fix `ob.py:112` so CSV fields emit genuinely inferred Arrow/DuckDB datatypes (`Integer`, `Decimal`, `Float`, `Boolean`, `Date`, `DateTime`, `String`) in `semantic_model` instead of hardcoding `"String"` for all 8,293 CSV columns — decoupled cleanly from text-preserving reading (`all_varchar=True` / `read_as_text=True`) so leading zeros, empty strings, and mixed-type columns roundtrip safely!
  - Investigate & fix general table-recovery causes of `kramabench` parse mismatches (wide/ragged column widths, multi-row headers, XLSX sheet/block boundaries, file-family folding) via general physical rules only.

### 2. B1 & B2 — Burr Field Publication, Conditional Constants, and Evidence-Disciplined Edge Selection
- **B1 (Burr field publication & guarded constants)** (`witnessgraph/compiler/burr.py`, `witnessgraph/compiler/semantic.py`, `witnessgraph/candidates/topology.py`):
  - **Weak-edge attribute retention**: In `compiler/semantic.py` (`burr_views`) & `compiler/burr.py` (`publication_role` / `reference_columns`), strictly distinguish **declared DDL FKs** (and high-confidence technical/unique-key FKs) from **weak/conditional inferred statistical links**. Weak/conditional inferred joins MUST NOT suppress ordinary non-technical source columns from `data_properties` (preserving NPD's ~44 true-positive business attributes while keeping declared FK suppression clean!).
  - **Low-cardinality enums vs conditional constants**: Keep ordinary low-cardinality enum columns (like categorical `type` / `status` / `kind` attributes) as literal `data_properties` by default (fixing Mondial's 4 `*.type` columns replaced by 42 zero-gain constants!). Publish `GUARDED_CONSTANT` / `GUARDED_SUBTYPE` ONLY when clear role-changing / boolean-predicate / subtype-discriminator evidence exists AND verify target-class validity when emitting object properties — do NOT break legitimate Micro guarded cases!
- **B2 (Tie-breaking evidence & edge selection)** (`witnessgraph/induction/enrichment.py`, `witnessgraph/induction/engine.py`, `witnessgraph/candidates/topology.py`):
  - Fix `enrichment.py:147-150`: citing already-present statistical evidence on a tied/ambiguous candidate MUST ONLY adjust preference (`utility`), NEVER inflate support level (`s=1`) from `UNDERDETERMINED`/`CLOSED` to `SUPPORTED`!
  - Require genuinely target-specific, distinguishing evidence (e.g., unambiguous target name/role compatibility, composite key context, declared/doc anchor, or statistical separation beyond a tie) before promoting a tied multi-target `join_key` from closed/unresolved to published. Preserve NPD's high-recall genuine relationships (87+ hits) while eliminating the ~83 tied false-positive links!

### 3. C — High-Leverage Semantic Candidates (OB + Burr Keyless Tables)
- **C1 — Per-column / per-item Attribute Semantics (`unit`, `value_labels`, `na_values`)** (`witnessgraph/induction/tasks.py`, `witnessgraph/induction/documents.py`, `witnessgraph/induction/enrichment.py`, `witnessgraph/compiler/semantic.py`):
  - Break up the broken 24-column all-or-nothing binary bundle in `AttrSemanticsExtraction` (`tasks.py:157-193`) so `unit`, `value_labels`, `na_values`, and `enum` constraints can be proposed, validated, and accepted/rejected **independently per column**!
  - **Units**: Extract grounded candidates from headers, parenthetical/suffix patterns, value-level unit/currency cues (e.g., `$`, `%`, `USD`, `km`, `kg`, etc.), sibling unit/currency columns, doc scope, AND allow grounded LLM proposals with column-evidence anchoring.
  - **Value labels (codebooks)**: Extract grounded candidates from lookup/code-table functional dependencies (code column -> description/label column in same or joined table), doc dictionaries, AND allow grounded LLM decoding of cryptic short codes/flags with strict validation (reject placeholders, raw code echoes, non-domain codes).
  - **Missing values (`na_values`)**: Restrict explicit `na_values` publication to genuine observed sentinel tokens (`N/A`, `NULL`, `-999`, `Unknown`, `?`, etc. verified present in column values — NEVER mass-publish empty strings or valid business zeros `0` as `na_values`, eliminating the 1,081 noisy emissions!).
- **C2 — Domain-General Abstract Supertype / Hierarchy Induction** (`witnessgraph/candidates/topology.py`, `witnessgraph/induction/tasks.py`, `witnessgraph/compiler/semantic.py`):
  - After concrete entity identities stabilize, allow proposing abstract supertypes (valid Ossie `EntityType` concepts without required physical columns) grounded in shared structural/semantic signatures (e.g. shared participant roles, temporal occurrence + measurement grain, agent/party attributes, location/place attributes, asset/product attributes, document/record attributes) — STRICTLY GENERAL, NEVER hardcoded to `Event` or any single lake!
  - Validate acyclicity, non-trivial grouping (`>= 2` concrete subclasses OR strong distinct structural role evidence), mutual coherence (do NOT attach static dimension tables under an occurrence/event supertype), and keep existing PK-inheritance and guarded-subtype paths intact.
- **C3 — Logical Identity & Association Endpoints for Keyless Tables (Burr RBA & OB)** (`witnessgraph/candidates/keys.py`, `witnessgraph/candidates/joins.py`, `witnessgraph/compiler/semantic.py`, `witnessgraph/compiler/burr.py`):
  - When a table has no declared PK and no single unique physical column (e.g., denormalized or bridge/mapping tables), allow logical business-identifier candidates (repeated entity-identifier columns with functional consistency toward descriptive columns, role-suffixed parent/child IDs, cross-table shared ID sets, and association endpoints) with strict checks against join explosion and cycles.
  - Fix Burr Micro keyless-table `bNodeIdColumns` vs URI-template identity choice (`unit_014`/`015` class): when an unambiguous business identifier column exists (`id`, `<code>`, unique key) even without a DDL `PRIMARY KEY`, prefer URI template `/@@table.col@@` over blank node!
- **C4 — Precision-Disciplined OB `metrics` Emission** (`witnessgraph/compiler/semantic.py:353-378`):
  - Eliminate indiscriminate `COUNT + 3x(AVG+SUM)` flooding (1,897 noisy metrics). Require genuine measure semantics: exclude identifier/code/year/zip/rank/boolean/coordinate columns; only emit `SUM` on additive quantities (amounts, counts, volumes, revenues, quantities) and `AVG` on continuous/intensive measures (rates, prices, scores, durations); keep metric set concise and semantically grounded per fact/entity table!

### 4. D — Clean Epoch-2 Feedback Discipline
- Keep `plan.md` discipline: do NOT blindly add extra LLM rounds when no new distinguishing evidence exists.
- Fix the Epoch-2 dead-code gate (`tasks.py:249-255` & `engine.py:122-124`) so that if high-impact unresolved ambiguity remains after Epoch 1 (e.g., tied multi-target `join_key` or high-degree unresolved identity/hierarchy conflict) AND genuinely new distinguishing context can be supplied, a targeted bounded review can run; otherwise exit cleanly at zero extra cost.

## Required Verification Before Exiting
1. Run full offline regression suite:
   `/data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/python -B -m pytest -q tests/`
   ALL existing 949+ tests AND your new v1.2 unit/regression tests (covering A1 CSV+XLSX anchors, A2 datatypes, B1 weak-edge attribute retention & enum vs constant, B2 tie-breaking no-inflation, C1 per-column attr semantics & negative cases, C2 general abstract supertype & acyclicity/dimension negative cases, C3 keyless logical identity, C4 precision metrics, D Epoch-2 gate) MUST pass with `0` failures!
2. Run leakage gate:
   `/data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/python -B -c "from wg_experiments.validation.leakage import imports; n = imports(); print('LEAKAGE_IMPORTS:', n); assert n >= 45"`
3. Run fast smoke checks on OB & Burr using the healthy local 27B LB (`http://127.0.0.1:18188/v1`, NEVER `18045`):
   - `eval_27b_burr --smoke --arms wg_l0_full wg_27b_auto --workers 2 --base-url http://127.0.0.1:18188/v1 --out-dir /data/workspace/yanmy/witnessgraph_v1/wg_experiments/results/v1_2_smoke/burr`
   - `eval_27b_ob --smoke --arms wg_l0_full wg_27b_auto --workers 2 --base-url http://127.0.0.1:18188/v1 --out-dir /data/workspace/yanmy/witnessgraph_v1/wg_experiments/results/v1_2_smoke/ob`
   Confirm `0` errors on both smoke runs!
4. Write `/data/workspace/yanmy/witnessgraph_v1/V1_2_IMPL_REPORT.md` summarizing every changed file, design choices, pytest results, and smoke outputs.
