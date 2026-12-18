"""Reproducible dataset preparation, PDF/table parsing, deduplication & atomic manifest freezing.

Prepares clean, isolated manifests under `data/decision_benchmarks/<tier>/<benchmark>/`:
  - `cases.jsonl`    : runtime QA inputs ONLY (NO gold, NO evidence_pages, NO reference_program)
  - `golds.jsonl`    : isolated scoring labels ONLY (loaded by evaluator/scorer process only)
  - `doc_jobs.jsonl` : offline construction jobs ONLY (NO questions, NO golds, allowlisted template IDs)
  - `docs/*.json`    : verified parsed heterogeneous documents (pages + native tables + chart anchors)
  - `vision_cache.json` (optional): shared offline Gemini chart-reading cache (`ok=True` entries only)
  - `manifest.json`  : atomically written SHA-256 inventory, doc aliases, bucket counts, and seed

Hardened against Codex R1 P0/P1 findings:
- Official FinMMDocR schema (`ground_truth`, `python_solution`, modality-mapped `evidence`, `texts`,
  `images`), joint text+image SHA-256 deduplication, gold-independent `doc_jobs` sampling, and
  shuffled final `cases` so prefixes are never bucket-sorted.
- FinanceBench GitHub `/pdfs/{doc_name}.pdf` fallback, retryable placeholders, strict missing-PDF
  quarantine (0-page docs NEVER enter main QA), 0-based -> 1-based `evidence_page_num`,
  `evidence_doc_name`, and canonical `doc_id` alias map.
- MMLongBench-Doc strict PDF validation (never scores `Not answerable` on empty workspace),
  stringified `evidence_pages` parsing (`"[3, 5]"` -> `[3, 5]`), and `answer_format` preservation.
- DocFinQA empty-Context rejection & duplicate ID guard.
- Vision cache never persists `ok=False` failures (allows retry) and uses persistent usage log.
"""

from __future__ import annotations

import argparse
import ast
import errno
import hashlib
import json
import os
import random
import re
import secrets
import shutil
import stat
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dabstep_eval.benchmark_io import (
    Case,
    DocJob,
    GoldRecord,
    SourceRef,
    _VISION_CACHE_ALLOWED_KEYS,
    assert_not_frozen_heldout,
    is_valid_vision_cache_entry,
    load_dabstep_batch2_direct,
    sha256_file,
    sha256_text,
)

DEFAULT_OUT_ROOT = ROOT / "data" / "decision_benchmarks"
DEFAULT_SEED = 20261207
PARSER_VERSION = "pymupdf_vec_v2"


def _import_pymupdf():
    try:
        import pymupdf  # type: ignore[import-not-found]
        return pymupdf
    except ImportError:
        import fitz  # type: ignore[import-not-found]
        return fitz


def _win_pin_verified_dir(verified_dir: Path, confine_r: Path) -> int:
    """Pin `verified_dir` WITHOUT FILE_SHARE_DELETE so Windows blocks concurrent directory rename/junction swap."""
    import ctypes

    class _BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("dwFileAttributes", ctypes.c_uint32),
            ("ftCreationTime", ctypes.c_uint64),
            ("ftLastAccessTime", ctypes.c_uint64),
            ("ftLastWriteTime", ctypes.c_uint64),
            ("dwVolumeSerialNumber", ctypes.c_uint32),
            ("nFileSizeHigh", ctypes.c_uint32),
            ("nFileSizeLow", ctypes.c_uint32),
            ("nNumberOfLinks", ctypes.c_uint32),
            ("nFileIndexHigh", ctypes.c_uint32),
            ("nFileIndexLow", ctypes.c_uint32),
        ]

    kernel32 = ctypes.windll.kernel32
    CreateFileW = kernel32.CreateFileW
    CreateFileW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    ]
    CreateFileW.restype = ctypes.c_void_p
    CloseHandle = kernel32.CloseHandle
    CloseHandle.argtypes = [ctypes.c_void_p]
    CloseHandle.restype = ctypes.c_int
    GetFileInformationByHandle = kernel32.GetFileInformationByHandle
    GetFileInformationByHandle.argtypes = [ctypes.c_void_p, ctypes.POINTER(_BY_HANDLE_FILE_INFORMATION)]
    GetFileInformationByHandle.restype = ctypes.c_int
    GetFinalPathNameByHandleW = kernel32.GetFinalPathNameByHandleW
    GetFinalPathNameByHandleW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
    GetFinalPathNameByHandleW.restype = ctypes.c_uint32

    FILE_LIST_DIRECTORY = 0x0001
    FILE_SHARE_READ_WRITE = 0x0001 | 0x0002  # Deliberately OMIT FILE_SHARE_DELETE!
    OPEN_EXISTING = 3
    FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    FILE_ATTRIBUTE_DIRECTORY = 0x0010
    FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    handle = CreateFileW(
        str(verified_dir),
        FILE_LIST_DIRECTORY,
        FILE_SHARE_READ_WRITE,
        None,
        OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT,
        None,
    )
    if handle == INVALID_HANDLE_VALUE or not handle:
        raise OSError(f"Failed to pin verified output directory handle for `{verified_dir}`")
    try:
        info = _BY_HANDLE_FILE_INFORMATION()
        if not GetFileInformationByHandle(handle, ctypes.byref(info)):
            raise OSError(f"GetFileInformationByHandle failed for `{verified_dir}`")
        if (info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) or not (info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY):
            raise PermissionError(f"Output directory is a junction/reparse point or non-directory: `{verified_dir}`")
        buf_len = 512
        while True:
            buf = ctypes.create_unicode_buffer(buf_len)
            res = GetFinalPathNameByHandleW(handle, buf, buf_len, 0)
            if res == 0:
                raise OSError(f"GetFinalPathNameByHandleW failed for `{verified_dir}`")
            if res < buf_len:
                raw = buf.value
                if raw.startswith("\\\\?\\UNC\\"):
                    raw = "\\\\" + raw[8:]
                elif raw.startswith("\\\\?\\"):
                    raw = raw[4:]
                final_p = Path(raw).resolve()
                break
            buf_len = res + 1
        if final_p != verified_dir or not final_p.is_relative_to(confine_r):
            raise PermissionError(f"Pinned output directory escaped `{confine_r}`: `{final_p}`")
        return int(handle)
    except Exception:
        CloseHandle(handle)
        raise


def _win_close_handle(handle: int) -> None:
    import ctypes

    kernel32 = ctypes.windll.kernel32
    CloseHandle = kernel32.CloseHandle
    CloseHandle.argtypes = [ctypes.c_void_p]
    CloseHandle.restype = ctypes.c_int
    CloseHandle(handle)


def _ensure_and_pin_posix_output_dir(target_dir: Path, *, confine_root: Path | None = None) -> tuple[int, Path]:
    """Walk & create `target_dir` strictly from `/` via O_NOFOLLOW dir_fd without ever calling `.resolve()` first."""
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    if ".." in target_dir.parts or (confine_root is not None and ".." in confine_root.parts):
        raise PermissionError(f"Path traversal (`..`) refused in confined output directory: {target_dir!r}")
    raw_target = Path(os.path.abspath(str(target_dir)))
    if confine_root is not None:
        raw_root = Path(os.path.abspath(str(confine_root)))
        try:
            rel_parts = raw_target.relative_to(raw_root).parts
        except ValueError as exc:
            raise PermissionError(f"Output directory escaped `{confine_root}`: {target_dir}") from exc
        if any(p in ("", ".", "..") for p in rel_parts):
            raise PermissionError(f"Invalid output subdirectory component under `{confine_root}`: {target_dir}")
        walk_parts = list(raw_root.parts[1:]) + list(rel_parts)
    else:
        walk_parts = list(raw_target.parts[1:])

    if not raw_target.parts or raw_target.parts[0] != "/":
        raise PermissionError(f"Expected absolute POSIX path, got {raw_target!r}")
    cur_fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    cur_p = Path("/")
    try:
        for part in walk_parts:
            if part in ("", ".", ".."):
                raise PermissionError(f"Invalid path component {part!r} in {raw_target!r}")
            try:
                nxt_fd = os.open(part, dir_flags, dir_fd=cur_fd)
            except FileNotFoundError:
                try:
                    os.mkdir(part, 0o755, dir_fd=cur_fd)
                except FileExistsError:
                    pass
                nxt_fd = os.open(part, dir_flags, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = nxt_fd
            cur_p = cur_p / part
        return cur_fd, cur_p
    except OSError as exc:
        try:
            os.close(cur_fd)
        except OSError:
            pass
        if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.EACCES):
            raise PermissionError(f"Output directory symlink/escape blocked on `{raw_target}`: {exc}") from exc
        raise


def _ensure_confined_output_dir(target_dir: Path, *, confine_root: Path | None = None) -> Path:
    """Create/verify an output directory strictly WITHOUT following symlinks or Windows NTFS junctions."""
    if os.name != "nt" and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"):
        dir_fd, verified_p = _ensure_and_pin_posix_output_dir(target_dir, confine_root=confine_root)
        try:
            return verified_p
        finally:
            try:
                os.close(dir_fd)
            except OSError:
                pass

    if confine_root is not None:
        if _is_symlink_or_junction(confine_root):
            raise PermissionError(f"Output root symlink/junction refused: {confine_root}")
        if confine_root.exists() and not confine_root.is_dir():
            raise PermissionError(f"Output root path is not a real directory: {confine_root}")
        confine_root.mkdir(parents=True, exist_ok=True)
        root_r = confine_root.resolve()
        try:
            rel_parts = target_dir.relative_to(confine_root).parts
        except ValueError:
            try:
                rel_parts = target_dir.relative_to(root_r).parts
            except ValueError as exc:
                raise PermissionError(f"Output directory escaped `{confine_root}`: {target_dir}") from exc
        cur = confine_root
        for part in rel_parts:
            if part in ("", ".", ".."):
                raise PermissionError(f"Invalid output subdirectory component {part!r} under `{confine_root}`")
            cur = cur / part
            if _is_symlink_or_junction(cur):
                raise PermissionError(f"Output subdirectory symlink/junction escapes `{confine_root}`: {cur}")
            if cur.exists():
                if not cur.is_dir():
                    raise PermissionError(f"Output subdirectory path is not a real directory: {cur}")
            else:
                cur.mkdir()
        cur_r = cur.resolve()
        if not cur_r.is_relative_to(root_r):
            raise PermissionError(f"Output directory escaped `{confine_root}`: {cur}")
        return cur_r

    if _is_symlink_or_junction(target_dir):
        raise PermissionError(f"Output directory symlink/junction refused: {target_dir}")
    target_dir.mkdir(parents=True, exist_ok=True)
    if _is_symlink_or_junction(target_dir):
        raise PermissionError(f"Output directory symlink/junction refused: {target_dir}")
    return target_dir.resolve()


def _write_bytes_atomic(path: Path, data: bytes, *, confine_root: Path | None = None) -> None:
    leaf_name = path.name
    if not leaf_name or leaf_name in (".", "..") or "/" in leaf_name or "\\" in leaf_name:
        raise PermissionError(f"Invalid atomic output filename: {path!r}")

    # POSIX: walk & pin target dir strictly from pinned `confine_root` dir_fd (zero double-resolve race),
    # then create temp file, os.replace(), and error unlink strictly inside that SAME pinned dir_fd!
    if os.name != "nt" and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"):
        dir_fd, verified_dir = _ensure_and_pin_posix_output_dir(path.parent, confine_root=confine_root)
        tmp_leaf: str | None = None
        fd: int | None = None
        closed_by_fdopen = False
        try:
            open_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            for _ in range(32):
                cand_leaf = f".{leaf_name}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
                try:
                    fd = os.open(cand_leaf, open_flags, 0o600, dir_fd=dir_fd)
                    tmp_leaf = cand_leaf
                    break
                except FileExistsError:
                    continue
            if fd is None or tmp_leaf is None:
                raise RuntimeError(f"Failed to allocate unique temp file in `{verified_dir}`")
            closed_by_fdopen = True
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_leaf, leaf_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            tmp_leaf = None
        except Exception:
            if fd is not None and not closed_by_fdopen:
                try:
                    os.close(fd)
                except OSError:
                    pass
            if tmp_leaf is not None:
                try:
                    os.unlink(tmp_leaf, dir_fd=dir_fd)
                except OSError:
                    pass
            raise
        finally:
            try:
                os.close(dir_fd)
            except OSError:
                pass
        return

    # Windows: pin verified_dir WITHOUT FILE_SHARE_DELETE for the ENTIRE mkstemp + write + os.replace + cleanup!
    verified_dir = _ensure_confined_output_dir(path.parent, confine_root=confine_root)
    confine_r = confine_root.resolve() if confine_root is not None else verified_dir
    dir_handle = _win_pin_verified_dir(verified_dir, confine_r) if os.name == "nt" else None
    try:
        target_in_verified = verified_dir / leaf_name
        fd, tmp_name = tempfile.mkstemp(prefix=f".{leaf_name}.", suffix=".tmp", dir=str(verified_dir))
        tmp_path = Path(tmp_name)
        closed_by_fdopen = False
        try:
            if os.name == "nt":
                final_tmp = _win_final_path_from_fd(fd).resolve()
                if final_tmp.parent != verified_dir or not final_tmp.is_relative_to(confine_r):
                    raise PermissionError(
                        f"Output temp file escaped confined directory `{verified_dir}` via junction/reparse swap: {final_tmp}"
                    )
            closed_by_fdopen = True
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, target_in_verified)
        except Exception:
            if not closed_by_fdopen:
                try:
                    os.close(fd)
                except OSError:
                    pass
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
    finally:
        if dir_handle is not None:
            _win_close_handle(dir_handle)


def _append_bytes_confined(path: Path, data: bytes, *, confine_root: Path | None = None) -> None:
    """Append bytes strictly to a non-symlink regular file inside a pinned confined output directory."""
    leaf_name = path.name
    if not leaf_name or leaf_name in (".", "..") or "/" in leaf_name or "\\" in leaf_name:
        raise PermissionError(f"Invalid confined append filename: {path!r}")

    if os.name != "nt" and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"):
        dir_fd, verified_dir = _ensure_and_pin_posix_output_dir(path.parent, confine_root=confine_root)
        try:
            try:
                fd = os.open(
                    leaf_name,
                    os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0),
                    0o600,
                    dir_fd=dir_fd,
                )
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.EACCES, errno.EISDIR, errno.ENXIO):
                    raise PermissionError(f"Refusing to append to symlink/FIFO/non-regular file `{verified_dir / leaf_name}`: {exc}") from exc
                raise
            closed_by_fdopen = False
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise PermissionError(f"Refusing to append to non-regular file `{verified_dir / leaf_name}`")
                closed_by_fdopen = True
                with os.fdopen(fd, "ab") as fh:
                    fh.write(data)
                    fh.flush()
                    os.fsync(fh.fileno())
            finally:
                if not closed_by_fdopen:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
        finally:
            try:
                os.close(dir_fd)
            except OSError:
                pass
        return

    verified_dir = _ensure_confined_output_dir(path.parent, confine_root=confine_root)
    confine_r = confine_root.resolve() if confine_root is not None else verified_dir
    dir_handle = _win_pin_verified_dir(verified_dir, confine_r) if os.name == "nt" else None
    try:
        target = verified_dir / leaf_name
        if _is_symlink_or_junction(target):
            raise PermissionError(f"Refusing to append to symlink/junction file: {target}")
        fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o600)
        closed_by_fdopen = False
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise PermissionError(f"Refusing to append to non-regular file: {target}")
            if os.name == "nt":
                final_p = _win_final_path_from_fd(fd).resolve()
                if final_p.parent != verified_dir or final_p.name.lower() != leaf_name.lower() or not final_p.is_relative_to(confine_r):
                    raise PermissionError(f"Append handle escaped confined directory `{verified_dir}`: {final_p}")
            closed_by_fdopen = True
            with os.fdopen(fd, "ab") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
        finally:
            if not closed_by_fdopen:
                try:
                    os.close(fd)
                except OSError:
                    pass
    finally:
        if dir_handle is not None:
            _win_close_handle(dir_handle)


def _write_text_atomic(path: Path, text: str, *, confine_root: Path | None = None) -> None:
    _write_bytes_atomic(path, text.encode("utf-8"), confine_root=confine_root)


def _write_jsonl_atomic(path: Path, items: list[dict[str, Any]], *, confine_root: Path | None = None) -> str:
    payload = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in items)
    raw = payload.encode("utf-8")
    _write_bytes_atomic(path, raw, confine_root=confine_root)
    return hashlib.sha256(raw).hexdigest()


def _table_rows_to_markdown(rows: list[list[Any]]) -> str:
    if not rows:
        return ""
    cleaned = [[("" if cell is None else str(cell).replace("\n", " ").strip()) for cell in row] for row in rows]
    width = max(len(r) for r in cleaned)
    padded = [r + [""] * (width - len(r)) for r in cleaned]
    header = "| " + " | ".join(padded[0]) + " |"
    sep = "| " + " | ".join(["---"] * width) + " |"
    body = ["| " + " | ".join(r) + " |" for r in padded[1:]]
    return "\n".join([header, sep, *body])


def _safe_artifact_stem(raw_id: str) -> str:
    """Collision-free filesystem stem combining readable prefix + 8-hex SHA of original ID."""
    prefix = re.sub(r"[^A-Za-z0-9._-]+", "_", str(raw_id)).strip("_")[:64] or "doc"
    return f"{prefix}_{sha256_text(str(raw_id))[:8]}"


def parse_pdf_to_doc_json(
    pdf_path: Path,
    *,
    source_id: str,
    doc_id: str,
    render_chart_pages_dir: Path | None = None,
    confine_root: Path | None = None,
    max_pages: int | None = None,
    pdf_bytes_override: bytes | None = None,
) -> dict[str, Any]:
    """Parse a PDF via PyMuPDF from ONE verified in-memory byte buffer (zero SHA/open swap race!)."""
    pymupdf = _import_pymupdf()
    if pdf_bytes_override is not None:
        pdf_bytes = bytes(pdf_bytes_override)
    else:
        p = assert_not_frozen_heldout(pdf_path)
        if _is_symlink_or_junction(p):
            raise PermissionError(f"Symlink PDF refused: {p}")
        p_res = p.resolve()
        loaded = _open_confined_regular_file_bytes(p_res, root=p_res.parent, hf_blobs=None, raw_path_hint=str(p))
        if loaded is None:
            raise FileNotFoundError(f"PDF file not found or not a regular file: {p}")
        pdf_bytes = loaded
    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    pages_out: list[dict[str, Any]] = []
    try:
        total = len(doc)
        limit = min(total, max_pages) if max_pages else total
        for idx in range(limit):
            page = doc[idx]
            page_no = idx + 1
            text = page.get_text("text") or ""
            tables_out: list[dict[str, Any]] = []
            try:
                finder = page.find_tables()
                for t_idx, tab in enumerate(finder.tables):
                    rows = tab.extract() or []
                    if rows:
                        tables_out.append({
                            "table_id": f"p{page_no}_t{t_idx}",
                            "rows": rows,
                            "markdown": _table_rows_to_markdown(rows),
                        })
            except Exception:
                pass

            charts_out: list[dict[str, Any]] = []
            imgs = page.get_images(full=True) or []
            try:
                drawings = page.get_drawings() or []
            except Exception:
                drawings = []
            # Detect BOTH raster images AND non-trivial vector charts/plots
            has_visual = bool(imgs) or (len(drawings) >= 15)
            if has_visual and render_chart_pages_dir is not None:
                verified_chart_dir = _ensure_confined_output_dir(render_chart_pages_dir, confine_root=confine_root)
                # Content-addressed render filename + confined atomic replace (never follows pre-existing dir/file symlink!)
                img_file = verified_chart_dir / f"{pdf_sha[:12]}_p{page_no}.png"
                pix = page.get_pixmap(dpi=150)
                pix_bytes = pix.tobytes("png")
                existing_img = _open_confined_regular_file_bytes(
                    img_file, root=verified_chart_dir, hf_blobs=None, raw_path_hint=str(img_file)
                ) if not _is_symlink_or_junction(img_file) else None
                if existing_img != pix_bytes:
                    _write_bytes_atomic(img_file, pix_bytes, confine_root=confine_root)
                img_sha = hashlib.sha256(pix_bytes).hexdigest()
                charts_out.append({
                    "region_id": f"p{page_no}_c0",
                    "image_path": str(img_file.resolve()),
                    "image_sha256": img_sha,
                    "caption": f"Page {page_no} visual/chart content ({len(imgs)} image(s), {len(drawings)} vector drawing(s))",
                })
            elif has_visual:
                charts_out.append({
                    "region_id": f"p{page_no}_c0",
                    "image_path": "",
                    "image_sha256": sha256_text(f"{pdf_sha}:p{page_no}:imgs={len(imgs)}:draw={len(drawings)}"),
                    "caption": f"Page {page_no} visual/chart content ({len(imgs)} image(s), {len(drawings)} vector drawing(s))",
                })

            pages_out.append({
                "page": page_no,
                "text": text,
                "tables": tables_out,
                "charts": charts_out,
            })
    finally:
        doc.close()

    return {
        "source_id": source_id,
        "doc_id": doc_id,
        "version": f"sha256:{pdf_sha[:12]}",
        "content_sha256": pdf_sha,
        "parser_version": PARSER_VERSION,
        "max_pages_limit": int(max_pages or 0),
        "page_count": len(pages_out),
        "pages": pages_out,
    }


def _write_manifest(
    out_dir: Path,
    *,
    benchmark: str,
    cases: list[Case],
    golds: list[GoldRecord],
    doc_jobs: list[DocJob],
    seed: int,
    doc_id_aliases: dict[str, str] | None = None,
    extra: dict[str, Any] | None = None,
) -> Path:
    # Strict uniqueness & integrity validation BEFORE writing manifest
    case_ids = [c.case_id for c in cases]
    gold_ids = [g.case_id for g in golds]
    job_ids = [j.doc_id for j in doc_jobs]
    if len(case_ids) != len(set(case_ids)):
        dups = [k for k, v in Counter(case_ids).items() if v > 1]
        raise ValueError(f"Duplicate case_id(s) in {benchmark}: {dups[:10]}")
    if len(gold_ids) != len(set(gold_ids)):
        dups = [k for k, v in Counter(gold_ids).items() if v > 1]
        raise ValueError(f"Duplicate gold case_id(s) in {benchmark}: {dups[:10]}")
    if len(job_ids) != len(set(job_ids)):
        dups = [k for k, v in Counter(job_ids).items() if v > 1]
        raise ValueError(f"Duplicate doc_id(s) in {benchmark} doc_jobs: {dups[:10]}")
    if set(case_ids) != set(gold_ids):
        raise RuntimeError(f"Case/Gold ID mismatch: {len(case_ids)} cases vs {len(gold_ids)} golds")

    # Verify every Case source exists and has non-zero pages for document benchmarks
    for c in cases:
        if not c.allowed_sources:
            raise ValueError(f"Case {c.case_id!r} in {benchmark} has empty allowed_sources.")
        for s in c.allowed_sources:
            sp = assert_not_frozen_heldout(s.path)
            if not sp.is_file():
                raise FileNotFoundError(f"Source file missing for case {c.case_id!r}: {sp}")
            if s.kind in ("pdf_parsed", "ocr_pages", "text_table") and s.page_count <= 0:
                raise ValueError(f"Zero-page document source {s.source_id!r} refused for case {c.case_id!r}.")

    out_dir = _ensure_confined_output_dir(out_dir)
    cases_path = out_dir / "cases.jsonl"
    golds_path = out_dir / "golds.jsonl"
    jobs_path = out_dir / "doc_jobs.jsonl"

    cases_sha = _write_jsonl_atomic(cases_path, [c.to_dict() for c in cases], confine_root=out_dir)
    golds_sha = _write_jsonl_atomic(golds_path, [g.to_dict() for g in golds], confine_root=out_dir)
    jobs_sha = _write_jsonl_atomic(jobs_path, [j.to_dict() for j in doc_jobs], confine_root=out_dir)

    bucket_counts = dict(sorted(Counter(c.modality_bucket for c in cases).items()))
    unique_docs = len({c.doc_id for c in cases if c.doc_id})
    manifest = {
        "benchmark": benchmark,
        "seed": seed,
        "num_cases": len(cases),
        "num_unique_case_docs": unique_docs,
        "num_doc_jobs": len(doc_jobs),
        "modality_buckets": bucket_counts,
        "doc_id_aliases": dict(doc_id_aliases or {}),
        "cases_file": str(cases_path.resolve()),
        "cases_sha256": cases_sha,
        "golds_file": str(golds_path.resolve()),
        "golds_sha256": golds_sha,
        "doc_jobs_file": str(jobs_path.resolve()),
        "doc_jobs_sha256": jobs_sha,
        "extra": extra or {},
    }
    mpath = out_dir / "manifest.json"
    _write_text_atomic(mpath, json.dumps(manifest, ensure_ascii=False, indent=2), confine_root=out_dir)
    return mpath


def _parse_int_page_list(raw: Any) -> list[int]:
    """Strictly parse integer page lists (JSON/Python list, scalar int, or pure comma/semicolon-separated ints).

    NEVER extracts stray digits from free text (e.g. `'unmapped (revision 2)'` -> `[]`).
    """
    if raw is None or isinstance(raw, bool):
        return []
    val = raw
    if isinstance(val, str):
        s = val.strip()
        if not s or s.lower() in ("none", "null", "n/a", "na", "[]"):
            return []
        parsed = None
        for parser in (json.loads, ast.literal_eval):
            try:
                parsed = parser(s)
                break
            except Exception:
                continue
        if parsed is not None:
            val = parsed
        else:
            parts = [p.strip() for p in re.split(r"[,;]+", s) if p.strip()]
            if not parts:
                return []
            out_toks: list[int] = []
            for tok in parts:
                m_tok = re.fullmatch(r"(?:(?:page[\s_-]*|p))?(-?[0-9]+)", tok, flags=re.IGNORECASE)
                if not m_tok:
                    return []
                out_toks.append(int(m_tok.group(1)))
            return out_toks
    if isinstance(val, int) and not isinstance(val, bool):
        return [val]
    if isinstance(val, (list, tuple, set)):
        out: list[int] = []
        for item in val:
            if isinstance(item, int) and not isinstance(item, bool):
                out.append(item)
            elif isinstance(item, str):
                m_i = re.fullmatch(r"(?:(?:page[\s_-]*|p))?(-?[0-9]+)", item.strip(), flags=re.IGNORECASE)
                if not m_i:
                    return []
                out.append(int(m_i.group(1)))
            else:
                return []
        return out
    return []


# ---------------------------------------------------------------------------
# 1. DABstep Batch 2 (Local, Zero External Download)
# ---------------------------------------------------------------------------


def prepare_dabstep_b2(out_root: Path, tasks_path: Path | None = None, limit: int | None = None) -> Path:
    out_dir = out_root / "dabstep_b2"
    out_dir.mkdir(parents=True, exist_ok=True)
    cases, golds_map = load_dabstep_batch2_direct(tasks_path=tasks_path, limit=limit)
    golds = [golds_map[c.case_id] for c in cases]
    # Note: DABstep shares 1 corpus (7 files) — recorded honestly as 1 DocJob
    doc_jobs = [
        DocJob(
            doc_id="dabstep_lake_v1",
            benchmark="dabstep_b2",
            sources=cases[0].allowed_sources if cases else [],
            build_spec_id="default_financial_v1",
            cluster_id="dabstep_lake_v1",
            metadata={"note": "Single shared 7-file data lake; use FinMMDocR/DocFinQA for N>=100 construction tests."},
        )
    ] if cases else []
    return _write_manifest(
        out_dir,
        benchmark="dabstep_b2",
        cases=cases,
        golds=golds,
        doc_jobs=doc_jobs,
        seed=DEFAULT_SEED,
        extra={"heldout_guard": "heldout_195_frozen.jsonl strictly excluded + positive allowlist"},
    )


# ---------------------------------------------------------------------------
# 2. FinanceBench (Open-Source 150 QAs + SEC Filing PDFs)
# ---------------------------------------------------------------------------


_FINANCEBENCH_JSONL_URL = (
    "https://raw.githubusercontent.com/patronus-ai/financebench/main/data/financebench_open_source.jsonl"
)
_FINANCEBENCH_DOC_INFO_URL = (
    "https://raw.githubusercontent.com/patronus-ai/financebench/main/data/financebench_document_information.jsonl"
)
_FINANCEBENCH_PDF_BASE_URL = (
    "https://raw.githubusercontent.com/patronus-ai/financebench/main/pdfs/"
)
_FINANCEBENCH_TRUSTED_HOSTS = frozenset({
    "raw.githubusercontent.com",
    "objects.githubusercontent.com",
    "github.com",
    "www.sec.gov",
    "sec.gov",
})


def _is_trusted_financebench_url(url: str) -> bool:
    """Allow ONLY official HTTPS FinanceBench GitHub or SEC EDGAR document URLs (no open redirects or untrusted hosts!)."""
    try:
        parsed = urllib.parse.urlparse(str(url or "").strip())
    except Exception:
        return False
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").lower()
    if host not in _FINANCEBENCH_TRUSTED_HOSTS:
        return False
    raw_path = urllib.parse.unquote(parsed.path or "")
    parts = [p for p in raw_path.split("/") if p]
    if any(p == ".." for p in parts):
        return False
    if host in ("raw.githubusercontent.com", "github.com"):
        return raw_path.startswith("/patronus-ai/financebench/")
    if host in ("www.sec.gov", "sec.gov"):
        return raw_path.startswith("/Archives/edgar/") or raw_path.startswith("/ix")
    # objects.githubusercontent.com is GitHub's signed content redirect CDN
    return bool(parts)


class _StrictRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, url_validator: Any):
        super().__init__()
        self._url_validator = url_validator

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved_new = urllib.parse.urljoin(req.full_url, newurl)
        if not self._url_validator(resolved_new):
            raise PermissionError(f"Blocked untrusted HTTP redirect target: {resolved_new!r}")
        return super().redirect_request(req, fp, code, msg, headers, resolved_new)


def _download_bytes(url: str, timeout: float = 45.0, *, url_validator: Any | None = None) -> bytes:
    if url_validator is not None and not url_validator(url):
        raise PermissionError(f"Blocked untrusted download URL: {url!r}")
    req = urllib.request.Request(url, headers={"User-Agent": "semantic-layer-research/1.0"})
    if url_validator is not None:
        opener = urllib.request.build_opener(_StrictRedirectHandler(url_validator))
        resp_ctx = opener.open(req, timeout=timeout)
    else:
        resp_ctx = urllib.request.urlopen(req, timeout=timeout)
    with resp_ctx as resp:
        final_url = resp.geturl() if hasattr(resp, "geturl") else url
        if url_validator is not None and not url_validator(final_url):
            raise PermissionError(f"Blocked untrusted final download URL after redirect: {final_url!r}")
        return resp.read()


def _classify_financebench_bucket(row: dict[str, Any]) -> str:
    ev_list = row.get("evidence") or []
    pages = {e.get("evidence_page_num") for e in ev_list if isinstance(e, dict) and e.get("evidence_page_num") is not None}
    q = str(row.get("question", "")).lower()
    qtype = str(row.get("question_type", "")).lower()
    if re.search(r"\b(?:chart|charts|graph|graphs|plot|plots|figure|figures)\b", q):
        return "chart_required"
    if len(pages) >= 2 or "metrics-generated" in qtype or any(w in q for w in ("ratio", "margin", "growth", "yoy", "change", "average", "roic", "ebitda", "capex")):
        return "cross_page_table_text"
    return "single_page"


def prepare_financebench(
    out_root: Path,
    *,
    limit: int | None = None,
    download_pdfs: bool = True,
    pdf_dir: Path | None = None,
    max_pdf_pages: int = 250,
    allow_partial: bool = False,
    seed: int = DEFAULT_SEED,
    rows_override: list[dict[str, Any]] | None = None,
    doc_info_override: dict[str, dict[str, Any]] | None = None,
) -> Path:
    out_dir = out_root / "financebench"
    raw_dir = _ensure_confined_output_dir(out_dir / "raw", confine_root=out_dir)
    docs_dir = _ensure_confined_output_dir(out_dir / "docs", confine_root=out_dir)
    pdfs_dir = _ensure_confined_output_dir(out_dir / "pdfs", confine_root=out_dir)
    chart_pages_dir = _ensure_confined_output_dir(out_dir / "chart_pages", confine_root=out_dir)
    prov_path = pdfs_dir / "pdf_download_provenance.json"
    pdf_provenance: dict[str, dict[str, Any]] = {}
    if prov_path.is_file() and not _is_symlink_or_junction(prov_path):
        try:
            prov_bytes = _open_confined_regular_file_bytes(
                prov_path, root=pdfs_dir, hf_blobs=None, raw_path_hint=str(prov_path)
            )
            loaded_prov = json.loads(prov_bytes.decode("utf-8")) if prov_bytes is not None else None
            if isinstance(loaded_prov, dict):
                pdf_provenance = loaded_prov
        except Exception:
            pdf_provenance = {}

    if rows_override is not None:
        rows = [dict(r) for r in rows_override]
        doc_info = dict(doc_info_override or {})
        doc_info_trusted = True
    else:
        raw_prov_path = raw_dir / "raw_download_provenance.json"
        raw_prov: dict[str, Any] = {}
        if raw_prov_path.is_file() and not _is_symlink_or_junction(raw_prov_path):
            try:
                rp_bytes = _open_confined_regular_file_bytes(
                    raw_prov_path, root=raw_dir, hf_blobs=None, raw_path_hint=str(raw_prov_path)
                )
                loaded_rp = json.loads(rp_bytes.decode("utf-8")) if rp_bytes is not None else None
                if isinstance(loaded_rp, dict):
                    raw_prov = loaded_rp
            except Exception:
                raw_prov = {}
        def _parse_fb_jsonl_strict(raw: bytes | None, *, require_keys: tuple[str, ...]) -> list[dict[str, Any]] | None:
            if not raw or not raw.strip():
                return None
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                return None
            parsed_rows: list[dict[str, Any]] = []
            for ln in text.splitlines():
                if not ln.strip():
                    continue
                try:
                    obj = json.loads(ln)
                except Exception:
                    return None
                if not isinstance(obj, dict):
                    return None
                for rk in require_keys:
                    rv = obj.get(rk)
                    if rv is None or isinstance(rv, bool) or not isinstance(rv, str) or not rv.strip():
                        return None
                parsed_rows.append(obj)
            return parsed_rows if parsed_rows else None

        qa_file = raw_dir / "financebench_open_source.jsonl"
        rows_parsed: list[dict[str, Any]] | None = None
        if qa_file.exists():
            cached_qa = _open_confined_regular_file_bytes(
                qa_file, root=raw_dir, hf_blobs=None, raw_path_hint=str(qa_file)
            )
            qa_prov_ok = bool(
                cached_qa is not None
                and raw_prov.get("qa_url") == _FINANCEBENCH_JSONL_URL
                and raw_prov.get("qa_sha256")
                and hashlib.sha256(cached_qa).hexdigest() == str(raw_prov.get("qa_sha256"))
            )
            if qa_prov_ok:
                rows_parsed = _parse_fb_jsonl_strict(cached_qa, require_keys=("question", "doc_name", "answer"))
            if rows_parsed is None and not download_pdfs:
                raise ValueError(
                    f"FinanceBench cached QA file `{qa_file}` failed provenance SHA-256 or JSONL structure verification; "
                    "delete corrupted/unverified cache or re-run with download enabled."
                )
        if rows_parsed is None:
            qa_bytes = _download_bytes(_FINANCEBENCH_JSONL_URL, url_validator=_is_trusted_financebench_url)
            rows_parsed = _parse_fb_jsonl_strict(qa_bytes, require_keys=("question", "doc_name", "answer"))
            if rows_parsed is None:
                raise ValueError("Downloaded FinanceBench QA payload is empty or invalid JSONL (missing question/doc_name/answer); refusing to publish cache.")
            _write_bytes_atomic(qa_file, qa_bytes, confine_root=out_dir)
            raw_prov["qa_sha256"] = hashlib.sha256(qa_bytes).hexdigest()
            raw_prov["qa_url"] = _FINANCEBENCH_JSONL_URL
            _write_bytes_atomic(raw_prov_path, json.dumps(raw_prov, ensure_ascii=False, indent=2).encode("utf-8"), confine_root=out_dir)

        info_file = raw_dir / "financebench_document_information.jsonl"
        info_rows: list[dict[str, Any]] | None = None
        doc_info_trusted = False
        if info_file.exists():
            cached_info = _open_confined_regular_file_bytes(
                info_file, root=raw_dir, hf_blobs=None, raw_path_hint=str(info_file)
            )
            if (
                cached_info
                and raw_prov.get("info_url") == _FINANCEBENCH_DOC_INFO_URL
                and raw_prov.get("info_sha256")
                and hashlib.sha256(cached_info).hexdigest() == str(raw_prov.get("info_sha256"))
            ):
                info_rows = _parse_fb_jsonl_strict(cached_info, require_keys=("doc_name",))
                if info_rows is not None:
                    doc_info_trusted = True
        # Treat missing, empty, provenance-failed, OR unparseable doc-info cache as a cache miss and re-download when online!
        if not doc_info_trusted and download_pdfs:
            try:
                info_raw = _download_bytes(_FINANCEBENCH_DOC_INFO_URL, url_validator=_is_trusted_financebench_url)
                parsed_info = _parse_fb_jsonl_strict(info_raw, require_keys=("doc_name",))
                if parsed_info is not None:
                    _write_bytes_atomic(info_file, info_raw, confine_root=out_dir)
                    raw_prov["info_sha256"] = hashlib.sha256(info_raw).hexdigest()
                    raw_prov["info_url"] = _FINANCEBENCH_DOC_INFO_URL
                    _write_bytes_atomic(raw_prov_path, json.dumps(raw_prov, ensure_ascii=False, indent=2).encode("utf-8"), confine_root=out_dir)
                    info_rows = parsed_info
                    doc_info_trusted = True
            except Exception:
                # Never leave an empty/corrupt placeholder file that blocks recovery on the next run!
                if info_file.is_file() and not _is_symlink_or_junction(info_file) and info_file.stat().st_size == 0:
                    try:
                        info_file.unlink(missing_ok=True)
                    except OSError:
                        pass
                info_rows = None
                doc_info_trusted = False
        doc_info = {}
        if info_rows:
            for obj in info_rows:
                doc_info[str(obj["doc_name"])] = obj
        rows = rows_parsed

    if limit is not None:
        rows = rows[:limit]

    # Collect all doc names referenced by either row.doc_name or evidence[*].evidence_doc_name
    doc_names_set: set[str] = set()
    for r in rows:
        if r.get("doc_name"):
            doc_names_set.add(str(r["doc_name"]))
        for ev in (r.get("evidence") or []):
            if isinstance(ev, dict) and ev.get("evidence_doc_name"):
                doc_names_set.add(str(ev["evidence_doc_name"]))
    unique_doc_names = sorted(doc_names_set)

    doc_source_map: dict[str, SourceRef] = {}
    content_sha_to_canonical: dict[str, str] = {}
    doc_id_aliases: dict[str, str] = {}
    missing_docs: list[str] = []
    pdf_download_failures: list[str] = []

    for dname in unique_doc_names:
        stem = _safe_artifact_stem(dname)
        doc_json_path = docs_dir / f"{stem}.json"

        # Locate candidate PDF (local pdf_dir -> cached pdfs_dir -> download)
        local_pdf: Path | None = None
        if pdf_dir is not None:
            for cand_name in (f"{dname}.pdf", dname, f"{stem}.pdf"):
                cand = pdf_dir / cand_name
                if cand.is_file():
                    local_pdf = cand
                    break
        cached_pdf = pdfs_dir / f"{stem}.pdf"

        # Always parse directly from the verified source PDF bytes (NEVER bind an unverified/swapped cached PDF!)
        parsed: dict[str, Any] | None = None
        candidate_pdf = local_pdf
        info = doc_info.get(dname, {})
        allowed_urls: list[str] = [f"{_FINANCEBENCH_PDF_BASE_URL}{urllib.parse.quote(dname)}.pdf"]
        doc_link = str(info.get("doc_link", "") or "").strip()
        if doc_info_trusted and doc_link and _is_trusted_financebench_url(doc_link) and doc_link not in allowed_urls:
            allowed_urls.append(doc_link)

        # Reuse cached downloaded PDF ONLY when verified against `pdf_download_provenance.json` (matching trusted official URL & SHA!)
        if candidate_pdf is None and cached_pdf.is_file() and not _is_symlink_or_junction(cached_pdf):
            prov_rec = pdf_provenance.get(dname)
            expected_cached_sha = str(prov_rec.get("sha256") or "") if isinstance(prov_rec, dict) else ""
            expected_cached_url = str(prov_rec.get("url") or "") if isinstance(prov_rec, dict) else ""
            if expected_cached_sha and _is_trusted_financebench_url(expected_cached_url) and expected_cached_url in allowed_urls:
                try:
                    cached_bytes = _open_confined_regular_file_bytes(
                        cached_pdf, root=pdfs_dir, hf_blobs=None, raw_path_hint=str(cached_pdf)
                    )
                    if cached_bytes is not None and len(cached_bytes) > 256 and hashlib.sha256(cached_bytes).hexdigest() == expected_cached_sha:
                        parsed = parse_pdf_to_doc_json(
                            cached_pdf,
                            source_id=dname,
                            doc_id=dname,
                            render_chart_pages_dir=chart_pages_dir,
                            confine_root=out_dir,
                            max_pages=max_pdf_pages,
                            pdf_bytes_override=cached_bytes,
                        )
                        if int(parsed.get("page_count", 0)) <= 0:
                            parsed = None
                            cached_pdf.unlink(missing_ok=True)
                    else:
                        cached_pdf.unlink(missing_ok=True)
                except Exception:
                    parsed = None
                    cached_pdf.unlink(missing_ok=True)
            else:
                # Untracked/swapped cached PDF cannot be bound to an official FinanceBench document ID!
                cached_pdf.unlink(missing_ok=True)

        # Parse-before-accept download: parse directly from in-memory `raw_pdf`, atomically save PDF + provenance!
        if parsed is None and candidate_pdf is None and download_pdfs:
            last_err = ""
            for url in allowed_urls:
                try:
                    raw_pdf = _download_bytes(url, timeout=60.0, url_validator=_is_trusted_financebench_url)
                    if raw_pdf[:4] != b"%PDF" or len(raw_pdf) <= 256:
                        last_err = f"non-PDF response from {url}"
                        continue
                    trial = parse_pdf_to_doc_json(
                        cached_pdf,
                        source_id=dname,
                        doc_id=dname,
                        render_chart_pages_dir=chart_pages_dir,
                        confine_root=out_dir,
                        max_pages=max_pdf_pages,
                        pdf_bytes_override=raw_pdf,
                    )
                    if int(trial.get("page_count", 0)) <= 0:
                        last_err = f"empty parsed PDF from {url}"
                        continue
                    _write_bytes_atomic(cached_pdf, raw_pdf, confine_root=out_dir)
                    pdf_provenance[dname] = {
                        "url": url,
                        "sha256": hashlib.sha256(raw_pdf).hexdigest(),
                        "size_bytes": len(raw_pdf),
                    }
                    _write_bytes_atomic(prov_path, json.dumps(pdf_provenance, ensure_ascii=False, indent=2).encode("utf-8"), confine_root=out_dir)
                    parsed = trial
                    break
                except Exception as exc:
                    last_err = f"{type(exc).__name__}: {exc}"
            if parsed is None and last_err:
                pdf_download_failures.append(f"{dname}: {last_err}")

        if parsed is None and candidate_pdf is not None:
            try:
                assert pdf_dir is not None
                pdf_dir_r = pdf_dir.resolve()
                cand_r = candidate_pdf.resolve()
                if not cand_r.is_relative_to(pdf_dir_r) or _is_symlink_or_junction(candidate_pdf):
                    raise PermissionError(f"FinanceBench local PDF escapes pdf_dir or is symlink: {candidate_pdf}")
                local_bytes = _open_confined_regular_file_bytes(
                    cand_r, root=pdf_dir_r, hf_blobs=None, raw_path_hint=str(candidate_pdf)
                )
                if local_bytes is None:
                    raise FileNotFoundError(f"FinanceBench local PDF unreadable or non-regular: {candidate_pdf}")
                parsed = parse_pdf_to_doc_json(
                    candidate_pdf,
                    source_id=dname,
                    doc_id=dname,
                    render_chart_pages_dir=chart_pages_dir,
                    confine_root=out_dir,
                    max_pages=max_pdf_pages,
                    pdf_bytes_override=local_bytes,
                )
            except Exception as exc:
                pdf_download_failures.append(f"{dname} parse error: {type(exc).__name__}: {exc}")
                parsed = None

        if parsed is None or int(parsed.get("page_count", 0)) <= 0:
            if doc_json_path.exists() or _is_symlink_or_junction(doc_json_path):
                doc_json_path.unlink(missing_ok=True)
            missing_docs.append(dname)
            continue

        expected_bytes = json.dumps(parsed, ensure_ascii=False).encode("utf-8")
        existing_doc = _open_confined_regular_file_bytes(
            doc_json_path, root=docs_dir, hf_blobs=None, raw_path_hint=str(doc_json_path)
        ) if not _is_symlink_or_junction(doc_json_path) else None
        if existing_doc != expected_bytes:
            _write_bytes_atomic(doc_json_path, expected_bytes, confine_root=out_dir)

        content_sha = str(parsed.get("content_sha256") or hashlib.sha256(expected_bytes).hexdigest())
        file_sha = hashlib.sha256(expected_bytes).hexdigest()
        canonical_doc = content_sha_to_canonical.setdefault(content_sha, dname)
        doc_id_aliases[dname] = canonical_doc
        doc_source_map[dname] = SourceRef(
            source_id=dname,
            kind="pdf_parsed",
            path=str(doc_json_path.resolve()),
            sha256=file_sha,
            version=str(parsed.get("version", "v1")),
            page_count=int(parsed.get("page_count", 0) or 0),
            size_bytes=len(expected_bytes),
            meta={
                "company": doc_info.get(dname, {}).get("company", ""),
                "content_sha256": content_sha,
                "canonical_doc_id": canonical_doc,
            },
        )

    if missing_docs and not allow_partial:
        raise RuntimeError(
            f"FinanceBench preparation failed: {len(missing_docs)}/{len(unique_doc_names)} PDFs missing "
            f"(first 5: {missing_docs[:5]}). Supply --pdf-dir or pass --allow-partial to quarantine missing docs."
        )

    # Corpus sources: ONLY valid parsed docs (deduplicated to canonical docs so workspace stays clean)
    canonical_sources = [doc_source_map[k] for k in sorted(set(doc_id_aliases.values())) if k in doc_source_map]
    cases: list[Case] = []
    golds: list[GoldRecord] = []
    quarantined: list[dict[str, Any]] = []

    for idx, r in enumerate(rows):
        cid = str(r.get("financebench_id") or f"fb_{idx:04d}")
        ev_list = [e for e in (r.get("evidence") or []) if isinstance(e, dict)]
        ev_doc_names = [str(e["evidence_doc_name"]) for e in ev_list if e.get("evidence_doc_name")]
        primary_doc = ev_doc_names[0] if ev_doc_names else str(r.get("doc_name", ""))
        required_docs = list(dict.fromkeys([primary_doc, *ev_doc_names]))

        # Verify ALL referenced evidence documents exist AND every evidence page is within parsed page_count!
        missing_ev = [d for d in required_docs if d not in doc_source_map]
        out_of_range_ev: list[str] = []
        ev_pages = []
        for e in ev_list:
            ev_d = str(e.get("evidence_doc_name") or primary_doc)
            raw_pg = e.get("evidence_page_num")
            pg_1based = int(raw_pg) + 1 if isinstance(raw_pg, int) else (int(raw_pg) + 1 if isinstance(raw_pg, str) and raw_pg.isdigit() else None)
            if ev_d in doc_source_map and pg_1based is not None:
                if pg_1based < 1 or pg_1based > doc_source_map[ev_d].page_count:
                    out_of_range_ev.append(f"{ev_d}:p{pg_1based}>{doc_source_map[ev_d].page_count}")
            ev_pages.append({"doc_name": doc_id_aliases.get(ev_d, ev_d), "original_doc_name": ev_d, "page": pg_1based})

        if missing_ev or out_of_range_ev:
            quarantined.append({
                "case_id": cid,
                "doc_name": primary_doc,
                "missing_docs": missing_ev,
                "out_of_range_evidence_pages": out_of_range_ev,
                "reason": "missing_or_truncated_evidence_pdf",
            })
            continue

        canonical_doc = doc_id_aliases[primary_doc]
        ans_val = r.get("answer")
        if ans_val is None or isinstance(ans_val, bool) or not isinstance(ans_val, str) or not ans_val.strip():
            quarantined.append({"case_id": cid, "doc_name": primary_doc, "reason": "missing_or_empty_answer"})
            continue
        bucket = _classify_financebench_bucket(r)
        company = str(r.get("company", doc_info.get(primary_doc, {}).get("company", "")))
        cases.append(
            Case(
                case_id=cid,
                benchmark="financebench",
                question=str(r["question"]),
                guidelines="Output ONLY the concise final answer (exact numerical value with unit if applicable, or concise factual answer).",
                allowed_sources=canonical_sources,
                doc_id=canonical_doc,
                modality_bucket=bucket,
                family=str(r.get("question_type", "unknown")),
                level="standard",
                metadata={"company": company, "original_doc_name": primary_doc, "canonical_doc_id": canonical_doc},
            )
        )
        golds.append(
            GoldRecord(
                case_id=cid,
                benchmark="financebench",
                gold=str(r.get("answer", "")),
                guidelines="Numeric or factual financial answer",
                evidence_pages=ev_pages,
                modality_bucket=bucket,
                cluster_id=canonical_doc or company,
                extra={"question": str(r["question"]), "question_type": r.get("question_type"), "company": company},
            )
        )

    if quarantined:
        _write_jsonl_atomic(out_dir / "quarantined_missing_pdf.jsonl", quarantined)
        if not allow_partial:
            raise RuntimeError(
                f"FinanceBench quarantined {len(quarantined)} cases due to missing or truncated evidence PDFs. "
                "Increase --max-pdf-pages / supply complete PDFs or pass --allow-partial."
            )

    # Deduplicated DocJobs by canonical content SHA-256
    doc_jobs: list[DocJob] = []
    for content_sha, canonical_doc in sorted(content_sha_to_canonical.items(), key=lambda x: x[1]):
        sref = doc_source_map[canonical_doc]
        doc_jobs.append(
            DocJob(
                doc_id=canonical_doc,
                benchmark="financebench",
                sources=[sref],
                build_spec_id="sec_filing_v1",
                cluster_id=str(sref.meta.get("company") or canonical_doc),
            )
        )

    return _write_manifest(
        out_dir,
        benchmark="financebench",
        cases=cases,
        golds=golds,
        doc_jobs=doc_jobs,
        seed=seed,
        doc_id_aliases=doc_id_aliases,
        extra={
            "unique_doc_names": len(unique_doc_names),
            "unique_parsed_pdfs_by_sha": len(doc_jobs),
            "quarantined_missing_pdf_count": len(quarantined),
            "missing_docs": missing_docs[:20],
            "pdf_download_failures": pdf_download_failures[:20],
            "evidence_page_indexing": "1-based (converted from official 0-based FinanceBench evidence_page_num)",
        },
    )


# ---------------------------------------------------------------------------
# 3. FinMMDocR (AAAI 2026: BUPT-Reasoning-Lab/FinMMDocR)
# ---------------------------------------------------------------------------


_VISUAL_MODALITY_KEYWORDS = ("chart", "figure", "image", "visual", "k-line", "candlestick", "plot", "graph", "diagram")


def _extract_dict_page_field(item: dict[str, Any]) -> tuple[bool, Any]:
    """Return `(found, value)` preserving falsy values such as `0` or `""`."""
    for k in ("page", "page_num", "page_id"):
        if k in item:
            return True, item[k]
    return False, None


def _extract_evidence_item_doc_id(
    item: dict[str, Any],
    *,
    default_doc_id: str,
    doc_id_aliases: dict[str, str] | None = None,
) -> tuple[str, bool]:
    """Validate ALL explicit source fields (`doc_id`, `doc_name`, `source_id`) on an evidence item.

    Rejects non-string/bool/container values AND rejects conflicting source fields that do not resolve
    to the same canonical document ID!
    """
    aliases = doc_id_aliases or {}
    explicit_canon: set[str] = set()
    for dk in ("doc_id", "doc_name", "source_id"):
        if dk not in item:
            continue
        val = item[dk]
        if val is None or isinstance(val, bool) or not isinstance(val, str):
            return "", False
        s = val.strip()
        if not s:
            return "", False
        explicit_canon.add(aliases.get(s, s))
    if len(explicit_canon) > 1:
        return "", False
    if len(explicit_canon) == 1:
        return next(iter(explicit_canon)), True
    return aliases.get(default_doc_id, default_doc_id), True


def _parse_finmmdocr_evidence_strict(
    ev: Any,
    *,
    row: dict[str, Any] | None = None,
    default_doc_id: str = "",
    doc_id_aliases: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Unified strict FinMMDocR evidence parser shared by BOTH preparation AND vision-cache verification.

    Preserves explicit `(doc_id, page_no)` bindings (falling back to `default_doc_id` when omitted),
    rejects conflicting explicit `doc_id`/`doc_name`/`source_id` fields on the same evidence item,
    normalizes valid integer / ASCII-digit pages (`"1"` -> `1`) into strict `int`s, preserves non-positive ints
    (`0`, `-1`), and flags ANY unparseable, missing, or non-positive page across ALL modalities.
    """
    modalities: set[str] = set()
    all_pairs: list[tuple[str, int]] = []
    visual_pairs: list[tuple[str, int]] = []
    has_invalid = False
    canon_default = (doc_id_aliases or {}).get(default_doc_id, default_doc_id)

    def _consume_val(raw_val: Any, *, is_visual: bool, item_doc: str) -> None:
        nonlocal has_invalid
        if raw_val is None or raw_val == "" or raw_val == []:
            has_invalid = True
            return
        parsed = _parse_int_page_list(raw_val)
        if not parsed:
            has_invalid = True
            return
        eff_doc = item_doc or canon_default
        for pg in parsed:
            all_pairs.append((eff_doc, pg))
            if is_visual:
                visual_pairs.append((eff_doc, pg))
            if pg < 1:
                has_invalid = True

    def _item_doc_id(item: dict[str, Any]) -> tuple[str, bool]:
        return _extract_evidence_item_doc_id(item, default_doc_id=default_doc_id, doc_id_aliases=doc_id_aliases)

    if isinstance(ev, dict):
        for k, v in ev.items():
            kl = str(k).lower()
            is_vis_key = any(w in kl for w in _VISUAL_MODALITY_KEYWORDS)
            if v in (None, "", [], {}):
                continue
            modalities.add(kl)
            if isinstance(v, list):
                for item in v:
                    if isinstance(item, dict):
                        mod = str(item.get("modality") or item.get("type") or "").lower()
                        if mod:
                            modalities.add(mod)
                        item_vis = is_vis_key or any(w in mod for w in _VISUAL_MODALITY_KEYWORDS)
                        item_doc, doc_ok = _item_doc_id(item)
                        if not doc_ok:
                            has_invalid = True
                        found_pg, pg_val = _extract_dict_page_field(item)
                        if not found_pg:
                            has_invalid = True
                        elif doc_ok:
                            _consume_val(pg_val, is_visual=item_vis, item_doc=item_doc)
                    else:
                        _consume_val(item, is_visual=is_vis_key, item_doc=canon_default)
            else:
                _consume_val(v, is_visual=is_vis_key, item_doc=canon_default)
    elif isinstance(ev, list):
        for item in ev:
            if isinstance(item, dict):
                mod = str(item.get("modality") or item.get("type") or "").lower()
                if mod:
                    modalities.add(mod)
                item_vis = any(w in mod for w in _VISUAL_MODALITY_KEYWORDS)
                item_doc, doc_ok = _item_doc_id(item)
                if not doc_ok:
                    has_invalid = True
                found_pg, pg_val = _extract_dict_page_field(item)
                if not found_pg:
                    has_invalid = True
                elif doc_ok:
                    _consume_val(pg_val, is_visual=item_vis, item_doc=item_doc)
            else:
                _consume_val(item, is_visual=False, item_doc=canon_default)
    elif ev not in (None, ""):
        has_invalid = True

    if row is not None:
        for k in ("evidence_modalities", "modality", "modalities", "evidence_type", "evidence_sources", "question_type"):
            val = row.get(k)
            if val:
                if isinstance(val, (list, tuple, set)):
                    modalities.update(str(x).lower() for x in val if x)
                else:
                    modalities.add(str(val).lower())
        for k in ("evidence_pages", "evidence_page"):
            val = row.get(k)
            if val is not None and val != "" and val != []:
                parsed_extra = _parse_int_page_list(val)
                if not parsed_extra:
                    has_invalid = True
                else:
                    for pg in parsed_extra:
                        all_pairs.append((default_doc_id, pg))
                        if pg < 1:
                            has_invalid = True

    uniq_all_pairs = sorted(set(all_pairs))
    uniq_vis_pairs = sorted(set(visual_pairs))
    return {
        "modalities": modalities,
        "all_pairs": uniq_all_pairs,
        "visual_pairs": uniq_vis_pairs,
        "all_pages": sorted({pg for _, pg in uniq_all_pairs}),
        "visual_pages": sorted({pg for _, pg in uniq_vis_pairs}),
        "has_invalid": has_invalid,
    }


def _extract_finmmdocr_visual_pages_checked(ev: Any) -> tuple[list[int], bool]:
    """Return `(visual_pages, has_invalid)` using the unified strict FinMMDocR evidence parser."""
    info = _parse_finmmdocr_evidence_strict(ev)
    return info["visual_pages"], bool(info["has_invalid"])


def _extract_finmmdocr_visual_pages(row: dict[str, Any]) -> list[int]:
    """Extract visual-modality evidence page numbers from FinMMDocR `evidence` (preserving non-positive entries for validation)."""
    return _parse_finmmdocr_evidence_strict(row.get("evidence"), row=row)["visual_pages"]


def _parse_finmmdocr_evidence(row: dict[str, Any]) -> tuple[set[str], list[int]]:
    """Extract modality tags & normalized integer evidence pages from FinMMDocR `evidence` via the unified strict parser."""
    info = _parse_finmmdocr_evidence_strict(row.get("evidence"), row=row)
    return info["modalities"], info["all_pages"]


def _classify_finmmdocr_bucket(row: dict[str, Any]) -> str:
    """Mutually exclusive priority bucketing: chart_required -> cross_page_table_text -> mixed_control."""
    modalities, ev_pages = _parse_finmmdocr_evidence(row)
    mod_blob = " ".join(sorted(modalities))
    if any(w in mod_blob for w in ("chart", "figure", "image", "visual", "k-line", "candlestick", "plot", "graph")):
        return "chart_required"
    if len({str(p) for p in ev_pages}) >= 2:
        return "cross_page_table_text"
    if any(w in mod_blob for w in ("table", "cross-page", "multi-page")):
        return "cross_page_table_text"
    return "mixed_control"


_OCR_FORBIDDEN_QA_KEYS = frozenset({
    "question",
    "questions",
    "query",
    "gold",
    "answer",
    "answers",
    "ground_truth",
    "ground_truths",
    "python_solution",
    "reference_program",
    "program",
    "evidence",
    "evidence_pages",
    "evidence_sources",
    "solution",
    "label",
})


def _assert_no_ocr_qa_leakage(obj: Any, *, ctx: str = "ocr") -> None:
    """Reject raw OCR payloads carrying QA/gold keys BEFORE any text extraction occurs."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).strip().lower() in _OCR_FORBIDDEN_QA_KEYS:
                raise ValueError(f"Leakage guard: forbidden QA key {k!r} found inside FinMMDocR OCR payload ({ctx})")
            _assert_no_ocr_qa_leakage(v, ctx=ctx)
    elif isinstance(obj, list):
        for elem in obj:
            _assert_no_ocr_qa_leakage(elem, ctx=ctx)


def _extract_page_str_from_json_item(item: Any) -> str:
    _assert_no_ocr_qa_leakage(item, ctx="page_item")
    if item is None:
        return ""
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for k in ("text", "ocr", "content", "page_text", "markdown"):
            if isinstance(item.get(k), str):
                return item[k]
        raise ValueError(
            f"Unsupported FinMMDocR OCR page dict without string text field: keys={sorted(str(k) for k in item.keys())}"
        )
    if isinstance(item, list):
        return "\n".join(_extract_page_str_from_json_item(x) for x in item)
    raise ValueError(f"Unsupported FinMMDocR OCR page element type: {type(item).__name__}")


def _is_symlink_or_junction(p: Path) -> bool:
    """Return True if `p` is a symlink or Windows NTFS junction/reparse directory."""
    if p.is_symlink():
        return True
    isjunc = getattr(os.path, "isjunction", None)
    if callable(isjunc):
        try:
            if isjunc(p):
                return True
        except OSError:
            pass
    return False


def _hf_snapshot_blobs_dir(root: Path, *, raw_assets_dir: Path | None = None) -> Path | None:
    """Return verified HF Hub sibling `blobs/` dir iff `root` is an official `<datasets--*>/snapshots/<rev>` dir."""
    if raw_assets_dir is not None:
        if _is_symlink_or_junction(raw_assets_dir):
            return None
        if raw_assets_dir.parent.name == "snapshots" and (
            _is_symlink_or_junction(raw_assets_dir.parent)
            or _is_symlink_or_junction(raw_assets_dir.parent.parent)
        ):
            return None
    if not root.is_dir() or _is_symlink_or_junction(root):
        return None
    snapshots_dir = root.parent
    if snapshots_dir.name != "snapshots" or not snapshots_dir.is_dir() or _is_symlink_or_junction(snapshots_dir):
        return None
    repo_cache = snapshots_dir.parent
    if (
        not repo_cache.name.startswith("datasets--")
        or not repo_cache.is_dir()
        or _is_symlink_or_junction(repo_cache)
    ):
        return None
    blobs = repo_cache / "blobs"
    if not blobs.is_dir() or _is_symlink_or_junction(blobs):
        return None
    repo_resolved = repo_cache.resolve()
    blobs_resolved = blobs.resolve()
    if blobs_resolved != (repo_resolved / "blobs") or not blobs_resolved.is_relative_to(repo_resolved):
        return None
    return blobs_resolved


def _resolve_direct_hf_blob_symlink(cand: Path, root: Path, hf_blobs: Path) -> Path | None:
    """Verify `cand` is a single-hop symlink inside `root` into `hf_blobs` and return the EXACT verified target Path."""
    if not cand.is_symlink():
        return None
    if not cand.parent.resolve().is_relative_to(root):
        return None
    try:
        raw_target = os.readlink(cand)
        if raw_target.startswith("\\\\?\\UNC\\"):
            raw_target = "\\\\" + raw_target[8:]
        elif raw_target.startswith("\\\\?\\"):
            raw_target = raw_target[4:]
        direct_target = Path(raw_target)
        if not direct_target.is_absolute():
            direct_target = Path(os.path.normpath(str(cand.parent.resolve() / direct_target)))
        else:
            direct_target = Path(os.path.normpath(raw_target))
    except OSError:
        # Fallback for unit-test mocks patching Path.is_symlink/Path.resolve without a real OS symlink
        verified = cand.resolve()
        if (
            verified.parent == hf_blobs
            and verified.is_relative_to(hf_blobs)
            and not _is_symlink_or_junction(verified)
        ):
            return verified
        return None
    # Inspect DIRECT hop BEFORE resolve() collapses nested symlinks, and return the EXACT verified blob path!
    if _is_symlink_or_junction(direct_target):
        return None
    if _is_symlink_or_junction(direct_target.parent) or direct_target.parent.resolve() != hf_blobs:
        return None
    verified = hf_blobs / direct_target.name
    if _is_symlink_or_junction(verified) or verified.parent != hf_blobs or not verified.is_relative_to(hf_blobs):
        return None
    return verified


def _resolve_asset_candidates(raw_path: str, assets_dir: Path | None) -> list[Path]:
    """Resolve relative or official `/data/...` paths STRICTLY inside declared `assets_dir` (allows verified single-hop HF snapshot->blobs links)."""
    if assets_dir is None:
        raise ValueError(
            f"FinMMDocR file asset {raw_path!r} requires an explicit `assets_dir` root; arbitrary host paths are forbidden."
        )
    raw_dir = Path(assets_dir)
    root = raw_dir.resolve()
    hf_blobs = _hf_snapshot_blobs_dir(root, raw_assets_dir=raw_dir)
    s = str(raw_path).strip().replace("\\", "/")
    if not s:
        return []
    # Reject drive-letter/UNC absolute paths or explicit parent traversal components (`..`)
    if re.match(r"^[a-zA-Z]:/", s) or s.startswith("//"):
        raise PermissionError(f"FinMMDocR asset path must stay within assets_dir (`{root}`): {raw_path!r}")
    parts_raw = [p for p in s.lstrip("/").split("/") if p]
    if any(p == ".." for p in parts_raw):
        raise PermissionError(f"FinMMDocR asset path traversal (`..`) blocked: {raw_path!r}")

    trimmed = "/".join(parts_raw)
    rel_variants = [trimmed]
    if trimmed.lower().startswith("data/"):
        rel_variants.append(trimmed[5:])

    cands: list[Path] = []
    for rel in rel_variants:
        if not rel:
            continue
        cand = root / rel
        resolved = cand.resolve()
        if resolved.is_relative_to(root):
            cands.append(resolved)
            continue
        verified_blob = _resolve_direct_hf_blob_symlink(cand, root, hf_blobs) if hf_blobs is not None else None
        if verified_blob is not None:
            cands.append(verified_blob)
            continue
        raise PermissionError(f"FinMMDocR asset symlink/path escapes assets_dir (`{root}`): {raw_path!r}")
    return cands


def _win_final_path_from_fd(fd: int) -> Path:
    """Resolve the kernel final path of an ALREADY-OPEN Windows file descriptor via `GetFinalPathNameByHandleW`."""
    import ctypes
    import msvcrt

    handle = msvcrt.get_osfhandle(fd)
    kernel32 = ctypes.windll.kernel32
    GetFinalPathNameByHandleW = kernel32.GetFinalPathNameByHandleW
    GetFinalPathNameByHandleW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
    GetFinalPathNameByHandleW.restype = ctypes.c_uint32
    buf_len = 512
    while True:
        buf = ctypes.create_unicode_buffer(buf_len)
        res = GetFinalPathNameByHandleW(handle, buf, buf_len, 0)
        if res == 0:
            raise OSError("GetFinalPathNameByHandleW failed while verifying confined asset handle.")
        if res < buf_len:
            raw = buf.value
            if raw.startswith("\\\\?\\UNC\\"):
                raw = "\\\\" + raw[8:]
            elif raw.startswith("\\\\?\\"):
                raw = raw[4:]
            return Path(raw)
        buf_len = res + 1


def _open_posix_dir_nofollow(target_dir: Path) -> int:
    """Open `target_dir` component-by-component from `/` with `O_RDONLY | O_DIRECTORY | O_NOFOLLOW` (zero ancestor symlink race)."""
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parts = target_dir.parts
    if not parts or parts[0] != "/":
        raise PermissionError(f"Expected absolute resolved POSIX path, got {target_dir!r}")
    cur_fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts[1:]:
            if part in ("", ".", ".."):
                raise PermissionError(f"Invalid path component {part!r} in {target_dir!r}")
            nxt_fd = os.open(part, dir_flags, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = nxt_fd
        return cur_fd
    except Exception:
        try:
            os.close(cur_fd)
        except OSError:
            pass
        raise


def _open_confined_regular_file_bytes(
    cand: Path,
    *,
    root: Path,
    hf_blobs: Path | None,
    raw_path_hint: str,
) -> bytes | None:
    """Open & read a verified asset strictly from ONE confined OS file handle (zero ancestor/leaf symlink swap or FIFO hang!)."""
    assert_not_frozen_heldout(cand)
    if cand.is_relative_to(root):
        anchor = root
        is_blob_anchor = False
    elif hf_blobs is not None and cand.is_relative_to(hf_blobs) and cand.parent == hf_blobs:
        anchor = hf_blobs
        is_blob_anchor = True
    else:
        raise PermissionError(f"FinMMDocR asset path escapes verified root (`{root}`): {raw_path_hint!r}")

    rel_parts = cand.relative_to(anchor).parts
    if not rel_parts or any(p in ("", ".", "..") for p in rel_parts):
        raise PermissionError(f"FinMMDocR asset invalid relative path under `{anchor}`: {raw_path_hint!r}")

    # POSIX: walk EVERY component from `/` with O_DIRECTORY | O_NOFOLLOW, and open leaf with O_NOFOLLOW | O_NONBLOCK!
    if os.name != "nt" and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"):
        dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        file_flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
        cur_fd: int | None = None
        try:
            if is_blob_anchor:
                repo_fd = _open_posix_dir_nofollow(hf_blobs.parent)
                try:
                    cur_fd = os.open("blobs", dir_flags, dir_fd=repo_fd)
                finally:
                    os.close(repo_fd)
            else:
                cur_fd = _open_posix_dir_nofollow(root)
            for part in rel_parts[:-1]:
                nxt_fd = os.open(part, dir_flags, dir_fd=cur_fd)
                os.close(cur_fd)
                cur_fd = nxt_fd
            leaf_fd = os.open(rel_parts[-1], file_flags, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = None
            closed_by_fdopen = False
            try:
                st = os.fstat(leaf_fd)
                if not stat.S_ISREG(st.st_mode):
                    return None
                closed_by_fdopen = True
                with os.fdopen(leaf_fd, "rb") as fh:
                    return fh.read()
            finally:
                if not closed_by_fdopen:
                    try:
                        os.close(leaf_fd)
                    except OSError:
                        pass
        except FileNotFoundError:
            return None
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.EACCES):
                raise PermissionError(
                    f"FinMMDocR symlink/directory swap blocked while opening confined asset {raw_path_hint!r}: {exc}"
                ) from exc
            if exc.errno == errno.EISDIR:
                return None
            raise
        finally:
            if cur_fd is not None:
                try:
                    os.close(cur_fd)
                except OSError:
                    pass

    # Windows: pre-check path components, open single OS handle, verify kernel handle final path BEFORE reading!
    check_p = anchor
    for part in rel_parts:
        check_p = check_p / part
        if _is_symlink_or_junction(check_p):
            raise PermissionError(f"FinMMDocR symlink/junction swap blocked on `{check_p}`: {raw_path_hint!r}")
    try:
        fd = os.open(str(cand), os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except FileNotFoundError:
        return None
    except PermissionError:
        if cand.is_dir():
            return None
        raise
    closed_by_fdopen = False
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None
        if os.name == "nt":
            final_p = _win_final_path_from_fd(fd)
            assert_not_frozen_heldout(final_p)
            norm_final = Path(os.path.normcase(str(final_p)))
            norm_anchor = Path(os.path.normcase(str(anchor)))
            if not norm_final.is_relative_to(norm_anchor):
                raise PermissionError(
                    f"FinMMDocR open handle escaped verified root `{anchor}` -> `{final_p}`: {raw_path_hint!r}"
                )
            if is_blob_anchor and norm_final.parent != norm_anchor:
                raise PermissionError(
                    f"FinMMDocR open handle escaped HF blobs dir `{anchor}` -> `{final_p}`: {raw_path_hint!r}"
                )
        closed_by_fdopen = True
        with os.fdopen(fd, "rb") as fh:
            return fh.read()
    finally:
        if not closed_by_fdopen:
            try:
                os.close(fd)
            except OSError:
                pass


def _read_confined_asset_bytes(raw_path: str, assets_dir: Path | None) -> tuple[Path, bytes] | None:
    """Resolve and read a FinMMDocR asset strictly from one verified, race-free OS handle."""
    cands = _resolve_asset_candidates(raw_path, assets_dir)
    if not cands or assets_dir is None:
        return None
    raw_dir = Path(assets_dir)
    root = raw_dir.resolve()
    hf_blobs = _hf_snapshot_blobs_dir(root, raw_assets_dir=raw_dir)
    for cand in cands:
        data = _open_confined_regular_file_bytes(cand, root=root, hf_blobs=hf_blobs, raw_path_hint=raw_path)
        if data is not None:
            return cand, data
    return None


def _load_finmmdocr_doc_json_ocr(json_path_str: str, assets_dir: Path | None) -> list[str]:
    """Load official FinMMDocR document-level OCR JSON (`texts: '/data/texts/0000.json'`) via race-free handle with QA leakage guard."""
    loaded_pair = _read_confined_asset_bytes(json_path_str, assets_dir)
    if loaded_pair is None:
        raise FileNotFoundError(f"FinMMDocR document-level OCR JSON asset not found: {json_path_str!r} (assets_dir={assets_dir})")
    target, raw_bytes = loaded_pair
    data = json.loads(raw_bytes.decode("utf-8-sig"))
    _assert_no_ocr_qa_leakage(data, ctx=str(target))
    if isinstance(data, list):
        return [_extract_page_str_from_json_item(x) for x in data]
    if isinstance(data, dict):
        if isinstance(data.get("pages"), list):
            return [_extract_page_str_from_json_item(x) for x in data["pages"]]
        # Preserve explicit page numbers (do NOT collapse missing page keys or accept unrecognized non-page dicts!)
        indexed: dict[int, str] = {}
        for k, v in data.items():
            ks = str(k).strip()
            m_pg = re.fullmatch(r"(?:page[\s_-]*|p)?(\d+)", ks, flags=re.IGNORECASE)
            if not m_pg:
                raise ValueError(
                    f"Unsupported FinMMDocR OCR JSON dict key {k!r} in {target}; expected numeric page keys or `pages` list."
                )
            indexed[int(m_pg.group(1))] = _extract_page_str_from_json_item(v)
        if not indexed:
            return []
        is_zero_based = 0 in indexed
        max_idx = max(indexed.keys())
        size = (max_idx + 1) if is_zero_based else max_idx
        out = [""] * max(1, size)
        for pg_k, text_v in indexed.items():
            slot = pg_k if is_zero_based else (pg_k - 1)
            if 0 <= slot < len(out):
                out[slot] = text_v
        return out
    raise ValueError(f"Unexpected FinMMDocR OCR JSON root type in {target}: {type(data).__name__}")


def _load_finmmdocr_ocr_pages(raw_texts: Any, assets_dir: Path | None) -> list[str]:
    """Align FinMMDocR OCR text into per-page strings whether stored as document-level `.json` or per-page list."""
    if raw_texts is None:
        return []
    _assert_no_ocr_qa_leakage(raw_texts, ctx="raw_texts")
    # Official FinMMDocR schema: `texts` is a single document-level `.json` path (e.g. `"texts/0000.json"`)
    if isinstance(raw_texts, str):
        s = raw_texts.strip()
        if "\n" not in s and len(s) < 260 and s.lower().endswith(".json"):
            return _load_finmmdocr_doc_json_ocr(s, assets_dir)
        return [_resolve_finmmdocr_text_entry(raw_texts, assets_dir)]
    if isinstance(raw_texts, list):
        if len(raw_texts) == 1 and isinstance(raw_texts[0], str):
            s0 = raw_texts[0].strip()
            if "\n" not in s0 and len(s0) < 260 and s0.lower().endswith(".json"):
                return _load_finmmdocr_doc_json_ocr(s0, assets_dir)
        return [_resolve_finmmdocr_text_entry(item, assets_dir) for item in raw_texts]
    if isinstance(raw_texts, dict):
        return [_extract_page_str_from_json_item(raw_texts)]
    raise ValueError(f"Unsupported FinMMDocR raw_texts type: {type(raw_texts).__name__}")


def _resolve_finmmdocr_text_entry(entry: Any, assets_dir: Path | None) -> str:
    """Read per-page OCR text from `.txt`/`.md`/`.ocr`/`.json` file path or validated inline string/dict."""
    if entry is None:
        return ""
    if isinstance(entry, (dict, list)):
        return _extract_page_str_from_json_item(entry)
    if not isinstance(entry, str):
        raise ValueError(f"Unsupported FinMMDocR text entry type: {type(entry).__name__}")
    s = entry
    looks_like_path = (
        "\n" not in s
        and len(s) < 260
        and s.lower().endswith((".txt", ".md", ".ocr", ".json"))
    )
    if looks_like_path:
        if s.lower().endswith(".json"):
            return "\n".join(_load_finmmdocr_doc_json_ocr(s, assets_dir))
        loaded_pair = _read_confined_asset_bytes(s, assets_dir)
        if loaded_pair is not None:
            cand, raw_bytes = loaded_pair
            raw_text = raw_bytes.decode("utf-8-sig")
            stripped = raw_text.lstrip("\ufeff \t\r\n")
            if stripped.startswith(("{", "[")):
                try:
                    parsed_obj = json.loads(stripped)
                    _assert_no_ocr_qa_leakage(parsed_obj, ctx=str(cand))
                except ValueError as exc:
                    if "Leakage guard" in str(exc):
                        raise
                    # Also check JSONL lines inside disguised `.txt`/`.ocr`
                    for ln in stripped.splitlines():
                        lns = ln.lstrip("\ufeff \t\r\n").strip()
                        if lns.startswith(("{", "[")):
                            try:
                                _assert_no_ocr_qa_leakage(json.loads(lns), ctx=str(cand))
                            except ValueError as exc2:
                                if "Leakage guard" in str(exc2):
                                    raise
            return raw_text
        raise FileNotFoundError(f"FinMMDocR OCR text asset not found inside assets_dir: {s!r} (assets_dir={assets_dir})")
    return s


def _materialize_image_bytes_atomic(
    dst_path: Path,
    raw_b: bytes,
    *,
    confine_root: Path | None = None,
) -> tuple[Path, str]:
    """Atomically write image bytes inside confined `dst_path.parent` (never follows dir/file symlinks/junctions)."""
    verified_dir = _ensure_confined_output_dir(dst_path.parent, confine_root=confine_root)
    verified_dst = verified_dir / dst_path.name
    existing_img = _open_confined_regular_file_bytes(
        verified_dst, root=verified_dir, hf_blobs=None, raw_path_hint=str(verified_dst)
    ) if not _is_symlink_or_junction(verified_dst) else None
    if existing_img != raw_b:
        _write_bytes_atomic(verified_dst, raw_b, confine_root=confine_root)
    return verified_dst, hashlib.sha256(raw_b).hexdigest()


def _resolve_finmmdocr_image_entry(
    entry: Any,
    *,
    assets_dir: Path | None,
    dst_path: Path,
    confine_root: Path | None = None,
) -> tuple[Path, str] | None:
    """Materialize a FinMMDocR page image atomically into confined `dst_path` and return `(path, sha256)`."""
    if entry is None:
        return None
    if hasattr(entry, "save"):
        import io
        buf = io.BytesIO()
        entry.save(buf, format="PNG")
        raw_b = buf.getvalue()
        if not raw_b:
            return None
        return _materialize_image_bytes_atomic(dst_path, raw_b, confine_root=confine_root)
    if isinstance(entry, dict):
        if entry.get("bytes"):
            return _materialize_image_bytes_atomic(dst_path, bytes(entry["bytes"]), confine_root=confine_root)
        if entry.get("path"):
            entry = entry["path"]
    if isinstance(entry, (str, Path)):
        s = str(entry).strip()
        if not s:
            return None
        loaded_pair = _read_confined_asset_bytes(s, assets_dir)
        if loaded_pair is not None:
            _, raw_b = loaded_pair
            return _materialize_image_bytes_atomic(dst_path, raw_b, confine_root=confine_root)
        raise FileNotFoundError(f"FinMMDocR image asset not found: {s!r} (assets_dir={assets_dir})")
    return None


def _canonicalize_finmmdocr_evidence_sources(ev: Any, doc_id_aliases: dict[str, str]) -> Any:
    """Rewrite verified source IDs inside FinMMDocR `evidence` to their canonical IDs so prepare & verify match 100%."""
    def _rewrite_item(item: Any) -> Any:
        if isinstance(item, dict):
            out = dict(item)
            for dk in ("doc_id", "doc_name", "source_id"):
                if dk in out and out[dk] is not None and str(out[dk]).strip():
                    orig_d = str(out[dk]).strip()
                    out[dk] = doc_id_aliases.get(orig_d, orig_d)
            return out
        return item

    if isinstance(ev, dict):
        return {
            k: ([_rewrite_item(x) for x in v] if isinstance(v, list) else _rewrite_item(v))
            for k, v in ev.items()
        }
    if isinstance(ev, list):
        return [_rewrite_item(x) for x in ev]
    return ev


def prepare_finmmdocr(
    out_root: Path,
    *,
    num_cases: int = 600,
    num_doc_jobs: int = 400,
    seed: int = DEFAULT_SEED,
    hf_dataset: str = "BUPT-Reasoning-Lab/FinMMDocR",
    split: str = "test",
    assets_dir: Path | None = None,
    allow_partial: bool = False,
    rows_override: list[dict[str, Any]] | None = None,
) -> Path:
    """Download & stratify FinMMDocR using official fields with gold-independent `doc_jobs` selection."""
    out_dir = out_root / "finmmdocr"
    docs_dir = _ensure_confined_output_dir(out_dir / "docs", confine_root=out_dir)
    imgs_dir = _ensure_confined_output_dir(out_dir / "page_images", confine_root=out_dir)

    resolved_assets_dir = assets_dir
    temp_hf_assets_dir: Path | None = None
    selective_hf_mode = False
    if rows_override is not None:
        indexed_rows = [(i, dict(r)) for i, r in enumerate(rows_override)]
    else:
        # Lock official release snapshot & explicit `test.json` instead of auto-guessing HF repo layout
        from huggingface_hub import snapshot_download  # type: ignore[import-not-found]
        if resolved_assets_dir is None:
            mat_dir = out_dir / "hf_assets"
            mat_dir.mkdir(parents=True, exist_ok=True)
            try:
                # Pass 1: Fetch ONLY index + OCR texts (~40 MB, ~15s) before downloading needed page PNGs!
                resolved_assets_dir = Path(
                    snapshot_download(
                        repo_id=hf_dataset,
                        repo_type="dataset",
                        local_dir=str(mat_dir),
                        allow_patterns=[f"{split}.json", f"{split}.jsonl", "texts/*"],
                        max_workers=12,
                    )
                )
                selective_hf_mode = True
                if resolved_assets_dir.resolve() == mat_dir.resolve():
                    temp_hf_assets_dir = mat_dir
            except TypeError:
                try:
                    resolved_assets_dir = Path(
                        snapshot_download(repo_id=hf_dataset, repo_type="dataset", local_dir=str(mat_dir))
                    )
                    if resolved_assets_dir.resolve() == mat_dir.resolve():
                        temp_hf_assets_dir = mat_dir
                except TypeError:
                    resolved_assets_dir = Path(snapshot_download(repo_id=hf_dataset, repo_type="dataset"))
        # Read index files (`{split}.json` / `{split}.jsonl`) via the EXACT same race-free confined handle reader!
        idx_json_loaded = _read_confined_asset_bytes(f"{split}.json", resolved_assets_dir)
        idx_jsonl_loaded = _read_confined_asset_bytes(f"{split}.jsonl", resolved_assets_dir) if idx_json_loaded is None else None
        if idx_json_loaded is not None:
            _, idx_bytes = idx_json_loaded
            loaded = json.loads(idx_bytes.decode("utf-8-sig"))
            if isinstance(loaded, dict) and isinstance(loaded.get("data"), list):
                loaded = loaded["data"]
            indexed_rows = [(i, dict(r)) for i, r in enumerate(loaded)]
        elif idx_jsonl_loaded is not None:
            _, idx_bytes = idx_jsonl_loaded
            indexed_rows = [
                (i, json.loads(ln))
                for i, ln in enumerate(idx_bytes.decode("utf-8-sig").splitlines())
                if ln.strip()
            ]
        else:
            from datasets import load_dataset  # type: ignore[import-not-found]
            ds = load_dataset(hf_dataset, split=split)
            indexed_rows = [(i, dict(r)) for i, r in enumerate(ds)]

    rng = random.Random(seed)

    # First parse & materialize unique documents INDEPENDENTLY of QA gold labels!
    by_doc: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for idx, row_d in indexed_rows:
        doc_id = str(
            row_d.get("doc_id")
            or row_d.get("document_id")
            or row_d.get("doc_name")
            or row_d.get("pdf_name")
            or f"finmmdoc_{idx:05d}"
        )
        by_doc.setdefault(doc_id, []).append((idx, row_d))

    # Selective Pass 2 (live HF download only): choose gold-independent `doc_jobs` + needed QA docs
    # from already-downloaded OCR texts, then fetch ONLY their `images/{doc_id}/*` PNGs (cuts 43k files in half!).
    preselected_job_docs: set[str] | None = None
    docs_to_materialize = sorted(by_doc.keys())
    if selective_hf_mode and resolved_assets_dir is not None and len(by_doc) > 0:
        ocr_sha_to_canon: dict[str, str] = {}
        ocr_doc_alias: dict[str, str] = {}
        for doc_id in sorted(by_doc.keys()):
            _, rep_row = by_doc[doc_id][0]
            raw_texts = rep_row.get("texts")
            if raw_texts is None:
                raw_texts = rep_row.get("ocr_texts") or rep_row.get("pages_text") or rep_row.get("ocr") or rep_row.get("context") or []
            try:
                ocr_pages = _load_finmmdocr_ocr_pages(raw_texts, resolved_assets_dir)
                ocr_sig = sha256_text(json.dumps(ocr_pages, ensure_ascii=False)) if ocr_pages else sha256_text(doc_id)
            except Exception:
                ocr_sig = sha256_text(doc_id)
            canon = ocr_sha_to_canon.setdefault(ocr_sig, doc_id)
            ocr_doc_alias[doc_id] = canon

        all_ocr_canon = sorted(set(ocr_sha_to_canon.values()))
        doc_rng_pre = random.Random(seed ^ 0x5A5A)
        doc_rng_pre.shuffle(all_ocr_canon)
        # Strictly gold-independent doc_jobs selection BEFORE touching any QA bucket labels!
        preselected_job_docs = set(all_ocr_canon[:num_doc_jobs])
        needed_docs: set[str] = set(preselected_job_docs)
        # Include all chart_required docs so chart modality stratification stays full-strength
        for did, drows in by_doc.items():
            if any(_classify_finmmdocr_bucket(rd) == "chart_required" for _, rd in drows):
                needed_docs.add(ocr_doc_alias.get(did, did))
        # Expand deterministically if more docs are needed to supply `num_cases` QA rows
        qa_rows_covered = sum(len(by_doc[d]) for d in needed_docs if d in by_doc)
        for did in all_ocr_canon[num_doc_jobs:]:
            if qa_rows_covered >= num_cases + 25:
                break
            if did not in needed_docs:
                needed_docs.add(did)
                qa_rows_covered += len(by_doc.get(did, []))
        # Pull ONLY image folders referenced by `needed_docs` using 24 workers
        img_patterns: set[str] = set()
        for did in sorted(needed_docs):
            _, rep_row = by_doc[did][0]
            raw_images = rep_row.get("images") or rep_row.get("page_images") or []
            if isinstance(raw_images, (str, Path)):
                raw_images = [raw_images]
            for im in raw_images:
                if isinstance(im, (str, Path)):
                    s_im = str(im).strip().replace("\\", "/").lstrip("/")
                    if s_im.lower().startswith("data/"):
                        s_im = s_im[5:]
                    if "/" in s_im:
                        img_patterns.add(f"{s_im.rsplit('/', 1)[0]}/*")
                    elif s_im:
                        img_patterns.add(s_im)
        if img_patterns:
            from huggingface_hub import snapshot_download  # type: ignore[import-not-found]
            print(
                f"[FINMMDOCR] Selective download: {len(needed_docs)}/{len(by_doc)} docs "
                f"({len(img_patterns)} image dirs, {qa_rows_covered} QA rows) with 12 workers..."
            )
            snapshot_download(
                repo_id=hf_dataset,
                repo_type="dataset",
                local_dir=str(resolved_assets_dir),
                allow_patterns=sorted(img_patterns),
                max_workers=12,
            )
        docs_to_materialize = sorted(needed_docs)

    valid_doc_refs: dict[str, SourceRef] = {}
    content_sha_to_canonical: dict[str, str] = {}
    doc_id_aliases: dict[str, str] = {}
    skipped_docs: list[dict[str, Any]] = []

    for doc_id in docs_to_materialize:
        _, rep_row = by_doc[doc_id][0]
        stem = _safe_artifact_stem(doc_id)
        doc_json_path = docs_dir / f"{stem}.json"

        try:
            raw_texts = rep_row.get("texts")
            if raw_texts is None:
                raw_texts = rep_row.get("ocr_texts") or rep_row.get("pages_text") or rep_row.get("ocr") or rep_row.get("context") or []
            ocr_pages = _load_finmmdocr_ocr_pages(raw_texts, resolved_assets_dir)

            raw_images = rep_row.get("images") or rep_row.get("page_images") or []
            if isinstance(raw_images, (str, Path)):
                raw_images = [raw_images]

            expected_pages = int(rep_row.get("pages_num") or 0)
            n_pages = max(len(ocr_pages), len(raw_images))
            if n_pages == 0:
                raise ValueError(f"FinMMDocR doc {doc_id!r} has zero text and zero image pages.")
            if expected_pages > 0 and n_pages != expected_pages:
                raise ValueError(f"FinMMDocR doc {doc_id!r} page mismatch: got {n_pages} != pages_num={expected_pages}")
            if expected_pages > 0 and ocr_pages and len(ocr_pages) != expected_pages:
                raise ValueError(
                    f"FinMMDocR doc {doc_id!r} OCR page count mismatch: len(ocr_pages)={len(ocr_pages)} != pages_num={expected_pages}"
                )

            pages_out: list[dict[str, Any]] = []
            blank_internal_pages: list[int] = []
            for p_i in range(n_pages):
                txt = str(ocr_pages[p_i]) if p_i < len(ocr_pages) else ""
                charts: list[dict[str, Any]] = []
                if p_i < len(raw_images) and raw_images[p_i] is not None:
                    img_dst = imgs_dir / f"{stem}_p{p_i + 1}.png"
                    mat_res = _resolve_finmmdocr_image_entry(
                        raw_images[p_i],
                        assets_dir=resolved_assets_dir,
                        dst_path=img_dst,
                        confine_root=out_dir,
                    )
                    if mat_res is not None:
                        mat_img, mat_img_sha = mat_res
                        charts.append({
                            "region_id": f"p{p_i + 1}_c0",
                            "image_path": str(mat_img.resolve()),
                            "image_sha256": mat_img_sha,
                            "caption": f"FinMMDocR Page {p_i + 1} visual page",
                        })
                if not txt.strip() and not charts:
                    blank_internal_pages.append(p_i + 1)
                pages_out.append({"page": p_i + 1, "text": txt, "tables": [], "charts": charts})

            if blank_internal_pages:
                raise ValueError(f"FinMMDocR doc {doc_id!r} has blank page(s) with neither OCR nor image: {blank_internal_pages[:5]}")

            joint_sig = json.dumps(
                [(p["page"], p["text"], [c["image_sha256"] for c in p["charts"]]) for p in pages_out],
                ensure_ascii=False,
            )
            content_sha = sha256_text(joint_sig)
            doc_payload = {
                "source_id": doc_id,
                "doc_id": doc_id,
                "version": f"finmmdocr:{content_sha[:12]}",
                "content_sha256": content_sha,
                "page_count": len(pages_out),
                "pages": pages_out,
            }
            expected_bytes = json.dumps(doc_payload, ensure_ascii=False).encode("utf-8")
            # Compare FULL serialized bytes via confined regular-file read (NEVER follow symlinks or trust self-reported hash!)
            existing_doc = _open_confined_regular_file_bytes(
                doc_json_path, root=docs_dir, hf_blobs=None, raw_path_hint=str(doc_json_path)
            ) if not _is_symlink_or_junction(doc_json_path) else None
            if existing_doc != expected_bytes:
                _write_bytes_atomic(doc_json_path, expected_bytes, confine_root=out_dir)

            # Compute published SHA-256 and byte length directly from the exact verified `expected_bytes`!
            file_sha = hashlib.sha256(expected_bytes).hexdigest()
            canonical_doc = content_sha_to_canonical.setdefault(content_sha, doc_id)
            doc_id_aliases[doc_id] = canonical_doc
            valid_doc_refs[doc_id] = SourceRef(
                source_id=canonical_doc,
                kind="ocr_pages",
                path=str(doc_json_path.resolve()),
                sha256=file_sha,
                version=str(doc_payload.get("version", "finmmdocr_v1")),
                page_count=len(pages_out),
                size_bytes=len(expected_bytes),
                meta={"content_sha256": content_sha, "canonical_doc_id": canonical_doc},
            )
        except Exception as exc:
            skipped_docs.append({"doc_id": doc_id, "error": f"{type(exc).__name__}: {exc}"})
            if not allow_partial:
                raise RuntimeError(f"FinMMDocR document materialization failed for {doc_id!r}: {exc}") from exc

    # Select `doc_jobs` purely from deduplicated canonical documents (NO coupling to QA gold modalities!)
    canonical_doc_ids = sorted(set(content_sha_to_canonical.values()))
    if preselected_job_docs is not None:
        # Preserve strict gold-independence: draw `doc_jobs` ONLY from the preselected random OCR-canonical pool!
        job_pool = sorted({doc_id_aliases[d] for d in preselected_job_docs if d in doc_id_aliases and doc_id_aliases[d] in valid_doc_refs})
        if len(job_pool) < num_doc_jobs and not allow_partial:
            raise RuntimeError(
                f"FinMMDocR has only {len(job_pool)} unique valid preselected documents (< requested num_doc_jobs={num_doc_jobs}). "
                "Pass --allow-partial if fewer unique documents are expected."
            )
        selected_doc_ids_for_jobs = job_pool[:num_doc_jobs]
    else:
        doc_rng = random.Random(seed ^ 0x5A5A)
        doc_rng.shuffle(canonical_doc_ids)
        if len(canonical_doc_ids) < num_doc_jobs and not allow_partial:
            raise RuntimeError(
                f"FinMMDocR has only {len(canonical_doc_ids)} unique valid documents (< requested num_doc_jobs={num_doc_jobs}). "
                "Pass --allow-partial if fewer unique documents are expected."
            )
        selected_doc_ids_for_jobs = sorted(canonical_doc_ids[:num_doc_jobs])
    doc_jobs: list[DocJob] = [
        DocJob(
            doc_id=did,
            benchmark="finmmdocr",
            sources=[valid_doc_refs[did]],
            build_spec_id="financial_multimodal_v1",
            cluster_id=did,
        )
        for did in selected_doc_ids_for_jobs
    ]

    # Build valid QA pool (must have non-empty ground_truth & valid materialized document)
    priority_order = {"chart_required": 0, "cross_page_table_text": 1, "mixed_control": 2}
    primary_pool: list[tuple[str, int, dict[str, Any], str]] = []
    overflow_pool: list[tuple[str, int, dict[str, Any], str]] = []
    invalid_qa_rows: list[dict[str, Any]] = []

    for doc_id in sorted(by_doc.keys()):
        if doc_id not in valid_doc_refs:
            continue
        tagged: list[tuple[str, int, dict[str, Any], str]] = []
        for idx, rd in by_doc[doc_id]:
            ans_raw = rd.get("ground_truth")
            if ans_raw is None:
                ans_raw = rd.get("answer")
            if ans_raw is None:
                ans_raw = rd.get("gold")
            q_text = str(rd.get("question") or rd.get("query") or "").strip()
            ans_str = "" if ans_raw is None else str(ans_raw).strip()
            if not q_text or not ans_str:
                invalid_qa_rows.append({"idx": idx, "doc_id": doc_id, "reason": "empty_question_or_ground_truth"})
                continue
            row_bucket = _classify_finmmdocr_bucket(rd)
            ev_strict = _parse_finmmdocr_evidence_strict(
                rd.get("evidence"), row=rd, default_doc_id=doc_id, doc_id_aliases=doc_id_aliases
            )
            doc_pc = valid_doc_refs[doc_id].page_count
            canon_for_row = doc_id_aliases.get(doc_id, doc_id)
            bad_ev_pair = any(
                (pg < 1 or pg > doc_pc or (ev_d not in (doc_id, canon_for_row) and doc_id_aliases.get(ev_d) != canon_for_row))
                for ev_d, pg in ev_strict["all_pairs"]
            )
            if ev_strict["has_invalid"] or bad_ev_pair:
                invalid_qa_rows.append({
                    "idx": idx,
                    "doc_id": doc_id,
                    "reason": "invalid_visual_evidence_pages" if row_bucket == "chart_required" else "invalid_evidence_pages",
                    "evidence_pairs": ev_strict["all_pairs"],
                    "visual_pages": ev_strict["visual_pages"],
                    "page_count": doc_pc,
                })
                continue
            tagged.append((doc_id, idx, rd, row_bucket))
        if not tagged:
            continue
        tagged.sort(key=lambda x: (priority_order[x[3]], x[1]))
        primary_pool.append(tagged[0])
        overflow_pool.extend(tagged[1:])

    if invalid_qa_rows and not allow_partial:
        reasons = sorted({str(x.get("reason", "unknown")) for x in invalid_qa_rows})
        raise RuntimeError(
            f"FinMMDocR found {len(invalid_qa_rows)} invalid QA rows (reasons={reasons}). "
            "Check dataset schema or pass --allow-partial."
        )

    buckets: dict[str, list[tuple[str, int, dict[str, Any], str]]] = {
        "chart_required": [],
        "cross_page_table_text": [],
        "mixed_control": [],
    }
    for item in primary_pool:
        buckets[item[3]].append(item)
    for b in buckets.values():
        rng.shuffle(b)

    q_chart = int(round(num_cases * 0.364))
    q_cross = int(round(num_cases * 0.364))
    q_mixed = max(0, num_cases - q_chart - q_cross)

    selected: list[tuple[str, int, dict[str, Any], str]] = []
    for bname, quota in (("chart_required", q_chart), ("cross_page_table_text", q_cross), ("mixed_control", q_mixed)):
        take = buckets[bname][:quota]
        selected.extend(take)
        buckets[bname] = buckets[bname][len(take):]

    remaining_primary = buckets["chart_required"] + buckets["cross_page_table_text"] + buckets["mixed_control"]
    rng.shuffle(remaining_primary)
    while len(selected) < num_cases and remaining_primary:
        selected.append(remaining_primary.pop(0))
    rng.shuffle(overflow_pool)
    while len(selected) < num_cases and overflow_pool:
        selected.append(overflow_pool.pop(0))

    if len(selected) < num_cases and not allow_partial:
        raise RuntimeError(f"FinMMDocR has only {len(selected)} valid QA rows (< requested num_cases={num_cases}).")

    # CRITICAL (P0 #11): Shuffle final selected QA list so NO prefix slice is bucket-sorted!
    rng.shuffle(selected)

    cases: list[Case] = []
    golds: list[GoldRecord] = []
    for doc_id, idx, row_d, bucket in selected:
        canonical_doc = doc_id_aliases[doc_id]
        cid = str(row_d.get("id") or row_d.get("question_id") or f"finmmdocr_{idx:05d}")
        q_text = str(row_d.get("question") or row_d.get("query") or "").strip()
        ans_val = row_d.get("ground_truth")
        if ans_val is None:
            ans_val = row_d.get("answer") if row_d.get("answer") is not None else row_d.get("gold", "")
        _, ev_pages = _parse_finmmdocr_evidence(row_d)
        visual_ev_pages = _extract_finmmdocr_visual_pages(row_d)
        ref_prog = str(row_d.get("python_solution") or row_d.get("program") or row_d.get("python_code") or "").strip() or None
        cases.append(
            Case(
                case_id=cid,
                benchmark="finmmdocr",
                question=q_text,
                guidelines="Output ONLY the exact numerical or concise final answer with required precision/unit.",
                allowed_sources=[valid_doc_refs[canonical_doc]],
                doc_id=canonical_doc,
                modality_bucket=bucket,
                family=str(row_d.get("scenario") or row_d.get("domain") or "financial_multimodal"),
                level="hard" if bucket == "chart_required" else "standard",
                metadata={"language": str(row_d.get("language", "")), "original_doc_id": doc_id},
            )
        )
        g_extra: dict[str, Any] = {"question": q_text, "visual_evidence_pages": visual_ev_pages}
        if isinstance(row_d.get("evidence"), (dict, list)):
            # Canonicalize verified alias IDs in `evidence_raw` so verify_vision_cache matches mounted canonical sources;
            # preserve untouched raw evidence separately for audit!
            g_extra["evidence_raw"] = _canonicalize_finmmdocr_evidence_sources(row_d.get("evidence"), doc_id_aliases)
            g_extra["evidence_raw_original_audit"] = row_d.get("evidence")
        golds.append(
            GoldRecord(
                case_id=cid,
                benchmark="finmmdocr",
                gold=str(ans_val).strip(),
                guidelines="Numeric/exact financial answer",
                evidence_pages=ev_pages,
                reference_program=ref_prog,
                modality_bucket=bucket,
                cluster_id=canonical_doc,
                extra=g_extra,
            )
        )

    manifest_out = _write_manifest(
        out_dir,
        benchmark="finmmdocr",
        cases=cases,
        golds=golds,
        doc_jobs=doc_jobs,
        seed=seed,
        doc_id_aliases=doc_id_aliases,
        extra={
            "hf_dataset": hf_dataset,
            "requested_cases": num_cases,
            "requested_doc_jobs": num_doc_jobs,
            "skipped_docs_count": len(skipped_docs),
            "invalid_qa_rows_count": len(invalid_qa_rows),
        },
    )
    # Remove temporary HF mirror directory after materializing `docs/` + `page_images/` to avoid 2x disk usage!
    if temp_hf_assets_dir is not None and temp_hf_assets_dir.is_dir():
        shutil.rmtree(temp_hf_assets_dir, ignore_errors=True)
    return manifest_out


# ---------------------------------------------------------------------------
# 4. DocFinQA (ACL 2024: kensho/DocFinQA, official test=922)
# ---------------------------------------------------------------------------


def prepare_docfinqa(
    out_root: Path,
    *,
    num_cases: int = 350,
    seed: int = DEFAULT_SEED,
    hf_dataset: str = "kensho/DocFinQA",
    split: str = "test",
    allow_partial: bool = False,
    rows_override: list[dict[str, Any]] | None = None,
) -> Path:
    out_dir = out_root / "docfinqa"
    docs_dir = _ensure_confined_output_dir(out_dir / "docs", confine_root=out_dir)

    if rows_override is not None:
        raw_rows = [(i, dict(r)) for i, r in enumerate(rows_override)]
    else:
        # Prefer direct single-split JSON download (`test.json` / `dev.json`) to avoid PyArrow `int32_t`
        # string-offset overflow on the 3.4 GB `train.json` split inside `datasets.load_dataset`.
        split_filename = "dev.json" if split in ("dev", "validation", "val") else f"{split}.json"
        direct_loaded: list[Any] | None = None
        try:
            from huggingface_hub import hf_hub_download  # type: ignore[import-not-found]

            json_fp = Path(hf_hub_download(repo_id=hf_dataset, filename=split_filename, repo_type="dataset"))
            parsed_split = json.loads(json_fp.read_text(encoding="utf-8-sig"))
            if isinstance(parsed_split, list):
                direct_loaded = parsed_split
            elif isinstance(parsed_split, dict) and isinstance(parsed_split.get("data"), list):
                direct_loaded = parsed_split["data"]
        except Exception:
            direct_loaded = None

        if direct_loaded is not None:
            raw_rows = [(i, dict(r)) for i, r in enumerate(direct_loaded) if isinstance(r, dict)]
        else:
            from datasets import load_dataset  # type: ignore[import-not-found]
            ds = load_dataset(hf_dataset, split=split)
            raw_rows = [(i, dict(r)) for i, r in enumerate(ds)]

    valid_rows: list[tuple[int, dict[str, Any]]] = []
    quarantined: list[dict[str, Any]] = []
    for idx, r in raw_rows:
        ctx = str(r.get("Context") or r.get("context") or "").strip()
        q = str(r.get("Question") or r.get("question") or "").strip()
        ans = r.get("Answer") if r.get("Answer") is not None else r.get("answer")
        if not ctx or not q or ans is None or str(ans).strip() == "":
            quarantined.append({"idx": idx, "reason": "empty_context_question_or_answer"})
            continue
        valid_rows.append((idx, r))

    if quarantined:
        _write_jsonl_atomic(out_dir / "quarantined_invalid_rows.jsonl", quarantined)

    rng = random.Random(seed)
    rng.shuffle(valid_rows)
    selected = valid_rows[:num_cases]
    if len(selected) < num_cases and not allow_partial:
        raise RuntimeError(
            f"DocFinQA has only {len(selected)} valid non-empty rows (< requested num_cases={num_cases})."
        )

    cases: list[Case] = []
    golds: list[GoldRecord] = []
    doc_jobs: list[DocJob] = []
    seen_doc_shas: set[str] = set()
    seen_cids: set[str] = set()

    for idx, r in selected:
        context_text = str(r.get("Context") or r.get("context") or "").strip()
        doc_sha = sha256_text(context_text)
        doc_id = f"docfinqa_{doc_sha[:12]}"
        doc_json_path = docs_dir / f"{doc_id}.json"
        chunk_size = 4000
        chunks = [context_text[i : i + chunk_size] for i in range(0, len(context_text), chunk_size)]
        pages = [{"page": p_i + 1, "text": ch, "tables": [], "charts": []} for p_i, ch in enumerate(chunks)]
        payload = {
            "source_id": doc_id,
            "doc_id": doc_id,
            "version": f"sha256:{doc_sha[:12]}",
            "content_sha256": doc_sha,
            "page_count": len(pages),
            "pages": pages,
        }
        expected_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        existing_doc = _open_confined_regular_file_bytes(
            doc_json_path, root=docs_dir, hf_blobs=None, raw_path_hint=str(doc_json_path)
        ) if not _is_symlink_or_junction(doc_json_path) else None
        if existing_doc != expected_bytes:
            _write_bytes_atomic(doc_json_path, expected_bytes, confine_root=out_dir)

        file_sha = hashlib.sha256(expected_bytes).hexdigest()
        sref = SourceRef(
            source_id=doc_id,
            kind="text_table",
            path=str(doc_json_path.resolve()),
            sha256=file_sha,
            version=str(payload["version"]),
            page_count=len(pages),
            size_bytes=len(expected_bytes),
            meta={"content_sha256": doc_sha},
        )
        if doc_sha not in seen_doc_shas:
            seen_doc_shas.add(doc_sha)
            doc_jobs.append(
                DocJob(
                    doc_id=doc_id,
                    benchmark="docfinqa",
                    sources=[sref],
                    build_spec_id="sec_filing_v1",
                    cluster_id=doc_id,
                )
            )

        cid = str(r.get("id") or f"docfinqa_{split}_{idx:05d}")
        if cid in seen_cids:
            raise ValueError(f"Duplicate DocFinQA case_id detected: {cid!r}")
        seen_cids.add(cid)
        q_text = str(r.get("Question") or r.get("question") or "").strip()
        ans = str(r.get("Answer") if r.get("Answer") is not None else r.get("answer", "")).strip()
        cases.append(
            Case(
                case_id=cid,
                benchmark="docfinqa",
                question=q_text,
                guidelines="Output ONLY the exact numerical answer.",
                allowed_sources=[sref],
                doc_id=doc_id,
                modality_bucket="cross_page_table_text",
                family="long_financial_filing",
                level="hard",
            )
        )
        golds.append(
            GoldRecord(
                case_id=cid,
                benchmark="docfinqa",
                gold=ans,
                guidelines="Numeric financial answer",
                reference_program=str(r.get("Program") or r.get("program") or "").strip() or None,
                modality_bucket="cross_page_table_text",
                cluster_id=doc_id,
                extra={"question": q_text},
            )
        )

    return _write_manifest(
        out_dir,
        benchmark="docfinqa",
        cases=cases,
        golds=golds,
        doc_jobs=doc_jobs,
        seed=seed,
        extra={
            "hf_dataset": hf_dataset,
            "split": split,
            "requested_cases": num_cases,
            "quarantined_invalid_rows": len(quarantined),
        },
    )


# ---------------------------------------------------------------------------
# 5. MMLongBench-Doc (NeurIPS 2024 D&B: yubo2333/MMLongBench-Doc)
# ---------------------------------------------------------------------------


def prepare_mmlongbench_doc(
    out_root: Path,
    *,
    num_cases: int = 250,
    pdf_dir: Path | None = None,
    seed: int = DEFAULT_SEED,
    hf_dataset: str = "yubo2333/MMLongBench-Doc",
    allow_partial: bool = False,
    rows_override: list[dict[str, Any]] | None = None,
) -> Path:
    out_dir = out_root / "mmlongbench_doc"
    docs_dir = _ensure_confined_output_dir(out_dir / "docs", confine_root=out_dir)
    chart_pages_dir = _ensure_confined_output_dir(out_dir / "chart_pages", confine_root=out_dir)

    if pdf_dir is None or not pdf_dir.is_dir():
        raise RuntimeError(
            "MMLongBench-Doc requires a local `--pdf-dir` containing the official PDFs. "
            "Missing-PDF placeholders are strictly refused so unanswerable questions cannot score on empty workspaces."
        )

    if rows_override is not None:
        rows = [(i, dict(r)) for i, r in enumerate(rows_override)]
    else:
        from datasets import load_dataset  # type: ignore[import-not-found]
        ds_dict = load_dataset(hf_dataset)
        split_name = "train" if "train" in ds_dict else next(iter(ds_dict.keys()))
        rows = [(i, dict(r)) for i, r in enumerate(ds_dict[split_name])]

    rng = random.Random(seed)
    rng.shuffle(rows)
    selected = rows[:num_cases]

    cases: list[Case] = []
    golds: list[GoldRecord] = []
    doc_source_map: dict[str, SourceRef] = {}
    content_sha_to_canonical: dict[str, str] = {}
    doc_id_aliases: dict[str, str] = {}
    doc_jobs: list[DocJob] = []
    quarantined: list[dict[str, Any]] = []

    for idx, r in selected:
        doc_id = str(r.get("doc_id") or r.get("doc_name") or f"mmlong_{idx:05d}")
        stem = _safe_artifact_stem(doc_id)
        doc_json_path = docs_dir / f"{stem}.json"

        if doc_id not in doc_source_map:
            cand = pdf_dir / (doc_id if doc_id.lower().endswith(".pdf") else f"{doc_id}.pdf")
            if not cand.is_file():
                cand_alt = pdf_dir / f"{stem}.pdf"
                cand = cand_alt if cand_alt.is_file() else cand
            if not cand.is_file():
                if doc_json_path.exists() or _is_symlink_or_junction(doc_json_path):
                    doc_json_path.unlink(missing_ok=True)
                quarantined.append({"idx": idx, "doc_id": doc_id, "reason": "missing_pdf"})
                continue
            # Always parse directly from ONE verified confined source PDF buffer (NEVER re-sign a tampered `.json` or follow symlinks!)
            pdf_dir_r = pdf_dir.resolve()
            cand_r = cand.resolve()
            if not cand_r.is_relative_to(pdf_dir_r) or _is_symlink_or_junction(cand):
                raise PermissionError(f"MMLongBench-Doc PDF escapes pdf_dir or is symlink: {cand}")
            mmlong_bytes = _open_confined_regular_file_bytes(
                cand_r, root=pdf_dir_r, hf_blobs=None, raw_path_hint=str(cand)
            )
            if mmlong_bytes is None:
                quarantined.append({"idx": idx, "doc_id": doc_id, "reason": "unreadable_pdf"})
                continue
            parsed = parse_pdf_to_doc_json(
                cand,
                source_id=doc_id,
                doc_id=doc_id,
                render_chart_pages_dir=chart_pages_dir,
                confine_root=out_dir,
                pdf_bytes_override=mmlong_bytes,
            )
            if int(parsed.get("page_count", 0)) <= 0:
                quarantined.append({"idx": idx, "doc_id": doc_id, "reason": "empty_pdf"})
                continue
            expected_bytes = json.dumps(parsed, ensure_ascii=False).encode("utf-8")
            existing_doc = _open_confined_regular_file_bytes(
                doc_json_path, root=docs_dir, hf_blobs=None, raw_path_hint=str(doc_json_path)
            ) if not _is_symlink_or_junction(doc_json_path) else None
            if existing_doc != expected_bytes:
                _write_bytes_atomic(doc_json_path, expected_bytes, confine_root=out_dir)

            content_sha = str(parsed.get("content_sha256") or hashlib.sha256(expected_bytes).hexdigest())
            file_sha = hashlib.sha256(expected_bytes).hexdigest()
            canonical_doc = content_sha_to_canonical.setdefault(content_sha, doc_id)
            doc_id_aliases[doc_id] = canonical_doc
            sref = SourceRef(
                source_id=canonical_doc,
                kind="pdf_parsed",
                path=str(doc_json_path.resolve()),
                sha256=file_sha,
                version=str(parsed["version"]),
                page_count=int(parsed.get("page_count", 0) or 0),
                size_bytes=len(expected_bytes),
                meta={"content_sha256": content_sha, "canonical_doc_id": canonical_doc},
            )
            doc_source_map[doc_id] = sref
            if canonical_doc == doc_id:
                doc_jobs.append(
                    DocJob(
                        doc_id=canonical_doc,
                        benchmark="mmlongbench_doc",
                        sources=[sref],
                        build_spec_id="long_document_v1",
                        cluster_id=canonical_doc,
                    )
                )

        if doc_id not in doc_source_map:
            continue

        canonical_doc = doc_id_aliases[doc_id]
        ans = str(r.get("answer") or "")
        unans = ans.strip().lower() in ("not answerable", "unanswerable", "cannot be determined")
        raw_ev_src = r.get("evidence_sources")
        ev_src_items: list[str] = []
        if isinstance(raw_ev_src, (list, tuple)):
            ev_src_items = [str(x).strip() for x in raw_ev_src if str(x).strip()]
        elif isinstance(raw_ev_src, str) and raw_ev_src.strip():
            parsed_es = None
            for parser in (json.loads, ast.literal_eval):
                try:
                    v = parser(raw_ev_src.strip())
                    if isinstance(v, (list, tuple)):
                        parsed_es = [str(x).strip() for x in v if str(x).strip()]
                        break
                except Exception:
                    continue
            ev_src_items = parsed_es if parsed_es is not None else [raw_ev_src.strip()]
        has_vis_mod = any(any(w in item.lower() for w in ("chart", "figure", "image")) for item in ev_src_items)
        has_non_vis_mod = any(not any(w in item.lower() for w in ("chart", "figure", "image")) for item in ev_src_items)
        if has_vis_mod and has_non_vis_mod:
            ev_mod_scope = "mixed_unmapped"
        elif has_vis_mod:
            ev_mod_scope = "visual_only"
        else:
            ev_mod_scope = "non_visual"
        if unans:
            bucket = "unanswerable"
        elif has_vis_mod:
            bucket = "chart_required"
        else:
            bucket = "cross_page_table_text"

        cid = str(r.get("id") or f"mmlong_{idx:05d}")
        ans_fmt = r.get("answer_format")
        ev_pages = _parse_int_page_list(r.get("evidence_pages"))
        doc_pg_cnt = doc_source_map[canonical_doc].page_count
        bad_ev_pgs = [pg for pg in ev_pages if pg < 1 or pg > doc_pg_cnt]
        if bad_ev_pgs:
            quarantined.append({
                "idx": idx,
                "case_id": cid,
                "doc_id": doc_id,
                "out_of_range_evidence_pages": bad_ev_pgs,
                "page_count": doc_pg_cnt,
                "reason": "evidence_pages_out_of_bounds",
            })
            continue
        if bucket == "chart_required" and not ev_pages:
            quarantined.append({
                "idx": idx,
                "case_id": cid,
                "doc_id": doc_id,
                "evidence_sources": ev_src_items,
                "evidence_modality_scope": ev_mod_scope,
                "reason": "missing_visual_evidence_pages",
            })
            continue
        cases.append(
            Case(
                case_id=cid,
                benchmark="mmlongbench_doc",
                question=str(r.get("question") or ""),
                guidelines="Output ONLY the concise exact answer, or 'Not answerable' if the document lacks sufficient evidence.",
                allowed_sources=[doc_source_map[canonical_doc]],
                doc_id=canonical_doc,
                modality_bucket=bucket,
                family=str(r.get("doc_type") or "long_pdf"),
                level="hard",
                metadata={"original_doc_id": doc_id, "answer_format": str(ans_fmt or "")},
            )
        )
        golds.append(
            GoldRecord(
                case_id=cid,
                benchmark="mmlongbench_doc",
                gold=ans,
                answer_type=str(ans_fmt).lower() if ans_fmt else None,
                unanswerable=unans,
                evidence_pages=ev_pages,
                modality_bucket=bucket,
                cluster_id=canonical_doc,
                extra={
                    "question": str(r.get("question") or ""),
                    "answer_format": ans_fmt,
                    "evidence_sources": raw_ev_src,
                    "evidence_sources_list": ev_src_items,
                    "evidence_modality_scope": ev_mod_scope,
                },
            )
        )

    if quarantined:
        _write_jsonl_atomic(out_dir / "quarantined_missing_pdf.jsonl", quarantined)
        if not allow_partial:
            reasons = sorted({str(q.get("reason", "unknown")) for q in quarantined})
            raise RuntimeError(
                f"MMLongBench-Doc quarantined {len(quarantined)} rows in {pdf_dir} "
                f"(reasons={reasons}, e.g. missing PDFs or out-of-bounds evidence_pages). "
                "Fix inputs or pass --allow-partial to quarantine invalid rows."
            )

    return _write_manifest(
        out_dir,
        benchmark="mmlongbench_doc",
        cases=cases,
        golds=golds,
        doc_jobs=doc_jobs,
        seed=seed,
        doc_id_aliases=doc_id_aliases,
        extra={
            "hf_dataset": hf_dataset,
            "pdf_dir": str(pdf_dir.resolve()),
            "requested_cases": num_cases,
            "quarantined_missing_pdf_count": len(quarantined),
        },
    )


# ---------------------------------------------------------------------------
# 6. Custom Heterogeneous Dataset Importer
# ---------------------------------------------------------------------------


def prepare_custom(
    out_root: Path,
    *,
    name: str,
    input_jsonl: Path,
    golds_jsonl: Path | None = None,
    seed: int = DEFAULT_SEED,
) -> Path:
    """Import any custom heterogeneous dataset manifest into the unified benchmark format."""
    assert_not_frozen_heldout(input_jsonl)
    out_dir = out_root / name
    docs_dir = _ensure_confined_output_dir(out_dir / "docs", confine_root=out_dir)

    ext_golds: dict[str, dict[str, Any]] = {}
    if golds_jsonl is not None:
        assert_not_frozen_heldout(golds_jsonl)
        for line in golds_jsonl.read_text(encoding="utf-8").splitlines():
            if line.strip():
                obj = json.loads(line)
                cid_g = str(obj["case_id"])
                if cid_g in ext_golds:
                    raise ValueError(f"Duplicate case_id {cid_g!r} in {golds_jsonl}")
                ext_golds[cid_g] = obj

    cases: list[Case] = []
    golds: list[GoldRecord] = []
    doc_jobs_map: dict[str, DocJob] = {}
    seen_doc_sigs: dict[str, list[tuple[str, str, str]]] = {}
    source_cache: dict[str, SourceRef] = {}

    for idx, line in enumerate(input_jsonl.read_text(encoding="utf-8").splitlines()):
        if not line.strip():
            continue
        r = json.loads(line)
        cid = str(r.get("case_id") or f"{name}_{idx:05d}")
        doc_id = str(r.get("doc_id") or cid)
        srefs: list[SourceRef] = []
        for s in r.get("sources") or []:
            spath = assert_not_frozen_heldout(Path(s["path"]))
            if spath.suffix.lower() == ".jsonl":
                raise ValueError(f"Custom dataset source cannot be a .jsonl QA file: {spath}")
            sid = str(s.get("source_id") or spath.name)
            # Materialization key includes doc_id + sid + resolved path so distinct doc_ids never overwrite each other!
            cache_key = f"{doc_id}::{sid}::{spath.resolve()}"
            if cache_key not in source_cache:
                if spath.suffix.lower() == ".pdf":
                    parsed = parse_pdf_to_doc_json(
                        spath,
                        source_id=sid,
                        doc_id=doc_id,
                        render_chart_pages_dir=out_dir / "chart_pages",
                        confine_root=out_dir,
                    )
                    dst = docs_dir / f"{_safe_artifact_stem(doc_id)}_{_safe_artifact_stem(sid)}_{parsed['content_sha256'][:8]}.json"
                    _write_text_atomic(dst, json.dumps(parsed, ensure_ascii=False), confine_root=out_dir)
                    source_cache[cache_key] = SourceRef(
                        source_id=sid,
                        kind="pdf_parsed",
                        path=str(dst.resolve()),
                        sha256=sha256_file(dst),
                        version=str(parsed["version"]),
                        page_count=int(parsed["page_count"]),
                        size_bytes=dst.stat().st_size,
                        meta={"content_sha256": str(parsed["content_sha256"])},
                    )
                else:
                    if not spath.is_file():
                        raise FileNotFoundError(f"Custom dataset source missing: {spath}")
                    p_count = 1
                    if spath.suffix.lower() == ".json":
                        d_obj = json.loads(spath.read_text(encoding="utf-8"))
                        if isinstance(d_obj, dict) and isinstance(d_obj.get("pages"), list):
                            p_count = len(d_obj["pages"])
                    source_cache[cache_key] = SourceRef(
                        source_id=sid,
                        kind=str(s.get("kind") or ("text_table" if spath.suffix.lower() == ".json" else spath.suffix.lstrip(".") or "text_table")),
                        path=str(spath.resolve()),
                        sha256=sha256_file(spath),
                        version=str(s.get("version") or "v1"),
                        page_count=p_count,
                        size_bytes=spath.stat().st_size,
                    )
            srefs.append(source_cache[cache_key])

        bucket = str(r.get("modality_bucket") or "mixed_control")
        cases.append(
            Case(
                case_id=cid,
                benchmark=name,
                question=str(r["question"]),
                guidelines=str(r.get("guidelines") or "Output ONLY the concise exact answer."),
                allowed_sources=srefs,
                doc_id=doc_id,
                modality_bucket=bucket,
                family=str(r.get("family") or name),
                level=str(r.get("level") or "standard"),
            )
        )
        g_src = ext_golds.get(cid, r)
        golds.append(
            GoldRecord(
                case_id=cid,
                benchmark=name,
                gold=str(g_src.get("gold", g_src.get("answer", ""))),
                guidelines=str(g_src.get("guidelines", r.get("guidelines", ""))),
                unanswerable=bool(g_src.get("unanswerable", False)),
                evidence_pages=list(g_src.get("evidence_pages") or []),
                modality_bucket=bucket,
                cluster_id=doc_id,
                extra={"question": str(r["question"])},
            )
        )
        # Enforce consistent source identity across ALL rows sharing `doc_id` (including mixed JSON / non-JSON sources!)
        row_sig = sorted((sr.source_id, sr.kind, sr.sha256) for sr in srefs)
        if doc_id in seen_doc_sigs and seen_doc_sigs[doc_id] != row_sig:
            raise ValueError(
                f"Custom dataset conflicting sources for duplicate doc_id={doc_id!r}: {seen_doc_sigs[doc_id]} != {row_sig}"
            )
        seen_doc_sigs[doc_id] = row_sig

        if srefs and all(sr.path.lower().endswith(".json") for sr in srefs):
            if doc_id not in doc_jobs_map:
                doc_jobs_map[doc_id] = DocJob(
                    doc_id=doc_id,
                    benchmark=name,
                    sources=srefs,
                    build_spec_id="custom_v1",
                    cluster_id=doc_id,
                )

    return _write_manifest(
        out_dir,
        benchmark=name,
        cases=cases,
        golds=golds,
        doc_jobs=list(doc_jobs_map.values()),
        seed=seed,
    )


# ---------------------------------------------------------------------------
# Shared Offline Vision Cache Builder & Verifier (Identical Across All Arms)
# ---------------------------------------------------------------------------


def _empty_vision_snap(out_dir: Path, err: str) -> dict[str, Any]:
    return {
        "ok": False,
        "errors": [err],
        "out_dir": out_dir,
        "manifest": {},
        "cases": [],
        "golds_by_id": {},
        "parsed_docs": {},
        "manifest_docs_declared": 0,
        "missing_doc_files": 0,
        "doc_sha_mismatches": 0,
    }


def _load_verified_vision_snapshot(manifest_path: Path) -> dict[str, Any]:
    """Single-read SHA-verified snapshot loader shared by BOTH `build_shared_vision_cache` and `verify_vision_cache`.

    Enforces BEFORE any HTTP call or cache check:
    - Non-empty JSON object manifest inside `out_dir` (ignores stale external absolute `cases_file`/`doc_jobs_file`!)
    - Exact raw-byte SHA-256 + exact line counts + unique IDs + 1:1 case/gold ID match for `cases.jsonl` & `golds.jsonl`
    - Strict `doc_jobs.jsonl` verification: refuses non-empty file when `num_doc_jobs == 0`, requires SHA + line count + unique IDs BEFORE registering docs when `num_doc_jobs > 0`
    - Existence + declared SourceRef SHA-256 verification for EVERY referenced `.json` parsed document
    """
    import hashlib

    mpath = assert_not_frozen_heldout(manifest_path)
    out_dir = mpath.parent
    errors: list[str] = []

    if not mpath.is_file():
        return _empty_vision_snap(out_dir, f"manifest_missing:{mpath}")

    try:
        manifest = json.loads(mpath.read_bytes().decode("utf-8"))
    except Exception as exc:
        return _empty_vision_snap(out_dir, f"manifest_corrupt:{type(exc).__name__}")
    if not isinstance(manifest, dict) or not manifest:
        return _empty_vision_snap(out_dir, "manifest_empty_or_not_object")

    num_cases = int(manifest.get("num_cases", 0) or 0)
    if num_cases <= 0:
        errors.append(f"invalid_num_cases:{num_cases}")

    cases_path = assert_not_frozen_heldout(out_dir / "cases.jsonl")
    golds_path = assert_not_frozen_heldout(out_dir / "golds.jsonl")
    cases_rows: list[dict[str, Any]] = []
    golds_by_id: dict[str, dict[str, Any]] = {}
    doc_expected_shas: dict[str, tuple[Path, str]] = {}

    if not cases_path.is_file():
        errors.append("missing_cases_jsonl")
    else:
        c_bytes = cases_path.read_bytes()
        c_decl = str(manifest.get("cases_sha256") or "").strip()
        if not c_decl:
            errors.append("missing_cases_sha256")
        elif hashlib.sha256(c_bytes).hexdigest() != c_decl:
            errors.append("cases_sha256_mismatch")
        seen_cids: set[str] = set()
        for ln in c_bytes.split(b"\n"):
            if not ln.strip():
                continue
            try:
                row = json.loads(ln.rstrip(b"\r").decode("utf-8"))
            except Exception:
                errors.append("corrupt_cases_jsonl_line")
                continue
            cid = str(row.get("case_id", ""))
            if not cid or cid in seen_cids:
                errors.append(f"duplicate_or_empty_case_id:{cid}")
            else:
                seen_cids.add(cid)
                cases_rows.append(row)
        if num_cases > 0 and len(cases_rows) != num_cases:
            errors.append(f"cases_line_count_mismatch:{len(cases_rows)}!={num_cases}")

    if not golds_path.is_file():
        errors.append("missing_golds_jsonl")
    else:
        g_bytes = golds_path.read_bytes()
        g_decl = str(manifest.get("golds_sha256") or "").strip()
        if not g_decl:
            errors.append("missing_golds_sha256")
        elif hashlib.sha256(g_bytes).hexdigest() != g_decl:
            errors.append("golds_sha256_mismatch")
        g_line_cnt = 0
        for ln in g_bytes.split(b"\n"):
            if not ln.strip():
                continue
            g_line_cnt += 1
            try:
                g = json.loads(ln.rstrip(b"\r").decode("utf-8"))
            except Exception:
                errors.append("corrupt_golds_jsonl_line")
                continue
            gid = str(g.get("case_id", ""))
            if not gid or gid in golds_by_id:
                errors.append(f"duplicate_or_empty_gold_id:{gid}")
            else:
                golds_by_id[gid] = g
        if num_cases > 0 and g_line_cnt != num_cases:
            errors.append(f"golds_line_count_mismatch:{g_line_cnt}!={num_cases}")

    if cases_rows and golds_by_id:
        c_id_set = {str(r.get("case_id", "")) for r in cases_rows}
        if c_id_set != set(golds_by_id.keys()):
            errors.append("case_gold_id_set_mismatch")

    def _register_doc_sources(src_list: list[Any]) -> None:
        for s in src_list or []:
            if not isinstance(s, dict):
                continue
            sp_raw = s.get("path")
            if sp_raw and str(sp_raw).lower().endswith(".json"):
                sp = assert_not_frozen_heldout(Path(sp_raw))
                rkey = str(sp.resolve())
                s_sha = str(s.get("sha256") or "").strip()
                if not s_sha:
                    errors.append(f"missing_source_sha256:{sp.name}")
                prev = doc_expected_shas.get(rkey)
                if prev is not None and prev[1] and s_sha and prev[1] != s_sha:
                    errors.append(f"conflicting_source_sha256:{sp.name}")
                else:
                    doc_expected_shas[rkey] = (sp, s_sha)

    for row in cases_rows:
        _register_doc_sources(row.get("allowed_sources") or [])

    exp_jobs = int(manifest.get("num_doc_jobs", 0) or 0)
    jobs_path = assert_not_frozen_heldout(out_dir / "doc_jobs.jsonl")
    if exp_jobs < 0:
        errors.append(f"invalid_num_doc_jobs:{exp_jobs}")
    elif exp_jobs == 0:
        if jobs_path.is_file():
            j_bytes = jobs_path.read_bytes()
            j_decl = str(manifest.get("doc_jobs_sha256") or "").strip()
            if j_decl and hashlib.sha256(j_bytes).hexdigest() != j_decl:
                errors.append("doc_jobs_sha256_mismatch")
            non_empty_j = sum(1 for ln in j_bytes.split(b"\n") if ln.strip())
            if non_empty_j > 0:
                errors.append(f"non_empty_doc_jobs_when_zero_declared:{non_empty_j}")
    else:
        if not jobs_path.is_file():
            errors.append("missing_required_doc_jobs_jsonl")
        else:
            j_bytes = jobs_path.read_bytes()
            j_decl = str(manifest.get("doc_jobs_sha256") or "").strip()
            j_errors_before = len(errors)
            if not j_decl:
                errors.append("missing_doc_jobs_sha256")
            elif hashlib.sha256(j_bytes).hexdigest() != j_decl:
                errors.append("doc_jobs_sha256_mismatch")
            seen_jids: set[str] = set()
            parsed_jrows: list[dict[str, Any]] = []
            j_rows = 0
            for ln in j_bytes.split(b"\n"):
                if not ln.strip():
                    continue
                j_rows += 1
                try:
                    jrow = json.loads(ln.rstrip(b"\r").decode("utf-8"))
                except Exception:
                    errors.append("corrupt_doc_jobs_jsonl_line")
                    continue
                jid = str(jrow.get("doc_id", ""))
                if not jid or jid in seen_jids:
                    errors.append(f"duplicate_or_empty_doc_job_id:{jid}")
                else:
                    seen_jids.add(jid)
                    parsed_jrows.append(jrow)
            if j_rows != exp_jobs:
                errors.append(f"doc_jobs_line_count_mismatch:{j_rows}!={exp_jobs}")
            # Register doc_jobs sources ONLY after doc_jobs.jsonl passes digest, line-count, and uniqueness checks!
            if len(errors) == j_errors_before:
                for jrow in parsed_jrows:
                    _register_doc_sources(jrow.get("sources") or [])

    parsed_docs: dict[str, dict[str, Any]] = {}
    missing_doc_files = 0
    doc_sha_mismatches = 0
    for rkey in sorted(doc_expected_shas.keys()):
        sp, exp_sha = doc_expected_shas[rkey]
        if not sp.is_file():
            missing_doc_files += 1
            errors.append(f"missing_doc_file:{sp.name}")
            continue
        d_bytes = sp.read_bytes()
        if not exp_sha or hashlib.sha256(d_bytes).hexdigest() != exp_sha:
            doc_sha_mismatches += 1
            errors.append(f"doc_sha256_mismatch:{sp.name}")
            continue
        try:
            parsed_docs[rkey] = json.loads(d_bytes.decode("utf-8"))
        except Exception:
            errors.append(f"corrupt_doc_json:{sp.name}")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "out_dir": out_dir,
        "manifest": manifest,
        "cases": cases_rows,
        "golds_by_id": golds_by_id,
        "parsed_docs": parsed_docs,
        "manifest_docs_declared": len(doc_expected_shas),
        "missing_doc_files": missing_doc_files,
        "doc_sha_mismatches": doc_sha_mismatches,
    }


def _is_valid_vision_cache_entry(entry: Any, expected_sha: str) -> bool:
    """Delegate directly to canonical `benchmark_io.is_valid_vision_cache_entry` shared with Stage 3A `DocumentWorkspace`."""
    return is_valid_vision_cache_entry(entry, expected_sha, require_nonempty_reading=True)


def verify_vision_cache(manifest_path: Path, *, expected_model: str | None = None) -> dict[str, Any]:
    """Verify vision cache per-document, per-page, per-visual-modality, and vision-model consistency."""
    snap = _load_verified_vision_snapshot(manifest_path)
    out_dir = snap["out_dir"]
    manifest = snap["manifest"]
    cases_rows = snap["cases"]
    golds_by_id = snap["golds_by_id"]
    parsed_docs = snap["parsed_docs"]
    manifest_integrity_ok = bool(snap["ok"])
    integrity_errors = list(snap["errors"])

    cache_path = out_dir / "vision_cache.json"
    cache: dict[str, dict[str, Any]] = {}
    if cache_path.exists() or _is_symlink_or_junction(cache_path):
        if _is_symlink_or_junction(cache_path):
            manifest_integrity_ok = False
            integrity_errors.append("vision_cache_symlink_refused")
        else:
            try:
                vc_bytes = _open_confined_regular_file_bytes(
                    cache_path.resolve(), root=out_dir.resolve(), hf_blobs=None, raw_path_hint=str(cache_path)
                )
                loaded_cache = json.loads(vc_bytes.decode("utf-8")) if vc_bytes is not None else None
                if isinstance(loaded_cache, dict):
                    cache = loaded_cache
                else:
                    manifest_integrity_ok = False
                    integrity_errors.append("corrupt_vision_cache_json:root_not_object")
            except Exception as exc:
                manifest_integrity_ok = False
                integrity_errors.append(f"corrupt_vision_cache_json:{type(exc).__name__}")
    raw_doc_aliases = {str(k): str(v) for k, v in (manifest.get("doc_id_aliases") or {}).items()}
    # Track per-resolved-doc page-content digests so aliases are ONLY trusted when content-verified or case-bound!
    doc_pages_digest: dict[str, str] = {}
    sid_to_rkeys: dict[str, set[str]] = {}
    for c_row in cases_rows:
        for s_row in c_row.get("allowed_sources") or []:
            sp_s = s_row.get("path")
            sid_s = str(s_row.get("source_id") or "")
            if sp_s and sid_s:
                sid_to_rkeys.setdefault(sid_s, set()).add(str(Path(sp_s).resolve()))

    num_cases = int(manifest.get("num_cases", 0) or 0)
    buckets = manifest.get("modality_buckets") or {}
    chart_required_cases = int(buckets.get("chart_required", 0) or 0)
    if cases_rows:
        chart_required_cases = max(chart_required_cases, sum(1 for c in cases_rows if c.get("modality_bucket") == "chart_required"))

    total_charts = 0
    cached_ok = 0
    missing_doc_files = int(snap["missing_doc_files"])
    doc_sha_mismatches = int(snap["doc_sha_mismatches"])
    missing_image_files = 0
    sha_mismatches = 0
    invalid_cache_entries = 0
    # Validate EVERY entry in `vision_cache.json` upfront using the EXACT same Stage 3A validator as DocumentWorkspace,
    # AND bind cache validity to vision-model consistency (reject mixed models or stale model mismatches)!
    valid_cache_keys: set[str] = set()
    cache_models: set[str] = set()
    model_mismatches = 0
    exp_model_norm = (expected_model or "").strip()
    for k_sha, v_entry in cache.items():
        if isinstance(k_sha, str) and _is_valid_vision_cache_entry(v_entry, k_sha):
            entry_model = str(v_entry.get("model") or "").strip()
            if exp_model_norm and entry_model != exp_model_norm:
                model_mismatches += 1
                integrity_errors.append(
                    f"vision_cache_model_mismatch:{k_sha[:16]}:{entry_model or 'missing'}!={exp_model_norm}"
                )
                continue
            valid_cache_keys.add(k_sha)
            if entry_model:
                cache_models.add(entry_model)
        else:
            invalid_cache_entries += 1
            integrity_errors.append(f"invalid_vision_cache_entry:{str(k_sha)[:16]}")
    if len(cache_models) > 1:
        integrity_errors.append(f"mixed_vision_cache_models:{sorted(cache_models)}")
    # Track ALL valid page numbers, all detected chart pages, AND validly cached chart pages strictly PER resolved doc
    doc_all_pages: dict[str, set[int]] = {}
    doc_all_chart_pages: dict[str, set[int]] = {}
    doc_valid_chart_pages: dict[str, set[int]] = {}

    for resolved_key, doc_data in parsed_docs.items():
        doc_pages_digest[resolved_key] = hashlib.sha256(
            json.dumps(doc_data.get("pages", []), sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        doc_all_pages[resolved_key] = set()
        doc_all_chart_pages[resolved_key] = set()
        doc_valid_chart_pages[resolved_key] = set()
        for pg in doc_data.get("pages", []):
            pg_no = int(pg.get("page", 0) or 0)
            if pg_no >= 1:
                doc_all_pages[resolved_key].add(pg_no)
            for ch in pg.get("charts", []):
                doc_all_chart_pages[resolved_key].add(pg_no)
                img_sha = str(ch.get("image_sha256") or "")
                raw_img = str(ch.get("image_path") or "")
                total_charts += 1
                if not raw_img:
                    missing_image_files += 1
                    continue
                img_path = assert_not_frozen_heldout(Path(raw_img))
                if not img_path.is_file():
                    missing_image_files += 1
                    continue
                actual_img_sha = sha256_file(img_path)
                if actual_img_sha != img_sha:
                    sha_mismatches += 1
                    continue
                if img_sha and img_sha in valid_cache_keys:
                    cached_ok += 1
                    doc_valid_chart_pages[resolved_key].add(pg_no)

    # Verify global aliases strictly by identical disk-verified page-content digest (NEVER blind manifest mapping!)
    content_verified_aliases: dict[str, str] = {}
    for k_al, v_al in raw_doc_aliases.items():
        if k_al == v_al:
            content_verified_aliases[k_al] = v_al
            continue
        k_rkeys = sid_to_rkeys.get(k_al, set())
        v_rkeys = sid_to_rkeys.get(v_al, set())
        k_digs = {doc_pages_digest[rk] for rk in k_rkeys if rk in doc_pages_digest}
        v_digs = {doc_pages_digest[rk] for rk in v_rkeys if rk in doc_pages_digest}
        if k_digs and v_digs and (k_digs & v_digs):
            content_verified_aliases[k_al] = v_al

    # Strict PER-DOCUMENT, PER-PAGE, PER-MODALITY chart coverage check (NEVER cross-doc union or unverified aliases!)
    chart_cases_uncovered = 0
    for c in cases_rows:
        if c.get("modality_bucket") != "chart_required":
            continue
        cid = str(c.get("case_id", ""))
        grec = golds_by_id.get(cid)
        if grec is None:
            chart_cases_uncovered += 1
            continue
        # Map each allowed source in THIS case to its OWN valid pages & chart pages
        src_all_pages_by_id: dict[str, set[int]] = {}
        src_valid_pages_by_id: dict[str, set[int]] = {}
        src_all_chart_pages_by_id: dict[str, set[int]] = {}
        case_allowed_sids: set[str] = set()
        for s in c.get("allowed_sources") or []:
            sp = s.get("path")
            sid = str(s.get("source_id") or "")
            if not sp or not sid:
                continue
            rkey = str(Path(sp).resolve())
            p_pgs = doc_all_pages.get(rkey, set())
            v_pgs = doc_valid_chart_pages.get(rkey, set())
            a_pgs = doc_all_chart_pages.get(rkey, set())
            case_allowed_sids.add(sid)
            src_all_pages_by_id[sid] = set(p_pgs)
            src_valid_pages_by_id[sid] = set(v_pgs)
            src_all_chart_pages_by_id[sid] = set(a_pgs)

        # Build verified alias map scoped strictly to THIS case's allowed sources!
        case_verified_aliases: dict[str, str] = {
            k_al: v_al for k_al, v_al in content_verified_aliases.items()
            if v_al in case_allowed_sids
        }
        case_doc_id = str(c.get("doc_id") or "")
        case_meta = c.get("metadata") if isinstance(c.get("metadata"), dict) else {}
        # Legitimate dedup alias recorded on THIS case's own metadata (`original_doc_id`/`original_doc_name` -> case's allowed `doc_id`)
        for orig_k in (case_meta.get("original_doc_id"), case_meta.get("original_doc_name")):
            ok_s = str(orig_k or "").strip()
            if ok_s and case_doc_id in case_allowed_sids and raw_doc_aliases.get(ok_s) == case_doc_id:
                case_verified_aliases[ok_s] = case_doc_id
        for sid in list(case_allowed_sids):
            c_sid = case_verified_aliases.get(sid)
            if c_sid and c_sid in case_allowed_sids:
                src_all_pages_by_id.setdefault(c_sid, set()).update(src_all_pages_by_id[sid])
                src_valid_pages_by_id.setdefault(c_sid, set()).update(src_valid_pages_by_id[sid])
                src_all_chart_pages_by_id.setdefault(c_sid, set()).update(src_all_chart_pages_by_id[sid])

        canon_case_doc = case_verified_aliases.get(case_doc_id, case_doc_id)
        g_extra = grec.get("extra") if isinstance(grec.get("extra"), dict) else {}
        vis_pages_raw = g_extra.get("visual_evidence_pages") if g_extra else None
        ev_raw = g_extra.get("evidence_raw") if g_extra else None
        ev_mod_scope = str(g_extra.get("evidence_modality_scope") or "") if g_extra else ""
        ev_pages_field = grec.get("evidence_pages") or []

        # 1) Validate EVERY raw evidence page's type, source binding, and page bounds BEFORE selecting visual pages!
        required_pairs: list[tuple[str, int]] = []
        invalid_ev_entry = False

        # Validate raw `evidence_raw` across ALL modalities AND explicit source bindings via the unified strict parser!
        raw_vis_pairs: list[tuple[str, int]] = []
        if ev_raw is not None:
            raw_info = _parse_finmmdocr_evidence_strict(
                ev_raw, default_doc_id=canon_case_doc, doc_id_aliases=case_verified_aliases
            )
            if raw_info["has_invalid"]:
                invalid_ev_entry = True
            for ev_doc, pg_i in raw_info["all_pairs"]:
                ev_doc_c = case_verified_aliases.get(ev_doc, ev_doc)
                if pg_i < 1 or ev_doc_c not in src_all_pages_by_id or pg_i not in src_all_pages_by_id[ev_doc_c]:
                    invalid_ev_entry = True
            for ev_doc, pg_i in raw_info["visual_pairs"]:
                raw_vis_pairs.append((case_verified_aliases.get(ev_doc, ev_doc), pg_i))

        # Validate explicit `visual_evidence_pages` if present
        vis_pages_explicit: list[int] = []
        if vis_pages_raw is not None and vis_pages_raw != [] and vis_pages_raw != "":
            if isinstance(vis_pages_raw, list):
                for item in vis_pages_raw:
                    if isinstance(item, int) and not isinstance(item, bool) and item >= 1:
                        vis_pages_explicit.append(item)
                    else:
                        invalid_ev_entry = True
            else:
                parsed_vp = _parse_int_page_list(vis_pages_raw)
                if not parsed_vp or any(p < 1 for p in parsed_vp):
                    invalid_ev_entry = True
                else:
                    vis_pages_explicit.extend(parsed_vp)
            for pg_i in vis_pages_explicit:
                if pg_i not in src_all_pages_by_id.get(canon_case_doc, set()):
                    invalid_ev_entry = True

        # Build required visual pairs prioritizing source-bound visual-modality pairs
        if raw_vis_pairs:
            required_pairs.extend(raw_vis_pairs)
        elif vis_pages_explicit:
            for pg_i in vis_pages_explicit:
                required_pairs.append((canon_case_doc, pg_i))

        # Always validate EVERY entry in `ev_pages_field` (including `source_id`/`doc_id`/`doc_name` and bounds) BEFORE filtering!
        parsed_ev_field_pairs: list[tuple[str, int]] = []
        if ev_pages_field:
            if isinstance(ev_pages_field, list):
                for item in ev_pages_field:
                    if isinstance(item, dict) and isinstance(item.get("page"), int) and not isinstance(item.get("page"), bool) and int(item["page"]) >= 1:
                        ev_doc_c, doc_ok = _extract_evidence_item_doc_id(
                            item, default_doc_id=canon_case_doc, doc_id_aliases=case_verified_aliases
                        )
                        pg_i = int(item["page"])
                        if not doc_ok or ev_doc_c not in src_all_pages_by_id or pg_i not in src_all_pages_by_id[ev_doc_c]:
                            invalid_ev_entry = True
                        else:
                            parsed_ev_field_pairs.append((ev_doc_c, pg_i))
                    elif isinstance(item, int) and not isinstance(item, bool) and int(item) >= 1:
                        pg_i = int(item)
                        if canon_case_doc not in src_all_pages_by_id or pg_i not in src_all_pages_by_id[canon_case_doc]:
                            invalid_ev_entry = True
                        else:
                            parsed_ev_field_pairs.append((canon_case_doc, pg_i))
                    else:
                        invalid_ev_entry = True
            else:
                invalid_ev_entry = True
        if not required_pairs and parsed_ev_field_pairs:
            required_pairs.extend(parsed_ev_field_pairs)

        # Final bounds & source verification across every required pair BEFORE mixed-modality filtering!
        for doc_k, pg_i in required_pairs:
            if doc_k not in src_all_pages_by_id or pg_i not in src_all_pages_by_id[doc_k]:
                invalid_ev_entry = True

        if invalid_ev_entry:
            chart_cases_uncovered += 1
            continue

        if required_pairs:
            if ev_mod_scope == "mixed_unmapped":
                # Benchmarks like MMLongBench-Doc list mixed modalities (`["Chart", "Pure-text"]`) without
                # per-page modality labels: on THIS doc, EVERY evidence page with detected charts must be
                # validly cached AND at least 1 evidence page must have a validly cached chart!
                visual_ev_present = [
                    (doc_k, pg_i) for doc_k, pg_i in required_pairs
                    if pg_i in src_all_chart_pages_by_id.get(doc_k, set())
                ]
                if not visual_ev_present or not all(
                    pg_i in src_valid_pages_by_id.get(doc_k, set()) for doc_k, pg_i in visual_ev_present
                ):
                    chart_cases_uncovered += 1
            else:
                if not all(pg_i in src_valid_pages_by_id.get(doc_k, set()) for doc_k, pg_i in required_pairs):
                    chart_cases_uncovered += 1
        elif ev_mod_scope in ("mixed_unmapped", "visual_only") or str(c.get("benchmark") or "") == "mmlongbench_doc":
            # Visual/mixed-modality cases lacking valid evidence_pages CANNOT be verified against arbitrary doc charts!
            chart_cases_uncovered += 1
        else:
            own_pages = src_valid_pages_by_id.get(canon_case_doc)
            if own_pages is None and len(src_valid_pages_by_id) == 1:
                own_pages = next(iter(src_valid_pages_by_id.values()))
            if not own_pages:
                chart_cases_uncovered += 1

    uncached = max(0, total_charts - cached_ok)
    valid = (
        manifest_integrity_ok
        and num_cases > 0
        and len(cases_rows) == num_cases
        and len(parsed_docs) > 0
        and missing_doc_files == 0
        and doc_sha_mismatches == 0
        and uncached == 0
        and missing_image_files == 0
        and sha_mismatches == 0
        and invalid_cache_entries == 0
        and model_mismatches == 0
        and len(cache_models) <= 1
        and chart_cases_uncovered == 0
        and not (chart_required_cases > 0 and total_charts == 0)
    )
    return {
        "valid": valid,
        "manifest_integrity_ok": manifest_integrity_ok,
        "integrity_errors": integrity_errors[:20],
        "num_cases": num_cases,
        "manifest_docs": int(snap["manifest_docs_declared"]),
        "missing_doc_files": missing_doc_files,
        "doc_sha_mismatches": doc_sha_mismatches,
        "chart_required_cases": chart_required_cases,
        "chart_cases_uncovered": chart_cases_uncovered,
        "total_charts": total_charts,
        "cached_ok": cached_ok,
        "uncached": uncached,
        "missing_image_files": missing_image_files,
        "sha_mismatches": sha_mismatches,
        "invalid_cache_entries": invalid_cache_entries,
        "model_mismatches": model_mismatches,
        "cache_models": sorted(cache_models),
        "coverage": round(cached_ok / total_charts, 4) if total_charts else (0.0 if chart_required_cases > 0 else 1.0),
    }


def _backup_corrupt_vision_cache_bytes(raw_bytes: bytes, out_dir: Path) -> Path:
    """Atomically write a unique confined backup file from ALREADY-READ bytes (zero symlink/junction escape!)."""
    verified_out = _ensure_confined_output_dir(out_dir)
    bak_path = verified_out / f"vision_cache.corrupt.{int(time.time())}.{secrets.token_hex(6)}.json"
    _write_bytes_atomic(bak_path, raw_bytes, confine_root=out_dir)
    return bak_path


def _extract_vision_json_object(raw_text: str) -> dict[str, Any] | None:
    """Extract the chart-reading JSON object from a multimodal LLM response (tolerating fences or brief prose)."""
    text = (raw_text or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        lines = [ln for ln in text.splitlines() if not ln.strip().startswith("```")]
        text = "\n".join(lines).strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict) and "reading" in obj:
            return obj
    except Exception:
        pass
    decoder = json.JSONDecoder()
    idx = 0
    while idx < len(text):
        brace = text.find("{", idx)
        if brace < 0:
            break
        try:
            obj, end = decoder.raw_decode(text, brace)
            if isinstance(obj, dict) and "reading" in obj:
                return obj
            idx = max(brace + 1, end)
        except Exception:
            idx = brace + 1
    return None


class MainLLMVisionClient:
    """Offline chart/table reader backed by the local/61005 multimodal main LLM (default: `qwen3.8-27b-fp8`, $0 cost)."""

    def __init__(
        self,
        *,
        model: str = "qwen3.8-27b-fp8",
        endpoint_url: str | None = None,
        ssh_host: str = "aizoo@10.102.37.115",
        local_port: int = 18180,
        remote_port: int = 18080,
        timeout_s: float = 90.0,
        max_retries: int = 2,
    ) -> None:
        self.model = (model or "qwen3.8-27b-fp8").strip()
        self.vision_model = self.model
        ep = (endpoint_url or "").strip()
        if ep and not ep.endswith("/chat/completions"):
            ep = ep.rstrip("/")
            ep = f"{ep}/chat/completions" if ep.endswith("/v1") else f"{ep}/v1/chat/completions"
        self.endpoint_url = ep or None
        self.ssh_host = (ssh_host or "aizoo@10.102.37.115").strip()
        self.local_port = int(local_port)
        self.remote_port = int(remote_port)
        self.timeout_s = float(timeout_s)
        self.max_retries = max(1, int(max_retries))
        self._tunnel: Any | None = None
        self._chat: Any | None = None
        self._lock = threading.Lock()
        self._calls = 0
        self._ok_calls = 0
        self._errors = 0
        self._prompt_tokens = 0
        self._output_tokens = 0
        self._total_seconds = 0.0

    @classmethod
    def from_env(cls) -> "MainLLMVisionClient":
        model = (os.environ.get("MAIN_LLM_MODEL") or "qwen3.8-27b-fp8").strip()
        endpoint_url = (os.environ.get("MAIN_LLM_ENDPOINT_URL") or "").strip() or None
        ssh_host = (os.environ.get("MAIN_LLM_SSH_HOST") or "aizoo@10.102.37.115").strip()
        local_port = int(os.environ.get("MAIN_LLM_LOCAL_PORT") or "18180")
        remote_port = int(os.environ.get("MAIN_LLM_REMOTE_PORT") or "18080")
        return cls(
            model=model,
            endpoint_url=endpoint_url,
            ssh_host=ssh_host,
            local_port=local_port,
            remote_port=remote_port,
        )

    def _ensure_chat_client(self) -> Any:
        with self._lock:
            if self._chat is not None:
                return self._chat
            from dabstep_eval.llm import ChatClient, SSHTunnel

            ep = self.endpoint_url
            if not ep:
                self._tunnel = SSHTunnel(
                    ssh_host=self.ssh_host,
                    local_port=self.local_port,
                    remote_port=self.remote_port,
                )
                ep = self._tunnel.__enter__()
            self._chat = ChatClient(
                endpoint_url=ep,
                model=self.model,
                enable_thinking=False,
                timeout=self.timeout_s,
                max_retries=self.max_retries,
            )
            return self._chat

    def close(self) -> None:
        if self._tunnel is not None:
            try:
                self._tunnel.__exit__(None, None, None)
            finally:
                self._tunnel = None
        self._chat = None

    def __enter__(self) -> "MainLLMVisionClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def read_chart_image(
        self,
        image_path: Path,
        *,
        expected_sha256: str | None = None,
        max_output_tokens: int = 1024,
    ) -> dict[str, Any]:
        """Read image ONCE, verify SHA-256 on exact disk bytes, downscale oversized full-page images, and extract JSON via 27B VLM."""
        import base64
        import io
        import math
        import mimetypes

        raw_bytes = image_path.read_bytes()
        actual_sha = hashlib.sha256(raw_bytes).hexdigest()
        if expected_sha256 and actual_sha != expected_sha256:
            raise PermissionError(
                f"Vision image TOCTOU SHA-256 mismatch for {image_path}: expected={expected_sha256}, actual={actual_sha}"
            )
        mime = mimetypes.guess_type(str(image_path))[0] or "image/png"
        send_bytes = raw_bytes
        # Downscale oversized full-page PNGs (e.g. 1920x2716 -> max 1024px JPEG) for 6x fewer vision tokens & 4x higher throughput!
        # Keep `actual_sha` bound strictly to the untouched on-disk bytes for verify_vision_cache & DocumentWorkspace integrity.
        try:
            from PIL import Image  # type: ignore[import-not-found]
            with Image.open(io.BytesIO(raw_bytes)) as im:
                if max(im.size) > 1024 or min(im.size) < 32 or len(raw_bytes) > 250_000:
                    rgb = im.convert("RGB")
                    if max(rgb.size) > 1024:
                        rgb.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
                    if min(rgb.size) < 32:
                        # Pad ultra-thin strip images (e.g. 1920x4) to Qwen-VL min patch dimensions
                        canvas = Image.new("RGB", (max(rgb.size[0], 32), max(rgb.size[1], 32)), (255, 255, 255))
                        canvas.paste(rgb, (0, 0))
                        rgb = canvas
                    buf = io.BytesIO()
                    rgb.save(buf, format="JPEG", quality=82)
                    send_bytes = buf.getvalue()
                    mime = "image/jpeg"
        except Exception:
            send_bytes = raw_bytes
        b64 = base64.b64encode(send_bytes).decode("ascii")
        prompt = (
            "Extract key quantitative chart/figure/table readings concisely (under 150 words).\n"
            "For charts/figures list exact values, axes, labels, units, and periods; "
            "for large tables summarize headers and key totals without transcribing every row.\n"
            "If no charts/figures/tables are visible on the page, set reading to 'No charts or tables on page.'\n"
            "Return ONLY a single compact valid JSON object (no markdown fences, no extra prose) with exact keys:\n"
            "- `reading`: concise string of key values with axes, labels, units, and years/periods\n"
            "- `interval`: null if exact numeric labels are visible, else [low, high] numeric bounds\n"
            "- `notes`: concise string of units, scale factors, footnotes, or unreadable warnings\n"
            "Never invent values."
        )
        chat = self._ensure_chat_client()
        raw_text = ""
        parsed: dict[str, Any] | None = None
        last_err = "main_llm_vision_error"
        for attempt_idx in range(2):
            cur_prompt = prompt if attempt_idx == 0 else (
                "Summarize the key chart/table numbers on this page in ONE short sentence (<=50 words) so the JSON closes cleanly.\n"
                "Return ONLY one valid JSON object: {\"reading\": \"...\", \"interval\": null, \"notes\": \"\"}. Never invent values."
            )
            cur_temp = 0.0 if attempt_idx == 0 else 0.2
            cur_max_tok = int(max_output_tokens) if attempt_idx == 0 else max(int(max_output_tokens), 1536)
            messages = [
                {"role": "system", "content": "You are a precise financial chart and document table reader. Reply ONLY with a single compact valid JSON object."},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": cur_prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    ],
                },
            ]
            resp = chat.complete(messages, max_tokens=cur_max_tok, temperature=cur_temp)
            with self._lock:
                self._calls += 1
                self._prompt_tokens += int(resp.get("prompt_tokens") or 0)
                self._output_tokens += int(resp.get("completion_tokens") or 0)
                self._total_seconds += float(resp.get("seconds") or 0.0)
            if not resp.get("ok"):
                last_err = str(resp.get("error") or "main_llm_vision_error")
                with self._lock:
                    self._errors += 1
                return {
                    "ok": False,
                    "reading": "",
                    "interval": None,
                    "notes": last_err,
                    "image_sha256": actual_sha,
                }
            raw_text = str(resp.get("content") or "")
            parsed = _extract_vision_json_object(raw_text)
            # Only retry once if JSON was truncated/unparseable (`parsed is None`); if valid JSON parsed, validate immediately.
            if parsed is not None:
                break

        parse_ok = False
        reading_str = ""
        interval_val: list[int | float] | None = None
        notes_str = ""
        if isinstance(parsed, dict):
            raw_reading = parsed.get("reading")
            if isinstance(raw_reading, (dict, list)) and raw_reading:
                raw_reading = json.dumps(raw_reading, ensure_ascii=False)
            elif isinstance(raw_reading, (int, float)) and not isinstance(raw_reading, bool) and math.isfinite(float(raw_reading)):
                raw_reading = str(raw_reading)
            raw_notes = parsed.get("notes")
            if raw_notes is None:
                raw_notes = ""
            elif isinstance(raw_notes, (dict, list)):
                raw_notes = json.dumps(raw_notes, ensure_ascii=False)
            raw_interval = parsed.get("interval", None)
            if isinstance(raw_reading, str) and raw_reading.strip() and isinstance(raw_notes, str):
                if raw_interval is None:
                    parse_ok = True
                    reading_str = raw_reading.strip()
                    interval_val = None
                    notes_str = raw_notes.strip()
                elif isinstance(raw_interval, list) and all(
                    isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x))
                    for x in raw_interval
                ):
                    parse_ok = True
                    reading_str = raw_reading.strip()
                    interval_val = list(raw_interval)
                    notes_str = raw_notes.strip()
                elif isinstance(raw_interval, list) and raw_interval and all(isinstance(x, str) for x in raw_interval):
                    # Normalize non-numeric textual range (e.g. ["6 months", "4 years"]) into notes while keeping strict bool/type rejection
                    parse_ok = True
                    reading_str = raw_reading.strip()
                    interval_val = None
                    extra_iv = f"interval={json.dumps(raw_interval, ensure_ascii=False)}"
                    notes_str = f"{raw_notes.strip()}; {extra_iv}".strip("; ")

        if parse_ok:
            with self._lock:
                self._ok_calls += 1
            return {
                "ok": True,
                "reading": reading_str,
                "interval": interval_val,
                "notes": notes_str,
                "image_sha256": actual_sha,
            }
        with self._lock:
            self._errors += 1
        return {
            "ok": False,
            "reading": "",
            "interval": None,
            "notes": f"invalid_vision_json:{raw_text[:120]}",
            "image_sha256": actual_sha,
        }

    def vision_usage_summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                "kind": "vision",
                "provider": "main_llm_local_router",
                "model": self.vision_model,
                "rate_known": True,
                "calls": self._calls,
                "ok_calls": self._ok_calls,
                "errors": self._errors,
                "prompt_tokens": self._prompt_tokens,
                "output_tokens": self._output_tokens,
                "estimated_usd": 0.0,
                "estimated_rmb": 0.0,
                "avg_latency_s": round(self._total_seconds / max(1, self._calls), 3),
            }


def build_shared_vision_cache(
    manifest_path: Path,
    *,
    max_crops: int | None = None,
    gemini_client: Any | None = None,
    vision_backend: str | None = None,
    concurrency: int = 1,
) -> Path:
    """Offline-parse chart anchors strictly from the pre-verified snapshot using 27B VLM (`main_llm`, default) or `gemini`."""
    from dabstep_eval.gemini_decision import GeminiDecisionClient

    snap = _load_verified_vision_snapshot(manifest_path)
    if not snap["ok"]:
        raise ValueError(
            f"Refusing to build vision cache from unverified/corrupt manifest `{manifest_path}`: {snap['errors'][:10]}"
        )
    out_dir = _ensure_confined_output_dir(snap["out_dir"])
    parsed_docs = snap["parsed_docs"]
    cache_path = out_dir / "vision_cache.json"
    errors_path = out_dir / "vision_cache_errors.jsonl"
    raw_cache: dict[str, dict[str, Any]] = {}
    if cache_path.exists() or _is_symlink_or_junction(cache_path):
        if _is_symlink_or_junction(cache_path):
            raise PermissionError(f"Refusing to read symlink/junction vision_cache.json: {cache_path}")
        raw_cache_bytes = _open_confined_regular_file_bytes(
            cache_path, root=out_dir, hf_blobs=None, raw_path_hint=str(cache_path)
        )
        if raw_cache_bytes is None:
            raise PermissionError(f"vision_cache.json is not a readable regular file: {cache_path}")
        parse_err: Exception | None = None
        loaded_raw: Any = None
        try:
            loaded_raw = json.loads(raw_cache_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            parse_err = exc
        if parse_err is not None:
            corrupt_bak = _backup_corrupt_vision_cache_bytes(raw_cache_bytes, out_dir)
            print(f"[WARN] Corrupt vision_cache.json ({type(parse_err).__name__}) backed up to `{corrupt_bak}`; rebuilding cleanly.")
        elif isinstance(loaded_raw, dict):
            raw_cache = loaded_raw
        else:
            corrupt_bak = _backup_corrupt_vision_cache_bytes(raw_cache_bytes, out_dir)
            print(f"[WARN] Non-object vision_cache.json backed up to `{corrupt_bak}`; rebuilding cleanly.")
    cache: dict[str, dict[str, Any]] = {
        k: v for k, v in raw_cache.items() if _is_valid_vision_cache_entry(v, k)
    }

    owned_client = False
    if gemini_client is not None:
        client = gemini_client
    else:
        backend_norm = (vision_backend or os.environ.get("VISION_BACKEND") or "main_llm").strip().lower()
        if backend_norm == "main_llm":
            client = MainLLMVisionClient.from_env()
            owned_client = True
        elif backend_norm == "gemini":
            client = GeminiDecisionClient.from_env(usage_log_path=out_dir / "vision_usage_events.jsonl")
            owned_client = True
        else:
            raise ValueError(f"Unsupported vision_backend={backend_norm!r}; allowed: 'main_llm', 'gemini'")

    try:
        if hasattr(client, "set_usage_log_path"):
            try:
                client.set_usage_log_path(out_dir / "vision_usage_events.jsonl", confine_root=out_dir)
            except TypeError:
                client.set_usage_log_path(out_dir / "vision_usage_events.jsonl")

        # Inspect `read_chart_image` signature ONCE before making calls so internal TypeErrors NEVER double-call the client!
        import inspect

        supports_expected_sha = False
        try:
            sig = inspect.signature(client.read_chart_image)
            supports_expected_sha = (
                "expected_sha256" in sig.parameters
                or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
            )
        except (TypeError, ValueError):
            supports_expected_sha = False

        eff_vision_model = str(getattr(client, "vision_model", None) or getattr(client, "model", "unknown")).strip()
        eff_conc = max(1, int(concurrency or 1))
        pending_jobs: list[tuple[str, Path]] = []
        seen_pending_shas: set[str] = set()
        for resolved_key in sorted(parsed_docs.keys()):
            doc_data = parsed_docs[resolved_key]
            for pg in doc_data.get("pages", []):
                for ch in pg.get("charts", []):
                    img_sha = str(ch.get("image_sha256") or "")
                    raw_img = str(ch.get("image_path") or "")
                    if not img_sha or not raw_img:
                        continue
                    img_path = assert_not_frozen_heldout(Path(raw_img))
                    if not img_path.is_file():
                        continue
                    cached_entry = cache.get(img_sha)
                    if cached_entry is not None and str(cached_entry.get("model") or "").strip() == eff_vision_model:
                        if sha256_file(img_path) != img_sha:
                            raise PermissionError(f"Vision image SHA-256 mismatch for {img_path}: expected {img_sha}")
                        continue
                    if img_sha in seen_pending_shas:
                        continue
                    if max_crops is not None and len(pending_jobs) >= max_crops:
                        continue
                    seen_pending_shas.add(img_sha)
                    pending_jobs.append((img_sha, img_path))

        def _invoke_one(img_sha: str, img_path: Path) -> tuple[str, Path, Any]:
            if supports_expected_sha:
                reading = client.read_chart_image(img_path, expected_sha256=img_sha)
            else:
                if sha256_file(img_path) != img_sha:
                    raise PermissionError(f"Vision image SHA-256 mismatch for {img_path}: expected {img_sha}")
                reading = client.read_chart_image(img_path)
            return img_sha, img_path, reading

        processed = 0
        errors: list[dict[str, Any]] = []

        def _record_result(img_sha: str, img_path: Path, reading: Any) -> None:
            nonlocal processed
            processed += 1
            if isinstance(reading, dict) and reading.get("ok") is True:
                # Project strictly to allowlisted Stage-3A vision-cache keys (NEVER persist unexpected keys like `confidence`!)
                entry = {k: v for k, v in reading.items() if k in _VISION_CACHE_ALLOWED_KEYS}
                entry["image_sha256"] = str(entry.get("image_sha256") or img_sha)
                entry["model"] = eff_vision_model
                entry["cache_version"] = "v2"
                if _is_valid_vision_cache_entry(entry, img_sha):
                    cache[img_sha] = entry
                else:
                    errors.append({"image_sha256": img_sha, "image_path": str(img_path), "reading": entry})
            else:
                errors.append({
                    "image_sha256": img_sha,
                    "image_path": str(img_path),
                    "reading": reading,
                })
            ckpt_every = 100 if len(pending_jobs) >= 200 else (20 if eff_conc > 1 else 10)
            if processed % ckpt_every == 0 or processed == len(pending_jobs):
                _write_text_atomic(cache_path, json.dumps(cache, ensure_ascii=False, indent=2), confine_root=out_dir)
                if len(pending_jobs) >= 20:
                    print(f"[VISION_CACHE] {out_dir.name}: {processed}/{len(pending_jobs)} done (ok={len(cache)}, err={len(errors)})")

        if eff_conc == 1 or len(pending_jobs) <= 1:
            for img_sha, img_path in pending_jobs:
                r_sha, r_path, reading = _invoke_one(img_sha, img_path)
                _record_result(r_sha, r_path, reading)
        else:
            from concurrent.futures import ThreadPoolExecutor, as_completed

            if hasattr(client, "_ensure_chat_client"):
                client._ensure_chat_client()
            with ThreadPoolExecutor(max_workers=eff_conc) as pool:
                futs = [pool.submit(_invoke_one, s, p) for s, p in pending_jobs]
                for fut in as_completed(futs):
                    r_sha, r_path, reading = fut.result()
                    _record_result(r_sha, r_path, reading)

        _write_text_atomic(cache_path, json.dumps(cache, ensure_ascii=False, indent=2), confine_root=out_dir)
        if errors:
            err_payload = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in errors).encode("utf-8")
            _append_bytes_confined(errors_path, err_payload, confine_root=out_dir)
        ledger_path = out_dir / "vision_cache_billing.json"
        _write_text_atomic(ledger_path, json.dumps(client.vision_usage_summary(), ensure_ascii=False, indent=2), confine_root=out_dir)
        return cache_path
    finally:
        if owned_client and hasattr(client, "close"):
            client.close()


def verify_prepared_manifest(manifest_path: Path, *, require_doc_jobs: bool = False) -> dict[str, Any]:
    """Verify prepared benchmark manifest has non-empty required SHAs, matching file digests, and exact line counts."""
    import hashlib

    mp = assert_not_frozen_heldout(manifest_path)
    if not mp.is_file():
        return {"valid": False, "error": f"manifest_missing:{mp}"}
    try:
        m = json.loads(mp.read_text(encoding="utf-8"))
        if not isinstance(m, dict):
            return {"valid": False, "error": "manifest_not_object"}
        num_cases = int(m.get("num_cases", 0) or 0)
        if num_cases <= 0:
            return {"valid": False, "error": f"invalid_num_cases:{num_cases}"}
        num_jobs = int(m.get("num_doc_jobs", 0) or 0)
        if require_doc_jobs and num_jobs <= 0:
            return {"valid": False, "error": f"invalid_num_doc_jobs:{num_jobs}"}
        checks: list[tuple[str, str, int]] = [
            ("cases.jsonl", "cases_sha256", num_cases),
            ("golds.jsonl", "golds_sha256", num_cases),
        ]
        jobs_fp = assert_not_frozen_heldout(mp.parent / "doc_jobs.jsonl")
        if require_doc_jobs or num_jobs > 0:
            checks.append(("doc_jobs.jsonl", "doc_jobs_sha256", num_jobs))
        elif jobs_fp.is_file():
            j_raw = jobs_fp.read_bytes()
            j_lines = sum(1 for ln in j_raw.split(b"\n") if ln.strip())
            if j_lines > 0:
                return {"valid": False, "error": f"non_empty_doc_jobs_when_zero_declared:{j_lines}"}
            j_decl = str(m.get("doc_jobs_sha256") or "").strip()
            if j_decl and hashlib.sha256(j_raw).hexdigest() != j_decl:
                return {"valid": False, "error": "sha_mismatch:doc_jobs.jsonl"}
        details: dict[str, Any] = {}
        for fn, sk, exp_n in checks:
            fp = assert_not_frozen_heldout(mp.parent / fn)
            if not fp.is_file():
                return {"valid": False, "error": f"missing_file:{fn}"}
            decl = str(m.get(sk) or "").strip()
            if not decl:
                return {"valid": False, "error": f"missing_required_sha:{sk}"}
            raw = fp.read_bytes()
            actual = hashlib.sha256(raw).hexdigest()
            if actual != decl:
                return {"valid": False, "error": f"sha_mismatch:{fn}"}
            real_lines = sum(1 for ln in raw.split(b"\n") if ln.strip())
            if real_lines <= 0 or real_lines != exp_n:
                return {"valid": False, "error": f"line_count_mismatch:{fn}:actual={real_lines}:expected={exp_n}"}
            details[fn] = {"sha256": actual, "lines": real_lines}
        return {"valid": True, "manifest": str(mp), "files": details}
    except Exception as exc:
        return {"valid": False, "error": f"{type(exc).__name__}:{exc}"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare isolated multi-benchmark manifests for Decision Model evaluation")
    parser.add_argument("--out-root", default=str(DEFAULT_OUT_ROOT))
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_dab = sub.add_parser("dabstep_b2")
    p_dab.add_argument("--tasks", default=None)
    p_dab.add_argument("--limit", type=int, default=None)

    p_fb = sub.add_parser("financebench")
    p_fb.add_argument("--limit", type=int, default=None)
    p_fb.add_argument("--no-download-pdfs", action="store_true")
    p_fb.add_argument("--pdf-dir", default=None)
    p_fb.add_argument("--max-pdf-pages", type=int, default=250)
    p_fb.add_argument("--allow-partial", action="store_true")

    p_fm = sub.add_parser("finmmdocr")
    p_fm.add_argument("--num-cases", type=int, default=600)
    p_fm.add_argument("--num-doc-jobs", type=int, default=400)
    p_fm.add_argument("--assets-dir", default=None)
    p_fm.add_argument("--allow-partial", action="store_true")
    p_fm.add_argument("--seed", type=int, default=DEFAULT_SEED)

    p_df = sub.add_parser("docfinqa")
    p_df.add_argument("--num-cases", type=int, default=350)
    p_df.add_argument("--allow-partial", action="store_true")
    p_df.add_argument("--seed", type=int, default=DEFAULT_SEED)

    p_mm = sub.add_parser("mmlongbench_doc")
    p_mm.add_argument("--num-cases", type=int, default=250)
    p_mm.add_argument("--pdf-dir", required=True)
    p_mm.add_argument("--allow-partial", action="store_true")
    p_mm.add_argument("--seed", type=int, default=DEFAULT_SEED)

    p_cu = sub.add_parser("custom")
    p_cu.add_argument("--name", required=True)
    p_cu.add_argument("--input-jsonl", required=True)
    p_cu.add_argument("--golds-jsonl", default=None)

    p_vc = sub.add_parser("build_vision_cache")
    p_vc.add_argument("--manifest", required=True)
    p_vc.add_argument("--max-crops", type=int, default=None)
    p_vc.add_argument("--vision-backend", choices=["main_llm", "gemini"], default=None)
    p_vc.add_argument("--concurrency", type=int, default=1)

    p_vv = sub.add_parser("verify_vision_cache")
    p_vv.add_argument("--manifest", required=True)
    p_vv.add_argument("--expected-model", default=None)

    p_vm = sub.add_parser("verify_manifest")
    p_vm.add_argument("--manifest", required=True)
    p_vm.add_argument("--require-doc-jobs", action="store_true")

    args = parser.parse_args()
    out_root = Path(args.out_root)

    if args.cmd == "dabstep_b2":
        m = prepare_dabstep_b2(out_root, tasks_path=Path(args.tasks) if args.tasks else None, limit=args.limit)
    elif args.cmd == "financebench":
        m = prepare_financebench(
            out_root,
            limit=args.limit,
            download_pdfs=not args.no_download_pdfs,
            pdf_dir=Path(args.pdf_dir) if args.pdf_dir else None,
            max_pdf_pages=args.max_pdf_pages,
            allow_partial=args.allow_partial,
        )
    elif args.cmd == "finmmdocr":
        m = prepare_finmmdocr(
            out_root,
            num_cases=args.num_cases,
            num_doc_jobs=args.num_doc_jobs,
            assets_dir=Path(args.assets_dir) if args.assets_dir else None,
            allow_partial=args.allow_partial,
            seed=args.seed,
        )
    elif args.cmd == "docfinqa":
        m = prepare_docfinqa(out_root, num_cases=args.num_cases, allow_partial=args.allow_partial, seed=args.seed)
    elif args.cmd == "mmlongbench_doc":
        m = prepare_mmlongbench_doc(
            out_root,
            num_cases=args.num_cases,
            pdf_dir=Path(args.pdf_dir),
            allow_partial=args.allow_partial,
            seed=args.seed,
        )
    elif args.cmd == "custom":
        m = prepare_custom(
            out_root,
            name=args.name,
            input_jsonl=Path(args.input_jsonl),
            golds_jsonl=Path(args.golds_jsonl) if args.golds_jsonl else None,
        )
    elif args.cmd == "build_vision_cache":
        m = build_shared_vision_cache(
            Path(args.manifest),
            max_crops=args.max_crops,
            vision_backend=args.vision_backend,
            concurrency=args.concurrency,
        )
    elif args.cmd == "verify_vision_cache":
        stats = verify_vision_cache(Path(args.manifest), expected_model=args.expected_model)
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return 0 if stats["valid"] else 2
    elif args.cmd == "verify_manifest":
        stats = verify_prepared_manifest(Path(args.manifest), require_doc_jobs=bool(args.require_doc_jobs))
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return 0 if stats["valid"] else 2
    else:
        raise ValueError(f"Unknown subcommand: {args.cmd}")

    print(f"PREPARED: {m}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
