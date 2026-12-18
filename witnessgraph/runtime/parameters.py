"""Validate JSON scalar arguments before substituting them into a contract."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from math import isfinite
import re

from .typecheck import family

_DECIMAL = re.compile(r"(?:DECIMAL(?:128|256)?|NUMERIC)(?:\(\s*(\d+)\s*,\s*(\d+)\s*\))?")
_INTEGER = re.compile(r"(U?)INT(8|16|32|64)?")
_INTEGER_WIDTH = {"TINYINT":8,"SMALLINT":16,"INTEGER":32,"BIGINT":64,"HUGEINT":128}
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")


def valid_scalar(spec,value):
    if value is None:
        return bool(spec.get("nullable"))
    dtype = spec.get("dtype","").strip().upper()
    if not dtype:
        return True   # legacy untyped parameters
    if family(dtype)=="STRING":
        return isinstance(value,str)
    if family(dtype)=="BOOL":
        return type(value) is bool
    try:
        if family(dtype)=="DATE":
            return isinstance(value,str) and date.fromisoformat(value).isoformat()==value
        if family(dtype)=="TIMESTAMP":
            if not isinstance(value,str) or not re.match(r"^\d{4}-\d\d-\d\d[T ]\d\d:\d\d",value):
                return False
            datetime.fromisoformat(value)
            return True
        if type(value) is bool or not isinstance(value,(int,float,str,Decimal)) or not _NUMBER.fullmatch(str(value)):
            return False
        number = Decimal(str(value))
        if not number.is_finite():
            return False
        for bound,lower in (("minimum",True),("min",True),("maximum",False),("max",False)):
            if spec.get(bound) is not None:
                threshold = Decimal(str(spec[bound]))
                if (number<threshold if lower else number>threshold):
                    return False
        if integer:=_INTEGER.fullmatch(dtype):
            bits = int(integer[2] or 64)
            unsigned = bool(integer[1])
        elif dtype in _INTEGER_WIDTH:
            bits,unsigned = _INTEGER_WIDTH[dtype],False
        else:
            if dec:=_DECIMAL.fullmatch(dtype):
                precision = int(spec.get("precision",dec[1] or 38))
                scale = int(spec.get("scale",dec[2] or 12))
                if not 0<=scale<=precision:
                    return False
                digits = number.as_tuple()
                decimals = max(0,-digits.exponent)
                # Extra trailing zeros do not require rounding.
                excess = decimals-scale
                return ((not number or number.adjusted()<precision-scale)
                        and (excess<=0 or not any(digits.digits[-excess:])))
            if dtype in ("DOUBLE","DOUBLE PRECISION","FLOAT","FLOAT32","FLOAT64","REAL","NUMBER"):
                return isfinite(float(number)) and (number==0 or float(number)!=0)
            return False
        lower = 0 if unsigned else -(1<<(bits-1))
        upper = 1<<bits if unsigned else 1<<(bits-1)
        return number==number.to_integral_value() and lower<=number<upper
    except (ValueError,TypeError,InvalidOperation,OverflowError):
        return False
