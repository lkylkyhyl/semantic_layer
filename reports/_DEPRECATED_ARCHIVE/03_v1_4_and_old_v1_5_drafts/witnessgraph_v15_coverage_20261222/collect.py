from pathlib import Path
import sys,json,csv,hashlib,statistics,collections
from wg_experiments.runners.phase3 import _environment
from wg_experiments.runners.common import manifest
from wg_experiments.runners.revisions import intact
from wg_experiments.runners.eval_27b_ob import _export,_score
_environment()
root=Path.cwd()
sys.path.insert(0,str(root.parent/'ontologybench_followup/OntologyBench/harness/scripts'))
from score_report_11metrics import load_records,agg
out=Path(sys.argv[1])
reference=root.parent/'wg_v15_full_d3fb9b9f79/wg_experiments/results/T1'
arms=sys.argv[2:]
def flags(a):return {'E','A1','A2'}|({'TUPLE'} if 'T' in a else set())|({'DISCOVERY'} if 'D' in a else set())
def read(p):return json.loads(p.read_bytes())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(name,rows):
 with open(out/name,'w') as f:
  w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
def load(p):
 r=load_records(p)
 assert all(i['status']=='ok' and i['m'] and not i['score']['parse'].get('error') for i in r)
 return {i['dataset']+'/'+i['unit']:i for i in r}
def count(rs,key,metric):
 return sum((i['score']['concepts'] if key=='concepts' else i['score']['layers'][key])[metric] for i in rs)
def getobs(path):
 p=path/'scores-11metrics'
 cert=read(p/'verified.json')
 assert all(sha((path if k.endswith('.txt') else p)/k)==v for k,v in cert['outputs'].items())
 return load(p/'runs.jsonl'),cert
def burr(path):
 rows=[json.loads(x) for x in (path/'records.jsonl').read_bytes().splitlines() if x]
 assert len(rows)==58 and all(intact(i) for i in rows)
 return {i['unit']:i for i in rows}
dest=root/'wg_experiments/results'
source,cert=getobs(reference/'ob/wg_l0_full')
ids=dict(cert['units'])
assert len(source)==len(ids)==99
hist=burr(reference/'burr')
activity=[];summ=[];diff=[]
for suite in ['burr','ob']:
 ob=suite=='ob'
 expected={i['suite']+'/'+i['lake'] if ob else i['unit'] for i in manifest('ob_full99' if ob else 'burr_full58')}
 fields=['objective','concept_match','column_binding','relations','conditional_mapping','hierarchy'] if ob else ['macro_f1','cls_f1','rel_f1','attr_f1']
 key=fields[0];results={}
 ref=reference/suite/'wg_l0_full'
 for arm in arms:
  folder=(reference if arm=='R' else dest/arm)/suite
  p=folder/'wg_l0_full'
  current={} if ob else burr(folder)
  delta=[];stats=collections.Counter()
  assert len(list((p/'builds').glob('*/build.json')))==len(expected)
  for u in sorted(expected):
   tag=u.replace('/','-');b=p/'builds'/tag
   i=read(b/'build.json');old=read(ref/'builds'/tag/'build.json')
   assert i['unit']==old['unit']==u and i['validation']['passed'] and not i['degraded'] and not i['llm_usage']['calls'] and not i['neural_usage']['d2_calls']
   assert all(i[k]==old[k] for k in ['manifest','scorer_revision','solver_revision'])
   snap=b/'snapshots'/i['snapshot_id']
   assert set(read(snap/'executor_config.json')['v15'])==flags(arm)
   assert sha(snap/'patch.json')==i['native_hash']
   graph=read(snap/'patch.json')
   slots=[o for o in graph['objects'] if o['id'].startswith('DecisionSlot:') and o['kind']=='role']
   c=collections.Counter(o.get('kind') for o in graph['objects'] if o['id'].startswith('View:'))
   match=i['native_hash']==old['native_hash']
   if arm=='C': assert match,(suite,u)
   if ob:
    assert ids[u]==old['snapshot_id'] and cert['scorer_revision']==i['scorer_revision']
    ds,lake=u.split('/')
    export=ref/'runs/wg_l0_full-local'/tag/'eob'
    compares=[]
    for part in ('mapping','ontology','semantic_model'):
     prev=sha(export/(lake+'.'+part+'.yaml'))
     assert prev==sha(ref/'builds'/tag/'snapshots'/ids[u]/'ob'/('model.'+part+'.yaml'))
     compares.append(prev==sha(snap/'ob'/('model.'+part+'.yaml')))
    if all(compares):current[u]=source[u];stats['cached']+=1
    else:delta.append((i,snap/'ob'))
   else:
    assert current[u]['snapshot_id']==i['snapshot_id']
    if arm=='C':assert current[u]['score']['mapping_based']==hist[u]['score']['mapping_based']
   attrs=dict(candidates=len(slots),roles=c['ROW_ROLE'],owners=c['ATTRIBUTE_OWNER'],identical=int(match),seconds=i['seconds'])
   stats.update(attrs)
   activity.append(dict(suite=suite,unit=u,arm=arm,**attrs,official_reused=int(ob and u in current),hash=i['native_hash']))
  print(arm,suite,stats,'new OB',len(delta),flush=True)
  if delta:
   run=folder/'delta';run.mkdir(exist_ok=True)
   _export(run,'wg_l0_full',delta)
   _score(run,5,delta,{k:i[k] for k in ('build_revision','solver_revision','scorer_revision')})
   rs,_=getobs(run)
   assert set(rs)=={i['unit'] for i,p in delta}
   current.update(rs)
  assert set(current)==expected
  if ob:
   for k in ['concepts','relations','conditional_mapping']:
    for metric in ['tp','pred','gold']:stats[k+'_'+metric]=count(current.values(),k,metric)
  results[arm]=current
  summ.append(dict(suite=suite,arm=arm,valid=len(current),**{k:stats[k] for k in ['candidates','roles','owners','identical','cached','seconds','concepts_tp','concepts_pred','concepts_gold','relations_tp','relations_pred','relations_gold','conditional_mapping_tp']},**{f:agg(list(current.values()),f,'main')[0] if ob else statistics.mean(v['score']['mapping_based'][f] for v in current.values()) for f in fields}))
 def group(u):return u.split('/')[0] if ob else hist[u]['split']
 groups=collections.Counter(map(group,expected))
 def val(a,u,k):return (results[a][u]['m'] if ob else results[a][u]['score']['mapping_based']).get(k)
 def weight(u):return 1/(len(groups)*groups[group(u)]) if ob else 1/len(expected)
 save(suite+'_paired.csv',[dict(unit=u,group=group(u),weight=weight(u),**{a+'_'+k:val(a,u,k) for k in fields for a in arms}) for u in sorted(expected)])
 for a,b in [('D','C'),('T','C'),('DT','C'),('DT','D'),('DT','T')]:
  if a not in arms or b not in arms:continue
  d={u:val(a,u,key)-val(b,u,key) for u in expected}
  for g in ['all',*sorted(groups)]:
   v=[(u,x) for u,x in d.items() if g=='all' or group(u)==g]
   diff.append(dict(suite=suite,contrast=a+'-'+b,group=g,delta=sum(weight(u)*x for u,x in v) if g=='all' else statistics.mean(x for u,x in v),win=sum(x>1e-10 for u,x in v),loss=sum(x< -1e-10 for u,x in v),tie=sum(abs(x)<=1e-10 for u,x in v)))
save('activity.csv',activity)
save('summary.csv',[{k:r.get(k,'') for k in dict.fromkeys(k for t in summ for k in t)} for r in summ])
if diff:save('contrasts.csv',diff)
print('verified',len(activity),flush=True)

