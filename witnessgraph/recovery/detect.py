"""Bounded CSV probes and structural layout detection, shared with streaming worksheets."""
from collections import Counter
import codecs
import csv
from dataclasses import dataclass
from fractions import Fraction
from itertools import islice
from math import isfinite
import re
from typing import NamedTuple

from ..config import DELIMITERS, ENCODINGS, MAX_BLOCKS, MAX_HEADER_DEPTH, MAX_HEADER_SKIP, PROBE_RECORDS

_DATE = re.compile(r"\d{1,4}[-/]\d{1,2}[-/]\d{1,4}(?:[ T].*)?$")
_PERIOD = re.compile(r"(?:1[89]|20|21)\d\d(?:[-/]\d\d(?:[-/]\d\d)?)?$")
_FOOTER = re.compile(r"^(?:notes?|source|footnote|copyright|updated)\s*[:：]", re.I)
_GROUPED = re.compile(r"[+-]?[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?")


class Header(NamedTuple):
    ordinal: int
    raw: str
    path: tuple[str, ...]
    name: str
    safe: str


class ColumnAnchor(NamedTuple):
    ordinal: int
    raw_header: str
    read_name: str
    internal_safe_name: str


def column_anchors(headers, *, reserved=()):
    """Reserve *all* unambiguous headers before assigning ordinal aliases.

    DuckDB resolves identifiers case-insensitively, even inside quotes. A
    generated name must never displace a real header occurring later on.
    """
    counts = Counter(h.raw.casefold() for h in headers)
    unavailable = {s.casefold() for s in reserved}
    original = {h.ordinal: h.raw for h in headers if h.raw.strip() and "\x00" not in h.raw
                and counts[h.raw.casefold()] == 1 and h.raw.casefold() not in unavailable}
    used = unavailable | {x.casefold() for x in original.values()}
    result = []
    for h in headers:
        name = original.get(h.ordinal)
        if name is None:
            name = h.name if "\x00" not in h.name else h.safe
            if name.casefold() in used:
                name += f"__c{h.ordinal:03d}"
            while name.casefold() in used:
                name += "_"
            used.add(name.casefold())
        result.append(ColumnAnchor(h.ordinal, h.raw, name, h.safe))
    return tuple(result)


class Block(NamedTuple):
    start: int
    depth: int
    stop: int | None
    width: int

    @property
    def body(self):
        return self.start + self.depth


@dataclass(frozen=True, slots=True)
class Reader:
    delimiter: str
    encoding: str
    block: Block
    rank: tuple


@dataclass(slots=True)
class Probe:
    path: str
    reader: Reader | None
    alternatives: tuple = ()
    rows: tuple = ()
    blocks: tuple = ()
    status: str = "OK"
    types: tuple = ()
    quoting_error: bool = False
    overflow: int | None = None


def clean(x):
    return "" if x is None else str(x).strip()


def kind(x):
    if x is None or x == "":
        return ""
    if isinstance(x, bool):
        return "bool"
    if isinstance(x, (int, float)):
        return "number" if isinstance(x, int) or isfinite(x) else "text"
    s = str(x).strip()
    if not s:
        return ""
    try:
        return "number" if "_" not in s and isfinite(float(s)) else "text"
    except ValueError:
        if "," in s and _GROUPED.fullmatch(s):
            return "number"
        return "date" if _DATE.fullmatch(s) else "text"


def safe_name(raw, i=0):
    value = re.sub(r"[^a-zA-Z0-9_]+", "_", raw).strip("_").lower()
    return ("c_" + value if value[:1].isdigit() else value) or f"c{i:03d}"


def compose_header(rows, width, *, merges=(), offset=0):
    """Use explicit merge bounds or an exact repeated lower pattern. Never fill a tail by default."""
    raw = [[str(v) if v is not None else "" for v in r[:width]] + [""] * max(0, width-len(r)) for r in rows]
    cells = [[x.strip() for x in r] for r in raw]
    for r, lo, hi in merges:
        if 0 <= r-offset < len(cells) and lo < width:
            row = cells[r-offset]
            for j in range(lo+1, min(hi, width)):
                row[j] = row[j] or row[lo]
    for upper, lower in zip(reversed(cells[:-1]), reversed(cells[1:])):
        starts = [i for i, x in enumerate(upper) if x]
        for a, b in zip(starts, starts[1:]):
            size = b-a
            if size > 1 and all(lower[a:b]) and lower[a:b] == lower[b:b+size] and not any(upper[b+1:b+size]):
                upper[a:b] = [upper[a]] * size
                upper[b:b+size] = [upper[b]] * size
    paths = list(zip(*cells)) if cells else [()] * width
    names = ["__".join(x for x in p if x) or f"column_{j:03d}" for j, p in enumerate(paths)]
    # Technical provenance names cannot shadow a physical column. Preserve raw and path.
    names = ["source" + s if s.casefold().startswith("__wg_") else s for s in names]
    tokens = [safe_name(s, i) for i, s in enumerate(names)]
    seen, final, logical = Counter(tokens), set(), set()
    result = []
    for i, (name, token) in enumerate(zip(names, tokens)):
        if seen[token] > 1:
            name += f"__c{i:03d}"
            token += f"__c{i:03d}"
        while name.casefold() in logical:
            name += "_"
        while token in final:
            token += "_"
        logical.add(name.casefold())
        final.add(token)
        result.append(Header(i, raw[-1][i] if raw else "", paths[i], name, token))
    return tuple(result)


def _depth(rows, width):
    if not rows:
        return 0
    first = [clean(x) for x in rows[0]]
    tokens = [s for s in first if s]
    if not tokens:
        return 0
    if width == 1 and len(rows) >= 4:
        # A list of identically shaped codes has no separate heading. Require
        # digits among the observations to distinguish it from prose labels.
        sample = [clean(r[0]) for r in rows[:32] if r]
        if (all(re.fullmatch(r"[A-Z][A-Z0-9._-]{1,31}", x) for x in sample)
                and re.search(r"\d",first[0]) and any(re.search(r"\d",x) for x in sample[1:])):
            return 0
    # Numeric/date bodies, including a numeric first observation, have a headerless interpretation.
    if all(kind(x) in ("number", "date") for x in tokens):
        if len(tokens) < 4 or not all(_PERIOD.fullmatch(x) for x in tokens) or len(set(tokens)) != len(tokens):
            return 0
        if len(rows) > 1 and all(_PERIOD.fullmatch(clean(x)) for x in rows[1]):
            return 0
    elif len(rows) >= 2:
        pattern = tuple(map(kind,first))
        if any(t in ("number","date") for t in pattern) and all(
                tuple(map(kind,r)) == pattern for r in rows[1:4]):
            periods = [x for x in tokens if _PERIOD.fullmatch(x)]
            if not periods or len(periods) != len(set(periods)) or all(
                    all(_PERIOD.fullmatch(clean(v)) for v,t in zip(row,first) if t in periods)
                    for row in rows[1:4]):
                return 0
    if len(rows) == 1:
        return 1
    depth = 1
    for j in range(1, min(MAX_HEADER_DEPTH, len(rows)-1)):
        upper, lower = rows[j-1], rows[j]
        upper = [clean(x) for x in upper if clean(x)]
        lower = [clean(x) for x in lower if clean(x)]
        if not upper or not lower:
            break
        sparse = len(upper) < .7 * width and len(lower) > len(upper)
        repeated = width >= 4 and len(set(upper)) <= .5 * len(upper)
        mostly_labels = sum(kind(x) == "text" or bool(_PERIOD.fullmatch(x)) for x in lower) >= .7 * len(lower)
        structured = (len(set(lower)) < len(lower) or
                      any(kind(v) in ("number","date","bool") for v in rows[j+1]))
        if not ((sparse or repeated) and mostly_labels and structured):
            break
        depth += 1
    return depth


def continues_table(rows, start, end, at):
    """Use the adjacent typed observations to distinguish a spacer from a heading."""
    previous, current = rows[end-1], rows[at]
    if any(clean(x) for x in current[max(len(rows[start]),len(previous)):]):
        return False
    aligned = [(kind(a),kind(b)) for a,b in zip(previous,current) if clean(a) and clean(b)]
    if len(aligned)<2 or not any(b in ("number","date","bool") for _,b in aligned):
        return False
    if end-start==1 and all(a=="text" for a,_ in aligned):
        # A row of column names followed by a spacer and typed observations.
        # A second textual heading must keep its own physical window.
        return _depth(rows[at:at+4],len(previous))==0
    return all(a==b for a,b in aligned)


def detect_blocks(rows, *, eof=True, limit=MAX_BLOCKS):
    """Bounds are zero-based half-open logical records. Preserve single column blocks."""
    filled = [tuple(j for j, x in enumerate(r) if clean(x)) for r in rows]
    runs = []
    start = None
    last = 0
    for i, idx in enumerate(filled):
        if not idx:
            continue
        if start is not None:
            gap = i > last+1 and not continues_table(rows,start,last+1,i)
            new_width = (len(rows[i]) != len(rows[last]) and i+1 < len(rows)
                         and len(rows[i+1]) == len(rows[i]) and i-start >= 2 and last > 0
                         and len(rows[last-1]) == len(rows[last]))
            if new_width and len(rows[last]) > len(rows[i]) >= 2:
                # Optional suffix fields may be absent for an entire run.
                # A changed header or type pattern still starts a new block.
                new_width = any(kind(a) and kind(b) and kind(a)!=kind(b)
                                for a,b in zip(rows[last],rows[i]))
            new_range = (i-start >= 3 and len(idx) >= 2 and i+1 < len(rows)
                         and idx == filled[i+1] and filled[last] == filled[last-1]
                         and len(filled[last]) >= 2 and (idx[0] > filled[last][-1] or idx[-1] < filled[last][0]))
            if gap or new_width or new_range:
                runs.append((start, last+1))
                start = None
        if start is None:
            start = i
        last = i
    if start is not None:
        runs.append((start, last+1))
    blocks = []
    for lo, end in runs:
        width = Counter(len(r) for r in rows[lo:end]).most_common(1)[0][0]
        if (not blocks and width==1 and end<len(rows) and end-lo<=MAX_HEADER_SKIP
                and len(filled[end])>1 and all(kind(rows[i][0])=="text" for i in range(lo,end))):
            continue
        first_multi = next((i for i in range(lo,min(end,lo+MAX_HEADER_SKIP+1))
                            if len(filled[i]) > 1), None)
        if (first_multi is not None and first_multi > lo and
                (len(rows[lo]) == 1 or first_multi > lo+1 or
                 all(kind(x) == "text" for x in rows[first_multi] if clean(x)))):
            lo = first_multi
            width = Counter(len(r) for r in rows[lo:end]).most_common(1)[0][0]
        while (lo+1 < end and len(rows[lo]) != width and len(filled[lo]) < 2
               and lo < MAX_HEADER_SKIP + (blocks[-1].stop if blocks else 0)):
            lo += 1
        # The header can cover optional trailing fields, and a short
        # header can lack names for a stable suffix present in the body.
        widths = Counter(len(r) for r in rows[lo:end] if len(r) >= 2)
        width = max([width, len(rows[lo]), *(w for w,n in widths.items() if n >= 2)])
        if lo+1 == end and len(runs) > 1 and (len(filled[lo]) == 1 or not eof):
            continue
        while end > lo and len(filled[end-1]) == 1 and _FOOTER.match(clean(rows[end-1][filled[end-1][0]])):
            end -= 1
        if lo == end:
            continue
        depth = _depth(rows[lo:end], width)
        # Only a witnessed boundary truncates a reader. Both natural EOF
        # and the open end of a prefix probe mean "read to the end".
        stop = None if end == len(rows) or (not eof and not any(filled[end:])) else end
        block = Block(lo, depth, stop, width)
        if blocks and blocks[-1].width==width and blocks[-1].stop<lo and (not depth or end==lo+1):
            prev = blocks[-1]
            a, b = _types(rows,prev), _types(rows,block._replace(depth=0))
            if depth and not any(t in ("number","date","bool") for t in b):
                blocks.append(block)
                continue
            if a and b and all(not x or not y or x == y for x,y in zip(a,b)):
                blocks[-1] = prev._replace(stop=stop)
                continue
        blocks.append(block)
    if any(b.width > 1 for b in blocks):
        blocks = [b for b in blocks if b.width > 1 or (b.stop or len(rows))-b.body >= 2]
    return tuple(blocks[:limit])


def _rank(rows, b, types, *, header_end=0):
    body = rows[b.body:b.stop]
    nonempty = [r for r in body if any(r)]
    n = len(nonempty)
    w = b.width
    # An alternative leaving recognized header rows unexplained cannot earn body credit for them.
    nw = sum(len(r) == w or 2 <= len(r) < w for r in nonempty[max(0,header_end-b.body):])
    headers = rows[b.start:b.body]
    labels = (col.path for col in compose_header(headers,w)) if headers else ()
    h = sum(1 for name, count in Counter(labels).items() if count == 1 and any(name))
    return (int(w > 1), Fraction(nw, n or 1), nw, Fraction(sum(bool(t) for t in types), w),
            Fraction(h, w), nw-n, -b.start, -b.depth)


def _types(rows, block):
    body = rows[block.body:block.stop]
    cols = zip(*(list(row)+[None]*(block.width-len(row)) for row in body
                 if len(row) == block.width or 2 <= len(row) < block.width))
    return tuple(next(iter(s)) if len(s) == 1 else "" for s in ({kind(v) for v in c} - {""} for c in cols))


def _candidates(records, b, delim, encoding, origin):
    # A recognized title/other block cannot be counted as data. Skipping a stable
    # body row is lexicographically dominated by keeping it (same width, lower n_w).
    types = _types(records, b)
    end = b.stop or len(records)
    for skip in range(b.start, min(b.body, origin+MAX_HEADER_SKIP) + 1):
        for depth in range(min(MAX_HEADER_DEPTH, b.body-skip)+1):
            alt = Block(skip, depth, b.stop, b.width)
            rank = _rank(records, alt, types, header_end=b.body)
            yield Reader(delim, encoding, alt, rank), types
    if b.depth == 0 and end > b.start:
        alt = b._replace(depth=1)
        other = _types(records, alt)
        yield Reader(delim, encoding, alt, _rank(records, alt, other)), other


def probe(path, encodings=ENCODINGS):
    if path.stat().st_size == 0:
        return Probe(str(path), None, status="EMPTY_NO_HEADER")
    # A leading byte-order mark is decisive. Do not interpret UTF-16
    # interleaved NUL bytes as a successful single-byte fallback decode.
    with path.open("rb") as source:
        marker = source.read(4)
    if marker.startswith((codecs.BOM_UTF32_LE,codecs.BOM_UTF32_BE)):
        encodings = ("utf-32",)
    elif marker.startswith((codecs.BOM_UTF16_LE,codecs.BOM_UTF16_BE)):
        encodings = ("utf-16",)
    for encoding in encodings:
        candidates = []
        try:
            with path.open(encoding=encoding, newline="") as stream:
                prefix = stream.read(64 << 10)
                delimiters = [d for d in DELIMITERS if d in prefix] or list(DELIMITERS)
                for delim in delimiters:
                    stream.seek(0)
                    invalid = False
                    try:
                        records = tuple(islice(csv.reader(stream, delimiter=delim, strict=True), PROBE_RECORDS))
                    except csv.Error:
                        # Recover a schema for the strict full reader. It must supply the rejected records.
                        stream.seek(0)
                        invalid = True
                        try:
                            records = tuple(islice(csv.reader(stream, delimiter=delim), PROBE_RECORDS))
                        except csv.Error:
                            continue
                    blocks = detect_blocks(records, eof=len(records) < PROBE_RECORDS, limit=MAX_BLOCKS+1)
                    overflow = blocks[MAX_BLOCKS].start if len(blocks) > MAX_BLOCKS else None
                    blocks = blocks[:MAX_BLOCKS]
                    if not blocks:
                        continue
                    b = max(blocks, key=lambda x: ((x.stop or len(records))-x.body, x.width))
                    origin = max((x.stop for x in blocks if x.stop and x.stop<=b.start), default=0)
                    for reader, types in _candidates(records, b, delim, encoding, origin):
                        choice = tuple(reader.block if x == b else x for x in blocks)
                        candidates.append((reader, records, choice, types, invalid, overflow))
        except UnicodeDecodeError:
            continue
        if candidates:
            candidates.sort(key=lambda c: c[0].rank, reverse=True)
            reader, records, blocks, types, invalid, overflow = candidates[0]
            return Probe(str(path), reader, tuple(c[0] for c in candidates[1:]), records,
                         blocks, types=types, quoting_error=invalid, overflow=overflow)
        return Probe(str(path), None, status="NO_DATA_BLOCK")
    return Probe(str(path), None, status="DECODE_FAILED")
