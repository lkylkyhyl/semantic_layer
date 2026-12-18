"""Run with python -B phase0/check.py. Offline specification checks only."""
from dataclasses import FrozenInstanceError
import json
from pathlib import Path
from hashlib import sha256
from jsonschema import Draft202012Validator as Validator
if __package__:
    from .protocol import CAPS, schemas
    from .ir import Atom
    from .bind import bind
    from .manifest import OB, BURR, DAB
else:
    from protocol import CAPS, schemas
    from ir import Atom
    from bind import bind
    from manifest import OB, BURR, DAB

def checks():
    assert len(set(BURR)) == len(BURR) == 20
    assert sum(map(len,OB.values())) == 18
    assert len(set(DAB)) == len(DAB) == 80
    ids = ('\n'.join(sorted(DAB,key=int))+'\n').encode()
    assert sha256(ids).hexdigest()=='a5f11f0efcce84ec725db87bae99c7740b596ea60802eea480fb140b6420c9ab'
    x = Atom(id="k",kind="LIT",dtype="Integer",value_json="1",anchors=("a",))
    try:
        x.kind="modified"
    except FrozenInstanceError:
        pass
    else:
        raise AssertionError("mutable")
    packed = json.loads(Path(__file__).with_name('schemas.json').read_text())
    for task, (_,_,cap,kinds) in CAPS.items():
        si, so = schemas(task)
        assert packed[task]==dict(input=si,output=so)
        Validator.check_schema(si)
        Validator.check_schema(so)
        i,o = Validator(si), Validator(so)
        req = dict(task=task,symbols=[["s0","SRC","REL","events","e0"],
            ["s1","FIELD","Integer","code","e0"]],evidence=[["e0","DOC","Event codes"]],options=[])
        if cap:
            req["options"] = [["o0", kinds.split()[0],["s0","s1"],"candidate"]]
            res = dict(pick="o0",cite=["e0"],alt=[])
            bad = [dict(res,pick="o"+str(cap)),dict(res,cite=[]),dict(res,alt=["o0","o0"])]
        else:
            ns = [[["SCAN","s0"],["e0"]],[["COL","n0","s1"],["e0"]]]
            res = dict(nodes=ns,root="n0",key=["n1"],grain=[],guard=None,policies=[])
            bad = [dict(res,nodes=[[["SQL","s0"],["e0"]]]),
                   dict(res,policies=[["n1","null_policy","MAYBE","e0"]]),
                   dict(res,nodes=ns*17)]
        assert i.is_valid(req) and o.is_valid(res)
        assert o.is_valid({"abstain":"AMBIGUOUS"})
        assert not i.is_valid(dict(req,question="unexpected"))
        assert not o.is_valid(dict(res,sql="SELECT 1"))
        assert all(not o.is_valid(obj) for obj in bad)
        bind(req,res)
        try:
            bind(req,dict(res,cite=["e1"]) if cap else dict(res,nodes=[ns[0],[["COL","n1","s1"],["e0"]]]))
        except ValueError:
            pass
        else:
            raise AssertionError("unbound")
        print(task,"OK")
if __name__=="__main__":
    checks()
