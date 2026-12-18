"""Static one-way dependency audit and Linux syscall audit of isolated validation runs."""
import ast
import json
from pathlib import Path
import re
import subprocess
import sys

from .official import CONTEXT, PUBLIC

ROOT = Path(__file__).resolve().parents[2]
TRACE = ("open,openat,openat2,creat,rename,renameat,renameat2,unlink,unlinkat,mkdir,mkdirat,rmdir,"
         "link,linkat,symlink,symlinkat,truncate,ftruncate,socket,connect,chdir,landlock_restrict_self,"
         "stat,lstat,newfstatat,statx,access,faccessat,faccessat2")
_BANNED = {"wg_experiments","baselines_eval","evaluator","ontologybench","burr","dabstep_eval",
           "manifest","manifests","eobverify","wandb","openai","requests","httpx","socket",
           "vllm","torch","transformers","llama_cpp","anthropic"}
_DATA = {"kramabench","bi-bench","fdabench","dabstep","astronomy","payments.csv","fees.json",
         "scenario_e","superstore","npd","ontologybench","heldout_195_frozen.jsonl"}


def imports():
    violations = []
    modules = sorted((ROOT / "witnessgraph").rglob("*.py"))
    for path in modules:
        tree = ast.parse(path.read_text())
        loaders = {"import_module","__import__"}
        loaders.update(n.asname for entry in ast.walk(tree) if isinstance(entry,ast.ImportFrom)
                       and entry.module in ("importlib","builtins") for n in entry.names
                       if n.name in loaders and n.asname)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [n.name for n in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [f"{node.module}.{n.name}" for n in node.names] if not node.level else []
            elif (isinstance(node,ast.Call) and node.args and
                  (getattr(node.func,"attr","")=="import_module" or
                   getattr(node.func,"id","") in loaders) and
                  isinstance(node.args[0],ast.Constant) and isinstance(node.args[0].value,str)):
                names = [node.args[0].value]
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                names = []
                if any(key in node.value.casefold() for key in _DATA):
                    violations.append((str(path.relative_to(ROOT)),node.lineno))
            else:
                continue
            for name in names:
                base = name.casefold().split(".")[0]
                http = base in {"urllib", "http", "ftplib", "smtplib", "telnetlib", "websockets",
                                "aiohttp", "urllib3", "xmlrpc", "asyncio", "_socket", "socketserver"}
                local = path == ROOT/"witnessgraph/induction/client.py" and base == "urllib"
                if base in _BANNED or (http and not local):
                    violations.append((str(path.relative_to(ROOT)),node.lineno))
    if violations:
        raise AssertionError(violations)
    return len(modules)


def _forbidden(path):
    s = "/"+path.casefold().lstrip("/")
    if s.endswith("/mappings") or any(x in s for x in ("heldout_195_frozen.jsonl","/gold-ontology","/groundtruth.ttl","/map_d2rq.ttl",
                            "/mappings/")):
        return True
    if s.endswith("/mapping.json") and "/ossie/ontology/" not in s:
        return True
    if str(CONTEXT)+"/" in path and path.split(str(CONTEXT)+"/")[-1] not in PUBLIC:
        return True
    return False


def analyze(trace):
    records = dict(restricted=0,write_opens=0,external_writes=0,forbidden_reads=0,tcp_connects=0,network_sockets=0)
    pending = {}
    cwd = {}
    for line in Path(trace).open(errors="replace"):
        pid, _, call = line.strip().partition(" ")
        call = call.lstrip()
        if "<unfinished ...>" in call:
            pending[pid] = call.partition("<unfinished")[0]
            continue
        if " resumed>" in call:
            call = pending.pop(pid,"") + call.partition(" resumed>")[2]
        syscall = call.partition("(")[0]
        if syscall=="landlock_restrict_self" and call.endswith("= 0"):
            records["restricted"]+=1
        if syscall=="socket":
            records["network_sockets"]+=1
        if syscall=="connect" and "AF_INET" in call:
            records["tcp_connects"]+=1
        if syscall in ("stat","lstat","newfstatat","statx","access","faccessat","faccessat2"):
            name = call.partition('"')[2].partition('"')[0]
            if _forbidden(name):
                records["forbidden_reads"]+=1
            continue
        if syscall in ("open","openat","openat2","creat"):
            opened = re.search(r'= \d+<([^>]+)>$',call)
            if not opened:
                if _forbidden(call.partition('"')[2].partition('"')[0]):
                    records["forbidden_reads"]+=1
                continue
            name = opened[1]
            if _forbidden(name):
                records["forbidden_reads"]+=1
            if re.search(r"O_(WRONLY|RDWR|APPEND|CREAT|TRUNC|TMPFILE)",call) or syscall=="creat":
                records["write_opens"]+=1
                if name!="/dev/null" and not name.startswith(str(ROOT)+"/"):
                    records["external_writes"]+=1
        elif call.endswith("= 0") and syscall=="chdir":
            cwd[pid] = Path(call.split('"')[1])
        elif call.endswith("= 0") and syscall in TRACE.split(",") and syscall not in (
                "socket","connect","landlock_restrict_self","ftruncate"):
            for name in re.findall(r'"([^"]*)"',call):
                path = (cwd.get(pid,ROOT)/name).absolute()
                if ROOT not in path.parents and path != ROOT:
                    records["external_writes"]+=1
    if not records["restricted"] or not records["write_opens"] or any(
            records[k] for k in ("external_writes","forbidden_reads","tcp_connects","network_sockets")):
        raise AssertionError(records)
    return records


def audit(label, args, *, env=None):
    trace = ROOT/".tmp"/(label+".trace")
    subprocess.run(["strace","-f","-qq","-y","-s","512","-e","trace="+TRACE,"-o",str(trace),
                    sys.executable,"-B","wg_experiments/validation/isolated.py",*args],cwd=ROOT,check=True,env=env)
    return analyze(trace)


if __name__=="__main__":
    report = {"core_modules": imports()}
    report["tests"] = audit("tests",["-m","pytest","-q"])
    # Trace overhead is intentionally excluded from production wall-clock reports.
    report["physical"] = audit("physical",["-m","wg_experiments.validation.sprint1_perf_probe",
                                           "--audit","--out",".tmp/audited_lakes.json"])
    print(json.dumps(report,indent=2))
    (ROOT/".tmp/audit.json").write_text(json.dumps(report,indent=2)+"\n")
