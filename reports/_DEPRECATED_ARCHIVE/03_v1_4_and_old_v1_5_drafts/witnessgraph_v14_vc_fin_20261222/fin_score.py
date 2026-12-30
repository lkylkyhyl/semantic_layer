import json,collections,math,random,statistics,hashlib,time
from pathlib import Path
from fin_assets import old,src,F,R
O=R/'results/fin';G=O/'graphs_v2';A=O/'answers_v2'
def read(p):return json.loads(p.read_text())
def evaluate():
 rows=read(src/'test.json')
 exposure=set(read(old/'manifest.json')['doc_id_aliases'])
 assert len(rows)==1200 and len(exposure)==440
 docs={a['doc_id'] for a in rows};assert len(docs)==837 and exposure<=docs
 assert all((G/(d+'.json')).is_file() for d in docs)
 assert all((A/(q['question_id']+'_'+arm+'.json')).is_file() for arm in ['plain','wg'] for q in rows)
 groups=collections.defaultdict(list);cost=collections.Counter();fail=collections.Counter();pred=[]
 for q in rows:
  k=q['question_id'];d=q['doc_id'];truth=q['ground_truth']
  pair=[];hashes=set()
  for arm in ['plain','wg']:
   v=read(A/(k+'_'+arm+'.json'));assert v['id']==k and v['doc']==d and v['arm']==arm and v['graph_hash']==hashlib.sha256((G/(d+'.json')).read_bytes()).hexdigest()
   hashes.add(v['shared']);cost[arm+'_seconds']+=v['seconds']
   for key in ('prompt_tokens','completion_tokens'):cost[arm+'_'+key]+=(v['usage'] or {}).get(key,0)
   try:
    y=json.loads(v['answer'])['answer'];assert type(y) in (int,float) and math.isfinite(y)
    e=.002*abs(truth);correct=int(truth-e<=y<=truth+e)
   except Exception:correct=0;fail[arm]+=1
   pair.append(correct)
  assert len(hashes)==1
  groups[d].append(pair);pred.append([k,d,*pair])
 def summary(ids):
  a=[(sum(x for x,y in groups[d]),sum(y for x,y in groups[d]),len(groups[d])) for d in sorted(ids)]
  n=sum(t for _,_,t in a);rng=random.Random(20261222);diff=[]
  for _ in range(5000):
   sample=rng.choices(a,k=len(a));diff.append(sum(y-x for x,y,t in sample)/sum(t for x,y,t in sample))
  diff.sort()
  return dict(docs=len(a),n=n,correct=[sum(p[i] for p in a) for i in (0,1)],macro=[statistics.mean(p[i]/p[2] for p in a) for i in (0,1)],delta_ci95=[diff[125],diff[4874]],wins=sum(y>x for d in ids for x,y in groups[d]),losses=sum(y<x for d in ids for x,y in groups[d]))
 graphs=[read(G/(d+'.json')) for d in docs]
 report=dict(all=summary(docs),previous_docs=summary(exposure),other_docs=summary(docs-exposure),cost=cost,invalid=fail,build_seconds=sum(g['seconds'] for g in graphs),fallback=sum(g['fallback'] for g in graphs),transport=sum(g['usage']['transport_errors'] for g in graphs),build_calls=sum(g['usage']['calls'] for g in graphs),with_links=sum(any(c.get('links') for c in g['cards']) for g in graphs))
 (O/'paired.json').write_text(json.dumps(pred));(O/'summary.json').write_text(json.dumps(report,indent=2));print(report)
if __name__=='__main__':evaluate()