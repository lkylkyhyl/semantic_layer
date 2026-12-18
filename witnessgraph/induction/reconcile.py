"""Raw document coordinates, drift reports and replayable interpretation comparisons."""
import ast
from dataclasses import asdict, dataclass
from bisect import bisect_right
from decimal import Decimal
from hashlib import sha256
import json
from math import fsum
import re

import pyarrow as pa
import pyarrow.compute as pc

from ..canonical import canonical_json, digest
from ..evidence.scopes import observation
from ..ir import ObservationScope as Scope, EvidenceState as State
from ..verify.dispatch import AdaptiveWitnessVerify, Check, Verification, adaptive_witness_verify
from ..verify.indexes import ColumnarIndex
from ..verify.signatures import SignatureSpec
from .lowering import lower_doc as lower_doc

_BULLET = re.compile(r"^\s*(?:[-+*]|\d+[.)])\s+")
_HEADER = re.compile(r"^(#{1,6})\s+(.*)")
_FIELD_LINE = re.compile(r"^\s*['\x60*]*(?:[\w.-]+[ \t]+){0,4}[\w.-]+['\x60*]*\s*:")
_POLICY_LINE = re.compile(r"^\s*(?:if\s+)?(?:null\b|(?:a|any|each|every|the)\s+(?:rule |filter )?"
                          r"(?:field|value|column)\s+is\s+null\b|empty\s+(?:lists?|arrays?)\b)",re.I)
_EXAMPLE = re.compile(r"\b(?:examples?|e\.?g\.?|such as|for instance)\b", re.I)
_EXAMPLE_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=(?:for example|for instance|examples?|e\.?g\.?)\b)",re.I)
FORMULA = re.compile(r"[=÷×]|\b(?:ratio|divided by|multiplied by|per cent of|sum of|average of|computed|calculated)\b",re.I)


def classify(text):
    t = _BULLET.sub("", text).strip().casefold()
    if _EXAMPLE.match(t) or t.startswith(("for example","as an example")):
        return "EXAMPLE"
    if re.search(r"\b(except|unless|exception|otherwise)\b",t):
        return "EXCEPTION"
    if re.search(r"\b(round(?:ed|ing)?|decimal places|truncate)\b",t):
        return "ROUNDING"
    if FORMULA.search(t):
        return "FORMULA"
    if _EXAMPLE.search(t):
        return "EXAMPLE"
    if t.startswith("|") or re.search(r"\[[^]]+,[^]]+\]|\b(enum|one of|possible values|valid values)\b",t):
        return "ENUMERATION"
    if re.search(r"\b(optional|required|must|participate|mandatory|applies to|default|unrestricted)\b",t):
        return "PARTICIPATION"
    if re.search(r"\b(period|monthly|annually|daily|window|during|calendar|between|before|after)\b",t):
        return "SCOPE"
    if re.search(r"\b(units?|measured in|expressed in|currency|per)\b",t):
        return "UNIT"
    return "DEFINITION"


@dataclass(frozen=True,slots=True)
class Clause:
    source_sha256: str
    relative_path: str
    heading_path: tuple
    line_start: int
    line_end: int
    char_start: int
    char_end: int
    excerpt_sha256: str
    classification: str
    text: str

    @property
    def concept(self):
        text = _BULLET.sub("",self.text).strip().replace("**","").replace(chr(96),"")
        match = re.search(r"([\w.]+)\s*=(?!=)",text)
        head = match[1] if match else re.split(r":|\bis defined as\b|\bis the\b|\bmeans\b|\|",text,1,flags=re.I)[0]
        return " ".join(head.split()[:8])[:80] or (self.heading_path or ("definition",))[-1][:80]

    @property
    def exhaustive(self):
        return bool(self.classification != "EXAMPLE" and not _EXAMPLE.search(self.text)
                    and re.search(r"\b(only|must be one of|exactly|exhaustive|complete list|allowed values)\b",
                                  self.text,re.I))

    def evidence(self, source, scope):
        if source.sha256 != self.source_sha256 or source.path != self.relative_path:
            raise ValueError("document revision changed")
        return observation(claim=canonical_json(asdict(self)),root=source.id,anchors=(source.id,),
                           test="DOCUMENT_CLAUSE",scope=Scope.DOCUMENT,completeness=source.completeness,
                           scope_hash=scope,state=State.SUPPORTED if self.classification=="EXAMPLE" else State.DECLARED)


def slice_clauses(source, text, limit=960):
    """One-based inclusive line numbers and half-open offsets in the decoded original."""
    lines = text.splitlines(keepends=True)
    path, offsets = [], [0]
    for line in lines:
        offsets.append(offsets[-1]+len(line))
    i = 0
    example_block = False
    while i < len(lines):
        line = lines[i]
        if header := _HEADER.match(line):
            example_block = False
            path = [(n,h) for n,h in path if n < len(header[1])] + [(len(header[1]),header[2].strip())]
        if not line.strip() or _HEADER.match(line):
            i += 1
            continue
        j = i+1
        while (j < len(lines) and lines[j].strip() and not _HEADER.match(lines[j])
               and not _BULLET.match(lines[j]) and not _FIELD_LINE.match(lines[j]) and not _POLICY_LINE.match(lines[j])
               and offsets[j+1]-offsets[i] <= limit
               and line.lstrip().startswith("|") == lines[j].lstrip().startswith("|")):
            j += 1
        start = offsets[i]
        end = offsets[j] - (len(lines[j-1])-len(lines[j-1].rstrip("\r\n")))
        while start < end:
            stop = min(end,start+limit)
            example = _EXAMPLE_SENTENCE.search(text,start,stop)
            if example and example.start()>start:
                stop = example.start()
            elif stop < end:
                space = text.rfind(" ",start+limit//2,stop)
                if space > start:
                    stop = space
            raw = text[start:stop]
            lo,hi = bisect_right(offsets,start),bisect_right(offsets,stop-1)
            illustrative = example_block or any(re.match(r"^(?:\d+[.)]\s*)?(?:worked )?examples?\b",h,re.I)
                                                for _,h in path)
            yield Clause(source.sha256,source.path,tuple(h for _,h in path),lo,hi,start,stop,
                         sha256(raw.encode()).hexdigest(),"EXAMPLE" if illustrative else classify(raw),raw)
            start = example.end() if example and example.start()==stop else stop
        example_block = bool(re.search(r"\bexample\b.*:\s*$",line,re.I) or
                             (example_block and j<len(lines) and lines[j].strip()))
        i = j


def enum_drift(documented, observed, *, exhaustive=False, dictionary=False):
    doc, obs = set(documented), set(observed)
    extra, missing = obs-doc, doc-obs
    status = "MATCH"
    if extra:
        status = "DICTIONARY_GAP" if dictionary else "ENUM_CONFLICT" if exhaustive else "DOC_EXAMPLE_DRIFT"
    return dict(status=status, extra=sorted(extra,key=canonical_json), unobserved=sorted(missing,key=canonical_json))


def definition_conflicts(definitions):
    """Each definition binds a concept to a normalized AST, an anchor and a scope."""
    by_name = {}
    for name, ast, anchor, scope in definitions:
        key = " ".join(re.findall(r"[^\W_]+",name.casefold()))
        by_name.setdefault(key,{}).setdefault(digest((ast,scope)),[]).append(anchor)
    return {k:v for k,v in by_name.items() if len(v)>1}


def check_equation(program, physical):
    """Compare directly written arithmetic with the candidate. Never execute document text."""
    text = json.loads(program.origin.claim)["text"]
    match = re.search(r"\b\w+\s*=(?!=)\s*([\w .()+*/-]+)",text)
    if not match:
        return
    ops = {ast.Add:"ADD",ast.Sub:"SUB",ast.Mult:"MUL",ast.Div:"DIV"}
    def pair(op,x,y):
        if op in ("ADD","MUL"):
            x,y = sorted((x,y),key=repr)
        return op,x,y
    def shape(expr):
        if isinstance(expr,ast.Name):
            return expr.id.casefold()
        if isinstance(expr,ast.Constant) and type(expr.value) in (float,int):
            return Decimal(str(expr.value))
        if isinstance(expr,ast.BinOp) and type(expr.op) in ops:
            return pair(ops[type(expr.op)],shape(expr.left),shape(expr.right))
        raise NotImplementedError
    try:
        target = shape(ast.parse(match[1].strip().rstrip("."),mode="eval").body)
    except (SyntaxError,NotImplementedError):
        return
    if not isinstance(target,tuple):
        return
    index = {o.id:o for o in program.objects}
    def actual(key):
        expr = index[key]
        if expr.op in ("REF","CAST","ROUND"):
            return actual(expr.args[0])
        if expr.op=="COL":
            return physical[expr.args[1]].name.casefold()
        if expr.op in ("LIT","PARAM"):
            value = json.loads(index[expr.args[0]].value_json)
            if expr.op=="PARAM":
                return str(value).casefold()
            if isinstance(value,dict):
                value = value["$decimal"]
            return Decimal(str(value))
        if expr.op in (*ops.values(),"RATIO"):
            return pair("DIV" if expr.op=="RATIO" else expr.op,*map(actual,expr.args))
    value = program.result
    roots = [value.id]
    if value.op in ("PROJECT","GROUP_BY","WINDOW"):
        roots = [k for _,k in json.loads(index[value.args[-1]].value_json)]
    if not any(actual(key)==target for key in roots):
        raise ValueError("proposal contradicts explicit equation")


def collection_drift(values, missing=None, *, sens_match=None):
    array = values if hasattr(values,"null_count") else pa.array(values)
    n = len(array)
    absent = int(pc.sum(missing).as_py() or 0) if missing is not None else 0
    empty = int(pc.sum(pc.equal(pc.list_value_length(array),0)).as_py() or 0) if n and not pa.types.is_null(array.type) else 0
    if absent > array.null_count:
        raise ValueError("absent entries must be null in the physical projection")
    high = (n and empty/n >= .10) or (sens_match is not None and sens_match >= .01)
    return dict(r_missing=absent/n if n else None,r_null=(array.null_count-absent)/n if n else None,
                r_empty=empty/n if n else None, policy_candidate=bool(empty), n=n,
                status="HIGH_IMPACT_AMBIGUITY" if high else "OBSERVED" if n else "UNOBSERVABLE")


def conjunctive_vacuity(columns):
    """x IN [] is false for every x, independently of any observed fact rows.

    An absent key or an explicit NULL never satisfies the empty-list test.
    Report both the per-field obstruction and rows where it is the only one.
    """
    masks = {key:pc.fill_null(pc.equal(pc.list_value_length(data),0),False)
             for key,data in columns.items()}
    if not masks:
        return {}
    total = None
    for mask in masks.values():
        count = pc.cast(mask,pa.int32())
        total = count if total is None else pc.add(total,count)
    vacuous = int(pc.sum(pc.greater(total,0)).as_py() or 0)
    sole = pc.equal(total,1)
    return {k:dict(vacuous_rows=int(pc.sum(mask).as_py() or 0),
                   sole_empty_rows=int(pc.sum(pc.and_(mask,sole)).as_py() or 0),
                   vacuous_rule_rows=vacuous) for k,mask in masks.items()}


def verified(check_id, fn, scope="observed"):
    """Execute a reconciliation observation through the same dependency-aware verifier."""
    verifier = AdaptiveWitnessVerify([Check(check_id,(),(scope,"P8"),lambda h: Verification("OBSERVED","P8",fn()))])
    if verifier({}) is not None:
        raise ValueError("inconclusive counterfactual")
    return next(iter(verifier.evidence.values())).result


def sensitivity(left, right, *, numeric=False, units=(None,None)):
    if len(left)!=len(right):
        raise ValueError("mismatched observation grain")
    if numeric:
        if units[0]!=units[1]:
            raise ValueError("incompatible dimensions")
        if not len(left) or any(a is None or b is None for a,b in zip(left,right)):
            return dict(Sens_value=None,undefined_relative_change=True,absolute_difference=None)
        den = fsum(abs(v) for v in left)
        delta = fsum(abs(a-b) for a,b in zip(left,right))
        return dict(Sens_value=delta/den if den else None,absolute_difference=delta,
                    undefined_relative_change=not den)
    count = sum(a != b for a,b in zip(left,right))
    return dict(Sens_match=count/len(left) if len(left) else None, changed=count, observations=len(left))


def counterfactual(rows, left, right, *, numeric=False, units=(None,None)):
    def observe():
        a, b = zip(*((left(r),right(r)) for r in rows)) if len(rows) else ((),())
        return sensitivity(a,b,numeric=numeric,units=units)
    return verified("counterfactual",observe)


def membership_sensitivity(facts, collections):
    """Compare two nested match sets. For a superset, a changed count proves changed membership."""
    def observe():
        with ColumnarIndex(pa.table({"v":facts})) as index:
            targets = pa.table({"items":collections})
            spec = SignatureSpec(("v",))
            member = "list_contains(y.items,x.v)"
            wildcard = f"({member} OR length(y.items)=0)"
            v = adaptive_witness_verify("PREDICATE", index, targets, spec, (member,wildcard),
                                        (1,2),restore=False)
            if v.status != "PASS":
                raise ValueError("inconclusive membership comparison")
            left, right = (v.result[k].occurrence_counts() for k in (1,2))
            diff = left != right
            witness = next((i for i,flag in enumerate(diff) if flag),None)
            return dict(Sens_match=float(diff.mean()) if len(left) else None, changed=int(diff.sum()),
                        observations=len(left),plan=v.plan,witness_row=witness)
    return verified("membership",observe)
