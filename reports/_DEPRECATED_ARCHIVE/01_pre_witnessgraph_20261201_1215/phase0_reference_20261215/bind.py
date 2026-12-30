"""G0/G1 local identifiers. Physical symbol lookup and type checking belong to the caller."""
from jsonschema import Draft202012Validator
if __package__:
    from .protocol import schemas
else:
    from protocol import schemas

def require(ok):
    if not ok:
        raise ValueError("Unbound, duplicate or noncanonical reference")

def bind(req, res):
    i, o = schemas(req["task"])
    Draft202012Validator(i).validate(req)
    Draft202012Validator(o).validate(res)
    for p, k in zip("seo", ("symbols","evidence","options")):
        require(all(row[0] == p+str(j) for j,row in enumerate(req[k])))
    s, e, c = ({r[0] for r in req[k]} for k in ("symbols","evidence","options"))
    require(all(r[-1] in e for r in req["symbols"]))
    require(all(set(r[2]) <= s for r in req["options"]))
    if "abstain" in res:
        return
    if "pick" in res:
        require(res["pick"] in c and set(res["cite"]) <= e and
                set(res["alt"]) <= c - {res["pick"]})
        return
    def leaves(tree):
        if isinstance(tree,list):
            for element in tree:
                yield from leaves(element)
        else:
            yield tree
    seen=set()
    for j,(node,cite) in enumerate(res["nodes"]):
        require(set(cite) <= e)
        for x in leaves(node[1:]):
            if x.startswith(("s","n")):
                require(x in s or x in seen)
        seen.add("n"+str(j))
    require(res["root"] in seen and set(res["key"]+res["grain"]) <= seen)
    require(res["guard"] is None or res["guard"] in seen)
    unique=set()
    for at,k,v,origin in res["policies"]:
        require(at in seen and origin in e and (at,k) not in unique)
        require(not v.startswith(("s","n")) or v in s or v in seen)
        unique.add((at,k))
