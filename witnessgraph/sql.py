"""Connection-local bindings with unique names, including nested replays."""
from contextlib import contextmanager
from itertools import count

_ids = count()


@contextmanager
def bindings(con, **tables):
    suffix = next(_ids)
    registered = []
    try:
        for key, table in tables.items():
            name = f"_wg_{key}_{suffix}"
            con.register(name, table)
            registered.append(name)
        yield tuple(registered)
    finally:
        for name in reversed(registered):
            con.unregister(name)
