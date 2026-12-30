# WitnessGraph v1.3-Core — Targeted Audit Repair Pass 2

You are implementing **10 surgical, strictly general fixes** discovered during full line-by-line code review AND full 99-lake OB-99 L0 + 58-DB Burr-58 L0 audit of your v1.3-Core Pass 1 code.

**Hard constraints (non-negotiable)**:
- Work strictly inside `/data/workspace/yanmy/witnessgraph_v1`.
- **Zero dataset/lake/unit/column-name hardcoding** (`python -m wg_experiments.validation.leakage` MUST pass with 0 violations).
- Do NOT touch `heldout_195_frozen.jsonl`, gold ontologies, Burr groundtruth, or port `18045`. Do NOT call vLLM / 27B.
- Keep `JOIN_CANDIDATES=8`, `MAX_UCC_WIDTH=3`, `MAX_JOIN_WIDTH=3`, and all 5 v1.3-Core invariants (`I1–I5`) intact.
- Be fast, concise, and surgical — stay strictly within the 10 items below and add focused unit tests in `tests/test_v13_core.py` for every bug fixed.

---

## Context From Full Tier-2 L0 Audit (Pass 1 vs v1.2)
- **Burr-58 L0**: `58/58` valid, Macro-F1 `0.7458 -> 0.7596` (`+0.0138`, Real-4 `0.4743 -> 0.4768`, Micro-54 `0.7659 -> 0.7805`), **0 regressions**.
- **OB-99 L0**: `99/99` valid, `bi-bench` jumped `0.3406 -> 0.3504` (`+0.0098`, `parse +0.0437`, `join_sem_f1 +0.0341`, `metrics +0.0326`), **HOWEVER** specific bugs below caused sharp regressions on `fdabench` (`0.3880 -> 0.3794`, `join_sem_f1 -0.1068`, `pk -0.0500`) and several `bi-bench` lakes (`253297541`, `296511271`, `160743148`, `554151827`, `280113507`, `138368400`, `194321012`, `168584084`).

---

## Exact 10 Fixes to Implement

### Fix 1 (CRITICAL BUG) — `witnessgraph/candidates/joins.py`: `ENTITY_NAMESPACE` must NEVER bypass `range_collision` or `role_conflict`
- **Root cause**: In `discover_joins()` (around lines 589–605), when `weak = reasons <= {"VALUE", "GENERIC"}` had `risks` (`range_collision` or `role_conflict`), finding `anchor = _namespace(left, x, right, y)` (`ENTITY_NAMESPACE` from two tables sharing a noun like `teams`/`players_teams` or `product`/`associated_product`) satisfied `if not anchor ...: continue` and let `teams.{rank,year,won,lost,games,...} -> players_teams.id` and `product.segmentid -> associated_product.productid` bypass both `range_collision` and `role_conflict`!
- **Fix**: On `weak` proposals, `"range_collision"` and `"role_conflict"` are **hard rejections** — NEVER overridden by `ENTITY_NAMESPACE` (or `anchor`). Specifically:
  - Always check `if _conflict(left, x, right, y): risks.add("role_conflict")`.
  - If `"range_collision" in risks or "role_conflict" in risks`: log into `left.diagnostics["filtered_roles"]` / `left.pruned` and `continue` unconditionally.
  - Only use `_namespace()` to arbitrate `"local_namespace"` on `generic` pairs (see Fix 8).

### Fix 2 (CRITICAL BUG) — `witnessgraph/candidates/topology.py`: `_stars()` must preserve canonical `satellite -> hub` direction for single-member hubs
- **Root cause**: `_stars()` always emitted `hub -> satellite` and blocked `satellite -> hub`, even when `len(center.members) == 1` (single-member hub where `center` is globally unique, so `satellite -> center` IS a valid `STRICT_FK`). That flipped canonical child->parent FKs (`customer -> person`, `employee -> person`, `payment -> customer`, `worksin -> store`, `grades -> student`, `gradeschange -> student`), causing `bi-bench/554151827` `relations: 0.690->0.513, pk: 0.318->0.227` and `bi-bench/280113507` `hierarchy: 0.333->0.000`.
- **Fix**:
  - Distinguish **single-member hubs** (`len(center.members) == 1`, globally unique target) from **multi-member replica hubs** (`len(center.members) > 1`, where `satellite -> center` cannot be a `STRICT_FK` because identical replica files make the union non-unique `NU`):
    - When `len(center.members) == 1`: detect the star via the hub's unique center key AND emit `HUB_SATELLITE` on **`satellite -> center`** (the existing `STRICT_FK` join with `j.left == satellite, j.right == hub`!), while blocking `center -> satellite` AND all `satellite_i -> satellite_j` edges! Keep each `satellite -> center` in its own group (`grouped[j.left, j.source_cols, j.right]` or standard single-target group) so 0 satellite cliques form and child->parent orientation is 100% preserved.
    - When `len(center.members) > 1` (e.g. `Product` + `Product (2)` identical replica files): keep the exact current **`center -> satellite`** star orientation (`j.left == hub, j.right == satellite`) and block `satellite -> center` + `satellite_i -> satellite_j`.
  - Update `test_hub_member_scope_no_satellite_clique` in `tests/test_v13_core.py` to test BOTH single-member (`satellite -> widget`, `UU`) and identical multi-member replica (`widget -> satellite`, `NU`) orientations plus `divergent` (0 stars) and 0 satellite cliques!

### Fix 3 (BUG) — `witnessgraph/induction/enrichment.py` & `witnessgraph/induction/review.py`: Eliminate cross-epoch shared mutation of `traces` and `Choice`
- **Root cause**: `Enrichment.__init__` copies `base` via `replace(base, ...)` without copying `base.traces` (mutable `ReviewTrace` instances shared across Epoch 0/1/2), so if Epoch 1 or Epoch 2 mutates `trace` in `propose()` and later falls back, `base.traces` is permanently corrupted. Likewise `deterministic_review()` in `review.py` mutates `choice.values[value]` and `choice.evidence` in-place instead of replacing `pool.choices[k]` immutably as `enrichment.py:158` does.
- **Fix**:
  - In `Enrichment.__init__`: copy `traces` (`traces={k: replace(t, excluded=dict(t.excluded), comparisons=list(t.comparisons), attempted=list(t.attempted), passed=list(t.passed), new_evidence=list(t.new_evidence), stages=list(t.stages)) for k, t in base.traces.items()}`).
  - In `review.py` `deterministic_review()`: copy `values = dict(choice.values)` and set `pool.choices[k] = replace(choice, values=values, evidence=(*choice.evidence, ev))` (never mutate `choice.values` or `choice.evidence` in-place).
  - Add a unit test verifying that mutating an `Enrichment` layer's `traces` / `choices` does not mutate `base.traces` / `base.choices`.

### Fix 4 (BUG) — `witnessgraph/compiler/ob_checks.py`: Materialize `row_number() OVER ()` once in `_check_layout` for `PERIOD`
- **Root cause**: `_check_layout` constructs `N` separate `SELECT ..., row_number() OVER (), *keep FROM {parent}` queries combined by `UNION ALL`, whereas `semantic.py` computes `row_number() OVER ()` once before `CROSS JOIN LATERAL`. Under multi-threaded DuckDB scans on multi-row-group tables, unordered `row_number() OVER ()` across separate scans is non-deterministic and can falsely fail `check_multiset`.
- **Fix**: Compute `row_number() OVER ()` once in a single materialized CTE (`WITH numbered AS MATERIALIZED (SELECT *, row_number() OVER () AS __wg_rn FROM {parent}) ...`) and project `__wg_rn` across all `UNION ALL` branches (ensuring `__wg_rn` does not collide with any physical column name in `parent`).

### Fix 5 (BUG) — `witnessgraph/candidates/joins.py`: Keep `IND` evidence JSON `alignment` synchronized with `Join.alignment`
- **Root cause**: In `discover_joins()`, when `_contained_role()` updates `candidate = replace(candidate, alignment=priority)`, the `IND` evidence object created inside `measure()` still has `claim["alignment"] == 0`, breaking downstream readers of `claim["alignment"]`.
- **Fix**: Either pass/compute `_contained_role()` alignment inside `measure()` (or rebuild the `IND` evidence item with updated `alignment` when `_contained_role` upgrades it) so `candidate.alignment` and the `IND` evidence JSON `alignment` always match.

### Fix 6 (BUG) — `witnessgraph/compiler/semantic.py` & `candidates/topology.py`: Guard `PK_INHERITANCE` against out-of-order composite keys in Auto mode
- **Root cause**: `_hierarchy()` checks `set(pk) == {x for x,_ in j.pairs}` (order-insensitive) and offers `PK_INHERITANCE` in the solver domain, whereas `burr_views()` (`semantic.py`) checks `list(zip(src, dst, strict=True)) != pairs` and raises `ValueError("incompatible inherited URI")` if LLM Auto mode picks `PK_INHERITANCE` on a composite PK whose FK column order differs from PK order (or if `len(src) != len(dst)`). Also in `_inheritance_candidates()`, guard `if not child.ddl or not parent.ddl:`.
- **Fix**:
  - In `_inheritance_candidates()`: add `if not child.ddl or not parent.ddl: continue`.
  - In `_hierarchy()`: only include `"PK_INHERITANCE"` in `options` when `len(j.pairs) == len(rel.physical(rel.ddl.primary_key)) == len(target.physical(target.ddl.primary_key))` and the ordered mapping is compatible (`dict(zip(rel.physical(rel.ddl.primary_key), target.physical(target.ddl.primary_key))) == dict(j.pairs)` or single-column PK); and in `burr_views()`, verify `len(src) == len(dst)` and `dict(zip(src, dst)) == dict(pairs)` (preserving order safety without crashing on benign composite-key permutation).

### Fix 7 (BUG) — `witnessgraph/induction/review.py`: Run `T2` redundant-rival pruning BEFORE `T1`/`T3` uniqueness checks
- **Root cause**: In `_tests()`, `T1` and `T3a/b/c` run against the unpruned `trace.feasible_rivals`, and `T2` removals are only yielded afterward — so when a 3-rival slot has 1 `T2`-redundant rival blocking `T1` full coverage or `T3` uniqueness, `T2` cannot help disambiguate.
- **Fix**:
  - Run `T2` first on `rivals` to collect redundant rivals `removed`, yielding `("T2", j.id, proof)` for each.
  - Then run `T1` and `T3a/b/c` on `remaining = [j for j in rivals if j.id not in removed]` (if `len(remaining) >= 1`? Wait: keep the strict scientific invariant that `T2` alone NEVER promotes an unproven remaining rival! Only if a positive distinguishing test `T1` or `T3a/b/c` yields a unique winner among `remaining` — and for `T1`, requires `len(remaining) >= 2` so there is still an actual rival counterexample — emit the positive evidence!).
  - Preserve `test_independent_context_only_removes_redundant_candidate` 100%: when `T2` removes 1 of 2 rivals and no `T1`/`T3` positive witness exists, assignment MUST stay `"OFF"`. Add a 3-rival unit test where `T2` prunes 1 redundant rival that had blocked `T3a` or `T1` uniqueness, allowing the positive test to cleanly resolve the slot!

### Fix 8 (OVER-DEFENSIVE) — `witnessgraph/candidates/joins.py`: Distinguish non-PK generic FKs from PK-to-PK local surrogate collisions
- **Evidence**: Full OB-99 L0 showed `if generic: if not anchor or all(d and d[2]): risks.add("local_namespace")` killed genuine non-PK foreign keys `tags.id -> torrents.id` (`fdabench/music_tracker`: `join_sem_f1 1.000->0.000`, `pk 0.500->0.000`, `tags.id` is non-PK and non-dense `59,853/75,719`) and all 4 non-PK opaque string `*.id -> project_facts.id` FKs in `bi-bench/253297541` (`join_sem_f1 0.389->0.077`), whereas 100% of false-positive generic `id=id`/`index=index` collisions across all 99 lakes had `left_is_pk=True`, OR `_words(x) == "index"`, OR `left` dense sequential integers (`ld and ld[2]`), OR an actively disagreeing shared description column!
- **Fix**:
  - Define `left_is_pk = any(k.columns == (x,) and k.valid and not k.nullable for k in left.keys)` and `ld, rd = _integer_domain(left, x), _integer_domain(right, y)`.
  - Add a clean helper `_descriptor_contradiction(left, x, right, y)` that checks whether `left` and `right` share a non-synthetic description column (`set(_parts(col)) & {"name","description","label","title","email"}`, compatible types, non-empty, `ndv >= 3` on matched rows) whose values disagree on matched keys (`not values.equals(...)` or match rate `< 0.5`).
  - For `generic` pairs (`len(pairs)==1 and _words(x)==_words(y) and _words(y) in _GENERIC`):
    - If `all(d and d[2] for d in (ld, rd))` or `_descriptor_contradiction(left, x, right, y)`: ALWAYS mark `local_namespace` (reject!).
    - Else if `left_is_pk` or `_words(x) == "index"` or (ld and ld[2]): require `anchor` (`_namespace(left, x, right, y)`); if not `anchor`, mark `local_namespace` (reject!).
    - Else (`not left_is_pk`, `_words(x) != "index"`, `not (ld and ld[2])`, no descriptor contradiction, and `"VALUE"` proposed it without `range_collision`/`role_conflict`): allow it to proceed to exact `measure()` (`STRICT_FK` / `PARTIAL_REF`, `matched_distinct >= MIN_MATCHED_KEYS`)!
  - Verify `test_generic_id_namespace` still passes all 3 parametrized cases (`(False,True,True)`, `(True,True,False)`, `(False,False,False)`), AND add a unit test verifying a non-PK non-dense `tags.id -> torrents.id` (no shared description column) succeeds while a PK-to-PK `a.id -> b.id` and non-PK dense `Index -> Index` are still rejected!

### Fix 9 (OVER-DEFENSIVE) — `witnessgraph/candidates/keys.py` & `candidates/joins.py`: Do not classify real `Column1/Column2/Column3` headers as synthetic
- **Evidence**: `bi-bench/296511271` (`Table 2.csv`, `Table22.csv`) has literal non-empty CSV headers `Column1, Column2, Column3` (`h.raw == "Column1"`), which were falsely wiped by `re.fullmatch(r"column\d+", "".join(tokens(h.name)))` (`join_sem_f1: 0.600->0.444`, `pk: 0.237->0.211`), whereas every recovery-generated blank column in `kramabench/legal` has `h.raw == ""` and `h.path == ("",)` AND uses 3+ digits (`column_001`..`column_005`).
- **Fix**:
  - In `keys.py` (`Relation.__post_init__`): classify `h.name` as `synthetic` iff `(not h.raw.strip() and not any(p.strip() for p in h.path))` OR `re.fullmatch(r"column\d{3,}", "".join(tokens(h.name)))` (3+ digits!).
  - In `joins.py` (`_match()`): match the same rule `re.fullmatch(r"column\d{3,}", s)` instead of `r"column\d+"`.
  - Keep `test_synthetic_columns_are_not_semantic_roles` passing 100% AND add a positive control test that non-empty headers `Column1, Column2, Column3` are NOT treated as synthetic!

### Fix 10 (OVER-DEFENSIVE) — `witnessgraph/candidates/joins.py`: Fix compound-token singularization mismatch, qualified-suffix fallback, and non-PK `name=name` lookup
- **Evidence**:
  1. `bi-bench/160743148`: `_words("sales_person_id") = "salepersonid" != "salespersonid" = _words("salesperson_id")` broke `_match` and triggered `_conflict` (`join_sem_f1: 1.000->0.889`).
  2. `bi-bench/280113507`: Deleting v1.2's `x.endswith(y)` suffix match killed `staffcontract.cstaffid -> staff.staffid` and `staffpermanent.pstaffid -> staff.staffid`.
  3. `bi-bench/168584084`: Unconditionally putting `"name"` into `_conflict()` killed valid non-PK string lookup `ipl_matches.name -> team_key.name` (`join_sem_f1: 0.455->0.419`).
- **Fix**:
  1. Add a compound raw form helper `_compound(name)` (`w = "".join(tokens(name)); return w if w.endswith(("ss","us","is","ies")) else w.removesuffix("s")`): in `_match()`, if `x == y` OR `_compound(source) == _compound(target)` (and not in `_GENERIC|{"name","value","number"}`), return match score (`8`/`5` for compound match, `9`/`6` for exact token match); and in `_conflict()`, return `False` if `_compound(x) == _compound(y)` (not in `_GENERIC|{"name","value","number"}`).
  2. In `_match()`, restore the safe qualified-suffix fallback for non-self-ref identifier targets: `if not self_ref and len(y) > 3 and x.endswith(y) and identifier(target) and not (set(_parts(source)) & (_NON_ENTITY | _TIME)): return 5`.
  3. In `_conflict()`, keep `{"value", "number"}` always blocked, and block `_words(x) == _words(y) == "name"` ONLY when `left` ALSO has `x` as a unique key (`any(k.columns == (x,) and k.valid and not k.nullable for k in left.keys)` — preventing bidirectional PK-to-PK `name=name` false links like Burr `unit_030` while allowing genuine M:1 string lookups like `ipl_matches.name -> team_key.name`).

---

## Required Verification Before Exiting
1. Run full `pytest` (`PYTHONPATH=/data/workspace/yanmy/witnessgraph_v1 /data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/python -m pytest -q`) — **100% pass, 0 failures, 0 errors**.
2. Run a quick targeted L0 check (~30s) on the 8 repaired lakes (`fdabench/music_tracker`, `fdabench/professional_basketball`, `bi-bench/253297541`, `bi-bench/296511271`, `bi-bench/160743148`, `bi-bench/554151827`, `bi-bench/280113507`, `bi-bench/168584084`) plus `kramabench/legal` and `bi-bench/121963756`, `bi-bench/111676720`, `bi-bench/151159190` to confirm every regression is fixed without hurting any Tier-1 win.
3. Write a concise summary report to `/data/workspace/yanmy/witnessgraph_v1/V1_3_CORE_REPAIR2_REPORT.md` listing exact edits, test counts, and targeted check results.
4. **Do NOT run `leakage.py` or full OB-99 / Burr-58 yourself** — the auditor will run `leakage.py` (14 min) and full OB-99 L0 + Burr-58 L0 immediately after you exit to conserve quota! (Still ensure your code has zero dataset/lake/column hardcoding so `leakage.py` passes with 0 violations.)
