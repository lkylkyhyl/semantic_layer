# Sprint 4B verification

The offline suite passed all 946 tests. All 13 builds passed G8, including both live smoke arms and the nine deterministic checks. The runner verified all 17 snapshot epochs. The model received 21 calls during the smokes and none during the L0 checks.

**Scope.** The official benchmark scorers require reference files excluded by the file restriction. Both smokes ran the normal build, release and prediction checks only. Semantic F1 and official metric matching scores remain unmeasured. The optional official SQL check returned SKIPPED. WitnessGraph executed the SQL in DuckDB on the source data, verified the join counts and checked identifier quoting equivalence.

## Live smokes

| Target | Arm | G8 | Calls | Prediction checks |
|---|---|---|---:|---|
| OB genes | L0 | Pass | 0 | 7/7 metrics recognized, 3 joins, 0 subtypes |
| OB genes | Auto | Pass | 13 | 7/7 metrics recognized, 3 joins, 0 subtypes, 2/2 constraint anchors valid |
| Burr unit_004 | L0 | Pass | 0 | 1 class, 7 attributes, 0 object properties |
| Burr unit_004 | Auto | Pass | 8 | 1 class, 6 attributes, 1 conditional object property |

Both Burr arms kept the technical identifier in the subject URI. Auto expressed one boolean as a conditional property. The archived OB Auto prediction had 24 subtypes. No full benchmark run was launched.

## L0 comparison on the same input manifests

Each arrow compares archived L0 with the current L0 build. OB counts exported join paths. Burr counts object properties. The multi-target count includes paths sharing a source field group across target tables for OB and single-condition mappings sharing a source field across target maps for Burr.

| Input | Relationships | Multi-target | Other checks |
|---|---:|---:|---|
| world_development_indicators | 3 → 9 | 0 → 0 | 5 partial paths, 14/14 metrics recognized |
| soccer_2016 | 13 → 36 | 0 → 0 | All eight requested role columns represented, 37/37 metrics recognized |
| legal | 189 → 40 | 161 → 0 | Tiny targets fell from 92 to 11, 94/94 metrics recognized |
| biomedical | 3 → 18 | 2 → 0 | 129/129 metrics recognized |
| environment | 1 → 8 | 0 → 0 | 63/63 metrics recognized |
| unit_002 | 347 → 245 | 168 → 0 | All 96 FK equations matched the DDL. All 974 fields stayed in the native graph. Published attributes fell to 844. |
| unit_031 | 0 → 0 | 0 → 0 | Parent and two subtypes retained. No extra entity for the descriptive label. |
| unit_012 | 1 → 1 | 0 → 0 | Three technical or reference literals removed |
| unit_036 | 1 → 1 | 0 → 0 | All six attributes retained, including five composite-key fields |

All 337 OB metrics were recognized, including 100 AVG and 100 SUM expressions. The five OB builds exported 25 partial paths. Split file families carry counts at the scope of the union. The WDI paths preserve the four previously reported orphan counts of 1, 315, 111 and 496,032 and a fifth path with 194,659 orphans. These are coverage and publication measurements. Reference-based precision and recall require a separate evaluation.

## Archived OB Auto replay

Changing only identifier spelling let the public reader recognize 687 of 692 metrics, up from zero. Five table qualifiers needed quotes because the table name is the SQL keyword "table". All 692 before-and-after expression pairs produced identical results on both synthetic fixtures. All 508 DuckDB keywords were checked as qualified names.

The 37 biomedical failures came from one XLSX sheet. A reader treated NA as missing and converted 0 and 1 to DOUBLE, then compared the strings 0.0 and 1.0 with the lexical domain. Seventeen members of a 22-file environment CSV family inferred BOOLEAN for yes/no, producing true and false in the reader’s fallback comparison. The new clauses retain the original VARCHAR domains and allow the equivalent spellings only on typed values.

Replaying those archived predictions kept every physical anchor. All 96 biomedical and 67 environment anchors passed. The 3,809 and 246,667 affected nonmissing cell checks had zero remaining violations. The internal zero-violation check passed all 100 logical constraints.

## Review files

- [Machine-readable comparison, snapshot IDs and build versions](diagnostics.json)
- [File, sheet, column, reader type, witnesses and replay results for all 54 anchors](anchor_audit.json)
- [DuckDB equivalence checks](metric_execution.json)
- [OB smoke](ob/summary.json), [Burr smoke](burr/summary.json), [OB L0](l0_ob/summary.json), [Burr L0](l0_burr/summary.json)
- [Offline test log](pytest.log) and [source and test patch](implementation.patch)
