"""Offline, network-disabled candidate audit. Never loads scoring data or model outputs."""
import gc, json, os, sys, time, hashlib
from pathlib import Path
from wg_experiments.runners.phase3 import _environment, _sources, sandbox
assert os.environ['WG_NEURAL']=='0'
sandbox()
_environment()
from wg_experiments.runners.common import manifest
import witnessgraph.candidates.joins as J
import witnessgraph.candidates.topology as topology
import witnessgraph.induction.review as review
from witnessgraph.build import build, WitnessCEGIS, Status
from witnessgraph.config import JOIN_CANDIDATES
assert JOIN_CANDIDATES==8
out=Path(__file__).parent/'probes'
out.mkdir(exist_ok=True)
old_measure=J.measure
old_review=review.deterministic_review
def measure(*args,**kwargs):
    global calls
    calls+=1
    return old_measure(*args,**kwargs)
J.measure=measure
def pre_review(pool,solution):
    global before
    before=[solution.assignment[k] for k in pool.links if solution.assignment[k]!='OFF']
    return old_review(pool,solution)
review.deterministic_review=pre_review
def choices(p,sol):
    return sorted(sol.assignment[k] for k in p.links if sol.assignment[k]!='OFF')
def source_key():
    return {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in Path('witnessgraph').rglob('*.py')}
rev=source_key()
def run(u):
    global calls,before
    before=None
    calls=0
    registry=_sources('ob',u)
    r=build(registry,mode='l0_full')
    p=r.pool
    assert before is not None
    rels={z.id:dict(files=sorted({m.source.path for m in z.members}),raw={k:f.raw for k,f in z.fields.items()}) for z in p.relations}
    ids={v for k in p.links for v in p.domains[k] if v!='OFF'}
    joins={t.id:[t.left,t.right,t.pairs,t.left_layout,t.right_layout] for t in p.joins if t.id in ids}
    assert set(joins)==ids
    return dict(unit=u,manifest=registry.manifest_hash,relations=rels,calls=calls,joins=joins,before=sorted(before),selected=choices(p,r.solver))
(out/'source.json').write_text(json.dumps(rev,sort_keys=True))
for x in manifest('ob_full99'):
    u=x['suite']+'/'+x['lake']
    dest=out/(u.replace('/','-')+'.json')
    if dest.exists():continue
    assert source_key()==rev
    t=time.monotonic()
    a=run(u)
    assert source_key()==rev
    dest.with_suffix('.part').write_text(json.dumps(a,default=str))
    dest.with_suffix('.part').replace(dest)
    print(u,a['calls'],len(a['joins']),round(time.monotonic()-t,2),flush=True)
    gc.collect()
