"""Offline, read-only sources. Run scripts with .venv/bin/python -B."""
from pathlib import Path
import sys, os, json, csv, re, yaml, statistics as st, math, hashlib
from collections import Counter,defaultdict
from itertools import combinations
OUT=Path(__file__).resolve().parent
os.environ['TMPDIR']=str(OUT)
sys.dont_write_bytecode=True
ROOT=OUT.parents[1]
sys.path.insert(0,str(ROOT))
F=ROOT/'full_runs'
L=ROOT.parent/'ontologybench_followup'
H=L/'OntologyBench/harness'
G=L/'OntologyBench-Data/gold-ontology'
B=L/'benchmarks_inspect/Burr'
C=ROOT.parent/'decision_eval_20261208/data/dabstep/context'
OB=F/'ob_t1_full'
BU=F/'burr_full58'
DA=F/'dabstep_open200'
arms=dict(C='coding_agent_27b',O='ogda_27b',E='evo_coldstart_27b',D='direct_py')
def load(p):return json.loads(p.read_text())
def lines(p):return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
def yamlread(p):return yaml.load(p.read_bytes(),Loader=getattr(yaml,'CSafeLoader',yaml.SafeLoader))
def csvread(p):return list(csv.DictReader(p.open()))
def save(fn,obj):(OUT/fn).write_text(json.dumps(obj,ensure_ascii=False,indent=1,default=str,allow_nan=False)+'\n')
def table(fn,rows):
    with (OUT/fn).open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        writer.writeheader()
        writer.writerows(rows)
def index(rows,keys=('dataset','unit'),repeat=False):
    d={tuple(x[k] for k in keys):x for x in rows}
    assert repeat or len(d)==len(rows)
    return d
def mean(l):
    v=[x for x in l if x is not None]
    return st.mean(v) if v else None
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def addnums(objects):
    q=Counter()
    for o in objects:q.update({k:v for k,v in o.items() if isinstance(v,(int,float))})
    return q
