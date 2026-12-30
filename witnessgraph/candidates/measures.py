"""Semantic eligibility shared by measure, role and value-only join proposals."""
from functools import lru_cache
import re
from typing import NamedTuple

from ..v16_flags import enabled
from .keys import identifier, tokens


CATEGORY_TERMS = frozenset("""
    code cd abbreviation abbr category type status kind flag indicator
    class band bucket bin bracket tier ordinal
""".split())
SUSPECT_NUMBER = r"-9{3,5}(?:\.0+)?"


def numeric_marker(value):
    """Canonical spelling for matching a declaration to a physical token."""
    token = str(value).strip()
    if enabled("mb") and re.fullmatch(r"-?(?:0|[1-9][0-9]{0,11})(?:\.0+)?",token):
        return token.partition(".")[0]
    if re.fullmatch(SUSPECT_NUMBER,token):
        return token.partition(".")[0]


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


class Measure(NamedTuple):
    """Execution evidence kept independently of the publication decision."""
    unit: str | None
    formatted: bool
    missing: tuple
    categorical: bool = False
    repeated_integers: bool = False
    padded: bool = False


def publication_aggregate(name, measure, metadata):
    """Choose a default only if the scale supports the candidate operation."""
    terms = set(tokens(name))
    if measure.categorical or metadata.get("value_labels") or terms & (CATEGORY_TERMS|{"group"}):
        return None
    # A summary is not a row observation. There is no verified weighting
    # contract in an automatically inferred single-column expression.
    if terms & {"avg","average","mean","median","percentile","quantile"}:
        return None
    units = metadata.get("unit",{})
    if "from_column" in units:
        return None
    unit = units.get("fixed",measure.unit)
    op = aggregate(name,unit)
    # A repeated integer scale can encode classes. A fixed unit or an
    # additive quantity supplies evidence independent of the domain size.
    if not unit and (measure.padded or (measure.repeated_integers and op=="AVG")):
        return None
    return op


def numeric_value(ref, formatted=False, confirmed_missing=()):
    """Only call with formatted=True after full-domain affix/grouping validation."""
    lexical = ref
    if formatted:
        # Fixed grammar and a quoted, bound column. No source-supplied pattern
        # or literal is interpolated into the generated SQL.
        number = r"[+-]?(?:[0-9][0-9,]*\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
        ref = f"replace(regexp_extract(CAST({ref} AS VARCHAR), '{number}'), ',', '')"
    value = f"TRY_CAST({ref} AS DOUBLE)"
    for token in confirmed_missing:
        if marker:=numeric_marker(token):
            if enabled("mb"):
                # Decide on the original lexical input before DOUBLE coercion.
                # Never turn a padded identifier or a rounded near-match into NA.
                match = f"regexp_full_match(trim(CAST({lexical} AS VARCHAR)), '{marker}([.]0+)?')"
                value = f"NULLIF({value}, CASE WHEN {match} THEN {marker} END)"
            else:
                value = f"NULLIF({value}, {marker})"
        elif str(token).strip().casefold()=="nan":
            value = f"NULLIF({value}, CAST('NaN' AS DOUBLE))"
    return value
