"""Semantic eligibility shared by measure, role and value-only join proposals."""
from functools import lru_cache
import re

from .keys import identifier, tokens


_NON_MEASURE = frozenset("""
    id ids key code uuid sku isbn postal postcode zip zipcode
    year month day quarter fiscal calendar week date datetime weekday rank ranking ordinal index
    flag bool boolean binary latitude longitude lat lon lng coordinates coordinate
    phone fax version sequence seq serial priority timestamp epoch
""".split())
_ADDITIVE = frozenset("""
    amount amt revenue turnover sales proceeds profit expense expenses cost costs
    payment payments charge charges fee fees tax taxes income earnings spend spending
    quantity quantities qty units volume count counts total totals distance mileage
    hours minutes seconds visits clicks views impressions orders transactions
    shipments downloads bytes requests production output consumption
""".split())
_INTENSIVE = frozenset("""
    average avg mean median percent percentage pct ratio rate rates share margin
    price prices score scores rating ratings duration elapsed latency speed velocity age
    temperature temp pressure density humidity intensity yield efficiency grade
    height length depth width weight mass size delay wait concentration probability return
""".split())
_STOCK = frozenset("balance stock inventory cumulative outstanding capacity population".split())


@lru_cache(maxsize=16384)
def aggregate(name, unit=None):
    """Return one defensible aggregate, or abstain on a non-measure/unknown scale."""
    parts = tokens(name)
    terms = set(parts)
    if not terms or identifier(name) or terms & _NON_MEASURE or terms & {"is","has"}:
        return None
    if "number" in terms and "of" not in terms or terms & _STOCK:
        return None
    if terms & _INTENSIVE or "%" in name or unit in {"%","percent","pct"} or "per" in terms:
        return "AVG"
    if "unit" in terms and terms & {"cost","amount","fee"}:
        return "AVG"
    if terms & _ADDITIVE or parts[:2]==("number","of") or name.strip().casefold().startswith("# of "):
        return "SUM"
    if unit and unit.casefold() in {"ms","seconds","sec","km/h","mph","bpm","°f","°c"}:
        return "AVG"
    return None


def numeric_value(ref, formatted=False, missing=()):
    """Only call with formatted=True after full-domain affix/grouping validation."""
    if formatted:
        # Fixed grammar and a quoted, bound column. No source-supplied pattern
        # or literal is interpolated into the generated SQL.
        number = r"[+-]?(?:[0-9][0-9,]*\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
        ref = f"replace(regexp_extract(CAST({ref} AS VARCHAR), '{number}'), ',', '')"
    value = f"TRY_CAST({ref} AS DOUBLE)"
    for token in missing:
        if re.fullmatch(r"-9{3,5}(?:\.0+)?",str(token).strip()):
            value = f"NULLIF({value}, {int(float(token))})"
    return value
