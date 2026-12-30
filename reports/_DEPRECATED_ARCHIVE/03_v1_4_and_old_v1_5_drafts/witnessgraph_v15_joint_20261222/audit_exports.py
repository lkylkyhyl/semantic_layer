from pathlib import Path
import csv,yaml,collections
folder=Path(__file__).resolve().parent
out=folder/'f422f79988-full'
diags=list(csv.DictReader((folder/'d3fb9b9f79-full/role_diagnostics.csv').open()))
units=sorted(set(x['unit'] for x in diags if x['suite']=='ob'))
def read(a,u):
 version='f422f79988' if a=='T4' else 'd3fb9b9f79'
 path=next((folder.parents[1]/('wg_v15_full_'+version)/'wg_experiments/results'/a/'ob/wg_l0_full/builds'/u).glob('snapshots/*/ob/model.mapping.yaml'))
 data=yaml.load(path.read_bytes(),Loader=yaml.CSafeLoader)
 links=collections.defaultdict(list)
 for c in data['concept_mappings']:
  for row in c.get('link_mappings',[]):
   for child in row.get('children',[]):
    m=child.get('object_mapping',{})
    if 'expression' in m:links[m['expression']].append(c['concept'])
 return {k:sorted(v) for k,v in links.items()}
rows=[]
for u in units:
 values={a:read(a,u) for a in ['T0','T1','T2','T3','T4']}
 exprs=set().union(*[v.keys() for v in values.values()])
 for x in sorted(exprs):
  parents={a:'|'.join(v.get(x,[])) for a,v in values.items()}
  if parents['T1']==parents['T0']==parents['T4'] and parents['T2']==parents['T3']: continue
  counts={a:len(v.get(x,[])) for a,v in values.items()}
  rows.append(dict(unit=u,expression=x,**parents,**{a+'_n':n for a,n in counts.items()}))
  print(u,x,*counts.values())
with (out/'owner_exports.csv').open('w') as f:
 w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)

