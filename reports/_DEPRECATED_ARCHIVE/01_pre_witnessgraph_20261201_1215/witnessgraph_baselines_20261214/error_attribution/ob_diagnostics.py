from ob import *
from baselines_eval.ossie_layer import _extract_eob_blocks
result={}
details=[]
examples=[]
for a in 'COE':
    rs=read(a)[0]
    rsum=Counter()
    for x in rs:
        p=ROOT/x['path']
        u=x['unit']
        r=dict(arm=a,unit=u,dataset=x['dataset'],status=x['status'])
        if a=='C':
            au=load(p/'audit.json') if (p/'audit.json').exists() else {}
            flags=au.get('flags',[])
            r['flags']=au.get('counts',{})
            r['tmp']=any(f['match'].startswith('/tmp') for f in flags)
            r['flag_types']=sorted(au.get('counts',{}))
            r['yaml_files']=len(list((p/'eob').glob('*.yaml')))
            errs=[]
            for f in sorted((p/'eob').glob('*.yaml')):
                try:yamlread(f)
                except yaml.YAMLError as e:errs.append(f.name+' '+str(e)[:195])
            r['yaml_errors']=errs
        elif a=='O':
            logs=p/'raw/logs/construction.jsonl'
            construction=lines(logs) if logs.is_file() else []
            r['last_event']=construction[-1].get('event') if construction else None
            cs=p/'raw/construction-summary.json'
            if cs.is_file():
                z=load(cs)
                r.update(dict(stop=z['stop_reason'],accepted=z['claim_outcomes']['accepted'],ndatasets=z['datasets'],ntok=z['llm_usage']['total_tokens']))
            if x['ok']:
                cr=load(p/'eob/_convert_report.json')
                mapping=yamlread(p/f'eob/{u}.mapping.yaml')
                cm=[j for b in _extract_eob_blocks(mapping) for j in b.get('conditional_mappings',[])]
                r.update(raw_cm=len(cm),cm_nontrivial=sum(str(c.get('when') or '').strip().lower() not in ('','true','1=1','always') for c in cm),derived_joins=cr['derived_joins'],raw_metrics=len(yamlread(p/'raw/ontology/semantic_model.yaml').get('metrics') or []))
        else:
            m=load(p/'evo_store/build_meta.json')
            r['validation']=m.get('validation_errors')
            if x['ok']:
                store=p/'evo_store/versions/ontology_v0'
                c=load(store/'constraints.json')
                rel=load(store/'relations.json')
                sm=yamlread(p/'eob'/f'{u}.semantic_model.yaml')
                r.update(raw_constraints=len(c),explicit_sql=sum(bool(o.get('predicate') or o.get('sql_expression') or o.get('expression')) for o in c),hierarchies=sum(o['relation_type']=='hierarchy' for o in rel),raw_pairs=sum(bool(o.get('connection_condition')) for o in rel),compiled_joins=len(sm.get('relationships') or []),repaired=int(m.get('repair_info',{}).get('repaired',False)))
        if x['ok']:
            s=x['score']
            j=s['joins']
            con=s['layers']['value_types']['constraints']
            parse=s['parse']
            n=Counter(i['status'] for i in parse.get('details',[]))
            r.update(main=x['main'],pred=j['pred'],gold=j['gold'],tp=j['tp'],missed=j['gold']-j['tp'],spurious=j['pred']-j['tp'],card_errors=x['E05_cardinality'],pred_cons=con['pred_raw'],invalid_cons=con['pred_invalid_syntax'],**{'parse_'+k:v for k,v in n.items()})
            examples.append(dict(arm=a,unit=u,dataset=x['dataset'],path=x['path'],**s))
        details.append(r)
    ok=[x for x in rs if x['ok']]
    def cnt(ff):return sum(ff(x) for x in ok)
    subset=[d for d in details if d['arm']==a]
    print(a,'non_ok with score',Counter(x['status'] for x in rs if x['score_present'] and not x['ok']))
    if a=='C':
        ad=[d for d in subset if d['status']=='audit_failed']
        print('audit',Counter(tuple(d['flag_types']) for d in ad),sum(d['tmp'] for d in ad),addnums(d['flags'] for d in ad))
        for t in statuses:
            ss=[d for d in subset if d['status']==t]
            print(t,len(ss),Counter(d['yaml_files'] for d in ss),sum(bool(d['yaml_errors']) for d in ss))
    if a=='O':
        print(Counter((d['status'],d.get('stop'),d.get('last_event')) for d in subset))
        for t in ['budget','converged','unresolved']:
            for status in ['ok','no_output']:
                z=[d for d in subset if d.get('stop')==t and d['status']==status]
                if z:print(t,status,len(z),sum(d['accepted']>0 for d in z),sum(d['accepted'] for d in z),sum(d['ndatasets']==0 for d in z),mean(d.get('main') for d in z))
    print('raw',addnums([d for d in subset if d['status']=='ok']))
    print('constraints invalid units',sum(bool(d.get('invalid_cons')) for d in subset),'constraint_loss if invalid',sum(100*x['loss_constraints'] for x in ok if x['score']['layers']['value_types']['constraints']['pred_invalid_syntax']))
    for t,z in [('all',ok),('exclude_max',[x for x in ok if x['unit'] not in ('astronomy','environment')]),('parse1',[x for x in ok if x['parse']==1]),('bi_fda',[x for x in ok if x['dataset']!='kramabench'])]:
        j=addnums(x['score']['joins'] for x in z)
        stats=[len(z),mean(x['objective'] for x in z),j['gold'],j['pred'],j['tp'],1-j['tp']/j['gold'],1-j['tp']/j['pred'],mean(1-x['score']['joins']['tp']/x['score']['joins']['gold'] for x in z),mean(1-x['score']['joins']['tp']/x['score']['joins']['pred'] for x in z if x['score']['joins']['pred']),sum(x['score']['joins']['pred']==0 for x in z)]
        print(t,[round(v,6) if isinstance(v,float) else v for v in stats])
        result[a+'_'+t]=stats
    for d in dslist:
        z=[x for x in ok if x['dataset']==d]
        print(d,len(z),[round(avg(z,t),3) if avg(z,t)!=None else None for t in metrics])
    print('E04 median',st.median(x['E04_join'] for x in ok))
save('ob_examples.json',examples)
save('ob_diagnostics.json',result)
table('ob_mechanisms.csv',details)
