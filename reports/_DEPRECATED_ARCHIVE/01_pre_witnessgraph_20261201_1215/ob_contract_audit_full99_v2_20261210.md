# Zero-Leakage DuckDB Dual-Axis Contract Audit v2 (99 Built T2 Units x 12 Builders = 1188 Slots)

> Single-source-of-truth verifier (`contract_compiler.verify_ontology` v2): safe DuckDB `source` SQL execution, 0/1-indexed `header_row` & explicit `header=true` numeric-header CSV handling, derived-column `unknown` separation, and sharpened `competing_target` check.

| Config | Slots (ok/inv) | Parse V/R/U | Fld Ren/Ref/Unk | Grain V/R/U | Join V/FanR/OthR/CmpU/M2M | NT-Join | Met V/R/U | CondM | WHERE-DS | Units w/ >=1 NT-Op |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| auto_ontology-deepseek | 99 (98/0) | 1072/29/1 | 7066/332/1668 | 0/0/0 | 372/6/2/0/0 | 136 | 0/0/0 | 0 | 0 | **31/99** |
| auto_ontology-glm | 99 (98/0) | 1074/29/1 | 7132/333/1666 | 0/0/0 | 339/9/14/0/0 | 122 | 0/0/0 | 0 | 0 | **34/99** |
| auto_ontology-gpt | 99 (97/0) | 1045/28/1 | 6988/330/1669 | 0/0/0 | 344/5/24/0/0 | 155 | 0/0/0 | 0 | 0 | **35/99** |
| claude-claude | 99 (86/12) | 942/39/12 | 0/458/241 | 784/138/30 | 795/2/65/26/18 | 310 | 491/17/12 | 212 | 47 | **98/99** |
| claude-deepseek | 99 (79/20) | 920/43/13 | 18/376/323 | 721/166/66 | 679/4/92/63/9 | 240 | 486/17/31 | 150 | 62 | **99/99** |
| claude-glm | 99 (88/11) | 941/61/18 | 10/397/313 | 739/184/39 | 702/9/134/75/11 | 269 | 437/19/9 | 206 | 25 | **97/99** |
| codex-deepseek | 99 (99/0) | 901/64/20 | 80/561/498 | 719/186/41 | 716/1/127/52/15 | 275 | 297/20/21 | 230 | 60 | **97/99** |
| codex-glm | 99 (84/1) | 860/45/16 | 66/381/523 | 602/177/119 | 658/16/102/51/9 | 241 | 184/4/7 | 51 | 75 | **84/99** |
| codex-gpt | 99 (98/1) | 1008/42/31 | 0/458/539 | 792/189/70 | 1167/14/110/15/20 | 565 | 217/0/2 | 341 | 120 | **98/99** |
| ogda-deepseek | 99 (99/0) | 1169/13/1447 | 9871/1041/43024 | 651/253/6 | 763/30/1723/98/0 | 188 | 0/0/0 | 2203 | 0 | **54/99** |
| ogda-glm | 99 (99/0) | 1178/16/1418 | 10080/1757/41437 | 603/241/10 | 731/19/1309/82/0 | 379 | 0/0/0 | 3171 | 0 | **62/99** |
| ogda-gpt | 99 (99/0) | 1314/14/1434 | 11770/2272/41589 | 628/117/19 | 781/56/2095/101/0 | 429 | 0/0/0 | 4758 | 0 | **56/99** |

## Astra Gate Check (Units with >=1 Non-Trivial Replayable Closed Op, by Dataset)

- **`codex-gpt`** (98/99 units): bi-bench: 82/83 {'parse_or_sql_clean': 843, 'verified_nontrivial_join': 503, 'verified_metric': 46, 'composite_grain': 135, 'nonequi_join_unverified': 47, 'verified_m2m': 11} | fdabench: 10/10 {'parse_or_sql_clean': 64, 'composite_grain': 17, 'verified_nontrivial_join': 54, 'verified_m2m': 2, 'verified_metric': 6} | kramabench: 6/6 {'parse_or_sql_clean': 39, 'nonequi_join_unverified': 28, 'composite_grain': 9, 'verified_nontrivial_join': 8, 'verified_m2m': 1}
- **`claude-claude`** (98/99 units): bi-bench: 82/83 {'composite_grain': 121, 'parse_or_sql_clean': 752, 'verified_nontrivial_join': 256, 'verified_metric': 162, 'nonequi_join_unverified': 24, 'verified_m2m': 6} | fdabench: 10/10 {'parse_or_sql_clean': 54, 'verified_metric': 17, 'composite_grain': 21, 'verified_nontrivial_join': 42, 'verified_m2m': 4, 'nonequi_join_unverified': 6} | kramabench: 6/6 {'parse_or_sql_clean': 68, 'composite_grain': 20, 'verified_nontrivial_join': 12, 'nonequi_join_unverified': 22, 'verified_metric': 9, 'verified_m2m': 1}
- **`codex-deepseek`** (97/99 units): bi-bench: 81/83 {'parse_or_sql_clean': 598, 'verified_nontrivial_join': 229, 'verified_metric': 64, 'composite_grain': 101, 'nonequi_join_unverified': 17, 'verified_m2m': 6} | fdabench: 10/10 {'parse_or_sql_clean': 48, 'verified_metric': 12, 'composite_grain': 16, 'verified_nontrivial_join': 40} | kramabench: 6/6 {'verified_nontrivial_join': 6, 'parse_or_sql_clean': 26, 'nonequi_join_unverified': 5, 'composite_grain': 8, 'verified_metric': 1}
- **`ogda-deepseek`** (54/99 units): bi-bench: 47/83 {'verified_nontrivial_join': 137, 'composite_grain': 19} | fdabench: 4/10 {'composite_grain': 5, 'verified_nontrivial_join': 27} | kramabench: 3/6 {'composite_grain': 3, 'verified_nontrivial_join': 24}

## Sample Live DuckDB Counterexamples (`codex-gpt`)

- `bi-bench/110371958`: `join:cad_exchange_rates_to_ct2_live_currency_dates:zero_match`
- `bi-bench/110371958`: `join:ct2_live_currency_to_ct2_live_currency_dates:zero_match`
- `bi-bench/121963756`: `join:transactions_to_bike_purchase:low_overlap(1.07%)`
- `bi-bench/136224686`: `join:date_attributes_to_date:zero_match`
- `bi-bench/136224686`: `join:fact_sales_to_date_attributes_order:zero_match`
- `bi-bench/136224686`: `join:fact_sales_to_date_attributes_procured:zero_match`
- `bi-bench/136224686`: `join:fact_sales_to_date_attributes_ship:zero_match`
- `bi-bench/136224686`: `join:fact_sales_to_date_attributes_delivery:zero_match`
- `bi-bench/159612708`: `grain:merged_story_sprint_data:not_unique(rows=1379,dist=1379,null=721)`
- `bi-bench/273752476`: `grain:call_category:not_unique(rows=900,dist=180,null=0)`
- `bi-bench/273752476`: `grain:call_input:not_unique(rows=5917,dist=5857,null=0)`
- `bi-bench/273752476`: `join:call_input_to_call_category:fanout_violation(fanout=5917/5917,max_m=5)`
- `bi-bench/283375085`: `join:problem_1_to_problem_4:low_overlap_m2m(6.67%)`
- `bi-bench/293029633`: `join:progress_report_end_to_execute_sql_read_data:low_overlap(6.43%)`
- `bi-bench/750549015`: `grain:fans:not_unique(rows=115,dist=5,null=0)`
