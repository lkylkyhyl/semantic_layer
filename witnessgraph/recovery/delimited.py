"""Bounded layout probes followed by full vectorized verification and lossless string scans."""
from collections import defaultdict
import codecs
import csv as records
from dataclasses import replace
from io import StringIO

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as csv

from ..canonical import digest
from ..config import ENCODINGS
from .detect import clean, compose_header, probe
from .tables import Accounting, Recovery, Table


def _nonempty(table):
    if not table.num_rows:
        return None
    empty = pc.equal(table.column(0), "")
    if not pc.any(empty).as_py():
        return None
    for col in table.columns[1:]:
        empty = pc.and_(empty, pc.equal(col, ""))
        if not pc.any(empty).as_py():
            return None
    return pc.invert(empty)


def _headers(p, block):
    return compose_header(p.rows[block.start:block.body], block.width)


def _layout(p, b):
    tags = {}
    if b.stop is not None and b.stop < len(p.rows) and not any(map(clean, p.rows[b.stop])):
        tags["blank_boundary"] = True
    if b.depth and len(p.rows[b.body-1]) != b.width:
        tags["ragged"] = True
    return tags


def _restore_suffixes(table, rows, rejected, delimiter):
    """Reinsert short, correctly quoted records in their original positions.

    A lone cell in a multi-column table, broken quoting and excess fields
    remain rejects. Empty suffixes have the same representation as trailing
    delimiters in our text reader.
    """
    missing, positions, skipped = [], [], []
    for row in rows:
        if row.number is not None and 2 <= row.actual_columns < table.num_columns:
            try:
                values, = records.reader(StringIO(row.text), delimiter=delimiter, strict=True)
            except (records.Error, ValueError):
                values = []
            if len(values) == row.actual_columns:
                positions.append(row.number-1-len(skipped))
                missing.append(values+[""]*(table.num_columns-len(values)))
                continue
        rejected.append(row.text)
        skipped.append(row.number)
    if missing:
        extra = pa.Table.from_arrays([pa.array(c) for c in zip(*missing)], schema=table.schema)
        order = np.empty(table.num_rows+len(missing), dtype=np.int64)
        mask = np.ones(len(order), dtype=bool)
        mask[positions] = False
        order[mask] = np.arange(table.num_rows)
        order[positions] = np.arange(table.num_rows,len(order))
        table = pa.concat_tables([table,extra]).take(order)
    return table, skipped, len(missing)


def _account(p):
    counts, meta = Accounting(), []
    start = 0
    for b in p.blocks:
        skip = p.rows[start:b.start]
        blanks = sum(not any(map(clean, r)) for r in skip)
        counts.blanks += blanks
        counts.titles += len(skip) - blanks
        counts.headers += b.depth
        meta.extend((i, row) for i, row in enumerate(skip, start) if any(row))
        start = b.stop or len(p.rows)
    if start < len(p.rows):
        tail = p.rows[start:p.overflow]
        blanks = sum(not any(map(clean, r)) for r in tail)
        counts.blanks += blanks
        counts.footers = len(tail) - blanks
        meta.extend((i, row) for i, row in enumerate(tail, start) if any(row))
    return counts, meta


def _stream(p):
    stream = open(p.path,"rb")
    if p.reader.encoding in ("utf-16","utf-32"):
        return codecs.EncodedFile(stream,"utf-8",p.reader.encoding)
    return stream


def certified_eof_prefix(r, t=None):
    """Only a positioned, isolated final logical record may be excluded."""
    c = r.counts
    if (r.status!="OK" or len(r.tables)!=1 or c.rejected!=1 or c.conversion_errors or c.footers
            or c.physical!=c.accepted+c.metadata+1 or "block_limit_at" in r.metadata):
        return False
    table = r.tables[0]
    if (t is not None and t is not table or not table.reader or not table.rows or table.rows!=c.accepted
            or table.block.stop is not None or table.tags.get("blank_boundary")):
        return False
    proof = r.metadata.get("eof",{})
    last = table.row_ids[-1].as_py() if table.row_ids is not None else table.block.body+table.rows-1
    return (proof.get("physical_eof") is True and proof.get("last_accepted_position")==last
            and isinstance(proof.get("rejected_suffix_start"),int) and proof["rejected_suffix_start"]>0
            and proof.get("first_rejected_position")==c.physical-1>last
            and proof.get("reader_spec_hash")==digest(table.reader)
            and proof.get("accepted_scope_hash")==digest((r.source.sha256,table.block,last,table.rows)))


def _certify(p, result, stats, position, byte_start=None):
    # Positions are zero-based LOGICAL records. Registry counts exclude embedded
    # LF. Independently require the exact rejected bytes at a record boundary.
    c = result.counts
    if (not stats or position is None or c.rejected!=1 or len(result.tables)!=1
            or stats[0]!=c.physical or not c.accepted):
        return result
    t = result.tables[0]
    text, = result.metadata["rejected"]
    encoding = "utf8" if t.reader.encoding=="utf-8-sig" else t.reader.encoding
    raw = text.removeprefix("\n").encode(encoding)
    if not raw:
        return result
    with open(p.path,"rb") as f:
        size = f.seek(0,2)
        f.seek(max(0,size-len(raw)-4))
        tail = f.read()
    end = next((e for e in (b"\r\n",b"\n",b"") if tail.endswith(b"\n"+raw+e)),None)
    if end is None:
        return result
    if position!=c.physical-1:
        # A parallel reject can include the preceding LF in csv_line and
        # report the next line number. Check the absolute byte locator as
        # well as the independent logical record count in that case.
        if (byte_start is None or not text.startswith("\n") or position!=c.physical
                or byte_start-1!=size-len(text.encode(encoding))-len(end)):
            return result
        position = c.physical-1
    last = t.row_ids[-1].as_py() if t.row_ids is not None else t.block.body+t.rows-1
    result.metadata["eof"] = dict(physical_eof=True,first_rejected_position=position,
        last_accepted_position=last,rejected_suffix_start=size-len(raw)-len(end),
        reader_spec_hash=digest(t.reader),accepted_scope_hash=digest((result.source.sha256,t.block,last,t.rows)))
    if certified_eof_prefix(result):
        t.tags.update(bounded=True,eof_truncated=True)
        result.metadata.update(reason="PARTIAL_EOF",eof_truncated=True)
    else:
        del result.metadata["eof"]
    return result


def _read_arrow(p, ref, stats):
    reader = p.reader
    counts, metadata = _account(p)
    result = Recovery(ref, counts=counts, metadata={"notes": metadata}, alternatives=p.alternatives)
    if not reader:
        if p.status == "EMPTY_NO_HEADER":
            result.status = p.status
            return result
        result.status = p.status
        counts.physical = stats[0] if stats else 1
        counts.rejected = counts.physical
        return result
    # Skip a bounded prefix by logical records. Arrow checks every field in the rest.
    rejected, malformed = [], []

    def invalid(row):
        malformed.append(row)
        return "skip"

    start = p.blocks[0].body
    widths = {b.width for b in p.blocks}
    encoding = "utf8" if reader.encoding in ("utf-8-sig","utf-16","utf-32") else reader.encoding
    physical = position = None
    for width in sorted(widths):
        names = [f"c{j}" for j in range(width)]
        if len(p.blocks) > 1 or (p.blocks[0].stop is not None and p.blocks[0].stop < len(p.rows)):
            # Layout changes are discovered within the bounded probe. Use byte ranges for
            # distinct widths so skipped records never shift a subsequent block.
            tables = _variable_width(p, width, names, encoding, invalid)
        else:
            header = p.rows[:start]
            skip = start + sum(str(value).count("\n") for row in header for value in row)
            with _stream(p) as stream:
                for _ in range(skip):
                    stream.readline()
                data = _csv(stream, names, encoding, reader.delimiter, invalid)
            physical = start + data.num_rows + len(malformed)
            tables = [(i, b, data.slice(b.body-start, None if b.stop is None else b.stop-b.body))
                      for i, b in enumerate(p.blocks)]
        for i, b, data in tables:
            headers = _headers(p, b)
            tags = _layout(p,b)
            if malformed:
                n = data.num_rows
                data, skipped, padded = _restore_suffixes(data,malformed,rejected,reader.delimiter)
                if len(skipped)==1 and skipped[0] is not None:
                    position = b.body+skipped[0]-1
                malformed.clear()
                if padded:
                    tags["ragged"] = True
                    if not n and b.depth and len(p.rows[b.body-1])==width:
                        tags["read_header_row"] = True
            else:
                skipped = []
            data = data.rename_columns([h.name for h in headers])
            mask = _nonempty(data)
            ids = None
            if skipped and None not in skipped:
                positions = np.arange(data.num_rows+len(skipped)) + b.body
                ids = pa.array(np.delete(positions, np.asarray(skipped)-1))
            if mask is not None:
                before = data.num_rows
                ids = ids.filter(mask) if ids is not None else pc.add(pc.indices_nonzero(mask), b.body)
                data = data.filter(mask)
                counts.blanks += before - data.num_rows
            counts.accepted += data.num_rows
            result.tables.append(Table(ref, headers, b, data.num_rows, data, replace(reader, block=b),
                                       number=i, types=p.types if b.width == reader.block.width else (),
                                       row_ids=ids, tags=tags))
    result.tables.sort(key=lambda t: t.number)
    counts.rejected = len(rejected)
    if rejected:
        result.metadata["rejected"] = rejected
    counts.physical = physical if physical is not None else counts.accepted + counts.metadata + counts.rejected
    if p.overflow is not None:
        result.metadata["block_limit_at"] = p.overflow
    if stats and not stats[1] % 2 and stats[0] > counts.physical:
        counts.rejected += stats[0] - counts.physical
        counts.physical = stats[0]
    counts.check()
    return _certify(p,result,stats,position)


def _csv(stream, names, encoding, delimiter, invalid):
    # peek() on a recoder bypasses its buffered characters. Let Arrow
    # consume the transcoded stream directly, including the empty-table case.
    try:
        return csv.read_csv(stream,
            read_options=csv.ReadOptions(column_names=names, encoding=encoding, block_size=4 << 20,
                                         use_threads=False),
            parse_options=csv.ParseOptions(delimiter=delimiter, newlines_in_values=True, ignore_empty_lines=False,
                                           invalid_row_handler=invalid),
            convert_options=csv.ConvertOptions(column_types={n: pa.string() for n in names},
                                               strings_can_be_null=False, check_utf8=True))
    except pa.ArrowInvalid as exc:
        if "Empty CSV file" not in str(exc):
            raise
        return pa.table({k: pa.array([], type=pa.string()) for k in names})


def _variable_width(p, width, names, encoding, invalid):
    import io
    lines = [1 + sum(x.count("\n") for x in row) for row in p.rows]
    with _stream(p) as stream:
        for i, block in enumerate(p.blocks):
            if block.width != width:
                continue
            stream.seek(0)
            for _ in range(sum(lines[:block.body])):
                stream.readline()
            if block.stop is None:
                data = _csv(stream, names, encoding, p.reader.delimiter, invalid)
            else:
                buf = b"".join(stream.readline() for _ in range(sum(lines[block.body:block.stop])))
                data = _csv(io.BufferedReader(io.BytesIO(buf)), names, encoding, p.reader.delimiter, invalid)
            yield i, block, data


def _filter(table, counts, start, ids=None):
    mask = _nonempty(table)
    if mask is not None:
        before = table.num_rows
        table = table.filter(mask)
        counts.blanks += before - table.num_rows
        ids = ids.filter(mask) if ids is not None else pc.add(pc.indices_nonzero(mask), start)
    counts.accepted = table.num_rows
    counts.physical = counts.accepted + counts.metadata + counts.rejected
    return table, ids


def _blank_ids(blanks,start,missing,counts):
    if not missing or blanks is None:
        return None
    skipped = blanks[blanks>=start]
    if len(skipped)!=missing:
        return None
    counts.blanks += missing
    return skipped


def _strict(p, ref, stats, con=None, embedded=0, blanks=None):
    """One full strict record scan. DuckDB skip counts quoted CSV records, including multiline headers."""
    if con is None:
        with duckdb.connect(config={"threads":8}) as db:
            return _strict(p,ref,stats,db,embedded,blanks)
    reader = p.reader
    block = reader.block
    headers = _headers(p,block)
    names = [f"c{j}" for j in range(block.width)]
    columns = {name:"VARCHAR" for name in names}
    counts, notes = _account(p)
    errors_name, scan_name = f"_wg_err_{id(p)}", f"_wg_scan_{id(p)}"
    sql = f"""SELECT * FROM read_csv(?,auto_detect=false,delim=?,header=false,skip=?,
             columns=?,force_not_null=?,strict_mode=true,parallel=true,store_rejects=true,
             rejects_table='{errors_name}',rejects_scan='{scan_name}')"""
    try:
        table = con.sql(sql,params=[p.path,reader.delimiter,block.body,columns,names]).to_arrow_table()
        errors = con.sql(f"""SELECT line, first(csv_line) AS raw, min(line_byte_position) AS byte_start,
                          bool_or(error_type::VARCHAR LIKE '%ENCOD%') encoding_error,
                          bool_or(error_type::VARCHAR LIKE '%MISSING COLUMN%') missing_columns
                          FROM {errors_name}
                          GROUP BY line ORDER BY line""").to_arrow_table()
    finally:
        con.execute(f"DROP TABLE IF EXISTS {errors_name}; DROP TABLE IF EXISTS {scan_name}")
    if errors.num_rows and pc.any(errors["encoding_error"]).as_py():
        raise pa.ArrowInvalid("Invalid UTF8 encoding")
    counts.rejected = errors.num_rows
    observed = table.num_rows + counts.metadata + counts.rejected
    # A physically empty line can be elided by the CSV scanner. Quote parity alone
    # is never evidence against a successful scan (unquoted literal quotes are legal).
    # An unclosed last field absorbs the terminal LF into the reject.
    # The registry counts LF outside quotes, so this one record is missing
    # from its count. Require the parser's single positioned reject and
    # independently check the terminal bytes in _certify.
    if stats and stats[1]%2 and errors.num_rows==1:
        raw = errors["raw"][0].as_py()
        if raw and raw.endswith("\n") and raw.count('"')%2:
            stats = (stats[0]+1,stats[1])
    gap = max(0,stats[0]-observed) if stats else 0
    skipped = _blank_ids(blanks,block.body,gap,counts)
    missing_cols = bool(errors.num_rows and pc.any(errors["missing_columns"]).as_py())
    if (errors.num_rows and (embedded or (block.width>2 and missing_cols)) and not p.quoting_error) or (gap and skipped is None):
        return _read_arrow(p,ref,stats)
    ids = None
    meta = {"notes":notes}
    if errors.num_rows:
        meta["rejected"] = errors["raw"].to_pylist()
        meta["quoting"] = "INVALID_RECORD"
        bad = errors["line"].to_numpy().astype(np.int64)-1
        skipped = bad if skipped is None else np.concatenate([skipped,bad])
    if skipped is not None:
        end = max(observed+gap, int(skipped.max())+1) if len(skipped) else observed+gap
        ids = pa.array(np.delete(np.arange(block.body,end),skipped-block.body)[:table.num_rows])
    table, ids = _filter(table,counts,block.body,ids)
    t = Table(ref,headers,block,table.num_rows,table.rename_columns([h.name for h in headers]),
              reader,types=p.types,row_ids=ids,tags=_layout(p,block))
    result = Recovery(ref,[t],counts.check(),metadata=meta,alternatives=p.alternatives)
    return _certify(p,result,stats,int(bad[0]) if errors.num_rows==1 else None,
                    errors["byte_start"][0].as_py() if errors.num_rows==1 else None)


def _late_footer(result):
    """After a blank gap, a trailing block of single-cell prose is metadata even beyond the probe."""
    if not result.tables or result.counts.rejected:
        return result
    t = result.tables[-1]
    if t.row_ids is None or t.rows<2 or t.block.width<2:
        return result
    start = max(0,t.rows-33)
    ids = t.row_ids.slice(start).to_pylist()
    gaps = [i for i in range(1,len(ids)) if ids[i]>ids[i-1]+1]
    if not gaps:
        return result
    rows = list(zip(*(x.to_pylist() for x in t.data.slice(start).columns)))
    for i in gaps:
        notes = [[v.strip() for v in row if v and v.strip()] for row in rows[i:]]
        if not all(len(line)==1 and len(line[0].split())>=2 for line in notes):
            continue
        if sum(bool(v and v.strip()) for v in rows[i-1])<2:
            continue
        result.metadata["notes"].extend(zip(ids[i:],rows[i:]))
        t.rows = start+i
        t.data = t.data.slice(0,t.rows)
        t.block = t.block._replace(stop=ids[i-1]+1)
        t.reader = replace(t.reader,block=t.block)
        t.row_ids = None if t.block.stop==t.block.body+t.rows else t.row_ids.slice(0,t.rows)
        result.counts.accepted -= len(notes)
        result.counts.footers += len(notes)
        result.counts.check()
        break
    return result


def read_delimited(registry, ref, p=None, con=None):
    path = registry.root / ref.path
    p = p or probe(path)
    stats = registry.csv_stats.get(ref.path)
    if p.reader and p.reader.encoding in ("utf-16","utf-32"):
        # Byte-level line and quote counts are valid only for ASCII-compatible encodings.
        return _late_footer(_read_arrow(p,ref,None))
    try:
        if p.reader and p.reader.encoding == ENCODINGS[0] and len(p.blocks)==1:
            block = p.reader.block
            if block.stop is None or block.stop == len(p.rows) or p.quoting_error:
                result = _strict(p,ref,stats,con=con,embedded=registry.csv_embedded.get(ref.path,0),
                                 blanks=registry.csv_blanks.get(ref.path))
            else:
                result = _read_arrow(p,ref,stats)
        else:
            result = _read_arrow(p,ref,stats)
        blanks = registry.csv_blanks.get(ref.path)
        if blanks is not None and certified_eof_prefix(result):
            t, = result.tables
            last = result.metadata["eof"]["last_accepted_position"]
            t.tags["skipped_empty_lines"] = int(np.count_nonzero((blanks>=t.block.body)&(blanks<=last)))
        return _late_footer(result)
    except (pa.ArrowInvalid, UnicodeDecodeError, duckdb.InvalidInputException) as exc:
        enc = p.reader.encoding
        remaining = ENCODINGS[ENCODINGS.index(enc)+1:]
        keywords = ("UTF","ENCODING","INVALID BYTE","CHARACTER","UNICODE","DECODE",enc.upper())
        if not remaining or not any(k in str(exc).upper() for k in keywords):
            raise
        return read_delimited(registry,ref,probe(path,remaining),con=con)


def _bulk(con, group, registry):
    """One strict DuckDB scan over a list of paths. Preserve file order and local row IDs."""
    first, headers = group[0][1:]
    b = first.reader.block
    names = [f"c{j}" for j in range(b.width)]
    paths = [p.path for _, p, _ in group]
    columns = {k: "VARCHAR" for k in names}
    sql = """SELECT * FROM read_csv(?, auto_detect=false, delim=?, header=false, skip=?,
             columns=?, force_not_null=?, filename='__wg_file', strict_mode=true)"""
    data = con.sql(sql, params=[paths, first.reader.delimiter, b.body, columns, names]).to_arrow_table()
    filenames = data.column(-1).combine_chunks()
    runs = pc.run_end_encode(filenames)
    data = data.drop(["__wg_file"]).rename_columns([h.name for h in headers])
    spans = {}
    start = 0
    for end, path in zip(runs.run_ends.to_pylist(), runs.values.to_pylist()):
        spans.setdefault(path, []).append(data.slice(start, end-start))
        start = end
    result = []
    for ref, p, _ in group:
        parts = spans.pop(p.path, ())
        table = pa.concat_tables(parts) if parts else data.slice(0, 0)
        physical, _ = registry.csv_stats[ref.path]
        layout = p.reader.block
        counts, meta = _account(p)
        gap = max(0,physical-table.num_rows-layout.body)
        skipped = _blank_ids(registry.csv_blanks.get(ref.path),layout.body,gap,counts)
        if gap and skipped is None:
            result.append(_late_footer(_read_arrow(p,ref,registry.csv_stats[ref.path])))
            continue
        ids = None if skipped is None else pa.array(np.delete(np.arange(layout.body,physical),skipped-layout.body))
        table, ids = _filter(table,counts,layout.body,ids)
        t = Table(ref,headers,layout,table.num_rows,table,p.reader,types=p.types,row_ids=ids,
                  tags=_layout(p,layout))
        result.append(_late_footer(Recovery(ref,[t],counts.check(),metadata={"notes":meta},alternatives=p.alternatives)))
    if spans:
        raise ValueError("unexpected reader contribution")
    return result


def _group(con, group, registry):
    if len(group) == 1:
        ref, p, _ = group[0]
        return [read_delimited(registry,ref,p,con=con)]
    try:
        return _bulk(con,group,registry)
    except (duckdb.InvalidInputException, duckdb.ConversionException):
        # A malformed member must not force an entire large family through single-file reads.
        mid = len(group)//2
    return _group(con,group[:mid],registry) + _group(con,group[mid:],registry)


def read_many(registry, refs, con):
    groups = defaultdict(list)
    results = []
    for ref in refs:
        p = probe(registry.root / ref.path)
        if (p.reader and not p.quoting_error and p.reader.encoding == ENCODINGS[0] and len(p.blocks) == 1
                and p.reader.block.start == 0 and p.reader.block.depth <= 1
                and (p.reader.block.stop is None or p.reader.block.stop == len(p.rows))
                and not any("\n" in v for r in p.rows[:p.reader.block.body] for v in r)
                and ref.path in registry.csv_stats and registry.csv_stats[ref.path][1] % 2 == 0):
            b = p.reader.block
            key = (p.reader.delimiter, b.width, b.depth, tuple(p.rows[0]) if b.depth else ())
            if key not in groups:
                headers = _headers(p, b)
            else:
                headers = groups[key][0][2]
            if b.stop is None:
                p.rows = p.rows[:b.depth]
            groups[key].append((ref, p, headers))
        else:
            results.append(read_delimited(registry,ref,p,con=con))
    for group in groups.values():
        results.extend(_group(con,group,registry))
    return sorted(results, key=lambda x: x.source.path)
