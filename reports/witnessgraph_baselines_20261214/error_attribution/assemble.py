"""Rebuild the report tables and check consistency with the audited snapshot."""
from src import *
import ast
q=load(OUT/'table_blocks.json')
s=(OUT/'report_template.txt').read_text()
for k,block in q.items():s=s.replace('{{'+k+'}}',block)
assert '{{' not in s
assert len(re.findall(r'^## [1-6]\.',s,re.M))==6
nlinks=0
for t in re.findall(r'\]\(([^)]+)\)',s):
    if t.startswith('https://'):continue
    assert (OUT/t).is_file(),t
    nlinks+=1
columns=0
for line in s.splitlines():
    if not line.startswith('|'):
        columns=0
        continue
    if not columns:columns=line.count('|')
    assert line.count('|')==columns,line
for t in (OUT).glob('*.py'):ast.parse(t.read_text())
assert len(csvread(OUT/'probe.csv'))==1200
assert len(csvread(OUT/'ob_297.csv'))+len(csvread(OUT/'burr_174.csv'))+len(csvread(OUT/'dab_200_paired.csv'))*4==1271
for a,d in load(OUT/'ob_loss.json').items():
 assert abs(d['main']+sum(d['loss'].values())-100)<1e-8
assert all(x['gold_match']=='True' for x in csvread(OUT/'fee_wildcards.csv'))
assert sum(x['exact'] for x in load(OUT/'fee_pipeline.json')['base']['tasks'].values())==57
assert sum(int(r['shared']) for r in csvread(OUT/'dab_loss_slices.csv'))==96
assert sum(int(r['extra_tp']) for r in csvread(OUT/'ob_projection.csv'))==149
assert sum(int(r['extra_fp']) for r in csvread(OUT/'ob_projection.csv'))==36
assert sum(v['C'].get('datatype_only',{}).get('valid',False) for v in load(OUT/'burr_evidence.json').values())==11
assert sum(x['valid']=='True' for x in csvread(OUT/'burr_evo_qualify.csv'))==4
(OUT/'report.md').write_text(s)
print('Report checks passed.',len(s),'characters', nlinks,'local links',len(list(OUT.glob('*.py'))),'scripts')
print('SHA256',sha(OUT/'report.md'))
