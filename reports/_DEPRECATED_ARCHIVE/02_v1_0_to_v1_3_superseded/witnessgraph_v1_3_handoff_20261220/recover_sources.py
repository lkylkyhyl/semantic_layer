from pathlib import Path as P
import hashlib,json,zipfile,re
d=P(__file__).resolve().parent
old=d.parent/'witnessgraph_v1_3_design_20261219'/'audit_r2'/'v13_r2_wg.diff'
src=zipfile.ZipFile(d/'audit_input.zip')
z=zipfile.ZipFile(d/'l0_r2.zip')
L='wg_l0_full'
patch=old.read_text(encoding='utf-8-sig').split('diff -ruN')[1].splitlines(keepends=True)
k='witnessgraph/candidates/joins.py'
lines=src.read(k).decode().splitlines(keepends=True)
out=[];cur=0
for line in patch[3:]:
 if line.startswith('@@'):
  offset=int(re.search(r'@@ -(\d+)',line)[1])-1
  out.extend(lines[cur:offset]);cur=offset;continue
 if line[0] in ' -':
  assert lines[cur]==line[1:],(cur,line,lines[cur])
  cur+=1
 if line[0] in ' +':out.append(line[1:])
out.extend(lines[cur:])
fixed=''.join(out).encode()
with zipfile.ZipFile(d/'build_evidence.zip','w',compression=zipfile.ZIP_DEFLATED)as dest:
 for f in src.namelist():
  v=fixed if f==k else src.read(f)
  if f.endswith('.py'):
   for t in ['ob_full99','burr_full58']:
    h=json.loads(z.read(t+'/summary.json'))[L]['code']['build']
    if f in h:assert hashlib.sha256(v).hexdigest()==h[f],f
  dest.writestr(f,v)
print('matching full files',len(src.namelist())-2)
