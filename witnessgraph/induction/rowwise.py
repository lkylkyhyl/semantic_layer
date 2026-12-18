"""Independent occurrence-level oracle for composed document programs.

This interpreter consumes the original relation edges, not SQL predicates,
compressed groups or the shared-scan plan. A missing implementation leaves
the composition unverified.
"""
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_EVEN, ROUND_HALF_UP, localcontext
from itertools import zip_longest
import json
import operator

from ..runtime.typecheck import family
from .lowering import relation_lineage, row_inputs

_BINARY = dict(EQ=operator.eq, NE=operator.ne, LT=operator.lt, LE=operator.le,
               GT=operator.gt, GE=operator.ge, ADD=operator.add, SUB=operator.sub, MUL=operator.mul)
_SCALE = Decimal("1e-12")


def _cast(value, dtype):
    if value is None:
        return None
    if dtype=="BOOL":
        if str(value).casefold() not in ("true","false","0","1"):
            raise NotImplementedError("unrecognized boolean")
        return str(value).casefold() in ("true","1")
    if dtype=="DECIMAL":
        return Decimal(str(value))
    if dtype=="BIGINT":
        return int(value)
    if dtype=="STRING":
        return str(value)
    if dtype=="DATE":
        return date.fromisoformat(str(value))
    if dtype=="TIMESTAMP":
        return datetime.fromisoformat(str(value))
    raise NotImplementedError("inexact reference conversion")


class RowReplay:
    def __init__(self, program, index, tables, policies):
        self.program = program
        self.index = index
        self.tables = tables
        self.policies = policies

    def literal(self, key):
        value = json.loads(self.index[key].value_json)
        if isinstance(value,dict) and "$decimal" in value:
            return Decimal(value["$decimal"])
        return value

    def scalar(self,key,row):
        if key in row:
            return row[key]
        expr = self.index[key]
        op, args = expr.op,expr.args
        null = self.policies.get((key,"null_policy"))
        if op=="COL":
            val = row[args[1]]
            dtype = family(self.index[args[1]])
            return _cast(val,"DECIMAL" if dtype=="NUMERIC" else dtype) if dtype in ("NUMERIC","BOOL") else val
        if op=="LIT":
            return self.literal(args[0])
        if op=="CASE":
            return self.scalar(args[1] if self.scalar(args[0],row) else args[2],row)
        a = self.scalar(args[0],row)
        if op=="REF":
            return a
        if op=="CAST":
            return _cast(a,self.literal(args[1]))
        if op=="ROUND":
            return a.quantize(Decimal(1).scaleb(-self.literal(args[1])["scale"]),rounding=ROUND_HALF_UP) if a is not None else None
        if op=="IS_NULL":
            return a is None
        if op=="IS_EMPTY":
            return None if a is None else len(a)==0
        if op=="NOT":
            return None if a is None else not a
        if op in ("DATE_PART","PERIOD_OF"):
            if a is None:
                return None
            part = self.literal(args[1])
            if op=="DATE_PART":
                return {"YEAR":a.year,"MONTH":a.month,"DAY":a.day,"DOY":a.timetuple().tm_yday,
                        "WEEK":a.isocalendar().week,"QUARTER":(a.month-1)//3+1,"HOUR":getattr(a,"hour",0)}[part]
            if part=="MONTH":
                return date(a.year,a.month,1)
            if part=="YEAR":
                return date(a.year,1,1)
            raise NotImplementedError("unverified calendar bucket")
        b = self.scalar(args[1],row)
        if op=="AND":
            return False if False in (a,b) else None if None in (a,b) else True
        if op=="OR":
            return True if True in (a,b) else None if None in (a,b) else False
        if op=="MEMBER_OF":
            if b is None:
                return True if null=="WILDCARD" else None
            if not b and self.policies.get((key,"empty_collection_policy"))=="WILDCARD":
                return True
            return None if a is None else a in b
        if op in ("DIV","RATIO") and b==0:
            return 0 if self.policies.get((key,"zero_denominator_policy"))=="ZERO" else None
        if a is None or b is None:
            return True if null=="WILDCARD" else None
        if op=="RANGE_CONTAINS":
            c = self.scalar(args[2],row)
            boundary = self.policies.get((key,"interval_boundary"),"CO")
            if c is None:
                return True if null=="WILDCARD" else None
            return (a>=b if boundary[0]=="C" else a>b) and (a<=c if boundary[1]=="C" else a<c)
        if op in ("RATIO","DIV"):
            with localcontext() as ctx:
                ctx.prec = 96
                return (Decimal(a)/Decimal(b)).quantize(_SCALE,rounding=ROUND_HALF_EVEN)
        if op in _BINARY:
            return _BINARY[op](a,b)
        raise NotImplementedError("unverified row operation "+op)

    def _accept(self,expr,row):
        val = self.scalar(expr.args[-1],row)
        return val is True or (val is None and self.policies.get((expr.id,"null_policy"))=="WILDCARD")

    def _join_keys(self, key, left, right):
        """Use positive conjunctive equalities only as a lossless candidate index."""
        expr = self.index[key]
        if expr.op=="AND":
            for arg in expr.args:
                yield from self._join_keys(arg,left,right)
        elif expr.op=="EQ" and self.policies.get((key,"null_policy"))!="WILDCARD":
            for a,b in (expr.args,expr.args[::-1]):
                if (row_inputs(a,self.index) <= left and row_inputs(b,self.index) <= right):
                    yield a,b
                    break

    def rows(self,key):
        expr = self.index[key]
        if expr.op=="SCAN":
            src, = expr.args
            for batch in self.tables[src].to_batches():
                yield from batch.to_pylist()
        elif expr.op=="FILTER":
            for row in self.rows(expr.args[0]):
                if self._accept(expr,row):
                    yield row
        elif expr.op=="JOIN":
            mode,left,right,test = expr.args
            mode = self.literal(mode)
            lscope = set(relation_lineage(left,self.index))
            rscope = set(relation_lineage(right,self.index))
            if lscope & rscope:
                raise NotImplementedError("self join requires distinct occurrence bindings")
            pairs = [] if self.policies.get((key,"null_policy"))=="WILDCARD" else list(
                self._join_keys(test,lscope,rscope))
            targets = defaultdict(list)
            for row in self.rows(right):
                targets[tuple(self.scalar(k,row) for _,k in pairs)].append(row)
            null_right = {col:None for r in rscope if self.index[r].op=="SCAN"
                          for col in self.tables[self.index[r].args[0]].column_names}
            for row in self.rows(left):
                found = False
                for target in targets.get(tuple(self.scalar(k,row) for k,_ in pairs),()):
                    joined = row | target
                    if self._accept(expr,joined):
                        found = True
                        if mode in ("SEMI","ANTI"):
                            break
                        yield joined
                if (mode=="SEMI" and found) or (mode=="ANTI" and not found):
                    yield row
                elif mode=="LEFT" and not found:
                    yield row | null_right
        else:
            raise NotImplementedError("unverified intermediate "+expr.op)

    def inputs(self,relation):
        for row in self.rows(relation):
            guard = self.program.view.guard
            if not guard or self.scalar(guard,row) is True:
                yield row

    def occurrences(self,key):
        """Visible occurrence IDs, in left-to-right nested-loop order."""
        expr = self.index[key]
        if expr.op=="SCAN":
            yield self.tables[expr.args[0]].column_names[-1]
        elif expr.op=="FILTER":
            yield from self.occurrences(expr.args[0])
        elif expr.op=="JOIN":
            yield from self.occurrences(expr.args[1])
            if self.literal(expr.args[0]) not in ("SEMI","ANTI"):
                yield from self.occurrences(expr.args[2])
        else:
            raise NotImplementedError("unverified occurrence mapping")

    def verify_pairs(self,key,columns,reader):
        def actual():
            for batch in reader:
                yield from zip(*(col.to_pylist() for col in batch.columns),strict=True)
        expected = (tuple(row[col] for col in columns) for row in self.rows(key))
        with localcontext() as ctx:
            ctx.prec = 96
            return all(a==b for a,b in zip_longest(actual(),expected))

    def _update(self,expr,state,row):
        op,args = expr.op,expr.args
        if op=="COUNT_ROWS":
            return (state or 0)+1
        value = self.scalar(args[0],row)
        if value is None:
            return state
        if op=="COUNT":
            return (state or 0)+1
        if op=="COUNT_DISTINCT":
            if state is None:
                state=set()
            state.add(value)
            return state
        if op=="SUM":
            return (state or 0)+value
        if op=="AVG":
            total,n = state or (0,0)
            return total+value,n+1
        if op in ("MIN","MAX"):
            return value if state is None else (min if op=="MIN" else max)(state,value)
        if op in ("ARG_MIN","ARG_MAX"):
            order = self.scalar(args[1],row)
            if order is not None and (state is None or (order<state[0] if op=="ARG_MIN" else order>state[0])):
                return order,value
            return state
        raise NotImplementedError("unverified reduction")

    def _finish(self,key,state):
        op = self.index[key].op
        if op=="COUNT_DISTINCT":
            return len(state or ())
        if op.startswith("COUNT"):
            return state or 0
        if op=="AVG" and state:
            return (Decimal(state[0])/state[1]).quantize(_SCALE,rounding=ROUND_HALF_EVEN)
        if op in ("ARG_MIN","ARG_MAX") and state:
            return state[1]
        return state

    def _aggregate(self,keys,outputs):
        scopes = self.program.aggregate_inputs
        inputs,states,domains = defaultdict(list),defaultdict(dict),defaultdict(set)
        for k,scope in scopes.items():
            inputs[scope.relation].append(k)
        for relation,metrics in inputs.items():
            base = scopes[metrics[0]].base
            domain = domains[base]
            for row in self.inputs(relation):
                grain = tuple(self.scalar(k,row) for k in keys)
                domain.add(grain)
                state = states[grain]
                for k in metrics:
                    state[k] = self._update(self.index[k],state.get(k),row)
        if not keys:
            states[()]
        else:
            if self.program.result.op=="GROUP_BY":
                driver = self.program.result.args[0]
                if driver in domains and driver not in inputs:
                    for row in self.inputs(driver):
                        grain = tuple(self.scalar(k,row) for k in keys)
                        domains[driver].add(grain)
                        states[grain]
            if any(domain!=states.keys() for domain in domains.values()):
                raise NotImplementedError("unaligned grouping domains")
        expected = {}
        for grain,state in states.items():
            row = dict(zip(keys,grain)) | {k:self._finish(k,state.get(k)) for k in scopes}
            expected[grain] = tuple(self.scalar(k,row) for k in outputs)
        return expected

    def verify(self,values,keys,outputs):
        """Compare the entire result, with keys and duplicate multiplicities."""
        with localcontext() as ctx:
            ctx.prec = 96
            rows = zip(*(c.to_pylist() for c in values.columns), strict=True)
            result = self.program.result
            if self.program.aggregate_inputs:
                expected = self._aggregate(keys,outputs)
                if result.op=="WINDOW":
                    reference = Counter(expected[tuple(self.scalar(k,r) for k in keys)]
                                        for r in self.inputs(result.args[0]))
                    return Counter(rows)==reference
                actual = {r[:len(keys)]:r[len(keys):] for r in rows}
                return len(actual)==len(values) and expected==actual
            if result.op=="JOIN":
                return values[0][0].as_py()==sum(1 for _ in self.inputs(result.id))
            relation = result.args[0] if result.op in ("PROJECT","FILTER") else self.program.view.q
            if result.op=="FILTER":
                outputs = [result.args[1]]
            reference = Counter(tuple(self.scalar(k,r) for k in outputs) for r in self.inputs(relation))
            return Counter(rows)==reference
