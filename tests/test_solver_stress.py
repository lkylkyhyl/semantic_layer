"""Extra differential tests with higher-arity factors, singleton domains and late cross-component cuts."""
from itertools import product
from random import Random

from witnessgraph.solver.cegis import Status, witness_cegis
from witnessgraph.solver.factors import Factor, score


def compare(seed):
    rng = Random(seed+700)
    domains = {i: range(rng.randrange(1,4)) for i in range(rng.randrange(1,8))}
    factors = []

    def scope():
        return tuple(rng.sample(list(domains),rng.randrange(1,min(4,len(domains))+1)))

    for _ in range(rng.randrange(9)):
        keys = scope()
        rows = {a:score(rng.randrange(-1,2),rng.randrange(2),utility=rng.randrange(3))
                for a in product(*(domains[i] for i in keys)) if rng.random()<.85}
        factors.append(Factor(keys,rows))
    cuts = [tuple((i,rng.choice(domains[i])) for i in scope()) for _ in range(rng.randrange(8))]

    def separate(a):
        return next((c for c in cuts if all(a[k]==v for k,v in c)),None)

    feasible = []
    for h in product(*domains.values()):
        if separate(h):
            continue
        local = [f.rows.get(tuple(h[i] for i in f.keys)) for f in factors]
        if None not in local:
            objective = tuple(sum(x[j] for x in local) for j in range(6))
            feasible.append((objective,h))

    # Intentionally omit latent scopes to exercise dynamic repartitioning.
    result = witness_cegis(domains,factors,separate,limit=rng.randrange(8))
    if not feasible:
        assert result.status==Status.INFEASIBLE_PROVED, seed
        return
    optimum,best = max(feasible,key=lambda x:x[0])
    assert result.status == Status.OPTIMAL_VERIFIED, seed
    assert result.score == optimum and tuple(result.assignment.values()) == best, seed
    for cut in result.cuts:
        assert not any(all(h[k]==v for k,v in cut) for _,h in feasible), (seed,cut)
    for i in domains:
        alternatives = (x for x in feasible if x[1][i]!=best[i] and x[0][:4]==optimum[:4])
        chosen = max(alternatives,key=lambda x:x[0],default=None)
        actual = result.alternatives[i]
        assert (tuple(actual.values()) if actual else None) == (chosen[1] if chosen else None), (seed,i)


def test_higher_order_and_cross_component_oracle():
    for seed in range(5000):
        compare(seed)
