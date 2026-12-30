"""Rebuild CSV and summary using saved aggregate counts. Does not run the target or any scoring program."""
from pathlib import Path
from collections import Counter
import csv,json,statistics as st
out=Path(__file__).resolve().parent
reports=out.parent
dst=reports/'witnessgraph_quality_attribution_20261218'
rv=reports/'witnessgraph_repaired_baseline_review_20261218'
def read(f):return f.read_text(encoding='utf-8-sig')
def j(f):return json.loads(read(f))
def cs(f):return list(csv.DictReader(read(f).splitlines()))
def dump(f,rows,cols=None):
 if cols is None:cols=list(dict.fromkeys(key for z in rows for key in z))
 with (out/f).open('w',encoding='utf-8-sig',newline='')as fp:
  wr=csv.DictWriter(fp,fieldnames=cols,restval=0)
  wr.writeheader();wr.writerows(rows)
 assert len(cs(out/f))==len(rows)
def agg(data,key):return sum(z.get(key,0)for z in data)
A='wg_27b_auto'
R='Cplus'
op={t['unit']:t for t in cs(rv/'ob_paired.csv')}
od={(t['unit'],t['method']):t for t in j(dst/'ob_evidence.json')}
arch=j(out/'audit_counts.json')
ex=arch['exports'];ep=arch['epochs']
pre={(t['benchmark'],t['unit']):t for t in j(dst/'attribution_builds.json') if t['arm']==A}
assert len(ep)==len(pre)==157
for t in ep:
 assert t['snapshot']==pre[t['bench'],t['folder']]['snapshot']
assert len(ex)==99 and len(set(t['unit']for t in ex))==99
both=[t for t in ex if op[t['unit']]['c_plus_status']=='ok']
assert len(both)==72
for row in ex:
 i=row['unit'];a=od[i,A]
 assert a['datasets']==row['datasets'] and a.get('header_false',0)==row.get('header_false',0)
 assert a.get('published_na_values',0)==row.get('na_emitted',0)
 assert row.get('csv_explicit',0)==row.get('csv_names_as_expressions',0)
 assert row.get('xlsx_explicit',0)==row.get('xlsx_names_as_expressions',0)
 row.update(shared=int(op[i]['c_plus_status']=='ok'),objective=op[i]['Auto'])
dump('export99.csv',ex)
dump('epoch157.csv',ep)
kr=[t for t in ex if t['suite']=='kramabench']
records=[json.loads(s) for s in read(reports/'witnessgraph_v1_1_eval_20261217/v1_1_eval/ob_full99_auto/records.jsonl').splitlines()if s.strip()]
scores={z['unit']:z['metrics']for z in records if z['arm']==A}
krout=[]
for z in sorted(kr,key=lambda z:z['unit']):
 i=z['unit'];a=od[i,A];s=scores[i]
 assert z['parsed_ok']+z.get('not_modelled',0)+z['different_rows']+z['same_rows']==z['parsed_applicable']
 assert z['wrong']==z['under_90']==z['width_checked']
 r={k:z.get(k,0)for k in 'unit objective datasets header_false csv_explicit xlsx_explicit csv_skip_not_one other_encoding parsed_ok parsed_applicable not_modelled different_rows rows_below same_rows pred_narrower same_rows_narrower xlsx_names_checked xlsx_case xlsx_other'.split()}
 r.update(strict_hit=a['field_recall']['found'],strict_n=a['field_recall']['gold'],mapped=a['column_mapping']['mapped'],mapped_n=a['column_mapping']['gold'],datatype_agree=a['attr_datatype']['agree'],datatype_n=a['attr_datatype']['compared'])
 for k in 'parse grain_lenient join_semantic_f1 attr_semantics metrics column_binding concept_match conditional_mapping relations hierarchy constraints'.split():r[k]=s[k]
 krout.append(r)
dump('krama6.csv',krout)
def typ(arm):
 z=[od[t['unit'],arm]['attr_datatype']for t in both]
 return dict(hit=agg(z,'agree'),n=agg(z,'compared'),macro=st.mean(x['rate']for x in z if 'rate'in x))
def selected(rows,keys):return {k:agg(rows,k)for k in keys.split()}
def score(arm):return st.mean(st.mean(float(t[arm]) for t in op.values()if t['dataset']==suite)for suite in sorted(set(q['dataset']for q in op.values())))
bi=[q for q in op.values()if q['dataset']=='bi-bench']
w8=[q for q in bi if q['segment']=='seg2_w8']
w4=[q for q in bi if q['segment']!='seg2_w8']
def timing(rows):return {'n':len(rows),'status_timeout':sum(t['c_plus_status']=='timeout'for t in rows),'clock_flag':sum(int(t['timed_out'])for t in rows)}
restored=[t for t in w8 if t['c_plus_status']=='timeout' and t['c_orig_status']=='ok']
summary=dict(ob99=score('Auto'),cplus99=score('Cplus'),cplus_export=arch['cplus'],krama_score=st.mean(float(t['objective']) for t in kr),
  exports=selected(ex,'datasets csv csv_fields csv_string header_false csv_explicit xlsx_explicit xlsx_names_checked xlsx_case xlsx_other xlsx_unique_raw other_encoding'),
  krama=selected(kr,'datasets header_false csv_explicit xlsx_explicit csv_skip_not_one parsed_ok parsed_applicable same_rows different_rows not_modelled pred_narrower'),
  shared=selected(both,'datasets header_false na_native na_emitted na_in_enum_batch na_without_enum_batch na_fields_in_batches_without_anything_else'),
  types_auto=typ(A),types_cplus=typ(R),
  stages=selected(ep,'identity0 identity1 join_key0 join_key1 entity_bundle1 cardinality1 e1_fallback e2_calls e2_tasks e2_proposals same_slot_bag_12'),
  slot_change_groups=dict(Counter(t['changed_slot_kinds']for t in ep)),
  w8=timing(w8),w4=timing(w4),prior_success_w8_timeout=len(restored),
  sensitivity_not_a_run=score('Cplus')+sum(float(t['C_original'])for t in restored)/(3*len(bi)))
(out/'summary.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
print(json.dumps(summary,ensure_ascii=True))
