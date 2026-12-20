"""Linux test launcher. Confine new writes to the checkout, deny TCP and isolate caches."""
import ctypes as ct
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
TMP = ROOT / ".tmp"


def sandbox(*, ports=(), null_sink=False):
    libc = ct.CDLL(None, use_errno=True)
    u64 = ct.c_uint64

    def checked(rc):
        if rc < 0:
            raise OSError(ct.get_errno(), os.strerror(ct.get_errno()))
        return rc

    # Landlock ABI >= 4. Leave read-only library and authorized data access intact.
    abi = checked(libc.syscall(444, 0, 0, 1))
    if abi < 4:
        raise RuntimeError("Need Landlock ABI >= 4 for TCP confinement")
    write = (1 << 1) | sum(1 << b for b in range(4, 15))
    attr = (u64 * 2)(write, 3)
    rules = checked(libc.syscall(444, ct.byref(attr), ct.sizeof(attr), 0))
    directory = os.open(ROOT, os.O_PATH | os.O_DIRECTORY)
    allow = (u64 * 2)(write, directory)
    checked(libc.syscall(445, rules, 1, ct.byref(allow), 0))
    if null_sink:
        # The official scorers redirect their own console output to the null device.
        sink = os.open(os.devnull, os.O_PATH)
        try:
            null = (u64 * 2)(1 << 1, sink)
            checked(libc.syscall(445, rules, 1, ct.byref(null), 0))
        finally:
            os.close(sink)
    for port in ports:
        if port not in (18188, 18166, 18080, 8001, 8002, 8003):
            raise PermissionError("unapproved port")
        connect = (u64 * 2)(2, port)
        checked(libc.syscall(445, rules, 2, ct.byref(connect), 0))
    checked(libc.prctl(38, 1, 0, 0, 0))
    checked(libc.syscall(446, rules, 0))
    os.close(directory)
    os.close(rules)


if __name__ == "__main__":
    os.chdir(ROOT)
    sandbox()
    TMP.mkdir(exist_ok=True)
    for key, sub in dict(HOME="home", TMPDIR="", TMP="", TEMP="", EOB_CACHE="eob-cache",
                         XDG_CACHE_HOME="cache", XDG_DATA_HOME="data", XDG_CONFIG_HOME="config",
                         MPLCONFIGDIR="mpl", WANDB_DIR="", PYTHONPYCACHEPREFIX="pycache").items():
        path = TMP / sub
        path.mkdir(exist_ok=True)
        os.environ[key] = str(path)
    os.environ.update(WG_LANDLOCK="1", PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1", PYTHONPATH=str(ROOT),
                      PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", WANDB_MODE="disabled", WANDB_DISABLED="true",
                      OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", PYTHONHASHSEED="0",
                      PYTEST_ADDOPTS=f"-o cache_dir={TMP}/pytest_cache --basetemp={TMP}/pytest --log-file={TMP}/pytest.log")
    os.execv(sys.executable, [sys.executable, "-B", *sys.argv[1:]])
