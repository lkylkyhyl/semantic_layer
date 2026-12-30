import json,glob,collections,csv
def load(f):return json.load(open(f))
def unitrows(name):return list(csv.DictReader(open(name+'.csv',encoding='utf-8-sig')))
u=unitrows('OB_units')
assert len(u)==99 and len(unitrows('Burr'))==58 and len(unitrows('DABstep'))==200
assert sum(int(r['multiplicity']) for r in unitrows('OB_edges'))==sum(int(x['gold']) for x in u)
a=[load(f) for f in glob.glob('base_*.json')]
assert len(a)==99
for f in glob.glob('base_*.json'):
 x=load(f);y=load(f.replace('base_','cap32_'))
 assert x['joins']==y['joins'] and x['measured']==y['measured'],f
print('Identical per-lake measure records, candidate lists and L0 selections for K=8 and K=32:',len(a))
print('Measured calls, join candidates:',sum(len(q['measured']) for q in a),sum(len(q['joins']) for q in a))
hist=collections.Counter(len(v[0])-int('OFF' in v[0]) for f in glob.glob('ref_*.json') if 'astronomy' not in f for v in load(f)['s2'])
assert not load('astro.json')['s2']
print('Non-OFF options per slot:',sorted(hist.items()),'slots:',sum(hist.values()))
for label,vs in [('all',u),('bi+fda',u[:93]),('krama',u[93:])]:
 assert label=='all' or all(x['unit'].startswith('krama')==(label=='krama') for x in vs)
 print(label,len(vs),{k:round(sum(int(v[k])/int(v['gold']) for v in vs)/len(vs),7) for k in ['probed','domain8','domain32','tp']})
 print('pre-domain loss share',sum(1-int(v['domain8'])/int(v['gold']) for v in vs)/sum(1-int(v['tp'])/int(v['gold']) for v in vs))
print('No change to published Auto outputs was attempted.')
