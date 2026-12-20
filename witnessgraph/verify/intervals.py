"""P7. Ordered range blocking on mandatory typed inequalities only."""
from dataclasses import dataclass
import re

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from ..config import MAX_INDEX_BYTES
from ..sql import bindings
from .masks import failure_masks
from .signatures import MatchResult

_COLUMN = r'([xy])\.(?:"((?:[^"]|"")+)"|(\w+))'
_BOUND = re.compile(r'\s*' + _COLUMN + r'\s*(<=|>=|<|>)\s*' + _COLUMN + r'\s*', re.I)


def _values(col, positions):
    values = pc.take(col, pa.array(positions))
    if pa.types.is_date32(col.type):
        values = values.cast(pa.int32())
    elif pa.types.is_temporal(col.type):
        values = values.cast(pa.int64())
    return values.to_numpy()


@dataclass(slots=True)
class OrderedRange:
    starts: np.ndarray
    widths: np.ndarray
    positions: np.ndarray
    targets: np.ndarray
    atoms: tuple
    common: int

    @property
    def count(self):
        return int(self.widths.sum())

    def __call__(self, replay, subsets):
        # Expand only the intervals' exact postings. All other atoms are evaluated on these pairs.
        tid = np.repeat(self.targets,self.widths)
        shift = self.starts - (self.widths.cumsum()-self.widths)
        offsets = np.arange(len(tid)) + np.repeat(shift,self.widths)
        pairs = pa.table({"__sig":self.positions[offsets], "__tid":tid})
        other = [(j,a) for j,a in enumerate(self.atoms)
                 if not self.common & (1 << j) and any(s & (1 << j) for s in subsets)]
        terms = "".join(f",({a}) IS TRUE AS __p{j}" for j,a in other)
        with bindings(replay.con,ordered=pairs) as (name,):
            data = replay.con.sql(f"""SELECT {replay.terms}{terms} FROM {name} p
                       JOIN {replay.x} x ON p.__sig=x.__sig
                       JOIN {replay.y} y ON p.__tid=y.__tid""").to_arrow_table()
        result = {}
        if other:
            masks = failure_masks(data.columns[-len(other):])
            data = data.select(range(data.num_columns-len(other)))
        for subset in subsets:
            mask = sum(1 << i for i,(j,_) in enumerate(other) if subset & (1 << j))
            hit = data.filter(pa.array((masks & mask)==0)) if mask else data
            result[subset] = MatchResult.build(replay.groups,hit,"P7")
        return result


def _same_ticks(a,b):
    return a == b or (pa.types.is_timestamp(a) and pa.types.is_timestamp(b)
                      and bool(a.tz) and bool(b.tz) and a.unit == b.unit)


def ordered_range(replay, atoms, common):
    """Compile one safe interval and leave unrelated predicates to exact SQL replay."""
    facts = replay.groups.table
    targets = replay.targets
    if (facts.num_rows + targets.num_rows)*64 > MAX_INDEX_BYTES:
        return None
    sides = {}
    for j, atom in enumerate(atoms):
        m = _BOUND.fullmatch(atom) if common & (1 << j) else None
        if m and m[1].lower() != m[5].lower():
            name, op, bound = (m[2] or m[3]).replace('""','"'), m[4], (m[6] or m[7]).replace('""','"')
            if m[1].lower() == "y":
                name, bound, op = bound, name, op.translate(str.maketrans("<>","><"))
            sides.setdefault(name, {})[op[0]] = (bound, len(op) == 2, 1 << j)
    for name, bounds in sides.items():
        if len(bounds) < 2:
            continue
        lo, closed_left, a = bounds[">"]
        hi, closed_right, b = bounds["<"]
        dtype = facts[name].type
        if not (pa.types.is_integer(dtype) or pa.types.is_date(dtype) or pa.types.is_timestamp(dtype)):
            continue
        if not _same_ticks(dtype,targets[lo].type) or not _same_ticks(dtype,targets[hi].type):
            continue
        valid = np.flatnonzero(pc.is_valid(facts[name]).to_numpy())
        x = _values(facts[name],valid)
        perm = np.argsort(x, kind="stable")
        values = x[perm]
        y = np.flatnonzero(pc.and_(pc.is_valid(targets[lo]),pc.is_valid(targets[hi])).to_numpy())
        starts = np.searchsorted(values,_values(targets[lo],y),side="left" if closed_left else "right")
        stops = np.searchsorted(values,_values(targets[hi],y),side="right" if closed_right else "left")
        return OrderedRange(starts,np.maximum(stops-starts,0),valid[perm],y,atoms,a|b)
    return None
