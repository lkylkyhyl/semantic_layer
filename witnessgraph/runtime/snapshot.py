"""Immutable snapshot directories, a single atomic CURRENT pointer and a durable failure log."""
from collections import defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import mkdtemp
from uuid import uuid4

if os.name != "nt":
    from fcntl import flock, LOCK_EX

from ..canonical import canonical_json, digest
from ..config import EXECUTOR_CONFIG, REVISION
from ..ir import ConflictClause, Stage, Snapshot, make
from ..registry import file_hash
from .gates import Gates, require

_NEXT = {Stage.DRAFT: Stage.NATIVE, Stage.NATIVE: Stage.PROJECTED, Stage.PROJECTED: Stage.RELEASED}


def transition(stage, new):
    require(stage in _NEXT and new in (_NEXT[stage], Stage.REJECTED), "invalid stage transition")
    return new


def affected(delta, dependencies):
    reverse = defaultdict(set)
    for node, dep in dependencies:
        reverse[dep].add(node)
    seen = set(delta)
    todo = list(seen)
    while todo:
        for node in reverse[todo.pop()]:
            if node not in seen:
                seen.add(node)
                todo.append(node)
    return seen


def _sync(path):
    if os.name == "nt" and path.is_dir():
        return
    fd = os.open(path, os.O_RDWR if os.name == "nt" else os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write(path, obj, *, sync=True):
    raw = canonical_json(obj).encode()
    path.write_bytes(raw)
    if sync:
        _sync(path)
    return sha256(raw).hexdigest()


def _inventory(directory, *, sync=False, hashes=None):
    files = {}
    for path in sorted(directory.rglob("*"), reverse=True):
        require(not path.is_symlink(), "symlink in snapshot")
        if path == directory / "manifest.json":
            continue
        if sync:
            _sync(path)
        if path.is_file():
            name = path.relative_to(directory).as_posix()
            files[name] = hashes[name] if hashes and name in hashes else file_hash(path)
    return files


class SnapshotStore:
    def __init__(self, run_dir):
        self.root = Path(run_dir)
        self.current = self.root / "CURRENT"
        for name in ("staging", "snapshots", "rejected"):
            (self.root / name).mkdir(parents=True, exist_ok=True)

    def load(self, *, verify=True):
        return self._load(verify)[0]

    def _load(self,verify):
        try:
            ref = json.loads(self.current.read_bytes())
        except FileNotFoundError:
            return None,None
        directory = self.root / "snapshots" / ref["id"]
        raw = (directory / "manifest.json").read_bytes()
        manifest = json.loads(raw)
        require(sha256(raw).hexdigest() == ref["digest"] and manifest["snapshot"]["id"] == ref["id"]
                and manifest["snapshot"]["stage"] == Stage.RELEASED, "bad manifest")
        if verify:
            require(_inventory(directory) == manifest["files"], "snapshot corruption")
        return manifest,ref

    def _invalidated(self, old, gates, edges, delta):
        if not old:
            return affected(delta, edges)
        prior = self.root / "snapshots" / old["id"] / "patch.json"
        raw = prior.read_bytes()
        require(sha256(raw).hexdigest() == old["native_hash"], "corrupt parent graph")
        before = {obj["id"]:obj for obj in json.loads(raw)["objects"]}
        current = gates.index
        changed = set(delta) | (before.keys() ^ current.keys())
        # IDs of immutable IR objects already commit to their semantic content.
        changed.update(k for k in before.keys() & current.keys() if ":" not in k
                       and digest(before[k]) != digest(current[k]))
        prior_edges = set(map(tuple, old["dependencies"]))
        changed.update(k for k, _ in prior_edges.symmetric_difference(edges))
        if old["revision"] != REVISION:
            changed.update(current)
        invalidated = affected(changed, prior_edges.union(edges))
        rechecked = {(k, h) for k, outcome, h in gates.graph.checks if outcome == "PASS"}
        for key in invalidated & before.keys() & current.keys():
            obj = current[key]
            if isinstance(obj, ConflictClause):
                require((obj.id, obj.scope_hash) in rechecked, "invalidated clause requires replay")
        return invalidated

    def _point(self, ref):
        tmp = self.root / (".current-" + uuid4().hex)
        _write(tmp, ref)
        os.replace(tmp, self.current)
        _sync(self.root)

    def commit(self, graph, registry, compilers, *, delta=(), fault=lambda step: None):
        with (self.root / ".lock").open("a") as lock:
            if os.name != "nt":
                flock(lock, LOCK_EX)
            return self._commit(graph, registry, tuple(compilers), delta, fault)

    def _commit(self, graph, registry, compilers, delta, fault):
        previous,old_ref = self._load(False)
        old = previous["snapshot"] if previous else {}
        path = Path(mkdtemp(dir=self.root / "staging"))
        gates = Gates(graph, registry)
        stage = Stage.DRAFT
        try:
            native_hash = _write(path / "patch.json",graph,sync=False)
            gates.native()
            edges = tuple(sorted(gates.edges))
            invalidated = self._invalidated(old, gates, edges, delta)
            stage = transition(stage, Stage.NATIVE)
            fault(stage)
            losses = gates.projected(compilers, path, native_hash)
            stage = transition(stage, Stage.PROJECTED)
            fault(stage)
            gates.current = "G9"
            gates.record("G9", {"revision": REVISION, "invalidated": sorted(invalidated)})
            hashes = {"patch.json":native_hash,
                      "executor_config.json":_write(path/"executor_config.json",EXECUTOR_CONFIG,sync=False),
                      "gates.json":_write(path/"gates.json",gates.records,sync=False)}
            files = _inventory(path,sync=True,hashes=hashes)
            targets = tuple(sorted((c.target, digest({k: v for k, v in files.items()
                                                      if k.startswith(c.target + "/")})) for c in compilers))
            snap = make(Snapshot, stage=Stage.RELEASED, revision=REVISION, native_hash=native_hash,
                        parent=old.get("id"), roots=graph.roots, dependencies=edges, targets=targets,
                        gates=tuple((k, digest(v)) for k, v in gates.records.items()), losses=losses)
            manifest = {"snapshot": snap, "files": files}
            ref = {"id":snap.id,"digest":_write(path/"manifest.json",manifest)}
            _sync(path)
            fault("before_move")
            final = self.root / "snapshots" / snap.id
            if not final.exists():
                os.replace(path, final)
            else:
                # Retry of a crash after the move. Never overwrite immutable artifacts.
                require(_inventory(final)==files and file_hash(final/"manifest.json")==ref["digest"],
                        "snapshot ID collision")
                from shutil import rmtree
                rmtree(path)
            _sync(final.parent)
            _sync(self.root / "staging")
            fault("before_current")
            try:
                self._point(ref)
                fault("after_current")
            except BaseException:
                if old_ref is None:
                    self.current.unlink(missing_ok=True)
                    _sync(self.root)
                else:
                    self._point(old_ref)
                raise
            transition(stage, Stage.RELEASED)
            return snap
        except BaseException as exc:
            failure = self.root / "rejected" / path.name
            if path.exists():
                os.replace(path, failure)
            else:
                failure.mkdir()
                _write(failure / "patch.json", graph)
            _write(failure / "failure.json", {"stage": transition(stage, Stage.REJECTED),
                                              "gate": gates.current, "reason": str(exc),
                                              "records": gates.records, "parent": old.get("id"),
                                              "validation": {c.target:getattr(c,"validation",None)
                                                             for c in compilers} if gates.current=="G8" else {}})
            _sync(failure)
            _sync(failure.parent)
            raise
