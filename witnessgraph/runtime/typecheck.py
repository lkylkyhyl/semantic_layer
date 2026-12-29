"""Static type, scope and ownership checks for a topologically ordered IR."""
import json

from ..config import TRANSPOSE_COLUMNS, TRANSPOSE_ROWS
from ..ir import Atom, DecisionSlot, Evidence, Expr, FieldRef, SourceRef, View
from ..v16_flags import enabled

RELATIONS = frozenset("SCAN PROJECT FILTER UNION_ALL UNPIVOT TRANSPOSE UNNEST JOIN GROUP_BY WINDOW".split())
COMPARISONS = frozenset("EQ NE LT LE GT GE".split())
BOOLEANS = COMPARISONS | set("AND OR NOT IS_NULL IS_EMPTY MEMBER_OF RANGE_CONTAINS".split())
POLICIES = {
    "null_policy": "SQL3VL WILDCARD ERROR", "empty_collection_policy": "EMPTY_SET WILDCARD ERROR",
    "time_scope": "ROW FULL_PERIOD WINDOW", "filter_scope": "PRE_GROUP POST_GROUP OUTPUT",
    "interval_boundary": "CC CO OC OO", "participation": "REQUIRED OPTIONAL CONDITIONAL",
    "multiplicity": "AT_MOST_ONE EXACTLY_ONE ALL_MATCHES", "deduplication": "NONE EVENT_KEY",
    "zero_denominator_policy": "NULL ERROR ZERO", "cardinality": "UU UN NU NN",
    "parameter_policy": "FIXED REQUIRED OVERRIDABLE",
}
_NUMERIC = frozenset(("INTEGER BIGINT SMALLINT TINYINT HUGEINT NUMBER REAL DOUBLE FLOAT DECIMAL "
                      "FLOAT32 FLOAT64 FLOAT4 FLOAT8 SERIAL BIGSERIAL MONEY NUMERIC INT UINT INT2 INT4 INT8 INT16 INT32 INT64 UINT8 UINT16 UINT32 UINT64").split())


def family(expr):
    name = (expr if isinstance(expr,str) else getattr(expr, "dtype", "")).upper().partition("(")[0].strip()
    if name in _NUMERIC or name.startswith(("DECIMAL", "DOUBLE ")):
        return "NUMERIC"
    if name in ("CHAR", "VARCHAR", "TEXT", "STRING","CHARACTER VARYING","LARGE_STRING","UTF8","BPCHAR","CHARACTER"):
        return "STRING"
    if name in ("BOOL", "BOOLEAN"):
        return "BOOL"
    if name.startswith(("DATE32","DATE64")):
        return "DATE"
    if name.startswith(("TIMESTAMP", "DATETIME")):
        return "TIMESTAMP"
    return name


def check(ok, message):
    if not ok:
        raise ValueError(message)


def typecheck(index, order):
    owners = {}
    domain_bindings = None
    for key in order:
        o = index[key]
        if isinstance(o,Evidence) and o.test=="ROW_DOMAIN":
            plan = json.loads(o.claim)
            a,b = index[plan["left"]],index[plan["right"]]
            check(isinstance(a,FieldRef) and isinstance(b,FieldRef) and a.owner==b.owner==o.root
                  and a.id!=b.id and set(o.anchors)=={a.id,b.id} and plan["op"] in ("<","<=",">",">=")
                  and plan["dtype"] in ("DATE","TIMESTAMP","DECIMAL(38,12)")
                  and o.support==(plan["support"],plan["support"]), "invalid row domain")
        if isinstance(o,Atom) and o.kind=="DOMAIN" and enabled("mb"):
            from ..verify.domains import DomainBindings, validated_rules
            if domain_bindings is None:
                domain_bindings = DomainBindings(index)
            check(o.dtype=="BOOL" and len(o.anchors)==1 and isinstance(index[o.anchors[0]],FieldRef),
                  "expected unary field domain")
            validated_rules(json.loads(o.value_json),index[o.anchors[0]],index,bindings=domain_bindings)
        if isinstance(o, DecisionSlot) and o.kind in POLICIES:
            check(set(o.domain) <= set(POLICIES[o.kind].split()) | {"OFF", "UNRESOLVED"}, "invalid policy domain")
        if isinstance(o, View) and o.kind=="GUARDED_SUBTYPE":
            if enabled("mc"):
                from ..verify.populations import native_guard
                query = index[o.q]
                check(query.op=="FILTER" and query.args[1]==o.guard,"guard scope mismatch")
                native_guard(index,o.guard,o.sources[0],query.args[0])
        if isinstance(o, View):
            owners[key] = owners.get(o.q, set()) | {key}
        if not isinstance(o, Expr):
            continue
        args = [index[i] for i in o.args]
        op = o.op
        if op in RELATIONS:
            check(o.dtype == "REL", "expected relation")
            if op == "SCAN":
                check(isinstance(args[0], SourceRef), "expected source")
                owners[key] = {args[0].id}
                continue
            inputs = args[1:3] if op == "JOIN" else args[:2] if op == "UNION_ALL" else args[:1]
            check(all(a.id in owners for a in inputs), "expected relational input")
            if op in ("TRANSPOSE","UNPIVOT"):
                check(isinstance(args[1],Atom) and args[1].kind=="PLAN","layout requires a fixed plan")
                if op=="TRANSPOSE":
                    plan = json.loads(args[1].value_json)
                    check(isinstance(plan,dict) and plan.get("kind")=="TRANSPOSE","invalid transpose plan")
                    for field,limits,offset in (("attributes",TRANSPOSE_ROWS,0),("keys",TRANSPOSE_COLUMNS,1)):
                        items = plan.get(field)
                        check(isinstance(items,list) and limits[0]<=len(items)+offset<=limits[1]
                              and all(isinstance(x,str) and x.strip() for x in items)
                              and len(set(items))==len(items),"invalid transpose coordinates")
            owners[key] = set().union(*(owners[a.id] for a in inputs))
        elif op == "COL":
            rel, field = args
            check(isinstance(field, FieldRef) and rel.id in owners
                  and field.dtype == o.dtype and field.unit == o.unit, "invalid column type")
            check(field.owner in owners[rel.id], "column owner mismatch")
        elif op in ("LIT", "PARAM"):
            check(isinstance(args[0], Atom) and family(args[0]) == family(o), "typed symbol required")
        elif op == "COUNT_ROWS":
            check(args[0].id in owners, "COUNT_ROWS requires a relation")
        if op in ("FILTER", "JOIN", "CASE", "AND", "OR", "NOT"):
            predicates = args[:1] if op == "CASE" else args[-1:] if op in ("FILTER", "JOIN") else args
            check(all(family(a) == "BOOL" for a in predicates), "expected Boolean predicate")
        if op in BOOLEANS:
            check(family(o) == "BOOL", "Boolean result required")
        if op in ("ADD", "SUB", "MUL", "DIV", "RATIO", "SUM", "AVG"):
            check(family(o) == "NUMERIC" and all(family(a) == "NUMERIC" for a in args), "numeric input required")
        if op in COMPARISONS or op in ("ADD", "SUB", "CASE", "RANGE_CONTAINS"):
            compared = [*args[1:], o] if op == "CASE" else args
            families = {family(a) for a in compared} - {"NULL"}
            check(len(families) <= 1, "incompatible types")
            units = {a.unit for a in compared if isinstance(a,Expr) and family(a) != "NULL"
                     and not (op not in ("ADD","SUB") and a.op in ("LIT","PARAM") and a.unit is None)}
            check(len(units) <= 1, "unit conflict")
        if op in ("ADD", "SUB", "ROUND", "SUM", "MIN", "MAX", "AVG"):
            check(o.unit == getattr(args[0], "unit", None), "unit not preserved")
        if op == "RATIO":
            for role, sid in o.slots:
                if role == "ratio_denominator":
                    check(index[sid].selected == o.args[1], "inconsistent denominator")
    return owners
