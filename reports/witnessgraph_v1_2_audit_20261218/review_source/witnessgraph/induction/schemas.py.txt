"""WG-SPEC-1.0 §11, the frozen Draft 2020-12 tuple grammar and local binding gate."""
from functools import lru_cache
from jsonschema import Draft202012Validator, ValidationError

CAPS = {
    "EntityBundleLabeling": (5000, 400, 6, "SINGLE BUNDLE SAME_CONCEPT DISTINCT UNION INHERIT"),
    "RelationTopologyChoice": (6000, 500, 12, "BIND COLLAPSE REIFY UNRESOLVED CARD KEY"),
    "ConditionalRoleJudgment": (5000, 400, 8, "GUARD ROLE SUBTYPE POLICY"),
    "DocClauseToAST": (7000, 1600, 0, ""),
    "AttrSemanticsExtraction": (5000, 500, 8, "UNIT LABEL SENTINEL TYPE CONSTRAINT"),
    "L2ConflictArbitration": (12000, 800, 8, "PATCH")
}
def E(words):
    return {"enum": words.split()}
def A(x, lo, hi, unique=False):
    return dict(type="array", items=x, minItems=lo, maxItems=hi, uniqueItems=unique)
def T(*xs):
    return dict(type="array", prefixItems=list(xs), minItems=len(xs), items=False)
def O(**p):
    return dict(type="object", properties=p, required=list(p), additionalProperties=False)
def S(n):
    return dict(type="string", minLength=1, maxLength=n)
def ids(prefix, n):
    return {"enum": [prefix+str(i) for i in range(n)]}

ITEM_PROTOCOL = "column-items-v1"


def schemas(name, *, per_item=False):
    _, _, cap, kinds = CAPS[name]
    s, e, o, n = ids("s",64), ids("e",32), ids("o",cap), ids("n",32)
    cite = A(e,1,4,True)
    sym = T(s,E("SRC FIELD OUT LIT PARAM UNIT TYPE CLOCK ORDER PLAN EXPR"),S(48),S(160),e)
    anc = T(e,E("DDL DOC HEADER STAT WITNESS CONFLICT"),S(1200))
    opts = A(T(o,E(kinds),A(s,1,16,True),S(320)),1,cap) if cap else {"const":[]}
    inp = O(task={"const":name}, symbols=A(sym,1,64), evidence=A(anc,1,32), options=opts)
    abstain = O(abstain=E("NO_ANCHOR AMBIGUOUS CONFLICT UNSUPPORTED"))
    if cap:
        choice = O(pick=o, cite=cite, alt=A(o,0,3,True))
    else:
        keys = A(n,0,8,True)
        outputs = A(T(s,n),1,12,True)
        node = {"oneOf":[
            T(E("SCAN LIT PARAM REF"),s), T(E("COL"),n,s),
            T(E("PROJECT"),n,outputs), T(E("FILTER UNION_ALL UNNEST"),n,n),
            T(E("UNPIVOT"),n,s), T(E("JOIN"),E("INNER LEFT SEMI ANTI"),n,n,n),
            T(E("GROUP_BY"),n,keys,outputs), T(E("WINDOW"),n,keys,s,outputs),
            T(E("EQ NE LT LE GT GE AND OR MEMBER_OF ADD SUB MUL DIV RATIO ARG_MIN ARG_MAX"),n,n),
            T(E("NOT IS_NULL IS_EMPTY COUNT_ROWS COUNT COUNT_DISTINCT SUM MIN MAX AVG"),n),
            T(E("CASE RANGE_CONTAINS"),n,n,n), T(E("CAST ROUND"),n,s),
            T(E("DATE_PART PERIOD_OF"),n,E("YEAR QUARTER MONTH WEEK DAY DOY HOUR"),s)
        ]}
        policy = {"oneOf":[
            T(n,E("unit rounding"),s,e),
            T(n,E("null_policy"),E("SQL3VL WILDCARD ERROR"),e),
            T(n,E("empty_collection_policy"),E("EMPTY_SET WILDCARD ERROR"),e),
            T(n,E("interval_boundary"),E("CC CO OC OO"),e),
            T(n,E("time_scope"),E("ROW FULL_PERIOD WINDOW"),e),
            T(n,E("filter_scope"),E("PRE_GROUP POST_GROUP OUTPUT"),e),
            T(n,E("participation"),E("REQUIRED OPTIONAL CONDITIONAL"),e),
            T(n,E("multiplicity"),E("AT_MOST_ONE EXACTLY_ONE ALL_MATCHES"),e),
            T(n,E("multi_match_reducer"),{"anyOf":[n,E("KEEP_BAG ERROR")]},e),
            T(n,E("zero_denominator_policy"),E("NULL ERROR ZERO"),e),
            T(n,E("deduplication"),E("NONE EVENT_KEY"),e),
            T(n,E("parameter_policy"),E("FIXED REQUIRED OVERRIDABLE"),e)
        ]}
        choice = O(nodes=A(T(node,cite),1,32), root=n, key=keys, grain=keys,
                   guard={"anyOf":[n,{"type":"null"}]}, policies=A(policy,0,32,True))
    draft = {"$schema":"https://json-schema.org/draft/2020-12/schema"}
    responses = [abstain,choice]
    if per_item:
        if name!="AttrSemanticsExtraction":
            raise ValueError("/protocol: field items require an attribute request")
        inp["properties"]["protocol"] = {"const":ITEM_PROTOCOL}
        inp["required"].append("protocol")
        # The transport bounds size and shape. Each individual item is
        # separately bound to its own field and evidence before lowering.
        item = {"oneOf":[T(s,E("unit enum na_values value_labels compare"),e),
                         T(s,E("unit"),e,S(32)),
                         T(s,E("value_labels"),e,A(T(S(40),S(120)),1,32)),
                         T(s,E("na_values enum"),e,A(dict(type="string",maxLength=64),1,32))]}
        responses.append(O(items=A(item,0,96)))
    return draft | inp, draft | {"oneOf":responses}


@lru_cache(maxsize=1)
def _item_validator():
    _,out = schemas("AttrSemanticsExtraction",per_item=True)
    return Draft202012Validator(out["oneOf"][-1]["properties"]["items"]["items"])


def valid_item(row):
    return _item_validator().is_valid(row)


@lru_cache(maxsize=len(CAPS)+1)
def _validators(task,per_item=False):
    if task not in CAPS:
        raise ValueError("/task: unknown micro-task")
    return tuple(Draft202012Validator(schema) for schema in schemas(task,per_item=per_item))


def _require(ok, location):
    if not ok:
        raise ValueError(f"/{location}: unbound, duplicate or noncanonical reference")


def validate_request(req):
    if not isinstance(req, dict) or not isinstance(req.get("task"), str):
        raise ValueError("/task: expected task name")
    inp, out = _validators(req["task"],req.get("protocol")==ITEM_PROTOCOL)
    inp.validate(req)
    for prefix, key in zip("seo", ("symbols", "evidence", "options")):
        for i, row in enumerate(req[key]):
            _require(row[0] == prefix+str(i), f"{key}/{i}/0")
    s, e, o = ({row[0] for row in req[key]} for key in ("symbols", "evidence", "options"))
    for i, row in enumerate(req["symbols"]):
        _require(row[-1] in e, f"symbols/{i}/4")
    for i, row in enumerate(req["options"]):
        _require(set(row[2]) <= s, f"options/{i}/2")
    return out, s, e, o


def _leaves(value, path):
    if isinstance(value, list):
        for j, child in enumerate(value):
            yield from _leaves(child, f"{path}/{j}")
    else:
        yield value, path


def bind(req, res):
    """G0 + G1. Never silently canonicalize an identifier supplied by the model."""
    out, symbols, evidence, options = validate_request(req)
    try:
        out.validate(res)
    except ValidationError:
        # Only a well-formed, bounded transport can yield partial results.
        # Keep individual failures for the item-level rejection ledger.
        if (req.get("protocol")==ITEM_PROTOCOL and isinstance(res,dict) and set(res)=={"items"}
                and isinstance(res["items"],list) and len(res["items"])<=96 and any(map(valid_item,res["items"]))):
            return
        raise
    if "abstain" in res:
        return
    if "items" in res:
        # Binding is column-local. A wrong citation is a rejection of that
        # assertion only. No unbound input is ever used to construct a patch.
        return
    if "pick" in res:
        _require(res["pick"] in options, "pick")
        _require(set(res["cite"]) <= evidence, "cite")
        _require(set(res["alt"]) <= options - {res["pick"]}, "alt")
        return
    seen = set()
    for i, (node, cite) in enumerate(res["nodes"]):
        _require(set(cite) <= evidence, f"nodes/{i}/1")
        for ref, path in _leaves(node, f"nodes/{i}/0"):
            if ref.startswith(("s", "n")):
                _require(ref in symbols or ref in seen, path)
        seen.add(f"n{i}")
    _require(res["root"] in seen, "root")
    for key in ("key", "grain"):
        _require(set(res[key]) <= seen, key)
    _require(res["guard"] is None or res["guard"] in seen, "guard")
    used = set()
    for j, (at, policy, value, origin) in enumerate(res["policies"]):
        p = f"policies/{j}"
        _require(at in seen, p+"/0")
        _require((at, policy) not in used, p+"/1")
        _require(not value.startswith(("s", "n")) or value in symbols or value in seen, p+"/2")
        _require(origin in evidence, p+"/3")
        used.add((at, policy))


def error_location(error):
    """Select the failing branch of nested oneOf instead of echoing an entire response."""
    if not isinstance(error, ValidationError):
        return str(error)[:200] or type(error).__name__
    while error.context:
        obj = error.instance
        branch = None
        if isinstance(obj, dict):
            branch = 2 if "items" in obj else int("abstain" not in obj)
        elif isinstance(obj, list):
            for i, schema in enumerate(error.validator_value):
                fields = schema.get("prefixItems", ())
                if any(j < len(obj) and obj[j] in field.get("enum", ()) for j,field in
                       enumerate(fields[:2]) if len(field.get("enum", ())) < 32):
                    branch = i
                    break
        choices = [e for e in error.context if e.schema_path[0] == branch] or error.context
        error = max(choices, key=lambda e: len(e.absolute_path))
    path = "/"+"/".join(map(str, error.absolute_path))
    return f"{path}: {error.message[:150]}"
