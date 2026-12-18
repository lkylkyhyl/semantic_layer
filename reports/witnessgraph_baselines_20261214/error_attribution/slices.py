"""Disjoint post hoc error counts, Burr weighted F1 and alternative E03 diagnostics."""
from dab import *
import ast
def kind(i):
    k=tag(i)
    if tasks[i]['level']=='easy':return 'easy'
    if k=='group':return 'month_group'
    if k in ['mean_account','mean_mcc','mean_credit','filter_ids']:return 'wildcards'
    if k in ['ACI_argmax','MCC_argmax']:return 'argmax'
    if k=='counterfactual_aci':return 'aci_counterfactual'
    if k=='scheme_stat':return 'scheme_mean'
    return 'other_pipeline'
d=[]
for k in dict.fromkeys(map(kind,tasks)):
    I=[i for i in tasks if kind(i)==k]
    L3=[i for i in I if lost(i)]
    v=dict(bucket=k,n=len(I),**{'wrong_'+a:sum(not ok(a,i) for i in I) for a in arms},shared=len(L3),all4=sum(lost(i,'COED') for i in I),limit3=sum(all(lim(a,i) for a in 'COE') for i in L3),clean3=sum(all(not lim(a,i) and not err(a,i) for a in 'COE') for i in L3),shared_ids=sorted(int(i) for i in L3))
    print(v)
    d.append(v)
table('dab_loss_slices.csv',d)
for a in arms: assert sum(v['wrong_'+a] for v in d)==sum(not ok(a,i) for i in tasks)
bb=csvread(OUT/'burr_174.csv')
b=[]
for split in ('micro','real_world'):
    for a in 'COE':
        sub=[x for x in bb if x['arm']==a and x['split']==split]
        okb=[x for x in sub if x['valid']=='True']
        n=len(sub)
        main=100*mean(float(x['macro_f1']) for x in sub)
        terms=[100*(n-len(okb))/n]+[100/3/n*sum(1-float(x[k+'_f1']) for x in okb) for k in ('cls','rel','attr')]
        v=dict(split=split,arm=a,main=main,**dict(zip(['gate','class','relation','attribute'],terms)),rounding=100-main-sum(terms))
        assert abs(v['rounding'])<.005
        b.append(v)
        print(v)
table('burr_loss.csv',b)
print('GT positive rel micro by class')
for cat in sorted(set(x['category'] for x in bb if x['split']=='micro')):
    u=[x for x in bb if x['category']==cat and x['arm']=='C']
    print(cat,len(u),sum(int(x['rel_gold'])>0 for x in u))
print('additional check on forecast')
p=load(OUT/'fee_pipeline.json')
for n,s in p.items():
    ids=[i for i,v in s['tasks'].items() if v['exact']]
    print(n,len(ids),sum(v['exact'] and lost(i) for i,v in s['tasks'].items()),Counter(tag(i) for i in ids))
print('fee wildcard')
w=csvread(OUT/'fee_wildcards.csv')
print(len(w),sum(x['all3lost']=='True' and all(x[a]=='S' for a in 'COE') for x in w))
print('possible subsets')
for i in ['66','67','71','2571']:
 print(i,tasks[i]['question'],tasks[i]['gold'],[(a,data[a][i]['prediction'][:80],lim(a,i),err(a,i)) for a in arms])
print('E03')
for x in load(OUT/'ob_examples.json'):
 p=x['concepts_pairwise']
 n=p['columns_common']-p['sampled']
 if n:print(x['unit'],x['arm'],n,x['errors']['E03_column_mapping'],x['layers']['column_binding'])
for a in 'COE':
 z=[r for r in csvread(OUT/'ob_297.csv') if r['arm']==a and r['status']=='ok']
 print(a,'bi-fda equal ok',mean(mean(float(r['main']) for r in z if r['dataset']==d) for d in ['bi-bench','fdabench']))
print('projection delta by source')
proj=csvread(OUT/'ob_projection.csv')
for d in set(x['dataset'] for x in proj):
 v=[x for x in proj if x['dataset']==d]
 print(d,len(v),sum(float(x['delta_pp']) for x in v),mean(float(x['after']) for x in v))
print('unanimous untruncated')
for a in arms:print(a,Counter(r['turns'] for r in data[a].values() if r['status']=='hit_turn_limit'),[i for i,r in data[a].items() if r['truncated_call_count']])
print('ct merchant capture', Counter(x['capture_delay'] for x in load(C/'merchant_data.json')))
print('burr errors')
for x in bb:
 if x['valid']=='False':print(x['scenario_id'],x['arm'],x['status'],x['error'][:45].replace('\n',' '))
