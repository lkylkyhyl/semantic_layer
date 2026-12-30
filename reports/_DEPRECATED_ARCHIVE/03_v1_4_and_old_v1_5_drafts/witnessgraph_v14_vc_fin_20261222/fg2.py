from pathlib import Path
import json,csv,re,time,hashlib,traceback,os,concurrent.futures as cf,sys
R=Path(__file__).resolve().parent
F=R/'data/fin'
OUT=R/'results/fin/graphs_v2'
def tables(pages):
 # Conservative extraction: require stable row width, distinct headers and numeric body.
 for page,txt in enumerate(pages,1):
  block=[]
  for line in txt.splitlines()+['']:
   row=re.split(r'\s{2,}|\t|\s*\|\s*',line.strip().strip('|'))
   if block and len(row)!=len(block[0]):
    if len(block)>=3 and len(set(block[0]))==len(block[0]) and all(block[0]) and any(re.search(r'[^\W\d_]',c) for c in block[0]) and sum(any(re.search(r'\d',c) for c in r) for r in block[1:])>=(len(block)-1)*.6:
     yield page,block
    block=[]
   if 2<=len(row)<=18 and max(map(len,row))<=120:block.append(row)
   else:block=[]
def generate(d):
 from witnessgraph.registry import SourceRegistry
 from witnessgraph.build import build
 from witnessgraph.compiler.semantic import ProgramIndex
 from witnessgraph.induction.client import QwenClient
 from witnessgraph.canonical import canonical_json
 t=time.time();dest=OUT/(d+'.json')
 if dest.exists():return
 data=(F/'texts'/f'{d}.json').read_bytes()
 pages=json.loads(data);root=R/'data/native2'/d;root.mkdir(exist_ok=True,parents=True)
 names=['pages.csv']; blocks={}
 def write(n,rows):
  with (root/n).open('w',newline='') as f:csv.writer(f).writerows(rows)
 write('pages.csv',[['page_number','page_text']]+[[i,s.replace('\0','')] for i,s in enumerate(pages,1)])
 rows=[]
 for p,txt in enumerate(pages,1):
  for ln,s in enumerate(txt.splitlines(),1):
   s=s.strip().replace('\0','')
   if not s or len(s)>240 or not re.search(r'[^\W\d_]',s):continue
   m=re.search(r'(?<!\w)(?:[$€¥￥(+-]?\d[\d,.]*(?:%|\))?)(?:\s+[$€¥￥(+-]?\d[\d,.]*(?:%|\))?)*\s*$',s)
   if m and m.start()>=2 and re.search(r'[^\W\d_]',s[:m.start()]):
    rows.append([p,ln,s[:m.start()].strip(),m.group().strip()])
 if rows:
  names.append('numeric_lines.csv')
  write(names[-1],[['page_number','line_number','line_prefix','numeric_suffix']]+rows)
 for j,(p,b) in enumerate(tables(pages)):
  name=f'page_{p}_table_{j}'
  blocks[name]=dict(page=p,rows=b)
  names.append(name+'.csv');write(names[-1],b)
 reg=SourceRegistry(root,allowed=names).scan()
 client=QwenClient(workers=1)
 result=build(reg,mode='wg_27b_auto',workers=1,llm_client=client)
 idx=ProgramIndex(result.graph)
 def table(s):return Path(idx.files[s][0][0]).stem if s in idx.files else '?'
 def field(f):return table(f.owner)+'.'+f.raw
 cards=[]
 for v in idx.views:
  entry=dict(kind=v.kind,sources=[table(s) for s in v.sources],label=idx.name(v,''),keys=[])
  if v.kind=='entity':
   for k in v.k:
    try:entry['keys'].append(field(idx.column(k)))
    except (AttributeError,KeyError,IndexError):pass
  if v.kind=='relationship':
   try:entry['links']=[[field(a),field(b)] for a,b in idx.pairs(v)]
   except (AttributeError,ValueError,KeyError,IndexError):pass
  cards.append(entry)
 attrs={field(idx.objects[f]):meta for f,meta in idx.properties.items() if hasattr(idx.objects[f],'raw')}
 from gzip import open as gz
 with gz(OUT/(d+'.json.gz'),'wt',compresslevel=2) as z:z.write(canonical_json(result.graph.objects))
 rec=dict(doc=d,sha=hashlib.sha256(data).hexdigest(),usage=result.llm_usage,seconds=round(time.time()-t,3),cards=cards,attrs=attrs,tables=blocks,fallback=any('fallback' in e for e in result.epoch_telemetry))
 tmp=dest.with_suffix('.tmp');tmp.write_text(json.dumps(rec,ensure_ascii=False));tmp.replace(dest)
 print(d,len(blocks),len(cards),len(attrs),rec['seconds'],rec['usage'].get('calls'),rec['usage'].get('transport_errors'),flush=True)
def job(d):
 try:generate(d)
 except Exception:print('FAIL',d,traceback.format_exc(),flush=True)
if __name__=='__main__':
 OUT.mkdir(exist_ok=True,parents=True)
 with cf.ProcessPoolExecutor(max_workers=3,max_tasks_per_child=8) as pool:list(pool.map(job,json.loads((F/'docs.json').read_text())))