"""Deterministic hypergraph connectivity on dense indices. Only adjacency masks in recursion."""
from dataclasses import dataclass
from time import monotonic


def bits(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length()-1
        mask ^= bit


def connect(adj, mask):
    for i in bits(mask):
        adj[i] |= mask ^ (1 << i)


def decompose(mask, adjacency):
    while mask:
        frontier = mask & -mask
        component = 0
        while frontier:
            component |= frontier
            mask ^= frontier
            neighbors = 0
            while frontier:
                bit = frontier & -frontier
                neighbors |= adjacency[bit.bit_length()-1]
                frontier ^= bit
            frontier = neighbors & mask
        yield component


def components(domains, scopes):
    labels = sorted(domains)
    pos = {k:1 << j for j,k in enumerate(labels)}
    adjacency = [0]*len(labels)
    for scope in scopes:
        connect(adjacency, sum(pos[i] for i in set(scope)))
    return [tuple(labels[i] for i in bits(group)) for group in decompose((1 << len(labels))-1,adjacency)]


def branch_slot(mask, domain, adjacency, limit):
    sizes = [(i,domain[i].bit_count(),(adjacency[i]&mask).bit_count()) for i in bits(mask)]
    over = sum(1 if n == 2 else n for _,n,_ in sizes) > limit
    if over:
        return min(sizes,key=lambda t:(-t[2],t[1],t[0]))[0], True
    return min(sizes,key=lambda t:(t[1],-t[2],t[0]))[0], False


@dataclass(slots=True)
class Budget:
    limit: int
    seconds: float
    nodes: int = 0
    elapsed: float = 0
    start: float = 0
    hubs: int = 0
    splits: int = 0
    memo_hits: int = 0
    propagated: int = 0

    def begin(self):
        self.start = monotonic()

    def tick(self):
        if self.nodes >= self.limit or (self.nodes & 255 == 0 and monotonic()-self.start+self.elapsed >= self.seconds):
            raise TimeoutError("component budget")
        self.nodes += 1

    def finish(self):
        self.elapsed += monotonic()-self.start

    def charge(self, seconds):
        self.elapsed += seconds
        if self.elapsed >= self.seconds:
            raise TimeoutError("component time")
