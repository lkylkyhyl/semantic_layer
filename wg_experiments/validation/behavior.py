"""Frozen acceptance families. Each behavior has its own assertion and stable test ID."""
from collections import Counter
from importlib import import_module

MINIMUM = dict(ucc_composite_ind=15,participation_left_join=10,bridge_shared_identity=15,
               approx_fd_wide=10,discriminator_role=10,partition_version=10,sets_intervals=15,
               monthly_ratio_reducer=15,nogood_backbone=10,compile_snapshot=10)
DIFFERENTIAL = ("pli","frequency","tuple_ind","signatures","sparse","zeta","target_multiset",
                "exhaustive","backbone","projection")
CASES = {}


def family(name):
    if name not in MINIMUM:
        raise KeyError(name)
    def register(fn):
        label = name+"."+fn.__name__
        if label in CASES or fn in CASES.values():
            raise ValueError("duplicate behavior")
        CASES[label] = fn
        return fn
    return register


def inventory():
    for name in ("keys","relationships","physical","predicates","decisions"):
        import_module(f"{__package__}.cases.{name}")
    counts = Counter(k.partition(".")[0] for k in CASES)
    if not counts>=Counter(MINIMUM):
        raise ValueError(dict(counts))
    return CASES
