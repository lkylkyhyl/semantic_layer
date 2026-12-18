"""Reuse one isolated prediction parser. Only JSON lines cross the process boundary."""
import atexit
from threading import Lock
from contextlib import redirect_stdout, suppress
import io
import json
import os
from pathlib import Path
import re
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from types import ModuleType

from .official import BURR

PROJECT = Path(__file__).resolve().parents[2]
PARSER = BURR / "evaluator/mapping_parser"
TEMPLATES = Path("evaluator/mapping_parser/d2rq_mapping/templates")


_lock = Lock()
_worker = _cwd = None


def _close():
    global _worker, _cwd
    worker, cwd = _worker, _cwd
    _worker = _cwd = None
    try:
        if worker:
            try:
                worker.stdin.close()
                worker.wait(timeout=3)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                with suppress(OSError):
                    worker.terminate()
                try:
                    worker.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    worker.kill()
                    worker.wait(timeout=2)
    finally:
        if worker:
            with suppress(OSError):
                worker.stdout.close()
        if cwd:
            cwd.cleanup()


atexit.register(_close)


def _start():
    global _worker, _cwd
    scratch = PROJECT/".tmp/burr"
    scratch.mkdir(parents=True,exist_ok=True)
    _cwd = TemporaryDirectory(dir=scratch)
    path = Path(_cwd.name)
    (path/TEMPLATES).mkdir(parents=True)
    for f in (BURR/TEMPLATES).glob("*.j2"):
        copyfile(f,path/TEMPLATES/f.name)
    env = dict(os.environ,WANDB_DISABLED="true",WANDB_MODE="disabled",PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=str(PROJECT),HOME=str(path),TMPDIR=str(path))
    def launch(stderr):
        return subprocess.Popen([sys.executable,"-B","-m",__name__],cwd=path,env=env,text=True,
                                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=stderr,bufsize=1)
    try:
        _worker = launch(subprocess.DEVNULL)
    except PermissionError as exc:
        if exc.filename != os.devnull:
            raise
        # The isolated build worker can open writable files only inside this checkout.
        with TemporaryFile(dir=path) as sink:
            _worker = launch(sink)


def burr_reader(model,destination):
    with _lock:
        if _worker is None or _worker.poll() is not None:
            _close()
            _start()
        _worker.stdin.write(json.dumps(model)+"\n")
        line = _worker.stdout.readline()
        if not line:
            raise RuntimeError("mapping parser stopped")
        report = json.loads(line)
        if "error" in report:
            raise ValueError(report["error"])
        copyfile(Path(_cwd.name)/"output.ttl",destination/"projection.ttl")
        return report


def _expect(actual, expected, what):
    if actual != expected:
        raise ValueError(f"{what}: got {actual!r}, expected {expected!r}")


def _read(model,metadata):
    from evaluator.mapping_parser.mapping import JsonMapping
    from rdflib import URIRef, Namespace, RDF
    def folded(predicate):
        return re.sub(r"'(?:[^']|'')*'",lambda m:m[0].lower(),predicate)

    source = JsonMapping(model, "sample", metadata)
    # The parser lowercases string literals. Check that transformation and keep the
    # original SQL spelling for guarded subtypes and constants. Ordinary mappings
    # still require an exact, unassisted parser roundtrip.
    guards = {c["name"] for c in model["classes"] if c.get("subClassOf")}
    guards.update(p["mapping_id"] for p in model["object_properties"] if "constantValue" in p)
    for obj in (*source.classes,*source.relations):
        if obj.mapping_id in guards and obj.condition and any(folded(c)!=c for c in obj.condition):
            _expect(list(map(str,obj.sql_condition)),list(map(folded,obj.condition)),"parsed condition")
            obj.sql_condition = obj.condition
    mapping = source.to_D2RQ_Mapping()
    graph = mapping.graph
    base = Namespace(dict(graph.namespaces())["base"])
    ns = Namespace("http://mapping/")
    q = Namespace("http://www.wiwiss.fu-berlin.de/suhl/bizer/D2RQ/0.1#")
    classes = {x.mapping_id: x for x in mapping.classes}
    rels = {x.mapping_id: x for x in mapping.relations}
    props = model["object_properties"] + model["data_properties"]
    _expect(set(classes), {o["name"] for o in model["classes"]}, "classes")
    _expect(set(rels), {o["mapping_id"] for o in props}, "relations")

    def check_predicates(item, obj, node):
        for field, values in (("join", obj.sql_join), ("condition", obj.sql_condition)):
            expected = sorted(item.get(field, ()))
            parsed = sorted(x.lower() for x in expected)
            _expect(sorted(str(x).lower() for x in values or ()), parsed, f"D2RQ {node} {field}")
            rdf_vals = sorted(map(str, graph.objects(node, q[field])))
            if field == "join":
                _expect([x.lower() for x in rdf_vals], parsed, f"RDF {node} {field}")
            else:
                _expect(rdf_vals, expected, f"RDF {node} {field}")
        translation = item.get("translateWith")
        _expect(obj.translate_with, translation, "translation link")
        _expect(graph.value(node, q.translateWith), ns[translation] if translation else None, "RDF translation link")

    for c in model["classes"]:
        cls, node = classes[c["name"]], ns[c["name"]]
        _expect(graph.value(node, RDF.type), q.ClassMap, "RDF ClassMap")
        _expect(graph.value(node, q["class"]), base[c["class"]], "RDF class")
        _expect(cls.class_uri, c["class"], "class name")
        keys = re.findall("@@(.*?)@@", c["id"])
        _expect([str(x) for x in cls.sql_uri_pattern or ()], [k.lower() for k in keys], "URI column order")
        if keys:
            _expect(str(graph.value(node, q.uriPattern)).lower(), c["id"].lower(), "RDF URI")
        blanks = c.get("bNodeIdColumns", [])
        _expect([str(x) for x in cls.sql_bNodeIdColumns or ()], [k.lower() for k in blanks], "blank node keys")
        rdf_blanks = graph.value(node, q.bNodeIdColumns)
        _expect([x.lower() for x in (str(rdf_blanks).split(",") if rdf_blanks else [])],
                [k.lower() for k in blanks], "RDF blank node keys")
        parents = set(c.get("subClassOf", ()))
        _expect(set(cls.parent_classes or ()), parents, "D2RQ parent classes")
        links = graph.objects(node, q.additionalClassDefinitionProperty)
        _expect({graph.value(x, q.propertyValue) for x in links}, {base[x] for x in parents}, "parent triples")
        check_predicates(c, cls, node)
    missing_dtype = []
    for item in props:
        obj, node = rels[item["mapping_id"]], ns[item["mapping_id"]]
        _expect(graph.value(node, RDF.type), q.PropertyBridge, "RDF PropertyBridge")
        _expect(obj.property, item["property"], "property")
        _expect(graph.value(node, q.property), base[item["property"]], "property IRI")
        for side in ("belongsToClassMap", "refersToClassMap"):
            actual = getattr(obj, side)
            target = item.get(side)
            _expect(actual.mapping_id if actual else None, target, side)
            _expect(graph.value(node, q[side]), ns[target] if target else None, "RDF endpoint")
        _expect(str(obj.sql_column) if obj.sql_column else None, item["column"].lower() if "column" in item else None, "physical column")
        if "constantValue" in item:
            _expect(obj.constantValue,item["constantValue"],"constant value")
            _expect(graph.value(node,q.constantValue),base[item["constantValue"]],"RDF constant value")
        if "datatype" in item:
            iri = item["datatype"][1:-1]
            _expect(graph.value(node, q.datatype), URIRef(iri), "datatype IRI")
            _expect(str(graph.value(node, q.column)).lower(), item["column"].lower(), "RDF column")
            if obj.datatype is None:
                missing_dtype.append(item["mapping_id"])
            else:
                _expect(str(obj.datatype).strip("<>"), iri, "object datatype")
        check_predicates(item, obj, node)
    tables = {t.mapping_name: t.translation_table for t in mapping.translation_tables}
    _expect(set(tables), {t["name"] for t in model["translation_tables"]}, "translation tables")
    for t in model["translation_tables"]:
        def pairs(entries):
            return sorted((str(e["databaseValue"]), str(e["targetValue"])) for e in entries)
        _expect(pairs(tables[t["name"]]), pairs(t["translations"]), "D2RQ translations")
        actual = [(str(graph.value(b, q.databaseValue)), str(graph.value(b, q.rdfValue)))
                  for b in graph.objects(ns[t["name"]], q.translation)]
        _expect(sorted(actual), pairs(t["translations"]), "translation triples")
    return dict(passed=True, classes=len(classes), properties=len(rels), rdf_triples=len(graph),
                datatype_iris=len(model["data_properties"]), datatype_missing_in_object=len(missing_dtype),
                missing_datatype_ids=missing_dtype)


if __name__ == "__main__":
    sys.path.insert(0,str(BURR))
    noop = ModuleType("wandb")
    noop.save = lambda *args,**kw: None
    sys.modules["wandb"] = noop
    metadata = json.loads((PARSER/"d2rq_mapping/base_meta.json").read_text())
    for line in sys.stdin:
        try:
            with redirect_stdout(io.StringIO()):
                report = _read(json.loads(line),metadata)
        except Exception as exc:
            report = {"error":f"{type(exc).__name__}: {exc}"}
        print(json.dumps(report),flush=True)
