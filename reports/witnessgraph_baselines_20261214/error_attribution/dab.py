from src import *
from scipy.stats import binomtest
import numpy as np
tasks={str(x['task_id']):x for t in ['stratified_100','stratified_100_batch2_diverse'] for x in lines(C.parent/'tasks'/(t+'.jsonl'))}
assert len(tasks)==200
ev=DA/'eval_open200'
data={a:{str(r['task_id']):r for r in lines(ev/f'dabstep_{n}.jsonl')} for a,n in arms.items()}
for a,ds in data.items():
    assert ds.keys()==tasks.keys() and len(lines(ev/f'dabstep_{arms[a]}.jsonl'))==200
    for i,r in ds.items():
        assert r['gold']==tasks[i]['gold'] and r['level']==tasks[i]['level']
        assert r['audited_ext_correct']==r['grade']['audited_extracted_correct'] and r['official_correct']==r['grade']['official_correct']
def ok(a,i):return int(data[a][i]['audited_ext_correct'])
def lim(a,i):return int(data[a][i]['status']=='hit_turn_limit')
def calls(a,i,k):return data[a][i]['tool_counts'].get(k,0)
def tools_used(a,i):return [calls(a,i,k) for k in ['browse_semantics','resolve_semantics','run_sql','run_python','read_file']]
def err(a,i):return sum(data[a][i]['tool_error_counts'].values())
def lost(i,aa='COE'):return not any(ok(a,i) for a in aa)
def tag(i):
    q=tasks[i]['question']
    if tasks[i]['level']=='easy':return tasks[i]['family'].split('::')[-1]
    if 'average transaction value grouped by' in q:return 'group'
    if 'most expensive MCC' in q:return 'MCC_argmax'
    if 'most expensive Authorization' in q:return 'ACI_argmax'
    if 'average scenario' in q:return 'scheme_stat'
    if 'relative fee' in q:return 'rate_change'
    if 'changed its MCC' in q:return 'mcc_change'
    if 'which merchants' in q:return 'affected'
    if 'steer traffic' in q:return 'steer'
    if 'account_type =' in q:return 'filter_ids'
    if 'fee_ids' in tasks[i]['family']:return 'payment_ids'
    if 'average_fee' in tasks[i]['family']:return 'mean_'+('credit' if 'credit transactions' in q else 'mcc' if 'MCC description' in q else 'account')
    return tasks[i]['family'].split('::')[-1]
def wt(a,b,I):return [sum(ok(a,i)>ok(b,i) for i in I),sum(ok(a,i)<ok(b,i) for i in I)]
def stats(I):
    z=dict(n=len(I),**{a:sum(ok(a,i) for i in I) for a in arms},**{a+b:'/'.join(map(str,wt(a,b,I))) for a,b in ['EO','ED','CE','OC','CD','OD']},E_notOD=sum(ok('E',i) and lost(i,'OD') for i in I),E_only=sum(ok('E',i) and lost(i,'COD') for i in I),all3lose=sum(lost(i) for i in I),all4lose=sum(lost(i,'COED') for i in I))
    for a in arms:
        z.update({a+'_limit':sum(lim(a,i) for i in I),a+'_limit_ok':sum(lim(a,i)*ok(a,i) for i in I),a+'_any_error':sum(err(a,i)>0 for i in I),a+'_resolve':sum(calls(a,i,'resolve_semantics')>0 for i in I),a+'_official':sum(data[a][i]['official_correct'] for i in I)})
    return z
def groups():
    gs={'all':list(tasks)}
    for i,t in tasks.items():
        keys=[t['level'],t['family'],'sub:'+tag(i)]
        if lost(i):keys+=['lost3']
        if ok('E',i) and lost(i,'OD'):keys+=['E_notOD']
        if ok('E',i) and not ok('C',i):keys+=['E_notC']
        if ok('C',i) and not ok('E',i):keys+=['C_notE']
        if t['level']=='hard':
            keys+=['hard_fee' if tag(i)!='group' else 'hard_group']
            if tag(i) in ['rate_change','mcc_change','affected','steer','payment_ids','total_fees','counterfactual_aci']:keys+=['hard_pipeline']
            elif tag(i)!='group':keys+=['hard_rules']
        if re.search(r'fraud',t['question'],re.I):keys+=['kw_fraud']
        if re.search(r'merchant|Crossfit_Hanna|Belles_cookbook_store|Golfclub_Baron_Friso|Martinis_Fine_Steakhouse|Rafa_AI',t['question'],re.I):keys+=['kw_merchant']
        for k in keys:gs.setdefault(k,[]).append(i)
    return gs
if __name__=='__main__':
    gs=groups()
    assert len(gs['hard_rules'])+len(gs['hard_pipeline'])+len(gs['hard_group'])==166
    tab=[dict(group=k,**stats(v)) for k,v in sorted(gs.items())]
    table('dab_groups.csv',tab)
    for r in tab:
        print(r['group'],*(r[k] for k in ['n','C','O','E','D','EO','ED','CE','E_notOD','E_only','all3lose','all4lose']))
    sums=load(ev/'dabstep_eval_summary.json')
    reports={}
    for a in arms:
        d=data[a]
        assert stats(tasks)[a]==sums[arms[a]]['audited_ext_correct']
        total={}
        for k,I in [('ada',tasks),('limit',[i for i in tasks if lim(a,i)]),('ok',[i for i in tasks if not lim(a,i)]),('resolved',[i for i in tasks if calls(a,i,'resolve_semantics')]),('no_sem',[i for i in tasks if not sum(tools_used(a,i)[:2])]),('has_error',[i for i in tasks if err(a,i)]),('wrong',[i for i in tasks if not ok(a,i)]),('E_notOD',gs['E_notOD']),('E_notC',gs['E_notC']),('C_notE',gs['C_notE']),('lost3',gs['lost3'])]:
            total[k]=dict(n=len(I),correct=sum(ok(a,i) for i in I),limit=sum(lim(a,i) for i in I),any_error=sum(err(a,i)>0 for i in I),err=sum(err(a,i) for i in I),browse=sum(tools_used(a,i)[0]>0 for i in I),resolve=sum(tools_used(a,i)[1]>0 for i in I),python=sum(tools_used(a,i)[3]>0 for i in I),prompt=sum(d[i]['prompt_tokens'] for i in I),completion=sum(d[i]['completion_tokens'] for i in I),calls=addnums(d[i]['tool_counts'] for i in I),trunc=sum(d[i]['truncated_call_count'] for i in I))
        reports[a]=total
        print(a,[(k,x['correct'],x['n'],x['limit'],x['resolve'],x['any_error']) for k,x in total.items()])
        print('grade flips',[(i,r['official_correct'],r['grade']['audit_flags']) for i,r in d.items() if r['official_correct']!=r['audited_ext_correct']])
    for k,ids in [('all',tasks),('easy',gs['easy']),('hard',gs['hard']),('lost3',gs['lost3'])]:
        print(k,'winner sets',Counter(''.join(a for a in arms if ok(a,i)) for i in ids),'limit counts COE',Counter(sum(lim(a,i) for a in 'COE') for i in ids))
    tests=[]
    for k,I in [(k,gs[k]) for k in ['all','easy','hard']]:
        for a,b in ['EO','ED','CE','CO','CD','OD']:
            w,l=wt(a,b,I)
            r=dict(group=k,contrast=a+b,w=w,l=l,pp=100*(w-l)/len(I),mcnemar=binomtest(w,w+l,.5).pvalue if w+l else 1)
            tests.append(r)
            if k=='all':print(r)
    out=[]
    for i,t in tasks.items():
        o=dict(task_id=i,level=t['level'],family=t['family'],sub=tag(i),question=t['question'],gold=t['gold'],winners=''.join(a for a in arms if ok(a,i)))
        for a in arms:
            x=data[a][i]
            o.update({a+'_'+k:x[k] for k in ['status','prediction','official_correct','audited_ext_correct','turns','tool_counts','tool_error_counts','truncated_call_count','prompt_tokens','completion_tokens']})
        out.append(o)
    table('dab_200_paired.csv',out)
    save('dab_tool_stats.json',reports)
    table('dab_paired_tests.csv',tests)
    for i in gs['E_notOD']:
        print(i,tag(i),'gold',tasks[i]['gold'][:28],*[a+str(tools_used(a,i))+('*' if lim(a,i) else '')+data[a][i]['prediction'][:18] for a in 'COED'])
