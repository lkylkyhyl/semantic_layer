from pathlib import Path
import csv,json,collections,statistics,sys
out=Path(sys.argv[1]).resolve()
ex=out.parents[2]/('wg_v15_cov_'+out.name[:10])/'wg_experiments/results'
def save(name,rows):
 with (out/name).open('w') as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def load(path):return list(csv.DictReader(path.open()))
def get(p):
 db={x['id']:x for x in json.loads(p.read_bytes())['objects']}
 decision=collections.defaultdict(set)
 for i,x in db.items():
  if not i.startswith('DecisionSlot:'):continue
  if x['kind'] in ['role','attribute_owner']:
   if x['selected'] in db:decision[x['kind']].add(x['selected'])
  elif x['kind'] in ('identity','join','link','entity_bundle','key'):decision['fixed'].add((i,str(x['selected'])))
 return decision,db
rows=[];ids=[];sens=[]
for suite,k in [('ob','objective'),('burr','macro_f1')]:
 paired=load(out/(suite+'_paired.csv'))
 for row in paired:
  u=row['unit']; tag=u.replace('/','-')
  for a in sys.argv[2:]:
   p=next((ex/a/suite/'wg_l0_full/builds'/tag).glob('snapshots/*/patch.json'))
   now,objs=get(p)
   if a=='C':baseline=now;oldobjs=objs;continue
   info=dict(suite=suite,unit=u,arm=a,same_physical_slots=int(baseline['fixed']==now['fixed']))
   for t in ('role','attribute_owner'):
    for label,keys,db in [('plus',now[t]-baseline[t],objs),('minus',baseline[t]-now[t],oldobjs)]:
     info[t+'_'+label]=len(keys)
     for i in sorted(keys):
      claim=json.loads(db[i]['claim'])
      ids.append(dict(suite=suite,unit=u,arm=a,kind=t,change=label,key=str(claim.get('key')),attrs=str(claim.get('attributes',claim.get('attribute')))))
   change=float(row[a+'_'+k])-float(row['C_'+k])
   info['delta']=change;info['contribution']=float(row['weight'])*change
   rows.append(info)
 for a in sys.argv[3:]:
  sub=[r for r in rows if r['suite']==suite and r['arm']==a]
  def value(drop=None):
   z=collections.defaultdict(list)
   for x,r in zip(sub,paired):
    if r['unit']!=drop:z[r['group'] if suite=='ob' else 'all'].append(x['delta'])
   return statistics.mean(statistics.mean(v) for v in z.values())
  loo=[value(r['unit']) for r in paired]
  result=dict(suite=suite,arm=a,delta=value(),min_loo=min(loo),max_loo=max(loo),different_slots=sum(1-r['same_physical_slots'] for r in sub),**{k:sum(r[k] for r in sub) for k in ['role_plus','role_minus','attribute_owner_plus','attribute_owner_minus']})
  sens.append(result)
  print(result)
save('impact.csv',rows)
save('stability.csv',sens)
if ids:save('selected_changes.csv',ids)

