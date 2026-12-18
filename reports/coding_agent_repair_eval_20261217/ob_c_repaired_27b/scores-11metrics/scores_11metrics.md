# T1 Objective Evaluation (11-Metric Protocol: S 5 / M 3 / O 3)

S layer (5): `parse`, `grain_lenient`, `join_semantic_f1`, `attr_semantics`, `metrics`; M layer (3): `column_binding`, `concept_match`, `conditional_mapping`; O layer (3): `relations`, `hierarchy`, `constraints`. Layer score = mean of applicable metrics in [0, 1]; Objective = (S + M + O) / 3, averaged within each dataset and then equally across datasets.

## 1. Main Table (S / M / O and Three Views)

| Config | Rank | Objective | S | M | O | Strict | Ok-Only |
|---|---:|---:|---:|---:|---:|---:|---:|
| claude_repaired-qwen27b | 1 | 0.284 | 0.339 | 0.312 | 0.200 | 0.284 | 0.381 |

## 2. By Dataset (Objective, Main View)

| Config | bi-bench | fdabench | relbench | kramabench |
|---|---:|---:|---:|---:|
| claude_repaired-qwen27b | 0.354 | 0.473 |  | 0.024 |

## 3. 11 Core Metrics Breakdown (Main View, non-ok = 0, Equal Dataset Weight)

| Config | parse | grain_lenient | join_semantic_f1 | attr_semantics | metrics | column_binding | concept_match | conditional_mapping | relations | hierarchy | constraints |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| claude_repaired-qwen27b | 0.177 | 0.438 | 0.360 | 0.272 | 0.128 | 0.343 | 0.364 | 0.057 | 0.216 | 0.223 | 0.155 |

## 4. 11 Core Metrics Breakdown (Ok-Only, with Diagnostic pk / join_f1 / column_mapping)

| Config | parse | grain_lenient | join_semantic_f1 | attr_semantics | metrics | column_binding | concept_match | conditional_mapping | relations | hierarchy | constraints | pk | join_f1 | column_mapping |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| claude_repaired-qwen27b | 0.404 | 0.569 | 0.438 | 0.535 | 0.180 | 0.483 | 0.466 | 0.076 | 0.258 | 0.356 | 0.198 | 0.470 | 0.491 | 0.628 |
