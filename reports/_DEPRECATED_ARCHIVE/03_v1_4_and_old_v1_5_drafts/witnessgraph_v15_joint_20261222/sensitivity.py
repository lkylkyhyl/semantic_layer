from pathlib import Path
import csv,statistics
p=Path(__file__).resolve().parent/'f422f79988-full'
rows=list(csv.DictReader((p/'evidence.csv').open()))
def score(t,subset):
 if subset[0]['suite']=='burr':return statistics.mean(float(r[t]) for r in subset)
 groups={r['unit'].split('/')[0] for r in subset}
 return statistics.mean(statistics.mean(float(r[t]) for r in subset if r['unit'].split('/')[0]==g) for g in sorted(groups))
for suite,omit in [('ob',['bi-bench/121745354','bi-bench/121745354-1']),('burr',['unit_023'])]:
 data=[r for r in rows if r['suite']==suite]
 print(suite)
 for a,b in [('T1','control'),('T4','T1'),('T3','T4'),('T3','T1'),('T4','T0'),('T1','T0')]:
  def contrast(subset):return score(a,subset)-score(b,subset)
  values=[contrast([r for r in data if r!=leave]) for leave in data]
  print(a,b,*['%+.9f'%t for t in (contrast(data),contrast([r for r in data if r['unit'] not in omit]),min(values),max(values))])
 if suite=='ob':
  for r in data:
   if not (float(r['T3_minus_T4']) or float(r['T4_minus_T1'])):continue
   print(r['unit'],r['no_descriptor'],r['incumbent'],r['kept'],round(float(r['T4_minus_T1']),8),round(float(r['T3_minus_T4']),8))

