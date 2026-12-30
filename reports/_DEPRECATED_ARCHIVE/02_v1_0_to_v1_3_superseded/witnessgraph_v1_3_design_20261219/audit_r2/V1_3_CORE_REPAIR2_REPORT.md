# WitnessGraph v1.3-Core repair pass 2

## Changes

1. `candidates/joins.py` rejects weak range collisions and role conflicts before namespace checks. Both rejection logs retain the reasons.
2. `candidates/topology.py` uses the measured satellite → single hub FK and replica hub → satellite FK. Each has its own slot. Divergent copies confer no star, and satellite cliques are suppressed.
3. `induction/enrichment.py` isolates traces and choice maps per epoch. `induction/review.py` replaces choices when attaching evidence.
4. `compiler/ob_checks.py` materializes one collision-safe row ordinal for all PERIOD branches.
5. `candidates/joins.py` resolves alignment before creating the IND claim and Join.
6. `candidates/topology.py` skips missing DDL and checks PK positions. `compiler/semantic.py` accepts reordered FK pairs only when their mapping and arity agree with the URI keys.
7. `induction/review.py` removes T2 redundancies before T1 and T3. T1 requires two remaining rivals. T2 alone leaves the slot OFF.
8. `candidates/joins.py` admits value-backed sparse non-key references to exact measurement. Dense pairs and contradictory descriptors are vetoed. The contradiction test requires three distinct populated values per side and less than 50% agreement on matched rows.
9. `candidates/keys.py` and `joins.py` preserve short numbered headers. Blank provenance and three or more digits still identify synthetic columns.
10. `candidates/joins.py` compares raw compounds, restores qualified identifier suffixes and permits non-key name lookups.

## Verification

Full pytest passed **1,233 tests in 84.11 s** with zero failures or errors. `tests/test_v13_core.py` covers all ten fixes in 125 cases, including 23 new cases. The join candidate limit remains 8, both width limits remain 3, and I1–I5 are unchanged.

The 12 requested L0 builds passed native gates, official reader validation, DuckDB execution and readback in 13.0 s. All 202 native relationships had exact readbacks across 214 published bindings and 1,927,076 matched row pairs. No strict FK had fanout. The optional SQLGlot check was skipped by the reader.

| Lake | Published bindings, Pass 1 → 2 | Observed result |
|---|---:|---|
| fdabench/music_tracker | 0 → 1 | Strict ID link restored, 59,853 distinct keys |
| fdabench/professional_basketball | 26 → 17 | 11 links to players_teams removed. Two value-only partial references to awards_coaches reappeared |
| bi-bench/253297541 | 7 → 13 | Six ID bindings to project_facts, including three split counts files. EOF readback retained 15,506 rows |
| bi-bench/296511271 | 17 → 21 | Three numbered-header links and one composite restored |
| bi-bench/160743148 | 4 → 5 | Compound identifier restored across 15,000 rows |
| bi-bench/554151827 | 23 → 23 | Seven UU links reversed to child → parent. Five NU replica links retained ten bindings |
| bi-bench/280113507 | 59 → 61 | Both grade links point to the student hub. Both qualified staff links restored |
| bi-bench/168584084 | 26 → 27 | Name lookup restored across 1,526 rows |
| kramabench/legal | 20 → 20 | Both 52 × 2 matrices retain 452 matches each |
| bi-bench/121963756 | 3 → 3 | No postcode or customer ID links to transaction ID |
| bi-bench/111676720 | 15 → 15 | Five patient ID links retained, no weekday links to patient ID |
| bi-bench/151159190 | 8 → 8 | EOF readback retained 220,809 rows. Both disputed slots stayed OFF |

All three prediction documents matched Pass 1 on each of the last four controls. The two basketball partial references also appeared in v1.2 and remain unverified semantically. This comparison used saved predictions only. Gold-based score changes, leakage and the full OB-99 and Burr-58 audits remain with the auditor.

Logs, predictions, edge differences and readback counts are in `.tmp/v13_repair2_check/`.
