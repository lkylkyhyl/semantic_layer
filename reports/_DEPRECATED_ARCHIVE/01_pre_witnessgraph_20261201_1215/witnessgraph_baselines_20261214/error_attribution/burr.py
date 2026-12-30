from src import *
import tempfile,contextlib,io,types,copy,traceback
from baselines_eval.burr_harness import discover_burr_scenarios,_official_score,_load_burr_gt_mapping
from baselines_eval.converters import parse_sql_ddl,_ddl_lines
sys.modules['wandb']=types.SimpleNamespace(save=lambda *a,**k:None,log=lambda *a,**k:None)
sys.path.insert(0,str(B))
from evaluator.mapping_parser.mapping import JsonMapping
scenarios={s.scenario_id:s for s in discover_burr_scenarios(B)}
assert len(scenarios)==58
scores={a:{x['scenario_id']:x for x in lines(BU/arms[a]/'records.jsonl')} for a in 'COE'}
for a in scores:assert scores[a].keys()==scenarios.keys() and len(lines(BU/arms[a]/'records.jsonl'))==58
fields=['cls','rel','attr']
mfields=[x+'_'+y for x in fields for y in ['precision','recall','f1']]+['macro_f1']
def normalize(p):
    x=copy.deepcopy(p)
    for prop in x['data_properties']:
        d=prop.get('datatype')
        if not d:continue
        if d.startswith('xsd:') or d=='string':d='http://www.w3.org/2001/XMLSchema#'+d.split(':')[-1]
        if d.startswith('http://www.w3.org/2001/XMLSchema#'):prop['datatype']='<'+d+'>'
    return x
def sig(mp):
    keys=['classes','object_properties','data_properties']
    return {k:mp.get(k,[]) for k in keys}
def simple(mp):
    return {k:len(v) for k,v in sig(mp).items()}|dict(filters=sum(bool(y.get('condition')) for x in sig(mp).values() for y in x),subclass=sum(bool(y.get('subClassOf')) for y in mp.get('classes',[])),composite=sum(y.get('id','').count('@@')>=4 for y in mp.get('classes',[])))
def rawgt(sc):
    p=B/sc.gt_rel
    if p.is_dir():
        d=defaultdict(list)
        for f in sorted(p.glob('*.json')):
            if f.stem!='meta':
                for k,y in sig(load(f)).items():d[k].extend(y)
        return dict(d)
    if p.suffix=='.json':return load(p)
    return {}
def evidence():
    cases={}
    rows=[]
    for sid,sc in scenarios.items():
        gm,meta=_load_burr_gt_mapping(B,sc)
        gt=[len(f()) for f in [gm.get_classes,gm.get_relations,gm.get_attributes]]
        tables=parse_sql_ddl('\n'.join(_ddl_lines((B/(sc.schema_rel or sc.sql_rel)).open(errors='replace'))))
        ddl=dict(tables=len(tables),ncols=sum(len(t.columns) for t in tables.values()),nfks=sum(len(t.foreign_keys) for t in tables.values()),no_pk=sum(not t.primary_key for t in tables.values()),compound_pk=sum(len(t.primary_key)>1 for t in tables.values()))
        g=rawgt(sc)
        cases[sid]={'DDL':ddl,'gt':gt,'gt_json':sig(g),'gt_source':sc.gt_rel,'tables':list(tables)}
        for a,rs in scores.items():
            r=rs[sid]
            p=BU/arms[a]/'runs'/sid
            mp=p/'mapping.json'
            s=r['score']
            valid=s['valid']
            if mp.exists():assert r['artifact_sha256']==sha(mp)
            pred=load(mp) if mp.exists() else {}
            err=s.get('error','')
            row=dict(arm=a,scenario_id=sid,split=sc.split,category=sc.category,status=r['run']['status'],valid=valid,error=err,**ddl,**s['mapping_based'],**{'name_'+t:v for t,v in s['name_based'].items()},**({'gt_'+k:v for k,v in simple(g).items()} if g else {}))
            # Parsed D2RQ counts are authoritative even for TTL-only sources.
            for k,c,n in zip(fields,['classes','relations','attributes'],gt):
                row[k+'_gold']=n
                if valid:
                    assert s['gt_counts'][c]==n
                    row[k+'_pred']=s['pred_counts'][c]
                    row[k+'_tp']=round(n*row[k+'_recall'])
            for k,v in simple(pred).items():row['raw_'+k]=v
            case=cases[sid][a]={'status':row['status'],'prediction':sig(pred),'error':err}
            if mp.exists():
                replay=_official_score(B,sc,copy.deepcopy(pred))
                assert replay['valid']==valid,(sid,a,err,replay.get('error'))
                if valid:assert replay['mapping_based']==s['mapping_based'],(sid,a)
                else:
                    try:JsonMapping(copy.deepcopy(pred),sid,meta).to_D2RQ_Mapping()
                    except Exception as ex:case['parser_stack']=[str(x).replace(str(B),'') for x in traceback.extract_tb(ex.__traceback__)[-4:]]
            row['normalized']=row['macro_f1']
            if err.startswith('BadSyntax:'):
                new=_official_score(B,sc,normalize(pred))
                case['datatype_only']=new
                if new['valid']:row['normalized']=new['mapping_based']['macro_f1']
            if sc.split=='real_world':
                if a=='O':case['construction']=load(p/'ogda_raw/construction-summary.json')
                if a=='E':case['construction']={k:v for k,v in load(p/'evo_store/build_meta.json').items() if k!='trace'}
                if a=='C' and sc.category=='npd':
                    logs=lines(p/'transcript.jsonl')
                    case['retries']=sum(e.get('subtype')=='api_retry' for e in logs)
                    case['context_error']=[str(e['message']['content'])[:390] for e in logs if e.get('type')=='assistant' and '131072' in str(e)]
                    case['partial']={k:len(v) for k,v in load(p/'work/out/mapping.json').items()}
            rows.append(row)
    return rows,cases
def summary(sub):
    v=[x for x in sub if x['valid']]
    n=len(sub)
    return dict(n=n,ok=len(v),**{t:mean(x[t] for x in sub) for t in mfields+['normalized','name_macro_f1']},**{'ok_'+t:mean(x[t] for x in v) for t in mfields},lost_A=(n-len(v))/n,lost_B=sum(1-x['macro_f1'] for x in v)/n,**{'gtpos_'+t:mean(x[t+'_f1'] for x in sub if x[t+'_gold']) for t in fields},**{'ok_gtpos_'+t:mean(x[t+'_f1'] for x in v if x[t+'_gold']) for t in fields})
if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=OUT) as d,contextlib.chdir(d),contextlib.redirect_stdout(io.StringIO()):
        td=Path(d)/'evaluator/mapping_parser/d2rq_mapping'
        td.mkdir(parents=True)
        (td/'templates').symlink_to(B/'evaluator/mapping_parser/d2rq_mapping/templates',target_is_directory=True)
        rows,cases=evidence()
    save('burr_evidence.json',cases)
    table('burr_174.csv',rows)
    out=[]
    common=set.intersection(*[{x['scenario_id'] for x in rows if x['valid'] and x['split']=='micro' and x['arm']==a} for a in 'COE'])
    groups={'real_world':lambda r:r['split']=='real_world','micro':lambda r:r['split']=='micro','shared':lambda r:r['scenario_id'] in common,'has_filter':lambda r:r['split']=='micro' and r['gt_filters']>0,'no_filter':lambda r:r['split']=='micro' and not r['gt_filters'],'PK_missing':lambda r:'no_pk_available' in r['scenario_id'],'FK_missing':lambda r:'no_fk_available' in r['scenario_id'],'nm_general':lambda r:'nm_tables__general' in r['scenario_id'],'composite':lambda r:r['split']=='micro' and r['compound_pk']>0}
    for t in sorted({x['category'] for x in rows if x['split']=='micro'}):groups[t]=lambda r,t=t:r['category']==t
    for t,cond in groups.items():
        for a in 'COE':
            sub=[r for r in rows if r['arm']==a and cond(r)]
            if not sub:continue
            v=summary(sub)
            out.append(dict(group=t,arm=a,**v))
            if t in ['real_world','micro']:
                stats=load(BU/arms[a]/'burr_summary.json')['micro_all' if t=='micro' else t]['mapping_based']
                assert all(abs(stats[k]-v[k])<.000051 for k in mfields)
            print(t,a,str(v['ok'])+'/'+str(v['n']),' '.join([f"{v[x]:.3f}" if v[x]!=None else '-' for x in ['cls_precision','cls_recall','rel_precision','rel_recall','attr_precision','attr_recall','macro_f1','ok_macro_f1','gtpos_rel','ok_gtpos_rel','normalized']]))
    table('burr_groups.csv',out)
    for k,x in cases.items():
        if 'datatype_only' in x['C']:
            z=x['C']['datatype_only']
            print(k,z.get('error','')[:70],z['mapping_based']['macro_f1'])
        if k.startswith('real'):print(k,x['DDL'],x['gt'])
        if 'parser_stack' in x['E']:print(k,x['E']['parser_stack'][-1])
