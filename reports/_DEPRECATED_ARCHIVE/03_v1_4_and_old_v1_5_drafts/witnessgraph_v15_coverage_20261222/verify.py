import csv,json,hashlib,subprocess
from pathlib import Path
here=Path(__file__).resolve().parent
r=json.loads((here/'status.json').read_bytes())
commit=r['commit']
main=here.parents[1]/('wg_v15_cov_'+commit[:10])
out=here/(commit[:10]+'-full')
tests=here.parents[1]/('wg_v15_ctests_'+commit[:7])
def read(p):return list(csv.DictReader(p.open()))
assert all(j['rc']==0 and j['built']==(99 if k.endswith('ob') else 58) for k,j in r['jobs'].items()) and len(r['jobs'])==8
for d in [main,tests]:
 assert subprocess.check_output(['git','rev-parse','HEAD'],cwd=d,text=True).strip()==commit
 assert not subprocess.check_output(['git','status','--porcelain','--untracked-files=no'],cwd=d,text=True).strip()
assert '1291 passed' in (here/'tests-isolated.log').read_text() and 'verified 628' in (out/'rescore.log').read_text()
rows=read(out/'activity.csv')
assert len(rows)==628 and len(read(out/'impact.csv'))==471
probes=read(here/'funnel.csv')
pidx={('C' if i['arm']=='probe' else 'D',i['suite'],i['unit']):i['digest'] for i in probes}
match=sum(pidx.get((i['arm'],i['suite'],i['unit']))==i['hash'] for i in rows)
assert match==314,match
metrics=read(out/'summary.csv')
assert len(metrics)==8
assert all(i['roles']==i['candidates'] for i in metrics)
q=dict(status='verified',commit=commit,builds=len(rows),pytest_isolated=1291,full_replay_matches=match,burr_rescored=232,ob_reused=sum(int(i['official_reused']) for i in rows),ob_rescored=396-sum(int(i['official_reused']) for i in rows),initial_batch_status=r['status'],note='All 8 build jobs passed. First test run hit thread quota; full suite reran on same revision in isolated unit. Fixed collector argv and re-ran score aggregation independently.')
q['sha256']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [*out.glob('*.csv'),here/'tests-isolated.log',here/'funnel.csv',out/'rescore.log']}
print({k:v for k,v in q.items() if k!='sha256'})
(out/'validation.json').write_text(json.dumps(q,indent=2))
