"""Exact replay of supported document expressions against authorized Arrow columns."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
import json
import math

import duckdb
import pyarrow as pa

from ..ir import Expr
from ..runtime.typecheck import family
from ..sql import bindings
from ..verify.dispatch import adaptive_witness_verify
from ..verify.indexes import qi
from .lowering import relation_lineage, row_inputs
from .reconcile import sensitivity, verified
from .rowwise import RowReplay

_BINARY = {"EQ":"=","NE":"<>","LT":"<","LE":"<=","GT":">","GE":">=",
           "AND":"AND","OR":"OR","ADD":"+","SUB":"-","MUL":"*"}
_AGG = {"COUNT","SUM","MIN","MAX","AVG"}


@dataclass(slots=True)
class Observation:
    status: str
    rows: int
    values: object = None
    reason: str = ""
    boundaries: tuple = ()
    rowwise_verified: bool = False


def _literal(value):
    if isinstance(value,dict) and set(value)=={"$decimal"}:
        from decimal import Decimal
        return str(Decimal(value["$decimal"]))
    if isinstance(value,(float,int,bool)) and math.isfinite(value):
        return str(value)
    if value is None:
        return "NULL"
    if isinstance(value,str):
        return "'"+value.replace("'","''")+"'"
    raise ValueError("unsupported typed literal")


def _divide(numerator, denominator):
    # DuckDB "/" always goes through DOUBLE, even for fixed-point operands.
    # Use the replay DECIMAL(38,12) scale and only round the final quotient.
    with localcontext() as ctx:
        ctx.prec = 96
        quotient = Decimal(numerator) / Decimal(denominator)
        return quotient.quantize(Decimal("1e-12"), rounding=ROUND_HALF_EVEN)


def _on_null(sql, args, policy):
    if policy not in ("ERROR","WILDCARD"):
        return sql
    test = " OR ".join(f"({arg}) IS NULL" for arg in args)
    action = "error('null operand')" if policy=="ERROR" else "TRUE"
    return f"(CASE WHEN {test} THEN {action} ELSE {sql} END)"


def _scalar(obj, objects, policies, resolved=None):
    if resolved and obj.id in resolved:
        return resolved[obj.id]
    def scalar(key):
        return _scalar(objects[key],objects,policies,resolved)
    def choice(role):
        return policies.get((obj.id,role))
    op = obj.op
    if op=="COL":
        field = objects[obj.args[1]]
        col = qi(field.id)
        if family(field)=="NUMERIC":
            return f"cast({col} AS DECIMAL(38,12))"
        if family(field)=="BOOL":
            return f"cast({col} AS BOOLEAN)"
        return col
    if op=="COUNT_ROWS":
        return "count(*)"
    if op=="LIT":
        return _literal(json.loads(objects[obj.args[0]].value_json))
    if op=="CAST":
        target = json.loads(objects[obj.args[1]].value_json)
        sqltype = {"BOOL":"BOOLEAN","DECIMAL":"DECIMAL(38,12)","STRING":"VARCHAR",
                   "BIGINT":"BIGINT","DATE":"DATE","TIMESTAMP":"TIMESTAMP","DOUBLE":"DOUBLE"}[target]
        return f"cast({scalar(obj.args[0])} AS {sqltype})"
    if op=="PARAM":
        raise NotImplementedError("parameter required")
    if op=="ROUND":
        plan = json.loads(objects[obj.args[1]].value_json)
        if plan["mode"]!="nearest" or not 0<=int(plan["scale"])<=12:
            raise NotImplementedError("unverified rounding mode")
        return f'round({scalar(obj.args[0])},{int(plan["scale"])})'
    if op in ("DATE_PART","PERIOD_OF"):
        part = json.loads(objects[obj.args[1]].value_json)
        clock = json.loads(objects[obj.args[2]].value_json)
        if clock != {"calendar":"civil","timezone":"source"}:
            raise NotImplementedError("unverified clock")
        value = scalar(obj.args[0])
        if op=="DATE_PART":
            return f"date_part('{part}',{value})"
        period = "day" if part=="DOY" else part
        return f"cast(date_trunc('{period}',{value}) AS {obj.dtype})"
    args = [scalar(k) for k in obj.args]
    if op=="RANGE_CONTAINS":
        # Compare both variants below without declaring either to be the true interpretation.
        bound = choice("interval_boundary") or "CO"
        a,b,c = args
        sql = f"({a} {'>=' if bound[0]=='C' else '>'} {b} AND {a} {'<=' if bound[1]=='C' else '<'} {c})"
        return _on_null(sql,args,choice("null_policy"))
    if op in _BINARY:
        comparison = f"({args[0]} {_BINARY[op]} {args[1]})"
        return _on_null(comparison,args,choice("null_policy"))
    if op in ("RATIO","DIV"):
        value = f"wg_div(cast({args[0]} as varchar),cast(nullif({args[1]},0) as varchar))"
        if choice("zero_denominator_policy")=="ZERO":
            return f"(CASE WHEN {args[1]}=0 THEN 0 ELSE {value} END)"
        if choice("zero_denominator_policy")=="ERROR":
            return f"(CASE WHEN {args[1]}=0 THEN error('zero divisor') ELSE {value} END)"
        return value
    if op in _AGG:
        return f"{op}({args[0]})"
    if op in ("ARG_MIN","ARG_MAX"):
        return f"{op}({args[0]},{args[1]})"
    if op=="COUNT_DISTINCT":
        return f"count(DISTINCT {args[0]})"
    if op=="CASE":
        return f"(CASE WHEN {args[0]} THEN {args[1]} ELSE {args[2]} END)"
    if op=="MEMBER_OF":
        terms = [f"list_contains({args[1]}, {args[0]})"]
        if choice("null_policy")=="WILDCARD":
            terms.append(f"{args[1]} IS NULL")
        if choice("empty_collection_policy")=="WILDCARD":
            terms.append(f"length({args[1]})=0")
        sql = "("+" OR ".join(terms)+")"
        if choice("empty_collection_policy")=="ERROR":
            sql = f"(CASE WHEN length({args[1]})=0 THEN error('empty collection') ELSE {sql} END)"
        return _on_null(sql,args,"ERROR") if choice("null_policy")=="ERROR" else sql
    if op=="IS_EMPTY":
        if choice("empty_collection_policy")=="ERROR":
            return f"(CASE WHEN length({args[0]})=0 THEN error('empty collection') ELSE length({args[0]})=0 END)"
        return f"(length({args[0]}) = 0)"
    if op=="IS_NULL":
        return _on_null(f"({args[0]} IS NULL)",args,choice("null_policy"))
    if op=="NOT":
        return f"(NOT {args[0]})"
    if op=="REF":
        return args[0]
    raise NotImplementedError("relational expression")


def _rows(relation, fields):
    """Distinct physical IDs keep even identically named join columns unambiguous."""
    cols = tuple(f.name for f in fields) or relation.columns[:1]
    data = pa.concat_tables([m.scan(cols) for m in relation.members],promote_options="permissive")
    return data.rename_columns([f.id for f in fields] or [relation.id])


def _probe(con,sql):
    v = adaptive_witness_verify("REPLAY",con,sql)
    if v.status!="PASS":
        raise ValueError("inconclusive expression verification")
    return v.result


def _condition(obj, scalar, policies):
    predicate = scalar(obj.args[-1])
    return _on_null(predicate,[predicate],policies.get((obj.id,"null_policy")))


def _aggregate_query(program, index, policies, relation, outputs, keys):
    """Build one GROUP BY per independent input, then align the results.

    A common scan is safe even for different predicates because the predicate
    belongs to the aggregate call. A grouping key has to be bound on *each*
    input. Equal column names in unrelated relations are not a binding.
    """
    def scalar(key):
        return _scalar(index[key],index,policies)
    scopes = program.aggregate_inputs
    grouped = {}
    names = {k:f"m{i}" for i,k in enumerate(scopes)}
    dimensions = {k:f"d{i}" for i,k in enumerate(keys)}
    for key,scope in scopes.items():
        if scope.grain!=keys or index[scope.base].op=="GROUP_BY":
            raise NotImplementedError("unaligned grouping grain")
        grouped.setdefault(scope.base,[]).append(key)
    driver = program.result.args[0] if program.result.op in ("GROUP_BY","PROJECT") else None
    if driver and not any(driver in (s.relation,s.base) for s in scopes.values()):
        raise NotImplementedError("grouping input outside aggregate scopes")
    joins = []
    for i,(base,metrics) in enumerate(grouped.items()):
        lineage = set(relation_lineage(base,index))
        if any(not row_inputs(k,index) <= lineage for k in (*keys, *([program.view.guard] if program.view.guard else []))):
            raise NotImplementedError("unaligned grouping keys or guard")
        terms = [f"{scalar(k)} AS {name}" for k,name in dimensions.items()]
        domains = []
        for key in metrics:
            scope,expr = scopes[key],index[key]
            predicates = [_condition(index[f],scalar,policies) for f in scope.filters]
            domains.append(" AND ".join(predicates) or "TRUE")
            filt = " FILTER (WHERE "+" AND ".join(predicates)+")" if predicates else ""
            if expr.op=="AVG":
                x = scalar(expr.args[0])
                sql = f"wg_div(cast(sum({x}){filt} as varchar),cast(nullif(count({x}){filt},0) as varchar))"
            else:
                sql = scalar(key)+filt
            terms.append(f"{sql} AS {names[key]}")
        conditions = [scalar(program.view.guard)] if program.view.guard else []
        if keys and driver!=base and "TRUE" not in domains:
            # Do not invent a group for which no input row survives.
            conditions.append("("+" OR ".join(domains)+")")
        where = " WHERE "+" AND ".join(conditions) if conditions else ""
        by = " GROUP BY "+",".join(dimensions.values()) if keys else ""
        sql = f"SELECT {','.join(terms)} FROM {relation(base)}{where}{by}"
        if i:
            if keys:
                on = " AND ".join(f"a0.{d} IS NOT DISTINCT FROM a{i}.{d}" for d in dimensions.values())
                joins.append(f"JOIN ({sql}) a{i} ON {on}")
            else:
                joins.append(f"CROSS JOIN ({sql}) a{i}")
        else:
            joins.append(f"({sql}) a0")
    resolved = names | {k:f"a0.{d}" for k,d in dimensions.items()}
    values = [_scalar(index[k],index,policies,resolved) for k in outputs]
    # Keep the keys for differential verification, even when they are not outputs.
    columns = [*(resolved[k] for k in keys),*values]
    order = " ORDER BY "+",".join(resolved[k] for k in keys) if keys else ""
    return f"SELECT {','.join(columns)} FROM {' '.join(joins)}{order}"


def _observe(con, program, index, sources, policies, tables):
    def scalar(key):
        return _scalar(index[key],index,policies)

    def relation(key):
        o = index[key]
        if o.op=="SCAN":
            return sources[o.args[0]]
        if o.op=="FILTER":
            return f"(SELECT * FROM {relation(o.args[0])} WHERE {_condition(o,scalar,policies)})"
        if o.op=="JOIN":
            mode,left,right,test = o.args
            mode = json.loads(index[mode].value_json)
            return f"({relation(left)} {mode} JOIN {relation(right)} ON {_condition(o,scalar,policies)})"
        if o.op=="UNNEST":
            if policies.get((key,"empty_collection_policy")) in ("WILDCARD","ERROR"):
                raise NotImplementedError("unsupported UNNEST policy")
            return f"(SELECT *, unnest({scalar(o.args[1])}) AS item FROM {relation(o.args[0])})"
        raise NotImplementedError("unverified intermediate relation")

    result = program.result
    outputs,keys = [result.id],program.view.g
    by,group,where = "","",""
    if result.op in ("GROUP_BY","PROJECT","WINDOW"):
        source = relation(result.args[0])
        outputs = [k for _,k in json.loads(index[result.args[-1]].value_json)]
        values = [scalar(k) for k in outputs]
        if result.op!="PROJECT":
            keys = tuple(json.loads(index[result.args[1]].value_json))
            by = ",".join(scalar(k) for k in keys)
            if result.op=="GROUP_BY" and by:
                group = " GROUP BY "+by+" ORDER BY "+by
            if result.op=="WINDOW":
                if any(scope.relation!=result.args[0] for scope in program.aggregate_inputs.values()):
                    raise NotImplementedError("unaligned window inputs")
                spec = json.loads(index[result.args[2]].value_json)
                if spec["order"] or (spec["lower"],spec["upper"])!=("UNBOUNDED_PRECEDING","UNBOUNDED_FOLLOWING"):
                    raise NotImplementedError("unverified ordering")
                frame = f"PARTITION BY {by}" if by else ""
                values = [f"{x} OVER ({frame})" for x in values]
        sql = ", ".join(values)
    elif result.op=="FILTER":
        source,sql = relation(result.args[0]),_condition(result,scalar,policies)
    elif result.dtype=="REL":
        source,sql = relation(result.id),"count(*)"
    else:
        source,sql = relation(program.view.q),scalar(result.id)
    if program.view.guard:
        where = " WHERE "+scalar(program.view.guard)
    boundaries = []
    for expr in program.objects:
        if not isinstance(expr,Expr):
            continue
        if expr.op in ("ARG_MIN","ARG_MAX"):
            arg_source = relation(program.aggregate_inputs[expr.id].relation)
            key = scalar(expr.args[1])
            part = "PARTITION BY "+by if by else ""
            extremum = "min" if expr.op=="ARG_MIN" else "max"
            check = (f"SELECT 1 FROM {arg_source}{where} QUALIFY {key}={extremum}({key}) OVER ({part}) AND "
                     f"count(*) OVER (PARTITION BY {by+',' if by else ''}{key})>1 LIMIT 1")
            if len(_probe(con,check)):
                raise ValueError("unverified tie policy")
        if expr.op=="RANGE_CONTAINS" and (expr.id,"interval_boundary") not in policies:
            if len(sources)!=1 or result.op=="UNNEST":
                continue
            a = scalar(expr.id)
            b = _scalar(expr,index,policies|{(expr.id,"interval_boundary"):"CC"})
            stats = _probe(con,f"SELECT count(*), count(*) FILTER (WHERE ({a} IS TRUE) <> ({b} IS TRUE)) "
                           f"FROM {next(iter(sources.values()))}")
            count,changed = (col[0].as_py() for col in stats.columns)
            if count:
                boundaries.append(dict(expr=expr.id,Sens_match=changed/count,changed=changed,observations=count))
    grouped = bool(program.aggregate_inputs and result.op!="WINDOW")
    if grouped:
        query = _aggregate_query(program,index,policies,relation,outputs,keys)
        values = _probe(con,query)
    else:
        values = _probe(con,f"SELECT {sql} FROM {source}{where}{group}")
    composed = bool(program.aggregate_inputs or any(isinstance(e,Expr) and e.op=="JOIN"
                                                    for e in program.objects))
    if composed:
        oracle = RowReplay(program,index,tables,policies)
        for expr in program.objects:
            if not isinstance(expr,Expr) or expr.op!="JOIN":
                continue
            columns = list(oracle.occurrences(expr.id))
            if len(set(columns))!=len(columns):
                raise NotImplementedError("self join needs distinct occurrence aliases")
            projection = ",".join(map(qi,columns))
            # Compare the entire joined bag, including duplicate matches. Equal
            # counts or equal sums alone can mask a wrong second-hop binding.
            pairs = f"SELECT {projection} FROM {relation(expr.id)} ORDER BY {projection}"
            with con.sql(pairs).to_arrow_reader() as reader:
                if not oracle.verify_pairs(expr.id,columns,reader):
                    raise ValueError("row-wise join occurrences disagree")
        if not oracle.verify(values,keys,outputs):
            raise ValueError("row-wise replay disagrees with compiled result")
    if grouped:
        values = values.select(list(range(len(keys),values.num_columns)))
    if result.dtype=="REL" and sql=="count(*)" and result.op!="PROJECT":
        return Observation("OBSERVED",values.column(0)[0].as_py(),boundaries=tuple(boundaries),
                           rowwise_verified=composed)
    column = values.column(0) if values.num_columns==1 else None
    return Observation("OBSERVED",len(values),column,boundaries=tuple(boundaries),rowwise_verified=composed)


def replay(program, relations, physical, choices=None):
    """A successful replay tests behavior, never the truth of a business interpretation."""
    def observe():
        index = {o.id:o for o in program.objects}
        fields = {o.args[1]:physical[o.args[1]] for o in program.objects if isinstance(o,Expr) and o.op=="COL"}
        index.update(fields)
        policies = {(expr,k):c.domain[0] for expr,roles in program.controls.items()
                    for k,c in roles.items() if len(c.domain)==1}
        policies.update(choices or {})
        for (key,role),value in policies.items():
            if ((role=="multiplicity" and value!="ALL_MATCHES") or
                    (role=="deduplication" and value!="NONE") or
                    (role=="multi_match_reducer" and value!="KEEP_BAG"
                     and not (index[key].op in ("GROUP_BY","PROJECT") and value in program.aggregate_inputs))):
                return Observation("UNOBSERVABLE",0,reason=f"unverified {role}={value}")
        if any(isinstance(o,Expr) and o.op=="PARAM" for o in program.objects):
            return Observation("UNOBSERVABLE",0,reason="parameter required")
        tables = {f"src{i}":_rows(relations[s],[f for f in fields.values() if f.owner==s])
                  for i,s in enumerate(program.view.sources)}
        if any(isinstance(o,Expr) and o.op=="JOIN" for o in program.objects):
            tables = {name:t.append_column("__pos_"+name,pa.array(range(len(t)),type=pa.int64()))
                      for name,t in tables.items()}
        if not all(t.num_rows for t in tables.values()):
            return Observation("UNOBSERVABLE",0,reason="empty input")
        with duckdb.connect(config={"threads":1,"enable_external_access":False}) as con:
            con.create_function("wg_div",_divide,["VARCHAR","VARCHAR"],duckdb.decimal_type(38,12))
            with bindings(con,**tables) as names:
                try:
                    return _observe(con,program,index,dict(zip(program.view.sources,names)),policies,
                                    dict(zip(program.view.sources,tables.values())))
                except (NotImplementedError,KeyError,AttributeError,duckdb.BinderException) as exc:
                    return Observation("UNOBSERVABLE",0,reason=str(exc)[:100])
                except duckdb.Error as exc:
                    raise ValueError("physical expression verification failed") from exc
    return verified("expression:"+program.signature,observe)


def compare_definitions(programs, observations, conflicts):
    out = {}
    for concept, alternatives in conflicts.items():
        ids = [a[0] for a in alternatives.values()]
        base = ids[0]
        for other in ids[1:]:
            a,b = (programs[i] for i in (base,other))
            x,y = (observations[i].values for i in (base,other))
            if (a.view.sources!=b.view.sources or a.view.g!=b.view.g or a.result.unit!=b.result.unit
                    or x is None or y is None or len(x)!=len(y) or x.null_count or y.null_count):
                continue
            numeric = all(pa.types.is_integer(v.type) or pa.types.is_floating(v.type) or
                          pa.types.is_decimal(v.type) for v in (x,y))
            out[concept,other] = verified("sensitivity",lambda:sensitivity(
                x.to_pylist(),y.to_pylist(),numeric=numeric,units=(a.result.unit,b.result.unit)))
    return out
