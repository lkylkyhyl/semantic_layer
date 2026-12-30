"""Ossie serialization and anchored physical projection."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import re

import yaml

from .base import Loss, Projection, TargetCompiler, native_tables
from .publication import annotate
from .ob_checks import PrefixMismatch, _eob, check_documents, check_execution, metric_ref, quote
from ..canonical import canonical_json
from ..ir import View
from ..v16_flags import enabled
from ..recovery.delimited import certified_eof_prefix, read_delimited
from ..recovery.datatypes import csv_types
from ..recovery.detect import safe_name
from ..recovery.folding import PhysicalBinding, PhysicalFileFamily, compile_physical_family, fold_families

_LOADER = getattr(yaml,"CSafeLoader",yaml.SafeLoader)
_DUMPER = getattr(yaml,"CSafeDumper",yaml.SafeDumper)
VERSION = "0.2.0.dev0"
DATATYPES = frozenset("String Integer Decimal Float Boolean Date Time DateTime DateTimeTz Opaque".split())
CARDINALITY = dict(UU="one_to_one", UN="one_to_many", NU="many_to_one", NN="many_to_many")


def extension(**data):
    return [{"vendor_name": "EOB", "data": canonical_json(data)}]


def expression(sql):
    return {"dialects": [{"dialect": "ANSI_SQL", "expression": sql}]}


def field(name, physical, dtype="String", *, sql=None):
    if dtype not in DATATYPES:
        raise ValueError(f"illegal datatype {dtype}")
    return {"name": name, "datatype": dtype, "expression": expression(sql or quote(physical))}


def relationship(name, left, right, pairs, state, *, predicate=None, self_reference=False):
    pairs = tuple(pairs)
    if not pairs or any(len(x) != 2 for x in pairs):
        raise ValueError("expected complete column pairs")
    xs, ys = map(list, zip(*pairs))
    if (self_reference or left == right) and xs == ys:
        raise ValueError("self-reference requires actual role columns")
    ext = dict(cardinality=CARDINALITY[state], join_type="equi")
    if predicate:
        eq = [f"{metric_ref(left,x)} = {metric_ref(right,y)}" for x, y in pairs]
        ext.update(join_type="non_equi", condition=" AND ".join([*eq, f"({predicate})"]))
    return {"name": name, "from": left, "to": right, "from_columns": xs, "to_columns": ys,
            "custom_extensions": extension(**ext)}


def datatype(arrow_type):
    t = str(arrow_type).lower()
    if t.startswith(("int","uint")):
        return "Integer"
    if t.startswith("decimal"):
        return "Decimal"
    if t in ("double","float","float16"):
        return "Float"
    if t.startswith("timestamp"):
        return "DateTimeTz" if "tz=" in t else "DateTime"
    if t.startswith("date"):
        return "Date"
    if t.startswith("time"):
        return "Time"
    if t == "bool":
        return "Boolean"
    return "String" if "string" in t or t == "null" else "Opaque"


def _parse(binding):
    t = binding.members[0]
    b = t.block
    bounded = any(m.tags.get("bounded") or m.block.stop is not None for m in binding.members)
    blanks = any(m.row_ids is not None or m.tags.get("blank_rows") for m in binding.members)
    kind = t.source.kind
    anchors = binding.anchors
    raw = [a.read_name for a in anchors]
    natural = all(a.read_name == a.raw_header == a.raw_header.strip() for a in anchors)
    if t.reader:
        r = t.reader
        parse = {"delimiter": r.delimiter, "header": bool(b.depth)}
        # Simple CSV uses the official DuckDB path. Named, bounded blocks use the pandas reader.
        if (b.start == 0 and b.depth == 1 and natural and r.encoding == "utf-8-sig"
                and not bounded and not blanks and not any(m.tags.get("ragged") for m in binding.members)):
            # Explicit RFC CSV quoting avoids per-member dialect discovery during union-by-name.
            parse.update(all_varchar=True, quote='"', escape='"')
        else:
            parse.update(header=False, names=raw, skiprows=b.body, read_as_text=True,
                         keep_default_na=False, encoding=r.encoding)
            if len(binding.members)>1 and all(m.tags.get("blank_boundary") for m in binding.members):
                parse["stop"] = "all empty"
            elif len(binding.members) == 1 or bounded:
                # Pandas retains delimiter-only records. Read through the last accepted
                # position and drop empty records in the target source expression.
                parse["nrows"] = (int(t.row_ids[-1].as_py())+1-b.body
                                  if t.row_ids is not None and t.rows else t.rows)
                if t.tags.get("eof"):
                    # pandas skips physically blank lines, but retains delimiter-only rows.
                    parse["nrows"] -= t.tags.get("skipped_empty_lines",0)
                if t.tags.get("read_header_row"):
                    # pandas checks column count before applying names. Keep
                    # a full-width record for that check, then remove it.
                    parse["skiprows"] -= 1
                    parse["nrows"] += 1
        kind = "csv"
    elif kind == "xlsx":
        parse = dict(header=False, names=raw, sheet=t.sheet, skiprows=b.body,
                     nrows=(b.stop-b.body if t.row_ids is not None else t.rows),
                     usecols=list(range(b.width)), na_strings=[""], dtype="cell types kept")
    elif kind in ("json","parquet"):
        parse = {}
    else:
        raise ValueError(f"no table reader for {kind}")
    return kind, parse, raw


def _set_grain(ds, columns, unique):
    """Physical grain is independent of any mapped entity's identity."""
    if not isinstance(unique,bool):
        raise ValueError("grain_unique must be boolean")
    ds["custom_extensions"] = extension(**(_eob(ds) | dict(grain=list(columns),grain_unique=unique)))


def _dataset(name, binding, keys, inferred=None):
    kind, parse, raw = _parse(binding)
    t = binding.members[0]
    if inferred is None:
        inferred = csv_types(binding.members) if kind == "csv" else t.types
    types = [datatype(x) for x in inferred]
    fields = [field(h.safe, col, typ) for h, col, typ in zip(t.headers, raw, types, strict=True)]
    table = name + "_raw"
    ext = dict(source_kind=kind, raw=dict(path=binding.path, table=table), parse=parse)
    # The quoted physical expression is reversible for ordinary names. Keep
    # occurrence and path for blank/duplicate leaves and composed headers.
    aliases = [dict(a._asdict(), path=h.path) for a,h in zip(binding.anchors,t.headers)
               if a.read_name != a.raw_header or len(h.path)>1]
    if aliases:
        ext["column_anchors"] = aliases
    source = "raw." + table
    if proof := t.tags.get("eof"):
        ext.update(completeness="PARTIAL_EOF",accepted_rows=t.rows,rejected_rows=1,**proof)
    if parse.get("all_varchar"):
        # The native CSV reader maps an empty cell to SQL NULL. Restore
        # lexical empties without declaring a synthetic missing-value token
        # on the whole dataset. Every column remains physically addressable.
        source = f"SELECT COALESCE(COLUMNS(*), '') FROM raw.{quote(table)}"
    if kind=="csv" and t.tags.get("read_header_row"):
        source = f"SELECT * FROM raw.{quote(table)} OFFSET 1"
    if kind=="csv" and any(m.row_ids is not None for m in binding.members):
        present = " OR ".join(f"{quote(x)} <> ''" for x in raw)
        base = f"({source})" if t.tags.get("read_header_row") else "raw."+quote(table)
        source = f"SELECT * FROM {base} WHERE {present}"
        if len(binding.members)==1 and not t.tags.get("eof"):
            source += f" LIMIT {t.rows}"
    elif kind=="xlsx" and t.row_ids is not None:
        present = " OR ".join(f"{quote(x)} IS NOT NULL" for x in raw)
        source = f"SELECT * FROM raw.{quote(table)} WHERE {present}"
    ds = {"name": name, "source":source, "fields": fields}
    if "primary_key" in keys:
        ds["primary_key"] = list(keys["primary_key"])
    if "unique_keys" in keys:
        ds["unique_keys"] = [list(k) for k in keys["unique_keys"]]
    ds["custom_extensions"] = extension(**ext)
    if "grain" in keys:
        _set_grain(ds,keys["grain"],keys.get("grain_unique",False))
    return ds


def documents(datasets, concepts, mappings, *, relations=(), conditional=(), metrics=()):
    sm = dict(name="physical", version=VERSION, datasets=datasets)
    if relations:
        sm["relationships"] = list(relations)
    if metrics:
        sm["metrics"] = list(metrics)
    on = dict(name="concepts", version=VERSION, ontology=concepts)
    mp = dict(name="bindings", version=VERSION, ontology_ref={"name": on["name"]},
              semantic_model_ref={"name": sm["name"]}, concept_mappings=mappings)
    if conditional:
        mp["custom_extensions"] = extension(conditional_mappings=list(conditional))
    return {"semantic_model": sm, "ontology": on, "mapping": mp}


class OBCompiler(TargetCompiler):
    target = "ob"

    def __init__(self, official, recoveries, *, unit="model", keys=None, relations=(), conditional=(),
                 concepts=(), mappings=(), metrics=(), samples=None, families=None, semantic=False, before_load=None, traces=None):
        if not re.fullmatch(r"[\w.-]+", unit):
            raise ValueError("bad unit name")
        self.official, self.recoveries, self.unit = official, recoveries, unit
        self.keys, self.samples = keys or {}, samples or {}
        self.domains = None
        self.population_plan = None
        self.metric_checks = None
        self.relations, self.conditional, self.metrics = relations, conditional, metrics
        self.concepts, self.mappings = concepts, mappings
        self.semantic = semantic
        self.families = families
        self.match_checks = ()
        self.bindings = {}
        self._csv_types = {}
        self.before_load = before_load
        self.traces = traces or {}
        self._withdrawn = set()
        self.ledger = {}

    def capabilities(self):
        return dict(version=VERSION, datatypes=sorted(DATATYPES), cardinality=CARDINALITY, sql_depth=4)

    def project(self, native_snapshot):
        self.bindings = {}
        self.match_checks = ()
        if native_snapshot is not None:
            sources, schemas = native_tables(native_snapshot)
            for path, r in self.recoveries.items():
                if sources.get(path) != r.source:
                    raise ValueError("unbound physical source")
                for t in r.tables:
                    if schemas.get(t.locator) != (tuple((h.raw, h.name) for h in t.headers), t.rows):
                        raise ValueError("reader differs from native graph")
        tables, data, coverage, reasons = [], {}, {}, {}
        partitions = {}
        local_members = set()
        if self.semantic:
            from .semantic import ProgramIndex, member_partitions
            index = ProgramIndex(native_snapshot,recovered=self.recoveries)
            partitions = member_partitions(native_snapshot,index=index)
            if enabled("ma"):
                local_members = {loc for v in index.views if v.kind=="entity" and index.fact(v,"MEMBER_IDENTITY")
                                 for loc in index.files[v.sources[0]]}
        planned, critical = [], []
        self._snapshot = native_snapshot
        self.ledger = {}
        expected = {}
        if self.semantic:
            expected = {v.id:v for v in native_snapshot.objects if isinstance(v,View)}
            planned.extend(expected)
            planned.extend(k for k in native_snapshot.roots if k.startswith("Expr:"))
        for path, r in self.recoveries.items():
            planned.append(path)
            usable = [t for t in r.tables if t.headers and (t.source.kind != "json" or t.tags["layout"] == "dictionary")]
            certified = certified_eof_prefix(r) and path not in self._withdrawn
            if not usable or r.counts.rejected and not certified:
                coverage[path] = Loss.UNSUPPORTED
                reasons[path] = ("EOF_READBACK_MISMATCH" if path in self._withdrawn else
                                 r.status if not r.tables else "REJECTED_RECORDS" if r.counts.rejected
                                 else "UNSUPPORTED_READER")
                continue
            coverage[path] = Loss.EXACT
            for t in usable:
                tags = dict(t.tags,bounded=bool(certified or len(r.tables)>1 or r.counts.footers),
                            blank_rows=t.row_ids is not None)
                if certified:
                    tags["eof"] = r.metadata["eof"]
                tables.append(replace(t,tags=tags,data=None))
                data[t.locator] = t
        if self.families is None:
            families = fold_families(tables)
        else:
            by_locator = {t.locator:t for t in tables}
            families = [replace(f,members=tuple(by_locator[t.locator] for t in f.members))
                        for f in self.families]
        members = [t for f in families for t in f.members]
        if len(members) != len(tables) or {id(t) for t in members} != {id(t) for t in tables}:
            raise ValueError("incomplete projection family coverage")
        named = set(self.keys) | {rel[side] for rel in self.relations for side in ("from","to")}
        bindings = []
        for i, family in enumerate(families):
            # Identical headers allow a family, but explicitly named relation endpoints
            # can select its DISTINCT interpretation without losing either role.
            groups, together = [], []
            for t in family.members:
                if t.tags.get("eof") or safe_name(Path(t.source.path).stem) in named:
                    groups.append((t,))
                else:
                    together.append(t)
            if together:
                by_support = {}
                for t in together:
                    by_support.setdefault(partitions.get(t.locator),[]).append(t)
                groups.extend(tuple(g) for g in by_support.values())
            parts = [b for group in groups for b in compile_physical_family(
                PhysicalFileFamily(group,family.template),self.official.root,self.official.resolve)]
            if len(parts)>1:
                # A partial glob cannot stand for one member-local namespace.
                parts = [piece for b in parts for piece in (
                    [PhysicalBinding(t.source.path,(t,)) for t in b.members]
                    if len(b.members)>1 and b.members[0].locator in local_members else [b])]
                label = f"logical_union:{i}"
                planned.append(label)
                coverage[label] = Loss.STRUCTURAL_LOSS
                reasons[label] = {"separate_datasets":[b.path for b in parts],"union":"retained in native graph"}
            bindings.extend(parts)
        concepts, mappings, datasets = list(self.concepts), list(self.mappings), []
        self.bindings = {}
        for binding in bindings:
            t = binding.members[0]
            base = safe_name(Path(binding.path).stem + ("_" + t.sheet if t.sheet else ""))
            name = base
            i = 1
            while name in self.bindings:
                i += 1
                name = f"{base}_{i}"
            self.bindings[name] = binding
            inferred = None
            if t.reader:
                locators = tuple(m.locator for m in binding.members)
                if locators not in self._csv_types:
                    self._csv_types[locators] = csv_types([data[loc] for loc in locators])
                inferred = self._csv_types[locators]
            ds = _dataset(name, binding, self.keys.get(name, {}), inferred)
            datasets.append(ds)
            for h in t.headers:
                ref = f"{name}.{h.safe}"
                concept = f"{name}__{h.safe}"
                concepts.append({"concept": concept, "type": "ValueType"})
                mappings.append({"concept": concept, "object_mappings": [{"expression": ref}]})
                planned.append(ref)
                coverage[ref] = Loss.EXACT if h.raw == h.safe else Loss.RENAMED
        for rel in self.relations:
            label = "relationship:" + rel["name"]
            planned.append(label)
            coverage[label] = Loss.EXACT
            if rel["from"] not in self.bindings or rel["to"] not in self.bindings:
                raise ValueError("unbound relationship endpoint")
            n = len(self.bindings[rel["from"]].members) * len(self.bindings[rel["to"]].members)
            if n > 1:
                reasons[label] = {"physical_pairs": n}
        for kind, items, key in (("metric", self.metrics, "name"), ("concept", self.concepts, "concept"),
                                 ("mapping", self.mappings, "concept"), ("conditional", self.conditional, "target")):
            for i, item in enumerate(items):
                label = f"{kind}:{item[key]}:{i}"
                planned.append(label)
                coverage[label] = Loss.EXACT
        doc = documents(datasets, concepts, mappings, relations=self.relations, conditional=self.conditional,
                        metrics=self.metrics)
        if self.semantic:
            from .semantic import ob_views
            domains = {} if enabled("mb") else None
            checks = {} if enabled("me") else None
            self.match_checks = ob_views(native_snapshot,self.bindings,doc,coverage,reasons,self.ledger,critical,
                                         index=index,domains=domains,metric_checks=checks)
            if set(planned)!=coverage.keys() or any(coverage[k] not in (Loss.EXACT,Loss.RENAMED) for k in critical):
                raise ValueError(f"incomplete ExpectedViews projection {set(planned)^coverage.keys()}")
            publish = enabled("p0")
            for key,v in expected.items():
                row = self.ledger.setdefault(key,dict(kind=v.kind))
                row.update(terminal=coverage[key].value,reason=reasons.get(key))
                if publish:
                    annotate(index,v,row)
        check_documents(doc,DATATYPES)
        if self.semantic:
            self.domains = domains
            self.metric_checks = checks
            self.population_plan = _eob(doc["mapping"]) if enabled("mc") else None
        self._projection = Projection(doc,coverage,tuple(planned),tuple(critical),reasons)
        return self._projection

    def bind_existing(self, doc):
        """Bind a fixed prediction to exactly the supplied inventory. Never invent or alter a path."""
        from ..registry import check_name

        bindings = {}
        for ds in doc["semantic_model"]["datasets"]:
            ext = _eob(ds)
            raw, parse = ext["raw"], ext.get("parse", {})
            path = raw["path"]
            check_name(path)
            if Path(path).is_absolute() or "\\" in path or raw.get("also_from"):
                raise ValueError("unregistered physical path")
            files = set(self.official.resolve(path) or ())
            if not files or not files <= self.recoveries.keys():
                raise ValueError("unregistered source")
            members = []
            for f in sorted(files):
                candidates = [t for t in self.recoveries[f].tables if t.sheet==parse.get("sheet",t.sheet)]
                if len(candidates)>1:
                    candidates = [t for t in candidates if t.block.body==parse.get("skiprows",0)]
                if len(candidates)!=1 or ("csv" if candidates[0].reader else candidates[0].source.kind)!=ext["source_kind"]:
                    raise ValueError("ambiguous reader binding")
                members.append(candidates[0])
            binding = PhysicalBinding(path, tuple(members))
            binding.verify(self.official.root, self.official.resolve, binding.contributions)
            bindings[ds["name"]] = binding
        self.bindings = bindings

    def serialize(self, projection, staging_dir):
        for kind, model in projection.documents.items():
            (staging_dir / f"{self.unit}.{kind}.yaml").write_text(
                yaml.dump(model,Dumper=_DUMPER, sort_keys=False, allow_unicode=True, width=160))

    def readback(self, staging_dir):
        return {kind: yaml.load((staging_dir / f"{self.unit}.{kind}.yaml").read_bytes(),Loader=_LOADER)
                for kind in ("semantic_model", "ontology", "mapping")}

    def _prefixes(self, con, folder):
        # The caller may discard Arrow buffers before the target reader runs.
        # Spool only certified prefixes. Subsequent epochs replay the same source.
        result = {}
        for name,binding in self.bindings.items():
            t = binding.members[0]
            if not t.tags.get("eof"):
                continue
            r = self.recoveries[t.source.path]
            if r.tables[0].data is None:
                from ..registry import SourceRegistry
                registry = SourceRegistry(self.official.root)
                ref = registry.register(t.source.path,completeness=t.source.completeness)
                if ref!=r.source:
                    raise ValueError("prefix source changed")
                r = read_delimited(registry,ref,con=con)
            if not certified_eof_prefix(r) or r.metadata["eof"]!=t.tags["eof"]:
                raise ValueError("stale EOF certificate")
            file = Path(folder)/f"prefix_{len(result)}.parquet"
            con.from_arrow(r.tables[0].scan()).write_parquet(str(file))
            result[name] = "read_parquet('"+str(file).replace("'","''")+"')"
        return result

    def validate(self, staging_dir):
        try:
            with TemporaryDirectory(dir=staging_dir) as folder:
                return self._validate(staging_dir,folder)
        except PrefixMismatch as exc:
            name = exc.args[0]
            plan = self._projection
            if self._validated!=plan.documents:
                raise ValueError("bounded projection changed before validation") from exc
            self._withdrawn.add(self.bindings[name].members[0].source.path)
            revised = self.project(self._snapshot)
            if not revised.documents["semantic_model"]["datasets"]:
                raise
            plan.documents,plan.coverage,plan.planned = revised.documents,revised.coverage,revised.planned
            plan.critical,plan.reasons = revised.critical,revised.reasons
            self._projection = plan
            self.serialize(plan,staging_dir)
            return self.validate(staging_dir)

    def _validate(self, staging_dir, folder):
        doc = self._validated = self.readback(staging_dir)
        check_documents(doc, DATATYPES)
        if self.metric_checks is not None:
            from .ob_checks import check_metrics
            check_metrics(doc["semantic_model"],self.metric_checks)
        if self.population_plan is not None and self.population_plan!=_eob(doc["mapping"]):
            raise ValueError("conditional binding changed before replay")
        for ds in doc["semantic_model"]["datasets"]:
            binding = self.bindings.get(ds["name"])
            raw = _eob(ds)["raw"]
            if not binding or raw.get("path") != binding.path or raw.get("also_from"):
                raise ValueError("raw path changed before loading")
        report, indexed = self.official.validate(staging_dir, self.unit)
        self.validation = dict(report, passed=False, wg_duckdb_validation="FAILED")
        if set(indexed) != self.bindings.keys():
            raise ValueError("unexpected datasets in readback")
        for name, binding in self.bindings.items():
            if set(binding.contributions) != indexed[name]:
                raise ValueError("LakeIndex membership mismatch")
        db = self.official.database(staging_dir)
        try:
            prefixes = self._prefixes(db.con,folder)
            if self.before_load is not None:
                self.before_load()
                self.before_load = None
            status = db.load()
            errors = {k: v for k, v in status.items() if v != "ok"}
            if errors and errors.keys()<=prefixes.keys() and not db.field_err:
                raise PrefixMismatch(next(iter(errors)))
            if errors or db.field_err or set(status) != set(indexed):
                raise ValueError(f"reader errors {errors} {list(db.field_err.items())[:3]}")
            details = check_execution(db.con, doc, self.bindings, self.official, self.samples,prefixes,self.domains,
                                      self.metric_checks)
            for names,expected in self.match_checks:
                actual = sum(details["matches"][name] for name in names)
                if isinstance(expected,tuple):
                    if not (expected[0]<=actual<=expected[1]):
                        raise ValueError(f"relationship matches changed for {names}: {actual} not in {expected}")
                elif actual!=expected:
                    raise ValueError(f"relationship matches changed for {names}: {actual} != {expected}")
            if self.semantic and {name for names,_ in self.match_checks for name in names}!=details["matches"].keys():
                raise ValueError("relationship missing native count evidence")
            details["native_match_checks"] = len(self.match_checks)
            for row in self.ledger.values():
                if "targets" in row:
                    row["readback"] = {x["name"]:details["matches"][x["name"]] for x in row["targets"]}
            details["expected_views"] = self.ledger
            published = {row["candidate"]:row["terminal"] for row in self.ledger.values()
                         if row.get("readback")}
            for trace in self.traces.values():
                if trace.new_assignment in published:
                    trace.publication_result = published[trace.new_assignment]
                    if "Changed" in trace.stages and "Published" not in trace.stages:
                        trace.stages.append("Published")
                elif trace.signature[-1].startswith("join_key"):
                    trace.publication_result = "OFF" if trace.new_assignment=="OFF" else "NOT_PUBLISHED"
            if self.traces:
                from dataclasses import asdict
                details["review_trace"] = [asdict(t) for t in self.traces.values()
                                           if t.signature[-1].startswith("join_key")]
        finally:
            db.con.close()
        return dict(report, passed=True, wg_duckdb_validation="PASSED", **details)
