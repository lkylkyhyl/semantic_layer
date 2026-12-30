# WitnessGraph v1.2 Automated Gate Repair Pass

The previous v1.2 implementation round left one or more verification gates failing (see `/data/workspace/yanmy/witnessgraph_v1/.tmp/v12_gate_failure.log`).

## Your Task (Fast, Surgical, Minimum-Token Repair)
1. Read `/data/workspace/yanmy/witnessgraph_v1/.tmp/v12_gate_failure.log` to inspect the exact failing pytest / leakage / OB smoke / Burr smoke error.
2. Fix ONLY the root cause cleanly without reverting v1.2 capabilities or adding benchmark-specific hacks or violating leakage invariants.
3. Re-run ALL verification gates and confirm exit code 0:
   - `/data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/python -B -m pytest -q tests/`
   - `/data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/python -B -c "from wg_experiments.validation.leakage import imports; assert imports() >= 45"`
   - Burr & OB `--smoke` checks on `http://127.0.0.1:18188/v1` (NEVER `18045`).
4. Update `/data/workspace/yanmy/witnessgraph_v1/V1_2_IMPL_REPORT.md` with the repair note and exit cleanly.
