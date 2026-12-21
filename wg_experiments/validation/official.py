"""Read-only integrations for the prediction side of the three public interfaces."""
from contextlib import redirect_stdout
from functools import lru_cache
from importlib.util import module_from_spec, spec_from_file_location
import io
import os
from pathlib import Path
import sys

WORKSPACE = Path(__file__).resolve().parents[3]
FOLLOWUP = WORKSPACE / "ontologybench_followup"
O = FOLLOWUP / "OntologyBench" / "harness"
BURR = FOLLOWUP / "benchmarks_inspect" / "Burr"
BASE = WORKSPACE / "witnessgraph_baselines_20261213"
LAKES = FOLLOWUP / "eob-lake"
PACKAGED = BASE / "full_runs" / "burr_full58" / "_packaged_lakes"
CONTEXT = WORKSPACE / "decision_eval_20261208/data/dabstep/context"
PUBLIC = ("acquirer_countries.csv", "fees.json", "manual.md", "merchant_category_codes.csv",
          "merchant_data.json", "payments-readme.md", "payments.csv")


@lru_cache
def _module(name, path):
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def catalog(layer):
    if str(BASE) not in sys.path:
        sys.path.insert(0, str(BASE))
    from baselines_eval.dabstep_harness import CatalogLayer
    return CatalogLayer(layer)


@lru_cache
def _schema(name):
    guide = O / "guide"
    validate = _module("wg_ossie",guide/"ossie/validation/validate.py")
    path = validate.default_schema_path() if name=="semantic_model" else guide/"ossie/ontology"/f"{name}.json"
    return validate.load_schema_or_report(path)


class OfficialOB:
    def __init__(self, registry):
        self.root = registry.root
        self.core = _module("wg_official_core", O / "eob_t1/score/core.py")
        self.reader = _module("wg_official_reader", O.parent / "gold_tools/verify/eobverify.py")
        if registry.allowed is None:
            self.lake = self.core.LakeIndex(self.root)
        else:
            # Never enumerate other files when a caller supplied a subset.
            self.lake = self.core.LakeIndex.__new__(self.core.LakeIndex)
            self.lake.root = self.root
            self.lake.files = sorted(registry.sources)
            self.lake.by_base = {}
            for name in self.lake.files:
                for alias in (Path(name).name,Path(name).stem):
                    self.lake.by_base.setdefault(alias,[]).append(name)
        if set(self.lake.files) != registry.sources.keys():
            raise PermissionError("unexpected physical reader inventory")

    def resolve(self, path):
        return self.lake.resolve(path)

    def validate(self, path, unit):
        guide = O / "guide"
        validate = _module("wg_ossie", guide / "ossie/validation/validate.py")
        check = _module("wg_check_eob", guide / "check_eob.py")
        log = io.StringIO()
        with redirect_stdout(log):
            for name in ("semantic_model", "ontology", "mapping"):
                schema = _schema(name)
                if schema is None or not validate.validate_file(path / f"{unit}.{name}.yaml", schema):
                    raise ValueError(log.getvalue()[-3000:])
            if check.main(path, unit):
                raise ValueError(log.getvalue()[-3000:])
        model = self.core.build_model(path, unit, self.lake)
        if model.unmapped_datasets:
            raise ValueError(model.unmapped_datasets)
        result = dict(ossie=3, eob_errors=0,
                      official_sql_validation="PASSED" if validate.SQLGLOT_AVAILABLE else "SKIPPED")
        return result, model.tables

    def database(self, path):
        db = self.reader.UnitDB(str(path.parent),"",path.name,str(self.root))
        # UnitDB materializes raw, base and projected copies. Spill inside the project.
        db.con.execute("SET preserve_insertion_order=false"); db.con.execute("SET memory_limit='8192MiB'")
        db.con.execute("SET temp_directory=?",[str(Path(__file__).resolve().parents[2]/".tmp"/f"unit-db-{os.getpid()}")])
        return db
