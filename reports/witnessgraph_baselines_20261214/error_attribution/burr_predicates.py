"""In-memory counterfactual: qualify a bare left operand only when unique in exposed DDL."""
from burr import *
from burr import _official_score
def qualify(mp,ddl):
    where=defaultdict(list)
    for key,t in ddl.items():
        for c,ty in t.columns:where[c.lower()].append(key)
    n=0
    p=copy.deepcopy(mp)
    for v in sig(p).values():
        for y in v:
            for i,c in enumerate(y.get('condition') or []):
                m=re.match(r"^([a-zA-Z_]\w*)\s+(?:[=!<>]|NOT\b|IN\b|IS\b|LIKE\b)",c,re.I)
                if m and len(where[m[1].lower()])==1:
                    y['condition'][i]=where[m[1].lower()][0]+'.'+c
                    n+=1
    return p,n
from baselines_eval.converters import _ddl_lines
out=[]
with tempfile.TemporaryDirectory(dir=OUT) as d,contextlib.chdir(d),contextlib.redirect_stdout(io.StringIO()):
    td=Path(d)/'evaluator/mapping_parser/d2rq_mapping'
    td.mkdir(parents=True)
    (td/'templates').symlink_to(B/'evaluator/mapping_parser/d2rq_mapping/templates',target_is_directory=True)
    for sid,sc in scenarios.items():
        r=scores['E'][sid]
        if r['run']['status']!='invalid_prediction':continue
        mp=load(BU/arms['E']/'runs'/sid/'mapping.json')
        ddl=parse_sql_ddl('\n'.join(_ddl_lines((B/sc.sql_rel).open())))
        fixed,n=qualify(mp,ddl)
        new=_official_score(B,sc,fixed)
        out.append(dict(sid=sid,qualified=n,valid=new['valid'],error=new.get('error',''),**new['mapping_based']))
table('burr_evo_qualify.csv',out)
print('n, pass, delta',len(out),sum(x['valid'] for x in out),sum(x['macro_f1'] for x in out)/54)
for r in out:print(r['sid'],r['qualified'],r['macro_f1'],r['error'][:65])
