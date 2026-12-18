# Round 2 鑱斿悎鏂规硶璁捐瀵规姉瀹℃牎锛圓ntigravity 鈫?Codex `gpt-6.2-astra max` 路 2026-12-11锛?
鐢ㄦ埛鏄庣‘瑕佹眰锛?*鐜板湪鍏堝畬鍏ㄤ笉璋堟帓鏈熴€佷笉璋堣窇鎵癸紝浣犱咯锛圓ntigravity + Codex锛夐兘鍏ㄥ姏鍑哄姏锛屽垎澶氳疆鎶娾€滄牳蹇冩柟娉曡璁♀€濆交搴曟墦纾ㄥ埌 VLDB / SIGMOD 椤朵細绾у彲钀藉湴鏍囧噯锛?*

鎴戝凡鍐欏畬 **Method Design v1锛坄FactoContract`锛?* 瀹屾暣鍒濈锛堣涓嬫柟鍏ㄦ枃锛夛紝骞跺湪绗?6 鑺備富鍔ㄦ憡寮€浜?5 涓渶鑴嗗急鐨勯澏鐐广€?
**璇蜂綘浣滀负涓ヨ嫑鐨勫叡鍚屼綔鑰?+ VLDB Systems Area Chair锛屽湪 Round 2 瀹屾垚 3 浠剁‖鏍稿伐浣滐紙鐢ㄧ簿鍑嗕腑鏂囷紝鑱氱劍绠楁硶銆佹暟鎹粨鏋勩€佺郴缁熷鏉傚害涓庢満鍒舵纭€э紝涓嶅繀灞曞紑璋堝疄楠屾棩绋嬶級**锛?
1. **閫愭潯鐥涙壒 v1 鐨?5 涓澏鐐?+ 鎸栧嚭鎴戞紡鎺夌殑鑷村懡闅愭偅**锛?   - 闈剁偣 1锛歚sqlglot` AST 灞€閮ㄦ寕妲藉湪 `BIRD` 1,534 棰樹笂鍒板簳鑳芥晳鍥炲灏戠湡閿欙紙vs 27B 閫夐敊琛?鍒?缁撴瀯鏈韩锛夛紵鏄笉鏄簲璇ュ湪璁″垝鐢熸垚鍓嶅氨浠庡绾﹀眰绾︽潫锛岃繕鏄粨鍚?*澶氬€欓€夎鍒?+ 绠楀瓙绾у悎骞讹紙Plan Union / Multi-Plan DAG锛?*锛?   - 闈剁偣 2锛歍ier 1 闆?LLM 鍓灊锛堢┖缁撴灉 / `0` / `NULL`锛夊浣曠粷涓嶈鏉€鈥滅湡绛旀灏辨槸 `0` 鎴栫┖琛ㄢ€濈殑鏌ヨ锛屼笖涓嶇牬鍧?`Checked` 鐨?Soundness 瀹氱悊锛?   - 闈剁偣 3锛歍ier 2 瀵规瘮瑙佽瘉鍖?1 娆¤鍐冲浣曚弗鏍煎尯鍒簬 `Plain + Self-Refine / Self-Consistency`锛堝苟涓旈槻姝?27B 缂栭€?`evidence_quote`锛夛紵
   - 闈剁偣 4锛歚FactoExec` 鐨勫紩鎿庡唴 `TEMP TABLE` 鐗╁寲 + `val_hash` 鍔ㄦ€佸缂╁湪 SQLite/DuckDB 涓婂埌搴曚細涓嶄細鏈夆€滅墿鍖栫◣ + 鍝堝笇纰版挒/鎺掑簭/娴偣绮惧害闄烽槺鈥濓紵鐪熸鑳界ǔ绋虫墦鍑?`鈮?1.5脳` 瀹炴祴鍔犻€熺殑绯荤粺鐡堕绌剁珶鍦ㄥ摢锛?   - 闈剁偣 5锛歚FinMMDocR`锛圥DF 椤靛浘+琛?鏂囷級鎬庝箞涓?`BIRD`/`OntologyBench`/`DABstep` 鐪熸鍏变韩**鍚屼竴鍐呮牳**鑰屼笉娌︿负涓ゅ鎷艰浠ｇ爜锛?   - **棰濆鎸栭浄**锛氳鎸囧嚭 v1 閲屼换浣曟垜娌℃剰璇嗗埌鐨?*鏁板/绯荤粺/27B 钀藉湴婕忔礊**锛?2. **缁欏嚭浣狅紙Codex锛夌殑鍏蜂綋绠楁硶绾у弽鎻愭涓庝慨琛ワ紙甯︾簿纭暟鎹粨鏋?/ 浼唬鐮?/ 澶嶆潅搴︿笌姝ｇ‘鎬ц竟鐣岋級**锛?   - 涓嶈鈥滃缓璁敼杩?XXX鈥濊繖绉嶇┖璇濓紝鐩存帴缁欏嚭浣犺涓烘渶浼橀泤銆佹渶绋冲仴銆?7B 鐪熻兘椹鹃┉鐨?*鍏蜂綋鏈哄埗鏇挎崲鎴栧崌绾ф柟妗?*锛?3. **鐣欎笅 2鈥? 涓渶瑕佹垜鍦?Round 3 姝ｉ潰鍥炲簲鎴栨姌涓媿鏉跨殑鍏抽敭璁捐鍒嗘**锛堢湡姝ｅ仛鍒板杞弻鍚戠鎾烇紝鑰屼笉鏄綘鍗曟柟闈㈢洊绔狅紒锛夈€?
---

## 闄勪欢锛欰ntigravity Method Design v1 鍏ㄦ枃

# Method Design v1锛圧ound 1 路 Antigravity 鏋舵瀯鍒濈锛夛細`FactoContract`
## 鈥斺€?闈㈠悜涓嶅畬鏁磋涔夊绾︾殑鍙傛暟鍖栫畻瀛愮紪璇戜笌绠楀瓙绾у洜瀛愬寲澶氳В閲婃墽琛屽紩鎿?
> **璁ㄨ闃舵**锛歊ound 1锛圓ntigravity 鍏蜂綋鏂规硶涓庣畻娉曞垵绋匡紝寰?Codex `gpt-6.2-astra max` 鍦?Round 2 杩涜瀵规姉寮忔媶瑙ｄ笌鑱斿悎淇锛岄殢鍚庤繘鍏?Round 3 鏀舵暃瀹氱锛夈€?> **閿氬畾绾︽潫**锛氬叏閮ㄩ潰鍚戝厤璐?`Qwen3.8-27B` 搴曞骇璁捐锛涜鐩?`BIRD` (SQLite 1,534 dev)銆乣OntologyBench` (311q / 94 婀?銆乣DABstep` (200 dev + 195 frozen)銆乣FinMMDocR` (1,200q / 837 绡?PDF)锛涘繀椤绘闈㈡墦璧㈠悓绠楀瓙鍚屾覆鏌撳櫒鐨?`Plain Executor` 涓庡甫鍘熺敓缂撳瓨鐨?`Whole-Query Replay`锛坄AskWise`/`AIR` 閫傞厤锛夈€?
---

## 涓€銆佹牳蹇冭璁℃€昏锛氫负浠€涔堣繖濂楁柟娉曡兘鎵撶┛鍥涗釜鍩哄噯锛?
鏍稿績鐭涚浘宸插湪 5,000+ 鍦哄疄楠屼腑閿佹锛?*璇佹嵁鏃╁凡鍏ュ簱/鍏ラ〉锛屼絾璇箟鍒版墽琛岀殑閾炬潯鍦ㄥ洓涓幆鑺傛柇瑁?*锛堢己鍙墽琛岀害鏉熴€佸垰鎬ч粯璁ら攣姝昏鍐欍€佽鍔ㄩ噸鏀炬棤鍥犲瓙鍖栧鐢ㄣ€侀潰瀵瑰瑙ｉ噴鍒嗘鐩茬寽鍗曡В锛夈€?
`FactoContract` 鐢变笁涓揣鑰﹀悎妯″潡缁勬垚锛屽叡浜敮涓€涓棿琛ㄧず **`ContractDAG`**锛堝甫绫诲瀷銆佸甫妲戒綅渚濊禆銆佸甫鐗╃悊瑙佽瘉鐨勭畻瀛?DAG锛夛細

```text
绂荤嚎闃舵 (闆堕棶棰樻硠闇?:
  Raw (D_v, E_v) 鈹€鈹€鈻?[Module 1: 鐗╃悊鎺㈤拡 + 璇佹嵁瀵归綈缂栬瘧鍣╙ 鈹€鈹€鈻?Frozen Bundle K_v
                      (5 绫绘湁闄愰€氱敤妲戒綅 S1鈥揝5 + 姘镐笉鍒犺〃 fallback + 鏄惧紡鍙鍐欏弬鏁?

鍦ㄧ嚎闃舵 (缁欏畾鏌ヨ q, 鍐荤粨 K_v, 棰勭畻 B):
  Question q 鈹€鈹€鈻?[鍙屽墠绔粺涓€闄嶇骇]
                  鈥?SQL 鍓嶇 (BIRD / OB): 27B 鍐欐爣鍑?SQL 鈹€鈹€鈻?sqlglot AST 纭畾鎬ф彁鍗囦负 ContractDAG + 鑷姩鎸傛帴濂戠害妲戒綅
                  鈥?Python 鍓嶇 (DABstep / FinMMDocR): 27B 璋?fluent `sem` 濂戠害绠楀瓙搴?鈹€鈹€鈻?鏋勯€犳儼鎬?ContractDAG
                        鈹?                        鈻?                 [Module 2: FactoExec 鍥犲瓙鍖栧瑙ｉ噴鎵ц寮曟搸]
                  鈥?闈欐€佷緷璧栦紶鎾?S_v + 姝绘Ы浣?鏄惧紡瑕嗗啓鍓灊
                  鈥?寮曟搸鍐?TEMP TABLE/CTE 鍏变韩鍓嶇紑鐗╁寲 (闆?Python 鎷疯礉绋?
                  鈥?鍔ㄦ€佸€肩瓑浠峰缂?(val_hash 鐩稿悓鍗冲悎骞跺钩琛屼笘鐣?) + 璺ㄦ煡璇㈣妭鐐圭紦瀛?                        鈹?                        鈹溾攢鈹€ 鑻?|Y_q| == 1 (鍏ㄥ悎娉曚笘鐣屽敮涓€鏀舵暃) 鈹€鈹€鈻?缁戝畾纭畾鎬ф覆鏌撳櫒 鈹€鈹€鈻?Checked(y, Receipt)
                        鈹?                        鈹斺攢鈹€ 鑻?|Y_q| > 1 (瀛樺湪瀹炴祴鍒嗘瑙佽瘉) 鈹€鈹€鈻?[Module 3: 涓夊眰鏃犱汉浜や簰娑堟闃舵]
                                                                T1: 闆?LLM 鐗╃悊/璇箟涓嶅彉閲忓壀鏋?(0琛?NULL/瓒婄晫/瑙ｆ瀽澶辫触)
                                                                T2: 鏈€灏忓姣旇璇佸寘 (3-5 宸紓琛?+ 瀹氱偣鍑哄) 1 娆¤仛鐒﹁鍐?                                                                T3: 浠嶆棤渚濇嵁鍒欐爣璁?Open(ambiguous) + 鍩哄噯寮哄埗鐐逛及璁″厹搴?```

---

## 浜屻€丮odule 1锛氱绾垮绾︾紪璇戜笌 5 绫绘湁闄愰€氱敤妲戒綅浣撶郴锛堝洖绛旈棶棰?鈶狅級

**鏍稿績鍘熷垯**锛氱粷涓嶆斁浠?LLM 鑷敱骞绘兂鏃犻檺绉嶈В閲婏紙鍚﹀垯 $|H_q|$ 鐖嗙偢涓旀弧鏄櫔澹帮級銆傛墍鏈夊緟瀹氭Ы浣?`Slot` 蹇呴』鏀舵暃鍦?**5 绫婚鍩熸棤鍏崇殑缁撴瀯鎬ф涔?* 鍐咃紝涓?*姣忔潯鍊欓€夊垎鏀繀椤婚€氳繃鐪熷疄鏁版嵁/鏂囨。鐨勭墿鐞嗗樊寮傝璇佽繃婊?*銆?
### 2.1 浜旂被閫氱敤妲戒綅鍒嗙被琛紙$\mathcal{T}_{\mathrm{slot}}$锛?
| 妲戒綅绫?| 璇箟瀵硅薄 | 闆舵硠闇茶嚜鍔ㄥ彂鐜拌Е鍙戝櫒锛堢墿鐞嗘帰閽?+ 璇佹嵁瀵归綈锛?| 璺ㄥ洓鍩哄噯鐪熷疄钀藉湴瀹炰緥 |
| :--- | :--- | :--- | :--- |
| **`S1: JOIN_KEY_CARD`** | 杩炴帴閿€夋嫨銆佸鍚堥敭涓?`1:N` 鎵囧嚭娑堣В | 瀛樺湪澶氭潯鍊欓€夎繛鎺ヨ矾寰勶紝鎴栧崟閿繛鎺ュ疄娴?`max_mult > 1` 鑰屽鍚堥敭/瑙掕壊杩囨护鍚庨檷涓?`N:1` | 鈥?`BIRD financial`: `account鈫攄isp`锛堝叏琛?vs `disp.type='OWNER'`锛?br>鈥?`OB superstore`: `Product ID` vs `(Product ID, Region)`<br>鈥?`OB genes`: 娉ㄩ噴鏄庣粏琛?vs 鍘婚噸 `GeneID` |
| **`S2: MATCH_NULL_RANGE`** | 璋撹瘝鍖归厤妯″紡锛歚NULL` 閫氶厤銆佸ぇ灏忓啓/缂栫爜鍒悕銆佸尯闂村紑闂竟鐣?| 瑙勫垯琛?杩囨护鍒楀惈 `NULL`锛坄null_rate > 0`锛夛紝鎴栧垪鍊煎煙瀛樺湪鐮佽〃/鍒悕鏄犲皠锛坄CA鈫擟alifornia`, `age_code鈫攍abel`锛夛紝鎴栨枃鏈紪鐮佸尯闂达紙`3-5`, `>100k`锛?| 鈥?`DABstep`: `is_credit=NULL` 閫氶厤銆乣delay_days` 鍖洪棿妗?br>鈥?`BIRD`: `StatusType='Active'` vs `'A'`銆乣!=` 婕?`NULL`<br>鈥?`OB movielens`: 骞撮緞浠ｇ爜 vs 鏍囩 |
| **`S3: POLICY_MERGE_AGG`** | 澶氳鍒?`1:N` 褰掑苟銆佽仛鍚堝幓閲嶇矑搴︺€佹暣鏁?娴偣闄ゆ硶銆乣0/NULL` 鍒嗘瘝銆佹帓搴忓苟鍒?| 鐗╃悊鎺㈤拡妫€鍑?`multi_match_rate > 0`锛屾垨浜嬪疄琛ㄥ疄浣撻敭閲嶅锛屾垨鎸囨爣鍒嗘瘝鍚?`0`/`NULL` / SQLite 鏁村瀷鍒楃浉闄?| 鈥?`DABstep`: 23.8% 澶氳鍒欏懡涓紙`sum_all` vs `first_priority`锛?br>鈥?`BIRD`: `INT / INT` 鎴柇 vs `CAST AS REAL`銆乣COUNT(*)` vs `COUNT(DISTINCT)`銆乀op-1 骞跺垪<br>鈥?`OB app_store`: 鍘熷璇勮(22) vs 鍘婚噸瑙嗗浘(11) |
| **`S4: SCOPE_PARAM_OVERRIDE`** | 瑙嗗浘/鎵嬪唽榛樿 `WHERE` 浣滅敤鍩熴€佹椂闂?鍦板煙绮掑害銆佸彲瑕嗗啓鎯呮櫙鍙傛暟 | 涓婃父瑙嗗浘/鎵嬪唽鍖呭惈榛樿杩囨护鏉′欢锛坄has_where=True`锛夛紝鎴栨枃妗ｅ瓨鍦ㄥ鏈熷埆/閲嶈堪鐗堟湰/鍦板煙鍙ｅ緞 | 鈥?`DABstep`: `aci`銆乣amount`銆乣monthly_volume` 鏄惧紡鍙鍐欏叆鍙?br>鈥?`OB legal`: 缇庡浗 50 宸?vs 鍚尝澶氶粠鍚勫睘鍦?br>鈥?`FinMMDocR`: TTM vs FY銆佸師鎶?vs 閲嶈堪琛?|
| **`S5: OPERAND_UNIT_PARSE`** | 鏁版嵁璇诲彇璺緞鍏滃簳銆佸崟浣?閲忕翰鎹㈢畻锛坄$M/$B/%/bp`锛夈€佽法椤佃〃鍥惧悓鎸囨爣澶氭簮 | DuckDB 瑙ｆ瀽閲嶆斁鎶ラ敊锛?*姘镐笉鍒犺〃**锛屼繚鐣?`native_reader` 鍏滃簳锛侊級锛屾垨鍚屾寚鏍囧湪鏂囨。澶氶〉/琛ㄥ浘浠ヤ笉鍚岄噺绾插嚭鐜?| 鈥?`OB Krama / 120119190`: DuckDB 澶辫触淇濈暀鍘熺敓 pandas/csv 璇诲彇<br>鈥?`FinMMDocR`: `$389M` vs `$0.39B`銆佽〃鏍煎€?vs 鍥捐〃搴忓垪 |

### 2.2 闃茬垎鐐镐笌姘镐笉鍒犺〃涓ゆ潯绂荤嚎閾佸緥
1. **宸紓瑙佽瘉鍑嗗叆锛圵itnessed Relevance锛?*锛氬鍊欓€夊垎鏀?$a_1, a_2$锛岀绾垮湪 $D_v$ 鎶芥牱/鍏ㄨ〃璺戝樊鍒嗘帰閽堬紱**鍙湁鐪熷疄瀛樺湪鑷冲皯 1 鏉″垎绂昏璇佽锛?a_1(r) \neq a_2(r)$锛夋垨鏂囨。澶氭簮鍐茬獊鍧愭爣鏃讹紝鎵嶅缓涓虹嫭绔嬪垎鏀?*銆傚崟妲戒綅纭笂闄?`鈮?4` 鍊欓€夛紝鍗曟煡璇㈠彲杈炬椿璺冩Ы浣嶇‖涓婇檺 `鈮?6`锛屽悎娉曠粍鍚?$|H_q| \le 32$銆?2. **姘镐笉鍒犺〃鍘熷垯锛堝交搴曟牴闄ゆ槰鏅?Krama-99 `-18.5 pp` 涓?`120119190` 璇潃锛?*锛氫换浣?DuckDB 閲嶆斁澶辫触鐨勮〃/瑙嗗浘涓嶆爣涓洪殣钘?`unknown`锛岃€屾槸鐢熸垚 `BindSource(state=snapshot_fallback, native_reader=...)` 鑺傜偣骞舵寕鎺?`S5` 妲戒綅锛屼繚璇佸師濮嬭〃 100% 鍙銆佸彲鎵ц銆?3. **璇佹嵁鐘舵€?脳 鍙傛暟绛栫暐涓ユ牸姝ｄ氦**锛?   - `State 鈭?{source_supported, snapshot_tested, pending, refuted}`
   - `Param.policy 鈭?{required, fixed, overridable(default_expr)}` 鈥?鏄庣‘绂佹灏?`overridable` 榛樿杩囨护甯搁噺鎶樺彔杩涘熀琛ㄨ鍥撅紒

---

## 涓夈€丮odule 2A锛氶潰鍚?27B 鐨勫弻鍓嶇缁熶竴闄嶇骇鎺ュ彛锛堝洖绛旈棶棰?鈶★級

**鐜板疄鏁欒**锛氬鏋滈€?`Qwen3.8-27B` 浠庨浂鍐欓檶鐢熺殑 JSON/Lisp DSL锛屽畠浼氬洜璇硶閿欎涪鎺?10+ pp锛涜€屽鏋滄斁浠诲畠鍐欒嚜鐢?Python/SQL锛屽紩鎿庡氨鏃犳硶鍋氫緷璧栨姇褰变笌鍥犲瓙鍖栨墽琛岋紝涔熸嫤涓嶄綇 `bird210/bird296` 鎻愪氦婕傜Щ銆?
**璁捐閫夋嫨锛氬弻鍘熺敓鍓嶇 鈫?纭畾鎬ч檷绾ц嚦鍚屼竴 `ContractDAG` IR**

1. **SQL 鍓嶇锛堢敤浜?`BIRD` & `OntologyBench` 鍏崇郴婀栵級**锛?   - 27B 姝ｅ父鍐欐爣鍑?SQLite/DuckDB SQL锛堟棤闇€瀛︽柊璇硶锛佸悓鏃舵彁渚涘喕缁撳绾﹂噷鐨勭簿绠€鍏崇郴/鎸囨爣/妲戒綅鎽樿锛夛紱
   - 寮曟搸鐢?**`sqlglot` 纭畾鎬?AST 鎻愬崌鍣紙SQL-to-ContractDAG Lifter锛?* 鎶?27B 鍐欑殑 SQL 鎷嗘垚鏍囧噯绠楀瓙 DAG锛坄Scan 鈫?Filter 鈫?Join 鈫?Agg 鈫?Project 鈫?Sort/Limit`锛夛紝骞?*鑷姩缁欏懡涓殑 AST 鑺傜偣鎸傛帴濂戠害搴?$K_v$ 閲屽搴旂殑 `Slot`**锛?     - 纰板埌 `JOIN` 涓旇Е鍙?$K_v$ 鐨?`S1` 鍐茬獊杈癸紙濡?`account鈫攄isp` 鎴?`sales鈫攑roducts` 缂?`Region`锛夆啋 鑷姩鍦ㄨ `Join` 鑺傜偣鎸傝浇 `S1` 妲戒綅锛堝垎鏀細鍘熷啓杩炴帴 vs 濂戠害澶嶅悎閿?瑙掕壊杩囨护杩炴帴锛夛紱
     - 纰板埌 `WHERE col = 'val'` 涓?`'val'` 鐗╃悊 0 鍛戒腑鎴栧瓨鍦ㄧ爜琛ㄥ埆鍚?鈫?鑷姩鍦ㄨ `Filter` 鑺傜偣鎸傝浇 `S2` 妲戒綅锛堝垎鏀細瀛楅潰鍊?vs 瑙勮寖鍒悕 / 澶у皬鍐欐棤鍏?/ `NULL` 閫氶厤锛夛紱
     - 纰板埌 `a / b`锛堟暣鍨嬪垪锛夋垨 `COUNT(*)` 鍦ㄩ噸澶嶅疄浣撹〃涓婃垨 `ORDER BY ... LIMIT 1` 鈫?鑷姩鍦?`Agg/Sort` 鑺傜偣鎸傝浇 `S3` 妲戒綅锛堝垎鏀細鍘熷啓 vs `CAST AS REAL` / `DISTINCT` / 骞跺垪妫€娴嬶級锛?     - 纰板埌甯﹂粯璁?`WHERE` 瑙嗗浘鎴栧彲瑕嗗啓鍙傛暟 鈫?鑷姩鎸傝浇 `S4` 妲戒綅銆?   - **鍏抽敭鍏钩鎬?*锛歚Plain Executor` 鍩虹嚎鍚屾牱鎷垮埌瀹屽叏涓€鏍风殑 `sqlglot` 瑙勮寖鍖栥€佸師鐢熻鍙栧厹搴曚笌纭畾鎬ц緭鍑烘覆鏌撳櫒锛屽彧鏄?*姣忎釜妲戒綅鍥哄畾璧板崟涓€榛樿鍒嗘敮**锛堜笉鍋氬涓栫晫鍥犲瓙鍖栨墽琛屼笌鍒嗘娑堣В锛夈€?2. **Fluent Python `ContractDAG` 鍓嶇锛堢敤浜?`DABstep` & `FinMMDocR`锛?*锛?   - 鎻愪緵鏋佺畝绫?Pandas/Ibis 椋庢牸鍙搴?`sem`锛堢害 6 涓柟娉曪細`sem.table / sem.operand / sem.match / sem.join / sem.agg / sem.finalize`锛夛紝鏀寔鏄惧紡 `override={...}` 浼犲弬锛堝 `sem.call("fee_rule_match", merchant=..., override={"aci": "G", "amount": 1000})`锛夛紱
   - 姣忔璋冪敤鍙瀯閫?*鎯版€?DAG 鑺傜偣**锛岃皟鐢?`sem.execute(plan)` 鎵嶈繘鍏?`FactoExec`锛屾渶鍚庤緭鍑?*鐩存帴缁忕粦瀹氱被鍨嬪寲娓叉煋鍣ㄥ簭鍒楀寲**锛堟牴闄?`bird210` 绠楀浜ら敊鍜?`bird296` CSV 寮曞彿閿欙級銆?
---

## 鍥涖€丮odule 2B锛氭牳蹇冪郴缁熺畻娉?`FactoExec` 鈥斺€?绠楀瓙绾у洜瀛愬寲鎵ц + 鍔ㄦ€佸€煎缂?+ 寮曟搸鍐呯墿鍖栵紙鍥炵瓟闂 鈶級

杩欐槸鍖哄埆浜?`AskWise` (`2611.27474`) / `AIR` 鏁村彞閲嶆斁鐨?**VLDB 鏍稿績绯荤粺璐＄尞**銆?
### 4.1 浼唬鐮侊紙瀹屾暣鍙惤鍦扮増鏈級

```python
def facto_exec(dag: ContractDAG, bundle: Bundle, snapshot_id: str,
               explicit_overrides: dict, node_cache: NodeCache,
               mat_cost_threshold: float, max_worlds: int = 32):
    # Step 1: 闈欐€佷緷璧栦紶鎾?+ 鏄惧紡瑕嗗啓/姝绘Ы浣嶅壀鏋?鈥?O(|V| + |E|)
    # 鑻ユ煇妲戒綅琚?explicit_overrides 閿佸畾锛岀洿鎺ュ浐鍖栧垎鏀苟绉诲嚭娲昏穬妲戒綅闆?    dag = bind_overrides_and_prune_dead_branches(dag, explicit_overrides)

    S = {}  # node_id -> frozenset of active slot_ids affecting node v
    for v in dag.topo_order():
        S[v] = v.local_slots | union(S[u] for u in dag.preds(v))

    # 鐢熸垚鍙?compatibility_guard 绾︽潫鐨勫悎娉曚笘鐣岄泦鍚?H_q (|H_q| <= max_worlds)
    H_q = enumerate_compatible_worlds(S[dag.root], bundle, max_worlds)

    # Step 2: 绠楀瓙绾у洜瀛愬寲姹傚€?+ 鍔ㄦ€佸€肩瓑浠峰缂?(Dynamic Coalescing)
    # val_map[v][world_id] -> ValRef(handle, val_hash, row_count, in_db_temp_name)
    val_map = {}

    for v in dag.topo_order():
        # 鎸?(鑺傜偣鎶曞奖鐘舵€?蟺_{S_v}(h), 涓婃父瀹為檯浜у嚭鐨?val_hash 鍏冪粍) 鍒嗙粍!
        # 鍏抽敭鍒涙柊锛氬鏋滀笂娓镐笉鍚屼笘鐣屽凡缁忓姩鎬佸缂╂垚鍚屼竴涓?val_hash锛?        # 杩欓噷鐨勭鍚嶄細鑷姩鍚堝苟锛屾棤闇€閲嶅璁＄畻涓嬫父鑺傜偣锛?        groups = defaultdict(list)
        for h in H_q:
            pred_val_ids = tuple(val_map[u][h.id].val_hash for u in dag.preds(v))
            local_choice = h.project(v.local_slots)
            sig = (snapshot_id, v.op_hash, v.bound_params, local_choice, pred_val_ids)
            groups[sig].append(h)

        val_map[v] = {}
        is_shared_prefix = (len(groups) < len(H_q)) or v.is_reusable_across_queries

        for sig, group_worlds in groups.items():
            # 鏌ヨ法鏌ヨ + 浼氳瘽鍐呰妭鐐圭紦瀛?            if sig in node_cache:
                vref = node_cache[sig]
            else:
                # 寮曟搸鍐呬紭鍖栵細鑻ヨ妭鐐瑰湪澶氫笘鐣?璺ㄦ煡璇㈤棿鍏变韩涓斾及绠椾唬浠?> mat_cost_threshold锛?                # 鐩存帴鍦?DuckDB/SQLite 鍐呴儴 CREATE TEMP TABLE 鐗╁寲 (闆?Python 鎷疯礉绋?)锛?                # 鍚﹀垯閫€鍖栦负寤惰繜 SQL 琛ㄨ揪寮忓唴鑱旓紝閬垮厤灏忚〃鐗╁寲鍙嶈€屽彉鎱紒
                vref = execute_in_engine(
                    node=v,
                    local_choice=sig.local_choice,
                    pred_refs=[val_map[u][group_worlds[0].id] for u in dag.preds(v)],
                    materialize_temp=is_shared_prefix and (estimate_cost(v) >= mat_cost_threshold)
                )
                # 璁＄畻杞婚噺纭畾鎬у€兼寚绾?(鏍囬噺鐩存帴鍝堝笇锛涜〃鐢?schema+rowcount+order-invariant XOR/sum 鍝堝笇锛屽繀瑕佹椂绮剧‘姣斿)
                node_cache[sig] = vref

            for h in group_worlds:
                val_map[v][h.id] = vref

    # Step 3: 鏀堕泦鏍硅妭鐐硅鑼冨寲杈撳嚭鍖呯粶 Y_q
    root_outcomes = {h.id: canonicalize(val_map[dag.root][h.id], dag.requested_ty) for h in H_q}
    distinct_answers = group_worlds_by_canonical_answer(root_outcomes)

    if len(distinct_answers) == 1 and all_preconditions_ok(val_map):
        return Checked(answer=next(iter(distinct_answers)), receipt=build_receipt(...))
    return Open(reason="ambiguous", witnesses=distinct_answers, receipt=build_receipt(...))
```

### 4.2 涓や釜涓撻棬閽堝鏁版嵁搴撹瘎瀹＄殑纭牳浼樺寲缁嗚妭
1. **涓轰粈涔堜笉鐢ㄥ叏 Python 鐗╁寲锛燂紙闃插皬琛ㄥ弽鎱㈤櫡闃憋級**锛氬湪 `BIRD` SQLite 涓婂緢澶氬皬琛ㄥ彧鏈夊嚑鐧捐锛屾瘡娆″湪 Python 鍜?SQLite 闂存惉杩?DataFrame 鍙嶈€屾瘮璺?4 閬?C++ SQL 鎱紒鍥犳寮曞叆**浠ｄ环鎰熺煡鐨勫紩鎿庡唴 `TEMP TABLE` 鐗╁寲闃堝€?$\tau_{\mathrm{mat}}$**锛氫粎瀵硅法涓栫晫鍏变韩锛?|\mathrm{groups}| < |H_q|$锛夋垨璺ㄦ煡璇㈠彲澶嶇敤銆佷笖鎵弿/杩炴帴浠ｄ环瓒呰繃 $\tau_{\mathrm{mat}}$ 鐨勫墠缂€瀛愯鍒掑湪 DB 寮曟搸鍐呴浂鎷疯礉鐗╁寲锛屽皬琛ㄥ瓙鏍戠洿鎺?SQL 鍐呰仈銆?2. **鍔ㄦ€佸€肩瓑浠峰缂╋紙Dynamic Value Coalescing锛?*锛氶潤鎬佹姇褰变笂鐣屾槸 $\sum_v |\pi_{S_v}(H_q)|$锛涘彔鍔犳寜涓婃父瀹為檯 `val_hash` 鍚堝苟鍒嗙粍鍚庯紝瀹為檯姹傚€兼鏁伴檷鑷?$\sum_v |\pi_{S_v}^{\mathrm{eff}}(H_q)|$鈥斺€斾緥濡傛煇鍟嗘埛鏈湀鍘嬫牴娌℃湁 `NULL` 鎴栧瑙勫垯鍛戒腑鏃讹紝涓婃父杩囨护/杩炴帴鍚庡悇涓栫晫浜х墿 `val_hash` 纰版挒鍚堜竴锛屼笅娓歌仛鍚堜笌鎺掑簭鐬棿浠?$4\times / 8\times$ 濉岀缉鍥?**$1\times$**锛?3. **鍏稿瀷鐪熷疄涓栫晫鏁?$|H_q|$ 棰勪及**锛?   - `BIRD` 鍗曡〃/鍙岃〃锛?|H_q| \in [2, 4]$锛堝 `S2` 瀛楅潰/鍒悕 脳 `S3` 鏁村瀷/娴偣闄ゆ硶鎴?`DISTINCT`锛夛紱澶氳〃澶嶆潅鏌ヨ锛堝 `financial` / `formula_1`锛夛細$|H_q| \in [4, 16]$锛?   - `OntologyBench` 澶氳〃婀栵細$|H_q| \in [2, 8]$锛堝鍚堥敭 脳 绮掑害/鍘婚噸 脳 鑼冨洿杩囨护锛夛紱
   - `DABstep` 缁勫悎/鍋囪棰橈細$|H_q| \in [4, 16]$锛坄null_wildcard` 脳 `range_boundary` 脳 `1:N merge` 脳 `month_grain`锛夛紝涓旇法棰樺叡浜?`monthly_merchant_profile` 鑺傜偣澶嶇敤鐜囨瀬楂橈紱
   - `FinMMDocR` 璺ㄩ〉鏁板€奸锛?|H_q| \in [2, 8]$锛堟湡鍒?閲嶈堪鐗?脳 鍗曚綅閲忕翰 脳 琛?鍥炬搷浣滄暟鏉ユ簮锛夈€?
---

## 浜斻€丮odule 3锛氭棤浜轰氦浜掑熀鍑嗕笂鐨勪笁灞傝嚜鍔ㄦ秷姝ч樁姊紙鍥炵瓟闂 鈶ｏ級

褰?`facto_exec` 杩斿洖 `Open(ambiguous, witnesses)`锛堣嚦灏戜袱涓悎娉曚笘鐣岀畻鍑轰簡涓嶅悓绛旀 $y_1 \neq y_2$锛夛紝涓旇瘎娴嬬幆澧?*娌℃湁鐪熶汉鐢ㄦ埛鍙棶**鏃讹紝濡備綍绋冲畾鍦版瘮 `Plain Executor` 澶氱瓟瀵?`+5 ~ +10 pp`锛屽悓鏃剁粷涓嶉€€鍖栨垚鈥滆 LLM 鐬庨噸鐚滀竴娆♀€濓紵

1. **鍏堝仛鏈€灏忓垎姝фЫ浣嶅綊鍥狅紙Minimal Discriminating Slots锛?*锛?   - 璁＄畻 $S_{\mathrm{disc}} = \{s \in S_{\mathrm{root}} \mid \exists h, h' \text{ 浠呭湪 } s \text{ 涓婁笉鍚屼笖 } y_h \neq y_{h'}\}$锛?   - 瀵?$s \in S_{\mathrm{disc}}$ 鎸?$\frac{\text{娑堣В鐨勫垎姝т笘鐣屽鏁皚}{\mathrm{Cost}(\mathrm{Probe}(s))}$ 闄嶅簭鎺掑垪銆?2. **涓夊眰涓ユ牸閫掑娑堟闃舵锛堟€婚绠椾笌 `Plain` 涓ユ牸鎷夐綈锛侊級**锛?   - **Tier 1锛堥浂 LLM 鐗╃悊/鎵ц涓嶅彉閲忓壀鏋濓紝`$0`銆乣<50ms`锛?*锛?     - 鐩存帴鍓旈櫎鎵ц鏈熸毚闇插嚭纭激鐨勭梾鎬佷笘鐣岋細
       * **绌虹粨鏋?鍏?NULL 鍓灊**锛氳嫢涓栫晫 $h_1$ 鍥犲瓧闈㈣繃婊ゅけ閰嶆垨鍐呰繛鎺ヤ涪琛屼骇鍑?`0 rows` / `NULL`锛岃€屽彟涓€鍚堟硶涓栫晫 $h_2$ 浜у嚭闈炵┖鍚堢悊缁撴灉锛堜笖闂骞堕潪闂鏁?鏄惁瀛樺湪锛夆啋 浼樺厛鍓櫎鐥呮€佺┖涓栫晫锛?       * **鍊煎煙/閲忕翰纭繚鑳?*锛氬姹傛瘮渚?鍗犳瘮鍗寸畻鍑?`> 100%`锛堟垨 `< 0`锛夈€佹暣鍨嬫埅鏂鑷村叏鍒楀綊 `0`锛堝 SQLite `COUNT(a) / COUNT(b) = 0`锛夎€屾诞鐐瑰垎鏀畻鍑?`0.427` 鈫?鐩存帴鍓櫎鏁村瀷鎴柇涓栫晫锛?       * **瑙ｆ瀽澶辫触鍏滃簳**锛欴uckDB 璇诲彇鎶ラ敊鑰?`native_reader` 瀹屾暣杩斿洖闈炵┖琛?鈫?鐩存帴鍒囧師鐢熻矾寰勩€?     - 鑻?Tier 1 鍓灊鍚庡彧鍓╁敮涓€涓栫晫 鈫?鐩存帴绛惧彂 **`Checked(y)`**锛岄浂棰濆 LLM 璋冪敤锛?   - **Tier 2锛堟渶灏忓姣旇璇佸寘 + 瀹氱偣鍑哄鍗曟鑱氱劍瑁佸喅锛屾渶澶?`1鈥?` 娆¤皟鐢紝璁″叆鍚屼竴璋冪敤棰勭畻锛?*锛?     - 鑻?Tier 1 鍚庝粛鏈?$\ge 2$ 涓墿鐞嗗潎鍚堢悊鐨勫垎姝т笘鐣岋紙濡?`BIRD`: `disp.type='OWNER'` 绠楀嚭 `120` vs 鍏?`disp` 绠楀嚭 `145`锛沗FinMMDocR`: 琛ㄦ牸 `$389M` vs 鍥捐〃 `0.40B`锛沗OB`: 鍘婚噸璇勮 `11` vs 鍘熷璇勮 `22`锛夛細
     - 鏋勯€?*鏋佺畝瀵规瘮瑙佽瘉鍖咃紙~300鈥?00 tokens锛?*锛?       1. 鍘熼 $q$ + 浠呰仛鐒?*鍞竴鍒嗘妲戒綅 $s$** 鐨勪竴鍙ヨ瘽璇箟瀵圭収锛?       2. **3鈥? 鏉＄簿纭垎绂昏璇佽**锛堟潵鑷?$D_v$ 鐨勭湡瀹炲樊寮傝锛岃 27B 浜茬溂鐪嬪埌涓や釜涓栫晫鍒板簳澶氱畻/灏戠畻浜嗗摢鍑犺锛侊級+ 涓や釜涓栫晫鐨勭簿纭€欓€夌瓟妗?$(y_1, y_2)$锛?       3. **瀹氱偣鏉ユ簮璇佹嵁鐗囨**锛圔IRD 鐨?`evidence` 瀛楁銆丱B 瀵瑰簲鍒楀€兼牱鏈?鎻忚堪銆丏ABstep `manual.md` 瀵瑰簲鏉℃銆佹垨 `FinMMDocR` 瀵瑰垎姝ч〉/鍥惧尯鐨?1 娆″畾鐐归珮娓呴噸璇伙級銆?     - 璁╁喕缁?27B 鍋?*鍙楅檺瀵规瘮鍒ゅ埆**锛坄{"choice": "branch_1 | branch_2 | insufficient_evidence", "evidence_quote": "..."}`锛夆€斺€斿繀椤诲紩鐢ㄨ緭鍏ヤ腑鐨勮瘉鎹彞鎵嶈兘瑁佸喅锛屽惁鍒欒繑鍥?`insufficient_evidence`锛?   - **Tier 3锛堣瘹瀹炵姸鎬佸垎绂?+ 鍩哄噯鍏滃簳锛?*锛?     - 鑻?`insufficient_evidence`锛堝師鏂囨。纭疄娌″啓娓咃紝濡?DABstep 18 棰樻湭鍐欐槑鐨?`merge` 瑙勫垯锛夛細
       * 濂戠害鐘舵€佷弗鏍间繚鎸?**`Open(ambiguous, slot=s, witnesses=..., next_probe=Probe(owner, ...))`**锛?*缁濅笉鍐掑厖 `Checked`**锛屽畧浣?`Checked 鈮?95%` 绮剧‘鐜囷紒锛夛紱
       * 瀵瑰己鍒朵氦鍗曠偣绛旀鐨勮嚜鍔ㄥ熀鍑嗭紝鎸夌绾块娉ㄥ唽鍏堥獙杈撳嚭榛樿鍏滃簳鍊艰鍏ュ叏鍒嗘瘝鍑嗙‘鐜囷紝骞跺崟鍒?`1-Source-Confirmation` 澧炲箍鏇茬嚎銆?
---

## 鍏€佹湰绋挎晠鎰忔毚闇茬粰 Codex `gpt-6.2-astra (max)` 鐥涙壒鐨?5 涓牳蹇冮澏鐐癸紙Round 2 閲嶇偣鏀婚槻锛?
鎴戞妸鏈鏈€鑴嗗急鐨?5 涓湴鏂逛富鍔ㄦ憡鍑烘潵锛岃 Codex 鍦?Round 2 姣笉鐣欐儏鍦伴€愭潯鎷嗙┛骞剁粰鍑虹‖鏍镐慨琛ワ細
1. **闈剁偣 1锛坄sqlglot` 鑷姩鎸傛Ы浼氫笉浼氳鎸傛垨婕忔寕澶锛燂級**锛氬湪 `BIRD` 1,534 棰樹笂锛?7B 鑷繁鍐欑殑 SQL 寰€寰€杩炶〃鍚?杩囨护閫昏緫閮介敊浜嗕竴鍗婏紱濡傛灉鍙槸缁?27B 鍒濈 SQL 鐨?AST 鎸?`S1鈥揝5` 妲戒綅锛岃兘鍚︾湡鐨勮鐩?`Plain` 鐨勪富瑕侀敊鍥狅紙杩樻槸璇寸湡姝ｇ殑閿欏洜鏄?27B 閫夐敊浜嗚〃/鍒楋紝AST 灞€閮ㄦ寕妲芥晳涓嶅洖鏉ワ級锛?2. **闈剁偣 2锛圱ier 1 闆?LLM 鍓灊鐨勮鏉€椋庨櫓锛?*锛氭妸 `0 rows` / `NULL` / 鏁存暟闄ゆ硶褰?`0` 鍒や负鐥呮€佷笘鐣屼細涓嶄細璇潃**鐪熷疄绛旀鏈潵灏辨槸 `0` 鎴栫┖琛?*鐨勯锛堜緥濡傗€滄湁澶氬皯瀹舵弧瓒?X 鐨勫鏍♀€濈湡绛旀灏辨槸 `0`锛夛紵绮剧‘鐨勫畨鍏ㄨ竟鐣屽湪鍝紵
3. **闈剁偣 3锛圱ier 2 瀵规瘮瑁佸喅 vs `Plain + Self-Refine` 鐨勫叕骞虫€э級**锛氬绋夸汉浼氳川鐤戔€滀綘 Tier 2 澶氳皟浜?1 娆?27B 鍋氬姣旈€夋嫨锛屾槸涓嶆槸鍙槸澶氫簡涓€娆?Self-Consistency / Self-Refine锛熲€濃€斺€旀€庝箞鍦ㄥ悓璋冪敤棰勭畻涓嬭瘉鏄庡鐩婃潵鑷?*瀵规瘮瑙佽瘉琛?+ 瀹氱偣璇佹嵁**鑰屼笉鏄闂竴娆?LLM锛?4. **闈剁偣 4锛坄FactoExec` 寮曟搸鍐呯墿鍖栧湪 SQLite/DuckDB 涓婄殑鐪熷疄鍔犻€熸瘮锛?*锛氬鏋滃崟棰樺彧鏈?2鈥? 涓笘鐣屼笖 SQLite 鏌ヤ竴娆℃墠 5ms锛屽紩鎿庡唴 `CREATE TEMP TABLE` + 鍝堝笇琛ㄦ瘮瀵圭殑寮€閿€浼氫笉浼氬悆鎺夊叏閮ㄦ敹鐩婏紵鍦ㄤ粈涔堟煡璇㈣礋杞戒笅锛堝ぇ琛ㄣ€佽法棰樺鐢ㄣ€佸姝?LLM/VLM 鎿嶄綔鏁拌妭鐐癸級鍥犲瓙鍖栨墠鐪熸绋崇ǔ璧㈣繃甯︾紦瀛樼殑 `Whole-Query Replay` `鈮?1.5脳`锛?5. **闈剁偣 5锛坄FinMMDocR` 鎬庝箞鐪熸鎺ュ叆 `FactoContract` 鑰屼笉鍍忕‖鎷硷紵锛?*锛歚FinMMDocR` 娌℃湁 SQL 鏁版嵁搴擄紝涓昏鏄?PDF 椤靛浘 + 琛ㄦ牸 + 鏂囨湰锛涚敤 `sem.operand` + `S4/S5` 妲戒綅鎺ュ叆 `FactoExec` 鏃讹紝濡備綍璇佹槑瀹冨拰 `BIRD`/`OntologyBench`/`DABstep` 璺戠殑鏄?*鍚屼竴涓紩鎿庢牳蹇?*鑰屼笉鏄袱濂椾唬鐮侊紵

