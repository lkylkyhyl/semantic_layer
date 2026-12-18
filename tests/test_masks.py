from collections import Counter
from random import Random

import numpy as np
import pytest

from witnessgraph.verify.masks import MaskIndex, dense_allowed, failure_masks


@pytest.mark.parametrize("seed",range(128))
def test_match_multisets_for_every_subset(seed):
    rng=Random(seed)
    d=1+seed%8
    facts=[rng.randrange(6) for _ in range(20)]
    targets=[(i%4,i) for i in range(15)]
    truth={g:[[rng.choice((True,False,None)) for _ in range(d)] for _ in targets] for g in set(facts)}
    records = [(g,t,v) for g,m in truth.items() for t,v in enumerate(m)]
    masks = failure_masks(list(zip(*(v for g,t,v in records))))
    groups = np.array([g for g,t,v in records])
    index = MaskIndex(6,d,groups,masks)
    weights = np.bincount(facts,minlength=6)
    for subset in range(1<<d):
        expected = [(g,targets[t]) for g,t,v in records if all(v[i] is True for i in range(d) if subset>>i & 1)]
        counts = np.bincount([g for g,t in expected],minlength=6)
        for plan in ("P4","P5","P6"):
            assert (index.counts(subset,plan)==counts).all()
            hits = index.hits(subset,plan)
            actual = [(records[j][0],targets[records[j][1]]) for j in np.flatnonzero(hits)]
            assert Counter(actual)==Counter(expected)
        assert int(counts @ weights)==sum(counts[g] for g in facts)


def test_dense_admission_counts_working_set():
    assert dense_allowed(4096,12)
    assert not dense_allowed(4096,12,extra=1)
    assert not dense_allowed(1,13)
    idx = MaskIndex(5000,12,[],[])
    with pytest.raises(MemoryError):
        idx.dense()
