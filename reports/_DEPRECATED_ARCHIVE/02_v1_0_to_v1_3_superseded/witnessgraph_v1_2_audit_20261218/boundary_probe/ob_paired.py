from pathlib import Path
import csv,zipfile
here=Path(__file__).resolve().parent
z=zipfile.ZipFile(here.parent/'source_298c67ef.zip')
def ix(s):return {(t['dataset'],t['unit']):t for t in csv.DictReader(s.splitlines()) if t['status']=='ok'}
a=ix(z.read('audit/wg_27b_auto.csv').decode('utf-8-sig'))
l=ix(z.read('audit/wg_l0_full.csv').decode('utf-8-sig'))
c=ix((here.parents[1]/'coding_agent_repair_eval_20261217/ob_c_repaired_27b/scores-11metrics/scores_11metrics.csv').read_text(encoding='utf-8-sig'))
keys=sorted(c.keys()&a.keys()&l.keys());assert len(keys)==72
rows=[]
for m in ['attr_semantics','hierarchy','join_semantic_f1','relations','concept_match','column_binding','conditional_mapping','metrics','constraints']:
 p=[(float(l[k][m]),float(a[k][m]),float(c[k][m]))for k in keys if l[k][m]and a[k][m]and c[k][m]]
 rows.append(dict(metric=m,n=len(p),wg_unchanged=sum(x==y for x,y,z in p),cplus_win=sum(z>y for x,y,z in p),wg_win=sum(y>z for x,y,z in p),tie=sum(y==z for x,y,z in p),wg_both_zero_cplus_positive=sum(x==y==0<z for x,y,z in p)))
 print(*rows[-1].values())
with (here/'ob_paired.csv').open('w',encoding='utf-8-sig',newline='')as fp:
 w=csv.DictWriter(fp,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
