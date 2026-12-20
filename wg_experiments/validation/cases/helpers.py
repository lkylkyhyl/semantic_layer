"""Tiny isolated physical inventories and typed tables for executable specifications."""
from contextlib import contextmanager

import duckdb
import pyarrow as pa

from witnessgraph.build import build
from witnessgraph.ir import Completeness, View
from witnessgraph.registry import SourceRegistry
from witnessgraph.verify.indexes import ColumnarIndex


def files(root,items,level=Completeness.COMPLETE):
    for name,text in items.items():
        path = root/name
        path.parent.mkdir(exist_ok=True,parents=True)
        path.write_text(text)
    registry = SourceRegistry(root,items).scan(completeness=level)
    if "schema.sql" in items:
        registry.register("schema.sql",completeness=Completeness.SCHEMA_ONLY)
    return registry


def model(root,*,sql="",level=Completeness.COMPLETE,**tables):
    items = {name+".csv":text+"\n" for name,text in tables.items()}
    if sql:
        items["schema.sql"] = sql
    return build(files(root,items,level))


def views(result,kind):
    return [v for v in result.graph.objects if isinstance(v,View) and v.kind==kind]


def ix(**columns):
    return ColumnarIndex(pa.table(columns))


@contextmanager
def pair(left,right):
    with duckdb.connect(config={"threads":2}) as db:
        with ColumnarIndex(pa.table(left),con=db) as a, ColumnarIndex(pa.table(right),con=db) as b:
            yield a,b
