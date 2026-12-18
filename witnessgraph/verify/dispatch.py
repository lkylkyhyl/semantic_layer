"""Deterministic operation-count planning for shared, exact verification."""
from dataclasses import dataclass, replace
from graphlib import TopologicalSorter
from math import ceil
import re

import duckdb
import numpy as np
import pyarrow as pa

from ..config import (BATCH_SAMPLE_PAIRS, BITMAP_BYTES_MAX, MAX_ATOMS, MAX_INDEX_BYTES)
from .intervals import ordered_range
from .masks import MaskIndex, dense_allowed, dense_bytes, failure_masks
from .replay import Replay
from .signatures import MatchResult, group_facts
from .structural import equality_join, fd, minimal_ucc, ucc

_RECOVERABLE = (MemoryError, TimeoutError, duckdb.OutOfMemoryException, duckdb.InterruptException,
                duckdb.IOException, pa.ArrowMemoryError)


@dataclass(frozen=True, slots=True)
class Costs:
    B: int
    G: int
    d: int
    H: int
    W: int
    subsets: tuple
    targets: int
    interval_pairs: int | None = None
    shared: bool = True
    restore: bool = True

    def plans(self):
        b, g, d = self.B, self.G, self.d
        q = len(self.subsets)
        width = sum(s.bit_count()+1 for s in self.subsets)
        choices = [("P8", b*width, 0)]
        if self.interval_pairs is not None:
            interval = (self.targets+g)*self.targets.bit_length()+self.interval_pairs*width
            mem = (self.targets+g)*64 + self.interval_pairs*32
            if mem <= MAX_INDEX_BYTES:
                choices.append(("P7", interval, mem))
        # Include membership postings and workspace in addition to the plan's own indexes.
        extra = b*12 + g*8
        restore = q*b if self.restore else 0
        if self.shared and d and d <= MAX_ATOMS:
            bitmap = d*self.W*8
            if bitmap <= BITMAP_BYTES_MAX and bitmap+extra <= MAX_INDEX_BYTES:
                choices.append(("P4", d*b+self.W*width, bitmap+extra))
            sparse = self.H*24+extra+b*48
            if sparse <= MAX_INDEX_BYTES:
                choices.append(("P5", d*b+q*self.H+restore, sparse))
            if dense_allowed(g,d,extra):
                choices.append(("P6", d*b+g*(1 << d)+g*d*(1 << (d-1))+q*g+restore,
                                dense_bytes(g,d)+extra))
        return sorted(choices, key=lambda item:(item[1],item[0]))


def choose_plan(kind, costs=None):
    if kind in ("UCC","FD","MINIMAL_UCC"):
        return "P1"
    if kind in ("IND","EQUALITY"):
        return "P2"
    return costs.plans()[0][0]


@dataclass(slots=True)
class Verification:
    status: str
    plan: str
    result: object = None
    attempts: tuple = ()
    stats: dict | None = None


def _predicate(atoms, subset):
    return " AND ".join(f"({op})" for j,op in enumerate(atoms) if (1 << j) & subset) or "TRUE"


def _mask_data(replay, atoms, block, stride=1):
    extra = "".join(f", ({atom}) IS TRUE AS __p{j}" for j,atom in enumerate(atoms))
    data = replay.query(block, extra=extra, stride=stride)
    n = data.num_columns-len(atoms)
    masks = failure_masks(data.columns[n:])
    return data.select(range(n)), masks


def _execute(plan, replay, atoms, block, subsets, interval, cached=None, restore=True):
    groups = replay.groups
    if plan in ("P7","P8"):
        if plan == "P7":
            return interval(replay,subsets)
        return {s: replay.match(_predicate(atoms,s),block=block) for s in subsets}
    pairs, masks = cached if cached is not None else _mask_data(replay,atoms,block)
    if pairs.nbytes + masks.nbytes + groups.count*8 > MAX_INDEX_BYTES:
        raise MemoryError("postings exceed index budget")
    idx = MaskIndex(groups.count,len(atoms),pairs["__sig"].to_numpy(),masks,postings=pairs.nbytes)
    results = {}
    for s in subsets:
        counts = None if plan == "P4" else idx.counts(s,plan)
        hit = pairs.filter(pa.array(idx.hits(s,plan))) if restore or plan == "P4" else None
        results[s] = MatchResult.build(groups,hit,plan,counts)
    return results


_FACT = re.compile(r'\bx\.(?:"((?:[^"]|"")+)"|(\w+))', re.I)
_VOLATILE = re.compile(r"\b(?:random|uuid|row_number|nextval)\s*\(", re.I)


def _signature(spec, atoms, index):
    """Close explicit SQL column dependencies in addition to precomputed AST dependencies."""
    expressions = re.sub(r"'(?:[^']|'')*'", "", " ".join(atoms))
    seen = set(spec.dependencies)
    extra = []
    for match in _FACT.finditer(expressions):
        name = (match[1] or match[2]).replace('""','"')
        if name.startswith("__missing_") and name[10:] in index.missing:
            name = name[10:]
        if name not in seen:
            extra.append(name)
            seen.add(name)
    if extra:
        spec = replace(spec,predicates=(*spec.predicates,*extra))
    if _VOLATILE.search(expressions):
        spec = replace(spec,deterministic=False)
    return spec


def verify_predicates(index, targets, spec, atoms, subsets, *, target_id=None, shared=True,
                      interval=None, interval_pairs=None, force=None, restore=True):
    subsets = tuple(dict.fromkeys(subsets))
    d = len(atoms)
    if not subsets or min(subsets)<0 or max(subsets) >= 1 << d:
        raise ValueError("invalid predicate subset")
    # A blocking atom must occur in every candidate under identical semantics.
    common = (1 << d)-1
    for s in subsets:
        common &= s
    # Use only shared equality atoms for the optional blocking phase.
    mandatory = sum(1 << j for j,x in enumerate(atoms) if common & (1 << j) and
                    re.fullmatch(r'\s*x\.(?:"(?:[^"]|"")+"|\w+)\s*=\s*y\.(?:"(?:[^"]|"")+"|\w+)\s*',x,re.I))
    block = _predicate(atoms,mandatory) if shared else "TRUE"
    spec = _signature(spec, atoms, index)
    attempts = []
    shared = shared and spec.deterministic
    try:
        groups = group_facts(index,spec,force_rows=not shared)
    except _RECOVERABLE:
        attempts.append("P3")
        groups = group_facts(index,spec,force_rows=True)
    cached = None
    b = groups.count * targets.num_rows
    sampled = 0
    with Replay(index.con,groups,targets,target_id) as replay:
        try:
            b, w = replay.blocking_stats(block)
            h = b
            if interval is None and shared and common.bit_count() >= 2 and d <= MAX_ATOMS:
                interval = ordered_range(replay, atoms, common)
                if interval is not None:
                    interval_pairs = interval.count
            if shared and d and b and len(subsets)>1 and d <= MAX_ATOMS:
                stride = ceil(b/BATCH_SAMPLE_PAIRS)
                sample, masks = _mask_data(replay,atoms,block,stride)
                sampled = len(masks)
                if stride == 1:
                    cached = sample, masks
                codes = (sample["__sig"].to_numpy() << d) | masks
                if len(codes):
                    h = ceil(np.unique(codes).size*b/len(codes))
            costs = Costs(b,groups.count,d,h,w,subsets,targets.num_rows,
                          interval_pairs if interval else None,shared,restore=restore)
            choices = costs.plans()
        except _RECOVERABLE:
            # The optional statistics sample is not a prerequisite for exact replay.
            choices = [("P8",0,0)]
        if force is not None:
            choices = [item for item in choices if item[0]==force]
            if not choices:
                raise ValueError(f"plan {force} not admissible")
        ceiling = float("inf")
        for plan, _, memory in choices:
            if memory >= ceiling:
                continue
            attempts.append(plan)
            try:
                answer = _execute(plan,replay,atoms,block,subsets,interval,cached,restore)
            except _RECOVERABLE:
                ceiling = memory
                continue
            work = b*sum(s.bit_count() for s in subsets) if plan=="P8" else b*d
            if plan=="P7":
                work = interval_pairs*sum(1 for i in range(d) if any(s & (1 << i) for s in subsets))
            stats = dict(signatures=groups.count,blocked_pairs=b,programs=len(subsets),
                         predicate_evaluations=work,sampled_pairs=sampled)
            return Verification("PASS",("P3+" if groups.compressed else "")+plan,answer,tuple(attempts),stats)
    return Verification("UNKNOWN","",attempts=tuple(attempts))


def adaptive_witness_verify(kind, *args, **kwargs):
    """P1 and P2 use the same revision indexes as the predicate path."""
    paths = {"UCC":ucc, "MINIMAL_UCC":minimal_ucc, "FD":fd, "EQUALITY":equality_join, "IND":equality_join}
    try:
        if kind in paths:
            return Verification("PASS",choose_plan(kind),paths[kind](*args,**kwargs))
        if kind == "PREDICATE":
            return verify_predicates(*args,**kwargs)
        if kind == "REPLAY":
            return Verification("PASS","P8",args[0].sql(args[1]).to_arrow_table())
        raise ValueError(kind)
    except _RECOVERABLE:
        return Verification("UNKNOWN","")


@dataclass(frozen=True, slots=True)
class Check:
    id: str
    variables: tuple
    batch: tuple
    evaluate: object
    dependencies: tuple = ()
    active: object = None


class AdaptiveWitnessVerify:
    """Execute dependency-closed checks once per factor assignment and revision batch."""
    def __init__(self, checks, *, batches=None):
        checks = tuple(checks)
        self.batches = batches or {}
        self.checks = {p.id:p for p in checks}
        if len(self.checks) != len(checks) or any(d not in self.checks for p in checks for d in p.dependencies):
            raise ValueError("invalid check graph")
        self.order = tuple(TopologicalSorter({p.id:p.dependencies for p in checks}).static_order())
        levels, groups = {}, {}
        self.scopes = []
        self.reads = {}
        for key in self.order:
            p = self.checks[key]
            level = 1+max((levels[d] for d in p.dependencies),default=-1)
            levels[key] = level
            groups.setdefault((level,p.batch),[]).append(key)
            deps = set(p.variables)
            for dep in p.dependencies:
                deps.update(self.reads[dep])
            self.reads[key] = tuple(sorted(deps))
            self.scopes.append(self.reads[key])
        self.groups = tuple((batch,groups[level,batch]) for level,batch in sorted(groups,key=lambda x:x[0]))
        self.cache = {}
        self.evidence = {}

    def __call__(self, assignment):
        from .conflicts import Violations
        selected = set()
        for key in reversed(self.order):
            check = self.checks[key]
            if key in selected or check.active is None or check.active(assignment):
                selected.add(key)
                selected.update(check.dependencies)
        failures, failed_ids = [], set()
        for batch, keys in self.groups:
            signatures = {}
            for key in keys:
                if key not in selected:
                    continue
                if not failed_ids.isdisjoint(self.checks[key].dependencies):
                    failed_ids.add(key)
                    continue
                signatures[key] = batch,key,tuple(assignment[i] for i in self.reads[key])
            pending = tuple(self.checks[k] for k,sig in signatures.items() if sig not in self.cache)
            if pending:
                try:
                    if batch in self.batches:
                        evaluated = self.batches[batch](pending,assignment)
                    else:
                        evaluated = {p.id:p.evaluate(assignment) for p in pending}
                except _RECOVERABLE:
                    return Verification("UNKNOWN","")
                for p in pending:
                    outcome = evaluated[p.id]
                    if outcome.status == "UNKNOWN":
                        return outcome
                    self.cache[signatures[p.id]] = outcome
            for signature in signatures.values():
                v = self.cache[signature]
                if v.status == "VIOLATION":
                    failed_ids.add(signature[1])
                    failures.append(v.result)
                else:
                    self.evidence[signature] = v
        return Violations(tuple(failures)) if failures else None
