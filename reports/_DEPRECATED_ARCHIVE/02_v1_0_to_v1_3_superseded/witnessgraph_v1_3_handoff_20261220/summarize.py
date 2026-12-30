from pathlib import Path as P
import hashlib,json,zipfile,csv,statistics as st
from collections import Counter
from statistics import mean
d=P(__file__).resolve().parent
q=d.parent/'witnessgraph_v1_2_audit_20261218'
z=zipfile.ZipFile(d/'l0_r2.zip')
e=zipfile.ZipFile(d/'build_evidence.zip')
old=zipfile.ZipFile(q/'source_298c67ef.zip')
b=zipfile.ZipFile(q/'burr_results.zip')
L='wg_l0_full';A='wg_27b_auto';C='Cplus';V='v13'
def write(name,rows):
 with (d/name).open('w',encoding='utf-8-sig',newline='')as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader()
  for row in rows:w.writerow({k:round(v,8)if type(v)==float else v for k,v in row.items()})
def cs(p):return list(csv.DictReader(p.read_text(encoding='utf-8-sig').splitlines()))
def read(z,p):return [json.loads(x)for x in z.read(p).splitlines()if x.strip()]
def validate(t,n):
 m=json.loads(z.read(t+'/summary.json'))[L]
 o=json.loads(old.read('audit/'+L+'.json')if n==99 else b.read(t+'/summary.json'))[L]
 assert all(m[w]==o[w] for w in ['scorer_revision','solver_revision'])
 assert m['valid']==n and not m['errors'] and not m['degraded'] and m['llm_usage']['calls']==0 and not any(m['neural_usage'].values())
 rows=read(z,t+'/records.jsonl')
 snapshots={i['unit']:i for i in json.loads(e.read(t+'_builds.json'))}
 assert len(rows)==len(snapshots)==n==len({x['unit']for x in rows})
 for x in rows:
  assert hashlib.sha256(json.dumps({a:v for a,v in x.items() if a!='record_sha256'},sort_keys=True,allow_nan=False).encode()).hexdigest()==x['record_sha256']
  assert x['arm']==L and all(x[f]==m[f] for f in ('build_revision','solver_revision','scorer_revision'))
  assert (x['score']['valid']if n==58 else x['metrics']['status']=='ok')
  s=snapshots[x['dataset']+'/'+x['unit']if n==99 else x['unit']]
  assert x['snapshot_id']==s['snapshot_id'] and s['build_revision']==m['build_revision']
  assert not s['degraded'] and not s['llm_usage']['calls'] and not any(s['neural_usage'].values())
 for k,v in m['code']['build'].items():
  if '#'not in k:assert hashlib.sha256(e.read(k)).hexdigest()==v
 print(t,'manifest same inputs vs v1.2',sum(snapshots[x['unit']]['manifest']==x['manifest']for x in o['builds']),m['build_seconds'],m['build_revision'])
 return rows
def index(xs,k='unit'):return {x[k]:x for x in xs}
M={a:index([x['metrics']for x in read(old,'audit/'+a+'.jsonl')])for a in (L,A)}
M[V]=index([x['metrics']for x in validate('ob_full99',99)])
M[C]=index(cs(d.parent/'coding_agent_repair_eval_20261217/ob_c_repaired_27b/scores-11metrics/scores_11metrics.csv'))
keys=sorted(M[V])
assert all(set(k)==set(keys)for k in M.values())
suites=sorted({x['dataset']for x in M[V].values()})
def group(i):return M[V][i]['dataset']
def val(a,i,m):
 s=M[a][i]
 return 0. if s['status']!='ok' else float(s[m])if s[m] else None
def avg(a,ids,m):
 vals=[[val(a,i,m)for i in ids if group(i)==s and val(a,i,m)!=None]for s in suites]
 return mean(mean(t)for t in vals if t)
def wlt(a,ids):
 dif=[round(val(V,i,'objective')-val(a,i,'objective'),6)for i in ids]
 return [sum(x>0 for x in dif),dif.count(0),sum(x<0 for x in dif)]
metrics='objective parse grain_lenient join_semantic_f1 attr_semantics metrics column_binding concept_match conditional_mapping relations hierarchy constraints'.split()
parts={'all':keys,'shared72':[i for i in keys if M[C][i]['status']=='ok'],**{s:[i for i in keys if group(i)==s]for s in suites}}
report=[]
for g,ids in parts.items():
 print(g,len(ids),[round(avg(a,ids,'objective'),6)for a in (L,V,A,C)],wlt(L,ids),wlt(C,ids))
 for m in metrics:
  try:agg={a:avg(a,ids,m)for a in (L,V,A,C)}
  except st.StatisticsError:continue
  report.append(dict(group=g,metric=m,**agg))
  if g=='all':print(m,*[round(v,6)for v in agg.values()])
write('ob_summary.csv',report)
units=[dict(unit=i,dataset=group(i),**{a:val(a,i,'objective')for a in (L,V,A,C)},delta=val(V,i,'objective')-val(L,i,'objective'),**{m+'_delta':val(V,i,m)-val(L,i,m)if None not in (val(V,i,m),val(L,i,m))else '' for m in metrics[1:]})for i in keys]
units.sort(key=lambda t:t['delta'])
print([(i['unit'],round(i['delta'],4))for i in units[:5]+units[-5:]])
write('ob_lakes.csv',units)
N={a:index([x for x in read(b,'burr_full58/records.jsonl')if x['arm']==a],'scenario_id')for a in (L,A)}
N[V]=index(validate('burr_full58',58),'scenario_id')
N[C]=index([json.loads(l)for l in (d.parent/'coding_agent_repair_eval_20261217/burr_c_repaired_27b/records.jsonl').read_text(encoding='utf-8-sig').splitlines()if l.strip()],'scenario_id')
def sc(a,i,m):return N[a][i]['score']['mapping_based'][m]
allb=sorted(N[V]);real=[i for i in allb if i.startswith('real_world')];micro=sorted(set(allb)-set(real))
pos=[i for i in micro if N[V][i]['score']['gt_counts']['relations']>0]
ar=[L,V,A,C]
assert all(N[a][i]['score']['gt_counts']==N[V][i]['score']['gt_counts'] for a in ar for i in allb)
ms=['macro_f1','cls_f1','rel_f1','attr_f1']
brows=[dict(unit=N[V][i]['unit'],scenario=i,**{a+'_'+m:sc(a,i,m)for a in ar for m in ms},gt_rel=N[V][i]['score']['gt_counts']['relations'],rel_v12=N[L][i]['score']['pred_counts']['relations'],rel_v13=N[V][i]['score']['pred_counts']['relations'])for i in allb]
write('burr_cases.csv',brows)
bg=[]
for g,ids in [('all',allb),('real',real),('micro',micro),('positive',pos),('no_rel',sorted(set(micro)-set(pos)))]:
 for m in ms:
  row=dict(group=g,n=len(ids),metric=m,**{a:mean(sc(a,i,m)for i in ids)for a in ar})
  bg.append(row)
  if m in ['macro_f1','rel_f1']:print(g,m,[round(row[a],6)for a in ar])
write('burr_summary.csv',bg)
print([(t['unit'],t['gt_rel'],t['rel_v12'],t['rel_v13'],t[L+'_macro_f1'],t[V+'_macro_f1'])for t in brows if t[L+'_macro_f1']!=t[V+'_macro_f1']])

gains=[(t['unit'],t[V+'_macro_f1']-t[L+'_macro_f1'])for t in brows]
print('Macro gain from unit 030/032/033',sum(x for k,x in gains if k.endswith(('030','032','033')))/sum(x for k,x in gains))
