"""Summarize existing reports, snapshots and submitted YAML. Reads only. No model or scorer invocation.
Archive context: wg_experiments/results/dev_eval_27b. The JSON result is bundled.
"""
from pathlib import Path
import json
from collections import Counter,defaultdict
def load(f):return json.loads(f.read_text())
def lines(f):return [json.loads(t) for t in f.read_text().splitlines() if t.strip()]
d=Path('../v1_1_eval')
auto='wg_27b_auto'
def osub(a):return d/'ob_full99_auto'/a
wbu=d/'burr_full58_v1_1'
rob=Path('/data/workspace/yanmy/witnessgraph_baselines_20261213/repair_runs_20261217/stage2_full/ob_c_repaired_27b')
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
def epochs(folder):
 b=load(folder/'build.json')
 snapshots=b['snapshots']
 assert len(snapshots)==3
 data=dict(folder=folder.name,snapshot=b['snapshot_id'])
 slots=[]
 for phase,s in enumerate(snapshots):
  p=load(folder/'snapshots'/s/'patch.json')['objects']
  ts=[t for t in p if t['id'].startswith('DecisionSlot:')]
  uncertain=Counter(t['kind'] for t in ts if t['backbone']=='UNDERDETERMINED')
  for k in ('identity','guard','join_key','entity_bundle','entity_layout','cardinality','association'):
   data[k+str(phase)]=uncertain[k]
  slots.append(Counter((t['kind'],tuple(sorted(t['domain'])),t['selected'],t['backbone'],t['state'],t['exposure']) for t in ts))
  if phase==1:
   vs=[v for v in p if v['id'].startswith('View:')]
   ids=[v['id'] for v in ts if v['kind']=='identity' and v['backbone']=='UNDERDETERMINED']
   if ids:
    incident=[]
    for sid in ids:
     refs=set(q for v in vs if sid in dict(v['slots']).values() and v['kind']=='entity' for q in v['sources'])
     incident.append(sum(bool(refs.intersection(v['sources'])) for v in vs if v['kind']=='relationship') if refs else -1)
    data['ambiguous_identity_degrees']=','.join(map(str,incident))
 data['same_slot_bag_12']=int(slots[1]==slots[2])
 data['changed_slot_kinds']='|'.join(sorted(set(k[0] for i,j in [(1,2),(2,1)]for k in (slots[i]-slots[j]))))
 data['e1_fallback']=int(bool(b['epochs'][1].get('fallback')))
 e=b['epochs'][2]
 data['e2_calls']=e['llm_usage']['calls'];data['e2_tasks']=sum(e['tasks'].values());data['e2_proposals']=e['proposals']
 return data,{t['id']:t for t in p}

def export(lake,D):
 s=ey(osub(auto),lake)[2]
 t=Counter()
 aligned=defaultdict(list)
 owned=defaultdict(dict)
 for v in D.values():
  if v['id'].startswith('FieldRef:'):owned[v['owner']][v['ordinal']]=v['raw']
  if v['id'].startswith('DecisionSlot:') and v['kind']=='annotation' and v['selected']!='OFF':
   props=json.loads(v['selected']).get('fields',{})
   if props:
    t['chosen_batches']+=1
    t['max_width']=max(t['max_width'],len(props))
    na=sum(bool(m.get('na_values')) for m in props.values())
    t['na_native']+=na
    t['na_in_enum_batch']+=na*int(any(m.get('enum')for m in props.values()))
    t['na_without_enum_batch']+=na*int(not any(m.get('enum')for m in props.values()))
    t['na_same_col_enum']+=sum(bool(m.get('enum'))and bool(m.get('na_values')) for m in props.values())
    t['na_fields_in_batches_without_anything_else']+=na*int(not any(set(m)-{'na_values','label','description'} for m in props.values()))
 for owner,cols in owned.items():
  if sorted(cols)!=list(range(len(cols))):continue
  raw=[cols[i] for i in range(len(cols))]
  ref=D[owner];loc=json.loads(ref['locator'])
  for (fn,_,_), (start,depth,stop,width), sheet,n in loc.get('blocks',[]):
   if len(raw)!=width:continue
   aligned[fn,sheet or '',width].append((start,depth,n,raw,stop,loc.get('operator')))
 counts={}
 for ds in s['datasets']:
  e=ext(ds);p=e.get('parse')or {};fields=ds['fields'];kind=e.get('source_kind');f=(e.get('raw') or {}).get('path')
  t['datasets']+=1
  typ=kind if kind in ('csv','xlsx') else 'other'
  t[typ]+=1;t[typ+'_fields']+=len(fields)
  t[typ+'_string']+=sum(c.get('datatype')=='String' for c in fields)
  t['na_emitted']+=sum(bool(ext(c).get('na_values')) for c in fields)
  counts[ds['name']]=len(fields)
  if p.get('header') is not False:continue
  if all(c.get('expression',{}).get('dialects',[{}])[0].get('expression')=='"'+nm+'"' for nm,c in zip(p.get('names')or [],fields)) and len(p.get('names')or [])==len(fields):t[typ+'_names_as_expressions']+=1
  t['header_false']+=1
  t[typ+'_explicit']+=1
  if kind=='csv':
   if p.get('encoding')!='utf-8-sig':t['other_encoding']+=1
   if p.get('skiprows',0)!=1:t['csv_skip_not_one']+=1
   else:
    if p.get('encoding')=='utf-8-sig':t['csv_skip1_utf8']+=1
  names=p.get('names')or []
  if len(names)!=len(fields):continue
  matches=aligned[f,p.get('sheet')or '',len(fields)]
  if not matches:continue
  opts=[item for item in matches if item[0]+item[1]==p.get('skiprows',0)]
  if len(opts)!=1:continue
  start,depth,n,raw,stop,operator=opts[0]
  t[typ+'_aligned']+=1
  if depth==1 and start==0 and kind=='csv' and p.get('encoding')=='utf-8-sig' and all(x and x==x.strip()for x in raw) and len(set(x.casefold()for x in raw))==len(raw):
   t['csv_simple_upper']+=1
  if operator!='SCAN':t[typ+'_folded']+=1
  if depth!=1:t[typ+'_depth_not_one']+=1
  if start>0:t[typ+'_start_positive']+=1
  t[typ+'_names_checked']+=len(names)
  t[typ+'_case']+=sum(x!=y and x.casefold()==y.casefold()for x,y in zip(raw,names))
  t[typ+'_other']+=sum(x.casefold()!=y.casefold()for x,y in zip(raw,names))
  if len({x.casefold() for x in raw})==len(raw)and all(x and x==x.strip()for x in raw):
   t[typ+'_unique_raw']+=1
 return dict(t),counts

def parsestats(p,counts):
 z=Counter()
 for q in p.get('details',[]):
  st=q['status']
  z[st]+=1
  if st=='wrong':
   same=q['rows_pred']==q['rows_gold']
   z['same_rows' if same else 'different_rows']+=1
   z['rows_below']+=int(q['rows_pred']<q['rows_gold'])
   z['under_90']+=int(q['recall']<.9)
   width=counts.get(q.get('pred'))
   if width!=None:
    z['width_checked']+=1
    z['pred_narrower']+=int(width<q['cols_gold'])
    z['same_rows_narrower']+=int(same and width<q['cols_gold'])
 z['parsed_applicable']=p.get('applicable',0);z['parsed_ok']=p.get('ok',0)
 return dict(z)
stats=[]; epi=[]
for q in lines(osub(auto)/'scores-11metrics/runs.jsonl'):
 lake=q['dataset']+'-'+q['unit']; folder=osub(auto)/'builds'/lake
 row,D=epochs(folder);epi.append(dict(bench='OB',**row))
 out,width=export(lake,D)
 if q['dataset']=='kramabench':out.update(parsestats(q['score']['parse'],width))
 stats.append(dict(unit=q['unit'],suite=q['dataset'],**out))
for folder in sorted((wbu/auto/'builds').glob('unit_*')):
 row,D=epochs(folder);epi.append(dict(bench='Burr',**row))
meta=Counter()
for q in lines(rob/'scores-11metrics/runs.jsonl'):
 if q['status']!='ok': continue
 lake=q['dataset']+'-'+q['unit']
 for ds in ey(rob,lake)[2]['datasets']:
  meta['total']+=1
  meta['explicit_false']+=int((ext(ds).get('parse')or {}).get('header') is False)
print(json.dumps(dict(exports=stats,epochs=epi,cplus=dict(meta)),ensure_ascii=True))
