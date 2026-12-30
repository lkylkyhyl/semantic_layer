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

def schemas(name):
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
    return draft | inp, draft | {"oneOf":[abstain,choice]}
