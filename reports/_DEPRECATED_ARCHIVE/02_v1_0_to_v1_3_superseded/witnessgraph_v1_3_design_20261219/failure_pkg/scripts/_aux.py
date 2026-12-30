import glob,json,os,collections
from pathlib import Path
T=Path(os.environ['T']);R=Path(os.environ['R'])
out=[]
for bp in sorted(R.glob('verify_*/burr_full58/wg_27b_auto/builds/*/build.json')):
 j=json.loads(bp.read_text()); p=bp.parent/'snapshots'/j['snapshot_id']
 ob=json.loads((p/'patch.json').read_text())['objects']
 m=json.loads((p/'burr/prediction.json').read_text())
 gd=[a for a in ob if a.get('kind')=='guard']
 out.append(dict(unit=j['unit'],manifest=j['manifest'],guards=len(gd),optional=sum(len(a['domain'])>1 for a in gd),active=sum(a['selected']!='TRUE' for a in gd),constants=sum('constantValue' in a for a in m['object_properties']),classrefs=sum('refersToClassMap' in a for a in m['object_properties']),reviews=j['epochs'][-1].get('structural_reviews')))
(T/'guards.json').write_text(json.dumps(out))

