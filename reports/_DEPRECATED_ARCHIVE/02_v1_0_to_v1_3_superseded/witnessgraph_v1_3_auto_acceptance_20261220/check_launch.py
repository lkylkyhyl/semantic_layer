"""Prepare and test a launcher-only fix for disabled-neural names; do not touch the checkout."""
import hashlib,json,difflib,os
from pathlib import Path
from wg_experiments.runners import phase3
from unittest.mock import patch
from types import SimpleNamespace
out=Path(__file__).parent
src=Path('wg_experiments/runners/phase3.py')
x=src.read_text()
assert hashlib.sha256(x.encode()).hexdigest()=='a33bf6bae554e56c133c13270bd47f561d1bc9a960d69322e650681b5e75a7e7'
orig='''    subprocess.run([sys.executable,"-B","-m","wg_experiments.runners.phase3"],cwd=ROOT,
                   input=json.dumps(job),text=True,check=True)'''
new='''    # Disabled neural services: preserve an existing build's empty model-name
    # environment. The worker still checks revision, physical manifest, full
    # signature, degradation and the entire release chain before any resume.
    env = os.environ.copy()
    marker = directory/"build.json"
    if env.get("WG_NEURAL","0")=="0" and marker.is_file():
        previous = json.loads(marker.read_bytes())
        unconfigured = fingerprint(args.versions["build_revision"],target,unit,arm,
                                   previous["manifest"],("0","",""))
        if previous["signature"]==unconfigured and not any(previous.get("neural_usage",{}).values()):
            env.pop("WG_EMBED_MODEL",None)
            env.pop("WG_RERANK_MODEL",None)
    subprocess.run([sys.executable,"-B","-m","wg_experiments.runners.phase3"],cwd=ROOT,
                   input=json.dumps(job),text=True,check=True,env=env)'''
assert x.count(orig)==1
y=x.replace(orig,new)
compile(y,str(src),'exec')
ns=vars(phase3).copy()
exec(y[y.index('def freeze('):y.index('def build_stats(')],ns)
path=Path('wg_experiments/results/v1_3_final_3f51de3/ob_full99_v13_core')
unit='bi-bench/101102807'
for arm in ['wg_l0_full','wg_27b_auto']:
    t=json.loads((path/arm/'builds'/unit.replace('/','-')/'build.json').read_bytes())
    for mode in ['0','1']:
        for rev in [t['build_revision'],'changed']:
            args=SimpleNamespace(out_dir=path,workers=4,base_url='auto',versions=dict(build_revision=rev))
            with patch.dict(os.environ,WG_NEURAL=mode,WG_EMBED_MODEL='Qwen3-Embedding-0.6B',WG_RERANK_MODEL='Qwen3-Reranker-4B'),patch.object(phase3.subprocess,'run') as launch:
                info,folder=ns['freeze'](args,'ob',arm,unit)
                e=launch.call_args.kwargs['env']
                assert ('WG_EMBED_MODEL' not in e)==(mode=='0' and rev!='changed' and arm=='wg_27b_auto')
                assert e['WG_NEURAL']==mode
                assert 'WG_EMBED_MODEL' in os.environ
                print(arm,mode,rev[:8],e.get('WG_EMBED_MODEL','unset'),info['snapshot_id'][:16])
(out/'phase3.cache.patch').write_text(''.join(difflib.unified_diff(x.splitlines(True),y.splitlines(True),'a/'+str(src),'b/'+str(src))))
