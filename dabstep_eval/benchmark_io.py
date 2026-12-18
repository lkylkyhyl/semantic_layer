"""Unified multi-benchmark I/O, isolated read-only workspaces, and deterministic scoring.

Supports:
- `dabstep_b2` (local DABstep Batch 2, 100 tasks, positive source allowlist + frozen heldout guard)
- `financebench` (150 open-source SEC filing PDFs)
- `finmmdocr` (FinMMDocR page images + OCR + shared offline chart cache)
- `docfinqa` (DocFinQA full-filing text/table contexts)
- `mmlongbench_doc` (MMLongBench-Doc long PDFs with 20.6% unanswerable subset)
- `custom_heterogeneous` (generic adapter for custom heterogeneous datasets)

Strict Isolation Guarantees:
1. `heldout_195_frozen` is hard-blocked at path resolution level AND DABstep uses a positive
   filename + SHA-256 allowlist (`AllowlistedDABstepWorkspace`), mounting ONLY declared inputs.
2. `Case` (runtime QA input) and `DocJob` (offline construction input) NEVER carry gold
   answers, reference programs, or ground-truth evidence page labels.
3. `DocJob` strictly forbids custom free-form `build_spec` (allowlisted template IDs only),
   recursively rejects any nested QA/gold keys, and `DocumentWorkspace(build_mode=True)` rejects
   `.jsonl` or QA-schema files.
4. `DocumentWorkspace.run_python` reuses the closure-isolated audit-hook sandbox from
   `dabstep_eval.sandbox`, mounting ONLY the case's verified allowed read-only artifacts.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation, Overflow, localcontext
from pathlib import Path
from typing import Any

from .sandbox import (
    CONTEXT_DIR,
    DEFAULT_TIMEOUT_S,
    DUCKDB_PATH,
    MAX_OUTPUT_CHARS,
    DABstepWorkspace,
    _AUDIT_BOOTSTRAP,
    _force_remove_tree,
    _truncate,
)
from .scorer import extract_final_answer, grade_prediction

ROOT = Path(__file__).resolve().parents[1]
FROZEN_HELDOUT_PATTERNS = ("heldout_195_frozen",)

# Positive allowlist & trusted SHA-256 pins for official DABstep Batch 2 inputs
DABSTEP_APPROVED_CONTEXT_FILES = frozenset({
    "payments.csv",
    "fees.json",
    "merchant_data.json",
    "merchant_category_codes.csv",
    "acquirer_countries.csv",
    "manual.md",
    "payments-readme.md",
})

DABSTEP_OFFICIAL_CONTEXT_SHA256: dict[str, str] = {
    "acquirer_countries.csv": "6744cf1962e4b5086342821e627f4557c32f06c3c58e8b0ff3b449dcc634f37f",
    "fees.json": "9a833666ae9be5a8e756dd1fe076c72e7c502d64161315ffa8fee9e5bf2599dc",
    "manual.md": "bb7f4ca6fdc759af1f480702b3a3b12e17e9293b0d38a1dbfbbc8ffc1e572d2c",
    "merchant_category_codes.csv": "83247d79f5ddcdd180e02f184b644f4912731942a2fc58d91f2a06b911d04b41",
    "merchant_data.json": "f158e834de27ee8407e99d9c32da690357981d2770958fd302a9bb79ced83581",
    "payments-readme.md": "8754b92d0b3127856ff72266ea482995d2a1f6a34d0a12732f7c26f527f2c4a5",
    "payments.csv": "5fbb26210a45427d7a6560cfab3a362a08e4067f27cd03695f211a51c47ffc25",
    "dabstep.duckdb": "41cc88370c2d0fef3c018e5232ca9c1ed9225b37924706b6ebe4608ffd4adad0",
}

DABSTEP_B2_OFFICIAL_TASKS_SHA256 = "f5d61f2ea00f94430f40ef5fd95544c05954c102f232b164ac3c2accd130750f"

DABSTEP_B2_APPROVED_TASK_IDS = frozenset({
    "10", "12", "1217", "1278", "1292", "1296", "1297", "1299", "1308", "1336",
    "1341", "1343", "1358", "1434", "1435", "1455", "1459", "1461", "1463", "1474",
    "1489", "1493", "1504", "1507", "1510", "1513", "1518", "1531", "1577", "1641",
    "1674", "1679", "1684", "1686", "1689", "1694", "17", "1706", "1721", "1728",
    "1729", "1734", "1739", "1744", "1745", "1746", "1747", "1752", "1771", "1784",
    "1791", "1818", "1837", "1840", "1857", "1862", "1892", "2229", "2385", "2419",
    "2477", "2482", "2496", "2506", "2521", "2527", "2532", "2536", "2544", "2551",
    "2554", "2556", "2558", "2571", "26", "2606", "2644", "2699", "2703", "2727",
    "2746", "2755", "2760", "2762", "2769", "31", "341", "4", "42", "47",
    "48", "51", "53", "59", "61", "623", "65", "67", "842", "9",
})

# Immutable allowlisted templates for Stage 3 offline rule-card construction
BUILD_SPEC_TEMPLATES: dict[str, str] = {
    "default_financial_v1": (
        "Extract verifiable, provenance-grounded rules covering units/scales, "
        "time periods/fiscal calendars, metric definitions, applicability scopes, "
        "null/wildcard policies, revisions, and conflicts."
    ),
    "financial_multimodal_v1": (
        "Extract verifiable, provenance-grounded financial rules, unit/scale definitions, "
        "metric formulas, fiscal period conventions, footnote caveats, and chart/table "
        "cross-references from this document."
    ),
    "sec_filing_v1": (
        "Extract verifiable, provenance-grounded SEC filing definitions, accounting conventions, "
        "unit scales, reporting periods, restatement notes, and table-text caveats."
    ),
    "long_document_v1": (
        "Extract verifiable, provenance-grounded definitions, units, scopes, exceptions, "
        "temporal validity, and cross-page references from this long document."
    ),
    "custom_v1": (
        "Extract verifiable, provenance-grounded domain rules, metric formulas, units, "
        "applicability scopes, exceptions, and conflicts."
    ),
}

_DOCJOB_FORBIDDEN_KEYS = frozenset({
    "question",
    "questions",
    "query",
    "gold",
    "answer",
    "answers",
    "ground_truth",
    "program",
    "reference_program",
    "python_solution",
    "evidence_pages",
    "gold_pages",
    "evidence",
    "justification",
    "case_id",
    "case_ids",
    "unanswerable",
})

_BUILD_DOC_ALLOWED_TOP_KEYS = frozenset({
    "source_id", "doc_id", "version", "sha256", "content_sha256",
    "parser_version", "max_pages_limit",
    "page_count", "pages", "pdf_download_missing", "missing_pdf",
})
_BUILD_PAGE_ALLOWED_KEYS = frozenset({"page", "text", "tables", "charts"})
_BUILD_TABLE_ALLOWED_KEYS = frozenset({"table_id", "rows", "markdown"})
_BUILD_CHART_ALLOWED_KEYS = frozenset({"region_id", "image_path", "image_sha256", "caption"})
_VISION_CACHE_ALLOWED_KEYS = frozenset({"ok", "reading", "interval", "notes", "image_sha256", "model", "cache_version"})

_CASE_FORBIDDEN_META_KEYS = frozenset({
    "gold",
    "answer",
    "answers",
    "ground_truth",
    "reference_program",
    "python_solution",
    "evidence_pages",
    "gold_pages",
    "justification",
})

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
    "in", "is", "it", "of", "on", "or", "that", "the", "this", "to", "was",
    "were", "what", "when", "where", "which", "who", "with",
}

_UNANSWERABLE_RE = re.compile(
    r"^\s*(?:not\s+answerable|unanswerable|cannot\s+be\s+determined|"
    r"insufficient\s+(?:information|evidence)|not\s+provided|n/?a|"
    r"not\s+applicable|无法回答|证据不足|无法确定)\s*\.?\s*$",
    flags=re.IGNORECASE,
)

_EXPLICIT_EMPTY_RE = re.compile(r"^\s*(?:<empty>|\[empty\]|empty_answer)\s*$", flags=re.IGNORECASE)

_YES_NO_SET = frozenset({"yes", "no", "true", "false"})

_CURRENCY_PREFIX_RE = r"(?:[\$€£¥]|usd|eur|gbp|rmb|cny)"
_UNIT_RE = r"(?:%|percentage\s+points?|percent|percentage|pct\s+pts?|pp|百分点|bps|basis\s+points?|k|thousand|m|mn|mm|million|b|bn|billion|t|trillion|万|亿|times|x)"

_SCALED_NUM_RE = re.compile(
    rf"^\s*(?P<outer_open>\()?\s*"
    rf"(?P<sign1>[-+])?\s*"
    rf"(?P<curr1>{_CURRENCY_PREFIX_RE})?\s*"
    rf"(?P<sign2>[-+])?\s*"
    rf"(?P<inner_open>\()?\s*"
    rf"(?P<num>(?:\d{{1,3}}(?:,\d{{3}})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE](?P<exp>[-+]?\d+))?"
    rf"\s*(?P<inner_close>\))?\s*"
    rf"(?P<unit>{_UNIT_RE})?\s*"
    rf"(?P<curr2>usd|eur|gbp|rmb|cny)?\s*"
    rf"(?P<outer_close>\))?\s*$",
    flags=re.IGNORECASE,
)

_CURRENCY_CANON = {
    "$": "USD",
    "usd": "USD",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
    "¥": "CNY",
    "rmb": "CNY",
    "cny": "CNY",
}

_UNIT_MULTIPLIERS: dict[str, Decimal] = {
    "": Decimal("1"),
    "k": Decimal("1e3"),
    "thousand": Decimal("1e3"),
    "万": Decimal("1e4"),
    "m": Decimal("1e6"),
    "mn": Decimal("1e6"),
    "mm": Decimal("1e6"),
    "million": Decimal("1e6"),
    "亿": Decimal("1e8"),
    "b": Decimal("1e9"),
    "bn": Decimal("1e9"),
    "billion": Decimal("1e9"),
    "t": Decimal("1e12"),
    "trillion": Decimal("1e12"),
}

_MAX_ABS_EXP = 30

_NON_OK_EMPTY_GUARD_STATUSES = {
    "llm_error",
    "worker_error",
    "score_error",
    "hit_turn_limit_llm_error",
    "hit_turn_limit_invalid",
    "timeout",
    "error",
}

# Bounded thread-safe read-only document cache keyed by (resolved_path, sha256, build_mode)
_DOC_CACHE_LOCK = threading.Lock()
_DOC_CACHE_MAX = 512
_DOC_CACHE: OrderedDict[tuple[str, str, bool], tuple[dict[str, Any], list[dict[str, Any]]]] = OrderedDict()
_FILE_SHA_CACHE: dict[tuple[str, int, int], str] = {}


def clear_document_cache() -> None:
    """Clear read-only parsed document and stat-SHA caches (useful in tests)."""
    with _DOC_CACHE_LOCK:
        _DOC_CACHE.clear()
        _FILE_SHA_CACHE.clear()


def _cached_sha256_file(path: Path) -> str:
    st = path.stat()
    key = (str(path.resolve()), int(st.st_size), int(st.st_mtime_ns))
    with _DOC_CACHE_LOCK:
        hit = _FILE_SHA_CACHE.get(key)
        if hit is not None:
            return hit
    digest = sha256_file(path)
    with _DOC_CACHE_LOCK:
        if len(_FILE_SHA_CACHE) > 2048:
            _FILE_SHA_CACHE.clear()
        _FILE_SHA_CACHE[key] = digest
    return digest


# ---------------------------------------------------------------------------
# Guard & Hashing Helpers
# ---------------------------------------------------------------------------


def assert_not_frozen_heldout(path: Path | str) -> Path:
    """Hard-block any attempt to open, mount, or inspect the permanently frozen 195-task set."""
    p = Path(path)
    raw_str = str(p).replace("\\", "/").lower()
    resolved_str = str(p.resolve()).replace("\\", "/").lower()
    for pat in FROZEN_HELDOUT_PATTERNS:
        if pat in raw_str or pat in resolved_str:
            raise PermissionError(
                f"Access denied: `{path}` matches permanently frozen heldout pattern `{pat}`. "
                "Never open, mount, or inspect heldout_195_frozen.jsonl during development."
            )
    return p


def _assert_no_forbidden_keys_recursive(obj: Any, forbidden: frozenset[str], *, context: str) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).strip().lower()
            if kl in forbidden and v not in (None, "", [], {}):
                raise ValueError(f"Leakage guard triggered ({context}): forbidden key `{k}` detected.")
            _assert_no_forbidden_keys_recursive(v, forbidden, context=context)
    elif isinstance(obj, list):
        for item in obj:
            _assert_no_forbidden_keys_recursive(item, forbidden, context=context)


def sha256_file(path: Path) -> str:
    p = assert_not_frozen_heldout(path)
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _tokenize(text: str) -> list[str]:
    toks = re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fff]", (text or "").lower())
    return [t for t in toks if t not in _STOPWORDS and (len(t) > 1 or t.isdigit() or "\u4e00" <= t <= "\u9fff")]


# ---------------------------------------------------------------------------
# Standardized Data Records (Strict Build / Eval Separation)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SourceRef:
    """Immutable reference to an observable source file/page/region."""

    source_id: str
    kind: str  # "pdf_parsed" | "ocr_pages" | "text_table" | "csv" | "json" | "markdown" | "duckdb" | "image"
    path: str
    sha256: str
    version: str = "v1"
    page_count: int = 0
    size_bytes: int = 0
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "SourceRef":
        return cls(
            source_id=str(d["source_id"]),
            kind=str(d.get("kind", "text_table")),
            path=str(d["path"]),
            sha256=str(d.get("sha256", "")),
            version=str(d.get("version", "v1")),
            page_count=int(d.get("page_count", 0) or 0),
            size_bytes=int(d.get("size_bytes", 0) or 0),
            meta=dict(d.get("meta") or {}),
        )


@dataclass(frozen=True)
class Case:
    """Runtime QA input. NEVER contains gold answer, reference program, or gold evidence pages."""

    case_id: str
    benchmark: str
    question: str
    guidelines: str
    allowed_sources: list[SourceRef]
    doc_id: str = ""
    modality_bucket: str = "unknown"
    family: str = "unknown"
    level: str = "unknown"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["allowed_sources"] = [s.to_dict() for s in self.allowed_sources]
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Case":
        clean_meta = {k: v for k, v in dict(d.get("metadata") or {}).items() if str(k).lower() not in _CASE_FORBIDDEN_META_KEYS}
        return cls(
            case_id=str(d["case_id"]),
            benchmark=str(d["benchmark"]),
            question=str(d["question"]),
            guidelines=str(d.get("guidelines", "")),
            allowed_sources=[SourceRef.from_dict(s) for s in d.get("allowed_sources", [])],
            doc_id=str(d.get("doc_id", "")),
            modality_bucket=str(d.get("modality_bucket", "unknown")),
            family=str(d.get("family", "unknown")),
            level=str(d.get("level", "unknown")),
            metadata=clean_meta,
        )


@dataclass(frozen=True)
class GoldRecord:
    """Isolated scoring record loaded ONLY by the evaluator/scorer process."""

    case_id: str
    benchmark: str
    gold: str
    guidelines: str = ""
    answer_type: str | None = None
    unanswerable: bool = False
    evidence_pages: list[Any] = field(default_factory=list)
    reference_program: str | None = None
    modality_bucket: str = "unknown"
    cluster_id: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "GoldRecord":
        unans = bool(d.get("unanswerable", False))
        if "gold" not in d and not unans:
            raise ValueError(f"GoldRecord for case_id={d.get('case_id')!r} missing required `gold` field.")
        return cls(
            case_id=str(d["case_id"]),
            benchmark=str(d["benchmark"]),
            gold="" if d.get("gold") is None else str(d["gold"]),
            guidelines=str(d.get("guidelines", "")),
            answer_type=d.get("answer_type"),
            unanswerable=unans,
            evidence_pages=list(d.get("evidence_pages") or []),
            reference_program=d.get("reference_program"),
            modality_bucket=str(d.get("modality_bucket", "unknown")),
            cluster_id=str(d.get("cluster_id", "")),
            extra=dict(d.get("extra") or {}),
        )


@dataclass(frozen=True)
class DocJob:
    """Offline document-level ontology/rule-card construction job.

    STRICTLY isolated from QA:
    - Carries NO question text, NO gold answers, NO gold evidence pages, NO reference programs
      anywhere (checked recursively across all nested dicts/lists).
    - Uses ONLY allowlisted `build_spec_id` templates (custom free-form `build_spec` is rejected).
    """

    doc_id: str
    benchmark: str
    sources: list[SourceRef]
    build_spec_id: str = "default_financial_v1"
    build_spec: str = ""
    cluster_id: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.build_spec_id not in BUILD_SPEC_TEMPLATES:
            raise ValueError(
                f"Leakage guard triggered: unknown build_spec_id={self.build_spec_id!r}. "
                f"Allowed: {sorted(BUILD_SPEC_TEMPLATES.keys())}"
            )
        canonical = BUILD_SPEC_TEMPLATES[self.build_spec_id]
        if self.build_spec and self.build_spec != canonical:
            raise ValueError("Leakage guard triggered: custom free-form build_spec is forbidden in DocJob.")
        object.__setattr__(self, "build_spec", canonical)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["sources"] = [s.to_dict() for s in self.sources]
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "DocJob":
        _assert_no_forbidden_keys_recursive(d, _DOCJOB_FORBIDDEN_KEYS, context="DocJob")
        spec_id = d.get("build_spec_id")
        raw_spec = d.get("build_spec")
        if not spec_id:
            if raw_spec:
                matched = [k for k, v in BUILD_SPEC_TEMPLATES.items() if v == str(raw_spec)]
                if not matched:
                    raise ValueError("Leakage guard triggered: custom free-form build_spec is forbidden in DocJob.")
                spec_id = matched[0]
            else:
                spec_id = "default_financial_v1"
        spec_id = str(spec_id)
        if spec_id not in BUILD_SPEC_TEMPLATES:
            raise ValueError(f"Leakage guard triggered: unknown build_spec_id={spec_id!r}.")
        canonical = BUILD_SPEC_TEMPLATES[spec_id]
        if raw_spec and str(raw_spec) != canonical:
            raise ValueError("Leakage guard triggered: build_spec does not match immutable template.")
        return cls(
            doc_id=str(d["doc_id"]),
            benchmark=str(d["benchmark"]),
            sources=[SourceRef.from_dict(s) for s in d.get("sources", [])],
            build_spec_id=spec_id,
            build_spec=canonical,
            cluster_id=str(d.get("cluster_id", "")),
            metadata=dict(d.get("metadata") or {}),
        )


# ---------------------------------------------------------------------------
# Manifest Loaders (Strict Uniqueness & Guard Enforcement)
# ---------------------------------------------------------------------------


def load_cases(path: Path | str, limit: int | None = None) -> list[Case]:
    p = assert_not_frozen_heldout(path)
    out: list[Case] = []
    seen: set[str] = set()
    with open(p, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            c = Case.from_dict(json.loads(line))
            if c.case_id in seen:
                raise ValueError(f"Duplicate case_id {c.case_id!r} in {p}")
            seen.add(c.case_id)
            out.append(c)
            if limit is not None and len(out) >= limit:
                break
    return out


def load_golds(path: Path | str) -> dict[str, GoldRecord]:
    p = assert_not_frozen_heldout(path)
    out: dict[str, GoldRecord] = {}
    with open(p, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            rec = GoldRecord.from_dict(json.loads(line))
            if rec.case_id in out:
                raise ValueError(f"Duplicate case_id {rec.case_id!r} in {p}")
            out[rec.case_id] = rec
    return out


def load_doc_jobs(path: Path | str, limit: int | None = None) -> list[DocJob]:
    p = assert_not_frozen_heldout(path)
    out: list[DocJob] = []
    seen: set[str] = set()
    with open(p, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            job = DocJob.from_dict(json.loads(line))
            if job.doc_id in seen:
                raise ValueError(f"Duplicate doc_id {job.doc_id!r} in {p}")
            seen.add(job.doc_id)
            out.append(job)
            if limit is not None and len(out) >= limit:
                break
    return out


def is_dabstep_benchmark(name: str) -> bool:
    """Unified routing & trust predicate for all DABstep benchmark identifiers."""
    return str(name or "").strip().lower().startswith("dabstep")


def load_dabstep_batch2_direct(
    tasks_path: Path | str | None = None,
    context_dir: Path = CONTEXT_DIR,
    duckdb_path: Path = DUCKDB_PATH,
    limit: int | None = None,
    *,
    require_approved_b2: bool = True,
) -> tuple[list[Case], dict[str, GoldRecord]]:
    """Load local DABstep Batch 2 with content-level approved-ID & SHA-256 trust enforcement."""
    default_b2 = ROOT / "data" / "dabstep" / "tasks" / "stratified_100_batch2_diverse.jsonl"
    p = assert_not_frozen_heldout(tasks_path or default_b2)
    cdir = assert_not_frozen_heldout(context_dir)
    ddb = assert_not_frozen_heldout(duckdb_path)

    raw_tasks = p.read_bytes()
    if require_approved_b2:
        actual_tasks_sha = hashlib.sha256(raw_tasks).hexdigest()
        if actual_tasks_sha != DABSTEP_B2_OFFICIAL_TASKS_SHA256:
            raise PermissionError(
                f"DABstep Batch 2 task file SHA-256 mismatch (`{p}`): expected {DABSTEP_B2_OFFICIAL_TASKS_SHA256}, got {actual_tasks_sha}"
            )

    using_default_ctx = cdir.resolve() == CONTEXT_DIR.resolve()
    sources: list[SourceRef] = []
    for child in sorted(cdir.iterdir(), key=lambda x: x.name):
        assert_not_frozen_heldout(child)
        if child.is_symlink():
            continue
        if not child.is_file():
            continue
        if child.name not in DABSTEP_APPROVED_CONTEXT_FILES:
            continue
        f_sha = sha256_file(child)
        if require_approved_b2:
            expected_sha = DABSTEP_OFFICIAL_CONTEXT_SHA256.get(child.name)
            if expected_sha is None or f_sha != expected_sha:
                raise PermissionError(
                    f"DABstep context file tampered ({child.name}): expected {expected_sha}, got {f_sha}"
                )
        ext = child.suffix.lower()
        kind = {".csv": "csv", ".json": "json", ".md": "markdown"}.get(ext, "text_table")
        sources.append(
            SourceRef(
                source_id=child.name,
                kind=kind,
                path=str(child.resolve()),
                sha256=f_sha,
                version="dabstep_v1",
                size_bytes=child.stat().st_size,
            )
        )
    if require_approved_b2:
        found_names = {s.source_id for s in sources}
        if found_names != DABSTEP_APPROVED_CONTEXT_FILES:
            raise PermissionError(
                f"DABstep official context file set mismatch in `{cdir}`: missing={sorted(DABSTEP_APPROVED_CONTEXT_FILES - found_names)}"
            )
    if ddb.is_file() and not ddb.is_symlink():
        db_sha = sha256_file(ddb)
        if require_approved_b2:
            if db_sha != DABSTEP_OFFICIAL_CONTEXT_SHA256["dabstep.duckdb"]:
                raise PermissionError("DABstep DuckDB SHA-256 mismatch against pinned trusted digest.")
        sources.append(
            SourceRef(
                source_id=ddb.name,
                kind="duckdb",
                path=str(ddb.resolve()),
                sha256=db_sha,
                version="dabstep_v1",
                size_bytes=ddb.stat().st_size,
            )
        )
    elif require_approved_b2:
        raise PermissionError(
            f"Required official DABstep DuckDB missing or symlinked: `{ddb}`."
        )
    if require_approved_b2:
        all_found = {s.source_id for s in sources}
        expected_all = set(DABSTEP_OFFICIAL_CONTEXT_SHA256.keys())
        if all_found != expected_all:
            raise PermissionError(
                f"DABstep official full source set mismatch: missing={sorted(expected_all - all_found)}"
            )

    cases: list[Case] = []
    golds: dict[str, GoldRecord] = {}
    seen_ids: set[str] = set()
    for raw_line in raw_tasks.split(b"\n"):
        if not raw_line.strip():
            continue
        raw = json.loads(raw_line.rstrip(b"\r").decode("utf-8"))
        cid = str(raw["task_id"])
        if require_approved_b2 and cid not in DABSTEP_B2_APPROVED_TASK_IDS:
            raise PermissionError(
                f"Content-level heldout guard: task_id={cid!r} in `{p}` is NOT in the 100 approved DABstep Batch 2 IDs."
            )
        if cid in seen_ids:
            raise ValueError(f"Duplicate task_id {cid!r} in {p}")
        seen_ids.add(cid)
        fam = str(raw.get("family", f"{raw.get('level', 'unk')}::unknown"))
        lvl = str(raw.get("level", "unknown"))
        cases.append(
            Case(
                case_id=cid,
                benchmark="dabstep_b2",
                question=str(raw["question"]),
                guidelines=str(raw.get("guidelines", "")),
                allowed_sources=sources,
                doc_id="dabstep_lake_v1",
                modality_bucket="relational_rules",
                family=fam,
                level=lvl,
                metadata={"context_dir": str(cdir.resolve()), "duckdb_path": str(ddb.resolve())},
            )
        )
        gold_val = raw.get("gold", raw.get("answer", ""))
        golds[cid] = GoldRecord(
            case_id=cid,
            benchmark="dabstep_b2",
            gold="" if gold_val is None else str(gold_val),
            guidelines=str(raw.get("guidelines", "")),
            modality_bucket="relational_rules",
            cluster_id=fam,
        )
        if limit is not None and len(cases) >= limit:
            break
    return cases, golds


# ---------------------------------------------------------------------------
# Positive-Allowlist DABstep Workspace Wrapper
# ---------------------------------------------------------------------------


class AllowlistedDABstepWorkspace(DABstepWorkspace):
    """DABstepWorkspace restricted strictly to declared & SHA-verified `Case.allowed_sources`.

    Requires non-empty SHA-256 on every source and verifies copied/read bytes against the
    exact declared SHA-256 (eliminates TOCTOU swap between check and mount).
    """

    def __init__(
        self,
        *,
        allowed_sources: list[SourceRef],
        context_dir: Path = CONTEXT_DIR,
        duckdb_path: Path = DUCKDB_PATH,
        require_official_pins: bool = True,
    ) -> None:
        cdir = assert_not_frozen_heldout(context_dir)
        ddb = assert_not_frozen_heldout(duckdb_path)
        super().__init__(context_dir=cdir, duckdb_path=ddb)
        self._allowed_files: dict[str, Path] = {}
        self._allowed_shas: dict[str, str] = {}
        self._allowed_duckdb: Path | None = None
        self._allowed_duckdb_sha: str = ""

        if not allowed_sources:
            raise PermissionError("AllowlistedDABstepWorkspace requires explicit non-empty allowed_sources.")

        for s in allowed_sources:
            p = assert_not_frozen_heldout(s.path)
            if p.is_symlink():
                raise PermissionError(f"Symlink source refused in DABstep workspace: {p}")
            if not p.is_file():
                raise FileNotFoundError(f"Declared DABstep source missing: {p}")
            if not s.sha256:
                raise PermissionError(f"Missing required SHA-256 for DABstep source {s.source_id!r}")
            actual = sha256_file(p)
            if actual != s.sha256:
                raise PermissionError(
                    f"SHA-256 mismatch for DABstep source {s.source_id!r}: expected {s.sha256}, got {actual}"
                )
            if require_official_pins:
                pinned = DABSTEP_OFFICIAL_CONTEXT_SHA256.get(s.source_id)
                if pinned is None or actual != pinned:
                    raise PermissionError(
                        f"DABstep source {s.source_id!r} failed official Batch 2 pin verification "
                        f"(expected={pinned}, got={actual})."
                    )
            if s.kind == "duckdb" or p.suffix.lower() == ".duckdb":
                self._allowed_duckdb = p.resolve()
                self._allowed_duckdb_sha = s.sha256
            else:
                if p.name not in DABSTEP_APPROVED_CONTEXT_FILES or s.source_id not in DABSTEP_APPROVED_CONTEXT_FILES:
                    raise PermissionError(f"Unapproved DABstep context file refused: {s.source_id!r} ({p.name})")
                self._allowed_files[s.source_id] = p.resolve()
                self._allowed_shas[s.source_id] = s.sha256
        if require_official_pins:
            if set(self._allowed_files.keys()) != DABSTEP_APPROVED_CONTEXT_FILES:
                raise PermissionError(
                    f"DABstep official context file set incomplete: missing={sorted(DABSTEP_APPROVED_CONTEXT_FILES - set(self._allowed_files.keys()))}"
                )
            if self._allowed_duckdb is None or self._allowed_duckdb_sha != DABSTEP_OFFICIAL_CONTEXT_SHA256["dabstep.duckdb"]:
                raise PermissionError(
                    "DABstep official workspace requires verified `dabstep.duckdb` in Case.allowed_sources."
                )

    def list_files(self) -> list[dict[str, Any]]:
        return [
            {"name": name, "size_bytes": path.stat().st_size}
            for name, path in sorted(self._allowed_files.items())
        ]

    def read_file(self, filename: str, start_line: int = 1, end_line: int = 200) -> str:
        name = Path(filename).name
        target = self._allowed_files.get(name)
        if target is None or not target.is_file():
            return f"ERROR: File not found: {filename}. Available: {sorted(self._allowed_files.keys())}"
        raw_bytes = target.read_bytes()
        actual_sha = hashlib.sha256(raw_bytes).hexdigest()
        if actual_sha != self._allowed_shas[name]:
            raise PermissionError(f"TOCTOU SHA-256 mismatch on read_file({name!r})")
        start_line = max(1, int(start_line))
        end_line = max(start_line, min(start_line + 300, int(end_line)))
        all_lines = raw_bytes.decode("utf-8", errors="replace").splitlines()
        total = len(all_lines)
        lines = [
            f"{idx}: {all_lines[idx - 1]}"
            for idx in range(start_line, min(end_line, total) + 1)
        ]
        header = f"[{name} lines {start_line}-{min(end_line, total)} of {total}]\n"
        return _truncate(header + "\n".join(lines))

    def run_sql(self, sql: str, max_rows: int = 100) -> str:
        """Open DuckDB strictly from a verified read-only copied snapshot (zero TOCTOU)."""
        if self._allowed_duckdb is None:
            return "SQL_ERROR: DuckDB source is not declared in Case.allowed_sources."
        tmp_dir = Path(tempfile.mkdtemp(prefix="dabstep_sql_iso_"))
        prev_db = self.duckdb_path
        try:
            iso_db = tmp_dir / "dabstep.duckdb"
            shutil.copy2(self._allowed_duckdb, iso_db)
            if sha256_file(iso_db) != self._allowed_duckdb_sha:
                raise PermissionError("TOCTOU SHA-256 mismatch on mounted DuckDB snapshot.")
            try:
                os.chmod(iso_db, stat.S_IREAD)
            except OSError:
                pass
            self.duckdb_path = iso_db
            return super().run_sql(sql, max_rows=max_rows)
        finally:
            self.duckdb_path = prev_db
            _force_remove_tree(tmp_dir)

    def run_python(self, code: str, timeout_s: int = DEFAULT_TIMEOUT_S) -> dict[str, Any]:
        code_clean = (code or "").strip()
        if code_clean.startswith("```"):
            lines = code_clean.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            code_clean = "\n".join(lines)

        tmp_dir = Path(tempfile.mkdtemp(prefix="dabstep_py_iso_"))
        try:
            iso_data = tmp_dir / "data"
            iso_data.mkdir(parents=True, exist_ok=True)
            for name, src in sorted(self._allowed_files.items()):
                dst = iso_data / name
                shutil.copy2(src, dst)
                # Verify the EXACT mounted copy matches the declared SHA-256 (zero TOCTOU!)
                if sha256_file(dst) != self._allowed_shas[name]:
                    raise PermissionError(f"Mounted DABstep copy SHA-256 mismatch for {name!r}")
                try:
                    os.chmod(dst, stat.S_IREAD)
                except OSError:
                    pass

            iso_db = tmp_dir / "dabstep.duckdb"
            if self._allowed_duckdb is not None and self._allowed_duckdb.is_file():
                shutil.copy2(self._allowed_duckdb, iso_db)
                if sha256_file(iso_db) != self._allowed_duckdb_sha:
                    raise PermissionError("Mounted DABstep DuckDB copy SHA-256 mismatch")
                try:
                    os.chmod(iso_db, stat.S_IREAD)
                except OSError:
                    pass

            script_path = tmp_dir / "run_task.py"
            script_path.write_text(code_clean, encoding="utf-8")
            bootstrap_path = tmp_dir / "_sandbox_bootstrap.py"
            bootstrap_path.write_text(_AUDIT_BOOTSTRAP, encoding="utf-8")

            keep_keys = (
                "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC",
                "CONDA_PREFIX", "VIRTUAL_ENV", "LD_LIBRARY_PATH",
            )
            env = {k: os.environ[k] for k in keep_keys if k in os.environ}
            env["TEMP"] = str(tmp_dir)
            env["TMP"] = str(tmp_dir)
            env["PYTHONIOENCODING"] = "utf-8"
            env["DABSTEP_CONTEXT_DIR"] = str(iso_data)
            env["DABSTEP_DUCKDB_PATH"] = str(iso_db)
            env["_DABSTEP_ISO_ROOT"] = str(tmp_dir)
            env["_DABSTEP_SCRIPT_PATH"] = str(script_path)
            blocked = {str(self._project_root), str(self.context_dir.parent), str(self.context_dir)}
            for src in self._allowed_files.values():
                blocked.add(str(src.parent))
            if self._allowed_duckdb is not None:
                blocked.add(str(self._allowed_duckdb.parent))
            env["_DABSTEP_BLOCKED_ROOTS"] = os.pathsep.join(sorted(blocked))

            proc = subprocess.run(
                [sys.executable, "-I", str(bootstrap_path)],
                cwd=str(tmp_dir),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
            )
            return {
                "returncode": proc.returncode,
                "stdout": _truncate(proc.stdout or ""),
                "stderr": _truncate(proc.stderr or ""),
                "timed_out": False,
            }
        except subprocess.TimeoutExpired:
            return {"returncode": -1, "stdout": "", "stderr": f"TIMEOUT after {timeout_s}s", "timed_out": True}
        finally:
            _force_remove_tree(tmp_dir)


# ---------------------------------------------------------------------------
# Heterogeneous Document Workspace (PDF / Pages / Tables / Charts + Sandbox)
# ---------------------------------------------------------------------------


def _validate_parsed_doc_schema(data: Any, *, source_id: str, build_mode: bool) -> dict[str, Any]:
    if not isinstance(data, dict) or not isinstance(data.get("pages"), list):
        raise ValueError(f"Invalid parsed document JSON schema for {source_id!r}: expected dict with `pages` list.")
    if data.get("pdf_download_missing") is True or data.get("missing_pdf") is True:
        raise ValueError(f"Source {source_id!r} is a missing-PDF placeholder and cannot enter evaluation/build.")
    if build_mode:
        _assert_no_forbidden_keys_recursive(data, _DOCJOB_FORBIDDEN_KEYS, context=f"BuildSource:{source_id}")
        extra_top = set(data.keys()) - _BUILD_DOC_ALLOWED_TOP_KEYS
        if extra_top:
            raise ValueError(f"Build isolation violation in {source_id!r}: unexpected top-level keys {sorted(extra_top)}")
    for pg in data["pages"]:
        if not isinstance(pg, dict) or "page" not in pg:
            raise ValueError(f"Malformed page entry in {source_id!r}.")
        pg_num = pg["page"]
        if not isinstance(pg_num, int) or isinstance(pg_num, bool) or pg_num < 1:
            raise ValueError(f"Invalid page number {pg_num!r} in {source_id!r}.")
        if build_mode:
            extra_pg = set(pg.keys()) - _BUILD_PAGE_ALLOWED_KEYS
            if extra_pg:
                raise ValueError(f"Build isolation violation in {source_id!r} page {pg_num}: unexpected keys {sorted(extra_pg)}")
            txt = pg.get("text", "")
            if txt is not None and not isinstance(txt, str):
                raise ValueError(f"Build isolation violation in {source_id!r} page {pg_num}: `text` must be str.")
            for tbl in pg.get("tables") or []:
                if not isinstance(tbl, dict) or (set(tbl.keys()) - _BUILD_TABLE_ALLOWED_KEYS):
                    raise ValueError(f"Build isolation violation in {source_id!r} page {pg_num}: malformed table object.")
                if tbl.get("table_id") is not None and not isinstance(tbl.get("table_id"), str):
                    raise ValueError(f"Build isolation violation in {source_id!r} page {pg_num}: table_id must be str.")
                if tbl.get("markdown") is not None and not isinstance(tbl.get("markdown"), str):
                    raise ValueError(f"Build isolation violation in {source_id!r} page {pg_num}: table markdown must be str.")
                rows = tbl.get("rows")
                if rows is not None:
                    if not isinstance(rows, list):
                        raise ValueError(f"Build isolation violation in {source_id!r} page {pg_num}: table rows must be list.")
                    for row in rows:
                        if not isinstance(row, list):
                            raise ValueError(f"Build isolation violation in {source_id!r} page {pg_num}: table row must be list.")
                        for cell in row:
                            if cell is not None and not isinstance(cell, (str, int, float, bool)):
                                raise ValueError(
                                    f"Build isolation violation in {source_id!r} page {pg_num}: table cell must be scalar, got {type(cell).__name__}."
                                )
            for ch in pg.get("charts") or []:
                if not isinstance(ch, dict) or (set(ch.keys()) - _BUILD_CHART_ALLOWED_KEYS):
                    raise ValueError(f"Build isolation violation in {source_id!r} page {pg_num}: malformed chart object.")
                for ck in ("region_id", "image_path", "image_sha256", "caption"):
                    if ch.get(ck) is not None and not isinstance(ch.get(ck), str):
                        raise ValueError(f"Build isolation violation in {source_id!r} page {pg_num}: chart `{ck}` must be str.")
    return data


def _is_finite_json_number(v: Any) -> bool:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return False
    try:
        return math.isfinite(float(v))
    except (OverflowError, ValueError, TypeError):
        return False


def is_valid_vision_cache_entry(
    entry: Any,
    expected_sha: str,
    *,
    require_nonempty_reading: bool = True,
) -> bool:
    """Canonical vision-cache entry validator shared by cache builder, verifier, AND Stage 3A `DocumentWorkspace`."""
    if not isinstance(entry, dict) or entry.get("ok") is not True:
        return False
    if set(entry.keys()) - _VISION_CACHE_ALLOWED_KEYS:
        return False
    try:
        _assert_no_forbidden_keys_recursive(entry, _DOCJOB_FORBIDDEN_KEYS, context=f"VisionCache:{expected_sha}")
    except ValueError:
        return False
    if str(entry.get("image_sha256") or "") != str(expected_sha):
        return False
    reading = entry.get("reading")
    notes = entry.get("notes")
    if not isinstance(reading, str) or (require_nonempty_reading and not reading.strip()) or not isinstance(notes, str):
        return False
    for opt_k in ("model", "cache_version"):
        if opt_k in entry and entry[opt_k] is not None and not isinstance(entry[opt_k], str):
            return False
    iv = entry.get("interval")
    if iv is not None:
        if not isinstance(iv, list) or not all(_is_finite_json_number(x) for x in iv):
            return False
    return True


def _validate_vision_cache(vision_cache: dict[str, dict[str, Any]] | None, *, build_mode: bool) -> dict[str, dict[str, Any]]:
    if not vision_cache:
        return {}
    clean: dict[str, dict[str, Any]] = {}
    for img_sha, entry in vision_cache.items():
        if not isinstance(entry, dict):
            continue
        if build_mode:
            extra_k = set(entry.keys()) - _VISION_CACHE_ALLOWED_KEYS
            if extra_k:
                raise ValueError(f"Build isolation violation in vision_cache[{img_sha!r}]: unexpected keys {sorted(extra_k)}")
            _assert_no_forbidden_keys_recursive(entry, _DOCJOB_FORBIDDEN_KEYS, context=f"VisionCache:{img_sha}")
            if str(entry.get("image_sha256") or "") != str(img_sha):
                raise ValueError(f"Build isolation violation in vision_cache[{img_sha!r}]: missing or mismatched `image_sha256` binding.")
        elif entry.get("image_sha256") and str(entry["image_sha256"]) != str(img_sha):
            raise ValueError(f"Vision cache SHA mismatch: key={img_sha!r} != entry={entry['image_sha256']!r}")
        if "ok" in entry and not isinstance(entry["ok"], bool):
            raise ValueError(f"Invalid vision_cache `ok` type for {img_sha!r}")
        if entry.get("reading") is not None and not isinstance(entry.get("reading"), str):
            raise ValueError(f"Invalid vision_cache reading type for {img_sha!r}")
        if entry.get("notes") is not None and not isinstance(entry.get("notes"), str):
            raise ValueError(f"Invalid vision_cache notes type for {img_sha!r}")
        for opt_k in ("model", "cache_version"):
            if entry.get(opt_k) is not None and not isinstance(entry.get(opt_k), str):
                raise ValueError(f"Invalid vision_cache `{opt_k}` type for {img_sha!r}")
        iv = entry.get("interval")
        if iv is not None:
            if not isinstance(iv, list) or not all(_is_finite_json_number(x) for x in iv):
                raise ValueError(f"Invalid vision_cache interval for {img_sha!r}: must be finite numeric list or null.")
        clean[str(img_sha)] = entry
    return clean


def _load_cached_doc_base(
    path: Path,
    *,
    source_id: str,
    expected_sha: str,
    version: str,
    build_mode: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    p = assert_not_frozen_heldout(path)
    if p.is_symlink():
        raise PermissionError(f"Symlink document source refused: {p}")
    if not p.is_file():
        raise FileNotFoundError(f"Document source missing: {p}")
    if p.suffix.lower() == ".jsonl":
        raise ValueError(f"Refusing `.jsonl` QA/manifest file as document source: {p.name}")
    if build_mode and not expected_sha:
        raise PermissionError(f"Build isolation violation: missing required SHA-256 on source {source_id!r}")

    # Fast cache check using stat-validated SHA for unchanged read-only files
    stat_sha = _cached_sha256_file(p)
    if expected_sha and stat_sha != expected_sha:
        raise PermissionError(f"SHA-256 mismatch for document source {source_id!r}: expected {expected_sha}, got {stat_sha}")

    cache_key = (str(p.resolve()), stat_sha, bool(build_mode))
    with _DOC_CACHE_LOCK:
        hit = _DOC_CACHE.get(cache_key)
        if hit is not None:
            _DOC_CACHE.move_to_end(cache_key)
            return hit

    # Single-read byte verification: hash and parse the EXACT same bytes (zero TOCTOU!)
    raw_bytes = p.read_bytes()
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if expected_sha and actual_sha != expected_sha:
        raise PermissionError(f"TOCTOU SHA-256 mismatch for document source {source_id!r}: expected {expected_sha}, got {actual_sha}")

    if p.suffix.lower() == ".json":
        raw_data = json.loads(raw_bytes.decode("utf-8"))
        data = _validate_parsed_doc_schema(raw_data, source_id=source_id, build_mode=build_mode)
        base_pages: list[dict[str, Any]] = []
        for pg in data.get("pages", []):
            pg_no = int(pg.get("page", 0))
            text = str(pg.get("text", "") or "")
            tables_md = "\n".join(str(t.get("markdown", "")) for t in pg.get("tables", []))
            base_text = "\n".join(x for x in (text, tables_md) if x)
            base_pages.append({
                "page": pg_no,
                "base_text": base_text,
                "base_tokens": _tokenize(base_text),
                "has_tables": bool(pg.get("tables")),
                "has_charts": bool(pg.get("charts")),
                "raw_page": pg,
            })
        result = (data, base_pages)
    else:
        if build_mode:
            raise ValueError(
                f"Build isolation violation: DocJob source {source_id!r} ({p.suffix}) must be a verified parsed document `.json`."
            )
        raw_text = raw_bytes.decode("utf-8", errors="replace")
        page_obj = {"page": 1, "text": raw_text, "tables": [], "charts": []}
        data = {"source_id": source_id, "version": version, "pages": [page_obj]}
        base_pages = [{
            "page": 1,
            "base_text": raw_text,
            "base_tokens": _tokenize(raw_text),
            "has_tables": False,
            "has_charts": False,
            "raw_page": page_obj,
        }]
        result = (data, base_pages)

    with _DOC_CACHE_LOCK:
        _DOC_CACHE[(str(p.resolve()), actual_sha, bool(build_mode))] = result
        _DOC_CACHE.move_to_end((str(p.resolve()), actual_sha, bool(build_mode)))
        while len(_DOC_CACHE) > _DOC_CACHE_MAX:
            _DOC_CACHE.popitem(last=False)
    return result


class DocumentWorkspace:
    """Read-only workspace over verified parsed heterogeneous documents (JSON page packs)."""

    def __init__(
        self,
        sources: list[SourceRef],
        *,
        vision_cache: dict[str, dict[str, Any]] | None = None,
        rule_cards: list[dict[str, Any]] | None = None,
        timeout_s: int = DEFAULT_TIMEOUT_S,
        build_mode: bool = False,
        source_aliases: dict[str, str] | None = None,
    ) -> None:
        self.sources = list(sources)
        self.build_mode = bool(build_mode)
        self.vision_cache = _validate_vision_cache(vision_cache, build_mode=self.build_mode)
        self.rule_cards = list(rule_cards or [])
        self.timeout_s = timeout_s
        self._docs: dict[str, dict[str, Any]] = {}
        self._page_index: list[dict[str, Any]] = []
        self._source_aliases: dict[str, str] = {}
        self._load_sources()
        if source_aliases:
            for alias_sid, target_sid in source_aliases.items():
                if target_sid in self._docs and alias_sid not in self._docs:
                    self._source_aliases[str(alias_sid)] = str(target_sid)

    def _resolve_sid(self, source_id: str) -> str:
        return self._source_aliases.get(source_id, source_id)

    def _load_sources(self) -> None:
        for s in self.sources:
            if self.build_mode and s.kind not in ("pdf_parsed", "ocr_pages", "text_table", "document_json"):
                raise ValueError(f"Build isolation violation: disallowed SourceRef.kind={s.kind!r} for {s.source_id!r}")
            p = assert_not_frozen_heldout(s.path)
            if not p.exists():
                raise FileNotFoundError(f"Document source path does not exist: {p}")
            data, base_pages = _load_cached_doc_base(
                p,
                source_id=s.source_id,
                expected_sha=s.sha256,
                version=s.version,
                build_mode=self.build_mode,
            )
            self._docs[s.source_id] = data
            for bp in base_pages:
                raw_page = bp["raw_page"]
                charts = raw_page.get("charts") or []
                if charts:
                    chart_txt = "\n".join(self._format_chart_entry(c) for c in charts)
                    combined = "\n".join(x for x in (bp["base_text"], chart_txt) if x)
                    toks = list(bp["base_tokens"]) + _tokenize(chart_txt)
                else:
                    combined = bp["base_text"]
                    toks = bp["base_tokens"]
                self._page_index.append({
                    "source_id": s.source_id,
                    "page": bp["page"],
                    "tokens": toks,
                    "text": combined,
                    "has_tables": bp["has_tables"],
                    "has_charts": bp["has_charts"],
                    "raw_page": raw_page,
                })

    def _format_chart_entry(self, chart: dict[str, Any]) -> str:
        rid = str(chart.get("region_id", "chart"))
        cap = str(chart.get("caption", "") or "")
        img_sha = str(chart.get("image_sha256", "") or "")
        cached = self.vision_cache.get(img_sha) if img_sha else None
        if cached and cached.get("ok", True):
            reading = str(cached.get("reading", "") or "")
            interval = cached.get("interval")
            notes = str(cached.get("notes", "") or "")
            iv = f" interval={interval}" if interval is not None else ""
            return f"[CHART {rid}] {cap} | cached_reading: {reading}{iv} {notes}".strip()
        return f"[CHART {rid}] {cap} (visual region available via read_region)".strip()

    def list_sources(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for s in self.sources:
            doc = self._docs.get(s.source_id)
            pages = doc.get("pages", []) if doc else []
            n_tables = sum(len(pg.get("tables", [])) for pg in pages)
            n_charts = sum(len(pg.get("charts", [])) for pg in pages)
            entry: dict[str, Any] = {
                "source_id": s.source_id,
                "kind": s.kind,
                "version": s.version,
                "page_count": len(pages),
                "table_count": n_tables,
                "chart_count": n_charts,
            }
            aliases_for_s = sorted(k for k, v in self._source_aliases.items() if v == s.source_id)
            if aliases_for_s:
                entry["aliases"] = aliases_for_s
            out.append(entry)
        if self.rule_cards:
            out.append({
                "source_id": "__frozen_rule_cards__",
                "kind": "rule_cards",
                "version": "frozen",
                "card_count": len(self.rule_cards),
            })
        return out

    def get_page_count(self, source_id: str) -> int:
        doc = self._docs.get(self._resolve_sid(source_id))
        return len(doc.get("pages", [])) if doc else 0

    def valid_pages(self, source_id: str) -> set[int]:
        doc = self._docs.get(self._resolve_sid(source_id))
        if not doc:
            return set()
        return {int(pg.get("page", -1)) for pg in doc.get("pages", [])}

    def list_rule_cards(self) -> list[dict[str, Any]]:
        return list(self.rule_cards)

    def search_text(self, query: str, source_id: str | None = None, top_k: int = 5) -> list[dict[str, Any]]:
        # Deterministic sorted token iteration eliminates PYTHONHASHSEED float summation drift
        q_toks = sorted(set(_tokenize(query)))
        top_k = max(1, min(int(top_k or 5), 15))
        scored: list[tuple[float, dict[str, Any]]] = []
        n_docs = max(1, len(self._page_index))
        df: dict[str, int] = {}
        for tok in q_toks:
            df[tok] = sum(1 for item in self._page_index if tok in item["tokens"])
        for item in self._page_index:
            if source_id and item["source_id"] != self._resolve_sid(source_id):
                continue
            toks = item["tokens"]
            if not toks:
                continue
            score = 0.0
            for tok in q_toks:
                tf = toks.count(tok)
                if tf > 0:
                    idf = math.log((n_docs + 1.0) / (df.get(tok, 0) + 1.0)) + 1.0
                    score += (1.0 + math.log(tf)) * idf
            if score > 0:
                snippet = item["text"][:500].replace("\n", " ")
                scored.append((
                    score,
                    {
                        "source_id": item["source_id"],
                        "page": item["page"],
                        "ref": f"{item['source_id']}:p{item['page']}",
                        "score": round(score, 3),
                        "has_tables": item["has_tables"],
                        "has_charts": item["has_charts"],
                        "snippet": snippet,
                    },
                ))
        scored.sort(key=lambda x: (-x[0], x[1]["source_id"], x[1]["page"]))
        return [row for _, row in scored[:top_k]]

    def read_page(self, source_id: str, page: int, start_char: int = 0, max_chars: int = 4000) -> str:
        resolved_sid = self._resolve_sid(source_id)
        doc = self._docs.get(resolved_sid)
        if doc is None:
            return f"ERROR: Unknown source_id {source_id!r}"
        try:
            page_i = int(page)
        except (TypeError, ValueError):
            return f"ERROR: Invalid page number {page!r}"
        target = None
        for pg in doc.get("pages", []):
            if int(pg.get("page", -1)) == page_i:
                target = pg
                break
        if target is None:
            return f"ERROR: Page {page_i} not found in {resolved_sid!r}"
        # Always render page header with `resolved_sid` so `start_char` pagination offsets stay identical across aliases!
        parts = [f"=== {resolved_sid} Page {page_i} ==="]
        if target.get("text"):
            parts.append(str(target["text"]))
        for t in target.get("tables", []):
            tid = t.get("table_id", "table")
            parts.append(f"\n--- Table {tid} ---\n{t.get('markdown', json.dumps(t.get('rows', []), ensure_ascii=False))}")
        for c in target.get("charts", []):
            parts.append("\n" + self._format_chart_entry(c))
        full = "\n".join(parts)
        try:
            sc = max(0, int(start_char or 0))
            mc = max(200, min(int(max_chars or 4000), 12000))
        except (TypeError, ValueError):
            sc, mc = 0, 4000
        if sc >= len(full) and len(full) > 0:
            return f"ERROR: start_char={sc} exceeds page length {len(full)} for {resolved_sid}:p{page_i}."
        chunk = full[sc : sc + mc]
        if sc + mc < len(full):
            chunk += f"\n... [truncated {len(full) - (sc + mc)} chars; next start_char={sc + mc}]"
        return chunk

    def read_region(self, source_id: str, page: int, region_id: str) -> str:
        resolved_sid = self._resolve_sid(source_id)
        doc = self._docs.get(resolved_sid)
        if doc is None:
            return f"ERROR: Unknown source_id {source_id!r}"
        try:
            page_i = int(page)
        except (TypeError, ValueError):
            return f"ERROR: Invalid page number {page!r}"
        for pg in doc.get("pages", []):
            if int(pg.get("page", -1)) != page_i:
                continue
            for t in pg.get("tables", []):
                if str(t.get("table_id", "")) == str(region_id):
                    return json.dumps(
                        {"source_id": source_id, "page": page_i, "table_id": region_id, "rows": t.get("rows", []), "markdown": t.get("markdown", "")},
                        ensure_ascii=False,
                    )
            for c in pg.get("charts", []):
                if str(c.get("region_id", "")) == str(region_id):
                    img_sha = str(c.get("image_sha256", "") or "")
                    cached = self.vision_cache.get(img_sha) if img_sha else None
                    valid_cached = cached if (cached and cached.get("ok", True)) else None
                    return json.dumps(
                        {
                            "source_id": source_id,
                            "page": page_i,
                            "region_id": region_id,
                            "caption": c.get("caption", ""),
                            "image_sha256": img_sha,
                            "vision_reading": valid_cached if valid_cached else "UNAVAILABLE_NO_VISION_CACHE",
                        },
                        ensure_ascii=False,
                    )
        return f"ERROR: Region {region_id!r} not found on {source_id}:p{page_i}"

    def run_python(self, code: str, timeout_s: int | None = None) -> dict[str, Any]:
        """Run isolated read-only Python script with ONLY this case's verified docs materialized."""
        timeout = timeout_s or self.timeout_s
        tmp_dir = Path(tempfile.mkdtemp(prefix="doc_py_"))
        try:
            data_dir = tmp_dir / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            for sid, doc in self._docs.items():
                safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", sid)
                if not safe_name.endswith(".json"):
                    safe_name += ".json"
                dst = data_dir / safe_name
                dst.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
                os.chmod(dst, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
            if self.rule_cards:
                rc_dst = data_dir / "frozen_rule_cards.json"
                rc_dst.write_text(json.dumps(self.rule_cards, ensure_ascii=False, indent=2), encoding="utf-8")
                os.chmod(rc_dst, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)

            user_script = tmp_dir / "run_task.py"
            user_script.write_text(code, encoding="utf-8")
            wrapper = tmp_dir / "_sandbox_bootstrap.py"
            wrapper.write_text(_AUDIT_BOOTSTRAP, encoding="utf-8")
            keep_keys = (
                "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC",
                "CONDA_PREFIX", "VIRTUAL_ENV", "LD_LIBRARY_PATH",
            )
            env = {k: os.environ[k] for k in keep_keys if k in os.environ}
            env["TEMP"] = str(tmp_dir)
            env["TMP"] = str(tmp_dir)
            env["PYTHONIOENCODING"] = "utf-8"
            env["DABSTEP_CONTEXT_DIR"] = str(data_dir)
            env["DABSTEP_DUCKDB_PATH"] = str(tmp_dir / "_no_duckdb.duckdb")
            env["_DABSTEP_ISO_ROOT"] = str(tmp_dir)
            env["_DABSTEP_SCRIPT_PATH"] = str(user_script)
            blocked = {str(ROOT.resolve())}
            for s in self.sources:
                try:
                    blocked.add(str(Path(s.path).resolve().parent))
                except Exception:
                    pass
            env["_DABSTEP_BLOCKED_ROOTS"] = os.pathsep.join(sorted(blocked))
            proc = subprocess.run(
                [sys.executable, "-I", str(wrapper)],
                cwd=str(tmp_dir),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
            stdout = proc.stdout or ""
            stderr = proc.stderr or ""
            if len(stdout) > MAX_OUTPUT_CHARS:
                stdout = stdout[:MAX_OUTPUT_CHARS] + f"\n... [truncated {len(stdout) - MAX_OUTPUT_CHARS} chars]"
            if len(stderr) > 8000:
                stderr = stderr[:8000] + "\n... [stderr truncated]"
            return {"returncode": proc.returncode, "stdout": stdout, "stderr": stderr, "timed_out": False}
        except subprocess.TimeoutExpired:
            return {"returncode": -1, "stdout": "", "stderr": f"Execution timed out after {timeout}s", "timed_out": True}
        finally:
            _force_remove_tree(tmp_dir)


def open_workspace(
    case_or_job: Case | DocJob,
    *,
    vision_cache: dict[str, dict[str, Any]] | None = None,
    rule_cards: list[dict[str, Any]] | None = None,
    allow_synthetic_dabstep: bool = False,
    source_aliases: dict[str, str] | None = None,
) -> DABstepWorkspace | DocumentWorkspace:
    """Open the appropriate read-only isolated workspace for a `Case` or `DocJob`."""
    if isinstance(case_or_job, Case) and is_dabstep_benchmark(case_or_job.benchmark):
        cdir = Path(case_or_job.metadata.get("context_dir", str(CONTEXT_DIR)))
        ddb = Path(case_or_job.metadata.get("duckdb_path", str(DUCKDB_PATH)))
        return AllowlistedDABstepWorkspace(
            allowed_sources=case_or_job.allowed_sources,
            context_dir=cdir,
            duckdb_path=ddb,
            require_official_pins=not allow_synthetic_dabstep,
        )
    if isinstance(case_or_job, DocJob):
        return DocumentWorkspace(
            sources=case_or_job.sources,
            vision_cache=vision_cache,
            rule_cards=None,
            build_mode=True,
        )
    return DocumentWorkspace(
        sources=case_or_job.allowed_sources,
        vision_cache=vision_cache,
        rule_cards=rule_cards,
        build_mode=False,
        source_aliases=source_aliases,
    )


# ---------------------------------------------------------------------------
# Deterministic Multi-Benchmark Scorer (Unit/Currency/Integer/List/Precision Guarded)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ParsedNumber:
    value: Decimal
    unscaled_value: Decimal
    kind: str  # "number" | "currency" | "percent"
    currency: str  # "" | "USD" | "EUR" | "GBP" | "CNY"
    has_decimal: bool
    scaled: bool
    raw_unit: str


def _parse_scaled_number(text: str) -> ParsedNumber | None:
    """Parse number with dynamic arbitrary-precision Decimal, guarding overflow and preserving unit semantics."""
    s = (text or "").strip()
    if not s or len(s) > 120:
        return None
    m = _SCALED_NUM_RE.match(s)
    if not m:
        return None

    outer_open = bool(m.group("outer_open"))
    outer_close = bool(m.group("outer_close"))
    inner_open = bool(m.group("inner_open"))
    inner_close = bool(m.group("inner_close"))
    n_open = int(outer_open) + int(inner_open)
    n_close = int(inner_close) + int(outer_close)
    if n_open != n_close or n_open > 1:
        return None
    neg_paren = (n_open == 1)

    sign1 = m.group("sign1") or ""
    sign2 = m.group("sign2") or ""
    if sign1 and sign2:
        return None
    sign = sign1 or sign2
    if neg_paren and sign:
        return None

    curr1 = (m.group("curr1") or "").strip().lower()
    curr2 = (m.group("curr2") or "").strip().lower()
    if curr1 and curr2:
        c1 = _CURRENCY_CANON.get(curr1, "")
        c2 = _CURRENCY_CANON.get(curr2, "")
        if c1 != c2:
            return None
        currency = c1
    else:
        currency = _CURRENCY_CANON.get(curr1 or curr2, "")

    num_str = m.group("num").replace(",", "")
    exp_str = m.group("exp")
    exp_int = 0
    if exp_str is not None:
        try:
            exp_int = int(exp_str)
        except ValueError:
            return None
        if abs(exp_int) > _MAX_ABS_EXP:
            return None

    unit_raw = re.sub(r"\s+", " ", (m.group("unit") or "").strip().lower())
    raw_dec = f"{'-' if (neg_paren or sign == '-') else ''}{num_str}{f'e{exp_int}' if exp_str is not None else ''}"
    dyn_prec = max(128, len(num_str) + abs(exp_int) + 32)
    with localcontext() as ctx:
        ctx.prec = dyn_prec
        try:
            val = Decimal(raw_dec)
        except (InvalidOperation, Overflow, ValueError):
            return None
        if not val.is_finite():
            return None

        has_decimal = ("." in num_str) or (exp_str is not None and exp_int < 0)

        if unit_raw in ("%", "percent", "percentage", "percentage point", "percentage points", "pct pt", "pct pts", "pp", "百分点"):
            if currency:
                return None
            return ParsedNumber(value=val, unscaled_value=val, kind="percent", currency="", has_decimal=has_decimal, scaled=True, raw_unit="%")
        if unit_raw in ("bps", "basis point", "basis points"):
            if currency:
                return None
            try:
                pct_val = val / Decimal("100")
            except (InvalidOperation, Overflow):
                return None
            return ParsedNumber(value=pct_val, unscaled_value=val, kind="percent", currency="", has_decimal=True, scaled=True, raw_unit="bps")

        if unit_raw in ("times", "x"):
            if currency:
                return None
            return ParsedNumber(
                value=val,
                unscaled_value=val,
                kind="number",
                currency="",
                has_decimal=has_decimal,
                scaled=False,
                raw_unit=unit_raw,
            )

        mult = _UNIT_MULTIPLIERS.get(unit_raw)
        if mult is None:
            return None
        try:
            scaled_val = val if mult == Decimal("1") else (val * mult)
        except (InvalidOperation, Overflow):
            return None
        if not scaled_val.is_finite():
            return None

    kind = "currency" if currency else "number"
    return ParsedNumber(
        value=scaled_val,
        unscaled_value=val,
        kind=kind,
        currency=currency,
        has_decimal=has_decimal,
        scaled=bool(unit_raw),
        raw_unit=unit_raw,
    )


def _normalize_text_answer(text: str) -> str:
    s = (text or "").strip().lower()
    s = re.sub(r"[\s,.;:!?`'\"()\[\]]+", " ", s).strip()
    return s


def _parse_list_items(text: str) -> list[str]:
    import ast
    import csv

    s = (text or "").strip()
    if not s:
        return []
    # Unwrap double-encoded stringified Python/JSON list literals if present
    for _ in range(2):
        if (s.startswith("[") and s.endswith("]")) or (s.startswith("(") and s.endswith(")")):
            for parser in (json.loads, ast.literal_eval):
                try:
                    arr = parser(s)
                    if isinstance(arr, (list, tuple)):
                        return sorted(_normalize_text_answer(str(x)) for x in arr if _normalize_text_answer(str(x)))
                except Exception:
                    continue
            s = s[1:-1].strip()
            break
        if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
            try:
                unwrapped = ast.literal_eval(s)
                if isinstance(unwrapped, str):
                    s = unwrapped.strip()
                    continue
            except Exception:
                break
        break
    # Quote-aware splitting for unbracketed comma/semicolon lists so embedded commas inside quotes stay intact
    parts: list[str] = []
    for line in s.splitlines():
        ln = line.strip()
        if not ln:
            continue
        if "'" in ln or '"' in ln:
            quotechar = "'" if ("'" in ln and '"' not in ln) else '"'
            try:
                row = next(csv.reader([ln], delimiter=",", quotechar=quotechar, skipinitialspace=True))
                parts.extend(p.strip() for p in row if p.strip())
                continue
            except Exception:
                pass
        parts.extend(p.strip() for p in re.split(r"[,;]+", ln) if p.strip())
    return sorted(_normalize_text_answer(p) for p in parts if _normalize_text_answer(p))


def _scan_currencies(text: str) -> set[str]:
    if not text:
        return set()
    low = text.lower()
    found: set[str] = set()
    if re.search(r"\b(?:usd|us\s+dollars?|u\.s\.\s+dollars?|dollars?)\b", low) or "$" in text:
        found.add("USD")
    if re.search(r"\b(?:eur|euros?)\b", low) or "€" in text:
        found.add("EUR")
    if re.search(r"\b(?:gbp|pounds?|sterling)\b", low) or "£" in text:
        found.add("GBP")
    if re.search(r"\b(?:cny|rmb|yuan)\b", low) or "¥" in text or "人民币" in text:
        found.add("CNY")
    return found


def _infer_prompt_currency(guidelines_blob: str, question_blob: str = "") -> str:
    """Return canonical ISO currency ('USD'|'EUR'|'GBP'|'CNY') from guidelines/unit_hint first, then output phrase/question."""
    g_found = _scan_currencies(guidelines_blob)
    if len(g_found) == 1:
        return next(iter(g_found))
    if question_blob:
        # Prioritize explicit target output phrasing like "in billion USD" / "in euros"
        m_out = re.findall(
            r"\bin\s+(?:thousands?|millions?|billions?|trillions?|\$)?\s*(?:of\s+)?(usd|us\s+dollars?|u\.s\.\s+dollars?|dollars?|eur|euros?|gbp|pounds?|cny|rmb|yuan)\b",
            question_blob.lower(),
        )
        out_found: set[str] = set()
        for tok in m_out:
            out_found |= _scan_currencies(tok)
        if len(out_found) == 1:
            return next(iter(out_found))
        q_found = _scan_currencies(question_blob)
        if len(q_found) == 1:
            return next(iter(q_found))
    return ""


_CANON_SCALE_WORDS = {
    "k": "thousand",
    "thousand": "thousand",
    "thousands": "thousand",
    "m": "million",
    "mn": "million",
    "mm": "million",
    "million": "million",
    "millions": "million",
    "b": "billion",
    "bn": "billion",
    "billion": "billion",
    "billions": "billion",
    "t": "trillion",
    "trillion": "trillion",
    "trillions": "trillion",
    "万": "万",
    "亿": "亿",
}


def _scan_scale_units(text: str) -> set[str]:
    if not text:
        return set()
    low = text.lower()
    found: set[str] = set()
    for word, canon in (
        (r"\bthousands?\b", "thousand"),
        (r"\bmillions?\b", "million"),
        (r"\bbillions?\b", "billion"),
        (r"\btrillions?\b", "trillion"),
    ):
        if re.search(word, low):
            found.add(canon)
    if "万" in text:
        found.add("万")
    if "亿" in text:
        found.add("亿")
    return found


def _extract_answer_clauses(question_blob: str) -> list[str]:
    """Isolate active question / answer-format clauses, discarding purely declarative background sentences."""
    if not question_blob or not question_blob.strip():
        return []
    raw_sents = [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+|\n+", question_blob.strip()) if s.strip()]
    directive_re = re.compile(
        r"(?:\?|？|\b(?:answer|express|give|provide|report|state|output|round)\s+(?:the\s+|your\s+)?(?:final\s+)?(?:answer|result|value|figure|number)\b|"
        r"\b(?:answer|output)\s+in\b|\b(?:calculate|compute|find|determine|what|how\s+many|how\s+much|by\s+what)\b|"
        r"单位[：:]|请(?:以|用).*(?:万|亿|百分比)|答案.*(?:万|亿|百分比)|多少(?:万|亿|家|个|次|项)|百分比|百分之)",
        flags=re.IGNORECASE,
    )
    active = [s for s in raw_sents if directive_re.search(s)]
    if not active:
        active = raw_sents
    # Within each active sentence, strip leading subordinate/attribution clauses UP TO the comma before the main question,
    # AND strip strictly TRAILING source/attribution clauses (never swallowing a question that starts with "According to ...")!
    bg_lead_re = re.compile(
        r"^(?:if|given(?:\s+that)?|assuming(?:\s+that)?|after|when|where|since|because|although|though|while|"
        r"according\s+to|based\s+on|"
        r"per\s+the\s+(?:table|chart|graph|report|statement|filing|figure|balance\s+sheet|income\s+statement|cash\s+flow)|"
        r"from\s+the\s+(?:table|chart|graph|report|statement|filing|figure|balance\s+sheet|income\s+statement|cash\s+flow)|"
        r"(?:in|on)\s+the\s+(?:table|chart|graph|report|statement|filing|figure|balance\s+sheet|income\s+statement|cash\s+flow))\b[^?？]*?,\s*"
        r"(?=(?:what|how\s+many|how\s+much|by\s+what|calculate|compute|find|determine|express|give|answer|report|provide|state|output)\b)",
        flags=re.IGNORECASE,
    )
    attr_tail_re = re.compile(
        r"(?<=\S)\s*,?\s*\b(?:according\s+to|based\s+on|per\s+the\s+(?:table|chart|graph|report|statement|filing|figure|balance\s+sheet|income\s+statement|cash\s+flow)|"
        r"from\s+the\s+(?:table|chart|graph|report|statement|filing|figure|balance\s+sheet|income\s+statement|cash\s+flow)|"
        r"(?:in|on)\s+the\s+(?:table|chart|graph|report|statement|filing|figure)\s+(?:showing|listing|reporting|stating))\b"
        r"(?![^?？]*\b(?:what|how\s+many|how\s+much|by\s+what|calculate|compute|find|determine)\b)[^?？]*?"
        r"(?=(?:,\s*(?:expressed|reported|stated|rounded|given|answered|output(?:ted)?|in\s+(?:thousands?|millions?|billions?|trillions?|percent|percentage|bps|basis\s+points))\b)|[?？]|$)",
        flags=re.IGNORECASE,
    )
    cleaned: list[str] = []
    for s in active:
        s1 = bg_lead_re.sub("", s).strip()
        s2 = attr_tail_re.sub("", s1).strip()
        cleaned.append(s2 or s1)
    return [c for c in cleaned if c]


def _is_count_question(question_blob: str) -> bool:
    """Return True if the active question asks for an integer count (`How many <non-scale noun>...`)."""
    clauses = _extract_answer_clauses(question_blob)
    if not clauses:
        return False
    combined = " ".join(clauses)
    low = combined.lower()
    # "How many million/billion/thousand/percent..." is NOT a plain count question
    if re.search(r"\bhow\s+many\s+(?:thousands?|millions?|billions?|trillions?|percent|percentage)\b", low):
        return False
    if re.search(r"\bhow\s+many\b", low):
        return True
    if re.search(r"(?:多少家|多少个|多少次|多少项|几家|几个|几次|几项|数量是多少|总数是多少)", combined):
        return True
    return False


def _infer_prompt_scale_unit(guidelines_blob: str, question_blob: str = "") -> str:
    """Return the fixed target output scale unit ('thousand'|'million'|'billion'|'trillion'|'万'|'亿') ONLY from explicit answer directives.

    Explicit answer-format directives (e.g. 'How many shares were outstanding? Express your answer in millions.')
    take precedence BEFORE applying the count-question default, while declarative background sentences
    ('Revenue is reported in millions. How many new stores opened?') are strictly ignored!
    """
    g_found = _scan_scale_units(guidelines_blob)
    if len(g_found) == 1:
        return next(iter(g_found))
    if question_blob:
        clauses = _extract_answer_clauses(question_blob)
        # 1) Explicit answer-format directives take precedence EVEN on "How many <noun>?" questions!
        explicit_found: set[str] = set()
        for clause in clauses:
            c_low = clause.lower()
            for tok in re.findall(
                r"\b(?:(?:give|provide|express|report|state|output|round)(?:\s+(?:the|your|this))?(?:\s+final)?(?:\s+(?:answer|result|value|figure|number))?\s+(?:in|to(?:\s+the\s+nearest)?)|answer\s+in)\s+"
                r"(?:us\s+|u\.s\.\s+|usd\s+|eur\s+|gbp\s+|cny\s+|rmb\s+|[$€£¥]\s*)?"
                r"(?:of\s+)?(thousands?|millions?|billions?|trillions?|万|亿)\b",
                c_low,
            ):
                if tok in _CANON_SCALE_WORDS:
                    explicit_found.add(_CANON_SCALE_WORDS[tok])
            # Clause-final comma-separated explicit answer-format directive (e.g. "How many shares were outstanding, reported in millions?")
            # Strictly anchored to clause end so mid-sentence parentheticals ("while revenue, reported in millions, rose?") are NEVER matched!
            for tok in re.findall(
                r",\s*(?:expressed|reported|stated|rounded|given|answered|output(?:ted)?)\s+(?:in|to(?:\s+the\s+nearest)?)\s+"
                r"(?:us\s+|u\.s\.\s+|usd\s+|eur\s+|gbp\s+|cny\s+|rmb\s+|[$€£¥]\s*)?"
                r"(?:of\s+)?(thousands?|millions?|billions?|trillions?|万|亿)"
                r"(?:\s+(?:of\s+)?(?:us\s+dollars?|u\.s\.\s+dollars?|usd|dollars?|eur|euros?|gbp|pounds?|cny|rmb|yuan|shares?))?\s*[?？.]*$",
                c_low,
            ):
                if tok in _CANON_SCALE_WORDS:
                    explicit_found.add(_CANON_SCALE_WORDS[tok])
            for tok in re.findall(r"\bhow\s+many\s+(thousands?|millions?|billions?|trillions?)\b", c_low):
                if tok in _CANON_SCALE_WORDS:
                    explicit_found.add(_CANON_SCALE_WORDS[tok])
            is_hm_clause = bool(re.search(r"\bhow\s+many\b", c_low)) and not bool(
                re.search(r"\bhow\s+many\s+(?:thousands?|millions?|billions?|trillions?)\b", c_low)
            )
            # Parenthetical output scale `(in millions)`: on `how many <noun>` count questions, ONLY match clause-final
            # `(in millions)?` so mid-sentence background parentheticals ("while revenue (in millions) rose?") never relax counts!
            paren_pat = (
                r"\(\s*(?:in\s+)?(?:us\s+|u\.s\.\s+|usd\s+|eur\s+|gbp\s+|cny\s+|rmb\s+|[$€£¥]\s*)?"
                r"(thousands?|millions?|billions?|trillions?|万|亿)"
                r"(?:\s+(?:of\s+)?(?:us\s+dollars?|u\.s\.\s+dollars?|usd|dollars?|eur|euros?|gbp|pounds?|cny|rmb|yuan|shares?))?\s*\)"
                + (r"\s*[?？.]*$" if is_hm_clause else "")
            )
            for tok in re.findall(paren_pat, c_low):
                if tok in _CANON_SCALE_WORDS:
                    explicit_found.add(_CANON_SCALE_WORDS[tok])
            for tok in re.findall(r"(?:单位[：:]\s*|请(?:以|用)|答案(?:以|用)|多少|几)(万|亿)", clause):
                if tok in _CANON_SCALE_WORDS:
                    explicit_found.add(_CANON_SCALE_WORDS[tok])
            # Direct target-quantity output scale inside the question clause:
            # - For non-count questions ("What is revenue in million USD?"): allow `in [currency] <unit>` anywhere in active clause
            # - For "how many <noun>" questions ("How many shares were outstanding in millions?"): ONLY accept clause-final
            #   `in [currency] <unit>` NOT modifying a background noun/participle ("revenue in millions", "grants reported in millions")!
            if is_hm_clause:
                m_hm_end = re.search(
                    r"\bin\s+(?:us\s+|u\.s\.\s+|usd\s+|eur\s+|gbp\s+|cny\s+|rmb\s+|[$€£¥]\s*)?"
                    r"(?:of\s+)?(thousands?|millions?|billions?|trillions?|万|亿)"
                    r"(?:\s+(?:of\s+)?(?:us\s+dollars?|u\.s\.\s+dollars?|usd|dollars?|eur|euros?|gbp|pounds?|cny|rmb|yuan|shares?))?\s*[?？.]*$",
                    c_low,
                )
                if m_hm_end:
                    prefix_before = c_low[: m_hm_end.start()].rstrip()
                    bg_mod_re = re.compile(
                        r"\b(?:reported|stated|denominated|valued|measured|showing|listing|"
                        r"revenue|revenues|sales|income|profit|profits|cost|costs|assets|debt|grants?|expenses?|budget|funding|table|chart|graph|figure)$"
                    )
                    if not bg_mod_re.search(prefix_before):
                        tok = m_hm_end.group(1)
                        if tok in _CANON_SCALE_WORDS:
                            explicit_found.add(_CANON_SCALE_WORDS[tok])
            else:
                for tok in re.findall(
                    r"(?<!reported\s)(?<!stated\s)(?<!denominated\s)(?<!valued\s)\bin\s+"
                    r"(?:us\s+|u\.s\.\s+|usd\s+|eur\s+|gbp\s+|cny\s+|rmb\s+|[$€£¥]\s*)?"
                    r"(?:of\s+)?(thousands?|millions?|billions?|trillions?|万|亿)\b",
                    c_low,
                ):
                    if tok in _CANON_SCALE_WORDS:
                        explicit_found.add(_CANON_SCALE_WORDS[tok])
        if len(explicit_found) == 1:
            return next(iter(explicit_found))
        if len(explicit_found) > 1:
            return ""

        # 2) Plain count questions without an explicit answer-format scale directive stay unscaled!
        if _is_count_question(question_blob):
            return ""

        # 3) Non-count question-clause fallback for Chinese output phrasing
        out_found: set[str] = set()
        for clause in clauses:
            for tok in re.findall(r"(?:以|折合|按)(万|亿)", clause):
                if tok in _CANON_SCALE_WORDS:
                    out_found.add(_CANON_SCALE_WORDS[tok])
        if len(out_found) == 1:
            return next(iter(out_found))
    return ""


_PERCENT_POINT_TOKEN_RE = r"(?:percentage\s+points?|pct\s+pts?|pp|percent|percentage|percentages|%)"


def _infer_prompt_percent_output(guidelines_blob: str, question_blob: str = "", answer_type: str = "") -> bool:
    """Return True iff explicit guidelines, answer_type, or active question/answer clauses ask for a percentage / percentage points."""
    if (answer_type or "").lower() == "percent":
        return True
    if guidelines_blob and (
        re.search(rf"(?:%|\b(?:percentage\s+points?|pct\s+pts?|pp|percent|percentage|percentages)\b|百分比|百分点)", guidelines_blob, flags=re.IGNORECASE)
    ):
        return True
    if not question_blob:
        return False
    for clause in _extract_answer_clauses(question_blob):
        c_low = clause.lower()
        if re.search(
            rf"\b(?:in|as\s+a|expressed\s+in|expressed\s+as\s+a|answer\s+in|give(?:\s+the)?\s+answer\s+in|report(?:ed)?\s+in)\s+{_PERCENT_POINT_TOKEN_RE}(?:\b|(?=\W|$))",
            c_low,
        ):
            return True
        if re.search(rf"\(\s*(?:in\s+)?{_PERCENT_POINT_TOKEN_RE}\s*\)", c_low):
            return True
        if re.search(r"\b(?:by\s+)?how\s+many\s+(?:percentage\s+points?|pct\s+pts?|pp|percent)\b", c_low):
            return True
        if re.search(
            r"\b(?:what|by\s+what)\s+(?:is\s+|was\s+|were\s+|are\s+)?(?:the\s+)?(?:[a-z0-9_-]+\s+){0,4}(?:percentage\s+points?|pct\s+pts?|pp|percent|percentage)\b",
            c_low,
        ):
            return True
        if re.search(r"(?:百分比|百分点|百分之几|百分之多少|占比为多少|占比是多少)", clause):
            return True
    return False


def _unit_matches_prompt_hint(raw_unit: str, guidelines_blob: str, question_blob: str = "") -> bool:
    if not raw_unit:
        return False
    pred_canon = _CANON_SCALE_WORDS.get(raw_unit.lower(), "")
    if not pred_canon:
        return False
    target_unit = _infer_prompt_scale_unit(guidelines_blob, question_blob)
    return bool(target_unit) and (pred_canon == target_unit)


def _extract_unambiguous_numeric_from_sentence_gold(gold_text: str) -> ParsedNumber | None:
    """Conservatively normalize sentence-style FinanceBench numeric gold (e.g., 'turned over its inventory 9.5 times')
    ONLY when the main statement uniquely determines a single numeric answer; leaves qualitative/multi-value prose untouched."""
    s = (gold_text or "").strip()
    if not s or len(s) > 600:
        return None
    low = s.lower()
    # Never auto-collapse Yes/No, qualitative/comparative judgments, unanswerable notes, or numeric ranges
    if re.match(r"^(?:yes|no)\b", low):
        return None
    if re.search(
        r"\b(?:yes|no|cannot\s+be\s+determined|not\s+possible|not\s+disclosed|insufficient|unable\s+to|"
        r"healthy|unhealthy|capital[\s-]intensive|outperformed|underperformed|higher\s+than|lower\s+than|"
        r"below|under|less\s+than|above|more\s+than|exceeded|exceeds|"
        r"decreased?|declined?|dropped?|fell|shrank|contracted?|deteriorated?|reduced?|lowered?|worsened?|"
        r"down\s+by|down\s+from|negative|loss|deficit|shortfall|outflow|burn|reduction\s+of|"
        r"between\s+\S+\s+and|ranging\s+from|from\s+[$€£¥]?\d[\d.,]*\s+to\s+[$€£¥]?\d)\b",
        low,
    ):
        return None

    # Strip parenthetical calculation/rounding notes (e.g., '(COGS $5,700M / Avg Inventory $600M)' or '(rounded to 1 decimal place)')
    def _drop_calc_paren(m: re.Match[str]) -> str:
        inner = m.group(0)
        if re.search(r"[/=*+]|\b(?:calculated|computed|divided|cogs|average|formula|using|see\s+table|rounded|decimal\s+places?)\b", inner, flags=re.IGNORECASE):
            return " "
        return inner

    main_text = re.sub(r"\([^()]{1,220}\)", _drop_calc_paren, s)
    main_text = re.sub(r"\s+", " ", main_text).strip()

    # Scrub fiscal/calendar years, filing codes, section references, ordinals, and duration periods
    scrubbed = re.sub(r"\b(?:fy|cy)?(?:19|20)\d{2}(?:\s*[-/]\s*(?:fy|cy)?(?:19|20)?\d{2})?\b", " ", main_text, flags=re.IGNORECASE)
    scrubbed = re.sub(r"\bfy\s*\d{2}\b", " ", scrubbed, flags=re.IGNORECASE)
    scrubbed = re.sub(r"\b(?:q[1-4]|10-[kq]|8-k|20-f|3m)\b", " ", scrubbed, flags=re.IGNORECASE)
    scrubbed = re.sub(r"\b(?:item|note|table|page|part|section|schedule)\s+\d+[a-z]?\b", " ", scrubbed, flags=re.IGNORECASE)
    scrubbed = re.sub(r"\b\d+(?:st|nd|rd|th)\b", " ", scrubbed, flags=re.IGNORECASE)
    scrubbed = re.sub(r"\b\d+\s*(?:months?|days?|years?|quarters?|weeks?|decimal\s+places?)\b", " ", scrubbed, flags=re.IGNORECASE)

    val_pat = (
        r"(?:[-+]\s*)?(?:[$€£¥]\s*|(?:usd|eur|gbp|rmb|cny)\s+)?(?:\(\s*)?"
        r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s*\))?"
        r"(?:\s*(?:%|percentage\s+points?|percent|percentage|pct\s+pts?|pp|bps|basis\s+points?|k|thousand|m|mn|mm|million|b|bn|billion|t|trillion|times|x))?"
        r"(?:\s*(?:usd|eur|gbp|rmb|cny))?"
    )
    token_re = re.compile(rf"(?<![A-Za-z0-9_])({val_pat})(?=$|[\s.,;:!?()\[\]])", flags=re.IGNORECASE)
    found: list[ParsedNumber] = []
    for m in token_re.finditer(scrubbed):
        raw_t = m.group(1).strip().rstrip(".,;:")
        if not re.search(r"\d", raw_t):
            continue
        pn = _parse_scaled_number(raw_t)
        if pn is None:
            return None
        found.append(pn)
    if not found:
        return None
    sigs = {(pn.value, pn.kind, pn.currency) for pn in found}
    if len(sigs) != 1:
        return None
    return found[-1]


def grade_case(
    raw_answer: str,
    gold_record: GoldRecord,
    *,
    run_status: str = "ok",
    rel_tol: float = 0.01,
) -> dict[str, Any]:
    """Deterministically score one prediction against its isolated `GoldRecord`.

    Enforces:
    - Status guard: non-ok/error runs NEVER earn credit on empty gold or abstention.
    - Currency vs percent incompatibility (`$12.5` vs `12.5%` -> False).
    - Exactness for small unscaled integer counts/years (`100` vs `101` -> False).
    - Bounded Decimal exponent protection (extreme exponents return False cleanly, never crash).
    - Honest `needs_blind_audit` propagation for DABstep audit flags & non-numeric disagreements.
    """
    extracted = extract_final_answer(raw_answer, guidelines=gold_record.guidelines, answer_type=gold_record.answer_type)

    if run_status in _NON_OK_EMPTY_GUARD_STATUSES:
        return {
            "correct": False,
            "strict_exact": False,
            "extracted_answer": extracted,
            "status_guard_triggered": True,
            "needs_blind_audit": False,
            "score_detail": {"reason": f"status_guard:{run_status}"},
        }

    # Explicit empty-answer marker support (so valid empty string answers are distinguishable from LLM errors)
    is_explicit_empty = bool(_EXPLICIT_EMPTY_RE.match(extracted) or _EXPLICIT_EMPTY_RE.match((raw_answer or "").strip()))
    if is_explicit_empty:
        extracted = ""

    # DABstep delegates to audited v3 Decimal scorer & propagates audit flags
    if is_dabstep_benchmark(gold_record.benchmark):
        dab_raw = "" if is_explicit_empty else raw_answer
        g = grade_prediction(dab_raw, gold_record.gold, guidelines=gold_record.guidelines)
        audited = bool(g["audited_extracted_correct"])
        official = bool(g["official_correct"])
        needs_audit = bool(g.get("audit_flags")) or (audited != official)
        return {
            "correct": audited,
            "strict_exact": official,
            "extracted_answer": g["extracted_answer"],
            "status_guard_triggered": False,
            "needs_blind_audit": needs_audit,
            "score_detail": g,
        }

    # Explicit empty-string gold (only passes on explicit empty answer with ok status)
    if gold_record.gold.strip() == "" and not gold_record.unanswerable:
        exact_empty = extracted.strip() == ""
        return {
            "correct": exact_empty,
            "strict_exact": exact_empty,
            "extracted_answer": extracted,
            "status_guard_triggered": False,
            "needs_blind_audit": False,
            "score_detail": {"mode": "empty_gold"},
        }

    # Unanswerable / abstention benchmarks (e.g., MMLongBench-Doc 20.6%)
    gold_unans = gold_record.unanswerable or bool(_UNANSWERABLE_RE.match(gold_record.gold.strip()))
    pred_unans = bool(_UNANSWERABLE_RE.match(extracted.strip()))
    if gold_unans:
        return {
            "correct": pred_unans,
            "strict_exact": pred_unans,
            "extracted_answer": extracted,
            "status_guard_triggered": False,
            "needs_blind_audit": False,
            "score_detail": {"mode": "unanswerable", "pred_unanswerable": pred_unans},
        }
    if pred_unans and not gold_unans:
        return {
            "correct": False,
            "strict_exact": False,
            "extracted_answer": extracted,
            "status_guard_triggered": False,
            "needs_blind_audit": False,
            "score_detail": {"mode": "false_abstention"},
        }

    # Order-insensitive list comparison when answer_type is explicitly `list` (e.g., MMLongBench-Doc)
    ans_t_global = (gold_record.answer_type or "").lower()
    if ans_t_global == "list":
        g_list = _parse_list_items(gold_record.gold)
        p_list = _parse_list_items(extracted)
        ok_list = bool(g_list) and (g_list == p_list)
        return {
            "correct": ok_list,
            "strict_exact": ok_list,
            "extracted_answer": extracted,
            "status_guard_triggered": False,
            "needs_blind_audit": (not ok_list) and bool(p_list),
            "score_detail": {"mode": "list_multiset", "pred": p_list, "gold": g_list},
        }

    # Numeric financial / analytical comparison (including unambiguous sentence-style FinanceBench numeric golds)
    g_num = _parse_scaled_number(gold_record.gold)
    gold_from_sentence = False
    if g_num is None and ans_t_global not in ("list", "str", "text", "yes_no") and gold_record.benchmark == "financebench":
        g_num = _extract_unambiguous_numeric_from_sentence_gold(gold_record.gold)
        gold_from_sentence = g_num is not None
    p_num = _parse_scaled_number(extracted)
    if g_num is not None:
        if p_num is None:
            has_digits = bool(re.search(r"\d", extracted))
            return {
                "correct": False,
                "strict_exact": False,
                "extracted_answer": extracted,
                "status_guard_triggered": False,
                "needs_blind_audit": has_digits,
                "score_detail": {"mode": "numeric_parse_fail"},
            }
        # Reject currency vs percent incompatibility (`$12.5` vs `12.5%`)
        if {g_num.kind, p_num.kind} == {"currency", "percent"}:
            return {
                "correct": False,
                "strict_exact": False,
                "extracted_answer": extracted,
                "status_guard_triggered": False,
                "needs_blind_audit": False,
                "score_detail": {"mode": "unit_kind_mismatch", "gold_kind": g_num.kind, "pred_kind": p_num.kind},
            }
        # Reject conflicting explicit currencies (`$12.5` vs `€12.5`, OR prompt USD vs pred EUR!)
        guidelines_hint_blob = f"{gold_record.guidelines} {gold_record.extra.get('unit_hint', '')}".strip()
        question_hint_blob = str(gold_record.extra.get("question", "") or "")
        expected_currency = g_num.currency or _infer_prompt_currency(guidelines_hint_blob, question_hint_blob)
        if expected_currency and p_num.currency and expected_currency != p_num.currency:
            return {
                "correct": False,
                "strict_exact": False,
                "extracted_answer": extracted,
                "status_guard_triggered": False,
                "needs_blind_audit": False,
                "score_detail": {"mode": "currency_mismatch", "expected_currency": expected_currency, "pred_currency": p_num.currency},
            }
        # Declared integer answer_type MUST reject percent predictions (`1` vs `100%` -> False!)
        is_declared_int = ans_t_global in ("int", "integer", "count", "year")
        if is_declared_int and p_num.kind == "percent":
            return {
                "correct": False,
                "strict_exact": False,
                "extracted_answer": extracted,
                "status_guard_triggered": False,
                "needs_blind_audit": False,
                "score_detail": {"mode": "declared_int_rejects_percent"},
            }
        # Reject opposite signs on non-zero numbers
        if g_num.value != 0 and p_num.value != 0 and (g_num.value < 0) != (p_num.value < 0):
            return {
                "correct": False,
                "strict_exact": False,
                "extracted_answer": extracted,
                "status_guard_triggered": False,
                "needs_blind_audit": False,
                "score_detail": {"mode": "sign_mismatch", "pred": str(p_num.value), "gold": str(g_num.value)},
            }

        cmp_prec = max(80, len(gold_record.gold) + len(extracted) + 32)
        with localcontext() as ctx:
            ctx.prec = cmp_prec
            guidelines_pct = _infer_prompt_percent_output(guidelines_hint_blob, question_hint_blob, ans_t_global)
            target_scale_unit = _infer_prompt_scale_unit(guidelines_hint_blob, question_hint_blob)
            is_count_q = _is_count_question(question_hint_blob) and not target_scale_unit and not guidelines_pct
            # Determine exact-int vs relative-tolerance rule strictly from gold & prompt BEFORE unit normalization
            # so explicit prediction units ("101 billion USD" vs "101") NEVER change the tolerance rule!
            is_exact_int_gold = is_declared_int or (
                g_num.kind == "number"
                and not g_num.has_decimal
                and not g_num.scaled
                and not target_scale_unit
                and not guidelines_pct
                and abs(g_num.value) < Decimal("10000")
                and ans_t_global not in ("float", "ratio", "percent")
            )
            gold_cmp = g_num.value
            candidates: list[Decimal] = []
            if g_num.kind == "percent" and p_num.kind == "percent":
                candidates.append(p_num.value)
            elif g_num.kind == "percent" and p_num.kind == "number":
                if not p_num.scaled and not is_count_q:
                    if guidelines_pct:
                        # Explicit percent output -> single percentage-point interpretation
                        candidates.append(p_num.value)
                    elif abs(p_num.value) <= Decimal("1") and abs(g_num.value) > Decimal("1"):
                        # Unprompted decimal ratio prediction (e.g. `0.125` vs gold `12.5%`)
                        try:
                            candidates.append(p_num.value * Decimal("100"))
                        except (InvalidOperation, Overflow):
                            pass
                    else:
                        candidates.append(p_num.value)
            elif p_num.kind == "percent" and g_num.kind == "number":
                # Single interpretation based on output type; reject count-vs-percent AND fixed-scale-vs-percent!
                if not g_num.scaled and not is_exact_int_gold and not is_count_q and not target_scale_unit:
                    if guidelines_pct:
                        candidates.append(p_num.value)
                    elif g_num.has_decimal or ans_t_global in ("float", "ratio"):
                        try:
                            candidates.append(p_num.value / Decimal("100"))
                        except (InvalidOperation, Overflow):
                            pass
            else:
                # Normalize BOTH gold and prediction into the SAME target output scale unit
                # so values & tolerance are 100% invariant (fixes gold=0 vs 0.005 billion AND gold="300 million" vs bare "300")!
                if (
                    g_num.kind in ("number", "currency")
                    and target_scale_unit
                    and target_scale_unit in _UNIT_MULTIPLIERS
                ):
                    t_mult = _UNIT_MULTIPLIERS[target_scale_unit]
                    gold_cmp = (g_num.value / t_mult) if g_num.scaled else g_num.value
                    pred_cmp = (p_num.value / t_mult) if p_num.scaled else p_num.value
                    candidates.append(pred_cmp)
                else:
                    candidates.append(p_num.value)

            if not candidates:
                return {
                    "correct": False,
                    "strict_exact": False,
                    "extracted_answer": extracted,
                    "status_guard_triggered": False,
                    "needs_blind_audit": False,
                    "score_detail": {"mode": "unit_scale_mismatch"},
                }

            eff_tol = Decimal("0") if is_exact_int_gold else Decimal(str(rel_tol))
            try:
                strict = any(c == gold_cmp for c in candidates)
                if eff_tol == 0:
                    rel_ok = strict
                else:
                    denom = abs(gold_cmp) if gold_cmp != 0 else Decimal("1")
                    rel_ok = any(abs(c - gold_cmp) <= max(Decimal("1e-6"), denom * eff_tol) for c in candidates)
            except (InvalidOperation, Overflow):
                strict = False
                rel_ok = False
        return {
            "correct": bool(rel_ok),
            "strict_exact": bool(strict),
            "extracted_answer": extracted,
            "status_guard_triggered": False,
            "needs_blind_audit": False,
            "score_detail": {
                "mode": "numeric_exact_int" if is_exact_int_gold else "numeric_scaled",
                "pred": str(candidates[0]),
                "gold": str(gold_cmp),
                "gold_kind": g_num.kind,
                "pred_kind": p_num.kind,
                "target_scale_unit": target_scale_unit,
                "rel_tol": float(eff_tol),
                "gold_normalized_from_sentence": gold_from_sentence,
            },
        }

    # Exact / normalized string or list match
    norm_g = _normalize_text_answer(gold_record.gold)
    norm_p = _normalize_text_answer(extracted)
    exact_str = bool(norm_g) and (norm_p == norm_g)
    # Flag non-trivial text disagreements (synonyms, lists, qualitative FinanceBench, Chinese phrasing)
    # while skipping pure yes/no mismatches and empty outputs
    both_yes_no = (norm_g in _YES_NO_SET) and (norm_p in _YES_NO_SET)
    needs_audit = (not exact_str) and bool(norm_p) and bool(norm_g) and (not both_yes_no)
    return {
        "correct": exact_str,
        "strict_exact": exact_str,
        "extracted_answer": extracted,
        "status_guard_triggered": False,
        "needs_blind_audit": needs_audit,
        "score_detail": {"mode": "text_normalized", "norm_pred": norm_p, "norm_gold": norm_g},
    }
