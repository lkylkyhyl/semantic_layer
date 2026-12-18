"""H1. Freeze opportunities, independently rank slots, then evaluate once without learning."""
from time import perf_counter

from witnessgraph.solver.factors import ZERO, plus
from witnessgraph.verify.conflicts import Violations


def local_assignment(pool):
    # The best incident score is a local optimistic bound. No neighbor's choice is consulted.
    ratings = {k:dict.fromkeys(domain,ZERO) for k,domain in pool.domains.items()}
    for f in pool.factors:
        for pos,key in enumerate(f.keys):
            best = {}
            for row,value in f.rows.items():
                choice = row[pos]
                if choice not in best or value>best[choice]:
                    best[choice] = value
            current = ratings[key]
            ratings[key] = {v:plus(w,best[v]) for v,w in current.items() if v in best}
    return {k:max(sorted(scores),key=scores.get) for k,scores in ratings.items()}


def evaluate(pool,h):
    total,conflicts = ZERO,[]
    for f in pool.factors:
        row = tuple(h[k] for k in f.keys)
        if row not in f.rows:
            conflicts.append(f.keys)
        else:
            total = plus(total,f.rows[row])
    verdict = pool.verifier()(h)
    if isinstance(verdict,Violations):
        conflicts.extend(tuple(k for k,v in x.witness.support) for x in verdict.items)
    elif verdict is not None:
        raise RuntimeError("inconclusive paired verification")
    return total,conflicts


def compare(build):
    pool = build.pool
    start = perf_counter()
    local = local_assignment(pool)
    score,conflicts = evaluate(pool,local)
    elapsed = perf_counter()-start
    joint = build.solver
    verified,errors = evaluate(pool,joint.assignment)
    if errors or verified!=joint.score:
        raise AssertionError("joint assignment failed independent verification")
    # Abstain on the implicated slots, without feeding conflicts back into the ranking.
    abstain = {k for conflict in conflicts for k in conflict}
    return dict(pool_hash=pool.fingerprint,slots=len(local),factors=len(pool.factors),checks=len(pool.checks),
                local_conflicts=len(conflicts),joint_conflicts=len(errors),abstentions=len(abstain),
                local_retained=len(local)-len(abstain),joint_retained=len(joint.assignment),
                different_slots=sum(v!=joint.assignment[k] for k,v in local.items()),
                local_score=list(map(str,score)) if not conflicts else None,
                joint_score=list(map(str,verified)),joint_cuts=len(joint.cuts),
                tier1_delta=[str(a-b) for a,b in zip(verified[:4],score[:4])] if not conflicts else None,
                joint_seconds=build.timings["joint"],local_seconds=elapsed)
