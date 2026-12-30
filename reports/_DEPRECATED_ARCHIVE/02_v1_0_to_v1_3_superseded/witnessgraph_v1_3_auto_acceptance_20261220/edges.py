"""Post-freeze, score-only audit. No import from the candidate replay worker."""
import json, sys, os, collections, itertools
from pathlib import Path
from wg_experiments.validation.isolated import sandbox
from wg_experiments.validation.official import O, LAKES, FOLLOWUP
from wg_experiments.runners.phase3 import _environment
sandbox(null_sink=True)
_environment()
sys.path.insert(0,str(O))
import eob_t1.score.core as c
root=Path("wg_experiments/results")
suite=root/"v1_3_final_3f51de3"
old=root/"v1_2_eval/ob_full99_auto/wg_27b_auto"
new=suite/"ob_full99_v13_core"
archive=root/"v1_3_audit_l0_r2/ob_full99/wg_l0_full"
out=Path(__file__).parent/'edges'
out.mkdir(exist_ok=True)
def j(p):return json.loads(p.read_bytes())
def key(f,g,cols):
    return frozenset(frozenset(((f,x.lower()),(g,y.lower()))) for x,y in cols)
def txt(a):return [sorted([sorted(pair)for pair in edge]) for edge in sorted(a,key=lambda e:sorted(sorted(x)for x in e))]
def snap(arm,slug):
    path=arm/'builds'/slug
    t=j(path/'build.json')
    return t,path/'snapshots'/t['snapshot_id']
def pool(p):
    obs=j(p/'patch.json')['objects']
    slots=[x for x in obs if x.get('kind')=='join_key']
    return {v for s in slots for v in s['domain'] if v!='OFF'},{s['selected'] for s in slots if s['selected']!='OFF'}
def review_control(oldp,traces):
    objects={t['id']:t for t in j(oldp/'patch.json')['objects']}
    ans=[]
    for t in objects.values():
        if not (t.get('kind')=='join_key' and t['selected']=='OFF' and t['backbone']=='UNDERDETERMINED'):continue
        pairs=[]
        for eid in t['evidence']:
            e=objects[eid]
            if e.get('test')!='IND':continue
            files=sorted(b[0] for b in json.loads(objects[e['root']]['locator'])['blocks'])
            cols=sorted(a for a,b in json.loads(e['claim'])['columns'])
            pairs.append((files,cols))
        hits=[z for z in traces if (sorted(z['signature'][0]),sorted(z['signature'][1])) in pairs]
        ans.append(dict(signature=pairs[:1],stages=sorted({s for z in hits for s in z['stages']}),matches=len(hits)))
    return ans
def process(b,arm):
    slug=b.parent.name
    rec,p=snap(arm,slug)
    ds,u=rec['unit'].split('/')
    oldrec,oldp=snap(old,slug)
    l0rec,l0p=snap(new/'wg_l0_full',slug)
    assert oldrec['manifest']==rec['manifest']==l0rec['manifest']
    lake=c.LakeIndex(LAKES/ds/u)
    def read(d):
        model=c.build_model(d/'ob',u,lake)
        return {c.edge_key(e) for e in model.edges}
    a,z=read(oldp),read(p)
    unscored=False
    if u=='astronomy' and not a and not z:
        gold=set()
        unscored=True
    else:
        r=FOLLOWUP/'OntologyBench-Data'
        gdir=r/'gold-ontology'
        gold_model=c.build_model(gdir/ds/u,u,lake,c.gold_lake_map(r/'evaluation',ds,u))
        c.load_unscored(gdir,ds,u,gold_model);c.load_gt_defects(gdir,ds,u,gold_model)
        gold={c.edge_key(e) for e in gold_model.edges if e[5] not in gold_model.excluded_rel}
    summary=dict(unit=rec['unit'],snapshot=rec['snapshot_id'],old_snapshot=oldrec['snapshot_id'],tp=len(z&gold),pred=len(z),old_tp=len(a&gold),old_pred=len(a),gold=None if unscored else len(gold),new_tp=txt((z-a)&gold),lost_tp=txt((a-z)&gold),new_fp=txt(z-a-gold),removed_fp=txt(a-z-gold))
    if arm.name=='wg_l0_full':
        _,saved=snap(archive,slug)
        summary['same_prediction']=all(f.read_bytes()==(saved/'ob'/f.name).read_bytes() for f in (p/'ob').glob('*.yaml'))
        summary['same_ir']=(p/'patch.json').read_bytes()==(saved/'patch.json').read_bytes()
    t=rec['validation']
    if ds!='kramabench':summary['baseline_reviews']=review_control(oldp,t['review_trace'])
    info=Path(__file__).parent/'probes'/(slug+'.json')
    if info.exists():
        q=j(info)
        assert q['manifest']==rec['manifest']
        ids,sel=pool(p)
        assert pool(l0p)==(set(q['joins']),set(q['selected'])),slug
        assert ids==set(q['joins']),slug
        edges={}
        for v,(l,r,pairs,ll,rl) in q['joins'].items():
            left,right=q['relations'][l],q['relations'][r]
            cols=[((left['raw'].get(x) or x) if not ll else x,(right['raw'].get(y) or y) if not rl else y) for x,y in pairs]
            edges[v]={key(f,g,cols) for f,g in itertools.product(left['files'],right['files']) if not(f==g and all(x.lower()==y.lower() for x,y in cols))}
        def union(vs):return set().union(*(edges[v] for v in vs))
        domain=union(ids)
        assert not unscored or not domain
        summary.update(measures=q['calls'],domain_hits=len(domain&gold),domain=len(domain),max_k=max([0]+[len(set(x['domain'])-{'OFF'})for x in j(p/'patch.json')['objects'] if x.get('kind')=='join_key']),sel_diff=len(sel^set(q['selected'])))
        before,after=union(q['before']),union(q['selected'])
        summary.update(review_new_tp=len((after-before)&gold),review_new_fp=len(after-before-gold),review_lost_tp=len((before-after)&gold))
        summary['review']=[]
        for tr in t['review_trace']:
            if 'Published' in tr['stages']:
                v=tr['new_assignment']
                summary['review'].append([v,tr['passed'],len(edges[v]&z&gold),len(edges[v]&z-gold)])
        off=set()
        for v in t['expected_views'].values():
            if v.get('matrix') and any(not y['supported'] for y in v['matrix']):
                off.update(edges[v['candidate']]-z)
        summary.update(matrix_removed_tp=len(off&gold),matrix_removed_fp=len(off-gold))
    return summary
for name in sys.argv[1:]:
    arm=new/name
    for b in sorted(arm.glob('builds/*/build.json')):
        path=out/(name+'_'+b.parent.name+'.json')
        if path.exists() and 'measures' in j(path) and j(path)['snapshot']==j(b)['snapshot_id']:continue
        if not (Path(__file__).parent/'probes'/(b.parent.name+'.json')).exists():continue
        data=process(b,arm)
        path.with_suffix('.part').write_text(json.dumps(data))
        path.with_suffix('.part').replace(path)
        print(name,data['unit'],data['tp'],data['pred'],flush=True)
