**Stop dispatching OntologyBench S7/S8 now. Give in-flight S5 workers one checkpoint window of at most 10 minutes, then release the four ports.** Preserve the sealed assignments, partial trajectories, timeout reasons, and per-arm denominators. At the reported checkpoint, all four Krama arms had crossed the delivery gate. Finishing S5 could refine a timeout estimate. S7/S8 would spend another overnight run on a treatment whose accuracy claim already failed two builder replications.

**Commit one week to a VLDB proposal titled *Executing Analytical Queries over Incomplete Semantic Contracts*.** The central experiment is whether a runtime that tracks which source assumptions can change an answer beats a strong executable baseline given **the same rules, parameter bindings, evidence, tools, and final-answer renderer**. If it only beats passive YAML, the flagship fails.

## 1. What the evidence establishes

| Evidence | Finding | Research decision |
|---|---|---|
| DABstep, 200 development questions | Schema-only solved 42, direct Python 48, the automatic layers 51–66, raw manual 62, resolved manual 78, expert text 108, and expert contract 102. On the 79 composition questions, the contract beat text **41–32** and `evo_py` **41–13**. On the 30 `average_fee` questions, text beat the contract **16–6**. Across all 200, 83 contract successes and 73 expert-text successes arrived within 10 turns. Those historical cutoffs differ from rerunning both under an identical hard cap. | Preserve executable composition and make scenario parameters explicit. The 139-question union comprises 71 shared, 37 text-only, and 31 contract-only successes. It is a hindsight selector ceiling for those two runs. Measure same-arm repeat variability before attributing all 68 disagreements to representation. |
| DABstep physical audit and KramaBench blind audit | Some 23.8% of payments matched multiple rules. Rule-side NULL wildcards, delay ranges, and calendar-month aggregation affected answers. Opening MCP tools on 91% of tasks delivered the monthly-grain rule on only 3.6%. One unresolved merge policy affected 18 of 23 `total_fees` tasks. On Krama, 76/104 questions were underspecified and hardcoded assumptions broke four previously correct answers. | Check physical claims against data. Require scoped source authority for business policy. Retrieve transitive dependencies of the requested computation. Reconcile the Krama ledger before using its aggregate effect size. On 93 identical pairs, `+11/−4` implies **+7.53 pp**, whereas the reported 40.8% to 47.0% implies **+6.2 pp**. |
| Four-benchmark decision-model study and 410 persistent failures | The external decision model uniquely rescued **3/453** common baseline failures beyond structured rules. Async construction discarded 1.33M tokens. Async pruning did have a useful DocFinQA operating point. Of 410 persistent failures, 280 hit the turn cap and 271 leaked a tool-call delimiter. In the **combined FinMMDocR/FinanceBench** exact-page stratum, 120/138 opened at least one gold page, and **71/138 opened all**. In DABstep B2, 163/164 failure trajectories read the manual and executed code. In DocFinQA, 26/39 strictly locatable failures missed at least one operand page. | Retire shallow, zero-shot routing as the accuracy flagship. Give every new arm the same termination and serialization fixes. Page access, correct cell extraction, and correct calculation are three different measurements. The B2 counts are trajectories from a 100-question workload. |
| FinMMDocR construction | On 474 fixed pairs, G2 beat R0 **196–171**, `+45/−20`, **+5.27 pp**, \(p=.0026\), with 3.1–4.9 seconds lower online latency. The valid-graph subset gave +6.72 pp. The same-stage G2–G0 comparison gave **+1.47 pp**, \(p=.349\). | This is the best reason to put FinMMDocR first. The causal value of card content is still open. Run genuine, empty, and shuffled cards through the same harness. Include missing graphs in the primary denominator. |
| OntologyBench and the small DABstep pruning pilot | Across 1,568 sealed assignments, GPT-212 gave compact and byte-matched random **137 correct each**. DeepSeek-176 gave compact **108**, random **119**, and original **120**. The adjudicated compact–random differences were nonsignificant and sensitive to scratch-file flags. Of 802 discordant trajectories, 295 were audit-only and 148 involved format, naming, or execution noise. Verified declarations could be ignored, and failed CSV replay could suppress valid views. Compact consistently saved **18.8–28.7% input tokens**. The DABstep dev-24 pilot gave dual 6 versus random 5. | Retire static pruning as an accuracy intervention on these assets. Retain compression as an efficiency baseline. Retain the 99-unit, 12-builder physical audit as a source of test cases. A valid view lost by one reader and a correct computed value overwritten at submission are different faults. |

**The common structural defect is a break in the chain from evidence to submitted value.** The agent can read the right material and still choose the wrong operands, aggregate at the wrong grain, apply a default outside its scope, or replace a correct result while rendering the answer. `bird210` computing 184 distinct genes and submitting 954 rows is direct evidence of the last failure. A missing chart series in `test-12` is a different failure upstream. The dossier establishes examples of this defect in all three settings. Its prevalence after ordinary execution and rendering are fixed is the quantity the new experiment must estimate.

## 2. Candidate selection

| Rank | Direction | Area-chair assessment |
|---|---|---|
| **1** | **Execute queries over a reusable, partially known semantic contract. Track dependencies to individual operators, preserve unresolved alternatives, and bind the submitted answer to execution.** | Best combination of leverage and falsifiability. DABstep supplies repeated policies and real overrides. FinMMDocR supplies grounded numerical questions and a powered comparison. OntologyBench supplies hostile transfer cases. The defensible contribution is an execution algorithm with a measurable advantage over whole-query replay. |
| 2 | Counterexample-driven automatic discovery and ontology construction | Important runner-up. It attacks the weak upstream semantics directly. OGDA already tests proposed ontology claims against data, EvoOntology already evaluates typed edits, and OntologyBench already measures failure-driven repair. The most valuable DABstep merge rule also illustrates an identification limit. More probes of the same transactions cannot establish which business policy the source intended. |
| 3 | Multimodal evidence verification and repair | Attractive experimental starting point. The 25 non-timeout FinMMDocR failures that opened all gold pages include large numerical errors, small numerical errors, and a false refusal. A focused reread and ordinary Python could capture much of the gain. DoubleTake and DataCross make that an especially strong alternative explanation. |

**One-sentence thesis.** A data agent can answer more analytical questions within a fixed budget by compiling source-supported rules into parameterized operators, reusing computations across admissible interpretations, and resolving only uncertainty that can change the submitted value.

## 3. Formal problem

Let \(D_v\) be an immutable snapshot of a data unit. Let \(E_v\) contain its admissible evidence, including manuals, schema and policy declarations, versioned page observations, and source coordinates. A predicted ontology or generated card may propose a rule. Its presence in \(E_v\) gives it a provenance record. Its authority depends on the underlying source.

The offline compiler produces \(K_v=\mathcal A(D_v,E_v)\), a typed operator library. Each operator declares input and output grain, units, multiplicity, parameter policy, preconditions, provenance, and unresolved choices. An open choice conservatively represents additional unenumerated interpretations.

For a question \(q\), the runtime proposes an intent and a program \(P_q\). Where several supported intent parses survive, intent itself is a choice. Let \(H_q\) be the admissible joint assignments to the choices reachable from \(P_q\), respecting scope, compatibility, and explicit scenario bindings. For a precise assignment \(h\), define

\[
y_h=\operatorname{canon}_q\!\left(\llbracket P_q\rrbracket(D_v,E_v,h)\right).
\]

Canonicalization preserves requested units, shape, multiplicities, ordering, and rounding. A set of fee IDs and a bag of matched fee rows have different types. Benchmark numerical tolerance belongs to the scorer. The runtime uses exact decimals or sound bounds for agreement.

The runtime computes a conservative enclosure \(Y_q\) of the possible outputs, including an unknown or failed result wherever a relevant interpretation remains unevaluated. It may emit `Checked(y)` when the admissible set is nonempty, every reachable precondition is discharged, and \(Y_q=\{y\}\). Otherwise it returns the unresolved obligation, any distinguishing executions, and the source observation that could resolve it. Conflicting evidence, unsupported operations, and exhausted budgets have distinct statuses.

**Objective.** Maximize all-assignment benchmark correctness under a fixed online budget. Abstentions, timeouts, malformed submissions, and missing graphs count as zero. At comparable accuracy, minimize online cost plus construction cost amortized over the **observed** number of questions per unit. Report checked-answer coverage and empirical error among checked answers separately.

**Soundness claim.** If the intended interpretation is represented, the evidence used to eliminate alternatives is valid in scope, the physical operators implement their declared semantics, and the verifier accepts, the emitted value equals execution under the intended interpretation. A wrong visual reading shared by every candidate, or a missing interpretation outside the compiler’s model, can still produce a wrong benchmark answer. Conversely, two interpretations consistent with the same available evidence that produce different values are a constructive witness that more evidence is necessary for a sound point answer.

**Non-goals.** General ontology induction, proving business policy from a data distribution, unrestricted Python verification, population-level guarantees for VLM perception, and a learned universal routing policy are outside the claim.

## 4. One architecture with three components

| Component | Implementation | Failure it addresses |
|---|---|---|
| **1. Compile source-scoped operators** | Compile a small algebra for parsing, keyed lookup, range/wildcard matching, grain changes, aggregation, unit conversion, and source-located document operands. Track **evidence status** independently of **parameter policy**. A rule can be source-confirmed and explicitly overridable. A join can pass a physical test on one snapshot while its business interpretation remains open. A failed DuckDB parse leaves a native-reader path available. | A false replay failure stops deleting valid views. `is_credit=NULL`, calendar month, range boundaries, and 1:N matching become executable semantics. A query override changes a bound argument without rewriting the source contract. |
| **2. Execute the dependency slice across interpretations** | Start at the requested output and compute its transitive dependencies. Memoize each physical node by snapshot, implementation version, source scope, relevant parameter bindings, and the projection of the interpretation onto that node’s dependencies. A fee-ID result requires completeness of the matching scan. A total-fee result additionally depends on a merge policy. Document operands carry entity, metric, period, unit/scale, and page/cell or region. | The agent gets required downstream rules even when it initially retrieves only a table. It can answer questions independent of a disputed policy. A changed what-if parameter invalidates the affected nodes while preserving reusable work. |
| **3. Resolve disagreement and commit the evaluated result** | When executions diverge, identify a source observation that separates different-answer branches. Use one bounded native reparse, source lookup, or targeted page read. Rank feasible probes by worst-case reduction in disagreeing interpretation pairs per unit cost. If only an owner can settle a policy, emit the exact question and keep it unresolved. The final serializer consumes the evaluated typed result directly. | A model cannot compute an order ratio and submit a line ratio through this interface. A missing chart operand gets a focused read. Identical arithmetic on two copies of the same faulty VLM extraction carries the same underlying evidence dependency. |

The systems contribution is in component 2. For node \(j\), let \(S_j\) be a conservative set of choices affecting its value, including dependencies of guards and row membership. Across \(H_q\), the number of distinct node evaluations is bounded by

\[
\sum_j |\pi_{S_j}(H_q)|
\quad\text{versus up to}\quad
|P_q|\,|H_q|
\]

for whole-program replay before shared-subplan optimization. Equality of node outputs for assignments agreeing on \(S_j\) follows by induction over deterministic operators. The bound can offer little on densely coupled queries. **Give the competing implementation whole-result caching, prepared queries, native DB optimization, and the same page cache. Measure the remaining advantage.**

## 5. Offline and online I/O

The following is the proposed v1 typed wire contract. Tuples serialize as JSON arrays, records as objects, and tagged constructors as arrays beginning with the tag. IDs name immutable objects. Decimal values use canonical decimal strings.

```text
Prim   = int | decimal | bool | text | date
Ty     = (shape: scalar|set|bag|ordered, cols: [(name, Prim, unit)], grain: [name])
Data   = (type: Ty, rows: [[string|bool|null]])
Source = (id, kind: csv|json|sqlite|sheet|md|pdf|page_read|ossie|cards, uri, revision)
Loc    = (source_id, selector)             # row/key, section, cell, page+box, or query span
State  = source_supported | snapshot_tested | pending | refuted
Expr   = Lit(Data) | Arg(name) | Read(source_id) | Selected(slot_id)
       | Op(opcode, [Expr]) | Call(rule_id, {name: Expr})
       | Case(slot_id, {alternative_id: Expr})
Param  = (name, Ty, policy: required|fixed|overridable, initializer: Expr|null)
Slot   = (id, scope: [Loc], open: bool, alternatives: [(id, State, [Loc])])
Rule   = (id, params: [Param], out: Ty, guard: Expr, body: Expr, State, refs: [Loc])

BuildIn = (snapshot_id, sources: [Source], offline_model_call_limit: uint)
Bundle  = (contract_id, snapshot_id, ir_version, sources: [Source],
           rules: [Rule], slots: [Slot], compatibility_guard: Expr)

Budget  = (model_calls: uint, extra_source_reads: uint, worlds: uint, wall_seconds: uint)
QueryIn = (contract_id, question: string, explicit_bindings: {name: Data},
           requested_output: Ty, budget: Budget)
World   = {slot_id: alternative_id}
Probe   = (kind: native_read|page_read|source_lookup|owner, target: [Loc], request: string)
Reason  = ambiguous | missing_operand | conflict | unsupported | budget
Receipt = (query_id, contract_id, bound_plan: Expr, reads: [Loc],
           node_dependencies: {node_id: [slot_id]},
           executions: [(World, Data|Reason)])
QueryOut = Checked(Data, receipt_id)
         | Open(Reason, slots: [slot_id], witnesses: [(World, Data)],
                next_probe: Probe|null, receipt_id)
```

`opcode` belongs to a versioned, type-checked registry. A scalar has one column and one row. The verifier replays the receipt against pinned inputs, checks coverage of surviving interpretations or their dependency projections, and validates the submitted serialization. In ordinary benchmark runs, `explicit_bindings` is empty unless the public request supplies structured parameters. Every arm must derive the same information from the question.

### Worked example using the DABstep manual

Use the published per-rule formula \(f(a,r,c)=c+ar/10{,}000\), where \(a\) is transaction value, \(r\) is a rate in basis points, and \(c\) is the fixed fee. The scenario below is a new illustrative question over that real rule. Its two-match premise is supplied by the caller. It requires no benchmark answer or invented transaction row. [DABstep merchant manual, §5](https://huggingface.co/datasets/adyen/DABstep/raw/main/data/context/manual.md)

**Offline input and resulting IR.** Supply `data/context/manual.md` and `data/context/fees.json` at the same pinned dataset revision. The compiler records the manual’s formula and units. It retains a `merge` slot with two pending candidate policies, `stack` and `fixed_priority_one`, and `open=true`. The manual supports the fee formula. The two merge alternatives are hypotheses. For a positive match count \(k\), unchanged eligibility, unchanged fixed fees, and an equal rate increase \(b\) on each matching rule, the relevant compiled expressions simplify to

```text
per_rule_delta(a: EUR, b: bp) = a × b / 10000
total_delta(a: EUR, b: bp, k: count) =
    Case(merge, {
      stack:              k × per_rule_delta(a,b),
      fixed_priority_one:     per_rule_delta(a,b)
    })
```

The first expression follows by subtracting the original fee from the scenario fee. It needs neither the fixed fee nor the original rate. That cancellation is useful in a real executor because it removes two source reads.

**Online input.** “Exactly two fee rules still match a €200 payment. The rate on each rises by one basis point, with fixed fees unchanged. Before rounding, how much does the **total fee** increase?” The request specifies scalar EUR, supplies no privileged bindings, and uses budget `(10,1,32,480)`. The bound plan is `Call(total_delta,{a:EUR(200),b:bp(1),k:count(2)})`.

**Online output.** Using `EUR(x)` as shorthand for one decimal EUR cell and `R` for the stored receipt ID, the exact semantic return is

```text
Open(ambiguous, ["merge"],
     [({"merge":"stack"}, EUR("0.04")),
      ({"merge":"fixed_priority_one"}, EUR("0.02"))],
     Probe(owner, [], "For this fee schedule, are simultaneous matching rules
                       cumulative, or does one priority rule apply?"),
     R)
```

The two executions suffice to establish disagreement even though other policies remain possible. Change **“total fee”** to **“fee per applied rule”** and the dependency on `merge` disappears. The return becomes `Checked(EUR("0.02"), R2)`. This is the behavior a rigid view misses. It also explains why one authoritative, correctly scoped confirmation could help 18 `total_fees` questions while adding nothing to a fee-ID query.

## 6. Competitive positioning

| Prior work | What it already establishes | Comparison the paper owes |
|---|---|---|
| OntologyBench, OGDA, EvoOntology v2 | OntologyBench already has executable gold, T1/T2/T3, +8.2–13.2 pp from gold, and weak held-out generalization from repair. OGDA verifies proposals against data and constrains processing through a task graph. EvoOntology exposes runtime MCP tools and accepts edits through paired evaluation. | Freeze the same predicted ontology. Compare answer accuracy, preservation of valid views, and execution cost across new query bindings. Use OntologyBench gold only in an isolated diagnostic ceiling. [OntologyBench](https://arxiv.org/abs/2612.10226) · [OGDA](https://arxiv.org/html/2611.12114v1) · [EvoOntology v2](https://arxiv.org/abs/2609.15779v2) |
| Agentic Data Contracts and Ontology-to-Tools | The paper at `2609.22259` already separates contract content from scaffolding and reports a compiled ceiling on its 176 covered tasks. Ontology-to-Tools already compiles ontological constraints into mandatory tool interfaces. | Use a **parameterizable executable baseline with the same content and renderer**. Hand-authored DABstep SQL establishes an expert ceiling on its covered domain. It cannot establish automatic source grounding. [DABstep contract study](https://arxiv.org/html/2609.22259v1) · [Ontology-to-Tools](https://arxiv.org/abs/2602.03439) |
| AskWise and AIR | **Closest novelty threat.** AskWise already runs candidate interpretations over repairs, requests evidence when answers differ, and returns an answer when all surviving worlds agree. AIR already executes competing SQL interpretations and generates targeted clarifications. Certain answers also have a long database history. | Reproduce whole-query witnessed replay on identical alternatives and observations. Demonstrate equal semantic decisions and lower measured work from operator-level provenance, scoped bindings, and reuse across questions. A paper centered on “ask only when answers differ” is already overtaken. [AskWise](https://arxiv.org/html/2611.27474v1) · [AIR](https://aclanthology.org/2026.emnlp-main.2446/) · [Certain answers](https://ijcai.org/proceedings/2015/609) |
| DataCross and DoubleTake | DataCross already combines source-specialized exploration with executable verification. DoubleTake already demonstrates the benefit of focused visual verification with matched pages and model calls. | Give a focused-reread baseline the same pages, source images, Python, and call budget. Attribute gains separately to corrected operands, corrected computation, and final rendering. [DataCross](https://aclanthology.org/2026.findings-emnlp.1229/) · [DoubleTake](https://arxiv.org/abs/2611.17853) |
| BABR | BABR optimizes trajectory cost under selective-risk and minimum-coverage constraints with finite-sample deployment guarantees. | Report empirical coverage, error, and cost. The proposed guarantee concerns replay under represented semantics. A claim about certified population risk would require a separate calibration study. [BABR](https://arxiv.org/abs/2612.02027) |
| LOTUS, DocETL, Abacus, Nirvana, SemBaker | These systems cover reference-relative operator guarantees, pipeline rewrites and validation, constrained physical optimization, multimodal plan optimization, and compilation into deterministic code. | Measure the work needed to answer a business query whose operator meaning or source operand is partially known. Include a conventional compiled executor and publish offline costs. Compilation alone offers little novelty here. [LOTUS](https://www.vldb.org/pvldb/vol18/p4171-patel.pdf) · [DocETL](https://www.vldb.org/pvldb/vol18/p3035-shankar.pdf) · [Abacus](https://arxiv.org/abs/2505.14661) · [Nirvana](https://arxiv.org/abs/2511.19830) · [SemBaker](https://arxiv.org/abs/2608.06677) |

## 7. Benchmark, baseline, and metric matrix

Use three named implementations throughout. **Plain executor** gets the full source-built library, typed and overridable arguments, native-reader access, ordinary validations, one generic recheck, and deterministic rendering. It selects its best interpretation. **Whole-query replay** gets the same admissible alternatives and observations and implements witnessed replay with ordinary caching. **Full** adds operator dependency projection, source-scoped reuse, and targeted resolution. For the mechanistic comparison, replay the identical initial plan candidates and observations. For the end-to-end comparison, begin at the natural-language question.

| Asset | Role and runs | Decisive readout |
|---|---|---|
| **FinMMDocR, 600 questions / 440 documents** | Sole primary accuracy endpoint, Full versus Plain. Lock whole documents before implementation. Quarantine documents whose individual questions, golds, or traces informed the design. Use one hash-selected question from each of 60 development documents for the pilot. Register the actual remaining \(N\). Include documents missing G2 graphs. On the pilot run same-stage G0/G2, empty and type/length-matched shuffled cards, and a local DoubleTake-style focused reread. | All-assignment official numerical accuracy, wins/losses, checked coverage, wrong checked answers, chart omissions, operand/unit/period mistakes, tokens, and p50/p95 latency. Gold pages and reference programs are grader-only. |
| **DABstep, 200 development questions** | Mechanism and regression workload. Same 27B and hard 10-turn cap for expert text, expert contract, Plain, and Full. Retain `direct_py` and `evo_py` as historical anchors. Test fixed versus overridable arguments on the same rules. Run same-arm repeats on a fixed 30-question panel to estimate sampling disagreement. | All 200, composition 79, `average_fee` 30, and the unresolved merge family. Count partial fee-ID sets, boundary errors, verified overrides, and unsupported policy commitments. Treat the 200 as development evidence. Mount only the allow-listed development inputs. `heldout_195_frozen.jsonl` stays outside enumeration, hashing, indexing, and scoring. |
| **OntologyBench BI/FDA, GPT-built 212 and DeepSeek-built 176** | Predeclare GPT-built BI/FDA as the transfer workload. Exclude whole lakes used for engineering from the transfer claim and publish the resulting denominator. Use DeepSeek on the common question intersection for builder sensitivity. Reuse original/compact/random/none as historical controls. Audit native-reader recovery against the existing T1 inventory. | Fixed-denominator content correctness **and** identical-policy adjudication, recovered valid views, actual grain/formula corrections, and renderer-only wins. The same question under two builders contributes one question to cross-builder inference. |
| **DocFinQA 350, FinanceBench 150 / 84 PDFs, KramaBench 104 audit / 99 OntologyBench questions** | Use fixed 40-question DocFinQA and FinanceBench panels for failure attribution with unchanged retrieval. Reuse the Krama audit and delivery records. Keep overlapping Krama questions and repeated stages linked by identity. | Missing-source versus source-present failures, strict delivery, abstention on unresolved assumptions, and regressions. A successful executor may still show little gain on the DocFinQA zero-page stratum. |
| **DataSpace 60 and MMLongBench-Doc** | Reserve DataSpace as a later untouched transfer check if exposure records support that designation. MMLongBench-Doc currently contributes an adapter. | No headline result or new seven-day dependency from either asset. |

**Mandatory ablations.** Genuine versus empty versus shuffled content isolates card value. Full versus Plain isolates the value beyond ordinary compiled execution. Full versus whole-query replay isolates the systems algorithm. Fixed versus overridable parameters tests the DABstep reversal. A generic reread versus a disagreement-directed read tests evidence acquisition. Giving every arm the same final renderer removes the easiest `bird210`-style win from the novelty claim.

**Power.** Predeclare one primary paired accuracy contrast, two-sided \(\alpha=.05\). At 15% paired disagreement and a true five-point lift, exact McNemar power under independent pairs is approximately **37% at 200**, **78% at 474**, **80% at 500**, and **87% at 600**. At 20% disagreement, even 600 gives only **76%**. The historical G2–R0 disagreement was 65/474, or 13.7%. Estimate the new contrast’s disagreement and within-document dependence on development data. Use a document-clustered paired interval for the primary result, with exact question-level McNemar as a sensitivity analysis. Treat the DABstep subgroups as mechanism checks. Previously benchmarked documents can support a prospectively locked treatment comparison. Claims about entirely unseen domains require independent transfer.

**Upper-bound check.** On a frozen candidate library and evidence budget, let \(U\) count Plain’s failures for which *any* admissible candidate execution can produce the graded answer. Credit every incompletely enumerated case as potentially recoverable when computing the optimistic bound. Even a perfect selector has incremental accuracy at most \(U/N\) on that frozen experiment. Compute it in a grader-only replay. Then separately count how many apparent rescues have a source observation that actually distinguishes the correct branch. The difference between those numbers is the cost of missing authority. Neither the expert union of 139/200 nor the 71 all-page failures supplies this bound.

**Compute and economics.** Use the four authorized Qwen3.8-27B ports, thinking off, matched sampling and per-call token caps, at most 10 online model calls, one extra source read, 32 explicit worlds, and 480 seconds per assignment. Rotate arms across ports. Cap the week at 3,200 question-arm assignments. Use the 20,123 FinMMDocR and 5,407 FinanceBench cached page reads, record their provenance, and price fresh construction separately. Extra API cash budget is **$0**. Exclude `aizoo:18045` from the endpoint allow-list.

At the historical FinMMDocR density there were **1.19 paired questions per constructed document**, or **1.36 questions per staged document** across the larger pool. Report the break-even reuse count \(k^*=\Delta C_{\rm build}/(-\Delta C_{\rm online})\) when online savings are positive, in consistent units. A three-second online saving can coexist with a net workload cost increase at those reuse rates.

## 8. Seven-day falsification protocol

These are proposed investment gates. The small pilot gates govern compute allocation. The locked primary contrast governs the accuracy claim.

| Day | Work | Go, pivot, or stop |
|---|---|---|
| **1** | Close S7/S8 dispatch. Freeze source allow-lists, exposure ledger, document/lake groups, versioned scorer, budgets, and the primary comparison. Regrade 50 archived submissions through the new harness. | **Go** on 50/50 scorer agreement and zero gold-bearing inputs in builder or solver mounts. Fix any mismatch before running new arms. If exposure records cannot establish a clean transfer panel, designate transfer as previously exposed now. |
| **2** | Implement the two source adapters, ordinary executor, factorized executor, and common renderer. Replay 24 hand-auditable development cases covering wildcard, interval, grain, multiplicity, override, duplicate IDs, period, unit scale, missing chart values, and serialization. | Require **24/24 expected values or expected unresolved statuses**, including at least one of each. A counterexample where Full accepts a result contradicted by its own receipt blocks cluster rollout. Allow one development repair and rerun the entire panel. |
| **3** | On the 60-document development pilot, estimate frozen-library oracle headroom and inspect the cheapest separating evidence. Give ordinary execution its best candidate and the same initial operands. | **Go** at ≥6 potentially recoverable Plain failures out of 60. At 1–5, pivot to the measured limiting component, such as operand grounding, before authorizing scale. At 0/60, stop this accuracy experiment. For an independent representative sample, the one-sided 95% upper bound at 0/60 is 4.87%. |
| **4** | Run Full, Plain, whole-query replay, and content/reread controls on the pilot. Run the DABstep parameter ablation. Freeze code and prompts afterward. | Require Full–Plain **≥3 net wins/60**, at least **two** source-auditable semantic rescues, and identical semantic decisions wherever both replay engines finish exhaustive checking. Require the overridable DABstep variant to gain **≥5/30** over fixed defaults while losing **≤2/79 net** on composition. Failure of the DABstep gate removes the cross-domain contract claim. |
| **5** | Run the locked FinMMDocR primary pair. Block by document and interleave ports. Keep scores sealed. Check delivery, receipt integrity, and budget accounting only. | Require **≥95% infrastructure delivery in each arm**. Retry only declared infrastructure faults under an identical paired retry rule. Preserve every original assignment in the report. An unresolved delivery imbalance blocks an accuracy verdict. |
| **6** | Run the locked BI/FDA transfer pair and whole-query cost comparison. Blind the attribution of discordances. Measure actual source reads, materialization, checking, full latency, and build amortization. | Require **zero conflicting checked values** on complete matched replays and **≥25% lower measured executor time** versus whole-query replay on the registered workload at equal or better completion. If ordinary DB caching closes that gap, retire the factorization novelty claim. |
| **7** | Unseal once. Compute the document-clustered interval, coverage, semantic attribution, transfer, and costs. | **Go toward VLDB** if FinMMDocR gains **≥5 pp**, its 95% lower bound exceeds zero, checked coverage is **≥70%**, p95 latency is **≤1.20× Plain**, the Day 6 systems gate passes, and BI/FDA gains **≥2 pp** on content with nonnegative adjudicated delta. **Pivot to efficiency** only if the accuracy lower bound exceeds **−2 pp** and total amortized cost falls **≥20%** at observed reuse. **Stop the accuracy line** if its 95% upper bound is below +5 pp or attributable gains reduce to formatting/audit effects. An interval spanning both zero and +5 pp is inconclusive and does not justify a submission claim. |

The first result I would want on my desk is **Full versus Plain on the 60-document pilot, with the two best incremental rescues replayable from source to submitted number**. If a focused reread, typed arithmetic, and a common renderer already capture those wins, keep that simpler executor and release the remaining research budget.

The queue recommendation uses the last checkpoint in your dossier. Automatic approval review rejected read-only report and queue enumeration with `approval request failed`, so I could verify the cited literature and calculations but could not independently inspect the live scheduler or raw local ledger. I issued no queue changes.