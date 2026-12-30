"""Direct mapping and normalized JSON for the supported D2RQ subset."""
import json
import re
from pathlib import PurePosixPath

from .base import Loss, Projection, TargetCompiler, native_tables
from ..candidates.keys import tokens
from ..canonical import canonical_json
from ..ir import SourceBindingKind as Binding
from ..runtime.gates import require
from ..v16_flags import enabled

XSD = "http://www.w3.org/2001/XMLSchema#"
_COLUMN = r"[A-Za-z_]\w*\.[A-Za-z_]\w*"
_ATOM = re.compile(rf"({_COLUMN})\s*(<>|<=|>=|=|<|>)\s*(-?\d+(?:\.\d+)?|'(?:[^']|'')*')")
_JOIN = re.compile(rf"({_COLUMN})\s*=\s*({_COLUMN})")


def datatype(dtype):
    token = dtype.split("(")[0].strip().lower()
    kind = "string"
    if token in ("bigint", "int", "int2", "int4", "int8", "integer", "smallint", "smallserial", "serial", "bigserial"):
        kind = "integer"
    elif token in ("decimal", "numeric", "money"):
        kind = "decimal"
    elif token in ("real", "double", "double precision", "float", "float4", "float8"):
        kind = "double"
    elif token in ("boolean", "bool"):
        kind = "boolean"
    elif token.startswith("timestamp") or token=="datetime":
        kind = "dateTime"
    elif token in ("date", "time"):
        kind = token
    return f"<{XSD}{kind}>"


def reference_columns(bridges, declared=(), inferred=None):
    """Trace the provenance of references eligible to replace literal fields.

    A collapsed association traverses its first FK in reverse. Neither
    endpoint's business keys become references on that account. A sampled
    inclusion or a partial reference alone cannot consume a business value.
    """
    result = {}
    for edge in bridges:
        key = edge["mapping_id"]
        claim = (inferred or {}).get(key, {})
        if edge.get("condition") or key not in declared and not (
                claim.get("kind")=="STRICT_FK" and claim.get("target_unique") and not claim.get("orphans")):
            continue
        for equation in edge.get("join",()):
            left,right = equation.split(" = ")
            if (left.split(".")[0]+"_map"==edge["belongsToClassMap"] and
                    right.split(".")[0]+"_map"==edge.get("refersToClassMap")):
                if key in declared:
                    result[left] = "DECLARED"
                elif left not in result:
                    result[left] = "ALIGNED" if claim.get("alignment",0)>=8 else "INFERRED"
    return result


def publication_role(ddl,table,col,reference,decision=None):
    """Decide literal publication only. Identity patterns and joins stay intact."""
    primary = ddl.get("primary_key",())
    integer = datatype(ddl.get("columns",{}).get(col,""))==f"<{XSD}integer>"
    parts = tokens(col)
    compact = col.casefold() in (table.casefold()+"id",table[:1].casefold()+"id")
    technical = parts[-1:] in (("id",),("fk",)) or compact
    if len(primary)==1 and col in primary and (col in ddl.get("generated_ids",()) or integer and technical):
        return "SURROGATE"
    if reference:
        if technical or reference=="PARTICIPANT":
            return "REFERENCE"
        if col in primary:
            return "KEY_ATTRIBUTE"
        if any(col in key for key in ddl.get("unique",())):
            return decision or "KEY_ATTRIBUTE"
        if reference in ("INFERRED","ALIGNED") and not (integer and reference=="ALIGNED"):
            return "ATTRIBUTE"
        return "REFERENCE"
    return "ATTRIBUTE"


def participant_identifiers(declarations, verified, bridges):
    """Bind each part of a participant key to a single, verified target."""
    by_owner = {}
    for edge in bridges:
        if edge.get("condition") or len(edge.get("join",()))!=1:
            continue
        left,right = edge["join"][0].split(" = ")
        owner,col = left.split(".")
        target,key = right.split(".")
        if edge["belongsToClassMap"]==owner+"_map" and edge.get("refersToClassMap")==target+"_map":
            by_owner.setdefault(owner,{}).setdefault(col,[]).append((target,key))
    for owner,links in by_owner.items():
        ddl = declarations.get(owner,{})
        primary = ddl.get("primary_key",())
        if len(primary)<2 or not all(len(links.get(c,()))==1 for c in primary):
            continue
        targets = {c:links[c][0] for c in primary}
        if any((owner+"."+c,t+"."+k) not in verified for c,(t,k) in targets.items()):
            continue
        for col,(target,key) in targets.items():
            dest = declarations.get(target,{})
            if (not any(col in cols for cols in ddl.get("unique",()))
                    and datatype(ddl["columns"][col])==f"<{XSD}integer>"
                    and col.casefold() in (target.casefold()+"id",target[:1].casefold()+"id")
                    and publication_role(dest,target,key,None)=="SURROGATE"):
                yield owner+"."+col


def atoms(conditions, *, join=False):
    """Lex the whole conjunction. A quoted literal can itself contain the token AND."""
    parts = []
    for expr in ([conditions] if isinstance(conditions, str) else conditions):
        expr = expr.strip()
        pos = 0
        while True:
            match = (_JOIN if join else _ATOM).match(expr, pos)
            if not match:
                raise ValueError(f"unsupported atomic predicate {expr}")
            parts.append(" = ".join(match.groups()) if join else " ".join(match.groups()))
            pos = match.end()
            if pos == len(expr):
                break
            sep = re.match(r"\s+AND\s+", expr[pos:], re.I)
            if not sep:
                raise ValueError("only conjunctions of atomic predicates are supported")
            pos += sep.end()
    return parts


def class_map(name, concept, keys, *, conditions=(), blank_nodes=(), parents=()):
    obj = {"name": name, "class": concept, "id": "".join(f"/@@{k}@@" for k in keys)}
    if blank_nodes:
        obj["bNodeIdColumns"] = list(blank_nodes)
    if conditions:
        obj["condition"] = atoms(conditions)
    if parents:
        obj["subClassOf"] = list(parents)
    return obj


def bind_identity(subject, columns):
    """Upgrade a provisional blank-node subject only for a selected identity."""
    if subject["id"] or not columns or not all(re.fullmatch(_COLUMN,k) for k in columns):
        return False
    subject["id"] = "".join(f"/@@{k}@@" for k in columns)
    subject.pop("bNodeIdColumns",None)
    return True


def bridge(mapping_id, prop, owner, target, pairs=(), *, binding=Binding.DIRECT_JOIN, conditions=()):
    pairs = tuple(pairs)
    obj = dict(mapping_id=mapping_id, property=prop, belongsToClassMap=owner, refersToClassMap=target)
    if binding == Binding.SAME_ROW:
        require(not pairs, "SAME_ROW does not join")
    else:
        require(pairs, "relationship needs a physical join")
        if binding == Binding.SELF_REFERENCE:
            require(any(a != b for a,b in pairs) and all(a.split(".")[0] == b.split(".")[0] for a,b in pairs),
                    "invalid SELF_REFERENCE")
        obj["join"] = atoms([f"{a} = {b}" for a,b in pairs], join=True)
    if conditions:
        obj["condition"] = atoms(conditions)
    return obj


def participant_bridge(mapping_id, prop, src, dst, left, right):
    """Reverse the first incidence edge, preserving the declared hub joins."""
    if src==dst:  # This subset has no distinct aliases for repeated endpoints.
        return
    path = [(b,a) for a,b in left]+list(right)
    if all(re.fullmatch(_COLUMN,c) for edge in path for c in edge):
        return bridge(mapping_id,prop,src,dst,path,binding=Binding.VIA_ASSOCIATION)


def direct_mapping(schema):
    classes, attrs, rels = [], [], []
    coverage, reasons = {}, {}
    by_name = {}
    for name, t in schema.tables.items():
        table = name.rsplit(".", 1)[-1]
        by_name[name] = table
        columns = t.bindable_columns
        def unsupported(reason):
            for ident in (table,*(f"{table}.{col}" for col in columns)):
                coverage[ident],reasons[ident] = Loss.UNSUPPORTED,reason
        for key in t.unavailable_columns:
            ident = f"{table}.{key}"
            coverage[ident], reasons[ident] = Loss.UNSUPPORTED, "not present in physical export"
        if not re.fullmatch(r"[A-Za-z_]\w*",table):
            unsupported("unsupported physical table identifier")
            continue
        if not columns or not set(t.primary_key) <= set(columns):
            unsupported("no binding for declared identity")
            continue
        keys = [f"{table}.{k}" for k in t.primary_key]
        # The semantic projection can later replace a provisional blank node
        # with a witnessed business identity, independently of primary keys.
        if not all(re.fullmatch(_COLUMN, col) for col in keys):
            unsupported("unrepresentable composite identity")
            continue
        blank = [] if keys else [f"{table}.{c}" for c in columns if re.fullmatch(_COLUMN, f"{table}.{c}")]
        if not keys and not blank:
            unsupported("no representable row identity")
            continue
        classes.append(class_map(table+"_map", table, keys, blank_nodes=blank))
        coverage[table] = Loss.EXACT if keys else Loss.STRUCTURAL_LOSS
        if blank:
            reasons[table] = "row-value blank node; equal duplicate occurrences cannot be distinguished"
        for col in columns:
            ident = f"{table}.{col}"
            if not re.fullmatch(_COLUMN, ident):
                coverage[ident], reasons[ident] = Loss.UNSUPPORTED, "physical identifier not expressible"
                continue
            attrs.append(dict(mapping_id=f"attr_{table}__{col}", property=col, belongsToClassMap=table+"_map",
                              column=ident, datatype=datatype(t.columns[col])))
            coverage[ident] = Loss.EXACT
    for name, t in schema.tables.items():
        table = by_name[name]
        for i, fk in enumerate(t.foreign_keys):
            ident = f"fk_{table}_{i}"
            dest = by_name.get(fk.target)
            if not dest or coverage[table] == Loss.UNSUPPORTED or coverage[dest] == Loss.UNSUPPORTED or not (
                set(fk.columns) <= set(t.bindable_columns)
                and set(fk.referenced) <= set(schema.tables[fk.target].bindable_columns)
            ):
                coverage[ident], reasons[ident] = Loss.UNSUPPORTED, "foreign key endpoint unavailable"
                continue
            pairs = [(f"{table}.{a}", f"{dest}.{b}") for a,b in fk.pairs]
            if any(not re.fullmatch(_COLUMN, col) for pair in pairs for col in pair):
                coverage[ident], reasons[ident] = Loss.UNSUPPORTED, "unrepresentable foreign key column"
                continue
            mode = Binding.SELF_REFERENCE if table == dest else Binding.DIRECT_JOIN
            rels.append(bridge(ident, "ref_" + "_".join(fk.columns), table+"_map", dest+"_map", pairs, binding=mode))
            coverage[ident] = Loss.EXACT
    return dict(classes=classes, object_properties=rels, data_properties=attrs, translation_tables=[]), coverage, reasons


def _endpoints(model):
    """Bind each bridge to the tables reachable from its actual subject occurrence."""
    owners = {}
    for c in model["classes"]:
        cols = re.findall(r"@@(.*?)@@", c["id"]) or c["bNodeIdColumns"]
        require(all(re.fullmatch(_COLUMN, x) for x in cols), "invalid identity column")
        owners[c["name"]] = {x.split(".")[0] for x in cols}
    tables = {t["name"] for t in model["translation_tables"]}
    for group in ("classes", "object_properties", "data_properties"):
        for obj in model[group]:
            owner = obj.get("belongsToClassMap", obj.get("name"))
            reachable = owners[owner].copy()
            joins = [expr.split(" = ") for expr in obj.get("join", ())]
            links = [{x.split(".")[0] for x in pair} for pair in joins]
            while links:
                next_links = []
                for link in links:
                    if reachable & link:
                        reachable.update(link)
                    else:
                        next_links.append(link)
                require(len(next_links) < len(links), "disconnected join")
                links = next_links
            if group == "object_properties" and "constantValue" not in obj:
                dest = owners[obj["refersToClassMap"]]
                require(dest <= reachable, "unbound target occurrence")
                if joins and owners[owner] == dest:
                    require(any(x != y for x,y in joins), "spurious self-reference")
            if "column" in obj:
                require(obj["column"].split(".")[0] in reachable, "unbound data column")
            if "translateWith" in obj:
                require(obj["translateWith"] in tables, "unbound translation table")
            for expr in obj.get("condition", ()):
                require(expr.split(".")[0] in reachable, "unbound condition column")


def normalize(model):
    out = {}
    ids, classes = set(), set()
    for kind in ("classes", "object_properties", "data_properties", "translation_tables"):
        out[kind] = []
        for item in model.get(kind, ()):
            obj = dict(item)
            ident = obj["name"] if kind in ("classes","translation_tables") else obj["mapping_id"]
            require(re.fullmatch(r"[\w-]+", ident) and ident not in ids, "invalid or duplicate mapping ID")
            ids.add(ident)
            if kind == "classes":
                require(obj.get("class"), "missing class")
                classes.add(ident)
                uri = obj["id"]
                require(isinstance(uri, str) and (uri or obj.get("bNodeIdColumns")), "one composite id string")
                require(re.fullmatch(rf"(?:/@@{_COLUMN}@@)*", uri), "unsupported URI pattern")
            elif kind != "translation_tables":
                require(obj["belongsToClassMap"] in classes, "unbound source ClassMap")
                if "constantValue" in obj:
                    require(obj.get("condition") and re.fullmatch(r"[\w-]+",obj["constantValue"])
                            and not {"column","refersToClassMap","datatype"}.intersection(obj),
                            "guarded constant requires a guard and a single target")
                elif kind == "object_properties":
                    require(obj["refersToClassMap"] in classes, "unbound target ClassMap")
                else:
                    require(re.fullmatch(_COLUMN, obj["column"]) and re.fullmatch(
                        rf"<{re.escape(XSD)}[A-Za-z]\w*>", obj["datatype"]), "expected physical column and XSD IRI")
            if "join" in obj:
                obj["join"] = atoms(obj["join"], join=True)
            if "condition" in obj:
                obj["condition"] = atoms(obj["condition"])
            out[kind].append(obj)
    require(out["classes"], "empty mapping")
    from graphlib import TopologicalSorter
    ancestry = TopologicalSorter()
    for c in out["classes"]:
        parents = c.get("subClassOf",())
        # Standalone mappings may reference an external ontology superclass.
        ancestry.add(c["class"],*parents)
    ancestry.prepare()
    _endpoints(out)
    return out


def _populations(model):
    """A filtered subclass keeps the ordered URI template of its parent."""
    templates = {}
    for c in model["classes"]:
        templates.setdefault(c["class"],set()).add(c["id"])
    rows = {}
    for c in model["classes"]:
        if c.get("subClassOf") and c.get("condition"):
            for p in c["subClassOf"]:
                require(c["id"] and c["id"] in templates.get(p,()),"conditional identity mismatch")
            rows[c["name"]] = (c["id"],c["class"],tuple(c["subClassOf"]),tuple(c["condition"]))
    return rows


def static_iri_probe(roundtrip):
    """Probe the public adapter with two constant identities and two independent guards.

    The injected prediction reader returns JSON/D2RQ/RDF identities and the
    evaluator's comparison, plus the results of applying the parsed guards.
    A successful serialization alone cannot enable an entity projection.
    """
    names = ("a","b")
    iris = tuple("/fixed/"+k for k in names)
    guards = tuple(f"s.{k} = 1" for k in names)
    model = dict(classes=[class_map("s","Subject",["s.n"])]+[
        dict(name=k,**{"class":"Role"},id=iri) for k,iri in zip(names,iris)],
        object_properties=[dict(mapping_id="edge_"+k,property="has_role",belongsToClassMap="s",
            refersToClassMap=k,condition=[g]) for k,g in zip(names,guards)],
        data_properties=[],translation_tables=[])
    samples = ((1,1,0),(2,0,1),(3,None,None),(4,0,0))
    observations = roundtrip(model,samples)
    def observed(key):
        return tuple(observations.get(key,()))
    checks = dict(fixed_iris=observed("rdf")==iris,
                  conditional_references=observed("conditions")==guards and observed("targets")==names,
                  roundtrip=all(observed(key)==iris for key in ("json","d2rq","rdf")),
                  distinguishable=observations.get("equal") is False,
                  truth_table=observed("matches")==((1,iris[0]),(2,iris[1])))
    return dict(checks=checks,passed=all(checks.values()))


class BurrCompiler(TargetCompiler):
    target = "burr"

    def __init__(self, adapter, *, schema=None, model=None, semantic=False):
        self.adapter, self.schema, self.model = adapter, schema, model
        self.missing_datatypes = ()
        self.ledger = {}
        self.semantic = semantic
        self.guarded = None

    def capabilities(self):
        return {"composite_id": True, "join": "equi", "condition": "atomic conjunction", "datatype": XSD,
                "guarded_entity":False}

    def project(self, native_snapshot):
        if self.schema is not None:
            if native_snapshot is not None:
                declarations = dict(native_snapshot.declarations)
                require(all(declarations.get(k) == canonical_json(t.declaration())
                            for k, t in self.schema.tables.items()), "schema differs from native declarations")
            model, coverage, reasons = direct_mapping(self.schema)
        else:
            model = self.model
            coverage = {obj.get("mapping_id", obj.get("name")): Loss.EXACT for group in model.values() for obj in group}
            reasons = {}
        if self.semantic:
            from .semantic import burr_views
            self.ledger = {}
            burr_views(native_snapshot,model,coverage,reasons,ledger=self.ledger if enabled("p0") else None)
            concepts = {c["class"] for c in model["classes"]}
            require(all(set(c.get("subClassOf",()))<=concepts for c in model["classes"]),
                    "missing parent class")
        normalized = normalize(model)
        if native_snapshot is not None and self.schema is None:
            _, tables = native_tables(native_snapshot)
            columns = {f"{PurePosixPath(loc[0]).stem}.{raw}" for loc,(cols,_) in tables.items()
                       for raw,_ in cols}
            for group in ("classes","data_properties","object_properties"):
                for obj in normalized[group]:
                    refs = set(re.findall("@@(.*?)@@",obj.get("id","")))
                    refs.update(obj.get("bNodeIdColumns",()))
                    if "column" in obj:
                        refs.add(obj["column"])
                    for join in obj.get("join",()):
                        refs.update(join.split(" = "))
                    refs.update(cond.split(" ")[0] for cond in obj.get("condition",()))
                    for ref in refs-columns:
                        require(sum(k.casefold()==ref.casefold() for k in columns)==1,
                                "mapping column absent from native graph")
        for item in normalized["data_properties"]:
            if "datatype" in item:
                coverage[f"{item['mapping_id']}:object.datatype"] = Loss.EXACT
        if self.semantic and enabled("mc"):
            self.guarded = _populations(normalized)
        return Projection(normalized, coverage, tuple(coverage), reasons=reasons)

    def serialize(self, projection, staging_dir):
        (staging_dir / "prediction.json").write_text(canonical_json(projection.documents))

    def readback(self, staging_dir):
        return json.loads((staging_dir / "prediction.json").read_text())

    def validate(self, staging_dir):
        model = self._validated = self.readback(staging_dir)
        require(model == normalize(model), "non-normalized mapping")
        if self.guarded is not None:
            require(self.guarded==_populations(model),"guarded class population changed")
        result = self.adapter(model, staging_dir)
        self.missing_datatypes = result.pop("missing_datatype_ids", ())
        if self.ledger:
            result = dict(result,expected_views=self.ledger)
        return result

    def compare(self, projection, readback):
        if not super().compare(projection,readback):
            return False
        if self.missing_datatypes:
            projection.reasons = projection.reasons or {}
            for ident in self.missing_datatypes:
                key = f"{ident}:object.datatype"
                projection.coverage[key] = Loss.STRUCTURAL_LOSS
                projection.reasons[key] = "Verified RDF datatype absent from parsed bridge object"
        return True
