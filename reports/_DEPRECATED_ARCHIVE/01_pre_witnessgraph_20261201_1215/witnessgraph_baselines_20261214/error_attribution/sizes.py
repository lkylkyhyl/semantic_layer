from src import *
from baselines_eval.converters import _introspect_lake_files
inv=index(lines(ROOT/'reports/ob_inventory_final.jsonl'))
rows=[]
for (d,u),i in inv.items():
    unit=L/'eob-lake'/d/u
    files=[p for p in unit.rglob('*') if p.is_file()]
    tabs=_introspect_lake_files(unit)
    gold=yamlread(G/d/u/f'{u}.semantic_model.yaml')['datasets']
    row=dict(dataset=d,unit=u,files=len(files),bytes=sum(p.stat().st_size for p in files),tables=len(tabs),columns=sum(len(t['columns']) for t in tabs.values()),gold_datasets=len(gold),gold_fields=sum(len(t.get('fields') or []) for t in gold))
    assert (row['files'],row['bytes'],row['tables'])==(i['files'],i['bytes'],i['inventory']), (row,i)
    rows.append(row)
assert len(rows)==99
table('lake_sizes.csv',rows)
for d in sorted({r['dataset'] for r in rows}):
    s=[r for r in rows if r['dataset']==d]
    print(d,len(s),addnums(s))
for k in rows[0]:
    if isinstance(rows[0][k],int):print(k,st.quantiles([x[k] for x in rows],n=4),max(x[k] for x in rows))
