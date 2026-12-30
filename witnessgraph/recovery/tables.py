"""Columnar result and accounting shared by the physical operators."""
from dataclasses import dataclass, field
from pathlib import Path

import pyarrow as pa

from ..ir import Completeness, SourceRef
from ..registry import _RANK
from .detect import Block, Header, Reader


@dataclass(slots=True)
class Accounting:
    physical: int = 0
    accepted: int = 0
    titles: int = 0
    headers: int = 0
    blanks: int = 0
    footers: int = 0
    rejected: int = 0
    conversion_errors: int = 0

    @property
    def metadata(self):
        return self.titles + self.headers + self.blanks + self.footers

    def check(self):
        if self.physical != self.accepted + self.metadata + self.rejected:
            raise ValueError("physical record conservation failed")
        if min(self.physical, self.accepted, self.metadata, self.rejected, self.titles,
               self.headers, self.blanks, self.footers, self.conversion_errors) < 0:
            raise ValueError("negative record count")
        return self


@dataclass(slots=True)
class Table:
    source: SourceRef
    headers: tuple[Header, ...]
    block: Block
    rows: int
    data: pa.Table | None = None
    reader: Reader | None = None
    sheet: str = ""
    sheet_ordinal: int = 0
    number: int = 0
    types: tuple = ()
    units: tuple = ()
    row_ids: pa.Array | None = None
    parquet: Path | None = None
    tags: dict = field(default_factory=dict)

    @property
    def names(self):
        return tuple(h.name for h in self.headers)

    @property
    def locator(self):
        return self.source.path, self.sheet_ordinal, self.number

    def scan(self, columns=None):
        if self.data is None and self.parquet:
            import pyarrow.parquet as pq
            raw = {h.name: h.raw for h in self.headers}
            selected = tuple(columns) if columns is not None else self.names
            with pq.ParquetFile(self.parquet) as file:
                tbl = file.read(columns=[raw[k] for k in selected]).rename_columns(selected)
            for idx_c, fld in enumerate(tbl.schema):
                if (pa.types.is_string(fld.type) or pa.types.is_large_string(fld.type)) and tbl.column(idx_c).nbytes > (1 << 30):
                    tbl = tbl.set_column(idx_c, fld.name, tbl.column(idx_c).cast(pa.large_string()))
            return tbl
        if self.data is None:
            raise ValueError("unavailable table")
        return self.data.select(columns) if columns is not None else self.data


@dataclass(slots=True)
class Recovery:
    source: SourceRef
    tables: list[Table] = field(default_factory=list)
    counts: Accounting = field(default_factory=Accounting)
    status: str = "OK"
    metadata: dict = field(default_factory=dict)
    alternatives: tuple = ()

    @property
    def completeness(self):
        if self.status in ("EMPTY_NO_HEADER","REGISTERED_UNSUPPORTED","REGISTERED_CODE",
                           "NO_DATA_BLOCK","DECODE_FAILED"):
            return Completeness.ABSENT
        level = self.source.completeness
        if self.counts.rejected or self.counts.conversion_errors or self.metadata.get("partial"):
            level = min(level, Completeness.PARTIAL, key=_RANK.get)
        if not self.counts.accepted and self.tables:
            level = min(level, Completeness.SCHEMA_ONLY, key=_RANK.get)
        return level
