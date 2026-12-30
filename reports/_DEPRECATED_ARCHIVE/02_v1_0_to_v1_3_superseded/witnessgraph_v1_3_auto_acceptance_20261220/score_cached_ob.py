"""Run the official OB report on sealed Core arms, with zero model or build calls.
Use only when prewarming is complete and the main lane has not entered A5.
The verifier checks the recorded environment fingerprint, manifest and all releases.
"""
from pathlib import Path
import json,os,sys
from wg_experiments.runners import eval_27b_ob as runner, phase3
from wg_experiments.runners.revisions import versions
from wg_experiments.validation.isolated import sandbox
assert os.environ.get('WG_NEURAL')=='0'
assert '--split' in sys.argv and sys.argv[sys.argv.index('--split')+1]=='full'
dest=Path(sys.argv[sys.argv.index('--out-dir')+1]).resolve()
assert dest.name=='ob_full99_v13_core' and not (dest/'summary.json').exists()
assert not (dest/'records.jsonl').exists()
assert 'START A5_' not in (dest.parent/'orchestrator.log').read_text()
sandbox(null_sink=True)
def frozen(args,target,arm,unit):
    assert target=='ob' and arm in ['wg_l0_full','wg_27b_auto']
    path=dest/arm/'builds'/unit.replace('/','-')
    rec=json.loads((path/'build.json').read_bytes())
    for k in ('build_revision','solver_revision','scorer_revision'):
        assert rec[k]==args.versions[k],(unit,k)
    assert (rec['unit'],rec['target'],rec['arm'])==(unit,target,arm)
    assert rec['manifest']==phase3._sources(target,unit).manifest_hash
    assert not rec['degraded'] and not any(rec['neural_usage'].values())
    tags=[('0','',''),('0','Qwen3-Embedding-0.6B','Qwen3-Reranker-4B')]
    assert rec['signature'] in {phase3.fingerprint(rec['build_revision'],target,unit,arm,rec['manifest'],tag) for tag in tags}
    print('Verified cached build',unit,arm,flush=True)
    return rec,phase3._verify(path,rec)
runner.freeze=frozen
runner.main()
