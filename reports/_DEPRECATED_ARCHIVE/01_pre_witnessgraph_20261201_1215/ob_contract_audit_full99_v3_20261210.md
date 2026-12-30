# Zero-Leakage DuckDB Dual-Axis Contract Audit v3 (99 Built T2 Units x 12 Builders = 1188 Slots)

> Single-source-of-truth verifier (`contract_compiler.verify_ontology` v3): root-confined + DuckDB `enable_external_access=false`, safe TEMP-TABLE SQL replay (incl. PIVOT & inter-dataset deps), logical field expression projection, typed join equality, both-side cardinality checks, sparse coverage separated from validity, deterministic 120-dataset cap, and unverified non-equi joins excluded from replayable closed-op gate.

| Config | Slots (ok/inv) | Parse V/R/U | Fld Ren/Ref/Unk | Grain V/R/U | Join V/FanR/OthR/CmpU/M2M | NT-Join | Met V/R/U | CondM | WHERE-DS | Units w/ >=1 NT-Op |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| auto_ontology-deepseek | 99 (98/0) | 1049/29/24 | 6795/332/1944 | 0/0/0 | 346/6/1/0/0 | 130 | 0/0/0 | 0 | 0 | **30/99** |
| auto_ontology-glm | 99 (98/0) | 1051/29/24 | 6858/333/1944 | 0/0/0 | 313/9/1/0/0 | 115 | 0/0/0 | 0 | 0 | **33/99** |
| auto_ontology-gpt | 99 (97/0) | 1022/28/24 | 6716/330/1945 | 0/0/0 | 319/5/1/0/0 | 147 | 0/0/0 | 0 | 0 | **34/99** |
| claude-claude | 99 (86/12) | 906/8/79 | 0/37/997 | 788/96/70 | 770/2/6/28/18 | 315 | 439/6/75 | 212 | 47 | **98/99** |
| claude-deepseek | 99 (79/20) | 837/3/136 | 9/15/1042 | 711/110/132 | 632/4/11/66/9 | 237 | 430/7/97 | 150 | 62 | **98/99** |
| claude-glm | 99 (88/11) | 870/11/139 | 5/38/973 | 733/110/133 | 667/7/9/80/11 | 274 | 377/9/79 | 206 | 25 | **95/99** |
| codex-deepseek | 99 (99/0) | 810/15/160 | 27/139/1435 | 694/110/157 | 679/0/13/52/15 | 283 | 265/10/63 | 230 | 60 | **98/99** |
| codex-glm | 99 (84/1) | 707/7/207 | 23/36/1728 | 572/117/209 | 601/9/14/47/8 | 238 | 142/4/49 | 51 | 75 | **79/99** |
| codex-gpt | 99 (98/1) | 1002/17/62 | 0/19/635 | 812/194/59 | 1263/0/5/15/20 | 642 | 188/0/31 | 341 | 120 | **99/99** |
| ogda-deepseek | 99 (99/0) | 1217/11/1401 | 15471/350/37975 | 749/223/1364 | 1698/32/313/95/0 | 1274 | 0/0/0 | 2203 | 0 | **60/99** |
| ogda-glm | 99 (99/0) | 1224/12/1376 | 15312/1053/36768 | 696/221/1349 | 955/25/726/80/0 | 646 | 0/0/0 | 3171 | 0 | **67/99** |
| ogda-gpt | 99 (99/0) | 1357/11/1394 | 17184/1441/36891 | 727/100/632 | 1796/61/737/153/0 | 1456 | 0/0/0 | 4758 | 0 | **60/99** |

## Astra Gate Check (Units with >=1 Non-Trivial Replayable Closed Op, by Dataset)

- **`codex-gpt`** (99/99 units): bi-bench: 83/83 {'parse_or_sql_clean': 835, 'verified_nontrivial_join': 516, 'verified_metric': 42, 'composite_grain': 129, 'verified_m2m': 11} | fdabench: 10/10 {'parse_or_sql_clean': 62, 'composite_grain': 15, 'verified_nontrivial_join': 54, 'verified_m2m': 2, 'verified_metric': 6} | kramabench: 6/6 {'parse_or_sql_clean': 36, 'composite_grain': 17, 'verified_nontrivial_join': 72, 'verified_m2m': 1}
- **`claude-claude`** (98/99 units): bi-bench: 82/83 {'composite_grain': 116, 'parse_or_sql_clean': 744, 'verified_nontrivial_join': 258, 'verified_metric': 153, 'verified_m2m': 6} | fdabench: 10/10 {'parse_or_sql_clean': 51, 'verified_metric': 17, 'composite_grain': 19, 'verified_nontrivial_join': 42, 'verified_m2m': 4} | kramabench: 6/6 {'parse_or_sql_clean': 70, 'composite_grain': 25, 'verified_metric': 8, 'verified_nontrivial_join': 15, 'verified_m2m': 1}
- **`codex-deepseek`** (98/99 units): bi-bench: 82/83 {'parse_or_sql_clean': 574, 'verified_nontrivial_join': 238, 'verified_metric': 55, 'composite_grain': 93, 'verified_m2m': 6} | fdabench: 10/10 {'parse_or_sql_clean': 46, 'verified_metric': 10, 'composite_grain': 13, 'verified_nontrivial_join': 40} | kramabench: 6/6 {'parse_or_sql_clean': 24, 'composite_grain': 4, 'verified_nontrivial_join': 5, 'verified_metric': 1}
- **`ogda-deepseek`** (60/99 units): bi-bench: 53/83 {'verified_nontrivial_join': 600, 'composite_grain': 19} | fdabench: 4/10 {'composite_grain': 5, 'verified_nontrivial_join': 27} | kramabench: 3/6 {'composite_grain': 3, 'verified_nontrivial_join': 647}

## Sample Live DuckDB Counterexamples (`codex-gpt`)

- `bi-bench/159612708`: `grain:merged_story_sprint_data:not_unique(rows=1379,dist=1379,null=721)`
- `fdabench/genes`: `grain:genes:not_unique(rows=4346,dist=4346,null=3920)`
