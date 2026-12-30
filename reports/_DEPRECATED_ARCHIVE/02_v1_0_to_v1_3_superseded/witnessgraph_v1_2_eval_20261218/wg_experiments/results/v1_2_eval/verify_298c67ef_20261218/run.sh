#!/bin/bash
set -eu
PY=/data/workspace/yanmy/witnessgraph_baselines_20261213/.venv/bin/python
JOB="$PWD/wg_experiments/results/v1_2_eval/verify_298c67ef_20261218"
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD" NO_PROXY=127.0.0.1,localhost,::1 no_proxy=127.0.0.1,localhost,::1 TMPDIR="$PWD/.tmp" TMP="$PWD/.tmp" TEMP="$PWD/.tmp" XDG_CACHE_HOME="$PWD/.tmp/cache" 
set -o pipefail
exec 9>"$JOB/run.lock"
flock -n 9 || exit 76
mark() { printf '%s %s\n' "$(date -Is)" "$*" | tee -a "$JOB/events.log" > "$JOB/state.tmp"; mv "$JOB/state.tmp" "$JOB/state.txt"; }
trap 'rc=$?; if [ "$rc" != 0 ]; then mark "STOP code=$rc at=$stage"; fi' EXIT
stage=preflight
test "$(cat "$JOB/logs/pytest.exit")" = 0
grep -q '1104 passed' "$JOB/logs/pytest.log"
"$PY" -B -c 'from wg_experiments.validation.leakage import imports; n=imports(); print("modules",n); assert n>=45'
check_rev() {
 "$PY" -B - <<'PY'
from wg_experiments.runners.revisions import versions
for name,expected in (('ob','298c67ef6e856385bc6900316d6222e37da1d685e514b276589552bacbac42bb'),('burr','81b888cfeeb5272207dcab3516077ea33a785dfa08f8a64074bf01525bb88850'),('dab','06e162fa5ab9ca6ee3b0971a7688bf175b032f31ca6ceac36f29c458f344d588')):
    v=versions(name,"readable_indexed" if name=='dab' else None)
    assert v['build_revision']==expected, (name,'build changed')
    print(name,v['build_revision'],v['solver_revision'],v['scorer_revision'])
PY
}
mark "START pid=$$"
for target in burr dab; do
 stage=$target
 check_rev > "$JOB/logs/$target.provenance"
 if [ "$target" = burr ]; then
  output="$JOB/burr_full58"
  args=(--split full --arms wg_l0_full wg_27b_auto)
 else
  output="$JOB/dab_open200"
  args=(--split open200 --view readable_indexed --arms wg_27b_auto)
 fi
 test ! -e "$output"
 if pgrep -u "$(id -u)" -f '[w]g_experiments[.]runners[.]eval_27b_(burr|dab)' > /dev/null; then mark "DUPLICATE_RISK $target"; exit 77; fi
 mark "CHECK_MODEL $target"
 url=$("$PY" -B -c 'from witnessgraph.induction.client import discover_endpoint;print(discover_endpoint("http://127.0.0.1:18188/v1"))')
 case "$url" in http://127.0.0.1:18188/v1|http://127.0.0.1:18166/v1|http://127.0.0.1:18080/v1) ;; *) exit 78 ;; esac
 mark "RUN $target url=$url workers=4"
 timeout -k 30s 4h "$PY" -B -u -m "wg_experiments.runners.eval_27b_$target" "${args[@]}" --workers 4 --base-url "$url" --out-dir "$output" > "$JOB/logs/$target.log" 2>&1 &
 task=$!
 echo "$task" > "$JOB/$target.pid"
 wait "$task"
 check_rev > "$JOB/logs/$target.after"
 cmp "$JOB/logs/$target.provenance" "$JOB/logs/$target.after"
 "$PY" -B - "$target" "$output" <<'PY'
from pathlib import Path
import sys,json
from collections import Counter
from wg_experiments.runners.revisions import intact,versions
t,folder=sys.argv[1],Path(sys.argv[2])
v=versions(t,'readable_indexed' if t=='dab' else None)
m=json.loads((folder/'summary.json').read_text())
r=[json.loads(s) for s in (folder/'records.jsonl').read_text().splitlines() if s.strip()]
assert all(intact(x) and all(x[f]==v[f]for f in ('build_revision','solver_revision','scorer_revision'))for x in r)
assert set(m)==({'wg_27b_auto','wg_l0_full'} if t=='burr' else {'wg_27b_auto'})
for a,z in m.items():
    rows=[x for x in r if x['arm']==a]
    key='unit' if t=='burr' else 'task_id'
    assert len(rows)==len({str(x[key])for x in rows})==(58 if t=='burr' else 200)
    assert z.get('errors')==0 and all(not b.get('degraded') for b in z['builds'])
    if t=='burr':
        assert z['valid']==58 and all(x['score']['valid'] for x in rows)
        print(t,a,z['mapping']['macro_f1'])
    else:
        assert z['split']=='open200' and z['view']=='readable_indexed'
        for k in ('official_correct','audited_ext_correct'):assert sum(x[k]for x in rows)==z['overall'][k]
        print(t,a,z['overall'],Counter(x['status']for x in rows))
PY
 mark "VERIFIED $target"
done
mark "DONE"
