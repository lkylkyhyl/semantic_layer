from pathlib import Path as P
import json,csv,zipfile,statistics as st,collections
r=P(__file__).resolve().parent.parent
d=r/'witnessgraph_v1_2_audit_20261218'
old=r/'witnessgraph_v1_1_eval_20261217/v1_1_eval'
def read(p):return p.read_text(encoding='utf-8-sig')
def j(p):return json.loads(read(p))
def cs(p):return list(csv.DictReader(read(p).splitlines()))
def jl(p):return [json.loads(x)for x in read(p).splitlines()if x.strip()]
A='wg_27b_auto';L='wg_l0_full'
def data(t,a=A,prev=False):
 m={'ob':'ob_full99_'+('auto'if a==A else 'l0'),'burr':'burr_full58','dab':'dab_open200'}[t]
 if prev:
  p=old/(m+('_v1_1' if t=='burr'else ''))
  return j(p/'summary.json')[a],[x for x in jl(p/'records.jsonl')if x['arm']==a]
 z=zipfile.ZipFile(d/('source_298c67ef.zip' if t=='ob'else t+'_results.zip'))
 s='audit/'+a+'.json' if t=='ob'else m+'/summary.json'
 g='audit/'+a+'.jsonl' if t=='ob'else m+'/records.jsonl'
 return json.loads(z.read(s))[a],[x for x in map(json.loads,z.read(g).splitlines())if x['arm']==a]
import math
out=[]
def add(scope,method,sec,inp,gen,calls=None,nusage=None):
 q=dict(scope=scope,method=method,n=len(sec),seconds=sum(sec),mean_s=st.mean(sec),median_s=st.median(sec),p95_s=sorted(sec)[math.ceil(len(sec)*.95)-1],tokens_reported_for=nusage if nusage!=None else len(sec),input_tokens=inp,output_tokens=gen,tokens=inp+gen,build_calls=calls)
 out.append(q)
 return q
for t,key in [('ob','unit'),('burr','scenario_id')]:
 c={x[key]:x.get('run',x) for x in jl(r/f'coding_agent_repair_eval_20261217/{t}_c_repaired_27b/records.jsonl')}
 wg={}
 for method,a,prev in [('Auto_v1.2',A,False),('Auto_v1.1',A,True),('L0_v1.2',L,False)]:
  h,x=data(t,a,prev)
  assert len(c)==len(x)and abs(sum(y['seconds'] for y in x)-h['build_seconds'])<0.01
  wg[method]={y[key]:y for y in x}
  assert wg[method].keys()==c.keys()
 sets={'OB99':list(c),'OB72':[i for i in c if c[i]['status']=='ok']}if t=='ob'else {'Burr58':list(c),'Real4':[i for i in c if i.startswith('real_world')],'NPD':['real_world__npd'],'Micro54':[i for i in c if i.startswith('micro')]}
 for scope,ids in sets.items():
  def totals(v):return sum((c[i].get('usage')or {}).get(v,0)for i in ids)
  b=add(scope,'Cplus',[c[i]['seconds']for i in ids],totals('input_tokens'),totals('output_tokens'),nusage=sum(bool(c[i].get('usage'))for i in ids))
  for method,w in wg.items():
   def tot(v):return sum(w[i]['llm_usage'][v]for i in ids)
   now=add(scope,method,[w[i]['seconds']for i in ids],tot('prompt_tokens'),tot('completion_tokens'),tot('calls'))
   if method=='Auto_v1.2':
    print(scope,'speed',round(b['seconds']/now['seconds'],2),'tokens',round(b['tokens']/now['tokens'],2),'win',sum(w[i]['seconds']<c[i]['seconds']for i in ids))
for prev in [False,True]:
 h,x=data('dab',A,prev)
 m='Auto_v1.1'if prev else 'Auto_v1.2'
 u=h['llm_usage']
 add('DAB_graph',m,[h['build_seconds']],u['prompt_tokens'],u['completion_tokens'],u['calls'])
 for scope,rows in [('DAB_solve',x),('DAB_limit',[i for i in x if i['status']=='hit_turn_limit']),('DAB_other',[i for i in x if i['status']!='hit_turn_limit'])]:
  add(scope,m,[q['elapsed_s']for q in rows],sum(q['prompt_tokens']for q in rows),sum(q['completion_tokens']for q in rows))
for q in out:
 if q['scope'] in ('OB99','OB72','Burr58','NPD','Real4','DAB_solve','DAB_limit','DAB_graph'):
  print(*(round(v,2)if isinstance(v,float)else v for v in q.values()))
for m in ['Auto_v1.1','Auto_v1.2']:
 print(m,'total',sum(q['tokens']for q in out if q['method']==m and q['scope']in ['OB99','Burr58','DAB_graph','DAB_solve']))

base=r/'witnessgraph_baselines_20261214'
E=cs(base/'error_attribution/dab_200_paired.csv')
assert len(E)==len({t['task_id'] for t in E})==200
e_in=sum(int(t['E_prompt_tokens'])for t in E)
e_out=sum(int(t['E_completion_tokens'])for t in E)
memo=read(base/'MORNING_SUMMARY.md')
assert 'Evo 228.55 s (209,150 tokens)'in memo and f'51.45 / 123.12 | {e_in:,} / {e_out:,}'in memo
out.append(dict(scope='DAB_graph',method='E',n=1,seconds=228.55,mean_s=228.55,tokens_reported_for=1,tokens=209150))
out.append(dict(scope='DAB_solve',method='E',n=200,mean_s=51.45,p95_s=123.12,tokens_reported_for=200,input_tokens=e_in,output_tokens=e_out,tokens=e_in+e_out))
with (d/'speed_cost.csv').open('w',encoding='utf-8-sig',newline='')as fp:
 writer=csv.DictWriter(fp,fieldnames=list(out[0]))
 writer.writeheader()
 for row in out:writer.writerow({k:round(v,5)if isinstance(v,float)else v for k,v in row.items()})
