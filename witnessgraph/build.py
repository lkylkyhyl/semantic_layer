"""Task-blind builds. Models are loaded only for explicitly requested induction modes."""
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
from time import perf_counter

import duckdb
import pyarrow as pa

from .candidates.bundles import discover_bundles
from .candidates.attributes import ground_numeric_attributes, observe_attributes
from .candidates.contracts import synthesize
from .candidates.joins import discover_joins, discover_logical
from .candidates.keys import Context, Relation, discover_keys
from .candidates.topology import discover_guards, generate
from .compiler.burr import BurrCompiler
from .compiler.dab import DABCompiler
from .compiler.ob import OBCompiler
from .direct import DirectMapping, build_direct, declaration
from .ir import FieldRef, View
from .recovery import recover
from .recovery.folding import fold_families
from .recovery.layouts import transpose_candidate, unpivot_candidates
from .runtime.snapshot import SnapshotStore
from .solver.cegis import WitnessCEGIS, Status
from .verify.indexes import ColumnarIndex
from .v16_flags import enabled


@dataclass(slots=True)
class BuildResult(DirectMapping):
    mode: str
    families: tuple
    pool: object = None
    timings: dict | None = None
    epochs: tuple = ()
    snapshots: tuple = ()
    llm_usage: dict | None = None

    @property
    def shadow_telemetry(self):
        return tuple(dict(right=r.id,**entry) for r in self.pool.relations
                     for entry in r.shadow) if self.pool else ()

    @property
    def epoch_telemetry(self):
        return tuple(epoch.telemetry for epoch in self.epochs)

    def release(self,run_dir,*compilers,**kwargs):
        return release_snapshot(self,run_dir,compilers,**kwargs)


def _relations(direct,con):
    ids,fields = {},defaultdict(dict)
    tables = {t.locator:t for r in direct.recovered.values() for t in r.tables}
    sql = next((r.source.id for r in direct.recovered.values() if r.source.kind=="sql"),None)
    for obj in direct.graph.objects:
        ids[obj.id] = obj
        if isinstance(obj,FieldRef):
            fields[obj.owner][obj.name] = obj
    i = 0
    for obj in direct.graph.objects:
        if not isinstance(obj,View) or obj.kind!="physical":
            continue
        source = ids[ids[obj.q].args[0]]
        loc = json.loads(source.locator)
        members = tuple(tables[tuple(entry[0])] for entry in loc["blocks"])
        first = members[0]
        name = Path(first.source.path).stem
        decl = declaration(direct.schema,first.source.path)
        diagnostics = {}
        if enabled("mb") and decl:
            # An unbound table declaration cannot authorize a rule, but a
            # check on the same heading can veto a narrower inferred domain.
            from .candidates.domains import checked_columns
            diagnostics["checked_columns"] = checked_columns(decl)
        # For other formats only an explicitly bound schema can establish
        # roles. A file basename alone is not a declaration.
        if decl and first.source.kind not in ("csv","tsv") and not decl.bindings:
            decl = None
        context = Context(source.id,source.completeness,direct.graph.scopes[0],sql)
        if not first.headers:
            continue
        data = first.scan() if len(members)==1 else pa.concat_tables([t.scan() for t in members],
                                                                      promote_options="permissive")
        index = ColumnarIndex(data,con=con,missing=first.tags.get("missing") if len(members)==1 else None)
        yield Relation(f"r{i}",name,context,obj,members,fields[source.id],index,decl,unpivot_candidates(first),
                       diagnostics=diagnostics)
        i += 1


def _keys(rel):
    declared = []
    if t := rel.ddl:
        if t.primary_key:
            declared.append(("PK",rel.physical(t.primary_key),True))
        declared.extend(("UNIQUE",rel.physical(cols),cols not in t.unique_nulls_equal) for cols in t.unique)
    rel.keys = discover_keys(rel.index,context=rel.context,declared=declared,suppress=rel.suppressed,
                             profiles=rel.profiles,pruned=rel.pruned)


def _full(dm,con):
    times = {}
    start = perf_counter()
    relations = []
    try:
        for rel in _relations(dm,con):
            relations.append(rel)
            _keys(rel)
            rel.index._dict.clear()
            rel.bundles = discover_bundles(rel)
            missing = {}
            rel.attributes = observe_attributes(rel,missing)
            rel.guards = discover_guards(rel,missing)
            del missing
            if len(rel.members)==1 and not rel.ddl:
                rel.diagnostics["transpose"] = transpose_candidate(rel.members[0])
        ground_numeric_attributes(relations,dm.recovered)
        if enabled("mb"):
            from .verify.domains import certify
            for rel in relations:
                certify(rel)
        times["keys_bundles"] = perf_counter()-start
        start = perf_counter()
        if enabled("ma") and dm.schema and any(t.foreign_keys for t in dm.schema.tables.values()):
            # Even an unbound declaration establishes the schema's FK policy.
            for rel in relations:
                rel.diagnostics["schema_has_fk"] = True
        joins = discover_joins(relations)
        discover_logical(relations,joins)
        pool = generate(relations,joins)
        times["links_topology"] = perf_counter()-start
    finally:
        for rel in relations:
            rel.index.close()
            rel.index = None
    start = perf_counter()
    solver = WitnessCEGIS(pool.domains,pool.factors,pool.verifier())
    solution = solver.solve()
    from .induction.review import deterministic_review, finish_review
    if solution.status==Status.OPTIMAL_VERIFIED and deterministic_review(pool,solution):
        solution = WitnessCEGIS(pool.domains,pool.factors,pool.verifier()).solve()
    if solution.status==Status.OPTIMAL_VERIFIED:
        finish_review(pool,solution)
    times["joint"] = perf_counter()-start
    if solution.status!=Status.OPTIMAL_VERIFIED:
        raise TimeoutError(f"unverified candidate program: {solution.status}")
    start = perf_counter()
    graph = synthesize(dm.graph,pool,solution)
    times["contracts"] = perf_counter()-start
    return BuildResult(dm.registry,dm.recovered,dm.schema,graph,solution,"l0_full",dm.families,pool,times)


def _build(registry,schema,con,full):
    owned = con is None
    db = con or duckdb.connect(config={"threads":8})
    start = perf_counter()
    try:
        recovered = recover(registry,db)
        families = tuple(fold_families([t for r in recovered.values() for t in r.tables]))
        recovery_time = perf_counter()-start
        start = perf_counter()
        d = build_direct(registry,recovered,schema=schema,con=db,families=families)
        dm = BuildResult(registry,recovered,d.schema,d.graph,d.solver,"l0_dm",families,
                         timings={"recover_fold":recovery_time,"direct":perf_counter()-start})
        result = _full(dm,db) if full else None
        if result:
            result.timings = {**dm.timings,**result.timings}
        return dm,result
    finally:
        if owned:
            db.close()


def build(registry,*,mode="l0_full",schema=None,con=None,llm_client=None,workers=4):
    """Build a verified graph. An optional DuckDB connection remains caller-owned."""
    induced = mode in ("wg_27b_strict","wg_27b_auto")
    if mode not in ("l0_dm","l0_full") and not induced:
        raise ValueError(f"invalid build mode {mode}")
    if induced and not 1<=workers<=4:
        raise ValueError("induction expects one to four workers")
    dm,full = _build(registry,schema,con,mode!="l0_dm")
    if induced:
        from .induction.engine import induce
        return induce(dm.graph,full,mode,llm_client,workers)
    return full or dm


def build_pair(registry,*,schema=None,con=None):
    return _build(registry,schema,con,True)


def release_snapshot(build_result,run_dir,compilers,**kwargs):
    store = SnapshotStore(run_dir)
    compilers = tuple(compilers)
    graphs = [e.graph for e in build_result.epochs] or [build_result.graph]
    released = []
    for graph in graphs:
        released.append(store.commit(graph,build_result.registry,compilers,**kwargs))
    build_result.snapshots = tuple(released)
    return released[-1]


def compile_ob(build_result,official):
    return OBCompiler(official,build_result.recovered,semantic=build_result.mode!="l0_dm",
                      before_load=build_result.discard_data,traces=getattr(build_result.pool,"traces",None))


def compile_burr(build_result,adapter):
    return BurrCompiler(adapter,schema=build_result.schema,semantic=build_result.mode!="l0_dm")


def compile_dab(build_result,wrapper):
    return DABCompiler(None,wrapper)
