"""Task-local identifiers. The model can reference only objects created by the builder."""
from dataclasses import dataclass
import json
import re

from ..canonical import canonical_json
from ..evidence.scopes import validate_evidence
from ..ir import Atom, Evidence, Expr, FieldRef, SourceRef, View, make
from .schemas import CAPS, ITEM_PROTOCOL, validate_request

CONSTANT_SOURCES = frozenset(("DDL_LITERAL", "DOC_LITERAL", "OBSERVED_DOMAIN_VALUE",
                              "CODE_DICTIONARY", "MATHEMATICAL_IDENTITY", "TYPED_QUERY_PARAMETER"))
_TYPES = {"SRC": SourceRef, "FIELD": FieldRef, "EXPR": (Expr,View),
          **dict.fromkeys("LIT PARAM OUT UNIT TYPE CLOCK ORDER PLAN".split(), Atom)}


@dataclass(frozen=True, slots=True)
class Option:
    kind: str
    refs: tuple
    description: str
    patch: object


def _put(data, prefix, obj, limit):
    key = prefix + str(len(data))
    if len(data) >= limit:
        raise ValueError(f"{prefix} registry overflow")
    data[key] = obj
    return key


class LocalSymbolRegistry:
    def __init__(self, task, objects=(), *, per_item=False):
        self.task = task
        self.per_item = per_item
        self.cap = CAPS[task][2]
        self.objects = objects if isinstance(objects, dict) else {o.id:o for o in objects}
        self.symbols, self.evidence, self.options = {}, {}, {}
        self._symbols, self._evidence, self._options = [], [], []
        self._origins, self._constants = {}, set()

    def add_evidence(self, obj, kind, excerpt=None):
        if not isinstance(obj, Evidence) or not obj.anchors:
            raise ValueError("unanchored evidence")
        validate_evidence(obj)
        if not all(isinstance(self.objects.get(k), (SourceRef,FieldRef,View,Atom))
                                    for k in (*obj.anchors, obj.root)):
            raise ValueError("unbound evidence origin")
        if obj.id in self._origins:
            return self._origins[obj.id]
        key = _put(self.evidence,"e",obj,32)
        self._origins[obj.id] = key
        self._evidence.append([key,kind,(excerpt or obj.claim)[:1200]])
        return key

    def add_symbol(self, obj, origin, *, kind=None, display=None, dtype=None):
        if kind is None:
            kind = {SourceRef:"SRC", FieldRef:"FIELD", Expr:"EXPR", View:"EXPR"}.get(type(obj))
        if kind not in _TYPES or not isinstance(obj,_TYPES[kind]) or origin not in self.evidence:
            raise ValueError("unbound or mistyped symbol")
        if isinstance(obj, Atom):
            if not obj.anchors or self.evidence[origin].id not in obj.anchors:
                raise ValueError("unanchored constant")
            if kind in ("LIT","PARAM") and obj.id not in self._constants:
                raise ValueError("unapproved constant source")
            if kind != "LIT" and kind != obj.kind:
                raise ValueError("atom kind mismatch")
        elif self.objects.get(obj.id) != obj:
            raise ValueError("unknown physical symbol")
        key = _put(self.symbols, "s", obj,64)
        label = display or getattr(obj, "name", None) or getattr(obj, "path", None) or kind
        self._symbols.append([key,kind,(dtype or getattr(obj, "dtype", "REL"))[:48],str(label)[:160],origin])
        return key

    def literal(self, value, dtype, origin, source, *, display=None):
        if source not in CONSTANT_SOURCES or origin not in self.evidence:
            raise ValueError("unapproved constant source")
        ev = self.evidence[origin]
        if source == "MATHEMATICAL_IDENTITY":
            if type(value) not in (int,bool) or value not in (0,1):
                raise ValueError("not a mathematical identity")
        elif source != "TYPED_QUERY_PARAMETER":
            if (source == "DOC_LITERAL" and ev.scope != "DOCUMENT"
                    or source == "DDL_LITERAL" and ev.scope != "SCHEMA"):
                raise ValueError("incorrect literal provenance")
            if source in ("OBSERVED_DOMAIN_VALUE", "CODE_DICTIONARY"):
                test = "DOMAIN" if source=="OBSERVED_DOMAIN_VALUE" else "DICTIONARY"
                if ev.test!=test or ev.state not in ("SUPPORTED","VERIFIED_INSTANCE","DECLARED"):
                    raise ValueError("unobserved value")
                domain = json.loads(ev.claim)
                if isinstance(domain,dict):
                    domain = domain.get("values",list(domain.keys()))
                elif isinstance(domain,list) and domain and isinstance(domain[-1],list):
                    domain = domain[-1]
                if canonical_json(value) not in {canonical_json(x) for x in domain}:
                    raise ValueError("literal absent from original evidence")
            text = ev.claim
            if source == "DOC_LITERAL" and ev.test=="DOCUMENT_CLAUSE":
                text = json.loads(text)["text"]
            if source in ("DOC_LITERAL","DDL_LITERAL") and not re.search(
                    r"(?<![\w.])"+re.escape(str(value))+r"(?!\w|\.\d)", text, re.I if isinstance(value,bool) else 0):
                raise ValueError("literal absent from original evidence")
        kind = "PARAM" if source == "TYPED_QUERY_PARAMETER" else "LIT"
        atom = make(Atom,kind=source if kind=="LIT" else kind,dtype=dtype,
                    value_json=canonical_json(value),anchors=(ev.id,))
        self._constants.add(atom.id)
        return self.add_symbol(atom,origin,kind=kind,display=display or canonical_json(value))

    def plan(self, kind, value, origin, *, display=None):
        if kind not in ("OUT","UNIT","TYPE","CLOCK","ORDER","PLAN"):
            raise ValueError("plan kind required")
        atom = make(Atom,kind=kind,dtype=kind,value_json=canonical_json(value),anchors=(self.evidence[origin].id,))
        return self.add_symbol(atom,origin,kind=kind,display=display or canonical_json(value))

    def add_option(self, kind, refs, description, patch):
        if not refs or not set(refs) <= self.symbols.keys() or patch is None:
            raise ValueError("unbound option")
        key = _put(self.options,"o",Option(kind,tuple(refs),description,patch),self.cap)
        self._options.append([key,kind,list(refs),description[:320]])
        return key

    def resolve(self, key, *kinds):
        if key not in self.symbols or (kinds and self._symbols[int(key[1:])][1] not in kinds):
            raise ValueError(f"wrong symbol type for {key}, expected {kinds}")
        return self.symbols[key]

    def request(self):
        req = dict(task=self.task,symbols=self._symbols,evidence=self._evidence,options=self._options)
        if self.per_item:
            req["protocol"] = ITEM_PROTOCOL
        validate_request(req)
        return json.loads(canonical_json(req))
