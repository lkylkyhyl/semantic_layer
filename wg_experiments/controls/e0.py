"""Compilation-only control for caller-supplied isolated predictions. No source discovery."""
from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path

import duckdb

from witnessgraph.canonical import digest
from witnessgraph.compiler.base import Loss, Projection
from witnessgraph.compiler.burr import normalize, datatype, XSD
from witnessgraph.compiler.ob import DATATYPES, VERSION
from witnessgraph.compiler.ob_checks import _walk, check_documents
from witnessgraph.compiler.readback import roundtrip

E0_UNRECOVERABLE = "E0_UNRECOVERABLE"


@dataclass(frozen=True, slots=True)
class ControlResult:
    status: str
    report: object = None
    reasons: tuple = ()


def load_prediction(registry, rel):
    """The caller must supply an explicit prediction allowlist, never a traversed benchmark tree."""
    if registry.allowed is None or rel not in registry.allowed:
        raise PermissionError("expected an isolated prediction manifest")
    ref = registry.register(rel)
    return json.loads(registry.path(rel).read_text()), ref


def _ob(doc):
    for part in ("semantic_model", "ontology", "mapping"):
        doc[part]["version"] = VERSION
    sm, mp = doc["semantic_model"], doc["mapping"]
    mp.update(semantic_model_ref={"name": sm["name"]}, ontology_ref={"name": doc["ontology"]["name"]})
    refs = {}
    aliases = {"int":"Integer", "int64":"Integer", "varchar":"String", "bool":"Boolean",
               "double":"Float", "numeric":"Decimal", "timestamp":"DateTime"}
    aliases.update({k:"Integer" for k in "bigint smallint tinyint int2 int4 int8 serial bigserial".split()})
    aliases.update({"text":"String","char":"String","real":"Float","double precision":"Float",
                    "float4":"Float","float8":"Float","money":"Decimal"})
    aliases.update({x.lower(): x for x in DATATYPES})
    for ds in sm["datasets"]:
        for f in ds["fields"]:
            value = f["datatype"].strip("<>").removeprefix(XSD).removeprefix("xsd:")
            f["datatype"] = aliases[value.partition("(")[0].strip().lower()]
            refs.setdefault(f["name"], []).append(ds["name"] + "." + f["name"])
    for obj in _walk(mp["concept_mappings"]):
        key = obj.get("expression")
        if key in refs and len(refs[key]) == 1:
            obj["expression"] = refs[key][0]
    check_documents(doc, DATATYPES)
    return doc


def _burr(model):
    for key in ("classes","object_properties","data_properties","translation_tables"):
        model.setdefault(key, [])
    for c in model["classes"]:
        if isinstance(c["id"], list):
            c["id"] = "".join(c["id"])
    for group in ("object_properties","data_properties"):
        for i, obj in enumerate(model[group]):
            obj.setdefault("mapping_id",f"{group}_{i}")
            for field in ("belongsToClass","refersToClass"):
                if field in obj:
                    obj[field+"Map"] = obj.pop(field)
            if group == "data_properties" and "constantValue" not in obj:
                raw = obj["datatype"].strip("<>")
                token = raw.removeprefix(XSD).removeprefix("xsd:")
                if raw != token and token in {"string","int","integer","long","short","decimal","double",
                                              "float","boolean","dateTime","date","time"}:
                    obj["datatype"] = f"<{XSD}{token}>"
                elif token.partition("(")[0].strip().lower() in {
                        "string","text","varchar","char","int","int2","int4","int8","integer","bigint",
                        "smallint","real","decimal","numeric","double","double precision","float","bool",
                        "boolean","date","time","datetime","timestamp","money","serial","bigserial"}:
                    obj["datatype"] = datatype(token)
                else:
                    raise ValueError("unknown datatype")
    return normalize(model)


def compile_control(prediction, compiler, staging_dir):
    if not prediction or not isinstance(prediction,dict):
        return ControlResult(E0_UNRECOVERABLE, reasons=("no recoverable prediction",))
    original = digest(prediction)
    data = deepcopy(prediction)
    try:
        if compiler.target == "ob":
            doc = _ob(data)
            compiler.bind_existing(doc)
        elif compiler.target == "burr":
            doc = _burr(data)
        else:
            if not data.get("catalog") or not data.get("nodes"):
                raise ValueError("no declarative contract")
            doc = data
    except (KeyError,ValueError,PermissionError,TypeError,AttributeError,IndexError) as exc:
        return ControlResult(E0_UNRECOVERABLE, reasons=(str(exc),))
    coverage = {}
    for group, values in doc.items():
        before = prediction.get(group,[])
        if isinstance(values, list):
            for i, value in enumerate(values):
                if not isinstance(value,dict):
                    return ControlResult(E0_UNRECOVERABLE,reasons=(f"malformed section {group}",))
                key = value.get("mapping_id",value.get("id",value.get("name",i)))
                same = isinstance(before,list) and i<len(before) and value==before[i]
                coverage[f"{group}:{i}:{key}"] = Loss.EXACT if same else Loss.RENAMED
        else:
            coverage[group] = Loss.EXACT if values == before else Loss.RENAMED
    if compiler.target == "burr":
        for item in doc["data_properties"]:
            if "datatype" in item:
                coverage[f"{item['mapping_id']}:object.datatype"] = Loss.EXACT
    plan = Projection(doc, coverage, tuple(coverage))
    out = Path(staging_dir)
    out.mkdir(parents=True, exist_ok=True)
    compiler.serialize(plan, out)
    try:
        report = roundtrip(compiler, plan, out, original)
    except (ValueError, duckdb.BinderException, duckdb.ParserException, duckdb.ConversionException,
            duckdb.CatalogException, duckdb.InvalidInputException) as exc:
        return ControlResult(E0_UNRECOVERABLE, reasons=(str(exc),))
    return ControlResult("COMPILED", report)
