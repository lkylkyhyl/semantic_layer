from src import *
import runpy
from scipy.stats import spearmanr
official=runpy.run_path(str(H/'scripts/score_report_11metrics.py'))
layers=official['LAYERS_11']
metrics=official['ALL_11']
sizes=index(csvread(OUT/'lake_sizes.csv'))
dslist=sorted(set(k[0] for k in sizes))
dsizes=Counter(k[0] for k in sizes)
statuses='ok audit_failed timeout no_output format_error invalid failed'.split()
def read(a):
    base=OB/arms[a]
    dr=base/'scores-11metrics'
    files=[dr/x for x in ['runs.jsonl','runs.previous.jsonl','scores_11metrics.csv']]+[base/'records.jsonl',base/'summary.csv']
    cur,old,sc,rec,su=[index(lines(f) if f.suffix=='.jsonl' else csvread(f),repeat=f.name=='records.jsonl') for f in files]
    assert cur.keys()<=old.keys()==rec.keys()==su.keys()==sizes.keys()==sc.keys()
    verify={'source_sha256':{str(p.relative_to(ROOT)):sha(p) for p in files},'n_records':len(lines(files[3])),'current':len(cur),'filled_previous':len(old)-len(cur),'changed':sum(cur[k]!=old[k] for k in cur),'numerical_changes':0,'status_changes':[]}
    rows=[]
    for k,x in (old|cur).items():
        d,u=k
        s=x.get('score')
        stt=x['status']
        assert su[k]['status']==stt==sc[k]['status'],(a,k,stt,su[k]['status'],sc[k]['status'])
        if old[k]['status']!=stt:verify['status_changes'].append((k,old[k]['status'],stt))
        assert stt!='ok' or s
        m=official['extract_metrics'](s) if s else {}
        if s:
            assert m==official['extract_metrics'](old[k]['score'])
            assert all(official['fmt'](m.get(t))==sc[k][t] for t in metrics+['S','M','O','objective']),k
            assert s['errors']==old[k]['score']['errors']
            for p in ['concepts','grain','attributes','layers','coverage']:assert s[p]==old[k]['score'][p]
            assert all(v==old[k]['score']['joins'][t] for t,v in s['joins'].items() if not t.endswith('examples'))
        info=rec[k]
        path=base/'runs'/x['config']/(d+'-'+u)
        assert path.is_relative_to(base)
        assert info['status']==stt or (a=='C' and info['status']=='failed' and stt=='no_output')
        row=dict(arm=a,dataset=d,unit=u,status=stt,raw_status=info['status'],fallback=k not in cur,seconds=info['seconds'],weight=1/3/dsizes[d],detail=info['detail'][:220],path=str(path.relative_to(ROOT)),**{t:int(v) for t,v in sizes[k].items() if t not in ('unit','dataset')})
        row['ok']=int(stt=='ok')
        row['score_present']=int(bool(s))
        row['main']=m.get('objective',0) if stt in ['ok','invalid'] else 0
        row['residual']=float(row['weight']*(1-row['main']))
        if s:
            row.update({t:m.get(t) for t in metrics+['S','M','O','objective','pk','join_f1']})
            for t in s['errors']:row[t]=s['errors'][t]
        row['m']=m if m else None
        row['score']=s
        if stt=='ok':
            for layer,lm in layers.items():
                for t in lm:
                    if m.get(t)!=None:
                        row['loss_'+t]=(1-m[t])*row['weight']/sum(m[l]!=None for l in layers)/sum(m.get(t1)!=None for t1 in lm)
            assert abs(sum(v for t,v in row.items() if t.startswith('loss_'))-row['residual'])<1e-9
        rows.append(row)
    return rows,verify
def avg(rs,t):return mean(mean(x.get(t) for x in rs if x['dataset']==d) for d in dslist)
def waterfall(rs):return [sum(x['status']==s for x in rs) for s in statuses]
def rho(rs,t,y):
    if len({x[y] for x in rs})<2:return None
    r,p=spearmanr([x[t] for x in rs],[x[y] for x in rs])
    return [round(float(r),5),float(p)]
def analyze(a,rs):
    ok=[r for r in rs if r['ok']]
    scores=[r['score'] for r in ok]
    byds={}
    for d in dslist+['total']:
        rr=[x for x in rs if d=='total' or x['dataset']==d]
        oo=[x for x in rr if x['ok']]
        byds[d]=[waterfall(rr),avg(rr,'main'),avg(oo,'objective'),mean(r['main'] for r in oo)]
    dloss={s:100*sum(r['residual'] for r in rs if r['status']==s) for s in statuses}
    assert abs(sum(dloss.values())+avg(rs,'main')*100-100)<1e-8
    bm=csvread(OB/arms[a]/'scores-11metrics/by_config_11metrics.csv')[0]
    assert f"{avg(rs,'main'):.3f}"==bm['objective'] and f"{avg(ok,'objective'):.3f}"==bm['objective_okonly']
    mt={}
    for t in metrics+['S','M','O','pk','join_f1']:
        m=[x[t] for x in ok if x[t]!=None]
        mt[t]=[avg(ok,t),len(m),m.count(0),m.count(1),100*sum(x.get('loss_'+t,0) for x in ok),mean(m)]
        if t in metrics:assert f"{avg(ok,t):.3f}"==bm['ok_'+t]
    assert abs(sum(mt[t][4] for t in metrics)-dloss['ok'])<1e-8
    counts={t:[sum(x['errors'][t] for x in scores),sum(x['errors'][t]>0 for x in scores)] for t in scores[0]['errors']}
    totals={}
    for p in ['coverage','parse','grain','primary_key','joins','joins.cardinality','joins.semantic','joins.join_type','concepts','concepts_pairwise','layers.grain_lenient','layers.metrics','layers.column_binding','layers.conditional_mapping','layers.relations','layers.hierarchy','layers.value_types.constraints']+['attributes.'+k for k in ['datatype','unit','value_labels','na_values']]:
        def readpath(row):
            for part in p.split('.'):row=row[part]
            return row
        totals[p]={k:v for k,v in addnums(map(readpath,scores)).items() if k not in ('rate','f1','p','r','direct_f1','score','mean_col_recall','partial_recall')}
    totals['parseDetail']=Counter(i['status'] for s in scores for i in s['parse'].get('details',[]))
    totals['j_app']=addnums(s['joins'] for s in scores if s['joins']['gold'])
    j=totals['joins']
    assert counts['E04_join'][0]==j['gold']+j['pred']-2*j['tp']
    wd={}
    for name,bounds in [('files',[5,8,12]),('tables',[5,8,12]),('columns',[36,67,133]),('bytes',[327159,1652530,25439873]),('gold_datasets',[5,8,12]),('gold_fields',[29,59,116])]:
        wd[name]={'cutoffs':bounds,'bins':[],'rho_size_ok':rho(rs,name,'ok'),'rho_size_main':rho(rs,name,'main'),'rho_size_quality_ok':rho(ok,name,'objective'),'rho_bi_ok':rho([r for r in rs if r['dataset']=='bi-bench'],name,'ok')}
        for i in range(4):
            sub=[x for x in rs if sum(x[name]>b for b in bounds)==i]
            wd[name]['bins'].append([len(sub),waterfall(sub),mean(x['main'] for x in sub),mean(x['main'] for x in sub if x['ok'])])
    return dict(byds=byds,dloss=dloss,metrics=mt,errors=counts,totals=totals,size=wd,per_ok=mean(x['objective'] for x in ok),non_ok_scored=sum(x['score_present'] for x in rs if not x['ok']),shadow=100*sum(r['weight']*r.get('objective',0) for r in rs if not r['ok']),shadow_by_status={s:100*sum(r['weight']*r.get('objective',0) for r in rs if r['status']==s) for s in statuses if s!='ok'},all_parse=[(r['dataset'],r['unit'],r['objective']) for r in ok if r['parse']==1])
if __name__=='__main__':
    rows,verify,summary={}, {}, {}
    for a in 'COE':
        rows[a],verify[a]=read(a)
        summary[a]=analyze(a,rows[a])
    common=set.intersection(*[{(r['dataset'],r['unit']) for r in rs if r['ok']} for rs in rows.values()])
    rr=[x for rs in rows.values() for x in rs]
    for r in rr:r['common_ok']=(r['dataset'],r['unit']) in common
    for a,rs in rows.items():
        z=[x for x in rs if x['common_ok']]
        summary[a]['shared']=[Counter(x['dataset'] for x in z),mean(x['objective'] for x in z),avg(z,'objective'),{t:avg(z,t) for t in metrics},addnums(x['score']['joins'] for x in z)]
    save('ob_source_check.json',verify)
    save('ob_agg.json',summary)
    table('ob_297.csv',[{k:v for k,v in r.items() if k not in ('m','score')} for r in rr])
    for a,q in summary.items():
        print(a,q['byds'],q['dloss'],q['per_ok'],q['shadow'],q['shadow_by_status'],q['shared'][:3])
        print(q['errors'])
        for t,v in q['metrics'].items():print(t,*(round(x,4) if x is not None else '' for x in v[:5]))
        print(q['totals'])
        for t,v in list(q['size'].items())[:4]:print(t,[b[1] for b in v['bins']],*[None if x==None else x[0] for x in list(v.values())[2:]])
