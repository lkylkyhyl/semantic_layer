"""Read-only deterministic retrieval probe. Not a claim about logged model query arguments."""
from dab import *
from baselines_eval.dabstep_harness import _make_layer,CatalogLayer
from baselines_eval.common import sha256_tree
p=ROOT.parent/'decision_eval_20261208/external/EvoOntology'
rows=[]
detail={}
for a in 'COE':
    obj=DA/'builds'/arms[a]
    b=load(obj/'verified_build.json')
    b['artifact_dir']=str(obj if a=='E' else obj/'eob')
    layer=CatalogLayer(_make_layer(arms[a],b,p))
    detail[a]={}
    for subset in ['term','all']:
        detail[a][subset]={}
        for i,t in tasks.items():
            q=t['question']
            got=layer.execute('browse_semantics',{'query':q,'kind':subset,'limit':6})['items']
            ids=[v['id'] for v in got[:5]]
            j=layer.execute('resolve_semantics',{'mentions':ids,'context':q}) if ids else {}
            text=json.dumps(j,ensure_ascii=False,default=str)
            s=text.lower()
            detail[a][subset][i]={'ids':ids,'result':j} if i in ['1275','1343','1489','1531','1712','18','1280'] else ids
            empty=bool(re.search(r'empty (?:array|list)',s))
            null=any(v in s for v in ['null applies to all','null means','null = either','null=wildcard','null value (or empty list)','null-means-wildcard'])
            rows.append(dict(arm=a,kind=subset,task=i,sub=tag(i),ids=ids,chars=len(text),truncated=bool(j.get('truncated')),wildcard='wildcard' in s,empty=empty,null=null,basis=('10000' in s or '10,000' in s),volume='monthly_volume' in s,fraud='monthly_fraud_level' in s,by_count='sum(has_fraudulent_dispute)' in s,def_fee='r_payment_fee_rule' in s,fee_note='payment.fee_rule' in s,win=ok(a,i)))
    assert sha256_tree(obj/('versions/ontology_v0' if a=='E' else 'eob'))==b['digest']
table('probe.csv',rows)
save('probe_examples.json',detail)
for subset in ['all','term']:
 for a in 'COE':
    for n,t in [('any',lambda x:True),('stateless',lambda x:x['sub'].startswith('mean_') or x['sub']=='filter_ids'),('full',lambda x:x['sub'] in ['payment_ids','total_fees','rate_change'])]:
        sub=[r for r in rows if r['arm']==a and r['kind']==subset and t(r)]
        print(subset,a,n,len(sub),st.median(r['chars'] for r in sub),addnums(sub))
    print('one',[(r['task'],r['ids']) for r in rows if r['arm']==a and r['kind']==subset and r['task']=='1275'])
for i in ['1275','1343','1489','1531','18','1280','1712']:
 print(i,[(r['arm'],r['chars'],r['null'],r['empty'],r['basis'],r['by_count'],r['fee_note'],r['def_fee']) for r in rows if r['kind']=='all' and r['task']==i])
