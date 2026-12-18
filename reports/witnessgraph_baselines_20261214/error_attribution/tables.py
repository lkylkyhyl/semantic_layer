"""Public audit tables, no additional calls to the models."""
from dab import *
def tab(header, rows):
    head,rows=list(header),list(rows)
    assert all(len(r)==len(head) for r in rows)
    return '\n'.join('| '+' | '.join(map(str,row))+' |' for row in [head,['---']+['---:']*(len(head)-1)]+rows)
def joint(x):return '/'.join(map(str,x))
def dec(x,n=3):return f'{x:.{n}f}'
ob=load(OUT/'ob_agg.json')
ls=load(OUT/'ob_loss.json')
bu={(x['group'],x['arm']):x for x in csvread(OUT/'burr_groups.csv')}
bb=csvread(OUT/'burr_174.csv')
dg={x['group']:x for x in csvread(OUT/'dab_groups.csv')}
ss='COE'
q={}
q['loss']=tab(['场景','臂','有效','主分','有效分','差值','A','B'],[[g,a,n,dec(ma,4),dec(v,4),dec(v-ma,4),dec(l1,4),dec(l2,4)] for g in ['OB','micro','real'] for a in ss for row in [bu[('real_world' if g=='real' else 'micro'),a]] for n,ma,v,l1,l2 in [([str(ob[a]['byds']['total'][0][0])+'/99']+[ls[a][k] for k in ['main','ok','gate','ok_missing']]) if g=='OB' else ([row['ok']+'/'+row['n']]+[100*float(row[k]) for k in ['macro_f1','ok_macro_f1','lost_A','lost_B']])]])
q['ds']=tab(['来源','臂','ok','audit','time','none','fmt','inv','fail','主分 / ok'],[[d,a]+v[0]+[f'{v[1]:.5f} / {v[2]:.5f}'] for d in ob['C']['byds'] for a in ss for v in [ob[a]['byds'][d]]])
sizes=[]
for name in ['files','tables','columns','bytes']:
    co=ob['C']['size'][name]['cutoffs']
    labels=['≤'+str(co[0]),str(co[0]+1)+'–'+str(co[1]),str(co[1]+1)+'–'+str(co[2]),'>'+str(co[2])]
    for i,lab in enumerate(labels):
        row=[name+' '+lab,ob['C']['size'][name]['bins'][i][0]]
        for a,idx in zip(ss,([0,1,2,3,4],[0,2,3,6],[0,4,5])):
            t=ob[a]['size'][name]['bins'][i][1]
            assert sum(t[j] for j in idx)==row[1]
            row.append(joint(t[j] for j in idx))
        sizes.append(row)
q['size']=tab(['规模','n','C','O','E'],sizes)
q['corr']=tab(['Spearman ρ','C','O','E'],[[k]+[joint(dec(ob[a]['size'][k][t][0]) for t in ['rho_size_ok','rho_size_quality_ok']) for a in ss] for k in ['files','tables','columns','bytes']])
q['err']=tab(['错误','C','O','E'],[[k]+[joint(ob[a]['errors'][k]) for a in ss] for k in ob['C']['errors']])
q['metric']=tab(['指标','C','O','E'],[[k]+[f'{x:.4f} · {z}/{n} · {l:.3f}' for a in ss for x,n,z,_,l,_ in [ob[a]['metrics'][k]]] for k in list(ob['C']['metrics'])[:11]])
q['raw']=tab(['TP / Pred / Gold','C','O','E'],[[k.split('.')[-1]]+[joint(ob[a]['totals'][k][t] for t in ['tp','pred','gold']) for a in ss] for k in ['layers.metrics','layers.column_binding','concepts','layers.conditional_mapping','layers.relations','layers.hierarchy','layers.value_types.constraints']])
cats='basic attributes complex hierarchy nm_tables normalized one_to_n one_to_one micro'.split()
q['heat']=tab(['类型','n','有效 C/O/E','Coding Agent','OGDA','EvoOntology'],[[cat,bu[cat,'C']['n'],joint(bu[cat,a]['ok'] for a in ss)]+[' · '.join(joint(dec(float(bu[cat,a][k+'_'+t])) for t in ['precision','recall']) for k in ['cls','rel','attr']) for a in ss] for cat in cats])
q['real']=tab(['数据库','表/列/FK/复合PK','GT 类/关系/属性','C','O','E'],[[cat,joint(x[k] for k in ['tables','ncols','nfks','compound_pk']),joint(x[k+'_gold'] for k in ['cls','rel','attr'])]+[r['macro_f1'] if r['valid']=='True' else '0 '+r['status'].split(':')[0] for r in bb if r['category']==cat] for cat in ['iswc','rba','mondial','npd'] for x in [next(r for r in bb if r['category']==cat)]])
q['dab']=tab(['分组','n','C/O/E/D 正确','E-O','E-D','C-E','E胜OD','三错','四错'],[[g,x['n'],joint(x[a] for a in arms)]+[x[k] for k in ['EO','ED','CE','E_notOD','all3lose','all4lose']] for g in 'all easy hard easy::fraud_analytics easy::general_analytics easy::not_applicable hard::average_fee hard::counterfactual_aci hard::fee_delta hard::fee_ids hard::general_analytics hard::total_fees hard_fee hard_rules hard_pipeline hard_group kw_fraud kw_merchant'.split() for x in [dg[g]]])
q['tax']=tab(['类别','C','O','E'],[[g]+[dec(ls[a]['loss'][g]) for a in ss] for g in ls['C']['loss']])
q['layers']=tab(['层','C','O','E'],[[k]+[dec(ob[a]['metrics'][k][0],4) for a in ss] for k in ['S','M','O','join_f1','pk']])
q['status']=tab(['非 ok 原因','C','O','E'],[[k]+[dec(ob[a]['dloss'][k]) for a in ss] for k in ob['C']['dloss'] if k!='ok'])
for a in ss:
    z=[x for x in csvread(OUT/'ob_297.csv') if x['arm']==a and x['ok']=='1']
    m=ob[a]['totals']['concepts_pairwise']
    print(a,'E03 sampling floor',m['columns_common']-m['sampled'],'coverage failure',m['columns_gold']-m['columns_common'],'sample unmatched',ob[a]['errors']['E03_column_mapping'][0]-m['columns_gold']+m['sampled'])
    print('burr zero sets',Counter((x['rel_gold']=='0',x['attr_gold']=='0') for x in bb if x['arm']==a and x['split']=='micro'))
    print('weighted loss real',[(x['category'],x['macro_f1'],x['normalized']) for x in bb if x['arm']==a and x['split']=='real_world'])
    print('joint coverage',sum(1 for x in z if float(x['loss_join_semantic_f1'])==0))
    print('obs per ds',[(d,mean(float(x['join_semantic_f1']) for x in z if x['dataset']==d)) for d in ['bi-bench','fdabench','kramabench']])
print('grade sensitivity',[(a,sum(x['audited_ext_correct']!=x['official_correct'] for x in data[a].values()),sum((not x['audited_ext_correct']) and x['official_correct'] for x in data[a].values()),sum(x['truncated_call_count'] for x in data[a].values())) for a in arms])
print('active',Counter(''.join(a for a in arms if ok(a,i)) for i in tasks))
for a in arms:
 print('budget misses',a,sum(lim(a,i) and not ok(a,i) for i in tasks),sum((not lim(a,i)) and not ok(a,i) for i in tasks))
print('all 3',Counter(sum(lim(a,i) for a in ss) for i in groups()['lost3']))
print('projection',[(x['unit'],x['extra_tp'],x['extra_fp'],x['before'],x['after']) for x in csvread(OUT/'ob_projection.csv') if x['unit'] in ['101102807','regional_sales']])
print('rules cases',[(k,v['tasks']['2316']['pred']) for k,v in load(OUT/'fee_pipeline.json').items()])
print('mechanism stats',[(a,Counter((x.get('stop'),x['status'],x.get('last_event')) for x in csvread(OUT/'ob_mechanisms.csv') if x['arm']==a)) for a in 'O'])
(OUT/'tables.md').write_text('\n\n'.join('## '+k+'\n\n'+t for k,t in q.items())+'\n')
save('table_blocks.json',q)
