from pathlib import Path
import os,json,requests,time,threading,concurrent.futures as cf
from PIL import Image
from io import BytesIO
R=Path(__file__).resolve().parent
old=R.parent/'decision_eval_20261208/data/decision_benchmarks/tier2/finmmdocr'
rev='7c4b529d08510d18a3fe2062c71066597ad219a9'
src=Path.home()/'.cache/huggingface/hub/datasets--BUPT-Reasoning-Lab--FinMMDocR/snapshots'/rev
F=R/'data/fin'
T=threading.local()
def get(key):
 p=F/key
 if p.exists():return p
 p.parent.mkdir(exist_ok=True,parents=True)
 if not hasattr(T,'s'):T.s=requests.Session();T.s.trust_env=False
 for i in range(6):
  try:
   u=('/datasets/BUPT-Reasoning-Lab/FinMMDocR/resolve/'+rev+'/'+key)
   b=T.s.get(('https://hf-mirror.com' if i%2==0 else 'https://huggingface.co')+u,proxies={} if i%2==0 else {'https':'http://127.0.0.1:17890'},timeout=28)
   b.raise_for_status()
   if key.endswith('json'):assert isinstance(b.json(),list)
   else: Image.open(BytesIO(b.content)).verify()
   tmp=p.with_suffix('.tmp'+str(threading.get_ident()));tmp.write_bytes(b.content);tmp.replace(p);return p
  except Exception as e:
   if i==5: print('ERROR',key,str(e)[:95],flush=True);raise
   time.sleep(1+i)
def image(d,k):
 p=next((old/'page_images').glob(d+'_*_p'+str(k)+'.png'),None)
 return p or get(f'images/{d}/page_{k}.png')
if __name__=='__main__':
 rows=json.loads((src/'test.json').read_text())
 docs={a['doc_id']:len(a['images']) for a in rows}
 assert len(docs)==837 and len(rows)==1200
 F.mkdir(parents=True,exist_ok=True)
 (F/'docs.json').write_text(json.dumps(docs))
 (F/'questions.json').write_text(json.dumps([{k:a[k] for k in ('doc_id','question_id','question')} for a in rows],ensure_ascii=False))
 def read(d):
  try:
   p=get('texts/'+d+'.json'); assert len(json.loads(p.read_text()))==docs[d];return True
  except Exception as e: print('invalid',d,repr(e)[:90],flush=True);return False
 with cf.ThreadPoolExecutor(10) as pool: ok=list(pool.map(read,docs))
 print('verified',sum(ok),flush=True);assert all(ok)
