"""Reconcile the populations, compute paired bootstrap, and audit ancillary claims."""
from dab import *
import pandas as pd
from baselines_eval.converters import _JOIN_PAIR_RE
om=load(OUT/'ob_agg.json')
ob=csvread(OUT/'ob_297.csv')
bu=csvread(OUT/'burr_174.csv')
assert len(ob)==297 and len(bu)==174 and sum(map(len,data.values()))==800
assert len(index(ob,['arm','dataset','unit']))==297 and len(index(bu,['arm','scenario_id']))==174
for a in 'COE':
    for path,digest in load(OUT/'ob_source_check.json')[a]['source_sha256'].items():assert sha(ROOT/path)==digest
    for group in ('micro','real_world'):
        s=[x for x in bu if x['arm']==a and x['split']==group]
        assert len(s)==(54 if group=='micro' else 4)
        for k in ['cls','rel','attr']:
            for x in s:
                if x['valid']=='False':continue
                tp,p,g=[int(x[k+'_'+t]) for t in ['tp','pred','gold']]
                assert round(tp/p if p else float(g==0),4)==float(x[k+'_precision'])
                assert round(tp/g if g else float(p==0),4)==float(x[k+'_recall'])
                assert abs((2*tp/(p+g) if p+g else 1)-float(x[k+'_f1']))<.000051
    s=[x for x in ob if x['arm']==a]
    for x in s:
        if x['status']!='ok':
            assert float(x['main'])==0
            continue
        vals=[]
        for layer in ['parse grain_lenient join_semantic_f1 attr_semantics metrics','column_binding concept_match conditional_mapping','relations hierarchy constraints']:
            l=[float(x[k]) for k in layer.split() if x[k]!='']
            if l:vals.append(sum(l)/len(l))
        assert abs(mean(vals)-float(x['main']))<1e-8
    df=pd.DataFrame(s)
    assert abs(df['main'].astype(float).groupby(df.dataset).mean().mean()-om[a]['byds']['total'][1])<1e-9
    s=[x for x in bu if x['arm']==a]
    print('sum',a,sum(r['valid']=='True' for r in s),len([r for r in s if r['valid']=='True' and int(r['gt_filters'] or 0)>0 and int(r['raw_filters'])==0]))
    print('da',a,sum(not ok(a,i) and not lim(a,i) and not err(a,i) for i in tasks))
print('all3', [(i,tasks[i]['family']) for i in tasks if lost(i) and tasks[i]['level']=='easy'])
# Nonparametric paired bootstrap holding size and source weighting fixed, no model resampling.
rng=np.random.default_rng(20261214)
b=20000
results=[]
for style in ['ob_main','ob_common','burr_micro','burr_micro_norm','burr_common']:
    frames=[]
    if style.startswith('ob'):
        d=pd.DataFrame(ob)
        if style.endswith('common'):d=d[d.common_ok=='True']
        for ds,grp in d.groupby('dataset'):
            frames.append(grp.pivot(index='unit',columns='arm',values='main')[list('COE')].values.astype(float))
    else:
        d=pd.DataFrame(bu)
        d=d[d.split=='micro']
        if style.endswith('common'):
            good=d.groupby('scenario_id')['valid'].apply(lambda s: (s=='True').all())
            d=d[d.scenario_id.isin(good[good].index)]
        field='normalized' if style.endswith('norm') else 'macro_f1'
        frames=[d.pivot(index='scenario_id',columns='arm',values=field)[list('COE')].values.astype(float)]
    orig=np.mean([v.mean(axis=0) for v in frames],axis=0)
    boot=np.mean([v[rng.integers(len(v),size=(b,len(v)))].mean(axis=1) for v in frames],axis=0)
    for i,j in combinations(range(3),2):
        lo,hi=np.percentile(boot[:,i]-boot[:,j],[2.5,97.5])
        results.append(dict(test=style,comparison='COE'[i]+'-'+'COE'[j],n=sum(len(v) for v in frames),estimate=orig[i]-orig[j],lo=lo,hi=hi))
        print(style,'COE'[i]+'-'+'COE'[j],*[round(float(x),5) for x in [orig[i]-orig[j],lo,hi]])
table('paired_bootstrap.csv',results)
# Evidence that a calendar boundary changes answers on open grouped questions.
pt=pd.read_csv(C/'payments.csv',usecols=['merchant','card_scheme','day_of_year','issuing_country','eur_amount','shopper_interaction'])
pt['month']=pd.to_datetime('2023'+pt.day_of_year.astype(str).str.zfill(3),format='%Y%j').dt.month
for i,key,m,scheme,t in [('341','issuing_country','Crossfit_Hanna','NexPay',9),('1217','shopper_interaction','Rafa_AI','SwiftCharge',5)]:
    q=pt[(pt.merchant==m)&(pt.card_scheme==scheme)]
    print(i,tasks[i]['gold'])
    print([data[a][i]['prediction'][:125] for a in arms])
    for flt in [q.month==t,q.month==t+1,q.month.isin([t,t+1])]:print(q[flt].groupby(key).eur_amount.mean().sort_values().round(2).to_dict())
print('official vs audited',[(a,sum(r['official_correct'] for r in d.values()),sum(ok(a,i) for i in d)) for a,d in data.items()])
print('obs',[(r['unit'],r['dataset']) for r in ob if r['arm']=='C' and r['status']=='no_output'])
print('status:',Counter(r['status'] for r in ob))
print('Burr recalc n',sum(bool(r.get('artifact_sha256')) for a in 'COE' for r in lines(BU/arms[a]/'records.jsonl')))
print('raw data crosschecks passed')
