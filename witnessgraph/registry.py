"""Authorized physical inputs. Check lexical exclusions before any filesystem query."""
from hashlib import sha256
import os
from pathlib import Path, PurePosixPath
import stat

import numpy as np

from .canonical import canonical_json, digest
from .config import HASH_CHUNK
from .ir import Completeness, SourceRef, make

_RANK = {level:i for i,level in enumerate(Completeness)}
_SKIP = bytes(i for i in range(256) if i not in (10,34))
_FORBIDDEN = ("heldout", "frozen", "gold-ontology", "groundtruth", "map_d2rq.ttl", "mapping.json")


def check_name(name: str):
    parts = PurePosixPath(name.replace("\\", "/")).parts
    if not parts or ".." in parts or "\x00" in name:
        raise PermissionError("invalid source path")
    for part in parts:
        token = part.casefold()
        if token == "mappings" or any(s in token for s in _FORBIDDEN):
            raise PermissionError("excluded physical source")


def _no_links(path: Path, root=None):
    for parent in (path, *path.parents):
        if parent == root:
            break
        if parent.is_symlink():
            raise PermissionError("symlinks are not authorized")


def file_hash(path: Path, stats=None) -> str:
    h = sha256()
    last_lf,ends_cr = -1,False
    with open(path, "rb", buffering=0, opener=lambda p, flags: os.open(p, flags | getattr(os,"O_NOFOLLOW",0))) as f:
        while chunk := f.read(HASH_CHUNK):
            h.update(chunk)
            if stats is not None:
                data = np.frombuffer(chunk,dtype=np.uint8)
                positions = np.flatnonzero(data==10)
                n = len(positions)
                q = int(np.count_nonzero(data==34)) if b'"' in chunk else 0
                base = stats[0]-stats[3]
                stats[0] += n
                logical = None
                if n and (q or stats[1] & 1):
                    # Escaped quotes toggle twice. Count embedded LF in C/NumPy on a
                    # compact stream of only quote and LF markers, carrying parity across chunks.
                    tokens = np.frombuffer(chunk.translate(None,_SKIP),dtype=np.uint8)
                    parity = np.bitwise_xor.accumulate((tokens==34).view(np.uint8))
                    logical = parity[tokens==10] == (stats[1]&1)
                    stats[3] += n-int(np.count_nonzero(logical))
                # DuckDB elides empty physical lines. Retain just their logical positions
                # while hashing, including CRLF and blank lines spanning chunk boundaries.
                if n and len(stats)>4:
                    widths = np.diff(positions,prepend=last_lf)
                    blank = widths==1
                    if widths.min()<=2:
                        cr = data[positions-1]==13
                        if positions[0]==0:
                            cr[0] = ends_cr
                        blank |= (widths==2)&cr
                        offsets = np.flatnonzero(blank if logical is None else blank[logical])
                        if offsets.size:
                            stats[4].append(offsets+base)
                last_lf = (int(positions[-1]) if n else last_lf)-len(chunk)
                ends_cr = chunk[-1]==13
                stats[1] += q
                stats[2] = int(not chunk.endswith(b"\n"))
    return h.hexdigest()


class SourceRegistry:
    def __init__(self, root, allowed=None, *, cache=None):
        self.root = Path(root).absolute()
        check_name(os.fspath(self.root))
        _no_links(self.root)
        if not self.root.is_dir():
            raise NotADirectoryError(self.root)
        self.allowed = frozenset(allowed) if allowed is not None else None
        self._hashes = {} if cache is None else cache
        self.sources: dict[str, SourceRef] = {}
        self.sizes = {}
        self.csv_stats = {}
        self.csv_embedded = {}
        self.csv_blanks = {}
        self._keys = {}
        self._located = {}

    def path(self, rel) -> Path:
        rel = os.fspath(rel)
        check_name(rel)
        if Path(rel).is_absolute() or "\\" in rel or PurePosixPath(rel).as_posix() != rel:
            raise PermissionError("expected a canonical relative path")
        if self.allowed is not None and rel not in self.allowed:
            raise PermissionError("source not on allowlist")
        path = self.root / rel
        _no_links(path, self.root)
        return path

    def register(self, rel, *, completeness=Completeness.COMPLETE, kind=None, locator=None):
        rel = os.fspath(rel)
        path = self.path(rel)
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            raise PermissionError("expected regular file")
        key = (path, info.st_mtime_ns, info.st_size)
        if key not in self._hashes:
            stats = [0, 0, 0, 0, []] if path.suffix.lower() in (".csv",".tsv") else None
            value = file_hash(path, stats)
            end = path.stat()
            if (info.st_mtime_ns, info.st_size, info.st_ino) != (end.st_mtime_ns, end.st_size, end.st_ino):
                raise OSError("source changed during registration")
            self._hashes[key] = value, stats
        value, stats = self._hashes[key]
        if stats is not None:
            self.csv_embedded[rel] = stats[3]
            if stats[4]:
                self.csv_blanks[rel] = np.concatenate(stats[4])
            self.csv_stats[rel] = (stats[0] + stats[2] - stats[3], stats[1])
        ref = make(SourceRef, kind=kind or path.suffix[1:].lower() or "binary",
                   path=rel, sha256=value, locator=canonical_json(locator or {"file": rel}),
                   completeness=completeness)
        self.sources[rel] = ref
        self.sizes[rel] = info.st_size
        self._keys[rel] = key
        return ref

    def scan(self, *, completeness=Completeness.COMPLETE):
        def walk(parent):
            for path in sorted(parent.iterdir()):
                rel = path.relative_to(self.root).as_posix()
                check_name(rel)
                if path.is_symlink():
                    raise PermissionError("symlink in input tree")
                if path.is_dir():
                    yield from walk(path)
                else:
                    yield rel
        names = sorted(self.allowed) if self.allowed is not None else walk(self.root)
        for name in names:
            self.register(name, completeness=completeness)
        return self

    def locate(self, ref, locator, completeness):
        if self.sources.get(ref.path) != ref:
            raise PermissionError("unknown physical anchor")
        if _RANK[completeness] > _RANK[ref.completeness]:
            raise ValueError("locator cannot upgrade source completeness")
        child = make(SourceRef, kind=ref.kind, path=ref.path, sha256=ref.sha256,
                     locator=canonical_json(locator), completeness=completeness)
        self._located[child.id] = child
        return child

    def verify(self, ref, verified=None):
        parent = self.sources.get(ref.path)
        if parent != ref and (self._located.get(ref.id) != ref or not parent or parent.sha256 != ref.sha256):
            raise PermissionError("source not registered or hash mismatch")
        if _RANK[ref.completeness] > _RANK[parent.completeness]:
            raise ValueError("locator cannot upgrade source completeness")
        if verified is not None and ref.path in verified:
            return
        path = self.path(ref.path)
        info = path.stat()
        if self._keys[ref.path] != (path, info.st_mtime_ns, info.st_size):
            raise OSError("stale source revision")
        if verified is not None:
            verified.add(ref.path)

    @property
    def manifest_hash(self):
        return digest(self.sources)
