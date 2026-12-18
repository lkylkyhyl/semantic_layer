"""Post-hoc sensitivity to interpretation. Alternatives do not change scores."""
from rules import *
import ast
d=csvread(OUT/'fee_extensions.csv')
ag=[]
for r in d:
    i=r['task_id']
    q=tasks[i]['question']
    t=tag(i)
    g=tasks[i]['gold']
    row=dict(task_id=i,sub=t,gold=g)
    if t in ('ACI_argmax','MCC_argmax'):
        amount=int(re.search(r'(\d+) euros',q)[1])
        if t=='ACI_argmax':
            scheme=re.search(r'on (\w+),',q)[1]
            options={a:[x['fixed_amount']+amount*x['rate']/1e4 for x in by_scheme[scheme] if x['is_credit'] in (True,None) and (a in x['aci'] or not x['aci'])] for a in 'ABCDEFG'}
        else:
            options={str(a):[x['fixed_amount']+amount*x['rate']/1e4 for x in fees if (a in x['merchant_category_code'] or not x['merchant_category_code'])] for a in sorted({k for x in fees for k in x['merchant_category_code']})}
        for fn in [sum,max,mean]:
            values={a:fn(v) for a,v in options.items()}
            winner=[a for a,v in values.items() if abs(v-max(values.values()))<1e-9]
            if t=='ACI_argmax':winner=winner[:1]
            target=g.strip("[]' \"").split(', ')
            row[fn.__name__]=winner
            row[fn.__name__+'_gold']=winner==target
            for a in arms:
                response=data[a][i]['prediction']
                pred=[str(v) for v in ids(response)] if t=='MCC_argmax' else [response.strip("[]' \"")]
                row[fn.__name__+'_'+a]=pred==winner
    elif t=='counterfactual_aci':
        vals=ast.literal_eval(r['detail'])
        for s in ['ABCDEFG','ABCDEF','ABCDE']:
            row[s]=min(s,key=vals.get)
            row[s+'_gold']=row[s]==g
        row['guide_conflict']='{card_scheme}:{fee}' in tasks[i]['guidelines'] and len(g)==1
    elif t=='affected':
        fee=int(re.search(r'ID (\d+)',q)[1])
        acct=re.search(r'account type (\w)',q)
        original={k[0] for k in keys if fee in match(*k)}
        if acct:original={a for a in original if m[a]['account_type']!=acct[1]}
        row['lost_only_gold']=original==set(x.strip() for x in g.split(',') if x.strip())
        row['sym_diff_gold']=r['matched']=='True'
    else:continue
    ag.append(row)
table('fee_operator_sensitivity.csv',ag)
for t in sorted(set(x['sub'] for x in ag)):print(t,addnums([x for x in ag if x['sub']==t]))
print('ACI covered',Counter(y for x in fees for y in x['aci']),p.aci.value_counts().to_dict())
ct=Counter()
for i in groups()['lost3']:
    k=tag(i)
    if tasks[i]['level']=='easy':t='easy'
    elif k=='group':t='group'
    elif k.startswith('mean_'):t='wildcard'
    elif k in ('MCC_argmax','ACI_argmax'):t='operator'
    elif k=='counterfactual_aci':t='ACI'
    else:t='other_pipeline'
    ct[t]+=1
print('shared misses',ct)
x=load(OUT/'fee_pipeline.json')['base']['tasks']
for tagset in [{'payment_ids','total_fees','rate_change'},{'total_fees','steer','counterfactual_aci'},{'MCC_argmax','ACI_argmax'},{'mean_mcc','mean_account','mean_credit','filter_ids'},{'rate_change','mcc_change','affected','steer','payment_ids','total_fees'}]:
    I=[i for i in tasks if tag(i) in tagset]
    print(tagset,len(I),[sum(ok(a,i) for i in I) for a in arms],sum(lost(i) for i in I),sum(lost(i,'COED') for i in I),[sum(lim(a,i) for i in I) for a in arms],sum(all(lim(a,i) for a in 'COE') for i in I),sum(all(not err(a,i) and not lim(a,i) for a in 'COE') and lost(i) for i in I))
print('Avg per payment total_fee within .005',sum(abs(v['avg_per_payment']-float(tasks[i]['gold']))<=.0050001 for i,v in x.items() if tag(i)=='total_fees'))
print('delta',[(i,v['pred'],tasks[i]['gold']) for i,v in x.items() if tag(i)=='rate_change'])
print('same direction all3 no err no limit',[i for i in tasks if lost(i) and all(not lim(a,i) and not err(a,i) for a in 'COE')])
print('pipeline both',sum(x['exact'] for x in x.values()))
print('resource',[(a,load(OUT/'dab_tool_stats.json')[a]['ada']) for a in arms])
for a in 'COE':
    r=[x for x in csvread(OUT/'burr_174.csv') if x['arm']==a and x['split']=='micro']
    print('Burr',a,[sum(x['valid']=='True' and int(x['rel_gold'])>0 and float(x['rel_f1'])==0 for x in r),sum(x['valid']=='True' and int(x['rel_gold'])>0 for x in r)],[(k,sum(int(x['raw_subclass']) for x in r if x['category']=='hierarchy' and (k=='all' or x['valid']=='True'))) for k in ('all','valid')])
    print('burr equiv',[(x['category'],x['cls_tp'],x['rel_tp'],x['attr_tp']) for x in csvread(OUT/'burr_174.csv') if x['arm']==a and x['split']=='real_world' and x['valid']=='True'])
print('totals',sum(int(k)*v for k,v in load(OUT/'fee_pipeline.json')['base']['multiplicity'].items()))
print('day sample',[(k,levels(*k)) for k in months if k[0]=='Belles_cookbook_store' and k[1]==1])
