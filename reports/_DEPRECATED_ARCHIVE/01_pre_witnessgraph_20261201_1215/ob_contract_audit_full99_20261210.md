# Zero-Leakage DuckDB Dual-Axis Contract Audit (99 Built T2 Units x 12 Builders = 1188 Slots)

| Config | Slots (ok/inv) | Parse V/R/U | Fld Ren/Ref | Grain V/R | Join V/FanR/OthR/CmpU/M2M | NT-Join | Met V/R | CondM | WHERE-DS | Units w/ >=1 NT-Op |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| auto_ontology-deepseek | 99 (98/0) | 1079/22/1 | 7076/117 | 0/0 | 372/6/6/0/0 | 110 | 0/0 | 0 | 0 | **27/99** |
| auto_ontology-glm | 99 (98/0) | 1081/22/1 | 7142/118 | 0/0 | 339/9/14/0/0 | 89 | 0/0 | 0 | 0 | **27/99** |
| auto_ontology-gpt | 99 (97/0) | 1052/21/1 | 7000/115 | 0/0 | 344/5/25/0/0 | 110 | 0/0 | 0 | 0 | **27/99** |
| claude-claude | 99 (86/12) | 947/35/11 | 0/1014 | 692/220 | 528/4/191/193/16 | 203 | 420/100 | 0 | 47 | **90/99** |
| claude-deepseek | 99 (79/20) | 913/50/13 | 33/2064 | 520/375 | 353/25/367/152/7 | 147 | 352/182 | 0 | 62 | **81/99** |
| claude-glm | 99 (88/11) | 947/63/10 | 14/1270 | 618/293 | 455/12/312/160/10 | 175 | 357/108 | 0 | 25 | **79/99** |
| codex-deepseek | 99 (99/0) | 907/65/13 | 91/2551 | 451/444 | 352/4/465/132/14 | 123 | 185/153 | 0 | 60 | **68/99** |
| codex-glm | 99 (84/1) | 864/41/16 | 65/1221 | 495/349 | 400/19/380/177/9 | 144 | 152/43 | 0 | 75 | **67/99** |
| codex-gpt | 99 (98/1) | 988/75/18 | 0/2174 | 627/351 | 681/35/413/252/15 | 290 | 179/40 | 0 | 120 | **78/99** |
| ogda-deepseek | 99 (99/0) | 1165/21/1443 | 9857/1302 | 650/249 | 527/30/1851/206/0 | 176 | 0/0 | 0 | 0 | **54/99** |
| ogda-glm | 99 (99/0) | 1171/23/1418 | 9833/2028 | 599/238 | 516/19/1335/273/0 | 199 | 0/0 | 0 | 0 | **59/99** |
| ogda-gpt | 99 (99/0) | 1290/38/1434 | 11457/2620 | 626/117 | 544/53/2132/304/0 | 207 | 0/0 | 0 | 0 | **51/99** |

## Astra Gate Check (Units with >=1 Non-Trivial Replayable Closed Op, by Dataset)

- **`codex-gpt`** (78/99 units): bi-bench: 64/83 {'composite_grain': 76, 'verified_nontrivial_join': 250, 'nonequi_join_unverified': 46, 'parse_union_or_clean': 5, 'verified_m2m': 8, 'verified_metric': 34} | fdabench: 9/10 {'composite_grain': 18, 'verified_nontrivial_join': 38, 'verified_m2m': 2, 'verified_metric': 6} | kramabench: 5/6 {'parse_union_or_clean': 21, 'nonequi_join_unverified': 11, 'composite_grain': 1, 'verified_nontrivial_join': 2}
- **`claude-claude`** (90/99 units): bi-bench: 74/83 {'composite_grain': 86, 'verified_nontrivial_join': 174, 'verified_metric': 140, 'parse_union_or_clean': 6, 'nonequi_join_unverified': 24, 'verified_m2m': 6} | fdabench: 10/10 {'verified_metric': 17, 'composite_grain': 21, 'verified_nontrivial_join': 26, 'verified_m2m': 4, 'parse_union_or_clean': 1, 'nonequi_join_unverified': 6} | kramabench: 6/6 {'parse_union_or_clean': 16, 'nonequi_join_unverified': 13, 'composite_grain': 4, 'verified_nontrivial_join': 3, 'verified_m2m': 1, 'verified_metric': 6}
- **`codex-deepseek`** (68/99 units): bi-bench: 53/83 {'verified_nontrivial_join': 99, 'verified_metric': 41, 'parse_union_or_clean': 19, 'nonequi_join_unverified': 17, 'verified_m2m': 7, 'composite_grain': 43} | fdabench: 10/10 {'verified_metric': 12, 'composite_grain': 16, 'verified_nontrivial_join': 24, 'parse_union_or_clean': 1} | kramabench: 5/6 {'parse_union_or_clean': 14, 'composite_grain': 3, 'nonequi_join_unverified': 5}
- **`ogda-deepseek`** (54/99 units): bi-bench: 46/83 {'verified_nontrivial_join': 134, 'composite_grain': 18} | fdabench: 5/10 {'composite_grain': 5, 'verified_nontrivial_join': 17} | kramabench: 3/6 {'verified_nontrivial_join': 25, 'composite_grain': 3}

## Sample Live DuckDB Counterexamples (`codex-gpt`)

- `bi-bench/110371958`: `grain_not_unique:cad_exchange_series:['id'](rows=172,dist=165,null=2)`
- `bi-bench/103098579`: `grain_not_unique:product_subcategories:['SubCategory'](rows=606,dist=38,null=209)`
- `bi-bench/103098579`: `grain_not_unique:calendar_months:['MonthYearLong'](rows=1461,dist=48,null=0)`
- `bi-bench/113826403`: `grain_not_unique:operations:['Date', 'Store', 'Spending Category'](rows=3029,dist=3025,null=5)`
- `bi-bench/149483118`: `grain_not_unique:background_information:['responseID_primary key_cleaned'](rows=844,dist=844,null=1)`
- `bi-bench/149483118`: `grain_not_unique:salary_analysis:['responseID_primary key_cleaned'](rows=847,dist=847,null=1)`
- `bi-bench/151159190`: `grain_not_unique:store_geography:['StoreGeographySK'](rows=63,dist=52,null=0)`
- `bi-bench/151159190`: `join_fanout:stores_to_store_geography(stores.['StoreGeographySK']->store_geography.['StoreGeographySK'],fanout=20/63,max_m=3)`
- `bi-bench/151159190`: `join_fanout:sales_territories_to_store_geography(sales_territories.['SalesTerritoryGeographySK']->store_geography.['StoreGeographySK'],fanout=9/265,max_m=3)`
- `bi-bench/181749291-1`: `grain_not_unique:hopkins:['Country/Region', 'Province/State', 'date'](rows=99731,dist=99731,null=66993)`
- `bi-bench/181749291-1`: `grain_not_unique:ecdc:['Country/Region', 'date'](rows=63000,dist=62902,null=0)`
- `bi-bench/280113507`: `grain_not_unique:course_catalog:['CourseID', 'CampusID'](rows=1017,dist=37,null=0)`
- `bi-bench/254342705`: `grain_not_unique:fars_85_99:['YEAR', 'ST_CASE'](rows=574665,dist=574651,null=15)`
- `bi-bench/254342705`: `grain_not_unique:fars_00_14:['YEAR', 'ST_CASE'](rows=522611,dist=371212,null=15)`
- `bi-bench/940663376`: `grain_not_unique:orders:['OrderNo'](rows=740,dist=185,null=0)`
