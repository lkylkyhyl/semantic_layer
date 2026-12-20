"""R3–R5. Preserve nested values, path identity, text anchors and unsupported resources."""
from decimal import Decimal
import json
import re

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from ..canonical import canonical_json
from ..config import ENCODINGS
from .json_records import read_array
from .detect import Block, compose_header
from .tables import Accounting, Recovery, Table


def read_parquet(registry, ref):
    path = registry.root / ref.path
    with pq.ParquetFile(path) as pf:
        n = pf.metadata.num_rows
        schema = pf.schema_arrow
        groups = [pf.metadata.row_group(i).num_rows for i in range(pf.num_row_groups)]
    headers = compose_header([schema.names], len(schema))
    t = Table(ref, headers, Block(0, 0, n, len(schema)), n, parquet=path, types=tuple(map(str, schema.types)))
    return Recovery(ref, [t], Accounting(n, n), metadata={"row_groups": groups, "schema": str(schema)})


def _json_array(values):
    try:
        return pa.array(values), False
    except (pa.ArrowInvalid, pa.ArrowTypeError, OverflowError):
        # Heterogeneous JSON scalars have no lossless common Arrow primitive.
        return pa.array([None if x is None else canonical_json(x) for x in values]), True


def read_json(registry, ref, con=None):
    path = registry.root / ref.path
    with path.open(encoding="utf-8-sig") as f:
        if f.read(4096).lstrip().startswith("["):
            result = read_array(path,ref,con)
            if result is not None:
                return result
        f.seek(0)
        obj = json.load(f, parse_float=Decimal)
    if isinstance(obj, list):
        rows = obj if all(isinstance(r, dict) for r in obj) else [{"value": x} for x in obj]
        layout = "records" if rows is obj else "list"
    elif isinstance(obj, dict) and all(not isinstance(v, (list, dict)) for v in obj.values()):
        rows = [{"key": k, "value": v} for k, v in obj.items()]
        layout = "dictionary"
    else:
        rows = [obj] if isinstance(obj, dict) else [{"value": obj}]
        layout = "object"
    keys = list(dict.fromkeys(k for row in rows for k in row))
    stats, arrays, missing, paths, encoded = {}, [], {}, [], []
    for key in keys:
        values = [row.get(key) for row in rows]
        absent = pa.array([key not in row for row in rows])
        array, mixed = _json_array(values)
        if mixed:
            encoded.append(key)
        if pa.types.is_nested(array.type):
            paths.append((key, str(array.type)))
        missing[key] = absent
        m = pc.sum(absent).as_py() or 0
        stats[key] = dict(missing=m, null=array.null_count-m, empty_array=sum(x == [] for x in values))
        arrays.append(array)
    headers = compose_header([keys], len(keys))
    if not arrays and rows:
        data = pa.table({"__wg_parent": pa.array(range(len(rows)))}).drop(["__wg_parent"])
    else:
        data = pa.Table.from_arrays(arrays, names=[h.name for h in headers])
    n = len(rows)
    missing = {h.name:missing[h.raw] for h in headers}
    table = Table(ref, headers, Block(0, 0, n, len(keys)), n, data, types=tuple(map(str, data.schema.types)),
                  tags={"missing": missing, "encoded": encoded, "layout": layout})
    return Recovery(ref, [table], Accounting(n, n), metadata={"layout": layout, "stats": stats, "paths": paths})


def unnest(table, name):
    values = table.scan([name]).column(0).combine_chunks()
    parent = pc.list_parent_indices(values)
    ordinal = pc.subtract(pa.array(range(len(parent)), type=pa.int64()), pc.take(values.offsets, parent))
    return pa.table({"__wg_parent": parent, "__wg_ordinal": ordinal, name: pc.list_flatten(values)})


def register_resource(registry, ref):
    result = Recovery(ref, status="REGISTERED_UNSUPPORTED", metadata={"bytes": registry.sizes[ref.path]})
    if ref.kind in ("txt", "text", "md", "html", "xml", "hdr", "sql"):
        with (registry.root / ref.path).open("rb") as fh:
            raw = fh.read() if ref.kind in ("txt", "text", "md", "sql") else fh.read(1 << 20)
        for encoding in ENCODINGS:
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            text = raw.decode("utf-8-sig",errors="replace")
        lines = text.splitlines()
        headings = [(i, len(m[1]), m[2]) for i, line in enumerate(lines, 1)
                    if (m := re.match(r"^(#{1,6})\s+(.+)", line))]
        result.metadata.update(lines=lines, headings=headings, partial=len(raw) < registry.sizes[ref.path])
        if ref.kind in ("md","txt","text"):
            result.metadata["decoded"] = text
        result.status = "TEXT_RESOURCE"
    elif ref.kind == "py":
        result.status = "REGISTERED_CODE"
    return result
