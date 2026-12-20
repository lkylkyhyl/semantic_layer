"""Independent processes must produce the same artifacts under the same model choices."""
import os
from pathlib import Path
import subprocess
import sys


def test_graph_and_target_hashes_ignore_hash_seed_and_worker_count(tmp_path):
    program = """
import json,sys
from pathlib import Path
from witnessgraph.build import build,compile_ob,compile_burr
from witnessgraph.canonical import digest
from wg_experiments.validation.cases.helpers import files
from wg_experiments.validation.official import OfficialOB

def vote(req):
    if req['task']=='DocClauseToAST':
        return {'abstain':'UNSUPPORTED'}
    return {'pick':'o0','cite':['e0'],'alt':[]}

reg = files(Path(sys.argv[1]),{
    'schema.sql':'CREATE TABLE accounts(id text primary key, name text);'
                 'CREATE TABLE payments(invoice_id int primary key, account_id text references accounts(id),'
                 'amount_usd int, paid_date date, can_refund boolean);'
                 'CREATE TABLE refunds(refund_id int primary key, account_id text references accounts(id),'
                 'amount int, refund_date date);'
                 'CREATE TABLE hierarchy(node_id_parent int, node_id_child int);',
    'accounts.csv':'id,name\\n01,A\\n02,B\\n03,C\\n',
    'payments.csv':'invoice_id,account_id,amount_usd,paid_date,can_refund\\n'
                   '5,01,5,2026-01-03,true\\n6,02,-999,2026-02-04,false\\n7,02,30,2026-03-01,true\\n',
    'refunds.csv':'refund_id,account_id,amount,refund_date\\n'
                  '31,01,42,2026-02-03\\n32,02,4,2026-03-01\\n33,02,12,2026-01-30\\n',
    'hierarchy.csv':'node_id_parent,node_id_child\\n1,2\\n2,3\\n1,3\\n2,3\\n'})
r = build(reg,mode='wg_27b_auto',llm_client=vote,workers=int(sys.argv[2]))
assert not any('fallback' in e for e in r.epoch_telemetry)
ob=compile_ob(r,OfficialOB(reg))
burr=compile_burr(r,None)
print(json.dumps([[digest(e.graph),digest(ob.project(e.graph).documents),digest(burr.project(e.graph).documents)]
                  for e in r.epochs]))
"""
    runs = []
    for seed,workers in ((12,1),(314,4)):
        output = subprocess.check_output([sys.executable,"-B","-c",program,str(tmp_path/str(seed)),str(workers)],
                   env=dict(os.environ,PYTHONHASHSEED=str(seed)),cwd=Path(__file__).resolve().parents[1])
        runs.append(output)
    assert runs[0]==runs[1]
