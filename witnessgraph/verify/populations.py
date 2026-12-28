"""Typed source predicates. A population contains only rows for which SQL returns TRUE."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import json
import re

import duckdb

from ..config import MAX_AST_NODES
from ..ir import Atom, EvidenceState, Expr, FieldRef
from ..runtime.typecheck import family

_OPS = {"EQ":"=", "NE":"<>", "LT":"<", "LE":"<=", "GT":">", "GE":">="}
_NULL = {"IS_NULL","IS_NOT_NULL"}


def _scalar(dtype, value):
    if value is None:
        return None
    kind = family(dtype)
    if kind=="NUMERIC":
        if not re.fullmatch(r"[+-]?[0-9]{1,20}(?:\.[0-9]{1,12})?",str(value)):
            raise ValueError("invalid numeric guard")
        return Decimal(str(value))
    if kind=="BOOL":
        if str(value).lower() not in {"true","false","0","1"}:
            raise ValueError("invalid Boolean guard")
        return str(value).lower() in {"true","1"}
    if kind=="DATE":
        return date.fromisoformat(str(value))
    if not isinstance(value,str) or "\0" in value:
        raise ValueError("invalid lexical guard")
    return value


def distinct_literals(field, values):
    """Do not split a lexical vocabulary into aliases of one typed value."""
    try:
        return len({_scalar(field.dtype,x) for x in values})==len(values)
    except (TypeError,ValueError):
        return False


@dataclass(frozen=True,slots=True)
class Term:
    field: FieldRef
    op: str
    values: tuple = ()

    def __post_init__(self):
        if (not isinstance(self.field,FieldRef) or not isinstance(self.values,tuple)
                or self.op not in _OPS.keys() | _NULL | {"IN"}):
            raise ValueError("invalid guard term")
        size = len(self.values)
        if not (2<=size<=16 if self.op=="IN" else size==int(self.op not in _NULL)):
            raise ValueError("invalid guard arity")
        if self.op in {"LT","LE","GT","GE"} and family(self.field) not in {"NUMERIC","DATE"}:
            raise ValueError("unordered guard type")
        if any(type(v) not in (str,int,bool) for v in self.values):
            raise ValueError("untyped guard value")
        typed = {_scalar(self.field.dtype,v) for v in self.values}
        if None in typed or len(typed)!=size:
            raise ValueError("null or repeated guard literal")

    def evaluate(self, value):
        if self.op in _NULL:
            return (value is None)==(self.op=="IS_NULL")
        if value is None:
            return None
        x = _scalar(self.field.dtype,value)
        vals = tuple(_scalar(self.field.dtype,v) for v in self.values)
        if self.op=="IN":
            return x in vals
        y, = vals
        return {"EQ":x==y,"NE":x!=y,"LT":x<y,"LE":x<=y,"GT":x>y,"GE":x>=y}[self.op]

    def sql(self, reference):
        def literal(v):
            if isinstance(v,bool):
                return "TRUE" if v else "FALSE"
            return "'"+v.replace("'","''")+"'" if isinstance(v,str) else str(v)
        ref = reference(self.field)
        if self.op in _NULL:
            return ref+" "+self.op.replace("_"," ")
        if family(self.field)=="NUMERIC":
            ref = "CAST("+ref+" AS DECIMAL(38,12))"
        elif family(self.field) in {"DATE","BOOL"}:
            ref = "CAST("+ref+" AS "+family(self.field)+")"
        if self.op=="IN":
            return ref+" IN ("+", ".join(map(literal,self.values))+")"
        return ref+" "+_OPS[self.op]+" "+literal(self.values[0])


@dataclass(frozen=True,slots=True)
class Guard:
    terms: tuple[Term,...]

    def __post_init__(self):
        if (not isinstance(self.terms,tuple) or not 1<=len(self.terms)<=4
                or not all(isinstance(t,Term) for t in self.terms)
                or len({t.field.owner for t in self.terms})!=1
                or sum(len(t.values) for t in self.terms)>16):
            raise ValueError("unbounded or cross-source guard")
        # Each literal costs a LIT and a comparison. Membership adds OR nodes.
        size = len(self.terms)-1+sum(3*max(len(t.values),1) for t in self.terms)
        if size>MAX_AST_NODES:
            raise ValueError("guard exceeds native AST limit")

    def evaluate(self, row):
        values = [t.evaluate(row[t.field.name]) for t in self.terms]
        return False if False in values else None if None in values else True

    def sql(self, reference):
        return " AND ".join(t.sql(reference) for t in self.terms)

    def emit(self, programs, rel):
        """Use only existing typed IR nodes. IN is a finite disjunction of equalities."""
        def pair(op,items):
            result = items[0]
            for other in items[1:]:
                result = programs.expr(op,(result,other),"BOOL")
            return result
        if any(rel.fields.get(t.field.name)!=t.field for t in self.terms):
            raise ValueError("guard field outside scan")
        clauses = []
        anchor = None
        for t in self.terms:
            col = programs.col(rel,t.field.name)
            if t.op in _NULL:
                node = programs.expr("IS_NULL",(col,),"BOOL")
                clauses.append(programs.expr("NOT",(node,),"BOOL") if t.op=="IS_NOT_NULL" else node)
                continue
            choices = []
            for value in t.values:
                atom = programs.atom(rel,value,t.field.dtype,"LIT",t.field.id)
                lit = programs.expr("LIT",(atom,),t.field.dtype)
                if len(self.terms)==1 and t.op=="EQ":
                    anchor = atom
                choices.append(programs.expr("EQ" if t.op=="IN" else t.op,(col,lit),"BOOL"))
            clauses.append(pair("OR",choices))
        return pair("AND",clauses),anchor


def native_guard(index, key, source, scan):
    """Reject disjunctions other than membership and all foreign or unanchored inputs."""
    def flatten(node,op,limit):
        todo = [node]
        result = []
        while todo:
            e = index[todo.pop()]
            if not isinstance(e,Expr) or family(e)!="BOOL" or e.slots:
                raise ValueError("invalid guard node")
            if e.op==op:
                todo.extend(reversed(e.args))
                if len(todo)+len(result)>limit:
                    raise ValueError("oversized guard")
            else:
                result.append(e)
        return result

    def atomic(e):
        op = e.op
        if op=="NOT":
            e = index[e.args[0]]
            if not isinstance(e,Expr) or e.op!="IS_NULL" or e.slots:
                raise ValueError("guard negation requires IS NULL")
            op = "IS_NOT_NULL"
        if op not in _OPS and op not in _NULL:
            raise ValueError("unsupported guard expression")
        col = index[e.args[0]]
        if not isinstance(col,Expr) or col.op!="COL" or col.args[0]!=scan or col.slots:
            raise ValueError("guard source mismatch")
        field = index[col.args[1]]
        if not isinstance(field,FieldRef) or field.owner!=source or field.dtype!=col.dtype:
            raise ValueError("guard field mismatch")
        if op in _NULL:
            return Term(field,op)
        lit = index[e.args[1]]
        if not isinstance(lit,Expr) or lit.op!="LIT" or lit.dtype!=field.dtype or lit.slots:
            raise ValueError("invalid guard operand")
        atom = index[lit.args[0]]
        if (not isinstance(atom,Atom) or atom.kind!="LIT" or atom.dtype!=field.dtype
                or atom.anchors!=(field.id,)):
            raise ValueError("unbound guard literal")
        return Term(field,op,(json.loads(atom.value_json),))

    terms = []
    for e in flatten(key,"AND",4):
        if e.op!="OR":
            terms.append(atomic(e))
            continue
        items = [atomic(item) for item in flatten(e.id,"OR",16)]
        if any(t.op!="EQ" or t.field!=items[0].field for t in items):
            raise ValueError("not a single-column membership")
        terms.append(Term(items[0].field,"IN",tuple(t.values[0] for t in items)))
    return Guard(tuple(terms))


def population(index, view):
    """Bind a nonempty branch to its original predicate, subject, ordered key and payload."""
    facts = [index[k] for k in view.evidence if index[k].test=="GUARD_POPULATION"]
    if not facts:
        return
    ev, = facts
    clause = native_guard(index,view.guard,view.sources[0],index[view.q].args[0])
    fact = json.loads(ev.claim)
    n = fact["count"]
    field = index[fact["field"]]
    if not isinstance(field,FieldRef) or field.owner!=view.sources[0]:
        raise ValueError("foreign discriminator")
    head = Term(field,"EQ",(fact["value"],))
    if fact.get("definition"):
        ddl = index[fact["declaration"]]
        schema = json.loads(ddl.claim)
        physical = index[fact["physical"]]
        if (ddl.test!="DDL" or ddl.state!=EvidenceState.DECLARED
                or fact["definition"] not in schema["checks"] or physical.kind!="physical"
                or ddl.id not in physical.evidence or physical.q!=index[view.q].args[0]):
            raise ValueError("unknown guard definition")
        fields = {f.raw:f for f in (field,*(t.field for t in clause.terms))}
        for col in schema["columns"]:
            matches = [f for raw,f in fields.items() if raw.casefold()==col.casefold()]
            if col not in fields and len(matches)==1:
                fields[col] = matches[0]
        if definition(fact["definition"],fields)!=(head,clause):
            raise ValueError("guard definition changed")
    elif clause!=Guard((head,)):
        raise ValueError("unsupported guard alternative")
    if (ev.state not in (EvidenceState.VERIFIED_INSTANCE,EvidenceState.SUPPORTED)
            or ev.root!=view.sources[0] or set(ev.anchors)!={field.id,*(t.field.id for t in clause.terms)}
            or not ev.support or not 0<n==ev.support[0]<=ev.support[1]
            or fact["predicate"]!=view.guard or fact["subject"]!=dict(view.roles)["src"]
            or fact["keys"]!=list(view.k)
            or fact["payload"]!=[list(r) for r in view.roles if r[0]!="src"]):
        raise ValueError("guard population mismatch")
    return clause,n


def shared_identity(index, view, layout, explanation):
    """Bind a shared subject to its selected PK reference, support and independent anchors."""
    if (view.guard or len(view.sources)!=2 or not explanation or explanation.kind!="identity_explanation"
            or explanation.selected not in ("VERTICAL_PARTITION","OPTIONAL_EXTENSION")):
        return False
    proofs = [index[k] for k in layout.evidence if index[k].test in ("SHARED_DESCRIPTION","ROLE_SPECIALIZATION")]
    if len(proofs)!=1:
        return False
    proof, = proofs
    if (proof.id not in explanation.evidence or not proof.support
            or proof.state not in (EvidenceState.SUPPORTED,EvidenceState.VERIFIED_INSTANCE)):
        return False
    n,total = proof.support
    if not 0<n<=total or (n==total)!=(explanation.selected=="VERTICAL_PARTITION"):
        return False
    child,parent = view.sources
    fact = json.loads(proof.claim)
    if (fact["child"],fact["parent"])!=(child,parent):
        return False
    columns = fact["columns"]
    if not any(index[k].test=="DDL_FK" and index[k].state==EvidenceState.DECLARED
               and (fk:=json.loads(index[k].claim))[0]==child and fk[1][:2]==[parent,columns]
               for k in view.evidence):
        return False
    if proof.test=="ROLE_SPECIALIZATION":
        return n==total and fact["basis"]=="referenced participant"
    if len(columns)!=1 or len(fact["labels"])!=2 or n<3:
        return False
    labels = [index[k] for k in fact["labels"]]
    return (set(proof.anchors)=={child,parent,*fact["labels"]}
            and all(isinstance(f,FieldRef) and f.owner==owner and f.name!=key
                    for f,owner,key in zip(labels,view.sources,columns[0],strict=True)))


def definition(text, fields):
    """Read a whole CHECK of the form (role = literal) = (typed conjunction)."""
    from ..evidence.sql_tokens import _balanced, _id, _tokens
    def literal(parts):
        raw = "".join(parts)
        if len(parts)==1 and re.fullmatch(r"'(?:[^']|'')*'",raw):
            return raw[1:-1].replace("''","'")
        if (len(parts)==1 or len(parts)==2 and parts[0]=="-") and re.fullmatch(r"-?[0-9]{1,18}",raw):
            return int(raw)
        raise ValueError("unsupported guard value")

    def term(parts):
        field = fields[_id(parts[0])]
        op = parts[1].upper()
        if op=="IS" and [p.upper() for p in parts[2:]] in (["NULL"],["NOT","NULL"]):
            return Term(field,"IS_NULL" if len(parts)==3 else "IS_NOT_NULL")
        if op=="IN":
            vals,end = _balanced(parts,2)
            if end!=len(parts):
                raise ValueError("trailing membership tokens")
            groups = [[]]
            for v in vals:
                if v==",":
                    groups.append([])
                else:
                    groups[-1].append(v)
            return Term(field,"EQ" if len(groups)==1 else "IN",tuple(map(literal,groups)))
        ops = {v:k for k,v in _OPS.items()}
        ops["!="] = "NE"
        return Term(field,ops[op],(literal(parts[2:]),))

    tokens = _tokens(text)
    left,end = _balanced(tokens,0)
    if tokens[end]!="=":
        raise ValueError("not a definition")
    right,end = _balanced(tokens,end+1)
    head = term(left)
    if end!=len(tokens) or head.op!="EQ":
        raise ValueError("not a role equivalence")
    pieces = [[]]
    for t in right:
        if t.upper()=="AND":
            pieces.append([])
        else:
            pieces[-1].append(t)
    body = Guard(tuple(map(term,pieces)))
    if any(t.field==head.field for t in body.terms):
        raise ValueError("recursive role")
    return head,body


def verified_definitions(rel):
    """SQL CHECK accepts UNKNOWN. Test the two selected sets in both directions."""
    from .indexes import qi
    if (not rel.ddl or not rel.context.schema or not rel.index.rows
            or len(rel.members)!=1 or len(rel.view.evidence)!=1):
        return {}
    by_raw = {f.raw:f for f in rel.fields.values()}
    fields = {k:by_raw[v] for k,v in rel.ddl.bindings.items() if v in by_raw}
    declarations = {}
    for text in rel.ddl.checks:
        try:
            head,body = definition(text,fields)
        except (IndexError,KeyError,ValueError):
            continue
        key = head.field.name,head.values[0]
        declarations[key] = (body,text) if key not in declarations else None
    plans = {}
    for key,pair in declarations.items():
        if not pair:
            continue
        body,text = pair
        # Avoid implicit conversions on input. Literal comparisons are validated
        # for the lexical CSV form as well as the physical SQL type.
        def ref(f):
            return qi(f.name)
        col,value = key
        target = Term(rel.fields[col],"EQ",(value,)).sql(ref)
        sql = body.sql(ref)
        checks = []
        for t in body.terms:
            if family(t.field)=="NUMERIC" and t.op not in _NULL:
                c = ref(t.field)
                checks.append(f"({c} IS NOT NULL AND NOT regexp_full_match(trim(CAST({c} AS VARCHAR)), "
                              "'[+-]?[0-9]{1,20}([.][0-9]{1,12})?'))")
        invalid = " OR ".join(checks) or "FALSE"
        try:
            (n,bad), = rel.index.con.execute(
                f"SELECT count(*) FILTER (WHERE {target}),count(*) FILTER (WHERE "
                f"({invalid}) OR (({target}) IS TRUE)<>(({sql}) IS TRUE)) FROM {qi(rel.index.table)}").fetchall()
        except duckdb.Error:
            continue
        if not bad and 0<n<rel.index.rows:
            plans[key] = body,text
    return plans
