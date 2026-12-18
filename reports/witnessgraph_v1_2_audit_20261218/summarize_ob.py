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
M={a:index(ac(a))for a in (A,L)}
for d0,name,a0 in [('ob_full99_auto',O,A),('ob_full99_l0',P0,L)]:
 M[name]=index([x['metrics']for x in jl(D/d0/'records.jsonl')if x['arm']==a0])
M[C]=index(cs(r/'coding_agent_repair_eval_20261217/ob_c_repaired_27b/scores-11metrics/scores_11metrics.csv'))
K=sorted(M[A]);assert len(K)==99 and all(m.keys()==set(K)for m in M.values())
ds={i:M[A][i]['dataset']for i in K}; suites=sorted(set(ds.values()))
ls=[t.split() for t in ['parse grain_lenient join_semantic_f1 attr_semantics metrics','column_binding concept_match conditional_mapping','relations hierarchy constraints']]
mds=sum(ls,[])
def val(a,i,k):
 t=M[a][i];return float(t[k]) if t['status']=='ok'and t[k]!='' else None
def part(a,i,k):
 x=val(a,i,k)
 if x is None:return 0.
 lay=next(lay for lay in ls if k in lay)
 return x/(3*sum(val(a,i,n)!=None for n in lay))
def obj(a,i):return sum(part(a,i,k)for k in mds)
W={i:1/(3*sum(x==ds[i]for x in ds.values()))for i in K}
shared=[i for i in K if M[C][i]['status']=='ok']
assert len(shared)==72
def gap(a,b,ids):return sum(W[i]*(obj(a,i)-obj(b,i))for i in ids)
def suite(a,ids):return mean(mean(obj(a,i)for i in ids if ds[i]==s)for s in suites if any(ds[i]==s for i in ids))
def summ(a,ids,k):
 return mean(mean(val(a,i,k)if M[a][i]['status']=='ok' else 0 for i in ids if ds[i]==s and (M[a][i]['status']!='ok'or val(a,i,k)!=None))for s in suites if any(ds[i]==s and (M[a][i]['status']!='ok'or val(a,i,k)!=None)for i in ids))
for a in (A,L):
 for i in K:
  assert abs(obj(a,i)-float(M[a][i]['objective']))<.0006
def grp(a,b,ids,label):
 dif=[obj(a,i)-obj(b,i) for i in ids]
 return dict(group=label,n=len(ids),left=a,right=b,score_a=suite(a,ids),score_b=suite(b,ids),wins=sum(x>.00051 for x in dif),losses=sum(x<-.00051 for x in dif),delta99=gap(a,b,ids))
OT=[grp(a,b,ids,label)for a,b in [(A,O),(A,C),(L,P0),(A,L)]for label,ids in [('all',K),('shared',shared),('C_failed',[i for i in K if i not in shared])]+[(s,[i for i in K if ds[i]==s])for s in suites]]
met=[dict(metric=k,auto=summ(A,K,k),before=summ(O,K,k),cplus=summ(C,K,k),L0=summ(L,K,k),delta99_prev=sum(W[i]*(part(A,i,k)-part(O,i,k))for i in K),delta99_shared_cplus=sum(W[i]*(part(A,i,k)-part(C,i,k))for i in shared),delta99_auto_L0=sum(W[i]*(part(A,i,k)-part(L,i,k))for i in K))for k in mds]
def show(rows):
 print(*rows[0].keys())
 for e in rows:print(*[round(t,5) if type(t)==float else t for t in e.values()])

dump('ob_groups.csv',OT)
dump('ob_metrics.csv',met)
dump('ob_lakes.csv',[dict(dataset=ds[k],unit=k,weight=W[k],shared=int(k in shared),v12=obj(A,k),v11=obj(O,k),cplus=obj(C,k),l0=obj(L,k),delta_vs_v11=obj(A,k)-obj(O,k),contribution_vs_v11=W[k]*(obj(A,k)-obj(O,k)),**{t+'_contrib_vs_v11':W[k]*(part(A,k,t)-part(O,k,t)) for t in mds}) for k in sorted(K,key=lambda i:W[i]*(obj(A,i)-obj(O,i)))])
d=j(dst/'ob_native.json')
assert len(d)==198
for a in (A,L):
 h=audit(a)[a]; assert h['valid']==99 and h['degraded']==0 and h['errors']==0
 manifest={k:v for k,v in h['code']['build'].items() if '#'not in k}
 assert all(hashlib.sha256(z.read(k)).hexdigest()==v for k,v in manifest.items())
 assert all(row['revision']==h['build_revision'] and not row['degraded'] for row in d if row['arm']==a)
 print(a,'Hash-verified files',len(manifest),'from objective',sum(float(M[a][i]['objective'])*W[i]for i in K),'from components',suite(a,K))
a=[row for row in d if row['arm']==A]
assert len(a)==len({t['unit']for t in a})==99
def counts(a,field):
 return sum((Counter(q.get(field,{}))for q in a),Counter())
print('Auto/L0 differing unit counts',{k:sum(M[A][u][k]!=M[L][u][k] for u in K)for k in ('join_semantic_f1','attr_semantics','attr_unit','na_values','value_labels')})
print('Auto',counts(a,'extension_delta'),counts(a,'e1_attr'),counts(a,'e1_tasks'))
print('Epoch 2',Counter(k for t in a for k in t.get('e2_tasks',{})),{k:sum(t.get(k,0)for t in a)for k in ['e2_calls','e2_review_changes','e2_structural_reviews','join_key_uncertain']})
print('Shared', {k:counts([q for q in a if q['unit']in shared],k)for k in ('attr_unit','attr_datatype','attr_na_values','attr_value_labels')})
assert abs(sum(y['delta99_prev']for y in met)-gap(A,O,K))<1e-9
show(OT[:3])
