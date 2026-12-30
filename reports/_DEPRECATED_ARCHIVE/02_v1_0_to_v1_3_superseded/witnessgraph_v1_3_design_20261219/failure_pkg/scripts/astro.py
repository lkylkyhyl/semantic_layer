import json,collections
from pathlib import Path
s=Path('ref_kramabench-astronomy.json').read_text()
a=s.index('"gold": [')+len('"gold": ['); b=s.index('], "pred":',a)
d=json.loads(s[:a]+s[b:]);dec=json.JSONDecoder()
q=json.load(open('base_kramabench-astronomy.json'))
idx={f:k for k,r in q['relations'].items() for f in r['files']}
reps={};freq=collections.Counter()
while a<b:
 e,i=dec.raw_decode(s,a);a=i+2
 key=(idx.get(e[0]),idx.get(e[1]),str(e[2:]),e[0]==e[1])
 freq[key]+=1;reps.setdefault(key,e)
d["gold"]=list(reps.values());d["weights"]=[freq[k] for k in reps]
print(len(d["gold"]),sum(d["weights"]),len(d["pred"]),len(d['gm']))
Path('astro.json').write_text(json.dumps(d))
