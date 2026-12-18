"""Post-hoc diagnostic contracts. No generated code is evaluated. No change to accepted scores."""
from dab import *
import pandas as pd, numpy as np
from functools import lru_cache
import calendar
fees=load(C/'fees.json')
m={r['merchant']:r for r in load(C/'merchant_data.json')}
acq={x['acquirer']:x['country_code'] for x in csvread(C/'acquirer_countries.csv')}
mcc={x['description']:int(x['mcc']) for x in csvread(C/'merchant_category_codes.csv')}
def ids(s):return sorted(int(i) for i in re.findall(r'\d+',str(s)))
def different(x,y,tol=.00000051):
    if isinstance(x,list):return x!=ids(y)
    try:return abs(x-float(y))>tol
    except:return True
def stateless(i,empty=True,null=True):
    q=tasks[i]['question']
    if tag(i)=='filter_ids':
        acc,aci=re.search(r'account_type = (\w) and aci = (\w)',q).groups()
        f=[x['ID'] for x in fees if (acc in x['account_type'] or (empty and not x['account_type'])) and (aci in x['aci'] or (empty and not x['aci']))]
        return f,len(f)
    scheme,amt=re.search(r'card scheme (\w+) .*transaction value of (\d+)',q).groups()
    rows=[x for x in fees if x['card_scheme']==scheme]
    if 'credit transactions' in q:
        rows=[x for x in rows if x['is_credit'] or (null and x['is_credit'] is None)]
    else:
        acc=re.search(r'account type (\w)',q)[1]
        rows=[x for x in rows if acc in x['account_type'] or (empty and not x['account_type'])]
        if 'MCC description:' in q:
            code=mcc[re.search(r'MCC description: (.*), what would',q)[1]]
            rows=[x for x in rows if code in x['merchant_category_code'] or (empty and not x['merchant_category_code'])]
    return mean(x['fixed_amount']+float(amt)*x['rate']/10000 for x in rows),len(rows)
def stateless_tests():
    tab=[]
    for i,t in tasks.items():
        if tag(i) not in ('mean_credit','mean_mcc','mean_account','filter_ids'):continue
        wild,n=stateless(i)
        strict,k=stateless(i,False,False)
        row=dict(task_id=i,sub=tag(i),wild_n=n,strict_n=k,wild=wild,strict=strict,gold_match=not different(wild,t['gold']),all3lost=lost(i),E_notOD=ok('E',i) and lost(i,'OD'))
        for a in arms:
            pred=data[a][i]['prediction']
            row[a]='W' if not different(wild,pred) else 'S' if not different(strict,pred) else 'other'
        tab.append(row)
        if not row['gold_match'] or i in ['1275','1312','1343','1489','1615','1280','1470','1646','1531']:print({k:v for k,v in row.items() if not isinstance(v,list)})
    table('fee_wildcards.csv',tab)
    for k in ['mean_credit','mean_mcc','mean_account','filter_ids','all','all3lost','E_notOD']:
        v=[r for r in tab if r['sub']==k or k=='all' or r.get(k)==True]
        print(k,len(v),sum(r['gold_match'] for r in v),[dict(Counter(x[a] for x in v)) for a in arms])
    return tab
p=pd.read_csv(C/'payments.csv',usecols=['merchant','psp_reference','day_of_year','year','card_scheme','issuing_country','acquirer_country','is_credit','has_fraudulent_dispute','eur_amount','aci','is_refused_by_adyen'])
p['dom']=p.issuing_country==p.acquirer_country
p['month']=pd.to_datetime(p.year.astype(str)+p.day_of_year.astype(str).str.zfill(3),format='%Y%j').dt.month
p['fraud_sum']=p.has_fraudulent_dispute*p.eur_amount
p['cnt']=1
f_by={x['ID']:x for x in fees}
def profile():
    out={}
    for key in ['card_scheme','merchant']:
        s=p.groupby(key)[['fraud_sum','eur_amount','has_fraudulent_dispute','cnt']].sum()
        out[key]={'amount_pct':(s.fraud_sum*100/s.eur_amount).to_dict(),'count_pct':(s.has_fraudulent_dispute*100/s.cnt).to_dict()}
    out['col']={k:{'null':sum(x[k] is None for x in fees),'empty':sum(x[k]==[] for x in fees),'counts':Counter(str(x[k]) for x in fees) if k in ['is_credit','intracountry','monthly_volume','monthly_fraud_level','capture_delay'] else {}} for k in fees[0]}
    out['mcc_missing']=sorted({k for x in fees for k in x['merchant_category_code']}-set(mcc.values()))
    out['mcc_unique']=len({k for x in fees for k in x['merchant_category_code']})
    out['null_any']=sum(any(v is None for v in x.values()) for x in fees)
    out['empty_any']=sum(any(v==[] for v in x.values()) for x in fees)
    out['outside']=sorted(set(p.acquirer_country)-set('SE NL LU IT BE FR GR ES'.split()))
    out['acquirer_count']=Counter(acq.values())
    out['cards']=sorted(p.card_scheme.unique())
    out['acquirers_per_merchant']=Counter(len(x['acquirer']) for x in m.values())
    out['nrows']=[len(p),p.psp_reference.nunique(),len(m),len(fees),len(acq),len(csvread(C/'merchant_category_codes.csv'))]
    out['mcc_merchants']=len({x['merchant_category_code'] for x in m.values()})
    print(out)
    save('context_stats.json',out)
monthly=p.groupby(['merchant','month'])[['fraud_sum','eur_amount','has_fraudulent_dispute','cnt']].sum()
months=monthly.to_dict(orient='index')
def levels(merchant,month,by_count=False):
    r=months[merchant,month]
    v=r['eur_amount']
    ratio=r['has_fraudulent_dispute']/r['cnt'] if by_count else r['fraud_sum']/v
    return ('<100k' if v<1e5 else '100k-1m' if v<1e6 else '1m-5m' if v<=5e6 else '>5m'),('<7.2%' if ratio<.072 else '7.2%-7.7%' if ratio<.077 else '7.7%-8.3%' if ratio<=.083 else '>8.3%')
def delay(v):return v if v in ['manual','immediate'] else '<3' if int(v)<3 else '3-5' if int(v)<=5 else '>5'
by_scheme={s:[x for x in fees if x['card_scheme']==s] for s in set(p.card_scheme)}
@lru_cache(None)
def match(merchant,month,scheme,credit,aci,dom,mode='base'):
    obj=m[merchant]
    vol,fraud=levels(merchant,month,mode=='count')
    cap=delay(obj['capture_delay'])
    account=obj['account_type']
    code=obj['merchant_category_code']
    if mode.startswith('mcc='):code=int(mode[4:])
    r=[]
    for x in by_scheme[scheme]:
        if mode!='no_geo' and x['intracountry'] not in (None,dom):continue
        if x['is_credit']!=credit and not (x['is_credit']==None and mode!='strict_credit'):continue
        if mode!='no_aci' and aci not in x['aci'] and (mode=='strict_array' or x['aci']):continue
        if code not in x['merchant_category_code'] and (mode=='strict_array' or x['merchant_category_code']):continue
        if mode=='evo_pred':
            if x['is_credit']==None or not x['aci'] or not x['merchant_category_code']:continue
        else:
            if mode.startswith('acct=') and x['ID']==int(mode.split('=')[1]):
                if account!=mode.split('=')[2]:continue
            elif account not in x['account_type'] and (mode=='strict_array' or x['account_type']):continue
            if mode!='no_delay' and x['capture_delay'] not in (None,cap):continue
            if mode not in ['no_tier','no_volume'] and x['monthly_volume'] not in (None,vol):continue
            if mode not in ['no_tier','no_fraud'] and x['monthly_fraud_level'] not in (None,fraud):continue
        r.append(x['ID'])
    return tuple(sorted(r))
gcols=['merchant','month','card_scheme','is_credit','aci','dom']
keys=[tuple(z) for z in p[gcols].drop_duplicates().to_numpy()]
srows=p.groupby(gcols+['day_of_year'])[['cnt','eur_amount','fraud_sum','has_fraudulent_dispute']].sum()
days=[(k[:-1],k[-1],v) for k,v in srows.to_dict(orient='index').items()]
def merchant_time(i):
    q=tasks[i]['question']
    merchant=next(a for a in m if a in q)
    mo=next((j for j in range(1,13) if calendar.month_name[j] in q),None)
    dy=re.search(r'the (\d+)(?:th|st|nd|rd) of',q)
    return merchant,mo,int(dy[1]) if dy else None
def pipeline(mode):
    index=defaultdict(list)
    dist=Counter()
    for k,day,v in days:
        f=match(*k,mode)
        dist[len(f)]+=v['cnt']
        for key in [(k[0],None,day),(k[0],k[1],None),(k[0],None,None)]:index[key].append((f,v))
    out={}
    for i,t in tasks.items():
        if tag(i) not in ['total_fees','payment_ids','rate_change']:continue
        r=index[merchant_time(i)]
        ff={id for f,v in r for id in f}
        if tag(i)=='payment_ids':pred=sorted(ff)
        elif tag(i)=='rate_change':
            num,rate=map(int,re.search(r'ID=(\d+) changed to (\d+)',t['question']).groups())
            pred=sum(v['eur_amount']*(rate-f_by[num]['rate'])/10000 for f,v in r if num in f)
        else:
            pred=sum(f_by[j]['fixed_amount']*v['cnt']+f_by[j]['rate']*v['eur_amount']/1e4 for f,v in r for j in f)
        out[i]=dict(pred=pred,exact=not different(pred,t['gold'],.00500001),n_payments=sum(v['cnt'] for f,v in r),matches=sum(len(f)*v['cnt'] for f,v in r),fee_id_count=len(ff),distinct_ids=sorted(ff))
        if tag(i)=='total_fees':
            out[i]['avg_per_payment']=sum(sum(f_by[j]['fixed_amount']*v['cnt']+f_by[j]['rate']*v['eur_amount']/1e4 for j in f)/len(f) for f,v in r if f)
    print(mode, len(out),sum(v['exact'] for v in out.values()),Counter(tag(i) for i,v in out.items() if v['exact']),dict(sorted(dist.items())), '1712',round(out['1712']['pred'],5),round(out['1712']['avg_per_payment'],5))
    return dict(multiplicity=dist,tasks=out)
if __name__=='__main__':
    stateless_tests()
    profile()
    print('month stats',len(months),Counter(levels(*k) for k in months),sum(levels(*k)!=levels(*k,True) for k in months))
    results={mode:pipeline(mode) for mode in ['base','count','no_tier','no_volume','no_fraud','no_geo','no_delay','no_aci','strict_credit','strict_array','evo_pred']}
    save('fee_pipeline.json',results)
    for i,x in results['base']['tasks'].items():
        if not x['exact'] or i in ['1712','1685','1704','2229','2316']:print(i,tasks[i]['gold'][:24],str(x)[:135])
