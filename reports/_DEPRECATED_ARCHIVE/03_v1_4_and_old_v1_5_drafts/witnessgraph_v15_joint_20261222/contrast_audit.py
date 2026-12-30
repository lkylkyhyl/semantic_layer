from pathlib import Path
from collections import Counter, defaultdict
import sys,json,csv
base=Path(__file__).resolve().parents[2]
out=Path(sys.argv[1]).resolve()
new=(out/'commit').read_text().strip()[:10]
def load(path):return list(csv.DictReader(path.open()))
def save(name,rows):
 with (out/name).open('w') as f:
  w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
hist={r['unit']:r for r in load(base/'wg_v15_run/decomp_lakes.csv')}
orig={r['unit']:r['score']['mapping_based']['macro_f1'] for r in map(json.loads,open(base/'wg_v15_control/wg_experiments/results/v15_all_873c7c1_control/burr/records.jsonl'))}
diags=load(base/'wg_v15_run/joint/d3fb9b9f79-full/role_diagnostics.csv')
evidence=[]
for suite in ('ob','burr'):
 data=load(out/(suite+'_paired.csv'))
 sizes=Counter(x['group'] for x in data)
 metric='objective' if suite=='ob' else 'macro_f1'
 for row in data:
  u=row['unit'];name=u.replace('/','-')
  info=[x for x in diags if x['unit']==name and x['suite']==suite]
  weight=1/(len(sizes)*sizes[row['group']]) if suite=='ob' else 1/len(data)
  scores={a:float(row[a+'_'+metric]) for a in ('T0','T1','T2','T3','T4')}
  x=dict(suite=suite,unit=u,weight=weight,control=float(hist[u]['control']) if suite=='ob' else orig[u],**scores)
  x.update(no_descriptor=sum(i['reason']=='no_descriptor' for i in info),incumbent=sum(i['reason']=='incumbent' for i in info),kept=sum(i['reason']=='kept' for i in info))
  signatures={};other={};owners={}
  for a in ('T1','T3','T4'):
   tree='wg_v15_full_'+(new if a=='T4' else 'd3fb9b9f79')
   p=next((base/tree/'wg_experiments/results'/a/suite/'wg_l0_full/builds'/name).glob('snapshots/*/patch.json'))
   ob={i['id']:i for i in json.loads(p.read_bytes())['objects']}
   def decisions(kind):return sorted(o['selected'] for o in ob.values() if o.get('kind')==kind and o['id'].startswith('DecisionSlot:') and o['selected'] in ob)
   signatures[a]=decisions('role')
   owners[a]=decisions('attribute_owner')
   other[a]=sorted((o['kind'],str(o['selected'])) for o in ob.values() if o['id'].startswith('DecisionSlot:') and o.get('kind') in ('identity','entity_bundle','join','link','key'))
   x[a+'_roles']=len(signatures[a])
   x[a+'_owner']='|'.join(sorted(json.loads(ob[k]['claim'])['attribute'] for k in owners[a]))
  x['same_roles']=signatures['T1']==signatures['T4']
  x['same_owners']=owners['T3']==owners['T4']
  x['same_structure']=other['T1']==other['T4']
  x['T4_minus_T1']=weight*(scores['T4']-scores['T1'])
  x['T3_minus_T4']=weight*(scores['T3']-scores['T4'])
  evidence.append(x)
 print(suite,[(k,sum(not r[k] for r in evidence if r['suite']==suite)) for k in ['same_roles','same_owners','same_structure']])
save('evidence.csv',evidence)

