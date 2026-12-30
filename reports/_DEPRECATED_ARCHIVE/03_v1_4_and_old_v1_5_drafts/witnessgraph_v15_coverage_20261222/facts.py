import csv,json
from pathlib import Path
run=Path(__file__).resolve().parent
work=run.parents[1]
out=run/'466fb489a1-full'
data=work/'wg_v15_cov_466fb489a1/wg_experiments/results'
prev=work/'wg_v15_full_d3fb9b9f79/wg_experiments/results/T1/ob/wg_l0_full/scores-11metrics/runs.jsonl'
def readob(f):
 rows={}
 for x in map(json.loads,f.open()):
  s=x['score']
  rows[x['dataset']+'/'+x['unit']]={m+'_'+k:r[k] for m,r in [('concept',s['concepts']),('relation',s['layers']['relations'])] for k in ('tp','pred')}
 return rows
def readb(a):return {r['unit']:r['score'] for r in map(json.loads,(data/a/'burr/records.jsonl').open())}
base=readob(prev)
burr=readb('C')
cases=[]; real=[]; claims=[]
for a in ['D','T','DT']:
 delta=readob(data/a/'ob/delta/scores-11metrics/runs.jsonl')
 for u,m in sorted(delta.items()):
  cases.append(dict(arm=a,unit=u,**{k:v-base[u][k] for k,v in m.items()}))
 for u,r in readb(a).items():
  if r['pred_counts']!=burr[u]['pred_counts'] or r['mapping_based']!=burr[u]['mapping_based']:
   for arm,v in [('C',burr[u]),(a,r)]:
    c=dict(arm=arm,unit=u,**v['pred_counts'],**v['mapping_based'])
    if c not in real:real.append(c)
for p in (data/'D').glob('*/wg_l0_full/builds/*/snapshots/*/patch.json'):
 for x in json.loads(p.read_bytes())['objects']:
  if x.get('test')=='PARTITION_EQUIVALENCE':
   claims.append(dict(unit=p.parts[-4],support=str(x['support']),**json.loads(x['claim'])))
for name,rows in [('ob_changes.csv',cases),('burr_changes.csv',real),('discovery_evidence.csv',claims)]:
 with (out/name).open('w') as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
