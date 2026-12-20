"""P3. Group by actual typed dependencies and retain a reversible occurrence map."""
from dataclasses import dataclass

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from ..sql import bindings
from .indexes import qi

_NONLINEAR = {"ROUND", "CAP", "FLOOR", "NONLINEAR", "THRESHOLD", "COUNT_DISTINCT", "ORDERED",
              "UNRESOLVED_BOUNDARY", "MIXED_SCOPE", "NONDETERMINISTIC"}


@dataclass(frozen=True, slots=True)
class SignatureSpec:
    predicates: tuple
    participation: tuple = ()
    blocking: tuple = ()
    context: tuple = ()
    policies: tuple = ()
    outputs: tuple = ()
    measures: tuple = ()
    business_id: str | None = None
    scope: str = ""
    deterministic: bool = True
    closed: bool = True
    row_state: bool = False
    reductions: tuple = ()

    @property
    def dependencies(self):
        return tuple(dict.fromkeys(self.predicates + self.participation + self.blocking +
                                   self.context + self.policies + self.outputs))

    @property
    def safe(self):
        return self.closed and self.deterministic and not self.row_state

    @property
    def linear(self):
        return self.safe and not _NONLINEAR.intersection(self.reductions)


@dataclass(slots=True)
class SignatureGroups:
    table: pa.Table
    source: object
    spec: SignatureSpec
    position_to_group: np.ndarray
    weights: np.ndarray
    compressed: bool

    @property
    def scope(self):
        return self.spec.scope

    @property
    def count(self):
        return self.table.num_rows

    def facts(self):
        cols = list(self.spec.dependencies) if self.compressed else self.source.data.column_names
        missing = ["__missing_" + name for name in cols if name in self.source.missing]
        return self.table.select([*cols, *missing, "__sig"])

    def linear_sum(self, con, matches, targets, measure, alpha, beta):
        if measure not in self.spec.measures or (not self.spec.linear and matches is None):
            raise ValueError("restore occurrences before nonlinear reduction")
        if matches is None or matches.groups is not self or matches.pairs is None:
            raise ValueError("linear reduction needs the matching occurrence postings")
        exact = lambda t: pa.types.is_integer(t) or pa.types.is_decimal(t) or pa.types.is_null(t)
        if not all(exact(t) for t in (targets[alpha].type, targets[beta].type, self.source.data[measure].type)):
            raise TypeError("use exact scaled coefficients")
        target = targets.append_column("__tid",pa.array(np.arange(targets.num_rows)))
        a, b = qi(alpha), qi(beta)
        total, valid = "__sum_" + measure, "__count_" + measure
        if self.compressed and self.spec.linear and {total, valid} <= set(self.table.column_names):
            # SQL NULL propagates through a*x+b, including when a is zero.
            # Preserve every target occurrence, and add b only for contributing x.
            try:
                with bindings(con, groups=self.table, pairs=matches.pairs, targets=target) as (g,p,t):
                    return con.execute(f"""SELECT sum(t.{a}*g.{qi(total)} + t.{b}*g.{qi(valid)})
                          FROM {g} g JOIN {p} p USING(__sig)
                          JOIN {t} t USING(__tid)""").fetchall()[0][0]
            except duckdb.OutOfRangeException:
                # Reassociation can overflow an intermediate even when the row form fits.
                pass
        pairs = matches.restore()
        rows = pa.table({"x": pc.take(self.source.data[measure], pairs["__rid"]), "__tid": pairs["__tid"]})
        with bindings(con, rows=rows, targets=target) as (r,t):
            return con.execute(f"""SELECT sum(t.{a}*r.x + t.{b})
                FROM {r} r JOIN {t} t USING(__tid)""").fetchall()[0][0]


def group_facts(index, spec, *, force_rows=False):
    cols = spec.dependencies
    if not spec.safe or force_rows:
        n = index.rows
        pos = np.arange(n)
        data = index.data.append_column("__sig",pa.array(pos)).append_column("__weight",pa.repeat(1,n))
        for name, bitmap in index.missing.items():
            data = data.append_column("__missing_"+name,bitmap)
        return SignatureGroups(data,index,spec,pos,np.ones(n,dtype=np.int64),False)
    proj = [qi(name) for name in cols]
    # Explicit missing-key state, when relevant, must be in the grouping key.
    source = index.table
    proj.extend(f"{qi(index.absent[n])} AS {qi('__missing_'+n)}" for n in cols if n in index.absent)
    pos = index.pos
    proj += [f"list({pos} ORDER BY {pos}) AS __positions", "count(*) AS __weight", f"min({pos}) AS __first"]
    if spec.business_id:
        proj.append(f"list({qi(spec.business_id)} ORDER BY {pos}) AS __business_ids")
    if spec.linear:
        for col in spec.measures:
            dtype = index.data[col].type
            if not (pa.types.is_integer(dtype) or pa.types.is_decimal(dtype) or pa.types.is_null(dtype)):
                raise TypeError(f"additive measure {col} needs exact decimal or integer input")
            proj.append(f"sum({qi(col)}) AS {qi('__sum_'+col)}")
            proj.append(f"count({qi(col)}) AS {qi('__count_'+col)}")
    sql = f"SELECT {','.join(proj)} FROM {source} GROUP BY ALL HAVING count(*)>0 ORDER BY __first"
    grouped = index.con.sql(sql).to_arrow_table()
    grouped = grouped.append_column("__sig",pa.array(np.arange(grouped.num_rows)))
    positions = grouped["__positions"].combine_chunks()
    ids = np.empty(index.rows,dtype=np.int64)
    ids[pc.list_flatten(positions).to_numpy()] = pc.list_parent_indices(positions).to_numpy()
    return SignatureGroups(grouped,index,spec,ids,grouped["__weight"].to_numpy(),True)


@dataclass(slots=True)
class MatchResult:
    groups: SignatureGroups
    pairs: pa.Table | None
    counts: np.ndarray
    histogram: dict
    plan: str

    @classmethod
    def build(cls, groups, pairs, plan, counts=None):
        if counts is None:
            counts = np.bincount(pairs["__sig"].to_numpy(), minlength=groups.count)
        m, inverse = np.unique(counts,return_inverse=True)
        if groups.weights.sum() < 2**53:
            h = np.bincount(inverse,weights=groups.weights,minlength=len(m)).astype(np.int64)
        else:
            order = np.argsort(inverse,kind="stable")
            starts = np.r_[0, np.flatnonzero(np.diff(inverse[order]))+1]
            h = np.add.reduceat(groups.weights[order],starts,dtype=np.int64)
        return cls(groups,pairs,counts,dict(zip(m.tolist(),h.tolist())),plan)

    @property
    def total(self):
        return sum(k*v for k,v in self.histogram.items())

    @property
    def zero(self):
        return self.histogram.get(0,0)

    @property
    def multi(self):
        return sum(n for k,n in self.histogram.items() if k>1)

    def restore(self):
        """Return the exact bag (source position, target position, optional business IDs)."""
        groups, pairs = self.groups, self.pairs
        # Expand group offsets, then take each Arrow column independently. This also
        # preserves typed NULL and nested business IDs that Arrow hash joins cannot carry.
        if pairs is None:
            raise ValueError("counts-only verification has no target postings")
        weights = groups.weights
        group_ids = pairs["__sig"].to_numpy()
        repeats = weights[group_ids]
        first = weights.cumsum()-weights
        offsets = first[group_ids] - (repeats.cumsum()-repeats)
        pair_rows = np.repeat(np.arange(len(group_ids)),repeats)
        rid = np.argsort(groups.position_to_group, kind="stable")[
            np.arange(len(pair_rows)) + offsets[pair_rows]]
        out = {"__sig":group_ids[pair_rows], "__rid":rid}
        if groups.spec.business_id:
            out["__source_id"] = pc.take(groups.source.data[groups.spec.business_id],rid)
        for name in pairs.column_names:
            if name != "__sig":
                out[name] = pc.take(pairs[name],pair_rows)
        return pa.table(out)

    def occurrence_counts(self):
        return self.counts[self.groups.position_to_group]
