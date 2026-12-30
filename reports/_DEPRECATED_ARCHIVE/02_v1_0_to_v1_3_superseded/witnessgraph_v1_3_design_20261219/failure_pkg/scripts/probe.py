import json,sys,os,glob,traceback,gc
from pathlib import Path
from wg_experiments.runners.phase3 import _sources
import witnessgraph.candidates.joins as J
import witnessgraph.candidates.topology as T
from witnessgraph.build import build
out=Path(os.environ['T'])
mode=sys.argv[1]
if mode=='cap32':T.JOIN_CANDIDATES=32;J.JOIN_CANDIDATES=32
orig=J.measure
def observe(left,right,pairs,**kw):
 j=orig(left,right,pairs,**kw)
 measured.append([left.id,right.id,pairs,float(j.stats.ind_row) if j and j.stats else None,j.kind if j else None,j.matched_distinct if j else None])
 return j
J.measure=observe
def run(target,u):
 reg=_sources(target,u)
 res=build(reg,mode="l0_full")
 p=res.pool
 rels={r.id:dict(files=sorted(set(m.source.path for m in r.members)),name=r.name,cols=list(r.columns),raw={k:v.raw for k,v in r.fields.items()},keys=[k.columns for k in r.keys if k.valid and not k.nullable],pruned=r.pruned) for r in p.relations}
 dom={v:k for k in p.links for v in p.domains[k] if v!='OFF'}
 rows=[]
 for j in p.joins:
  key=dom.get(j.id)
  rows.append([j.left,j.right,j.pairs,j.id,key,j.kind,res.solver.assignment.get(key),key in p.contested,j.alignment])
 return dict(unit=u,manifest=reg.manifest_hash,relations=rels,measured=measured,joins=rows,types=[x.kind for x in p.choices.values()],cuts=len(res.solver.cuts))
for f in sorted(glob.glob(os.environ["R"]+('/verify_*/burr_full58/wg_27b_auto/builds/*/build.json' if mode=='burr' else '/ob_full99_auto/wg_27b_auto/builds/*/build.json'))):
 u=json.load(open(f))['unit']
 path=out/(mode+'_'+u.replace('/','-')+'.json')
 if path.exists():continue
 measured=[]
 try:
  r=run("burr" if mode=='burr' else 'ob',u)
  with open(str(path)+'.tmp','w') as file:json.dump(r,file,default=str)
  os.replace(str(path)+'.tmp',path)
  print(u,len(measured),len(r['joins']),flush=True)
  del r
 except Exception:traceback.print_exc()
 gc.collect()

