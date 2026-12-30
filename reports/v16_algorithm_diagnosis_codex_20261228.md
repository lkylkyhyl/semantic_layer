# WitnessGraph v1.6 — Algorithm architecture and forensic diagnosis

**My recommendation is to make v1.6 a wave of evidence-backed semantic reconstruction, led by identity resolution, relational role recovery, and executable domain contracts.** Hierarchy should be developed alongside these capabilities, because its current failure depends heavily on the quality of the underlying entity model.

The most consequential finding is that `054ab8f` already produces considerably more semantic structure than its scores suggest. Much of that structure is attached to the wrong entity boundaries, represented at the wrong granularity, or insufficiently verified for the compiler to use it fully.

## Executive recommendation

| Rank | Module | Principal capability | Estimated OB Objective Δ | Estimated Burr Mapping Δ |
|---|---|---|---:|---:|
| 1 | **M-A** | Identity, entity decomposition, family reconciliation and relational roles | +0.006–0.018 | +0.000–0.020 |
| 2 | **M-B** | Typed domain constraints, codebooks, missingness and units | +0.006–0.016 | Approximately neutral |
| 3 | **M-C** | Evidence-backed subtype lattice and conditional semantics | +0.003–0.012 | +0.000–0.008 |
| 4 | **M-D** | Logical table recovery, provenance and physical grain | +0.003–0.007 | Approximately neutral |
| 5 | **M-E** | Grain-aware analytical contracts and metric compilation | +0.002–0.006 | Approximately neutral |

These are **engineering estimates**, conditional on successful verification and integration. They are neither measured improvements nor additive guarantees.

My proposed release objectives are:

| Measure | `054ab8f` | v1.6 acceptance target | Strong result |
|---|---:|---:|---:|
| OB-dev18 Objective | 0.299 | **≥0.319** | **0.335–0.349** |
| Burr-dev20 Mapping Macro F1 | 0.7352 | **≥0.7352** | **0.745–0.760** |
| Burr-dev20 Name Macro F1 | 0.4867 | No regression | ≥0.500 |
| OB 27B calls | 347 | ≤451 | ≤407 |
| Burr 27B calls | 229 | ≤297 | ≤259 |

`+0.060` OB remains a legitimate stretch objective. The dev evidence does not support promising it before implementation.

---

# 1. Research scope and measurement

I verified the working branch and commit `054ab8f28d730aa1d0bea7a831265ec594e7d322` and inspected the archived final snapshots for all 18 OB and 20 Burr dev units.

The investigation used:

- The 54 actual scored OB YAML files, their corresponding snapshot exports, native `patch.json`, projection ledgers, build records and archived scorer outputs.
- The corresponding 18 OB gold units.
- The 20 Burr predictions, native snapshots, archived scores and their corresponding dev gold mappings.
- The general WitnessGraph implementation and the requested general OB scorer implementation.

I reconstructed the OB entity alignment, binding, relation and hierarchy calculations in memory, checked their counts against the archived results, and performed counterfactual rescoring of selected structural changes. I also used the archived constraint-validation cache.

**No repository files were modified. No live model endpoint was called. No non-dev benchmark units, frozen held-out data or raw benchmark lakes were inspected.**

Consequently, physical-data claims below distinguish archived verification results from proposed future verification. I have not represented a proposed algorithm as having passed an actual downstream evaluation.

The OB archives record successful WitnessGraph-side DuckDB validation, with official SQL validation recorded as `SKIPPED` for all 18 builds. The archived official metric results remain available and were used.

## 1.1 Objective weighting matters enormously

The dev set contains eight BI-Bench, four FDA and six KramaBench units. Its effective Objective can be reconstructed as

\[
J=\frac13\sum_d\frac1{n_d}\sum_{u\in d}
\frac13\sum_{L\in\{S,M,O\}}
\frac{\sum_{m\in A_{u,L}}s_{u,m}}{|A_{u,L}|}.
\]

Here \(A_{u,L}\) is the set of applicable metrics for that unit and layer.

The marginal weight of an applicable metric is therefore

\[
w_{u,m}=\frac{1}{9n_d|A_{u,L}|}.
\]

Using the archived rounded metric values gives \(J=0.298581\), reproducing the reported `0.299`.

This weighting is critical. A single small unit can contribute more Objective gain than thousands of correctly recovered anchors in another unit.

## 1.2 Exact anatomy across all 11 metrics

The last column is the remaining Objective contribution if that individual metric were made perfect everywhere it applies, with every other score fixed. It is an architectural prioritization measure, not an attainable forecast.

| Layer | Metric | Score | Applicable units | Archived evidence across dev | Remaining Objective |
|---|---|---:|---:|---|---:|
| S | parse | .420 | 14 | 127/295 correct | .02878 |
| S | grain_lenient | .678 | 18 | 144 exact + 72 alternatives / 2,908 checked | .02539 |
| S | join_semantic_f1 | .505 | 18 | 108.75 effective hits / 295 predicted / 1,318,316 gold | .03689 |
| S | attr_semantics | .034 | 14 | Units 715/876, labels 0/93, NA 1/38,931 | .06523 |
| S | metrics | .055 | 14 | 11 matched / 95 predicted / 82 gold signatures | .04607 |
| M | column_binding | .411 | 18 | 904 / 6,460 / 56,191 | .07428 |
| M | concept_match | .492 | 18 | 133 / 315 / 282 | .06159 |
| M | conditional_mapping | .056 | 13 | 1 / 8 / 44 signatures | .08179 |
| O | relations | .207 | 18 | 47 / 187 / 263 entity pairs | .08965 |
| O | hierarchy | .000 | 17 | 0 / 51 / 79 closure edges | **.10648** |
| O | constraints | .253 | 18 | 1,648 / 1,759 / 26,259 anchors | **.08527** |

For the F1 rows, the three counts generally denote matched, predicted and gold. These pooled counts explain the underlying errors. The official aggregate scores use the macro weighting above.

The largest dev-only missing Objective components are:

- Hierarchy contributes **15.2%** of the remaining Objective.
- Relations, concept matching and column binding collectively contribute **32.2%**.
- Constraints contribute **12.2%**.
- Conditional mapping contributes **11.7%**.
- Attribute semantics contribute **9.3%**.

These percentages are independently computed on dev18. I did not inspect the OB-109 population to reproduce its percentages.

### The exceptionally large-unit effect

One KramaBench dev unit accounts for:

- 1,310,617 of 1,318,316 gold join keys.
- 52,973 of 56,191 gold entity bindings.
- 25,050 of 26,259 valid gold constraint anchors.
- 38,610 of 38,931 NA comparisons.
- All 715 correct unit comparisons.

Excluding that unit for diagnostic purposes, column binding is 893/4,139/3,218 and constraint matching is 218/308/1,209.

This is why the engineering plan needs both macro-weighted headroom and per-unit ablations.

---

# 2. Forensic diagnosis

## 2.1 O.hierarchy — Why exactly zero?

**The compiler already emits `extends`. The primary failures are concept alignment, insufficiently expressive hierarchy candidate generation, and semantic confusion between an entity and its associated roles.**

### What the snapshot actually contains

| Hierarchy mechanism | Observed result |
|---|---:|
| Native `ENTITY_SIGNATURE` evidence records | 41 |
| Generated abstract parents | 9 |
| Direct edges to those parents | 28 |
| Exported `GUARDED_SUBTYPE` children with `extends` | 16 |
| Selected OB PK inheritance edges | 0 |
| Total direct predicted edges | **44** |
| Total predicted transitive closure edges | **51** |
| Gold direct edges | 72 |
| Gold closure edges | 79 |
| Matched closure edges | **0** |

The predicted abstract hierarchy consists of 11 geographic-place edges, nine timed-occurrence edges and eight contactable-party edges.

All 16 guarded subtypes export inheritance. They come from just two OB units.

### How the scorer aligns these structures

Relevant code:

- `score/core.py:534–562` — `match_concepts`
- `score/layers.py:578–663` — `_transitive_closure`, `_align_abstract_concepts`
- `score/layers.py:809–822` — hierarchy scoring

Ordinary entity matching first assigns predicted concepts to gold concepts using Hungarian matching on column-anchor Jaccard similarity, with a minimum of 0.5.

The hierarchy scorer subsequently attempts to recover columnless abstract gold concepts using matched descendants. It requires sufficient descendant overlap, with a special allowance for matching names, and has a secondary case-insensitive exact-name fallback for eligible abstractions.

It then scores the directed transitive closure.

**There were zero successful abstract-concept alignments across the 18 units.**

The gold hierarchy decomposition explains the failure:

| Gold direct-edge shape | Count |
|---|---:|
| Column-anchored child → columnless parent | 44 |
| Columnless child → column-anchored parent | 23 |
| Both endpoints columnless | 5 |
| Both endpoints column-anchored | **0** |

Only 20 of the 44 anchored children currently align to an existing predicted entity.

Of the 28 edges with columnless children, 24 have children that are targets of conditional mappings.

This is an important finding for implementation prioritization. **Even perfect recovery of shared-PK inheritance between already anchored entities would fail to directly resolve the dominant dev18 hierarchy pattern.**

### Candidate-generation failure

`witnessgraph/candidates/hierarchy.py:33–99` implements `signature()` and `groups()`.

`signature()` chooses a single interpretation through an ordered `if/elif` chain. It considers contact information, geographical descriptions, catalog evidence, temporal activity, dated records and participant associations.

Consequences include:

- An event record containing geographical descriptors can receive a geographical interpretation.
- A transaction with contact details can be interpreted as a party.
- Temporal evidence competes with other roles instead of describing a distinct aspect of the entity.
- An entity with a valid semantic type can fail grouping because the evidence was expressed differently across sources.

The actual export in `compiler/semantic.py:717–726` creates the parent and calls `extend()` correctly.

### Guarded subtypes

`compiler/semantic.py:753–771` explicitly performs both operations:

```python
child, _ = entity(...)
child["extends"] = [parent["concept"]]
```

It then emits a conditional mapping.

The problem is that the ordinary `entity()` helper also produces a core object mapping. A consumer that does not apply the conditional extension could interpret that subtype across the whole parent population.

All 16 emitted subtype entities fail current ordinary concept alignment. Their unconditional mappings also contribute additional entity bindings.

The correct repair is a first-class guarded population with consistent semantics across the native graph, SQL source, object mapping and conditional export.

### Shared-PK inheritance

`candidates/topology.py:255–322` already contains `_inheritance_candidates()` and `_hierarchy()`.

The positive inheritance preference is deliberately restrictive. It requires declared PK-to-PK FK structure, an observed strict subset, unique child rows, suitable distinguishing payload, an acyclic structure and sufficiently strong sibling support.

- OB-dev18 has zero `entity_layout` slots.
- Burr-dev20 has 20 such slots, including four selected `PK_INHERITANCE` choices.
- OB contains 60 selected strict FK witnesses with `UU` cardinality.

Those 60 unique-to-unique references are candidate evidence only. A one-to-one relationship can equally represent an extension table, an optional role, a correspondence, a vertical partition or an unrelated entity.

### Quantified hierarchy opportunity

At current concept alignment, four gold abstract-parent groups already have at least two aligned direct children. Their group sizes are 7, 3, 2 and 2.

I simulated adding exactly those 14 correctly supported parent edges while retaining existing predictions and recomputing closure. The resulting diagnostic Objective increase is **+0.01133**.

After the optimistic identity/family reconstruction described below, the same diagnostic rises to approximately **+0.02025**, spanning seven parent groups.

These are oracle-assisted structural sensitivity calculations. The algorithm must independently discover and justify those types.

**Conclusion:** Build a semantic type lattice jointly with entity reconstruction and conditional role recovery. Expanding the existing single-signature vocabulary alone is unlikely to deliver a durable result.

---

## 2.2 O.constraints — What the current 0.253 really measures

The current implementation is exceptionally narrow in its emitted predicate language.

### Actual exported constraint inventory

Across all OB-dev18 ontology exports, I found **255 predicted `requires` clauses, all implementing enumerated domains**.

- 146 use simple enumeration syntax.
- 109 use an alternative typed enumeration rendering.
- Zero exported numeric comparisons.
- Zero exported numeric intervals.
- Zero exported format or regex predicates.
- Zero exported temporal validity predicates.

The native code supports a limited numeric comparison path. It simply did not produce usable numeric comparisons in these OB snapshots.

### Gold predicate families

There are 549 raw gold clauses. Six belong to entity-level constraints. The remaining 543 occur on 450 constrained ValueTypes.

Classifying those 450 ValueTypes by their predicate family gives:

| Predicate family | Gold constrained ValueTypes |
|---|---:|
| Positive/nonnegative numeric domains | 155 |
| Enumerated domains | 147 |
| Multiple numeric bounds | 89 |
| Format, regex, length, pattern | 50 |
| Temporal or step restrictions | 7 |
| Other numeric restrictions | 2 |
| **Total** | **450** |

The largest uncovered semantic family is therefore numeric domain semantics.

### Existing WitnessGraph behavior

Key implementation sites:

- `candidates/attributes.py:46–88` — `FieldFacts`
- `candidates/attributes.py:212–282` — `_declared`, `_observe`
- `induction/attributes.py:48–171` — `field_items`, `_decode`, `accepted`
- `induction/documents.py:506` — `check_constraint`
- `compiler/semantic.py:549–556` — `requires` compilation

The observation path admits low-cardinality text domains under fairly conservative full-instance conditions. It requires sufficient rows, a bounded number of observed values, no nulls and clean tokens.

The declaration path can recognize a simple comparison, but the representation has a single `compare` entry. Multiple independently observed bounds can conflict in the field metadata rather than form a conjunction.

**No OB-dev18 snapshot has native DDL evidence.** Thus, expanding the DDL parser alone has essentially no demonstrated direct OB opportunity here.

### What the compiler checks

`compiler/ob_checks.py:103–179,289–320` checks that:

- `requires` belongs to a ValueType.
- The expression references `value`.
- Trivial constraints are rejected.
- Inheritance is resolvable and acyclic.
- The predicate binds to mapped fields and evaluates to Boolean.
- Every non-null input satisfies the predicate, including inherited constraints.
- Positive and negative fixtures pass when fixtures are supplied.

The critical physical check counts rows for which the predicate `IS NOT TRUE`. It requires zero such rows.

This is a valuable safety property and should be retained.

### What the general scorer checks

`score/layers.py:209–278,309–447,837–855` collects inherited and directly bound ValueType constraints, rejects trivial ones and validates them through DuckDB where possible.

Its behavior includes bounded data loading, NA handling, alternative SQL casts, a tolerance of up to 1% violations, and syntax-based fallbacks where physical validation is unavailable.

The ultimate F1 is evaluated over constrained **column anchors**.

It does not establish semantic equivalence between the predicted and gold predicate.

This produces a revealing result:

| Gold predicate family beneath the 1,648 matched predicted anchors | Count |
|---|---:|
| Multiple numeric bounds | 1,450 |
| Enum | 178 |
| Positive/nonnegative | 10 |
| Format | 9 |
| Temporal/step | 1 |

Every prediction here is an enum. Only **178 of the 1,648 matched anchors** have a gold enum predicate.

The score substantially overstates the extent to which the current system has recovered equivalent domain semantics.

### Actual available headroom

There are 24,611 missed valid gold constraint anchors. Of those, **21,569 already have a predicted ValueType**.

Excluding the dominant large unit leaves 774 directly addressable missed anchors:

| Missing class on an existing predicted ValueType | Count |
|---|---:|
| Positive/nonnegative | 419 |
| Multiple numeric bounds | 166 |
| Format | 112 |
| Enum | 70 |
| Temporal/step | 6 |
| Other numeric | 1 |

Of these, 522 numeric-shaped misses already have a numeric predicted datatype.

This is useful architectural evidence. Most of M-B's work can proceed independently of entity reconstruction.

### What constitutes a genuinely useful constraint?

| Constraint | Appropriate semantic representation | Evidence required |
|---|---|---|
| Non-nullability | Requiredness or column contract | Declared requirement or explicitly scoped complete-instance observation |
| Nonnegative amount/count | Typed unary predicate | Independently established quantity semantics, including sign conventions |
| Bounded ratio | Typed interval | Known representation and scale |
| Numeric minimum/maximum | Domain rule or observed profile | Documented bounds or an independently justified domain |
| Integer-valued quantity | Typed integrality predicate | Exact conversion and semantic quantity type |
| Temporal validity | Temporal type contract | Defined calendar, precision and timezone |
| Format or regex | ValueType predicate | Authoritative grammar with separating examples |
| Cross-column ordering | Row-level assertion | Independently established endpoint roles and correct exceptions |
| Uniqueness | Key or FD contract | Full-instance verification with explicit null policy |
| Cardinality | Reference contract | Key and fanout witnesses |
| Enumerated vocabulary | Closed or observed domain | Distinction between authoritative and observed membership |

Observed extrema are useful for profiling and anomaly detection. They should never automatically become universal business bounds.

Similarly, plain `NOT NULL` belongs in the native requiredness representation. Both the WG checker and the general scorer reject trivial non-null `requires` as a domain constraint.

---

## 2.3 M.column_binding, M.concept_match and O.relations — The central structural failure

This is the strongest cross-layer improvement opportunity.

### Why column mapping is 0.862 while binding is 0.411

The pipeline currently produces:

| Stage | Evidence |
|---|---:|
| Gold-file coverage | 1,816/1,926 |
| Predicted/gold semantic datasets | 295/336 |
| Field-anchor recovery | 44,366/55,932 |
| Any column-to-concept mapping | 44,181/54,063 |
| Aligned entity concepts | 133/315/282 |
| Correct entity-specific bindings | 904/6,460/56,191 |

`compiler/ob.py:303–308` creates a ValueType and mapping for every emitted field.

`score/layers.py:747–756` treats any such mapping as useful column coverage. Entity binding applies a much stronger requirement:

\[
B_P=\{(a,\pi(c)): a\in A_P(c),\ c\text{ is an entity}\}.
\]

Here \(\pi\) is the Hungarian entity alignment, and \(A_P(c)\) is the set of mapped column anchors.

A ValueType mapping alone contributes no entity binding.

Furthermore, the scorer recursively attributes mapping expressions under an entity's top-level mapping to that entity. This makes overly broad ownership and incorrectly attributed link payloads particularly damaging.

Only 83 of the 133 aligned concepts also have matching identifier sets.

### Missing business identity — corrected diagnosis

The dev18 snapshot contains **32 `MISSING_BUSINESS_IDENTITY` losses**, compared with the broader count cited in the question.

| Native/entity stage | Count |
|---|---:|
| Native physical tables | 273 |
| Native entity views | 273 |
| Native entities without a selected key | 37 |
| Recovered using a projection key fallback | 5 |
| Remaining missing-business-identity losses | **32** |
| Keyless base datasets after physical member splitting | 36 |
| Of those, datasets with no anchor-bearing entity at all | 30 |

The complete ontology has 360 entity declarations:

- 315 anchor-bearing mapped entities.
- 36 keyless base entities.
- Nine abstract parents.

The exact compiler behavior is important. `compiler/semantic.py:558–587` still appends an `EntityType` when its key is missing. It returns without constructing the object mapping or `identify_by`.

Thus, the declaration exists in `ontology.yaml`, but the entity cannot participate in ordinary concept alignment.

Of the 32 native losses, **31 have only `UNRESOLVED` available in their identity domain**. One has six verified UCC alternatives.

This is overwhelmingly a candidate-space problem. An improved model ranker cannot choose an identity that was never generated.

### Where the 149 missing gold entities disappear

I partitioned the misses using successive anchor-coverage tests.

| Diagnostic category | Missing gold entities |
|---|---:|
| No source-file overlap | 14 |
| Less than half the fields present | 40 |
| Insufficient entity binding with keyless-base overlap | 29 |
| Other insufficient entity binding | 2 |
| Remaining concepts spanning multiple physical files | 27 |
| Best overlapping prediction owns too many columns | 33 |
| Mixed boundary mismatch | 2 |
| Eligible overlap lost in one-to-one assignment | 2 |
| **Total** | **149** |

These are ordered diagnostic categories. They identify likely interventions without asserting that each miss has a single cause.

The 55,287 missing entity-binding pairs break down as follows:

| First failure | All dev18 | Excluding dominant large unit |
|---|---:|---:|
| Source file absent | 2,841 | 149 |
| Field absent | 8,888 | 1,001 |
| Field present on keyless base without entity binding | 41,242 | 461 |
| Other ValueType-only binding | 3 | 3 |
| Bound field but entity fails alignment | 2,271 | 669 |
| Aligned entity with wrong owner | 42 | 42 |
| **Total** | **55,287** | **2,325** |

Of the 5,556 extra predicted binding pairs, **5,484 belong to unmatched predicted entities**.

That last result explains why increasing entity precision is as important as increasing entity recall.

### Entity bundles and projections

Relevant code includes:

- `candidates/bundles.py:42–155`
- `candidates/contracts.py:116–197`
- `compiler/semantic.py:74–95,276–317,641–715`

The compiler's `ProgramIndex.exact_projection()` deliberately requires complete evidence, determined bundle choices, correct FDs over the full relevant bag and no unresolved reference ownership.

The actual dev18 results are:

| Projection stage | Count |
|---|---:|
| Native `ENTITY_PROJECTION` views | 32 |
| Exported with `RENAMED` status | 32 |
| Consumed as the base identity or equivalent | 6 |
| Remaining distinct projections | 26 |
| Strong enough for endpoint publication and ownership transfer | **3** |

Twenty of the 32 have underdetermined bundle choices. Seventeen of the 26 distinct projections fail solely on indeterminacy.

Consequently, the compiler can emit a projected concept while retaining overlapping attributes on its base entity, withholding endpoint redirection, or withholding a semantic connection to the base.

A projection's `RENAMED` status therefore does not imply successful semantic decomposition.

All 23 Burr projections encounter structural loss under sample-only evidence.

### Family reconciliation

There are 24 native multi-member family slots. All 24 are underdetermined. Eight emitted families are physically split into separate datasets carrying `family_members` metadata.

An instructive dev example is `superstore`:

| Measure | Current output |
|---|---:|
| Correct physical joins | 8/8 |
| Entity matching | 3/12/8 |
| Column binding | 12/77/79 |
| Ontology relations | 0/12/11 |

Four member tables independently reproduce the same subject roles. Their line and order entities contain 8 and 6 anchors per member, while the gold concepts span 32 and 24 anchors across the family.

The individual shard-to-family overlap is only 0.25.

The physical table representation is reasonable. The semantic population has been fragmented.

A general solution should permit one logical subject type to have multiple independently verified physical mappings, retaining member provenance and namespace distinctions.

### Counterfactual rescoring of identity and family reconstruction

I performed three in-memory sensitivity experiments using the actual scorer's matching functions. I left physical joins unchanged and rescored concept matching, entity binding and relations.

| Counterfactual | Net matched entities | Net binding TPs | Net relation TPs | Objective Δ |
|---|---:|---:|---:|---:|
| Attach current field sets to keyless entity declarations, assuming a valid occurrence mapping | +19 | +42,441 | +7 | **+.01381** |
| Reconcile corresponding subjects across exported split families | +2 | +28 | +3 | **+.01364** |
| Both together | +22 | +42,481 | +10 | **+.02799** |

The combined sensitivity decomposes into:

- `concept_match` contributes +0.00863.
- `column_binding` contributes +0.01335.
- `relations` contributes +0.00600.

The family experiment reconciled corresponding role positions with compatible ordered identifiers, united anchor sets and redirected existing semantic edges. It did not establish that those identities are semantically equivalent.

The combined result also has substantial concentration:

| Sensitivity population | Reweighted Objective Δ |
|---|---:|
| All dev18 | +.02799 |
| Leave out the dominant large unit | +.02163 |
| Leave out the strongest family-reconciliation unit | +.01319 |
| Leave out both | +.00683 |

Some individual units regress in the optimistic experiment.

**I would budget +0.006–0.018 for a disciplined implementation of M-A.** The larger counterfactual demonstrates technical opportunity while exposing the risk of indiscriminate merging.

---

## 2.4 O.relations — Exact physical-to-semantic leakage

The relationship pipeline is substantially more complete than `0.207` implies.

### Native-to-export accounting

| Stage | Count |
|---|---:|
| Native relationship views | 197 |
| Strict FK witnesses | 160 |
| Partial-reference witnesses | 37 |
| Native relationship views exported as exact physical relationships | 197 |
| YAML physical relationships after expansion | 205 |
| Expanded file-level instances | 316 |
| Distinct scorer join keys | 295 |
| Physical relationship declarations yielding entity roles | 204 |
| Additional same-row/projection entity roles | 27 |
| Total ontology entity roles | 231 |
| Roles with executable link mappings | 172 |
| Roles without executable link mappings | **59** |

Every one of those 231 ontology roles has a verbalization. I found **zero fallback `link_N` names in the 205 physical YAML relationships**.

Improving the linguistic quality of role names still matters for T2 and Burr naming. Generic fallback naming does not explain these OB results.

### The link-binding failure

The key code is `compiler/semantic.py:589–615`, particularly `connect()`.

It appends the ontology relationship first. It then constructs the executable `link_mapping` only when the source has a mapping and the target key agrees with the destination identity.

Among the 204 physical-derived relationships:

- 157 have an executable link.
- 18 lack a source mapping.
- 29 reference a different target identifier.

All 29 target-key failures involve a genuinely different identifier set. None can be repaired by simply permuting column order.

These involve 17 distinct target-resolution problems.

Of the additional 27 same-row/projection roles, 15 have executable links and 12 do not.

### Why join F1 0.505 does not produce relation F1 0.505

`score/layers.py:777–807` scores an entity relation as an unordered pair of aligned entity concepts.

It collapses multiple roles between the same pair. Role names, direction, verbalization and multiplicity do not contribute to the main relation F1.

For the **122 matched physical join keys**, my crosswalk finds:

| Ontology outcome | Physical join keys |
|---|---:|
| Correct aligned entity pair | 47 |
| At least one entity endpoint unaligned | 73 |
| Aligned endpoints, incorrect relation pair | 1 |
| Logical layout lacking the required base entity | 1 |

Those 47 physical instances account for 45 distinct correct ontology pairs. Two further correct pairs arise from other semantic relationships.

Overall, the 216 missing gold relation pairs divide into:

| Missing relation category | Count |
|---|---:|
| One ordinary endpoint aligned | 98 |
| Neither ordinary endpoint aligned | 93 |
| Involves an unanchored endpoint | 8 |
| Both endpoints already aligned | **17** |

Of 140 extra predicted relation pairs, 135 have an unaligned endpoint.

All 47 correct existing ontology pairs have executable mappings.

Therefore, repairing the 59 missing executable links is important for semantic quality and downstream usability, but that repair by itself has limited direct relation-score impact.

Even adding every one of the 17 missing pairs with both endpoints currently aligned would yield approximately **+0.01358 Objective**, assuming perfect precision and unchanged existing predictions.

The largest leverage remains endpoint reconstruction.

### SAME_ROW_RELATION and association losses

All eight OB `SAME_ROW_RELATION` views carry `STRUCTURAL_LOSS`.

Seven nevertheless invoke the same-row compiler using `LOGICAL_ENDPOINTS` and produce semantic endpoint identities and links. One retains co-located role identities with less structure.

All 12 association views carry structural loss. Eleven select reification and one selects collapse. Their physical endpoint joins survive, while the independent semantic interpretation of the association is incomplete.

This is a case where the loss ledger should become more granular. A single structural-loss label conflates:

- Missing entity identity.
- Preserved physical join.
- Missing semantic participant path.
- Missing cardinality policy.
- A representation that is valid but unavailable in the target language.

### Multiplicity

Among the 47 matched ontology relation pairs, the scorer reports one exact multiplicity and 46 overly loose multiplicities.

This currently has no direct main relation F1 effect, but accurate multiplicity is highly important to analytical execution, particularly fanout prevention.

---

## 2.5 Burr-dev20 — Why relations lag classification and attributes

The archived mapping results admit the following exact reconstruction.

| Metric | Matched | Predicted | Gold | Macro F1 |
|---|---:|---:|---:|---:|
| Classes | 137 | 198 | 220 | .7965 |
| Relations | 127 | 374 | 284 | **.5703** |
| Attributes | 607 | 1,362 | 940 | .8389 |

The counts were reconstructed from both archived precision and recall denominators, with agreement in every unit.

There is a strong separation between the 16 micro scenarios and four real-world scenarios.

| Group | Class F1 | Relation F1 | Attribute F1 |
|---|---:|---:|---:|
| 16 micro scenarios | .8484 | .6250 | .9213 |
| 4 real-world scenarios | .5890 | .3515 | .5094 |

### The six failed micro relationship scenarios

| Dev unit | Structural diagnosis |
|---|---|
| `unit_004` | Six guarded constant-identity relationships are unavailable because fixed-IRI representation remains unverified |
| `unit_043` | A ternary association produces three hub spokes, while the intended mappings project three participant relationships |
| `unit_045` | A second logical subject on the same physical table is missing or attached to the wrong determinant |
| `unit_048` | Two roles on one row become hub-to-participant relationships instead of a relationship between the role endpoints |
| `unit_053` | An association with payload retains its class, but the participant-to-participant semantic path is missing |
| `unit_056` | A physical self-reference and a co-located role interpretation differ |

Seven non-empty micro relationship scenarios are perfect. Three empty/empty scenarios receive F1 of one. The remaining six score zero.

The last scenario illustrates an important scientific boundary. A legitimate physical FK should survive even if a particular benchmark mapping expresses the same information using a different topology.

### The real-world scenarios

| Dev unit | TP / predicted / gold | Relation F1 |
|---|---|---:|
| `unit_000` | 5 / 10 / 8 | .5556 |
| `unit_001` | 26 / 100 / 66 | .3133 |
| `unit_002` | 87 / 219 / 105 | .5370 |
| `unit_003` | 0 / 28 / 83 | .0000 |

I also compared the physical equality structures of the real-world dev gold and predictions.

| Relationship representation | Gold | Predicted |
|---|---:|---:|
| Direct, two-table equality | 142 | 308 |
| Self-reference equality | 1 | 5 |
| Multi-table path | 35 | 16 |
| No explicit join, unguarded | 56 | 28 |
| No explicit join, guarded | 28 | 0 |

Among 155 inferred, non-DDL direct/self-reference predictions on the real-world units, only three share a normalized equality signature with any gold relationship.

This is a structural diagnostic, not a replacement Burr matching calculation.

The native evidence shows that these inferred relationships rely on `IND` and `KEY_FREQ` evidence with sample-level `SUPPORTED` status.

The danger is clear. Two independently generated integer identifiers can have near-perfect inclusion on a sample without identifying the same subject population.

At the same time, a no-FK micro scenario is correctly solved by inferred relationships. Removing inference wholesale would introduce a regression.

### Native projection accounting

- 350 native relationship views.
- 349 retain their joins while losing target-side cardinality policy.
- One has an unsupported guard.
- 59 associations, including 18 compiled collapse representations and 41 reified structural losses.
- Six same-row relationship views.
- All 23 entity projections fail full confirmation or target representation.

### Name-based performance

Name-based macro F1 decomposes approximately into:

| Category | Name F1 |
|---|---:|
| Classes | .6968 |
| Relations | .1500 |
| Attributes | .6134 |

All 17 units containing gold relationships have zero name-based relation F1. The three empty cases account for the aggregate .1500.

Grounded role verbalization and naming deserve continued investment, but the much larger mapping problem concerns relational identity and representation.

---

## 2.6 S.attr_semantics — Why labels and NA recovery are almost absent

The dev-only results are particularly revealing.

| Metadata | Native `FIELD_SEMANTICS` declarations | Expanded predicted anchors | Scored agreement |
|---|---:|---:|---:|
| Units | 63 | 3,626 | 715/876 |
| Value labels | 5 | 26 | **0/93** |
| NA values | 502 | 371 | **1/38,931** |

None of the five native value-label declarations overlaps a scored gold label location.

The system nevertheless has an emitted valid enum on **53 of the 93 scored codebook locations**.

This demonstrates a large distinction between discovering a domain and discovering its meaning.

### Codebook bottlenecks

The current paths in `candidates/attributes.py` include `_domain_code()`, `_book()`, `observe_attributes()` and `linked_facts()`.

`induction/attributes.py:_decode()` requires exact code coverage, distinct nontrivial descriptions, fairly restrictive Boolean semantics, and narrow abbreviation compatibility.

The native archive contains 235 `COLUMN_ITEMS` evidence records. All 235 contain enum information. Only 33 also contain code candidates.

The general improvements are:

- Establish domain identity independently of short-code spelling.
- Discover decoding functions through verified lookup mappings.
- Extract typed code definitions from documentation.
- Learn population-specific synonyms only when source evidence supports equivalence.
- Preserve legitimate distinct codes with identical natural-language descriptions.

### Missingness

`candidates/measures.py:numeric_marker()` and `candidates/attributes.py:ground_numeric_attributes()` are narrow in their treatment of documented numeric markers.

The current implementation distinguishes suspected sentinels from confirmed exclusions, which is correct. Its recognition and grounding coverage are insufficient, particularly across multi-member families and positive or formatted numeric sentinels.

The archive has 77 scored NA locations with some predicted NA metadata, but only one complete agreement.

The general scorer in `core.py:521–531` requires complete normalized coverage of the gold NA set and applies an anti-bloat cap.

Separately, `core.py:490–518` checks that value-label keys and descriptions satisfy coverage and nontriviality conditions. It does not reliably establish that each predicted description conveys the correct meaning.

Accordingly, v1.6 must independently establish decoder semantics and avoid inventing descriptions merely to cover an enum.

---

## 2.7 S.metrics — Why 0.055 despite many analytical expressions

### Actual metric inventory

| Aggregate | Raw gold formulas | Raw predicted formulas |
|---|---:|---:|
| SUM | 39 | 90 |
| COUNT | 36 | 13 |
| AVG | 11 | 47 |
| **Total** | **86** | **150** |

Fourteen gold formulas use distinctness and 18 contain conditional logic. The predictions contain one distinct aggregate and no conditional metric formulas.

After scorer extraction and deduplication:

- 82 gold signatures.
- 142 predicted signatures.
- 95 predictions on metric-applicable units.
- 11 matched signatures.

The current pipeline disproportionately emits simple SUM and AVG formulas and has weak coverage of entity counts, participant counts, conditioned populations and composed expressions.

### Exact scorer behavior

`score/layers.py:148–157,680–687` constructs metric signatures from:

1. Resolved physical field-anchor sets.
2. Recognized aggregate operator sets.

A match requires identical reference sets and compatible aggregate sets, including a permissive empty-operator case.

The scorer does not independently establish:

- Expression equivalence.
- Correct grain.
- Correct filter.
- Correct use of `DISTINCT`.
- Correct ratio semantics.
- Correct unit conversion.
- Correct null policy.
- Correct aggregation after a join.

A concrete dev example demonstrates this limitation. A gold distinct-count business metric receives a match against a predicted row count over the same field. The formulas have materially different semantics when rows repeat.

### Where the 71 misses occur

| Diagnostic | Missed signatures |
|---|---:|
| All references available, no corresponding predicted reference set | 48 |
| Same reference set, wrong aggregate | 2 |
| Case-only reference discrepancy | 2 |
| Required field unavailable | 16 |
| Required file unavailable | 3 |
| **Total** | **71** |

Fifty missed signatures are therefore immediately addressable at the representation level.

Perfectly appending those 50 signatures would produce approximately **+0.02572 Objective** under a fixed-existing-prediction calculation.

That is an optimistic oracle scenario.

I also simulated adding count signatures on every available single-key dataset. It introduces 132 additional signatures, recovers just 12 misses and adds only **+0.00272 Objective** overall, with multiple individual regressions.

There is little reason to pursue indiscriminate aggregate generation.

### Current analytical contract gap

`candidates/contracts.py:Programs.analytics()` produces a substantial analytical program inventory. The archive contains 780 generic expression roots:

- 224 filters.
- 224 ratios.
- 166 grouping expressions.
- 166 windows.

These include parameterized or policy-dependent templates. Their presence does not establish a particular published business metric.

`compiler/semantic.py:897–954` instead publishes a limited set of independently discovered numeric measures, including a cap of four primary aggregates, restricted count generation, exclusion of identifier/join columns, and a timed-occurrence requirement for the count path.

### Document contracts

The archive contains 26 `DocClauseToAST` tasks and three accepted `document_contract` views, all from one unit:

- One row-level formula projection.
- Two filter/flag conditions.

All three were selected `ON` with underdetermined program choices. Their evidence is observational. All three terminate in `UNSUPPORTED_VIEW_KIND` in the OB projection.

The immediate direct metric opportunity is **zero independently verified aggregate contracts**.

The projection could become a reusable derived field. The filters could become guarded semantic roles or documented analytical filters if their scope and roles are established. None should automatically become a universal constraint.

Blind compilation of the three existing documents is therefore unlikely to materially lift Objective.

A real upgrade requires a typed, independently verified document-to-contract lowering path.

---

## 2.8 M.conditional_mapping — Underexpressive generation and semantic ambiguity

The raw gold contains 71 entries, of which 70 are nontrivial.

| Gold condition form | Count |
|---|---:|
| Equality | 47 |
| IS tests | 10 |
| Inequality | 6 |
| Membership | 5 |
| Non-equality | 2 |

The target distribution is:

- 34 subtype targets.
- 32 attribute or relationship targets.
- Four other targets.

After deduplication there are 44 signatures.

WG currently emits 22 nontrivial conditional entries consisting of 16 guarded subtypes and six guarded constants. Four additional native constants encounter `COMPOSITE_CONDITIONAL_ROLE`.

The 22 emitted entries collapse to nine predicted signatures, eight on applicable units. Only one matches.

### A particularly important semantic discrepancy

The matched dev example predicts different guarded entity populations. The gold describes a common measurement column with different meanings under different discriminator values.

Both reference the same discriminator and subject identifier. This is sufficient for the scorer's anchor-overlap criterion.

`score/layers.py:758–775` uses one-to-one assignment with Jaccard overlap of the total anchor sets and requires guard-anchor overlap when both guard sets are nonempty.

It does not establish correct guard literal, polarity, target or dimensional interpretation.

That sole hit should therefore not be treated as validated conditional semantics.

### Candidate generation

The current chain includes:

- `candidates/topology.py:338–539` — discriminator and branch discovery.
- `candidates/contracts.py:97` — `Programs.branch`.
- `runtime/gates.py:24,175` — scalar guard extraction and verification.
- `compiler/semantic.py:111–178,730–771` — supported guard representation and export.

Its operative guard language is largely scalar equality.

There are 79 native guard slots. Sixty-nine select unconditional behavior. The ten nontrivial selected choices are underdetermined.

Of the 44 gold signatures, 15 have all their extracted references currently available. Fourteen of those are missed.

**None of these 14 fully reference-available misses has its guard anchored by the current native `DOMAIN` evidence.**

This is another clear candidate-generation bottleneck.

---

## 2.9 S.parse — Structural recovery is the principal problem

The general scorer in `score/parsecheck.py:41–91,149–227` matches a predicted dataset against the same physical file set and examines its loaded table profile.

Success requires equal row counts and at least 90% recovery of the normalized gold column-value multisets, subject to the scorer's profiling limits and exclusions.

It does not verify complete row-wise correspondence.

### Exact failure decomposition

| Outcome | CSV | XLSX | JSON | Other | Total |
|---|---:|---:|---:|---:|---:|
| Correct | 121 | 5 | 1 | 0 | 127 |
| Correct rows, different column values | 62 | 7 | 0 | 0 | 69 |
| Wrong row count | 34 | 23 | 0 | 0 | 57 |
| Different file grouping | 18 | 0 | 0 | 0 | 18 |
| Missing input representation | 7 | 0 | 0 | 17 | 24 |
| **Total scored** | **242** | **35** | **1** | **17** | **295** |

There are zero `pred_unloadable` cases among these comparisons. Three additional gold-unloadable cases are excluded.

The distribution by benchmark is 109/153 correct on BI-Bench and 18/142 on KramaBench. FDA has no applicable parse comparisons.

### What explains the failures?

Of the 69 same-row-count failures, 59 have gold expressions involving casts, replacements or date interpretation.

Of the 57 row-count failures, 47 involve reshaping, filtering, grouping or distinctness operations. Thirty-two have pivot/unpivot, unnest or union-style cues.

These are associations with transformation classes. They do not prove that every gold transformation is independently inferable from the input.

The seven absent CSV cases carry `EMPTY_NO_HEADER` projection reasons. Other missing input representations include textual tables, fixed-width formats and specialized structured formats.

### Implementation bottlenecks

Relevant files and functions:

- `recovery/detect.py:119,220,333` — `compose_header`, `detect_blocks`, `probe`
- `recovery/delimited.py:303,396` — `_strict`, `read_delimited`
- `recovery/xlsx.py:68,164` — `_sheet`, `read_xlsx`
- `recovery/datatypes.py:45,89` — `infer_text`, `csv_types`
- `recovery/layouts.py:56,140` — `unpivot_candidates`, `unpivot_group`
- `recovery/folding.py:258` — `compile_physical_family`
- `recovery/json_records.py:77` — `record_array`
- `compiler/ob.py:73–170,210–260` — `_parse`, `_dataset`, `OBCompiler.project`

The reader already supports significant physical complexity. However:

- CSV compilation often preserves lexical text and blanks, while useful logical values require typed normalization.
- XLSX block recovery does not completely describe logical record populations.
- Six of 11 native period-unpivot views retain an expansion plan without a compiled logical dataset.
- JSON record recovery exists, while the OB compiler currently admits dictionary-style JSON layouts.

JSON is a genuine general compiler capability gap. The dev evidence is only one successful scored JSON comparison, so I would assign it low near-term Objective priority.

---

## 2.10 S.grain_lenient and S.join_semantic_f1

### Grain

The archived grain evaluation contains:

- 144 exact matches.
- 72 verified alternative keys.
- 114 instances with a different proposed key, including one unchecked instance.
- 2,651 instances with no proposed grain.

Among the 2,651 missing proposals:

| Cause | Count |
|---|---:|
| File unavailable | 164 |
| Required field unavailable | 2,378 |
| Required fields present within current width | 103 |
| Required fields present beyond width three | 6 |

A major new observation is that **1,512 missing-grain cases have only a file or row coordinate absent from the proposed field set**.

This includes repeated-file provenance and source-record positions.

Ideal recovery of those existing coordinate-dependent grains carries approximately +0.00589 Objective.

The source locator must be a verified record coordinate, preserving file, sheet, block and record position as required. A physical occurrence identifier must never be silently promoted into a stable business identity.

### Join discovery

The semantic scorer applies cardinality and join-type weights to matched physical join keys.

Of 122 ordinary exact-key physical hits:

- 108 have exact cardinality.
- 13 are too tight.
- One is too loose.

The effective weighted hit count is 108.75.

Correcting cardinality on the existing matched keys has approximately **+0.00213 Objective** potential.

Current widths and discovery are also worth reviewing:

- `candidates/keys.py:159` — `discover_keys`
- `candidates/joins.py:86,584,893` — `measure`, `discover_joins`, `_shadow`

The existing width-four shadow diagnostic already identifies four minimal-key candidates. Its tested reference directions have only approximately 3–5.5% source-row coverage.

These are reasons to test both directions, candidate scope and fanout. They do not support enabling every width-four reference.

The broader structural opportunity is recovering the correct logical dataset and grain before extending the combinatorial key search.

---

# 3. Proposed v1.6 scientific architecture

## 3.1 Shared foundation — Separate proposal, observation and publication

I recommend introducing a common publication policy for all five modules.

The existing solver already provides most of the required machinery:

- `witnessgraph/ir.py` — `Expr`, `View`, `Evidence`, `DecisionSlot`
- `candidates/topology.py:54–102` — `Pool.add`, `Pool.obligation`
- `solver/factors.py:27–64` — lexicographic score and evidence deduplication
- `solver/cegis.py:49–151` — `WitnessCEGIS`
- `verify/conflicts.py:24–56` — counterexamples and support minimization
- `runtime/gates.py` — native and projection gates

The current objective is lexicographic:

\[
\operatorname{score}(h)=(D_h,I_h,S_h,-L_h,U_h,\operatorname{MDL}_h).
\]

Preserve this structure.

For each semantic proposition \(q\), define a publication certificate:

\[
\operatorname{Publish}(q)=
G(q)\land V(q)\land B(q)\land C(q).
\]

- \(G(q)\) establishes semantic grounding through declarations, documentation or independently justified domain knowledge.
- \(V(q)\) establishes the required physical or logical verification over the proposition's scope.
- \(B(q)\) establishes that the relevant meaning is identified across admissible alternatives.
- \(C(q)\) establishes faithful target representation.

The current backbone calculation already performs reverse solves over the first four score components. Extend it from individual slot equality to semantic invariance.

For the optimal evidence-equivalent set

\[
\mathcal H^*=\{h: \operatorname{score}_{1:4}(h)=s^*\},
\]

a proposition is identified when

\[
\forall h\in\mathcal H^*,\quad q(h)=1.
\]

This can be tested by solving the reverse problem with \(\neg q\).

This matters when two different decompositions imply the same valid ownership or relationship. The current individual slot can be underdetermined even though the exported semantic proposition is invariant.

### CEGIS behavior

A violating witness with minimized support \(W\) produces the exclusion:

\[
\bigvee_{(x_i=v_i)\in W}x_i\ne v_i.
\]

Reuse the existing conflict machinery.

One important implementation distinction is that `WitnessCEGIS.verified()` currently treats `PASS`, `OBSERVED` and `UNOBSERVABLE` as non-separating outcomes. This is reasonable for search feasibility.

Publication should separately require the appropriate evidence level. `UNOBSERVABLE` must never be upgraded to a verified assertion.

Use three publication levels:

1. **Certified semantic contract** — eligible for executable downstream use.
2. **Snapshot-scoped observation** — available for inspection and explicitly scoped analysis.
3. **Unresolved hypothesis** — retained in native IR for subsequent discrimination.

This shared policy should precede the individual modules.

---

# 4. M-A — Identity, entity decomposition and relational role reconstruction

**Priority: P0/P1. Highest cross-layer leverage.**

## 4.1 First-principles mechanism

Represent a relational source \(R\) using separate variables for:

- Physical occurrence key \(K_R^o\).
- Business subject key \(K_R^s\).
- Subject namespace \(N_R\).
- Projected entities \(E_{R,i}\).
- Attribute ownership \(O(a)\).
- Reference resolution \(T(r)\).
- Logical type sharing across source members.

The fundamental invariants are:

\[
K_R^o\rightarrow R
\]

and, for repeated subject projections,

\[
K_i\rightarrow A_i.
\]

A business entity may repeat over the physical occurrence grain. A physical row identifier establishes occurrence uniqueness without automatically establishing business identity.

### A1. Evidence-directed minimal-key discovery

For two distinct occurrences \(r,s\), define

\[
D(r,s)=\{a:r[a]\ne s[a]\}.
\]

A unique key must satisfy

\[
K\cap D(r,s)\ne\emptyset
\]

for every distinguishable row pair, with separate non-null obligations.

Use counterexample-guided minimal hitting-set enumeration:

1. Propose a small key from independently supported identifier and role candidates.
2. Execute a collision check.
3. Add the violating pair's difference-set constraint.
4. Minimize and repeat.
5. Stop at the search budget, retaining unresolved status if necessary.

This permits widening beyond three columns selectively.

Perfectly duplicate physical rows require occurrence provenance. They must remain distinct unless an independently authorized deduplication policy exists.

### A2. Joint entity decomposition

For a proposed projection \(E_i=(K_i,A_i)\), calculate exact FD violations:

\[
v_i=
\sum_k
\left(
|\{a:(k,a)\in\pi_{K_i,A_i}R\}|-1
\right).
\]

Use typed, explicit null semantics and an independent check of key completeness.

Jointly optimize the selected projections, ownership assignments and reference paths.

Require:

- Zero applicable FD counterexamples.
- Evidence for the role and determinant.
- No unresolved attribute ownership conflicts.
- Lossless reconstruction of the source bag through an explicit occurrence-to-subject map.
- Preservation of every original payload and source occurrence.

Use existing `joint_mdl()` only after evidence and loss constraints are satisfied.

This should recover cases where `entity_bundle` choices differ syntactically while agreeing on a safe projected relationship.

### A3. Cross-member semantic reconciliation

Introduce a logical type variable shared across compatible member mappings.

A common semantic type requires:

- Compatible role and attribute semantics.
- Compatible datatype, unit and missingness contracts.
- Compatible subject-identifier roles.
- Verified mapping preservation.

Where identifier namespaces are local, retain the namespace:

\[
\operatorname{id}(r)=(N_{\text{member}},K^s(r)).
\]

Where a global identifier is independently established, permit a shared namespace.

This supports a unified conceptual population without collapsing distinct local subjects.

### A4. Alternate-key reference resolution

Given a relationship into candidate key \(U\) of a destination whose canonical identity is \(K\):

\[
R.F \rightarrow T.U,\qquad T.U\rightarrow T.K,
\]

verify the right-hand lookup as functional and scope-correct.

Compile a key-translation expression or a verified intermediate lookup to obtain the destination's actual identity.

Require a match-bag witness:

\[
\operatorname{Bag}(J_{\text{native}})
=
\operatorname{Bag}(J_{\text{compiled}}).
\]

This directly addresses the 29 target-identifier mismatches and prevents silently identifying an entity through the wrong namespace.

### A5. Association and same-row roles

Represent an association using its incidence structure:

\[
A(o,k_1,\ldots,k_m,p),
\]

where \(o\) is the association occurrence and \(p\) contains payload.

A binary participant relationship may be compiled as the explicit existential projection

\[
R_{ij}(x,y)=
\exists o,\mathbf k_{\setminus i,j},p\;
A(o,\ldots,x,\ldots,y,\ldots,p).
\]

Require independent evidence that this particular projected relationship is meaningful.

Retain the original association whenever payload, participant context or occurrence multiplicity matters.

This avoids creating false independent binary facts from an n-ary event.

## 4.2 Exact code footprint

| File | Functions to extend |
|---|---|
| `candidates/keys.py` | `discover_keys`, `logical_roles`, `logical_subject` |
| `candidates/bundles.py` | `_projections`, `discover_bundles`, `joint_projections` |
| `candidates/joins.py` | `measure`, `_proposals`, `discover_joins`, `_shadow`, `_endpoints`, `discover_logical` |
| `candidates/topology.py` | `_identity`, `_link`, `_bridge`, `_structures`, `_alignments`, `generate` |
| `candidates/contracts.py` | `Programs.entity`, `bundle`, `endpoints`, `join`, `links` |
| `solver/backbone.py` | `reverse_solve`, `backbone`, plus proposition-level verification |
| `compiler/semantic.py` | `ProgramIndex.physical_grain`, `exact_projection`, `_projections`, `_Endpoints`, `member_partitions`, `ob_views`, `burr_views` |
| `compiler/burr.py` | `class_map`, `bridge`, `_endpoints`, `normalize` |
| `compiler/ob_checks.py` | `check_execution`, `check_multiset` |

I would add `candidates/identity.py` for occurrence/subject reconciliation and `verify/decomposition.py` for independent bag and endpoint verification.

## 4.3 Headroom and safety

**OB estimated +0.006–0.018. Burr estimated +0.000–0.020.**

The principal OB evidence is the +0.02799 optimistic sensitivity plus the observed projection and endpoint deficits.

For Burr, recovering a single relationship in a previously zero-scoring unit while retaining two existing false positives can yield relationship F1 of 0.5 for that unit. Its contribution to overall mapping macro is:

\[
\frac{0.5}{20\cdot3}=0.00833.
\]

Three correct participant paths added alongside three retained spokes could yield approximately +0.0111 overall for that unit's change, assuming the corresponding gold structure and unchanged other categories.

For downstream safety, require bidirectional bag equivalence, verified reference fanout and namespace preservation. Sample-only references remain suggestions unless independently established.

---

# 5. M-B — Typed domain contracts, codebooks and missingness

**Priority: P1. Best independently scalable opportunity.**

## 5.1 First-principles mechanism

Introduce a typed domain object

\[
\mathcal D=(\tau,U,\sigma,N,V,P,E),
\]

where:

- \(\tau\) is the physical and logical datatype.
- \(U\) is the unit dimension.
- \(\sigma\) is the representation scale.
- \(N\) defines null and missingness semantics.
- \(V\) defines an optional vocabulary or decoder.
- \(P\) is a conjunction of typed domain predicates.
- \(E\) provides the provenance and scope of each claim.

### B1. Predicate algebra

Support a bounded typed grammar containing:

- Lower and upper bounds with exact open/closed endpoints.
- Integrality and granularity.
- Finite domains.
- Authoritative format grammars.
- Valid temporal values.
- Independently grounded cross-column relations.

Combine compatible predicates through intersection:

\[
D(P_1\land P_2)=D(P_1)\cap D(P_2).
\]

An empty intersection generates a conflict witness. A redundant bound can be removed through logical implication.

This eliminates the current single-comparison metadata bottleneck.

### B2. Grounding and counterexample verification

Each candidate predicate requires an independent origin such as:

- A schema declaration.
- A directly bound documented rule.
- A verified semantic type with a valid domain law.
- An authoritative vocabulary.

The complete-instance check requires

\[
\sum_{x\in S\setminus N}
\mathbf1[P(x)\text{ is not true}]=0.
\]

Also require nonempty applicable support and positive/negative separating fixtures.

Examples of useful negative fixtures include an excluded domain member, a bound violation, a representation-scale error or an invalid temporal value.

Observed-only rules remain scope-limited profiles. They cannot become automatic filtering policies.

### B3. Codebook reconstruction

Given a code field \(c\) and possible description field \(d\), establish a decoding function

\[
f:V_c\rightarrow V_d.
\]

Verify:

- The correct semantic scope.
- Code-to-description functionality.
- Observed code coverage.
- Consistency across independently verified lookup routes.
- No conflict between a decoded valid value and a missing sentinel.

Allow a partial verified decoder when coverage is incomplete. Preserve unresolved codes explicitly.

Documentation-derived mappings must provide source spans and exact token grounding.

### B4. Missingness and units

Represent missingness as a typed classification:

\[
m(x,\text{context})\in
\{\text{observed},\text{missing},\text{not applicable},
\text{withheld},\text{invalid},\text{unknown}\}.
\]

Allow a numeric sentinel only when independently grounded.

Preserve lexical input and the normalized interpretation separately. Require every metric using the normalized field to consume the same missingness policy.

For units, store scale, dimensions and dynamic unit-column dependencies explicitly. Permit arithmetic only between compatible quantities.

### B5. Target-specific lowering

- Unary certified predicates can become OB ValueType `requires`.
- Genuine requiredness remains a field or native domain contract.
- Uniqueness remains a physical-key assertion.
- Temporal ordering and cross-field invariants become scoped row assertions in native IR.
- Cardinality remains a relation contract.
- Unsupported cross-field target syntax remains explicitly represented as a projection limitation.

## 5.2 Exact code footprint

| File | Functions to extend |
|---|---|
| `candidates/attributes.py` | `FieldFacts.add`, `_declared`, `_observe`, `_numeric_definitions`, `ground_numeric_attributes`, `_book`, `linked_facts` |
| `candidates/measures.py` | `numeric_marker`, `numeric_value` |
| `induction/attributes.py` | `field_items`, `_decode`, `accepted` |
| `induction/documents.py` | `check_constraint` |
| `induction/enrichment.py` | `Enrichment.extend` |
| `compiler/semantic.py` | `_enum_clause`, field-contract section of `ob_views` |
| `compiler/ob_checks.py` | `check_documents`, `_check_requires`, `check_execution` |
| `runtime/typecheck.py` | `typecheck` |

Add `candidates/domains.py` for the predicate algebra and `verify/domains.py` for physical replay, fixtures and implication checking.

Use structured atoms and expression nodes in the existing IR. Do not allow unconstrained model-generated SQL.

## 5.3 Quantified headroom

For sensitivity analysis, let an existing unit have \(T,P,G\) constraint counts and \(H\) missed anchors already represented by predicted ValueTypes.

Recovering fraction \(r\) with expected gold-anchor overlap \(p\) produces the planning approximation

\[
\Delta J=
\sum_u w_u
\left[
\frac{2(T_u+rH_u)}
{P_u+G_u+rH_u/p}
-
\frac{2T_u}{P_u+G_u}
\right].
\]

Using the actual dev denominators:

| Fraction of the 21,569 addressable misses recovered | Assumed anchor overlap | Modeled Objective Δ |
|---|---:|---:|
| 5% | 70% | +.00579 |
| 10% | 70% | +.01103 |
| 20% | 70% | +.02019 |
| Perfect oracle recovery | 100% | +.07512 |

Considering only numeric misses on numeric predicted fields, the 10% scenario contributes approximately +0.00671.

The 70% is an assumption about overlap with the incomplete benchmark annotation. It is **not** permission for 30% semantically incorrect constraints.

Separately, perfect decoding of the already-enumerated scored label locations has approximately +0.01983 Objective potential. This requires independent evidence of the actual code meanings.

**Recommended budget: +0.006–0.016 OB**, with minimal direct Burr mapping change.

M-B has a particularly strong downstream value proposition. Correct scale, decoding, missingness and legal domains can prevent incorrect filtering, aggregation and interpretation. Each executable rule must remain grounded and scope-correct.

---

# 6. M-C — Semantic subtype lattice and conditional role induction

**Priority: P2, following M-A and the domain representation of M-B.**

## 6.1 First-principles mechanism

Represent a type \(C\) through an explicit population and a set of independently established semantic properties:

\[
C=(X_C,\Phi_C,\eta_C),
\]

where \(X_C\) is the entity population, \(\Phi_C\) its semantic characterization and \(\eta_C\) its identity semantics.

Introduce three independent inheritance mechanisms.

### C1. Guarded specialization

A subtype has population

\[
X_{C_g}=\{x\in X_C:g(x)=\mathrm{TRUE}\}.
\]

Require:

- A typed guard and explicit SQL three-valued semantics.
- A valid parent identity.
- A justified subtype interpretation.
- Nonempty support.
- Exact equivalence between the native filtered population and the compiled mapping.

Then:

\[
C_g\sqsubseteq C.
\]

A categorical discriminator can also introduce a different attribute role, unit interpretation, relationship target or status. These alternatives must compete in the factor graph.

A discriminator is insufficient by itself to force an ontological subtype.

### C2. Shared-identity specialization

For child \(C\) and parent \(P\), establish an injective identity map

\[
f:K_C\hookrightarrow K_P.
\]

Require:

\[
\pi_{K_C}(C)\subseteq\pi_{K_P}(P)
\]

with appropriate namespace compatibility, evidence of identity continuity and independently supported specialization semantics.

Explicitly compare competing explanations:

- Shared entity split over tables.
- Optional extension.
- Subtype.
- Separate entity under a one-to-one relationship.

If the available evidence does not discriminate among them, retain the observed reference and abstain from inheritance.

### C3. Abstract type induction from role structure

Replace exclusive signature classification with independently witnessed semantic predicates.

For each entity, maintain a set of grounded features such as:

- Identity-bearing occurrence.
- Temporal participation.
- Directed participant role.
- Quantitative observation.
- Spatial object semantics.
- Authorship or issuance.
- Reified association.

Apply formal concept analysis over the entity-to-feature incidence relation.

For a feature set \(F\),

\[
\operatorname{extent}(F)=\{e:F\subseteq\Phi_e\},
\]

\[
\operatorname{closure}(F)=
\bigcap_{e\in\operatorname{extent}(F)}\Phi_e.
\]

Generate closed common descriptions with independently meaningful semantic interpretations. Use MDL to control unnecessary abstraction and require supporting evidence for the parent semantics.

Multiple inheritance is permissible where genuinely justified. Use transitive reduction for direct-edge publication and maintain acyclicity.

This mechanism allows an entity to participate in several compatible semantic classifications.

### C4. General guard AST and conditional targets

Extend the shared guard language with typed:

- Equality and inequality.
- Membership.
- Null and presence tests.
- Ordered intervals.
- Bounded Boolean conjunction.
- Explicit unknown handling.

Represent independently the guard, subject identity, target role, payload and population scope.

For a claimed disjoint classification require

\[
\forall i\ne j,\quad X_{g_i}\cap X_{g_j}=\emptyset.
\]

Require coverage only when semantic evidence establishes exhaustiveness.

Compile guarded membership through a filtered source or equivalent target representation. Avoid unconditional subtype object mappings that broaden the population.

When the target cannot safely represent a composite conditional relationship, retain the original native contract with explicit loss reporting.

## 6.2 Exact code footprint

| File | Functions to extend |
|---|---|
| `candidates/hierarchy.py` | `signature`, `groups`, `extend` |
| `candidates/topology.py` | `_inheritance_candidates`, `_hierarchy`, `discriminators`, `_presence`, `_branches`, `_guard_candidates`, `discover_guards`, `boolean_families` |
| `candidates/contracts.py` | `Programs.branch`, `entity`, `links` |
| `induction/enrichment.py` | `_hierarchies`, `extend` |
| `runtime/gates.py` | `guard_term`, `Gates.G4`, `Gates.G6` |
| `runtime/typecheck.py` | `typecheck` |
| `compiler/semantic.py` | `ProgramIndex.guard`, `supported_guard`, `guard_payload`, `ob_views.guarded`, `ob_views.connect`, `burr_views` |
| `compiler/ob_checks.py` | `check_documents`, `check_execution` |
| `compiler/burr.py` | `static_iri_probe`, `normalize`, `class_map`, `bridge` |

Add `candidates/types.py` and `verify/populations.py`.

## 6.3 Headroom and safety

The immediate structural opportunities are:

- 14 direct abstract-parent edges in four structurally matchable groups.
- Approximately +0.01133 Objective under perfect reconstruction of those groups.
- Approximately +0.02025 after the optimistic M-A alignment scenario.
- Fourteen missed conditional signatures with all reference fields currently present.
- Four unsupported composite conditional roles.
- Six guarded constant relationships in one Burr micro scenario.

For conditional mapping, an illustrative independent-recovery sensitivity with additional incorrect benchmark matches proportional to a 70% anchor-overlap assumption gives:

| Recovery of 14 currently reference-available misses | Approximate Objective Δ |
|---|---:|
| 5% | +.00221 |
| 10% | +.00437 |
| 20% | +.00853 |

There is also real regression risk. Losing the single existing conditional hit would cost approximately **0.00617 Objective**. Its semantics are already questionable, so the successor must recover independently justified conditional interpretations.

For Burr constant identities, `compiler/burr.py:283` already defines a rigorous `static_iri_probe()` covering JSON, D2RQ, RDF identity, distinguishability and guard truth tables. Retain that requirement. A successful serialization alone is insufficient.

**Recommended budget: +0.003–0.012 OB and +0.000–0.008 Burr.**

The downstream guarantee comes from explicit population containment, identity continuity, target equivalence and conservative treatment of unresolved roles. A new parent cannot automatically inject joins or filters into existing execution plans.

---

# 7. M-D — Logical table reconstruction and lossless provenance

**Priority: P2, independently ablatable from M-C.**

## 7.1 First-principles mechanism

Represent every recovered table through a transformation program

\[
Q=\operatorname{Project}\circ
\operatorname{Normalize}\circ
\operatorname{Reshape}\circ
\operatorname{Segment}\circ
\operatorname{Read}.
\]

Each step carries explicit field and occurrence lineage.

The physical source is preserved. Logical variants are additional verified views.

### D1. Multi-hypothesis record segmentation

Generate competing table boundaries and header interpretations for XLSX and delimited inputs.

Use evidence from:

- Cell occupancy and merged-header structure.
- Stable datatype transitions.
- Repeated header hierarchies.
- Footer and subtotal structure.
- Record regularity.
- Independent key and relationship witnesses.

Optimize a bounded description length:

\[
L(Q)+L(\text{unexplained cells}\mid Q)
+L(\text{exceptions}\mid Q),
\]

subject to complete source-cell accounting.

A proposed segmentation cannot discard unexplained records merely because the resulting table looks regular.

### D2. Typed normalization

Generate restricted candidate transformations for numeric formatting, dates, explicit scales, missingness and structured lexical values.

Require either round-trip reconstruction or retention of the original value plus a verified conversion/error record.

A conversion that turns a valid identifier with significant leading zeros into an integer must fail the identity-preservation check.

### D3. Verified logical reshaping

Support long-form unpivot, repeated groups, transpose, record arrays and equivalent rectangular transformations using explicit lineage.

For unpivot, verify that every eligible input cell maps to exactly one output occurrence with the appropriate source position and dimension coordinates.

Where the transformation is reversible, verify

\[
Q^{-1}(Q(R))=R
\]

under typed bag equality.

Filtering, grouping and aggregation are generally irreversible. They require independent authorization from the intended semantic source definition and must remain separate from raw recovery.

### D4. Provenance and physical grain

Make the physical occurrence locator a first-class value:

\[
o=(\text{source version},\text{member},
\text{sheet},\text{block},\text{record},\text{cell-group}).
\]

Identify the minimal applicable coordinate projection for the recovered representation.

Use it to establish genuine occurrence identity, reconstruct member partitions and preserve duplicates.

## 7.2 Exact code footprint

| File | Functions to extend |
|---|---|
| `recovery/detect.py` | `probe`, `detect_blocks`, `compose_header` |
| `recovery/delimited.py` | `_strict`, `read_delimited` |
| `recovery/xlsx.py` | `_sheet`, `read_xlsx` |
| `recovery/datatypes.py` | `infer_text`, `csv_types` |
| `recovery/json_records.py` | `record_array` |
| `recovery/layouts.py` | `unpivot_candidates`, `unpivot_group` |
| `recovery/folding.py` | `compile_physical_family`, `PhysicalBinding.verify` |
| `compiler/ob.py` | `_parse`, `_dataset`, `_set_grain`, `OBCompiler.project` |
| `compiler/semantic.py` | `_layout_dataset`, `member_partitions`, `ob_views` |
| `compiler/ob_checks.py` | `check_multiset`, `_check_layout`, `check_execution` |

Add `recovery/transform.py` and `verify/lineage.py` for typed reversible transformations.

## 7.3 Headroom and safety

| Opportunity | Diagnostic maximum Objective contribution |
|---|---:|
| 59 value-normalization-associated parse misses | +.00840 |
| 32 reshape-associated row-count misses | +.00591 |
| 1,512 coordinate-dependent grain misses | +.00589 |
| Six already reference-available wider grain candidates | +.00443 |

The categories overlap in required implementation work and vary in recoverability.

Recovering approximately 20–40% of the first two parse categories alone would contribute roughly **+0.0029–0.0057**.

**Recommended budget: +0.003–0.007 OB**, with no intended Burr change.

DABstep particularly benefits from retaining raw values, explicit parse failures, record coordinates and queryable long-form views. Silent business filtering, source-row deletion and automatic deduplication should remain prohibited.

---

# 8. M-E — Grain-aware analytical contracts and metric compilation

**Priority: P3, after stable identities, domains and logical populations exist.**

## 8.1 First-principles mechanism

Represent a metric by its complete analytical denotation:

\[
\mu=(P,G,D,A,F,U,N,J,Z),
\]

where:

- \(P\) identifies the input population.
- \(G\) identifies the input grain.
- \(D\) identifies grouping dimensions.
- \(A\) is the typed aggregation expression.
- \(F\) is the filter.
- \(U\) describes units and scale.
- \(N\) defines missing-value handling.
- \(J\) describes relationship paths and cardinality.
- \(Z\) defines empty-group and zero-denominator behavior.

### E1. Metric candidate generation

Generate candidate families from:

- Certified occurrences and entity populations.
- Additive quantities with established dimensions.
- Distinct participant identities.
- Documented formulas.
- Guarded measurements and conditional populations.
- Verified numerator and denominator populations.

For example:

\[
\mu_{\text{subjects}}
=
|\pi_{K^s}(\sigma_F P)|
\]

and

\[
\mu_{\text{ratio}}
=
\frac{\sum_{r\in \sigma_F P}x_r}
{\sum_{r\in \sigma_F P}y_r}.
\]

The second formula cannot be substituted with the mean of row ratios without an equivalence proof.

### E2. Grain and fanout verification

For a metric input joined to a dimension, require preservation of source occurrence multiplicity whenever the metric claims an additive original-grain sum.

For every original occurrence \(o\),

\[
\#\{r'\in J:o(r')=o\}=1
\]

under the intended lookup and missing-reference policy.

If the relationship expands rows, require an independently justified aggregation or allocation policy. Otherwise withhold the metric.

### E3. Document-contract lowering

Classify each accepted `DocProgram` by its semantic output.

| Contract | Proper lowering |
|---|---|
| Row formula | Derived logical field |
| Aggregate | Metric with identified grain |
| Universal rule | Scoped domain or row constraint |
| Conditional meaning | Guarded property/type mapping |
| Analytical filter | Named population or filter contract |
| Underidentified policy | Native parameterized contract |

An accepted AST must be replayed against the intended inputs with fully specified policies.

The existing `OBSERVED` and underdetermined document contracts should remain unpublished until their grounding and execution obligations are satisfied.

### E4. Independent analytical verification

Require:

- Dimensional type checking.
- Explicit count semantics.
- SQL and native expression agreement.
- Independent evaluation over multiple groups.
- Duplicate-row, null, empty-population and zero-denominator perturbation tests.
- Fanout and source-population verification.

`compiler/ob_checks.py` already checks SQL binding and equivalence under identifier quoting. Add denotational checks to that foundation.

## 8.2 Exact code footprint

| File | Functions to extend |
|---|---|
| `candidates/measures.py` | `aggregate`, `publication_aggregate`, `numeric_value` |
| `candidates/contracts.py` | `Programs.analytics` |
| `induction/lowering.py` | `_aggregate_inputs`, `DocProgram.emit`, `lower_doc` |
| `induction/replay.py` | `replay` |
| `induction/enrichment.py` | `Enrichment._program_check`, `extend` |
| `compiler/semantic.py` | Metric section of `ob_views`, `_unmapped` |
| `compiler/ob_checks.py` | `_from`, `_quoted_metric`, `check_execution` |
| `compiler/dab.py` | `native_contract` |
| `runtime/catalog.py` | `WitnessGraphLayer.browse`, `resolve` |

Add `candidates/metrics.py` and `verify/metrics.py` for the shared denotational representation and verifier.

## 8.3 Headroom and safety

Among 50 immediately reference-available missed metric signatures:

- 26 involve COUNT.
- 18 involve SUM.
- Six involve AVG.

This includes distinct and conditional aggregation cases.

Using a discrete recovery sensitivity over those 50 opportunities:

| Assumed recovery | Modeled Objective Δ |
|---|---:|
| 5% | +.00165 |
| 10% | +.00321 |
| 15% | +.00471 |
| 20% | +.00613 |

**Recommended budget: +0.002–0.006 OB.**

The flagship downstream benefit is a reusable verified analytical layer that prevents double counting, invalid averaging, misinterpreted distinctness and inconsistent missingness.

---

# 9. Downstream safety and the limits of proof

The requested guarantee of universally helping or remaining neutral on T2 and DABstep needs an explicit scientific qualification.

**Universal nonnegative downstream task accuracy cannot be proved from these dev artifacts.**

Two possible business worlds can share an identical observed database while differing on whether a code denotes missingness, a quantity can become negative, a reference represents identity, or a population constitutes a subtype. A downstream model can also respond differently when presented with additional true information.

What can be established formally is substantially useful.

## 9.1 Conservative extension

Let \(G_0\) be the verified baseline catalog, and let \(G_1\) contain additional certified contracts.

For every legacy query \(q\) whose bindings resolve entirely through preserved baseline objects, require:

\[
\llbracket q\rrbracket_{G_1}
=
\llbracket q\rrbracket_{G_0}.
\]

This follows when the old object definitions, identifiers, expression semantics and execution policies remain unchanged, and newly introduced contracts cannot implicitly rewrite the query.

Implement this through versioned catalog surfaces and an explicit compatibility route.

In particular, preserve existing retrieval order and payloads for the compatibility mode. A larger catalog presented to a language model does not automatically preserve its choices.

## 9.2 Module-specific proof obligations

| Module | Required safety invariant |
|---|---|
| M-A | Lossless occurrence reconstruction, valid endpoint identities, no unauthorized fanout or deduplication |
| M-B | Independently grounded domains, complete scoped verification, no silent filtering by observations |
| M-C | Child population contained in parent, guard fidelity, correct identity continuity, acyclic inheritance |
| M-D | Original source preserved, explicit lineage, no unexplained row or cell loss |
| M-E | Population, grain, aggregation, filter, unit and null-policy equivalence |

## 9.3 Mandatory negative tests

The synthetic suite should deliberately contain:

- Independently generated integer keys with accidental full inclusion.
- Duplicate physical records representing separate occurrences.
- Locally reused identifiers in different source members.
- A one-to-one relationship with no subtype meaning.
- A fact table carrying contact and geographical descriptors.
- A valid negative quantity in an otherwise nonnegative sample.
- A valid code that resembles a missing-value sentinel.
- A ternary association whose binary projections lose information.
- A guarded child with an unfiltered core object mapping.
- A weighted ratio differing from an average of ratios.
- A dimension join introducing duplicate fact rows.
- XLSX subtotals, merged headers and leading-zero identifiers.

These tests are more valuable to the scientific quality of v1.6 than maximizing the number of predicates emitted.

---

# 10. Implementation and ablation roadmap

## P0 — Establish publication safety and diagnostic accounting

Implement first:

1. Proposition-level backbone verification.
2. Typed evidence scope and publication status.
3. Detailed projection-loss categories.
4. Native-to-target lineage and identity witnesses.
5. Stable legacy catalog compatibility mode.
6. Deterministic dev-only paired evaluation reporting.

P0 should preserve existing output behavior before enabling new semantic contracts.

Add independent diagnostics beyond official scores:

| Diagnostic | Baseline |
|---|---:|
| Keyless native entities | 32 losses |
| Distinct strong entity projections | 3/26 |
| Executable ontology entity roles | 172/231 |
| Incorrect target-identity links | 29 |
| Successful abstract alignments | 0 |
| Exported numeric constraints | 0 |
| Scored value-label agreements | 0/93 |
| Verified aggregate document contracts | 0 |

Also record semantic predicate equivalence, guard-target correctness, role direction, identifier continuity and analytical denotation. These cover important dimensions that the general scorer measures only weakly.

## P1 — M-A and M-B

Run independently deployable feature flags.

| Ablation | Change |
|---|---|
| A1 | Minimal-key search and occurrence identities |
| A2 | Proposition-level projection ownership |
| A3 | Cross-member subject reconciliation |
| A4 | Alternate-key endpoint resolution |
| A5 | Same-row and association role projection |
| B1 | Typed unary predicate algebra |
| B2 | Independently grounded numeric and format constraints |
| B3 | Lookup/codebook decoding |
| B4 | Missingness, scale and dynamic units |

Evaluate `A`, `B` and `A+B` from the same baseline configuration.

Expect the first credible material improvement from this phase.

I would prioritize A3, A4 and B1/B2 over additional prompt engineering.

## P2 — M-C and M-D

| Ablation | Change |
|---|---|
| C1 | Typed guard AST and faithful conditional populations |
| C2 | Guarded role versus subtype competition |
| C3 | Shared-identity specialization |
| C4 | Abstract role lattice |
| D1 | Typed lexical transformation |
| D2 | XLSX segmentation and logical reshaping |
| D3 | Provenance-backed occurrence grain |
| D4 | Extended record and structured source support |

Measure both `A+C` and `A+D`. The dependencies are expected to be considerable.

A hierarchy improvement after identity recovery has different scientific significance from an improvement obtained through a superficial parent-name change.

## P3 — M-E and integration

Introduce metric contracts only once the upstream identity, population, domain and grain representations are stable.

Required ablations:

- E1 — verified counts and distinct populations.
- E2 — additive quantities and dimensional analysis.
- E3 — conditioned metrics.
- E4 — document-derived formulas and filters.
- Full model with each module individually removed.

Report main effects and selected interactions:

\[
I(A,C)=J(A+C)-J(A)-J(C)+J(0).
\]

Use paired per-unit changes, dataset-level changes and leave-one-unit-out sensitivity.

With 18 and 20 dev units, aggregate movement alone is weak evidence of generalization.

---

# 11. 27B Auto cost design

The archival accounting confirms:

| Metric | OB-dev18 | Burr-dev20 |
|---|---:|---:|
| Calls | 347 | 229 |
| Prompt tokens | 200,735 | 199,754 |
| Completion tokens | 14,300 | 10,235 |
| Total tokens | 215,035 | 209,989 |
| Repairs | 22 | 32 |
| Epoch-2 calls | 0 | 0 |

The archived task distribution also shows that 257 OB batches and 148 Burr batches are label-only.

There is room to improve the value of model calls without making every new candidate a neural task.

## Recommended incremental allocation

| Module | Additional OB calls | Additional Burr calls |
|---|---:|---:|
| M-A | 16 | 14 |
| M-B | 14 | 4 |
| M-C | 18 | 10 |
| M-D | 0 | 0 |
| M-E | 12 | 2 |
| **Total** | **60** | **30** |

This gives nominal totals of 407 and 259 calls, increases of approximately 17.3% and 13.1%.

Set hard run-level ceilings:

- OB — 451 calls and 279,545 total tokens.
- Burr — 297 calls and 272,985 total tokens.

Within `induction/router.py:216`, extend `plan()` to rank unresolved semantic decisions by expected information gain per token:

\[
\operatorname{priority}(q)=
\frac{
\mathbb E[\Delta\text{ identifiable semantic propositions}]
}{
\mathbb E[\text{tokens}(q)]
}.
\]

Estimate the numerator from the affected dependency subgraph, the number of competing interpretations, available discriminating witnesses and the number of downstream contracts blocked by the decision.

Do not use benchmark labels, scorer weights or unit identities as inference-time features.

Use the 27B model primarily to propose interpretations and identify documentary evidence. Perform verification in deterministic code.

---

# 12. Final architectural decision

My recommended v1.6 architecture is:

```text
Physical recovery and occurrence provenance
                    │
                    ▼
      Verified logical source programs
                    │
          ┌─────────┴─────────┐
          ▼                   ▼
   M-A Identity          M-B Domains
   and role graph        and codebooks
          │                   │
          └─────────┬─────────┘
                    ▼
      M-C Typed populations and
       conditional role lattice
                    │
                    ▼
       M-E Analytical contracts
                    │
                    ▼
    Joint factor graph and CEGIS
    with proposition-level proofs
                    │
                    ▼
      Certified semantic publication
          ┌─────────┼─────────┐
          ▼         ▼         ▼
        Ossie      Burr      DAB
```

M-D supplies the logical-source and provenance layer at the top. The diagram shows the semantic dependencies. Candidate generation and verification can iterate jointly through the existing factor graph.

**The central publishable contribution should be the induction of a semantically identified, witness-verified relational decomposition with explicit population and analytical contracts.**

That contribution addresses a deeper problem exposed repeatedly by the dev evidence. An observed key, inclusion dependency, enum, discriminator or executable formula frequently admits multiple semantic explanations. The current system often has enough information to construct an interpretation, while lacking the machinery to establish which of its consequences are invariant across the remaining explanations.

The strongest v1.6 algorithmic advance would be to discover those invariant consequences, verify them independently, retain their provenance, and compile them faithfully across targets.

That offers a credible path to **OB-dev18 Objective around 0.32–0.35**, with a realistic opportunity to lift Burr relationships and materially improve downstream semantic reliability.

The exact uplift remains unverified until implementation and paired evaluation. The forensic evidence supports proceeding with **P0 → M-A + M-B → M-C + M-D → M-E** in that order.