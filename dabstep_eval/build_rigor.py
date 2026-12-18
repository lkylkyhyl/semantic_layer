"""Build RIGOR OWL 2 ontology for DABstep using unmodified `external/RIGOR/app.py`.

Zero modifications are made to `external/RIGOR`: we only export DABstep's DuckDB
schema JSON (honest metadata with `foreign_keys: []`), copy DABstep's markdown
documentation (`manual.md`, `payments-readme.md`), and redirect `OpenRouterLLM`
at runtime to our local SSH-tunneled `qwen3.8-27b-fp8` (`enable_thinking=False`).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import duckdb
from openai import OpenAI
from rdflib import BNode, Graph, OWL, RDF

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dabstep_eval.llm import SSHTunnel


def export_dabstep_schema_json(duckdb_path: Path, out_schema_path: Path) -> dict[str, Any]:
    """Export honest DuckDB table/column metadata in RIGOR's schema JSON format."""
    con = duckdb.connect(str(duckdb_path), read_only=True)
    schema: dict[str, Any] = {}
    try:
        tables = [row[0] for row in con.execute("SHOW TABLES").fetchall()]
        for table_name in sorted(tables):
            cols: dict[str, Any] = {}
            for _cid, col_name, col_type, notnull, dflt_val, pk in con.execute(
                f"PRAGMA table_info('{table_name}')"
            ).fetchall():
                cols[str(col_name)] = {
                    "type": str(col_type),
                    "raw_type": str(col_type),
                    "nullable": not bool(notnull),
                    "primary_key": bool(pk),
                    "unique": False,
                    "default": dflt_val,
                }
            schema[str(table_name)] = {
                "columns": cols,
                "foreign_keys": [],
            }
    finally:
        con.close()

    out_schema_path.parent.mkdir(parents=True, exist_ok=True)
    out_schema_path.write_text(json.dumps(schema, indent=2), encoding="utf-8")
    return schema


def prepare_rigor_inputs(inputs_dir: Path) -> tuple[Path, Path, Path]:
    """Prepare RIGOR schema JSON, markdown docs directory, and empty external ontology dir."""
    schema_path = inputs_dir / "schema_dabstep.json"
    docs_dir = inputs_dir / "docs"
    ext_onto_dir = inputs_dir / "external_ontologies"
    if docs_dir.exists():
        shutil.rmtree(docs_dir)
    if ext_onto_dir.exists():
        shutil.rmtree(ext_onto_dir)
    docs_dir.mkdir(parents=True, exist_ok=True)
    ext_onto_dir.mkdir(parents=True, exist_ok=True)

    duckdb_path = ROOT / "data" / "dabstep" / "dabstep.duckdb"
    if not duckdb_path.is_file():
        raise FileNotFoundError(f"Required DuckDB database not found: {duckdb_path}")
    export_dabstep_schema_json(duckdb_path, schema_path)

    ctx_dir = ROOT / "data" / "dabstep" / "context"
    for doc_name in ("manual.md", "payments-readme.md"):
        src = ctx_dir / doc_name
        if not src.is_file():
            raise FileNotFoundError(f"Required DABstep documentation missing: {src}")
        shutil.copy2(src, docs_dir / doc_name)

    return schema_path, docs_dir, ext_onto_dir


def main() -> int:
    parser = argparse.ArgumentParser(description="Build RIGOR OWL 2 ontology for DABstep")
    parser.add_argument("--model", default="qwen3.8-27b-fp8")
    parser.add_argument("--local-port", type=int, default=18182)
    parser.add_argument("--timeout", type=float, default=360.0)
    parser.add_argument("--max-tokens", type=int, default=4096)
    parser.add_argument("--inputs-dir", default=str(ROOT / "runs" / "dabstep_rigor_inputs"))
    parser.add_argument("--store-dir", default=str(ROOT / "runs" / "dabstep_rigor_store"))
    args = parser.parse_args()

    inputs_dir = Path(args.inputs_dir)
    store_dir = Path(args.store_dir)
    store_dir.mkdir(parents=True, exist_ok=True)

    schema_path, docs_dir, ext_onto_dir = prepare_rigor_inputs(inputs_dir)
    owl_out = store_dir / "dabstep_rigor.owl"
    direct_dir = store_dir / "direct_mappings"
    core_seed = store_dir / "seed_none.owl"

    rigor_dir = str(ROOT / "external" / "RIGOR")
    if rigor_dir not in sys.path:
        sys.path.insert(0, rigor_dir)
    import app as rigor_app  # type: ignore[import-not-found]

    usage_stats: dict[str, Any] = {
        "calls": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "errors": 0,
        "truncated_calls": 0,
        "finish_reasons": {},
        "llm_seconds": 0.0,
    }

    t0 = time.time()
    with SSHTunnel(local_port=args.local_port) as completions_url:
        base_url = completions_url.removesuffix("/chat/completions")

        class LocalTunnelLLM:
            """Drop-in runtime replacement for RIGOR's OpenRouterLLM using our 18080 endpoint."""

            def __init__(self, api_key: str, model: str = args.model) -> None:
                self.model = model
                self.client = OpenAI(base_url=base_url, api_key=api_key or "local", timeout=args.timeout)

            def generate(
                self,
                prompt: str,
                temperature: float = 0.2,
                max_tokens: int = 10000,
                retries: int = 3,
            ) -> str:
                capped_tokens = min(int(max_tokens), int(args.max_tokens))
                last_error: Exception | None = None
                for attempt in range(1, retries + 1):
                    t_call = time.time()
                    try:
                        response = self.client.chat.completions.create(
                            model=self.model,
                            temperature=temperature,
                            max_tokens=capped_tokens,
                            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
                            messages=[
                                {
                                    "role": "system",
                                    "content": (
                                        "You generate OWL 2 ontology fragments in Manchester Syntax. "
                                        "Return only valid Manchester Syntax and no explanation."
                                    ),
                                },
                                {"role": "user", "content": prompt},
                            ],
                        )
                        dt = time.time() - t_call
                        choice = response.choices[0]
                        fr = str(getattr(choice, "finish_reason", "unknown"))
                        usage_stats["calls"] += 1
                        usage_stats["llm_seconds"] += dt
                        usage_stats["finish_reasons"][fr] = usage_stats["finish_reasons"].get(fr, 0) + 1
                        if fr == "length":
                            usage_stats["truncated_calls"] += 1
                        if response.usage is not None:
                            pt = int(response.usage.prompt_tokens or 0)
                            ct = int(response.usage.completion_tokens or 0)
                            usage_stats["prompt_tokens"] += pt
                            usage_stats["completion_tokens"] += ct
                            usage_stats["total_tokens"] += pt + ct
                        return (choice.message.content or "").strip()
                    except Exception as exc:
                        usage_stats["errors"] += 1
                        last_error = exc
                        print(f"  [RIGOR LocalTunnelLLM] retry {attempt}/{retries}: {exc}", flush=True)
                        if attempt < retries:
                            time.sleep(2 ** (attempt - 1))
                print(f"  [RIGOR LocalTunnelLLM] FAILED: {last_error}", flush=True)
                return ""

        os.environ["OPENROUTER_API_KEY"] = "local-18080"
        orig_cls = rigor_app.OpenRouterLLM
        rigor_app.OpenRouterLLM = LocalTunnelLLM
        try:
            rigor_app.run_semantic_enrichment(
                schema_path=schema_path,
                docs_path=docs_dir,
                ontology_path=str(ext_onto_dir),
                core_owl_path=core_seed,
                output_path=owl_out,
                direct_mappings_dir=direct_dir,
                model=args.model,
                use_llm=True,
            )
        finally:
            rigor_app.OpenRouterLLM = orig_cls

    elapsed = round(time.time() - t0, 2)
    g = Graph()
    g.parse(str(owl_out), format="xml")
    report = {
        "method": "RIGOR",
        "model": args.model,
        "enable_thinking": False,
        "schema_source": "duckdb_pragma_table_info_no_declared_fk",
        "declared_foreign_keys": 0,
        "max_tokens_cap": int(args.max_tokens),
        "schema_path": str(schema_path),
        "docs_dir": str(docs_dir),
        "owl_path": str(owl_out),
        "triples": len(g),
        "classes": len({s for s in g.subjects(RDF.type, OWL.Class) if not isinstance(s, BNode)}),
        "datatype_properties": len({s for s in g.subjects(RDF.type, OWL.DatatypeProperty) if not isinstance(s, BNode)}),
        "object_properties": len({s for s in g.subjects(RDF.type, OWL.ObjectProperty) if not isinstance(s, BNode)}),
        "elapsed_s": elapsed,
        "llm_usage": {k: round(v, 2) if isinstance(v, float) else v for k, v in usage_stats.items()},
    }
    report_path = store_dir / "build_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== RIGOR BUILD REPORT ===", flush=True)
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
