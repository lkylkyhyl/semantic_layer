# WitnessGraph v1.2 implementation report

18 December 2026 · Workspace `/data/workspace/yanmy/witnessgraph_v1`

**1,100 tests passed, 0 failed.** The leakage audit passed across 74 core modules. The requested OB and Burr smokes each released and validated L0 and 27B Auto with zero errors, zero degraded builds, and zero invalid model proposals. No smoke requested an Epoch 2 model call.

The smoke summaries explicitly record `scoring="SKIPPED"`. Both existing runners normally load answer files after freezing predictions. To respect the prohibition on reading those files, I added and used an opt-in validation boundary after release. It is effective only when both `--smoke` and `WG_SMOKE_VALIDATE_ONLY=1` are set. The normal scoring paths, full-run defaults, and external repositories are unchanged. The full 99, 58, and 200 evaluations were left to the external runner.

## What changed and why

### A1 and A2 · Physical reading and type declarations

Each binding preserves the case-sensitive raw leaf, the name the target reader actually binds, and the stable internal identifier. Unambiguous headers reserve their names before ordinal aliases are allocated. Duplicate and blank leaves, multi-row paths, and injected provenance names have reversible metadata. A natural end of file leaves the reader open. Bounded readers preserve physical field names when using explicit names, encodings, worksheet ranges, or skipped rows.

CSV readback keeps lexical values, including leading zeros and empty strings. Native CSV reads restore empty cells in the raw source expression without publishing a dataset-wide missing token. The named fallback reads text. Semantic types are inferred separately across each binding's complete observed domain and cached before the release step drops in-memory data. Typed calendar parsing uses temporary values. Ambiguous mixed data and padded identifiers stay strings.

Recovery retains short, correctly quoted rows with omitted suffixes, distinguishes real block boundaries from spacers between typed rows, uses the occupied worksheet extent, and avoids splitting compatible shards on thousands separators. Surplus fields and malformed records still go through explicit accounting. A file-family glob must resolve to the intended membership and row contribution.

### B1 and B2 · Publication and selection

Literal publication consults relation provenance. Declared references, technical identities, alternate business keys, and inferred inclusions have distinct handling. A weak or partial inferred link leaves an ordinary source attribute available. A named boolean predicate needs actual truth values. A role domain or repeated, stable branch-specific attribute presence can justify a guard. Simple low cardinality and ordinary enumerations keep their literal field. Object bridges must bind valid, reachable subjects and destinations.

All declared roles are retained independently. Statistical ties compare distinct-key and row coverage, name alignment, and composite context. A larger target or an already-cited inclusion statistic gives no new support. Votes change utility only. OFF remains preferred for unresolved rivals, including when only a bounded subset fits in the solver. The complete rival set is retained so a partial comparison cannot support promotion.

### C1–C4 · Semantics, hierarchy, identity, and metrics

- **Attribute semantics.** Batching is a transport optimization. Each field item has its own binding, validation, acceptance record, and solver decision. Unit evidence can come from a header, uniformly formatted values, a related currency or unit column, a scoped document, or a literal unit symbol in a model proposal. Mixed scales block an unconverted aggregate. Letter-prefixed IDs and ordinary capitalized suffixes do not establish units.
- **Codebooks and missing tokens.** Same-table lookups require an exact observed dependency. A verified join can propagate the applicable subset of a lookup. Scoped document dictionaries and short-code proposals reject echoes, placeholders, duplicate assignments, and codes outside the observed domain. A verified decoding takes precedence over a coincident sentinel spelling. Empty strings and ordinary zeros never enter explicit `na_values`. Evidence is bound by the claimed subject field, with completeness limited by the weakest participating source.
- **Abstract hierarchy.** After identity selection, concrete signatures can share an unmapped abstract EntityType. Signatures use party contacts, places, catalog attributes, dated records, observed time and measurement grain, or matching participant endpoints. Formation requires at least two distinct owners or a strong measured occurrence with independent confirmed participants and an identity. Audit dates and static dimensions have separate checks. New inheritance edges are checked against the entire ancestor path.
- **Keyless tables.** Repeated subjects with consistent descriptions remain separate from physical unique keys. Same-row participant maps and role-qualified endpoints avoid joining repeated bags. Cyclic parent paths, conflicts, and ambiguous namespaces are checked. Schema-only roles remain unobserved at the row level. A selected business identifier can replace a provisional blank-node URI without asserting physical uniqueness.
- **Metrics.** Emit at most four verified measures per dataset, with SUM for additive measures and AVG for intensive or continuous measures. Key, join, boolean, date-dimension, coordinate, rank, and code columns are excluded. A grounded timed occurrence with no eligible measure can receive one row count. Numeric extraction and sentinel removal are verified per nonempty member and remain independent of optional display annotations.

### D · Review budget

Epoch 2 can review up to six structural decisions. Triggers require new evidence such as a unique field-scoped reference, an additional descriptive attribute that agrees on one candidate and disagrees on rivals, a high-degree identity with a direct document assertion, or a declared key subset with corroborating descriptions. The comparison is bounded to 100,000 combined rows and requires at least three distinct matches. Negative, hypothetical, and ambiguous clauses cannot resolve a choice. Promotion requires citation of the new evidence and joint verification. The second vote replaces the first. Policy processing still runs when there are no review calls. Empty attribute batches use deterministic display labels after entity naming approval.

## Verification

### Required checks

The pre-change offline suite passed 949 cases. The final suite ran those cases and 151 new ones. Six original test functions covering seven parameterized cases now assert the requested v1.2 contract. The prior expectations included blank missing tokens, unconditional metric flooding, ordinary enums becoming guards, repeated citations resolving ambiguity, and rejection of an unrelated valid constraint. No case was removed, skipped, or marked as an expected failure.

| Check | Result |
| --- | --- |
| Offline suite | 1,100 passed in 72.69 s |
| Static leakage audit | 74 core modules, zero violations |
| Fresh-process determinism | Same native graph and OB and Burr projection hashes in all three epochs with fixed model choices, two hash seeds, and one versus four workers |
| Burr smoke syscall trace | 3 sandbox restrictions, 59 write opens, 0 external writes, 0 forbidden reads, 8 loopback connections |
| OB smoke syscall trace | 3 sandbox restrictions, 49 write opens, 0 external writes, 0 forbidden reads, 13 loopback connections |

The trace check used the project's syscall list and file-path checks. The offline analyzer normally rejects every socket. For these live runs I checked every IPv4/IPv6 connection separately and required the requested loopback address and port. Each active model endpoint used one readiness probe in addition to its completion calls.

```sh
PY=/data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/python
"$PY" -B -m pytest -q tests/
"$PY" -B -c "from wg_experiments.validation.leakage import imports; n = imports(); print('LEAKAGE_IMPORTS:', n); assert n >= 45"
for target in burr ob
do
  WG_SMOKE_VALIDATE_ONLY=1 "$PY" -B -m "wg_experiments.runners.eval_27b_$target" \
    --smoke --arms wg_l0_full wg_27b_auto --workers 2 \
    --base-url http://127.0.0.1:18188/v1 \
    --out-dir "/data/workspace/yanmy/witnessgraph_v1/wg_experiments/results/v1_2_smoke/$target"
done
```

### Smoke outputs

| Target | Arm | Valid | Errors | Degraded | Build seconds | Model calls | Prompt / completion tokens | Snapshot prefix |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Burr | wg_l0_full | 1/1 | 0 | 0 | 1.94 | 0 | 0 / 0 | `1f79a5140bc6ed09` |
| Burr | wg_27b_auto | 1/1 | 0 | 0 | 7.71 | 7 | 2,270 / 272 | `fbde74b5f83beb1e` |
| OB | wg_l0_full | 1/1 | 0 | 0 | 1.87 | 0 | 0 / 0 | `121562ff2f32ea6b` |
| OB | wg_27b_auto | 1/1 | 0 | 0 | 9.07 | 12 | 6,021 / 515 | `05e18c1e0343b6c8` |

- [Burr smoke summary](wg_experiments/results/v1_2_smoke/burr/summary.json) records build revision `438df576ff03a151…`. Both predictions passed the mapping reader with one class, seven properties and 44 RDF triples. The external parser omits datatype information from some parsed bridge objects. The adapter verified each RDF datatype IRI and recorded this existing representation loss, seven cases in L0 and one in Auto.
- [OB smoke summary](wg_experiments/results/v1_2_smoke/ob/summary.json) records build revision `a5a11b3a3664b7b9…`. Both predictions passed all three Ossie document validations, the EOB checker, `check_documents`, `check_execution`, and three native join-count checks. Row counts were 862, 4,346, and 910. Auto accepted all seven proposed field items. SQLGlot is absent from the supplied environment, so the adapter reports its optional SQL check as skipped. DuckDB execution passed.

### Input-only recovery audit

I recovered the tabular files in the six collections, serialized each physical projection, ran document and execution validation, and queried the public reader. For every binding I checked that the row count equaled the sum of member contributions and that every expression quoted its bound physical name. Values were compared by Arrow equality, equal sorted values, or the public normalized column multiset hash. Counts below compare the recovered source windows to their exported readback. They do not establish agreement with any hidden reference window or grouping.

| Collection | Files | Datasets | Rows | Direct raw names | Matching columns |
| --- | ---: | ---: | ---: | ---: | ---: |
| archeology | 5 | 5 | 56,446 | 70 | 81/81 |
| astronomy | 1,438 | 6 | 1,513,797 | 123 | 128/128 |
| biomedical | 8 | 31 | 208,381 | 1,038 | 1,040/1,040 |
| environment | 36 | 11 | 331,176 | 70 | 94/94 |
| legal | 131 | 42 | 3,580 | 156 | 189/189 |
| wildfire | 18 | 17 | 18,047 | 198 | 204/204 |
| **Total** | **1,636** | **112** | **2,131,427** | **1,655** | **1,736/1,736** |

There were zero rejected records in these checks. A direct raw name means that the read name matched the raw leaf. Explicit names can be fully reversible even when a multi-row header, encoding, or bounded block requires `header=false`.

| Reader | Datasets | Explicit names | Direct raw names | Columns by declared type |
| --- | ---: | ---: | ---: | --- |
| CSV | 79 | 52 | 573/639 | 267 String, 242 Integer, 112 Decimal, 7 DateTime, 5 Float, 5 Date, 1 Boolean |
| XLSX | 33 | 33 | 1,082/1,097 | 598 String, 437 Float, 62 Integer |

The CSV reader preserved text while declaring 372 of 639 fields with a more specific type. These are newly recovered windows in six collections. The 33 workbook datasets here and the 34 workbook datasets in the v1.1 forensic summary have different boundaries. This audit does not isolate the effect of renaming on a fixed archived graph or assess the other 93 collections.

### Input-only publication audit

I used the four packaged schema and data inputs, the supplied lost-column and new-link CSVs, and a fixed synthetic voter that prefers binding and guards when offered. The voter deliberately cites existing statistics where available. This stress test is separate from the live smoke and does not replay archived model responses. I checked direct and folded FK paths by comparing each complete declared set of column equalities, allowing reversal inside a longer path. All four simulated-vote projections passed the public prediction parser.

| Input | Declared FK sets represented | Previously lost fields present | Listed added equalities repeated | Literal fields | Object properties |
| --- | ---: | ---: | ---: | ---: | ---: |
| ISWC | 11/11 | 2/2 | — | 37 | 11 |
| Mondial | 69/69 | 4/4 | 0/1 | 151 | 101 |
| NPD | 96/96 | 65/65 | 0/83 | 939 | 240 |
| RBA | — | — | — | 168 | 28 |

Six ISWC declarations and eight Mondial declarations appear inside longer bridge paths. NPD preserved all 96 direct declared joins. Its 240 object properties include 222 distinct join paths. All 76 remaining contested slots stayed OFF. Joint verification rejected 15 deliberately aggressive suggestions on Mondial and 109 on NPD, with no epoch fallback. No scored hit counts can be inferred from these structural observations. The seven schema-only tables produced same-row role mappings without an equality join. Two additional packaged single-column inputs, units 014 and 015, each had 500 observations with repeated IDs. Both selected the corresponding `/@@table.id@@` URI template.

The supplied forensic CSVs informed the diagnostics only. The external evaluations still need to establish benchmark accuracy, hit counts, F1, and the current efficiency ratio against C+. The small traced smoke times are unsuitable for a full-run speedup estimate.

## Changed files

The source inventory below covers 25 core files, three runner files, and nine test files. It was checked against a pre-edit copy of this checkout.

| Path | Implementation |
| --- | --- |
| `witnessgraph/build.py` | Observe column semantics while indexes are live and discover logical subjects after physical join proposals. |
| `witnessgraph/recovery/detect.py` | Define reversible anchors. Correct natural EOF, header depth, spacer, width, grouped number, and BOM detection. |
| `witnessgraph/recovery/delimited.py` | Preserve row order on ragged suffixes and track physical bounds, quoting, recoding, and blank positions. |
| `witnessgraph/recovery/folding.py` | Carry binding anchors and require compatible reader windows, provenance names and exact file membership. |
| `witnessgraph/recovery/xlsx.py` | Use occupied cells and physical worksheet positions. Retain sparse observations and separate independent blocks. |
| `witnessgraph/recovery/datatypes.py` | New full-domain Arrow type inference across folded CSV members. |
| `witnessgraph/candidates/attributes.py` | New unit, sentinel, enum, codebook and lookup evidence, with conflict handling. |
| `witnessgraph/candidates/contracts.py` | Attach grounded field, identity, role, and endpoint evidence to the native views. |
| `witnessgraph/candidates/hierarchy.py` | New observed temporal checks, concrete role signatures, grouping, and acyclic extension. |
| `witnessgraph/candidates/joins.py` | Record alignment, distinguish physical reference probes from measures, and verify shared namespaces and same-row endpoints. |
| `witnessgraph/candidates/keys.py` | Keep logical identities distinct from unique row keys. Check description dependencies and mixed evidence scopes. |
| `witnessgraph/candidates/measures.py` | New aggregate eligibility and numeric expressions shared by verification and export. |
| `witnessgraph/candidates/topology.py` | Rank competitors, retain complete rival sets, select identities and guards, and verify numeric candidates for each member. |
| `witnessgraph/compiler/ob.py` | Emit exact quoted physical expressions, names and alias provenance. Cache semantic type declarations independently of text-preserving reads. |
| `witnessgraph/compiler/burr.py` | Track reference provenance, choose literal publication roles, and bind verified subject templates. |
| `witnessgraph/compiler/semantic.py` | Merge accepted field items. Project abstract types, endpoint descriptions, relationships, conditioned roles and supported metrics. |
| `witnessgraph/induction/attributes.py` | New column-local candidate bindings and independently verified annotation patches. |
| `witnessgraph/induction/documents.py` | Parse scoped units, inline definitions and tabular code dictionaries. Detect conflicting mappings. |
| `witnessgraph/induction/engine.py` | Skip empty field calls, validate new citations, replace reviewed votes, and report field and review outcomes. |
| `witnessgraph/induction/enrichment.py` | Treat existing evidence as preference. Add support only for new cited distinctions. |
| `witnessgraph/induction/prompts.py` | Describe the bounded per-item response protocol. |
| `witnessgraph/induction/review.py` | New bounded planner for tied targets, significant identity choices, and subset inheritance. |
| `witnessgraph/induction/schemas.py` | Add an opt-in typed item grammar with item-level failure isolation and bounded envelopes. |
| `witnessgraph/induction/symbols.py` | Bind local field requests to the versioned item protocol. |
| `witnessgraph/induction/tasks.py` | Replace all-or-nothing attribute choices, bind observations by subject, and expose structural review context. |
| `wg_experiments/runners/phase3.py` | Add explicit validation-only smoke mode, release re-verification, and error checks. |
| `wg_experiments/runners/eval_27b_ob.py` | Allow export of the verified OB smoke artifact before entering reference scoring. |
| `wg_experiments/runners/eval_27b_burr.py` | Allow the verified Burr smoke to finish before loading scoring inputs. |
| `tests/test_induction_27b.py` | Revise five test functions for independent constraints, missing values, metrics, guards and support levels. |
| `tests/test_sprint4b_ob_burr.py` | Revise one metric test to require meaningful operators and actual reader results. |
| `tests/test_v12_physical.py` | New end-to-end CSV and XLSX name, type, width, spacer, encoding, and value roundtrip cases. |
| `tests/test_v12_publication.py` | New weak-edge, ordinary enum, guard, declared role, tied link, and targeted review tests. |
| `tests/test_v12_attributes.py` | New item isolation, codebooks, unit evidence, negative examples, and mixed-completeness tests. |
| `tests/test_v12_semantic.py` | New hierarchy, role-coherence, acyclicity, and executed aggregate checks. |
| `tests/test_v12_keyless.py` | New logical ID, schema-only roles, namespace, conflict, cycle, URI and bridge tests. |
| `tests/test_v12_determinism.py` | New process-level graph and target hash comparison. |
| `tests/test_v12_smoke.py` | New opt-in boundary and incomplete, corrupt, and degraded release checks. |

### Artifacts

This report is `V1_2_IMPL_REPORT.md`. The smoke summaries, build metadata, versioned snapshot chains, validated mappings, and OB exports are under [wg_experiments/results/v1_2_smoke](wg_experiments/results/v1_2_smoke/). The [verification summary](wg_experiments/results/v1_2_smoke/verification.json) records the audited counts and final artifact hashes. Temporary comparison copies, input-only diagnostics, pytest logs and syscall traces are under `.tmp/v12_work/`. There were no edits to the leakage checker, frozen archives, baseline environment or external repositories.
