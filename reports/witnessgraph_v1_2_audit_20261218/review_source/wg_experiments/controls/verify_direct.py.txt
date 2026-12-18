"""H2. Identical ordered programs, raw per-program SQL and shared exact postings."""
from threading import Event, Thread
from time import perf_counter
import os

import numpy as np

from witnessgraph.verify.dispatch import adaptive_witness_verify


def _rss():
    with open("/proc/self/statm") as f:
        return int(f.read().split()[1])*os.sysconf("SC_PAGE_SIZE")//1024


def _measure(index,targets,spec,atoms,subsets,target_id,shared):
    done = Event()
    initial = _rss()
    peak = [initial]
    def monitor():
        while not done.wait(.01):
            peak[0] = max(peak[0],_rss())
    sampler = Thread(target=monitor)
    sampler.start()
    try:
        start = perf_counter()
        result = adaptive_witness_verify("PREDICATE",index,targets,spec,atoms,subsets,target_id=target_id,
                                         shared=shared,force=None if shared else "P8")
        if result.status!="PASS":
            raise AssertionError("paired replay incomplete")
        # Restoration and exact source-position counts are part of both timed programs.
        rows = {s:(m.occurrence_counts(),m.histogram,m.restore()) for s,m in result.result.items()}
        elapsed = perf_counter()-start
    finally:
        done.set()
        sampler.join()
    stats = dict(result.stats,plan=result.plan,seconds=elapsed,peak_rss_kib=max(peak[0],_rss()),
                 initial_rss_kib=initial,programs_verified=len(rows),
                 matched_pairs=sum(r[2].num_rows for r in rows.values()))
    stats["peak_increment_kib"] = stats["peak_rss_kib"]-initial
    sampled = stats["sampled_pairs"]
    reused = sampled==stats["blocked_pairs"] and result.plan.endswith(("P4","P5","P6"))
    stats["additional_sample_evaluations"] = 0 if reused else sampled*len(atoms)
    return rows,stats


def verify_direct(index,targets,spec,atoms,subsets,*,target_id):
    """Counts use the logical predicate workload before engine-specific short-circuiting."""
    subsets = tuple(dict.fromkeys(subsets))
    args = index,targets,spec,tuple(atoms),subsets,target_id
    direct,a = _measure(*args,False)
    shared,b = _measure(*args,True)
    if tuple(direct)!=tuple(shared) or tuple(direct)!=subsets:
        raise AssertionError("candidate order changed")
    for s in subsets:
        x,h,p = direct[s]
        y,g,q = shared[s]
        if not np.array_equal(x,y) or h!=g:
            raise AssertionError(f"count mismatch in {s}")
        fields = [k for k in p.column_names if k!="__sig"]
        order = [("__rid","ascending"),("__tid","ascending")]
        if not p.select(fields).sort_by(order).equals(q.select(fields).sort_by(order)):
            raise AssertionError(f"target multiset mismatch in {s}")
    return dict(equal=True,direct=a,shared=b,subsets=list(subsets),input_bytes=index.data.nbytes+targets.nbytes,
                facts=index.rows,targets=targets.num_rows,atoms=len(atoms),speedup=a["seconds"]/b["seconds"],
                evaluation_unit="logical atom-pair opportunities before SQL optimizer short-circuiting")
