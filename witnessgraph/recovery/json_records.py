"""R4 columnar path. Parse record arrays without a Python object per row."""
import json
from itertools import count

import duckdb
import pyarrow as pa
import pyarrow.compute as pc

from .detect import Block, compose_header
from .tables import Accounting, Recovery, Table

_SERIAL = count()

# Read the scale from the original numeric tokens, before any conversion to DOUBLE.
_SCALE = r"""
WITH tokens AS (
    SELECT unnest(regexp_extract_all(j::VARCHAR,
      '"(?:[^"\\]|\\.)*"|(-?[0-9]+(?:\.[0-9]+(?:[eE][+-]?[0-9]+)?|[eE][+-]?[0-9]+))',1)) AS token
    FROM {records}
), numeric_parts AS (
    SELECT length(regexp_extract(token,'\.([0-9]+)',1)) AS fractional,
           length(regexp_extract(token,'([0-9]+)',1)) AS integral,
           coalesce(try_cast(regexp_extract(token,'[eE]([+-]?[0-9]+)',1) AS INTEGER),0) AS exponent
    FROM tokens WHERE regexp_matches(token,'[.eE]')
)
SELECT greatest(max(fractional-exponent),0), greatest(max(integral+exponent),0) FROM numeric_parts
"""


def _paths(obj, prefix=()):
    for key, node in obj.items():
        path = (*prefix, key)
        yield path, node
        if isinstance(node,dict):
            yield from _paths(node,path)


def _has_double(schema):
    if isinstance(schema,dict):
        return any(map(_has_double,schema.values()))
    if isinstance(schema,list):
        return any(map(_has_double,schema))
    return schema == "DOUBLE"


def _decimals(schema, scale):
    if isinstance(schema, dict):
        return {k:_decimals(v,scale) for k,v in schema.items()} if schema else "JSON"
    if isinstance(schema,list):
        return [_decimals(v,scale) for v in schema]
    return f"DECIMAL(38,{scale})" if schema=="DOUBLE" else schema


def _path(keys):
    return "$"+"".join("."+json.dumps(key,ensure_ascii=False) for key in keys)


def _encoded(schema,path="$"):
    if isinstance(schema,dict):
        for key,child in schema.items():
            yield from _encoded(child,path+"."+json.dumps(key,ensure_ascii=False))
    elif isinstance(schema,list):
        for child in schema:
            yield from _encoded(child,path+"[*]")
    elif schema=="JSON":
        yield path


def _stats(array, absent):
    count = pc.sum(absent).as_py() or 0
    empty = 0
    if pa.types.is_list(array.type) or pa.types.is_large_list(array.type):
        empty = pc.sum(pc.equal(pc.list_value_length(array),0)).as_py() or 0
    return dict(missing=count, null=array.null_count-count, empty_array=empty)


def record_array(path, ref, con):
    """Infer and transform a record or scalar array without materializing Python rows."""
    records = f"_wg_records_{next(_SERIAL)}"
    con.execute(f"""CREATE TEMP TABLE {records} AS SELECT json AS j
                   FROM read_json_objects(?,format='array',maximum_object_size=134217728)""",[str(path)])
    try:
        raw = con.execute(f"SELECT json_group_structure(j) FROM {records}").fetchall()[0][0]
        if not raw:
            return None
        schema = json.loads(raw)
        scale = 0
        if _has_double(schema):
            scale, integral = con.sql(_SCALE.format(records=records)).fetchall()[0]
            if scale+integral > 38:
                return None
        if not isinstance(schema,dict):
            if schema=="JSON" and con.sql(f"""SELECT bool_and(json_type(j)='OBJECT'
                        AND len(json_keys(j))=0) FROM {records}""").fetchall()[0][0]:
                n = con.sql(f"SELECT count(*) FROM {records}").fetchall()[0][0]
                data = pa.table({"_":pa.nulls(n)}).drop(["_"])
                table = Table(ref,(),Block(0,0,n,0),n,data,tags={"layout":"records"})
                return Recovery(ref,[table],Accounting(n,n),metadata={"layout":"records","stats":{}})
            dtype = _decimals(schema,scale)
            data = con.sql(f'SELECT json_transform(j,?) AS "value" FROM {records}',
                           params=[json.dumps(dtype)]).to_arrow_table()
            n = data.num_rows
            absent = pa.repeat(False,n)
            tags = dict(layout="list",missing={"value":absent},encoded=list(_encoded({"value":dtype})))
            table = Table(ref,compose_header([["value"]],1),Block(0,0,n,1),n,data,
                          types=(str(data.schema[0].type),),tags=tags)
            return Recovery(ref,[table],Accounting(n,n),
                            metadata=dict(layout="list",stats={"value":_stats(data["value"],absent)}))
        schema = _decimals(schema,scale)
        strings = [keys for keys,typ in _paths(schema) if typ=="VARCHAR"]
        if strings:
            expr = ",".join("bool_or(json_type(j,?) NOT IN ('NULL','VARCHAR'))" for _ in strings)
            mixed = con.execute(f"SELECT {expr} FROM {records}",[_path(k) for k in strings]).fetchall()[0]
            for keys,heterogeneous in zip(strings,mixed):
                if heterogeneous:
                    parent = schema
                    for k in keys[:-1]:
                        parent = parent[k]
                    parent[keys[-1]] = "JSON"
        paths = list(_paths(schema))
        presence = []
        for i,(keys,_) in enumerate(paths):
            field = ".".join('"'+k.replace('"','""')+'"' for k in keys)
            presence.append(f"CASE WHEN v.{field} IS NOT NULL THEN false ELSE NOT json_exists(j,?) END AS missing{i}")
        query = f"WITH parsed AS (SELECT j,json_transform(j,?) AS v FROM {records}) SELECT v, {','.join(presence)} FROM parsed"
        params = [json.dumps(schema), *(_path(keys) for keys,_ in paths)]
        parsed = con.sql(query,params=params).to_arrow_table()
    finally:
        con.execute(f"DROP TABLE {records}")
    headers = compose_header([tuple(schema)],len(schema))
    names = {h.raw:h.name for h in headers}
    data = pa.Table.from_arrays(parsed["v"].flatten(),names=list(names.values()))
    missing, stats, nested = {}, {}, {}
    for i,(keys,kind) in enumerate(paths):
        absent = parsed.column(i+1).combine_chunks()
        col = data[names[keys[0]]]
        for key in keys[1:]:
            col = pc.struct_field(col,key)
        details = _stats(col,absent)
        if len(keys)==1:
            stats[keys[0]] = details
            missing[names[keys[0]]] = absent
        else:
            nested[_path(keys)] = details
    layout = "records"
    n = data.num_rows
    table = Table(ref,headers,Block(0,0,n,len(headers)),n,data,types=tuple(map(str,data.schema.types)),
                  tags={"missing":missing,"encoded":list(_encoded(schema)),"layout":layout})
    return Recovery(ref,[table],Accounting(n,n),metadata={"layout":layout,"stats":stats,
                    "paths":[(_path(p),typ) for p,typ in paths],"nested_stats":nested})


def read_array(path, ref, con=None):
    if con is not None:
        return record_array(path,ref,con)
    with duckdb.connect(config={"threads":4}) as db:
        return record_array(path,ref,db)
