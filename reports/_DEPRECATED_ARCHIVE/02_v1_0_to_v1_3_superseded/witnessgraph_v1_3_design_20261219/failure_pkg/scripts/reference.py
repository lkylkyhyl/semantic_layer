import os,sys,glob,json,collections,traceback
from pathlib import Path
T=Path(os.environ['T'])
O=Path('../ontologybench_followup')
sys.path.insert(0,str(O/'OntologyBench/harness'))
import eob_t1.score.core as C
import eob_t1.score.layers as L
def edges(m):
 return {C.edge_key(e):e for e in m.edges if e[5] not in m.excluded_rel}
def edge(e):
 return [e[0],e[1],[[x[1],y[1]] for x,y in e[2]],e[3],e[4],e[5]]
def metrics(l):
 return [[sorted(agg),sorted(fields)] for agg,fields in set(l.metrics)]
def extract(b):
 j=json.load(open(b));d,u=j['unit'].split('/')
 r=O/'OntologyBench-Data';gdir=r/'gold-ontology';lake=C.LakeIndex(O/'eob-lake'/d/u)
 g=C.build_model(gdir/d/u,u,lake,C.gold_lake_map(r/'evaluation',d,u))
 C.load_unscored(gdir,d,u,g);C.load_gt_defects(gdir,d,u,g)
 p=b.parent/'snapshots'/j['snapshot_id']
 m=C.build_model(p/'ob',u,lake)
 gl=L.build_layers(gdir/d/u,g);pl=L.build_layers(p/'ob',m)
 def slots(s):
  x=json.load(open(b.parent/'snapshots'/s/'patch.json'))
  return [[a['domain'],a['selected'],a['state'],a['backbone']] for a in x['objects'] if a.get('kind')=='join_key']
 return dict(unit=j['unit'],manifest=j['manifest'],s0=slots(j['snapshots'][0]),s2=slots(j['snapshot_id']),gold=list(map(edge,edges(g).values())),pred=list(map(edge,edges(m).values())),gm=metrics(gl),pm=metrics(pl),missing=list(gl.fields-pl.fields),cond=[len(gl.cond_mappings),len(pl.cond_mappings)],epochs=[{k:e.get(k) for k in ('structural_reviews','errors','resolved_slots','review_changes','attribute_items')} for e in j['epochs']])
for b in sorted(Path(os.environ['R']).glob('ob_full99_auto/wg_27b_auto/builds/*/build.json')):
 path=T/('ref_'+b.parent.name+'.json')
 if path.exists():continue
 try:
  r=extract(b)
  path.write_text(json.dumps(r,default=str))
  print(r['unit'],len(r['gold']),len(r['pred']))
 except:traceback.print_exc()

