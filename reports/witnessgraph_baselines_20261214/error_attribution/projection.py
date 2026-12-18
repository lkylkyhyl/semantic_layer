"""Post hoc, in-memory EOB join rescore adding only full qualified equalities on known physical columns."""
from ob import *
sys.path.insert(0,str(H))
from eob_t1.score import core
def clean(z):return re.sub('["\x60\\[\\]]','',z.strip()).lower()
def add_exact(ds,relations):
    lut=defaultdict(set)
    for d in ds:
        for alias in [d['name'],d['source'],Path(d['source']).stem]:
            for c in d['fields']:
                lut[clean(alias+'.'+c['name'])].add((d['name'],c['name']))
    for r in relations:
        if r.get('relation_type') in ('derivation','hierarchy'):continue
        cond=r.get('connection_condition') or ''
        pieces=re.split(r'\s+AND\s+',cond,flags=re.I)
        pairs=[]
        for part in pieces:
            q=[clean(z) for z in part.split('=')]
            if len(q)!=2 or not all(len(lut.get(u,()))==1 for u in q):break
            pairs.append(tuple(next(iter(lut[z])) for z in q))
        if not pairs or len(pairs)!=len(pieces):continue
        a,b=pairs[0][0][0],pairs[0][1][0]
        if a==b or not all((x[0],y[0])==(a,b) for x,y in pairs):continue
        yield a,b,[(x[1],y[1]) for x,y in pairs],cond
out=[]
for x in read('E')[0]:
    if not x['ok']:continue
    d,u=x['dataset'],x['unit']
    dr=ROOT/x['path']
    sm=yamlread(dr/'eob'/f'{u}.semantic_model.yaml')
    rs=load(dr/'evo_store/versions/ontology_v0/relations.json')
    candidates=list(add_exact(sm['datasets'],rs))
    lake=core.LakeIndex(L/'eob-lake'/d/u)
    pred=core.build_model(dr/'eob',u,lake)
    anchors={core.edge_key(e) for e in pred.edges}
    saved=x['score']['joins']
    assert len(anchors)==saved['pred']
    additions=[]
    for a,b,pairs,cnd in candidates:
        for ff in pred.tables.get(a) or []:
            for tf in pred.tables.get(b) or []:
                if ff==tf:continue
                v=[((ff,pred.cols_of[a][i]),(tf,pred.cols_of[b][j])) for i,j in pairs]
                edge=(ff,tf,v,core.CARD['many_to_one'],'','posthoc')
                k=core.edge_key(edge)
                if k in anchors:continue
                additions.append((edge,cnd))
                anchors.add(k)
    r=dict(dataset=d,unit=u,extra=len(additions),before=saved['semantic']['f1'],after=saved['semantic']['f1'],extra_tp=0,extra_fp=0,delta_pp=0,conditions=[z for _,z in additions])
    if additions:
        gold=core.build_model(G/d/u,u,lake,core.gold_lake_map(G.parent/'evaluation',d,u))
        core.load_gt_defects(G,d,u,gold)
        orig=core.score(gold,pred,lake)['joins']
        assert all(orig[k]==saved[k] for k in ['pred','gold','tp','semantic','cardinality']),(d,u,orig,saved)
        pred.edges.extend(e for e,_ in additions)
        j=core.score(gold,pred,lake)['joins']
        assert j['pred']==orig['pred']+len(additions)
        delta=j['tp']-orig['tp']
        s=x['score']
        s['joins']=j
        val=official['extract_metrics'](s)['objective']
        r.update(extra_tp=delta,extra_fp=len(additions)-delta,after=j['semantic']['f1'],delta_pp=(val-x['objective'])*100*x['weight'])
        print(r)
    out.append(r)
table('ob_projection.csv',out)
print('affected, improved, worse, total',len(out),sum(r['extra']>0 for r in out),sum(r['delta_pp']>0 for r in out),sum(r['delta_pp']<0 for r in out),addnums(out))
