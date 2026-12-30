import json,os,csv,glob,collections,zipfile,io,statistics as st,itertools
from pathlib import Path
from collections import Counter,defaultdict
z=zipfile.ZipFile(glob.glob(os.environ['B']+'/wg*zip')[0])
def read(p):return z.read(next(k for k in z.namelist() if k.endswith(p))).decode('utf-8-sig')
def write(name,rows):
 with open(name+'.csv','w',encoding='utf-8-sig') as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def lines(s):return list(map(json.loads,read(s+'/records.jsonl').splitlines()))
def load(p):return json.loads(Path(p).read_text())
def key(a,b,pairs,*rest):
 return tuple(sorted(tuple(sorted(((a,x.lower()),(b,y.lower())))) for x,y in pairs))
def display(e):
 a,b,pairs=e[:3];return ' & '.join(f'{a}.{x} = {b}.{y}' for x,y in pairs)
def links(q):
 rel=q["relations"];gen=defaultdict(list);tested=defaultdict(list)
 for out,k in [(gen,"joins"),(tested,"measured")]:
  for row in q[k]:
   a,b,pairs=row[:3];l,r=rel[a],rel[b]
   cols=[(l['raw'].get(x) or x,r['raw'].get(y) or y) for x,y in pairs]
   for f,g in itertools.product(l['files'],r['files']):
    if f==g and all(x.lower()==y.lower() for x,y in cols):continue
    out[key(f,g,cols)].append(row[3:])
 return gen,tested
def stage(q,edge):
 a,b,pairs=edge[:3];rs=q['relations']
 def endpoints(file,columns):
  for r in rs.values():
   if file not in r['files']:continue
   raw=lambda c: (r['raw'].get(c) or c).lower()
   if set(columns)<={raw(c) for c in r['cols']}:
    yield any(set(map(raw,k))==set(columns) for k in r['keys'])
 x,y=zip(*pairs);l=list(endpoints(a,[s.lower() for s in x]));r=list(endpoints(b,[s.lower() for s in y]))
 if not l or not r:return 'endpoint_absent'
 if any(l+r): return 'key_exists_no_probe'
 return 'no_matching_key'
def native(j,k):return set(v for slot in j[k] for v in slot[0] if v!='OFF')
out=[];units=[];met=[];mismatch=[];changes=[];stat=Counter();actual={row['dataset']+'/'+row['unit']:row for row in lines('02_ob_full99/auto')}
for f in sorted(set(glob.glob('ref_*.json')) | {'ref_kramabench-astronomy.json'}):
 t=f[4:];j=load('astro.json' if 'astronomy' in f else f);u=j['unit']; orig=actual[u]['metrics']
 g={key(*e):e for e in j['gold']};p={key(*e):e for e in j['pred']}
 if orig['join_f1'] and round(2*len(g.keys()&p.keys())/(len(g)+len(p)) if g or p else 0,3)!=float(orig['join_f1']):mismatch.append((u,'score'))
 for ops,fields in j['gm']:
  op=set(ops);match=any(fields==pf and (not op or not po or op.intersection(po)) for po,pf in j['pm'])
  status='hit' if match else 'missing_field' if any(c in j['missing'] for c in fields) else 'outside_ops' if op and not op.intersection(['SUM','AVG','COUNT']) else 'multifield' if len(set(x[1] for x in fields))>1 else 'other'
  met.append(dict(unit=u,op='+'.join(ops),fields=' | '.join('.'.join(x) for x in fields)[:500],field_count=len(fields),stage=status))
 if not Path('base_'+t).exists() or not Path('cap32_'+t).exists():continue
 q=load('base_'+t);w=load('cap32_'+t)
 assert q['manifest']==w['manifest']==j['manifest']
 gen,tests=links(q);gd,td=links(w)
 ids={r[3] for r in q['joins'] if r[4]};sel={r[3] for r in q['joins'] if r[3]==r[6]}
 if ids!=native(j,'s0') or ids!=native(j,'s2') or sel!={s[1] for s in j['s0'] if s[1]!='OFF'}:mismatch.append((u,'replay',len(ids),len(native(j,'s2'))))
 dc={k for k,v in gen.items() if any(e[1] for e in v)};dw={k for k,v in gd.items() if any(e[1] for e in v)}
 if dc!=dw or tests.keys()!=td.keys():changes.append((u,len(dc),len(dw),len(tests),len(td)))
 for tag,k in [('d8',dc),('d32',dw),('pool',gen.keys()),('tests',tests.keys()),('published',p.keys())]:
  stat[tag]+=len(k);stat[tag+'tp']+=len(k & g.keys())
 weight={key(*e):wgt for e,wgt in zip(j['gold'],j.get('weights',[]))}
 if weight: assert len(weight)==len(j['gold']) and not p and not dc and not dw and not gen and not gd
 for e,x in g.items():
  cand=gen.get(e,[]);s=[a for a in j['s2'] if any(v[0] in a[0] for v in cand)]
  selected=any(a[1]==v[0] for a in s for v in cand)
  reason='published' if e in p else 'projection' if selected else ('all_unverified' if all(v[2]=='UNVERIFIED' for v in cand if v[1]) else 'competing_or_off') if s else 'outside_domain' if cand else 'filtered' if e in tests else stage(q,x)
  measured=tests.get(e,[])
  out.append(dict(unit=u,multiplicity=weight.get(e,1),ambiguity='|'.join(a[3] for a in s),edge=display(x),card='-'.join(x[3] or []),origin=x[4],stage=reason,probed=int(e in tests),generated=int(bool(cand)),domain8=int(bool(s)),domain32=int(e in dw),selected=int(selected),published=int(e in p),kind='|'.join(sorted({v[2] for v in cand})),link='|'.join(str(v[1]) for v in cand),actual_choice='|'.join(a[1] for a in s),contested=int(any(v[4] for v in cand)),best_inclusion=max([round(v[0],5) for v in measured if v[0]!=None] or ['']),candidate_ids='|'.join(v[0] for v in cand)))
 units.append(dict(unit=u,measured8=len(tests),measured32=len(td),diff_tests=len(tests.keys()^td.keys()),diff_domains=len(dc^dw),diff_selected=int({v[3] for v in q['joins'] if v[3]==v[6]}!={v[3] for v in w['joins'] if v[3]==v[6]}),off_underdetermined=sum(1 for a in j['s2'] if a[1]=='OFF' and a[3]=='UNDERDETERMINED'),gold=sum(weight.values()) if weight else len(g),probed=sum(weight.get(k,1) for k in g.keys()&tests.keys()),generated=len(g.keys()&gen.keys()),domain8=len(g.keys()&dc),domain32=len(g.keys()&dw),tp=len(g.keys()&p.keys()),fp=len(p.keys()-g.keys()),pred=len(p),D8_total=len(dc),D32_total=len(dw),cuts=q['cuts'],review=j['epochs'][-1]['structural_reviews'],cond_gold=j['cond'][0],cond_emitted=j['cond'][1],**{k:orig[k] for k in ('objective','join_semantic_f1','join_f1','metrics','conditional_mapping','hierarchy')}))
assert len(units)==99 and not mismatch, mismatch
print('n',len(units),'errors',mismatch[:5],len(mismatch),'changes',len(changes),changes[:3])
print(stat,Counter(x['stage'] for x in out),Counter(x['stage'] for x in met))
print('pred not domain',sum(x['published'] and not x['domain8'] for x in out))
print('diff',[(x['unit'],x['edge']) for x in out if x['domain8']!=x['domain32']][:4])
print('stages by suite',[(suite,Counter(x['stage'] for x in out if x['unit'].startswith(suite))) for suite in ('bi','fda','krama')])
print('cond',sum(x['cond_gold'] for x in units),sum(x['cond_emitted'] for x in units),sum(x['cond_gold']>0 for x in units),sum(x['cond_gold']>0 and x['cond_emitted']==0 for x in units))
print('review',Counter(x['review'] for x in units))
write('OB_edges',out);write('OB_units',units);write('OB_metrics',met)
burr=list(csv.DictReader(io.StringIO(read('burr_58_itemized_sorted_low_to_high.csv'))))
for row in burr:
 aux=next(x for x in load("guards.json") if x["unit"]==row["unit"])
 row.update({k:v for k,v in aux.items() if k not in ('manifest','unit')})
 b=load('burr_'+row['unit']+'.json')
 assert aux['manifest']==b['manifest']
 row['guard_slots']=b['types'].count('guard');row['join_slots']=b['types'].count('join_key');row['n_joins']=len(b['joins'])
write('Burr',burr)
print('Burr',[(x['unit'],x['guard_slots'],x['n_joins']) for x in burr[:5]])
dab=lines('01_dabstep_open200')
write('DABstep',[{k:x[k] for k in ['task_id','level','official_correct','turns','forced_final_used','tool_error_counts','tool_counts','resolve_truncation']} for x in dab])
print('dab',Counter((x['official_correct'],x['forced_final_used'],bool(x['tool_error_counts'])) for x in dab))

for group in ['main','krama']:
 use=lambda x: (group=='krama')==x['unit'].startswith('krama')
 e=[x for x in out if use(x)];un=[x for x in units if use(x)]
 print(group,len(un),len(e),Counter(x['stage'] for x in e))
 print(Counter((x['stage'],x['contested']) for x in e if x['stage']!='published'))
 print([(k,sum(x[k] for x in un)) for k in ['measured8','measured32','D8_total','D32_total','tp','fp','diff_tests','diff_domains','diff_selected','off_underdetermined','cond_gold','cond_emitted']])
 print('macro',[(k,round(st.mean(x[k]/x['gold'] for x in un if x['gold'])*100,2)) for k in ['probed','generated','domain8','domain32','tp']] if any(x['gold'] for x in un) else 0)
 print('lakes with gold/miss/pre/greatestpre',sum(x['gold']>0 for x in un),sum(x['gold']>x['tp'] for x in un),sum(x['gold']>x['domain8'] for x in un),sum(x['gold']-x['domain8']>x['domain8']-x['tp'] for x in un))
 print('n-n',Counter(x['card'] for x in e if not x['domain8']))
 print('met',Counter(x['stage'] for x in met if use(x)))
 print('repeated',Counter(x['unit'] for x in e if not x['domain8']).most_common(4))
 print('counts',Counter(x['ambiguity'] for x in e if x['stage']=='competing_or_off'))
print('changes',changes[:10])
import re
def new_options(q):
 opts=defaultdict(set)
 def raw(r,c):return (r['raw'].get(c) or c).lower()
 def norm(c):return re.sub(r'[\W_]+','',c.casefold())
 for r,s in itertools.combinations(q['relations'].values(),2):
  for c in r['cols']:
   a=raw(r,c)
   for v in s['cols']:
    b=raw(s,v)
    if not norm(a) or norm(a)!=norm(b):continue
    for f,h in itertools.product(r['files'],s['files']):
     if f==h:continue
     k=key(f,h,[(a,b)])
     opts['same_name'].add(k)
     if [c] in r['keys'] or [v] in s['keys']:opts['key_side'].add(k)
 return opts
added=[];extra=Counter()
for r in units:
 if r['unit'].startswith('krama'):continue
 t=r['unit'].replace('/','-')+'.json'
 q=load('base_'+t);j=load('ref_'+t)
 gen,tests=links(q);ref={key(*e):e for e in j['gold']}
 for label,opts in new_options(q).items():
  for k in sorted(opts-gen.keys()):
   extra[label]+=1
   extra[label+'_gold']+=k in ref
   extra[label+'_fresh']+=k not in tests
   extra[label+'_fresh_gold']+=k in ref and k not in tests
   added.append(dict(unit=r['unit'],strategy=label,edge=str(k),probed=int(k in tests),reference=int(k in ref)))
print(extra);write('OB_proposals',added)
print('losses',Counter((x['stage'],x['actual_choice']=='OFF',x['contested']) for x in out if x['unit'][:3]!='kra' and x['stage'] in ['competing_or_off','all_unverified']))
print('zero',[(len([u for u in units if u['unit'].startswith(k) and u['tp']==0]),len([u for u in units if u['unit'].startswith(k) and u['domain8']==0])) for k in ['bi','fd','kr']])
print('cond',sum(u['cond_gold']>0 for u in units if not u['unit'].startswith('krama')),sum(u['cond_gold']>0 and u['cond_emitted']==0 for u in units if not u['unit'].startswith('krama')))
print('burr',sum(b['reviews'] or 0 for b in burr),sum(b['guards'] for b in burr),sum(b['optional'] for b in burr),sum(b['active'] for b in burr))
print('unique solver ids',sum(x['selected'] and not x['published'] for x in out))

print('astro',[(v['stage'],v['multiplicity']) for v in out if 'astronomy' in v['unit']])
for x in units:
 if x['unit'].startswith('kra'):print(x['unit'],[x[k] for k in ['gold','probed','domain8','domain32','tp','D8_total','fp','diff_domains']])
print('all',len(units),sum(x['gold'] for x in units))
print('macro',[(k,round(st.mean(x[k]/x['gold'] for x in units if x['gold']),5)) for k in ['probed','domain8','domain32','tp']])
print('avg',Counter(v['stage'] for v in out if v['unit'].startswith('krama') and 'astronomy' not in v['unit']))
print('reject-condition',Counter((v['ambiguity'],v['contested']) for v in out if v['stage']=='competing_or_off' and not v['unit'].startswith('krama')))

