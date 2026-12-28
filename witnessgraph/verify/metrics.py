"""Full-instance scalar witnesses, independent of the target SQL evaluator."""
from dataclasses import dataclass

import pyarrow as pa
import pyarrow.compute as pc


@dataclass(frozen=True,slots=True)
class Reduction:
    op: str
    rows: int
    present: int
    result: int

    def verify(self,rows,present,result):
        if rows!=self.rows or present!=self.present or result!=self.result:
            raise ValueError("metric contract differs from physical occurrences")


def distinct(data):
    """Count physical identifiers, preserving lexical spelling and SQL NULL."""
    if pa.types.is_dictionary(data.type):
        data = pc.dictionary_decode(data)
    if pa.types.is_string(data.type) or pa.types.is_large_string(data.type):
        trimmed = pc.utf8_trim_whitespace(data)
        if pc.any(pc.or_(pc.equal(trimmed,""),pc.not_equal(trimmed,data))).as_py():
            return
    elif not pa.types.is_integer(data.type):
        return
    n = len(data)-data.null_count
    if n:
        return Reduction("COUNT_DISTINCT",len(data),n,pc.count_distinct(data).as_py())


def cardinality_sum(data):
    """Exact integral units only. No float rounding, lexical scaling or inferred nulls."""
    if not (pa.types.is_integer(data.type) or pa.types.is_string(data.type)
            or pa.types.is_large_string(data.type)):
        return
    raw = pc.cast(data,pa.string())
    n = len(raw)-raw.null_count
    if n and pc.all(pc.match_substring_regex(raw,r"^(0|[1-9][0-9]{0,17})$")).as_py():
        values = pc.cast(raw,pa.decimal128(38,0))
        return Reduction("SUM",len(data),n,int(pc.sum(values).as_py()))
