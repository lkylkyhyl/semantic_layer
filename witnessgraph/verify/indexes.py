"""Revision-local columnar indexes. Row positions are occurrence IDs, never business keys."""
from dataclasses import dataclass
from itertools import count

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from ..config import NORMALIZATION_VERSION

_IDS = count()
type NullBitmap = pa.BooleanArray
type OccurrenceIndex = pa.Int64Array


def qi(name):
    return '"' + name.replace('"', '""') + '"'


def nonnull(keys):
    return " AND ".join(f"{qi(c)} IS NOT NULL" for c in keys) or "TRUE"


def key_sql(keys):
    return ", ".join(f"{qi(c)} AS k{i}" for i,c in enumerate(keys))


@dataclass(frozen=True, slots=True)
class IndexKey:
    source_hash: str
    reader_spec_hash: str
    fold_spec_hash: str
    scope_hash: str
    expression_hash: str
    null_semantics: str = "SQL3VL"
    normalization_version: str = NORMALIZATION_VERSION


@dataclass(slots=True)
class DictionaryEncodedColumn:
    codes: pa.Array
    values: pa.Array
    null_bitmap: NullBitmap
    missing_bitmap: NullBitmap | None = None

    @property
    def ndv(self):
        return len(self.values)


@dataclass(slots=True)
class ValueDomainIndex:
    values: pa.Array

    def lookup(self, candidates):
        """Return codes in this column's dictionary, never codes from another source."""
        return pc.index_in(candidates, value_set=self.values)


@dataclass(slots=True)
class PLI:
    keys: tuple
    groups: pa.Table

    @property
    def positions(self):
        return self.groups["positions"]


@dataclass(slots=True)
class KeyFrequencyIndex:
    keys: tuple
    frequencies: pa.Table
    nulls: int
    max_frequency: int

    @property
    def ndv(self):
        return self.frequencies.num_rows


class ColumnarIndex:
    def __init__(self, data, *, con=None, missing=None, key=None):
        self.key = key
        self.missing = missing or {}
        self.data = data if isinstance(data, pa.Table) else pa.table(data)
        self.rows = self.data.num_rows
        self.owned = con is None
        self.con = con or duckdb.connect(config={"threads": 8})
        self.table = "_wg_idx" + str(next(_IDS))
        self.pos = "__wg_position"
        while self.pos in self.data.column_names:
            self.pos += "_"
        self.occurrences = pa.array(np.arange(self.rows, dtype=np.int64))
        scan = self.data.append_column(self.pos, self.occurrences)
        self.absent = {}
        for i, (name, bitmap) in enumerate(self.missing.items()):
            col = f"__wg_absent_{i}"
            while col in self.data.column_names:
                col += "_"
            self.absent[name] = col
            scan = scan.append_column(col,bitmap)
        self.con.register(self.table, scan)
        self.domains = {}
        self._unique = {}
        self._dict, self._pli, self._freq, self._fd = {}, {}, {}, {}

    @classmethod
    def from_table(cls, table, **kwargs):
        return cls(table.scan(), missing=table.tags.get("missing"), **kwargs)

    @classmethod
    def from_logical(cls, logical, columns=None, **kwargs):
        data = logical.scan(columns)
        missing = {}
        fields = set(data.column_names) - {c for c in data.column_names if c.startswith("__wg_")}
        for name in sorted(fields):
            if any(name not in t.names or name in t.tags.get("missing",{}) for t in logical.family.members):
                chunks = []
                for t in logical.family.members:
                    mask = t.tags.get("missing",{}).get(name)
                    chunks.append(mask if mask is not None else pa.repeat(name not in t.names, t.rows))
                missing[name] = pa.concat_arrays(chunks)
        return cls(data,missing=missing,**kwargs)

    def strict(self, name, alias=""):
        """A two-field SQL key preserves missing and explicit NULL during grouping."""
        value = alias + qi(name)
        if name in self.absent:
            return f"row({alias}{qi(self.absent[name])},{value})"
        return value

    def close(self):
        if self.owned:
            self.con.close()
        else:
            self.con.unregister(self.table)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def column(self, name):
        if name not in self._dict:
            raw_col = self.data[name]
            if pa.types.is_string(raw_col.type) and raw_col.nbytes > (1 << 30):
                raw_col = raw_col.cast(pa.large_string())
            try:
                col = raw_col.combine_chunks()
            except pa.ArrowInvalid:
                col = raw_col.cast(pa.large_string()).combine_chunks()
            if pa.types.is_dictionary(col.type):
                col = pc.dictionary_decode(col)
            nulls = pc.is_null(col, nan_is_null=False)
            absent = self.missing.get(name)
            if absent is not None:
                nulls = pc.and_not(nulls, absent)
            if pa.types.is_nested(col.type):
                x = qi(name)
                # Typed list/struct equality. Each code refers to a single native value.
                q = f"""SELECT {self.pos}, dense_rank() OVER (ORDER BY {x})-1 AS code
                        FROM {self.table} ORDER BY {self.pos}"""
                rank = self.con.sql(q).to_arrow_table()["code"].combine_chunks()
                codes = pc.if_else(pc.is_valid(col), rank, None)
                values = self.con.sql(f"SELECT DISTINCT {x} FROM {self.table} WHERE {x} IS NOT NULL "
                                      f"ORDER BY {x}").to_arrow_table().column(0).combine_chunks()
            else:
                encoded = pc.dictionary_encode(col)
                codes, values = encoded.indices, encoded.dictionary
            self._dict[name] = DictionaryEncodedColumn(codes, values, nulls, absent)
        return self._dict[name]

    def domain(self, name):
        return self.column(name).values

    def value_domain(self, name):
        if name not in self.domains:
            self.domains[name] = ValueDomainIndex(self.domain(name))
        return self.domains[name]

    def unique_pli(self,keys):
        """Cardinality-only PLI via mixed-radix dictionary codes, exact on non-null primitives."""
        keys = tuple(sorted(keys))
        if keys in self._unique:
            return self._unique[keys]
        radix,packed = 1,None
        for k in keys:
            col = self.data[k]
            if col.null_count:
                self._unique[keys] = False
                return False
            if not (pa.types.is_integer(col.type) or pa.types.is_string(col.type)
                    or pa.types.is_large_string(col.type) or pa.types.is_boolean(col.type)):
                result = self.frequencies(keys).max_frequency<=1 and not self.frequencies(keys).nulls
                break
            encoded = self.column(k)
            radix *= encoded.ndv
            if radix>2**63:
                result = self.frequencies(keys).max_frequency<=1
                break
            if packed is None:
                packed = encoded.codes.to_numpy().astype(np.int64)
            else:
                packed *= encoded.ndv
                packed += encoded.codes.to_numpy()
        else:
            result = radix>=self.rows and (len(keys)==1 or np.unique(packed).size==self.rows)
        self._unique[keys] = result
        return result

    def pli(self, keys):
        keys = tuple(keys)
        if keys not in self._pli:
            fragments = [key_sql(keys)]
            fragments.extend(f"{qi(self.absent[k])} AS missing{i}"
                             for i,k in enumerate(keys) if k in self.absent)
            sql = f"SELECT {','.join(fragments)},list({self.pos}) positions FROM {self.table} GROUP BY ALL"
            self._pli[keys] = PLI(keys, self.con.sql(sql).to_arrow_table())
        return self._pli[keys]

    def frequencies(self, keys, guard=None):
        keys = tuple(keys)
        key = (keys,guard) if guard else keys
        if key not in self._freq:
            sql = f"SELECT {key_sql(keys)},count(*) AS freq FROM {self.table} "
            if guard:
                # One histogram per nominated source tuple and predicate, shared
                # across rival targets. Include null groups in the scope size.
                col,value = guard
                data = self.con.sql(sql+f"WHERE {qi(col)} = ? GROUP BY ALL",params=[value]).to_arrow_table()
                rows = pc.sum(data["freq"]).as_py() or 0
                data = data.drop_null()
            else:
                data = self.con.sql(sql+f"WHERE {nonnull(keys)} GROUP BY ALL").to_arrow_table()
                rows = self.rows
            total = pc.sum(data["freq"]).as_py() or 0
            maximum = pc.max(data["freq"]).as_py() or 0
            self._freq[key] = KeyFrequencyIndex(keys, data, rows-total, maximum)
        return self._freq[key]


class IndexCache:
    def __init__(self, con):
        self.con, self.entries = con, {}

    def get(self, key: IndexKey, scan):
        if key not in self.entries:
            self.entries[key] = ColumnarIndex(scan(), key=key, con=self.con)
        return self.entries[key]

    def invalidate(self, scopes):
        for key in tuple(self.entries):
            if key.scope_hash in scopes:
                self.entries.pop(key).close()
