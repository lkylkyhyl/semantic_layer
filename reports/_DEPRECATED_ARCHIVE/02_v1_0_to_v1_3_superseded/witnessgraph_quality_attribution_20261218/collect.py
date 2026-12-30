"""Read-only extractors for archived submissions and scores. No model or scorer calls.
Run in the archive context wg_experiments/results/dev_eval_27b, passing one of
ob_evidence, burr_evidence, micro_evidence, lineage or attribution_builds. Write stdout to a JSON file
on the analysis machine. The supplied extracts suffice for analyze.py.
"""
import sys
from pathlib import Path
import json, hashlib, re
from collections import Counter,defaultdict
def load(f):return json.loads(Path(f).read_text())
def lines(f):return [json.loads(t) for t in f.read_text().splitlines() if t.strip()]
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
root=Path('/data/workspace/yanmy/witnessgraph_baselines_20261213')
d=Path('../v1_1_eval')
auto='wg_27b_auto'
l0='wg_l0_full'
rbase=root/'repair_runs_20261217/stage2_full'
rbu=rbase/'burr_c_repaired_27b'
rob=rbase/'ob_c_repaired_27b'
wbu=d/'burr_full58_v1_1'
def osub(a):return d/('ob_full99_auto' if a==auto else 'ob_full99_l0')/a
def snap(w):
 b=load(w/'build.json');return w/'snapshots'/b['snapshot_id']
def bn(i,a=auto):return wbu/a/'builds'/('unit_%03d'%i)
def on(u,a=auto):return osub(a)/'builds'/u

if __name__=='__main__':
 mode=sys.argv[1]
 if mode=='ob_evidence':
  import yaml
  def ey(sub,lake):
   p=next((sub/'runs').iterdir())/lake/'eob'
   return [yaml.load(next(p.glob('*.'+k+'.yaml')).read_bytes(),Loader=yaml.CSafeLoader) for k in ['ontology','mapping','semantic_model']]
  def listify(q):
   return q if isinstance(q,list) else [q] if q else []
  def ext(t):
   for c in listify(t.get('custom_extensions')):
    if isinstance(c,dict) and c.get('vendor_name')=='EOB':
     v=c.get('data',{})
     if isinstance(v,dict):return v
     try:return json.loads(v)
     except Exception:return {}
   return {}
  def summ(sub,lake):
   o,m,s=ey(sub,lake)
   entities={q['concept']:q for q in o['ontology'] if q.get('type')!='ValueType'}
   parents=[str(f)for q in entities.values() for f in listify(q.get('extends')) if type(f)==str and f in entities]
   ecm=[q for q in m.get('concept_mappings',[]) if q.get('concept') in entities]
   ds=s['datasets']; flds=[f for t in ds for f in t.get('fields',[])]
   C=Counter()
   for t in ds:
    pars=ext(t).get('parse') or {}
    if pars.get('header') is False and pars.get('names'):C['header_false']+=1
    if t.get('primary_key'):C['pk']+=1
    for f in t.get('fields',[]):
     for k in ['unit','na_values','value_labels']:
      if ext(f).get(k):C['published_'+k]+=1
   for q in ecm:
    if q.get('object_mappings'):C['with_object']+=1
    if q.get('link_mappings'):C['with_link']+=1
   return dict(datasets=len(ds),fields=len(flds),ents=len(entities),parents=dict(Counter(parents)),entity_maps=len(ecm),raw_joins=len(s.get('relationships') or []),raw_metrics=len(s.get('metrics') or []),**C)
  def wgdata(sub,lake):
   b=sub/'builds'/lake;P=load(snap(b)/'patch.json');D=P['objects']
   views=Counter(t['kind'] for t in D if t['id'].startswith('View:'))
   slots=[t for t in D if t['id'].startswith('DecisionSlot:')]
   res=dict(snapshot=snap(b).name,views=dict(views),slot_counts=dict(Counter(t['kind'] for t in slots)))
   for k in ['unit','na_values','value_labels']:
    for key in ('domain','selected'):
     res[key+'_'+k]=sum(('"'+k+'"')in str(t[key]) for t in slots if t['kind']=='annotation')
   res['field_refs']=sum(t['id'].startswith('FieldRef:')for t in D)
   eps=load(b/'build.json')['epochs']
   for key in ('new_conflicts','resolved_slots','proposals'):
    res[key]=sum(e.get(key,0)for e in eps)
   res['epoch2']=sum(e['proposals']for e in eps if e['epoch']>=2)
   res['no_identity']=sum(t['kind']=='identity' and t['selected']=='OFF' for t in slots)
   res['guard_changeable']=sum(t['kind']=='guard' and len(t['domain'])>1 for t in slots)
   res['join_open']=sum(t['kind']=='join_key' and t['selected']!='OFF' for t in slots)
   res['join_off']=sum(t['kind']=='join_key' and t['selected']=='OFF' for t in slots)
   return res
  out=[]
  for a in [auto,l0,'Cplus']:
   sub=rob if a=='Cplus' else osub(a)
   for q in lines(sub/'scores-11metrics/runs.jsonl'):
    if q['status']!='ok':continue
    i=q['unit'];u=q['score'];lake=q['dataset']+'-'+i
    def nums(d):return {k:v for k,v in d.items() if type(v) in (int,float)}
    base=dict(method=a,unit=i,dataset=q['dataset'],concept_match=nums(u['concepts']),join=nums(u['joins']),semantic=nums(u['joins']['semantic']))
    for k,t in u['attributes'].items():base['attr_'+k]=nums(t)
    for k,t in u['layers'].items():
     if type(t)==dict:base[k]=nums(t)
    if a!='Cplus':base.update(wgdata(sub,lake))
    base.update(summ(sub,lake))
    out.append(base)
  print(json.dumps(out,ensure_ascii=True))
 elif mode=='burr_evidence':
  scenes=['iswc','mondial','npd','rba']
  def slinfo(df):
   D={t['id']:t for t in df['objects']}
   def src(q):return Path(D[q]['path']).stem
   def join(e):
    c=json.loads(e['claim'])
    return dict(source=src(e['root']),target=src(c['right']),cols=c['columns'],kind=c.get('kind'),n=c.get('non_null_rows'),ndv=c.get('source_distinct'),m=c.get('matched_rows'),mk=c.get('matched_distinct'),tndv=c.get('target_distinct'),orphans=c.get('orphans'),scope=e.get('completeness'))
   def inds(ids):return [join(D[k]) for k in ids if D[k].get('test')=='IND']
   views=[t for t in D.values() if t['id'].startswith('View:')]
   V={dict(v['slots'])['join_key']:v for v in views if v['kind']=='relationship'}
   slots={}
   for t in D.values():
    if t.get('kind')!='join_key':continue
    v=V.get(t['id']); j=inds(v['evidence']) if v else []
    assert len(j)<=1
    domain=tuple(sorted(t['domain']))
    key=hashlib.sha256(str(domain).encode()).hexdigest()[:16]
    assert key not in slots
    s={k:t[k] for k in ('selected','state','backbone','exposure')}
    s.update(evidence=hashlib.sha256(str(sorted(t['evidence'])).encode()).hexdigest()[:16],types=dict(Counter(D[k].get('test') for k in t['evidence'])),nchoices=len(domain),ind=inds(t['evidence']),chosen=j[0] if j else None)
    slots[key]=s
   return dict(slots=slots,views=dict(Counter(t['kind'] for t in views)),sources=[src(t['id']) for t in D.values()if t['id'].startswith('SourceRef:')],ev=dict(Counter(t['test'] for t in D.values()if t['id'].startswith('Evidence:'))))
  def pred(a):
   return dict(classes=[[x.get('name'),x.get('id')] for x in a['classes']],columns=[[x.get('column'),x.get('belongsToClassMap')] for x in a['data_properties']],relations=[dict(tag='ddl' if (x.get('mapping_id') or '').startswith('fk_') else 'other',join=x.get('join'),left=x.get('belongsToClassMap'),right=x.get('refersToClassMap'),constant='constantValue' in x,condition=x.get('condition')) for x in a['object_properties']])
  results=[]
  for i,name in enumerate(scenes):
   for a in (l0,auto,'Cplus'):
    if a=='Cplus':
     P=rbu/'runs'/('real_world__'+name)/'mapping.json'; rec={}
    else:
     b=bn(i,a); P=snap(b)/'burr/prediction.json'
     rec=slinfo(load(snap(b)/'patch.json'));rec['snapshot']=snap(b).name
    rec.update(method=a,scene=name,pred=pred(load(P)),sha256=sha(P));results.append(rec)
  print(json.dumps(results,ensure_ascii=True))
 elif mode=='micro_evidence':
  out=[]
  for x in range(4,58):
   for a in [auto,l0]:
    p=snap(bn(x,a));q=load(p/'burr/prediction.json')
    v=load(p/'patch.json');D={t['id']:t for t in v['objects']}
    out.append(dict(unit='unit_%03d'%x,method=a,snapshot=p.name,classes=[dict(id=t.get('id'),bnode=t.get('bNodeIdColumns'))for t in q['classes']],attrs=[t['column']for t in q['data_properties']],joins=[t.get('join') for t in q['object_properties']if t.get('refersToClassMap')],constants=[(t.get('condition') or [''])[0].split(' =')[0]for t in q['object_properties']if t.get('constantValue')!=None],views=dict(Counter(t.get('kind')for t in D.values()if t['id'].startswith('View'))),choices=dict(Counter(t.get('kind')for t in D.values()if t['id'].startswith('DecisionSlot')))))
  print(json.dumps(out,ensure_ascii=True))
 elif mode=='lineage':
  import yaml
  def ey(sub,lake):
   p=next((sub/'runs').iterdir())/lake/'eob'
   return [yaml.load(next(p.glob('*.'+k+'.yaml')).read_bytes(),Loader=yaml.CSafeLoader) for k in ['ontology','mapping','semantic_model']]
  def listify(q):
   return q if isinstance(q,list) else [q] if q else []
  def ext(t):
   for c in listify(t.get('custom_extensions')):
    if isinstance(c,dict) and c.get('vendor_name')=='EOB':
     v=c.get('data',{})
     if isinstance(v,dict):return v
     try:return json.loads(v)
     except Exception:return {}
   return {}
  out={}
  for i,name in enumerate(['iswc','mondial','npd','rba']):
   b=bn(i);p=snap(b)
   v=load(p/'burr/projection.json')['reasons']
   dec=[json.loads(t) for k,t in load(p/'patch.json')['declarations']]
   loss={k:r for k,r in v.items() if ':' not in k and '.' in k}
   out[name]=dict(reasons=loss,epochs=[{k:e.get(k)for k in ['epoch','new_conflicts','resolved_slots','proposals','tasks']} for e in load(b/'build.json')['epochs']],declarations=len(dec),primary=sum(bool(t.get('primary_key'))for t in dec),fk=sum(len(t.get('foreign_keys') or []) for t in dec))
  stats=[]
  for b in sorted((osub(auto)/'builds').iterdir()):
   if not (b/'build.json').is_file():continue
   lake=b.name
   D={t['id']:t for t in load(snap(b)/'patch.json')['objects']}
   count=Counter()
   for t in D.values():
    if t['id'].startswith('DecisionSlot:') and t.get('kind')=='identity' and t['selected']=='UNRESOLVED':
     count['unresolved']+=1
     if len(t['domain'])==1:count['empty_identity']+=1
   groups=defaultdict(lambda:defaultdict(set))
   for t in D.values():
    if not t['id'].startswith('FieldRef:'):continue
    if t['owner'] not in D:continue
    name=D[t['owner']].get('path')
    if name:groups[name][t['ordinal']].add(str(t['raw']))
   o,m,s=ey(osub(auto),lake)
   for ds in s.get('datasets',[]):
    info=ext(ds);parse=info.get('parse') or {}
    path=(info.get('raw') or {}).get('path');names=parse.get('names')
    if not isinstance(path,str) or not path.lower().endswith('.csv') or not names or parse.get('header')!=False:continue
    count['csv_named']+=1
    g=groups.get(path)
    if not g or sorted(g)!=list(range(len(names))) or any(len(v)!=1 for v in g.values()) or len(ds.get('fields',[]))!=len(names):continue
    if not all(f.get('expression',{}).get('dialects',[{}])[0].get('expression')=='"'+nm+'"' for nm,f in zip(names,ds['fields'])):continue
    raw=[next(iter(g[i])) for i in range(len(names))]
    if len(set(x.casefold() for x in raw))!=len(raw) or not all(x and x==x.strip() for x in raw):continue
    count['csv_aligned']+=1
    count['fields_checked']+=len(names)
    changed=sum(x!=y for x,y in zip(raw,names))
    ci=sum(x.casefold()!=y.casefold() for x,y in zip(raw,names))
    count['case_only']+=changed-ci
    count['noncase']+=ci
    count['tables_changed']+=int(changed>0)
   for t in D.values():
    if t.get('kind')=='join_key' and t['selected']!='OFF':
     count['join_'+t['state']]+=1
   stats.append(dict(lake=lake,**count))
  sha_files={}
  for k in ['induction/tasks','induction/enrichment','candidates/topology','candidates/joins','compiler/semantic','compiler/ob','compiler/burr','solver/factors','induction/engine','recovery/detect']:
   p=root.parent/('witnessgraph_v1/witnessgraph/'+k+'.py');sha_files[k]=sha(p)
  print(json.dumps(dict(ob=stats,burr=out,sha=sha_files),ensure_ascii=True))
 elif mode=='attribution_builds':
  out=[]
  for a in [l0,auto]:
   for label,base in [('OB',osub(a)),('Burr',wbu/a)]:
    for folder in sorted((base/'builds').iterdir()):
     if not (folder/'build.json').is_file():continue
     b=load(folder/'build.json')
     raw=load(snap(folder)/'patch.json')
     rec=dict(benchmark=label,arm=a,unit=folder.name,snapshot=b['snapshot_id'],revision=b['build_revision'])
     rec['identity_unresolved_only']=sum(t.get('kind')=='identity' and t['domain']==['UNRESOLVED']for t in raw['objects'])
     rec['join_slots']=sum(t.get('kind')=='join_key'for t in raw['objects'])
     rec['epoch']=[{k:e[k] for k in ['epoch','new_conflicts','proposals','abstains','resolved_slots','verification_rejected','invalid_proposals','new_candidates','effective_evidence_delta']if k in e} for e in b['epochs']]
     hashes={k:v for k,v in b['code']['build'].items() if k.startswith('witnessgraph/')}
     rec['hashes']={k:v for k,v in hashes.items() if k.split('/')[-1] in ['joins.py','topology.py','semantic.py','ob.py','burr.py','delimited.py','tasks.py','engine.py','enrichment.py','detect.py']}
     out.append(rec)
  print(json.dumps(out,ensure_ascii=True))
 else:raise SystemExit("Unknown extract")
