"""Exact DuckDB execution and Tier A–E evidence. An occurrence match is distinct from a left-join row."""
from dataclasses import dataclass
from fractions import Fraction

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from ..evidence.scopes import can_refute
from ..ir import Completeness as C
from ..sql import bindings
from .indexes import qi
from .signatures import MatchResult


class Replay:
    def __init__(self, con, groups, targets, target_id=None):
        self.con, self.groups = con, groups
        self.target_id = target_id
        self.targets = targets
        self.terms = "x.__sig, y.__tid"
        if target_id:
            self.terms += ", y." + qi(target_id) + " AS __target_id"

    def __enter__(self):
        target = self.targets.append_column("__tid", pa.array(np.arange(self.targets.num_rows)))
        self.context = bindings(self.con, x=self.groups.facts(), y=target)
        self.x, self.y = self.context.__enter__()
        return self

    def __exit__(self, *exc):
        self.context.__exit__(*exc)

    def query(self, block, predicate="TRUE", *, extra="", stride=1):
        source = self.x if stride == 1 else f"(SELECT * FROM {self.x} WHERE __sig % {stride}=0)"
        sql = f"""SELECT {self.terms}{extra} FROM {source} x JOIN {self.y} y
                  ON ({block}) AND ({predicate})"""
        return self.con.sql(sql).to_arrow_table()

    def match(self, predicate, *, block="TRUE", plan="P8"):
        return MatchResult.build(self.groups,self.query(block,predicate),plan)

    def blocking_stats(self, block):
        if block == "TRUE":
            b = self.groups.count*self.targets.num_rows
        else:
            b = self.con.execute(f"SELECT count(*) FROM {self.x} x JOIN {self.y} y ON ({block})").fetchall()[0][0]
        return b, (b+63)//64


@dataclass(frozen=True, slots=True)
class Obligation:
    tier: str
    lower: int | None = None
    upper: int | None = None
    target: C = C.COMPLETE
    closed_world: bool = False
    reliable: bool = True
    epsilon: Fraction = Fraction(0)
    scope_hash: str = ""
    premises: tuple = ()
    snapshot: str = ""


@dataclass(frozen=True, slots=True)
class Finding:
    status: str
    observed: int | None = None
    position: int | None = None
    loss: Fraction | None = None


def _bag_mismatch(a,b):
    keys = ["__rid","__tid"]
    if "__target_id" in a.column_names or "__target_id" in b.column_names:
        keys.append("__target_id")
    if any(k not in a.column_names or k not in b.column_names for k in keys):
        raise ValueError("target identity not preserved")
    # Group together and compare signed multiplicities. Null IDs retain occurrence identity.
    terms = [t.select(keys).append_column("_sign", pa.repeat(sign,t.num_rows)) for t,sign in ((a,1),(b,-1))]
    counts = pa.concat_tables(terms,promote_options="permissive").group_by(keys).aggregate([("_sign","sum")])
    return counts.filter(pc.not_equal(counts["_sign_sum"],0))


def evaluate(obligation, counts, *, applies=None, reference=None, actual=None):
    counts = np.asarray(counts)
    domain = np.ones(len(counts), dtype=bool) if applies is None else np.asarray(applies,dtype=bool)
    tier = obligation.tier
    complete = can_refute(missing=True, target=obligation.target, closed_world=obligation.closed_world,
                           reliable=obligation.reliable)
    if tier == "E":
        return Finding("OBSERVED",int((domain & (counts>0)).sum()))
    if tier == "C":
        n = int(domain.sum())
        if reference is None or not n:
            return Finding("UNOBSERVABLE")
        diff = int(np.count_nonzero(np.asarray(reference)[domain])) - int(np.count_nonzero(counts[domain]))
        return Finding("OBSERVED",loss=max(Fraction(), Fraction(diff,n)-obligation.epsilon))
    if tier == "D":
        if actual is None or reference is None:
            return Finding("UNOBSERVABLE")
        delta = _bag_mismatch(actual,reference)
        if applies is not None:
            delta = delta.filter(pc.take(pa.array(domain),delta["__rid"]))
        if delta.num_rows:
            if not complete:
                delta = delta.filter(pc.greater(delta["_sign_sum"],0))
            if delta.num_rows and obligation.reliable:
                return Finding("VIOLATION",delta.num_rows,pc.min(delta["__rid"]).as_py())
        return Finding("PASS" if complete and domain.any() else "UNOBSERVABLE")
    if tier not in ("A","B"):
        raise ValueError(tier)
    lower = int(tier == "A") if obligation.lower is None else obligation.lower
    upper = obligation.upper
    violating = domain & (counts<lower) if complete else np.zeros(len(counts),dtype=bool)
    if obligation.reliable and upper is not None:
        violating |= domain & (counts>upper)
    if violating.any():
        first = int(violating.argmax())
        return Finding("VIOLATION",int(counts[first]),first)
    return Finding("PASS" if domain.any() and complete else "UNOBSERVABLE")


def fk_domain(data, keys, match="SIMPLE"):
    """MATCH SIMPLE excludes any NULL. FULL excludes all-NULL and rejects partial tuples."""
    if match not in ("SIMPLE","FULL"):
        raise ValueError(match)
    present = np.column_stack([pc.is_valid(data[k]).to_numpy() for k in keys])
    domain = present.all(axis=1)
    partial = (present.any(axis=1) & ~domain) if match == "FULL" else np.zeros(len(domain),dtype=bool)
    return domain, partial
