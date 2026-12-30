from pathlib import Path as P
import json,hashlib,statistics as st,collections,zipfile,csv,difflib
from collections import Counter,defaultdict
from statistics import mean
dst=P(__file__).resolve().parent
r=dst.parent
z=zipfile.ZipFile(dst/'source_298c67ef.zip')
def read(f):return f.read_text(encoding='utf-8-sig')
def j(f):return json.loads(read(f))
def jl(f):return [json.loads(q) for q in read(f).splitlines()if q.strip()]
def cs(f):return list(csv.DictReader(read(f).splitlines()))
def bz(f):return z.read(f).decode('utf-8-sig')
def getfile(f):return bz(('' if f.startswith(('tests/','wg_experiments/'))else 'witnessgraph/')+f+'.py')
def audit(f):return json.loads(bz('audit/'+f+'.json'))
def ac(f):return list(csv.DictReader(bz('audit/'+f+'.csv').splitlines()))
A='wg_27b_auto';L='wg_l0_full';C='Cplus'
D=r/'witnessgraph_v1_1_eval_20261217/v1_1_eval'
def index(rows,k='unit'):
 q={t[k]:t for t in rows}
 assert len(q)==len(rows)
 return q
def dump(name,rows):
 with (dst/name).open('w',encoding='utf-8-sig',newline='') as fp:
  wr=csv.DictWriter(fp,fieldnames=list(rows[0]));wr.writeheader()
  for q in rows:wr.writerow({k:(round(y,8)if type(y)==float else y)for k,y in q.items()})
 assert len(cs(dst/name))==len(rows)
O='prev_Auto';P0='prev_L0'

def records(zp,idx):
 return [json.loads(t)for t in zp.read(idx+'/records.jsonl').decode('utf8').splitlines() if t.strip()]
def summary(zp,idx):
 return json.loads(zp.read(idx+'/summary.json'))
def diffs(x,y,tol=0.00001):
 assert len(x)==len(y)
 ds=[a-b for a,b in zip(x,y)]
 wins=sum(t>tol for t in ds)
 losses=sum(t< -tol for t in ds)
 return dict(delta=mean(ds),wins=wins,losses=losses,ties=len(ds)-wins-losses)
import math
zd=zipfile.ZipFile(dst/'dab_results.zip')
def byid(t):return index(t,'task_id')
folder='dab_open200'
n=byid(records(zd,folder))
old=byid(jl(D/'dab_open200/records.jsonl'))
pre=byid(records(zd,'earlier/'+folder))
diag=byid(cs(r/'witnessgraph_v1_1_review_20261217/dab_tasks.csv'))
sm=summary(zd,folder)[A]
assert len(n)==200 and n.keys()==old.keys()==pre.keys()==diag.keys()
assert sm['errors']==0 and not sm['degraded'] and sm['split']=='open200'
def pexact(w,l):
 return min(1,2*sum(math.comb(w+l,k)for k in range(min(w,l)+1))/2**(w+l))
def bit(b,k,m='audited_ext_correct'):
 if b=='E':return int(diag[k]['E' if m.startswith('audited')else 'E_official'])
 return int(b[k][m])
K=sorted(n,key=int)
assert all(bit(old,k)==int(diag[k]['v11'])and bit(old,k,'official_correct')==int(diag[k]['official']) for k in K)
for a in [n,old,pre]:
 assert all(a[k]['status']in ('ok','hit_turn_limit')and a[k]['level']==diag[k]['level']for k in K)
def nright(b,ids,m='audited_ext_correct'):return sum(bit(b,k,m)for k in ids)
for m in ['official_correct','audited_ext_correct']:
 assert nright(n,K,m)==sm['overall'][m]
def typ(k):return diag[k]['category']
def limit(x):return int(x['status']=='hit_turn_limit')
def missed(x):return int(any(t.get('missing_refs')for t in x['delivery']))
def missparam(x):return int(any(t.get('missing_params') for t in x['delivery']))
def nerr(x):return int(bool(x['tool_error_counts']))
def bycat(names):return [k for k in K if typ(k) in names.split()]
static=bycat('filter_ids mean_credit mean_account mean_mcc')
trans=bycat('payment_ids total_fees rate_change')
cx=bycat('total_fees counterfactual_aci steer')
assert (len(static),len(trans),len(cx))==(41,57,41)
groups=dict(full=K,easy=[k for k in K if diag[k]['level']=='easy'],hard=[k for k in K if diag[k]['level']=='hard'],static41=static,transaction57=trans,complex41=cx,others102=[k for k in K if k not in static+trans],open80=[k for k in K if diag[k]['open80']=='1'],rest120=[k for k in K if diag[k]['open80']=='0'])
groups.update({k:bycat(k)for k in sorted({typ(x) for x in K})})
for t in cs(r/'witnessgraph_v1_1_review_20261217/dab_groups.csv'):
 if t['group']in groups:
  s=groups[t['group']]
  assert len(s)==int(t['n'])and nright(old,s)==int(t['v11'])and nright('E',s)==int(t['E']),t['group']
refs={'v11':old,'pre':pre,'E':'E'}
roots=j(dst/'dab_roots.json')
for tag,q in [('v12',n),('pre',pre),('v11',old)]:
 assert all(t['snapshot_id']==roots[tag]['snapshot'] for t in q.values())
def roots_present(tag,item,which):
 return int(any(set(t['returned_roots'])&set(roots[tag]['refs'][which]) for t in item['delivery']))
def group(g,ids):
 t=dict(group=g,N=len(ids),v12=nright(n,ids),**{k:nright(v,ids)for k,v in refs.items()})
 for tag,q in [('v12',n),*refs.items()]:
  t[tag+'_official']=nright(q,ids,'official_correct')
  if tag!='v12':
   w=sum(bit(n,k)>bit(q,k)for k in ids)
   l=sum(bit(n,k)<bit(q,k)for k in ids)
   t[tag+'_won']=w;t[tag+'_lost']=l;t[tag+'_exact_p']=pexact(w,l)
  if tag=='E':continue
  for which in roots[tag]['refs']:
   t[tag+'_delivered_'+which]=sum(roots_present(tag,q[k],which) for k in ids)
  for m,fun in [('limit',limit),('limit_correct',lambda x:limit(x)*int(x['audited_ext_correct'])),('with_tool_errors',nerr),('tool_errors_correct',lambda x:nerr(x)*int(x['audited_ext_correct'])),('with_missing_refs',missed),('with_missing_params',missparam),('forced',lambda x:int(x['forced_final_used'])),('zero_resolve',lambda x:int(not x['delivery'])),('in_tokens',lambda x:x['prompt_tokens']),('out_tokens',lambda x:x['completion_tokens']),('seconds',lambda x:x['elapsed_s'])]:
   t[tag+'_'+m]=sum(fun(q[k]) for k in ids)
 return t
rows=[group(g,ids)for g,ids in groups.items()]
dump('dab_groups.csv',rows)
dump('dab_tasks.csv',[dict(task_id=k,level=n[k]['level'],category=typ(k),v12=bit(n,k),v11=bit(old,k),pre=bit(pre,k),E=bit('E',k),official=bit(n,k,'official_correct'),turns=n[k]['turns'],limit=limit(n[k]),err=nerr(n[k]),missing_refs=missed(n[k]),missing_params=missparam(n[k]),resolve_calls=len(n[k]['delivery']),forced_final=n[k]['forced_final_used'],in_tokens=n[k]['prompt_tokens'],out_tokens=n[k]['completion_tokens'],elapsed=n[k]['elapsed_s'],**{tag+'_delivered_'+which:roots_present(tag,q[k],which)for tag,q in [('v12',n),('v11',old),('pre',pre)]for which in roots[tag]['refs']})for k in K])
assert rows[0]['v12_limit']==sm['hit_turn_limit']and rows[0]['v12_with_tool_errors']==sm['tool_error_tasks']
print('N, Auto v1.2, v1.1, before hotfix, E, wins and losses vs E, McNemar p, hit limit, tool error tasks')
for t in rows:
 print(t['group'],*[round(t[k],4)for k in ('N','v12','v11','pre','E','E_won','E_lost','E_exact_p','v12_limit','v12_with_tool_errors')])
print('Full',rows[0])
print('same v1.1 solver, scorer, old v1.2 solver, scorer:',[next(iter(t.values()))[k]==sm[k] for t in [old,pre]for k in ['solver_revision','scorer_revision']])
