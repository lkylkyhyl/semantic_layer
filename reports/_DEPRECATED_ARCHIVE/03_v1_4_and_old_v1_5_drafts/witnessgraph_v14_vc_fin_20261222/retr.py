from fin_assets import *
import re,math,collections,hashlib
def terms(s):
 s=s.lower()
 return re.findall(r'[a-z]+|[0-9]+|[\u3400-\u9fff]',s)+re.findall(r'(?=([\u3400-\u9fff]{2}))',s)
def rank(q,pages):
 counts=[collections.Counter(terms(p)) for p in pages]
 freq=collections.Counter(t for c in counts for t in c)
 query=set(terms(q));avg=sum(sum(c.values()) for c in counts)/len(counts) or 1
 def bm(c):
  norm=1.2*(.25+.75*sum(c.values())/avg)
  return sum(math.log((len(counts)+1)/(freq[t]+.5))*c[t]*2.2/(c[t]+norm) for t in sorted(query) if t in c)
 return [i+1 for i in sorted(range(len(counts)),key=lambda i:-bm(counts[i]))[:4]]
if __name__=='__main__':
 Q=json.loads((F/'questions.json').read_text())
 assert len(set(a['question_id'] for a in Q))==1200
 def work(a):
  d=a['doc_id'];pages=json.loads((F/'texts'/f'{d}.json').read_text())
  order=rank(a['question'],pages)
  out=F/'retrieval'/str(a['question_id'])
  out.parent.mkdir(exist_ok=True)
  for k in order[:3]:
   p=image(d,k)
   with Image.open(p) as im:im.verify()
  out.with_suffix('.tmp').write_text(json.dumps(order));out.with_suffix('.tmp').replace(out)
 def attempt(a):
  try:work(a);return True
  except Exception as e:print('failed',a['question_id'],str(e)[:110],flush=True);return False
 with cf.ThreadPoolExecutor(8) as ex:
  for i,ok in enumerate(ex.map(attempt,Q)):
   if i%100==0: print('retrieval',i,flush=True)
