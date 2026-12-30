"""Read archived scores and numeric/schematic diagnostics only. Run with Python 3.10+ at repo root."""
from pathlib import Path
import json, csv, math, statistics as st
from collections import Counter, defaultdict
from hashlib import sha256
dst=Path(__file__).resolve().parent
r=dst.parent
def read(p):return p.read_text(encoding='utf-8-sig')
def j(f):return json.loads(read(f))
def jl(f):return [json.loads(q)for q in read(f).splitlines()if q.strip()]
def cs(f):return list(csv.DictReader(read(f).splitlines()))
def dump(name, rows):
 assert rows
 with (dst/name).open('w',encoding='utf-8-sig',newline='') as fp:
  w=csv.DictWriter(fp,fieldnames=list(rows[0]))
  w.writeheader()
  for row in rows:w.writerow({k:round(v,8)if isinstance(v,float)else v for k,v in row.items()})
 assert len(cs(dst/name))==len(rows)
 print(name,len(rows))
A='wg_27b_auto'
L='wg_l0_full'
R='Cplus'
arms=[L,A,R]
avg=st.mean
rv=r/'witnessgraph_repaired_baseline_review_20261218'
vr=r/'witnessgraph_v1_1_eval_20261217'/'v1_1_eval'
rep=r/'coding_agent_repair_eval_20261217'
bb={(u['scene'],u['method']):u for u in j(dst/'burr_evidence.json')}
lineage=j(dst/'lineage.json')
od={(t['unit'],t['method']):t for t in j(dst/'ob_evidence.json')}
sheets={x['lake']:x for x in lineage['ob']}
obrows={a:{t['unit']:t for t in jl(vr/dir/'records.jsonl')if t['arm']==a}for a,dir in [(A,'ob_full99_auto'),(L,'ob_full99_l0')]}
om={a:{i:row['metrics']for i,row in z.items()} for a,z in obrows.items()}
om[R]={row['unit']:row for row in cs(rep/'ob_c_repaired_27b/scores-11metrics/scores_11metrics.csv')}
K=sorted(om[A])
ds={i:om[A][i]['dataset']for i in K}
both=[i for i in K if om[R][i]['status']=='ok']
miss=sorted(set(K)-set(both))
assert len(both)==72 and len(miss)==27 and len(od)==270
suites=sorted(set(ds.values()))
assert len(suites)==3
wt={i:1/(len(suites)*sum(ds[x]==ds[i] for x in K))for i in K}
layers=[q.split()for q in ('parse grain_lenient join_semantic_f1 attr_semantics metrics','column_binding concept_match conditional_mapping','relations hierarchy constraints')]
metrics=sum(layers,[])
def valid(a,i,k):return om[a][i]['status']=='ok' and bool(om[a][i][k])
def part(a,i,k):
 row=om[a][i]
 if not valid(a,i,k):return 0.
 den=[sum(bool(row[t])for t in lay)for lay in layers]
 return float(row[k])/sum(bool(n) for n in den)/den[next(ix for ix,lay in enumerate(layers) if k in lay)]
scores={(a,i):sum(part(a,i,k)for k in metrics)for a in arms for i in K}
def diff(a,b,ids):return sum(wt[i]*(scores[a,i]-scores[b,i])for i in ids)
for row in cs(rv/'ob_paired.csv'):
 i=row['unit']
 for a,lab in zip(arms,['L0','Auto','Cplus']):
  assert abs(scores[a,i]-float(row[lab]))<1e-6
for a in [A,L]:
 for i in K:
  assert od[i,a]['snapshot']==obrows[a][i]['snapshot_id']
for i in both:
 for a in arms:
  z=od[i,a]
  for k in ['concept_match','relations','hierarchy','column_binding','conditional_mapping','metrics','join_semantic_f1']:
   if valid(a,i,k):assert abs(z['semantic' if k=='join_semantic_f1' else k]['f1']-float(om[a][i][k]))<.00001
def splits(label,ids,a,b):
 rows=[]
 for k in metrics:
  common=[i for i in ids if valid(a,i,k) and valid(b,i,k)]
  delta=[float(om[a][i][k])-float(om[b][i][k]) for i in common]
  raw=lambda arm:avg(float(om[arm][i][k])for i in common) if common else ''
  val=lambda i:wt[i]*(part(a,i,k)-part(b,i,k))
  rows.append(dict(group=label,metric=k,left=a,right=b,n=len(ids),paired=len(common),left_only=sum(valid(a,i,k)and not valid(b,i,k)for i in ids),right_only=sum(valid(b,i,k)and not valid(a,i,k)for i in ids),left_mean=raw(a),right_mean=raw(b),wins=sum(x>0 for x in delta),ties=delta.count(0),losses=sum(x<0 for x in delta),delta_OB99=sum(map(val,ids)),nonshared_metric_delta=sum(val(i)for i in ids if i not in common),delta_BI=sum(val(i)for i in ids if ds[i]=='bi-bench'),delta_FDA=sum(val(i)for i in ids if ds[i]=='fdabench'),delta_Krama=sum(val(i)for i in ids if ds[i]=='kramabench')))
 assert abs(sum(t['delta_OB99']for t in rows)-diff(a,b,ids))<1e-9
 return rows
deltas=[]
for label,ids,a,b in [('shared72',both,A,R),('delivery27',miss,A,R),('full99',K,A,R),('shared72',both,A,L),('full99',K,A,L)]:
 deltas.extend(splits(label,ids,a,b))
dump('ob_decomposition.csv',deltas)
# Scores use official applicability masks. Count diagnostics pool objects, not F1.
of=[]
units=[]
for a in arms:
 for i in both:
  z=od[i,a]
  row=dict(unit=i,dataset=ds[i],model=a,weight=wt[i],objective=scores[a,i])
  for k in ('fields','datasets','ents','entity_maps','published_unit','published_value_labels','published_na_values','domain_unit','domain_value_labels','domain_na_values','proposals','new_conflicts','epoch2','join_open','join_off'):
   row[k]=z.get(k,0) if a!=R or k in ('fields','datasets','ents','entity_maps','published_unit','published_value_labels','published_na_values') else ''
  row.update(extends_direct=sum(z['parents'].values()),only_parent_Event=int(set(z['parents'])=={'Event'}))
  for k in ['attr_unit','attr_value_labels','attr_na_values','hierarchy','relations','conditional_mapping','concept_match','column_binding','column_mapping','field_recall','metrics','join']:
   keys=['agree','compared'] if k.startswith('attr_') else ['found','gold'] if k=='field_recall' else ['mapped','gold']if k=='column_mapping' else ['tp','pred','gold']
   for q in keys:row[k+'_'+q]=z[k].get(q,0)
  units.append(row)
 for k in ['attr_unit','attr_value_labels','attr_na_values','hierarchy','relations','conditional_mapping','concept_match','column_binding','column_mapping','field_recall','metrics','join']:
  ids=[i for i in both if od[i,a][k].get('compared' if k.startswith('attr_')else 'gold',0)>0]
  items=[od[i,a][k]for i in ids]
  count=lambda key:sum(t.get(key,0)for t in items)
  hg=lambda z:next(z[q]for q in ('agree','tp','mapped','found') if q in z)
  of.append(dict(model=a,measure=k,applicable=len(ids),emitting=sum(x.get('pred',0)>0 for x in items)if any('pred'in x for x in items)else '',with_hit=sum(hg(x)>0 for x in items),hit=sum(hg(x) for x in items),pred=count('pred') if any('pred'in x for x in items)else '',ref_or_compared=count('compared' if k.startswith('attr_')else 'gold')))
dump('ob_funnel.csv',of)
dump('ob_shared_details.csv',units)
anch=[]
for i in K:
 z=od[i,A]
 t=sheets[ds[i]+'-'+i]
 rec=dict(unit=i,dataset=ds[i],both=int(i in both),weight=wt[i])
 for k in ('csv_named','csv_aligned','tables_changed','fields_checked','case_only','noncase','unresolved','empty_identity'):rec[k]=t.get(k,0)
 rec.update(exact_found=z['field_recall']['found'],exact_total=z['field_recall']['gold'],mapped=z['column_mapping']['mapped'],mapped_total=z['column_mapping']['gold'],concept_hits=z['concept_match']['tp'],binding_hits=z['column_binding']['tp'],auto=scores[A,i],Cplus=scores[R,i],delta_all=wt[i]*(scores[A,i]-scores[R,i]),delta_concept_binding_rel=wt[i]*sum(part(A,i,k)-part(R,i,k) for k in ['concept_match','column_binding','relations']))
 anch.append(rec)
dump('ob_anchors.csv',anch)
proj=[]
for row in cs(r/'witnessgraph_v1_1_review_20261217/ob_projection.csv'):
 if row['same_native']!='1':continue
 u=row['unit']
 delta=float(row['objective_final'])-float(row['objective_early'])
 rec=dict(model=row['arm'],unit=u,datasets=int(row['datasets']),header_true_to_false=int(row['header_true_to_false']),expr_changed=int(row['expression_changed']),same_relationships=row['same_relationships'],same_metrics=row['same_metrics'],main_change=delta,fixed_weight_delta=wt[u]*delta)
 for key in ('mapped','concept','binding','join'):rec[key+'_change']=int(row[key+'_final'])-int(row[key+'_old'])
 proj.append(rec)
dump('ob_same_graph.csv',proj)
br={a:{t['scenario_id']:t for t in jl(vr/'burr_full58_v1_1/records.jsonl')if t['arm']==a}for a in [A,L]}
br[R]={t['scenario_id']:t for t in jl(rep/'burr_c_repaired_27b/records.jsonl')}
bk=sorted(br[A]);micro=[i for i in bk if br[A][i]['split']=='micro']
pos=[i for i in micro if br[A][i]['score']['gt_counts']['relations']>0]
real=sorted(set(bk)-set(micro))
assert (len(bk),len(micro),len(pos),len(real))==(58,54,37,4)
def F(i,a,k='macro'):return br[a][i]['score']['mapping_based'][k+'_f1']
def bavg(a,ids,k='macro'):return avg(F(i,a,k)for i in ids)
def cnt(i,a,k):
 x=br[a][i]['score'];n={'attr':'attributes','rel':'relations','cls':'classes'}[k]
 ref=x['gt_counts'][n]
 return round(x['mapping_based'][k+'_recall']*ref),x['pred_counts'][n],ref
microD={(row['unit'],row['method']):row for row in j(dst/'micro_evidence.json')}
extra=[];changed=[];bdiag=[];ceilings=[]
def sig(c):return tuple(c[k]for k in ['n','m','ndv','mk'])
def attrs(u):return Counter(col for col,m in u['pred']['columns'])
def edges(u):
 c=dict(u['pred']['classes'])
 return Counter(('join',tuple(sorted(t['join']))) if t['join'] else ('same',c[t['left']],c[t['right']]) for t in u['pred']['relations'] if t['right'])
for i in real:
 sc=i.split('__')[-1]
 b=bb[sc,L];a=bb[sc,A];s=b['slots'];t=a['slots']
 assert s.keys()==t.keys() and all(s[k]['evidence']==t[k]['evidence']for k in s)
 for arm in (L,A):
  w=bb[sc,arm]
  assert w['snapshot']==br[arm][i]['snapshot_id']
  assert len(w['pred']['classes'])==cnt(i,arm,'cls')[1]
  assert sum(edges(w).values())==cnt(i,arm,'rel')[1]
  assert len(w['pred']['columns'])+sum(x['constant']for x in w['pred']['relations'])==cnt(i,arm,'attr')[1]
 added={k:v for k,v in t.items()if s[k]['selected']!=v['selected']}
 origins={}
 for k,z in added.items():
  assert s[k]['selected']=='OFF' and z['selected']!='OFF'
  v=z['chosen']
  eq=[q for q in z['ind']if sig(q)==sig(v)]
  for source,dest in v['cols']:origins[v['source']+'.'+source]=k
  extra.append(dict(scene=sc,key=k,initial_state=s[k]['state'],final_state=z['state'],exposure=z['exposure'],same_evidence_ids=int(s[k]['evidence']==t[k]['evidence']),source=v['source'],source_cols='|'.join(x for x,y in v['cols']),target=v['target'],target_cols='|'.join(y for x,y in v['cols']),kind=v['kind'],scope=v['scope'],matched_rows=v['m'],nn=v['n'],matched_ndv=v['mk'],ndv=v['ndv'],orphans=v['orphans'],alternatives_incl_off=z['nchoices'],equal_support=len(eq),equal_targets=len(set(q['target']for q in eq))))
 old=attrs(b);new=attrs(a)
 assert not (new-old)
 lost=old-new
 causes=lineage['burr'][sc]['reasons']
 for x in lost:
  changed.append(dict(scene=sc,column=x,reason=causes.get(x,''),new_link_key=origins.get(x,''),multiplicity=lost[x]))
 assert not (edges(b)-edges(a))
 if sc=='npd':
  assert len(added)==83 and len(lost)==65 and all(x in origins and 'reference represented' in causes[x] for x in lost)
  assert all(x['equal_support']>=2 for x in extra if x['scene']==sc)
  assert all(x==y for x,y in [(cnt(i,A,'rel')[0],cnt(i,L,'rel')[0])])
  assert not (Counter(v for n,v in b['pred']['classes'])-Counter(v for n,v in a['pred']['classes']))
 row=dict(scene=sc,join_slots=len(s),same_domains_and_evidence=len(s),join_off_to_on=len(added),new_supported=sum(x['state']=='SUPPORTED'for x in added.values()),new_partial=sum(x['chosen']['kind']=='PARTIAL_REF'for x in added.values()),new_with_support_tie=sum(x['equal_support']>=2 for x in extra if x['scene']==sc),new_relations=sum((edges(a)-edges(b)).values()),dropped_columns=sum(lost.values()),lost_to_new_links=sum(x in origins for x in lost),constant_fields=len(set((q.get('condition')or [''])[0].split(' =')[0]for q in a['pred']['relations'] if q['constant'])),constants=sum(q['constant']for q in a['pred']['relations']),delta_macro_A_minus_L0=F(i,A)-F(i,L),delta_macro_A_minus_Cplus=F(i,A)-F(i,R))
 for k in ['cls','rel','attr']:
  row['delta_'+k+'_hit']=cnt(i,A,k)[0]-cnt(i,L,k)[0]
  row['delta_'+k+'_pred']=cnt(i,A,k)[1]-cnt(i,L,k)[1]
  row['delta_'+k+'_contribution_real4']=(F(i,A,k)-F(i,R,k))/12
 bdiag.append(row)
 for arm in arms:
  hit,pred,ref=cnt(i,arm,'rel')
  relmax=2*hit/(hit+ref) if hit+ref else 1
  ceilings.append(dict(scene=sc,model=arm,rel_hit=hit,rel_pred=pred,rel_ref=ref,rel_raw=F(i,arm,'rel'),rel_ceiling=relmax,macro_raw=F(i,arm),macro_rel_prune_ceiling=(F(i,arm,'cls')+F(i,arm,'attr')+relmax)/3))
dump('burr_new_links.csv',extra)
dump('burr_lost_columns.csv',changed)
dump('burr_real_changes.csv',bdiag)
dump('burr_pruning_ceiling.csv',ceilings)
micro_cases=[]
for i in micro:
 row=dict(scenario=i,unit=br[A][i]['unit'],category=br[A][i]['category'],positive=int(i in pos),delta=F(i,A)-F(i,R))
 for arm,lab in zip(arms,['L0','Auto','Cplus']):
  row[lab]=F(i,arm)
  if arm!=R:
   meta=microD[row['unit'],arm]
   assert meta['snapshot']==br[arm][i]['snapshot_id']
   assert len(meta['attrs'])+len(meta['constants'])==cnt(i,arm,'attr')[1]
   assert len(meta['joins'])==cnt(i,arm,'rel')[1]
   row[lab+'_constants']=len(meta['constants'])
   row[lab+'_bnode_classes']=sum(bool(t.get('bnode'))for t in meta['classes'])
  for k in ['cls','rel','attr']:
   hit,pred,ref=cnt(i,arm,k)
   row[lab+'_'+k+'_hit']=hit
   row[lab+'_'+k+'_pred']=pred
   row[k+'_ref']=ref
 micro_cases.append(row)
dump('burr_micro_cases.csv',sorted(micro_cases,key=lambda t:t['delta']))
groups=[]
for group,ids in [('Real4',real),('Micro54',micro),('positive37',pos),('empty17',[i for i in micro if i not in pos])]+[(ct,[i for i in micro if br[A][i]['category']==ct])for ct in sorted(set(br[A][i]['category']for i in micro))]:
 for k in ['macro','cls','rel','attr']:
  groups.append(dict(group=group,n=len(ids),metric=k,Auto=bavg(A,ids,k),L0=bavg(L,ids,k),Cplus=bavg(R,ids,k),delta=bavg(A,ids,k)-bavg(R,ids,k),wins=sum(F(i,A,k)>F(i,R,k)for i in ids),ties=sum(F(i,A,k)==F(i,R,k)for i in ids),losses=sum(F(i,A,k)<F(i,R,k)for i in ids)))
dump('burr_groups.csv',groups)
print('OB shared contribution',diff(A,R,both),'delivery',diff(A,R,miss),'full',diff(A,R,K))
print('Burr Real4 pruning bound',avg(z['macro_rel_prune_ceiling']for z in ceilings if z['model']==A))
archive=j(dst/'attribution_builds.json')
assert len(archive)==314
buildmap=[]
for name in ('OB','Burr'):
 rows=[t for t in archive if t['benchmark']==name]
 rev={t['revision']for t in rows}
 assert len(rev)==1 and len({tuple(sorted(t['hashes'].items()))for t in rows})==1
 ref=rows[0]['hashes']
 for k,v in ref.items():
  path=r.parent/k
  actual=sha256(path.read_bytes()).hexdigest()if path.is_file()else ''
  buildmap.append(dict(benchmark=name,build=rows[0]['revision'],file=k,archive_hash=v,local_hash=actual,match=int(v==actual)))
 for a in (A,L):
  rs=[t for t in rows if t['arm']==a]
  records=obrows[a] if name=='OB' else br[a]
  label=lambda i: ds[i]+'-'+i if name=='OB' else records[i]['unit']
  refs={label(i):(t['snapshot_id'],t['build_revision'])for i,t in records.items()}
  assert len(rs)==len(refs)
  assert all(refs[t['unit']]==(t['snapshot'],t['revision']) for t in rs)
dump('build_checks.csv',buildmap)
telem=[]
for t in archive:
 if t['arm']!=A:continue
 rec=dict(benchmark=t['benchmark'],unit=t['unit'],identity_unresolved_only=t['identity_unresolved_only'],join_slots=t['join_slots'])
 for key in ('proposals','invalid_proposals','verification_rejected','new_conflicts','resolved_slots','effective_evidence_delta','new_candidates'):
  rec[key]=sum(e.get(key,0) for e in t['epoch'])
 rec['post1_proposals']=sum(e.get('proposals',0)for e in t['epoch']if e['epoch']>1)
 telem.append(rec)
dump('auto_feedback.csv',telem)
