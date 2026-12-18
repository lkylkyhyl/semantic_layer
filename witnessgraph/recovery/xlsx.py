"""R2. Data-only streaming workbook, augmented by merge and formula metadata from the ZIP."""
from itertools import islice
import re
from zipfile import ZipFile

import openpyxl
from openpyxl.utils.cell import coordinate_to_tuple, range_boundaries
import pyarrow as pa

from ..config import MAX_BLOCKS, MAX_HEADER_SKIP, PROBE_RECORDS
from .detect import Block, clean, compose_header, continues_table, detect_blocks, kind
from .tables import Recovery, Table

_MERGE = re.compile(rb'<(?:\w+:)?mergeCell\s+[^>]*?ref=["\x27]([^"\x27]+)')
_FORMULA = re.compile(rb'<(?:\w+:)?f(?:\s|/?>)')
_CACHED = re.compile(rb'<(?:\w+:)?(?:v|t)(?:\s[^>]*)?>[^<]+<')
_END_ROW = re.compile(rb'</(?:\w+:)?row\s*>')
_METADATA = re.compile(r"^(?:notes?|source|footnote|citation|updated|release date|metadata)\b", re.I)
_CELL = re.compile(rb'<(?:\w+:)?c\s+[^>]*?\br=["\x27]([A-Z]+\d+)')


def _metadata(archive, sheet):
    merges, uncached = [], []
    # Process complete XML rows in chunks. Large data-only sheets cost a ZIP scan, no second cell tree.
    with archive.open(sheet._worksheet_path.lstrip("/")) as fh:
        tail = b""
        while buf := fh.read(1 << 20):
            buf = tail + buf
            pos = buf.rfind(b"</row>")
            if pos < 0:
                pos = max((m.end() for m in _END_ROW.finditer(buf)),default=0)
            else:
                pos += 6
            tail = buf[pos:]
            _scan(buf[:pos], merges, uncached)
        _scan(tail, merges, uncached)
    return merges, uncached


def _scan(buf, merges, uncached):
    for ref in _MERGE.findall(buf):
        lo, top, hi, bottom = range_boundaries(ref.decode())
        merges.extend((r,lo-1,hi) for r in range(top-1,bottom))
    if b"<f" not in buf and b":f" not in buf:
        return
    cells = list(_CELL.finditer(buf))
    for i, cell in enumerate(cells):
        start, end = cell.end(), cells[i+1].start() if i+1 < len(cells) else len(buf)
        if _FORMULA.search(buf, start, end) and not _CACHED.search(buf, start, end):
            uncached.append(cell[1].decode())


def _column(values):
    try:
        return pa.array(values)
    except (pa.ArrowInvalid, pa.ArrowTypeError):
        return pa.array([None if x is None else str(x) for x in values], type=pa.string())


def _filled(value):
    return value is not None and value != ""


def _extent(row):
    return next((i for i in range(len(row),0,-1) if _filled(row[i-1])),0)


def _sheet(sheet, ref, ordinal, merges, missing, result):
    counts = result.counts
    # Producers sometimes leave a stale A1 dimension or style the entire
    # grid. Stream actual cells and pad only within the chosen block.
    sheet.reset_dimensions()
    rows = list(sheet.values)
    uncached = [(key,*coordinate_to_tuple(key)) for key in missing]
    counts.physical += len(rows)
    document = sheet.title.lower().startswith(("readme", "notes", "instructions"))
    details = dict(name=sheet.title, ordinal=ordinal, merges=merges,
                   FORMULA_CACHE_MISSING=missing, notes=[], layout="EMPTY")
    result.metadata["sheets"].append(details)
    if not rows:
        return
    # Group physical runs at empty rows. Probe at most 128 records per run.
    spans = []
    start = None
    for i, row in enumerate(rows):
        if any(map(_filled,row)):
            if start is None:
                start = i
        else:
            counts.blanks += 1
            if start is not None:
                spans.append((start, i))
                start = None
    if start is not None:
        spans.append((start, len(rows)))
    runs = []
    for start,end in spans:
        if runs and continues_table(rows, *runs[-1], start):
            runs[-1] = runs[-1][0],end
        else:
            runs.append((start,end))
    blocks = 0
    for start, end in runs:
        while (start < end-1 and sum(map(_filled,rows[start])) == 1
               and all(kind(x)=="text" for x in rows[start+1] if _filled(x)) and any(
                sum(map(_filled,r)) > 1 for r in rows[start+1:min(end,start+MAX_HEADER_SKIP+1)])):
            details["notes"].append((start, tuple(map(clean, rows[start]))))
            counts.titles += 1
            start += 1
        multi = any(sum(map(_filled,row)) > 1 for row in rows[start:min(end,start+3)])
        while end-start > 1:
            tail = [v for v in rows[end-1] if _filled(v)]
            if (len(tail) != 1 or not isinstance(tail[0],str) or
                    not (_METADATA.match(tail[0].strip()) or multi and len(tail[0].split()) >= 6)):
                break
            end -= 1
            counts.footers += 1
            details["notes"].append((end,tuple(map(clean,rows[end]))))
        sample = rows[start:min(end, start+PROBE_RECORDS)]
        width = max(map(_extent, islice(rows,start,end)),default=0)
        if not width or (len(sample) == 1 and (document or width == 1)) or (document and width == 1):
            counts.titles += end-start
            details["notes"].extend((i, tuple(map(clean, rows[i]))) for i in range(start, end))
            continue
        # Use the worksheet's occupied extent, not the styled but empty trailing columns.
        def pad(r):
            return tuple(r[:width]) + (None,) * max(0,width-len(r))
        # Spacers have already been assigned by the run detector. Probe
        # occupied rows and map boundaries back to worksheet coordinates.
        positions = [i for i,r in enumerate(sample) if any(map(_filled,r))]
        candidates = detect_blocks([pad(sample[i]) for i in positions], eof=end-start <= PROBE_RECORDS)
        if blocks and len(sample) == 1 and candidates and result.tables[-1].block.width == width:
            candidates = (Block(0, 0, 1, width),)
        cursor = start
        for rel in candidates:
            lo = start + positions[rel.start]
            stop = end if rel.stop is None else start + positions[rel.stop-1]+1
            if blocks == MAX_BLOCKS:
                break
            counts.titles += sum(any(map(_filled,rows[i])) for i in range(cursor,lo))
            counts.headers += rel.depth
            block = Block(lo, rel.depth, stop, rel.width)
            headers = (result.tables[-1].headers if blocks and not block.depth and result.tables[-1].block.width == rel.width
                       else compose_header(rows[lo:block.body], rel.width, merges=merges, offset=lo))
            indices = [i for i in range(block.body,stop) if any(map(_filled, rows[i]))]
            n = len(indices)
            ids = pa.array(indices, type=pa.int64()) if n < stop-block.body else None
            cols = zip(*(pad(rows[i]) for i in indices))
            arrays = [_column(values) for values in islice(cols,rel.width)] if n else [pa.nulls(0)] * rel.width
            del cols
            rows[lo:stop] = [None] * (stop-lo)
            missing_here = [cell for cell,r,c in uncached if lo < r <= stop and c <= rel.width]
            data = pa.Table.from_arrays(arrays, names=[h.name for h in headers])
            result.tables.append(Table(ref, headers, block, n, data, sheet=sheet.title, sheet_ordinal=ordinal,
                                       number=blocks, types=tuple(map(str, data.schema.types)),row_ids=ids,
                                       tags={"FORMULA_CACHE_MISSING": missing_here} if missing_here else {}))
            counts.accepted += n
            cursor = stop
            blocks += 1
        counts.rejected += sum(any(map(_filled,rows[i])) for i in range(cursor,end))
    details["layout"] = ("DOCUMENT_TABLE" if document else "TABLE") if blocks else "DOCUMENT"


def read_xlsx(registry, ref):
    path = registry.root / ref.path
    result = Recovery(ref, metadata={"sheets": []})
    book = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        with ZipFile(path) as archive:
            for i, sheet in enumerate(book.worksheets):
                merges, missing = _metadata(archive, sheet)
                _sheet(sheet, ref, i, merges, missing, result)
    finally:
        book.close()
    result.counts.check()
    return result
