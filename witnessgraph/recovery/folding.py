"""F1. Physical blocking, typed bag union, independent event identity and reader bindings."""
from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum
from fnmatch import fnmatchcase
import glob
import os
from pathlib import Path, PurePosixPath
import re

import duckdb
import numpy as np
import pyarrow as pa

from ..config import ALIGN_JACCARD
from .detect import column_anchors
from .tables import Table


class FamilyType(StrEnum):
    DISJOINT_PARTITIONS = "DISJOINT_PARTITIONS"
    OVERLAPPING_WINDOWS = "OVERLAPPING_WINDOWS"
    SNAPSHOT_VERSIONS = "SNAPSHOT_VERSIONS"
    REPLICATES = "REPLICATES"
    RELATED_SOURCES = "RELATED_SOURCES"
    UNRESOLVED = "UNRESOLVED"


def path_template(path):
    p = PurePosixPath(path)
    return re.sub(r"(?:\d{4}-\d\d-\d\d|\d+)", "#", str(p.parent)) + "/" + re.sub(
        r"\d+|(?<=[_-])[A-Za-z]+(?=\.|$)", "*", p.name)


def _reader(t):
    if t.reader:
        return (t.reader.delimiter, t.reader.encoding, t.block.start, t.block.depth)
    return (t.source.kind, t.sheet, t.number)


def _compatible(a, b):
    left, right = set(a.names), set(b.names)
    if not left or len(left & right) < ALIGN_JACCARD * len(left | right):
        return False
    for prop in ("types", "units"):
        la = dict(zip(a.names, getattr(a, prop)))
        lb = dict(zip(b.names, getattr(b, prop)))
        if any(la[x] and lb[x] and la[x] != lb[x] for x in la.keys() & lb.keys()):
            return False
    return True


@dataclass(slots=True)
class PhysicalFileFamily:
    members: tuple[Table, ...]
    template: str
    alternatives: tuple = ("DISTINCT",)

    @property
    def manifest(self):
        return tuple(t.source.path for t in self.members)

    @property
    def versions(self):
        return tuple(dict.fromkeys((t.names, t.types, t.units) for t in self.members))


def fold_families(tables):
    buckets = defaultdict(list)
    signatures = {}
    for t in sorted(tables, key=lambda t: t.locator):
        parent = path_template(t.source.path).rsplit("/", 1)[0]
        key = t.source.kind, parent, _reader(t)
        choices = buckets[key]
        for group in choices:
            versions = signatures[group[0].locator]
            signature = t.names, t.types, t.units
            if signature in versions or all(_compatible(x, t) for x in versions.values()):
                group.append(t)
                versions.setdefault(signature, t)
                break
        else:
            choices.append([t])
            signatures[t.locator] = {(t.names,t.types,t.units):t}
    result = []
    for groups in buckets.values():
        for group in groups:
            patterns = {path_template(t.source.path) for t in group}
            template = path_template(group[0].source.path)
            if len(patterns) > 1:
                template = str(PurePosixPath(template).with_name("*" + PurePosixPath(template).suffix))
            result.append(PhysicalFileFamily(tuple(group), template))
    return result


def _constant(s, n):
    return pa.DictionaryArray.from_arrays(pa.array(np.zeros(n, dtype=np.int32)), pa.array([str(s)]))


@dataclass(slots=True)
class LogicalSourceView:
    family: PhysicalFileFamily

    @property
    def rows(self):
        return sum(t.rows for t in self.family.members)

    def scan(self, columns=None, provenance=None):
        members = self.family.members
        names = tuple(dict.fromkeys(name for t in members for name in t.names)) if columns is None else tuple(columns)
        chunks, versions = [], {}
        for t in members:
            path, sheet, block = t.locator
            physical = t.names
            available = set(physical)
            selected = [name for name in names if name in available]
            data = t.scan(selected)
            version = versions.setdefault((physical,t.types,t.units),len(versions))
            def absent_fields():
                absent = [x for x in names if x not in available]
                if absent:
                    return pa.repeat(pa.scalar(absent,type=pa.list_(pa.string())),t.rows)
                offsets = pa.array(np.zeros(t.rows+1,dtype=np.int32))
                return pa.ListArray.from_arrays(offsets,pa.array([],type=pa.string()))
            extra = {"__wg_file_id": lambda: _constant(path,t.rows),
                     "__wg_sheet_id": lambda: pa.repeat(sheet,t.rows),
                     "__wg_block_id": lambda: pa.repeat(block,t.rows),
                     "__wg_row_id": lambda: t.row_ids if t.row_ids is not None else pa.array(np.arange(t.rows)+t.block.body),
                     "__wg_partition": lambda: _constant(PurePosixPath(path).stem,t.rows),
                     "__wg_version": lambda: pa.repeat(version,t.rows),
                     "__wg_field_absent": absent_fields}
            fields = extra.keys() if provenance is None else provenance
            if not set(fields).isdisjoint(names):
                raise ValueError("provenance column collision")
            chunks.append(pa.table({**{n:data[n] for n in selected}, **{n:extra[n]() for n in fields}}))
        union = pa.concat_tables(chunks, promote_options="permissive")
        if union.num_rows != self.rows:
            raise ValueError("bag cardinality changed")
        return union


@dataclass(slots=True)
class CanonicalEventView:
    kind: FamilyType
    logical: LogicalSourceView
    overlap: int | None = None
    conflicts: int = 0
    data: pa.Table | None = None


def _quote(x):
    return '"' + x.replace('"', '""') + '"'


def canonical_events(logical, key=(), *, certified=False, priority=None, disjoint=False, related=False,
                     payload=None, con=None):
    """Uncertified keys diagnose overlap only. Conflicting payloads retain the bag."""
    if disjoint:
        return CanonicalEventView(FamilyType.DISJOINT_PARTITIONS, logical, 0)
    members = logical.family.members
    replicas = len(members) > 1 and len({(t.source.sha256,t.sheet,t.block) for t in members}) == 1
    base = FamilyType.REPLICATES if replicas else FamilyType.RELATED_SOURCES if related else FamilyType.UNRESOLVED
    if not key:
        return CanonicalEventView(base, logical)
    owned = con is None
    con = con or duckdb.connect(config={"threads": 8})
    names = list(dict.fromkeys(n for t in members for n in t.names))
    if payload is None:
        payload = [x for x in names if x not in key]
    data = logical.scan() if certified else logical.scan(key,provenance=("__wg_file_id",))
    events = f"_wg_events_{id(data)}"
    ranks_name = None
    con.register(events, data)
    keys = ", ".join(map(_quote, key))
    valid = " AND ".join(f"{_quote(k)} IS NOT NULL" for k in key)
    try:
        fields = [_quote(n) for n in payload]
        for name in payload if certified else ():
            if any(name not in m.names for m in members):
                text = name.replace("'", "''")
                fields.append(f"list_contains(__wg_field_absent,'{text}')")
        row = "row(" + ",".join(fields) + ")" if fields else "1"
        variants = f"count(distinct {row})" if certified else "1"
        overlap, conflicts, nonnull = con.sql(f"""
          SELECT coalesce(sum(n-1) FILTER (WHERE files>1),0), count(*) FILTER (WHERE variants>1),
                 coalesce(sum(n),0)
          FROM (SELECT count(*) n, count(distinct __wg_file_id) files, {variants} variants
                FROM {events} WHERE {valid} GROUP BY {keys})""").fetchall()[0]
        kind = base
        if priority is not None:
            kind = FamilyType.SNAPSHOT_VERSIONS
        elif overlap and not replicas:
            kind = FamilyType.OVERLAPPING_WINDOWS
        elif certified and not overlap and not replicas and nonnull == logical.rows:
            kind = FamilyType.DISJOINT_PARTITIONS
        result = CanonicalEventView(kind, logical, overlap, conflicts)
        if not certified or nonnull != logical.rows or (conflicts and priority is None):
            return result
        rid = "row(__wg_file_id,__wg_sheet_id,__wg_block_id,__wg_row_id)"
        order = rid
        if priority is not None:
            if set(priority) != set(logical.family.manifest) or len(set(priority.values())) != len(priority):
                raise ValueError("version order must resolve every member")
            ranks = pa.table({"__wg_file_id": list(priority), "__wg_rank": list(priority.values())})
            ranks_name = f"_wg_priority_{id(ranks)}"
            con.register(ranks_name,ranks)
            order = "__wg_rank DESC, " + rid
            if conflicts:
                unresolved = con.sql(f"""
                    WITH latest AS (SELECT * FROM {events} JOIN {ranks_name} USING (__wg_file_id)
                       QUALIFY __wg_rank = max(__wg_rank) OVER (PARTITION BY {keys}))
                    SELECT EXISTS(SELECT 1 FROM latest GROUP BY {keys} HAVING {variants}>1)
                    """).fetchall()[0][0]
                if unresolved:
                    return result
        source = events if priority is None else f"{events} JOIN {ranks_name} USING (__wg_file_id)"
        projection = ", ".join(f"first({_quote(n)} ORDER BY {order}) AS {_quote(n)}" for n in names)
        result.data = con.sql(f"""
            SELECT {projection}, list({rid} ORDER BY {rid}) AS __wg_lineage
            FROM {source} GROUP BY {keys} ORDER BY {keys}""").to_arrow_table()
        return result
    finally:
        con.unregister(events)
        if ranks_name is not None:
            con.unregister(ranks_name)
        if owned:
            con.close()


@dataclass(frozen=True, slots=True)
class PhysicalBinding:
    path: str
    members: tuple[Table, ...]

    @property
    def contributions(self):
        return {t.source.path: t.rows for t in self.members}

    @property
    def anchors(self):
        # Multi-file readers inject provenance; pandas can overwrite a
        # physical source_file and DuckDB reserves filename during a union.
        reserved = ("source_file", "filename") if len(self.members) > 1 else ()
        return column_anchors(self.members[0].headers, reserved=reserved)

    def verify(self, root, resolve, actual):
        expected = self.contributions
        if len(self.members) == 1:
            matches = {self.path} if (Path(root)/self.path).is_file() else set()
        else:
            matches = {x.replace("\\","/") for x in glob.glob(self.path,root_dir=root)}
            if matches != {x.replace("\\","/") for x in resolve(self.path) or ()}:
                raise ValueError(f"reader resolution differs for {self.path}")
        if set(expected) != matches or expected != actual:
            raise ValueError(f"reader membership or contribution mismatch for {self.path}")


def compile_physical_family(family, root, resolve):
    """Split until each glob is exactly representable. Actual row counts are checked at G8."""
    parts = defaultdict(list)
    for t in family.members:
        path = PurePosixPath(t.source.path)
        bounded = t.tags.get("bounded") or t.block.stop is not None
        can_glob = (t.source.kind in ("csv","tsv") and t.reader is not None
                    and not (t.row_ids is not None and bounded) and not t.tags.get("read_header_row"))
        # A glob has just one skiprows/nrows pair. In particular, a footer
        # need not be separated from the body by an empty record.
        end = "blank" if t.tags.get("blank_boundary") else t.rows if bounded else None
        layout = (tuple(h.raw for h in t.headers), t.row_ids is not None, end, bool(t.tags.get("ragged")))
        parts[path.parent,_reader(t),t.names,layout,None if can_glob else t.locator].append(t)
    listings = {}

    def split(tables):
        files = {t.source.path for t in tables}
        if len(tables) == 1:
            path = tables[0].source.path
            if not (Path(root)/path).is_file():
                raise ValueError(f"unresolved physical path {path}")
            yield PhysicalBinding(path, tuple(tables))
            return
        prefix = os.path.commonprefix(sorted(files))
        suffix = os.path.commonprefix([x[::-1] for x in sorted(files)])[::-1]
        suffix = suffix[-min(len(suffix), min(map(len,files))-len(prefix)):] if suffix else ""
        pat = glob.escape(prefix) + "*" + glob.escape(suffix)
        parent = PurePosixPath(tables[0].source.path).parent
        if parent not in listings:
            with os.scandir(Path(root)/parent) as entries:
                listings[parent] = [(parent/e.name).as_posix() for e in entries]
        matches = {x for x in listings[parent] if fnmatchcase(x,pat) and
                   (not PurePosixPath(x).name.startswith(".") or PurePosixPath(pat).name.startswith("."))}
        if matches == files == {x.replace("\\","/") for x in resolve(pat) or ()}:
            yield PhysicalBinding(pat, tuple(tables))
            return
        children = defaultdict(list)
        for t in tables:
            children[t.source.path[len(prefix):len(prefix)+1]].append(t)
        for child in children.values():
            yield from split(child)
    return [binding for group in parts.values() for binding in split(group)]
