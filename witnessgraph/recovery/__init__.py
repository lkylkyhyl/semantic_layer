"""Deterministic physical recovery over an already authorized registry."""
import duckdb

from .columnar import read_json, read_parquet, register_resource
from .delimited import read_many
from .xlsx import read_xlsx


def recover(registry, con=None):
    own = con is None
    if own:
        con = duckdb.connect(config={"threads": 8})
    try:
        by_path = {}
        csv = []
        for ref in registry.sources.values():
            if ref.kind in ("csv", "tsv"):
                csv.append(ref)
            elif ref.kind=="json":
                by_path[ref.path] = read_json(registry,ref,con)
            else:
                reader = {"xlsx": read_xlsx, "parquet": read_parquet}.get(ref.kind, register_resource)
                by_path[ref.path] = reader(registry, ref)
        for result in read_many(registry, csv, con):
            by_path[result.source.path] = result
        return {path: by_path[path] for path in sorted(registry.sources)}
    finally:
        if own:
            con.close()
