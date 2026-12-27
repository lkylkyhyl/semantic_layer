"""P1 and P2. Only histograms or bounded conflict witnesses cross into Python."""
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations

import pyarrow as pa

from ..config import APPROX_FD_ERROR, NON_NULL_ROWS, REPEATED_GROUPS, REPEAT_SUPPORT
from ..sql import bindings
from .indexes import nonnull

STRICT_NULL = "STRICT_NULL"
NON_NULL_SUPPORT = "NON_NULL_SUPPORT"


def ratio(n, d):
    return Fraction(n, d) if d else None


def ucc(index, keys, *, primary=True, nulls_distinct=True):
    if not index.rows or not keys:
        return False
    if primary and tuple(keys) not in index._freq:
        return index.unique_pli(keys)
    if not primary and not nulls_distinct:
        return index.pli(keys).groups.num_rows == index.rows
    freq = index.frequencies(keys)
    return (not primary or not freq.nulls) and freq.max_frequency <= 1


def minimal_ucc(index, keys, *, primary=True, nulls_distinct=True):
    keys = tuple(keys)
    return ucc(index, keys, primary=primary, nulls_distinct=nulls_distinct) and all(
        not ucc(index, keys[:i]+keys[i+1:], primary=primary, nulls_distinct=nulls_distinct) for i in range(len(keys)))


def minimal_uccs(index, columns=None, width=3):
    candidates = tuple(index.data.column_names if columns is None else columns)
    found = []
    for n in range(1,min(width,len(candidates))+1):
        for key in combinations(candidates,n):
            if not any(prev.issubset(key) for prev in found) and ucc(index,key):
                found.append(frozenset(key))
                yield key


@dataclass(frozen=True, slots=True)
class FD:
    policy: str
    rows: int
    groups: int
    errors: int
    epsilon: Fraction | None
    repeat_support: Fraction | None
    repeated_groups: int
    nonnull_support: Fraction | None
    nonnull_rows: int
    value_ndv: int

    @property
    def weak_candidate(self):
        return (self.epsilon is not None and self.epsilon <= APPROX_FD_ERROR
                and self.repeat_support >= REPEAT_SUPPORT and self.repeated_groups >= REPEATED_GROUPS
                and self.nonnull_rows >= NON_NULL_ROWS)


def fd(index, keys, value):
    keys = tuple(keys)
    cache = (keys, value)
    if cache in index._fd:
        return index._fd[cache]
    ids = ", ".join(f"k{i}" for i in range(len(keys)))
    projection = ", ".join(f"{index.strict(k)} AS k{i}" for i,k in enumerate(keys))
    target = index.strict(value)
    valid = nonnull((*keys,value))
    # The typed joint histogram is shared by both NULL policies.
    sql = f"""WITH pairs AS MATERIALIZED (
       SELECT {projection}, {target} AS v, {valid} AS valid, count(*) n
       FROM {index.table} GROUP BY ALL
    ), by_key AS (
       SELECT {ids}, sum(n) AS total, max(n) AS mode_count,
              sum(n) FILTER (WHERE valid) AS good, max(n) FILTER (WHERE valid) AS good_mode
       FROM pairs GROUP BY ALL
    )
    SELECT count(*), sum(total-mode_count), sum(total) FILTER (WHERE total>=2),
           count(*) FILTER (WHERE total>=2), count(good), sum(good-good_mode),
           sum(good) FILTER (WHERE good>=2), count(*) FILTER (WHERE good>=2), sum(good),
           (SELECT count(distinct v) FROM pairs),
           (SELECT count(distinct v) FROM pairs WHERE valid)
    FROM by_key"""
    vals = index.con.execute(sql).fetchall()[0]
    g, e, r, s, g1, e1, r1, s1, n, d, d1 = (x or 0 for x in vals)
    nn = ratio(n, index.rows)
    result = {
        STRICT_NULL: FD(STRICT_NULL,index.rows,g,e,ratio(e,index.rows),ratio(r,index.rows),s,nn,n,d),
        NON_NULL_SUPPORT: FD(NON_NULL_SUPPORT,n,g1,e1,ratio(e1,n),ratio(r1,index.rows),s1,nn,n,d1),
    }
    index._fd[cache] = result
    return result


def difference_sets(index, keys, *, dependent=None, limit=256):
    """A star per conflicting cluster suffices to extract valid separating witnesses in O(n)."""
    by = ", ".join(f"{index.strict(k)} AS k{i}" for i,k in enumerate(keys))
    on = " AND ".join(f"{index.strict(k, 'x.')} IS NOT DISTINCT FROM g.k{i}" for i,k in enumerate(keys))
    def diff(k):
        return f"{index.strict(k,'x.')} IS DISTINCT FROM {index.strict(k,'y.')}"
    cols = index.data.column_names
    differs = ", ".join(map(diff,cols))
    test = f"AND {diff(dependent)}" if dependent else ""
    pos = index.pos
    sql = f"""WITH groups_ AS (SELECT {by}, min({pos}) first_id
                 FROM {index.table} GROUP BY ALL HAVING count(*)>1)
       SELECT {differs}
       FROM {index.table} x JOIN groups_ g ON {on}
       JOIN {index.table} y ON y.{pos}=g.first_id WHERE x.{pos}<>y.{pos} {test}
       ORDER BY x.{pos} LIMIT {int(limit)}"""
    return [frozenset(k for k, differs in zip(cols, row) if differs) for row in index.con.execute(sql).fetchall()]


@dataclass(frozen=True, slots=True)
class JoinStats:
    histogram: dict[int, int]
    pairs: int
    zero: int
    multi: int
    max_fanout: int
    left_rows: int
    ind_key: Fraction | None
    ind_row: Fraction | None
    nulls: int

    @property
    def left_join(self):
        return self.pairs + self.zero


def _compatible(left, right):
    if left == right or pa.types.is_null(left) or pa.types.is_null(right):
        return True
    if pa.types.is_dictionary(left):
        left = left.value_type
    if pa.types.is_dictionary(right):
        right = right.value_type
    if left == right or pa.types.is_integer(left) and pa.types.is_integer(right):
        return True
    if pa.types.is_decimal(left) and pa.types.is_decimal(right):
        integral = max(left.precision - left.scale, right.precision - right.scale)
        return integral + max(left.scale, right.scale) <= 38
    return (pa.types.is_string(left) or pa.types.is_large_string(left)) and (
        pa.types.is_string(right) or pa.types.is_large_string(right))


def equality_join(left, right, left_keys, right_keys, *, guard=None):
    if len(left_keys) != len(right_keys) or not left_keys:
        raise ValueError("incomplete tuple key")
    for a,b in zip(left_keys,right_keys):
        if not _compatible(left.data[a].type, right.data[b].type):
            raise TypeError("typed join requires explicit lossless normalization")
    l, r = left.frequencies(left_keys,guard), right.frequencies(right_keys)
    on = " AND ".join(f"l.k{i}=r.k{i}" for i in range(len(left_keys)))
    con = left.con
    with bindings(con, l=l.frequencies, r=r.frequencies) as (lt,rt):
        # Join frequency tables, never the cartesian product of occurrence groups.
        rows = con.execute(f"""SELECT coalesce(r.freq,0) m, sum(l.freq) n, count(*) distinct_keys
                 FROM {lt} l LEFT JOIN {rt} r ON {on} GROUP BY 1 ORDER BY 1""").fetchall()
    hist = {m:n for m,n,_ in rows}
    if l.nulls:
        hist[0] = l.nulls + hist.get(0,0)
    zero = hist.get(0,0)
    count = sum(hist.values()) if guard else left.rows
    return JoinStats(hist, sum(m*n for m,n in hist.items()), zero,
                     sum(n for m,n in hist.items() if m>1), max(hist,default=0), count,
                     ratio(sum(k for m,_,k in rows if m),l.ndv),
                     ratio(count-zero,count-l.nulls), l.nulls)
