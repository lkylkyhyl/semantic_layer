"""Infer descriptive types without casting or replacing physical CSV cells."""
import re

import pyarrow as pa
import pyarrow.compute as pc

_INTEGER = r"[+-]?(?:0|[1-9][0-9]*|[1-9][0-9]{0,2}(?:,[0-9]{3})+)"
_NUMBER = rf"(?:{_INTEGER}(?:\.[0-9]*)?|[+-]?\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
_NULL = r"(?i)^(?:n/?a|null|nan|none|unknown|\?)?$"
_CLOCK = r"(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,6})?)?"


def _calendar(values):
    """Validate calendar boundaries on temporary ISO spellings only."""
    if pc.all(pc.equal(pc.utf8_length(values),10)).as_py():
        pc.cast(values,pa.date32())
        return "date32"
    tz = "UTC" if re.search(r"(?:Z|[+-]\d\d:?\d\d)$",values[0].as_py()[10:]) else None
    return str(pc.cast(values,pa.timestamp("us",tz=tz)).type)


def _local_calendar(values,first):
    # Require one consistent order and separator across the column. A
    # month/day ambiguity is harmless for a type declaration only.
    delim = "/" if "/" in first else "-"
    trailing = len(first.partition(delim)[0])<=2
    sizes = (2,2,4) if trailing else (4,2,2)
    pattern = delim.join(rf"(?P<c{i}>[0-9]{{1,{n}}})" for i,n in enumerate(sizes))
    parts = pc.extract_regex(values,"^"+pattern+r"(?P<clock>(?:[ T].+)?)$")
    if parts.null_count:
        return "string"
    year = pc.struct_field(parts,2 if trailing else 0)
    if not pc.all(pc.equal(pc.utf8_length(year),4)).as_py():
        return "string"
    for month,day in (((0,1),(1,0)) if trailing else ((1,2),)):
        m,d = (pc.utf8_lpad(pc.struct_field(parts,i),2,"0") for i in (month,day))
        normalized = pc.binary_join_element_wise(year,"-",m,"-",d,pc.struct_field(parts,3),"")
        try:
            return _calendar(normalized)
        except pa.ArrowInvalid:
            continue
    return "string"


def infer_text(data):
    """Classify the full non-missing domain. A probe may only disprove a type.

    Decimal syntax is kept separate from scientific notation. In particular,
    neither integer casting nor float inference is allowed to consume padded IDs.
    """
    if not len(data):
        return "string"
    values = pc.utf8_trim_whitespace(data)
    values = pc.filter(values, pc.invert(pc.match_substring_regex(values, _NULL)))
    if not len(values):
        return "string"
    first = values[0].as_py()
    if first.casefold() in ("true", "false", "yes", "no"):
        if pc.all(pc.match_substring_regex(values, r"(?i)^(?:true|false|yes|no)$")).as_py():
            return "bool"
    elif re.match(r"^\d{4}-\d\d-\d\d(?:$|[ T])", first):
        try:
            return _calendar(values)
        except pa.ArrowInvalid:
            return _local_calendar(values,first)
    elif re.match(r"^\d{1,4}[-/]\d{1,2}[-/]\d{1,4}(?:$|[ T])",first):
        return _local_calendar(values,first)
    elif re.fullmatch(_CLOCK,first) and pc.all(pc.match_substring_regex(values,"^"+_CLOCK+"$")).as_py():
        return "time64[us]"
    elif re.fullmatch(_NUMBER, first) and pc.all(pc.match_substring_regex(values, "^"+_NUMBER+"$")).as_py():
        if pc.any(pc.match_substring(values,",")).as_py():
            values = pc.replace_substring(values,",","")
        if pc.any(pc.match_substring_regex(values, "[eE]")).as_py():
            try:
                return "double" if pc.all(pc.is_finite(pc.cast(values, pa.float64()))).as_py() else "string"
            except pa.ArrowInvalid:
                return "string"
        if pc.any(pc.match_substring(values, ".")).as_py():
            return "decimal"
        if pc.max(pc.utf8_length(values)).as_py()>=19:
            try:
                pc.cast(values,pa.int64())
            except pa.ArrowInvalid:
                return "decimal" if pc.max(pc.utf8_length(values)).as_py()<=38 else "string"
        return "int64"
    return "string"


def csv_types(members):
    """A folded reader declares one type per ordinal across all its members."""
    types = []
    for i in range(len(members[0].headers)):
        chunks = [c for t in members if t.data is not None for c in t.data.column(i).chunks]
        if not chunks or any(t.data is None and t.rows for t in members):
            types.append("string")
        elif pa.types.is_string(chunks[0].type) or pa.types.is_large_string(chunks[0].type):
            types.append(infer_text(pa.chunked_array(chunks)))
        else:
            types.append(str(chunks[0].type))
    return tuple(types)
