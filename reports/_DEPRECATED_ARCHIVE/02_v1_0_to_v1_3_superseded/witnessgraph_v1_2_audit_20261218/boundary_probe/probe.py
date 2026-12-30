"""Offline proposed-edge injection, process-local monkeypatch. No model, no production writes."""
from pathlib import Path
import sys,hashlib,zipfile,csv
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parents[2]))
with zipfile.ZipFile(here.parent/'source_298c67ef.zip')as z:
 for k in z.namelist():
  if k.startswith('witnessgraph/') and k.endswith('.py'):assert (here.parents[2]/k).read_bytes()==z.read(k)
from pathlib import Path
from tempfile import TemporaryDirectory
import importlib, json
from unittest.mock import patch
from witnessgraph.candidates.joins import measure
from wg_experiments.validation.cases.helpers import files
wg=importlib.import_module('witnessgraph.build')
base=wg.discover_joins

from witnessgraph.compiler.semantic import ProgramIndex
def run(n,mode,case):
 def code(k):return 'K'+str(k)
 def region(k):return ['east','west','north'][k%3]
 src=[(code(i%n),region(i%n))for i in range(n*4)]
 dst=[(code(k),region(k))for k in range(n)]
 if case=='different_region':dst=[(code(k),region(k+1)) for k in range(n)]
 if case=='orphan':dst=dst[:-1]
 if case=='duplicate':dst.append(dst[0])
 if case in ('no_context','collision_no_context'):dst=[(s,'')for s,g in dst]
 # collision_same_region is deliberately observationally identical to aligned.
 rows=['invoice_id,origin,region']+['x%d,%s,%s'%(i,s,g)for i,(s,g)in enumerate(src)]
 keys=['id,region']+['%s,%s'%t for t in dst]
 info={}
 def expand(relations):
  original=base(relations)
  rel={o.name:o for o in relations}
  a,b=rel['invoice'],rel['agency']
  fields=(('origin','id'),)
  exists=any(j.left==a.id and j.right==b.id and j.pairs==fields for j in original)
  info.update(in_pool=int(exists),injected=0)
  if mode=='base' or exists:return original
  j=measure(a,b,fields)
  if not j:return original
  if mode=='gated':
   pairs=dict(dst)
   if not (j.kind=='STRICT_FK' and len(set(pairs.values())-{''})>=3 and all(g and pairs.get(s)==g for s,g in src)):return original
  info.update(injected=1)
  return original+(j,)
 with TemporaryDirectory() as path:
  reg=files(Path(path)/'src',{'invoice.csv':'\n'.join(rows)+'\n','agency.csv':'\n'.join(keys)+'\n'})
  with patch.object(wg,'discover_joins',expand):
   result=wg.build(reg,mode='l0_full')
  idx=ProgramIndex(result.graph)
  edges=[(Path(idx.files[a.owner][0][0]).stem,a.raw,Path(idx.files[b.owner][0][0]).stem,b.raw) for v in idx.views if v.kind=='relationship'for a,b in idx.pairs(v)]
  hit=('invoice','origin','agency','id') in edges
  truth=case in ('aligned','no_context')
  return dict(case=case,n=n,mode=mode,truth=int(truth),**info,selected=int(hit),all_edges=len(edges),witnesses=len(result.solver.witnesses))
rows=[run(n,m,c)for n in [3,5]for c in ['aligned','no_context','different_region','orphan','duplicate','collision_no_context','collision_same_region']for m in ['base','expanded','gated']]
for m in ['base','expanded','gated']:
 r=[t for t in rows if t['mode']==m]
 print(m, 'tp/fp/fn/tn',*[sum(x['truth']==v and x['selected']==s for x in r)for v,s in [(1,1),(0,1),(1,0),(0,0)]])
for t in rows:
 if t['n']==3:print(t['case'],t['mode'],t['selected'],t['witnesses'])
with (here/'fixtures.csv').open('w',encoding='utf-8-sig',newline='')as fp:
 w=csv.DictWriter(fp,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
