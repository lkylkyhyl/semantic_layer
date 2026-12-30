from pathlib import Path
import subprocess as sp,sys,os,time,json,fcntl,concurrent.futures as cf
R=Path.cwd();F=R/'data/fin';G=R/'results/fin/graphs_v2';A=R/'results/fin/answers_v2'
lock=open('logs/monitor.lock','w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
docs=json.loads((F/'docs.json').read_text());Q=json.loads((F/'questions.json').read_text())
def active(n):
 return sp.run(['systemctl','--user','is-active','--quiet','wg1222-'+n]).returncode==0
def stop(n):
 sp.run(['systemctl','--user','stop','wg1222-'+n])
def graph(d):
 if (G/(d+'.json')).exists():return
 try:sp.run([str(R.parent/'witnessgraph_baselines_20261213/.venv/bin/python'),'-B','-c','import fg2,sys; fg2.generate(sys.argv[1])',d],timeout=1200,check=True)
 except Exception as e:print('graph failure',d,e,flush=True)
def repair_graph():
 with cf.ThreadPoolExecutor(3) as p:list(p.map(graph,docs))
def follow():
 start=time.time();changed=start;ng=0;tries=0;retry=0;future=None
 with cf.ThreadPoolExecutor(1) as pool:
  while time.time()-start<36000:
   n=sum((G/(d+'.json')).exists() for d in docs)
   z=sum((F/'retrieval'/q['question_id']).exists() for q in Q)
   na=len(list(A.glob('*.json')))
   status=dict(time=time.strftime('%F %T'),graphs=n,retrieval=z,responses=na,graph_retries=tries,asset_retries=retry)
   print('STATUS',status,flush=True);Path('progress.json').write_text(json.dumps(status))
   if n==837 and na==2400 and z==1200:break
   if n>ng:ng=n;changed=time.time()
   if n<837:
    if active('fg2b') and time.time()-changed>540:stop('fg2b')
    if not active('fg2b') and (future is None or future.done()):
     if tries>=2:raise RuntimeError('graph coverage incomplete')
     tries+=1;future=pool.submit(repair_graph)
   if z<1200 and not active('retr') and retry<3:
    retry+=1
    from retr import rank
    from fin_assets import image
    for q in Q:
     out=F/'retrieval'/q['question_id']
     if out.exists():continue
     d=q['doc_id'];order=rank(q['question'],json.loads((F/'texts'/(d+'.json')).read_text()))
     try:
      for k in order[:3]:image(d,k)
      out.with_suffix('.tmp').write_text(json.dumps(order));out.with_suffix('.tmp').replace(out)
     except Exception as e:print('asset failure',e)
   if n==837 and z==1200 and not active('fq2'):
    from fq2 import ask
    with cf.ThreadPoolExecutor(4) as p:list(p.map(ask,[a for a in Q if any(not (A/(a['question_id']+'_'+b+'.json')).exists() for b in ['plain','wg'])]))
   time.sleep(30)
  else:raise RuntimeError('monitor timeout')
 sp.run([sys.executable,'fin_score.py'],check=True)
 print('COMPLETED',flush=True)
if __name__=='__main__':follow()