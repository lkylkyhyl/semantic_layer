"""Fixed workspace boundaries and release integrity checks shared by the two CLIs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT.parent / "data/vc-slam"
CSV = DATA / "rawdata_csv_samples"
OUT = ROOT.parent / "results/vc"
ARMS = ("wg_l0_full", "wg_27b_auto")


def units(folder, subset=None, expected=101):
    if folder.resolve() != folder:
        raise PermissionError("linked CSV directory")
    files = sorted(p for p in folder.iterdir() if re.fullmatch(r"[0-9]{4}\.csv", p.name))
    if len(files) != expected or any(p.is_symlink() or not p.is_file() for p in files):
        raise ValueError(f"expected {expected} regular four-digit CSVs, found {len(files)}")
    names = [p.stem for p in files]
    if subset and (len(set(subset)) != len(subset) or set(subset) - set(names)):
        raise ValueError("unknown or duplicate unit")
    return [k for k in names if not subset or k in subset]


def parser():
    p = argparse.ArgumentParser()
    p.add_argument("--arms", nargs="+", choices=ARMS, default=ARMS)
    p.add_argument("--units", nargs="+", help="optional four-digit subset of the 101 CSVs")
    return p


def configure(ports=()):
    # The shared sandbox normally allows writes inside the checkout. Here only VC
    # output is writable, including DuckDB spills and library caches.
    from ..validation import isolated
    if OUT.resolve() != OUT:
        raise PermissionError("linked output path")
    OUT.mkdir(exist_ok=True, parents=True)
    isolated.ROOT = OUT
    isolated.sandbox(ports=ports)
    for name, sub in dict(HOME="home", TMPDIR="tmp", TMP="tmp", TEMP="tmp",
                          XDG_CACHE_HOME="xdg", XDG_CONFIG_HOME="config", XDG_DATA_HOME="data",
                          MPLCONFIGDIR="mpl", EOB_CACHE="eob").items():
        path = OUT / "cache" / sub
        path.mkdir(exist_ok=True, parents=True)
        os.environ[name] = str(path)
    os.environ.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1",
                      PYTHONDONTWRITEBYTECODE="1", PYTHONHASHSEED="0", PYTHONNOUSERSITE="1",
                      NO_PROXY="*", no_proxy="*", WANDB_MODE="disabled")
    sys.dont_write_bytecode = True
    os.chdir(OUT / "cache")


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + uuid4().hex)
    with tmp.open("x", encoding="utf8") as f:
        json.dump(obj, f, sort_keys=True, ensure_ascii=False, allow_nan=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def build_revision():
    paths = [*sorted((ROOT / "witnessgraph").rglob("*.py")),
             ROOT / "wg_experiments/runners/phase3.py", Path(__file__),
             Path(__file__).with_name("build.py")]
    return digest(json.dumps({str(p.relative_to(ROOT)): digest(p.read_bytes()) for p in paths},
                             sort_keys=True).encode())


def verify(base, info, arm, unit, sha, revision):
    from ..runners.phase3 import _verify
    if (info["arm"], info["unit"], info["sha256"], info["revision"], info["target"]) != (
            arm, unit, sha, revision, "dab"):
        raise ValueError("stale release metadata")
    if not re.fullmatch("[a-f0-9]{32}", info["attempt"]):
        raise ValueError("invalid attempt")
    run = base / "runs" / info["attempt"]
    if run.resolve() != run or not (run / "CURRENT").is_file():
        raise ValueError("missing release")
    pointer = json.loads((run / "CURRENT").read_bytes())
    if not re.fullmatch("Snapshot:[0-9a-f]{64}", pointer["id"]):
        raise ValueError("invalid snapshot id")
    patch = _verify(run, info).parent / "patch.json"
    if info["degraded"]:
        raise ValueError("degraded release")
    return patch
