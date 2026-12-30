import sys,os,json
from collections import Counter
from pathlib import Path
from wg_experiments.runners.phase3 import _sources,_environment,sandbox
sandbox()
_environment()
from witnessgraph.build import build
from witnessgraph.candidates import roles as m
from witnessgraph.ir import View
import pyarrow as pa
import pyarrow.compute as pc
C=Counter()
old=m.freeze_roles
def audit(pool):
 for r in pool.relations:
  C['tables']+=1
  for k,p in r.profiles.items():
   C['columns']+=1
   t=m.identifier_role(k)
   if not t or not t.stem or k in r.synthetic:continue
   C['named_ids']+=1
   if r.index.rows<m.NON_NULL_ROWS:C['small']+=1
   elif set(m.tokens(k))&m._CATEGORICAL:C['categorical']+=1
   elif p['ndv']<2:C['constant']+=1
   elif p['nulls'] or p['blank']:C['nulls']+=1
   elif p['ndv']==r.index.rows:C['unique']+=1
  C['participants']+=len(list(m._participants(r)))
 old(pool)
 for r in pool.relations:
  C['roles']+=len(r.roles)
  C['cap']+=r.pruned.get('ROLE_LIMIT',0)
  C['branches']+=len(r.branches)
  C['with_path']+=sum(bool(b.paths) for b in r.branches)
  C['owner_rivals_cut']+=sum(max(0,sum(a in role.attributes for role in r.roles)-2) for a in {a for role in r.roles for a in role.attributes})
  for x in r.ownership:C['owner_'+(x.reason or 'candidate')]+=1
m.freeze_roles=audit
prev=m.available_roles
def choose(program,r,key,bundle):
 if bundle and bundle.layout:C['layout']+=len(r.roles)
 else:
  for cand in r.roles:
   js=[j for j in program.outgoing[r.id] if cand.key[0] in j.source_cols]
   if js:
    C['join']+=1
    C['join_exact' if any(cand.key==j.source_cols for j in js) else 'join_component']+=1
    C['join_target_unique']+=any(j.target_unique for j in js)
    C['join_self']+=any(j.left==j.right for j in js)
    C['join_descriptor']+=bool(cand.attributes)
    C['join_owners']+=sum(m.key==cand.key and not m.reason for m in r.ownership)
    C['join_domain_only']+=not cand.attributes
   elif any(cand.key==(b.field,) for b in r.branches):C['branch']+=1
   elif key and cand.key==key.columns:C['identity']+=1
   elif bundle and any(e.test=='LOGICAL_ENDPOINTS' for e in bundle.evidence) and cand.key[0] in bundle.key:C['existing']+=1
   else:C['eligible']+=1
 result=prev(program,r,key,bundle)
 C['selected']+=len(result)
 return result
m.available_roles=choose
b,u=sys.argv[1:]
res=build(_sources(b,u),mode='l0_full',llm_client=None,workers=4)
C.update(v.kind for v in res.graph.objects if isinstance(v,View))
from witnessgraph.canonical import digest
print(json.dumps([b,u,C,digest(res.graph)]))
