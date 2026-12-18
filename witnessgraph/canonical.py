"""Stable content addresses. Arrays retain order, sets must be ordered by the caller."""
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import json


def _encode(x):
    if is_dataclass(x) and not isinstance(x,type):
        return {f.name: getattr(x, f.name) for f in fields(x)}
    if isinstance(x, Decimal):
        if not x.is_finite():
            raise ValueError("non-finite decimal")
        return {"$decimal": str(x)}
    if isinstance(x, Fraction):
        return {"$fraction": [x.numerator, x.denominator]}
    if isinstance(x, datetime):
        return {"$datetime": x.isoformat()}
    if isinstance(x, date):
        return {"$date": x.isoformat()}
    if isinstance(x, bytes):
        return {"$bytes": x.hex()}
    raise TypeError(f"no canonical encoding for {type(x)}")


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False, default=_encode)


def digest(value) -> str:
    return sha256(canonical_json(value).encode()).hexdigest()


def semantic_id(kind: str, obj) -> str:
    data = _encode(obj) if is_dataclass(obj) and not isinstance(obj,type) else dict(obj)
    for k in ("id", "runtime", "elapsed", "model_call_time", "created_at"):
        data.pop(k, None)
    for k in ("evidence", "roles", "slots", "anchors", "forbidden"):
        if k in data:
            data[k] = sorted(data[k])
    return kind + ":" + digest(data)
