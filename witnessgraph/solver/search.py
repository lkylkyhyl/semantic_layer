"""Dense finite-domain branch-and-bound. Trails restore domains and inverted factor supports."""
from dataclasses import dataclass

from ..config import COMPONENT_SECONDS, NODE_LIMIT, RESIDUAL_BUDGET
from .components import Budget, bits, branch_slot, connect, decompose
from .factors import ZERO, plus


@dataclass(slots=True)
class _Factor:
    mask: int
    scores: tuple
    full: int


class Search:
    def __init__(self, domains, factors, scopes=(), *, limit=RESIDUAL_BUDGET,
                 nodes=NODE_LIMIT, seconds=COMPONENT_SECONDS):
        self.labels = tuple(sorted(domains))
        self.pos = {k:i for i,k in enumerate(self.labels)}
        self.values = [tuple(sorted(domains[k])) for k in self.labels]
        self.codes = [{v:j for j,v in enumerate(row)} for row in self.values]
        self.domain = [(1 << len(vals))-1 for vals in self.values]
        self.n = len(self.labels)
        # Pack the canonical tie breaker in most-significant-slot order.
        width = max(1,max((len(v)-1 for v in self.values), default=0).bit_length())
        self.shifts = [width*(self.n-i-1) for i in range(self.n)]
        self.low = (1 << width)-1
        self.adj = [0]*self.n
        self.watch = [[] for _ in self.labels]
        self.factors = []
        self.constant = ZERO
        self.impossible = not all(self.domain)
        for factor in factors:
            self._compile(factor)
        for scope in scopes:
            connect(self.adj,self._mask(scope))
        self.support = [f.full for f in self.factors]
        self.trail = []
        self.cuts, self.cut_masks = [], []
        self.limit, self.nodes, self.seconds = limit, nodes, seconds
        self.memo, self.warm, self.roots = {}, {}, {}
        self.budgets = {}
        self.active = 0
        self._partition()

    def _mask(self, labels):
        return sum(1 << self.pos[k] for k in set(labels))

    def _compile(self, factor):
        if len(set(factor.keys)) != len(factor.keys):
            raise ValueError("duplicate variable in factor")
        if not factor.keys:
            if () in factor.rows:
                self.constant = plus(self.constant,factor.rows[()])
            else:
                self.impossible = True
            return
        mask = self._mask(factor.keys)
        connect(self.adj,mask)
        variables = tuple(self.pos[k] for k in factor.keys)
        inverse = [[0]*len(self.values[i]) for i in variables]
        scores = []
        # The least set bit in a compatible row mask gives its exact lex upper bound.
        for row, value in sorted(factor.rows.items(),key=lambda item:item[1],reverse=True):
            if len(value)!=6 or len(row)!=len(variables):
                raise ValueError("invalid factor shape")
            if any(v not in self.codes[i] for i,v in zip(variables,row)):
                continue
            for i, a, bucket in zip(variables,row,inverse):
                bucket[self.codes[i][a]] |= 1 << len(scores)
            scores.append(value)
        full = (1 << len(scores))-1
        j = len(self.factors)
        self.factors.append(_Factor(mask,tuple(scores),full))
        for i, bucket in zip(variables,inverse):
            self.watch[i].append((j,tuple(bucket)))

    def _partition(self):
        adj = self.adj.copy()
        for mask in self.cut_masks:
            connect(adj,mask)
        parts = tuple(decompose((1 << self.n)-1,adj))
        self.owner = [0]*self.n
        groups = [([],[]) for _ in parts]
        for j,part in enumerate(parts):
            for i in bits(part):
                self.owner[i] = j
        for j, factor in enumerate(self.factors):
            groups[self.owner[factor.mask.bit_length()-1]][0].append(j)
        for j, mask in enumerate(self.cut_masks):
            groups[self.owner[mask.bit_length()-1]][1].append(j)
        self.parts = [(p,tuple(f),tuple(c)) for p,(f,c) in zip(parts,groups)]
        budgets = {p:self.budgets.get(p) or Budget(self.nodes,self.seconds) for p in parts}
        for old,used in self.budgets.items():
            if old not in budgets:
                # Learning can coalesce components but never removes an existing dependency.
                target = parts[self.owner[old.bit_length()-1]]
                b = budgets[target]
                b.nodes += used.nodes
                b.elapsed += used.elapsed
                b.hubs += used.hubs
                b.splits += used.splits
                b.memo_hits += used.memo_hits
                b.propagated += used.propagated
        self.budgets = budgets

    def learn(self, clause):
        if not clause:
            self.impossible = True
            return
        pairs = tuple((self.pos[k],1 << self.codes[self.pos[k]][v]) for k,v in clause)
        mask = sum(1 << i for i,_ in pairs)
        idx = self.owner[pairs[0][0]]
        part, fs, ng = self.parts[idx]
        self.cuts.append(pairs)
        self.cut_masks.append(mask)
        affected = 0
        for i, _ in pairs:
            affected |= self.parts[self.owner[i]][0]
        self.active |= affected
        self.memo = {k:v for k,v in self.memo.items() if not k[0] & affected}
        self.roots.pop(part,None)
        if mask & ~part:
            for i, _ in pairs:
                self.roots.pop(self.parts[self.owner[i]][0],None)
            self._partition()
        else:
            self.parts[idx] = part, fs, (*ng,len(self.cuts)-1)

    def restrict(self, i, new):
        old = self.domain[i]
        if old == new:
            return
        self.trail.append((-1,i,old))
        self.domain[i] = new
        for j, bucket in self.watch[i]:
            previous = self.support[j]
            if new.bit_count() == 1:
                allowed = bucket[new.bit_length()-1]
            else:
                allowed = previous
                for a in bits(old ^ new):
                    allowed &= ~bucket[a]
            if previous & allowed != previous:
                self.trail.append((j,0,previous))
                self.support[j] = previous & allowed

    def undo(self, mark):
        while len(self.trail) > mark:
            j, i, old = self.trail.pop()
            if j < 0:
                self.domain[i] = old
            else:
                self.support[j] = old

    def _propagate(self, cuts):
        while cuts:
            pending, changed = [], False
            for c in cuts:
                count = 0
                for i, bit in self.cuts[c]:
                    mask = self.domain[i]
                    if not mask & bit:
                        break
                    if mask != bit:
                        count += 1
                        last, value = i, mask ^ bit
                else:
                    if not count:
                        return None
                    if count == 1:
                        self.restrict(last,value)
                        self.budget.propagated += 1
                        changed = True
                    else:
                        pending.append(c)
            cuts = tuple(pending)
            if not changed:
                break
        return cuts

    def charge(self, elapsed, *, verified=False):
        for part, budget in self.budgets.items():
            if part & self.active:
                if verified:
                    # Charge future queries without losing a completed proof.
                    budget.elapsed += elapsed
                else:
                    budget.charge(elapsed)

    def maximize(self, exclude=None, pins=(), lower=None):
        self.active = 0
        if self.impossible:
            return None
        conditioned = 0
        try:
            for k,v in pins:
                i = self.pos[k]
                conditioned |= 1 << i
                self.restrict(i,self.domain[i] & (1 << self.codes[i][v]))
            if exclude is not None:
                k, v = exclude
                i = self.pos[k]
                conditioned |= 1 << i
                self.restrict(i,self.domain[i] & ~(1 << self.codes[i][v]))
            if not all(self.domain):
                return None
            total, code = self.constant, 0
            parts = self.parts
            if lower is not None and conditioned:
                parts = sorted(parts, key=lambda p: bool(p[0] & conditioned))
            for part, fs, ng in parts:
                self.budget = self.budgets[part]
                if not part & conditioned and part in self.roots:
                    self.budget.memo_hits += 1
                    sub = self.roots[part]
                else:
                    self.active |= part
                    floor = None
                    if lower is not None and part & conditioned and not conditioned & ~part:
                        floor = tuple(x-y for x,y in zip(lower,total))
                        if part in self.roots:
                            self.budget.memo_hits += 1
                            upper = self.roots[part]
                            if upper is None or upper[0] < floor:
                                return None
                    self.budget.begin()
                    try:
                        sub = self._solve(part,fs,ng,floor)
                    finally:
                        self.budget.finish()
                    if self.budget.elapsed >= self.seconds:
                        raise TimeoutError("search")
                    if not part & conditioned:
                        self.roots[part] = sub
                if sub is None:
                    return None
                total = plus(total,sub[0])
                code |= sub[1]
            if lower is not None and total[:4] < lower:
                return None
            return total,{k:self.values[i][(code >> self.shifts[i]) & self.low] for i,k in enumerate(self.labels)}
        finally:
            self.undo(0)

    def _solve(self, mask, fs, ng, floor=None):
        self.budget.tick()
        if ng:
            ng = self._propagate(ng)
            if ng is None:
                return None
        bound = ZERO
        for j in fs:
            live = self.support[j]
            if not live:
                return None
            bound = plus(bound,self.factors[j].scores[(live & -live).bit_length()-1])
        if floor is not None and bound < floor:
            return None
        free, pinned = mask, 0
        for i in bits(mask):
            if self.domain[i].bit_count() == 1:
                free ^= 1 << i
                pinned |= (self.domain[i].bit_length()-1) << self.shifts[i]
        if not free:
            return bound,pinned
        # Live factor supports capture fixed separator values. Discharged clauses disappear.
        key = mask,fs,ng,tuple(self.domain[i] for i in bits(mask)),tuple(self.support[j] for j in fs)
        if key in self.memo:
            self.budget.memo_hits += 1
            result = self.memo[key]
            return None if floor is not None and result and result[0] < floor else result
        adj = self.adj
        if ng:
            adj = adj.copy()
            for j in ng:
                connect(adj, self.cut_masks[j] & free)
        parts = tuple(decompose(free,adj))
        if len(parts) > 1:
            self.budget.splits += 1
            result = self._children(parts,fs,ng,pinned,free)
        else:
            result = self._branch(mask,free,fs,ng,adj,bound,floor)
        if floor is not None and result is not None and result[0] < floor:
            return None
        if result is not None or floor is None:
            self.memo[key] = result
        return result

    def _children(self, parts, fs, ng, code, free):
        owners = [-1]*self.n
        groups = [([],[]) for _ in parts]
        for j, part in enumerate(parts):
            for i in bits(part):
                owners[i] = j
        total = ZERO
        for j in fs:
            active = self.factors[j].mask & free
            if active:
                groups[owners[(active & -active).bit_length()-1]][0].append(j)
            else:
                total = plus(total,self.factors[j].scores[self.support[j].bit_length()-1])
        for j in ng:
            active = self.cut_masks[j] & free
            groups[owners[(active & -active).bit_length()-1]][1].append(j)
        for part, (f, g) in zip(parts,groups):
            sub = self._solve(part,tuple(f),tuple(g))
            if sub is None:
                return None
            total = plus(total,sub[0])
            code |= sub[1]
        return total,code

    def _branch(self, mask, free, fs, ng, adj, bound, floor):
        i, hub = branch_slot(free,self.domain,adj,self.limit)
        self.budget.hubs += hub
        mark = len(self.trail)
        best = None
        # A verified compatible incumbent is a lower bound, never an equality prune by itself.
        warm_key = mask, fs
        previous = self.warm.get(warm_key)
        if previous and previous[0] == tuple(self.support[j] for j in fs):
            code = previous[1][1]
            def chosen(j):
                return 1 << ((code >> self.shifts[j]) & self.low)
            if (all(chosen(j) & self.domain[j] for j in bits(mask)) and
                    all(any(mask & (1 << j) and chosen(j) != bit for j,bit in self.cuts[c]) for c in ng)):
                best = previous[1]
        for value in bits(self.domain[i]):
            self.restrict(i,1 << value)
            cutoff = best[0] if best is not None and (floor is None or best[0] > floor) else floor
            sub = self._solve(mask,fs,ng,cutoff)
            self.undo(mark)
            if sub is not None and (best is None or sub[0] > best[0] or sub[0] == best[0] and sub[1] < best[1]):
                best = sub
                if best[0] == bound and 1 << i == free & -free:
                    break
        if best is not None and (floor is None or best[0] >= floor):
            self.warm[warm_key] = tuple(self.support[j] for j in fs), best
        return best
