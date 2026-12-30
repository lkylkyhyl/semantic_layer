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
z2=zipfile.ZipFile(dst/'burr_results.zip')
bname='burr_full58'
new=records(z2,bname);pre=records(z2,'earlier/'+bname)
h=summary(z2,bname)
old=jl(D/'burr_full58_v1_1/records.jsonl')
cp=jl(r/'coding_agent_repair_eval_20261217/burr_c_repaired_27b/records.jsonl')
def bysid(q,a=None):return index([t for t in q if a==None or t['arm']==a],'scenario_id')
M={A:bysid(new,A),L:bysid(new,L),C:bysid(cp),O:bysid(old,A),P0:bysid(old,L),'pre_hotfix':bysid(pre,A)}
K=sorted(M[A])
for a,rows in M.items():
 assert len(rows)==58 and sorted(rows)==K
 assert all(t['score']['valid'] and t['score']['gt_counts']==M[A][k]['score']['gt_counts'] for k,t in rows.items())
def val(a,k,metric):
 s=M[a][k]['score']
 if metric=='name_macro':return s['name_based']['macro_f1']
 return s['mapping_based'][metric]
real=[i for i in K if M[A][i]['split']=='real_world']
micro=sorted(set(K)-set(real))
pos=[i for i in micro if M[A][i]['score']['gt_counts']['relations']>0]
assert (len(real),len(micro),len(pos))==(4,54,37)
groups={'all':K,'Real4':real,'Micro54':micro,'MicroRel37':pos,'MicroNoRel17':[k for k in micro if k not in pos],**{k:[i for i in micro if M[A][i]['category']==k] for k in sorted({M[A][i]['category']for i in micro})}}
met=['macro_f1','cls_f1','rel_f1','attr_f1','name_macro']
def agg(ids,m='macro_f1',a=A,ref=C):
 def vals(a):return [val(a,k,m)for k in ids]
 return dict(n=len(ids),metric=m,**{a0:mean(vals(a0))for a0 in M},**diffs(vals(a),vals(ref)))
grows=[dict(group=g,**agg(ids,m))for g,ids in groups.items()for m in met]
dump('burr_groups.csv',grows)
def row(k,a):
 q=M[a][k];s=q['score']
 out=dict(unit=M[A][k]['unit'],scenario=k,arm=a,**{m:val(a,k,m) for m in met})
 for field,abbr in [('attributes','attr'),('relations','rel'),('classes','cls')]:
  gt=s['gt_counts'][field]
  pred=s['pred_counts'][field]
  tp=round(s['mapping_based'][abbr+'_recall']*gt)
  out.update({abbr+'_hit':tp,abbr+'_pred':pred,abbr+'_gt':gt})
 return out
cases=[row(k,a) for k in K for a in M]
dump('burr_cases.csv',cases)
for a in [A,L]:
 assert h[a]['errors']==0 and h[a]['degraded']==0 and abs(h[a]['mapping']['macro_f1']['overall']-grows[0][a])<1e-5
 print(a,h[a]['build_seconds'],h[a]['llm_usage'].get('calls'))
print('group metric Auto L0 Cplus v1.1-Auto v1.1-L0 pre-hotfix gain vs C+, wins losses ties')
for z0 in grows:
 if z0['group'] in ('all','Real4','Micro54','MicroRel37') and (z0['metric']=='macro_f1' or z0['metric']=='rel_f1' or z0['group']=='Real4'):
  print(z0['group'],z0['metric'],*[round(z0[a],5)for a in M],*[round(z0[a],5)for a in ['delta','wins','losses','ties']])
for k in real:print(k,*[round(val(a,k,'macro_f1'),4)for a in M])
for t in cases:
 if t['unit']=='unit_002': print('NPD',t['arm'],'rel',t['rel_hit'],t['rel_pred'],'attr',t['attr_hit'],t['attr_pred'])
d=j(dst/'burr_native.json')
assert len(d)==116
for a in [A,L]:
 data=[t for t in d if t['arm']==a]; assert len(data)==58 and all(t['revision']==h[a]['build_revision']and not t['degraded']for t in data)
 print(a,'epoch2', {k:sum(t.get(k,0) for t in data) for k in ['e2_structural_reviews','e2_review_changes','e2_calls','ambiguous','ambiguous_off']},'ref',sum((Counter(t['by_reason'])for t in data),Counter()))
