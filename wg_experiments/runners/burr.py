"""Paired, schema-bound validation on explicitly enumerated packaged units."""
from collections import Counter
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from witnessgraph.build import build_pair, compile_burr
from witnessgraph.ir import Completeness as C
from witnessgraph.registry import SourceRegistry
from wg_experiments.controls.e1_local import compare
from wg_experiments.validation.burr_reader import burr_reader
from wg_experiments.validation.official import PACKAGED
from .common import OUT, isolate, manifest, release, require, save


def _columns(body):
    # The frozen exports have no CREATE ... AS, nested defaults or ALTER ... ADD COLUMN.
    for part in re.sub(r"\([^()]*\)","",body).split(","):
        key = re.match(r'\s*("([^"]|"")*"|\w+)',part)[1]
        if key.upper() not in ("PRIMARY","FOREIGN","CONSTRAINT","UNIQUE","CHECK"):
            yield key[1:-1] if key.startswith('"') else key.casefold()


def declaration_audit(dm):
    """Independent check on the frozen SQL subset, before any target projection."""
    text = "\n".join(dm.recovered["schema.sql"].metadata["lines"])
    observed = {name:json.loads(value) for name,value in dm.graph.declarations}
    tables = re.findall(r"CREATE\s+TABLE\s+([\w.]+)\s*\((.*?)\)\s*;",text,re.I|re.S)
    expected = {name.casefold():set(_columns(body)) for name,body in tables}
    require(expected=={n:set(t["columns"]) for n,t in observed.items()},"omitted DDL column")
    def cols(raw):
        return tuple(c.strip().strip('"').casefold() for c in raw.split(","))
    foreign = re.findall(r"foreign\s+key\s*\(([^)]+)\)\s*references\s+([\w.]+)\s*\(([^)]+)\)",text,re.I)
    refs = Counter((cols(a),n.split(".")[-1].casefold(),cols(b)) for a,n,b in foreign)
    emitted = Counter((tuple(f["columns"]),f["target"].split(".")[-1],tuple(f["referenced"]))
                      for t in observed.values() for f in t["foreign_keys"])
    require(refs==emitted and refs.total()==len(re.findall(r"\bREFERENCES\b",text,re.I)),"FK order changed")
    primary = sum(bool(t["primary_key"]) for t in observed.values())
    unique = sum(len(t["unique"]) for t in observed.values())
    require(primary==len(re.findall(r"\bPRIMARY\s+KEY\b",text,re.I))
            and unique==len(re.findall(r"\bUNIQUE\b",text,re.I)),"missing key")
    keys = re.findall(r"(?:PRIMARY\s+KEY|UNIQUE)\s*\(([^)]+)\)",text,re.I)
    require(Counter(cols(s) for s in keys if "," in s)==Counter(tuple(k) for t in observed.values()
            for k in (t["primary_key"],*t["unique"]) if len(k)>1),"composite key order changed")
    return dict(columns=sum(map(len,expected.values())),primary=primary,unique=unique,foreign=refs.total())


def run(item,path):
    registry = SourceRegistry(PACKAGED/item["unit"]).scan(completeness=C.SAMPLE)
    sql = registry.register("schema.sql",completeness=C.SCHEMA_ONLY)
    require(sql.sha256==item["schema_sha256"],"schema change")
    dm,full = build_pair(registry)
    require(sorted(dm.schema.tables)==sorted(item["tables"]),"different packaged tables")
    require(dm.graph.declarations==full.graph.declarations,"paired DDL mismatch")
    record = dict(unit=item["unit"],scenario_id=item["scenario_id"],ddl=declaration_audit(dm),pair=compare(full))
    for result in (dm,full):
        compiler = compile_burr(result,burr_reader)
        report = release(result,compiler,path/result.mode)
        check = report["validation"]
        require(check["passed"] and check["rdf_triples"]>0 and check["classes"]>0,"empty readback")
        record[result.mode] = report
    return record


def main():
    isolate(__spec__.name)
    requested = set(sys.argv[1:])
    for item in manifest("burr_dev20"):
        unit = item["unit"]
        if requested and unit not in requested:
            continue
        start = perf_counter()
        with TemporaryDirectory(dir=OUT) as path:
            record = run(item,Path(path))
        save(OUT/"burr"/(unit+".json"),record)
        print(unit,"PASS",round(perf_counter()-start,2),flush=True)


if __name__=="__main__":
    main()
