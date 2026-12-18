"""Algorithm 1. Main, conditioned and reverse solves share certified counterexamples."""
from dataclasses import dataclass, field
from enum import StrEnum
from time import monotonic

from ..config import COMPONENT_SECONDS, NODE_LIMIT, RESIDUAL_BUDGET
from ..verify.conflicts import Violation, Violations, bind_support, minimize_support
from ..ir import Backbone
from .backbone import ReverseProof, backbone, reverse_solve
from .search import Search


class Status(StrEnum):
    OPTIMAL_VERIFIED = "OPTIMAL_VERIFIED"
    INFEASIBLE_PROVED = "INFEASIBLE_PROVED"
    UNKNOWN_BUDGET = "UNKNOWN_BUDGET"
    UNKNOWN_VERIFIER = "UNKNOWN_VERIFIER"
    INPUT_CONTRADICTION = "INPUT_CONTRADICTION"
    FEASIBLE_VERIFIED = "FEASIBLE_VERIFIED"


class VerifierUnknown(TimeoutError):
    pass


@dataclass(slots=True)
class SolveResult:
    status: Status
    assignment: dict = field(default_factory=dict)
    score: tuple | None = None
    proofs: dict = field(default_factory=dict)
    cuts: tuple = ()
    clauses: tuple = ()
    witnesses: tuple = ()
    components: tuple = ()
    calls: int = 0
    rejected: int = 0
    evidence: tuple = ()

    @property
    def backbone(self):
        return {key:proof.state for key,proof in self.proofs.items()}

    @property
    def alternatives(self):
        return {key:proof.alternative for key,proof in self.proofs.items()}


class WitnessCEGIS:
    def __init__(self, domains, factors=(), separate=None, scopes=(), *, limit=RESIDUAL_BUDGET,
                 nodes=NODE_LIMIT, seconds=COMPONENT_SECONDS):
        self.domains = {k:tuple(sorted(v)) for k,v in domains.items()}
        self.factors = tuple(factors)
        self.separate = separate
        links = (*scopes, *getattr(separate,"scopes",()))
        self.search = Search(self.domains,self.factors,links,limit=limit,nodes=nodes,seconds=seconds)
        self.cuts, self.known = [], set()
        self.clauses, self.witnesses = [], []
        self.checked = set()
        self.calls = self.rejected = 0

    def _learn(self, assignment, result, pins):
        items = result.items if isinstance(result, Violations) else (result,)
        new = False
        for failure in items:
            if isinstance(failure, Violation):
                failure = bind_support(failure,assignment,pins)
                clause = minimize_support(failure,assignment,self.domains,self.factors)
                cut = clause.forbidden
                self.clauses.append(clause)
                self.witnesses.append(failure.witness)
            else:
                # Low-level oracle interface: the caller certifies this whole joint cut.
                cut = tuple(sorted(set(failure) | set(pins)))
            if cut in self.known:
                continue
            if len(dict(cut)) != len(cut) or not all(assignment[i] == v for i,v in cut):
                raise ValueError("non-separating counterexample")
            self.search.learn(cut)
            self.cuts.append(cut)
            self.known.add(cut)
            new = True
        if not new:
            raise ValueError("oracle repeated a learned clause")

    def verified(self, *, exclude=None, pins=(), lower=None):
        while True:
            self.calls += 1
            answer = self.search.maximize(exclude,pins,lower)
            if answer is None:
                return None
            score, h = answer
            key = tuple(h.values())
            if self.separate is None or key in self.checked:
                return answer
            start = monotonic()
            try:
                result = self.separate(h)
            except (TimeoutError,MemoryError) as exc:
                raise VerifierUnknown("verifier unavailable") from exc
            status = getattr(result,"status",None)
            if status == "UNKNOWN":
                raise VerifierUnknown("inconclusive physical check")
            if status == "VIOLATION":
                result = result.result
            if status in ("PASS","OBSERVED","UNOBSERVABLE"):
                result = None
            elapsed = monotonic()-start
            if result is None:
                self.search.charge(elapsed,verified=True)
                self.checked.add(key)
                return score,h
            self.search.charge(elapsed)
            start = monotonic()
            self._learn(h,result,pins)
            elapsed = monotonic()-start
            self.search.charge(elapsed)
            self.rejected += 1

    def _result(self, status, h=None, score=None, proofs=None):
        unresolved = self.search._mask(k for k,p in (proofs or {}).items() if p.state==Backbone.UNKNOWN)
        logs = tuple(dict(slots=mask.bit_count(), nodes=b.nodes, hubs=b.hubs, timed_out=bool(mask & unresolved),
                          splits=b.splits, memo_hits=b.memo_hits, propagated=b.propagated)
                     for mask,b in self.search.budgets.items())
        return SolveResult(status,h or {},score,proofs or {},tuple(self.cuts),tuple(self.clauses),
                           tuple(self.witnesses),logs,self.calls,self.rejected,
                           tuple(dict.fromkeys(f.evidence for f in self.factors if f.evidence)))

    def solve(self, *, pins=(), compute_backbone=True):
        try:
            main = self.verified(pins=pins)
        except VerifierUnknown:
            return self._result(Status.UNKNOWN_VERIFIER)
        except TimeoutError:
            return self._result(Status.UNKNOWN_BUDGET)
        if main is None:
            return self._result(Status.INFEASIBLE_PROVED)
        score, h = main
        proofs = backbone(self.verified,h,score[:4],pins=pins) if compute_backbone else {}
        return self._result(Status.OPTIMAL_VERIFIED,h,score,proofs)

    def conditional(self, slot, condition):
        try:
            main = self.verified(pins=condition)
            if main is None:
                return None
            return reverse_solve(self.verified,main[1],main[0][:4],slot,condition=condition)
        except TimeoutError as exc:
            return ReverseProof(Backbone.UNKNOWN,None,condition,str(exc))


def witness_cegis(domains, factors=(), separate=None, scopes=(), **kwargs):
    return WitnessCEGIS(domains,factors,separate,scopes,**kwargs).solve()
