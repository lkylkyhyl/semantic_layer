"""Deterministic direct mapping. Only physical views and declared constraints enter the domain."""
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

import duckdb

from .canonical import canonical_json, digest
from .evidence.ddl import parse_ddl
from .evidence.scopes import observation, scope_hash
from .ir import (Atom, Completeness as C, DecisionSlot, EvidenceState, ExposurePolicy,
                             Expr, FieldRef, ObservationScope, ParamPolicy, View, make)
from .recovery import recover
from .registry import _RANK
from .recovery.folding import fold_families
from .runtime.gates import NativeGraph
from .runtime.snapshot import SnapshotStore
from .solver.cegis import witness_cegis, Status
from .verify.dispatch import AdaptiveWitnessVerify, Check, Verification, adaptive_witness_verify
from .verify.indexes import ColumnarIndex
from .verify.replay import fk_domain


def packaged_schema(registry, recovered):
    files = [r for r in recovered.values() if r.source.kind=="sql"]
    schema = parse_ddl("\n".join("\n".join(r.metadata["lines"]) for r in files))
    return _bind_schema(schema,recovered)


def _bind_schema(schema,recovered):
    for path, result in recovered.items():
        if result.source.kind in ("csv","tsv") and result.tables:
            if table := declaration(schema,path):
                table.bind([h.raw for h in result.tables[0].headers])
    return schema


def declaration(schema,path):
    if schema:
        try:
            return schema.resolve(Path(path).stem)
        except KeyError:
            return None


def _declarations(schema):
    if schema:
        for name, t in schema.tables.items():
            yield name, canonical_json(t.declaration())

def _check_tables(recovered,schema,con=None):
    outcomes, reasons = [], []
    def observed(key, status, reason=None):
        outcomes.append((key, status))
        if status == "UNOBSERVABLE":
            reasons.append((key, reason))

    for path, result in recovered.items():
        result.counts.check()
        if result.source.kind in ("csv","tsv","parquet","xlsx","json"):
            observed(path, "OBSERVED" if result.tables and not result.counts.rejected else "UNOBSERVABLE",
                     result.status if not result.counts.rejected else "rejected records")
    if not schema:
        return outcomes, tuple(reasons)
    owned = con is None
    con = con or duckdb.connect(config={"threads":8})
    try:
        indexes, completeness = {}, {}
        for path, r in recovered.items():
            if r.source.kind not in ("csv","tsv") or not r.tables:
                continue
            table = declaration(schema,path)
            if table is None:
                continue
            completeness[table.name] = r.completeness
            physical = r.tables[0]
            names = {v:k for k,v in table.bindings.items()}
            data = physical.scan().rename_columns([names.get(h.raw,h.name) for h in physical.headers])
            indexes[table.name] = ColumnarIndex(data,con=con)
        for name, t in schema.tables.items():
            source = indexes.get(name)
            for primary, keys in [(True,t.primary_key), *((False,u) for u in t.unique)]:
                if not keys:
                    continue
                key = f"{name}.{'pk' if primary else 'unique'}{keys}"
                if not source or not source.rows or not set(keys)<=set(t.bindable_columns):
                    observed(key, "UNOBSERVABLE", "missing rows or unbindable constraint columns")
                    continue
                check = adaptive_witness_verify("UCC",source,keys,primary=primary,
                                                nulls_distinct=keys not in t.unique_nulls_equal)
                status = "UNOBSERVABLE" if check.status=="UNKNOWN" else "OBSERVED" if check.result else "CONTRADICTED"
                observed(key, status, "verification could not finish")
            for i,fk in enumerate(t.foreign_keys):
                key = f"{name}.fk{i}"
                dest = indexes.get(fk.target)
                if not source or not source.rows or not set(fk.columns)<=set(t.bindable_columns):
                    observed(key, "UNOBSERVABLE", "missing rows or unbindable constraint columns")
                    continue
                if fk.match == "FULL" and fk_domain(source.data,fk.columns,match="FULL")[1].any():
                    observed(key, "CONTRADICTED")
                    continue
                if not dest or not dest.rows or not set(fk.referenced)<=set(schema.tables[fk.target].bindable_columns):
                    observed(key, "UNOBSERVABLE", "missing target rows or unbindable constraint columns")
                    continue
                v = adaptive_witness_verify("IND",source,dest,fk.columns,fk.referenced)
                # Bounded packaged exports cannot certify missing-target violations.
                if v.status == "UNKNOWN" or v.result.ind_row is None:
                    observed(key, "UNOBSERVABLE", "unavailable verification or zero non-null support")
                elif v.result.ind_row < 1 and completeness[fk.target] == C.COMPLETE:
                    observed(key, "CONTRADICTED")
                else:
                    observed(key, "OBSERVED")
        return outcomes, tuple(reasons)
    finally:
        for index in indexes.values():
            index.close()
        if owned:
            con.close()


def _expr(op,args,dtype):
    return make(Expr,op=op,args=tuple(args),dtype=dtype,unit=None,slots=())


@dataclass(slots=True)
class DirectMapping:
    registry: object
    recovered: dict
    schema: object
    graph: NativeGraph
    solver: object

    def discard_data(self):
        """Keep the logical inventory and reader metadata needed at the target boundary."""
        for recovery in self.recovered.values():
            for table in recovery.tables:
                table.data = None
                table.tags.pop("missing",None)
                if table.row_ids is not None:
                    table.tags["blank_rows"] = True

    def release(self, run_dir, *compilers, **kwargs):
        return SnapshotStore(run_dir).commit(self.graph,self.registry,compilers,**kwargs)


def build_direct(registry,recovered=None,*,schema=None,con=None,families=None):
    recovered = recover(registry,con) if recovered is None else recovered
    if set(recovered) != registry.sources.keys():
        raise ValueError("incomplete physical inventory")
    ddl_sources = tuple(r.source.id for r in recovered.values() if r.source.kind=="sql")
    if schema is None and ddl_sources:
        schema = packaged_schema(registry,recovered)
    elif schema is not None:
        schema = _bind_schema(parse_ddl(schema) if isinstance(schema,str) else deepcopy(schema),recovered)
    tables = [t for item in recovered.values() for t in item.tables]
    families = fold_families(tables) if families is None else families
    readers = [(t.locator, t.block, t.reader.delimiter if t.reader else None,
                t.reader.encoding if t.reader else None) for t in tables]
    scope = scope_hash(data_hash=registry.manifest_hash,reader_hash=digest(readers),
                       folding=[f.manifest for f in families],namespace="physical",time_scope="ROW",assumptions=())
    # One legal program. Keep unobservable diagnostics separate from a verified program choice.
    def verify_direct(_):
        details = _check_tables(recovered,schema,con)
        return Verification("OBSERVED","P1/P2",details)
    engine = AdaptiveWitnessVerify([Check("direct",("mode",),(scope,),verify_direct)])
    solution = witness_cegis({"mode":("ON",)},separate=engine)
    if solution.status != Status.OPTIMAL_VERIFIED:
        raise RuntimeError(solution.status)
    outcomes, reasons = next(iter(engine.evidence.values())).result
    slot = make(DecisionSlot, kind="view_active",domain=("ON",),selected="ON",backbone=solution.backbone["mode"],
                state=EvidenceState.SUPPORTED,param=ParamPolicy.FIXED,exposure=ExposurePolicy.CONDITIONAL,
                evidence=(),proof=digest((scope,solution.assignment,solution.proofs)))
    objects = {ref.id:ref for ref in registry.sources.values()}
    objects[slot.id] = slot
    roots, edges = [], set()
    declarations = tuple(_declarations(schema))
    ddl_evidence = {}
    for name, statement in declarations:
        if not ddl_sources:
            continue
        evidence = observation(claim=statement,root=ddl_sources[0],anchors=ddl_sources,test="DDL",
                               scope=ObservationScope.SCHEMA,completeness=C.SCHEMA_ONLY,scope_hash=scope,
                               state=EvidenceState.DECLARED)
        ddl_evidence[name] = evidence.id
        objects[evidence.id] = evidence
    for claim,status in outcomes:
        if status=="CONTRADICTED":
            refs = tuple(r.source for path,r in recovered.items() if r.tables and
                         (t := declaration(schema,path)) and claim.startswith(t.name+"."))
            evidence = observation(claim=claim,root=refs[0].id,anchors=tuple(r.id for r in refs),test="DDL_INSTANCE",
                                   scope=ObservationScope.PHYSICAL,completeness=min(
                                       (r.completeness for r in refs),key=_RANK.get),
                                   scope_hash=scope,state=EvidenceState.CONTRADICTED)
            objects[evidence.id] = evidence
    for f in families:
        # Only identical physical fields share this direct scan. Evolving schemas remain separate.
        parts = {}
        for t in f.members:
            group = (t.names,t.source.path if schema else None)
            parts.setdefault(group,[]).append(t)
        for members in parts.values():
            first = members[0]
            declared = declaration(schema,first.source.path) if first.source.kind in ("csv","tsv") else None
            completeness = {recovered[t.source.path].completeness for t in members}
            status = min(completeness,key=_RANK.get)
            member_ids = tuple(t.source.id for t in members)
            locator = dict(operator="FOLD_FAMILY" if len(members)>1 else "SCAN",
                           blocks=[(t.locator,t.block,t.sheet,t.rows) for t in members], reader=digest(
                               (first.reader.delimiter,first.reader.encoding) if first.reader else first.source.kind))
            source = registry.locate(first.source, locator, status)
            edges.update((source.id,i) for i in member_ids)
            scan = _expr("SCAN",(source.id,),"REL")
            grain = make(Atom,kind="PLAN",dtype="RID",value_json=canonical_json(
                ["source","member","block","row","expansion"]),anchors=(source.id,))
            rid = _expr("REF",(grain.id,),"RID")
            columns, attributes = {}, []
            bindings = {v:k for k,v in declared.bindings.items()} if declared else {}
            for h in first.headers:
                canonical = bindings.get(h.raw,h.raw)
                dtype = declared.columns.get(canonical) if declared else None
                dtype = dtype or ("string" if first.reader or not first.types else first.types[h.ordinal])
                attr = make(FieldRef,owner=source.id,ordinal=h.ordinal,raw=h.raw,name=h.name,dtype=dtype,
                            nullable=canonical not in declared.not_null if declared else None,unit=None,lineage=(source.id,))
                objects[attr.id] = attr
                attributes.append(attr.id)
                columns[canonical] = attr
            key = []
            if declared and set(declared.primary_key)<=columns.keys():
                for k in declared.primary_key:
                    col = _expr("COL",(scan.id,columns[k].id),columns[k].dtype)
                    objects[col.id] = col
                    key.append(col.id)
            view = make(View,kind="physical",q=scan.id,k=tuple(key),g=(rid.id,),guard=None,
                        namespace=declared.name if declared and key else None,binding=None,roles=(),
                        slots=(("view_active",slot.id),),sources=member_ids,
                        evidence=(ddl_evidence[declared.name],) if declared and declared.name in ddl_evidence else ())
            for obj in (source,scan,grain,rid,view):
                objects[obj.id] = obj
            edges.update((view.id,i) for i in attributes)
            roots.append(view.id)
    for item in recovered.values():
        if not item.tables:
            roots.append(item.source.id)
            if item.status=="TEXT_RESOURCE":
                info = dict(lines=len(item.metadata["lines"]),headings=item.metadata["headings"],
                            partial=item.metadata["partial"],bytes=item.metadata["bytes"])
                resource = make(Atom,kind="TEXT_RESOURCE",dtype="TEXT",value_json=canonical_json(info),
                                anchors=(item.source.id,))
                objects[resource.id] = resource
                roots.append(resource.id)
    graph = NativeGraph(tuple(objects.values()),tuple(roots),tuple(sorted(edges)),
                        tuple((key,value,scope) for key,value in outcomes if value!="CONTRADICTED"),(scope,),declarations,reasons)
    return DirectMapping(registry,recovered,schema,graph,solution)
