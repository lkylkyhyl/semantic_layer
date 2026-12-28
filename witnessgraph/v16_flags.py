"""Process-local ablations. Never cache an environment-dependent choice."""
import os


def modules():
    raw = os.environ.get("WG_V16_MODULES", "all").strip().lower()
    if raw == "all":
        return frozenset(("ma", "mb"))
    if raw == "none":
        return frozenset()
    names = frozenset(item.strip() for item in raw.split(","))
    if not names <= {"ma", "mb"}:
        raise ValueError("WG_V16_MODULES expects all, none, ma, mb or ma,mb")
    return names


def enabled(module):
    active = modules()
    return bool(active) if module == "p0" else module in active
