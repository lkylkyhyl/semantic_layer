"""Layered, content-addressed run provenance. Only code paths are inventoried."""
import ast
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import platform

from ..validation.official import BASE, BURR, CONTEXT, O
from ..validation.isolated import ROOT

RUNNERS = ROOT/"wg_experiments/runners"
VALIDATION = ROOT/"wg_experiments/validation"
DAB = CONTEXT.parents[2]
_VIEWS = {"runtime/catalog.py","runtime/parameters.py","runtime/readable.py"}
_BUILD_FUNCTIONS = {"_worker","_build_signature","_environment","_sources","_verify","_workspace","fingerprint"}


def _digest(value):
    return sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()


def _name(path):
    for directory,label in ((ROOT,""),(BASE,"baseline/"),(DAB,"context_tools/"),(O,"harness/"),(BURR,"evaluator/")):
        if path.is_relative_to(directory):
            return label+path.relative_to(directory).as_posix()
    raise ValueError("unregistered code location")


def _files(paths):
    return {_name(p):sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def _section(path,names):
    """Hash just the relevant entry points when one module spans two layers."""
    tree = ast.parse(path.read_text())
    parts = {n.name:ast.dump(n) for n in tree.body if isinstance(n,(ast.FunctionDef,ast.ClassDef))
             and n.name in names}
    if set(parts)!=names:
        raise ValueError(f"incomplete version inventory for {path.name}")
    return {_name(path)+"#"+",".join(sorted(names)):_digest(parts)}


def _dependencies():
    deps = dict(python=platform.python_version(),platform=platform.system()+"-"+platform.machine())
    for dist in ("duckdb","pyarrow","numpy","jsonschema","PyYAML","openpyxl","rdflib","sqlglot","pandas"):
        try:
            deps[dist] = version(dist)
        except PackageNotFoundError:
            deps[dist] = None
    return deps


def layered_digests(code,dependencies,config):
    """The snapshot, task set and data revision additionally scope the run key."""
    return {layer+"_revision":_digest((code[layer],dependencies[layer],config[layer]))
            for layer in ("build","solver","scorer")}


def mcp_sources(target):
    core = ROOT/"witnessgraph"
    paths = [*sorted((core/"mcp").glob("*.py")), core/"runtime/joins.py", RUNNERS/"mcp_tools.py"]
    paths.extend(core/p for p in _VIEWS)
    if target == "dab":
        paths.append(RUNNERS/"mcp_dab.py")
    if target == "ob_t2":
        paths.append(RUNNERS/"mcp_ontology.py")
    return _files(paths)


def versions(target,view=None,*,mcp=False):
    from witnessgraph.canonical import canonical_json
    from witnessgraph.config import EXECUTOR_CONFIG
    from witnessgraph.induction.client import MODEL
    from witnessgraph.induction.policies import POLICY_SHA256,POLICY_VERSION
    from witnessgraph.v16_flags import modules
    phase = RUNNERS/"phase3.py"
    runner = RUNNERS/f"eval_27b_{target}.py"
    core = ROOT/"witnessgraph"
    native = [p for p in core.rglob("*.py") if not p.is_relative_to(core/"mcp")
              and p.relative_to(core).as_posix() not in _VIEWS | {"runtime/joins.py"}]
    native.extend([VALIDATION/"isolated.py",VALIDATION/"official.py"])
    if target=="burr":
        native.append(VALIDATION/"burr_reader.py")
    build = _files(native) | _section(phase,_BUILD_FUNCTIONS)
    scoring,solving = [],[]
    if target=="dab":
        solving.extend([core/p for p in _VIEWS])
        solving.extend([DAB/"dabstep_eval"/name for name in ("agents.py","llm.py","sandbox.py")])
        solving.append(BASE/"baselines_eval/dabstep_harness.py")
        scoring = [DAB/"dabstep_eval/scorer.py",
                   DAB/"external/agentic-data-contracts/experiments/dabstep-contract-eval/vendor/dabstep_scorer.py"]
        solver = _files(solving) | _section(runner,{"_Monitor","_solve","_open_tasks"})
        if mcp:
            solver.update(mcp_sources(target))
    elif target=="ob":
        solver = _section(runner,{"_export"})
        scoring = [BASE/"bin/score_ob.py",BASE/"baselines_eval/ob_harness.py",
                   O/"scripts/score_report_11metrics.py",*sorted((O/"eob_t1/score").glob("*.py"))]
    elif target=="burr":
        solver = _files([VALIDATION/"burr_reader.py"])
        mapping = BURR/"evaluator/mapping_parser/mapping"
        parser = sorted(mapping.glob("*.py")) if (mapping/"__init__.py").is_file() else [mapping.with_suffix(".py")]
        scoring = [BASE/"baselines_eval/burr_harness.py",*parser,*(BURR/"evaluator"/name for name in
                   ("metrics/mapping_based.py","metrics/metric.py","metrics/name_based.py"))]
    else:
        raise ValueError("unknown evaluation target")
    deps = _dependencies()
    dependencies = {k:{d:deps[d] for d in names} for k,names in (
        ("build", [d for d in deps if d!="pandas"]),
        ("solver",("python","platform","duckdb","pandas","numpy","pyarrow")),
        ("scorer",("python","platform") if target=="dab" else tuple(deps)))}
    code = dict(build=build,solver=solver,scorer=_files([*scoring,runner,RUNNERS/"common.py"]),
                launchers=_files([phase,Path(__file__),runner]))
    config = dict(build=dict(target=target,model=MODEL,policy=POLICY_VERSION,policy_sha256=POLICY_SHA256,
                             executor=json.loads(canonical_json(EXECUTOR_CONFIG)),v16_modules=sorted(modules())),
                  solver=dict(target=target),scorer=dict(target=target))
    if target=="dab":
        from .eval_27b_dab import SOLVER_CONFIG
        config["solver"].update(view=view,model=MODEL,**SOLVER_CONFIG)
        if mcp:
            config["solver"]["transport"] = "mcp-stdio"
            dependencies["solver"]["pydantic"] = version("pydantic")
    return dict(**layered_digests(code,dependencies,config),code=code,dependencies=dependencies,config=config)


def seal(row):
    record = {k:v for k,v in row.items() if k!="record_sha256"}
    return record | dict(record_sha256=_digest(record))


def intact(row):
    return row.get("record_sha256")==seal(row)["record_sha256"]


def output_digests(paths):
    return {p.name:sha256(p.read_bytes()).hexdigest() for p in paths}
