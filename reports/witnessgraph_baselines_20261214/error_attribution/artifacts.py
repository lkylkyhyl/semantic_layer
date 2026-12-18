from src import *
from baselines_eval.common import sha256_tree
from baselines_eval.ossie_layer import OssieSemanticLayer,_extract_eob_blocks
from baselines_eval.converters import _JOIN_PAIR_RE
from dab import *
cols={f.stem:sorted(k.lower() for k in (next(csv.reader(f.open())) if f.suffix=='.csv' else load(f)[0].keys()) if k) for f in C.iterdir() if f.suffix in ['.csv','.json']}
summ=load(ev/'dabstep_eval_summary.json')
catalog={}
for a in 'COE':
    p=DA/'builds'/arms[a]
    build=load(p/'verified_build.json')
    root=p/('versions/ontology_v0' if a=='E' else 'eob')
    assert sha256_tree(root)==build['digest']==summ[arms[a]]['artifact_sha256']
    assert build['signature']['context']==sha256_tree(C)
    detail={'sha256':build['digest'],'build_seconds':build.get('elapsed_seconds',build.get('seconds'))}
    body='\n'.join(f.read_text() for f in sorted(root.glob('*')) if f.is_file())
    present={}
    if a in 'CO':
        layer=OssieSemanticLayer(root,'payments_lake')
        detail['catalog']=Counter(y['kind'] for y in layer.items.values())
        detail['model']=dict(joins=layer.sm.get('relationships'),metrics=layer.sm.get('metrics',[]),entities=Counter(x.get('type') for x in layer.ont['ontology']),concept_mappings=len(layer.mp['concept_mappings']),notes=[y['detail'] for x,y in layer.items.items() if x.startswith('note:')])
        for t in layer.sm['datasets']:
            name=next(k for k in cols if k+'.' in t['source'])
            present[name]=sorted(x['name'].lower() for x in t['fields'])
            detail[name]=dict(pk=t.get('primary_key'),fields=[(x['name'],x.get('description'),_extract_eob_blocks(x)) for x in t['fields']],meta=_extract_eob_blocks(t))
    else:
        store={f.stem:load(f) for f in root.glob('*.json')}
        detail['model']={k:len(v) for k,v in store.items()}
        for t in cols:present[t]=sorted({c.strip().lower() for x in store['mappings'] if x['table']==t for c in x['column'].split(',')})
        detail['mapping_aggregation']=[(x['id'],x.get('aggregation_semantics')) for x in store['mappings'] if x.get('aggregation_semantics')]
        detail['constraints']={x['id']:x['description'] for x in store['constraints']}
        detail['relations']={x['id']:x['connection_condition'] for x in store['relations']}
    detail['fields']={k:dict(expected=len(cols[k]),n_match=len(set(cols[k])&set(v)),missing=sorted(set(cols[k])-set(v))) for k,v in present.items()}
    detail['mentioned']={x.name:x.name in body for x in C.iterdir()}
    detail['keywords']={kw:body.lower().count(kw) for kw in ['wildcard','empty array','null applies to all','10000','intracountry','issuing_country','acquirer_country','monthly_fraud_level','monthly_volume','capture_delay']}
    catalog[a]=detail
    print(a,detail.get('catalog'),detail['fields'],detail['mentioned'],detail['model'].get('entities'),detail['keywords'])
save('dab_build_audit.json',catalog)
# OB accounting. Non-OK assignments are first stopping events. Zero columns are a sensitivity analysis only.
om=load(OUT/'ob_agg.json')
rows=csvread(OUT/'ob_297.csv')
cases={(x['arm'],x['dataset'],x['unit']):x for x in load(OUT/'ob_examples.json')}
res={}
for a,b in om.items():
    mt=b['metrics']
    z=b['dloss']
    gate=sum(v for k,v in z.items() if k!='ok')
    grp={k:sum(mt[j][4] for j in l) for k,l in dict(B1=['parse','grain_lenient'],B2=['join_semantic_f1','relations'],B3=['concept_match','column_binding'],B4=['hierarchy','conditional_mapping'],B5=['attr_semantics','metrics','constraints']).items()}
    support=sum(mt[t][4] for t in ['attr_semantics','metrics','conditional_mapping','hierarchy','constraints'] if not mt[t][0])
    main,valid=b['byds']['total'][1:3]
    g=dict(A0=gate-z['format_error']-z['invalid'],A1=z['format_error']+z['invalid'],**grp)
    assert abs(sum(g.values())+100*main-100)<1e-8
    cap=0
    for x in rows:
        if x['arm']!=a or x['status']!='ok':continue
        y=cases[a,x['dataset'],x['unit']]
        c=y['layers']['value_types']['constraints']
        if a=='E':
            cap+=float(x['loss_constraints'])*2*min(c['gold'],c['pred_raw'])/(c['gold']+c['pred_raw'])*100
    res[a]=dict(main=100*main,ok=100*valid,delta=100*(valid-main),gate=gate,ok_missing=z['ok'],allzero=support,broad_A=gate+support,broad_B=z['ok']-support,loss=g,max_e_constraint=cap)
    print(a,res[a])
save('ob_loss.json',res)
# Characterize condition extraction loss. Count one raw relation at a time, not physical pairs.
parse=Counter()
for x in rows:
    if x['arm']!='E' or x['status']!='ok':continue
    rs=load(ROOT/x['path']/'evo_store/versions/ontology_v0/relations.json')
    qualified=[r for r in rs if r.get('relation_type') not in ['hierarchy','derivation'] and r.get('connection_condition')]
    extract=[r for r in qualified if _JOIN_PAIR_RE.search(r['connection_condition'])]
    parse.update(dict(nonempty=len(qualified),parsed=len(extract),lake_zero_extracted=bool(qualified and not extract)))
print(parse)
# Compare pairwise inference under cluster-level sign flips with one sign per observed task subtype.
def signflip(a,b,groups):
    deltas=Counter()
    for i in tasks:deltas[groups(i)]+=ok(a,i)-ok(b,i)
    obs=abs(sum(deltas.values()))
    counts=Counter({0:1})
    for d in deltas.values():
        n=Counter()
        for diff,c in counts.items():n[diff+d]+=c;n[diff-d]+=c
        counts=n
    return dict(groups=len(deltas),deltas=deltas,p=sum(c for diff,c in counts.items() if abs(diff)>=obs)/sum(counts.values()))
cl={}
for a,b in ['EO','ED','CE','OD','CO','CD']:
    cl[a+b]=[signflip(a,b,fn) for fn in [tag,lambda i:tasks[i]['family']]]
print('cluster sensitivity',[(k,[round(v['p'],5) for v in vs]) for k,vs in cl.items()])
save('dab_cluster_sensitivity.json',cl)
print('all3 subgroups')
for k,I in [('lost3',groups()['lost3']),('E_notOD',groups()['E_notOD']),('easy',groups()['easy']),('hard',groups()['hard'])]:
    print(k,'COE no errors',sum(all(not err(a,i) for a in 'COE') for i in I),'no limit or error',sum(all(not err(a,i) and not lim(a,i) for a in 'COE') for i in I),'all resolve',sum(all(calls(a,i,'resolve_semantics') for a in 'COE') for i in I))
print('actual cases')
for a in arms:print(a,[i for i in tasks if ok(a,i) and sum(ok(b,i) for b in arms)==1])
