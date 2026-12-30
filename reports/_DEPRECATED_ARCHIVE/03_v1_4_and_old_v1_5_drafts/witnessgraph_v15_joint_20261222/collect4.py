"""Paired release verification. Reads scores only after both builders and scorers have finished."""
import json,csv,statistics,sys,collections,hashlib
from pathlib import Path
root,out=map(Path,sys.argv[1:3])
sys.path.insert(0,str(root.parent/'ontologybench_followup/OntologyBench/harness/scripts'))
from score_report_11metrics import load_records,agg
from wg_experiments.runners.revisions import intact
from wg_experiments.runners.common import manifest
def read(f):return json.loads(f.read_bytes())
def save(name,rows):
 with open(out/name,'w') as f:
  w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
def records(f):return [json.loads(l) for l in f.read_bytes().splitlines() if l]
def index(r):return r['dataset']+'/'+r['unit'] if 'dataset' in r else r['unit']
arms=['T0','T1','T2','T3','T4']
metas=[];parts=[];diff=[];observed=[];activity=[];hist={}
for suite,N in [('burr',58),('ob',99)]:
 ob=suite=='ob'
 expected={i['suite']+'/'+i['lake'] if ob else i['unit'] for i in manifest('ob_full99' if ob else 'burr_full58')}
 old=root.parent/'wg_v15_control/wg_experiments/results/v15_all_873c7c1_control'/suite/'wg_l0_full'
 oldmeta=read(old/'summary.json')
 base={x['unit']:x['manifest'] for x in oldmeta['builds']}
 assert len(base)==N and set(base)==expected
 results={}
 fields=['objective','S','M','O','concept_match','column_binding','relations','conditional_mapping','hierarchy','join_semantic_f1'] if ob else ['macro_f1','cls_f1','rel_f1','attr_f1']
 for arm in arms:
  exp=(root if arm=='T4' else root.parent/'wg_v15_full_d3fb9b9f79')/'wg_experiments/results'/arm/suite
  p=exp/'wg_l0_full';m=read(p/'summary.json')
  assert m['valid']==m['total']==N and not m['errors'] and not m['degraded'] and not m['llm_usage']['calls'] and not m['neural_usage']['d2_calls']
  assert m['scorer_revision']==oldmeta['scorer_revision']
  rows=records(exp/'records.jsonl')
  assert len(rows)==N and all(intact(r) for r in rows)
  recs={index(r):r for r in rows}
  assert set(recs)==expected
  expected_flags={'E','A1'}|({'A2'} if arm in ('T1','T3','T4') else set())|({'JOINT'} if arm in ('T2','T3','T4') else set())
  if arm=='T4':expected_flags.add('FIXED_ROLES')
  counts=collections.Counter()
  if ob:
   raw=load_records(p/'scores-11metrics/runs.jsonl')
   assert len(raw)==N and all(r['status']=='ok' and r['m'] and not r['score']['parse'].get('error') for r in raw)
   rs={index(r):r for r in raw}
   assert set(rs)==expected
   group=lambda k:k.split('/')[0]
   metrics=lambda s:{k:agg([rs[u] for u in s],k,'main')[0] for k in fields}
   for k in ['concepts','relations','conditional_mapping']:
    for z in ('tp','pred','gold'):
     counts[k+'_'+z]=sum((r['score']['concepts'] if k=='concepts' else r['score']['layers'][k])[z] for r in raw)
  else:
   rs={u:dict(m=r['score']['mapping_based']) for u,r in recs.items()}
   group=lambda k:recs[k]['split']
   metrics=lambda s:{k:statistics.mean(rs[u]['m'][k] for u in s) for k in fields}
  results[arm]=rs
  for unit in sorted(rs):
   info=read(p/'builds'/unit.replace('/','-')/'build.json')
   assert info['manifest']==base[unit] and info['snapshot_id']==recs[unit]['snapshot_id'] and info['validation']['passed']
   snap=p/'builds'/unit.replace('/','-')/'snapshots'/info['snapshot_id']
   cfg=read(snap/'executor_config.json')
   assert set(cfg['v15'])==expected_flags,(arm,unit,cfg['v15'])
   blob=(snap/'patch.json').read_bytes()
   assert hashlib.sha256(blob).hexdigest()==info['native_hash']
   graph=json.loads(blob)
   c=collections.Counter(o.get('kind') for o in graph['objects'] if o['id'].startswith('View:'))
   counts.update(c)
   activity.append(dict(suite=suite,arm=arm,unit=unit,roles=c['ROW_ROLE'],owners=c['ATTRIBUTE_OWNER'],seconds=info['seconds'],native_hash=info['native_hash']))
  metas.append(dict(suite=suite,arm=arm,valid=N,errors=m['errors'],degraded=m['degraded'],build_seconds=m['build_seconds'],roles=counts['ROW_ROLE'],owners=counts['ATTRIBUTE_OWNER'],**{k:v for k,v in counts.items() if k.endswith(('_tp','_pred','_gold'))}))
  for label in ['all',*sorted({group(u) for u in rs})]:
   subset=sorted(u for u in rs if label=='all' or group(u)==label)
   part=dict(arm=arm,group=label,n=len(subset),**metrics(subset))
   parts.append(part)
   print(suite,part,flush=True)
  print(metas[-1],flush=True)
 save(suite+'_scores.csv',parts);parts=[]
 pairs=[]
 for u in sorted(expected):
  pairs.append(dict(unit=u,group=group(u),**{arm+'_'+k:results[arm][u]['m'].get(k) for k in fields for arm in arms}))
 save(suite+'_paired.csv',pairs)
 if ob:
  old_lakes=list(csv.DictReader(open(Path(__file__).resolve().parents[2]/'decomp_lakes.csv')))
  for arm,k in [('T0','a1'),('T1','a2')]:
   delta=[r['unit'] for r in old_lakes if abs(float(r[k])-results[arm][r['unit']]['m']['objective'])>1e-7]
   hist[arm]=delta
 for a,b in [('T2','T0'),('T3','T1'),('T1','T0'),('T3','T2'),('T4','T1'),('T4','T3'),('T4','T0')]:
  for label in ['all',*sorted({group(u) for u in rs})]:
   subset=sorted(u for u in rs if label=='all' or group(u)==label)
   d=[results[a][u]['m'][fields[0]]-results[b][u]['m'][fields[0]] for u in subset]
   change=agg([results[a][u] for u in subset],fields[0],'main')[0]-agg([results[b][u] for u in subset],fields[0],'main')[0] if ob else statistics.mean(d)
   diff.append(dict(suite=suite,group=label,contrast=a+'-'+b,delta=change,win=sum(v>1e-10 for v in d),tie=sum(abs(v)<=1e-10 for v in d),loss=sum(v< -1e-10 for v in d)))
save('activity.csv',activity)
save('contrasts.csv',diff)
(out/'checks.json').write_text(json.dumps(dict(reports=metas,prior_control_differences=hist),indent=2))
print('prior_control_differences',hist)
