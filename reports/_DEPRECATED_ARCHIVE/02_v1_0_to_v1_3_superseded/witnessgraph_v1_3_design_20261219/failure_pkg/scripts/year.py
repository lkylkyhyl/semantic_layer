from wg_experiments.runners.phase3 import _sources
import witnessgraph.candidates.joins as J
from witnessgraph.build import build
orig=J._proposals
def add_year(l,r,t):
 rows=list(orig(l,r,t))
 if l is not r and len(t)==1 and t[0].casefold()=='year':
  for x in l.columns:
   if x.casefold().endswith('_year') and J._compatible_columns(l,x,r,t[0]):
    kv=((x,t[0]),)
    if kv not in rows: rows.append(kv)
 return rows
J._proposals=add_year
b=build(_sources('ob','bi-bench/108449512'),mode='l0_full')
p=b.pool
for x in p.joins:
 if 'year' in str(x.pairs).lower():
  k=next((k for k in p.links if x.id in p.domains[k]),None)
  print(p.relations[int(x.left[1:])].name,p.relations[int(x.right[1:])].name,x.pairs,float(x.stats.ind_row),x.kind,k,x.id==b.solver.assignment.get(k))
print('total',len(p.joins))
