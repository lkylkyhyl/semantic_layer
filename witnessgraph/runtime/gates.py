"""Native commit boundary. Dependencies point from a consumer to its inputs."""
from collections import defaultdict
from dataclasses import dataclass
from graphlib import TopologicalSorter
import json

from ..config import MAX_AST_NODES
from ..v16_flags import enabled
from ..evidence.scopes import deduplicate, validate_evidence, validate_slot
from ..ir import Completeness, EvidenceState, ObservationScope
from .typecheck import RELATIONS, typecheck
from ..ir import (Atom, ConflictClause, ConflictWitness, DecisionSlot, Evidence, Expr, FieldRef,
                  SourceBindingKind as Binding, SourceRef, View, validate)

ARITY = {op: i for i, ops in enumerate((
    "", "SCAN LIT PARAM REF NOT IS_NULL IS_EMPTY COUNT_ROWS COUNT COUNT_DISTINCT SUM MIN MAX AVG",
    "PROJECT FILTER UNION_ALL UNPIVOT TRANSPOSE UNNEST COL EQ NE LT LE GT GE AND OR MEMBER_OF ADD SUB MUL DIV "
    "CAST ROUND RATIO ARG_MIN ARG_MAX", "GROUP_BY RANGE_CONTAINS CASE DATE_PART PERIOD_OF",
    "JOIN WINDOW")) for op in ops.split()}

def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def guard_term(index, view):
    """An atomic selection on the source occurrence, with its own typed literal."""
    expr = index.get(view.guard)
    if not isinstance(expr,Expr) or expr.op!="EQ":
        return
    col,lit = (index[k] for k in expr.args)
    if not (isinstance(col,Expr) and col.op=="COL" and isinstance(lit,Expr) and lit.op=="LIT"):
        return
    field,atom = index[col.args[1]],index[lit.args[0]]
    if field.owner==view.sources[0] and field.id in atom.anchors:
        return field,atom


def references(obj):
    match obj:
        case FieldRef():
            yield obj.owner
            yield from obj.lineage
        case Atom():
            yield from obj.anchors
        case Expr() | View():
            yield from (v for _, v in obj.slots)
            if isinstance(obj, Expr):
                yield from obj.args
            else:
                yield obj.q
                yield from obj.k
                yield from obj.g
                if obj.guard:
                    yield obj.guard
                yield from (v for _, v in obj.roles)
                yield from obj.sources
                yield from obj.evidence
        case Evidence():
            yield obj.root
            yield from obj.anchors
        case DecisionSlot():
            yield from obj.evidence
            if (obj.kind in ("ratio_denominator","multi_match_reducer")
                    and obj.selected and obj.selected.startswith("Expr:")):
                yield obj.selected
        case ConflictWitness():
            yield obj.replay
            yield from obj.anchors
            yield from (k for k, _ in obj.support)
        case ConflictClause():
            yield obj.witness
            yield from (k for k, _ in obj.forbidden)


@dataclass(frozen=True, slots=True)
class NativeGraph:
    objects: tuple
    roots: tuple
    dependencies: tuple = ()
    checks: tuple = ()
    # A verifier record is (check ID, outcome, scope hash). Unknown checks need a reason.
    scopes: tuple = ()
    declarations: tuple = ()
    explanations: tuple = ()


class Gates:
    def __init__(self, graph: NativeGraph, registry):
        self.graph = graph
        self.registry = registry
        self.index = {o.id: o for o in graph.objects}
        self.edges = set(graph.dependencies)
        self.records = {}
        self.current = "G0"

    def record(self, gate, details):
        require(gate == f"G{len(self.records)}", "out-of-order commit gate")
        self.records[gate] = details

    def native(self):
        for i in range(7):
            self.current = f"G{i}"
            result = getattr(self, self.current)()
            self.record(self.current, result or "PASS")

    def G0(self):
        require(len(self.index) == len(self.graph.objects) and self.graph.roots, "duplicate ID or empty roots")
        for obj in self.index.values():
            require(isinstance(obj, (SourceRef, FieldRef, Expr, Atom, View, Evidence, DecisionSlot,
                                     ConflictClause, ConflictWitness)), "unknown IR object")
            validate(obj)
            if isinstance(obj, Expr):
                require(ARITY.get(obj.op) == len(obj.args), f"operator/arity {obj.op}")
        return {"objects": len(self.index)}

    def G1(self):
        ids, owners = self.index, set()
        require(all(i in ids for i in self.graph.roots), "missing root")
        for o in ids.values():
            self.edges.update((o.id, dep) for dep in references(o))
            if isinstance(o, FieldRef):
                position = o.owner, o.ordinal
                require(position not in owners, "duplicate physical binding")
                owners.add(position)
                require(isinstance(ids.get(o.owner), (SourceRef, View)), "invalid field owner")
            if isinstance(o, (DecisionSlot, View)):
                require(all(isinstance(ids.get(i), Evidence) for i in o.evidence), "invalid evidence reference")
            if isinstance(o, (Expr, View)):
                for _, slot in o.slots:
                    require(isinstance(ids.get(slot), DecisionSlot), "invalid slot reference")
        order = TopologicalSorter()
        for node in ids:
            order.add(node)
        for node, dep in self.edges:
            require(node in ids and dep in ids, f"dangling reference {node} -> {dep}")
            order.add(node, dep)
        self.order = tuple(order.static_order())
        # Cap each finite expression DAG, not the total number of independent tables.
        closures = {}
        for key in self.order:
            expr = ids[key]
            if isinstance(expr, Expr):
                seen = {key}
                if expr.op not in RELATIONS:
                    for arg in expr.args:
                        seen.update(closures.get(arg, ()))
                require(len(seen) <= MAX_AST_NODES, "AST limit")
                closures[key] = seen
        return {"edges": len(self.edges)}

    def G2(self):
        trusted, verified = set(),set()
        ids = self.index
        for x in ids.values():
            if isinstance(x, SourceRef):
                self.registry.verify(x,verified)
                trusted.add(x.id)
        for key in self.order:
            obj = ids[key]
            if isinstance(obj, FieldRef) and obj.owner in trusted:
                trusted.add(key)
            if isinstance(obj,View) and obj.sources and set(obj.sources) <= trusted:
                trusted.add(key)
            if isinstance(obj, (Atom,Evidence,ConflictWitness)):
                if isinstance(obj, Atom) and obj.kind == "PARAM":
                    continue
                if isinstance(obj, Evidence) and obj.state == EvidenceState.UNOBSERVABLE and not obj.anchors:
                    continue
                require(bool(obj.anchors) and set(obj.anchors) <= trusted, "unanchored literal or evidence")
                trusted.add(key)
        return {"manifest": self.registry.manifest_hash}

    def G3(self):
        self.owners = typecheck(self.index, self.order)

    def G4(self):
        def unwrap(key, ops):
            node = self.index[key]
            while isinstance(node,Expr) and node.op in ops:
                node = self.index[node.args[0]]
            return node
        for view in self.index.values():
            if not isinstance(view, View):
                continue
            q = self.index[view.q]
            require(isinstance(q, Expr) and q.dtype == "REL", "missing view relation")
            require(not view.k or view.namespace, "identity without namespace")
            for cols in (view.k, view.g):
                require(len(set(cols)) == len(cols) and all(isinstance(self.index[i], Expr)
                                                               and self.index[i].dtype != "REL" for i in cols),
                        "invalid composite identity/grain")
            if view.guard:
                require(getattr(self.index[view.guard], "dtype", "").upper() in ("BOOL", "BOOLEAN"), "guard")
            if view.kind in ("GUARDED_SUBTYPE","GUARDED_CONSTANT"):
                roles = dict(view.roles)
                src = self.index.get(roles.get("src"))
                slot = self.index.get(dict(view.slots).get("guard"))
                term = guard_term(self.index,view)
                if enabled("mc") and view.kind=="GUARDED_SUBTYPE":
                    fields = {json.loads(self.index[k].claim)["field"] for k in view.evidence
                              if self.index[k].test=="GUARD_POPULATION"}
                    if not fields and term:
                        fields.add(term[0].id)
                else:
                    fields = {term[0].id} if term else set()
                require(fields and view.binding==view.kind and isinstance(src,View) and src.kind=="entity"
                        and src.sources==view.sources and src.k==view.k and src.g==view.g
                        and src.namespace==view.namespace
                        and q.op=="FILTER" and q.args==(src.q,view.guard)
                        and slot and slot.kind=="guard" and slot.selected==view.kind,
                        "guarded subject or decision mismatch")
                if view.binding==Binding.GUARDED_CONSTANT:
                    _,atom = term
                    require(len(roles)==2 and roles.get("dst")==atom.id,"guarded constant target mismatch")
                else:
                    for role,key in view.roles:
                        if role!="src":
                            payload = self.index[key]
                            require(role.startswith("payload") and isinstance(payload,Expr) and payload.op=="COL"
                                    and payload.args[0]==src.q and payload.args[1] not in fields,"invalid subtype payload")
            q = unwrap(view.q,("FILTER","PROJECT"))
            if view.binding == Binding.SAME_ROW:
                require(len(view.sources) == 1 and q.op != "JOIN" and len(view.roles) >= 2,
                        "SAME_ROW needs two roles on one bound occurrence")
            if view.binding in (Binding.SELF_REFERENCE, Binding.DIRECT_JOIN):
                require(q.op == "JOIN" and len(view.roles) >= 2, "unbound join endpoints")
                left = self.index[q.args[1]]
                if isinstance(left,Expr) and left.op=="FILTER":
                    require(view.guard==left.args[1],"missing join guard")
                else:
                    require(not view.guard,"join guard missing from source")
            if view.binding == Binding.SELF_REFERENCE:
                require(self.owners[q.args[1]] == self.owners[q.args[2]], "different self-reference sources")
                predicate = [self.index[q.args[-1]]]
                pairs = set()
                while predicate:
                    node = predicate.pop()
                    if isinstance(node, Expr) and node.op == "AND":
                        predicate.extend(self.index[k] for k in node.args)
                    if isinstance(node, Expr) and node.op == "EQ":
                        a, b = (unwrap(i,("CAST",)) for i in node.args)
                        if isinstance(a, Expr) and isinstance(b, Expr) and a.op == b.op == "COL":
                            pairs.add((a.args[1], b.args[1]))
                require(any(a != b for a, b in pairs), "missing self-reference column pair")
            if view.binding == Binding.VIA_ASSOCIATION:
                require(len(view.roles) >= 3 and q.op == "JOIN"
                        and any(getattr(unwrap(i,("FILTER","PROJECT")), "op", None) == "JOIN" for i in q.args[1:3]),
                        "missing association path")
            if view.binding == Binding.GUARDED_CONSTANT:
                require(view.guard and any(isinstance(self.index[r], Atom) for _, r in view.roles),
                        "guarded constant requires guard and anchor")

    def G5(self):
        scopes = set(self.graph.scopes)
        evidence = [obj for obj in self.index.values() if isinstance(obj, Evidence)]
        deduplicate(evidence)
        incomplete = set()
        parents = defaultdict(set)
        for key,dep in self.edges:
            parents[key].add(dep)
        for key in self.order:
            obj = self.index[key]
            if isinstance(obj, SourceRef) and obj.completeness != Completeness.COMPLETE:
                incomplete.add(key)
            elif isinstance(obj,(FieldRef,Atom,Expr,View,Evidence)) and not incomplete.isdisjoint(parents[key]):
                incomplete.add(key)
            if isinstance(obj, Evidence):
                validate_evidence(obj)
                require(obj.scope_hash in scopes, "stale evidence")
                if obj.state == EvidenceState.VERIFIED_INSTANCE and obj.scope != ObservationScope.SYNTHETIC:
                    require(key not in incomplete, "incomplete observation cannot certify an instance")
        explanations = dict(self.graph.explanations)
        for name, outcome, scope in self.graph.checks:
            require(outcome in ("PASS", "UNOBSERVABLE", "OBSERVED") and scope in scopes, f"unverified check {name}")
            if outcome == "UNOBSERVABLE":
                require(explanations.get(name), f"missing unobservable reason for {name}")
        return {"checks": self.graph.checks, "explanations": explanations}

    def G6(self):
        slots = {}
        scopes = set(self.graph.scopes)
        for key in self.order:
            c = self.index[key]
            if isinstance(c, DecisionSlot):
                validate_slot(c)
                slots[c.id] = c.selected
            if isinstance(c, ConflictWitness):
                require(c.scope_hash in scopes and isinstance(self.index[c.replay], (Atom, Expr)),
                        "invalid witness scope or replay")
                require(all(i in slots and v in self.index[i].domain for i, v in c.support), "invalid support")
            if isinstance(c, ConflictClause):
                w = self.index[c.witness]
                require(isinstance(w, ConflictWitness) and c.scope_hash == w.scope_hash
                        and c.scope_hash in scopes, "stale clause")
                require(set(c.forbidden) <= set(w.support), "clause outside witness support")
                require(not all(slots[i] == v for i, v in c.forbidden), "violated nogood")
        if enabled("mc"):
            from ..verify.populations import population, shared_identity
            order = TopologicalSorter()
            for view in self.index.values():
                if not isinstance(view,View):
                    continue
                if view.kind=="GUARDED_SUBTYPE":
                    population(self.index,view)
                elif view.kind=="relationship" and "entity_layout" in dict(view.slots):
                    slot = self.index[dict(view.slots)["entity_layout"]]
                    reason = self.index.get(dict(view.slots).get("identity_explanation"))
                    if slot.selected=="SAME_CONCEPT":
                        require(shared_identity(self.index,view,slot,reason),"unsupported shared identity")
                    if slot.selected=="PK_INHERITANCE":
                        require(reason and reason.selected=="SPECIALIZATION" and
                                any(self.index[k].test in ("DECLARED_SUBSET_ROLES","SUBSET_DESCRIPTION",
                                                          "ROLE_SPECIALIZATION") for k in slot.evidence),
                                "unsupported inheritance")
                        order.add(*view.sources)
            order.prepare()
        definitions = defaultdict(set)
        for name, definition in self.graph.declarations:
            definitions[name].add(definition)
        require(all(len(v) == 1 for v in definitions.values()), "conflicting definitions")

    def projected(self, compilers, path, native_hash):
        from ..compiler.readback import prepare, roundtrip
        self.current = "G7"
        targets = {c.target for c in compilers}
        require(targets and targets <= {"ob","burr","dab"} and len(targets)==len(compilers),
                "invalid projection targets")
        plans = [prepare(c, self.graph, path / c.target) for c in compilers]
        self.record("G7", [p.coverage.copy() for p in plans])
        self.current = "G8"
        losses = tuple(roundtrip(c, p, path / c.target, native_hash) for c, p in zip(compilers, plans, strict=True))
        self.record("G8", {c.target: c.validation for c in compilers})
        return losses
