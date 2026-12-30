"""Process-local ablations. Never cache an environment-dependent choice."""
import os


def modules():
    raw = os.environ.get("WG_V16_MODULES", "all").strip().lower()
    if raw == "all":
        return frozenset(("ma", "mb", "mc", "me"))
    if raw == "none":
        return frozenset()
    names = frozenset(item.strip() for item in raw.split(","))
    if not names <= {"ma", "mb", "mc", "me"}:
        raise ValueError("WG_V16_MODULES expects all, none or a comma-separated subset of ma, mb, mc, me")
    return names


def enabled(module):
    active = modules()
    return bool(active) if module == "p0" else module in active
