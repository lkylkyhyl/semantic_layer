"""Independent manual-based, post-hoc diagnostic computations on other fee questions."""
from rules import *
def charges(records,scheme=None,aci=None,mode='base'):
    s=0
    for k,v in records:
        merchant,mo,card,credit,code,dom=k
        if aci and not v['has_fraudulent_dispute']:continue
        count=v['has_fraudulent_dispute' if aci else 'cnt']
        value=v['fraud_sum' if aci else 'eur_amount']
        for j in match(merchant,mo,scheme or card,credit,aci or code,dom,mode):
            s+=f_by[j]['fixed_amount']*count+f_by[j]['rate']*value/10000
    return s
def ext(i):
    q=tasks[i]['question']
    g=tasks[i]['gold']
    typ=tag(i)
    if typ in ('counterfactual_aci','steer','mcc_change'):
        mer,mo,_=merchant_time(i)
        rows=[(k,v) for k,v in monthly_keys.items() if k[0]==mer and (mo is None or k[1]==mo)]
        if typ=='mcc_change':
            new=re.search(r'MCC code to (\d+)',q)[1]
            delta=charges(rows,mode='mcc='+new)-charges(rows)
            return delta,not different(delta,g),None
        if typ=='steer':
            choice={s:charges(rows,scheme=s) for s in sorted(by_scheme)}
            k=min(choice,key=choice.get)
            return f'{k}:{choice[k]:.2f}',f'{k}:{choice[k]:.2f}'==g,choice
        choice={s:charges(rows,aci=s) for s in 'ABCDEFG'}
        k=min(choice,key=choice.get)
        return k,k==g,choice
    if typ=='affected':
        fee=int(re.search(r'ID (\d+)',q)[1])
        acct=re.search(r'account type (\w)',q)
        def merchants(mode):return {k[0] for k in keys if fee in match(*k,mode)}
        orig=merchants('base')
        if acct:
            out={k[0] for k in keys if (fee in match(*k,'base'))!=(fee in match(*k,f'acct={fee}={acct[1]}'))}
        else:out=orig
        return sorted(out),sorted(out)==sorted(x.strip() for x in g.split(',') if x.strip()),sorted(orig)
    if typ in ['scheme_stat','MCC_argmax','ACI_argmax']:
        amount=int(re.search(r'(\d+) (?:euros|EUR)',q)[1])
        price=lambda x:x['fixed_amount']+x['rate']*amount/10000
        if typ=='scheme_stat':
            avg={k:mean(map(price,v)) for k,v in by_scheme.items()}
            k=(min if 'cheapest' in q else max)(avg,key=avg.get)
            return k,k==g,avg
        if typ=='ACI_argmax':
            sch=re.search(r' on (\w+),',q)[1]
            av={c:mean(price(x) for x in by_scheme[sch] if x['is_credit'] in (True,None) and (not x['aci'] or c in x['aci'])) for c in 'ABCDEFG'}
            k=max(av,key=av.get)
            return k,k==g.strip("[]' \""),av
        codes=sorted({k for x in fees for k in x['merchant_category_code']})
        av={c:mean(price(x) for x in fees if c in x['merchant_category_code'] or not x['merchant_category_code']) for c in codes}
        winners=[k for k,v in av.items() if v==max(av.values())]
        return winners,winners==ids(g),av
    raise ValueError(q)
if __name__=='__main__':
    monthly_keys=p.groupby(gcols)[['cnt','eur_amount','fraud_sum','has_fraudulent_dispute']].sum().to_dict(orient='index')
    rows=[]
    for i in tasks:
        if tag(i) not in ('mcc_change','affected','steer','counterfactual_aci','MCC_argmax','ACI_argmax','scheme_stat'):continue
        pred,match_gt,detail=ext(i)
        rows.append(dict(task_id=i,sub=tag(i),reconstruction=pred,matched=match_gt,gold=tasks[i]['gold'],shared_loss=lost(i),detail=detail))
        if not match_gt or i in ['2708','2606','2537','2524','2559','1449']:print(i,str(pred)[:70],tasks[i]['gold'][:80],match_gt,str(detail)[:170])
    print(len(rows),Counter((r['sub'],r['matched']) for r in rows))
    print(Counter((r['matched'],r['shared_loss']) for r in rows))
    table('fee_extensions.csv',rows)
